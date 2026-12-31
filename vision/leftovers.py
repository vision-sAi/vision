"""Agent processes left running by a Vision that died.

A provider's CLI outlives the `vision serve` that started it: its input closes, but it first works its whole reply off,
unseen and for as long as that takes. The next Vision picks the same chat up again (vision/carry.py), and there would
be two at one job. So `vision serve` notes each one it starts, and ends at its own start those whose Vision is gone.
Only the agent itself: what it had started for the user (a dev server) isn't Vision's to end.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
from pathlib import Path

from vision.config import STATE_DIR
from vision.procs import WINDOWS, started, windows_pid_alive

DIR = STATE_DIR / "agents"
_noting = False  # only `vision serve` picks chats up again, so only its agents are noted


def _born(pid: int) -> str:
    """What tells a process from a later one with its number, "" when there is none by it."""
    if WINDOWS and not windows_pid_alive(pid):
        return ""  # over, but Windows still tells when it started while anyone holds on to it
    if at := started(pid):
        return f"{at:.2f}"
    try:  # Linux: the 22nd field, counted from the end of the name, which can hold anything
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()[19]
    except (OSError, IndexError):
        return ""


def note(proc: subprocess.Popen) -> None:
    """Remember an agent's process for as long as it runs."""
    if not _noting:
        return
    file = DIR / str(proc.pid)
    try:
        if not (born := _born(proc.pid)):
            return
        DIR.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"born": born, "by": os.getpid(), "by_born": _born(os.getpid())}), encoding="utf-8")
    except OSError:
        return

    def gone() -> None:
        proc.wait()
        file.unlink(missing_ok=True)

    threading.Thread(target=gone, daemon=True).start()


def end(log=print) -> int:
    """Start noting, and end the agents of a Vision that is gone. How many there were."""
    global _noting
    _noting = True
    ended = 0
    for file in list(DIR.glob("*")) if DIR.is_dir() else []:
        try:
            pid, saved = int(file.name), json.loads(file.read_text(encoding="utf-8"))
            if saved["by_born"] and _born(int(saved["by"])) == saved["by_born"]:
                continue  # another Vision's, and it is still there
            if _born(pid) == saved["born"]:
                _terminate(pid)
                ended += 1
            file.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError) as e:
            log(f"a leftover agent ({file.name}) wasn't looked at: {e}")
    if ended:
        log(f"ended {ended} agent{'s' * (ended != 1)} still at work for a Vision that stopped")
    return ended


def _terminate(pid: int) -> None:
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    else:
        os.kill(pid, signal.SIGTERM)
