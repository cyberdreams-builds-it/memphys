"""Full laptop file & folder tools with Layer 0 protection and Tier 1 / Tier 2 split.

Tier 1 (safe=True, instant):
  - list_laptop_folder
  - search_laptop_files
  - read_laptop_file (supports text, code, JSON/CSV, PDF via pypdf, and Word .docx)
  - create_laptop_file (brand-new files only — never overwrites existing files)
  - open_on_laptop (opens any file or folder in its default Windows app / Explorer)

Tier 2 (safe=False, requires spoken confirmation via gate.py):
  - write_or_overwrite_file
  - move_or_rename_item
  - copy_item
  - delete_to_recycle_bin (always soft-deletes to Windows Recycle Bin, never permanent wipe)
"""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET
import zipfile

from memphys import gate
from memphys.tools import laptop_safety
from memphys.tools.registry import Tool, registry

_EXECUTABLE_EXTS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp",
    ".scr", ".com", ".lnk", ".reg", ".hta",
}

_SKIP_SEARCH_DIRS = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "appdata",
    ".gemini",
    ".cache",
}


def _fmt_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def list_laptop_folder(args: dict) -> str:
    target = laptop_safety.resolve_user_path(args.get("path", "Home"))
    err = laptop_safety.check_read_allowed(target)
    if err:
        return err
    if not target.exists():
        return f"Folder '{target}' does not exist."
    if not target.is_dir():
        return f"'{target}' is a file, not a folder. Use read_laptop_file to inspect it."

    limit = min(int(args.get("limit", 60)), 150)
    try:
        entries = list(target.iterdir())
    except PermissionError:
        return f"Permission denied listing '{target}'."

    # Sort directories first, then most recently modified files
    def _sort_key(p: Path):
        try:
            is_dir = p.is_dir()
            mtime = p.stat().st_mtime
        except OSError:
            is_dir, mtime = False, 0.0
        return (0 if is_dir else 1, -mtime, p.name.lower())

    entries.sort(key=_sort_key)
    lines = [f"Contents of {target} ({len(entries)} items):"]
    for item in entries[:limit]:
        try:
            st = item.stat()
            mod = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            if item.is_dir():
                lines.append(f"  [DIR]  {item.name}/  (modified {mod})")
            else:
                lines.append(f"  [FILE] {item.name}  ({_fmt_size(st.st_size)}, modified {mod})")
        except OSError:
            lines.append(f"  [?]    {item.name}")
    if len(entries) > limit:
        lines.append(f"  ... and {len(entries) - limit} more items.")
    return "\n".join(lines)


def search_laptop_files(args: dict) -> str:
    query = (args.get("query") or "").strip().lower()
    ext = (args.get("extension") or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    root = laptop_safety.resolve_user_path(args.get("folder") or "Home")
    max_results = min(int(args.get("max_results", 25)), 60)

    if not root.exists():
        return f"Search folder '{root}' does not exist."

    matches: list[str] = []
    deadline = time.monotonic() + 6.0  # cap walk at 6s so voice responses stay snappy

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=lambda _e: None):
        if time.monotonic() > deadline:
            break
        # Prune heavy/system directories unless explicitly searching inside one
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in _SKIP_SEARCH_DIRS
        ]
        # Check matching folder names too
        for d in dirnames:
            if query and query in d.lower() and not ext:
                full_d = Path(dirpath) / d
                matches.append(f"  [DIR]  {full_d}")
                if len(matches) >= max_results:
                    break
        if len(matches) >= max_results:
            break

        for fname in filenames:
            low = fname.lower()
            if ext and not low.endswith(ext):
                continue
            if query and query not in low:
                continue
            full_f = Path(dirpath) / fname
            if laptop_safety.check_read_allowed(full_f) is not None:
                continue
            try:
                sz = _fmt_size(full_f.stat().st_size)
            except OSError:
                sz = "?"
            matches.append(f"  [FILE] {full_f} ({sz})")
            if len(matches) >= max_results:
                break
        if len(matches) >= max_results:
            break

    if not matches:
        return f"No matching files or folders found under '{root}' for query='{query}' ext='{ext}'."
    header = f"Found {len(matches)} match(es) under {root}:"
    return header + "\n" + "\n".join(matches)


