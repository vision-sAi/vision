"""`vision phone …`: a request reaches the phone the chat is held on, and what that phone says comes back."""
from __future__ import annotations

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import cli, phoneactions, server
from vision.phoneactions import PhoneActions, PhoneUnavailable

AUTH = {"Authorization": "Bearer tok"}


class PickTests(unittest.TestCase):
    def test_the_phone_the_chat_is_held_on_is_asked_else_the_last_heard_from(self):
        a = PhoneActions()
        with self.assertRaisesRegex(PhoneUnavailable, "No phone has Vision open"):
            a.pick("play")
        a.ready("one", ["play"])
        a.ready("two", ["play"])
        self.assertEqual(a.pick("play"), "two")
        a.talked("one", "c1")
        a.talked("two", "c2")
        self.assertEqual((a.pick("play", "c1"), a.pick("play", "c2"), a.pick("play", "other")), ("one", "two", "two"))
        a.left("one")
        self.assertEqual(a.pick("play", "c1"), "two")

    def test_a_phone_that_cannot_do_it_is_passed_over(self):
        a = PhoneActions()
        a.ready("old", ["play"])
        with self.assertRaisesRegex(PhoneUnavailable, "needs updating"):
            a.pick("timer")
        a.ready("new", ["play", "timer"])
        a.talked("old", "c1")
        self.assertEqual(a.pick("timer", "c1"), "new")
        a.talked("terminal", "c1")  # a client that never said it can do anything
        self.assertEqual(a.pick("play", "c1"), "old")


class RoundTripTests(unittest.TestCase):
    def _hub(self):
        hub = SimpleNamespace(authorized=lambda token: token == "tok", log=lambda _: None, clients=set(), phones=set(), cfg=None, conductor=None,
                              phone_actions=PhoneActions(), hello=lambda: {"type": "hello", "chats": []}, warm_up=lambda: None)

        async def handle(ws, msg):
            await server.Hub.handle(hub, ws, msg)

        hub.handle = handle
        return hub

    def _ask(self, tc, body):
        got = {}
        t = threading.Thread(target=lambda: got.update(r=tc.post("/phone/action", json=body, headers=AUTH)))
        t.start()
        return t, got

    def test_the_phone_does_it_and_its_words_come_back(self):
        from fastapi.testclient import TestClient

        tc = TestClient(server.create_app(self._hub()))
        with tc.websocket_connect("/ws", headers=AUTH) as ws:
            # One event loop for the socket and the requests: the future is made on one and answered on the other.
            tc.portal = ws.portal
            ws.receive_json()
            ws.send_json({"type": "phone_can", "can": ["timer"]})
            ws.send_json({"type": "ping"})
            ws.receive_json()
            for ok, code in ((True, 200), (False, 409)):
                t, got = self._ask(tc, {"action": "timer", "args": {"minutes": 10, "label": "Pasta"}})
                frame = ws.receive_json()
                self.assertEqual((frame["type"], frame["action"], frame["args"]["label"]), ("phone_action", "timer", "Pasta"))
                done = tc.post("/phone/result", json={"id": frame["id"], "ok": ok, "text": "Said so."}, headers=AUTH)
                self.assertTrue(done.json()["ok"])
                t.join(10)
                self.assertEqual((got["r"].status_code, got["r"].json()), (code, {"text" if ok else "detail": "Said so."}))
            self.assertFalse(tc.post("/phone/result", json={"id": "gone", "ok": True}, headers=AUTH).json()["ok"])

    def test_without_a_phone_or_the_token_nothing_is_asked(self):
        from fastapi.testclient import TestClient

        tc = TestClient(server.create_app(self._hub()))
        with tc.websocket_connect("/ws?client=terminal", headers=AUTH) as ws:
            ws.receive_json()
            ws.send_json({"type": "phone_can", "can": ["timer"]})  # a terminal is not a phone
            ws.send_json({"type": "ping"})
            ws.receive_json()
            r = tc.post("/phone/action", json={"action": "timer", "args": {}}, headers=AUTH)
            self.assertEqual((r.status_code, "No phone" in r.json()["detail"]), (409, True))
        self.assertEqual(tc.post("/phone/action", json={"action": "timer", "args": {}}).status_code, 401)
        self.assertEqual(tc.post("/phone/result", json={"id": "x"}).status_code, 401)
        self.assertEqual(tc.post("/phone/action", json={"action": "rm", "args": {}}, headers=AUTH).status_code, 400)

    def test_a_phone_that_never_answers_is_not_called_a_success(self):
        import asyncio

        class Quiet:
            async def send_json(self, _):
                pass

        a = PhoneActions()
        a.ready(Quiet(), ["play"])
        with self.assertRaisesRegex(PhoneUnavailable, "didn't answer"):
            asyncio.run(a.ask("play", {}, timeout=0.01))
        self.assertEqual(a._waiting, {})


