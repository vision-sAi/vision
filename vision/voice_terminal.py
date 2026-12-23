"""Interactive Windows terminal for Claude Code's tap-to-dictate mode."""
import asyncio
from contextlib import suppress
import re
import signal
import threading


# Only the bottom input, never a previous turn or the recording footer.
_PROMPT = re.compile(r"^\s*[\u276f\u203a>]\s*(.*)$")
_RULE = re.compile(r"^\s*[\u2500\u2501\u254c\u2550-]{4,}")
_METER = re.compile(r"[\u2580-\u259f]+$")


# The normal splash and prompt also draw before SessionStart. Only surface
# screens where the user has a decision to make.
_SETUP = re.compile(
    r"trust (?:this|the|these|your) (?:folder|directory|project|files|workspace)|"
    r"trust the files|safety check:|select (?:a |your )?(?:login|theme)|"
    r"choose (?:a |your )?(?:login|theme)|sign in to Claude|browser didn.t open|"
    r"enter to confirm|press enter to continue|do you want to (?:allow|proceed)",
    re.IGNORECASE,
)


# What Claude's footer says about a recording. Three words or more, stopped by a tap, are submitted for us;
# everything else (a word or two, its own time limits, a lost connection) stays in its input with a note here.
_LIVE = re.compile(r"tap to send", re.IGNORECASE)
_BUSY = re.compile(r"transcribing", re.IGNORECASE)
_STOPPED = re.compile(r"dictation stopped|text kept", re.IGNORECASE)
_TROUBLE = re.compile(
    r"(?:no speech detected|no audio detected|voice connection failed|voice input is failing|"
    r"microphone access is denied|dictation error|voice stream error|couldn.t record|"
    r"voice mode (?:needs|is disabled|couldn.t|could not)|/voice (?:needs|isn.t))(?:\S| (?! ))*",
    re.IGNORECASE,
)

SUBMITS_ITSELF = 3   # words: fewer are left in Claude's input
MIC_S = 10           # no sign of a recording by then: it never started
LONGEST_S = 660      # Claude stops by itself after ten minutes


def read_prompt(rows):
    """The words in Claude's input, and the footer beneath it."""
    for i in reversed(range(len(rows))):
        match = _PROMPT.match(rows[i])
        if not match:
            continue
        parts = [match[1].strip()]
        end = i + 1
        for line in rows[i + 1:]:
            if not line.strip() or _RULE.match(line) or not line.startswith(" "):
                break
            if _LIVE.search(line) or "? for shortcuts" in line:
                break
            parts.append(line.strip())
            end += 1
        return _METER.sub("", " ".join(parts)).strip(), "\n".join(rows[end:])
    return "", ""


def prompt_words(rows):
    return read_prompt(rows)[0]


def follow(shown, words):
    """A long dictation scrolls inside Claude's input: keep what has gone off its top."""
    head = words[:40]
    at = shown.find(head) if len(head) == 40 else -1
    return shown[:at] + words if at > 0 else words


