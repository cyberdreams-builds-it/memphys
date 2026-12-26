"""Web & Browser Interaction Tools for Memphys.

Tier 1 (safe=True — instant, read-only / non-destructive):
  - open_url: open any http/https URL in the user's chosen browser (Chrome, Edge, Firefox, Brave, Opera, or default)
  - read_webpage: fetch and extract clean readable text + title from any public http/https webpage (SSRF-protected)
  - browser_read_page: inspect the active open browser window (title, visible links/buttons/text via UIA)
  - browser_scroll: scroll up, down, top, or bottom in an open browser window

Tier 2 (safe=False — Spoken Confirmation Gate):
  - browser_click_element: click a button, link, tab, or control inside an open browser window by visible label
  - browser_type_in_field: type text into a search box or input field inside an open browser window (blocks password fields)
  - browser_action: run browser navigation/tab actions (new_tab, close_tab, back, forward, refresh)
"""

from __future__ import annotations

import html
import ipaddress
import os
from pathlib import Path
import re
import socket
import subprocess
import time
from urllib.parse import urlparse
import webbrowser

import httpx
import keyboard
from pywinauto import Desktop
import win32con
import win32gui

from memphys.tools.registry import Tool, registry

_LOCAL_APP_DATA = os.environ.get("LOCALAPPDATA", "")

