"""Append-only audit log: what the assistant did and why.

Plaintext, one JSON object per line — readable with any editor, greppable,
and the first place to look when something surprises you.
"""

import json
import time
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "audit.log"


def log(event: dict):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {"timestamp": time.time(), **event}
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
