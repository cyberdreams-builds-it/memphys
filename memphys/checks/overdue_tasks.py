"""Heartbeat check: surfaces a notice when a task is past its due date.

Due dates must be ISO-formatted (e.g. "2026-08-19T09:00") to be checked —
freeform dates like "next Tuesday" are stored but silently skipped here
rather than guessed at.
"""

from datetime import datetime

from memphys.tools import tasks


def check():
    """Return (message, severity) if something's noteworthy, else None."""
    overdue = []
    for t in tasks._load():
        if t["done"] or not t.get("due"):
            continue
        try:
            due_dt = datetime.fromisoformat(t["due"])
        except ValueError:
            continue
        if due_dt < datetime.now():
            overdue.append(t["text"])

    if not overdue:
        return None
    return "Overdue: " + "; ".join(overdue), "info"
