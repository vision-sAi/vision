import asyncio
import json
import shlex
import subprocess
import unittest
from unittest.mock import Mock

from prompt_toolkit.application.current import create_app_session
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput

from vision.claude_dictation import DraftBridge
from vision.ui import ChatScreen


class TestClaudeDictation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(create_app_session(input=DummyInput(), output=DummyOutput()))
        self.screen = ChatScreen("", lambda: "")
        self.screen.on_submit = Mock()
        self.bridge = DraftBridge(self.screen)
        self.addCleanup(self.bridge.close)
        settings = json.loads(self.bridge.settings.read_text())
        self.command = settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]

    async def submit(self, event):
        result = await asyncio.to_thread(subprocess.run, shlex.split(self.command),
                                         input=json.dumps(event).encode(), capture_output=True, timeout=6)
        self.assertEqual(result.returncode, 0, result.stderr)
        response = json.loads(result.stdout)
        self.assertEqual(response["decision"], "block")
        self.screen.on_submit.assert_not_called()
        return response["reason"]

    async def test_insert_at_cursor(self):
        self.screen._set_text("check please")
        self.screen.area.buffer.cursor_position = 5
        reason = await self.submit({"hook_event_name": "UserPromptSubmit", "prompt": "caf\u00e9 & $HOME"})
        self.assertIn("Inserted", reason)
        self.assertEqual(self.screen.area.text, "check caf\u00e9 & $HOME please")
        self.assertEqual(list(self.bridge.folder.iterdir()), [self.bridge.settings])

    async def test_invalid_input(self):
        self.assertIn("unavailable", await self.submit({}))
        self.assertEqual(self.screen.area.text, "")

    async def test_disconnected(self):
        self.bridge.close()
        self.assertIn("unavailable", await self.submit({"hook_event_name": "UserPromptSubmit", "prompt": "hello"}))
        self.assertEqual(self.screen.area.text, "")
