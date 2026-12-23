"""A phone's notification settings (push.prefs), sent with its registration: what each computer then sends it."""
import base64
import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import _nopush
from vision import push
from vision.config import PushConfig

try:
    import cryptography  # noqa: F401
except ImportError:
    cryptography = None


def _key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def _at(hhmm: str) -> float:
    """Today at hh:mm, local time, as a timestamp."""
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime.now().replace(hour=h, minute=m, second=0, microsecond=0).timestamp()


class PrefsTests(unittest.TestCase):
    def test_defaults_fill_in_and_nonsense_is_ignored(self):
        p = push.prefs(None)
        self.assertEqual(p["kinds"], {k: k != "reply" for k in push.KINDS})   # "reply" is off unless asked for
        self.assertEqual((p["ask_after"], p["preview"], p["urgent"], p["muted"]), (None, True, False, False))
        self.assertEqual(p["quiet"], {"on": False, "start": "22:00", "end": "07:00", "mode": "silent", "asks": True})
        odd = push.prefs({"kinds": {"reminder": "no", "watch": False, "bogus": True}, "ask_after": "soon",
                          "quiet": {"on": True, "start": "25:00", "end": "6:5", "mode": "loud"}, "preview": 0})
        self.assertTrue(odd["kinds"]["reminder"])            # not a bool: the default
        self.assertFalse(odd["kinds"]["watch"])
        self.assertNotIn("bogus", odd["kinds"])
        self.assertIsNone(odd["ask_after"])
        self.assertEqual((odd["quiet"]["start"], odd["quiet"]["end"], odd["quiet"]["mode"]), ("22:00", "06:05", "silent"))
        self.assertTrue(odd["preview"])                       # only an explicit false hides the words

    def test_quiet_hours_wrap_past_midnight(self):
        p = push.prefs({"quiet": {"on": True, "start": "22:00", "end": "07:00"}})
        self.assertTrue(push.quiet_now(p, _at("23:30")))
        self.assertTrue(push.quiet_now(p, _at("06:59")))
        self.assertFalse(push.quiet_now(p, _at("07:00")))
        self.assertFalse(push.quiet_now(p, _at("12:00")))
        day = push.prefs({"quiet": {"on": True, "start": "09:00", "end": "17:00"}})
        self.assertTrue(push.quiet_now(day, _at("10:00")))
        self.assertFalse(push.quiet_now(day, _at("18:00")))
        self.assertFalse(push.quiet_now(push.prefs({"quiet": {"on": False}}), _at("23:30")))

    def test_a_phones_ask_delay(self):
        self.assertEqual(push.ask_after({}, 60), 60)
        self.assertEqual(push.ask_after({"prefs": {"ask_after": 300}}, 60), 300)
        self.assertEqual(push.ask_after({"prefs": {"ask_after": -1}}, 60), -1)
        self.assertEqual(push.ask_after({"prefs": {"kinds": {"ask": False}}}, 60), -1)
        self.assertEqual(push.ask_after({"prefs": {"muted": True}}, 60), -1)

    def test_registration_keeps_the_settings(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "push_devices.json"
            push.register({"token": "ab", "key": _key(), "prefs": {"preview": False, "kinds": {"reply": True}}}, path)
            saved = push.devices(path)[0]["prefs"]
            self.assertFalse(saved["preview"])
            self.assertTrue(saved["kinds"]["reply"])
            push.register({"token": "ab", "key": _key()}, path)   # an older app: no settings, so the defaults
            self.assertNotIn("prefs", push.devices(path)[0])


@unittest.skipIf(cryptography is None, "cryptography not installed")
class SendTests(unittest.TestCase):
    def setUp(self):
        real = patch.object(push, "send", _nopush.REAL_SEND)
        real.start()
        self.addCleanup(real.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "push_devices.json"
        self.relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        self.cfg = PushConfig()
        self.keys = {}
        self.sent = []
        held = patch.object(push, "HELD", Path(self.dir.name) / "push_held.json")
        held.start()
        self.addCleanup(held.stop)

    def phone(self, token, **prefs):
        self.keys[token] = _key()
        push.register({"token": token, "key": self.keys[token], "relay": self.relay, "prefs": prefs}, self.path)

    def post(self, cfg, token, sandbox, data, timeout, relay=None):
        self.sent.append((token, push.unseal(self.keys[token], json.loads(data)["enc"])))
        return 200, ""

    def send(self, title="Reminder", body="call the dentist", **kw):
        self.sent.clear()
        failed = push.send(self.cfg, title, body, "c1", path=self.path, post=self.post, **kw)
        self.assertEqual(failed, [])
        return {token: msg for token, msg in self.sent}

    def test_each_phone_gets_the_kinds_it_wants(self):
        self.phone("aa")
        self.phone("bb", kinds={"reminder": False})
        self.phone("cc", muted=True)
        self.assertEqual(set(self.send(kind="reminder")), {"aa"})
        self.assertEqual(set(self.send(kind="reply")), set())            # off unless turned on
        self.assertEqual(set(self.send(kind="test")), {"aa", "bb", "cc"})  # a test reaches them all
        self.assertEqual(set(self.send(kind="scout", only={"bb"})), {"bb"})

    def test_hidden_words_and_no_buttons_on_an_unseen_approval(self):
        self.phone("aa", preview=False)
        msg = self.send("Fix asks to run", "rm -rf build", kind="ask", category="permission", approval="1.000")["aa"]
        self.assertEqual((msg["title"], msg["body"]), ("Vision", push.HIDDEN["ask"]))
        self.assertNotIn("category", msg)
        self.assertEqual(msg["chat"], "c1")   # a tap still opens it

    def test_urgent_approvals_and_silent_quiet_hours(self):
        self.phone("aa", urgent=True)
        self.assertEqual(self.send(kind="ask", category="permission", approval="1.0")["aa"]["level"], "timeSensitive")
        self.assertNotIn("level", self.send(kind="reminder")["aa"])
        self.phone("bb", quiet={"on": True, "start": "22:00", "end": "07:00", "mode": "silent", "asks": False})
        self.assertEqual(self.send(kind="reminder", now=_at("23:00"))["bb"]["level"], "passive")
        self.assertEqual(self.send(kind="ask", now=_at("23:00"))["bb"]["level"], "passive")   # asks not let through
        self.assertNotIn("level", self.send(kind="reminder", now=_at("12:00"))["bb"])

    def test_quiet_hours_win_over_urgent_and_hidden_words_hide_the_picture(self):
        self.phone("aa", preview=False, quiet={"on": True, "start": "22:00", "end": "07:00", "mode": "silent"})
        night = self.send(kind="reminder", urgent=True, picture="/tmp/a.png", now=_at("23:00"))["aa"]
        self.assertEqual(night["level"], "passive")
        self.assertNotIn("urgent", night)
        self.assertNotIn("picture", night)
        self.assertTrue(self.send(kind="reminder", urgent=True, now=_at("12:00"))["aa"]["urgent"])
        self.phone("bb", quiet={"on": True, "start": "22:00", "end": "07:00", "mode": "hold"})
        self.assertNotIn("bb", self.send(kind="scout", picture="/tmp/a.png", now=_at("23:00")))
        self.sent.clear()
        push.flush_held(self.cfg, self.path, post=self.post, now=_at("07:30"))
        self.assertEqual(self.sent[0][1]["picture"], "/tmp/a.png")  # let out in the morning with its picture

    def test_held_in_quiet_hours_then_let_out(self):
        self.phone("aa", quiet={"on": True, "start": "22:00", "end": "07:00", "mode": "hold"})
        self.assertEqual(self.send(kind="reminder", now=_at("23:00")), {})
        self.assertEqual(self.send("Fix asks to run", kind="ask", now=_at("23:00"))["aa"]["title"], "Fix asks to run")
        for n in range(5):
            self.send(f"Watch {n}", kind="watch", now=_at("23:30"))
        self.assertEqual(len(push.held("aa")), 6)
        self.sent.clear()
        self.assertEqual(push.flush_held(self.cfg, self.path, post=self.post, now=_at("06:00")), [])   # still quiet
        self.assertEqual(self.sent, [])
        self.assertEqual(push.flush_held(self.cfg, self.path, post=self.post, now=_at("07:30")), [])
        titles = [msg["title"] for _, msg in self.sent]
        self.assertEqual(titles[:4], ["Reminder", "Watch 0", "Watch 1", "Watch 2"])
        self.assertEqual(titles[4], "Vision")
        self.assertIn("2 more", self.sent[4][1]["body"])
        self.assertEqual(push.held(), [])

    def test_held_ones_survive_a_restart_and_stale_ones_are_dropped(self):
        self.phone("aa", quiet={"on": True, "start": "22:00", "end": "07:00", "mode": "hold"})
        self.send("Reminder", "call the dentist", kind="reminder", now=_at("23:00"))
        on_disk = json.loads(push.HELD.read_text())
        self.assertEqual([(h["token"], h["kind"], h["what"]["body"]) for h in on_disk], [("aa", "reminder", "call the dentist")])
        if os.name != "nt":
            self.assertEqual(push.HELD.stat().st_mode & 0o777, 0o600)   # it holds the words
        # Nothing is kept in memory: a Vision restarted in the night finds it there and sends it in the morning.
        self.sent.clear()
        push.flush_held(self.cfg, self.path, post=self.post, now=_at("07:30"))
        self.assertEqual([m["body"] for _, m in self.sent], ["call the dentist"])
        self.assertFalse(push.HELD.exists())
        # Held over a day (Vision off since): dropped rather than sprung late.
        self.send("Reminder", "old news", kind="reminder", now=_at("23:00") - 2 * 86400)
        self.sent.clear()
        push.flush_held(self.cfg, self.path, post=self.post, now=_at("07:30"))
        self.assertEqual(self.sent, [])
        self.assertEqual(push.held(), [])

    def test_a_held_notification_for_a_phone_that_left_is_dropped(self):
        self.phone("aa", quiet={"on": True, "start": "22:00", "end": "07:00", "mode": "hold"})
        self.send(kind="reminder", now=_at("23:00"))
        push.unregister("aa", self.path)
        self.assertEqual(push.flush_held(self.cfg, self.path, post=self.post, now=_at("08:00")), [])
        self.assertEqual(push.held(), [])


class HubTests(unittest.TestCase):
    def hub(self, ask_after=60):
        from vision import server
        from vision.config import Config

        cfg = Config()
        cfg.push.ask_after = ask_after
        hub = server.Hub(cfg, Mock(session_id=None), "tok", log=lambda *_: None, follow_defaults=False,
                         open_initial=False, journal_enabled=False)
        hub.pushed = []
        hub.push = lambda title, body, chat="", **kw: hub.pushed.append((title, body, chat, kw))
        return hub

    def test_each_phone_hears_of_a_waiting_chat_after_its_own_wait(self):
        phones = [{"token": "aa", "key": "k"}, {"token": "bb", "key": "k", "prefs": {"ask_after": 300}},
                  {"token": "cc", "key": "k", "prefs": {"ask_after": -1}}]
        hub = self.hub()
        hub.chats = {"c1": Mock(id="c1", title="Fix", _questions=[{"question": "Which?"}], _asked=1000.0)}
        with patch("vision.push.devices", return_value=phones):
            self.assertEqual(hub.asks_to_push(now=1030.0), [])
            first = hub.asks_to_push(now=1061.0)
            self.assertEqual([only for _, _, only in first], [{"aa"}])
            self.assertEqual(hub.asks_to_push(now=1200.0), [])            # aa heard already, bb not yet due
            later = hub.asks_to_push(now=1301.0)
            self.assertEqual([only for _, _, only in later], [{"bb"}])
            self.assertEqual(hub.asks_to_push(now=99999.0), [])           # cc never
        hub.push_ask(*later[0])
        self.assertEqual(hub.pushed[0][3]["only"], {"bb"})
        self.assertEqual(hub.pushed[0][3]["kind"], "ask")

    def test_a_long_reply_is_worth_telling(self):
        hub = self.hub()
        self.assertTrue(hub.reply_worth_telling({"chat": "c1", "duration_ms": 45_000}))
        self.assertFalse(hub.reply_worth_telling({"chat": "c1", "duration_ms": 3_000}))
        self.assertFalse(hub.reply_worth_telling({"chat": "c1", "duration_ms": 45_000, "error": "cancelled"}))
        self.assertFalse(hub.reply_worth_telling({"chat": "c1", "duration_ms": 45_000, "busy": True}))  # more is coming (a /goal)
        for told in ({"_push_title": "Nightly build", "project": ""}, {"_push_title": "", "project": "p1"}):
            hub.chats["c1"] = Mock(**told)  # a scheduled task or a scout: told in their own way
            self.assertFalse(hub.reply_worth_telling({"chat": "c1", "duration_ms": 45_000}))


if __name__ == "__main__":
    unittest.main()
