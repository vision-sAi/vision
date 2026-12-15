import base64
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

import _nopush
from vision import config, push
from vision.config import PushConfig

try:
    import cryptography  # noqa: F401
except ImportError:
    cryptography = None


def _key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "push_devices.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_register_replaces_the_same_token_and_checks_input(self):
        first, second = _key(), _key()
        push.register({"token": "AB12", "key": first, "name": "phone"}, self.path)
        push.register({"token": "ab12", "key": second, "sandbox": True}, self.path)
        self.assertEqual([(d["token"], d["sandbox"], d["key"]) for d in push.devices(self.path)], [("ab12", True, second)])
        if os.name != "nt":  # Windows has no mode bits
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)  # it holds the sealing keys
        for bad in ({"token": "zz", "key": first}, {"token": "", "key": first}, {"token": "ab"},
                    {"token": "ab", "key": "c2hvcnQ="}, {"token": "ab", "key": "not base64!"}):
            with self.assertRaises(ValueError):
                push.register(bad, self.path)
        self.assertTrue(push.unregister("AB12", self.path))
        self.assertFalse(push.unregister("ab12", self.path))

    def test_a_phone_names_the_relay_it_is_reached_through(self):
        relay = {"url": "https://relay.example/", "secret": "s3cret_of-this-phone-0123456789"}
        push.register({"token": "ab", "key": _key(), "relay": relay}, self.path)
        self.assertEqual(push.devices(self.path)[0]["relay"], {"url": "https://relay.example", "secret": relay["secret"]})
        push.register({"token": "cd", "key": _key()}, self.path)  # an app built without one
        self.assertNotIn("relay", push.devices(self.path)[1])
        for bad in ({"url": "http://relay.example", "secret": relay["secret"]}, {"url": "https://relay.example"},
                    {"url": "https://relay.example", "secret": "short"}, {"url": "https://relay.example", "secret": "a b" * 10},
                    {"url": "https://relay.example/ x", "secret": relay["secret"]}, "https://relay.example"):
            with self.assertRaises(ValueError):
                push.register({"token": "ab", "key": _key(), "relay": bad}, self.path)

    def test_message_trims_a_long_reply(self):
        msg = push.message("Build check", "word " * 400, chat="c1")
        self.assertLessEqual(len(msg["body"]), push.BODY_MAX)
        self.assertTrue(msg["body"].endswith("…"))
        self.assertEqual((msg["title"], msg["chat"]), ("Build check", "c1"))

    def test_a_project_thread_rides_in_the_message(self):
        self.assertNotIn("project", push.message("T", "b", chat="c1"))
        msg = push.message("Calendar", "“Tests” needs you", chat="c1", project="p1", thread="t1")
        self.assertEqual((msg["project"], msg["thread"]), ("p1", "t1"))  # a tap opens that thread
        self.assertNotIn("thread", push.message("Calendar", "b", thread="t1"))  # a thread only with its project

    def test_urgent_rides_in_the_message_only_when_asked(self):
        self.assertNotIn("urgent", push.message("T", "b"))
        self.assertIs(push.message("Reminder", "call the dentist", urgent=True)["urgent"], True)


