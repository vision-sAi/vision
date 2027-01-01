"""Which optional builds are installed and how to add one. Standard library only: `vision.__main__` uses it
to turn a missing dependency into an install hint before anything heavy has imported."""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from vision.procs import WINDOWS, powershell, quote

ROOT = Path(__file__).resolve().parents[1]  # the checkout, when Vision runs from one
SETUP = ROOT / "scripts" / ("setup.ps1" if WINDOWS else "setup.sh")


def _path(p: Path) -> str:
    """A path to paste into a shell: ~ for the home directory, quoted when it has to be."""
    if WINDOWS:  # cmd.exe doesn't expand ~
        return quote(str(p))
    home = Path.home()
    try:
        rel = p.relative_to(home)
    except ValueError:
        return shlex.quote(str(p))
    quoted = shlex.quote(str(rel))
    return f"~/{rel}" if quoted == str(rel) else shlex.quote(str(p))


def installer_env() -> dict:
    """The environment for an installer `vision serve` runs for an app. A service starts with a bare PATH: uv's
    folder, and Homebrew's on a Mac, are added."""
    extra = [str(Path.home() / ".local" / "bin")] + ([] if WINDOWS else ["/opt/homebrew/bin", "/usr/local/bin"])
    return {**os.environ, "PATH": os.pathsep.join([os.environ.get("PATH", ""), *extra]),
            "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1", "COLUMNS": "200"}


def voice_backend() -> str | None:
    """Which voice build is installed: "mac" (voice-mac), "nvidia" (voice-nvidia), "cpu" (voice-cpu) or None.

    Read from package metadata, so it never imports torch and packages an earlier build left behind
    don't count: mlx-audio means the Mac build (a switch from voice-cpu leaves torch behind); otherwise
    PyPI's Linux torch requires the CUDA libraries, the CPU index's torch (and macOS's) doesn't. Windows'
    CUDA torch carries them inside and says so in its version (2.14.1+cu130).
    """
    from importlib.metadata import PackageNotFoundError, requires, version

    if sys.platform == "darwin":
        try:
            version("mlx-audio")
            return "mac"
        except PackageNotFoundError:
            pass
    try:
        v = version("torch")
    except PackageNotFoundError:
        return None
    if sys.platform == "win32":
        return "nvidia" if "+cu" in v else "cpu"
    if "+cpu" in v or not sys.platform.startswith("linux"):
        return "cpu"
    deps = requires("torch") or []
    return "nvidia" if any(d.startswith(("nvidia-", "cuda-toolkit")) for d in deps) else "cpu"


def voice_hardware() -> tuple[str, str] | None:
    """What this machine can run the voice on in real time: ("mac", chip) on Apple Silicon, ("nvidia",
    "RTX 4070 · 12 GB") with an NVIDIA card on Linux or Windows, or None (the voice would run on the CPU, several
    times slower than real time)."""
    import platform
    import shutil
    import subprocess

    if sys.platform == "darwin":
        return ("mac", "Apple Silicon") if platform.machine() == "arm64" else None
    if not sys.platform.startswith(("linux", "win32")) or not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    name, _, mem = out[0].partition(",")
    name = name.strip().removeprefix("NVIDIA ").removeprefix("GeForce ")
    return ("nvidia", f"{name} · {round(int(mem) / 1024)} GB" if mem.strip().isdigit() else name)


VOICE_MIN_VRAM_GB = 8  # under this the voice and Whisper don't both fit on the card
VOICE_DOWNLOAD = {"mac": "about 1 GB of packages and up to 10 GB of speech models",
                  "nvidia": "about 6 GB of packages and 10 GB of speech models"}
VOICE_ROOMY_GB = 12  # under this the small voice model is the one suggested: the full one fills an 8 GB card


def voice_download(backend: str, model: str) -> str:
    """VOICE_DOWNLOAD with the voice model of that size ([voice] model)."""
    return VOICE_DOWNLOAD[backend].replace("10 GB", "8 GB") if backend == "nvidia" and model == "0.6b" else VOICE_DOWNLOAD[backend]


def suggested_model(what: str) -> str:
    """The size of voice model for the card `what` describes (voice_hardware's description)."""
    import re

    gb = re.search(r"· (\d+) GB", what)
    return "0.6b" if gb and int(gb.group(1)) < VOICE_ROOMY_GB else "1.7b"


def voice_warnings(what: str) -> list[str]:
    """What to know before setting the voice up on `what` (voice_hardware's description): a small card, a full disk."""
    import re
    import shutil

    out = []
    gb = re.search(r"· (\d+) GB", what)
    if gb and int(gb.group(1)) < VOICE_MIN_VRAM_GB:
        out.append(f"That card has {gb.group(1)} GB of memory and the voice wants {VOICE_MIN_VRAM_GB}, so it may stutter.")
    free = shutil.disk_usage(Path.home()).free / 1e9
    if free < 20:
        out.append(f"Only {free:.0f} GB of disk is free; the voice needs most of that.")
    return out


def voice_install_cmd(backend: str) -> list[str] | None:
    """The command that installs the voice build and its speech models with no questions asked, when
    Vision runs from a checkout (the installer's, or a clone); None for a bare pip install."""
    if not SETUP.exists():
        return None
    if WINDOWS:
        return [powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SETUP), "-Voice", backend]
    return [str(SETUP), "--voice", f"--{backend}", "--yes", "--no-doctor"]


def setup_hint(backend: str = "") -> str:
    """The command that installs the voice, optionally for a given backend, runnable from any directory."""
    flag = {"cpu": " --cpu", "nvidia": " --nvidia", "mac": " --mac"}.get(backend, "")
    if SETUP.exists() and WINDOWS:  # through powershell: .ps1 files don't run by name under the default policy
        return f"powershell -ExecutionPolicy Bypass -File {_path(SETUP)} -Voice {backend or 'auto'}"
    if SETUP.exists():
        return f"{_path(SETUP)} --voice{flag}"
    # Installed without a checkout: uv, not pip, because only uv reads the torch sources in pyproject.toml.
    if backend:
        return f"uv pip install 'vision[voice-{backend}]'"
    return (
        "uv pip install 'vision[voice-nvidia]' (NVIDIA GPU), 'vision[voice-mac]' (Apple Silicon) "
        "or 'vision[voice-cpu]' (anything else)"
    )


def sync_command(extra: str) -> str:
    """One extra added to the environment Vision is running from, with no questions asked (the guided
    setup runs it after a yes). In a checkout that is uv against the lock file; otherwise pip."""
    if SETUP.exists():
        import shutil

        local = Path.home() / ".local" / "bin" / "uv"  # where uv's installer puts it, on PATH or not
        uv = "uv" if shutil.which("uv") or not local.exists() else _path(local)
        return f"{uv} sync --project {_path(ROOT)} --frozen --inexact --extra {extra}"
    return f"{quote(sys.executable)} -m pip install {quote(f'vision[{extra}]')}"


def extra_hint(extra: str) -> str:
    """The command that installs one optional extra ("voice", "serve", "weather")."""
    if extra == "voice":
        return "vision voice setup" if SETUP.exists() else setup_hint()
    if SETUP.exists():
        if extra == "serve" and not WINDOWS:
            return f"{_path(SETUP)} --serve"
        return f"uv sync --project {_path(ROOT)} --frozen --inexact --extra {extra}"
    return f"pip install 'vision[{extra}]'"
