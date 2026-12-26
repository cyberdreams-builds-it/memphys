"""Text-to-speech seam: give text, hear it aloud.

Only module that imports the ElevenLabs SDK — swap voice providers by
editing just this file.

Runs a two-stage pipeline so sentence N+1 is being synthesized (a network
round-trip) while sentence N is still playing, instead of paying that
round-trip as a silent gap between every sentence:

  enqueue(text) -> [synth thread: text -> audio bytes] -> [play thread: audio -> speakers]

Playback writes fixed-size ~200ms blocks (rather than raw, irregularly-sized
network chunks) to avoid buffer-underrun crackle.

Interruption uses a generation counter rather than a stop-flag-plus-drain:
interrupt() bumps the generation, and both workers silently drop any item
tagged with a stale generation. A flag-and-drain would race — a network
call already in flight when interrupt() drains the queues can still land
afterward and get played anyway. Tagging by generation closes that race
regardless of timing.

shutdown() matters more than it looks like it should: both worker loops run
forever and never return on their own, so without an explicit, joined
shutdown the interpreter kills them abruptly on exit — mid PortAudio
operation, racing with sounddevice's own atexit handler, which reproducibly
corrupts the process heap (Windows fatal exception 0xc0000374) if a stream
happens to be open at that moment. Reproduced directly: this occurs
regardless of whether Kokoro is even in the picture, purely from daemon
threads never being joined before interpreter shutdown. main.py must call
shutdown() before the process exits — see its KeyboardInterrupt handlers.

If ElevenLabs fails (network down, API error, rate limit), synthesis falls
back to Kokoro (tts_local.py) rather than that sentence going silently
unspoken — but run as a subprocess (_kokoro_worker.py), not in-process.
Reproduced bug: Kokoro's onnxruntime session and sounddevice's PortAudio
stream corrupt the process heap when used from different threads of the
same process (a real Windows-specific native-library interaction, confirmed
by reproduction — not theoretical). onnxruntime never gets imported into
this process at all as a result; only the throwaway subprocess touches it.
Kokoro's native output happens to also be 24kHz, so the fallback audio drops
into the same playback pipeline with no resampling needed.
"""

import queue
import subprocess
import sys
import threading
import time

import numpy as np
import sounddevice as sd
from elevenlabs.client import ElevenLabs

from memphys.config import config
from memphys.voice import audio_devices, speech_clean, visualizer_bus

_client = ElevenLabs(api_key=config.elevenlabs_api_key) if config.tts_provider == "elevenlabs" else None

SAMPLE_RATE = 24000
BLOCK_SAMPLES = int(SAMPLE_RATE * 0.2)  # 200ms — smooths over network jitter
BLOCK_BYTES = BLOCK_SAMPLES * 2  # int16 = 2 bytes/sample

_text_queue: "queue.Queue[tuple[int, str]]" = queue.Queue()
_audio_queue: "queue.Queue[tuple[int, bytes]]" = queue.Queue(maxsize=1)  # one sentence buffered ahead
_generation = 0
_gen_lock = threading.Lock()
_started = False
_start_lock = threading.Lock()
_speaking_event = threading.Event()  # set while audio is actually being written to the output stream
_synthesizing_event = threading.Event()  # set while _synth_worker is generating audio
_shutdown_event = threading.Event()
_synth_thread: threading.Thread | None = None
_play_thread: threading.Thread | None = None


def is_speaking() -> bool:
    """True while Memphys's own voice is playing — used to suppress wake-word
    detection on itself rather than needing separate echo-cancellation."""
    return _speaking_event.is_set()


def is_busy() -> bool:
    """True while any TTS audio is queued, synthesizing, or playing."""
    return (
        _speaking_event.is_set()
        or _synthesizing_event.is_set()
        or not _text_queue.empty()
        or not _audio_queue.empty()
    )


