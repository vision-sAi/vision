"""A chat run by `vision serve` records its folder before and after each turn (checkpoints.py), under its provider and
session id, so the conversation resumed in a terminal can /diff, /undo and /rewind what its replies changed."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from held_journals import released_journals

from vision import checkpoints, server

AUTH = {"Authorization": "Bearer tok"}


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


class _Turn:
    def __init__(self, text, sid):
        self.text, self.session_id, self.model, self.error, self.is_error = text, sid, "stub", "", False


class _Brain:
    """Writes the message into notes.txt in its folder (as a model editing files would) and answers "done"."""

    provider = "claude"
    folder = tempfile.gettempdir()

    def __init__(self, cfg, session_id=None):
        self.cfg, self.session_id, self.handoff = cfg, session_id, None
        self.workdir = _Brain.folder

    def resolved_model(self):
        return self.cfg.model

    def cancel(self):
        pass

    on_edit = None
    outside = ""  # a file a reply named "outside" creates there, reported as Claude Code's Write result

    def ask(self, text, on_text=None, **kw):
        self.session_id = self.session_id or "sess-checkpoints"
        if text == "outside":
            Path(_Brain.outside).write_text("made outside\n", encoding="utf-8")
            if self.on_edit:
                self.on_edit({"type": "create", "filePath": _Brain.outside, "content": "made outside\n"})
            if on_text:
                on_text("done")
            return _Turn("done", self.session_id)
        path = Path(self.workdir) / "notes.txt"
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        path.write_text(old + text + "\n", encoding="utf-8")
        if text == "two":
            (Path(self.workdir) / "added.txt").write_text("new file\n", encoding="utf-8")
        if on_text:
            on_text("done")
        return _Turn("done", self.session_id)


class ServerCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(released_journals())
        tmp = Path(self.tmp)
        self.repo = os.path.realpath(tmp / "repo")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "Test")
        (Path(self.repo) / "notes.txt").write_text("start\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")
        self.stack.enter_context(patch.object(_Brain, "folder", self.repo))
        self.stack.enter_context(patch.object(checkpoints, "STATE_DIR", tmp))
        self.stack.enter_context(patch.object(checkpoints, "STORE", tmp / "checkpoints.json"))
        self.stack.enter_context(patch.object(checkpoints, "SHADOW_DIR", tmp / "shadow"))
        self.stack.enter_context(patch("vision.turnjournal.JOURNAL_DIR", tmp / "journals"))
        self.stack.enter_context(patch.object(server, "PINNED", tmp / "pinned.json"))
        self.stack.enter_context(patch("vision.link.LIVE_DIR", tmp / "live"))
        self.stack.enter_context(patch("vision.brain.create_brain", side_effect=lambda c, **kw: _Brain(c, kw.get("session_id"))))
        self.stack.enter_context(patch("vision.providers.settle", lambda cfg: ""))
        self.stack.enter_context(patch("vision.providers._server_answers", lambda *a, **k: False))
        self.stack.enter_context(patch("vision.providers._is_model_server", lambda *a, **k: False))
        self.stack.enter_context(patch("vision.sessions.session_history", lambda provider, sid, limit=0, **kw: []))
        self.stack.enter_context(patch.object(server.Hub, "warm_up", lambda self: None))
        self.stack.enter_context(patch("vision.cli._turn_brain", lambda brain, conv, voice, text="", **kw: brain))

    def tearDown(self):
        self.stack.close()

    def _hub(self):
        from vision.config import Config

        cfg = Config()
        cfg.conversation.model = "haiku"
        return server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, open_initial=False, journal_enabled=False)

    def _turns(self, tc, chat, *texts):
        with tc.websocket_connect("/ws", headers=AUTH) as ws:
            ws.receive_json()  # hello
            for text in texts:
                ws.send_json({"type": "message", "chat": chat.id, "text": text})
                for _ in range(80):
                    if ws.receive_json()["type"] == "done":
                        break
                else:
                    raise AssertionError("the turn never finished")
        for _ in range(100):  # `done` goes out just before the turn's last bookkeeping
            if not chat.busy:
                return
            time.sleep(0.02)

    def _saved(self):
        """What a terminal resuming the conversation reads."""
        return checkpoints.load("claude", "sess-checkpoints")

    def _notes(self, folder):
        return (Path(folder) / "notes.txt").read_text(encoding="utf-8").replace("\r\n", "\n")

    def test_each_turn_is_saved_for_a_terminal_to_diff_undo_and_rewind(self):
        from fastapi.testclient import TestClient

        hub = self._hub()
        chat = hub.open_chat()
        with TestClient(server.create_app(hub)) as tc:
            self._turns(tc, chat, "one", "two")
        one, two = self._saved()
        self.assertEqual([one.text, two.text], ["one", "two"])
        self.assertTrue(one.after and two.after, "each says how its reply left the folder")
        self.assertIn("+two", checkpoints.diff_between(two, two.tree, two.after)[1])

        _record, done, left = checkpoints.undo(two)
        self.assertEqual((sorted(done), left), (["added.txt", "notes.txt"], []))
        self.assertEqual(self._notes(self.repo), "start\none\n")
        checkpoints.restore(one)
        self.assertEqual(self._notes(self.repo), "start\n")

    def test_a_folder_outside_git_is_saved_through_a_shadow_store(self):
        from fastapi.testclient import TestClient

        plain = Path(os.path.realpath(Path(self.tmp) / "plain"))
        plain.mkdir()
        (plain / "notes.txt").write_text("start\n", encoding="utf-8")
        # (setUp points STATE_DIR at the temp folder holding this one, which the guard would refuse)
        with patch.object(_Brain, "folder", str(plain)), patch.object(checkpoints, "STATE_DIR", Path(self.tmp) / "state"):
            hub = self._hub()
            chat = hub.open_chat()
            with TestClient(server.create_app(hub)) as tc:
                self._turns(tc, chat, "one", "two")
            one, _two = self._saved()
            self.assertTrue(one.store)
            checkpoints.restore(one)
        self.assertEqual(self._notes(plain), "start\n")
        self.assertEqual([p.name for p in plain.iterdir()], ["notes.txt"], "nothing of Vision's in the folder")

    def test_outside_git_over_the_caps_or_with_checkpoints_off_a_turn_runs_and_records_nothing(self):
        from fastapi.testclient import TestClient

        plain = Path(self.tmp) / "plain"
        plain.mkdir()
        for folder, on in ((str(plain), True), (self.repo, False)):
            with patch.object(_Brain, "folder", folder), patch.object(checkpoints, "SHADOW_MAX_FILES", 0):
                hub = self._hub()
                chat = hub.open_chat()
                chat.brain.cfg.checkpoints = on
                with TestClient(server.create_app(hub)) as tc:
                    self._turns(tc, chat, "one")
                self.assertEqual(self._saved(), [], folder)
                self.assertEqual(chat.history()[-1]["text"], "done", "the turn itself ran")

    def test_an_edit_outside_the_folder_and_a_folder_too_big_to_snapshot(self):
        from fastapi.testclient import TestClient

        out = Path(self.tmp) / "elsewhere"
        out.mkdir()
        target = str(out / "made.txt")
        big = Path(self.tmp) / "big"
        big.mkdir()
        for folder, snapshots in ((self.repo, True), (str(big), False)):
            with patch.object(_Brain, "outside", target), patch.object(_Brain, "folder", folder), \
                    patch.object(checkpoints, "SHADOW_MAX_FILES", 0), \
                    patch.object(checkpoints, "STORE", Path(self.tmp) / f"checkpoints-{snapshots}.json"):
                hub = self._hub()
                chat = hub.open_chat()
                with TestClient(server.create_app(hub)) as tc:
                    self._turns(tc, chat, "outside")
                self.assertIsNone(chat.brain.on_edit, "recording stops with the turn")
                (cp,) = self._saved()
                self.assertEqual(bool(cp.tree), snapshots)
                (edited,) = checkpoints.edit_files(cp)
                self.assertEqual(edited["path"], target)
                self.assertIn("+made outside", edited["patch"])
                checkpoints.undo(cp)
                self.assertFalse(os.path.exists(target), folder)


if __name__ == "__main__":
    unittest.main()
