"""The size of the voice model: which files it means, switching it, and downloading the one that isn't here."""
import sys
import threading
import time
import unittest
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import install, tts, voicemodel
from vision.config import MLX_TTS_TIERS, VOICE_MODELS, VoiceConfig


class RepoTests(unittest.TestCase):
    def test_the_size_names_the_model_and_anything_else_is_the_full_one(self):
        with patch.object(tts, "uses_mlx", return_value=False):
            self.assertEqual(tts.voice_repo(VoiceConfig()), VOICE_MODELS["1.7b"])
            self.assertEqual(tts.voice_repo(VoiceConfig(model="0.6B ")), VOICE_MODELS["0.6b"])
            self.assertEqual(tts.voice_repo(VoiceConfig(model="huge")), VOICE_MODELS["1.7b"])

    def test_a_mac_runs_its_own_build_of_the_small_one_unless_told_a_model(self):
        with patch.object(tts, "uses_mlx", return_value=True), patch.object(tts, "mlx_choice", return_value={"model": MLX_TTS_TIERS[1]}):
            self.assertEqual(tts.voice_repo(VoiceConfig()), MLX_TTS_TIERS[1])
            self.assertIn("-0.6B-", tts.voice_repo(VoiceConfig(model="0.6b")))
            self.assertEqual(tts.voice_repo(VoiceConfig(model="0.6b", mlx_model="some/model")), "some/model")

    def test_a_download_cut_short_is_not_a_model_to_use(self):
        there = set(tts._VOICE_FILES)
        with patch("huggingface_hub.try_to_load_from_cache", side_effect=lambda _repo, f: f if f in there else None):
            self.assertTrue(tts.qwen_present(VOICE_MODELS["0.6b"]))
            there.remove("config.json")  # the weights came, the config didn't
            self.assertFalse(tts.qwen_present(VOICE_MODELS["0.6b"]))

    def test_a_card_that_would_be_filled_is_suggested_the_small_one(self):
        self.assertEqual([install.suggested_model(c) for c in ("RTX 5050 · 8 GB", "RTX 4070 · 12 GB", "Some card")], ["0.6b", "1.7b", "1.7b"])
        self.assertIn("8 GB of speech", install.voice_download("nvidia", "0.6b"))
        self.assertIn("10 GB of speech", install.voice_download("nvidia", "1.7b"))


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.cfg, self.frames, self.saved, self.changed = VoiceConfig(), [], [], threading.Event()
        self.here = {"1.7b"}
        self.models = voicemodel.VoiceModels(self.cfg, self.frames.append, lambda *_: None, self.changed.set)
        for p in (patch.object(tts, "models_present", side_effect=lambda cfg: cfg.model in self.here),
                  patch.object(tts, "uses_mlx", return_value=False), patch.object(voicemodel, "TICK_S", 0.05),
                  patch.object(voicemodel, "size_of", return_value=1234),
                  patch.object(voicemodel, "save_config_value", side_effect=lambda *a: self.saved.append(a))):
            p.start()
            self.addCleanup(p.stop)

    def fetch_with(self, script: str):
        p = patch.object(self.models, "_command", return_value=[sys.executable, "-c", script])
        p.start()
        self.addCleanup(p.stop)

    def settle(self, until):
        end = time.monotonic() + 20
        while not until() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(until())

    def test_one_that_is_here_is_used_at_once(self):
        self.here.add("0.6b")
        self.assertEqual(self.models.choose("0.6b")["model"], "0.6b")
        self.assertEqual(self.saved, [("voice", "model", '"0.6b"')])
        self.assertTrue(self.changed.is_set())
        self.assertEqual(self.frames[-1]["type"], "voice_model")

    def test_one_that_is_not_is_downloaded_while_the_other_carries_on(self):
        self.fetch_with("import time; time.sleep(0.4)")
        now = self.models.choose("0.6b")
        self.assertEqual((now["model"], now["fetching"]), ("1.7b", "0.6b"))
        self.assertEqual(self.saved, [])
        self.settle(lambda: any(f["fetched"] == 1234 for f in self.frames))
        self.here.add("0.6b")
        self.assertTrue(self.changed.wait(20))
        self.settle(lambda: self.frames[-1]["model"] == "0.6b")
        self.assertEqual(self.frames[-1]["fetching"], "")

    def test_a_download_that_fails_says_why_and_changes_nothing(self):
        self.fetch_with("print('no space left'); raise SystemExit(1)")
        self.models.choose("0.6b")
        self.settle(lambda: self.models.payload()["error"])
        self.assertEqual((self.models.payload()["error"], self.cfg.model, self.saved), ("no space left", "1.7b", []))

    def test_picking_the_one_in_use_stops_the_download(self):
        self.fetch_with("import time; time.sleep(60)")
        self.models.choose("0.6b")
        self.settle(lambda: self.models._proc is not None)
        proc = self.models._proc
        self.assertEqual(self.models.choose("1.7b")["fetching"], "")
        proc.wait(20)
        time.sleep(0.2)
        self.assertEqual((self.cfg.model, self.models.payload()["error"], self.changed.is_set()), ("1.7b", "", False))

    def test_where_the_config_names_a_model_itself_there_is_nothing_to_choose(self):
        self.cfg.mlx_model = "some/model"
        self.assertEqual(self.models.payload()["models"], [])
        with self.assertRaises(ValueError):
            self.models.choose("0.6b")
        self.cfg.mlx_model = ""
        with self.assertRaises(ValueError):
            self.models.choose("9b")


class HubTests(unittest.TestCase):
    def test_the_old_voice_goes_only_once_it_has_stopped_talking(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from vision.server import Hub

        chat, old = SimpleNamespace(_wire=object()), Mock()
        hub = SimpleNamespace(_voice_busy=0, chats={"c": chat}, _lock=threading.Lock(), _speaker=old, in_call=set(), clients=set(), log=print)
        Hub.voice_model_changed(hub)
        time.sleep(0.5)
        old.close.assert_not_called()
        chat._wire = None
        end = time.monotonic() + 10
        while not old.close.called and time.monotonic() < end:
            time.sleep(0.02)
        old.close.assert_called_once()
        self.assertIsNone(hub._speaker)


if __name__ == "__main__":
    unittest.main()
