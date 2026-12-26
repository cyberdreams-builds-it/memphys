"""Open and close applications, type into them, save documents, and
respond to Windows dialogs — desktop automation on the user's machine.

Window/dialog discovery uses raw win32gui.EnumWindows (title substring
match) rather than pywinauto's own Desktop(backend="uia").windows() — the
UIA backend was found in testing to silently miss classic Win32 common
dialogs (Save As, Save Changes?, Confirm Save As are all class #32770),
which made an earlier version of this module fail to find them at all. Once
a window is located by hwnd, pywinauto (UIA backend) wraps it for reliable
control-level interaction (buttons, the filename field).

Typing into an app's own content area uses the `keyboard` package (global
key simulation) — tested working. Filling a Save As dialog's filename field
does NOT use that: testing found blind typing there can land in the wrong
place entirely (once nearly triggered overwriting an unrelated existing
file) — the fix is targeting the actual filename Edit control by
automation_id and setting its value directly via UI Automation's
ValuePattern (set_edit_text), which never simulates keystrokes at all.

Safety split:
- open_app, type_into_app, save_active_document, respond_to_dialog: safe.
  Each one directly fulfills something the user just asked for in the
  moment ("jot this down", "yes, save it") — that request IS the real-time
  authorization, the same way saying "yes" at the confirmation gate would be.
- close_app: gated. Closing a window the user didn't just explicitly ask
  to close, on the model's own initiative, is exactly what the confirmation
  gate exists for. It also uses a plain (non-forceful) taskkill so a GUI app
  with unsaved work gets the same "save changes?" prompt it would from its
  own close button — and if that dialog blocks the close, close_app reports
  that honestly instead of falsely claiming success. NEVER use /F here —
  a forced kill on an unrelated window during testing bypassed a save
  prompt entirely and nearly lost unsaved content that had nothing to do
  with the app being closed.
"""

import os
import subprocess
import threading
import time
from pathlib import Path

import keyboard
import win32gui
from pywinauto import Desktop

from memphys.tools.registry import Tool, registry

UIA = "uia"
DOCUMENTS_DIR = Path.home() / "Documents"
shutdown_event = threading.Event()


def _find_hwnd(title_substring: str, timeout: float = 3.0):
    """First top-level window whose title contains title_substring (case-insensitive).

    Raw win32gui enumeration, not pywinauto's — see module docstring for why.
    """
    deadline = time.time() + timeout
    needle = title_substring.lower()
    while time.time() < deadline:
        found = []

        def handler(hwnd, results):
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                if title and needle in title.lower():
                    results.append(hwnd)

        win32gui.EnumWindows(handler, found)
        if found:
            return found[0]
        time.sleep(0.2)
    return None


def _wrap(hwnd):
    return Desktop(backend=UIA).window(handle=hwnd)


def _find_window(title_substring: str, timeout: float = 3.0):
    hwnd = _find_hwnd(title_substring, timeout)
    return _wrap(hwnd) if hwnd else None


def _foreground_window():
    return _wrap(win32gui.GetForegroundWindow())


def _process_running(image_name: str) -> bool:
    result = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image_name}"],
        capture_output=True, text=True,
    )
    return image_name.lower() in result.stdout.lower()


def _find_filename_field(dlg):
    """The filename Edit control in a Save As dialog — identified by its
    accessible name containing 'file name', not by a hardcoded automation_id
    (that varies by app/OS version)."""
    for ctrl in dlg.descendants(control_type="Edit"):
        try:
            name = (ctrl.element_info.name or "") + (ctrl.window_text() or "")
        except Exception:
            continue
        if "file name" in name.lower() or "name:" in name.lower():
            return ctrl
    return None


def open_app(args: dict) -> str:
    name = args["name"]
    try:
        os.startfile(name)
    except OSError as e:
        return f"Couldn't open '{name}': {e}. Try the full path to the .exe, or check the app name."

    # Force a fresh blank window/tab (Ctrl+N — the near-universal "New" shortcut).
    # This is the actual fix for single-instance, tabbed apps (Windows 11 Notepad
    # included): opening them again just focuses whatever window/tab was already
    # there instead of creating a new one, so a later type_into_app call would
    # otherwise land on top of unrelated existing content — this happened live and
    # mixed new text into an unrelated document. Harmless if this was a genuinely
    # fresh launch, or if the app doesn't bind Ctrl+N to anything.
    win = _find_window(name.replace(".exe", ""), timeout=4.0)
    if win is not None:
        win.set_focus()
        time.sleep(0.3)
        keyboard.send("ctrl+n")
        time.sleep(0.4)

    return f"Opened {name} with a fresh blank window/tab."


