from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import _nopush  # noqa: F401
from vision import liveactivity as la
from vision import push
from vision.config import PushConfig


def thread(title, state, updated=0):
    return {"title": title, "state": state, "updated": updated}


class SummaryTests(unittest.TestCase):
    def test_the_projects_widget_names_working_threads_first_then_finished_ones_and_counts_them_all(self):
        state = la.summary([thread("Docs", "working", 1), thread("Old", "idle"),
                            thread("Login", "ready_for_review", 3), thread("Merge", "landing", 4), thread("Gone", "resolved")])
        self.assertEqual([r["title"] for r in state["rows"]], ["Docs", "Merge", "Login"])
        self.assertEqual((state["working"], state["needsYou"], state["ready"]), (2, 0, 1))

    def test_only_a_few_names_fit_and_long_ones_are_cut(self):
        state = la.summary([thread("x" * 200, "working", i) for i in range(9)])
        self.assertEqual(len(state["rows"]), la.ROWS)
        self.assertEqual(len(state["rows"][0]["title"]), la.TITLE_MAX)
        self.assertEqual(state["working"], 9)


class TextTests(unittest.TestCase):
    def test_a_reply_becomes_running_words(self):
        reply = ("## What I did\n\nFixed the **login** loop in `auth.py` ([PR 12](https://x.y/12)).\n\n- Tests pass\n- [x] Nothing else\n"
                 "1. snake_case stays\n\n```py\nprint(1)\n```\n| a | b |\n|---|---|\n![shot](/tmp/a.png)\n> Ship it?")
        self.assertEqual(la.plain(reply), "What I did. Fixed the login loop in auth.py (PR 12). Tests pass. Nothing else. snake_case stays. Ship it?")

    def test_a_long_one_ends_with_a_sentence_where_it_can(self):
        text = "The first sentence is here. The second one follows it. And a third that goes on for a good while longer."
        self.assertEqual(la.cut(text, 70), ("The first sentence is here. The second one follows it.", True))
        self.assertEqual(la.cut(text, 500), (text, False))
        words, more = la.cut("one " * 50, 21)
        self.assertEqual((words, more), ("one one one one one…", True))
        self.assertEqual(la.cut("Hi. " + "word " * 40, 60)[0][-1], "…", "a sentence that says next to nothing isn't all there is")

    def test_what_a_form_asks(self):
        from vision.toolrules import ASK_QUESTION

        self.assertEqual(la.asked([{"question": "Which one?"}, {"question": "And?"}]), "Which one? (+1 more)")
        self.assertEqual(la.asked([{**ASK_QUESTION, "question": "Run this?\n\ngit push\n  origin"}]), "Run git push origin")


class Chat:
    def __init__(self, cid, title="", busy=False):
        self.id, self.title, self.busy, self.source = cid, title or cid, busy, "server"
        self._questions, self._over, self._push_title = [], False, ""


class Crews:
    def __init__(self):
        self.at, self.due = {}, {}

    def busy(self, chat):
        return self.at.get(chat.id, 0)

    def unreported(self, chat):
        return self.due.get(chat.id, [])


