import asyncio
import json
import shlex
import subprocess
import sys
import unittest
from unittest.mock import Mock

from prompt_toolkit.application.current import create_app_session
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput

from vision.claude_dictation import DraftBridge
from vision.ui import ChatScreen


class TestPromptWords(unittest.TestCase):
    def test_wrapped_prompt_without_footer_or_meter(self):
        from vision.voice_terminal import prompt_words

        rows = ["\u276f old", "  previous reply", "\u2500" * 30,
                "\u276f this is", "  a draft\u2585", "\u2500" * 30, "  REC  tap to send"]
        self.assertEqual(prompt_words(rows), "this is a draft")
        self.assertEqual(prompt_words(rows + ["\u276f  \u2586"]), "")
        self.assertEqual(prompt_words(["  REC  tap to send"]), "")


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

    async def test_inline_preview(self):
        screen = self.screen
        screen._set_text("check please")
        screen.area.buffer.cursor_position = 5
        for words in ("the file", "the files"):
            screen.voice_preview = words
            row = screen.area.control.create_content(80, 5).get_line(0)
            self.assertIn("check " + words + " please", "".join(part[1] for part in row))
            self.assertEqual(screen.area.text, "check please")
            self.assertEqual(screen.area.buffer.cursor_position, 5)

    async def test_invalid_input(self):
        self.assertIn("unavailable", await self.submit({}))
        self.assertEqual(self.screen.area.text, "")

    async def test_disconnected(self):
        self.bridge.close()
        self.assertIn("unavailable", await self.submit({"hook_event_name": "UserPromptSubmit", "prompt": "hello"}))
        self.assertEqual(self.screen.area.text, "")


@unittest.skipUnless(sys.platform == "win32", "Windows ConPTY")
class TestVoiceTerminal(unittest.IsolatedAsyncioTestCase):
    async def test_tap_to_draft(self):
        from prompt_toolkit.application.current import set_app
        from prompt_toolkit.key_binding.key_processor import KeyPress
        from prompt_toolkit.keys import Keys
        from vision.voice_terminal import VoiceTerminal

        self.enterContext(create_app_session(input=DummyInput(), output=DummyOutput()))
        screen = ChatScreen("", lambda: "")
        screen.on_submit = Mock()
        screen._set_text("existing")
        bridge = DraftBridge(screen, interactive=True)
        self.addCleanup(bridge.close)
        fake = bridge.folder / "fake.py"
        fake.write_text("""
import json, msvcrt, shlex, subprocess
from pathlib import Path
settings = json.loads(Path(__file__).with_name('settings.json').read_text())
assert settings['voice'] == {'enabled': True, 'mode': 'tap'}
def emit(event):
    cmd = settings['hooks'][event][0]['hooks'][0]['command']
    body = dict(hook_event_name=event, prompt='one two three')
    return subprocess.check_output(shlex.split(cmd), input=json.dumps(body).encode())
print('Trust this folder?', flush=True)
assert msvcrt.getwch() == chr(13)
emit('SessionStart')
while True:
    print(chr(10095) + ' ', flush=True)
    assert msvcrt.getwch() == ' '
    print(chr(10095) + ' one too' + chr(9604), flush=True)
    assert msvcrt.getwch() == ' '
    assert json.loads(emit('UserPromptSubmit'))['decision'] == 'block'
    assert msvcrt.getwch() == chr(21)
""", encoding="utf-8")
        term = bridge.terminal = VoiceTerminal(bridge, [sys.executable, str(fake)])

        def press(key):
            with set_app(screen.app):
                processor = screen.app.key_processor
                processor.feed(KeyPress(key))
                processor.process_keys()

        async def ready():
            async with asyncio.timeout(6):
                while term.phase != "ready":
                    self.assertNotEqual(term.phase, "closed")
                    await asyncio.sleep(0.05)

        async with asyncio.timeout(5):
            while "Trust this folder?" not in screen.voice_setup:
                await asyncio.sleep(0.05)
        press(Keys.ControlM)
        self.assertEqual(term.phase, "starting")
        press(Keys.F2)
        await ready()
        self.assertEqual(screen.voice_setup, "")
        for i in (1, 2):
            press(Keys.F4)
            self.assertEqual(term.phase, "recording")
            async with asyncio.timeout(3):
                while screen.voice_preview != "one too":
                    await asyncio.sleep(0.05)
            self.assertEqual(screen.area.text, "existing" + " one two three" * (i - 1))
            press(Keys.ControlM)
            screen.on_submit.assert_not_called()
            press(Keys.F4)
            self.assertEqual(term.phase, "waiting")
            await ready()
            self.assertEqual(screen.voice_preview, "")
            self.assertEqual(screen.area.text, "existing" + " one two three" * i)
        press(Keys.F4)
        async with asyncio.timeout(3):
            while screen.voice_preview != "one too":
                await asyncio.sleep(0.05)
        press(Keys.Escape)
        self.assertEqual(screen.voice_preview, "")
        self.assertEqual(screen.area.text, "existing one two three one two three")
        self.assertTrue(bridge.closed)
        self.assertFalse(screen.voice_status)
        screen.on_submit.assert_not_called()
