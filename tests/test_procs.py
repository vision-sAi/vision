"""vision.procs and the Windows side of the live link. The loopback listener is plain sockets, so it runs
anywhere; the rest fakes the platform, and the Windows CI job runs the real thing."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import link, procs


def _read_frames(conn: socket.socket, count: int) -> list[dict]:
    buf = b""
    conn.settimeout(2)
    while buf.count(b"\n") < count:
        chunk = conn.recv(65536)
        if not chunk:
            break
        buf += chunk
    return [json.loads(line) for line in buf.decode().splitlines()]


class LoopbackLink(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.object(link, "LIVE_DIR", Path(tmp.name)), mock.patch.object(link, "WINDOWS", True),
                      mock.patch.object(link, "pid_alive", lambda pid: True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.frames: list[dict] = []
        self.host = link.LinkHost(lambda: {"id": "c1"}, self.frames.append)
        self.host.start()
        self.addCleanup(self.host.stop)
        self.info = link.list_links()[0]

    def test_the_descriptor_says_how_to_reach_it(self):
        self.assertEqual(self.host._server.getsockname()[0], "127.0.0.1")
        self.assertEqual(self.info["port"], self.host._server.getsockname()[1])
        self.assertEqual(len(self.info["key"]), 64)

    def test_the_right_key_gets_the_chat(self):
        conn = link.dial(self.info)
        self.addCleanup(conn.close)
        conn.sendall(b'{"type": "hello"}\n')
        self.assertEqual(_read_frames(conn, 1), [{"type": "chat", "id": "c1"}])

    def test_a_frame_sent_along_with_the_key_is_not_lost(self):
        conn = socket.create_connection(("127.0.0.1", self.info["port"]))
        self.addCleanup(conn.close)
        conn.sendall(self.info["key"].encode() + b'\n{"type": "cancel"}\n')
        deadline = time.time() + 2
        while not self.frames and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.frames, [{"type": "cancel"}])

    def test_a_wrong_key_is_dropped_and_hears_nothing(self):
        conn = link.dial({**self.info, "key": "0" * 64})
        self.addCleanup(conn.close)
        conn.sendall(b'{"type": "cancel"}\n')
        self.host.post({"type": "delta", "text": "private"})
        conn.settimeout(2)
        try:
            self.assertEqual(conn.recv(4096), b"")
        except ConnectionError:
            pass  # a reset says the same thing
        self.assertEqual(self.frames, [])

    def test_nothing_reaches_a_connection_before_its_key(self):
        conn = socket.create_connection(("127.0.0.1", self.info["port"]))
        self.addCleanup(conn.close)
        time.sleep(0.1)
        self.host.post({"type": "delta", "text": "private"})
        self.assertFalse(self.host.connected)


class Shells(unittest.TestCase):
    def test_powershell_on_windows_and_never_the_unix_shell_variable(self):
        with mock.patch.object(procs, "WINDOWS", True), mock.patch.dict(os.environ, {"SHELL": "/usr/bin/bash"}), \
                mock.patch.object(procs.shutil, "which", lambda name: r"C:\ps\pwsh.exe" if name == "pwsh" else None):
            argv = procs.user_shell("dir")
        self.assertEqual(argv[:4], [r"C:\ps\pwsh.exe", "-NoProfile", "-NonInteractive", "-Command"])
        self.assertTrue(argv[4].endswith("dir"))

    def test_windows_powershell_by_its_full_path(self):
        # An app started from Git Bash hands on a PATH without PowerShell's folder: a bare `powershell` isn't found.
        with mock.patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}), \
                mock.patch.object(procs.Path, "exists", lambda self: True):
            self.assertEqual(procs.powershell(), str(procs.Path(r"C:\Windows/System32/WindowsPowerShell/v1.0/powershell.exe")))
        with mock.patch.object(procs.Path, "exists", lambda self: False):
            self.assertEqual(procs.powershell(), "powershell")

    def test_wsls_launcher_does_not_count_as_bash(self):
        system32 = r"C:\Windows\System32\bash.exe"
        with mock.patch.object(procs, "WINDOWS", True), \
                mock.patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}, clear=True), \
                mock.patch.object(procs.shutil, "which", lambda name: system32 if name == "bash" else None), \
                mock.patch.object(procs.Path, "is_file", lambda self: True):
            self.assertIsNone(procs.bash())


@unittest.skipUnless(procs.WINDOWS, "PATH lives in the registry only on Windows")
class RefreshPath(unittest.TestCase):
    def registry(self, paths):
        import winreg

        opened = mock.patch.object(winreg, "OpenKey", side_effect=lambda root, name: mock.MagicMock(__enter__=mock.Mock(return_value=root)))
        read = mock.patch.object(winreg, "QueryValueEx", side_effect=lambda root, name: (paths[root], 1))
        return opened, read

    def test_what_an_installer_added_to_the_registry_joins_this_process(self):
        import winreg

        paths = {winreg.HKEY_LOCAL_MACHINE: "C:\\here\\;C:\\tools\\nodejs\\", winreg.HKEY_CURRENT_USER: "%APPDATA%\\npm;c:\\HERE"}
        opened, read = self.registry(paths)
        with mock.patch.dict(os.environ, {"PATH": "C:\\here", "APPDATA": "C:\\data\\Roaming"}), opened, read:
            procs.refresh_path()
            self.assertEqual(os.environ["PATH"].split(os.pathsep), ["C:\\here", "C:\\tools\\nodejs\\", "C:\\data\\Roaming\\npm"])

    def test_a_registry_that_cannot_be_read_changes_nothing(self):
        import winreg

        with mock.patch.dict(os.environ, {"PATH": "C:\\here"}), mock.patch.object(winreg, "OpenKey", side_effect=OSError):
            procs.refresh_path()
            self.assertEqual(os.environ["PATH"], "C:\\here")


class Locks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "held"
        self.path.write_text("1234\n", encoding="utf-8")

    def open(self):
        fd = os.open(self.path, os.O_RDWR)
        self.addCleanup(lambda: _close(fd))
        return fd

    def test_one_holder_at_a_time_until_it_closes(self):
        first, second = self.open(), self.open()
        self.assertTrue(procs.try_lock(first))
        self.assertFalse(procs.try_lock(second))
        os.close(first)
        self.assertTrue(procs.try_lock(second))

    def test_the_holders_words_can_still_be_read(self):
        first, second = self.open(), self.open()
        procs.try_lock(first)
        self.assertFalse(procs.try_lock(second))
        self.assertEqual(os.read(second, 32).strip(), b"1234")


def _close(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


class Kill(unittest.TestCase):
    def test_on_windows_the_tree_goes_and_the_shell_alone_is_the_fallback(self):
        proc = mock.Mock(pid=42)
        with mock.patch.object(procs, "WINDOWS", True), mock.patch.object(procs, "kill_tree") as tree:
            procs.kill(proc)
            tree.assert_called_once_with(42)
            proc.kill.assert_not_called()
            tree.side_effect = ProcessLookupError("gone")
            procs.kill(proc)
        proc.kill.assert_called_once_with()


@unittest.skipIf(procs.WINDOWS, "os.killpg's side")
class UnixTree(unittest.TestCase):
    def test_kill_tree_ends_the_group(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **procs.group_kwargs())
        self.addCleanup(proc.wait)
        procs.kill_tree(proc.pid)
        self.assertIsNotNone(proc.wait(5))


@unittest.skipUnless(sys.platform in ("win32", "darwin"), "the real Windows and macOS calls")
class Started(unittest.TestCase):
    def test_started_is_when_the_process_began(self):
        before = time.time()
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **procs.group_kwargs())
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.assertAlmostEqual(procs.started(proc.pid), before, delta=5)
        self.assertLess(procs.started(os.getpid()), before)
        self.assertIsNone(procs.started(999999999))


@unittest.skipUnless(procs.WINDOWS, "the real Windows calls")
class WindowsProcesses(unittest.TestCase):
    def test_pid_alive_probes_without_touching_the_process(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **procs.group_kwargs())
        self.addCleanup(proc.wait)
        self.assertTrue(procs.windows_pid_alive(proc.pid))
        self.assertIsNone(proc.poll())
        procs.kill_tree(proc.pid)
        proc.wait(5)
        self.assertFalse(procs.windows_pid_alive(proc.pid))


if __name__ == "__main__":
    unittest.main()