class Hub:
    def __init__(self, *chats):
        self.chats, self.crews = {c.id: c for c in chats}, Crews()
        self.conductor = None

    def conductor_of(self, chat):
        return self.conductor if self.conductor is not None and chat.id == self.conductor.chat_id else None


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = Chat("a", "Fix the login"), Chat("b", "Trip to Lisbon")
        self.hub = Hub(self.a, self.b)
        self.board = la.Board(self.hub)

    def done(self, chat, text="All fixed.", error="", at=0.0, **more):
        self.board.heard({"type": "done", "chat": chat.id, "text": text, "error": error, **more})
        chat.busy = False
        return self.board.look(at)[0]

    def test_a_quick_reply_never_gets_a_card(self):
        self.a.busy = True
        self.assertEqual(self.board.look(100), (None, 100 + la.AFTER_S))
        self.assertIsNone(self.done(self.a, at=110))
        self.assertEqual(self.board.look(200), (None, None))

    def test_a_longer_one_is_named_then_shows_its_reply_and_goes(self):
        self.a.busy = True
        self.board.look(100)
        state, again = self.board.look(120)
        self.assertEqual(state, {"rows": [{"title": "Fix the login", "state": "working", "chat": "a", "since": 100,
                                           "buttons": [{"label": "Stop", "path": "chats/a/stop", "body": {}}]}],
                                 "working": 1, "needsYou": 0, "ready": 0, "open": True})
        self.assertIsNone(again)
        state = self.done(self.a, "**Fixed** it.", at=150)
        self.assertEqual(state["rows"], [{"title": "Fix the login", "chat": "a", "state": "done", "text": "Fixed it.", "more": False}])
        self.assertTrue(la.active(state), "still up, to read in the Dynamic Island")
        self.assertEqual(self.board.look(160), (state, 150 + la.HOLD_S))
        state, _ = self.board.look(150 + la.HOLD_S)
        self.assertFalse(la.active(state))
        self.assertEqual((state["rows"][0]["text"], state["until"]), ("Fixed it.", 150 + la.LINGER_S))
        self.assertEqual(self.board.look(150 + la.HOLD_S + 1), (None, None))

    def test_a_question_comes_first_with_its_words(self):
        self.a.busy = self.b.busy = True
        self.board.look(100)
        self.b._questions = [{"question": "Which hotel?"}]
        state, _ = self.board.look(130)
        self.assertEqual([(r["title"], r["state"], r.get("text")) for r in state["rows"]],
                         [("Trip to Lisbon", "waiting_on_you", "Which hotel?"), ("Fix the login", "working", None)])
        self.assertEqual((state["working"], state["needsYou"]), (1, 1))

    def test_a_question_brings_its_answers_as_buttons(self):
        from vision.toolrules import ask_question

        self.a._asked = 5.5
        self.a._questions = [ask_question("Bash", {"command": "alembic upgrade head"}, "Bash(alembic:*)")]
        row = la.ask_card(self.a)
        self.assertEqual((row["text"], row["run"]), ("Run alembic upgrade head", True))
        self.assertEqual(row["buttons"], [
            {"label": "Allow", "path": "chats/a/answer", "body": {"asked": "5.500", "decision": "allow"}},
            {"label": "Deny", "path": "chats/a/answer", "body": {"asked": "5.500", "decision": "deny"}}])
        self.a._questions = [ask_question("Bash", {"command": "echo ok; " + "x" * 80 + "; rm -rf ~"}, None)]
        self.assertNotIn("buttons", la.ask_card(self.a), "no yes to a command that isn't shown whole")
        self.a._questions = [ask_question("Bash", {"command": "echo ok\nrm x"}, None)]
        self.assertNotIn("buttons", la.ask_card(self.a), "nor to several run into one line")
        two = {"question": "Dark mode?", "options": [{"label": "Follow the phone"}, {"label": "Own switch"}]}
        self.a._questions = [two]
        self.assertEqual(la.ask_card(self.a)["buttons"][1],
                         {"label": "Own switch", "path": "chats/a/answer", "body": {"asked": "5.500", "choice": "Own switch"}})
        for form in ([{**two, "multiSelect": True}], [two, two], [{**two, "options": [*two["options"], {"label": "Both"}]}],
                     [{**two, "header": "Plan"}], [{"question": "Why?", "options": [{"label": "x" * 40}]}], [{"question": "Why?"}]):
            self.a._questions = form
            self.assertNotIn("buttons", la.ask_card(self.a), "more than two buttons can say: it is for the app")

    def test_a_phone_that_hides_the_words_gets_no_buttons(self):
        self.a._asked, self.a._questions = 5.5, [{"question": "Ship it?", "options": [{"label": "Yes"}, {"label": "No"}]}]
        self.board.look(100)
        state, _ = self.board.look(130)
        self.assertTrue(state["rows"][0]["buttons"])
        self.assertEqual(la.hidden(state)["rows"], [{"title": "A chat", "state": "waiting_on_you", "chat": "a", "since": 100}])

    def test_the_widgets_rows_without_conductor(self):
        self.a.busy = True
        self.b._asked, self.b._questions = 5.5, [{"question": "Which hotel?"}]
        rows = self.board.now()
        self.assertEqual([(r["id"], r["text"]) for r in rows["needs"] + rows["working"]], [("chat:b", "Which hotel?"), ("chat:a", "Replying")])

    def test_the_widgets_rows_from_conductors_overview(self):
        from vision.conductor import item

        home = {"machine": "m1", "here": True}
        needs = [item("job:c/a1", "job", place="Marquee", title="Login bug", state="merge", line="Ready to merge.", chat="c", agent="a1", machine="m2"),
                 item("question:q1", "question", title="Dark mode", state="question", line="…", text="Follow the phone?", chat="c",
                      options=[{"label": "Yes", "detail": "d"}, {"label": "No"}]),
                 item("chat:b", "chat", mine=False, title="Trip", state="asking", line="Run this?", chat="b", machine="m2",
                      card={"text": "Run ls", "run": True, "buttons": [{"label": "Allow", "path": "chats/b/answer", "body": {}}]}),
                 item("job:c/a2", "job", title="Old", state="merge", line="…", chat="c", agent="a2", later=True)]
        rows = la.widget_rows({"home": home, "needs": needs, "working": [], "done": []})["needs"]
        self.assertEqual([(r["title"], r["state"], r["text"], r.get("machine")) for r in rows], [
            ("Login bug", "ready_for_review", "Ready to merge.", None),  # Conductor's own job: its chat is here
            ("Dark mode", "waiting_on_you", "Follow the phone?", None), ("Trip", "waiting_on_you", "Run ls", "m2")])
        self.assertEqual([(b["label"], b["path"], b["body"]) for r in rows for b in r["buttons"]], [
            ("Merge", "chats/c/agents/a1/merge", {}), ("Not yet", "conductor/later", {"id": "job:c/a1"}),
            ("Yes", "conductor/questions/q1/answer", {"text": "Yes"}), ("No", "conductor/questions/q1/answer", {"text": "No"}),
            ("Allow", "chats/b/answer", {})])
        needs[0]["away"] = True
        self.assertNotIn("buttons", la.widget_rows({"home": home, "needs": needs[:1]})["needs"][0], "its computer can't be reached")

    def test_a_chats_agents_keep_it_at_work_until_they_have_reported(self):
        self.a.busy = True
        self.board.look(100)
        self.hub.crews.at["a"] = 2
        state = self.done(self.a, "I've started two agents.", at=130)
        self.assertEqual((state["rows"][0]["state"], state["rows"][0]["agents"]), ("working", 2))
        self.hub.crews.at["a"], self.hub.crews.due["a"] = 0, [{"id": "x"}]
        state, again = self.board.look(200)
        self.assertEqual((state["rows"][0]["state"], again), ("working", 200 + la.GAP_S))
        self.a.busy, self.hub.crews.due["a"] = True, []  # the turn that brings their work back
        self.assertEqual(self.board.look(210)[0]["rows"][0]["since"], 100)
        self.assertEqual(self.done(self.a, "Both are back.", at=230)["rows"][0]["text"], "Both are back.")

    def test_an_agent_whose_report_never_comes_doesnt_hold_the_card(self):
        self.hub.crews.at["a"] = 1
        self.board.look(100), self.board.look(130)
        self.hub.crews.at["a"], self.hub.crews.due["a"] = 0, [{"id": "x"}]
        self.board.look(140)
        state, _ = self.board.look(140 + la.GAP_S)
        self.assertEqual((state["rows"], la.active(state)), ([], False))

    def test_stop_takes_the_chat_off_and_a_failure_says_why(self):
        self.a.busy = self.b.busy = True
        self.board.look(100), self.board.look(120)
        state = self.done(self.a, "", "cancelled", at=130)
        self.assertEqual([r["title"] for r in state["rows"]], ["Trip to Lisbon"])
        state = self.done(self.b, "", "Claude is signed out", at=140)
        self.assertEqual((state["rows"][0]["state"], state["rows"][0]["text"]), ("failed", "Claude is signed out."))

    def test_a_follow_up_goes_on_the_card_at_once(self):
        self.a.busy = True
        self.board.look(100), self.board.look(120)
        self.done(self.a, at=130)
        self.a.busy = True
        state, _ = self.board.look(140)
        self.assertEqual((state["rows"][0]["state"], state["rows"][0]["since"]), ("working", 140))
        self.assertEqual(self.done(self.a, "And done.", at=143)["rows"][0]["text"], "And done.")

    def test_scheduled_prompts_and_a_goals_line(self):
        self.a.busy, self.a._push_title = True, "Morning"
        self.board.look(100)
        self.assertIsNone(self.board.look(160)[0], "a scheduled prompt has a notification of its own")
        self.b.busy = True
        self.board.look(200)
        self.board.heard({"type": "done", "chat": "b", "text": "It is built.", "error": "", "busy": True})
        self.assertEqual(self.done(self.b, "Goal met: built", goal=True, at=240)["rows"][0]["text"], "It is built.")

    def test_conductor_is_on_it_for_what_the_user_asked_and_not_where_another_computer_has_it(self):
        class Conductor:
            chat_id, users_turn, away = "a", False, False

        self.hub.conductor = c = Conductor()
        self.a.busy = True
        self.board.look(100)
        self.assertIsNone(self.board.look(150)[0], "a turn of its own")
        c.users_turn = True
        self.board.look(200)
        self.assertEqual(self.board.look(230)[0]["working"], 1)
        c.away = True
        self.assertFalse(la.active(self.board.look(240)[0]))

    def test_several_finished_ones_share_the_room_and_a_closed_chat_goes(self):
        long = "This sentence is a fairly ordinary one. " * 12
        self.a.busy = self.b.busy = True
        self.board.look(100), self.board.look(120)
        self.done(self.a, long, at=130)
        rows = self.done(self.b, long, at=140)["rows"]
        self.assertEqual([r["title"] for r in rows], ["Trip to Lisbon", "Fix the login"])
        self.assertLessEqual(len(rows[1]["text"]), la.LINE_MAX)
        self.assertTrue(rows[1]["more"] and len(rows[0]["text"]) > la.LINE_MAX)
        del self.hub.chats["b"]
        self.assertEqual([r["title"] for r in self.board.look(150)[0]["rows"]], ["Fix the login"])


