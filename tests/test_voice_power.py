import os
import tempfile
import time
import unittest

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from pathlib import Path
from unittest.mock import patch

import numpy as np

from vision import server


class VoiceEnabledTests(unittest.TestCase):
    """[voice] enabled as config.toml says it now, for terminals that read their config before it changed."""

    def test_it_follows_the_file(self):
        from vision import config

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            with patch.object(config, "CONFIG_PATH", path), patch.object(config, "_voice_seen", (-1.0, True)):
                self.assertTrue(config.voice_enabled(), "no file: on")
                path.write_text("[voice]\nenabled = false\n")
                self.assertFalse(config.voice_enabled())
                time.sleep(0.01)
                path.write_text("[voice]\nengine = \"qwen3\"\n")
                os.utime(path, (time.time() + 5, time.time() + 5))
                self.assertTrue(config.voice_enabled(), "no key: on")

    def test_save_keeps_the_rest(self):
        from vision import config

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text("[voice]\n# the voice\nvoice = \"jarvis\"\n")
            with patch.object(config, "CONFIG_PATH", path), patch.object(config, "ensure_dirs", lambda: None):
                config.save_voice_enabled(False)
            text = path.read_text()
            self.assertIn("enabled = false", text)
            self.assertIn('voice = "jarvis"', text)
            self.assertIn("# the voice", text)


class HubVoicePowerTests(unittest.TestCase):
    def _hub(self):
        from vision.config import Config
        from vision.server import Hub

        class Brain:
            provider, workdir = "claude", "/tmp"

            def __init__(self, cfg, session_id=None):
                self.cfg, self.session_id, self.handoff = cfg, session_id, None

            def resolved_model(self):
                return self.cfg.model

        cfg = Config()
        creating = patch("vision.brain.create_brain", side_effect=lambda config, **kw: Brain(config, kw.get("session_id")))
        creating.start()
        self.addCleanup(creating.stop)
        hub = Hub(cfg, Brain(cfg.brain), "token", log=lambda *_: None, open_initial=False, journal_enabled=False)
        self.posted = []
        hub.post = self.posted.append
        return hub

    def test_off_unloads_both_and_refuses_to_load_them_again(self):
        from vision.server import VoiceOff

        hub = self._hub()
        closed = []

        class Loaded:
            def __init__(self, name):
                self.name = name

            def close(self):
                closed.append(self.name)

        hub._speaker, hub._stt = Loaded("voice"), Loaded("ears")
        hub.voice_power(False)
        self.assertEqual(closed, ["ears", "voice"], "Whisper first, then the voice")
        self.assertIsNone(hub._speaker)
        self.assertIsNone(hub._stt)
        self.assertIn({"type": "voice_power", "on": False}, self.posted)
        with self.assertRaises(VoiceOff):
            hub.speaker()
        with self.assertRaises(VoiceOff):
            hub.stt()
        self.assertFalse(hub.hello()["voice_on"])
        self.assertTrue(hub.hello()["read_aloud"], "a reply can still be read aloud: the phone says it in its own voice")

    def test_on_loads_them_in_the_background_and_saves(self):
        hub = self._hub()
        hub.cfg.voice.enabled = False
        warmed, saved = [], []
        hub.warm_up = lambda titles=True: warmed.append(titles)
        with patch("vision.config.save_voice_enabled", saved.append):
            hub.voice_power(True, save=True)
        self.assertEqual(saved, [True])
        self.assertEqual(warmed, [False], "the voice and ears, not the chat titles again")
        self.assertTrue(hub.cfg.voice.enabled)
        self.assertIn({"type": "voice_power", "on": True}, self.posted)

    def test_starting_with_the_voice_off_loads_nothing(self):
        hub = self._hub()
        hub.cfg.voice.enabled = False
        with patch.object(hub, "speaker") as speaker, patch.object(hub, "stt") as stt:
            hub.warm_up(titles=False)
            time.sleep(0.1)
        speaker.assert_not_called()
        stt.assert_not_called()

    def test_the_endpoint_switches_it_and_speech_answers_503_while_off(self):
        from fastapi.testclient import TestClient

        from vision.server import create_app

        hub = self._hub()
        hub.warm_up = lambda titles=True: None
        app = create_app(hub)
        with patch("vision.config.save_voice_enabled", lambda on: None):
            client = TestClient(app)
            auth = {"Authorization": "Bearer token"}
            self.assertEqual(client.post("/voice/power", json={"on": False}, headers=auth).json(), {"on": False})
            r = client.post("/speak", json={"text": "hello"}, headers=auth)
            self.assertEqual(r.status_code, 503)
            self.assertIn("voice is off", r.json()["detail"])
            self.assertFalse(client.get("/voice", headers=auth).json()["on"])
            self.assertEqual(client.post("/voice/power", json={"on": "yes"}, headers=auth).status_code, 400)