_BROWSER_PATHS: dict[str, list[Path]] = {
    "chrome": [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(_LOCAL_APP_DATA) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ],
    "edge": [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ],
    "firefox": [
        Path(r"C:\Program Files\Mozilla Firefox\firefox.exe"),
        Path(r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe"),
    ],
    "brave": [
        Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
        Path(_LOCAL_APP_DATA) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
    ],
    "opera": [
        Path(_LOCAL_APP_DATA) / "Programs" / "Opera" / "opera.exe",
        Path(_LOCAL_APP_DATA) / "Programs" / "Opera GX" / "opera.exe",
    ],
}

_BROWSER_TITLE_HINTS = {
    "chrome": "google chrome",
    "edge": "microsoft edge",
    "firefox": "mozilla firefox",
    "brave": "brave",
    "opera": "opera",
}


def _normalize_http_url(raw: str) -> tuple[str | None, str | None]:
    """Validate and normalize an http(s) URL. Rejects file://, javascript:, etc."""
    s = (raw or "").strip()
    if not s:
        return None, "No URL provided."
    if "://" not in s:
        s = "https://" + s
    parsed = urlparse(s)
    if parsed.scheme.lower() not in ("http", "https"):
        return None, f"Blocked: only http:// and https:// URLs are allowed (got '{parsed.scheme}')."
    if not parsed.hostname:
        return None, f"Invalid URL: '{raw}'."
    return s, None


def _is_private_or_local_host(hostname: str) -> bool:
    """SSRF Layer 0 guard: prevent reading localhost / LAN / cloud metadata endpoints."""
    low = hostname.lower().rstrip(".")
    if low in ("localhost", "localhost.localdomain") or low.endswith(".local"):
        return True
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError:
        return False
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return True
        except ValueError:
            continue
    return False


def _find_browser_exe(browser_name: str) -> Path | None:
    key = (browser_name or "").strip().lower()
    if key in ("msedge", "microsoft edge"):
        key = "edge"
    elif key in ("google chrome",):
        key = "chrome"
    for p in _BROWSER_PATHS.get(key, []):
        if p.is_file():
            return p
    return None


def _find_browser_hwnd(browser_hint: str = "") -> tuple[int | None, str]:
    """Locate a visible user browser window (skipping Memphys's own Face app window)."""
    hint = (browser_hint or "").strip().lower()
    needle = _BROWSER_TITLE_HINTS.get(hint, hint)
    candidates: list[tuple[int, str]] = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if not title or title == "Memphys":
            return
        low = title.lower()
        if needle:
            if needle in low:
                candidates.append((hwnd, title))
        else:
            if any(b in low for b in _BROWSER_TITLE_HINTS.values()):
                candidates.append((hwnd, title))

    win32gui.EnumWindows(_cb, None)
    return candidates[0] if candidates else (None, "")


def _focus_hwnd(hwnd: int):
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    except Exception:
        pass


def open_url(args: dict) -> str:
    url, err = _normalize_http_url(args.get("url", ""))
    if err:
        return err
    browser = (args.get("browser") or "default").strip().lower()

    if browser in ("", "default"):
        webbrowser.open(url)
        return f"Opened {url} in your default browser."

    exe = _find_browser_exe(browser)
    if exe is None:
        installed = [name for name in _BROWSER_PATHS if _find_browser_exe(name) is not None]
        return f"Browser '{browser}' was not found on this laptop. Installed browsers: {', '.join(installed) or 'default only'}."

    subprocess.Popen([str(exe), url])
    return f"Opened {url} in {browser.title()}."


def _html_to_text(raw_html: str) -> tuple[str, str]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.IGNORECASE | re.DOTALL)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""

    cleaned = re.sub(r"<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"</?(?:p|div|br|li|h[1-6]|tr|section|article)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return title, text


def read_webpage(args: dict) -> str:
    url, err = _normalize_http_url(args.get("url", ""))
    if err:
        return err
    host = urlparse(url).hostname or ""
    if _is_private_or_local_host(host):
        return f"Blocked by Layer 0 safety: cannot fetch local or private network host '{host}'."

    max_chars = min(int(args.get("max_chars", 8000)), 20000)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
    }
    try:
        with httpx.Client(follow_redirects=True, timeout=12.0) as client:
            resp = client.get(url, headers=headers)
            # Re-check final redirect target against SSRF
            final_host = urlparse(str(resp.url)).hostname or ""
            if final_host and _is_private_or_local_host(final_host):
                return f"Blocked by Layer 0 safety: redirect landed on private host '{final_host}'."
            if resp.status_code >= 400:
                return f"Webpage returned HTTP {resp.status_code} for {url}."
            ctype = (resp.headers.get("content-type") or "").lower()
            raw = resp.text
    except Exception as e:
        return f"Could not fetch '{url}': {e}"

    if "html" in ctype or "<html" in raw[:500].lower():
        title, text = _html_to_text(raw)
        header = f"Title: {title}\nURL: {url}\n\n" if title else f"URL: {url}\n\n"
    else:
        header = f"URL: {url}\n\n"
        text = raw.strip()

    if len(text) > max_chars:
        text = text[:max_chars] + f"\n\n... [truncated at {max_chars} of {len(text)} chars]"
    return header + (text or "(Page had no readable text — it may require JavaScript; use open_url + look_at_screen to view it.)")


def browser_read_page(args: dict) -> str:
    hwnd, title = _find_browser_hwnd(args.get("browser", ""))
    if hwnd is None:
        return "No open browser window was found. Use open_url to open a webpage first."

    win = Desktop(backend="uia").window(handle=hwnd)
    url_val = ""
    interactive: list[str] = []
    text_snippets: list[str] = []
    seen: set[str] = set()

    for ctrl in win.descendants():
        try:
            ctype = ctrl.element_info.control_type or ""
            name = (ctrl.element_info.name or "").strip()
        except Exception:
            continue
        if not name:
            continue
        if not url_val and ctype == "Edit" and ("address" in name.lower() or "search" in name.lower()):
            try:
                val = ctrl.get_value() or ""
                if "." in val or "http" in val:
                    url_val = val
            except Exception:
                pass
        if ctype in ("Button", "Hyperlink", "TabItem", "Edit", "MenuItem") and len(interactive) < 40:
            entry = f"[{ctype}] {name[:80]}"
            if entry not in seen:
                seen.add(entry)
                interactive.append(entry)
        elif ctype == "Text" and len(text_snippets) < 35:
            if name not in seen and len(name) > 2:
                seen.add(name)
                text_snippets.append(name[:160])

    parts = [f"Browser window: {title}"]
    if url_val:
        parts.append(f"Current URL: {url_val}")
    if interactive:
        parts.append("Visible clickable controls & fields:\n  " + "\n  ".join(interactive))
    if text_snippets:
        parts.append("Visible text snippets:\n  " + "\n  ".join(text_snippets[:25]))
    return "\n\n".join(parts)


