"""What one reply changed, and taking just that back: a checkpoint finished when its reply ends (`after`),
edits recorded from the edit tools' results (files outside the folder, or in a folder too big to snapshot),
and undo() file by file, merging around later changes and stopping on the ones that don't merge."""

import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from vision import checkpoints


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _read(root, rel):
    return (Path(root) / rel).read_bytes().decode("utf-8")


LINES = "".join(f"line {i}\n" for i in range(1, 21))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(self.tmp.name)
        self.base = base
        self.shadow = Path(base) / "shadow"
        self.outside = os.path.join(base, "elsewhere")
        os.makedirs(self.outside)
        p = mock.patch.object(checkpoints, "SHADOW_DIR", self.shadow)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def reply(self, root, change, recorder=None, text="the reply"):
        """A reply: checkpoint, `change()` as the model's edits, end."""
        cp = checkpoints.snapshot(root, text)
        self.assertIsNotNone(cp)
        change()
        checkpoints.end(cp, recorder)
        return cp


class RepoTests(Base):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.base, "repo")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "Test")
        _write(self.repo, "a.txt", LINES)
        _write(self.repo, "b.txt", "b\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")

    def test_a_reply_shows_only_its_own_changes(self):
        _write(self.repo, "before.txt", "the user's, before the reply\n")
        cp = self.reply(self.repo, lambda: (_write(self.repo, "a.txt", LINES.replace("line 1\n", "LINE ONE\n")),
                                            _write(self.repo, "new.txt", "made\n")))
        _write(self.repo, "b.txt", "the user's, after the reply\n")
        self.assertTrue(cp.after and cp.after != cp.tree)
        self.assertEqual({p for p, _a, _r in checkpoints.files_between(cp, cp.tree, cp.after)}, {"a.txt", "new.txt"})
        now = checkpoints.tree_now(cp.root)
        self.assertEqual({p for p, _a, _r in checkpoints.files(cp, now)}, {"a.txt", "new.txt", "b.txt"}, "since: everything")

    def test_undo_takes_back_only_that_reply(self):
        cp = self.reply(self.repo, lambda: (_write(self.repo, "a.txt", LINES.replace("line 1\n", "LINE ONE\n")),
                                            _write(self.repo, "dir/new.txt", "made\n"), os.remove(os.path.join(self.repo, "b.txt"))))
        _write(self.repo, "later.txt", "a later file stays\n")
        record, done, left = checkpoints.undo(cp)
        self.assertEqual(sorted(done), ["a.txt", "b.txt", "dir/new.txt"])
        self.assertEqual(left, [])
        self.assertEqual(_read(self.repo, "a.txt"), LINES)
        self.assertEqual(_read(self.repo, "b.txt").replace("\r\n", "\n"), "b\n", "as git checks it out (core.autocrlf)")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "dir")), "the emptied folder goes too")
        self.assertEqual(_read(self.repo, "later.txt"), "a later file stays\n")
        # The undo is a reply-like record of its own: undoing it brings the reply's changes back.
        self.assertEqual(record.kind, "undo")
        checkpoints.undo(record)
        self.assertEqual(_read(self.repo, "a.txt"), LINES.replace("line 1\n", "LINE ONE\n"))
        self.assertEqual(_read(self.repo, "dir/new.txt").replace("\r\n", "\n"), "made\n")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "b.txt")))
        self.assertEqual(_read(self.repo, "later.txt"), "a later file stays\n")

    def test_a_file_changed_since_is_merged(self):
        cp = self.reply(self.repo, lambda: _write(self.repo, "a.txt", LINES.replace("line 1\n", "LINE ONE\n")))
        _write(self.repo, "a.txt", LINES.replace("line 1\n", "LINE ONE\n").replace("line 20\n", "LINE TWENTY\n"))
        _record, done, left = checkpoints.undo(cp)
        self.assertEqual((done, left), (["a.txt"], []))
        self.assertEqual(_read(self.repo, "a.txt"), LINES.replace("line 20\n", "LINE TWENTY\n"), "the reply's edit out, the later one kept")

    def test_a_conflict_stops_everything_unless_skipped_or_forced(self):
        cp = self.reply(self.repo, lambda: (_write(self.repo, "a.txt", LINES.replace("line 1\n", "LINE ONE\n")),
                                            _write(self.repo, "b.txt", "b by the reply\n")))
        _write(self.repo, "a.txt", LINES.replace("line 1\n", "the user's line one\n"))
        with self.assertRaises(checkpoints.Conflicts) as caught:
            checkpoints.undo(cp)
        self.assertEqual(caught.exception.paths, ["a.txt"])
        self.assertEqual(_read(self.repo, "b.txt"), "b by the reply\n", "nothing touched")
        _record, done, left = checkpoints.undo(cp, "skip")
        self.assertEqual((done, left), (["b.txt"], ["a.txt"]))
        self.assertEqual(_read(self.repo, "a.txt"), LINES.replace("line 1\n", "the user's line one\n"))
        _record, done, left = checkpoints.undo(cp, "force")
        self.assertEqual((done, left), (["a.txt"], []))
        self.assertEqual(_read(self.repo, "a.txt"), LINES)

    def test_an_unfinished_checkpoint_has_no_per_file_undo(self):
        cp = checkpoints.snapshot(self.repo, "old style")
        with self.assertRaises(checkpoints.CheckpointError):
            checkpoints.undo(cp)

    def test_already_undone_is_left_alone(self):
        cp = self.reply(self.repo, lambda: _write(self.repo, "b.txt", "changed\n"))
        _write(self.repo, "b.txt", "b\n")
        record, done, left = checkpoints.undo(cp)
        self.assertEqual((record, done, left), (None, [], []))

    def test_an_edit_outside_the_repository_is_recorded_and_undone(self):
        target = os.path.join(self.outside, "settings.json")
        _write(self.outside, "settings.json", '{\n  "a": 1\n}\n')
        rec = checkpoints.EditRecorder()

        def change():
            _write(self.outside, "settings.json", '{\n  "a": 2\n}\n')
            rec.saw({"filePath": target, "structuredPatch": [{"oldStart": 1, "oldLines": 3, "newStart": 1, "newLines": 3,
                                                              "lines": [" {", '-  "a": 1', '+  "a": 2', " }"]}]})
            _write(self.repo, "b.txt", "inside\n")
            rec.saw({"filePath": os.path.join(self.repo, "b.txt"), "originalFile": "b\n"})  # the tree shows this one
            _write(self.outside, "made.txt", "new\n")
            rec.saw({"type": "create", "filePath": os.path.join(self.outside, "made.txt"), "content": "new\n"})

        cp = self.reply(self.repo, change, rec)
        self.assertEqual(sorted(e["path"] for e in cp.edits), sorted([target, os.path.join(self.outside, "made.txt")]))
        shown = {f["path"]: f for f in checkpoints.edit_files(cp)}
        self.assertEqual((shown[target]["added"], shown[target]["removed"]), (1, 1))
        _record, done, _left = checkpoints.undo(cp)
        self.assertEqual(len(done), 3)
        self.assertEqual(_read(self.outside, "settings.json"), '{\n  "a": 1\n}\n')
        self.assertFalse(os.path.exists(os.path.join(self.outside, "made.txt")), "a file the reply made goes")
        self.assertEqual(_read(self.repo, "b.txt"), "b\n")

    def test_saved_and_loaded_with_its_end_and_edits(self):
        state = Path(self.base) / "state"
        with mock.patch.object(checkpoints, "STATE_DIR", state), mock.patch.object(checkpoints, "STORE", state / "cp.json"):
            cp = checkpoints.Checkpoint(tree="t", root=self.repo, at=1.0, after="u", kind="undo",
                                        edits=[{"path": "/x", "before": "", "after": "abc"}])
            checkpoints.save("claude", "s1", [cp])
            (back,) = checkpoints.load("claude", "s1")
        self.assertEqual((back.after, back.kind, back.edits), ("u", "undo", cp.edits))
        self.assertNotEqual(back.key, checkpoints.Checkpoint(tree="t", root=self.repo, at=2.0).key, "unique per reply")


