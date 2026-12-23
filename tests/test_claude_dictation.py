import asyncio
import json
import shlex
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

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

    def test_footer_is_not_the_words(self):
        from vision.voice_terminal import read_prompt

        rows = ["\u276f no speech detected", "  tap that", "\u2500" * 30, "  REC \u00b7 tap to send"]
        self.assertEqual(read_prompt(rows), ("no speech detected tap that", "\u2500" * 30 + "\n  REC \u00b7 tap to send"))

    def test_scrolled_input_keeps_its_top(self):
        from vision.voice_terminal import follow

        text = " ".join(f"word{i}" for i in range(60))
        self.assertEqual(follow(text, text[100:] + " more"), text + " more")
        self.assertEqual(follow(text, text + " more"), text + " more")
        self.assertEqual(follow("the file", "the files"), "the files")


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


# Claude's input as the docs and the CLI have it: Space starts on an empty input only, three words or more are
# submitted by the tap that stops it, and whatever else ends a recording leaves its words there with a note.
FAKE = """
import json, msvcrt, shlex, subprocess, sys, time
from pathlib import Path
here = Path(__file__).parent
settings = json.loads((here / 'settings.json').read_text())
def emit(event, prompt=''):
    cmd = settings['hooks'][event][0]['hooks'][0]['command']
    body = dict(hook_event_name=event, prompt=prompt)
    return json.loads(subprocess.check_output(shlex.split(cmd), input=json.dumps(body).encode()) or 'null')
def draw(lines, footer=''):
    out = chr(27) + '[2J' + chr(27) + '[H' + chr(10095) + ' ' + (chr(13) + chr(10) + '  ').join(lines or [''])
    print(out + chr(13) + chr(10) + chr(9472) * 30 + chr(13) + chr(10) + '  ' + footer, end='', flush=True)
def submit():
    global lines
    said, lines = lines, []
    draw(lines, 'Working')
    emit('UserPromptSubmit', ' '.join(said))
    time.sleep(.1)
    lines = said  # a blocked prompt comes back
    draw(lines)
def log(what):
    with open(here / 'log', 'a') as f: f.write(what + chr(10))
lines, live = [], None
emit('SessionStart')
draw(lines)
plays = iter(json.loads((here / 'plays.json').read_text()))
while True:
    key = msvcrt.getwch()
    if key == chr(21):
        lines = lines[:-1]
        draw(lines)
    elif key == chr(13):
        log('enter')
        submit()
    elif key == ' ' and live:
        log('stop')
        end, live = live['end'], None
        draw(lines, 'Transcribing...')
        time.sleep(.2)
        if end == 'silent':
            draw(lines, 'No speech detected.')
        elif sum(len(l.split()) for l in lines) >= 3:
            submit()
        else:
            draw(lines)
    elif key == ' ' and lines:
        log('typed a space')
    elif key == ' ':
        log('start')
        live = next(plays)
        if live['end'] == 'dead':
            live = None
            continue
        draw(lines, 'REC - tap to send')
        time.sleep(.1)
        lines = list(live['lines'])
        draw(lines, 'REC - tap to send')
        if live['end'] == 'die':
            time.sleep(.3)
            sys.exit()
        if live['end'] == 'auto':
            time.sleep(.3)
            live = None
            draw(lines, 'dictation stopped after 1m with no new words')
"""


@unittest.skipUnless(sys.platform == "win32", "Windows ConPTY")
class TestEndings(unittest.IsolatedAsyncioTestCase):
    async def open(self, *plays):
        from vision.voice_terminal import VoiceTerminal

        self.enterContext(create_app_session(input=DummyInput(), output=DummyOutput()))
        self.screen = ChatScreen("", lambda: "")
        self.bridge = DraftBridge(self.screen, interactive=True)
        self.addCleanup(self.bridge.close)
        self.folder = self.bridge.folder
        (self.folder / "plays.json").write_text(json.dumps([{"lines": lines, "end": end} for lines, end in plays]))
        (self.folder / "fake.py").write_text(FAKE, encoding="utf-8")
        self.term = self.bridge.terminal = VoiceTerminal(self.bridge, [sys.executable, str(self.folder / "fake.py")])
        await self.until(lambda: self.term.phase == "ready")

    async def until(self, what, seconds=9):
        async with asyncio.timeout(seconds):
            while not what():
                await asyncio.sleep(0.02)

    async def dictate(self, shown):
        self.term.tap()
        await self.until(lambda: self.screen.voice_preview == shown)

    async def finish(self):
        self.term.tap()
        self.assertEqual(self.term.phase, "waiting")
        await self.until(lambda: self.term.phase == "ready")

    def log(self):
        return (self.folder / "log").read_text().split("\n")[:-1]

    async def test_a_word_or_two_then_several_lines_then_more(self):
        await self.open((["yes"], "tap"), (["one two three", "four five", "six"], "tap"), (["and more words"], "tap"))
        await self.dictate("yes")
        await self.finish()
        self.assertEqual(self.screen.area.text, "yes")
        await self.dictate("one two three four five six")
        await self.finish()
        await self.dictate("and more words")
        await self.finish()
        self.assertEqual(self.screen.area.text, "yes one two three four five six and more words")
        self.assertEqual(self.log(), ["start", "stop"] * 3)

    async def test_claude_stops_by_itself(self):
        await self.open((["what I said so far"], "auto"), (["then this too"], "tap"))
        self.term.tap()
        await self.until(lambda: self.screen.area.text and self.term.phase == "ready")
        self.assertEqual(self.screen.area.text, "what I said so far")
        self.assertEqual(self.log(), ["start", "enter"])
        await self.dictate("then this too")
        await self.finish()
        self.assertEqual(self.screen.area.text, "what I said so far then this too")

    async def test_nothing_heard_keeps_the_session(self):
        await self.open(([], "silent"), (["now it works"], "tap"))
        self.screen.notice = Mock()
        self.term.tap()
        await self.until(lambda: "listening" in self.screen.voice_status)
        self.assertGreater(self.term.deadline.when() - self.term.loop.time(), 600)  # long dictations aren't cut off
        await self.finish()
        self.screen.notice.assert_called_with("No speech detected.")
        self.assertEqual(self.screen.area.text, "")
        await self.dictate("now it works")
        await self.finish()
        self.assertEqual(self.screen.area.text, "now it works")

    async def test_words_survive_claude_closing(self):
        await self.open((["do not lose this"], "die"))
        await self.dictate("do not lose this")
        await self.until(lambda: self.term.phase == "closed")
        self.assertEqual(self.screen.area.text, "do not lose this")

    async def test_microphone_that_never_starts(self):
        await self.open(([], "dead"))
        self.screen.notice = Mock()
        with patch("vision.voice_terminal.MIC_S", 0.5):
            self.term.tap()
            await self.until(lambda: self.term.phase == "closed")
        self.assertIn("didn't start", self.screen.notice.call_args[0][0])

    async def test_a_late_draft_stays_out_of_the_next_one(self):
        await self.open((["the new words"], "tap"))
        (self.folder / "old.draft").write_text("stale words")
        await self.dictate("the new words")
        await self.finish()
        self.assertEqual(self.screen.area.text, "the new words")
