"""Writes ai-visualizer's signal-bus files so the optional visual "face" can
sync to Memphys's state — idle/listening/thinking/speaking, plus a live
waveform while speaking. Pure side-effect writes into data/: the visualizer
is entirely optional and never imported here, so nothing breaks if it isn't
running. Every write is best-effort and swallows its own errors.

Deliberately doesn't touch .voice_loading_pid: writing it tells the
visualizer "the voice line already has its own thinking sound, stay quiet"
— we don't have one, so leaving it unwritten lets the visualizer's own
built-in thinking.wav play instead of both sides going silent.
"""

import json
import time
from pathlib import Path

import numpy as np

BUS_DIR = Path(__file__).resolve().parent.parent.parent / "data"
_STATE_PATH = BUS_DIR / ".voice_state"
_WAVEFORM_PATH = BUS_DIR / ".voice_waveform"


def set_state(state: str):
    """state: idle | listening | thinking | speaking"""
    try:
        _STATE_PATH.write_text(state)
    except OSError:
        pass


def write_waveform(samples: np.ndarray):
    """samples: int16 array for the current audio block being played."""
    try:
        if len(samples) == 0:
            return
        idx = np.linspace(0, len(samples) - 1, 64).astype(int)
        downsampled = samples[idx].astype(float).tolist()
        _WAVEFORM_PATH.write_text(json.dumps({"ts": time.time(), "samples": downsampled}))
    except OSError:
        pass