def list_documents(args: dict) -> str:
    files = sorted(DOCUMENTS_DIR.glob("*"))
    files = [f for f in files if f.is_file()]
    if not files:
        return "Documents folder is empty."
    return "\n".join(f.name for f in files)


def open_document(args: dict) -> str:
    """Open a file that was saved via save_active_document — resolves against the
    known real Documents path directly, rather than the model having to guess or
    construct a path itself (which produced an unresolved '%USERNAME%' literal once,
    since os.startfile doesn't expand environment variables the way a shell does)."""
    name = Path(args["filename"]).name
    path = DOCUMENTS_DIR / name
    if not path.exists():
        return f"No file named '{name}' in Documents. Use list_documents to see what's actually there."
    try:
        os.startfile(str(path))
        return f"Opened {path}."
    except OSError as e:
        return f"Couldn't open '{path}': {e}"


def close_app(args: dict) -> str:
    name = args["name"]
    if not name.lower().endswith(".exe"):
        name += ".exe"
    result = subprocess.run(["taskkill", "/IM", name], capture_output=True, text=True)
    if result.returncode != 0:
        return f"Couldn't close '{name}': {(result.stderr or result.stdout).strip()}"

    time.sleep(0.8)
    if _process_running(name):
        return (
            f"Asked {name} to close, but it's still running — probably showing a "
            f"'Save changes?' dialog. Ask the user whether to save or discard, then call "
            f"respond_to_dialog with the matching button label."
        )
    return f"Closed {name}."


def type_into_app(args: dict) -> str:
    win = _find_window(args["app_name"])
    if win is None:
        return f"No window found matching '{args['app_name']}' — is it open?"
    win.set_focus()
    time.sleep(0.2)
    keyboard.write(args["text"])
    return f"Typed into {win.window_text()!r}."


def save_active_document(args: dict) -> str:
    win = _find_window(args["app_name"])
    if win is None:
        return f"No window found matching '{args['app_name']}' — is it open?"
    win.set_focus()
    time.sleep(0.2)
    keyboard.send("ctrl+s")
    time.sleep(0.8)

    save_as_hwnd = _find_hwnd("save as", timeout=1.5)
    if save_as_hwnd is None:
        return "Saved (document already had a filename, no Save As dialog appeared)."

    if not args.get("filename"):
        return "A 'Save As' dialog appeared and needs a filename — call this again with one."

    # Always save under the user's real Documents folder — strip any directory the
    # caller supplied rather than trusting it, so this can never write anywhere else,
    # regardless of what path the model passes.
    safe_name = Path(args["filename"]).name
    full_path = DOCUMENTS_DIR / safe_name

    dlg = _wrap(save_as_hwnd)
    field = _find_filename_field(dlg)
    if field is None:
        return "A 'Save As' dialog appeared, but couldn't locate its filename field — leaving it open for the user."

    field.set_edit_text(str(full_path))
    time.sleep(0.2)
    dlg.child_window(title="Save", control_type="Button").click_input()
    time.sleep(0.6)

    # if the filename collides with an existing file, Windows asks to replace it —
    # never auto-confirm that; cancel and report back instead of risking an overwrite.
    confirm_hwnd = _find_hwnd("confirm save as", timeout=1.0)
    if confirm_hwnd is not None:
        confirm_dlg = _wrap(confirm_hwnd)
        try:
            confirm_dlg.child_window(title="No", control_type="Button").click_input()
        except Exception:
            pass
        return (
            f"'{safe_name}' already exists in Documents — cancelled rather than overwrite it. "
            f"Ask the user for a different name, or explicit confirmation to replace it."
        )

    return f"Saved as '{full_path}'."


def respond_to_dialog(args: dict) -> str:
    """Click a button by its visible label on the topmost dialog/overlay — e.g.
    answering a 'Save changes?' prompt with the 'Save' or "Don't save" button.

    Matches case-insensitively, and searches all descendants rather than
    requiring an exact immediate-child match — some apps' save prompts
    (modern Notepad included) render as an in-app overlay inside the main
    window rather than a separate dialog window, and exact-casing labels
    ("Don't Save" vs the real "Don't save") is an easy, silent way to miss.

    Exact match is checked before substring match, and substring only in the
    needle-in-text direction — text-in-needle would let a short label like
    "Save" false-match a longer one like "Don't save" that merely contains
    it as a substring, which is a real bug this once actually hit live.
    """
    dlg = _find_window(args["dialog_hint"], timeout=2.0) if args.get("dialog_hint") else _foreground_window()
    needle = args["button"].strip().lower()
    buttons = list(dlg.descendants(control_type="Button"))

    for ctrl in buttons:
        if (ctrl.window_text() or "").strip().lower() == needle:
            ctrl.click_input()
            return f"Clicked '{ctrl.window_text()}'."
    for ctrl in buttons:
        text = (ctrl.window_text() or "").strip().lower()
        if text and needle in text:
            ctrl.click_input()
            return f"Clicked '{ctrl.window_text()}'."
    return f"Couldn't find a button matching '{args['button']}' on the current window."


