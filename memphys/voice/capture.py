"""Push-to-talk audio capture: hold a key, record; release, stop.

Push-to-talk means the harness never has to guess when the user started or
finished speaking — the simplest, most reliable input path before an open
mic / wake word is ever considered.
"""

import time
from typing import Callable, Optional

import keyboard
import numpy as np
import sounddevice as sd

from memphys.config import config
from memphys.voice import audio_devices

PUSH_TO_TALK_KEY = "space"


def record_on_key_hold(on_start: Optional[Callable[[], None]] = None) -> bytes:
    """Block until the key is pressed, record while held, return raw PCM16 mono bytes.

    `on_start` fires the moment the key is first pressed — used by the voice
    loop to interrupt any TTS playback still in progress before recording.
    """
    print(f"[hold {PUSH_TO_TALK_KEY} to talk]", flush=True)
    keyboard.wait(PUSH_TO_TALK_KEY)

    if on_start:
        on_start()

    print("[listening...]", flush=True)
    frames = []

    def callback(indata, frame_count, time_info, status):
        frames.append(indata.copy())

    with audio_devices.session(), sd.InputStream(samplerate=config.sample_rate, channels=1, dtype="int16", callback=callback) as stream:
        device_name = sd.query_devices(stream.device)["name"]
        while keyboard.is_pressed(PUSH_TO_TALK_KEY):
            time.sleep(0.01)

    print("[processing...]", flush=True)

    if not frames:
        print(f"[diag] no audio frames captured at all (device: {device_name})", flush=True)
        return b""

    audio = np.concatenate(frames, axis=0)
    duration_s = len(audio) / config.sample_rate
    peak = int(np.abs(audio).max()) if len(audio) else 0
    # peak amplitude near zero on a genuine key hold means the wrong input
    # device was captured from (e.g. Windows silently switched the system
    # default mid-session — a Bluetooth headset reconnect is a common
    # trigger) — surfaced here rather than silently failing as "didn't catch
    # that" with no way to tell a device problem from just not hearing you.
    print(f"[diag] captured {duration_s:.2f}s from '{device_name}', peak amplitude {peak}/32767" +
          (" — near-silent, check input device" if peak < 200 else ""), flush=True)

    return audio.tobytes()
