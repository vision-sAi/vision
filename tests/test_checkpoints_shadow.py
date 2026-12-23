"""Checkpoints of a folder outside git: a private shadow store in Vision's data directory, nothing written
into the folder, the same snapshot / diff / restore as a repository, and the guards and caps."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from vision import checkpoints


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _tree(root):
    out = {}
    for d, _dirs, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = Path(p).read_text(encoding="utf-8")
    return out


class ShadowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(self.tmp.name)
        self.folder = os.path.join(base, "plain")
        self.shadow = Path(base) / "shadow"
        os.makedirs(self.folder)
        self.patches = [mock.patch.object(checkpoints, "SHADOW_DIR", self.shadow)]
        for p in self.patches:
            p.start()
        _write(self.folder, "kept.txt", "kept\n")
        _write(self.folder, "changed.txt", "one\n")
        _write(self.folder, "gone.txt", "gone\n")
        _write(self.folder, "src/deep/nested.py", "print(1)\n")
        _write(self.folder, "node_modules/pkg/index.js", "module\n")
        _write(self.folder, "crlf.txt", "a\r\nb\r\n")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class ShadowTests(ShadowCase):
    def test_snapshot_change_diff_restore_and_undo_the_undo(self):
        before = _tree(self.folder)
        crlf = Path(self.folder, "crlf.txt").read_bytes()
        cp = checkpoints.snapshot(self.folder, "first turn")
        self.assertIsNotNone(cp)
        self.assertTrue(cp.store)
        self.assertEqual(os.path.normcase(cp.root), os.path.normcase(self.folder))
        self.assertTrue(cp.store.startswith(str(self.shadow)))
        self.assertEqual(_tree(self.folder), before, "nothing written into the folder")
        self.assertIsNone(checkpoints.repo_root(self.folder))

        # A turn edits, adds, deletes; a file excluded from snapshots also appears and changes.
        _write(self.folder, "changed.txt", "two\n")
        _write(self.folder, "src/new/added.txt", "added\n")
        os.remove(os.path.join(self.folder, "gone.txt"))
        _write(self.folder, "node_modules/pkg/index.js", "changed module\n")
        _write(self.folder, "__pycache__/x.pyc", "bytecode\n")

        now = checkpoints.tree_now(cp.root, cp.store)
        paths = {p for p, _a, _r in checkpoints.files(cp, now)}
        self.assertEqual(paths, {"changed.txt", "src/new/added.txt", "gone.txt"}, "excluded directories are not tracked")
        stat, patch = checkpoints.diff(cp)
        self.assertIn("+two", patch)
        self.assertIn("changed.txt", stat)

        # Saved and loaded with its store, as the server and the terminal keep them.
        with tempfile.TemporaryDirectory() as st, mock.patch.object(checkpoints, "STATE_DIR", Path(st)), \
                mock.patch.object(checkpoints, "STORE", Path(st) / "checkpoints.json"):
            checkpoints.save("claude", "s1", [cp])
            self.assertEqual(checkpoints.load("claude", "s1")[0].store, cp.store)

        undo = checkpoints.restore(cp)
        self.assertEqual(undo.store, cp.store)
        after = _tree(self.folder)
        self.assertEqual(after["changed.txt"], "one\n")
        self.assertEqual(after["gone.txt"], "gone\n")
        self.assertNotIn("src/new/added.txt", after)
        self.assertFalse(os.path.isdir(os.path.join(self.folder, "src", "new")), "emptied directories go too")
        self.assertEqual(after["node_modules/pkg/index.js"], "changed module\n", "a file never seen is not touched")
        self.assertEqual(after["__pycache__/x.pyc"], "bytecode\n", "nor deleted")
        self.assertEqual(Path(self.folder, "crlf.txt").read_bytes(), crlf, "byte for byte")

        # Undo the undo.
        checkpoints.restore(undo)
        again = _tree(self.folder)
        self.assertEqual(again["changed.txt"], "two\n")
        self.assertEqual(again["src/new/added.txt"], "added\n")
        self.assertNotIn("gone.txt", again)
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".git")))

    def test_one_store_per_folder_reused(self):
        a = checkpoints.snapshot(self.folder, "a")
        _write(self.folder, "kept.txt", "edited\n")
        b = checkpoints.snapshot(self.folder, "b")
        self.assertEqual(a.store, b.store)
        self.assertNotEqual(a.tree, b.tree)
        self.assertEqual(len(list(self.shadow.iterdir())), 1)

    def test_over_the_caps_is_skipped_quickly(self):
        with mock.patch.object(checkpoints, "SHADOW_MAX_FILES", 3):
            t = time.monotonic()
            self.assertIsNone(checkpoints.snapshot(self.folder, "big"))
            self.assertLess(time.monotonic() - t, 1.0)
        with mock.patch.object(checkpoints, "SHADOW_MAX_BYTES", 10):
            self.assertIsNone(checkpoints.snapshot(self.folder, "big"))
        self.assertFalse(self.shadow.exists(), "no store made for a skipped folder")
        # node_modules does not count towards the cap.
        with mock.patch.object(checkpoints, "SHADOW_MAX_FILES", 5):
            self.assertIsNotNone(checkpoints.snapshot(self.folder, "fits"))

    def test_home_drive_root_and_vision_data_are_refused(self):
        self.assertFalse(checkpoints.shadowable(os.path.expanduser("~")))
        self.assertFalse(checkpoints.shadowable(os.path.dirname(os.path.expanduser("~"))))
        root = os.path.abspath(os.sep)
        self.assertFalse(checkpoints.shadowable(root))
        self.assertFalse(checkpoints.shadowable(str(checkpoints.DATA_DIR)))
        self.assertFalse(checkpoints.shadowable(os.path.join(str(checkpoints.DATA_DIR), "workspace")))
        self.assertFalse(checkpoints.shadowable(str(checkpoints.STATE_DIR)))
        with mock.patch.object(checkpoints, "SHADOW_DIR", Path(self.folder) / "inner"):
            self.assertFalse(checkpoints.shadowable(self.folder), "a folder holding the stores themselves")
        self.assertTrue(checkpoints.shadowable(self.folder))

    def test_prune_gone_folders_old_stores_and_the_least_recently_used(self):
        cp = checkpoints.snapshot(self.folder, "x")
        other = os.path.join(os.path.dirname(self.folder), "other")
        os.makedirs(other)
        _write(other, "f.txt", "f\n")
        gone = checkpoints.snapshot(other, "y")
        import shutil
        shutil.rmtree(other)
        checkpoints.prune_shadows()
        self.assertTrue(os.path.isdir(cp.store))
        self.assertFalse(os.path.isdir(gone.store), "its folder is gone")
        old = time.time() - (checkpoints.SHADOW_KEEP_DAYS + 1) * 86400
        os.utime(cp.store, (old, old))
        checkpoints.prune_shadows()
        self.assertFalse(os.path.isdir(cp.store), "unused too long")
        # A pruned store: a clear error, not a crash.
        with self.assertRaises(checkpoints.CheckpointError):
            checkpoints.diff(cp)
        with self.assertRaises(checkpoints.CheckpointError):
            checkpoints.restore(cp)

        # Over SHADOW_STORES, the least recently used go first.
        folders = []
        for i in range(3):
            f = os.path.join(os.path.dirname(self.folder), f"f{i}")
            _write(f, "a.txt", str(i))
            c = checkpoints.snapshot(f, "z")
            t = time.time() - 100 + i
            os.utime(c.store, (t, t))
            folders.append(c.store)
        with mock.patch.object(checkpoints, "SHADOW_STORES", 2):
            checkpoints.prune_shadows()
        self.assertEqual([os.path.isdir(s) for s in folders], [False, False, True], "room left for one more")

    def test_a_git_repository_still_uses_its_own_store(self):
        import subprocess

        subprocess.run(["git", "init", "-q", self.folder], check=True)
        cp = checkpoints.snapshot(self.folder, "repo")
        self.assertEqual(cp.store, "")
        self.assertFalse(self.shadow.exists())


if __name__ == "__main__":
    unittest.main()