class RecorderTests(Base):
    def test_unpatch_keeps_crlf_and_a_missing_last_newline(self):
        old = "one\r\ntwo\r\nthree"
        new = "one\r\n2\r\nthree"
        hunks = [{"oldStart": 1, "newStart": 1, "lines": [" one", "-two", "+2", " three", "\\ No newline at end of file"]}]
        self.assertEqual(checkpoints._unpatch(new, hunks), old)
        self.assertIsNone(checkpoints._unpatch("something else\n", hunks), "a file that no longer matches")

    def test_first_edit_of_a_file_decides_and_unknowns_are_skipped(self):
        path = os.path.join(self.outside, "f.txt")
        _write(self.outside, "f.txt", "v1\n")
        rec = checkpoints.EditRecorder()
        _write(self.outside, "f.txt", "v2\n")
        rec.saw({"filePath": path, "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": ["-v1", "+v2"]}]})
        _write(self.outside, "f.txt", "v3\n")
        rec.saw({"filePath": path, "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": ["-v2", "+v3"]}]})
        rec.saw({"filePath": os.path.join(self.outside, "nope.txt")})  # no way to know what it was
        rec.saw({"filePath": "relative.txt", "type": "create"})
        rec.saw("not a result")
        (edit,) = rec.finish()
        self.assertEqual((checkpoints.get(edit["before"]), checkpoints.get(edit["after"])), (b"v1\n", b"v3\n"))

    def test_a_folder_too_big_to_snapshot_still_gets_its_edits_undone(self):
        # As a chat in the home folder: no checkpoint, only the recorded edits (the server makes the tree-less one).
        path = os.path.join(self.outside, "notes.md")
        _write(self.outside, "notes.md", "keep\n")
        rec = checkpoints.EditRecorder()
        _write(self.outside, "notes.md", "keep\nadded\n")
        rec.saw({"filePath": path, "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": [" keep", "+added"]}]})
        cp = checkpoints.Checkpoint(tree="", root=self.outside, at=5.0, text="x", edits=rec.finish())
        self.assertTrue(cp.key.startswith("edits-"))
        _record, done, _left = checkpoints.undo(cp)
        self.assertEqual(done, [path])
        self.assertEqual(_read(self.outside, "notes.md"), "keep\n")

    def test_two_chats_snapshot_one_shadow_folder_at_once(self):
        folder = os.path.join(self.base, "plain")
        _write(folder, "x.txt", "x\n")
        got, errors = [], []

        def snap(i):
            try:
                got.append(checkpoints.snapshot(folder, f"chat {i}"))
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=snap, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertTrue(all(cp is not None for cp in got), "none lost to git's index.lock")
        self.assertEqual(len({cp.tree for cp in got}), 1)


if __name__ == "__main__":
    unittest.main()
