"""Background proactive loop: quiet by default, earns interruptions.

Runs separately from the conversation loop. On each wake, runs any checks
that are due and routes anything noteworthy into the notice store
(notices.py) — this module never decides to interrupt the user directly;
main.py decides how to surface a notice based on severity and quiet hours.

Design notes baked in per the build discipline:
- Schedule state persists to disk (schedule_state.json) so a restart doesn't
  refire everything or lose track of when each check is next due.
- A check already running is never started again — slow checks don't stack.
- HEARTBEAT_ENABLED=false in the environment is a hard kill switch.
"""

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from memphys import notices
from memphys.config import config

SCHEDULE_PATH = Path(__file__).resolve().parent.parent / "data" / "schedule_state.json"

_running_checks: set[str] = set()
_running_lock = threading.Lock()
_stop_event = threading.Event()


def _load_schedule() -> dict:
    if not SCHEDULE_PATH.exists():
        return {}
    return json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))


def _save_schedule(schedule: dict):
    SCHEDULE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEDULE_PATH.write_text(json.dumps(schedule, indent=2), encoding="utf-8")


def in_quiet_hours() -> bool:
    start, end = config.quiet_hours_start, config.quiet_hours_end
    if start is None or end is None:
        return False
    now = datetime.now().hour
    if start <= end:
        return start <= now < end
    return now >= start or now < end  # window wraps past midnight


def _run_check(name: str, check_fn):
    with _running_lock:
        if name in _running_checks:
            return  # already running — don't stack overlapping runs
        _running_checks.add(name)
    try:
        result = check_fn()
        if result:
            message, severity = result
            notices.add(message, severity=severity, source=name)
    finally:
        with _running_lock:
            _running_checks.discard(name)
        schedule = _load_schedule()
        schedule[name] = time.time()
        _save_schedule(schedule)


def _tick(checks: dict):
    schedule = _load_schedule()
    now = time.time()
    for name, (check_fn, interval_seconds) in checks.items():
        due_at = schedule.get(name, 0) + interval_seconds
        if now >= due_at:
            threading.Thread(target=_run_check, args=(name, check_fn), daemon=True).start()


def start(checks: dict, poll_seconds: int = 10):
    """Start the heartbeat loop in a background thread.

    checks: {name: (check_fn, interval_seconds)}. Returns the thread, or
    None if disabled via HEARTBEAT_ENABLED=false.
    """
    if os.environ.get("HEARTBEAT_ENABLED", "true").lower() == "false":
        return None

    _stop_event.clear()  # in case a prior stop() was called (resume path)

    def loop():
        while not _stop_event.is_set():
            _tick(checks)
            _stop_event.wait(poll_seconds)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread


def stop():
    _stop_event.set()