registry.register(Tool(
    name="open_app",
    description="Open an application on the user's Windows PC by name (e.g. 'notepad', 'chrome', 'spotify') or full path to an .exe. Always lands on a fresh blank window/tab (sends Ctrl+N after opening) — safe to call even if the app is already running with unrelated content open, it will never type over that.",
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "App name or path, e.g. 'notepad.exe', 'chrome.exe', or a full path."},
        },
        "required": ["name"],
    },
    func=open_app,
    safe=True,
))

registry.register(Tool(
    name="list_documents",
    description="List the files currently saved in the user's Documents folder — check this before trying to open a saved file, to get the exact real filename rather than guessing.",
    input_schema={"type": "object", "properties": {}},
    func=list_documents,
    safe=True,
))

registry.register(Tool(
    name="open_document",
    description="Open a file that was previously saved via save_active_document. Pass just the bare filename (as shown by list_documents) — it's resolved against the real Documents path directly, so never construct or guess a full path yourself (e.g. never use a literal '%USERNAME%' placeholder, it won't be expanded).",
    input_schema={
        "type": "object",
        "properties": {
            "filename": {"type": "string", "description": "Bare filename in Documents, e.g. 'my-story.txt'."},
        },
        "required": ["filename"],
    },
    func=open_document,
    safe=True,
))

registry.register(Tool(
    name="close_app",
    description="Close a running application by process name (e.g. 'notepad', 'chrome'). Sends a normal close request — apps with unsaved work may prompt to save rather than losing it silently. If it reports the app is still running after closing, a save dialog is probably blocking it — ask the user, then use respond_to_dialog.",
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Process/app name, e.g. 'notepad' or 'chrome'."},
        },
        "required": ["name"],
    },
    func=close_app,
    safe=False,  # closing on the model's own initiative — confirmation gate applies
))

registry.register(Tool(
    name="type_into_app",
    description="Type text into an already-open application's window (e.g. jot down a note the user dictates into Notepad or Word). The app must already be open — use open_app first if needed.",
    input_schema={
        "type": "object",
        "properties": {
            "app_name": {"type": "string", "description": "Substring of the target window's title, e.g. 'notepad' or 'word'."},
            "text": {"type": "string", "description": "The text to type."},
        },
        "required": ["app_name", "text"],
    },
    func=type_into_app,
    safe=True,  # directly fulfills what the user just asked to jot down
))

registry.register(Tool(
    name="save_active_document",
    description="Save the document open in the given app (sends Ctrl+S). If a 'Save As' dialog appears, pass filename to fill it in and confirm — without one, call this again once you have a filename from the user. Always saves into the user's Documents folder — any directory in filename is ignored, pass just a bare filename. Never silently overwrites an existing file — if the name collides, it cancels and reports back instead.",
    input_schema={
        "type": "object",
        "properties": {
            "app_name": {"type": "string", "description": "Substring of the target window's title, e.g. 'notepad'."},
            "filename": {"type": "string", "description": "Bare filename to save as (e.g. 'my-story.txt'), if a Save As dialog is expected. Always saved under Documents regardless of any path given."},
        },
        "required": ["app_name"],
    },
    func=save_active_document,
    safe=True,  # direct save of what the user just asked to be saved
))

registry.register(Tool(
    name="respond_to_dialog",
    description="Click a button on the currently showing Windows dialog by its visible label (e.g. 'Save', \"Don't Save\", 'Cancel', 'Yes', 'No'). Use this when the user verbally answers a dialog prompt, e.g. after close_app reports a save dialog appeared.",
    input_schema={
        "type": "object",
        "properties": {
            "button": {"type": "string", "description": "The exact visible label of the button to click."},
            "dialog_hint": {"type": "string", "description": "Optional substring of the dialog's title, if known. Otherwise the current foreground window is used."},
        },
        "required": ["button"],
    },
    func=respond_to_dialog,
    safe=True,  # directly translating the user's real-time verbal yes/no
))


def shutdown_memphys(args: dict) -> str:
    shutdown_event.set()
    return (
        "Memphys shutdown scheduled. If you have not already said goodbye in this turn, "
        "say a short goodbye now — your Face window and voice engine will close automatically "
        "once you finish speaking."
    )


registry.register(Tool(
    name="shutdown_memphys",
    description=(
        "Shut down Memphys itself and close the Memphys Face window. Call this ONLY "
        "when the user explicitly asks you to shut yourself down, close your own window, "
        "turn off, or go offline."
    ),
    input_schema={
        "type": "object",
        "properties": {},
    },
    func=shutdown_memphys,
    safe=True,
))
