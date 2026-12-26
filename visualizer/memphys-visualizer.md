# memphys-visualizer

A clone of [jaredrhod/ai-visualizer](https://github.com/jaredrhod/ai-visualizer) — the
optional "face" for [[memphys/memphys|Memphys]]: a full-screen visualizer that
animates in sync with the assistant's state (idle/listening/thinking/speaking) plus a live
waveform while it talks.

Standalone browser + local Python server, no dependencies. Reads a signal-bus of plain files
(`.voice_state`, `.voice_waveform`, `.voice_loading_pid`) — `ai-visualizer.json`'s `bus_dir`
points it at Memphys's `data/` folder, and `mr_memphys/voice/visualizer_bus.py` writes
those files as Memphys's voice loop runs.

## Run
```
python server.py
```
Opens `http://127.0.0.1:8790/faces/board/` (or whichever face is set in `ai-visualizer.json`).

## Contents
- `ai-visualizer.json` — local config (name, face, port, bus_dir). Untracked/gitignored by
  the upstream repo's own convention so updates never touch it.
- Everything else is the upstream repo, unmodified.
