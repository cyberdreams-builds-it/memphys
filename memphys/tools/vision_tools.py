"""Screen & Camera Vision ("Eyes") for Memphys — Tier 1 (safe=True).

Because Memphys runs on `nvidia/nemotron-3.5-super-vl:free` (a native multimodal
Vision-Language model trained on GUI screenshots, documents, and real-world photos),
these tools capture the live screen or a single webcam frame on request, compress
it to a crisp JPEG data URI, and hand it off out-of-band via `pop_pending_image()`
so `brain_openrouter` attaches it directly to the vision request without dumping
raw base64 strings into logs or transcripts.
"""

from __future__ import annotations

import base64
import io
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageGrab
import win32gui

from memphys.tools.registry import Tool, registry

CREATE_NO_WINDOW = 0x08000000

_pending_images: list[tuple[str, str]] = []  # list of (caption, data_uri)


def pop_pending_images() -> list[tuple[str, str]]:
    """Drain any captured images from this tool round for multimodal LLM injection."""
    items = list(_pending_images)
    _pending_images.clear()
    return items


def _encode_pil_to_data_uri(img: Image.Image, max_dim: int = 1366, quality: int = 80) -> tuple[str, tuple[int, int]]:
    rgb = img.convert("RGB")
    orig_size = rgb.size
    if max(rgb.size) > max_dim:
        scale = max_dim / max(rgb.size)
        new_size = (max(1, int(round(rgb.width * scale))), max(1, int(round(rgb.height * scale))))
        rgb = rgb.resize(new_size, Image.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", orig_size


def look_at_screen(args: dict) -> str:
    """Capture the user's screen (or a specific window by title) for visual inspection."""
    target_title = (args.get("window_title") or "").strip()
    bbox = None
    label = "full primary screen"

    if target_title:
        needle = target_title.lower()
        matched_hwnd = None
        matched_name = ""

        def _cb(hwnd, _):
            nonlocal matched_hwnd, matched_name
            if matched_hwnd is None and win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                if title and needle in title.lower():
                    rect = win32gui.GetWindowRect(hwnd)
                    if (rect[2] - rect[0]) > 40 and (rect[3] - rect[1]) > 40:
                        matched_hwnd = hwnd
                        matched_name = title

        win32gui.EnumWindows(_cb, None)
        if matched_hwnd is not None:
            left, top, right, bottom = win32gui.GetWindowRect(matched_hwnd)
            bbox = (max(0, left), max(0, top), right, bottom)
            label = f"window '{matched_name}'"

    try:
        shot = ImageGrab.grab(bbox=bbox, all_screens=False)
    except Exception as e:
        return f"Could not capture the screen: {e}"

    data_uri, (w, h) = _encode_pil_to_data_uri(shot)
    _pending_images.append((f"Live screenshot of {label} ({w}x{h})", data_uri))
    return f"Captured {label} ({w}x{h}). The screenshot is attached — inspect it directly to answer the user."


def _list_dshow_cameras() -> list[str]:
    proc = subprocess.run(
        ["ffmpeg", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    # Match lines like: [dshow @ ...] "Integrated Camera" (video)
    cameras = []
    for line in combined.splitlines():
        if "(video)" in line.lower():
            m = re.search(r'"([^"]+)"', line)
            if m:
                cameras.append(m.group(1))
    if not cameras:
        # Fallback parser for older ffmpeg dshow headers
        in_video = False
        for line in combined.splitlines():
            if "directshow video devices" in line.lower():
                in_video = True
                continue
            if "directshow audio devices" in line.lower():
                in_video = False
                continue
            if in_video and "alternative name" not in line.lower():
                m = re.search(r'"([^"]+)"', line)
                if m:
                    cameras.append(m.group(1))
    return cameras


def look_through_camera(args: dict) -> str:
    """Capture a single snapshot from the laptop webcam when the user asks Memphys to look at them or an object."""
    try:
        cameras = _list_dshow_cameras()
    except FileNotFoundError:
        return "FFmpeg is not available on PATH to capture a webcam frame."

    if not cameras:
        return "No webcam/video device was detected on this laptop."

    cam_name = cameras[0]
    tmp_file = Path(tempfile.gettempdir()) / "memphys_cam_snap.jpg"
    try:
        tmp_file.unlink(missing_ok=True)
        proc = subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "dshow",
                "-rtbufsize", "32M",
                "-i", f"video={cam_name}",
                "-ss", "0.35",  # brief auto-exposure warmup so frame isn't black
                "-frames:v", "1",
                str(tmp_file),
            ],
            capture_output=True,
            timeout=10,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0 or not tmp_file.exists():
            return f"Could not capture from camera '{cam_name}' (it may be in use by another app or blocked in Windows Privacy settings)."
        img = Image.open(tmp_file)
        data_uri, (w, h) = _encode_pil_to_data_uri(img, max_dim=1024, quality=80)
    except Exception as e:
        return f"Camera capture failed on '{cam_name}': {e}"
    finally:
        try:
            tmp_file.unlink(missing_ok=True)
        except Exception:
            pass

    _pending_images.append((f"Live webcam snapshot from '{cam_name}' ({w}x{h})", data_uri))
    return f"Captured a live frame from camera '{cam_name}' ({w}x{h}). The photo is attached — inspect it directly to answer the user."


registry.register(Tool(
    name="look_at_screen",
    description=(
        "Take a live screenshot of the user's laptop screen (or a specific open window) so you can "
        "visually see what is on their screen — UI, errors, charts, images, browsers, or open documents."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "window_title": {
                "type": "string",
                "description": "Optional substring of a specific window title to capture; omit to capture the full screen.",
            },
        },
    },
    func=look_at_screen,
    safe=True,
))

registry.register(Tool(
    name="look_through_camera",
    description=(
        "Take a single live snapshot through the laptop's webcam so you can see the user or something "
        "they are holding up to the camera. Call ONLY when the user asks you to look via the camera."
    ),
    input_schema={
        "type": "object",
        "properties": {},
    },
    func=look_through_camera,
    safe=True,
))
