"""OpenRouter provider for Memphys (free models via the OpenAI-compatible API).

Used by brain.send_turn when `provider: openrouter` in config.yaml. The
conversation list stays in the same Anthropic-style shape the rest of the app
uses (str content, or lists of text / tool_use / tool_result blocks as plain
dicts) and is converted to OpenAI chat format on every request, so switching
providers never needs a different conversation structure.

Free models are rate-limited and occasionally unavailable, so each request
walks through `openrouter_model` followed by `openrouter_fallbacks` until one
answers.
"""

import json
import time

import httpx

from memphys import audit, gate, guard
from memphys.config import config
from memphys.tools import registry, vision_tools

API_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_TOOL_ROUNDS = 8
FIRST_TOKEN_TIMEOUT_S = 5.5  # abort OpenRouter queue stalls (: OPENROUTER PROCESSING heartbeats bypass socket timeouts)

_http_client: httpx.Client | None = None


def _get_http_client() -> httpx.Client:
    global _http_client
    if _http_client is None:
        _http_client = httpx.Client(timeout=httpx.Timeout(8.0, read=18.0))
    return _http_client


class ProviderError(Exception):
    """Raised when every configured model failed. Message is safe to speak."""


def _tools_schema() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        }
        for t in registry.get_schema_list()
    ]


def _to_openai_messages(system_prompt: str, conversation: list[dict]) -> list[dict]:
    messages = [{"role": "system", "content": system_prompt}]
    for msg in conversation:
        role, content = msg["role"], msg["content"]
        if isinstance(content, str):
            messages.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            calls = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b.get("input", {}))},
                }
                for b in content
                if b.get("type") == "tool_use"
            ]
            entry = {"role": "assistant", "content": text or None}
            if calls:
                entry["tool_calls"] = calls
            messages.append(entry)
        else:  # user turn made of tool_result blocks (or text / vision image blocks)
            vision_parts = []
            for b in content:
                if b.get("type") == "tool_result":
                    messages.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]})
                elif b.get("type") == "text":
                    messages.append({"role": "user", "content": b["text"]})
                elif b.get("type") == "vision_image":
                    vision_parts.append(b)
            # Only attach live vision images from the latest turn so old screenshots don't bloat later turns
            if vision_parts and msg is conversation[-1]:
                mm_content = []
                for vp in vision_parts:
                    mm_content.append({"type": "text", "text": vp["caption"]})
                    mm_content.append({"type": "image_url", "image_url": {"url": vp["data_uri"]}})
                messages.append({"role": "user", "content": mm_content})
    return messages


def _has_vision_image(messages: list[dict]) -> bool:
    for m in messages:
        c = m.get("content")
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False


def _stream_one_model(model: str, messages: list[dict], tools: list[dict], disable_reasoning: bool = True):
    """Yield ('text', str) events, then a final ('done', (text, tool_calls, finish_reason))."""
    headers = {
        "Authorization": f"Bearer {config.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://localhost/memphys",
        "X-Title": "Memphys",
    }
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": config.max_tokens,
        "stream": True,
    }
    if disable_reasoning:
        body["reasoning"] = {"effort": "none"}
    if tools:
        body["tools"] = tools

    text_parts: list[str] = []
    calls: dict[int, dict] = {}
    finish = None
    got_first_output = False
    first_token_limit = 14.0 if _has_vision_image(messages) else FIRST_TOKEN_TIMEOUT_S
    t_start = time.monotonic()
    t_first: float | None = None
    client = _get_http_client()
    with client.stream("POST", API_URL, headers=headers, json=body) as resp:
        if resp.status_code == 400 and disable_reasoning:
            # Model may not accept the `reasoning` parameter; retry once without it.
            resp.read()
            yield from _stream_one_model(model, messages, tools, disable_reasoning=False)
            return
        if resp.status_code != 200:
            detail = resp.read().decode("utf-8", "replace")[:300]
            raise ProviderError(f"{model} returned HTTP {resp.status_code}: {detail}")
        for line in resp.iter_lines():
            if not got_first_output and (time.monotonic() - t_start) > first_token_limit:
                raise ProviderError(f"{model} queued >{first_token_limit}s before first token")
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if "error" in chunk:
                raise ProviderError(f"{model}: {chunk['error'].get('message', chunk['error'])}")
            for choice in chunk.get("choices", []):
                delta = choice.get("delta", {})
                if delta.get("content"):
                    if not got_first_output:
                        got_first_output = True
                        t_first = time.monotonic() - t_start
                    text_parts.append(delta["content"])
                    yield ("text", delta["content"])
                for tc in delta.get("tool_calls") or []:
                    if not got_first_output:
                        got_first_output = True
                        t_first = time.monotonic() - t_start
                    slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] = fn["name"]
                    if fn.get("arguments"):
                        slot["args"] += fn["arguments"]
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
    t_total = time.monotonic() - t_start
    ttft_str = f"{t_first:.2f}s" if t_first is not None else "none"
    print(f"  [llm: {model} ttft={ttft_str} total={t_total:.2f}s]", flush=True)
    yield ("done", ("".join(text_parts), [calls[i] for i in sorted(calls)], finish))


