"""`vision serve` as a background service, so the phone finds Vision whenever the computer is on:
a systemd user unit on Linux, a launchd agent on macOS, a login entry on Windows that starts a small
supervisor (supervise, below). `vision service install | remove | status`, and the phone step of the
first run (vision/onboard.py) offers it.

The service runs this checkout's interpreter with the PATH of the shell that installed it, because
the provider CLIs (claude, codex, grok) usually live in ~/.local/bin or under a version manager, and
neither systemd nor launchd would find them there. No root: all three are per-user."""
from __future__ import annotations

import json
import ntpath
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

from vision.config import CONFIG_DIR, STATE_DIR
from vision.procs import WINDOWS, kill_tree, windows_image, windows_pid_alive

UNIT = "vision.service"
LABEL = "com.vision.serve"
LOG = STATE_DIR / "serve.log"  # macOS and Windows; on Linux the journal has it (journalctl --user -u vision)
PIDS = STATE_DIR / "service-pids.json"  # Windows: the supervisor's and the server's, as nothing else keeps them
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RESTART = 75  # Windows: how `vision restart` asks the supervisor for a fresh server
# Set in the unit: `vision serve` then waits for a server that is already up to go away and takes over
# (see wait_while), where a failed exit would have either manager start it again every few seconds.
ENV = "VISION_SERVICE"


class ServiceError(Exception):
    pass


def kind() -> str | None:
    """"systemd", "launchd", "runkey", or None when this machine has none for the user."""
    if WINDOWS:
        return "runkey"
    if sys.platform == "darwin":
        return "launchd" if shutil.which("launchctl") else None
    if sys.platform.startswith("linux") and shutil.which("systemctl"):
        return "systemd"
    return None


def unit_path() -> Path:
    if WINDOWS:
        return CONFIG_DIR / "service.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user" / UNIT


def command() -> list[str]:
    """What the service runs: this interpreter's `vision serve`, with no QR (nobody is looking)."""
    return [sys.executable, "-m", "vision", "serve", "--no-qr"]


def systemd_unit(argv: list[str], path: str) -> str:
    pct = lambda text: text.replace("%", "%%")  # noqa: E731 - systemd expands % specifiers in both lines
    return f"""[Unit]
Description=Vision (vision serve, for the Vision Remote app)

[Service]
ExecStart={pct(" ".join(shlex.quote(a) for a in argv))}
WorkingDirectory=%h
Environment="PATH={pct(path)}"
Environment="{ENV}=1"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""


def launchd_plist(argv: list[str], path: str) -> str:
    args = "\n".join(f"    <string>{escape(a)}</string>" for a in argv)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
{args}
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>{escape(path)}</string>
    <key>{ENV}</key><string>1</string>
  </dict>
  <key>WorkingDirectory</key><string>{escape(str(Path.home()))}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{escape(str(LOG))}</string>
  <key>StandardErrorPath</key><string>{escape(str(LOG))}</string>
</dict>
</plist>
"""


def _set_login_entry(argv: list[str] | None) -> None:
    """Windows: start `argv` at every login, or stop doing so. A Run entry needs no admin rights."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if argv:
            winreg.SetValueEx(key, "Vision", 0, winreg.REG_SZ, subprocess.list2cmdline(argv))
            return
        try:
            winreg.DeleteValue(key, "Vision")
        except FileNotFoundError:
            pass


def _supervisor() -> list[str]:
    """pythonw: no console window at login."""
    return [str(Path(sys.executable).with_name("pythonw.exe")), "-P", "-m", "vision.service"]


def _start_supervisor() -> None:
    subprocess.Popen(_supervisor(), cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def _pids() -> dict:
    try:
        return json.loads(PIDS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _registry_path() -> list[str]:
    """Windows: the PATH a new login gets, the system's then the user's, from the registry. The shell that
    ran `vision service install` may have had a cut-down one (the desktop app's setup passed on only
    ~/.local/bin), and a server without git can't count its version or see an update."""
    import winreg

    found: list[str] = []
    for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(hive, key) as k:
                value, _ = winreg.QueryValueEx(k, "Path")
        except OSError:
            continue
        found += [os.path.expandvars(d) for d in str(value).split(";") if d]
    return found