class CommandTests(unittest.TestCase):
    def _run(self, *args):
        from typer.testing import CliRunner

        sent = []
        with patch.object(cli, "_serve_call", side_effect=lambda path, body, **_: sent.append((path, body)) or {"text": "ok"}), \
             patch.dict("os.environ", {"VISION_CHAT": "c1"}):
            r = CliRunner().invoke(cli.app, ["phone", *args])
        return r, sent

    def test_the_command_says_what_and_which_chat(self):
        _, sent = self._run("play", "One", "Metallica", "--app", "youtube")
        self.assertEqual(sent, [("/phone/action", {"action": "play", "chat": "c1",
                                                   "args": {"query": "One Metallica", "kind": "song", "app": "youtube"}})])
        for text, minutes in (("10", 10), ("10m", 10), ("1h30m", 90), ("90s", 1.5)):
            self.assertEqual(self._run("timer", text)[1][0][1]["args"]["minutes"], minutes)
        self.assertEqual(self._run("alarm", "2026-12-11 07:30")[1][0][1]["args"]["time"], "2026-12-11 07:30")

    def test_a_shortcuts_input_goes_in_its_link_whole(self):
        from urllib.parse import parse_qs, urlsplit

        said = 'Running late & "sorry" 100%\nback at 6 🙂'
        _, sent = self._run("shortcut", "Log", "it", "--input", said)
        body = sent[0][1]
        link = urlsplit(body["args"]["name"])
        asked = parse_qs(link.query)
        self.assertEqual((body["action"], link.scheme, link.netloc, asked["name"]), ("open", "shortcuts", "run-shortcut", ["Log it"]))
        self.assertEqual(asked["text"], [said])
        self.assertNotIn("+", link.query)  # Shortcuts reads a plus as a plus, not a space
        self.assertIn(".", body["args"]["name"])

    def test_the_voice_knows_it_can_use_the_phone(self):
        from vision.conversation import conversation_prompt
        from vision.delegation import worker_prompt
        from vision.config import Config

        self.assertIn("the user's phone", conversation_prompt(""))
        self.assertIn("vision phone timer", worker_prompt(Config().brain, ".", "claude"))

    def test_what_makes_no_sense_never_reaches_the_phone(self):
        for args in (("timer", "soon"), ("timer", "0"), ("alarm", "7ish"), ("music", "louder"), ("play", "x", "--kind", "film")):
            r, sent = self._run(*args)
            self.assertEqual((r.exit_code, sent), (1, []), args)

    def test_every_action_the_command_sends_is_one_the_server_takes(self):
        used = {self._run(*a)[1][0][1]["action"] for a in (("play", "x"), ("music", "next"), ("timer", "1"), ("alarm", "07:30"),
                                                          ("open", "maps"), ("shortcut", "Home"))}
        self.assertEqual(used, set(phoneactions.ACTIONS))


if __name__ == "__main__":
    unittest.main()
