"""Tool for logging durable events to today's daily note automatically.

Distinct from memory.json (durable facts about the user) and jobs.py
(task-priming): this is the vault's chronological record — what happened,
by date — so the model decides when something is worth logging, rather than
the user having to ask for it. That's the "notes write themselves" idea.
"""

from memphys import daily_note
from memphys.tools.registry import Tool, registry


def log_to_daily_note(args: dict) -> str:
    daily_note.log_entry(args["topic"], args["entry"])
    return f"Logged to today's daily note under '{args['topic']}'."


registry.register(Tool(
    name="log_to_daily_note",
    description=(
        "Log a durable event, decision, or piece of completed work to today's daily note in the "
        "vault — the chronological record of what happened, by date. Use this proactively, without "
        "being asked, when something worth finding later by date happens: a decision made, a task "
        "completed, something learned, a milestone reached. Don't log routine chit-chat or every "
        "message — one short factual entry, not a transcript."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "Short topic/entity label for the Index summary, e.g. 'memphys voice tuning'."},
            "entry": {"type": "string", "description": "One concise factual log line, e.g. 'Switched default TTS voice to Benedict after comparing 8 candidates.'"},
        },
        "required": ["topic", "entry"],
    },
    func=log_to_daily_note,
    safe=True,
))
