"""Loads environment secrets and config.yaml. The only place either is read from."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")


class Config:
    def __init__(self):
        with open(PROJECT_ROOT / "config.yaml", encoding="utf-8") as f:
            self._data = yaml.safe_load(f)

        self.anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY")
        self.deepgram_api_key = os.environ.get("DEEPGRAM_API_KEY")
        self.elevenlabs_api_key = os.environ.get("ELEVENLABS_API_KEY")
        self.tavily_api_key = os.environ.get("TAVILY_API_KEY")
        self.openrouter_api_key = os.environ.get("OPENROUTER_API_KEY")
        self.vault_path = Path(
            os.environ.get("VAULT_PATH")
            or self._data.get("vault_path")
            or (PROJECT_ROOT / "vault")
        )

        self.provider = self._data.get("provider", "anthropic")  # "anthropic" or "openrouter"
        self.openrouter_model = self._data.get("openrouter_model", "openrouter/free")
        self.openrouter_fallbacks = self._data.get("openrouter_fallbacks", [])
        self.tts_provider = self._data.get("tts_provider", "elevenlabs")  # "elevenlabs" or "kokoro" (free, local)

        self.model = self._data["model"]
        self.max_tokens = self._data["max_tokens"]

        system_prompt_path = PROJECT_ROOT / self._data["system_prompt_path"]
        self.system_prompt = system_prompt_path.read_text(encoding="utf-8")

        self.elevenlabs_voice_id = self._data.get("elevenlabs_voice_id")
        self.elevenlabs_model_id = self._data.get("elevenlabs_model_id", "eleven_turbo_v2_5")
        self.sample_rate = self._data.get("sample_rate", 16000)

        self.stt_provider = self._data.get("stt_provider", "deepgram")  # "deepgram" or "local"
        self.stt_keyterms = self._data.get("stt_keyterms", [])
        self.whisper_model_size = self._data.get("whisper_model_size", "base.en")

        self.kokoro_model_path = self._data.get("kokoro_model_path")
        self.kokoro_voices_path = self._data.get("kokoro_voices_path")
        self.kokoro_voice = self._data.get("kokoro_voice", "bm_george")

        self.heartbeat_poll_seconds = self._data.get("heartbeat_poll_seconds", 10)
        self.quiet_hours_start = self._data.get("quiet_hours_start")
        self.quiet_hours_end = self._data.get("quiet_hours_end")
        self.checks_config = self._data.get("checks", {})

        self.wake_word_model_path = self._data.get("wake_word_model_path")
        self.wake_word_threshold = self._data.get("wake_word_threshold", 0.8)


config = Config()
