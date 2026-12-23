"""Opt-in Claude Code UserPromptSubmit bridge. Also runs as a standalone hook."""
import asyncio
import json
import shlex
import sys
import tempfile
import time
import uuid
from contextlib import suppress
from pathlib import Path


def forward(folder, event):
    if event.get("hook_event_name") != "UserPromptSubmit":
        raise ValueError("Unexpected hook")
    prompt = event["prompt"]
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Empty prompt")
    target = folder / (uuid.uuid4().hex + ".draft")
    partial = target.with_suffix(".tmp")
    ack = target.with_suffix(".ok")
    try:
        partial.write_text(prompt, encoding="utf-8")
        partial.replace(target)
        for _ in range(60):
            if ack.exists():
                return True
            if not folder.exists():
                return False
            time.sleep(0.05)
        return False
    finally:
        ack.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
        target.unlink(missing_ok=True)


def hook():
    try:
        folder = Path(sys.argv[1])
        event = json.load(sys.stdin.buffer)
        if event.get("hook_event_name") == "SessionStart":
            (folder / "ready").touch()
            return
        accepted = forward(folder, event)
    except Exception:
        accepted = False
    reason = "Inserted in Vision's draft." if accepted else "Vision draft unavailable. Check Vision before retrying."
    print(json.dumps({"decision": "block", "reason": reason, "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True,
    }}))


def draft_insert(document, words):
    left, right = document.text_before_cursor, document.text_after_cursor
    prefix = " " if left and not left[-1].isspace() else ""
    suffix = " " if right and right[0].isalnum() else ""
    return prefix + words + suffix


class DraftBridge:
    def __init__(self, screen, *, interactive=False, on_final=None):
        self.on_final = on_final
        self.terminal = None
        self.closed = False
        self.screen = screen
        self.temp = tempfile.TemporaryDirectory(prefix="vision-voice-", ignore_cleanup_errors=True)
        self.folder = Path(self.temp.name)
        self.settings = self.folder / "settings.json"
        command = shlex.join([Path(sys.executable).as_posix(), "-I", Path(__file__).resolve().as_posix(),
                              self.folder.as_posix()])
        handler = {"type": "command", "command": command, "timeout": 8}
        settings = {"hooks": {"UserPromptSubmit": [{"hooks": [handler]}]}}
        if interactive:
            settings["voice"] = {"enabled": True, "mode": "tap"}
            settings["hooks"]["SessionStart"] = [{"hooks": [handler]}]
        self.settings.write_text(json.dumps(settings), encoding="utf-8")
        self.task = screen.app.create_background_task(self.receive())

    def connect(self, executable):
        from vision.voice_terminal import VoiceTerminal

        self.terminal = VoiceTerminal(self, [executable, "--settings", str(self.settings)])

    def blocked(self, words=""):
        """Whether words can't go in the draft now: something else has the keyboard, or they would be a command."""
        screen = self.screen
        if words.startswith(("/", "!")):
            return True
        return not self.on_final and bool(
            screen.shell_mode or screen._picker or screen._form or screen._qsel is not None
            or screen._qedit is not None or (words and screen.area.text.lstrip().startswith("/")))

    def deliver(self, words, note=""):
        """A finished dictation. No words: `note` says why."""
        screen = self.screen
        screen.voice_preview = ""
        if self.on_final:
            self.on_final(words, note)
        elif words:
            buf = screen.area.buffer
            buf.insert_text(draft_insert(buf.document, words), fire_event=False)
            screen.notice("Claude Code draft received. Enter to send.")
        else:
            screen.notice(note)

    def discard_drafts(self):
        """One that came too late for its own recording must not land in the next."""
        for path in self.folder.glob("*.draft"):
            with suppress(OSError):
                path.unlink()

    async def receive(self):
        while True:
            await asyncio.sleep(0.1)
            if self.terminal and self.terminal.phase not in ("recording", "waiting"):
                continue
            if self.blocked():
                continue
            for path in self.folder.glob("*.draft"):
                try:
                    words = " ".join(path.read_text(encoding="utf-8").split())
                    if self.blocked(words):
                        continue
                    path.unlink()
                    self.deliver(words)
                    ack = path.with_suffix(".ok")
                    ack.touch()
                    if self.terminal:
                        await self.terminal.reset_input(ack)
                except OSError:
                    continue

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.terminal:
            self.terminal.close()
        self.task.cancel()
        self.temp.cleanup()


if __name__ == "__main__":
    hook()