def card(*rows, working=0, needs=0, opened=True, **more):
    return {"rows": list(rows), "working": working, "needsYou": needs, "ready": 0, "open": opened, **more}


WORKING = card({"title": "Docs", "state": "working", "chat": "a", "since": 5}, working=1)
DONE = card({"title": "Docs", "state": "done", "chat": "a", "text": "Written.", "more": False})
OVER = {**DONE, "open": False, "until": 900}


class PayloadTests(unittest.TestCase):
    def test_a_start_names_the_cards_type_and_says_what_is_going_on(self):
        aps = la.payload("start", WORKING, now=100)["aps"]
        self.assertEqual((aps["event"], aps["timestamp"], aps["attributes-type"]), ("start", 100, "VisionThreadsAttributes"))
        self.assertTrue(aps["attributes"]["machine"])
        self.assertEqual(aps["content-state"], {"rows": [], "working": 1, "needsYou": 0, "ready": 0, "open": True})
        self.assertEqual(aps["alert"]["body"], "1 chat working")

    def test_the_words_travel_sealed_for_the_phone_or_not_at_all(self):
        key = base64.b64encode(os.urandom(32)).decode()
        state = la.payload("update", DONE, key=key)["aps"]["content-state"]
        self.assertEqual(state["rows"], [])
        self.assertNotIn("Written", json.dumps(state))
        self.assertEqual(push.unseal(key, state["enc"]), DONE["rows"])
        self.assertNotIn("enc", la.payload("update", DONE)["aps"]["content-state"])  # no key: counts alone

    def test_it_always_fits_what_apple_carries(self):
        key = base64.b64encode(os.urandom(32)).decode()
        rows = [{"title": "🙂" * la.TITLE_MAX, "state": "done", "chat": "a" * 12, "text": "🙂" * la.TEXT_MAX, "more": False} for _ in range(la.ROWS)]
        body = json.dumps(la.payload("start", card(*rows), key=key), separators=(",", ":"))
        self.assertLess(len(body.encode()), 4096)
        kept = push.unseal(key, json.loads(body)["aps"]["content-state"]["enc"])
        self.assertTrue(kept and kept[0]["title"])
        self.assertEqual(len(rows[0]["text"]), la.TEXT_MAX, "the card itself keeps its words, for the open app")

    def test_an_update_is_quiet_and_an_end_lingers(self):
        self.assertNotIn("alert", la.payload("update", WORKING)["aps"])
        self.assertEqual(la.payload("end", OVER, now=100)["aps"]["dismissal-date"], 900)
        self.assertEqual(la.payload("end", la.EMPTY, now=100)["aps"]["dismissal-date"], 100 + la.LINGER_S)

    def test_the_headline(self):
        self.assertEqual(la.headline(card(working=2)), "2 chats working")
        self.assertEqual(la.headline(card(working=1, needs=1)), "1 chat needs you · 1 working")
        self.assertEqual(la.headline(DONE), "Done")


class TokenTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "live.json"

    def test_tokens_are_kept_by_kind_and_a_repeat_replaces_itself(self):
        la.register({"kind": "start", "token": "AB12", "sandbox": True}, self.path)
        la.register({"kind": "card", "token": "cd34"}, self.path)
        la.register({"kind": "card", "token": "cd34"}, self.path)
        data = la.tokens(self.path)
        self.assertEqual([(t["token"], t["sandbox"]) for t in data["start"]], [("ab12", True)])
        self.assertEqual([t["token"] for t in data["cards"]], ["cd34"])
        if os.name != "nt":  # Windows has no mode bits
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_a_token_keeps_its_phones_key(self):
        key = base64.b64encode(os.urandom(32)).decode()
        la.register({"kind": "card", "token": "cd34", "key": key}, self.path)
        self.assertEqual(la.tokens(self.path)["cards"][0]["key"], key)

    def test_a_token_keeps_the_relay_its_phone_named(self):
        relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        la.register({"kind": "start", "token": "ab12", "relay": relay}, self.path)
        la.register({"kind": "card", "token": "cd34"}, self.path)
        data = la.tokens(self.path)
        self.assertEqual(data["start"][0]["relay"], relay)
        self.assertNotIn("relay", data["cards"][0])
        with self.assertRaises(ValueError):
            la.register({"kind": "card", "token": "cd34", "relay": {"url": "ftp://relay.example", "secret": relay["secret"]}}, self.path)

    def test_bad_tokens_are_refused(self):
        for body in ({"kind": "other", "token": "ab"}, {"kind": "start", "token": "not hex"}, {"kind": "card"},
                     {"kind": "card", "token": "ab", "key": "c2hvcnQ="}):
            with self.assertRaises(ValueError):
                la.register(body, self.path)


