"""Auto-writing daily notes: durable events logged during conversation land
in the vault's daily notes/ folder, following its existing template (Index
block + Log section) — the "notes write themselves" half of ai-memory-vault's
idea that jobs.py's task-priming didn't cover. One short entry per call, not
a full transcript — matches the vault's own rule against logging every
message.
"""

from datetime import date
from pathlib import Path

from memphys.config import config

VAULT_ROOT = config.vault_path
DAILY_NOTES_DIR = VAULT_ROOT / "daily notes"


def _today_path() -> Path:
    return DAILY_NOTES_DIR / f"{date.today().isoformat()}.md"


def _ensure_note_exists(path: Path):
    if path.exists():
        return
    DAILY_NOTES_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {date.today().isoformat()}\n\n## Index\n\n## Log\n", encoding="utf-8")


def log_entry(topic: str, entry: str):
    """Append a log line under today's note, adding `topic` to the Index if it's new."""
    path = _today_path()
    _ensure_note_exists(path)
    text = path.read_text(encoding="utf-8")

    header, _, rest = text.partition("## Index")
    index_body, _, log_body = rest.partition("## Log")

    index_bullets = [line for line in index_body.strip().split("\n") if line.strip()]
    if not any(topic.lower() in b.lower() for b in index_bullets):
        index_bullets.append(f"- {topic}")

    log_lines = [line for line in log_body.strip().split("\n") if line.strip()]
    log_lines.append(f"- {entry}")

    new_text = (
        f"{header}## Index\n" + "\n".join(index_bullets) + "\n\n"
        "## Log\n" + "\n".join(log_lines) + "\n"
    )
    path.write_text(new_text, encoding="utf-8")