def browser_scroll(args: dict) -> str:
    hwnd, title = _find_browser_hwnd(args.get("browser", ""))
    if hwnd is None:
        return "No open browser window was found."
    _focus_hwnd(hwnd)
    direction = (args.get("direction") or "down").strip().lower()
    steps = max(1, min(int(args.get("steps", 1)), 8))

    key_map = {"down": "page down", "up": "page up", "top": "home", "bottom": "end"}
    key = key_map.get(direction)
    if not key:
        return "Direction must be 'down', 'up', 'top', or 'bottom'."
    count = steps if direction in ("down", "up") else 1
    for _ in range(count):
        keyboard.send(key)
        time.sleep(0.08)
    return f"Scrolled {direction} in '{title}'."


def browser_click_element(args: dict) -> str:
    hwnd, title = _find_browser_hwnd(args.get("browser", ""))
    if hwnd is None:
        return "No open browser window was found."
    needle = (args.get("label") or "").strip().lower()
    if not needle:
        return "No element label provided."

    _focus_hwnd(hwnd)
    win = Desktop(backend="uia").window(handle=hwnd)
    clickable_types = {"Button", "Hyperlink", "TabItem", "MenuItem", "CheckBox", "RadioButton", "ListItem"}

    for ctrl in win.descendants():
        try:
            ctype = ctrl.element_info.control_type or ""
            name = (ctrl.element_info.name or "").strip()
        except Exception:
            continue
        if ctype in clickable_types and name and needle in name.lower():
            try:
                ctrl.click_input()
                return f"Clicked {ctype.lower()} '{name}' in '{title}'."
            except Exception as e:
                return f"Found '{name}' in '{title}' but could not click it: {e}"
    return f"Could not find a clickable link, button, or tab matching '{args['label']}' in '{title}'."


def browser_type_in_field(args: dict) -> str:
    hwnd, title = _find_browser_hwnd(args.get("browser", ""))
    if hwnd is None:
        return "No open browser window was found."
    text = args.get("text", "")
    field_label = (args.get("field_label") or "").strip().lower()
    press_enter = bool(args.get("press_enter", False))

    if "password" in field_label or "passcode" in field_label or "pin" == field_label:
        return "Blocked by Layer 0 safety: Memphys will not type into password fields."

    _focus_hwnd(hwnd)
    if field_label:
        win = Desktop(backend="uia").window(handle=hwnd)
        found = None
        for ctrl in win.descendants(control_type="Edit"):
            try:
                name = (ctrl.element_info.name or "").strip()
            except Exception:
                continue
            if name and field_label in name.lower():
                if "password" in name.lower():
                    return "Blocked by Layer 0 safety: target field appears to be a password input."
                found = ctrl
                break
        if found is None:
            return f"Could not find an input field matching '{args['field_label']}' in '{title}'."
        try:
            found.click_input()
            time.sleep(0.1)
        except Exception as e:
            return f"Found field '{args['field_label']}' but could not focus it: {e}"

    keyboard.write(text, delay=0.01)
    if press_enter:
        keyboard.send("enter")
    return f"Typed text into '{title}'" + (" and pressed Enter." if press_enter else ".")


_SHORTCUTS = {
    "new_tab": "ctrl+t",
    "close_tab": "ctrl+w",
    "back": "alt+left",
    "forward": "alt+right",
    "refresh": "ctrl+r",
}


