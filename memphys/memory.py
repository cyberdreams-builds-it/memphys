"""Durable long-term memory: curated facts + automatic per-session digests.

Two stores live under data/:
- memory.json: plain-statement durable facts about the user (injected into every turn).
- session_summaries.json: concise 1-2 sentence digests of past conversations,
  distilled automatically in the background so Memphys remembers ongoing threads
  across restarts without bloating the prompt or slowing down live turns.
"""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import threading

import httpx

from memphys.config import config

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_PATH = DATA_DIR / "memory.json"
SUMMARIES_PATH = DATA_DIR / "session_summaries.json"

_lock = threading.RLock()


def load() -> list[str]:
    with _lock:
        if not DATA_PATH.exists():
            return []
        try:
            data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def save(facts: list[str]):
    with _lock:
        DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        DATA_PATH.write_text(json.dumps(facts, indent=2, ensure_ascii=False), encoding="utf-8")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def add_fact(text: str) -> bool:
    """Add a durable fact if not already stored (case/punctuation-insensitive dedup)."""
    cleaned = text.strip()
    if not cleaned:
        return False
    with _lock:
        facts = load()
        key = _norm(cleaned)
        if any(_norm(f) == key for f in facts):
            return False
        facts.append(cleaned)
        save(facts)
        return True


def remove_fact(index: int) -> bool:
    with _lock:
        facts = load()
        if 0 <= index < len(facts):
            facts.pop(index)
            save(facts)
            return True
        return False


def load_summaries() -> list[dict]:
    with _lock:
        if not SUMMARIES_PATH.exists():
            return []
        try:
            data = json.loads(SUMMARIES_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def save_summaries(summaries: list[dict]):
    with _lock:
        SUMMARIES_PATH.parent.mkdir(parents=True, exist_ok=True)
        SUMMARIES_PATH.write_text(json.dumps(summaries, indent=2, ensure_ascii=False), encoding="utf-8")


def upsert_summary(session_id: str, ts: float, when: str, summary: str, turns: int):
    with _lock:
        summaries = load_summaries()
        summaries = [s for s in summaries if s.get("session") != session_id]
        summaries.append({
            "session": session_id,
            "ts": ts,
            "when": when,
            "turns": turns,
            "summary": summary.strip(),
        })
        summaries.sort(key=lambda s: s.get("ts", 0))
        save_summaries(summaries)


def _extract_json_object(raw: str) -> dict | None:
    text = (raw or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _llm_distill_session(session_turns: list[dict], existing_facts: list[str]) -> tuple[str, list[str]] | None:
    """Ask the configured LLM for a 1-2 sentence digest + any truly durable user facts."""
    lines = []
    char_budget = 6000
    used = 0
    for t in session_turns:
        line = f"{t['role']}: {t['content']}"
        if used + len(line) > char_budget:
            break
        lines.append(line)
        used += len(line)
    convo_text = "\n".join(lines)
    existing_block = "\n".join(f"- {f}" for f in existing_facts) if existing_facts else "(none yet)"

    prompt = (
        "You are consolidating long-term memory for a personal AI assistant named Memphys.\n"
        "Given the conversation transcript below, return ONLY a valid JSON object with two keys:\n"
        '1. "summary": A concise 1-2 sentence summary of what the user and Memphys discussed, looked up, or decided.\n'
        '2. "facts": A JSON array of 0 to 3 genuinely durable facts about the user (e.g., where they live, '
        "their name, ongoing projects, strong preferences, hardware/tools they use). Do NOT include transient "
        "one-off things (like being hungry today, testing the mic, or asking the time), and do NOT repeat facts "
        "already in the existing list.\n\n"
        f"Existing known facts:\n{existing_block}\n\n"
        f"Conversation transcript:\n{convo_text}\n\n"
        'Respond with JSON only: {"summary": "...", "facts": ["..."]}'
    )

    if config.provider == "openrouter" and config.openrouter_api_key:
        models = [config.openrouter_model, *config.openrouter_fallbacks]
        headers = {
            "Authorization": f"Bearer {config.openrouter_api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://localhost/memphys",
            "X-Title": "Memphys",
        }
        with httpx.Client(timeout=httpx.Timeout(12.0, read=20.0)) as client:
            for model in models:
                for disable_reasoning in (True, False):
                    body = {
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 350,
                        "temperature": 0.1,
                    }
                    if disable_reasoning:
                        body["reasoning"] = {"effort": "none"}
                    try:
                        r = client.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=body)
                        if r.status_code == 400 and disable_reasoning:
                            continue
                        if r.status_code != 200:
                            break
                        content = r.json()["choices"][0]["message"].get("content") or ""
                        parsed = _extract_json_object(content)
                        if parsed and parsed.get("summary"):
                            facts = [str(f).strip() for f in (parsed.get("facts") or []) if str(f).strip()]
                            return str(parsed["summary"]).strip(), facts
                        break
                    except Exception:
                        break
        return None

    # Fallback for Anthropic provider if ever switched back
    if config.anthropic_api_key:
        try:
            import anthropic
            c = anthropic.Anthropic(api_key=config.anthropic_api_key)
            resp = c.messages.create(
                model=config.model,
                max_tokens=350,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
            parsed = _extract_json_object(text)
            if parsed and parsed.get("summary"):
                facts = [str(f).strip() for f in (parsed.get("facts") or []) if str(f).strip()]
                return str(parsed["summary"]).strip(), facts
        except Exception:
            pass
    return None


def consolidate_sessions(exclude_session_id: str | None = None, max_sessions: int = 8) -> dict:
    """Summarize any unsummarized past sessions in transcript.jsonl and extract durable facts."""
    from memphys import transcript

    entries = transcript._load_all()
    if not entries:
        return {"summarized": 0, "facts_added": 0}

    # Group turns by session_id preserving chronological order
    by_session: dict[str, list[dict]] = {}
    for e in entries:
        sid = e.get("session")
        if not sid or sid == exclude_session_id:
            continue
        by_session.setdefault(sid, []).append(e)

    existing_ids = {s.get("session") for s in load_summaries()}
    # Only summarize real conversations (>= 2 user turns, or >= 4 total turns), newest first up to max_sessions
    candidates = [
        (sid, turns)
        for sid, turns in by_session.items()
        if sid not in existing_ids
        and len(turns) >= 4
        and sum(1 for t in turns if t.get("role") == "user") >= 2
    ]
    candidates.sort(key=lambda item: item[1][-1].get("ts", 0), reverse=True)
    candidates = candidates[:max_sessions]

    summarized = 0
    facts_added = 0
    for sid, turns in reversed(candidates):
        existing_facts = load()
        distilled = _llm_distill_session(turns, existing_facts)
        if not distilled:
            continue
        summary, new_facts = distilled
        last_ts = turns[-1].get("ts", 0)
        when = datetime.fromtimestamp(last_ts).strftime("%a %b %d, %I:%M %p").replace(" 0", " ")
        upsert_summary(sid, last_ts, when, summary, len(turns))
        summarized += 1
        for f in new_facts:
            if add_fact(f):
                facts_added += 1

    return {"summarized": summarized, "facts_added": facts_added}


def consolidate_in_background(exclude_session_id: str | None = None):
    """Run session consolidation on a daemon thread so startup has zero latency."""
    t = threading.Thread(
        target=consolidate_sessions,
        kwargs={"exclude_session_id": exclude_session_id, "max_sessions": 6},
        daemon=True,
    )
    t.start()
    return t
