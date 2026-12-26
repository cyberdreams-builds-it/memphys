"""System inspection, window awareness, clipboard, media/volume, UI click, and PowerShell tools.

Tier 1 (safe=True, instant):
  - get_laptop_status (live clock/time, battery %, charging state, RAM usage, C: free space)
  - list_open_windows (all visible desktop windows currently open)
  - focus_window (bring an open window to the front)
  - read_clipboard / write_clipboard
  - control_media_or_volume (volume up/down, mute, play/pause, next/previous track)

Tier 2 (safe=False, requires spoken confirmation via gate.py):
  - click_window_control (click a button/element in an open app via UI Automation)
  - run_powershell_command (run a PowerShell command with Layer 0 destructive-command blocklist)
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import re
import shutil
import subprocess

from pywinauto import Desktop
import win32clipboard
import win32con
import win32gui

from memphys.tools.registry import Tool, registry

CREATE_NO_WINDOW = 0x08000000

# Layer 0 hard blocklist for catastrophic, obfuscated, or exfiltration shell commands even if confirmed
_BLOCKED_PS_PATTERNS = [
    re.compile(r"\bFormat-Volume\b|\bformat\s+[a-z]:", re.IGNORECASE),
    re.compile(r"\bClear-Disk\b|\bdiskpart\b|\bbcdedit\b", re.IGNORECASE),
    re.compile(r"C:\\Windows\\System32", re.IGNORECASE),
    re.compile(r"\.env\b|\*\.en|credentials\.json|google_token\.json|Login Data|id_rsa|id_ed25519", re.IGNORECASE),
    re.compile(r"Remove-Item\s+.*-Recurse.*(?:C:\\$|C:\\Users\\[^\\]+$)", re.IGNORECASE),
    re.compile(r"(?:^|\s)-(?:e|ec|enc|encodedcommand)\b", re.IGNORECASE),
    re.compile(r"\b(?:Invoke-Expression|iex|DownloadString|DownloadFile)\b", re.IGNORECASE),
    re.compile(r"\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b.*(?:\|\s*iex|-Method\s+(?:Post|Put|Patch))", re.IGNORECASE),
    re.compile(r"\b(?:Set-MpPreference|Add-MpPreference|netsh\s+advfirewall|reg\s+(?:delete|add).*\\Run)\b", re.IGNORECASE),
]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def get_laptop_status(args: dict) -> str:
    now_str = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p").lstrip("0").replace(" 0", " ")

    # Battery
    pwr = _SYSTEM_POWER_STATUS()
    batt_str = "Unknown"
    if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
        pct = pwr.BatteryLifePercent
        ac = "plugged in / charging" if pwr.ACLineStatus == 1 else "on battery power"
        batt_str = f"{pct}% ({ac})" if 0 <= pct <= 100 else f"Desktop / no battery ({ac})"

    # RAM
    mem = _MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    ram_str = "Unknown"
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        tot_gb = mem.ullTotalPhys / (1024 ** 3)
        avail_gb = mem.ullAvailPhys / (1024 ** 3)
        used_gb = tot_gb - avail_gb
        ram_str = f"{used_gb:.1f} GB used of {tot_gb:.1f} GB ({mem.dwMemoryLoad}% load)"

    # C: Drive
    total_d, used_d, free_d = shutil.disk_usage("C:/")
    disk_str = f"{free_d / (1024 ** 3):.1f} GB free of {total_d / (1024 ** 3):.1f} GB on C:"

    return (
        f"Current local time: {now_str}\n"
        f"Battery: {batt_str}\n"
        f"Memory (RAM): {ram_str}\n"
        f"Storage: {disk_str}"
    )


def list_open_windows(args: dict) -> str:
    windows: list[str] = []
    fg = win32gui.GetForegroundWindow()

    def _cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if title and title not in ("Program Manager", "Windows Input Experience"):
                marker = " [ACTIVE]" if hwnd == fg else ""
                windows.append(f"  - {title}{marker}")

    win32gui.EnumWindows(_cb, None)
    if not windows:
        return "No visible desktop windows found."
    return f"Open desktop windows ({len(windows)}):\n" + "\n".join(windows)


def focus_window(args: dict) -> str:
    needle = args["window_title"].strip().lower()
    matched = []

    def _cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd) or ""
            if needle in title.lower():
                matched.append((hwnd, title))

    win32gui.EnumWindows(_cb, None)
    if not matched:
        return f"No open window matching '{args['window_title']}' was found."
    hwnd, title = matched[0]
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        return f"Brought '{title}' to the front."
    except Exception as e:
        return f"Found '{title}' but Windows prevented focusing it directly: {e}"


def read_clipboard(args: dict) -> str:
    try:
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) or ""
                if len(data) > 6000:
                    return data[:6000] + f"\n... [truncated at 6000 of {len(data)} chars]"
                return data if data.strip() else "The clipboard is currently empty."
            return "The clipboard does not currently hold plain text."
        finally:
            win32clipboard.CloseClipboard()
    except Exception as e:
        return f"Could not read clipboard: {e}"


def write_clipboard(args: dict) -> str:
    text = args.get("text", "")
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        finally:
            win32clipboard.CloseClipboard()
        return f"Copied {len(text)} characters to the clipboard."
    except Exception as e:
        return f"Could not write to clipboard: {e}"


_VK_MAP = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
    "play_pause": 0xB3,
    "next_track": 0xB0,
    "previous_track": 0xB1,
}


def control_media_or_volume(args: dict) -> str:
    action = args["action"]
    steps = max(1, min(int(args.get("steps", 3)), 25))
    vk = _VK_MAP.get(action)
    if vk is None:
        return f"Unknown action '{action}'. Valid actions: {', '.join(_VK_MAP)}."
    count = steps if action in ("volume_up", "volume_down") else 1
    user32 = ctypes.windll.user32
    KEYEVENTF_KEYUP = 0x0002
    for _ in range(count):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    return f"Triggered '{action}'" + (f" ({count} steps)." if count > 1 else ".")


def click_window_control(args: dict) -> str:
    win_sub = args["window_title"].strip().lower()
    ctrl_label = args["control_label"].strip().lower()

    matched_hwnd = None
    matched_title = ""

    def _cb(hwnd, _):
        nonlocal matched_hwnd, matched_title
        if matched_hwnd is None and win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd) or ""
            if win_sub in title.lower():
                matched_hwnd = hwnd
                matched_title = title

    win32gui.EnumWindows(_cb, None)
    if matched_hwnd is None:
        return f"No open window matching '{args['window_title']}' was found."

    win = Desktop(backend="uia").window(handle=matched_hwnd)
    for ctrl in win.descendants():
        try:
            label = ((ctrl.element_info.name or "") + " " + (ctrl.window_text() or "")).strip()
        except Exception:
            continue
        if label and ctrl_label in label.lower():
            try:
                ctrl.click_input()
                return f"Clicked '{label}' in window '{matched_title}'."
            except Exception as e:
                return f"Found '{label}' in '{matched_title}' but could not click it: {e}"
    return f"Could not find a control labeled '{args['control_label']}' inside '{matched_title}'."


def run_powershell_command(args: dict) -> str:
    cmd = (args.get("command") or "").strip()
    if not cmd:
        return "No command provided."
    for pat in _BLOCKED_PS_PATTERNS:
        if pat.search(cmd):
            return f"Blocked by Layer 0 safety: command touches a restricted system or credential target."

    timeout_s = min(max(int(args.get("timeout_seconds", 20)), 3), 60)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout_s} seconds."
    except Exception as e:
        return f"Failed to run PowerShell command: {e}"

    out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
    if len(out) > 6000:
        out = out[:6000] + f"\n... [truncated at 6000 of {len(out)} chars]"
    status = f"(exit code {proc.returncode})"
    return f"{out}\n{status}".strip() if out else f"Command completed with no output {status}."


# --- Tier 1 Registrations (safe=True) ---

registry.register(Tool(
    name="get_laptop_status",
    description=(
        "Get the user's live local clock time, date, battery percentage and charging status, "
        "RAM usage, and free disk space on C:. Call this whenever asked for the current time, "
        "battery level, or laptop health."
    ),
    input_schema={"type": "object", "properties": {}},
    func=get_laptop_status,
    safe=True,
))

registry.register(Tool(
    name="list_open_windows",
    description="List all visible windows and applications currently open on the user's desktop, marking which window is active.",
    input_schema={"type": "object", "properties": {}},
    func=list_open_windows,
    safe=True,
))

registry.register(Tool(
    name="focus_window",
    description="Bring an already-open application window to the foreground by matching part of its window title.",
    input_schema={
        "type": "object",
        "properties": {
            "window_title": {"type": "string", "description": "Substring of the window title to focus, e.g. 'Chrome', 'Obsidian', 'Notepad'."},
        },
        "required": ["window_title"],
    },
    func=focus_window,
    safe=True,
))

registry.register(Tool(
    name="read_clipboard",
    description="Read the text currently copied to the user's Windows clipboard.",
    input_schema={"type": "object", "properties": {}},
    func=read_clipboard,
    safe=True,
))

registry.register(Tool(
    name="write_clipboard",
    description="Copy text directly onto the user's Windows clipboard so they can paste it anywhere.",
    input_schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to place on the clipboard."},
        },
        "required": ["text"],
    },
    func=write_clipboard,
    safe=True,
))

registry.register(Tool(
    name="control_media_or_volume",
    description="Adjust laptop speaker volume (volume_up, volume_down, mute) or media playback (play_pause, next_track, previous_track).",
    input_schema={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["volume_up", "volume_down", "mute", "play_pause", "next_track", "previous_track"],
                "description": "Volume or media action to trigger.",
            },
            "steps": {
                "type": "integer",
                "description": "Number of volume key steps for volume_up/volume_down (default 3, ~6% volume).",
            },
        },
        "required": ["action"],
    },
    func=control_media_or_volume,
    safe=True,
))

# --- Tier 2 Registrations (safe=False — Spoken Confirmation Gate) ---

registry.register(Tool(
    name="click_window_control",
    description="Click a button or UI control inside an open desktop window by its visible label. Requires spoken confirmation.",
    input_schema={
        "type": "object",
        "properties": {
            "window_title": {"type": "string", "description": "Substring of the target window's title."},
            "control_label": {"type": "string", "description": "Visible text/name of the button or UI element to click."},
        },
        "required": ["window_title", "control_label"],
    },
    func=click_window_control,
    safe=False,
))

registry.register(Tool(
    name="run_powershell_command",
    description=(
        "Execute a Windows PowerShell command on the user's laptop for system tasks not covered by dedicated tools "
        "(e.g. checking network/Wi-Fi, processes, installed apps, or batch operations). Requires spoken confirmation."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "PowerShell command string to execute."},
            "purpose": {"type": "string", "description": "Short plain-English summary of what this command does (spoken aloud during confirmation)."},
            "timeout_seconds": {"type": "integer", "description": "Timeout in seconds (default 20, max 60)."},
        },
        "required": ["command", "purpose"],
    },
    func=run_powershell_command,
    safe=False,
))
