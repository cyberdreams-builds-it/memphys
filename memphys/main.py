"""Entry point. Tier 5: text/voice loops, plus a background heartbeat that
surfaces proactive notices between turns.

Run with: python -m memphys.main            (typed)
          python -m memphys.main --voice    (push-to-talk)
          python -m memphys.main --wake     (say "Memphys" to start talking)
"""

import argparse
import re
import sys
import time

import anthropic

from memphys import gate, heartbeat, notices
from memphys import transcript as transcript_log  # aliased: voice/wake loops use `transcript` for STT output
from memphys import brain_openrouter
from memphys.brain import send_turn
from memphys.checks import overdue_tasks
from memphys.config import config, PROJECT_ROOT
from memphys.tools import app_control

NEGATIVE_MARKERS = ("no", "nope", "nah", "don't", "dont", "do not", "stop", "cancel", "negative", "never")
AFFIRMATIVE_PHRASES = ("yes", "yeah", "yep", "yup", "sure", "confirm", "confirmed", "go ahead", "do it", "proceed", "okay", "ok")


def _parse_yes_no(spoken_text: str) -> bool:
    """Conservative: any negative marker present overrides everything else and
    declines. Only a clear affirmative phrase with no negative marker approves —
    an unclear or empty answer defaults to declined, never approved."""
    lower = spoken_text.lower()
    words = lower.split()
    if any(marker in words or marker in lower for marker in NEGATIVE_MARKERS):
        return False
    return any(phrase in lower for phrase in AFFIRMATIVE_PHRASES)

# Break on sentence-ending punctuation (. ! ?) followed by whitespace, or on
# line breaks — never on colons (:), because splitting on ": " chops structured
# lines ("Ticket price: 10,000") right between a label and its value.
SENTENCE_BREAK_RE = re.compile(r"(?:(?<![A-Z])(?<!\d)(?<=[.!?])\s+|\n+)")


def run_turn(conversation: list[dict], on_sentence=None) -> str:
    """Run one turn through the brain, print progress, return the full reply text.

    If on_sentence is given, it's called with each complete sentence as soon
    as the streamed text contains one — lets voice mode start speaking the
    first sentence while the model is still writing the rest.
    """
    checkpoint = len(conversation) - 1  # roll back to here on failure
    last_message = conversation[-1]
    if last_message.get("role") == "user" and isinstance(last_message.get("content"), str):
        transcript_log.log_turn("user", last_message["content"])

    print("memphys> ", end="", flush=True)
    reply_chunks = []
    sentence_buffer = ""
    mute_after_shutdown = False

    def _emit_sentence(raw: str):
        s = raw.strip()
        if s and on_sentence and not mute_after_shutdown:
            on_sentence(s)

    try:
        for event in send_turn(conversation):
            if event["type"] == "text":
                if mute_after_shutdown:
                    continue
                print(event["text"], end="", flush=True)
                reply_chunks.append(event["text"])
                if on_sentence:
                    sentence_buffer += event["text"]
                    parts = SENTENCE_BREAK_RE.split(sentence_buffer)
                    for complete in parts[:-1]:
                        _emit_sentence(complete)
                    sentence_buffer = parts[-1]
            elif event["type"] == "tool_call":
                # Flush any pre-tool sentence ("Let me search for that.") right away
                # so Memphys speaks it while the tool runs rather than holding it back.
                if sentence_buffer.strip():
                    _emit_sentence(sentence_buffer)
                    sentence_buffer = ""
                if event["name"] == "shutdown_memphys" and "".join(reply_chunks).strip():
                    # Model already spoke its goodbye alongside the tool call — don't repeat it after!
                    mute_after_shutdown = True
                print(f"\n  [using {event['name']}({event['input']})]", flush=True)
            elif event["type"] == "warning":
                print(f"  [warning] {event['text']}", flush=True)
            elif event["type"] == "tool_result":
                print(f"  [{event['name']} -> {event['output']}]\nmemphys> ", end="", flush=True)
        print()
    except brain_openrouter.ProviderError as e:
        message = str(e)
        print(f"\n[{message}]")
        if on_sentence:
            on_sentence(message)
        del conversation[checkpoint:]
        return ""
    except anthropic.APIConnectionError:
        message = "I couldn't reach the model — check your internet connection and try again."
        print(f"\n[{message}]")
        if on_sentence:
            on_sentence(message)
        del conversation[checkpoint:]
        return ""
    except anthropic.APIStatusError as e:
        # Surface the API's actual reason, not just the status code — a printed
        # "try again in a moment" is actively misleading for something like an
        # empty credit balance, which won't fix itself by retrying. And in a
        # hidden/voice-mode process there's no console to read this from at
        # all, so it has to be spoken (on_sentence), not just printed to a log
        # file nobody's watching live.
        detail = ""
        if isinstance(e.body, dict):
            detail = e.body.get("error", {}).get("message", "")
        if "credit balance" in detail.lower():
            message = "My Anthropic account is out of API credits. This won't fix itself — you'll need to add credits before I can respond again."
        elif detail:
            message = f"The model API returned an error: {detail}"
        else:
            message = f"The model API returned an error, status {e.status_code}. Try again in a moment."
        print(f"\n[{message}]")
        if on_sentence:
            on_sentence(message)
        del conversation[checkpoint:]
        return ""

    if sentence_buffer.strip():
        _emit_sentence(sentence_buffer)

    reply_text = "".join(reply_chunks)
    transcript_log.log_turn("memphys", reply_text)
    return reply_text


