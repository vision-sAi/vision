"""The installers over a Vision that was installed before git was there: it becomes a checkout, and one whose
history can't be fetched is left without a half-made one. The real script and the real git, with a small
repository standing in for GitHub and fakes for the rest."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import _nopush  # noqa: F401  (keeps the suite off the real phones)

REPO = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"


@unittest.skipUnless(shutil.which("git"), "needs git")
class ConvertTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # git's objects are read-only on Windows
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.remote = self.dir / "remote"
        self.remote.mkdir()
        self.git(self.remote, "init", "--quiet", "--initial-branch=master")
        for n in (1, 2):
            (self.remote / "code.txt").write_text(f"version {n}\n")
            (self.remote / "bin").mkdir(exist_ok=True)
            (self.remote / "bin" / "vision").write_text("#!/bin/sh\n")
            (self.remote / ".gitignore").write_text(".venv/\n")
            self.git(self.remote, "add", "-A")
            self.git(self.remote, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--quiet", "-m", str(n))
        self.app = self.dir / "share" / "app"  # as a tarball left it: an older copy of the code, and its environment
        (self.app / ".venv").mkdir(parents=True)
        (self.app / ".venv" / "keep").write_text("mine")
        (self.app / "code.txt").write_text("version 1\n")
        self.home = self.dir / "home"
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)

    def git(self, where: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True).stdout.strip()

    def install(self, repo: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "VISION_HOME": str(self.app), "VISION_REPO": repo, "VISION_NO_MODIFY_PATH": "1",
               "HOME": str(self.home), "USERPROFILE": str(self.home)}
        env.pop("VISION_BRANCH", None), env.pop("VISION_TARBALL", None)
        if WINDOWS:
            from vision.procs import powershell

            drive, tail = os.path.splitdrive(self.home)
            env.update(HOMEDRIVE=drive, HOMEPATH=tail)
            (self.bin / "uv.cmd").write_text("@exit /b 0\n")
            argv = [powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(REPO / "install.ps1")]
        else:
            uv = self.bin / "uv"
            uv.write_text("#!/bin/sh\nexit 0\n")
            uv.chmod(0o755)
            argv = ["sh", str(REPO / "install.sh")]
        return subprocess.run(argv, env=env, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=120)

    def test_an_install_from_before_git_becomes_a_checkout_that_can_update(self):
        done = self.install(str(self.remote))
        said = done.stdout + done.stderr
        self.assertTrue((self.app / ".git").is_dir(), said)
        self.assertEqual(self.git(self.app, "rev-list", "--count", "HEAD"), "2", said)
        self.assertEqual((self.app / "code.txt").read_text(), "version 2\n")
        self.assertEqual((self.app / ".venv" / "keep").read_text(), "mine")
        self.assertEqual(self.git(self.app, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.app, "rev-parse", "--abbrev-ref", "master@{upstream}"), "origin/master")
        self.assertEqual([p.name for p in self.app.parent.iterdir()], ["app"])
        self.git(self.app, "pull", "--quiet", "--ff-only")  # what the next update runs

    def test_history_that_cannot_be_fetched_leaves_no_half_made_checkout(self):
        done = self.install((self.dir / "nowhere").as_uri())
        self.assertNotEqual(done.returncode, 0)  # the tarball it falls back to isn't there either
        self.assertFalse((self.app / ".git").exists())
        self.assertEqual((self.app / "code.txt").read_text(), "version 1\n")
        self.assertEqual([p.name for p in self.app.parent.iterdir()], ["app"])


if __name__ == "__main__":
    unittest.main()
