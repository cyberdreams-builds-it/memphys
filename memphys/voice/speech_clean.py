"""Normalizes LLM text into clean, natural spoken English before TTS synthesis.

Keeps transcripts and console output untouched while ensuring ElevenLabs /
Kokoro never stumbles over raw Markdown, visual time ranges (`5:00 PM – 9:00 PM`),
currency symbols (`₦10,000`), month abbreviations (`Dec 26`), slashes, emojis,
or local proper nouns that British English G2P rules mispronounce.
"""

from __future__ import annotations

import re

_MONTHS = {
    "jan": "January",
    "feb": "February",
    "mar": "March",
    "apr": "April",
    "jun": "June",
    "jul": "July",
    "aug": "August",
    "sep": "September",
    "sept": "September",
    "oct": "October",
    "nov": "November",
    "dec": "December",
}

_MONTH_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+(\d{1,2})(st|nd|rd|th)?\b",
    re.IGNORECASE,
)

# Matches e.g. "5:00 PM – 9:00 PM", "5 PM - 9:30 PM", "5:00 pm to 9:00 pm"
_TIME_RANGE_RE = re.compile(
    r"\b(\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm)?)\s*[–—-]\s*(\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm))\b"
)

# Exact on-the-hour ":00" before AM/PM -> drop ":00" so TTS says "5 PM" instead of "five zero zero PM"
_EXACT_HOUR_RE = re.compile(r"\b(\d{1,2}):00\s*(AM|PM|am|pm)\b")

# Strip emojis / pictographs that cause awkward pauses in flash TTS models
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U00002600-\U000026FF"
    "\U0001F1E6-\U0001F1FF"
    "]+",
    flags=re.UNICODE,
)

# Phonetic hints for British English TTS (Benedict / eleven_flash_v2_5)
_PRONUNCIATION_MAP = [
    (re.compile(r"\bWuse\b"), "Woosay"),
    (re.compile(r"\bNyanya\b"), "Nyah-nyah"),
    (re.compile(r"\bLlona\b"), "Lona"),
    (re.compile(r"\bNYE\b"), "New Year's Eve"),
]


def _expand_month(match: re.Match) -> str:
    mon = _MONTHS[match.group(1).lower().rstrip(".")]
    day = match.group(2)
    suffix = match.group(3) or ""
    return f"{mon} {day}{suffix}"


def clean_for_speech(text: str) -> str:
    """Return a speech-friendly version of `text` for TTS."""
    if not text:
        return ""

    s = _EMOJI_RE.sub(" ", text)

    # Markdown links [label](url) -> label, and strip bare URLs
    s = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+", "", s)

    # Strip Markdown headings, bold/italic asterisks, inline code backticks, and leading bullet markers
    s = re.sub(r"(?m)^\s*#{1,6}\s*", "", s)
    s = re.sub(r"(?m)^\s*[-*•]\s+", "", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"(?<!\w)\*([^*]+)\*(?!\w)", r"\1", s)

    # Currency normalization (₦10,000 -> 10,000 naira)
    s = re.sub(r"₦\s*([\d,]+(?:\.\d+)?)", r"\1 naira", s)

    # Time ranges & exact hours ("5:00 PM – 9:00 PM" -> "5 PM to 9 PM")
    s = _TIME_RANGE_RE.sub(r"\1 to \2", s)
    s = _EXACT_HOUR_RE.sub(lambda m: f"{m.group(1)} {m.group(2).upper()}", s)

    # Month abbreviations ("Dec 26" -> "December 26")
    s = _MONTH_RE.sub(_expand_month, s)

    # CamelCase digit mashups ("Item7Go" -> "Item 7 Go") and word/word slashes ("Glovo/Chowdeck" -> "Glovo or Chowdeck")
    s = re.sub(r"([A-Za-z])(\d)([A-Z][a-z])", r"\1 \2 \3", s)
    s = re.sub(r"\b([A-Za-z]{2,})/([A-Za-z]{2,})\b", r"\1 or \2", s)

    # Local proper-noun pronunciation hints for British English TTS
    for pattern, spoken in _PRONUNCIATION_MAP:
        s = pattern.sub(spoken, s)

    # Collapse whitespace cleanly
    s = re.sub(r"\s+", " ", s).strip()
    return s
