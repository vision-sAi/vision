"""A chat waiting on the user is pushed after push.ask_after, and its Run this? answered from the buttons."""
import tempfile
import unittest
from unittest.mock import Mock

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import push
from vision.toolrules import YES_FOR_TURN, ask_call, ask_question, is_ask_question


def hub_with(chat, ask_after=60):
    from vision import server
    from vision.config import Config

    cfg = Config()
    cfg.push.ask_after = ask_after
    hub = server.Hub(cfg, Mock(session_id=None), "tok", log=lambda *_: None, follow_defaults=False,
                     open_initial=False, journal_enabled=False)
    hub.chats = {chat.id: chat}
    hub.pushed = []
    hub.push = lambda title, body, chat="", **kw: hub.pushed.append((title, body, chat, kw))
    return hub


class FormTest(unittest.TestCase):
    def test_the_run_this_form_is_known_and_says_its_call(self):
        q = ask_question("Bash", {"command": "git push"}, "Bash(git push:*)")
        self.assertTrue(is_ask_question(q))
        self.assertIn("git push", ask_call(q))
        self.assertFalse(is_ask_question({"header": "Approve", "options": [{"label": "Sure"}]}))
        self.assertFalse(is_ask_question({"question": "Which colour?", "options": [{"label": "Red"}]}))

    def test_a_permission_push_carries_its_buttons_without_a_project(self):
        msg = push.message("Chat asks to run", "git push", "c1", category="permission", approval="12.000")
        self.assertEqual((msg["category"], msg["approval"]), ("permission", "12.000"))
        # other categories still need their project
        self.assertNotIn("category", push.message("t", "b", "c1", category="approval", approval="a1"))


class AskPushTest(unittest.TestCase):
    def test_pushed_once_after_the_wait_with_buttons(self):
        q = ask_question("Bash", {"command": "rm -rf build"}, None)
        chat = Mock(id="c1", title="Build fix", _questions=[q], _asked=1000.0)
        hub = hub_with(chat)
        self.assertEqual(hub.asks_to_push(now=1030.0), [])
        due = hub.asks_to_push(now=1061.0)
        self.assertEqual(len(due), 1)
        hub.push_ask(*due[0])
        title, body, cid, kw = hub.pushed[0]
        self.assertEqual((title, cid, kw["category"], kw["approval"]), ("Build fix asks to run", "c1", "permission", "1000.000"))
        self.assertIn("rm -rf build", body)
        self.assertEqual(hub.asks_to_push(now=2000.0), [])  # once per asking
        chat._asked = 3000.0  # answered, and another asked
        self.assertEqual(len(hub.asks_to_push(now=3100.0)), 1)

    def test_other_questions_are_pushed_without_buttons_and_never_when_off(self):
        chat = Mock(id="c1", title="", _questions=[{"question": "Which branch?", "options": []}], _asked=1.0)
        hub = hub_with(chat)
        hub.push_ask(*hub.asks_to_push(now=100.0)[0])
        self.assertEqual(hub.pushed[0][:3], ("Vision has a question", "Which branch?", "c1"))
        self.assertNotIn("category", hub.pushed[0][3])
        self.assertEqual(hub_with(Mock(id="c2", _questions=[{}], _asked=1.0), ask_after=-1).asks_to_push(now=1e9), [])

    def test_a_button_answers_that_asking_only(self):
        q = ask_question("Bash", {"command": "git push"}, None)
        chat = Mock(id="c1", title="t", _questions=[q], _asked=5.5)
        hub = hub_with(chat)
        with self.assertRaises(ValueError):
            hub.answer_ask("c1", "4.000", "allow")  # an older form's button
        with self.assertRaises(ValueError):
            hub.answer_ask("c1", "5.500", "maybe")
        with self.assertRaises(KeyError):
            hub.answer_ask("gone", "5.500", "allow")
        self.assertEqual(hub.answer_ask("c1", "5.500", "turn"), YES_FOR_TURN)
        chat.answer.assert_called_once_with({q["question"]: YES_FOR_TURN})
        chat._questions = []
        with self.assertRaises(ValueError):
            hub.answer_ask("c1", "5.500", "deny")

    def test_a_button_answers_a_question_with_one_of_its_options(self):
        q = {"question": "Dark mode?", "options": [{"label": "Follow the phone"}, {"label": "Own switch"}]}
        chat = Mock(id="c1", title="t", _questions=[q], _asked=5.5)
        hub = hub_with(chat)
        for token, choice in (("4.000", "Own switch"), ("5.500", "Neither")):
            with self.assertRaises(ValueError):
                hub.answer_ask("c1", token, "", choice)
        with self.assertRaises(ValueError):
            hub.answer_ask("c1", "5.500", "allow")  # it isn't a Run this?
        self.assertEqual(hub.answer_ask("c1", "5.500", "", "Own switch"), "Own switch")
        chat.answer.assert_called_once_with({"Dark mode?": "Own switch"})


class RouteTest(unittest.TestCase):
    def test_answer_route(self):
        from fastapi.testclient import TestClient

        from vision import server

        q = ask_question("Bash", {"command": "git push"}, None)
        chat = Mock(id="c1", title="t", _questions=[q], _asked=5.5)
        hub = hub_with(chat)
        with tempfile.TemporaryDirectory():
            client = TestClient(server.create_app(hub))
            auth = {"Authorization": "Bearer tok"}
            r = client.post("/chats/c1/answer", json={"asked": "5.500", "decision": "deny"}, headers=auth)
            self.assertEqual((r.status_code, r.json()), (200, {"answer": "No"}))
            chat._questions = []
            self.assertEqual(client.post("/chats/c1/answer", json={"asked": "5.500", "decision": "deny"}, headers=auth).status_code, 409)
            self.assertEqual(client.post("/chats/zz/answer", json={}, headers=auth).status_code, 404)


if __name__ == "__main__":
    unittest.main()
