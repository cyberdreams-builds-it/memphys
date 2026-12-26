"""Wake-word listening and neural VAD speech capture.

Uses ViolaWake for offline wake-word detection ("Memphys") and Silero VAD v6
(via onnxruntime, bundled with faster_whisper) for accurate end-of-speech
detection that ignores laptop fan / ambient room noise.
"""

from collections import deque
from pathlib import Path
import queue
import time

import keyboard
import numpy as np
import sounddevice as sd
from violawake import VADEngine, WakeDetector

from memphys.config import config
from memphys.voice import audio_devices

# Adaptive end-of-speech pause: gives enough breathing room to express full
# multi-sentence thoughts without getting cut off on a comma/breath pause.
SILENCE_SHORT_S = 1.15       # pause after short utterances (<3s of speech)
SILENCE_LONG_S = 1.50        # pause once you're in a longer thought (>=3s of speech)
LONG_THOUGHT_S = 3.0
MAX_COMMAND_S = 180.0        # up to 3 minutes of continuous speaking per turn
MIN_VOICED_FRAMES = 6        # ignore <200ms clicks/breaths so they don't falsely end a turn

# Silero v6 runs on 512-sample windows at 16kHz (32ms) with 64-sample context.
# Room noise on this mic measures ~0.002-0.23; 0.45/0.32 catches softer/leaning-back speech cleanly.
VAD_FRAME_SAMPLES = 512
VAD_FRAME_MS = VAD_FRAME_SAMPLES * 1000 / 16000  # 32.0 ms
SPEECH_START_PROB = 0.45
SPEECH_CONT_PROB = 0.32

# WakeDetector.detect() expects 16kHz mono int16 frames in 20ms blocks (320 samples).
WAKE_FRAME_MS = 20
WAKE_FRAME_SAMPLES = int(16000 * WAKE_FRAME_MS / 1000)

_silero_sess = None
_silero_checked = False


def _get_silero_session():
    """Load Silero VAD v6 ONNX session once (bundled in faster_whisper/assets)."""
    global _silero_sess, _silero_checked
    if _silero_checked:
        return _silero_sess
    _silero_checked = True
    try:
        import faster_whisper
        import onnxruntime as ort

        model_path = Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx"
        if model_path.exists():
            _silero_sess = ort.InferenceSession(
                str(model_path), providers=["CPUExecutionProvider"]
            )
    except Exception:
        _silero_sess = None
    return _silero_sess


class _SileroState:
    """Per-utterance recurrent state for Silero VAD v6."""

    def __init__(self, sess):
        self.sess = sess
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.ctx = np.zeros((1, 64), dtype=np.float32)

    def prob(self, pcm16_bytes: bytes) -> float:
        samples = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        if len(samples) != VAD_FRAME_SAMPLES:
            padded = np.zeros(VAD_FRAME_SAMPLES, dtype=np.float32)
            n = min(len(samples), VAD_FRAME_SAMPLES)
            padded[:n] = samples[:n]
            samples = padded
        chunk = samples.reshape(1, VAD_FRAME_SAMPLES)
        inp = np.concatenate([self.ctx, chunk], axis=1)
        self.ctx = chunk[:, -64:]
        out_p, self.h, self.c = self.sess.run(
            None, {"input": inp, "h": self.h, "c": self.c}
        )
        return float(out_p[0])


def listen_for_wake_word(is_speaking_fn) -> None:
    """Block until the wake word is heard."""
    if not config.wake_word_model_path:
        raise RuntimeError(
            "wake_word_model_path isn't set in config.yaml — train \"Memphys\" at "
            "violawake.com, download the .onnx file, and point config.yaml at it."
        )

    frame_queue: "queue.Queue[bytes]" = queue.Queue()

    def callback(indata, frame_count, time_info, status):
        frame_queue.put(bytes(indata))

    with WakeDetector(model=config.wake_word_model_path, threshold=config.wake_word_threshold) as detector:
        with audio_devices.session(), sd.InputStream(
            samplerate=16000, channels=1, dtype="int16",
            blocksize=WAKE_FRAME_SAMPLES, callback=callback,
        ):
            while True:
                chunk = frame_queue.get()
                if detector.detect(chunk, is_playing=is_speaking_fn()):
                    return


