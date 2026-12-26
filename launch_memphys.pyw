"""Unified launcher for Memphys + Memphys Face visualizer.

Double-clicking the single 'Memphys' desktop shortcut runs this script via pythonw.exe:
1. Prevents duplicate instances via a named Windows mutex (focuses existing Face window if already open).
2. Attaches background children to a Windows Job Object (KILL_ON_JOB_CLOSE) so zero orphan processes can survive.
3. Starts the visualizer HTTP server (visualizer/server.py --no-open) and waits until it responds.
4. Starts the Memphys voice engine (pythonw.exe -u -m memphys.main --voice).
5. Opens Memphys Face in a dedicated standalone app window (Chrome/Edge --app with an isolated profile)
   and blocks until you close that window.
6. When the Face window closes, automatically shuts down both the voice engine and visualizer server.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
VISUALIZER_DIR = ROOT / "visualizer"
VENV_PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"

CREATE_NO_WINDOW = 0x08000000
ERROR_ALREADY_EXISTS = 183
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _create_kill_on_close_job() -> int | None:
    """Create a Windows Job Object that kills all assigned processes when closed."""
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        wintypes.HANDLE(job),
        JobObjectExtendedLimitInformation,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        kernel32.CloseHandle(wintypes.HANDLE(job))
        return None
    return job


def _assign_to_job(job: int | None, proc: subprocess.Popen) -> None:
    if not job:
        return
    ctypes.windll.kernel32.AssignProcessToJobObject(
        wintypes.HANDLE(job),
        wintypes.HANDLE(int(proc._handle)),
    )


def _focus_existing_face_window() -> bool:
    """Bring an existing Memphys Face window to the foreground if found."""
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                if any(k in title for k in ("Neural Link", "Memphys", "127.0.0.1:8790")):
                    found.append(hwnd)
        return True

    user32.EnumWindows(enum_cb, 0)
    if found:
        hwnd = found[0]
        SW_RESTORE = 9
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        return True
    return False


def _cleanup_stale_processes() -> None:
    """Stop any stray legacy memphys.main or visualizer server.py processes before a clean start."""
    ps_cmd = (
        "Get-CimInstance Win32_Process | Where-Object { "
        "($_.Name -in 'python.exe','pythonw.exe') -and "
        "($_.CommandLine -like '*memphys.main*' -or $_.CommandLine -like '*visualizer*server.py*') "
        "} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
        creationflags=CREATE_NO_WINDOW,
        check=False,
    )


def _load_visualizer_url_and_port() -> tuple[str, int]:
    port = 8790
    face = "board"
    cfg_path = VISUALIZER_DIR / "ai-visualizer.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            port = int(cfg.get("port", port))
            face = str(cfg.get("face", face))
        except Exception:
            pass
    root = f"http://127.0.0.1:{port}/"
    if (VISUALIZER_DIR / "intro.html").exists():
        return f"{root}intro.html", port
    return root, port


def _wait_for_server(port: int, timeout_s: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout_s
    probe_url = f"http://127.0.0.1:{port}/config"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(probe_url, timeout=0.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def _find_chromium_browser() -> Path | None:
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _terminate_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=2.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> int:
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    mutex = kernel32.CreateMutexW(None, False, "Local\\MemphysUnifiedLauncherMutex")
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        _focus_existing_face_window()
        return 0

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    shutdown_flag = DATA_DIR / ".shutdown_requested"
    try:
        shutdown_flag.unlink(missing_ok=True)
    except Exception:
        pass
    _cleanup_stale_processes()

    python_exe = VENV_PYTHONW if VENV_PYTHONW.exists() else (VENV_PYTHON if VENV_PYTHON.exists() else Path(sys.executable))
    job = _create_kill_on_close_job()

    memphys_log = open(DATA_DIR / "memphys.log", "a", encoding="utf-8")
    visualizer_log = open(DATA_DIR / "visualizer.log", "a", encoding="utf-8")
    server_proc: subprocess.Popen | None = None
    voice_proc: subprocess.Popen | None = None
    face_proc: subprocess.Popen | None = None

    try:
        url, port = _load_visualizer_url_and_port()

        # 1. Start the Face visualizer HTTP server
        server_proc = subprocess.Popen(
            [str(python_exe), "-u", str(VISUALIZER_DIR / "server.py"), "--no-open"],
            cwd=str(VISUALIZER_DIR),
            stdout=visualizer_log,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        _assign_to_job(job, server_proc)
        _wait_for_server(port)

        # 2. Start the Memphys voice engine (hands-free wake-word mode)
        voice_proc = subprocess.Popen(
            [str(python_exe), "-u", "-m", "memphys.main", "--wake"],
            cwd=str(ROOT),
            stdout=memphys_log,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        _assign_to_job(job, voice_proc)

        # 3. Pop up the Face in a standalone app window and block until it closes
        browser = _find_chromium_browser()
        if browser is not None:
            profile_dir = DATA_DIR / "face-window-profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            face_proc = subprocess.Popen(
                [
                    str(browser),
                    f"--user-data-dir={profile_dir}",
                    f"--app={url}",
                    "--window-size=960,600",
                    "--autoplay-policy=no-user-gesture-required",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-mode",
                    "--disable-extensions",
                    "--disable-sync",
                    "--disable-features=Translate",
                ],
                cwd=str(ROOT),
            )
            _assign_to_job(job, face_proc)
            while face_proc.poll() is None:
                if shutdown_flag.exists():
                    break
                time.sleep(0.25)
        else:
            # Fallback if neither Chrome nor Edge is found: open default browser and wait on voice engine
            import webbrowser
            webbrowser.open(url)
            while voice_proc.poll() is None and not shutdown_flag.exists():
                time.sleep(0.25)

        return 0
    finally:
        try:
            shutdown_flag.unlink(missing_ok=True)
        except Exception:
            pass
        _terminate_proc(face_proc)
        _terminate_proc(voice_proc)
        _terminate_proc(server_proc)
        try:
            (DATA_DIR / ".voice_state").write_text("idle", encoding="utf-8")
        except Exception:
            pass
        memphys_log.close()
        visualizer_log.close()
        if job:
            kernel32.CloseHandle(wintypes.HANDLE(job))
        if mutex:
            kernel32.CloseHandle(wintypes.HANDLE(mutex))


if __name__ == "__main__":
    raise SystemExit(main())
