"""Recurring-task registry: named jobs, each pointing at vault notes to
preload before doing that kind of task.

Inspired by ai-memory-vault's "Jobs" concept — before writing a marketing
email, prime on copywriting/campaign notes; before doing X, read Y — but
implemented as tools rather than automatic middleware, so the model decides
when a job applies instead of brittle keyword-matching on the user's phrasing.
"""

import json
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "jobs.json"
from memphys.config import config

VAULT_ROOT = config.vault_path


def load() -> dict:
    if not DATA_PATH.exists():
        return {}
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def save(jobs: dict):
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(jobs, indent=2), encoding="utf-8")


def define_job(name: str, description: str, notes: list[str]):
    jobs = load()
    jobs[name] = {"description": description, "notes": notes}
    save(jobs)


def read_job_notes(name: str) -> str:
    """Return the concatenated contents of a job's primed notes, or an error string."""
    jobs = load()
    job = jobs.get(name)
    if job is None:
        return f"No job named '{name}'. Use list_jobs to see what's defined."

    sections = []
    for rel_path in job["notes"]:
        path = VAULT_ROOT / rel_path
        if not path.exists():
            sections.append(f"--- {rel_path} (not found) ---")
            continue
        sections.append(f"--- {rel_path} ---\n{path.read_text(encoding='utf-8', errors='ignore')}")
    return "\n\n".join(sections) if sections else "This job has no notes to prime."