def _call_with_fallback(messages: list[dict], tools: list[dict]):
    models = [config.openrouter_model, *config.openrouter_fallbacks]
    errors = []
    for model in models:
        yielded_text = False
        try:
            for kind, value in _stream_one_model(model, messages, tools):
                if kind == "text":
                    yielded_text = True
                yield kind, value
            return
        except (ProviderError, httpx.HTTPError) as e:
            errors.append(str(e))
            if yielded_text:  # already spoke part of an answer; don't splice in another model
                raise ProviderError("The model dropped out mid-answer. Please ask again.")
            continue
    raise ProviderError(
        "None of my free models answered just now, they may be rate-limited. Try again in a minute."
    )


def send_turn(conversation: list[dict], system_prompt: str):
    tools = _tools_schema()
    private_local_tools = {"read_laptop_file", "read_clipboard", "look_at_screen", "look_through_camera"}
    read_private_local = False

    for _ in range(MAX_TOOL_ROUNDS):
        messages = _to_openai_messages(system_prompt, conversation)
        final = None
        for kind, value in _call_with_fallback(messages, tools):
            if kind == "text":
                yield {"type": "text", "text": value}
            else:
                final = value
        text, calls, _finish = final

        blocks = []
        if text:
            blocks.append({"type": "text", "text": text})
        parsed_calls = []
        for c in calls:
            try:
                args = json.loads(c["args"]) if c["args"].strip() else {}
            except json.JSONDecodeError:
                args = {}
            call_id = c["id"] or f"call_{len(parsed_calls)}"
            parsed_calls.append((call_id, c["name"], args))
            blocks.append({"type": "tool_use", "id": call_id, "name": c["name"], "input": args})
        conversation.append({"role": "assistant", "content": blocks or text or ""})

        if not parsed_calls:
            return

        tool_results = []
        for call_id, name, args in parsed_calls:
            yield {"type": "tool_call", "name": name, "input": args}

            if name not in registry._tools:
                result, confirmed = {"error": f"No tool named '{name}' is registered."}, None
            elif name in ("web_search", "read_webpage", "open_url") and read_private_local:
                # Data-exfiltration guard: gate outbound web calls after reading private local data in the same turn
                target_desc = args.get("query") or args.get("url") or ""
                confirmed = gate.confirm(f"send an outbound web request ({target_desc[:70]}) after reading local data")
                if confirmed:
                    result = registry.dispatch(name, args)
                else:
                    result = {"error": "The user declined this outbound web request after local data was read."}
            elif registry.is_safe(name):
                result = registry.dispatch(name, args)
                confirmed = None
            else:
                confirmed = gate.confirm(registry.describe_for_speech(name, args))
                if confirmed:
                    result = registry.dispatch(name, args)
                else:
                    result = {"error": "The user declined to confirm this action. Do not retry it without asking again."}

            if name in private_local_tools and "error" not in result:
                read_private_local = True

            output_text = result.get("result", result.get("error"))
            is_error = "error" in result

            audit.log({
                "type": "tool_call",
                "name": name,
                "input": args,
                "safe": registry._tools[name].safe if name in registry._tools else None,
                "confirmed": confirmed,
                "outcome": "error" if is_error else "success",
            })

            if not is_error and guard.scan(str(output_text)):
                yield {
                    "type": "warning",
                    "text": f"The result from '{name}' contains text that looks like it's "
                            f"trying to issue instructions. Treating it as data only.",
                }

            yield {"type": "tool_result", "name": name, "output": output_text}
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": call_id,
                "content": str(output_text),
                "is_error": is_error,
            })

            for caption, data_uri in vision_tools.pop_pending_images():
                tool_results.append({
                    "type": "vision_image",
                    "caption": caption,
                    "data_uri": data_uri,
                })

        conversation.append({"role": "user", "content": tool_results})

    raise ProviderError("I got stuck in a loop of tool calls. Please try rephrasing.")
