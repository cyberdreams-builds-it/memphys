"""Persistent conversation transcript & multi-session recall.

Every turn of every session is appended to data/transcript.jsonl.
- recent_memory_context() gives Memphys a rolling timeline of past session
  summaries (from memory.py) plus the tail of the most recent meaningful prior
  session, injected automatically into the system prompt.
- search() performs multi-keyword scored search across all past sessions and
  returns the full user + Memphys exchange around each match (not clipped
  half-sentences).
- list_recent_sessions() lets Memphys browse past conversations by date/time.
"""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import time
import uuid

TRANSCRIPT_PATH = Path(__file__).resolve().parent.parent / "data" / "transcript.jsonl"
SESSION_ID = uuid.uuid4().hex[:12]

_STOPWORDS = {
    "a", "an", "and", "are", "about", "at", "be", "been", "before", "but", "by",
    "can", "could", "did", "do", "does", "earlier", "for", "from", "had", "has",
    "have", "he", "her", "his", "how", "i", "in", "is", "it", "last", "me", "my",
    "of", "on", "or", "our", "previously", "remember", "said", "say", "she", "so",
    "some", "talk", "talked", "talking", "tell", "that", "the", "their", "them",
    "there", "these", "they", "thing", "things", "this", "time", "to", "told",
    "up", "us", "was", "we", "were", "what", "when", "where", "which", "who",
    "with", "would", "you", "your",
}


