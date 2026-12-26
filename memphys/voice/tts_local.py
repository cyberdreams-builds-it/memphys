"""Kokoro local TTS: free, offline, no API key.

Only module that imports kokoro_onnx. Used as an automatic fallback from
tts.py when ElevenLabs fails (network down, API error, rate limit) — not the
everyday path, so this stays simple (blocking, no pipelining) rather than
matching tts.py's full prefetch pipeline.

_patch_speed_dtype_bug() works around a real bug in kokoro-onnx 0.4.7 (the
latest release as of this writing): for the "input_ids"-style ONNX export —
which is what the model downloaded from the project's own GitHub releases
actually is — Kokoro._create_audio casts the speed input to int32, but the
model's `speed` input is declared float32. onnxruntime rejects it outright
("Unexpected input data type. Actual: tensor(int32), expected: tensor(float)").
Confirmed by reading the installed package source directly, not guessing.
The patch is the exact same method with that one dtype corrected.
"""

import numpy as np
from kokoro_onnx import Kokoro

from memphys.config import config

_kokoro = None
_patched = False


def _patch_speed_dtype_bug():
    global _patched
    if _patched:
        return

    def _create_audio(self, phonemes, voice, speed):
        from kokoro_onnx.config import MAX_PHONEME_LENGTH

        if len(phonemes) > MAX_PHONEME_LENGTH:
            phonemes = phonemes[:MAX_PHONEME_LENGTH]
        tokens = np.array(self.tokenizer.tokenize(phonemes), dtype=np.int64)
        voice_style = voice[len(tokens)]
        tokens = [[0, *tokens, 0]]
        if "input_ids" in [i.name for i in self.sess.get_inputs()]:
            inputs = {
                "input_ids": tokens,
                "style": np.array(voice_style, dtype=np.float32),
                "speed": np.array([speed], dtype=np.float32),  # was np.int32 — the bug
            }
        else:
            inputs = {
                "tokens": tokens,
                "style": voice_style,
                "speed": np.ones(1, dtype=np.float32) * speed,
            }
        audio = self.sess.run(None, inputs)[0]
        from kokoro_onnx.config import SAMPLE_RATE
        return audio, SAMPLE_RATE

    Kokoro._create_audio = _create_audio
    _patched = True


def _get_kokoro() -> Kokoro:
    global _kokoro
    if _kokoro is None:
        _patch_speed_dtype_bug()
        _kokoro = Kokoro(config.kokoro_model_path, config.kokoro_voices_path)
    return _kokoro


def synthesize(text: str) -> tuple[bytes, int]:
    """Return (int16 PCM bytes, sample_rate) for the given text."""
    kokoro = _get_kokoro()
    samples, sample_rate = kokoro.create(text, voice=config.kokoro_voice, speed=1.0, lang="en-us")
    int16_samples = np.clip(samples * 32767, -32768, 32767).astype(np.int16)
    return int16_samples.tobytes(), sample_rate
