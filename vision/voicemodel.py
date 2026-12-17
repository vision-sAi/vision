"""The size of the voice model ([voice] model), switched from an app's Settings: GET and POST /voice/model,
`voice_model` frames.

A size that isn't on the computer yet is downloaded first, in a process of its own (`vision voice model <size>
--fetch`) so it can be stopped; the voice in use carries on meanwhile. Then it is saved and the server swaps the
loaded voice for it (Hub.voice_model_changed)."""
from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import threading
from typing import Callable

from vision.config import VOICE_MODELS, VoiceConfig, save_config_value
from vision.procs import WINDOWS, group_kwargs, kill_tree
from vision.voicesetup import models_dir, size_of

TICK_S = 1.0  # how often a download tells the apps how far it is
# What each size is called and is like, and its download in bytes (the PyTorch one; the Mac's are smaller).
ABOUT = {"1.7b": ("1.7B", "most natural", 4.5e9), "0.6b": ("0.6B", "faster, less GPU memory", 2.5e9)}


def choices() -> list[dict]:
    """The sizes as a setup offers them, before anything is installed."""
    return [{"id": size, "name": ABOUT[size][0], "note": ABOUT[size][1]} for size in VOICE_MODELS]


def switchable(voice: VoiceConfig) -> bool:
    """Whether [voice] model decides anything here: not for Orpheus, nor where mlx_model names a model itself."""
    return voice.engine == "qwen3" and not voice.mlx_model.strip()


def sized(voice: VoiceConfig, size: str) -> VoiceConfig:
    return dataclasses.replace(voice, model=size)


class VoiceModels:
    """One download at a time. `post` sends a frame to the apps, `log` writes to the server's log and `changed`
    is called once `voice.model` is another size."""

    def __init__(self, voice: VoiceConfig, post: Callable[[dict], None], log: Callable[[str], None],
                 changed: Callable[[], None]):
        self.voice, self._post, self._log, self._changed = voice, post, log, changed
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._fetching = ""  # the size being downloaded
        self._fetched = 0
        self._error = ""

    def payload(self) -> dict:
        """`model` is the size in use, `models` the ones to choose from (empty: nothing to choose here), `fetching`
        the one on its way with `fetched` and `total` bytes, `error` why the last download failed."""
        from vision.tts import models_present, voice_size

        models = []
        if switchable(self.voice):
            models = [{**c, "here": models_present(sized(self.voice, c["id"])), "bytes": int(ABOUT[c["id"]][2])} for c in choices()]
        return {"model": voice_size(self.voice), "models": models, "fetching": self._fetching,
                "fetched": self._fetched, "total": self._total(), "error": self._error}

    def _total(self) -> int:
        from vision.tts import uses_mlx

        return 0 if not self._fetching or uses_mlx(self.voice) else int(ABOUT[self._fetching][2])  # 0: not known

    def _tell(self) -> None:
        self._post({"type": "voice_model", **self.payload()})

    def choose(self, size: str) -> dict:
        """Use `size`, downloading it first if need be. The size in use stops a download and changes nothing."""
        from vision.tts import models_present, voice_size

        if size not in VOICE_MODELS:
            raise ValueError(f"unknown voice model {size!r} (have: {', '.join(VOICE_MODELS)})")
        if not switchable(self.voice):
            raise ValueError("the voice model is set in config.toml on this computer ([voice] engine or mlx_model)")
        with self._lock:
            if self._fetching == size:
                return self.payload()
            proc, self._proc, self._fetching, self._error, self._fetched = self._proc, None, "", "", 0
            here = size == voice_size(self.voice) or models_present(sized(self.voice, size))
            if not here:
                self._fetching = size
        if proc is not None:
            self._end(proc)
        if here:
            self._use(size)
        else:
            self._log(f"downloading the {ABOUT[size][0]} voice model")
            threading.Thread(target=self._fetch, args=(size,), daemon=True, name="voice-model").start()
        self._tell()
        return self.payload()

    def _use(self, size: str) -> None:
        from vision.tts import voice_size

        if size == voice_size(self.voice):
            return
        save_config_value("voice", "model", json.dumps(size))
        self.voice.model = size
        self._log(f"voice model → {ABOUT[size][0]}")
        self._changed()

    @staticmethod
    def _end(proc: subprocess.Popen) -> None:
        try:
            kill_tree(proc.pid, force=WINDOWS)
        except OSError:
            pass  # it finished by itself

    def _command(self, size: str) -> list[str]:
        return [sys.executable, "-P", "-m", "vision", "voice", "model", size, "--fetch"]

    def _fetch(self, size: str) -> None:
        from vision.tts import models_present, voice_repo

        wanted = sized(self.voice, size)
        folder = models_dir() / ("models--" + voice_repo(wanted).replace("/", "--"))
        said, proc = "", None
        try:
            proc = subprocess.Popen(self._command(size), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **group_kwargs())
            with self._lock:
                mine = self._fetching == size and self._proc is None
                if mine:
                    self._proc = proc
            if not mine:  # another was chosen between the click and here
                self._end(proc)
            lines: list[str] = []
            reader = threading.Thread(target=lambda: lines.extend(x.strip() for x in proc.stdout if x.strip()), daemon=True)
            reader.start()
            while True:
                try:
                    proc.wait(TICK_S)
                    break
                except subprocess.TimeoutExpired:
                    with self._lock:
                        if self._proc is not proc:
                            continue
                        self._fetched = size_of(folder)
                    self._tell()
            reader.join(5)
            said = lines[-1] if lines else ""
        except OSError as e:
            said = str(e)
        with self._lock:
            if self._fetching != size or (proc is not None and self._proc is not proc):
                return  # stopped, or another took its place
            self._proc, self._fetching, self._fetched = None, "", 0
            got = models_present(wanted)
            if not got:
                self._error = said[:300] or "The download stopped."
        if got:
            try:
                self._use(size)
            except Exception as e:  # noqa: BLE001 - config.toml not writable
                self._error = f"Could not save it: {e}"
        else:
            self._log(f"the {ABOUT[size][0]} voice model did not download: {self._error}")
        self._tell()