def full_path(saved: str) -> str:
    """Windows: `saved` with the registry's PATH entries it lacks after it, so the service always has the
    login's own tools (git, the brains' CLIs) whatever shell installed it. Windows separators and case
    (`;`, ntpath) on any host, so the tests mean the same on Linux CI."""
    entries = [d for d in saved.split(";") if d]
    try:
        extra = _registry_path()
    except Exception:  # noqa: BLE001 - no registry to read: the saved PATH stands
        extra = []
    seen = {ntpath.normcase(ntpath.normpath(d)) for d in entries}
    for d in extra:
        key = ntpath.normcase(ntpath.normpath(d))
        if key not in seen:
            seen.add(key)
            entries.append(d)
    return ";".join(entries)


def supervise(sleep: Callable[[float], None] = time.sleep) -> None:
    """Windows: what systemd and launchd do elsewhere. Keeps `vision serve` going on the PATH saved at
    install, with the login's own PATH added (full_path), read again for each server so that a restart
    finds what was installed since (git, a brain's CLI). The server gets a hidden console of its own,
    which every brain it starts then shares; without one, each of them would flash a console window on
    the screen."""
    saved = json.loads(unit_path().read_text(encoding="utf-8"))["path"]
    argv = [str(Path(sys.executable).with_name("python.exe")), *command()[1:]]
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        env = {**os.environ, "PATH": full_path(saved), ENV: "1"}
        with open(LOG, "a", encoding="utf-8") as log:
            proc = subprocess.Popen(argv, cwd=Path.home(), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        PIDS.write_text(json.dumps({"supervisor": os.getpid(), "server": proc.pid}), encoding="utf-8")
        code = proc.wait()
        if code == 0:
            PIDS.unlink(missing_ok=True)
            return
        if code != RESTART:
            sleep(5)


def stay_awake(pid: int | None = None, popen: Callable[..., object] = subprocess.Popen) -> object | None:
    """macOS: keep the computer from sleeping while `vision serve` (pid, default this process) runs, or the
    phone loses it the moment the display has been off a few minutes. `caffeinate -s` holds a system-sleep
    assertion only while on AC power, so a Mac on battery still sleeps; `-w` makes caffeinate exit with
    the server, so nothing is left to clean up. Returns the caffeinate process, or None when not applicable."""
    if sys.platform != "darwin":
        return None
    exe = shutil.which("caffeinate") or ("/usr/bin/caffeinate" if os.path.exists("/usr/bin/caffeinate") else None)
    if exe is None:
        return None
    try:
        return popen([exe, "-s", "-w", str(pid or os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


def wait_while(busy: Callable[[], bool], poll: float = 2.0, sleep: Callable[[float], None] = time.sleep) -> None:
    """Sit quietly until `busy` says no: the service, started while another `vision serve` holds the port
    (one open in a terminal, or the last install's still stopping), serves once that one is gone."""
    while busy():
        sleep(poll)


def _run(*cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ServiceError(f"`{' '.join(cmd)}` could not run: {e}") from e
    if check and r.returncode != 0:
        raise ServiceError(f"`{' '.join(cmd)}` failed: {(r.stderr or r.stdout).strip() or f'exit status {r.returncode}'}")
    return r


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _bootout(limit: float = 30, poll: float = 0.25) -> None:
    """macOS: stop the agent and wait until launchd has let go of it. `bootout` can return while the server is still
    closing, and a `bootstrap` before it is gone fails ("5: Input/output error") and leaves nothing running. launchd
    kills what hasn't closed after 20 seconds, so `limit` is past that."""
    _run("launchctl", "bootout", f"{_domain()}/{LABEL}", check=False)  # fails when there is none, or it is still closing
    end = time.monotonic() + limit
    while running():
        if time.monotonic() >= end:
            raise ServiceError("the background service didn't stop; try again in a moment")
        time.sleep(poll)


def installed() -> bool:
    return unit_path().exists()


def running() -> bool:
    k = kind()
    if k == "runkey":
        return pid() is not None
    if k == "systemd":
        return _run("systemctl", "--user", "is-active", "--quiet", UNIT, check=False).returncode == 0
    if k == "launchd":
        return _run("launchctl", "print", f"{_domain()}/{LABEL}", check=False).returncode == 0
    return False


def pid() -> int | None:
    """The service's process, or None when it is not running (or there is no service manager)."""
    import re

    k = kind()
    if k == "runkey":
        server = _pids().get("server")
        return server if server and windows_pid_alive(server) else None
    if k == "systemd":
        out = _run("systemctl", "--user", "show", "--property=MainPID", "--value", UNIT, check=False).stdout.strip()
        return int(out) if out.isdigit() and int(out) > 0 else None
    if k == "launchd":
        m = re.search(r"^\s*pid = (\d+)", _run("launchctl", "print", f"{_domain()}/{LABEL}", check=False).stdout, re.M)
        return int(m.group(1)) if m else None
    return None


def waiting(server: dict | None) -> bool:
    """Whether the service is up but only waiting: another `vision serve` (one in a terminal) holds the
    port, and the service takes over when that one stops. `server` is remote.running_server().

    The server says whether the service started it. Comparing pids can't tell on Windows: the supervisor
    starts the venv's python.exe, a launcher that runs the real interpreter as its child, so the pid it
    saves is never the server's. A descriptor from before the flag falls back to the pids."""
    mine = pid()
    if not (server and running() and mine is not None):
        return False
    ours = server.get("service")
    return not ours if ours is not None else server.get("pid") != mine


def stop() -> None:
    """Stop the service for now; it stays installed (start() brings it back, and so does the next login)."""
    if kind() == "runkey":
        supervisor = _pids().get("supervisor")
        if supervisor and Path(windows_image(supervisor)).stem.lower() in ("python", "pythonw"):
            try:
                kill_tree(supervisor)
            except OSError as e:
                raise ServiceError(f"couldn't stop it: {e}") from e
        PIDS.unlink(missing_ok=True)
    elif kind() == "systemd":
        _run("systemctl", "--user", "stop", UNIT)
    elif kind() == "launchd":
        _bootout()


def start() -> None:
    if kind() == "runkey":
        _start_supervisor()
    elif kind() == "systemd":
        _run("systemctl", "--user", "start", UNIT)
    elif kind() == "launchd":
        _run("launchctl", "bootstrap", _domain(), str(unit_path()))


def install() -> Path:
    """Write the unit and start it now and at every login. Returns where the unit is. Raises ServiceError."""
    k = kind()
    if k is None:
        raise ServiceError("no user service manager here (systemd on Linux, launchd on macOS); run `vision serve` in a terminal instead")
    from vision.brain import without_shims

    path, env_path = unit_path(), without_shims(os.environ.get("PATH", ""))  # installed from inside a turn, too
    path.parent.mkdir(parents=True, exist_ok=True)
    if k == "runkey":
        stop()  # an earlier install, if any
        path.write_text(json.dumps({"path": without_shims(full_path(env_path))}), encoding="utf-8")
        _set_login_entry(_supervisor())
        _start_supervisor()
    elif k == "systemd":
        path.write_text(systemd_unit(command(), env_path), encoding="utf-8")
        _run("systemctl", "--user", "daemon-reload")
        _run("systemctl", "--user", "enable", UNIT)
        _run("systemctl", "--user", "restart", UNIT)
    else:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _bootout()  # an earlier install, if any
        path.write_text(launchd_plist(command(), env_path), encoding="utf-8")
        _run("launchctl", "bootstrap", _domain(), str(path))
    return path


def remove() -> bool:
    """Stop it and take the unit away. False when there was none."""
    k, path = kind(), unit_path()
    if not path.exists():
        return False
    if k == "runkey":
        stop()
        _set_login_entry(None)
    elif k == "systemd":
        _run("systemctl", "--user", "disable", "--now", UNIT, check=False)
    elif k == "launchd":
        _bootout()
    path.unlink()
    if k == "systemd":
        _run("systemctl", "--user", "daemon-reload", check=False)
    return True


def logs_hint() -> str:
    """Where its output goes, as something to run."""
    if WINDOWS:
        return f'Get-Content -Wait "{LOG}"'
    return f"tail -f {LOG}" if sys.platform == "darwin" else "journalctl --user -u vision -f"


def lingers() -> bool | None:
    """systemd only: whether the service keeps running with nobody logged in (None: not systemd, or unknown)."""
    if kind() != "systemd":
        return None
    user = os.environ.get("USER") or ""
    r = _run("loginctl", "show-user", user, "--property=Linger", check=False) if user and shutil.which("loginctl") else None
    if r is None or r.returncode != 0:
        return None
    return r.stdout.strip().endswith("=yes")


if __name__ == "__main__":
    supervise()
