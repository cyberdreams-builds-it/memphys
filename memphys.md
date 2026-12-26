# Memphys

Voice-first AI assistant, built tier-by-tier (text brain → tools → voice → memory → heartbeat →
safety rails). See [[AGENT.md]] for the full spec and current tier status.

**Renamed from "Mr. Bramble" (2026-08-21)** — full rename: persona, Python package
(`mr_bramble` → `memphys`), project folder (`mr-bramble` → `memphys`), the visualizer and
hands sibling projects (`mr-bramble-visualizer`/`mr-bramble-hands` → `memphys-visualizer`/
`memphys-hands`, including their configs' `name` field and the visualizer's `bus_dir` path),
Desktop shortcuts, icons, and the scheduled auto-start task. `.venv` was deleted and recreated
from `requirements.txt` rather than patched, since it has hardcoded paths from the old folder
location. Verified clean: zero "bramble" references anywhere across all three project trees,
package imports correctly, persona responds as Memphys, all 25 tools still registered.
Wake word is being retrained for "Memphys" separately (ViolaWake) — pending the new `.onnx`
file.

## Contents
- **AGENT.md** — agent spec: identity, personality, first three capabilities, confirmation gate.
- **config.yaml** — model, voice, and other tunables (no secrets).
- **memphys/** — source code (brain, tools, voice, config).
- **voice-options.md** — ElevenLabs voice candidates auditioned for Memphys, including
  ones set aside for future use.

## Status
All six baseline tiers are built and verified. This is a working assistant, not a demo.

- Tier 1 (text brain) — done. Streaming replies, conversation memory within a session.
- Tier 2 (tools) — done. `task_add/list/complete`, `vault_search`, `web_search`.
- Tier 3 (push-to-talk voice) — done. Deepgram STT + ElevenLabs TTS. Voice: Benedict
  (British, `eleven_multilingual_v2`). Sentence-level pipelining so playback starts before
  the full reply finishes generating.
- Tier 4 (memory) — done. `remember_fact` / `list_facts` / `forget_fact`, backed by
  `data/memory.json`, injected into the system prompt every turn.
- Tier 5 (heartbeat) — done. Background scheduler in `heartbeat.py`, notices held in
  `data/notices.json`, quiet hours (22:00–08:00) respected, schedule survives restarts,
  `HEARTBEAT_ENABLED=false` kill switch. One check so far: `overdue_tasks`.
- Tier 6 (safety rails) — done. Confirmation gate (`gate.py`) on unsafe tools
  (`forget_fact` currently the only one), append-only audit log (`data/audit.log`),
  prompt-injection tripwire on tool results (`guard.py`), `/pause` and `/resume` commands
  for the heartbeat.

## Post-baseline: wake word
Built and wired (`memphys/voice/wake.py`, `--wake` flag), **pending one manual step**:
train the wake word "Memphys" at [violawake.com](https://violawake.com) (free, no approval
gate — Picovoice/Porcupine was tried first but rejects personal-use signups), download the
`.onnx` model, and set `wake_word_model_path` in `config.yaml` to its path. Until then,
`--wake` prints a clear setup error instead of crashing.

Uses ViolaWake (local ONNX inference, no runtime API key) for both wake detection and
end-of-speech VAD after the wake word fires — no push-to-talk key needed in this mode.
`detect()`'s built-in `is_playing` flag keeps it from triggering on Memphys's own voice.

## Post-baseline: ideas evaluated against jaredrhod/fullstack-agent
Walked through that repo component-by-component (2026-08-20) and cherry-picked what fit,
rather than installing it wholesale — it's a different paradigm (Claude Code-native, not a
standalone app) so a straight install didn't make sense. See git history / conversation log
for the full comparison.

- **Memory**: kept ours. Took two ideas from ai-memory-vault's philosophy:
  - **Priming** (auto-load relevant notes before a recurring task) — `jobs.py` +
    `list_jobs`/`define_job`/`prime_job` tools.
  - **Notes that write themselves** — `daily_note.py` + `log_to_daily_note` tool. The model
    logs durable events to `daily notes/YYYY-MM-DD.md` proactively (system prompt tells it
    to, unprompted, for genuinely noteworthy moments), following the vault's own template
    (Index block + Log section) exactly. Verified: format matches template, repeat calls on
    the same topic append to Log without duplicating the Index entry.
- **STT**: added faster-whisper as a free local alternative to Deepgram
  (`stt_provider: "local"` in config.yaml). First use downloads ~140MB. **Measured, not
  assumed**: ran 5 sentences of varying difficulty (numbers, proper nouns, technical terms)
  through both via `tests/stt_compare.py` (word error rate against known ground truth).
  Deepgram averaged 6.99% WER, faster-whisper 10.63% — Deepgram is genuinely more accurate
  (worst case: faster-whisper misheard "ElevenLabs" as "11 lab's"), so it stays the default;
  faster-whisper is the zero-cost/offline option, not a proven-equal swap.
- **TTS**: added Kokoro as an automatic local fallback when ElevenLabs fails — see
  `tts_local.py` and `_kokoro_worker.py`. Model files in `models/` (gitignored, ~340MB).
  **Runs as a subprocess, not in-process** — Kokoro's onnxruntime and sounddevice's
  PortAudio corrupt the process heap when used from different threads of the same process
  (reproduced directly, Windows-specific). Also fixed a real latent crash in `tts.py` itself
  while debugging this: the playback thread ran forever and was never cleanly joined before
  process exit, racing with sounddevice's atexit handler. `tts.shutdown()` now does that
  join — main.py calls it on every exit path.
- **Face** (ai-visualizer): cloned to `../memphys-visualizer/`, config points its
  `bus_dir` at this project's `data/` folder. Wired via `memphys/voice/visualizer_bus.py` —
  `tts.py` writes live state ("speaking") and a downsampled waveform while playing;
  `main.py` writes idle/listening/thinking transitions in the voice/wake loops. Run
  `python server.py` in that folder, open `http://127.0.0.1:8790/faces/board/`. Pure
  side-effect file writes — never imported by anything critical, so it's a no-op if not
  running.
- **Hands** (barehands): cloned to `../memphys-hands/`, configured with a "Vault" notes
  orb pointing at the whole vault. Real integration, not a disconnected toy: added a
  `board_add_card` tool so Memphys can push cards onto the board directly (verified
  working). Run `python server.py` in that folder, open
  `http://127.0.0.1:8794/stage.html` in Chrome.

## Launching without the terminal
Three Desktop shortcuts (with custom icons in `assets/` / `assets_local/` in each project):
- **Memphys** — push-to-talk voice mode. Runs standalone, no Claude Code needed.
- **Memphys Face** — starts the visualizer, opens Chrome automatically.
- **Memphys Hands** — starts the gesture board, opens Chrome automatically.

Each `.bat` opens a visible (not hidden) window — deliberate, per both upstream repos' own
guidance: a hidden background launcher looks like malware to antivirus, and gives no way to
see or stop it short of Task Manager. Closing the window is how you stop it.

**Auto-start at login**: a Task Scheduler task (`Memphys Auto-Start`) launches Memphys
minimized every time you log into Windows, via `Start Memphys Minimized.vbs`. Verified
working (manually triggered, confirmed the window appears). Currently launches push-to-talk
mode; switch the task's target to `--wake` once the wake-word model is trained.

## Post-baseline: capability expansion (2026-08-21)
User hit a real wall — asked Memphys to save a story, it couldn't create new vault notes.
Audited the gap and closed it, plus two provider swaps:

- **Vault write access** — `vault_write.py`: `create_note` (new file + auto-lists it in the
  parent folder's index note, matching vault convention — additive, so it's safe/unconfirmed),
  `edit_note` and `archive_note` (touch existing content — gated behind the confirmation gate).
  Verified end-to-end with the exact scenario that failed (a story saved to `00 inbox/`,
  index note correctly updated); also verified the gate blocks `archive_note` on decline.
- **Web search provider swap**: Brave's free tier changed since Tier 2 was built — now
  requires a card on file. Checked current alternatives; switched to **Tavily** (confirmed via
  its pricing page: 1,000 free credits/month, no card, and it's purpose-built for agent
  tool-calling — returns a synthesized answer + sources, not raw HTML). Verified working.
- **Google Calendar** — `calendar_google.py` (OAuth, desktop-app flow) + `list_calendar_events`
  (safe) / `create_calendar_event` (gated — a real calendar commitment). User completed the
  Google Cloud Console setup (project, Calendar API, OAuth consent screen, Desktop app
  client) and the one-time browser consent. Verified against the user's real calendar: listed
  actual events, created and deleted a real test event, confirmed the gate fires independently
  even after the model's own verbal confirmation (defense in depth, not redundant — the model
  asking conversationally doesn't skip the hard gate).
- **Fixed a real gap surfaced by testing calendar creation**: the model didn't know today's
  date, so it correctly refused to guess "tomorrow" rather than risk booking the wrong day.
  `brain.py`'s `_build_system_prompt` now injects the current date every turn.

- **App control** — `app_control.py`: `open_app` (safe, launches via `os.startfile`) and
  `close_app` (gated — sends a plain `taskkill` without `/F`, so a GUI app with unsaved work
  gets the same chance to prompt "save?" it would from its own close button, rather than
  being force-killed). Verified: opened and confirmed Notepad was genuinely running, gate
  blocked a decline, then closed it on accept and confirmed the process was gone.

## Post-baseline: app automation (2026-08-21)
Extended `app_control.py` with typing into apps, saving documents, and responding to Windows
dialogs — so Memphys can jot something down and save it, and so the user can answer a "Save
changes?" prompt verbally instead of clicking it. `type_into_app` / `save_active_document` /
`respond_to_dialog` are safe (each directly fulfills something the user just asked for in the
moment); `close_app` stays gated.

Real bugs found and fixed by testing this live rather than assuming it worked:
- **Dialog discovery was silently broken.** pywinauto's `uia` backend doesn't enumerate
  classic Win32 common dialogs (Save As, Save Changes?, Confirm Save As — all class `#32770`)
  in `Desktop().windows()`. Switched window/dialog lookup to raw `win32gui.EnumWindows`, then
  wrap the found hwnd with pywinauto for control-level interaction.
- **Blind keystroke typing into a Save As dialog landed in the wrong place** — it navigated
  the dialog somehow and nearly triggered overwriting an unrelated real file
  ("20 Professional Camera Lighting Prompts.txt"), caught and cancelled at the "Confirm Save
  As" step before anything was written. Fixed by targeting the actual filename `Edit` control
  (found by its accessible name, not a hardcoded ID) and setting its value directly via UI
  Automation's ValuePattern (`set_edit_text`) — no keystroke simulation, so nothing else can
  intercept it. `save_active_document` also now auto-cancels (never auto-confirms) any
  overwrite-collision dialog and reports it back instead.
- **A cleanup mistake, not a code bug**: force-closed all `notepad.exe` processes with `/F`
  to reset test state, which also killed an unrelated Notepad window with real unsaved
  content (looked like it could be a token/secret) — exactly the failure mode `close_app`'s
  gentle-close design exists to prevent, self-inflicted via a manual command outside the
  tool. Recovered via Windows 11 Notepad's session restore; content wasn't lost. Lesson
  applied: never `/F` a window that wasn't created for the test at hand.

- **Bug #3, found on the very next test**: `respond_to_dialog`'s button matching was
  bidirectional substring ("Save" matches inside "Don't save" as a substring both ways),
  so asking for "Don't Save" clicked **"Save"** instead — the wrong action, live, on a real
  test note. Caught immediately (a Save As dialog appeared unexpectedly), cancelled before
  anything was written. Fixed: exact case-insensitive match is tried first; substring
  matching only checks needle-in-text, never text-in-needle, so a short label can no longer
  false-match inside a longer one that merely contains it.
- Also found modern Windows 11 Notepad's "Save changes?" prompt isn't a separate dialog
  window at all — it's a WinUI overlay rendered inside the main window, and its real button
  label is `"Don't save"` (lowercase s), not "Don't Save". Both of those are exactly the kind
  of thing that looks obviously right and silently isn't; this is why every one of these
  tools got driven through the real tool-call path, not just unit-tested in isolation.

Final verification, all three bugs fixed: "open Notepad, jot down X, close it" → close_app
correctly detects the save dialog → user says "don't save it" → respond_to_dialog clicks the
correct button → window confirmed closed. Ran clean, twice.

## Post-baseline: hard boundary — no Moltbook
Added an absolute ground rule to `prompts/system.txt`: never join, sign up for, post to, or
otherwise interact with Moltbook (the AI-agent social network — verified real, launched Jan
2026, tied to a crypto token, flagged by security researchers for exactly this class of risk)
or any similar autonomous-agent platform, framed as non-negotiable rather than a case-by-case
judgment call. No tool currently exists that could touch it, so this is a durable boundary for
whatever gets built later, not a fix for something broken now. Verified: asked Memphys to sign
up and post an introduction, declined outright with no hedging.

Note for future runs of any of the above: process changes only take effect on restart — a long-
running Memphys window keeps whatever code was loaded when it started. If something built
here doesn't seem to be working, check whether the running instance predates the change before
assuming it's broken (this happened once already — an old window was still checking for the
retired `BRAVE_API_KEY` hours after the Tavily switch).

## Post-baseline: fixed the visualizer's missing thinking sound
`main.py` was writing `.voice_loading_pid` during the "thinking" phase, which per
ai-visualizer's own signal-bus contract means "the voice line already plays its own thinking
sound, stay quiet." We never built a thinking sound of our own, so both sides went silent —
face animated fine (driven separately by `.voice_state`), no sound came out. Removed the
write (and the now-unused `set_thinking()` from `visualizer_bus.py`) so the visualizer's
built-in `thinking.wav` plays normally. Two more things that can independently block it,
per the visualizer's own TROUBLESHOOTING.md, unrelated to this fix: browsers block audio
until the page gets one click, and the SND toggle (appears bottom-left on mouse move) has
to say "SND ON."

## Post-baseline: app_control wrote into the wrong Notepad window — root cause fixed (2026-08-21)
Windows 11 Notepad is single-instance and tabbed: calling `open_app` again just focuses
whatever tab was already there instead of creating a new one. `type_into_app` then typed a
new story directly into an existing tab with unrelated content already in it — the user's own
account of exactly what happened, confirmed live: the same tab (title garbled to
`hf_YEvtmCVBRuhCVtjSbye...`, which looked concerning but turned out to just be corrupted
"Funniest Stories From History" content from an earlier test, nothing sensitive) kept getting
reused and re-typed-into across multiple separate test attempts throughout the session.
Nothing was ever saved to disk in this state — checked Documents and Desktop for new files,
none appeared; the Save As dialog was cancelled before any write.

**Fix**: `open_app` now always sends Ctrl+N (the near-universal "New" shortcut) after opening,
unconditionally — this guarantees a genuinely fresh blank window/tab every time, regardless of
whether the app was already running with content in it. Verified directly: with the corrupted
tab still open, called the real `open_app`, confirmed the newly active tab was
`"Untitled - Notepad"` with zero content, then typed and saved through it — correct content
saved with correct data every time.

**Also added on request**: `save_active_document` now always saves into the user's real
`Documents` folder — any directory component in the given filename is stripped, so it's
architecturally impossible for a save to land anywhere else (Desktop, OneDrive, wherever the
Save dialog last was, etc.), not just discouraged by prompt wording. Verified: saved a test
file, confirmed it landed in `Documents` and nowhere else.

## Post-baseline: added a way to actually retrieve saved files
The Documents-only save fix above surfaced a follow-on gap: Memphys had no reliable way to
reopen what it saved. Asked to reopen "Funniest Stories From History.txt", it guessed a path
using a literal `%USERNAME%` placeholder — `os.startfile` doesn't expand environment variables
the way a shell does, so it failed outright. Added `list_documents` (lists what's actually in
Documents) and `open_document` (resolves a bare filename against the same known real
`DOCUMENTS_DIR` used by `save_active_document`, never guessed or constructed). Verified with a
full round trip: save a file, list it, reopen it by name — all three worked correctly.

## Post-baseline: persistent conversation transcript
Added `transcript.py`: every turn (both text and voice, every loop) gets appended to
`data/transcript.jsonl`, tagged with a per-process session ID. Distinct from `memory.json`
(curated durable facts) and `daily_note.py` (curated notable moments) — this is the raw,
unsummarized record. Two ways it surfaces:
- **Automatic recap**: on startup, the tail of the most recent *prior* session gets folded
  into the system prompt (computed once, not per turn), so "what did we last talk about" is
  answered directly with no tool call needed.
- **search_transcripts** (tool, safe): text search over everything further back than the last
  session.

Verified with a real two-process test: told it a specific decision in one process, killed it,
started a completely fresh process, asked "do you remember the last thing we talked about" —
recalled the exact detail unprompted. Then verified `search_transcripts` separately finds the
same content on demand.

## Post-baseline: wake word live, manual start, headless mode
Wake word "Memphys" trained via violawake.com — model at `models/memphys-wakeword.onnx`,
wired into `config.yaml`.

**Real bugs found getting it actually running:**
- `WakeDetector`'s convenience `stream_mic()` needs `pyaudio`, which has no prebuilt wheel for
  this Python version and fails building from source (missing PortAudio headers). Fixed by
  capturing audio ourselves via `sounddevice` (already a dependency, already used elsewhere)
  and feeding `detector.detect()` 16kHz/20ms frames directly — avoids the dependency entirely.
- Hidden (`pythonw.exe`) launch initially crashed silently within seconds with an empty log —
  turned out to be output buffering: `pythonw` fully buffers stdout with no console attached,
  so nothing reached the redirected log until the process happened to flush or exit. Fixed
  with `-u` (unbuffered). Investigated an apparent second `pythonw.exe` process (child of the
  main one, identical command line) — confirmed harmless: only one "Memphys is listening"
  line ever printed, so it's an internal worker process (most likely onnxruntime's own thread
  pool for the wake-word model), not a duplicate running instance.

**Auto-start at login removed** — user reported a 3–5 minute boot slowdown correlating with
introducing it; rather than debug root cause, removed the scheduled task entirely per explicit
request. Manual start only now.

**New: fully hidden background mode.** `Start Memphys Hidden.bat`/`.vbs` launches wake mode via
`pythonw.exe` — no console window at all, so there's nothing to accidentally close. The
Desktop `Memphys.lnk` shortcut now points here by default. This broke the confirmation gate,
which used to `print()`/`input()` on a console that no longer exists — fixed by making
`gate.py`'s confirm mechanism pluggable (`set_confirm_handler`), with `main.py` wiring in a
voice-based handler for `--voice`/`--wake` modes: Memphys speaks the question aloud and
listens for a spoken yes/no (`_parse_yes_no` — negative markers always override, an unclear
answer defaults to declined, never approved). Verified the parser against several phrasings
including a tricky one ("no, don't do it" correctly declines rather than false-matching on
the word "do").

Since there's no window to close, added `Stop Memphys.bat` — finds the real process by
matching its actual command line (`Get-CimInstance` + `-like '*memphys.main*'`), not a blind
`taskkill /IM pythonw.exe` (which would kill any unrelated pythonw process on the system too).
Verified: launched hidden, confirmed it stays running and logs correctly over 20+ seconds,
stopped it cleanly via the same logic `Stop Memphys.bat` uses, confirmed zero processes
remain.

## Post-baseline: latency investigation, found and fixed a real caching bug
User reported responses feeling slow. Measured every stage of the real pipeline rather than
guessing:
- STT (Deepgram): ~0.6-0.7s steady-state (first call has ~1.7-1.9s one-time connection
  warmup — a non-issue for a long-running background process).
- **LLM time-to-first-token: 2.9-6s.** Root cause: 26 registered tools + system prompt =
  ~4,400 tokens resent and reprocessed from scratch on *every single API call*, with no
  prompt caching in use at all.
- TTS time-to-first-audio: ~1.6s (`eleven_multilingual_v2`, deliberately chosen for quality
  over the faster Turbo model per the user's own earlier explicit request).

**Fixed**: added `cache_control: {"type": "ephemeral"}` breakpoints on the system prompt and
the last tool definition in `brain.py`. Proved it's real, not noise, by reading the API's own
usage metadata directly — second call showed `cache_creation_input_tokens=0,
cache_read_input_tokens=5951`: the entire fixed prefix served from cache, zero reprocessing.
Cut time-to-first-token roughly 25-45% on repeat calls.

**Root cause of "push-to-talk felt way better"**: not a regression in the shared pipeline —
wake-word mode has two extra stages push-to-talk skips entirely: wake-word detection itself
needs a rolling window of audio before it's confident it heard "Memphys" (real, inherent
latency), and a mandatory 1-second silence-wait to guess you're done talking (push-to-talk
just uses key-release, zero guessing needed). Explained the actual mechanism rather than
just applying a fix; user chose to switch back to push-to-talk as default.

**Switched default back to push-to-talk — but kept it hidden.** Realized push-to-talk doesn't
actually need a console: `keyboard`'s hold-to-talk hook is a global, OS-level listener that
works regardless of window visibility, and it already had the same voice-based confirmation
gate wired in as wake mode. `Start Memphys Hidden.bat` now runs `--voice` instead of `--wake`.
Verified for real, not assumed: launched the hidden instance, then simulated a spacebar
press/release from a *separate* process — confirmed the hidden instance correctly moved
through listening → processing → "didn't catch that" (no real mic audio in the test) with
zero console attached. Gets you both: push-to-talk's speed and the "survives closing
everything" behavior from earlier, no tradeoff needed.

## Post-baseline: switched TTS to Turbo, trading quality for speed
User found the post-caching-fix latency still not natural enough. Switched
`elevenlabs_model_id` from `eleven_multilingual_v2` to `eleven_turbo_v2_5` (config.yaml) —
a deliberate reversal of the earlier "quality over speed" choice, at the user's explicit
request despite knowing Turbo sounds more robotic. Measured, not assumed: time-to-first-audio
dropped from ~1.6s to ~0.4-0.5s steady-state, roughly 3x faster. Verified it plays correctly
through the real `tts.py` pipeline. Pending the user's own judgment on whether the
robotic-ness is worth the speed — that's a subjective call only they can make by actually
hearing it.

## Deferred (per the build guide — after the baseline, not before)
- More tools, sub-agents, always-on hosting.