class FeedTests(unittest.TestCase):
    KEY = base64.b64encode(bytes(32)).decode()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "live.json"
        self.sent: list[tuple[str, dict]] = []
        self.answer = (200, "")
        self.via: dict[str, dict | None] = {}

        def post(cfg, token, sandbox, data, timeout, kind="alert", relay=None):
            self.assertEqual(kind, "liveactivity")
            self.sent.append((token, json.loads(data)["aps"]))
            self.via[token] = relay
            return self.answer

        self.feed = la.Feed(lambda: PushConfig(), path=self.path, post=post)
        self.devices: list[dict] = []
        for p in (patch.object(push, "ready", lambda cfg: self.on), patch.object(push, "devices", lambda: self.devices)):
            p.start()
            self.addCleanup(p.stop)
        self.on = True

    def register(self, kind, token, **more):
        return la.register({"kind": kind, "token": token, **more}, self.path)

    def change(self, state):
        event = self.feed.changed(state)
        if event:
            self.feed.push(event, state)
        return event

    def events(self):
        return [(token, aps["event"]) for token, aps in self.sent]

    def test_a_card_starts_through_the_start_token_then_updates_and_ends(self):
        self.register("start", "aa")
        self.change(WORKING)
        self.register("card", "bb")  # the card came up and handed over its own token
        self.change(DONE)
        self.change(OVER)
        self.assertEqual(self.events(), [("aa", "start"), ("bb", "update"), ("bb", "end")])
        self.assertEqual(la.tokens(self.path)["cards"], [], "an ended card's token is spent")
        self.assertEqual(self.change(WORKING), "start")

    def test_the_same_card_twice_says_nothing_and_nothing_running_ends_nothing(self):
        self.assertEqual(self.change(OVER), "")
        self.assertEqual(self.change(WORKING), "start")
        self.assertEqual(self.change(dict(WORKING)), "")

    def test_a_card_the_open_app_started_is_updated_and_another_phone_still_gets_its_own(self):
        other = base64.b64encode(bytes(31) + b"1").decode()
        self.register("start", "aa", key=self.KEY)
        self.register("card", "bb", key=self.KEY)
        self.register("start", "cc", key=other)
        self.feed.push("start", WORKING)
        self.assertEqual(self.events(), [("bb", "update"), ("cc", "start")])

    def test_a_card_that_comes_up_after_its_chat_finished_hears_so(self):
        self.register("start", "aa")
        self.change(WORKING)
        self.change(DONE), self.change(OVER)
        self.assertTrue(self.register("card", "bb"))
        self.feed.greet("bb")
        self.assertEqual(self.events(), [("aa", "start"), ("bb", "end")])
        self.assertFalse(la.tokens(self.path)["cards"])

    def test_a_card_from_before_a_restart_is_ended_by_the_next_run(self):
        self.register("card", "bb")
        self.assertEqual(self.change(la.EMPTY), "end")
        self.assertEqual(self.events(), [("bb", "end")])

    def test_a_newer_start_token_replaces_the_same_phones(self):
        self.register("start", "aa", key=self.KEY)
        self.register("start", "bb", key=self.KEY)
        self.register("start", "cc")
        self.assertEqual([t["token"] for t in la.tokens(self.path)["start"]], ["bb", "cc"])
        self.answer = (410, "Unregistered")
        self.change(WORKING)
        self.assertEqual(la.tokens(self.path)["start"], [])

    def test_each_phone_gets_the_words_sealed_with_its_own_key(self):
        keys = [base64.b64encode(os.urandom(32)).decode() for _ in range(2)]
        self.register("card", "aa", key=keys[0])
        self.register("card", "bb", key=keys[1])
        self.change(DONE)
        sent = {token: aps["content-state"]["enc"] for token, aps in self.sent}
        self.assertEqual([push.unseal(k, sent[t]) for k, t in zip(keys, ("aa", "bb"))], [DONE["rows"]] * 2)
        self.assertNotEqual(sent["aa"], sent["bb"])

    def test_a_phone_that_hides_the_words_gets_none_and_a_quiet_one_no_new_card(self):
        self.devices = [{"token": "d", "key": self.KEY, "prefs": {"preview": False}}]
        self.register("card", "bb", key=self.KEY)
        self.change(DONE)
        rows = push.unseal(self.KEY, self.sent[-1][1]["content-state"]["enc"])
        self.assertEqual(rows, [{"title": "A chat", "state": "done", "chat": "a"}])
        self.change(OVER)
        self.register("start", "aa", key=self.KEY)
        self.devices = [{"token": "d", "key": self.KEY, "prefs": {"muted": True}}]
        n = len(self.sent)
        self.assertEqual(self.change(WORKING), "start")
        self.assertEqual(len(self.sent), n)

    def test_a_card_goes_through_the_relay_its_phone_named(self):
        relay = {"url": "https://relay.example", "secret": "s3cret_of-this-phone-0123456789"}
        self.register("card", "aa", relay=relay)
        self.register("card", "bb")
        self.change(WORKING)
        self.assertEqual(self.via, {"aa": relay, "bb": None})

    def test_without_push_set_up_nothing_is_sent(self):
        self.on = False
        self.register("start", "aa")
        self.change(WORKING)
        self.assertEqual(self.sent, [])


class FollowTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_chats_frames_reach_the_apps_and_apple(self):
        chat = Chat("a", "Fix the login")
        pushed, told = [], []
        feed = la.Feed(lambda: PushConfig(), board=la.Board(Hub(chat)))
        feed.push = lambda event, state, only="": pushed.append((event, state))
        with patch.multiple(la, AFTER_S=0.05, SETTLE_S=0.01, HOLD_S=0.1, APP_S=0.01), patch.object(la, "tokens", lambda path=None: {"start": [], "cards": []}):
            task = asyncio.create_task(feed.follow(told.append, lambda: 1))
            await asyncio.sleep(0.02)
            chat.busy = True
            feed.heard({"type": "chat", "chat": "a"})
            await asyncio.sleep(0.2)
            feed.heard({"type": "done", "chat": "a", "text": "Fixed.", "error": ""})
            chat.busy = False
            feed.heard({"type": "chat", "chat": "a"})
            await asyncio.sleep(0.4)
            task.cancel()
        self.assertEqual([e for e, _ in pushed], ["start", "update", "end"])
        self.assertEqual([s["rows"][0]["state"] for s in told], ["working", "done", "done"])
        self.assertEqual(feed.last["rows"][0]["text"], "Fixed.")


class ServerTests(unittest.TestCase):
    """A chat through `vision serve` itself, to the app that is open and to Apple."""

    def test_a_reply_goes_from_working_to_a_question_to_its_words(self):
        from fastapi.testclient import TestClient
        from vision import server
        from vision.config import Config

        class Turn:
            text, session_id, model, error, is_error = "The **login** works.\n\n- Tests pass", "s1", "stub", "", False

        class Brain:
            provider, workdir, session_id = "claude", "/tmp", None

            def __init__(self, cfg):
                self.cfg = cfg

            def resolved_model(self):
                return self.cfg.model

            def cancel(self):
                pass

            def ask(self, text, on_question=None, **kw):
                time.sleep(0.5)
                on_question([{"question": "Ship it?", "options": [{"label": "Yes"}]}])
                time.sleep(0.3)
                return Turn()

        sent = []

        def post(cfg, token, sandbox, data, timeout, kind="alert", relay=None):
            if kind == "liveactivity":
                aps = json.loads(data)["aps"]
                state = aps["content-state"]
                sent.append((token, aps["event"], [(r["state"], r.get("text")) for r in push.unseal(key, state["enc"])] if "enc" in state else []))
            return 200, ""

        key, auth = base64.b64encode(os.urandom(32)).decode(), {"Authorization": "Bearer tok"}
        cfg = Config()
        cfg.conversation.model = "haiku"
        if la.TOKENS.exists():
            la.TOKENS.unlink()
        self.addCleanup(lambda: la.TOKENS.unlink(missing_ok=True))
        hub = server.Hub(cfg, Brain(cfg.brain), "tok", log=lambda *_: None)
        with tempfile.TemporaryDirectory() as live, patch("vision.link.LIVE_DIR", Path(live)), \
             patch.object(server.Hub, "warm_up", lambda self: None), patch.object(push, "ready", return_value=True), \
             patch.object(push, "_post", post), patch("vision.sessions.session_history", lambda *a, **kw: []), \
             patch("vision.cli._turn_brain", lambda brain, conv, voice, text="", **kw: brain), \
             patch.multiple(la, AFTER_S=0.1, SETTLE_S=0.02, HOLD_S=0.5, APP_S=0.05), \
             TestClient(server.create_app(hub)) as tc, tc.websocket_connect("/ws", headers=auth) as ws:
            chat = ws.receive_json()["chats"][0]["chat"]
            self.assertTrue(tc.post("/push/activity", json={"kind": "start", "token": "aa", "key": key}, headers=auth).json()["ok"])
            ws.send_json({"type": "message", "chat": chat, "text": "fix the login"})
            cards = []
            while not (cards and not cards[-1]["open"]):
                ev = ws.receive_json()
                if ev["type"] == "question":
                    time.sleep(0.2)
                    ws.send_json({"type": "answer", "chat": chat, "answers": {"Ship it?": "Yes"}})
                if ev["type"] == "threads_live":
                    cards.append(ev["state"])
            self.assertEqual([(c["rows"][0]["state"], c["rows"][0].get("text")) for c in cards],
                             [("working", None), ("waiting_on_you", "Ship it?"), ("working", None),
                              ("done", "The login works. Tests pass."), ("done", "The login works. Tests pass.")])
            self.assertEqual(cards[0]["rows"][0]["chat"], chat)
            # The phone was locked when the card came up, and only now gets to say which it is: it hears how it ended.
            tc.post("/push/activity", json={"kind": "card", "token": "bb", "key": key}, headers=auth)
            until = time.time() + 5
            while len(sent) < 2 and time.time() < until:
                time.sleep(0.02)
            self.assertEqual(sent, [("aa", "start", [("working", None)]), ("bb", "end", [("done", "The login works. Tests pass.")])])
            self.assertEqual(tc.get("/widgets", headers=auth).json()["card"]["rows"][0]["state"], "done")
            self.assertTrue(tc.delete("/push/activity/aa", headers=auth).json()["ok"])
            self.assertEqual(la.tokens(), {"start": [], "cards": []})


