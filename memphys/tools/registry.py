"""Single source of truth for what tools the model can call.

Adding a capability later should mean writing one self-contained tool and
registering it here — never editing the core conversation loop.
"""

from dataclasses import dataclass
from typing import Callable


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    func: Callable[[dict], dict]
    safe: bool = True  # False = requires the Tier 6 confirmation gate before running


class Registry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool):
        self._tools[tool.name] = tool

    def get_schema_list(self) -> list[dict]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in self._tools.values()
        ]

    def is_safe(self, name: str) -> bool:
        return self._tools[name].safe

    def describe_for_speech(self, name: str, args: dict) -> str:
        """Human-friendly spoken description of a gated tool call for the confirmation prompt."""
        from pathlib import Path

        def _short(p: str) -> str:
            try:
                path = Path(str(p))
                return f"{path.parent.name}/{path.name}" if path.parent.name else str(path)
            except Exception:
                return str(p)

        if name == "delete_to_recycle_bin":
            return f"move {_short(args.get('path', ''))} to the Recycle Bin"
        if name == "write_or_overwrite_file":
            return f"overwrite the file {_short(args.get('path', ''))}"
        if name == "move_or_rename_item":
            return f"move {_short(args.get('source', ''))} to {_short(args.get('destination', ''))}"
        if name == "copy_item":
            return f"copy {_short(args.get('source', ''))} to {_short(args.get('destination', ''))}"
        if name == "close_app":
            return f"close {args.get('name', 'that application')}"
        if name == "click_window_control":
            return f"click {args.get('control_label', 'a control')} in {args.get('window_title', 'that window')}"
        if name == "browser_click_element":
            return f"click {args.get('label', 'that element')} in the browser"
        if name == "browser_type_in_field":
            fld = args.get("field_label")
            suffix = " and press Enter" if args.get("press_enter") else ""
            if fld:
                return f"type into {fld} in the browser{suffix}"
            return f"type into the browser{suffix}"
        if name == "browser_action":
            return f"run browser {str(args.get('action', '')).replace('_', ' ')}"
        if name == "run_powershell_command":
            purpose = (args.get("purpose") or "").strip()
            cmd_preview = (args.get("command") or "").strip().replace("\n", " ")[:90]
            if purpose and cmd_preview:
                return f"run PowerShell to {purpose}, command: {cmd_preview}"
            return f"run PowerShell command: {cmd_preview or purpose}"
        readable_name = name.replace("_", " ")
        if not args:
            return readable_name
        summary = ", ".join(f"{k} {v}" for k, v in list(args.items())[:2])
        return f"{readable_name} ({summary})"

    def dispatch(self, name: str, args: dict) -> dict:
        """Run a tool and return {"result": ...} or {"error": "plain language description"}.

        Never raises — failures go back to the model as data so it can react.
        """
        tool = self._tools.get(name)
        if tool is None:
            return {"error": f"No tool named '{name}' is registered."}
        try:
            return {"result": tool.func(args)}
        except Exception as e:
            return {"error": f"The '{name}' tool failed: {e}"}


registry = Registry()
