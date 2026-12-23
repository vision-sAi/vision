"""One terminal recording. Only the UI loop writes to the draft."""
import threading


class WhisperDraft:
    def __init__(self, screen, cfg, devices, stop_wake, start_wake, note):
        self.screen = screen
        self.cfg = cfg
        self.devices = devices
        self.stop_wake = stop_wake
        self.start_wake = start_wake
        self.note = note
        self.loop = screen.app.loop
        self.stop = threading.Event()
        self.cancelled = False
        screen.voice_cancel = self.cancel
        screen.voice_status = "Opening Whisper... Esc cancels"

    def cancel(self):
        self.cancelled = True
        self.screen.voice_preview = ""
        self.finish()

    def finish(self):
        self.stop.set()
        self.screen.voice_status = "Cancelling..." if self.cancelled else "Transcribing..."
        self.screen.app.invalidate()

    def preview(self, words=""):
        if not self.stop.is_set() and not self.cancelled:
            self.screen.voice_preview = " ".join(words.split())
            self.screen.voice_status = "Whisper recording - F4 to finish, Esc cancels"
            self.screen.app.invalidate()

    def run(self):
        words, error = "", ""
        try:
            self.stop_wake(join=True)
            if not self.stop.is_set():
                words = self.record()
        except Exception as exc:
            error = f"Dictation failed: {exc}"
        finally:
            self.stop.set()
            if not self.loop.is_closed():
                self.loop.call_soon_threadsafe(self.complete, words, error)

    def record(self):
        from vision import voiceid
        from vision.stt import LiveTranscript

        mic, stt = self.devices()
        stt.warm_up()
        if self.stop.is_set():
            return ""
        live = None
        if self.cfg.live_ms and not self.cfg.only_me and stt.can_preview_live:
            live = LiveTranscript(stt, lambda text: self.loop.call_soon_threadsafe(self.preview, text))
        try:
            self.loop.call_soon_threadsafe(self.preview)
            audio = mic.record_until_enter(self.stop, on_audio=live.feed if live else None,
                                           every_ms=self.cfg.live_ms, limit_s=self.cfg.max_utterance_s)
            self.loop.call_soon_threadsafe(self.finish)
        finally:
            if live and not live.stop():
                raise RuntimeError("speech preview timed out")
        if self.cancelled or not len(audio):
            return ""
        mine, score = voiceid.check(self.cfg, audio, self.note)
        if not mine:
            raise RuntimeError(voiceid.rejected_note(score))
        return stt.transcribe(audio).strip()

    def complete(self, words, error):
        from vision.claude_dictation import draft_insert

        screen = self.screen
        screen.voice_preview = screen.voice_status = ""
        screen.voice_cancel = None
        self.start_wake()
        if not self.cancelled:
            if words:
                buf = screen.area.buffer
                buf.insert_text(draft_insert(buf.document, words))
            else:
                screen.notice(error or "No speech detected")
        screen.app.invalidate()