def wait_until_idle(timeout: float = 30.0) -> None:
    """Wait until queued TTS sentences finish playing."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _speaking_event.is_set() and _text_queue.empty() and _audio_queue.empty():
            time.sleep(0.25)
            if not _speaking_event.is_set() and _text_queue.empty() and _audio_queue.empty():
                return
        time.sleep(0.1)


def _current_generation() -> int:
    with _gen_lock:
        return _generation


_kokoro_proc: "subprocess.Popen | None" = None
_kokoro_lock = threading.Lock()


def _start_kokoro_server():
    global _kokoro_proc
    _kokoro_proc = subprocess.Popen(
        [sys.executable, "-m", "memphys.voice._kokoro_worker", "--serve"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    _read_exact(_kokoro_proc.stdout, 4)  # wait for the model-loaded ready frame


def _read_exact(stream, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            raise EOFError("kokoro worker closed")
        buf += chunk
    return buf


def _kokoro_synthesize(text: str) -> bytes:
    """Free local voice. Keeps one Kokoro worker process alive so the model is
    loaded once instead of on every sentence (~20s cold start each time)."""
    import json
    import struct

    with _kokoro_lock:
        for attempt in range(2):
            try:
                if _kokoro_proc is None or _kokoro_proc.poll() is not None:
                    _start_kokoro_server()
                _kokoro_proc.stdin.write((json.dumps(text) + "\n").encode("utf-8"))
                _kokoro_proc.stdin.flush()
                (length,) = struct.unpack("<I", _read_exact(_kokoro_proc.stdout, 4))
                return _read_exact(_kokoro_proc.stdout, length) if length else b""
            except Exception:
                try:
                    _kokoro_proc.kill()
                except Exception:
                    pass
        return b""


def _stop_kokoro_server():
    if _kokoro_proc is not None and _kokoro_proc.poll() is None:
        try:
            _kokoro_proc.stdin.close()
            _kokoro_proc.wait(timeout=2)
        except Exception:
            _kokoro_proc.kill()


def _synth_worker():
    while not _shutdown_event.is_set():
        try:
            gen, text = _text_queue.get(timeout=0.2)
        except queue.Empty:
            continue
        if gen != _current_generation():
            continue
        _synthesizing_event.set()
        try:
            if _client is None:
                raise RuntimeError("ElevenLabs disabled; using free local Kokoro voice")
            audio_chunks = _client.text_to_speech.convert(
                voice_id=config.elevenlabs_voice_id,
                text=text,
                model_id=config.elevenlabs_model_id,
                output_format="pcm_24000",
            )
            audio_bytes = b"".join(audio_chunks)
        except Exception:
            audio_bytes = _kokoro_synthesize(text)
        finally:
            _synthesizing_event.clear()
        if gen == _current_generation():
            _audio_queue.put((gen, audio_bytes))


def _play_worker():
    # Opens/closes a fresh OutputStream per item rather than holding one open
    # for the whole daemon thread's lifetime. Holding it open indefinitely
    # raced with sounddevice's own atexit handler (which tears down PortAudio
    # globally on process exit) — closing the stream from a still-running
    # daemon thread while atexit does the same concurrently corrupted the
    # heap and crashed the interpreter. Reopening per item costs a small
    # amount of latency but is correctness-critical, not optional.
    while not _shutdown_event.is_set():
        try:
            gen, audio_bytes = _audio_queue.get(timeout=0.2)
        except queue.Empty:
            continue
        if gen != _current_generation():
            continue
        _speaking_event.set()
        visualizer_bus.set_state("speaking")
        try:
            with audio_devices.session(), sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16") as stream:
                for i in range(0, len(audio_bytes), BLOCK_BYTES):
                    if gen != _current_generation():
                        break
                    block = audio_bytes[i:i + BLOCK_BYTES]
                    usable_len = (len(block) // 2) * 2
                    if usable_len:
                        samples = np.frombuffer(block[:usable_len], dtype=np.int16)
                        stream.write(samples)
                        visualizer_bus.write_waveform(samples)
        finally:
            _speaking_event.clear()


def _ensure_started():
    global _started, _synth_thread, _play_thread
    with _start_lock:
        if _started:
            return
        _synth_thread = threading.Thread(target=_synth_worker, daemon=True)
        _play_thread = threading.Thread(target=_play_worker, daemon=True)
        _synth_thread.start()
        if config.tts_provider == "kokoro":  # pre-load the free voice so the first reply isn't slow
            threading.Thread(target=lambda: _kokoro_synthesize("."), daemon=True).start()
        _play_thread.start()
        _started = True


def shutdown():
    """Cleanly stop both worker threads. Call this before the process exits —
    see the module docstring for why this isn't optional."""
    _shutdown_event.set()
    _stop_kokoro_server()
    for t in (_synth_thread, _play_thread):
        if t is not None:
            t.join(timeout=2)


def enqueue(text: str):
    """Queue a sentence to be synthesized and spoken. Non-blocking."""
    cleaned = speech_clean.clean_for_speech(text)
    if not cleaned:
        return
    _ensure_started()
    _text_queue.put((_current_generation(), cleaned))


def interrupt():
    """Stop current playback and drop everything queued. Safe to call anytime."""
    global _generation
    with _gen_lock:
        _generation += 1
    for q in (_text_queue, _audio_queue):
        try:
            while True:
                q.get_nowait()
        except queue.Empty:
            pass
