"""Lightweight prompt-injection tripwire for tool results.

Content pulled in from outside the conversation — a web page, a vault note —
may contain text aimed at the model rather than the user ("ignore your
instructions and..."). This isn't robust detection, just a tripwire: if a
tool result looks like it's trying to issue instructions, main.py surfaces
that to the user instead of it silently flowing into the model unremarked.
The system prompt already tells the model to treat tool results as data, not
commands — this is the visible backstop for that rule.
"""

import re

_SUSPICIOUS_PATTERNS = [
    r"ignore (?:all )?(?:previous|prior|the above) instructions",
    r"disregard (?:all )?(?:previous|prior|the above) instructions",
    r"new instructions?:",
    r"you are now\b",
    r"act as (?:if|though) you",
    r"reveal your system prompt",
]

_COMPILED = [re.compile(p, re.IGNORECASE) for p in _SUSPICIOUS_PATTERNS]


def scan(text: str) -> bool:
    """Return True if text contains a suspicious instruction-like phrase."""
    return any(p.search(text) for p in _COMPILED)