def _read_docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs = []
    for p in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
        texts = [t.text for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t") if t.text]
        if texts:
            paragraphs.append("".join(texts))
    return "\n".join(paragraphs)


def _read_pdf_text(path: Path, max_pages: int = 15) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    total = len(reader.pages)
    chunks = [f"[PDF: {total} page(s)]"]
    for idx, page in enumerate(reader.pages[:max_pages], start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            chunks.append(f"--- Page {idx} ---\n{txt}")
    if total > max_pages:
        chunks.append(f"... ({total - max_pages} more pages omitted)")
    return "\n\n".join(chunks)


def read_laptop_file(args: dict) -> str:
    target = laptop_safety.resolve_user_path(args["path"])
    err = laptop_safety.check_read_allowed(target)
    if err:
        return err
    if not target.exists():
        return f"File '{target}' does not exist."
    if target.is_dir():
        return f"'{target}' is a folder. Use list_laptop_folder instead."

    max_chars = min(int(args.get("max_chars", 8000)), 24000)
    suffix = target.suffix.lower()

    try:
        if suffix == ".pdf":
            text = _read_pdf_text(target)
        elif suffix == ".docx":
            text = _read_docx_text(target)
        else:
            raw = target.read_bytes()
            if b"\x00" in raw[:2048]:
                return (
                    f"'{target.name}' is a binary file ({_fmt_size(len(raw))}, type '{suffix}'). "
                    f"Use open_on_laptop to launch it, or look_at_screen if it's open."
                )
            text = raw.decode("utf-8", errors="replace")
    except Exception as e:
        return f"Could not read '{target}': {e}"

    if len(text) > max_chars:
        return text[:max_chars] + f"\n\n... [truncated at {max_chars} of {len(text)} chars]"
    return text if text.strip() else f"'{target.name}' is empty."


def create_laptop_file(args: dict) -> str:
    target = laptop_safety.resolve_user_path(args["path"])
    err = laptop_safety.check_write_allowed(target)
    if err:
        return err
    if target.exists():
        return (
            f"'{target}' already exists. To modify or replace an existing file, "
            f"use write_or_overwrite_file (which asks the user for confirmation)."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    content = args.get("content", "")
    target.write_text(content, encoding="utf-8")
    return f"Created new file '{target}' ({len(content)} characters)."


def open_on_laptop(args: dict) -> str:
    target = laptop_safety.resolve_user_path(args["path"])
    err = laptop_safety.check_read_allowed(target)
    if err:
        return err
    if not target.exists():
        return f"'{target}' does not exist."
    if target.is_file() and target.suffix.lower() in _EXECUTABLE_EXTS:
        if not gate.confirm(f"launch the executable or script {target.name}"):
            return "The user declined to launch this executable or script."
    try:
        os.startfile(str(target))
        return f"Opened '{target}'."
    except OSError as e:
        return f"Could not open '{target}': {e}"


def write_or_overwrite_file(args: dict) -> str:
    target = laptop_safety.resolve_user_path(args["path"])
    err = laptop_safety.check_write_allowed(target)
    if err:
        return err
    if target.is_dir():
        return f"'{target}' is a folder, not a file."
    target.parent.mkdir(parents=True, exist_ok=True)
    content = args.get("content", "")
    target.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to '{target}'."


def move_or_rename_item(args: dict) -> str:
    src = laptop_safety.resolve_user_path(args["source"])
    dst = laptop_safety.resolve_user_path(args["destination"])
    for p in (src, dst):
        err = laptop_safety.check_write_allowed(p)
        if err:
            return err
    if not src.exists():
        return f"Source '{src}' does not exist."
    if dst.exists() and dst.is_dir():
        dst = dst / src.name
        err = laptop_safety.check_write_allowed(dst)
        if err:
            return err
    if dst.exists():
        return f"Destination '{dst}' already exists — trash or rename it first rather than overwriting."
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return f"Moved '{src}' to '{dst}'."


def copy_item(args: dict) -> str:
    src = laptop_safety.resolve_user_path(args["source"])
    dst = laptop_safety.resolve_user_path(args["destination"])
    r_err = laptop_safety.check_read_allowed(src)
    if r_err:
        return r_err
    w_err = laptop_safety.check_write_allowed(dst)
    if w_err:
        return w_err
    if not src.exists():
        return f"Source '{src}' does not exist."
    if dst.exists() and dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        return f"Destination '{dst}' already exists."
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(str(src), str(dst))
    else:
        shutil.copy2(str(src), str(dst))
    return f"Copied '{src}' to '{dst}'."


def delete_to_recycle_bin(args: dict) -> str:
    target = laptop_safety.resolve_user_path(args["path"])
    err = laptop_safety.send_to_recycle_bin(target)
    if err:
        return err
    return f"Moved '{target}' safely to the Windows Recycle Bin."


# --- Tier 1 Registrations (safe=True) ---

registry.register(Tool(
    name="list_laptop_folder",
    description=(
        "List files and subfolders inside any directory on the user's laptop. "
        "Accepts full paths (e.g. 'C:/Users/isaac/Downloads') or shortcuts like "
        "'Desktop', 'Downloads', 'Documents', 'Pictures', 'Videos', 'Home', or 'Vault'."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Folder path or shortcut name ('Desktop', 'Downloads', 'Documents', 'C:/...')."},
            "limit": {"type": "integer", "description": "Maximum items to list (default 60)."},
        },
        "required": ["path"],
    },
    func=list_laptop_folder,
    safe=True,
))

registry.register(Tool(
    name="search_laptop_files",
    description=(
        "Search for files or folders by name or file extension anywhere on the user's laptop. "
        "Pass folder ('Downloads', 'Desktop', 'C:/Users/isaac', 'C:/', etc.) to scope the search."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Substring of the file or folder name (case-insensitive)."},
            "folder": {"type": "string", "description": "Root folder or shortcut to search inside (default 'Home')."},
            "extension": {"type": "string", "description": "Optional file extension filter, e.g. '.pdf', '.docx', '.py'."},
            "max_results": {"type": "integer", "description": "Max matches to return (default 25)."},
        },
    },
    func=search_laptop_files,
    safe=True,
))

registry.register(Tool(
    name="read_laptop_file",
    description=(
        "Read the contents of a file anywhere on the user's laptop — supports plain text, code, "
        "Markdown, CSV/JSON, PDFs (.pdf), and Word documents (.docx)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Full path or shortcut path (e.g. 'Downloads/invoice.pdf')."},
            "max_chars": {"type": "integer", "description": "Maximum characters to return (default 8000)."},
        },
        "required": ["path"],
    },
    func=read_laptop_file,
    safe=True,
))