def browser_action(args: dict) -> str:
    hwnd, title = _find_browser_hwnd(args.get("browser", ""))
    if hwnd is None:
        return "No open browser window was found."
    action = (args.get("action") or "").strip().lower()
    hotkey = _SHORTCUTS.get(action)
    if not hotkey:
        return f"Unknown browser action '{action}'. Valid actions: {', '.join(_SHORTCUTS)}."
    _focus_hwnd(hwnd)
    keyboard.send(hotkey)
    return f"Performed '{action}' in '{title}'."


# --- Tier 1 Registrations (safe=True) ---

registry.register(Tool(
    name="open_url",
    description=(
        "Open any website URL in the user's chosen browser ('default', 'chrome', 'edge', 'firefox', 'brave', or 'opera')."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Website URL to open (e.g. 'https://youtube.com')."},
            "browser": {
                "type": "string",
                "description": "Browser choice: 'default', 'chrome', 'edge', 'firefox', 'brave', or 'opera'.",
            },
        },
        "required": ["url"],
    },
    func=open_url,
    safe=True,
))

registry.register(Tool(
    name="read_webpage",
    description=(
        "Fetch and read the text content and title of any public webpage URL directly "
        "(great for reading articles, documentation, or links the user copied)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Public http/https URL to read."},
            "max_chars": {"type": "integer", "description": "Max characters to return (default 8000)."},
        },
        "required": ["url"],
    },
    func=read_webpage,
    safe=True,
))

registry.register(Tool(
    name="browser_read_page",
    description=(
        "Inspect the currently open browser window to read its title, current URL, visible text snippets, "
        "and clickable buttons, links, tabs, and input fields."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "browser": {"type": "string", "description": "Optional browser hint ('chrome', 'edge', 'firefox', 'brave')."},
        },
    },
    func=browser_read_page,
    safe=True,
))

registry.register(Tool(
    name="browser_scroll",
    description="Scroll up, down, to the top, or to the bottom of the open browser window.",
    input_schema={
        "type": "object",
        "properties": {
            "direction": {"type": "string", "enum": ["down", "up", "top", "bottom"], "description": "Scroll direction."},
            "steps": {"type": "integer", "description": "Number of page-scroll steps for up/down (default 1)."},
            "browser": {"type": "string", "description": "Optional browser hint ('chrome', 'edge', 'firefox', 'brave')."},
        },
        "required": ["direction"],
    },
    func=browser_scroll,
    safe=True,
))

# --- Tier 2 Registrations (safe=False — Spoken Confirmation Gate) ---

registry.register(Tool(
    name="browser_click_element",
    description=(
        "Click a visible link, button, tab, or menu item inside the open browser window by its label. "
        "Use browser_read_page or look_at_screen first to see available labels. Requires spoken confirmation."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "label": {"type": "string", "description": "Visible text/label of the button, link, or tab to click."},
            "browser": {"type": "string", "description": "Optional browser hint ('chrome', 'edge', 'firefox', 'brave')."},
        },
        "required": ["label"],
    },
    func=browser_click_element,
    safe=False,
))

registry.register(Tool(
    name="browser_type_in_field",
    description=(
        "Type text into a search box or input field inside the open browser window, optionally pressing Enter to submit. "
        "Blocks password fields. Requires spoken confirmation."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to type."},
            "field_label": {"type": "string", "description": "Optional visible label of the input/search box to click first."},
            "press_enter": {"type": "boolean", "description": "Whether to press Enter after typing (default false)."},
            "browser": {"type": "string", "description": "Optional browser hint ('chrome', 'edge', 'firefox', 'brave')."},
        },
        "required": ["text"],
    },
    func=browser_type_in_field,
    safe=False,
))

registry.register(Tool(
    name="browser_action",
    description="Perform a browser tab or navigation shortcut (new_tab, close_tab, back, forward, refresh). Requires spoken confirmation.",
    input_schema={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["new_tab", "close_tab", "back", "forward", "refresh"],
                "description": "Browser action to perform.",
            },
            "browser": {"type": "string", "description": "Optional browser hint ('chrome', 'edge', 'firefox', 'brave')."},
        },
        "required": ["action"],
    },
    func=browser_action,
    safe=False,
))
