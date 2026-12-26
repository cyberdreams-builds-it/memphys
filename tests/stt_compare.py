"""One-off script: run the same synthesized audio through Deepgram and
faster-whisper, compute word error rate against known ground truth for each,
and report which is more accurate on this machine. Not part of the app —
run manually, not imported by anything.
"""

import io
import wave

from elevenlabs.client import ElevenLabs

from memphys.config import config

TEST_SENTENCES = [
    "The quick brown fox jumps over the lazy dog.",
    "Please call me back at three fifteen on Tuesday, October twenty-first.",
    "The mitochondria is the powerhouse of the cell, according to the biology textbook.",
    "Artificial intelligence and machine learning are transforming industries rapidly across the globe.",
    "Benedict recommended we visit ElevenLabs headquarters in San Francisco next Wednesday.",
]


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Standard WER: Levenshtein distance over word tokens, normalized by reference length."""
    ref = reference.lower().strip().rstrip(".,!?").split()
    hyp = hypothesis.lower().strip().rstrip(".,!?").split()

    d = [[0] * (len(hyp) + 1) for _ in range(len(ref) + 1)]
    for i in range(len(ref) + 1):
        d[i][0] = i
    for j in range(len(hyp) + 1):
        d[0][j] = j
    for i in range(1, len(ref) + 1):
        for j in range(1, len(hyp) + 1):
            if ref[i - 1] == hyp[j - 1]:
                d[i][j] = d[i - 1][j - 1]
            else:
                d[i][j] = 1 + min(d[i - 1][j], d[i][j - 1], d[i - 1][j - 1])
    return d[len(ref)][len(hyp)] / max(1, len(ref))


def synthesize_wav(text: str) -> bytes:
    """Real human-like speech via ElevenLabs, used as the shared test audio for both STT engines."""
    client = ElevenLabs(api_key=config.elevenlabs_api_key)
    chunks = client.text_to_speech.convert(
        voice_id=config.elevenlabs_voice_id,
        text=text,
        model_id=config.elevenlabs_model_id,
        output_format="pcm_16000",
    )
    pcm = b"".join(chunks)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm)
    return buf.getvalue()


def transcribe_deepgram(wav_bytes: bytes) -> str:
    from deepgram import DeepgramClient
    client = DeepgramClient(api_key=config.deepgram_api_key)
    response = client.listen.v1.media.transcribe_file(request=wav_bytes, model="nova-2", smart_format=True)
    return response.results.channels[0].alternatives[0].transcript


def transcribe_local(wav_bytes: bytes) -> str:
    from faster_whisper import WhisperModel
    model = WhisperModel(config.whisper_model_size, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(io.BytesIO(wav_bytes), beam_size=5)
    return "".join(s.text for s in segments).strip()


def main():
    print(f"{'Sentence':<12} {'Deepgram WER':<14} {'faster-whisper WER':<20}")
    print("-" * 50)

    deepgram_wers = []
    local_wers = []

    for i, sentence in enumerate(TEST_SENTENCES, 1):
        wav_bytes = synthesize_wav(sentence)

        dg_text = transcribe_deepgram(wav_bytes)
        dg_wer = word_error_rate(sentence, dg_text)
        deepgram_wers.append(dg_wer)

        local_text = transcribe_local(wav_bytes)
        local_wer = word_error_rate(sentence, local_text)
        local_wers.append(local_wer)

        print(f"#{i:<11} {dg_wer:<14.2%} {local_wer:<20.2%}")
        print(f"  reference: {sentence}")
        print(f"  deepgram:  {dg_text}")
        print(f"  local:     {local_text}")
        print()

    print("-" * 50)
    print(f"{'AVERAGE':<12} {sum(deepgram_wers)/len(deepgram_wers):<14.2%} {sum(local_wers)/len(local_wers):<20.2%}")


if __name__ == "__main__":
    main()