registry.register(Tool(
    name="create_laptop_file",
    description=(
        "Create a brand-new text/code/markdown file anywhere in the user's folders. "
        "Fails safely if the file already exists (use write_or_overwrite_file to replace an existing file)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Destination file path (e.g. 'Desktop/ideas.md')."},
            "content": {"type": "string", "description": "Text content to write."},
        },
        "required": ["path", "content"],
    },
    func=create_laptop_file,
    safe=True,
))

registry.register(Tool(
    name="open_on_laptop",
    description=(
        "Open any file or folder on the user's laptop in its default Windows application "
        "(e.g. open a PDF, video, image, project folder in Explorer, or document)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to the file or folder to open."},
        },
        "required": ["path"],
    },
    func=open_on_laptop,
    safe=True,
))

# --- Tier 2 Registrations (safe=False — Spoken Confirmation Gate) ---

registry.register(Tool(
    name="write_or_overwrite_file",
    description="Modify or overwrite an existing file on the user's laptop. Requires spoken confirmation.",
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path to write/overwrite."},
            "content": {"type": "string", "description": "Full new text content."},
        },
        "required": ["path", "content"],
    },
    func=write_or_overwrite_file,
    safe=False,
))

registry.register(Tool(
    name="move_or_rename_item",
    description="Move or rename a file or folder on the user's laptop. Requires spoken confirmation.",
    input_schema={
        "type": "object",
        "properties": {
            "source": {"type": "string", "description": "Existing file or folder path."},
            "destination": {"type": "string", "description": "New path or target directory."},
        },
        "required": ["source", "destination"],
    },
    func=move_or_rename_item,
    safe=False,
))

registry.register(Tool(
    name="copy_item",
    description="Copy a file or folder to another location on the user's laptop. Requires spoken confirmation.",
    input_schema={
        "type": "object",
        "properties": {
            "source": {"type": "string", "description": "Source file or folder path."},
            "destination": {"type": "string", "description": "Destination path or folder."},
        },
        "required": ["source", "destination"],
    },
    func=copy_item,
    safe=False,
))

registry.register(Tool(
    name="delete_to_recycle_bin",
    description=(
        "Delete a file or folder by moving it safely to the Windows Recycle Bin (recoverable, never permanent wipe). "
        "Requires spoken confirmation."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File or folder path to move to the Recycle Bin."},
        },
        "required": ["path"],
    },
    func=delete_to_recycle_bin,
    safe=False,
))