class VoiceTerminal:
    def __init__(self, bridge, argv):
        import pyte
        from winpty import PtyProcess

        self.bridge = bridge
        self.screen = bridge.screen
        size = self.screen.app.output.get_size()
        rows, cols = max(8, min(32, size.rows - 10)), max(40, min(120, size.columns))
        self.display = pyte.Screen(cols, rows)
        self.parser = pyte.Stream(self.display)
        self.child = PtyProcess.spawn(argv, dimensions=(rows, cols))
        self.display.write_process_input = self.child.write
        self.screen.voice_setup_key = self.setup_key
        self.phase = "starting"
        self.deadline = None
        self.pending_tap = False
        self.empty = {""}  # what an empty input reads as: nothing, or Claude's placeholder
        self.stale = ""
        self.loop = asyncio.get_running_loop()
        self.previous_key = getattr(self.screen, 'voice_key', None)
        self.screen.voice_key = self.tap
        self.screen.voice_cancel = self.cancel
        self.status("Getting ready... Esc to cancel", 25)
        threading.Thread(target=self.drain, daemon=True).start()
        self.ready_task = self.screen.app.create_background_task(self.wait_ready())

    def drain(self):
        # Drain terminal output without logging private transcripts.
        try:
            while self.phase != "closed":
                # pywinpty returns an empty string for a keepalive, raises EOFError on exit.
                data = self.child.read(4096)
                if data and self.phase != "closed":
                    with suppress(RuntimeError):  # UI loop can close during the last read
                        self.loop.call_soon_threadsafe(self.render, data)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            if self.phase != "closed":
                with suppress(RuntimeError):
                    self.loop.call_soon_threadsafe(self.fail, "Claude Code voice closed")

    def render(self, data):
        if self.phase == "closed":
            return
        # Keep the terminal grid across turns: Claude redraws only changed cells.
        self.parser.feed(data)
        if self.phase in ("recording", "waiting"):
            words = self.words()
            shown = follow(self.screen.voice_preview, words)
            if words and shown != self.screen.voice_preview:
                self.screen.voice_preview = shown
                self.screen.app.invalidate()
        if self.phase != "starting":
            return
        text = "\n".join(row.rstrip() for row in self.display.display).strip()
        if not _SETUP.search(text):
            if self.screen.voice_setup:
                self.screen.voice_setup = ""
                self.status("Getting ready... Esc to cancel", 25)
            return
        first = not self.screen.voice_setup
        self.screen.voice_setup = text
        if first:
            self.status("Claude setup: arrows to select, F2 sends Enter, Esc cancels", 120)
        else:
            self.screen.app.invalidate()

    def setup_key(self, key):
        if self.phase != "starting" or not self.screen.voice_setup:
            return
        try:
            self.child.write({"up": "\x1b[A", "down": "\x1b[B", "f2": "\r"}[key])
        except (EOFError, OSError):
            self.cancel("Claude Code closed during setup.")

    async def wait_ready(self):
        while not (self.bridge.folder / "ready").exists():
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
        if self.phase == "starting":
            self.ready()

    def words(self):
        words = prompt_words(self.display.display)
        return "" if words in self.empty else words

    def write(self, keys):
        try:
            self.child.write(keys)
            return True
        except (EOFError, OSError):
            self.fail("Claude Code disconnected")
            return False

    async def reset_input(self, ack=None):
        # Space starts tap mode only on an empty prompt. The hook removes its
        # acknowledgement before Claude processes the block and redraws.
        self.phase = "resetting"
        self.pending_tap = False
        self.status("")
        if ack:
            for _ in range(40):
                if not ack.exists():
                    break
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.3)
        await self.clear_input()

    async def clear_input(self):
        # Ctrl-U takes one line at a time, so a long dictation needs several. Text it
        # doesn't move is the placeholder of an input that is already empty.
        stuck = 0
        for sent in range(100):
            if self.phase != "resetting":
                return
            before = prompt_words(self.display.display)
            if sent and before in self.empty:
                break
            if not self.write("\x15"):
                return
            for _ in range(6):
                await asyncio.sleep(0.05)
                if self.phase != "resetting":
                    return
                if prompt_words(self.display.display) != before:
                    stuck = 0
                    break
            else:
                stuck += 1
                if stuck == 2:
                    self.empty.add(before)
                    break
        self.ready()
        if self.pending_tap:
            self.pending_tap = False
            self.tap()

    async def watch(self):
        """Follow one recording from the tap that starts it until its words are in."""
        began = changed = seen_live = self.loop.time()
        waiting = 0
        live = entered = retapped = transcribed = False
        last = None
        while True:
            await asyncio.sleep(0.1)
            if self.phase not in ("recording", "waiting"):
                return
            now = self.loop.time()
            footer = read_prompt(self.display.display)[1]
            words = self.words()
            recording = bool(_LIVE.search(footer))
            trouble = _TROUBLE.search(footer)
            trouble = " ".join(trouble[0].split()) if trouble else ""
            if trouble == self.stale:
                trouble = ""  # still up from the last recording
            else:
                self.stale = ""
            if recording:
                seen_live = now
                if not live:
                    live = True
                    if self.phase == "recording":
                        self.status("Claude is listening - F4 to finish, Esc to cancel", LONGEST_S)
            if trouble and not words:
                self.stale = trouble
                self.bridge.deliver("", trouble)
                await self.reset_input()
                return
            if self.phase == "recording":
                if not live and not words and now - began > MIC_S:
                    self.fail("Claude Code's microphone didn't start")
                    return
                if live and not recording and (_STOPPED.search(footer) or now - seen_live > 3):
                    self.finishing()
                continue

            if not waiting:
                waiting = changed = now
            if recording and not retapped and now - waiting > 2:
                retapped = True  # the tap was missed, or landed just after Claude stopped and started it again
                if not self.write(" "):
                    return
            busy = bool(_BUSY.search(footer))
            transcribed = transcribed or busy
            if (words, recording) != last or recording or busy:
                last = words, recording
                changed = now
                continue
            steady = now - changed
            few = len(words.split()) < SUBMITS_ITSELF
            # Left there for good, or only the preview still up while a slow hook brings the real ones?
            left = _STOPPED.search(footer) or (transcribed and few)
            if not words:
                # Words that were there and went are on their way through the hook.
                if not self.screen.voice_preview and steady > 6:
                    self.bridge.deliver("", "No speech detected")
                    await self.reset_input()
                    return
            elif steady > (1 if left else 4) and not self.bridge.blocked(words):
                if not few and not entered:
                    entered = True
                    changed = now + 4  # time for the hook to answer
                    if not self.write("\r"):
                        return
                else:
                    self.bridge.deliver(follow(self.screen.voice_preview, words))
                    await self.reset_input()
                    return

    def finishing(self):
        self.phase = "waiting"
        self.status("Waiting for Claude transcript... Esc to cancel", 30)

    def status(self, message, timeout=0):
        if self.deadline:
            self.deadline.cancel()
        if timeout:
            self.deadline = self.loop.call_later(timeout, self.expired)
        self.screen.voice_status = message
        self.screen.app.invalidate()

    def ready(self):
        first = self.phase == "starting"
        self.phase = "ready"
        self.screen.voice_setup = ""
        self.screen.voice_setup_key = None
        self.screen.voice_preview = ""
        self.status("")
        if first:
            self.screen.notice("F4 to dictate with Claude Code. F4 again to finish.")

    def expired(self):
        if self.phase == "starting":
            if self.screen.voice_setup:
                self.cancel("Claude opened but its startup hook never checked in. Try /claudevoice manual.")
            else:
                self.cancel("No startup response from Claude Code. Try /claudevoice manual.")
        else:
            self.fail("No transcript came back from Claude Code")

    def tap(self):
        if self.phase == "resetting":
            self.pending_tap = True
            self.status("Preparing microphone... Esc cancels", 15)
            return
        if self.phase not in ("ready", "recording"):
            return
        if self.phase == "ready" and self.words():
            # Text came back into the input after it was cleared; a tap now would only type a space.
            self.phase = "resetting"
            self.tap()
            self.task = self.screen.app.create_background_task(self.clear_input())
            return
        if not self.write(" "):
            return
        if self.phase == "ready":
            self.bridge.discard_drafts()
            trouble = _TROUBLE.search(read_prompt(self.display.display)[1])
            self.stale = " ".join(trouble[0].split()) if trouble else ""
            self.phase = "recording"
            self.status("Opening the microphone... Esc to cancel", LONGEST_S)
            self.task = self.screen.app.create_background_task(self.watch())
        else:
            self.finishing()

    def fail(self, message):
        """Something broke: the words so far are still the user's."""
        if self.phase in ("recording", "waiting"):
            words = self.screen.voice_preview
            if words and not self.bridge.blocked(words):
                self.bridge.deliver(words)
        self.cancel(message + ". F4 reconnects.")

    def cancel(self, message="Claude voice off. /claudevoice reconnects."):
        if self.phase != "closed":
            self.bridge.close()
            self.screen.notice(message)

    def close(self):
        self.phase = "closed"
        self.screen.voice_preview = ""
        self.screen.voice_setup = ""
        self.screen.voice_setup_key = None
        self.parser = self.display = None
        self.status("")
        self.ready_task.cancel()
        self.screen.voice_key = self.previous_key
        self.screen.voice_cancel = None
        # Only terminate this dedicated PTY child, never the user's regular CLI.
        try:
            if self.child.isalive():
                self.child.kill(signal.SIGTERM)
        except OSError:
            pass
