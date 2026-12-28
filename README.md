# Memphys — Hands-Free Multimodal AI Voice Assistant for Windows

**Memphys** is a local-first, hands-free desktop AI assistant built for Windows with an animated 3D golden Face visualizer, multimodal screen/camera vision, full laptop & browser automation, persistent cross-session memory, and a multi-layered safety architecture.

---

## Architecture

```mermaid
flowchart LR
    Mic["Microphone (Wake Word + Silero Neural VAD v6)"] --> STT["Deepgram Nova-3 STT (with Keyterm Boosting)"]
    STT --> Brain["LLM Brain (OpenRouter / Anthropic Seam)"]
    Brain <--> Memory["Cross-Session Memory (Facts + Session Digests + Keyword Search)"]
    Brain <--> Tools["54 Tools (Files, Vision, Browser, System, Vault, Calendar, Web)"]
    Tools --> Gate["Tier 2 Spoken Confirmation Gate & Layer 0 Hard Blocklists"]
    Brain --> Clean["Voice-First Speech Normalizer"]
    Clean --> TTS["ElevenLabs Flash TTS (with Persistent Kokoro ONNX Fallback)"]
    TTS --> Speaker["Speakers / Bluetooth (Live Device Refresh)"]
    TTS --> Bus["Signal Bus (.voice_state / .voice_waveform)"]
    Bus --> Face["Living 3D Memphys Face (127.0.0.1:8790 App Window)"]
```

---

## Key Capabilities

### 1. Real-Time Hands-Free Voice Pipeline
- **Offline Wake Word & Neural End-of-Speech Detection:** Uses `ViolaWake` (`ONNX`) for local wake-word detection and **Silero VAD v6** (`onnxruntime`) with adaptive pause tolerance (`1.15s` on short replies, `1.50s` on longer multi-sentence thoughts, up to 3 minutes per turn) plus an 8–20s follow-up conversation window and instant barge-in interruption.
- **Speech-to-Text:** Deepgram `nova-3` with configurable keyterm boosting (`stt_keyterms` in `config.yaml`) and automatic `faster-whisper` local fallback option.
- **Natural Spoken TTS:** ElevenLabs `eleven_flash_v2_5` with a deterministic speech normalizer (`speech_clean.py`) that strips Markdown, expands times/dates/currencies into spoken English, and falls back seamlessly to a persistent local **Kokoro ONNX** voice worker offline.
- **Dynamic Audio Device Switching:** Automatically refreshes PortAudio when Bluetooth headphones are connected or disconnected mid-session.

### 2. Living 3D Memphys Face & Unified Launcher
- **Single-Icon Lifecycle (`launch_memphys.pyw`):** Launches the voice engine, local visualizer server, startup assembly animation (`intro.mp4`), and standalone Chromium `--app` Face window bound to a **Windows Job Object (`KILL_ON_JOB_CLOSE`)** — closing the window (or saying *"Shut yourself down"*) cleanly terminates every process with zero background leftovers.
- **60fps Living 3D Face (`visualizer/faces/memphys/`):** Separated 3D brushed-gold crest and eye layers with organic blinking, 3D gaze parallax, attentive listening state, orbital thinking halo, and a 60-band voice-synchronized golden harmonic waveform.

### 3. Multimodal Vision, Full Laptop & Browser Control (54 Tools)
- **Screen & Camera Vision ("Eyes"):** `look_at_screen` and `look_through_camera` feed live visual snapshots directly into multimodal Vision-Language models (`nvidia/nemotron-3.5-super-vl:free` with `particle-ai/particle-1:free` fallback).
- **Files & Documents:** Search, list, create, open, move, copy, and read files anywhere on Windows — including `.pdf` (`pypdf`) and `.docx` documents.
- **Web & Browser Interaction:** Live web search (Tavily), SSRF-protected webpage reading (`read_webpage`), opening URLs in Chrome/Edge/Brave/Firefox, inspecting/scrolling open browser tabs, and gated clicking/typing.
- **System & Productivity:** Live clock, battery, RAM, disk space, open window management, clipboard, volume/media controls, PowerShell execution, Obsidian vault integration, Google Calendar, tasks, and proactive heartbeat checks.

### 4. Multi-Layer Security Model
- **Layer 0 (Hard Off-Limits in Code):** Unconditionally blocks reading/writing secrets (`.env`, SSH keys, browser password stores), blocks modifying Windows OS directories (`C:\Windows`, `Program Files`), blocks SSRF to local/LAN IPs, blocks typing into password fields, blocks obfuscated/exfiltration PowerShell commands, and forces all deletes to the **Windows Recycle Bin** (`SHFileOperationW`).
- **Tier 1 (`safe=True`):** Read-only and non-destructive tools execute seamlessly with zero friction.
- **Tier 2 (`safe=False` — Fail-Closed Spoken Confirmation Gate):** Modifying files, trashing items, running PowerShell, launching executables, or clicking/submitting in the browser requires an explicit spoken `"yes"` every single time (silence or ambiguity defaults to declined).
- **Exfiltration & Loopback Guards:** Outbound web calls after reading local private data in the same turn automatically require confirmation, and `127.0.0.1:8790` rejects cross-origin requests (`403`).

### 5. Persistent Cross-Session Memory
- **Automatic Background Consolidation:** Summarizes completed sessions into `data/session_summaries.json` and extracts deduplicated durable facts into `data/memory.json` on a background thread (zero startup lag).
- **Deep Recall:** Multi-keyword scored transcript search (`search_transcripts`) returning full back-and-forth exchanges across all past sessions.

---

## Quick Start

1. **Clone and create a virtual environment (Python 3.11+ on Windows):**
   ```powershell
   git clone https://github.com/cyberdreams-builds-it/memphys.git
   cd memphys
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. **Configure environment secrets:**
   Copy `.env.example` to `.env` and add your API keys (`OPENROUTER_API_KEY`, `DEEPGRAM_API_KEY`, `ELEVENLABS_API_KEY`, `TAVILY_API_KEY`, and optionally `VAULT_PATH`).
3. **Add voice models (optional for wake-word & local TTS fallback):**
   Place your `ViolaWake` `.onnx` model and/or Kokoro ONNX files in `models/` as configured in `config.yaml`.
4. **Launch Memphys:**
   ```powershell
   .venv\Scripts\pythonw.exe launch_memphys.pyw
   ```
   *(Or run `.venv\Scripts\python.exe -m memphys.main` for typed console mode.)*

---

## Attribution & License

- The `visualizer/` framework (`server.py`, `core.js`, and base faces) is adapted from **ai-visualizer** by Jared Rhodenizer under the **GNU Affero General Public License v3.0 (AGPL-3.0-or-later)** — see [visualizer/LICENSE](visualizer/LICENSE).

---

Made by Isaac Peter.
