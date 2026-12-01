"""Small platform helpers (process detection, opening folders)."""

from __future__ import annotations

import os
import subprocess
import sys


def _cmdline(pid: str) -> str:
    try:
        raw = open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return ""
    return raw.replace(b"\x00", b" ").decode(errors="ignore")


def effectcraft_running() -> bool:
    """Best-effort check that EffectCraft is open.

    Writing the project while the editor has it open risks losing the change,
    so the GUI warns before doing it.
    """
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=15,
            ).stdout.lower()
            return "effectcraft" in out
        if sys.platform == "darwin":
            out = subprocess.run(
                ["pgrep", "-fil", "effectcraft"],
                capture_output=True, text=True, timeout=15,
            ).stdout.lower()
            return any("effectcraft" in line for line in out.splitlines())
        me = str(os.getpid())
        for pid in os.listdir("/proc"):
            if not pid.isdigit() or pid == me:
                continue
            cmd = _cmdline(pid).lower()
            if "effectcraft" in cmd and "effectcraft-cli" not in cmd and "proxies" not in cmd:
                return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def open_folder(path) -> None:
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
