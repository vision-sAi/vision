"""Local desktop dictation over the app's private stdin/stdout pipes."""
import asyncio
import json
import sys
import threading
from types import SimpleNamespace

from vision.claude_dictation import DraftBridge


def emit(event, text=""):
    print(json.dumps({"type": event, "text": text}), flush=True)


class DesktopVoice:
    """Translate the same terminal state changes into desktop events."""
    voice_setup = voice_preview = ""
    last = None
    terminal = None

    def __init__(self):
        self.app = self.output = self
        self.commands = asyncio.Queue()

    create_background_task = staticmethod(asyncio.create_task)

    def get_size(self):
        return SimpleNamespace(columns=112, rows=36)

    def invalidate(self):
        if not self.terminal:
            return
        phase = self.terminal.phase
        if phase == "closed":
            return
        text = self.voice_setup if phase == "starting" else self.voice_preview
        if (phase, text) != self.last:
            self.last = phase, text
            emit(phase, text)

    def notice(self, message):
        if self.terminal and self.terminal.phase == "closed":
            if "No draft received" in message:
                message = "No transcript received. Try again with at least three words."
            emit("error", message.split(". Try /")[0].split(". Run /")[0])
            self.commands.put_nowait("close")

    async def run(self, executable):
        bridge = DraftBridge(self, interactive=True, on_final=lambda text: emit("final", text))
        try:
            bridge.connect(executable)
            self.terminal = bridge.terminal
            while (key := await self.commands.get()) != "close":
                phase = self.terminal.phase
                if key in ("up", "down", "f2"):
                    self.terminal.setup_key(key)
                elif (key, phase) in (("start", "ready"), ("start", "resetting"), ("stop", "recording")):
                    self.terminal.tap()
        finally:
            bridge.close()


async def main():
    from vision.brain import find_claude

    app = DesktopVoice()
    loop = asyncio.get_running_loop()

    def read():
        try:
            for line in getattr(sys.stdin.buffer, "raw", sys.stdin.buffer):
                loop.call_soon_threadsafe(app.commands.put_nowait, line.decode().strip())
        finally:
            if not loop.is_closed():
                loop.call_soon_threadsafe(app.commands.put_nowait, "close")

    threading.Thread(target=read, daemon=True).start()
    await app.run(find_claude())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        emit("error", str(exc))
