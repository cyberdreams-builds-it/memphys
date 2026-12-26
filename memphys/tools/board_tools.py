"""Push content onto the barehands gesture-controlled visual board.

barehands is a separate, optional local server (memphys-hands/) — a
webcam-tracked board the user grabs and moves with hand gestures. This tool
lets the model stage a card onto it via barehands' own localhost /cmd
protocol (see memphys-hands/bin/board.sh). Read-only in effect from
Memphys's side — it never touches the user's files, just posts a JSON
command to a process running on their own machine.
"""

import json
import urllib.error
import urllib.request

from memphys.tools.registry import Tool, registry

BOARD_URL = "http://127.0.0.1:8794/cmd"


def _post(command: dict) -> str:
    data = json.dumps(command).encode("utf-8")
    req = urllib.request.Request(
        BOARD_URL, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 204:
                return "Added to the board."
            return f"Board responded with status {resp.status}."
    except urllib.error.URLError as e:
        return f"Couldn't reach the board — is it running? (python server.py in memphys-hands): {e}"


def add_card(args: dict) -> str:
    return _post({"a": "add_card", "title": args["title"], "body": args.get("body", "")})


registry.register(Tool(
    name="board_add_card",
    description="Add a card to the barehands gesture-controlled visual board — a separate on-screen surface the user can grab and move with hand gestures via webcam. Use when the user asks to show, display, or put something on the board.",
    input_schema={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Card title."},
            "body": {"type": "string", "description": "Card body text."},
        },
        "required": ["title"],
    },
    func=add_card,
    safe=True,
))
