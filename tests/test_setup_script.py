"""scripts/setup.sh run again over an existing install: the extras already there are kept up to date."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# A stand-in for uv: `pip list` prints the packages in $FAKE_FREEZE, and every call is logged to $FAKE_LOG.
FAKE_UV = """#!/bin/sh
echo "$*" >> "$FAKE_LOG"
if [ "$1" = pip ] && [ "$2" = list ]; then
    for name in $FAKE_FREEZE; do echo "$name==1.0"; done
fi
exit 0
"""


@unittest.skipIf(os.name == "nt", "setup.sh is the Linux and macOS installer")
class KeptExtrasTests(unittest.TestCase):
    def syncs(self, installed: str, *flags: str) -> list[str]:
        """The `uv sync` calls setup.sh makes over a venv holding `installed`, each as its extras ("" for none)."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "scripts").mkdir()
            shutil.copy(REPO / "scripts" / "setup.sh", root / "scripts" / "setup.sh")
            (root / ".venv" / "bin").mkdir(parents=True)
            for exe, text in ((root / ".venv" / "bin" / "python", "#!/bin/sh\nexit 0\n"), (root / "uv", FAKE_UV)):
                exe.write_text(text)
                exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
            log = root / "uv.log"
            env = {**os.environ, "PATH": f"{root}{os.pathsep}{os.environ['PATH']}", "FAKE_FREEZE": installed, "FAKE_LOG": str(log)}
            done = subprocess.run(["bash", str(root / "scripts" / "setup.sh"), "--yes", "--no-doctor", *flags],
                                  env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            calls = [line.split() for line in log.read_text().splitlines()]
        return [" ".join(a for flag, a in zip(c, c[1:]) if flag == "--extra") for c in calls if c[0] == "sync"]

    def test_a_plain_install_syncs_once_with_no_extras(self):
        self.assertEqual(self.syncs("rich typer"), [""])

    def test_serve_and_weather_are_kept(self):
        self.assertEqual(self.syncs("fastapi uvicorn qrcode cryptography pillow"), ["", "serve"])
        self.assertEqual(self.syncs("cryptography"), ["", "weather"])

    def test_the_voice_build_is_kept_and_is_not_mistaken_for_serve(self):
        # gradio (qwen-tts) brings fastapi, uvicorn and pillow with the voice build: none of them means serve
        voice = "gradio fastapi uvicorn pillow accelerate torch"
        self.assertEqual(self.syncs(f"{voice} nvidia-cublas-cu12"), ["", "voice-nvidia"])
        self.assertEqual(self.syncs(voice), ["", "voice-cpu"])
        self.assertEqual(self.syncs(f"{voice} cryptography"), ["", "voice-cpu weather"])
        self.assertEqual(self.syncs("mlx-audio qrcode fastapi cryptography"), ["", "voice-mac serve"])

    def test_an_extra_asked_for_is_not_kept_twice(self):
        self.assertEqual(self.syncs("fastapi qrcode cryptography", "--serve"), ["serve"])


if __name__ == "__main__":
    unittest.main()
