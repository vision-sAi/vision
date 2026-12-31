"""Agents a dead `vision serve` left at work are ended by the next one, and only those (vision/leftovers.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from vision import leftovers

IDLE = [sys.executable, "-c", "import time; time.sleep(60)"]


class LeftoverTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "agents"
        for patched in (patch.object(leftovers, "DIR", self.dir), patch.object(leftovers, "_noting", True)):
            patched.start()
            self.addCleanup(patched.stop)

    def agent(self) -> subprocess.Popen:
        proc = subprocess.Popen(IDLE)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        leftovers.note(proc)
        return proc

    def left(self, proc, **changed) -> Path:
        """The note of `proc`, as if another Vision had made it."""
        file = self.dir / str(proc.pid)
        file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), **changed}), encoding="utf-8")
        return file

    def gone(self, file: Path) -> bool:
        end = time.monotonic() + 15
        while file.exists() and time.monotonic() < end:
            time.sleep(0.02)
        return not file.exists()

    def test_one_whose_vision_is_gone_is_ended(self):
        proc = self.agent()
        file = self.left(proc, by_born="long ago")
        said = []
        self.assertEqual(leftovers.end(said.append), 1)
        proc.wait(15)
        self.assertTrue(self.gone(file))
        self.assertEqual(said, ["ended 1 agent still at work for a Vision that stopped"])
        self.assertEqual(leftovers.end(said.append), 0)

    def test_one_of_a_vision_still_there_works_on(self):
        proc = self.agent()
        self.assertEqual(leftovers.end(lambda _: None), 0)
        self.assertIsNone(proc.poll())
        self.assertTrue((self.dir / str(proc.pid)).exists())

    def test_another_program_that_has_the_number_since_is_left_alone(self):
        proc = self.agent()
        file = self.left(proc, by_born="long ago", born="long ago")
        self.assertEqual(leftovers.end(lambda _: None), 0)
        self.assertIsNone(proc.poll())
        self.assertFalse(file.exists())

    def test_one_that_ends_is_forgotten_and_nothing_is_noted_outside_serve(self):
        proc = self.agent()
        proc.kill()
        self.assertTrue(self.gone(self.dir / str(proc.pid)))
        with patch.object(leftovers, "_noting", False):
            other = self.agent()
        self.assertFalse((self.dir / str(other.pid)).exists())

    def test_a_torn_note_stops_nothing(self):
        self.dir.mkdir(exist_ok=True)
        (self.dir / "12").write_text("{", encoding="utf-8")
        (self.dir / "notes").write_text("{}", encoding="utf-8")
        said = []
        self.assertEqual(leftovers.end(said.append), 0)
        self.assertEqual(len(said), 2)

    def test_one_that_is_over_is_nobody_even_while_it_is_held_on_to(self):
        proc = subprocess.Popen([sys.executable, "-c", ""])  # its handle stays open here, as a dead Vision's can
        proc.wait(30)
        self.assertEqual(leftovers._born(proc.pid), "")

    def test_a_process_is_told_from_a_later_one(self):
        self.assertTrue(leftovers._born(os.getpid()))
        self.assertEqual(leftovers._born(os.getpid()), leftovers._born(os.getpid()))


if __name__ == "__main__":
    unittest.main()
