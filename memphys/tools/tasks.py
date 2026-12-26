"""Local task store: add, list, complete. Backed by data/tasks.json."""

import json
import uuid
from pathlib import Path

from memphys.tools.registry import Tool, registry

DATA_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "tasks.json"


def _load() -> list[dict]:
    if not DATA_PATH.exists():
        return []
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _save(tasks: list[dict]):
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(tasks, indent=2), encoding="utf-8")


def task_add(args: dict) -> str:
    tasks = _load()
    task = {
        "id": uuid.uuid4().hex[:8],
        "text": args["text"],
        "due": args.get("due"),
        "done": False,
    }
    tasks.append(task)
    _save(tasks)
    return f"Added task {task['id']}: {task['text']}" + (f" (due {task['due']})" if task["due"] else "")


def task_list(args: dict) -> str:
    tasks = _load()
    if not tasks:
        return "No tasks yet."
    lines = []
    for t in tasks:
        status = "x" if t["done"] else " "
        due = f" (due {t['due']})" if t.get("due") else ""
        lines.append(f"[{status}] {t['id']}: {t['text']}{due}")
    return "\n".join(lines)


def task_complete(args: dict) -> str:
    tasks = _load()
    for t in tasks:
        if t["id"] == args["id"]:
            t["done"] = True
            _save(tasks)
            return f"Marked {t['id']} ({t['text']}) as done."
    return f"No task with id '{args['id']}' found."


registry.register(Tool(
    name="task_add",
    description="Add a new task or reminder to the user's task list. Use when the user asks to be reminded of something or wants to track a to-do.",
    input_schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "The task description."},
            "due": {"type": "string", "description": "Optional due date or time, in plain language or ISO format."},
        },
        "required": ["text"],
    },
    func=task_add,
    safe=True,
))

registry.register(Tool(
    name="task_list",
    description="List all tasks currently tracked, including which are done. Use when the user asks what's on their list, what's due, or wants a status check.",
    input_schema={"type": "object", "properties": {}},
    func=task_list,
    safe=True,
))

registry.register(Tool(
    name="task_complete",
    description="Mark a task as done by its id. Use when the user says they've finished or completed a task.",
    input_schema={
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "The task id, as shown by task_list."},
        },
        "required": ["id"],
    },
    func=task_complete,
    safe=True,
))