class HubKeepWarmTests(HubVoicePowerTests):
    """Keep voice loaded ([voice] keep_warm): nothing loads at start; on, what a turn loaded stays idle_unload_s
    after the last use; off, it goes the moment nothing uses it."""

    test_off_unloads_both_and_refuses_to_load_them_again = None
    test_on_loads_them_in_the_background_and_saves = None
    test_starting_with_the_voice_off_loads_nothing = None
    test_the_endpoint_switches_it_and_speech_answers_503_while_off = None

    def _loaded(self, hub):
        closed = []

        class Loaded:
            def __init__(self, name):
                self.name = name

            def close(self):
                closed.append(self.name)

        hub._speaker, hub._stt = Loaded("voice"), Loaded("ears")
        return closed

    def test_starting_loads_nothing_either_way(self):
        for keep in (True, False):
            hub = self._hub()
            hub.cfg.voice.keep_warm = keep
            with patch.object(hub, "speaker") as speaker, patch.object(hub, "stt") as stt:
                hub.warm_up(titles=False)
                time.sleep(0.1)
            speaker.assert_not_called()
            stt.assert_not_called()

    def test_kept_loaded_it_lingers_a_minute_then_goes(self):
        hub = self._hub()
        self.assertEqual(hub.cfg.voice.idle_unload_s, 60)
        closed = self._loaded(hub)
        hub._voice_used = time.monotonic() - 50
        self.assertFalse(hub.voice_idle_check())
        hub.voice_done()
        self.assertEqual(closed, [], "a use ending does not unload it while kept loaded")
        hub._voice_used = time.monotonic() - 61
        self.assertTrue(hub.voice_idle_check())
        self.assertEqual(closed, ["ears", "voice"])
        self.assertIsNone(hub._speaker)
        self.assertFalse(hub.voice_idle_check(), "nothing left to unload")

    def test_off_it_goes_as_soon_as_a_use_ends(self):
        hub = self._hub()
        hub.cfg.voice.keep_warm = False
        closed = self._loaded(hub)
        with hub._using_voice():
            self.assertFalse(hub.voice_idle_check(), "not while it is in use")
        self.assertEqual(closed, ["ears", "voice"], "unloaded as the use ended")

    def test_live_words_hold_it_between_previews(self):
        hub = self._hub()
        hub.cfg.voice.keep_warm = False
        closed = self._loaded(hub)
        asked = []
        hub.stt = lambda: type("Ears", (), {"transcribe": staticmethod(lambda a, sr, quick=False: asked.append(quick) or "hi")})
        wav = server.wav_bytes(np.zeros(1600, dtype=np.float32), 16000)
        self.assertEqual(hub.transcribe_bytes(wav, True), "hi")
        self.assertEqual((asked, closed), ([True], []), "a preview is quick, and keeps the ears for the next one")
        hub._live_until = 0.0
        hub.transcribe_bytes(wav)
        self.assertEqual((asked, closed), ([True, False], ["ears", "voice"]))

    def test_a_spoken_reply_in_flight_holds_it(self):
        hub = self._hub()
        hub.cfg.voice.keep_warm = False
        closed = self._loaded(hub)

        class Speaking:
            _wire = object()

        hub.chats["x"] = Speaking()
        self.assertFalse(hub.voice_idle_check())
        hub.voice_done()
        self.assertEqual(closed, [])
        Speaking._wire = None
        hub.voice_done()
        self.assertEqual(closed, ["ears", "voice"])

    def test_voice_mode_open_holds_it_between_turns_then_closing_lets_it_go(self):
        import asyncio

        hub = self._hub()
        hub.cfg.voice.keep_warm = False
        closed = self._loaded(hub)
        hub.preload_voice = lambda *_: None
        ws = object()
        hub.clients.add(ws)
        asyncio.run(hub.handle(ws, {"type": "voice_mode", "on": True}))
        with hub._using_voice():
            pass
        hub.voice_done()
        self.assertEqual(closed, [], "a turn ending mid-call keeps it loaded")
        hub.cfg.voice.keep_warm = True
        hub._voice_used = time.monotonic() - 10_000
        self.assertFalse(hub.voice_idle_check(), "kept loaded, a long quiet spell in a call holds it too")
        hub.cfg.voice.keep_warm = False
        asyncio.run(hub.handle(ws, {"type": "voice_mode", "on": False}))
        self.assertEqual(closed, ["ears", "voice"], "hanging up frees it at once")
        self.assertTrue(hub.hello()["voice_mode"])

    def test_voice_mode_preloads_and_says_each_stage(self):
        hub = self._hub()
        ws = object()
        hub.clients.add(ws)
        hub.in_call.add(ws)

        class Part:
            on_stage = None

            def __init__(self, cfg):
                pass

            def warm_up(self):
                for stage in ("loading", "warming", "ready"):
                    self.on_stage(stage)

            _load = warm_up

            def close(self):
                pass

        with patch("vision.stt.Transcriber", Part), patch("vision.server.Speaker", Part):
            hub.preload_voice(ws, ears=True)
        self.assertEqual([(e.get("part"), e["stage"]) for e in self.posted if e["type"] == "voice_loading"],
                         [(p, s) for p in ("ears", "voice") for s in ("loading", "warming", "ready")] + [(None, "done")])
        self.assertIsNone(hub.hello()["voice_loading"], "nothing under way any more")

    def test_hello_says_the_quiet_that_ends_an_utterance(self):
        hub = self._hub()
        hub.cfg.listen.end_silence_ms = 550
        self.assertEqual(hub.hello()["end_silence_ms"], 550)

    def test_hanging_up_mid_preload_loads_no_more_and_lets_go(self):
        hub = self._hub()
        hub.cfg.voice.keep_warm = False
        ws = object()
        hub.clients.add(ws)
        hub.in_call.add(ws)
        closed = self._loaded(hub)
        hub._speaker = None
        with patch.object(hub, "stt", side_effect=lambda: hub.in_call.discard(ws)), patch.object(hub, "speaker") as speaker:
            hub.preload_voice(ws, ears=True)
        speaker.assert_not_called()
        self.assertEqual(closed, ["ears"])
        self.assertNotIn({"type": "voice_loading", "stage": "done"}, self.posted)

    def test_a_failed_preload_is_told_not_raised(self):
        hub = self._hub()
        ws = object()
        hub.in_call.add(ws)

        class Broken:
            def __init__(self, cfg):
                pass

            def _load(self):
                raise RuntimeError("out of memory")

        with patch("vision.server.Speaker", Broken):
            hub.preload_voice(ws, ears=False)
        failed = [e for e in self.posted if e.get("stage") == "failed"]
        self.assertEqual([(e["part"], e["error"]) for e in failed], [("voice", "out of memory")])

    def test_a_socket_gone_mid_call_no_longer_holds_it(self):
        hub = self._hub()
        hub.cfg.voice.keep_warm = False
        closed = self._loaded(hub)
        hub.in_call.add(object())  # not among the clients any more
        self.assertTrue(hub.voice_idle_check())
        self.assertEqual(closed, ["ears", "voice"])

    def test_the_switch_saves_posts_and_off_unloads_now(self):
        from fastapi.testclient import TestClient

        from vision.server import create_app

        hub = self._hub()
        closed = self._loaded(hub)
        saved = []
        client = TestClient(create_app(hub))
        auth = {"Authorization": "Bearer token"}
        with patch("vision.config.save_voice_keep_warm", saved.append):
            self.assertEqual(client.post("/voice/warm", json={"on": False}, headers=auth).json(), {"on": False})
            self.assertFalse(hub.hello()["voice_warm"])
            self.assertEqual(closed, ["ears", "voice"], "switching it off frees the VRAM at once")
            self.assertEqual(client.post("/voice/warm", json={"on": True}, headers=auth).json(), {"on": True})
            self.assertIsNone(hub._speaker, "on loads nothing until it is used")
            self.assertEqual(client.post("/voice/warm", json={"on": 1}, headers=auth).status_code, 400)
        self.assertEqual(saved, [False, True])
        self.assertIn({"type": "voice_warm", "on": False}, self.posted)
        self.assertIn({"type": "voice_warm", "on": True}, self.posted)


if __name__ == "__main__":
    unittest.main()
