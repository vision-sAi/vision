"""The Changes sheet: a chat run by `vision serve` records its folder before each turn (checkpoints.py), lists
what changed since (GET /chats/{id}/changes) and puts it back (POST /chats/{id}/rewind), undoably."""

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
        self.session_id = self.session_id or "sess-changes"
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


class ChangesTests(unittest.TestCase):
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

    def test_each_turn_is_checkpointed_listed_with_its_diff_and_undone_undoably(self):
        from fastapi.testclient import TestClient

        hub = self._hub()
        chat = hub.open_chat()
        with TestClient(server.create_app(hub)) as tc:
            self._turns(tc, chat, "one", "two")
            changes = tc.get(f"/chats/{chat.id}/changes", headers=AUTH).json()
            self.assertEqual(os.path.normcase(changes["repo"]), os.path.normcase(self.repo))
            cps = changes["checkpoints"]
            self.assertEqual([c["text"] for c in cps], ["two", "one"], "newest first, labelled with the message")
            self.assertEqual([c["n"] for c in cps], [1, 2])
            latest, first = cps
            self.assertEqual({f["path"] for f in latest["files"]}, {"notes.txt", "added.txt"})
            self.assertEqual({f["path"] for f in first["files"]}, {"notes.txt", "added.txt"}, "everything since the first turn")
            notes = next(f for f in first["files"] if f["path"] == "notes.txt")
            self.assertEqual((notes["added"], notes["removed"]), (2, 0))
            self.assertIn("+one", notes["hunks"][0]["lines"])
            self.assertIn("+two", first["diff"])
            self.assertTrue(first["diff"].startswith("diff --git"))

            # Saved under the session id the first turn was given, as the terminal's /diff reads them.
            self.assertEqual([c.text for c in checkpoints.load("claude", "sess-changes")], ["one", "two"])

            r = tc.post(f"/chats/{chat.id}/rewind", json={"checkpoint": first["id"]}, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual((Path(self.repo) / "notes.txt").read_text(encoding="utf-8"), "start\n")
            self.assertFalse((Path(self.repo) / "added.txt").exists(), "a file added since is removed")
            self.assertEqual(chat.history()[-1]["role"], "note")

            after = tc.get(f"/chats/{chat.id}/changes", headers=AUTH).json()["checkpoints"]
            self.assertEqual(len(after), 3)
            self.assertEqual(after[0]["id"], r.json()["undo"])
            self.assertTrue(after[0]["text"].startswith("before Undo to"))
            self.assertEqual({f["path"] for f in after[0]["files"]}, {"notes.txt", "added.txt"}, "what the Undo took away")

            # Undo the Undo: everything the two turns wrote is back.
            r = tc.post(f"/chats/{chat.id}/rewind", json={"checkpoint": after[0]["id"]}, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual((Path(self.repo) / "notes.txt").read_text(encoding="utf-8"), "start\none\ntwo\n")
            self.assertTrue((Path(self.repo) / "added.txt").exists())

            self.assertEqual(tc.post(f"/chats/{chat.id}/rewind", json={"checkpoint": "f" * 40}, headers=AUTH).status_code, 404)
            self.assertEqual(tc.get("/chats/nope/changes", headers=AUTH).status_code, 404)
            self.assertEqual(tc.get(f"/chats/{chat.id}/changes").status_code, 401)
            chat.busy = True
            self.assertEqual(tc.post(f"/chats/{chat.id}/rewind", json={"checkpoint": first["id"]}, headers=AUTH).status_code, 409)
            chat.busy = False

    def test_a_folder_outside_git_is_checkpointed_in_a_shadow_store_and_undone_undoably(self):
        from fastapi.testclient import TestClient

        plain = Path(os.path.realpath(Path(self.tmp) / "plain"))
        plain.mkdir()
        (plain / "notes.txt").write_text("start\n", encoding="utf-8")
        (plain / "mine.txt").write_text("never seen\n", encoding="utf-8")
        # (setUp points STATE_DIR at the temp folder holding this one, which the guard would refuse)
        with patch.object(_Brain, "folder", str(plain)), patch.object(checkpoints, "STATE_DIR", Path(self.tmp) / "state"):
            hub = self._hub()
            chat = hub.open_chat()
            with TestClient(server.create_app(hub)) as tc:
                self._turns(tc, chat, "one", "two")
                body = tc.get(f"/chats/{chat.id}/changes", headers=AUTH).json()
                self.assertIsNone(body["repo"])
                self.assertTrue(body["shadow"])
                cps = body["checkpoints"]
                self.assertEqual([c["text"] for c in cps], ["two", "one"])
                first = cps[1]
                self.assertEqual(first["error"], "")
                self.assertEqual({f["path"] for f in first["files"]}, {"notes.txt", "added.txt"})
                self.assertIn("+two", first["diff"])

                r = tc.post(f"/chats/{chat.id}/rewind", json={"checkpoint": first["id"]}, headers=AUTH)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual((plain / "notes.txt").read_text(encoding="utf-8"), "start\n")
                self.assertFalse((plain / "added.txt").exists())
                self.assertTrue((plain / "mine.txt").exists())

                r = tc.post(f"/chats/{chat.id}/rewind", json={"checkpoint": r.json()["undo"]}, headers=AUTH)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual((plain / "notes.txt").read_text(encoding="utf-8"), "start\none\ntwo\n")
                self.assertTrue((plain / "added.txt").exists())
        self.assertEqual(sorted(p.name for p in plain.iterdir()), ["added.txt", "mine.txt", "notes.txt"],
                         "nothing of Vision's in the folder")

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
                    body = tc.get(f"/chats/{chat.id}/changes", headers=AUTH).json()
                self.assertEqual(body["checkpoints"], [], folder)
                self.assertEqual(body["enabled"], on)
                self.assertEqual(chat.history()[-1]["text"], "done", "the turn itself ran")
        self.assertIsNone(checkpoints.repo_root(str(plain)))

    def test_a_terminal_chat_is_refused(self):
        from fastapi.testclient import TestClient

        hub = self._hub()
        linked = server.LinkedChat(hub, {"pid": 4242})
        with patch.object(hub, "chat", lambda cid: linked):
            with TestClient(server.create_app(hub)) as tc:
                self.assertEqual(tc.get("/chats/x/changes", headers=AUTH).status_code, 409)
                self.assertEqual(tc.post("/chats/x/rewind", json={"checkpoint": "a"}, headers=AUTH).status_code, 409)

    def test_by_reply_each_reply_its_own_changes_between_rows_and_undo(self):
        from fastapi.testclient import TestClient

        hub = self._hub()
        chat = hub.open_chat()
        with TestClient(server.create_app(hub)) as tc:
            self._turns(tc, chat, "one")
            (Path(self.repo) / "mine.txt").write_text("the user's own\n", encoding="utf-8")
            self._turns(tc, chat, "two")
            rows = tc.get(f"/chats/{chat.id}/changes", params={"by": "reply"}, headers=AUTH).json()["checkpoints"]
            self.assertEqual([(r["kind"], r["text"]) for r in rows],
                             [("reply", "two"), ("between", "Changed between replies"), ("reply", "one")])
            two, between, one = rows
            self.assertEqual({f["path"] for f in one["files"]}, {"notes.txt"}, "only what that reply did")
            self.assertEqual({f["path"] for f in two["files"]}, {"notes.txt", "added.txt"})
            self.assertEqual({f["path"] for f in between["files"]}, {"mine.txt"})
            self.assertTrue(one["undo"] and one["rewind"] and not between["undo"])
            self.assertTrue(one["tree"] and one["id"] != one["tree"])
            # The default view is as before, for the apps that read it.
            plain = tc.get(f"/chats/{chat.id}/changes", headers=AUTH).json()["checkpoints"]
            self.assertEqual([r["text"] for r in plain], ["two", "one"])
            self.assertNotIn("kind", plain[0])

            # Reply two appended "two" right under reply one's "one": taking one back alone doesn't merge, so it is
            # refused with the file named and nothing touched, and skipping leaves nothing to do.
            r = tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": one["id"]}, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual((r.json()["ok"], r.json()["conflicts"]), (False, ["notes.txt"]))
            r = tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": one["id"], "mode": "skip"}, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual((r.json()["undone"], r.json()["conflicts"], r.json()["undo"]), ([], ["notes.txt"], ""))

            # Reply two taken back: its files only; the user's file between the replies stays.
            r = tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": two["id"]}, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(sorted(r.json()["undone"]), ["added.txt", "notes.txt"])
            notes = (Path(self.repo) / "notes.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
            self.assertEqual(notes, "start\none\n")
            self.assertFalse((Path(self.repo) / "added.txt").exists())
            self.assertTrue((Path(self.repo) / "mine.txt").exists())
            rows = tc.get(f"/chats/{chat.id}/changes", params={"by": "reply"}, headers=AUTH).json()["checkpoints"]
            self.assertEqual(rows[0]["kind"], "undo")
            self.assertEqual(rows[0]["id"], r.json()["undo"])

            # Now nothing sits on top of reply one: it comes out cleanly.
            r = tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": one["id"]}, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            notes = (Path(self.repo) / "notes.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
            self.assertEqual(notes, "start\n")

            self.assertEqual(tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": "nope"}, headers=AUTH).status_code, 404)
            self.assertEqual(tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": one["id"], "mode": "x"}, headers=AUTH).status_code, 400)
            chat.busy = True
            self.assertEqual(tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": one["id"]}, headers=AUTH).status_code, 409)
            chat.busy = False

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
                    (row,) = tc.get(f"/chats/{chat.id}/changes", params={"by": "reply"}, headers=AUTH).json()["checkpoints"]
                    self.assertEqual([(f["path"], f.get("outside")) for f in row["files"]], [(target, True)])
                    self.assertIn("+made outside", row["files"][0]["hunks"][0]["lines"])
                    self.assertEqual(row["rewind"], snapshots, "no folder to put back without a snapshot")
                    self.assertEqual(len(tc.get(f"/chats/{chat.id}/changes", headers=AUTH).json()["checkpoints"]), int(snapshots))
                    r = tc.post(f"/chats/{chat.id}/undo", json={"checkpoint": row["id"]}, headers=AUTH)
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertFalse(os.path.exists(target), folder)

    def test_patch_sections(self):
        patch_text = ("diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-x\n+y\n"
                      "diff --git a/gone.txt b/gone.txt\ndeleted file mode 100644\n--- a/gone.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-z\n")
        sections = server._patch_sections(patch_text)
        self.assertEqual(set(sections), {"a.txt", "gone.txt"})
        self.assertIn("-z", sections["gone.txt"])


if __name__ == "__main__":
    unittest.main()
