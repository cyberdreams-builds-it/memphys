"""Standalone worker: synthesize text via Kokoro, write raw int16 PCM to stdout.

Runs in its own process rather than in-process with tts.py's audio threads.
Reproduced bug: Kokoro's onnxruntime session and sounddevice's PortAudio
stream corrupt the process heap (Windows fatal exception 0xc0000374) when
used from different threads of the same process — even though the crash
surfaces later, in the audio thread's stream.close(), not in onnxruntime
itself. This is a real native-library interaction, not a Python-level bug,
so it needs a Python-level workaround: process isolation. If this subprocess
crashes, it only kills itself — never the live audio pipeline.

Two modes:
  python -m memphys.voice._kokoro_worker "text"   one-shot: PCM to stdout, exit
  python -m memphys.voice._kokoro_worker --serve  long-lived: reads one JSON string
        per stdin line, answers with a 4-byte little-endian length + PCM bytes.
        Keeps the model loaded so only the first sentence pays the load time.
"""

import json
import struct
import sys

from memphys.voice import tts_local


def serve():
    out = sys.stdout.buffer
    tts_local._get_kokoro()  # load once up front
    out.write(struct.pack("<I", 0))  # ready signal (zero-length frame)
    out.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            audio_bytes, _sr = tts_local.synthesize(json.loads(line))
        except Exception:
            audio_bytes = b""
        out.write(struct.pack("<I", len(audio_bytes)))
        out.write(audio_bytes)
        out.flush()


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        serve()
        return
    text = sys.argv[1]
    audio_bytes, _sample_rate = tts_local.synthesize(text)  # confirmed 24000Hz, matches tts.py's SAMPLE_RATE
    sys.stdout.buffer.write(audio_bytes)


if __name__ == "__main__":
    main()
