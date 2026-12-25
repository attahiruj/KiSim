"""Read and write <project>.kisim.json, which holds live simulation data. For a project in a folder
that cannot be written to, it is in the user's settings folder.

Nothing here is needed to simulate, so a missing or damaged file is never an error.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

VERSION = 1


def path_for(schematic: Path) -> Path:
    """Where the state of a run of this schematic is kept."""
    if os.access(schematic.parent, os.W_OK):
        return schematic.with_suffix(".kisim.json")
    from kisim.ui.panel import settings_path

    name = hashlib.sha256(str(schematic).encode()).hexdigest()[:16]
    return settings_path().with_name("runs") / f"{name}.kisim.json"


def write(
    path: Path, session: str, running: bool, parts: dict[str, dict], paused: bool = False
) -> None:
    data = {
        "version": VERSION,
        "session": session,
        "pid": os.getpid(),
        "running": running,
        "paused": paused,
        "parts": parts,
    }
    _store(path, data)


def _store(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(temporary, path)


def read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("version") == VERSION else None


def is_active(path: Path) -> bool:
    """Whether a KiSim is running for this schematic. A crashed one does not count."""
    data = read(path)
    if not data or not data.get("running"):
        return False
    try:
        return _is_alive(int(data.get("pid", 0)))
    except (OSError, ValueError, TypeError, OverflowError):
        return False


def _is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform != "win32":
        os.kill(pid, 0)  # raises OSError if there is none
        return True
    # There, os.kill() with 0 sends Ctrl+C rather than looks
    import ctypes

    query_limited_information, still_active = 0x1000, 259
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    process = kernel32.OpenProcess(query_limited_information, False, pid)
    if not process:
        return False
    process, code = ctypes.c_void_p(process), ctypes.c_ulong()
    try:
        return bool(kernel32.GetExitCodeProcess(process, ctypes.byref(code))) and (
            code.value == still_active
        )
    finally:
        kernel32.CloseHandle(process)


def request_stop(path: Path) -> bool:
    """Ask the running KiSim to stop. Returns whether one was marked as running."""
    data = read(path)
    if not data or not data.get("running"):
        return False
    data["running"] = False
    _store(path, data)
    return True


def toggle_pause(path: Path) -> bool | None:
    """Pause a running KiSim, or resume a paused one. Returns the new state, or None if none
    is running. Only the running KiSim writes the file otherwise, so this cannot race it."""
    if not is_active(path):
        return None
    data = read(path)
    paused = not data.get("paused", False)
    data["paused"] = paused
    _store(path, data)
    return paused


def is_paused(path: Path) -> bool:
    data = read(path)
    return bool(data and data.get("paused"))


def should_stop(path: Path, session: str) -> bool:
    """Whether a stop was requested, or a newer KiSim has taken over."""
    data = read(path)
    return data is not None and (not data.get("running") or data.get("session") != session)
