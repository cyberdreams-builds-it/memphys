"""Layer 0 hard safety guardrails for full laptop access.

Enforced unconditionally in Python code — even an explicit spoken 'yes' at the
Tier 2 confirmation gate cannot bypass Layer 0:
1. Blocks OS-critical system directories for any modification/deletion
   (C:\\Windows, Program Files, boot/recovery files, system32).
2. Blocks reading or modifying sensitive credential/secret stores
   (.env files, SSH/GPG/crypto keys, browser password/cookie databases,
   google_token.json, credentials.json).
3. Soft-deletes files/folders exclusively to the Windows Recycle Bin via
   Shell32 SHFileOperationW (FOF_ALLOWUNDO) rather than permanent unlink.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path

from memphys.config import config

# Common user folder shortcuts so natural requests ("Downloads", "Desktop") resolve cleanly
_HOME = Path.home()
_ONEDRIVE = Path(os.environ.get("OneDrive", _HOME / "OneDrive"))

KNOWN_FOLDERS: dict[str, Path] = {
    "home": _HOME,
    "desktop": (_ONEDRIVE / "Desktop") if (_ONEDRIVE / "Desktop").exists() else (_HOME / "Desktop"),
    "downloads": _HOME / "Downloads",
    "documents": (_ONEDRIVE / "Documents") if (_ONEDRIVE / "Documents").exists() else (_HOME / "Documents"),
    "pictures": (_ONEDRIVE / "Pictures") if (_ONEDRIVE / "Pictures").exists() else (_HOME / "Pictures"),
    "music": _HOME / "Music",
    "videos": _HOME / "Videos",
    "vault": config.vault_path,
    "secondbrain": config.vault_path,
}

# Paths blocked from BOTH reading and writing (secrets, keys, browser password stores)
_SECRET_FILENAMES = {
    ".env",
    "credentials.json",
    "google_token.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "login data",
    "cookies",
    "web data",
    "local state",
    "key4.db",
    "logins.json",
}

_SECRET_DIR_PARTS = {
    ".ssh",
    ".gnupg",
    ".aws",
    "system volume information",
    "$recycle.bin",
}

# OS roots blocked from ANY write / move / delete operation
_READ_ONLY_OS_PREFIXES = (
    Path("C:/Windows"),
    Path("C:/Program Files"),
    Path("C:/Program Files (x86)"),
    Path("C:/ProgramData/Microsoft"),
    Path("C:/Recovery"),
    Path("C:/Boot"),
)


def resolve_user_path(raw: str) -> Path:
    """Resolve a path string or shorthand ('Desktop', 'Downloads/report.pdf', '~/notes.txt')."""
    s = (raw or "").strip().strip('"').strip("'")
    if not s:
        return _HOME
    low = s.replace("\\", "/").lower()
    if low in KNOWN_FOLDERS:
        return KNOWN_FOLDERS[low].resolve()
    for key, base in KNOWN_FOLDERS.items():
        if low.startswith(key + "/"):
            rest = s.replace("\\", "/")[len(key) + 1 :]
            return (base / rest).resolve()
    expanded = os.path.expandvars(os.path.expanduser(s))
    p = Path(expanded)
    if not p.is_absolute():
        p = _HOME / p
    return p.resolve()


def check_read_allowed(path: Path) -> str | None:
    """Return an error message if Layer 0 blocks reading `path`, else None."""
    name_low = path.name.lower()
    if name_low in _SECRET_FILENAMES or name_low.startswith(".env."):
        return f"Blocked by Layer 0 safety: '{path.name}' is a protected credential/secret file."
    parts_low = {part.lower() for part in path.parts}
    hit = parts_low & _SECRET_DIR_PARTS
    if hit:
        return f"Blocked by Layer 0 safety: '{path}' is inside a protected directory ({sorted(hit)[0]})."
    return None


def check_write_allowed(path: Path) -> str | None:
    """Return an error message if Layer 0 blocks creating/editing/moving/trashing `path`, else None."""
    read_err = check_read_allowed(path)
    if read_err:
        return read_err

    # Block drive root itself (e.g. C:\)
    if path.parent == path:
        return f"Blocked by Layer 0 safety: cannot modify or delete drive root '{path}'."

    # Block user profile root itself
    if path == _HOME.resolve():
        return f"Blocked by Layer 0 safety: cannot move or delete user home root '{path}'."

    for prefix in _READ_ONLY_OS_PREFIXES:
        try:
            rp = prefix.resolve()
            if path == rp or rp in path.parents:
                return f"Blocked by Layer 0 safety: '{path}' is inside protected Windows/system directory '{rp}'."
        except Exception:
            continue

    return None


# Shell32 SHFileOperationW Recycle Bin soft-delete
class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_recycle_bin(path: Path) -> str | None:
    """Move `path` to the Windows Recycle Bin. Returns None on success or an error string."""
    err = check_write_allowed(path)
    if err:
        return err
    if not path.exists():
        return f"'{path}' does not exist."

    FO_DELETE = 3
    FOF_ALLOWUNDO = 0x0040
    FOF_NOCONFIRMATION = 0x0010
    FOF_SILENT = 0x0004
    FOF_NOERRORUI = 0x0400

    # SHFileOperationW requires a double-null-terminated string for pFrom
    double_null_path = str(path) + "\0\0"
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = double_null_path
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI

    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0 or op.fAnyOperationsAborted:
        return f"Windows Shell could not move '{path}' to the Recycle Bin (code {res})."
    return None
