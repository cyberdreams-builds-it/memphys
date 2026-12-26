"""Confirmation gate for consequential tool calls.

Any tool marked unsafe in the registry (spends money, deletes/permanently
modifies data, or changes a setting/configuration) must get an explicit yes
from the user before it runs — every time. Approving one action never
pre-authorizes the next; there's no session-level "always allow."

The actual confirm mechanism is pluggable via set_confirm_handler: text mode
uses console input(), but a hidden/headless process (no console at all —
see main.py's --wake hidden launch) has nothing to print or read from, so it
needs a different channel. main.py swaps in a voice-based handler for that
case rather than the gate silently having no way to ask at all.
"""

_confirm_fn = None


def set_confirm_handler(fn):
    """Override how confirmation is asked. fn(action_description: str) -> bool."""
    global _confirm_fn
    _confirm_fn = fn


def confirm(action_description: str) -> bool:
    if _confirm_fn is not None:
        return _confirm_fn(action_description)
    print(f"\n[confirm] Memphys wants to: {action_description}")
    answer = input("Proceed? [y/N] ").strip().lower()
    return answer in ("y", "yes")
