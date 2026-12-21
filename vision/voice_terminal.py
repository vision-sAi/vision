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


def prompt_words(rows):
    for i in reversed(range(len(rows))):
        match = _PROMPT.match(rows[i])
        if not match:
            continue
        parts = [match[1].strip()]
        for line in rows[i + 1:]:
            if not line.strip() or _RULE.match(line) or not line.startswith(" "):
                break
            if "tap to send" in line.lower() or "? for shortcuts" in line:
                break
            parts.append(line.strip())
        return _METER.sub("", " ".join(parts)).strip()
    return ""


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
                    self.loop.call_soon_threadsafe(self.cancel, "Claude Code voice closed")

    def render(self, data):
        if self.phase == "closed":
            return
        # Keep the terminal grid across turns: Claude redraws only changed cells.
        self.parser.feed(data)
        if self.phase == "recording":
            words = prompt_words(self.display.display)
            if words == self.baseline:
                return
            self.baseline = None
            if words != self.screen.voice_preview:
                self.screen.voice_preview = words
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

    async def reset_input(self, ack):
        # Space starts tap mode only on an empty prompt. The hook removes its
        # acknowledgement before Claude processes the block and redraws.
        self.phase = "resetting"
        self.pending_tap = False
        self.status("")
        for _ in range(40):
            if not ack.exists():
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        if self.phase != "resetting":
            return
        try:
            self.child.write("\x15")  # Ctrl-U clears the dedicated input only.
        except (EOFError, OSError):
            self.cancel("Claude Code disconnected. Run /claudevoice again.")
            return
        await asyncio.sleep(0.1)
        if self.phase == "resetting":
            self.ready()
            if self.pending_tap:
                self.tap()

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
        self.baseline = ""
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
            self.cancel("No draft received. Use /claudevoice again and speak at least three words.")

    def tap(self):
        if self.phase == "resetting":
            self.pending_tap = True
            self.status("Preparing microphone... Esc cancels", 5)
            return
        if self.phase not in ("ready", "recording"):
            return
        try:
            self.child.write(" ")
        except (EOFError, OSError):
            self.cancel("Claude Code disconnected. Run /claudevoice again.")
            return
        if self.phase == "ready":
            self.baseline = prompt_words(self.display.display)
            self.phase = "recording"
            self.status("Claude mic requested - speak 3+ words - F4 to finish, Esc to cancel", 60)
        else:
            self.phase = "waiting"
            self.status("Waiting for Claude transcript... Esc to cancel", 12)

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
