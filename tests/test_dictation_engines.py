"""Exercise each provider without opening a real microphone or a model CLI."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from prompt_toolkit.application.current import create_app_session
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput

from vision.config import ListenConfig
from vision.ui import ChatScreen
from vision.whisper_draft import WhisperDraft


class TestEngines(unittest.IsolatedAsyncioTestCase):
    async def test_whisper(self):
        self.enterContext(create_app_session(input=DummyInput(), output=DummyOutput()))
        screen = ChatScreen("", lambda: "")
        screen.app.loop = asyncio.get_running_loop()
        screen._set_text("existing")
        screen.on_submit = Mock()
        mic, stt = Mock(), Mock(can_preview_live=False)
        mic.record_until_enter.return_value = [1]
        stt.transcribe.return_value = "the final words"
        cfg = ListenConfig()
        self.assertEqual(cfg.dictation_engine, "whisper")
        session = WhisperDraft(screen, cfg, lambda: (mic, stt), Mock(), Mock(), Mock())
        session.preview("the first")
        self.assertEqual(screen.voice_preview, "the first")
        await asyncio.to_thread(session.run)
        self.assertFalse(screen.voice_status)
        self.assertFalse(screen.voice_preview)
        self.assertEqual(screen.area.text, "existing the final words")
        screen.on_submit.assert_not_called()
        session = WhisperDraft(screen, cfg, lambda: (mic, stt), Mock(), Mock(), Mock())
        screen.voice_cancel()
        session.complete("late", "")
        self.assertEqual(screen.area.text, "existing the final words")

    @unittest.skipUnless(sys.platform == "win32", "Windows ConPTY")
    async def test_desktop_pipe(self):
        from vision.desktop_voice import DesktopVoice
        from winpty import PtyProcess

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        fake = folder / "fake.py"
        fake.write_text("""
import json, msvcrt, shlex, subprocess, sys
from pathlib import Path
settings = json.loads(Path(sys.argv[-1]).read_text())
def emit(event):
    cmd = settings['hooks'][event][0]['hooks'][0]['command']
    body = dict(hook_event_name=event, prompt='one two three')
    return subprocess.check_output(shlex.split(cmd), input=json.dumps(body).encode())
import time
print('Welcome to Claude Code', flush=True)
time.sleep(.15)
print('Trust this folder?', flush=True)
assert msvcrt.getwch() == chr(13)
emit('SessionStart')
slow = 2
while True:
    assert msvcrt.getwch() == ' '
    print(chr(10095) + ' one too', flush=True)
    assert msvcrt.getwch() == ' '
    time.sleep(slow)  # a busy computer: the preview stays up meanwhile, and must not pass for the final words
    slow = 0
    assert json.loads(emit('UserPromptSubmit'))['decision'] == 'block'
    # Simulate the blocked draft being restored after the hook returns.
    time.sleep(.1)
    print(chr(10095) + ' one two three', flush=True)
    assert msvcrt.getwch() == chr(21)
    print(chr(10095) + ' ', flush=True)
""", encoding="utf-8")
        spawn = PtyProcess.spawn
        def fake_spawn(args, **kwargs):
            return spawn([sys.executable, str(fake), *args[1:]], **kwargs)

        messages = asyncio.Queue()
        def receive(event, text="", note=""):
            messages.put_nowait((event, text))

        app = DesktopVoice()
        with patch("winpty.PtyProcess.spawn", fake_spawn), patch("vision.desktop_voice.emit", receive):
            task = asyncio.create_task(app.run("fake"))
            try:
                async with asyncio.timeout(20):
                    first = await messages.get()
                    self.assertIn("Trust this folder?", first[1])
                    await app.commands.put("f2")
                    while (await messages.get())[0] != "ready":
                        pass
                    for _ in range(3):
                        await app.commands.put("start")
                        while await messages.get() != ("recording", "one too"):
                            pass
                        await app.commands.put("stop")
                        self.assertEqual((await messages.get())[0], "waiting")
                        while (message := await messages.get())[0] == "waiting":
                            pass
                        self.assertEqual(message, ("final", "one two three"))
                    # Start again immediately on final, even before Claude has redrawn.
                    while (await messages.get())[0] != "ready":
                        pass
            finally:
                await app.commands.put("close")
                await task
        self.assertEqual(app.terminal.phase, "closed")