class PostTests(unittest.TestCase):
    def test_a_card_change_goes_on_the_live_activity_topic(self):
        cfg = PushConfig(team_id="T", key_id="K", topic="com.example.app")
        mine = patch.object(push, "direct", return_value=True)  # a key of one's own, not the relay
        curl = patch.object(push, "_curl_http2", return_value=True)  # the curl path, whatever this machine's curl is
        curl.start()
        self.addCleanup(curl.stop)
        mine.start()
        self.addCleanup(mine.stop)
        with patch.object(push, "make_token", return_value="jwt"), patch("subprocess.run") as run:
            run.return_value.returncode, run.return_value.stdout, run.return_value.stderr = 0, "\n200", ""
            push._post(cfg, "aa", False, "{}", 5, kind="liveactivity")
        conf = run.call_args.kwargs["input"]
        self.assertIn('apns-topic: com.example.app.push-type.liveactivity"', conf)
        self.assertIn('apns-push-type: liveactivity"', conf)
        with patch.object(push, "make_token", return_value="jwt"), patch("subprocess.run") as run:
            run.return_value.returncode, run.return_value.stdout, run.return_value.stderr = 0, "\n200", ""
            push._post(cfg, "aa", False, "{}", 5)
        self.assertIn('apns-topic: com.example.app"', run.call_args.kwargs["input"])


if __name__ == "__main__":
    unittest.main()
