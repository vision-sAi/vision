"""Interactive Windows terminal for Claude Code's tap-to-dictate mode."""
import asyncio
import signal
import threading


class VoiceTerminal:
    def __init__(self, bridge, argv):
        from winpty import PtyProcess

        self.bridge = bridge
        self.screen = bridge.screen
        self.child = PtyProcess.spawn(argv, dimensions=(32, 120))
        self.phase = "starting"
        self.deadline = None
        self.loop = asyncio.get_running_loop()
        self.screen.voice_key = self.tap
        self.screen.voice_cancel = self.cancel
        self.status("Starting Claude Code voice... Esc to cancel", 25)
        threading.Thread(target=self.drain, daemon=True).start()
        self.ready_task = self.screen.app.create_background_task(self.wait_ready())

    def drain(self):
        # Drain terminal output without logging private transcripts.
        try:
            while self.phase != "closed":
                # pywinpty returns an empty string for a keepalive, raises EOFError on exit.
                self.child.read(4096)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            if not self.loop.is_closed():
                self.loop.call_soon_threadsafe(self.cancel, "Claude Code voice closed")

    async def wait_ready(self):
        while not (self.bridge.folder / "ready").exists():
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
        if self.phase == "starting":
            self.ready()

    def status(self, message, timeout=0):
        if self.deadline:
            self.deadline.cancel()
        if timeout:
            self.deadline = self.loop.call_later(timeout, self.expired)
        self.screen.voice_status = message
        self.screen.app.invalidate()

    def ready(self):
        self.phase = "ready"
        self.status("")
        self.screen.notice("F4 to dictate with Claude Code. F4 again to finish.")

    def expired(self):
        if self.phase == "starting":
            self.cancel("Claude Code didn't start. Check login and trust with /claudevoice manual.")
        else:
            self.cancel("No draft received. Use /claudevoice again and speak at least three words.")

    def tap(self):
        if self.phase not in ("ready", "recording"):
            return
        try:
            self.child.write(" ")
        except (EOFError, OSError):
            self.cancel("Claude Code disconnected. Run /claudevoice again.")
            return
        if self.phase == "ready":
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
        self.status("")
        self.ready_task.cancel()
        self.screen.voice_key = None
        self.screen.voice_cancel = None
        # Only terminate this dedicated PTY child, never the user's regular CLI.
        try:
            if self.child.isalive():
                self.child.kill(signal.SIGTERM)
        except OSError:
            pass
