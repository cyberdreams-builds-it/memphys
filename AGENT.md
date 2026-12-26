# Memphys — Agent Spec

**Name:** Memphys
**Purpose:** A personal AI assistant for task tracking, Obsidian vault Q&A, and web research.
**Personality:** Playful and witty — casual, a bit of personality, comfortable but not annoying.
**Stack:** Python, Anthropic SDK (claude-sonnet-5)
**Voice:** Deepgram (STT) + ElevenLabs (TTS), added in Tier 3
**Audience:** Just the user for now; built with small-team use in mind later.
**Hosting:** Laptop-first; heartbeat loop designed to relocate to an always-on host later without a rewrite.

## Confirmation Gate (never without asking) — Tier 6
- Spend money or initiate any purchase
- Delete or permanently modify data
- Change settings or configuration on any service

## First Three Tools — Tier 2
1. `task_list` / `task_add` / `task_complete` — manage a local task store
2. `vault_search` — search the Obsidian vault at `C:\SecondBrainVault`
3. `web_search` — web research / quick lookups

## Proactive Behavior — Tier 5
Quiet by default. Earns interruptions, doesn't assume them. Respects quiet hours. Holds notices
if the interface is closed and shows a catch-up summary on return. Survives restarts without
losing the schedule or refiring everything.

## Build Discipline
Six tiers, each independently runnable and verified before the next begins:
1. Brain (text loop) → 2. Hands (tools) → 3. Ears/mouth (voice) → 4. Memory (durable facts) →
5. Heartbeat (proactive) → 6. Rails (safety, confirmation, config)

All six are built and verified — see [[memphys]] for current status and what each tier
covers. Wake-word/open-mic voice input is deliberately deferred until after this baseline,
per the build guide.

See the plan file this was built from for full tier-by-tier detail:
`C:\Users\isaac\.claude\plans\build-your-own-glowing-bentley.md`
