"""The voice on Windows: its setup script, which devices are offered, the NVIDIA libraries, the quiet load."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent

# A stand-in for uv: `pip list` prints the packages in %FAKE_FREEZE%, and every call is logged to %FAKE_LOG%.
FAKE_UV = """@echo off
echo %*>> "%FAKE_LOG%"
if "%1 %2"=="pip list" for %%p in (%FAKE_FREEZE%) do echo %%p==1.0
exit /b 0
"""


def fake_sounddevice():
    """Two microphones and a speaker, as PortAudio lists them on Windows: once per sound system."""
    apis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
    devices = []
    for api in range(2):
        if api == 0:
            devices.append({"name": "Microsoft Sound Mapper - Input", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 0})
        for name, ins, outs in (("Microphone (Blue)", 1, 0), ("Headset (USB)", 1, 0), ("Speakers (Realtek)", 0, 2)):
            devices.append({"name": name, "hostapi": api, "max_input_channels": ins, "max_output_channels": outs})
    return types.SimpleNamespace(default=types.SimpleNamespace(hostapi=0), query_devices=lambda: devices,
                                 query_hostapis=lambda i: apis[i])


class DeviceListTests(unittest.TestCase):
    def test_each_device_is_offered_once_and_by_name(self):
        from vision import config

        with patch.dict(sys.modules, {"sounddevice": fake_sounddevice()}), patch.object(config, "pipewire_nodes", return_value=[]), \
                patch.object(config.sys, "platform", "win32"):
            self.assertEqual([value for value, _, _ in config.input_device_choices()], ["", "Microphone (Blue)", "Headset (USB)"])
            self.assertEqual([value for value, _, _ in config.output_device_choices()], ["", "Speakers (Realtek)"])
            self.assertNotIn("PipeWire", config.input_device_choices()[0][2])


class WhisperWarmUpTests(unittest.TestCase):
    def test_loading_runs_the_model_so_a_missing_library_falls_back_to_the_cpu(self):
        """faster-whisper answers with a generator: until it is read, nothing has run on the GPU."""
        from vision import stt
        from vision.config import ListenConfig

        class Model:
            def __init__(self, name, device, compute_type):
                self.device = device

            def transcribe(self, _audio, **_options):
                def segments():
                    if self.device == "cuda":
                        raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
                    yield None

                return segments(), None

        with patch.dict(sys.modules, {"faster_whisper": types.SimpleNamespace(WhisperModel=Model)}), \
                patch.object(stt, "_preload_cuda_libs"), patch.object(stt, "mlx_whisper_repo", return_value=None):
            ears = stt.Transcriber(ListenConfig())
            ears.load(quiet=True)
        self.assertEqual(ears.device, "cpu/small.en")


class PreloadTests(unittest.TestCase):
    """torch and CTranslate2 both bring a cudnn64_9.dll, and torch won't import after the other one."""

    def test_on_windows_the_libraries_load_before_faster_whisper_is_imported(self):
        from vision import stt
        from vision.config import ListenConfig

        order = []

        class FasterWhisper(types.ModuleType):
            def __getattr__(self, name):
                if name != "WhisperModel":
                    raise AttributeError(name)
                order.append("import")
                raise ImportError(name)

        with patch.dict(sys.modules, {"faster_whisper": FasterWhisper("faster_whisper")}), patch.object(stt, "WINDOWS", True),                 patch.object(stt, "mlx_whisper_repo", return_value=None),                 patch.object(stt, "_preload_cuda_libs", side_effect=lambda: order.append("preload")):
            with self.assertRaises(ImportError):
                stt.Transcriber(ListenConfig()).load(quiet=True)
        self.assertEqual(order[:2], ["preload", "import"])

    def test_torchs_cudnn_is_loaded_first_and_its_cpu_build_has_none(self):
        from vision import cuda

        with tempfile.TemporaryDirectory() as d:
            lib = Path(d) / "torch" / "lib"
            lib.mkdir(parents=True)
            spec = types.SimpleNamespace(submodule_search_locations=[str(lib.parent)])
            loaded = []
            with patch("importlib.util.find_spec", return_value=spec),                     patch.object(cuda, "_load", side_effect=lambda p: loaded.append(Path(p).name)):
                cuda._preload_torch_cudnn()
                self.assertEqual(loaded, [])
                for name in ("cudnn_ops64_9.dll", "cudnn64_9.dll", "torch_cuda.dll"):
                    (lib / name).touch()
                cuda._preload_torch_cudnn()
            self.assertEqual(loaded, ["cudnn64_9.dll", "cudnn_ops64_9.dll"])


@unittest.skipUnless(os.name == "nt", "Windows")
class QuietLoadTests(unittest.TestCase):
    def test_the_console_handle_survives_and_nothing_is_printed(self):
        """Run in a process of its own, as it is about that process's standard output."""
        code = (
            "import ctypes, msvcrt, subprocess, sys\n"
            "from vision.tts import _quiet\n"
            "k = ctypes.WinDLL('kernel32'); k.GetStdHandle.restype = ctypes.c_void_p\n"
            "before = (k.GetStdHandle(-11 & 0xFFFFFFFF), msvcrt.get_osfhandle(1))\n"
            "with _quiet():\n"
            "    print('python noise'); subprocess.run('echo child noise', shell=True)\n"
            "    assert msvcrt.get_osfhandle(1) == before[1]\n"
            "assert (k.GetStdHandle(-11 & 0xFFFFFFFF), msvcrt.get_osfhandle(1)) == before\n"
            "print('done')\n"
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=REPO, timeout=60)
        self.assertEqual((r.stdout.split(), r.returncode), (["done"], 0), r.stdout + r.stderr)