def wait_or_interrupt(is_busy_fn, is_speaking_fn, on_interrupt) -> bool:
    """Wait while Memphys is speaking, but allow instant barge-in.

    Returns True if the user interrupted (by tapping Space, or saying the wake
    word when TTS isn't actively playing), or False if Memphys finished normally.
    """
    if not config.wake_word_model_path:
        while is_busy_fn():
            if keyboard.is_pressed("space"):
                on_interrupt()
                return True
            time.sleep(0.05)
        return False

    frame_queue: "queue.Queue[bytes]" = queue.Queue()

    def callback(indata, frame_count, time_info, status):
        frame_queue.put(bytes(indata))

    with WakeDetector(model=config.wake_word_model_path, threshold=config.wake_word_threshold) as detector:
        with audio_devices.session(), sd.InputStream(
            samplerate=16000, channels=1, dtype="int16",
            blocksize=WAKE_FRAME_SAMPLES, callback=callback,
        ):
            idle_since = None
            while True:
                if keyboard.is_pressed("space"):
                    on_interrupt()
                    return True
                try:
                    chunk = frame_queue.get(timeout=0.05)
                except queue.Empty:
                    chunk = None
                if chunk and detector.detect(chunk, is_playing=is_speaking_fn()):
                    on_interrupt()
                    return True
                if is_busy_fn():
                    idle_since = None
                else:
                    if idle_since is None:
                        idle_since = time.monotonic()
                    elif time.monotonic() - idle_since >= 0.25:
                        return False


def record_until_silence(no_speech_timeout_s: float | None = None) -> bytes:
    """Record user speech until a natural end-of-thought pause (or Space tap).

    Uses Silero neural VAD v6 with adaptive pause tolerance (1.15s on short
    phrases, 1.50s on longer multi-sentence thoughts, up to 3 minutes per turn)
    so you can express complete ideas without getting cut off mid-thought.
    """
    sess = _get_silero_session()
    silero = _SileroState(sess) if sess is not None else None
    fallback_vad = VADEngine(backend="auto") if silero is None else None

    short_silence_frames = max(1, int(round(SILENCE_SHORT_S * 1000 / VAD_FRAME_MS)))
    long_silence_frames = max(1, int(round(SILENCE_LONG_S * 1000 / VAD_FRAME_MS)))
    long_thought_frames = int(round(LONG_THOUGHT_S * 1000 / VAD_FRAME_MS))
    max_frames = int(round(MAX_COMMAND_S * 1000 / VAD_FRAME_MS))
    no_speech_frames = (
        int(round(no_speech_timeout_s * 1000 / VAD_FRAME_MS))
        if no_speech_timeout_s
        else None
    )

    pre_roll: "deque[bytes]" = deque(maxlen=12)  # ~384ms pre-roll before speech starts
    frames: list[bytes] = []
    silence_streak = 0
    voiced_frames = 0
    started_speaking = False
    idle_frames = 0

    frame_queue: "queue.Queue[bytes]" = queue.Queue()

    def callback(indata, frame_count, time_info, status):
        frame_queue.put(bytes(indata))

    try:
        with audio_devices.session(), sd.InputStream(
            samplerate=config.sample_rate, channels=1, dtype="int16",
            blocksize=VAD_FRAME_SAMPLES, callback=callback,
        ):
            for _ in range(max_frames):
                frame = frame_queue.get()
                if silero is not None:
                    p = silero.prob(frame)
                    thresh = SPEECH_CONT_PROB if started_speaking else SPEECH_START_PROB
                    speaking = p >= thresh
                else:
                    speaking = fallback_vad.is_speech(frame, threshold=0.75)

                if speaking:
                    if not started_speaking:
                        started_speaking = True
                        frames.extend(pre_roll)
                        pre_roll.clear()
                    frames.append(frame)
                    voiced_frames += 1
                    silence_streak = 0
                elif started_speaking:
                    frames.append(frame)
                    silence_streak += 1
                    # If it was just a tiny <200ms blip/cough/click followed by 0.4s quiet,
                    # discard it and keep waiting for the user's real speech instead of aborting!
                    if voiced_frames < MIN_VOICED_FRAMES and silence_streak >= 12:
                        frames.clear()
                        started_speaking = False
                        voiced_frames = 0
                        silence_streak = 0
                        continue
                    needed = (
                        long_silence_frames
                        if voiced_frames >= long_thought_frames
                        else short_silence_frames
                    )
                    if silence_streak >= needed:
                        break
                else:
                    pre_roll.append(frame)
                    idle_frames += 1
                    if no_speech_frames and idle_frames >= no_speech_frames:
                        return b""
    finally:
        if fallback_vad is not None:
            fallback_vad.close()

    return b"".join(frames) if (started_speaking and voiced_frames >= MIN_VOICED_FRAMES) else b""