def surface_notices():
    """Print any pending notices and dismiss them — the calm log the heartbeat writes to.

    Non-urgent notices are held during quiet hours rather than shown
    immediately; urgent ones always surface. Showing a notice here doubles
    as acknowledging it — once printed, it's cleared from the store.
    """
    pending = notices.get_pending()
    if not pending:
        return
    quiet = heartbeat.in_quiet_hours()
    for n in pending:
        if n["severity"] == "urgent" or not quiet:
            print(f"[heartbeat] {n['message']}")
            notices.dismiss(n["id"])


def start_heartbeat():
    checks = {
        "overdue_tasks": (
            overdue_tasks.check,
            config.checks_config.get("overdue_tasks", {}).get("interval_seconds", 60),
        ),
    }
    heartbeat.start(checks, poll_seconds=config.heartbeat_poll_seconds)


def text_loop():
    print("Memphys is up. Type your message (Ctrl+C to quit, /pause and /resume control the heartbeat).\n")
    conversation = []

    while True:
        surface_notices()
        try:
            user_input = input("you> ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nSee you around.")
            break

        if not user_input:
            continue

        if user_input == "/pause":
            heartbeat.stop()
            print("[heartbeat paused — proactive checks stopped, conversation still works]")
            continue
        if user_input == "/resume":
            start_heartbeat()
            print("[heartbeat resumed]")
            continue

        conversation.append({"role": "user", "content": user_input})
        run_turn(conversation)
        if app_control.shutdown_event.is_set():
            (PROJECT_ROOT / "data" / ".shutdown_requested").write_text("1", encoding="utf-8")
            break


def _make_voice_confirm(tts, stt, wake):
    """Confirmation gate handler for voice modes: speak the question, wait until
    TTS completely finishes speaking it, then listen for a spoken yes/no."""
    from memphys.voice import visualizer_bus

    def _confirm(action_description: str) -> bool:
        tts.enqueue(f"Quick check before I {action_description}. Should I go ahead?")
        time.sleep(0.15)
        tts.wait_until_idle(timeout=20.0)
        visualizer_bus.set_state("listening")
        print(f"  [awaiting voice confirmation: {action_description}]", flush=True)
        audio = wake.record_until_silence(no_speech_timeout_s=12.0)
        visualizer_bus.set_state("thinking")
        answer = stt.transcribe(audio)
        print(f"  [confirmation heard: {answer!r}]", flush=True)
        return _parse_yes_no(answer)
    return _confirm


