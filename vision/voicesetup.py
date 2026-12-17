"""Setting up the voice from an app: what `vision voice setup` does in a terminal, run by `vision serve` for
a Set up voice button (GET and POST /voice/setup, POST /voice/setup/stop, `voice_setup` frames).

The server runs the same installer the terminal does (install.voice_install_cmd), reads the lines it prints
for how far it is, and restarts itself once the voice is in and every reply has finished: the packages it has
just installed belong to the Python it is running on. Standard library only until the voice is there."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from vision import install
from vision.procs import WINDOWS, group_kwargs, kill_tree

TICK_S = 1.0  # how often a running setup tells the apps how far it is
NO_HARDWARE = ("The voice needs an Apple Silicon Mac or an NVIDIA graphics card to keep up with speech, "
               "and this computer has neither.")
# What the installer prints when it moves on, and the step that begins there. The first is "packages".
_STEPS = ((re.compile(r"fetching the speech models"), "models"),
          (re.compile(r"designing (it|the voice)"), "voice"),
          (re.compile(r"voice \S+ saved in"), "ears"))
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def complete(voice) -> bool:
    """Whether everything the setup fetches for `voice` ([voice]) is here. The packages alone aren't enough:
    a setup stopped half way leaves them with no speech models, or no voice to speak in."""
    if install.voice_backend() is None:
        return False
    try:
        from vision.config import VOICE_DESIGNS, saved_voices
        from vision.tts import models_present

        if not models_present(voice):
            return False
    except ImportError:  # half the packages
        return False
    return voice.engine != "qwen3" or voice.voice not in VOICE_DESIGNS or voice.voice in saved_voices()


def models_dir() -> Path:
    """Where Hugging Face keeps what it downloads, worked out as it does, before it is installed."""
    if cache := os.environ.get("HF_HUB_CACHE"):
        return Path(cache)
    home = os.environ.get("HF_HOME") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huggingface"
    return Path(home) / "hub"


def size_of(folder: Path) -> int:
    """Bytes of the real files under `folder` (its symlinks point at others in it)."""
    total = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            try:
                path = os.path.join(root, name)
                if not os.path.islink(path):
                    total += os.path.getsize(path)
            except OSError:
                pass  # a part file renamed meanwhile
    return total


class VoiceSetup:
    """One installer at a time. `post` sends a frame to the apps, `log` writes to the server's log, and
    `done` is called from the setup's thread once the voice is in. `before`, when given, runs just before the
    installer starts: the server lets go of its own voice there, since the installer loads one on the GPU."""

    def __init__(self, post: Callable[[dict], None], log: Callable[[str], None], done: Callable[[], None],
                 before: Callable[[], None] | None = None):
        self._post, self._log, self._done, self._before = post, log, done, before
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._stopped = False
        self._hardware: tuple | None = None  # (install.voice_hardware(),), asked once: it runs nvidia-smi
        self.state = ""  # "", "installing", "restarting", "failed"
        self._step = self._detail = self._error = ""
        self._started = 0.0
        self._fetched = 0

    @property
    def running(self) -> bool:
        return self.state == "installing"

    def hardware(self) -> tuple[str, str] | None:
        if self._hardware is None:
            self._hardware = (install.voice_hardware(),)
        return self._hardware[0]

    def status(self, voice) -> dict:
        """What an app's voice page shows. `state`: "ready" (the voice is in), "offered" (it can be set up),
        "unavailable" (`reason` says why not), "installing", "restarting" or "failed" (`error`; it can be tried
        again)."""
        if self.state in ("installing", "restarting"):
            return self.progress()
        if complete(voice):
            return {"state": "ready"}
        hw = self.hardware()
        if hw is None:
            if install.voice_backend():  # the CPU build, put in by hand: slow, and theirs to choose
                return {"state": "ready"}
            return {"state": "unavailable", "reason": NO_HARDWARE}
        backend, what = hw
        if install.voice_install_cmd(backend) is None:  # a bare pip install: no checkout to install from
            return {"state": "unavailable", "reason": f"Set it up on the computer itself: {install.setup_hint(backend)}"}
        offer = {"hardware": what, "download": install.VOICE_DOWNLOAD[backend], "warnings": install.voice_warnings(what)}
        if backend == "nvidia" and voice.engine == "qwen3":  # a Mac is timed by its setup, and given what suits it
            from vision.voicemodel import choices

            offer["models"] = [{**c, "download": install.voice_download(backend, c["id"])} for c in choices()]
            offer["model"] = install.suggested_model(what)
        if self.state == "failed":
            return {"state": "failed", "error": self._error, **offer}
        return {"state": "offered", **offer}

    def progress(self) -> dict:
        """The frame's body: `step` ("packages", "models", "voice", "ears"), the installer's last line while it
        installs packages, and how much of the speech models has arrived."""
        return {"state": self.state, "step": self._step, "detail": self._detail, "error": self._error,
                "elapsed_s": int(time.time() - self._started), "fetched": self._fetched}

    def start(self, voice, model: str = "") -> dict:
        """Begin, unless it is running already or there is nothing to set up. `model`: the size of voice model to set
        up with, saved first because the installer reads it from the config. Returns the status."""
        now = self.status(voice)
        if now["state"] not in ("offered", "failed"):
            return now
        if model and model != voice.model and model in [m["id"] for m in now.get("models", [])]:
            from vision.config import save_config_value

            save_config_value("voice", "model", json.dumps(model))
            voice.model = model
        cmd = install.voice_install_cmd(self.hardware()[0])
        with self._lock:
            if self.running:
                return self.progress()
            self.state, self._stopped = "installing", False
            self._step, self._detail, self._error = "packages", "", ""
            self._started, self._fetched = time.time(), 0
        self._log("voice setup started from an app")
        if self._before is not None:
            try:
                self._before()
            except Exception as e:  # noqa: BLE001 - the installer says so itself if the GPU is still taken
                self._log(f"could not free the voice for the setup: {e}")
        begun = self.progress()
        self._tell()  # before the thread: an installer that can't even start would tell of its failure first
        threading.Thread(target=self._run, args=(cmd,), daemon=True, name="voice-setup").start()
        return begun

    def stop(self) -> None:
        """Stop the installer. What it has downloaded stays, so starting again goes on from there."""
        with self._lock:
            if not self.running:
                return
            self._stopped = True
            proc = self._proc
        if proc is not None:
            self._end(proc)

    @staticmethod
    def _end(proc: subprocess.Popen) -> None:
        try:
            kill_tree(proc.pid, force=WINDOWS)
        except OSError:
            pass  # it finished by itself

    def _tell(self) -> None:
        self._post({"type": "voice_setup", **self.progress()})

    def _env(self) -> dict:
        # A service starts with a bare PATH: uv's folder, and Homebrew's on a Mac, are added.
        extra = [str(Path.home() / ".local" / "bin")] + ([] if WINDOWS else ["/opt/homebrew/bin", "/usr/local/bin"])
        return {**os.environ, "PATH": os.pathsep.join([os.environ.get("PATH", ""), *extra]),
                "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1", "COLUMNS": "200"}

    def _run(self, cmd: list[str]) -> None:
        lines: list[str] = []
        code = -1
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", env=self._env(), **group_kwargs())
            with self._lock:
                self._proc = proc
                stopped = self._stopped
            if stopped:  # between start() and here
                self._end(proc)
            finished = threading.Event()
            threading.Thread(target=self._watch, args=(finished,), daemon=True, name="voice-setup-watch").start()
            try:
                with proc.stdout:
                    for raw in proc.stdout:
                        self._line(raw, lines)
                code = proc.wait()
            finally:
                finished.set()
        except OSError as e:
            lines.append(str(e))
        self._finish(code, lines)

    def _line(self, raw: str, lines: list[str]) -> None:
        line = _ANSI.sub("", raw).strip()
        if not line:
            return
        lines.append(line)
        del lines[:-40]
        if self._step == "packages":  # after that they are the model libraries' chatter
            self._detail = line.removeprefix("vision setup:").strip()[:160]
        for seen, step in _STEPS:
            if seen.search(line):
                self._step, self._detail = step, ""

    def _watch(self, finished: threading.Event) -> None:
        folder = models_dir()
        before, told = size_of(folder), None
        while not finished.wait(TICK_S):
            if self._step != "packages":
                self._fetched = max(0, size_of(folder) - before)
            now = (self._step, self._detail, self._fetched)
            if now != told:
                told = now
                self._tell()

    def _finish(self, code: int, lines: list[str]) -> None:
        with self._lock:
            self._proc = None
            stopped = self._stopped
            if stopped:
                self.state = ""
            elif code == 0:
                self.state = "restarting"
            else:
                self.state = "failed"
                self._error = failure(lines)
        if stopped:
            self._log("voice setup stopped")
        elif code == 0:
            self._log("voice setup finished")
        else:
            self._log("voice setup failed:\n    " + "\n    ".join(lines[-15:]))
        self._tell()
        self._done()


def failure(lines: list[str]) -> str:
    """What went wrong, for the page: the last error printed, and what the installer itself said about it (it
    says something and exits, so that is its last line)."""
    error = next((line for line in reversed(lines) if re.match(r"error\b|\w*Error\b|✗|fatal\b", line)), "")
    said = lines[-1] if lines and lines[-1].startswith("vision setup:") else ""
    said = "" if re.search(r"fetching|installing|removing", said) else said.removeprefix("vision setup:").strip()
    return "\n".join(part[:300] for part in (error, said) if part) or (
        lines[-1][:300] if lines else "The installer stopped without saying why.")