@unittest.skipIf(cryptography is None, "cryptography not installed")
class SendTests(unittest.TestCase):
    def setUp(self):
        real = patch.object(push, "send", _nopush.REAL_SEND)  # the rest of the suite stubs it out
        real.start()
        self.addCleanup(real.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "push_devices.json"
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        (Path(self.dir.name) / "apns.p8").write_bytes(key)
        self.cfg = PushConfig(team_id="TEAM123456", key_id="KEY1234567", key_file=str(Path(self.dir.name) / "apns.p8"),
                              topic="com.example.VisionRemote")

    def tearDown(self):
        self.dir.cleanup()

    def test_apple_only_ever_sees_sealed_text(self):
        key = _key()
        push.register({"token": "aa", "key": key}, self.path)
        seen = []

        def post(cfg, token, sandbox, data, timeout):
            seen.append((token, sandbox, json.loads(data)))
            return 200, ""

        self.assertEqual(push.send(self.cfg, "Reminder", "call the dentist", "c1", path=self.path, post=post), [])
        token, sandbox, body = seen[0]
        self.assertEqual((token, sandbox, sorted(body)), ("aa", False, ["aps", "enc"]))
        self.assertNotIn("dentist", json.dumps(body))
        self.assertEqual(push.unseal(key, body["enc"]), {"title": "Reminder", "body": "call the dentist", "chat": "c1",
                                                         "machine": config.machine_id()})
        raw = base64.b64decode(body["enc"])
        self.assertGreater(len(raw), 12 + 16)  # nonce, ciphertext, tag: CryptoKit's combined layout
        with self.assertRaises(Exception):
            push.unseal(_key(), body["enc"])  # another phone's key opens nothing

    def test_the_provider_token_is_signed_and_reused(self):
        push._jwt = None
        first = push.make_token(self.cfg, now=1000)
        header = json.loads(base64.urlsafe_b64decode(first.split(".")[0] + "=="))
        self.assertEqual(header, {"alg": "ES256", "kid": "KEY1234567"})
        self.assertEqual(push.make_token(self.cfg, now=1000 + 60), first)
        self.assertNotEqual(push.make_token(self.cfg, now=1000 + push.TOKEN_LIFETIME_S), first)

    def test_a_dead_token_is_dropped_and_reported(self):
        push.register({"token": "aa", "key": _key(), "name": "old"}, self.path)
        push.register({"token": "bb", "key": _key(), "name": "new"}, self.path)
        post = lambda cfg, token, sandbox, data, timeout: (410, "Unregistered") if token == "aa" else (200, "")  # noqa: E731
        self.assertEqual(push.send(self.cfg, "Reminder", "tea", path=self.path, post=post), ["old: 410 Unregistered"])
        self.assertEqual([d["token"] for d in push.devices(self.path)], ["bb"])

    def test_a_token_from_the_other_environment_is_retried_there_and_remembered(self):
        push.register({"token": "aa", "key": _key()}, self.path)
        seen = []

        def post(cfg, token, sandbox, data, timeout):
            seen.append(sandbox)
            return (200, "") if sandbox else (400, "BadDeviceToken")

        self.assertEqual(push.send(self.cfg, "Reminder", "tea", path=self.path, post=post), [])
        self.assertEqual(seen, [False, True])
        self.assertTrue(push.devices(self.path)[0]["sandbox"])

    def test_apple_out_of_reach_is_reported_per_phone(self):
        push.register({"token": "aa", "key": _key(), "name": "phone"}, self.path)

        def post(cfg, token, sandbox, data, timeout):
            raise push.PushError("could not reach api.push.apple.com: timed out")

        self.assertEqual(push.send(self.cfg, "x", path=self.path, post=post),
                         ["phone: could not reach api.push.apple.com: timed out"])
        self.assertEqual(len(push.devices(self.path)), 1)  # not its fault: it stays

    def test_off_raises_and_no_phones_is_quiet(self):
        from dataclasses import replace

        self.assertEqual(push.send(self.cfg, "x", path=self.path, post=lambda *a: (200, "")), [])
        bare = replace(self.cfg, relay="")
        for off in (replace(self.cfg, enabled=False), replace(bare, key_id=""), replace(bare, topic=""),
                    replace(bare, key_file=str(Path(self.dir.name) / "missing.p8"))):
            self.assertFalse(push.ready(off))
            with self.assertRaises(push.PushError):
                push.send(off, "x", path=self.path)

    def test_without_a_key_of_ones_own_the_relay_carries_it_sealed(self):
        from dataclasses import replace

        cfg = replace(self.cfg, key_id="", relay="https://relay.example")
        self.assertTrue(push.ready(cfg))
        self.assertFalse(push.direct(cfg))
        key = _key()
        push.register({"token": "aa", "key": key}, self.path)
        seen = []

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"status": 200, "reason": ""}'

        def urlopen(req, timeout):
            seen.append((req.full_url, json.loads(req.data)))
            return Answer()

        with patch.object(push.urllib.request, "urlopen", urlopen):
            self.assertEqual(push.send(cfg, "Reminder", "call the dentist", "c1", path=self.path), [])
            push._post(cfg, "bb", True, '{"aps": {"event": "end"}}', 5, kind="liveactivity")
        url, body = seen[0]
        self.assertEqual((url, body["token"], body["kind"], body["sandbox"]), ("https://relay.example/push", "aa", "alert", False))
        self.assertNotIn("dentist", json.dumps(body))
        self.assertEqual(push.unseal(key, body["payload"]["enc"])["body"], "call the dentist")
        self.assertEqual(seen[1][1], {"token": "bb", "sandbox": True, "kind": "liveactivity",
                                      "payload": {"aps": {"event": "end"}}})

    def test_a_phone_that_names_its_relay_is_reached_there_with_its_own_secret(self):
        from dataclasses import replace

        cfg = replace(self.cfg, key_id="")  # no key of one's own, and nothing under [push] relay
        self.assertFalse(push.ready(cfg))  # until a phone names one
        mine = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        theirs = {"url": "https://other.example", "secret": "another_phones-secret-9876543210"}
        push.register({"token": "aa", "key": _key(), "relay": mine}, self.path)
        push.register({"token": "bb", "key": _key(), "relay": theirs}, self.path)
        push.register({"token": "cc", "key": _key()}, self.path)  # an older app: it named none
        seen, answers = [], {"aa": [(400, "BadDeviceToken"), (200, "")]}

        class Answer:
            def __init__(self, status, reason):
                self.body = json.dumps({"status": status, "reason": reason}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return self.body

        def urlopen(req, timeout):
            body = json.loads(req.data)
            seen.append((req.full_url, req.get_header("Authorization"), body["token"], body["sandbox"]))
            return Answer(*(answers.get(body["token"]) or [(200, "")]).pop(0))

        self.assertTrue(push.ready(cfg, self.path))
        with patch.object(push.urllib.request, "urlopen", urlopen):
            failed = push.send(cfg, "Reminder", "call the dentist", "c1", path=self.path)
        self.assertEqual(seen, [
            ("https://relay.example/push", "Bearer " + mine["secret"], "aa", False),
            ("https://relay.example/push", "Bearer " + mine["secret"], "aa", True),  # the other environment, same way
            ("https://other.example/push", "Bearer " + theirs["secret"], "bb", False),
        ])
        self.assertEqual(len(failed), 1)
        self.assertIn("its app came with no relay", failed[0])
        self.assertTrue(push.devices(self.path)[0]["sandbox"])
        self.assertEqual(push.devices(self.path)[0]["relay"], mine, "what a phone named outlives a rewrite of the file")

        # [push] relay moves the address; the secret is still the phone's.
        seen.clear()
        with patch.object(push.urllib.request, "urlopen", urlopen):
            push._post(replace(cfg, relay="https://mine.example/"), "aa", False, '{"enc": "x"}', 5, relay=mine)
        self.assertEqual(seen[0][:2], ("https://mine.example/push", "Bearer " + mine["secret"]))

    def test_what_the_relay_refuses_is_said_in_its_words(self):
        import io
        from dataclasses import replace

        cfg = replace(self.cfg, key_id="")
        relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        push.register({"token": "aa", "key": _key(), "name": "iPhone", "relay": relay}, self.path)

        def urlopen(req, timeout):
            raise push.urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b'{"error": "too many pushes this minute"}'))

        with patch.object(push.urllib.request, "urlopen", urlopen):
            self.assertEqual(push.send(cfg, "x", path=self.path), ["iPhone: the relay said 429: too many pushes this minute"])
        self.assertEqual(len(push.devices(self.path)), 1)  # the phone is still there for the next one

    def test_the_relay_a_phone_names_goes_before_a_key_of_ones_own(self):
        """Its app is another account's build, which a key from here cannot push to: phone by phone."""
        relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        push.register({"token": "aa", "key": _key(), "name": "theirs", "relay": relay}, self.path)
        push.register({"token": "bb", "key": _key(), "name": "mine"}, self.path)  # one's own build: it names none
        self.assertEqual([push.route(self.cfg, d.get("relay")) for d in push.devices(self.path)], ["relay", "key"])
        with patch.object(push, "_post_relay", return_value=(200, "")) as sent, patch.object(push, "make_token", return_value="jwt"), \
                patch.object(push, "_curl_http2", return_value=True), patch("subprocess.run") as run:
            run.return_value.returncode, run.return_value.stdout, run.return_value.stderr = 0, "\n200", ""
            self.assertEqual(push.send(self.cfg, "Reminder", "tea", path=self.path), [])
        self.assertEqual(sent.call_args.args[:3], ("https://relay.example", relay["secret"], "aa"))
        self.assertEqual(sent.call_count, 1)
        self.assertIn("/3/device/bb", run.call_args.kwargs["input"])
        self.assertEqual(run.call_count, 1)

    def test_a_phone_on_its_relay_needs_no_http2_here(self):
        relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        push.register({"token": "aa", "key": _key(), "relay": relay}, self.path)
        with patch.object(push, "_curl_http2", return_value=False), patch.object(push, "_httpx_http2", return_value=False), \
                patch.object(push, "_post_relay", return_value=(200, "")):
            self.assertEqual(push.send(self.cfg, "Reminder", path=self.path), [])
            push.register({"token": "bb", "key": _key(), "name": "mine"}, self.path)
            self.assertEqual(push.send(self.cfg, "Reminder", path=self.path), [f"mine: {push.NO_HTTP2}"])

    def test_a_phone_apple_refuses_for_the_app_named_stays(self):
        """DeviceTokenNotForTopic is this side's addressing (a key of one's own, an app that is not its
        account's): the phone is there, and dropping it would only hide that until the app is next opened."""
        push.register({"token": "aa", "key": _key(), "name": "iPhone"}, self.path)
        post = lambda cfg, token, sandbox, data, timeout: (400, "DeviceTokenNotForTopic")  # noqa: E731
        failed = push.send(self.cfg, "Reminder", "tea", path=self.path, post=post)
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0].startswith("iPhone: 400 DeviceTokenNotForTopic (its app is not the one [push] topic names"))
        self.assertEqual([d["token"] for d in push.devices(self.path)], ["aa"])

    def test_a_key_of_ones_own_goes_straight_to_apple(self):
        self.assertTrue(push.direct(self.cfg))
        with patch.object(push, "_post_relay") as relay, patch.object(push, "make_token", return_value="jwt"), \
                patch.object(push, "_curl_http2", return_value=True), patch("subprocess.run") as run:
            run.return_value.returncode, run.return_value.stdout, run.return_value.stderr = 0, "\n200", ""
            self.assertEqual(push._post(self.cfg, "aa", False, "{}", 5), (200, ""))
        relay.assert_not_called()

    def test_without_an_http2_curl_httpx_carries_it(self):
        try:
            import httpx
        except ImportError:
            self.skipTest("httpx not installed")
        seen = {}

        class Answer:
            status_code, text = 400, '{"reason": "BadDeviceToken"}'

        class Client:
            def __init__(self, http2, timeout):
                seen["http2"] = http2

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def post(self, url, headers, content):
                seen.update(url=url, headers=headers)
                return Answer()

        with patch.object(push, "_curl_http2", return_value=False), patch.object(push, "make_token", return_value="jwt"), \
                patch.object(httpx, "Client", Client), patch("subprocess.run") as run:
            self.assertEqual(push._post(self.cfg, "aa", True, "{}", 5, kind="liveactivity"), (400, "BadDeviceToken"))
        run.assert_not_called()
        self.assertTrue(seen["http2"])
        self.assertEqual(seen["url"], "https://api.sandbox.push.apple.com/3/device/aa")
        self.assertEqual((seen["headers"]["authorization"], seen["headers"]["apns-topic"]),
                         ("bearer jwt", self.cfg.topic.strip() + ".push-type.liveactivity"))

    def test_no_way_to_speak_http2_says_so(self):
        with patch.object(push, "_curl_http2", return_value=False), patch.object(push, "_httpx_http2", return_value=False):
            with self.assertRaisesRegex(push.PushError, "HTTP/2"):
                push.send(self.cfg, "Reminder", path=Path(self.dir.name) / "none.json")


