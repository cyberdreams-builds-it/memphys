"""Durable notice store for the heartbeat.

Anything the heartbeat notices while the interface is closed is held here
and shown as a catch-up summary next time the user opens the app — never
fired into the void and lost. Notices are dismissed (cleared) once shown.
"""

import json
import time
import uuid
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "notices.json"


def _load() -> list[dict]:
    if not DATA_PATH.exists():
        return []
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _save(notices: list[dict]):
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(notices, indent=2), encoding="utf-8")


def add(message: str, severity: str, source: str):
    notices = [n for n in _load() if not n.get("dismissed")]
    if any(n.get("message") == message and n.get("source") == source for n in notices):
        return
    notices.append({
        "id": uuid.uuid4().hex[:8],
        "message": message,
        "severity": severity,  # "info" or "urgent"
        "source": source,
        "created_at": time.time(),
        "dismissed": False,
    })
    _save(notices)


def get_pending() -> list[dict]:
    return [n for n in _load() if not n["dismissed"]]


def dismiss(notice_id: str) -> bool:
    notices = _load()
    kept = [n for n in notices if n["id"] != notice_id and not n.get("dismissed")]
    if len(kept) != len(notices):
        _save(kept)
        return True
    return False
