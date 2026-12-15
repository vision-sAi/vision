"""Entry point for `vision` and `python -m vision`."""
from __future__ import annotations

import os
import sys

# Optional packages and the extra that brings each one in (see [project.optional-dependencies]).
_EXTRAS = {
    "numpy": "voice",
    "sounddevice": "voice",
    "soundfile": "voice",
    "faster_whisper": "voice",
    "ctranslate2": "voice",
    "webrtcvad": "voice",
    "onnxruntime": "voice",
    "qwen_tts": "voice",
    "torch": "voice",
    "transformers": "voice",
    "fastapi": "serve",
    "starlette": "serve",
    "uvicorn": "serve",
    "qrcode": "serve",
    "multipart": "serve",
    "cryptography": "weather",
}


def _hf_without_symlinks() -> None:
    """Have Hugging Face's cache keep plain files on Windows, never symlinks.

    Its own check (one test link in the model's folder) can pass and the real links still fail with
    WinError 1314 when the user is neither an administrator nor in Developer Mode, which stopped voice setup
    part way through. Without links a new file is moved into place rather than copied, so it takes no more
    room. The switch is made as huggingface_hub loads, so starting `vision` doesn't import it."""
    import importlib.abc
    import importlib.util

    target = "huggingface_hub.file_download"

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target_module=None):
            if name != target:
                return None
            sys.meta_path.remove(self)  # find the real spec, then wrap its loader
            spec = importlib.util.find_spec(name)
            if spec is None or spec.loader is None:
                return spec
            run_module = spec.loader.exec_module

            def exec_module(module):
                run_module(module)
                module.are_symlinks_supported = lambda cache_dir=None: False

            spec.loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, Finder())


def run() -> None:
    """Run the CLI; a missing optional dependency becomes an install hint instead of a traceback."""
    if sys.platform == "win32":  # a pipe or a log file gets the code page otherwise, and "◆" stops the program
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
        # Windows only lets an administrator (or Developer Mode) make symlinks. Hugging Face's cache works
        # without them, and would otherwise print a paragraph about it for every model fetched.
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        _hf_without_symlinks()
    try:
        from vision.cli import main

        main()
    except ModuleNotFoundError as e:
        extra = _EXTRAS.get((e.name or "").split(".")[0])
        if extra is None:
            raise
        from vision.install import extra_hint

        install = extra_hint(extra)
        print(
            f"vision: this needs the optional '{extra}' dependencies ({e.name} is not installed).\n"
            f"Install them with:  {install}",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    run()