def log_turn(role: str, content: str):
    """Append one turn to the transcript. Never raises — a logging failure
    shouldn't break the conversation itself."""
    if not content or not content.strip():
        return
    try:
        TRANSCRIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
        entry = {"session": SESSION_ID, "role": role, "content": content, "ts": time.time()}
        with open(TRANSCRIPT_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _load_all() -> list[dict]:
    if not TRANSCRIPT_PATH.exists():
        return []
    entries = []
    with open(TRANSCRIPT_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def last_session_recap(max_turns: int = 10, max_chars: int = 1800) -> str:
    """Recap of the most recent meaningful PRIOR session (>= 2 turns)."""
    entries = _load_all()
    prior = [e for e in entries if e.get("session") != SESSION_ID]
    if not prior:
        return ""

    # Group by session preserving order; pick most recent session with >= 2 turns
    by_session: dict[str, list[dict]] = {}
    order: list[str] = []
    for e in prior:
        sid = e.get("session")
        if sid not in by_session:
            by_session[sid] = []
            order.append(sid)
        by_session[sid].append(e)

    chosen_sid = None
    for sid in reversed(order):
        if len(by_session[sid]) >= 2:
            chosen_sid = sid
            break
    if chosen_sid is None:
        chosen_sid = order[-1]

    session_turns = by_session[chosen_sid][-max_turns:]
    when = datetime.fromtimestamp(session_turns[-1]["ts"]).strftime("%A, %B %d at %I:%M %p").replace(" 0", " ")

    lines = [f"(most recent conversation was {when})"]
    total = 0
    for e in session_turns:
        snippet = e["content"]
        if len(snippet) > 360:
            snippet = snippet[:360] + "..."
        line = f"{e['role']}: {snippet}"
        if total + len(line) > max_chars:
            break
        lines.append(line)
        total += len(line)
    return "\n".join(lines)


def recent_memory_context(max_summaries: int = 10) -> str:
    """Rolling multi-session memory: last N session summaries + recent raw turns."""
    from memphys import memory

    sections = []
    summaries = [
        s for s in memory.load_summaries()
        if s.get("session") != SESSION_ID and s.get("summary")
    ][-max_summaries:]
    if summaries:
        sum_lines = ["Recent past conversations (chronological summaries):"]
        for s in summaries:
            sum_lines.append(f"- [{s.get('when', 'earlier')}] {s['summary']}")
        sections.append("\n".join(sum_lines))

    recap = last_session_recap()
    if recap:
        sections.append(f"Recent exchanges from your last conversation:\n{recap}")

    return "\n\n".join(sections)


def list_recent_sessions(limit: int = 10) -> str:
    """Return a chronological list of recent past conversations with dates and previews."""
    from memphys import memory

    summaries_by_id = {s.get("session"): s for s in memory.load_summaries()}
    entries = [e for e in _load_all() if e.get("session") != SESSION_ID]
    if not entries:
        return "No past conversations recorded yet."

    by_session: dict[str, list[dict]] = {}
    order: list[str] = []
    for e in entries:
        sid = e.get("session")
        if sid not in by_session:
            by_session[sid] = []
            order.append(sid)
        by_session[sid].append(e)

    # Filter to meaningful sessions (>= 2 turns)
    meaningful = [sid for sid in order if len(by_session[sid]) >= 2][-limit:]
    if not meaningful:
        return "No multi-turn past conversations recorded yet."

    lines = [f"Last {len(meaningful)} conversations:"]
    for sid in meaningful:
        turns = by_session[sid]
        when = datetime.fromtimestamp(turns[-1]["ts"]).strftime("%Y-%m-%d %I:%M %p").replace(" 0", " ")
        if sid in summaries_by_id and summaries_by_id[sid].get("summary"):
            desc = summaries_by_id[sid]["summary"]
        else:
            first_user = next((t["content"] for t in turns if t["role"] == "user"), turns[0]["content"])
            desc = f"Started with: {first_user[:140]}"
        lines.append(f"- [{when}] ({len(turns)} turns) {desc}")
    return "\n".join(lines)


def search(query: str, max_results: int = 6) -> str:
    """Multi-keyword scored search over past conversations, returning full exchanges."""
    entries = [e for e in _load_all() if e.get("session") != SESSION_ID]
    if not entries:
        return "No past conversation history exists yet."

    q_clean = (query or "").strip().lower()
    if not q_clean:
        return list_recent_sessions(limit=max_results)

    raw_tokens = re.findall(r"[a-z0-9']+", q_clean)
    keywords = [t for t in raw_tokens if len(t) >= 2 and t not in _STOPWORDS] or raw_tokens

    scored: list[tuple[float, int]] = []
    for idx, e in enumerate(entries):
        text_low = e["content"].lower()
        # Also consider paired neighbor turn in the same session so multi-word queries
        # spanning user question + Memphys answer still match strongly!
        pair_text = text_low
        if idx + 1 < len(entries) and entries[idx + 1].get("session") == e.get("session"):
            pair_text += " " + entries[idx + 1]["content"].lower()

        score = 0.0
        if q_clean in text_low:
            score += 5.0
        hits = sum(1 for kw in keywords if kw in pair_text)
        if hits == 0:
            continue
        direct_hits = sum(1 for kw in keywords if kw in text_low)
        score += direct_hits * 2.0 + (hits - direct_hits) * 1.0
        if hits == len(keywords) and len(keywords) > 1:
            score += 3.0
        scored.append((score, idx))

    if not scored:
        return f"No past conversation found mentioning '{query}'."

    # Sort by highest score, then most recent; deduplicate overlapping indices
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    chosen_indices: list[int] = []
    used: set[int] = set()
    for _score, idx in scored:
        if idx in used:
            continue
        chosen_indices.append(idx)
        used.update({idx - 1, idx, idx + 1})
        if len(chosen_indices) >= max_results:
            break

    chosen_indices.sort()
    blocks = []
    for idx in chosen_indices:
        e = entries[idx]
        sid = e.get("session")
        when = datetime.fromtimestamp(e["ts"]).strftime("%Y-%m-%d %I:%M %p").replace(" 0", " ")
        exchange = []
        # Include the immediate partner turn (user -> memphys) for full context
        if e["role"] == "memphys" and idx > 0 and entries[idx - 1].get("session") == sid and entries[idx - 1]["role"] == "user":
            exchange.append(entries[idx - 1])
        exchange.append(e)
        if e["role"] == "user" and idx + 1 < len(entries) and entries[idx + 1].get("session") == sid and entries[idx + 1]["role"] == "memphys":
            exchange.append(entries[idx + 1])

        lines = [f"[{when}]"]
        for turn in exchange:
            txt = turn["content"]
            if len(txt) > 450:
                txt = txt[:450] + "..."
            lines.append(f"  {turn['role']}: {txt}")
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks)