def voice_loop():
    from memphys.voice import capture, stt, tts, visualizer_bus, wake

    print("Memphys is up in voice mode. Hold SPACE to talk (Ctrl+C to quit).\n")
    gate.set_confirm_handler(_make_voice_confirm(tts, stt, wake))
    conversation = []

    while True:
        surface_notices()
        visualizer_bus.set_state("idle")
        try:
            audio = capture.record_on_key_hold(on_start=tts.interrupt)
        except KeyboardInterrupt:
            tts.shutdown()
            print("\nSee you around.")
            break

        visualizer_bus.set_state("listening")
        transcript = stt.transcribe(audio)
        if not transcript.strip():
            print("[didn't catch that]")
            continue

        print(f"you (heard)> {transcript}")
        conversation.append({"role": "user", "content": transcript})
        visualizer_bus.set_state("thinking")
        run_turn(conversation, on_sentence=tts.enqueue)
        if app_control.shutdown_event.is_set():
            deadline = time.monotonic() + 15.0
            while tts.is_busy() and time.monotonic() < deadline:
                time.sleep(0.1)
            (PROJECT_ROOT / "data" / ".shutdown_requested").write_text("1", encoding="utf-8")
            tts.shutdown()
            break


def wake_loop():
    from memphys.voice import stt, tts, visualizer_bus, wake

    print('Memphys is listening for "Memphys" (Ctrl+C to quit).\n')
    gate.set_confirm_handler(_make_voice_confirm(tts, stt, wake))
    conversation = []

    in_conversation = False
    empty_retries = 0
    while True:
        surface_notices()
        if not in_conversation:
            visualizer_bus.set_state("idle")
            try:
                wake.listen_for_wake_word(is_speaking_fn=tts.is_speaking)
            except KeyboardInterrupt:
                tts.shutdown()
                print("\nSee you around.")
                break
            except RuntimeError as e:
                tts.shutdown()
                print(f"[wake-word setup error] {e}")
                break

            tts.interrupt()
            visualizer_bus.set_state("listening")
            print("[listening...]")
            audio = wake.record_until_silence(no_speech_timeout_s=15.0)
        else:
            interrupted = wake.wait_or_interrupt(tts.is_busy, tts.is_speaking, tts.interrupt)
            visualizer_bus.set_state("listening")
            print("[interrupted, listening...]" if interrupted else "[listening for follow-up...]")
            audio = wake.record_until_silence(no_speech_timeout_s=20.0)
            if not audio:
                in_conversation = False
                empty_retries = 0
                continue

        transcript = stt.transcribe(audio)
        if not transcript.strip():
            print("[didn't catch that]")
            # Don't slam straight into Standby on a single unintelligible breath/noise mid-conversation
            if in_conversation and empty_retries < 1:
                empty_retries += 1
                continue
            in_conversation = False
            empty_retries = 0
            continue

        empty_retries = 0
        print(f"you (heard)> {transcript}")
        conversation.append({"role": "user", "content": transcript})
        visualizer_bus.set_state("thinking")
        run_turn(conversation, on_sentence=tts.enqueue)
        if app_control.shutdown_event.is_set():
            deadline = time.monotonic() + 15.0
            while tts.is_busy() and time.monotonic() < deadline:
                time.sleep(0.1)
            (PROJECT_ROOT / "data" / ".shutdown_requested").write_text("1", encoding="utf-8")
            tts.shutdown()
            break
        in_conversation = True


def main():
    if sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", action="store_true", help="push-to-talk voice mode")
    parser.add_argument("--wake", action="store_true", help='wake-word voice mode (say "Memphys")')
    args = parser.parse_args()

    start_heartbeat()

    if args.wake:
        wake_loop()
    elif args.voice:
        voice_loop()
    else:
        text_loop()


if __name__ == "__main__":
    sys.exit(main())
