"""Speech-to-text seam: give audio bytes, get text back.

Two providers behind the same transcribe(audio_bytes) -> str interface,
selected by config.stt_provider:
  - "deepgram" (default): cloud, paid per use, fast and accurate.
  - "local": faster-whisper running OpenAI's Whisper models on-device —
    free, offline, no API key, but slower and a bit less accurate on a
    laptop CPU. Model loads lazily on first use since it's a real chunk of
    work (downloads ~1GB on first run).

Only module that imports either SDK — swap or add a provider by editing
just this file.
"""

import io
import wave

from memphys.config import config

_deepgram_client = None
_whisper_model = None


def _to_wav(pcm16_bytes: bytes) -> bytes:
    """Wrap raw mono PCM16 samples in a WAV header so the format is self-describing."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(config.sample_rate)
        wf.writeframes(pcm16_bytes)
    return buf.getvalue()


def _transcribe_deepgram(audio_bytes: bytes) -> str:
    global _deepgram_client
    if _deepgram_client is None:
        from deepgram import DeepgramClient
        _deepgram_client = DeepgramClient(api_key=config.deepgram_api_key)

    wav_bytes = _to_wav(audio_bytes)
    kwargs = {"request": wav_bytes, "model": "nova-3", "smart_format": True}
    if config.stt_keyterms:
        kwargs["keyterm"] = list(config.stt_keyterms)
    try:
        response = _deepgram_client.listen.v1.media.transcribe_file(**kwargs)
    except Exception:
        response = _deepgram_client.listen.v1.media.transcribe_file(
            request=wav_bytes,
            model="nova-2",
            smart_format=True,
        )
    return response.results.channels[0].alternatives[0].transcript


def _transcribe_local(audio_bytes: bytes) -> str:
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        _whisper_model = WhisperModel(config.whisper_model_size, device="cpu", compute_type="int8")

    segments, _info = _whisper_model.transcribe(io.BytesIO(_to_wav(audio_bytes)), beam_size=5)
    return "".join(segment.text for segment in segments).strip()


def transcribe(audio_bytes: bytes) -> str:
    if not audio_bytes:
        return ""
    if config.stt_provider == "local":
        return _transcribe_local(audio_bytes)
    return _transcribe_deepgram(audio_bytes)
