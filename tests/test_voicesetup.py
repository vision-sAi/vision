"""The voice, set up from an app: what is offered, the installer's progress, stopping it, and the restart."""
import sys
import tempfile
import threading
import time
import unittest

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from pathlib import Path
from unittest.mock import patch

from vision import voicesetup
from vision.config import VoiceConfig

CARD = ("nvidia", "RTX 4070 · 12 GB")


def installer(*lines, code=0, then=""):
    """A command that prints `lines` as the real one would, runs `then`, and exits with `code`."""
    script = "import sys, time\n" + "".join(f"print({line!r}, flush=True)\n" for line in lines) + f"{then}\nsys.exit({code})\n"
    return [sys.executable, "-c", script]


class SetupCase(unittest.TestCase):
    def setUp(self):
        self.frames, self.logged, self.ended = [], [], threading.Event()
        self.setup_ = voicesetup.VoiceSetup(self.frames.append, self.logged.append, self.ended.set)
        self.hub_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.hub_dir.cleanup)
        self.here = False
        for p in (patch.object(voicesetup, "TICK_S", 0.02),
                  patch.object(voicesetup, "models_dir", return_value=Path(self.hub_dir.name)),
                  patch.object(voicesetup, "complete", side_effect=lambda _v: self.here),
                  patch("vision.install.voice_hardware", return_value=CARD),
                  patch("vision.install.voice_backend", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, cmd):
        with patch("vision.install.voice_install_cmd", return_value=cmd):
            self.assertEqual(self.setup_.start(VoiceConfig())["state"], "installing")
            self.assertTrue(self.ended.wait(30))


class StatusTests(SetupCase):
    def status(self, cmd=("setup",)):
        with patch("vision.install.voice_install_cmd", return_value=cmd):
            return self.setup_.status(VoiceConfig())

    def test_a_machine_that_can_is_offered_it(self):
        s = self.status()
        self.assertEqual((s["state"], s["hardware"]), ("offered", CARD[1]))
        self.assertIn("GB", s["download"])

    def test_one_that_has_it_is_ready(self):
        self.here = True
        self.assertEqual(self.status(), {"state": "ready"})

    def test_no_graphics_card_says_why(self):
        with patch("vision.install.voice_hardware", return_value=None):
            s = self.status()
        self.assertEqual(s["state"], "unavailable")
        self.assertIn("NVIDIA", s["reason"])

    def test_a_pip_install_is_told_the_command(self):
        self.assertEqual(self.status(cmd=None)["state"], "unavailable")


class RunTests(SetupCase):
    def test_it_goes_through_its_steps_and_ends_in_a_restart(self):
        self.run_with(installer("\x1b[1mInstalled 80 packages\x1b[0m", "vision setup: fetching the speech models (vision setup)",
                                "no voice named 'jarvis' yet: designing it (first take, no audition)",
                                "✓ voice jarvis saved in /tmp", then="time.sleep(0.3)"))
        self.assertEqual(self.setup_.state, "restarting")
        self.assertEqual(self.frames[0]["step"], "packages")
        self.assertEqual((self.frames[-1]["type"], self.frames[-1]["state"], self.frames[-1]["step"]), ("voice_setup", "restarting", "ears"))

    def test_the_model_libraries_chatter_is_not_shown(self):
        self.run_with(installer("Downloading torch", then="time.sleep(0.3); print('fetching the speech models', flush=True); print('hf_xet is not installed', flush=True); time.sleep(0.3)"))
        self.assertIn("Downloading torch", [f["detail"] for f in self.frames])
        self.assertEqual(self.frames[-1]["detail"], "")

    def test_the_models_are_counted_as_they_arrive(self):
        part = Path(self.hub_dir.name) / "x.incomplete"
        (Path(self.hub_dir.name) / "old").write_bytes(b"y" * 50)
        self.run_with(installer("vision setup: fetching the speech models", then=f"time.sleep(0.2); open({str(part)!r}, 'wb').write(b'x' * 1000); time.sleep(0.5)"))
        self.assertEqual(max(f["fetched"] for f in self.frames), 1000)

    def test_a_failure_says_why_and_can_be_tried_again(self):
        self.run_with(installer("vision setup: installing the nvidia voice build", "error: Failed to fetch torch", code=1))
        with patch("vision.install.voice_install_cmd", return_value=["setup"]):
            s = self.setup_.status(VoiceConfig())
        self.assertEqual((s["state"], s["error"]), ("failed", "error: Failed to fetch torch"))
        self.ended.clear()
        self.run_with(installer("fine"))
        self.assertEqual(self.setup_.state, "restarting")

    def test_an_installer_that_cannot_start_is_a_failure(self):
        self.run_with([str(Path(self.hub_dir.name) / "nothing-here")])
        self.assertEqual(self.setup_.state, "failed")

    def test_stopping_ends_it_and_what_it_started(self):
        child = "import subprocess; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']).wait()"
        with patch("vision.install.voice_install_cmd", return_value=installer("working", then=child)):
            self.setup_.start(VoiceConfig())
            while not any(f["detail"] == "working" for f in list(self.frames)):
                time.sleep(0.02)
            time.sleep(0.5)
            began = time.monotonic()
            self.setup_.stop()
            # the child holds the output pipe: this only ends early if it was ended too
            self.assertTrue(self.ended.wait(20))
            self.assertLess(time.monotonic() - began, 20)
            self.assertEqual(self.setup_.status(VoiceConfig())["state"], "offered")

    def test_the_server_is_told_before_the_installer_starts(self):
        order = []
        self.setup_ = voicesetup.VoiceSetup(self.frames.append, self.logged.append, self.ended.set,
                                            lambda: order.append(("before", self.setup_.state, len(self.frames))))
        self.run_with(installer("fine"))
        self.assertEqual(order, [("before", "installing", 0)], "once, before the first frame and the installer")

    def test_a_server_that_cannot_let_go_does_not_stop_the_setup(self):
        def before():
            raise RuntimeError("busy")

        self.setup_ = voicesetup.VoiceSetup(self.frames.append, self.logged.append, self.ended.set, before)
        self.run_with(installer("fine"))
        self.assertEqual(self.setup_.state, "restarting")
        self.assertIn("could not free the voice for the setup: busy", self.logged)

    def test_a_second_press_changes_nothing(self):
        with patch("vision.install.voice_install_cmd", return_value=installer(then="time.sleep(0.5)")) as cmd:
            self.setup_.start(VoiceConfig())
            calls = cmd.call_count
            self.assertEqual(self.setup_.start(VoiceConfig())["state"], "installing")
            self.assertEqual(cmd.call_count, calls)
            self.assertTrue(self.ended.wait(30))


class FailureTests(unittest.TestCase):
    def test_it_gives_the_error_and_what_the_installer_said(self):
        self.assertEqual(voicesetup.failure(["error: file in use", "  hint", "vision setup: that didn't finish. Close Vision."]),
                         "error: file in use\nthat didn't finish. Close Vision.")
        self.assertEqual(voicesetup.failure(["vision setup: uv is required"]), "uv is required")
        self.assertEqual(voicesetup.failure(["Traceback", "OSError: no space left", "    ~~~"]), "OSError: no space left")

    def test_what_it_was_doing_is_not_the_reason(self):
        self.assertEqual(voicesetup.failure(["vision setup: removing the CUDA libraries", "error: nope"]), "error: nope")
        self.assertTrue(voicesetup.failure([]))


class ServerTests(unittest.TestCase):
    def hub(self):
        from test_voice_power import HubVoicePowerTests

        case = HubVoicePowerTests()
        self.addCleanup(case.doCleanups)
        hub = case._hub()
        hub.warm_up = lambda titles=True: None
        return hub

    def test_the_endpoints(self):
        from fastapi.testclient import TestClient

        from vision.server import create_app

        hub = self.hub()
        client, auth = TestClient(create_app(hub)), {"Authorization": "Bearer token"}
        self.assertEqual(client.get("/voice/setup").status_code, 401)
        self.assertEqual(client.post("/voice/setup").status_code, 401)
        self.assertTrue(hub.hello()["voice_setup"])
        with patch.object(hub.voice_setup, "status", return_value={"state": "unavailable", "reason": "no card"}):
            self.assertEqual(client.get("/voice/setup", headers=auth).json()["state"], "unavailable")
            r = client.post("/voice/setup", headers=auth)
            self.assertEqual((r.status_code, r.json()["detail"]), (409, "no card"))
        self.assertEqual(client.post("/voice/setup/stop", headers=auth).json(), {"ok": True})

    def test_a_restart_waits_for_a_setup_and_the_end_of_one_asks_for_it(self):
        hub, restarts = self.hub(), []
        hub.exec_restart = lambda: restarts.append(1)
        with patch("vision.server.write_restart_marker"), patch("vision.config.save_voice_enabled") as save:
            hub.voice_setup.state = "installing"
            hub.request_restart("vision restart")
            self.assertEqual(restarts, [])
            hub.cfg.voice.enabled = False
            hub.voice_setup.state = "restarting"
            hub.voice_setup_done()
        self.assertEqual(restarts, [1])
        save.assert_called_once_with(True)

    def test_an_app_updates_vision_and_a_restart_waits_for_it(self):
        from fastapi.testclient import TestClient

        from vision import selfupdate
        from vision.server import create_app

        hub, restarts = self.hub(), []
        hub.exec_restart = lambda: restarts.append(1)
        client, auth = TestClient(create_app(hub)), {"Authorization": "Bearer token"}
        self.assertEqual(client.post("/update").status_code, 401)
        with patch.object(selfupdate, "installed", return_value=False):
            self.assertIsNone(hub.hello()["server_update"])
            self.assertEqual(client.post("/update", headers=auth).status_code, 409)
        with patch.object(selfupdate, "installed", return_value=True), patch.object(hub.upgrade, "_run"), \
                patch("vision.server.write_restart_marker"):
            hub.voice_setup.state = "installing"
            self.assertEqual(client.post("/update", headers=auth).status_code, 409)
            hub.voice_setup.state = ""
            self.assertEqual(client.post("/update", headers=auth).json()["state"], "installing")
            self.assertEqual(hub.hello()["server_update"]["state"], "installing")
            hub.request_restart("vision restart")
            self.assertEqual(restarts, [])
            hub.upgrade.state = "restarting"
            hub.upgrade_done()
        self.assertEqual(restarts, [1])

    def test_a_failed_setup_restarts_nothing_by_itself(self):
        hub, restarts = self.hub(), []
        hub.exec_restart = lambda: restarts.append(1)
        hub.voice_setup.state = "failed"
        hub.voice_setup_done()
        self.assertEqual(restarts, [])

    def test_a_setup_takes_the_voice_off_the_gpu_and_a_failed_one_puts_it_back(self):
        hub, closed, warmed = self.hub(), [], []
        hub.warm_up = lambda titles=True: warmed.append(titles)

        class Loaded:
            def close(self):
                closed.append(1)

        hub._speaker = Loaded()
        with patch("vision.config.save_voice_enabled") as save:
            hub.voice_setup_begins()
            self.assertEqual((closed, hub.cfg.voice.enabled), ([1], False))
            hub.voice_setup.state = "failed"
            hub.voice_setup_done()
        self.assertTrue(hub.cfg.voice.enabled)
        self.assertEqual(warmed, [False])
        save.assert_not_called()  # off for the setup only: config.toml never said so

    def test_a_voice_that_was_off_stays_off_after_a_failed_setup(self):
        hub = self.hub()
        hub.cfg.voice.enabled = False
        hub.voice_setup_begins()
        hub.voice_setup.state = "failed"
        hub.voice_setup_done()
        self.assertFalse(hub.cfg.voice.enabled)

    def test_the_voice_a_setup_took_off_is_saved_on_when_it_succeeds(self):
        hub, restarts = self.hub(), []
        hub.exec_restart = lambda: restarts.append(1)
        with patch("vision.server.write_restart_marker"), patch("vision.config.save_voice_enabled") as save:
            hub.voice_setup_begins()
            hub.voice_setup.state = "restarting"
            hub.voice_setup_done()
        self.assertEqual(restarts, [1])
        save.assert_called_once_with(True)
        self.assertFalse(hub._voice_before_setup)


if __name__ == "__main__":
    unittest.main()