@unittest.skipUnless(os.name == "nt", "setup.ps1 and install.ps1 are the Windows installers")
class ScriptTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name) / "app"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / ".venv" / "Scripts").mkdir(parents=True)
        # for the environment's Python, a program that ends at once whatever it is given
        shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "HOSTNAME.EXE", self.root / ".venv" / "Scripts" / "python.exe")
        self.home = Path(d.name) / "home"
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)
        (self.bin / "uv.cmd").write_text(FAKE_UV)
        self.log = Path(d.name) / "uv.log"

    def run_script(self, script: Path, *args: str, installed: str = "", **env: str) -> list[str]:
        """The extras of each `uv sync` the script makes over an environment holding `installed`."""
        from vision.procs import powershell

        # Only the fakes and PowerShell on PATH (no real uv, git or nvidia-smi), and a home of its own.
        system = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0"
        drive, tail = os.path.splitdrive(self.home)
        full = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{system}", "FAKE_FREEZE": installed, "FAKE_LOG": str(self.log),
                "HOMEDRIVE": drive, "HOMEPATH": tail, "USERPROFILE": str(self.home), **env}
        self.log.unlink(missing_ok=True)
        done = subprocess.run([powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                              env=full, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=120)
        self.calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.assertTrue(self.calls, done.stdout + done.stderr)
        syncs = [c.split() for c in self.calls if c.startswith("sync")]
        self.assertTrue(all("--inexact" in c for c in syncs), self.calls)  # never takes out what is there
        return [" ".join(a for flag, a in zip(c, c[1:]) if flag == "--extra") for c in syncs]

    def voice_setup(self, *args: str, installed: str = "") -> list[str]:
        script = self.root / "scripts" / "setup.ps1"
        shutil.copy(REPO / "scripts" / "setup.ps1", script)
        return self.run_script(script, *args, installed=installed)

    def update(self, installed: str) -> list[str]:
        """install.ps1 run again over an install that is already there."""
        (self.root / ".git").mkdir()
        (self.bin / "git.cmd").write_text("@exit /b 0\n")
        return self.run_script(REPO / "install.ps1", installed=installed, VISION_HOME=str(self.root), VISION_NO_MODIFY_PATH="1")

    def update_without_git(self, **env: str) -> tuple[list[str], bool]:
        """install.ps1 with no git, over an install that has a history: what winget was asked for, and whether
        the git it brought was used. The saved PATH is this computer's, which may well have git: left out."""
        text = (REPO / "install.ps1").read_text()
        saved = "[Environment]::GetEnvironmentVariable('PATH', $_)"
        self.assertEqual(text.count(saved), 1)
        script = self.root / "install.ps1"
        script.write_text(text.replace(saved, "''"))
        (self.root / ".git").mkdir()
        asked, used = self.bin / "winget.log", self.bin / "git.log"
        (self.bin / "later.txt").write_text('@echo %*>>"%~dp0git.log"\n')
        (self.bin / "winget.cmd").write_text('@echo %*>>"%~dp0winget.log"\n@copy "%~dp0later.txt" "%~dp0git.cmd" >nul\n')
        self.run_script(script, VISION_HOME=str(self.root), VISION_NO_MODIFY_PATH="1", **env)
        return asked.read_text().splitlines() if asked.exists() else [], used.exists() and "pull" in used.read_text()

    def test_git_is_installed_when_asked_for_and_then_used(self):
        asked, used = self.update_without_git(VISION_INSTALL_GIT="1")
        self.assertEqual(len(asked), 1, asked)
        self.assertIn("install --id Git.Git --exact", asked[0])
        self.assertTrue(used)

    def test_git_is_left_alone_when_there_is_nobody_to_ask(self):
        # nothing at this address: it stops at the tarball, after the question would have come
        self.assertEqual(self.update_without_git(VISION_REPO="http://127.0.0.1:9", VISION_INSTALL_GIT=""), ([], False))

    def test_setup_installs_the_build_asked_for(self):
        self.assertEqual(self.voice_setup("-Voice", "nvidia"), ["voice-nvidia"])

    def test_setup_without_a_card_takes_the_cpu_build_and_clears_the_cuda_libraries(self):
        self.assertEqual(self.voice_setup(installed="torch nvidia-cublas-cu12"), ["voice-cpu"])
        self.assertTrue(any(c.startswith("pip uninstall") and "nvidia-cublas-cu12" in c for c in self.calls), self.calls)

    def test_an_update_keeps_the_voice(self):
        self.assertEqual(self.update("qrcode torch nvidia-cublas-cu12"), ["serve", "serve voice-nvidia"])
        self.assertTrue((self.bin / "vision.cmd").exists())

    def test_an_update_of_a_text_only_install_stays_text_only(self):
        self.assertEqual(self.update("qrcode"), ["serve"])


if __name__ == "__main__":
    unittest.main()
