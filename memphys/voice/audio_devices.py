"""Keeps Memphys's audio pointed at whatever Windows currently considers the
default devices.

PortAudio (under sounddevice) snapshots the device list once, at startup. So a
Bluetooth headset connected or disconnected after Memphys launched is invisible
to it, and it keeps using the old laptop mic/speakers. refresh() re-scans the
devices before opening a new stream — but ONLY when no other stream is currently
open, because terminating PortAudio while a live stream is active crashes it.
"""

import contextlib
import threading

import sounddevice as sd

lock = threading.RLock()
_active_streams = 0


def refresh():
    with lock:
        if _active_streams > 0:
            return
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass


@contextlib.contextmanager
def session():
    global _active_streams
    with lock:
        if _active_streams == 0:
            refresh()
        _active_streams += 1
    try:
        yield
    finally:
        with lock:
            _active_streams = max(0, _active_streams - 1)