class PhonesTests(unittest.TestCase):
    """`vision phones`: the list, and forgetting one without opening push_devices.json."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "push_devices.json"
        for p in (patch.object(push, "DEVICES", self.path),
                  patch("vision.cli.load_config", lambda: SimpleNamespace(push=PushConfig()))):
            p.start()
            self.addCleanup(p.stop)

    def run_it(self, *args):
        from typer.testing import CliRunner

        from vision import cli

        return CliRunner().invoke(cli.app, ["phones", *args])

    def test_the_list_says_how_each_is_reached_and_one_is_forgotten_by_number_or_token(self):
        self.assertIn("no phones yet", self.run_it().output)
        relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        push.register({"token": "aa11", "key": _key(), "name": "iPhone"}, self.path)  # the one traded in
        push.register({"token": "ab22", "key": _key(), "name": "iPhone", "relay": relay}, self.path)
        lines = self.run_it().output.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r"^1  iPhone +aa11 +no way to reach it +last here \w{3} \d\d \w{3} \d{4}")
        self.assertRegex(lines[1], r"^2  iPhone +ab22 +through its relay")
        self.assertNotIn(relay["secret"], "".join(lines))

        for word, why in (("3", "no phone 3 here"), ("a", "the start of 2 tokens"), ("ff", "no phone ff here")):
            refused = self.run_it("--remove", word)
            self.assertNotEqual(refused.exit_code, 0)
            self.assertIn(why, refused.output)
        self.assertEqual(len(push.devices(self.path)), 2)

        self.assertIn("removed iPhone aa11", self.run_it("--remove", "1").output)
        self.assertEqual([d["token"] for d in push.devices(self.path)], ["ab22"])
        self.assertIn("removed iPhone ab22", self.run_it("--remove", "AB").output)
        self.assertEqual(push.devices(self.path), [])


if __name__ == "__main__":
    unittest.main()
