from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from vision import clis


class GrokLoginStatusTests(unittest.TestCase):
    """Grok 2.x lists its models when signed out, so the stored login decides first."""

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = {k: v for k, v in os.environ.items() if k != "XAI_API_KEY"}
        for p in (patch("vision.models.GROK_HOME", self.home.name), patch.dict(os.environ, env, clear=True),
                  patch.object(clis, "find_cli", return_value="grok")):
            p.start()
            self.addCleanup(p.stop)
        self.ran = []
        run = patch.object(clis.subprocess, "run", side_effect=lambda cmd, **kw: self.ran.append(cmd) or
                           subprocess.CompletedProcess(cmd, 0, "grok-4.7\n", ""))
        run.start()
        self.addCleanup(run.stop)

    def _auth(self, data):
        with open(os.path.join(self.home.name, "auth.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_no_stored_login_is_signed_out_without_running_grok(self):
        self.assertFalse(clis.grok_login_status()[0])
        self._auth({})
        self.assertFalse(clis.grok_login_status()[0])
        self.assertEqual(self.ran, [])

    def test_a_stored_login_or_api_key_asks_the_cli(self):
        self._auth({"cursor::session": {"auth_mode": "session"}})
        self.assertEqual(clis.grok_login_status(), (True, "grok-4.7"))
        os.remove(os.path.join(self.home.name, "auth.json"))
        with patch.dict(os.environ, {"XAI_API_KEY": "k"}):
            self.assertTrue(clis.grok_login_status()[0])
        self.assertEqual(len(self.ran), 2)


if __name__ == "__main__":
    unittest.main()
