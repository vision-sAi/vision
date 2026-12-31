"""A chat that was cut off and takes its work up again by itself (vision/carry.py): when it does, what it says, and
that it does so once, in order, and over a restart."""

from __future__ import annotations

import asyncio
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from held_journals import released_journals

from vision import carry, failover, goal, server
from vision.projects import unwrap_turn
from vision.turnjournal import ChatJournal, recover

LIMIT = "You've hit your 5-hour limit"
HOUR = 3600.0


def at(year, month, day, hour, minute=0) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


class WhenTests(unittest.TestCase):
    def test_when_the_limits_own_words_say_it_ends(self):
        now = at(2026, 12, 30, 15, 0)
        for text, want in (
            ("You've hit your 5-hour limit · resets 6:20pm", at(2026, 12, 30, 18, 20)),
            ("You've hit your limit · resets 4am (America/New_York)", at(2026, 12, 31, 4)),
            ("You've hit your weekly limit · resets Jan 3 at 4pm", at(2027, 1, 3, 16)),
            ("You've hit your weekly limit · resets Dec 31, 9:30am", at(2026, 12, 31, 9, 30)),
            ("You've hit your usage limit. Try again at 4:10 PM.", at(2026, 12, 30, 16, 10)),
            ("You've hit your usage limit. Try again at Jan 3rd, 2027 4:10 PM.", at(2027, 1, 3, 16, 10)),
            ("You've hit your usage limit. Try again in 3 days 2 hours 5 minutes.", now + 3 * 86400 + 2 * HOUR + 300),
            ("rate limit reached, try again in 20s", now + 20),
            ("Please try again in 11.5s.", now + 11.5), ("Please try again in 7m12.5s.", now + 432.5),
            ("Please try again in 1h12m0s.", now + 4320), ("Please retry in 43.25s.", now + 43.25),
            ("spend limit reached · resets Aug 8 · request an increase", at(2027, 8, 8, 0)),
            (f"Claude AI usage limit reached|{int(now) + 900}", now + 900),
            ("API Error: 400 You have reached your specified API usage limits. You will regain access on 2027-01-01 at 00:00 UTC.", 1798761600),
            ("You've hit your monthly spend limit · raise it at clau.de/usage-credits · your 5-hour limit resets 6:20pm (America/New_York)", at(2026, 12, 30, 18, 20)),
            ("API Error at 2026-12-30T12:00:00Z: usage limit reached", 0),
            ("You've hit your usage limit.", 0), ("429 too many requests", 0), ("", 0),
        ):
            self.assertEqual(carry.said_back(text, now), want, text)

    def test_the_last_of_the_used_up_windows_counts(self):
        now = time.time()

        def brain(info):
            return SimpleNamespace(provider="claude", last_usage={"info": info}, cached_usage=lambda: None)

        five, week = {"utilization": 1.0, "resetsAt": now + HOUR}, {"utilization": 0.4, "resetsAt": now + 90 * HOUR}
        rejected = {"status": "rejected", "resetsAt": now + HOUR, "unifiedWindows": {"five_hour": five, "seven_day": week}}
        self.assertEqual(failover.back_at(brain(rejected)), now + HOUR)
        both = {**rejected, "unifiedWindows": {"five_hour": five, "seven_day": {**week, "utilization": 1.0}}}
        self.assertEqual(failover.back_at(brain(both)), now + 90 * HOUR)  # the 5-hour window's reset helps nobody then
        # What it last heard is from before: the error's own words count, and nothing is made up without them.
        old = {"status": "allowed", "resetsAt": now + HOUR, "unifiedWindows": {"five_hour": {**five, "utilization": 0.5}}}
        self.assertEqual(failover.back_at(brain(old)), 0)
        self.assertAlmostEqual(failover.back_at(brain(old), "try again in 2 hours"), now + 2 * HOUR, delta=5)
        self.assertEqual(failover.back_at(brain({**rejected, "resetsAt": now - 5, "unifiedWindows": {}})), 0)
        self.assertEqual(failover.back_at(SimpleNamespace(provider="other")), 0)

    def test_a_reset_that_has_just_been_isnt_tomorrows(self):
        four = at(2026, 12, 30, 16)
        b = SimpleNamespace(provider="claude", last_usage={"info": {"status": "rejected", "resetsAt": four}}, cached_usage=lambda: None)
        said = "You've hit your 5-hour limit · resets 4pm (America/New_York)"
        self.assertEqual([failover.back_at(b, said, four + n) for n in (-30, 0, 50, 2700)], [four, 0, 0, 0])
        self.assertEqual(failover.back_at(b, "You've hit your weekly limit · resets Jan 3 at 4pm", four + 5), at(2027, 1, 3, 16))
        for day in ((2026, 10, 31), (2027, 3, 13)):  # the clocks change that night, where they do
            four = at(*day, 16)
            b.last_usage = {"info": {"status": "rejected", "resetsAt": four}}
            self.assertEqual(failover.back_at(b, said, four + 50), 0)

    def test_which_errors_are_a_plan_used_up(self):
        extra = {"info": {"status": "rejected", "isUsingOverage": True}}
        for error, usage, want in (
            (LIMIT, None, True), ("API Error: 500", {"info": {"status": "rejected"}}, True), ("API Error: 500", None, False),
            ("API Error: 500 Internal server error", extra, False), (LIMIT, extra, True),  # paid extra usage: always "rejected", and it works
            ("API Error: Server is temporarily limiting requests (not your usage limit) · Rate limited", None, False),
            ("API Error: Request rejected (429) · this may be a temporary capacity issue", {"info": {"status": "allowed"}}, False),
            ("API Error: Request rejected (429) · this may be a temporary capacity issue", {"info": {"status": "rejected", "resetsAt": time.time() + 60}}, True),
            ("Prompt is too long", {"info": {"status": "rejected", "resetsAt": time.time() - 60}}, False),  # left over from before that reset
            ("Prompt is too long", {"info": {"status": "rejected", "resetsAt": time.time() + 60}}, True),
            ("You've hit your monthly spend limit · raise it at clau.de/usage-credits", None, True), ("You've hit your org's monthly spend limit", None, True),
            ("Context limit reached", None, False), ("Quota exceeded. Check your plan and billing details.", None, False), ("cancelled", None, False),
        ):
            self.assertEqual(failover.plan_spent(error, usage), want, error)

    def test_when_it_tries_again_and_when_it_stops(self):
        self.assertEqual(carry.next_try(500, 0, now=100), 500)
        self.assertEqual([carry.next_try(0, n, now=0) for n in range(5)], [900, 1800, 3600, 3600, 3600])
        self.assertEqual(carry.next_try(50, 0, now=100), 1000)  # a reset already past that didn't help
        waiting = carry.Carry(at=1000)
        self.assertEqual([waiting.due(t) for t in (1000, 1000 + carry.MARGIN_S)], [False, True])
        self.assertTrue(carry.Carry(at=1000, why=carry.STOPPED).due(1000))

    def test_how_a_time_is_said(self):
        now = at(2026, 12, 30, 15, 0)  # a Wednesday
        for then, words in ((at(2026, 12, 30, 16, 10), "at 4:10 PM"), (at(2026, 12, 31, 9), "at 9 AM tomorrow"),
                            (at(2027, 1, 2, 0, 5), "on Saturday at 12:05 AM"), (at(2027, 1, 9, 16), "on Jan 9 at 4 PM"),
                            (at(2026, 12, 29, 14), "at 2 PM yesterday"), (at(2026, 12, 27, 16), "on Sunday at 4 PM"), (at(2026, 12, 1, 9), "on Dec 1 at 9 AM")):
            self.assertEqual(carry.when(then, now), words)


class WhatTests(unittest.TestCase):
    def test_the_message_goes_as_it_was_until_something_came_of_it(self):
        self.assertEqual(carry.Carry(0, text="/review").turn(), "/review")
        text = carry.Carry(0, text="fix the\nbug", begun=True).turn()
        self.assertEqual(unwrap_turn(text), ("note", "Carrying on where it stopped."))
        self.assertIn("ran out of usage", text)
        self.assertEqual(carry.asked(text), "fix the\nbug")  # cut off again: the user's words, not the wrapping in wrapping
        self.assertEqual(carry.asked("plain"), "plain")
        self.assertEqual(unwrap_turn(carry.Carry(0, why=carry.STOPPED, text="x", begun=True).turn())[1], "Vision is back, so it carries on where it stopped.")
        self.assertIn("moved this chat to another", carry.Carry(0, text="x", begun=True).turn(moved=True))

    def test_a_goal_goes_on_with_its_next_turn_and_not_once_it_is_over(self):
        g = goal.Goal("tests pass")
        for text in ("/goal tests pass", goal.next_prompt(g, "2 fail.")):
            self.assertIn("tests pass", carry.Carry(0, text=text).turn(g))
            self.assertEqual(goal.unwrap(carry.Carry(0, text=text).turn(g))[0], "note")
            self.assertEqual(carry.Carry(0, text=text).turn(None), "")
        # A message of the user's own is not the goal's to replace.
        self.assertEqual(carry.Carry(0, text="and a changelog").turn(g), "and a changelog")
        self.assertIn("and a changelog", carry.Carry(0, text="and a changelog", begun=True).turn(g))

    def test_what_joins_the_wait(self):
        kept, queue = carry.Carry(0, text="deploy it"), [("then this", "")]
        carry.wait_behind(kept, queue, "deploy it", begun=True)  # tried again meanwhile, and this time it got somewhere
        self.assertEqual((kept.begun, queue), (True, [("then this", "")]))
        carry.wait_behind(kept, queue, "then this", "Build")
        self.assertEqual(queue, [("then this", "Build")])
        carry.wait_behind(kept, queue, "then this", begun=True)
        self.assertEqual((len(queue), carry.asked(queue[0][0])), (1, "then this"))
        self.assertIn("already done", queue[0][0])
        carry.wait_behind(kept, queue, "/goal it works")  # the goal goes on by itself, after the queue
        carry.wait_behind(kept, queue, "first", front=True)
        self.assertEqual([carry.asked(t) for t, _ in queue], ["first", "then this"])

    def test_what_is_saved_comes_back_and_nonsense_doesnt(self):
        c = carry.Carry(12.5, why=carry.STOPPED, text="x", begun=True, push_title="p", tries=2, since=3.0)
        self.assertEqual(carry.Carry.restored(c.saved()), c)
        self.assertEqual(carry.Carry.restored({**c.saved(), "newer": 1}), c)
        for bad in (None, {}, {"at": "soon"}, {"at": 1, "why": "whim"}):
            self.assertIsNone(carry.Carry.restored(bad))


class _Turn:
    def __init__(self, text, error="", cut=False):
        self.text, self.session_id, self.model, self.error, self.is_error, self.cut = text, "s1", "stub", error, bool(error), cut


class _Brain:
    """Answers "ok: <message>", or fails with the next of `errors` ("" for a reply that goes through)."""
    provider = "claude"
    workdir = "/tmp"
    context = None
    last_usage = None

    def __init__(self, cfg, session_id=None):
        self.cfg, self.session_id, self.handoff = cfg, session_id or "s1", None
        self.errors, self.asked, self.says = [], [], ""
        self.block = None  # an Event: the reply runs until it is set or stopped
        self.moves = []

    def resolved_model(self):
        return self.cfg.model

    def cached_usage(self):
        return None

    def cancel(self):
        if self.block:
            self.block.set()

    def switch_account(self, account, transcript=None):
        self.cfg.account = account
        self.moves.append(account)

    def ask(self, text, on_text=None, **_):
        self.asked.append(text)
        if self.says and on_text:
            on_text(self.says)
        if self.block:
            self.block.wait(30)
            self.block = None
            return _Turn(self.says, "cancelled")
        error = self.errors.pop(0) if self.errors else ""
        return _Turn("" if error else f"ok: {text}", error)


class _Chats(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        s = self.stack = ExitStack()
        self.addCleanup(s.close)
        self.logins: list[dict] = []
        self.models: list[tuple[str, str]] = []
        self.back = time.time() + HOUR
        self.talker = _Brain(None)
        for target, new in (
            ("vision.turnjournal.JOURNAL_DIR", self.tmp / "journals"), ("vision.server.PINNED", self.tmp / "pinned.json"),
            ("vision.server.RESTART_MARKER", self.tmp / "restart.json"), ("vision.server.warm_soon", lambda brain: None),
            ("vision.server._signed_out", lambda provider, account="": ""), ("vision.providers.settle", lambda cfg: ""),
            ("vision.brain.create_brain", lambda cfg, **kw: _Brain(cfg, kw.get("session_id"))),
            ("vision.sessions.session_history", lambda *_a, **_k: []),
            ("vision.failover.other_accounts", lambda provider, current: list(self.logins)),
            ("vision.failover.candidates", lambda cfg, current, tried=None: [m for m in self.models if m[0] not in {"opus"} and current not in (tried or ())]),
            ("vision.failover.back_at", lambda brain, error="", now=None: self.back),
            # What is said on a call is another model's to answer: never the real one here.
            ("vision.cli._turn_brain", lambda brain, _conversation, voice, _text, talk=False, **_k: self.talker if voice or talk else brain),
            ("vision.accounts.resolve", lambda provider, account: account or "main"),
            ("vision.accounts.describe", lambda provider, account: {"id": account or "main", "label": f"{account or 'me'}@example.com", "plan": "Max", "kind": "login"}),
        ):
            s.enter_context(patch(target, new))
        s.enter_context(patch.object(server.Chat, "take_checkpoint", lambda *_a: None))
        s.enter_context(patch.object(server.Chat, "STOPS_S", 0.1))
        s.enter_context(released_journals())
        self.pushed: list = []

    def hub(self, **brain):
        from vision.config import Config

        cfg = Config()
        cfg.remote.titles = False
        for name, value in brain.items():
            setattr(cfg.brain, name, value)
        hub = server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False, journal_enabled=True)
        hub.events_seen = []
        hub.post = hub.events_seen.append
        hub.push = lambda *a, **k: self.pushed.append((a, k))
        return hub

    def chat(self, hub, *errors, says=""):
        import copy

        cfg = copy.deepcopy(hub.cfg)
        brain = _Brain(cfg.brain)
        brain.errors, brain.says = list(errors), says
        return hub.open_chat(brain, cfg)

    async def until(self, true, what="it never happened", seconds=20):
        end = time.monotonic() + seconds
        while not true():
            if time.monotonic() > end:
                self.fail(what)
            await asyncio.sleep(0.005)

    async def idle(self, chat):
        await self.until(lambda: not chat.busy, "the turn did not end")

    async def answered(self, chat, pick=None) -> dict:
        """Answer the form about the limit (None: nobody does). Returns the form."""
        await self.until(lambda: chat._question is not None, "nothing was asked")
        q = chat._questions[0]
        chat.answer({q["question"]: next(o["label"] for o in q["options"] if o["label"].startswith(pick))} if pick else None)
        await self.idle(chat)
        return q

    def due(self, chat):
        chat.carry.at = time.time() - 60

    def restarted(self, hub, graceful=False):
        """Another Vision in the same place, the first one gone without a word."""
        for chat in list(hub.chats.values()):
            if chat.journal:
                chat.journal.release()
        if graceful:
            server.write_restart_marker()
        return self.hub()

    def rows(self, chat):
        return [(r["role"], r.get("text") or r.get("error") or "") for r in chat.history(50)]

    def run_async(self, coro):
        asyncio.run(asyncio.wait_for(coro, 60))


class LimitTests(_Chats):
    def test_nobody_answers_so_it_waits_for_the_reset_and_sends_the_rest_after(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            self.assertEqual(recover(ChatJournal(chat.id, self.tmp / "journals").read())["carry"]["text"], "first")  # before anyone answers
            chat.queue("second", False, False)
            q = await self.answered(chat)
            self.assertEqual([o["label"] for o in q["options"]], [f"Carry on here {carry.when(self.back)}", "Leave it"])
            self.assertEqual(q["question"], f"me@example.com is out of usage. There is more {carry.when(self.back)}. How should this chat carry on?")
            self.assertEqual(chat.brain.asked, ["first"])  # the queue isn't thrown at a spent plan
            view = chat.summary()
            self.assertEqual((view["busy"], view["queued"], view["carry_on"]), (False, ["second"], {"at": self.back, "why": "limit"}))
            self.assertIn("This chat carries on by itself", self.rows(chat)[-1][1])
            self.assertEqual(hub.busy_chats(), [])  # a restart needn't wait for it
            hub.carry_one()
            self.assertEqual(chat.brain.asked, ["first"])  # not due yet
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual(chat.brain.asked, ["first", "first", "second"])
            self.assertIsNone(chat.summary()["carry_on"])
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read())
            self.assertEqual((state["carry"], state["pending"], state["interrupted"]), (None, [], False))

        self.run_async(go())

    def test_a_reply_that_had_begun_is_taken_up_where_it_stopped(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, says="I changed two files and")
            chat.queue("fix it", False, False)
            await self.answered(chat, "Carry on here")
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertIn("so nothing is done twice", chat.brain.asked[1])
            self.assertTrue(chat.brain.asked[1].endswith("fix it\n" + carry.CLOSE))
            self.assertIn(("note", "Carrying on where it stopped."), self.rows(chat))
            start = [e for e in hub.events_seen if e["type"] == "start"][-1]
            self.assertEqual(start["note"], "Carrying on where it stopped.")

        self.run_async(go())

    def test_the_limits_own_words_are_not_a_beginning(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT + " · resets 6pm", says=LIMIT + " · resets 6pm")
            chat.queue("/review", False, False)
            await self.answered(chat)
            self.assertFalse(chat.carry.begun)

        self.run_async(go())

    def test_words_typed_into_the_form_are_not_lost(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            chat.answer({chat._questions[0]["question"]: "and use the new logo"})
            await self.idle(chat)
            self.assertEqual((chat.carry.text, chat.summary()["queued"]), ("first", ["and use the new logo"]))
            for no in ("Leave it.", "no", "Stop!"):
                self.assertEqual(failover.limit_answer({"q": no}, {"question": "q"}, {}), ("leave", "", ""))
            self.assertEqual(failover.limit_answer({"q": "no logo please"}, {"question": "q"}, {}), ("said", "", "no logo please"))

        self.run_async(go())

    def test_leave_it_hands_the_queue_back(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            chat.queue("second", False, False)
            await self.answered(chat, "Leave it")
            self.assertEqual((chat.carry, chat.summary()["queued"], chat.brain.asked), (None, [], ["first"]))
            over = [e for e in hub.events_seen if e["type"] == "done"][-1]
            self.assertEqual((over["handed_back"], over["busy"], over["error"]), (1, False, carry.NOT_SENT))  # one word, however many
            self.assertEqual([e["text"] for e in hub.events_seen if e["type"] == "start"], ["first"])
            self.assertEqual(self.rows(chat)[-2:], [("user", "second"), ("assistant", carry.NOT_SENT)])
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read())
            self.assertEqual((state["carry"], state["pending"]), (None, []))
            self.assertEqual([r.get("text") or r.get("error") for r in state["history"]][-2:], ["second", carry.NOT_SENT])

        self.run_async(go())

    def test_stop_and_cancel_call_it_off(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("/goal it works", False, False)
            await self.until(lambda: chat._question is not None)
            await hub.handle(ws, {"type": "cancel", "chat": chat.id})  # Stop, with the form open
            await self.idle(chat)
            self.assertEqual((chat.carry, chat.goal), (None, None))
            chat.queue("again", False, False)
            await self.answered(chat)
            await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": False})  # Cancel, on the strip
            self.assertIsNone(chat.carry)
            hub.carry_one()
            self.assertEqual(len(chat.brain.asked), 2)

        self.run_async(go())

    def test_go_now_from_the_app(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": True})
            await self.idle(chat)
            self.assertEqual(chat.brain.asked, ["first", "first"])
            await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": True})  # pressed twice
            self.assertFalse(chat.busy)

        self.run_async(go())

    def test_a_goal_waits_too_and_goes_on(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("/goal it works", False, False)
            await self.answered(chat)
            self.assertEqual(chat.goal.condition, "it works")
            self.assertEqual(recover(ChatJournal(chat.id, self.tmp / "journals").read())["goal"]["condition"], "it works")
            self.due(chat)
            with patch("vision.oneshot.one_shot", return_value='{"verdict": "met", "reason": "42 passed."}'):
                hub.carry_one()
                await self.idle(chat)
            self.assertIn("The goal is:\nit works", chat.brain.asked[1])
            self.assertIsNone(chat.goal)
            self.assertEqual(self.rows(chat)[-1], ("note", "Goal met: 42 passed."))

        self.run_async(go())

    def test_clearing_the_goal_leaves_nothing_to_carry_on(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("/goal it works", False, False)
            await self.answered(chat)
            self.assertEqual(chat.goal_command("/goal clear"), "Goal cleared.")
            self.assertIsNone(chat.carry)

        self.run_async(go())

    def test_a_message_sent_while_it_waits(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            was = chat.carry
            chat.queue("and this", False, False)  # still spent: it goes behind, and nobody is asked again
            await self.idle(chat)
            self.assertIs(chat.carry, was)
            self.assertEqual(chat.summary()["queued"], ["and this"])
            chat.queue("carry on", False, False)  # there is usage after all: the user has taken it on, the queue follows
            await self.idle(chat)
            self.assertIsNone(chat.carry)
            self.assertEqual(chat.brain.asked, ["first", "and this", "carry on", "and this"])

        self.run_async(go())

    def test_stopping_a_message_sent_while_it_waits_leaves_the_wait(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            chat.brain.block = threading.Event()
            chat.queue("what's up", False, False)
            await self.until(lambda: len(chat.brain.asked) == 2)
            await asyncio.to_thread(chat.cancel)
            await self.idle(chat)
            self.assertEqual(chat.carry.text, "first")

        self.run_async(go())

    def test_still_spent_asks_nobody_again_and_gives_up_in_the_end(self):
        self.back = 0

        async def go():
            hub = self.hub()
            chat = self.chat(hub, *[LIMIT] * 20)
            chat.queue("first", False, False)
            q = await self.answered(chat)
            self.assertEqual(q["options"][0]["label"], "Try again by itself")
            self.assertAlmostEqual(chat.carry.at, time.time() + carry.UNKNOWN_S[0], delta=30)
            for n in range(carry.TRIES[carry.LIMIT]):
                self.assertEqual(chat.carry.tries, n)
                self.due(chat)
                hub.carry_one()
                await self.idle(chat)
            self.assertIsNone(chat.carry)
            self.assertEqual(self.rows(chat)[-1], ("note", "Still out of usage, so this chat stopped trying. Send a message to go on."))
            self.assertEqual(len(chat.brain.asked), 1 + carry.TRIES[carry.LIMIT])

        self.run_async(go())

    def test_the_form_closes_itself_once_there_is_usage(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual(chat.brain.asked, ["first", "first"])

        self.run_async(go())

    def test_a_reset_days_away_is_only_waited_for_when_asked_to(self):
        self.back = time.time() + 60 * HOUR

        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            self.assertIsNone(chat.carry)
            chat.queue("first", False, False)
            await self.answered(chat, "Carry on here")
            self.assertEqual(chat.carry.at, self.back)

        self.run_async(go())

    def test_failover_off_waits_for_nothing_unasked(self):
        self.models = [("astra", "GPT · Astra")]

        async def go():
            hub = self.hub(failover="off")
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            q = await self.answered(chat)
            self.assertEqual([o["label"] for o in q["options"]][1:], ["Leave it"])  # and no other provider offered
            self.assertIsNone(chat.carry)

        self.run_async(go())

    def test_another_login_is_offered_and_taken_only_when_picked(self):
        self.logins = [{"id": "w1", "label": "work@example.com", "plan": "Pro", "kind": "login"},
                       {"id": "k1", "label": "API key ····4f2a", "plan": "", "kind": "key"}]

        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, says="half of it")
            chat.queue("first", False, False)
            q = await self.answered(chat, "work@")
            self.assertEqual([o["label"] for o in q["options"]][1:], ["work@example.com", "API key ····4f2a", "Leave it"])
            self.assertIn("billed by the token", q["options"][2]["description"])
            self.assertEqual((chat.brain.moves, chat.carry), (["w1"], None))
            self.assertIn("moved this chat to another", chat.brain.asked[1])
            left = self.chat(hub, LIMIT)
            left.queue("first", False, False)
            await self.answered(left)
            self.assertEqual(left.brain.moves, [])  # nobody answered: it stays, and waits

        self.run_async(go())

    def test_another_provider_by_form_or_by_the_users_own_list(self):
        self.models = [("astra", "GPT · Astra")]

        async def switch(chat, model, effort, during_turn=False):
            chat.moved_to = model
            chat.cfg.brain.model = model
            return True

        async def go():
            with patch.object(server.Chat, "switch_model", switch):
                hub = self.hub()
                chat = self.chat(hub, LIMIT)
                chat.queue("first", False, False)
                await self.answered(chat, "GPT")
                self.assertEqual((chat.moved_to, chat.brain.asked, chat.carry), ("astra", ["first", "first"], None))
                for c in list(hub.chats.values()):
                    hub.close_chat(c)
                hub = self.hub(failover=["codex"])
                chat = self.chat(hub, LIMIT, LIMIT)
                chat.queue("first", False, False)
                await self.answered(chat)  # moved unasked; that one spent too, it isn't tried twice and the form comes
                self.assertEqual((chat.moved_to, len(chat.brain.asked)), ("astra", 2))
                self.assertIn(("note", "me@example.com is out of usage. Carrying on with GPT · Astra."), self.rows(chat))
                self.assertIsNotNone(chat.carry)

        self.run_async(go())

    def test_changing_the_login_from_the_menu_goes_on_at_once(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            await chat.switch_account("w1")
            await self.idle(chat)
            self.assertEqual((chat.brain.asked, chat.carry), (["first", "first"], None))

        self.run_async(go())

    def test_an_early_reset_wakes_the_chats_of_that_login_only(self):
        async def go():
            hub = self.hub()
            mine, other = self.chat(hub, LIMIT), self.chat(hub, LIMIT)
            other.cfg.brain.account = "w1"
            for chat in (mine, other):
                chat.queue("first", False, False)
                await self.answered(chat)
            hub.usage_back("codex")
            self.assertFalse(mine.carry.due() or other.carry.due())
            hub.usage_back("claude", "main")
            self.assertEqual((mine.carry.due(), other.carry.due()), (True, False))

        self.run_async(go())

    def test_a_scheduled_task_tells_the_phones_when_it_is_done_not_that_it_waits(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("check the build", False, False, push_title="Build")
            await self.answered(chat)
            self.assertEqual(self.pushed, [])
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual([a[:2] for a, _ in self.pushed], [("Build", "ok: check the build")])

        self.run_async(go())

    def test_several_go_on_one_at_a_time_longest_due_first(self):
        async def go():
            hub = self.hub()
            chats = [self.chat(hub, LIMIT) for _ in range(3)]
            for i, chat in enumerate(chats):
                chat.queue("first", False, False)
                await self.answered(chat)
                chat.carry.at = time.time() - 1000 + i
            for n in range(3):
                hub.carry_one()
                self.assertEqual([len(c.brain.asked) + c.busy for c in chats], [2] * (n + 1) + [1] * (2 - n))
                await self.idle(chats[n])

        self.run_async(go())

    def test_the_reply_is_over_on_the_apps_while_the_form_is_open(self):
        """Or they draw it a second time, replying for as long as the chat waits."""
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, says="half")
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            chat.queue("second", False, False)
            view = chat.summary()
            self.assertEqual((view["busy"], view["waiting"], view["user_text"], view["partial"], view["elapsed_ms"]), (False, True, "", "", 0))
            self.assertEqual((view["queued"], chat.busy), (["second"], True))
            await self.answered(chat)
            i = next(i for i, e in enumerate(hub.events_seen) if e["type"] == "done")
            self.assertFalse(hub.events_seen[i]["busy"])
            self.assertEqual([e for e in hub.events_seen[i:] if e.get("busy") or e.get("user_text")], [])

        self.run_async(go())

    def test_with_a_queue_the_reply_still_counts_as_ended(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            self.assertEqual([e["busy"] for e in hub.events_seen if e["type"] == "done"], [False])
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual([e["busy"] for e in hub.events_seen if e["type"] == "done"], [False, False])
            self.assertEqual((chat.summary()["queued"], len(chat.brain.asked)), (["second"], 2))

        self.run_async(go())

    def test_trying_again_while_it_waits_sends_it_once(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, *[LIMIT] * 5)
            chat.queue("deploy it", False, False)
            await self.answered(chat)
            for text, title in (("deploy it", ""), ("deploy it", ""), ("check the build", "Build"), ("check the build", "Build")):
                chat.queue(text, False, False, push_title=title)
                await self.idle(chat)
            self.assertEqual(chat.summary()["queued"], ["check the build"])
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual(chat.brain.asked[5:], ["deploy it", "check the build"])
            self.assertEqual(len(self.pushed), 1)

        self.run_async(go())

    def test_one_that_did_something_before_it_joined_the_wait(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            chat.brain.says = "I sent the mails and"
            chat.queue("send the mails", False, False)
            await self.idle(chat)
            self.assertEqual(chat.summary()["queued"], ["send the mails"])  # the words, not the wrapping
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read(), requeue=True)
            self.assertIn("already done", state["pending"][0])
            self.assertTrue(chat.unqueue("send the mails"))
            self.assertEqual(chat.summary()["queued"], [])
            self.assertEqual(recover(ChatJournal(chat.id, self.tmp / "journals").read(), requeue=True)["pending"], [])

        self.run_async(go())

    def test_what_was_sent_meanwhile_keeps_its_order(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            chat.queue("x", False, False)
            chat.queue("y", False, False)
            await self.idle(chat)
            self.assertEqual(chat.brain.asked, ["first", "x"])  # the plan is spent: y isn't thrown at it too
            self.assertEqual(chat.summary()["queued"], ["x", "y"])
            self.assertEqual(recover(ChatJournal(chat.id, self.tmp / "journals").read(), requeue=True)["pending"], ["x", "y"])

        self.run_async(go())

    def test_what_is_sent_behind_a_stopped_message_or_a_compaction_runs(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            chat.brain.block = threading.Event()
            chat.queue("a", False, False)
            await self.until(lambda: len(chat.brain.asked) == 2)
            chat.queue("b", False, False)
            chat.brain.errors = [LIMIT]
            await asyncio.to_thread(chat.cancel)
            await self.idle(chat)
            self.assertEqual((chat.brain.asked, chat.summary()["queued"]), (["first", "a", "b"], ["second", "b"]))
            self.assertEqual(chat.start_compact(), "")
            chat.queue("is it done?", False, False)
            await self.until(lambda: "is it done?" in chat.brain.asked)
            await self.idle(chat)

        self.run_async(go())

    def test_calling_it_off_leaves_the_reply_under_way_whole(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            chat.brain.says, chat.brain.block = "half", threading.Event()
            chat.queue("what's up", False, False)
            await self.until(lambda: chat.partial)
            del hub.events_seen[:]
            await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": False})
            self.assertEqual((chat.carry, chat.summary()["queued"], chat.busy), (None, [], True))
            self.assertEqual([e for e in hub.events_seen if e["type"] in ("start", "done")], [])
            chat.brain.says = "half and half"
            chat.brain.block.set()
            await self.idle(chat)
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read())
            for rows in (chat.history(50), state["history"]):
                self.assertEqual([r.get("text") or r.get("error") for r in rows if r["role"] != "note"][-4:], ["second", carry.NOT_SENT, "what's up", "half and half"])

        self.run_async(go())

    def test_waiting_that_was_picked_holds_where_nobody_would_wait_unasked(self):
        async def go(pick, **cfg):
            hub, ws = self.hub(**cfg), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT, LIMIT, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat, pick)
            await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": True})
            await self.idle(chat)
            self.assertIn("Still out of usage. This chat", self.rows(chat)[-1][1])
            self.assertIsNotNone(chat.carry)  # what it says is what it does
            self.assertEqual((chat.brain.asked, chat.summary()["queued"]), (["first", "first"], ["second"]))

        self.back = time.time() + 60 * HOUR
        self.run_async(go("Carry on here"))
        self.back = 0
        self.run_async(go("Try again", failover="off"))

    def test_a_later_reset_than_the_one_picked_asks_again(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat, "Carry on here")
            self.back = time.time() + 60 * HOUR  # the week is spent now, not the five hours
            self.due(chat)
            hub.carry_one()
            await self.answered(chat)
            self.assertIsNone(chat.carry)

        self.run_async(go())

    def test_where_it_doesnt_wait_the_queue_is_handed_back(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, *[LIMIT] * 3)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            self.assertEqual((chat.brain.asked, chat.carry, chat.summary()["queued"]), (["first"], None, []))
            self.assertEqual(self.rows(chat)[-1][1], carry.NO_USAGE)

        self.back = time.time() + 60 * HOUR
        self.run_async(go())

    def test_a_window_used_up_after_hours_of_work_is_no_failed_try(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, *[LIMIT] * 20, says="a lot")
            chat.queue("port it", False, False)
            await self.answered(chat)
            for _ in range(carry.TRIES[carry.LIMIT] + 3):
                chat.brain.block, errors = None, chat.brain.errors
                ask = _Brain.ask

                def long(self, *a, **k):
                    chat._started -= 4.5 * HOUR
                    return ask(self, *a, **k)

                with patch.object(_Brain, "ask", long):
                    self.due(chat)
                    hub.carry_one()
                    await self.idle(chat)
                self.assertEqual(chat.carry.tries, 0)
            self.assertIn("Out of usage. This chat carries on", self.rows(chat)[-1][1])

        self.run_async(go())

    def test_said_on_a_call_is_answered_now(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.conversation.ask = lambda text, **k: _Turn("it is four")
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            with patch("vision.cli._turn_brain", lambda brain, talk_to, voice, text, talk=False, **_k: talk_to if voice or talk else brain):
                chat.queue("what time is it", False, True)
                await self.idle(chat)
            self.assertEqual(self.rows(chat)[-1], ("assistant", "it is four"))
            self.assertEqual((chat.carry.text, chat.summary()["queued"]), ("first", []))

        self.run_async(go())

    def test_stop_in_the_moment_before_the_form(self):
        async def go(close=False):
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            held, asked = threading.Event(), threading.Event()

            def slow(*_a, **_k):
                asked.set()
                held.wait(20)
                return []

            with patch("vision.failover.candidates", slow):
                chat.queue("first", False, False)
                await self.until(asked.is_set)
                await hub.handle(ws, {"type": "close" if close else "cancel", "chat": chat.id})
                held.set()
                await self.idle(chat)
            self.assertIsNone(chat._question)
            self.assertEqual([e for e in hub.events_seen if e["type"] == "question"], [])
            if not close:
                self.assertIsNone(chat.carry)

        self.run_async(go())
        self.run_async(go(close=True))
        self.assertEqual(self.hub().chats, {})  # the closed one stays closed

    def test_a_goal_cleared_under_the_reply_promises_nothing(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.brain.block = threading.Event()
            was = _Brain.ask

            def ask(brain, text, **k):
                brain.asked.append(text)
                brain.block.wait(20)
                return _Turn("", LIMIT)

            with patch.object(_Brain, "ask", ask):
                chat.queue("/goal it works", False, False)
                await self.until(lambda: chat.brain.asked)
                chat.goal_command("/goal clear")
                chat.brain.block.set()
                await self.idle(chat)
            self.assertIs(_Brain.ask, was)
            self.assertEqual((chat.carry, [e for e in hub.events_seen if e["type"] == "question"]), (None, []))

        self.run_async(go())

    def test_the_users_own_message_is_sent_again_with_a_goal_under_way(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("rename the button", False, False)
            await self.answered(chat)
            chat.queue("/goal it works", False, False)
            await self.idle(chat)
            self.assertEqual((chat.goal.condition, chat.summary()["queued"]), ("it works", []))
            self.due(chat)
            answers = ['{"verdict": "not_met", "reason": "2 fail."}', '{"verdict": "met", "reason": "ok."}']
            with patch("vision.oneshot.one_shot", side_effect=lambda *_a, **_k: answers.pop(0)):
                hub.carry_one()
                await self.idle(chat)
            self.assertEqual(chat.brain.asked[2], "rename the button")
            self.assertIn("The goal is:\nit works", chat.brain.asked[3])
            self.assertEqual((len(chat.brain.asked), chat.goal), (4, None))

        self.run_async(go())

    def test_stopping_a_compaction_leaves_the_wait_and_the_goal(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("/goal it works", False, False)
            await self.answered(chat)
            chat.brain.block = threading.Event()
            chat.start_compact()
            await self.until(lambda: len(chat.brain.asked) == 2)
            await hub.handle(ws, {"type": "cancel", "chat": chat.id})
            await self.idle(chat)
            self.assertEqual((chat.goal.condition, chat.carry.text), ("it works", "/goal it works"))

        self.run_async(go())

    def test_nothing_falls_due_into_a_switch(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            held, asked = threading.Event(), threading.Event()

            def probe(*_a):
                asked.set()
                held.wait(20)
                return "not set up here"

            with patch("vision.providers.unavailable_reason", probe):
                switch = asyncio.create_task(chat.switch_model("astra", None))
                await self.until(asked.is_set)
                self.due(chat)
                hub.carry_one()
                self.assertEqual((chat.busy, len(chat.brain.asked)), (True, 1))
                held.set()
                await switch
            self.assertEqual((chat.busy, chat.carry.text), (False, "first"))

        self.run_async(go())

    def test_a_pick_from_the_menu_answers_the_form(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._asking_limit)
            await hub.handle(ws, {"type": "account", "chat": chat.id, "account": "w1"})
            await self.idle(chat)
            self.assertEqual((chat.brain.moves, chat.brain.asked, chat.carry), (["w1"], ["first", "first"], None))
            ws.send_json.assert_not_called()

        self.run_async(go())

    def test_a_restart_doesnt_wait_for_the_form(self):
        async def go():
            hub = self.hub()
            hub.exec_restart = Mock()
            chat = self.chat(hub, LIMIT)
            chat.brain.says, chat.brain.block = "", None
            held = threading.Event()
            with patch("vision.failover.candidates", lambda *_a, **_k: held.wait(20) and []):
                chat.queue("first", False, False)
                await self.until(lambda: chat.carry is not None)
                self.assertEqual((hub.request_restart("test"), hub.restarting), (1, False))
                held.set()
                await self.until(lambda: hub.restarting)
            chat.answer(None)
            await self.idle(chat)

        self.run_async(go())

    def test_a_login_that_is_removed_starts_nothing(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            await chat.switch_account("w1", picked=False)
            self.assertEqual((chat.busy, chat.brain.asked, chat.carry.text), (False, ["first"], "first"))

        self.run_async(go())

    def test_the_users_list_is_gone_through_afresh_after_a_reply(self):
        async def switch(chat, model, effort, during_turn=False):
            chat.moves = [*getattr(chat, "moves", []), model]
            chat.brain.provider = "codex" if model == "astra" else "claude"
            return True

        async def go():
            hub = self.hub(failover=["claude", "codex"])
            chat = self.chat(hub, LIMIT, "", LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.idle(chat)
            self.assertEqual((chat.moves, chat.brain.asked), (["astra", "sonnet"], ["first", "first", "second", "second"]))

        both = {"claude": [("astra", "GPT")], "codex": [("sonnet", "Sonnet")]}
        back = {"astra": "codex", "sonnet": "claude"}
        with patch.object(server.Chat, "switch_model", switch), \
                patch("vision.failover.candidates", lambda cfg, current, tried=None: [m for m in both[current] if back[m[0]] not in (tried or ())]):
            self.run_async(go())

    def test_send_now_on_a_message_that_waits(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            await hub.handle(ws, {"type": "steer", "chat": chat.id, "text": "second"})
            await self.idle(chat)
            self.assertEqual((chat.brain.asked, chat.summary()["queued"]), (["first", "second"], []))
            ws.send_json.assert_not_called()

        self.run_async(go())

    def test_a_first_turns_session_is_kept_when_it_had_begun(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT, says="an hour of work")
            chat.brain.session_id = None  # as Codex leaves it when the turn failed
            chat.queue("first", False, False)
            await self.answered(chat)
            self.assertEqual(chat.brain.session_id, "s1")

        self.run_async(go())

    def test_opened_in_a_terminal_it_says_what_is_off(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            owner = Mock(provider="claude", session_id="s1", id="t1", pid=1)
            hub.links[1] = owner
            hub.dedupe()
            self.assertNotIn(chat.id, hub.chats)
            self.assertIn("won't", owner.remind.call_args[0][0])
            self.assertIn("- second", owner.remind.call_args[0][0])

        self.run_async(go())


    def test_a_pick_with_words_beside_it_is_both(self):
        self.logins = [{"id": "w1", "label": "work@example.com", "plan": "Max", "kind": "login"}]

        async def go(said):
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            chat.answer({chat._questions[0]["question"]: said})
            await self.idle(chat)
            return chat

        async def both():
            chat = await go("work@example.com, and run the tests after")
            self.assertEqual((chat.brain.moves, chat.brain.asked), (["w1"], ["first", "first", "and run the tests after"]))
            chat = await go("Leave it, I'll do it myself")
            self.assertEqual((chat.carry, chat.brain.asked, chat.summary()["queued"]), (None, ["first"], []))
            self.assertIn(("user", "I'll do it myself"), self.rows(chat))  # said to be unsent, not dropped

        self.run_async(both())

    def test_called_off_while_it_moves_to_another_login_nothing_is_sent(self):
        self.logins = [{"id": "w1", "label": "work@example.com", "plan": "Max", "kind": "login"}]

        async def go(frame, listed):
            hub, ws = self.hub(**({"failover": ["codex"]} if listed else {})), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            moving, held = asyncio.Event(), asyncio.Event()

            async def switch(*_a, **_k):
                moving.set()
                await held.wait()
                return True

            chat.switch_account = chat.switch_model = switch
            chat.queue("first", False, False)
            if not listed:
                await self.until(lambda: chat._question is not None)
                chat.queue("second", False, False)
                chat.answer({chat._questions[0]["question"]: "work@example.com"})
            await asyncio.wait_for(moving.wait(), 20)
            hub.events_seen.clear()
            await hub.handle(ws, {**frame, "chat": chat.id})
            held.set()
            await self.idle(chat)
            self.assertEqual(chat.brain.asked, ["first"], (frame, listed))
            if frame["type"] == "close":
                self.assertNotIn("chat", [e["type"] for e in hub.events_seen])  # nor is it back in anyone's list
                return
            self.assertIsNone(chat.carry)
            if not listed:
                self.assertIn(("assistant", carry.NOT_SENT), self.rows(chat))

        for listed in (False, True):
            self.models = [("astra", "GPT · Astra")] if listed else []
            for frame in ({"type": "close"}, {"type": "cancel"}, {"type": "carry_on", "now": False}):
                self.run_async(go(frame, listed))

    def test_cancelled_on_the_strip_before_the_form_is_up(self):
        async def go(again):
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT, LIMIT)
            if again:
                chat.queue("first", False, False)
                await self.answered(chat)
                self.due(chat)
            hub.events_seen.clear()
            held, asked = threading.Event(), threading.Event()
            with patch("vision.failover.candidates", lambda *_a, **_k: asked.set() or held.wait(20) and []):
                if again:
                    hub.carry_one()
                else:
                    chat.queue("first", False, False)
                await self.until(asked.is_set)
                await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": False})
                held.set()
                await self.idle(chat)
            self.assertEqual((chat.carry, [e for e in hub.events_seen if e["type"] == "question"]), (None, []))
            self.assertNotIn("Still out of usage", str(self.rows(chat)))

        self.run_async(go(False))
        self.run_async(go(True))

    def test_cancelled_from_another_app_the_form_closes(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            await hub.handle(ws, {"type": "carry_on", "chat": chat.id, "now": False})
            await self.idle(chat)
            self.assertEqual((chat.carry, chat.brain.asked), (None, ["first"]))

        self.run_async(go())

    def test_clearing_the_goal_under_the_form(self):
        self.logins = [{"id": "w1", "label": "work@example.com", "plan": "Max", "kind": "login"}]

        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("/goal it works", False, False)
            await self.until(lambda: chat._question is not None)
            chat.goal_command("/goal clear")
            await self.idle(chat)  # with nothing left to go on with, it asks no more
            self.assertEqual((chat.carry, chat.brain.asked), (None, chat.brain.asked[:1]))

            chat = self.chat(hub, LIMIT)
            chat.queue("/goal it works", False, False)
            await self.until(lambda: chat._question is not None)
            chat.queue("second", False, False)
            chat.goal_command("/goal clear")
            await self.answered(chat, "work@example.com")
            self.assertEqual((chat.brain.moves, chat.brain.asked[1:], chat.carry), (["w1"], ["second"], None))

        self.run_async(go())

    def test_a_goal_set_in_a_waiting_chat_ends_when_its_turn_is_stopped_or_fails(self):
        async def go(stop):
            hub = self.hub()
            chat = self.chat(hub, LIMIT, *([] if stop else ["API Error: 500"]))
            chat.queue("first", False, False)
            await self.answered(chat)
            if stop:
                chat.brain.block = threading.Event()
            chat.queue("/goal it works", False, False)
            if stop:
                await self.until(lambda: len(chat.brain.asked) == 2)
                await asyncio.to_thread(chat.cancel)
            await self.idle(chat)
            self.assertEqual((chat.goal, chat.carry.text), (None, "first"))
            self.assertIn(("note", "Goal stopped." if stop else "Goal stopped: the last reply failed."), self.rows(chat))

        self.run_async(go(True))
        self.run_async(go(False))

    def test_an_answer_from_another_model_isnt_the_plan_being_back(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("port the app", False, False)
            chat.queue("then the docs", False, False)
            await self.answered(chat)
            other = _Brain(chat.brain.cfg)
            with patch("vision.cli._turn_brain", lambda *_a, **_k: other):
                chat.queue("/weather Paris", False, False)
                await self.idle(chat)
            self.assertEqual((other.asked, chat.brain.asked), (["/weather Paris"], ["port the app"]))
            self.assertEqual((chat.carry.text, chat.summary()["queued"]), ("port the app", ["then the docs"]))

        self.run_async(go())

    def test_a_done_says_whether_more_follows(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("/goal it works", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            hub.events_seen.clear()
            other = _Brain(chat.brain.cfg)
            with patch("vision.cli._turn_brain", lambda *_a, **_k: other):
                chat.queue("what's the time", False, True)
                await self.idle(chat)
            self.assertEqual([e["busy"] for e in hub.events_seen if e["type"] == "done"], [False])  # no goal's check comes while it waits
            hub.events_seen.clear()
            with patch("vision.oneshot.one_shot", return_value='{"verdict": "met", "reason": "ok."}'):
                chat.queue("carry on", False, False)
                await self.idle(chat)
            self.assertEqual(chat.brain.asked[1:], ["carry on", "second"])
            self.assertEqual([e["busy"] for e in hub.events_seen if e["type"] == "done"], [True, True, False])

        self.run_async(go())

    def test_a_scheduled_task_that_is_given_up_on_tells_the_phones(self):
        async def go(pick):
            self.pushed.clear()
            hub = self.hub(failover="off")
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            chat.queue("[Scheduled: Backup] back it up", False, False, push_title="Backup")
            await self.answered(chat, pick)
            return [a[:2] for a, _ in self.pushed]

        async def both():
            self.assertEqual(await go(None), [("Backup", carry.NO_USAGE)])
            self.assertEqual(await go("Leave it"), [])  # called off by hand: no news

        self.run_async(both())

    def test_what_is_refused_while_the_form_is_open_says_why(self):
        async def go():
            hub, ws = self.hub(), Mock(send_json=AsyncMock())
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._asking_limit)
            self.assertEqual((chat.summary()["busy"], chat.summary()["deciding"]), (False, True))
            await hub.handle(ws, {"type": "mode", "chat": chat.id, "mode": "plan"})
            self.assertIn("out of usage", ws.send_json.call_args[0][0]["text"])
            await self.answered(chat)
            self.assertFalse(chat.summary()["deciding"])

        self.run_async(go())

    def test_what_was_sent_into_the_reply_goes_with_it(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)

            def ask(brain, text, on_text=None, **_):
                brain.asked.append(text)
                if len(brain.asked) > 1:
                    return _Turn("ok")
                on_text("Looking")
                chat._steer_landed("keep the photos")
                return _Turn("", LIMIT)

            with patch.object(_Brain, "ask", ask):
                chat.queue("clean up the old folders", False, False)
                await self.answered(chat)
                self.due(chat)
                hub.carry_one()
                await self.idle(chat)
            self.assertIn("clean up the old folders\n\nkeep the photos", chat.brain.asked[1])

        self.run_async(go())


class RestartTests(_Chats):
    def test_a_wait_outlives_a_restart_with_its_queue_and_goal(self):
        for graceful in (True, False):
            async def before():
                hub = self.hub()
                chat = self.chat(hub, LIMIT)
                chat.queue("/goal it works", False, False)
                await self.until(lambda: chat._question is not None)
                chat.queue("then this", False, False)
                await self.answered(chat)
                return hub, chat.id

            async def after(hub, cid):
                chat = hub.chats[cid]
                self.assertEqual((chat.carry.at, chat.summary()["queued"], chat.goal.condition), (self.back, ["then this"], "it works"))
                self.assertEqual(hub._resume, [])  # nothing goes out early
                self.assertNotIn("Queued when Vision stopped", str(self.rows(chat)))
                self.due(chat)
                hub.carry_one()
                with patch("vision.oneshot.one_shot", return_value='{"verdict": "met", "reason": "ok."}'):
                    await self.idle(chat)
                self.assertIn("The goal is:\nit works", chat.brain.asked[0])
                self.assertEqual(chat.brain.asked[1], "then this")

            hub, cid = asyncio.run(before())
            self.run_async(after(self.restarted(hub, graceful), cid))

    async def _cut_off(self, hub, text="fix it", says="I changed", **turn):
        """A chat whose reply is running when Vision goes."""
        chat = self.chat(hub, says=says)
        chat.brain.block = threading.Event()
        self.addCleanup(chat.brain.block.set)
        chat.queue(text, False, **{"voice": False, **turn})
        await self.until(lambda: chat.brain.asked and (not says or chat.partial))
        return chat

    def crash(self, **turn):
        """Vision dies under a reply. Returns the next Vision and the chat in it."""
        async def before():
            hub = self.hub()
            chat = await self._cut_off(hub, **turn)
            for c in list(hub.chats.values()):
                c.journal.release()
            journal = chat.journal
            journal.append = lambda *a, **k: None  # the dead process writes nothing more
            chat.brain.block.set()
            await self.idle(chat)
            return chat.id

        cid = asyncio.run(before())
        hub = self.hub()
        return hub, hub.chats[cid]

    def test_a_reply_vision_died_under_is_picked_up(self):
        hub, chat = self.crash()
        self.assertEqual((chat.carry.why, chat.carry.begun, chat.carry.tries), ("stopped", True, 0))
        self.assertAlmostEqual(chat.carry.at, time.time() + carry.PICK_UP_S, delta=20)
        self.assertEqual(chat.brain.session_id, "s1")

        async def go():
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertIn("stopped, and has started again", chat.brain.asked[0])
            self.assertTrue(chat.brain.asked[0].endswith("fix it\n" + carry.CLOSE))
            self.assertEqual([t for _, t in self.rows(chat)][-2:], ["Vision is back, so it carries on where it stopped.", "ok: " + chat.brain.asked[0]])

        self.run_async(go())

    def test_stopped_again_before_it_went_on_changes_nothing(self):
        hub, chat = self.crash()
        rows, waiting = self.rows(chat), chat.carry
        hub = self.restarted(hub)
        again = hub.chats[chat.id]
        self.assertEqual((self.rows(again), again.carry), (rows, waiting))

    def test_what_was_queued_behind_it_follows(self):
        async def before():
            hub = self.hub()
            chat = await self._cut_off(hub)
            chat.queue("then this", False, False)
            for c in list(hub.chats.values()):
                c.journal.release()
            chat.journal.append = lambda *a, **k: None
            chat.closed = True
            chat.brain.block.set()
            await self.idle(chat)
            return chat.id

        cid = asyncio.run(before())
        hub = self.hub()
        chat = hub.chats[cid]
        self.assertEqual(chat.summary()["queued"], ["then this"])

        async def go():
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual((len(chat.brain.asked), chat.brain.asked[1]), (2, "then this"))

        self.run_async(go())

    def test_one_that_keeps_taking_vision_down_is_left_alone(self):
        records = [{"event": "chat", "at": 1.0}]
        now = time.time()

        def cut(at, worked=0.0, **start):
            records.extend([{"event": "start", "at": at, "text": "fix it", "voice": False, **start}, {"event": "delta", "at": at + worked, "text": "x"}])

        def again(at, worked=0.0):
            kept, over = server.taken_up(recover(records), False)
            self.assertEqual(over, "")
            records.append({"event": "carry", "at": at, "carry": kept.saved(), "cut": True, "queue": []})
            cut(at + 0.1, worked, carried=True)
            return kept

        cut(now)
        self.assertEqual([again(now + n + 1).tries for n in range(carry.TRIES[carry.STOPPED])], [0, 1])
        kept, over = server.taken_up(recover(records), False)
        self.assertIsNone(kept)
        self.assertIn("each time it was picked up", over)
        records.append({"event": "carry", "at": now + 9, "carry": None, "cut": True})
        self.assertEqual(server.taken_up(recover(records), False), (None, ""))  # said once
        # One that had worked on for a good while before it was cut off again did get somewhere, but not for ever.
        del records[1:]
        cut(now)
        self.assertEqual([again(now + n + 1, carry.SETTLED_S + 60).tries for n in range(carry.PICKED)], [0] * carry.PICKED)
        self.assertIn("each time it was picked up", server.taken_up(recover(records), False)[1])
        # A message of the user's own, sent after that wait was called off, starts from nothing.
        records[-2:] = [{"event": "carry", "at": now, "carry": None, "queue": []}]
        cut(now + 20)
        self.assertEqual((again(now + 21).tries, recover(records)["carried"]["picked"]), (0, 0))

    def test_what_is_not_picked_up(self):
        now = time.time()

        def state(at, **start):
            return recover([{"event": "chat", "at": 1.0}, {"event": "start", "at": at, "text": "x", "voice": False, **start}, {"event": "goal", "at": now, "goal": None}])

        self.assertIsNotNone(server.taken_up(state(now - 60), False)[0])
        self.assertEqual(server.taken_up(state(now - 25 * HOUR), False), (None, ""))  # days old, whatever was touched since
        self.assertEqual(server.taken_up(state(now - 60, voice=True), False), (None, ""))  # said on a call
        self.assertEqual(server.taken_up(state(now - 60, voice=None), False), (None, ""))  # cut off under a Vision that didn't do this
        self.assertEqual(server.taken_up(state(now - 60), True), (None, ""))  # a planned restart cuts nothing off
        late = [{"event": "chat", "at": 1.0}, {"event": "carry", "at": 2.0, "carry": carry.Carry(at=now - 30 * HOUR, text="x").saved()}]
        kept, over = server.taken_up(recover(late), False)
        self.assertIsNone(kept)
        self.assertIn("but Vision was off", over)

    def test_one_given_up_on_shows_as_it_used_to_and_says_so_once(self):
        hub, chat = self.crash()
        cid = chat.id
        chat._waiting.append(("lost one", ""))
        chat.set_carry(carry.Carry(at=time.time() - 30 * HOUR, text="fix it"))
        hub = self.restarted(hub)
        chat = hub.chats[cid]
        self.assertIsNone(chat.carry)
        self.assertIn("but Vision was off", self.rows(chat)[-1][1])
        self.assertIn("Queued when Vision stopped. Send this again to run it.", [t for _, t in self.rows(chat)])
        hub = self.restarted(hub)
        self.assertNotIn("but Vision was off", str(self.rows(hub.chats[cid])))

    def test_vision_stopped_in_its_window_picks_up_too(self):
        async def before():
            hub = self.hub()
            hub.voice_setup = Mock()
            chat = await self._cut_off(hub, text="/goal it works")
            chat.queue("then this", False, False)
            waiting = self.chat(hub, LIMIT)
            waiting.queue("first", False, False)
            await self.answered(waiting)
            await asyncio.to_thread(hub.cancel)
            await self.idle(chat)
            return hub, chat.id, waiting.id

        hub, cid, other = asyncio.run(before())
        hub = self.restarted(hub)
        chat = hub.chats[cid]
        self.assertEqual((chat.carry.why, chat.goal.condition, chat.summary()["queued"]), ("stopped", "it works", ["then this"]))
        self.assertEqual(hub.chats[other].carry.why, "limit")  # one that waited is still waiting

    def test_a_closed_chat_stays_closed(self):
        async def go():
            hub = self.hub()
            asking, replying = self.chat(hub, LIMIT), self.chat(hub)
            asking.queue("first", False, False)
            await self.until(lambda: asking._question is not None)
            replying.brain.block = threading.Event()
            replying.queue("second", False, False)
            await self.until(lambda: replying.brain.asked)
            for chat in (asking, replying):
                await hub.close_from_app(chat)
                chat.journal.append("answered", questions=[], answers=None)  # what it was in the middle of still writes its line
                await self.idle(chat)
            return hub, {asking.id, replying.id}

        hub, ids = asyncio.run(go())
        self.assertFalse(ids & set(self.restarted(hub).chats))

    def test_stopped_by_the_user_it_stays_stopped(self):
        """However Vision goes before the reply has ended."""
        async def before(crash):
            hub = self.hub()
            hub.voice_setup = Mock()
            chat = await self._cut_off(hub, text="delete the old backups")
            ending = threading.Event()
            chat.brain.cancel = lambda: None  # a process takes a moment to end
            await asyncio.to_thread(chat.cancel)
            if crash:
                chat.journal.release()
                chat.journal.append = lambda *a, **k: None
            else:
                await asyncio.to_thread(hub.cancel)
            chat.brain.block.set()
            ending.set()
            await self.idle(chat)
            return hub, chat.id

        for crash in (True, False):
            hub, cid = asyncio.run(before(crash))
            self.assertIsNone(self.restarted(hub).chats[cid].carry)

    def test_a_goal_being_checked_goes_on(self):
        async def before():
            hub = self.hub()
            hub.voice_setup = Mock()
            chat = self.chat(hub)
            held, asked = threading.Event(), threading.Event()

            def check(*_a, **_k):
                asked.set()
                held.wait(20)
                return '{"verdict": "met", "reason": "ok."}'

            with patch("vision.oneshot.one_shot", check):
                chat.queue("/goal it works", False, False)
                await self.until(asked.is_set)
                for c in list(hub.chats.values()):
                    c.journal.release()
                chat.journal.append = lambda *a, **k: None
                held.set()
                await self.idle(chat)
            return hub, chat.id

        hub, cid = asyncio.run(before())
        chat = self.restarted(hub).chats[cid]
        self.assertEqual((chat.goal.condition, chat.carry.why), ("it works", "stopped"))
        self.assertIn("The goal is:\nit works", chat.carry.turn(chat.goal))

    def test_a_message_cut_off_in_a_waiting_chat_outlives_any_number_of_restarts(self):
        async def before():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            chat.brain.says, chat.brain.block = "sent the mail to", threading.Event()
            self.addCleanup(chat.brain.block.set)
            chat.queue("mail bob", False, False)
            await self.until(lambda: chat.partial)
            chat.journal.release()
            chat.journal.append = lambda *a, **k: None
            chat.brain.block.set()
            await self.idle(chat)
            return hub, chat.id

        hub, cid = asyncio.run(before())
        for graceful in (False, True, False):
            hub = self.restarted(hub, graceful)
            chat = hub.chats[cid]
            self.assertEqual((chat.carry.text, chat.summary()["queued"]), ("first", ["mail bob", "second"]))
        self.assertIn("already done", chat._waiting[0][0])  # and it isn't mailed twice
        self.assertEqual(str(self.rows(chat)).count("sent the mail to"), 1)

    def test_a_message_on_its_way_into_the_cut_off_reply_runs_once(self):
        async def before():
            hub = self.hub()
            chat = await self._cut_off(hub)
            chat.journal.append("steer_attempt", text="also mail bob")  # handed over, never taken in
            chat.journal.release()
            chat.journal.append = lambda *a, **k: None
            chat.brain.block.set()
            await self.idle(chat)
            return hub, chat.id

        async def after(hub, cid):
            chat = hub.chats[cid]
            self.assertEqual(chat.summary()["queued"], ["also mail bob"])
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            self.assertEqual(chat.brain.asked[1:], ["also mail bob"])

        hub, cid = asyncio.run(before())
        hub = self.restarted(hub)
        self.run_async(after(hub, cid))
        for graceful in (True, False):
            hub = self.restarted(hub, graceful)
            self.assertEqual((hub.chats[cid].summary()["queued"], hub._resume, hub.chats[cid].carry), ([], [], None))

    def test_the_wait_ends_with_the_turn_that_takes_it_up_not_before(self):
        """A stop between the two neither loses the message nor sends it twice."""
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            self.due(chat)
            hub.carry_one()
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read(), requeue=True)  # the turn hasn't begun
            self.assertEqual((state["carry"]["text"], state["pending"]), ("first", ["second"]))
            await self.idle(chat)
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read(), requeue=True)
            self.assertEqual((state["carry"], state["pending"]), (None, []))

        self.run_async(go())

    def test_an_early_reset_under_a_reply_keeps_the_reply(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            chat.brain.says, chat.brain.block = "the whole", threading.Event()
            chat.queue("what's up", False, False)
            await self.until(lambda: chat.partial)
            hub.usage_back("claude", "main")
            chat.journal.append("delta", text=" answer")
            chat.brain.block.set()
            await self.idle(chat)
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read())
            self.assertEqual((state["cut_off"], state["interrupted"], state["carry"]["text"]), (False, False, "first"))

        self.run_async(go())

    def test_vision_recover_still_lists_it(self):
        from vision.turnjournal import interrupted_journals

        hub, chat = self.crash()
        chat._waiting.append(("then this", ""))
        chat.set_carry(chat.carry)
        chat.journal.release()
        (cid, state), = [x for x in interrupted_journals() if x[0] == chat.id]
        self.assertEqual((state["carry"]["text"], state["pending"]), ("fix it", ["then this"]))
        self.assertEqual([r["role"] for r in state["recovery_rows"]], ["user", "assistant"])
        self.assertNotIn("Send this again", str(state["history"]))

    def _records(self, cid):
        return ChatJournal(cid, self.tmp / "journals").read()

    def stopping(self, turn, text="fix it", goal_check=None, then=None):
        """Vision is stopped while a reply runs, whose agent goes first: `turn` is what its brain makes of that."""
        async def before():
            hub = self.hub()
            hub.voice_setup = Mock()
            chat = self.chat(hub)
            going = threading.Event()

            def ask(brain, text, on_text=None, **_):
                brain.asked.append(text)
                on_text("I changed one of the")
                going.set()
                return turn

            async def stop():
                await self.until(going.is_set)
                if then:
                    chat.queue(then, False, False)
                await asyncio.sleep(0.05)
                await asyncio.to_thread(hub.cancel)

            with patch.object(_Brain, "ask", ask), patch.object(server.Chat, "STOPS_S", 5), patch("vision.oneshot.one_shot", return_value=goal_check):
                chat.queue(text, False, False)
                await stop()
                await self.idle(chat)
            self.assertEqual(len(chat.brain.asked), 1)  # nothing starts while Vision stops
            return hub, chat.id

        hub, cid = asyncio.run(before())
        return self.restarted(hub).chats[cid]

    def test_an_agent_that_goes_before_vision_does_is_cut_off_not_done(self):
        """Ctrl-C reaches both, and a service manager ends both."""
        for error in ("Claude Code ended before its reply was over (exit code 0)", "cancelled"):
            chat = self.stopping(_Turn("I changed one of the", error, cut=True), then="then run the tests")
            self.assertEqual((chat.carry.why, chat.carry.text, chat.carry.begun, chat.summary()["queued"]), ("stopped", "fix it", True, ["then run the tests"]))

    def test_a_reply_that_waited_on_its_agents_is_cut_off_too(self):
        chat = self.stopping(_Turn("The agent is porting module A", cut=True))
        self.assertEqual((chat.carry.why, chat.carry.begun), ("stopped", True))
        self.assertIsNone(self.stopping(_Turn("All done.")).carry)

    def test_a_goal_whose_check_went_with_vision_goes_on(self):
        chat = self.stopping(_Turn("Two of nine tests still fail."), text="/goal it works")
        self.assertEqual((chat.goal.condition, chat.carry.why), ("it works", "stopped"))

    def test_an_agent_that_dies_alone_is_an_error_and_the_queue_goes_on(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            turns = [_Turn("I changed", "Claude Code ended before its reply was over (exit code 1)", cut=True), _Turn("ok")]
            with patch.object(_Brain, "ask", lambda brain, text, **_: brain.asked.append(text) or turns.pop(0)):
                chat.queue("first", False, False)
                chat.queue("second", False, False)
                await self.idle(chat)
            self.assertEqual((chat.brain.asked, chat.carry), (["first", "second"], None))
            self.assertFalse(recover(self._records(chat.id))["interrupted"])

        self.run_async(go())

    def test_what_was_sent_into_a_cut_off_reply_is_in_what_goes_out(self):
        records = [{"event": "chat", "at": 1.0}, {"event": "start", "at": time.time(), "text": "clean up the old folders", "voice": False},
                   {"event": "steer_attempt", "text": "keep the photos"}, {"event": "steered", "text": "keep the photos"}]
        kept, _ = server.taken_up(recover(records, requeue=True), False)
        self.assertIn("clean up the old folders\n\nkeep the photos", kept.turn())
        # A goal's turn is gone on with by the goal's next one: they follow it, as messages of their own.
        records[1]["text"] = "/goal it works"
        state = recover([*records, {"event": "goal", "goal": goal.Goal("it works").saved()}], requeue=True)
        kept, _ = server.taken_up(state, False)
        self.assertEqual((kept.text, state["pending_turns"]), ("/goal it works", [("keep the photos", "")]))

    def test_a_goal_cleared_under_the_reply_vision_died_under(self):
        now = time.time()
        records = [{"event": "chat", "at": 1.0}, {"event": "goal", "goal": goal.Goal("it works").saved()},
                   {"event": "start", "at": now, "text": "/goal it works", "voice": False}, {"event": "goal", "goal": None}]
        self.assertEqual(server.taken_up(recover(records), False), (None, ""))
        kept, _ = server.taken_up(recover([*records, {"event": "queued", "at": now, "text": "then this"}], requeue=True), False)
        self.assertEqual((kept.text, kept.why), ("", "stopped"))

    def test_a_plan_that_ran_out_just_before_vision_went(self):
        """Whatever line of the journal was the last to be written, the message and the queue wait."""
        async def before():
            hub = self.hub()
            chat = self.chat(hub, LIMIT + " · resets 6pm", LIMIT + " · resets 6pm")
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            self.due(chat)
            hub.carry_one()
            await self.idle(chat)
            chat.journal.release()
            return self._records(chat.id)

        records = asyncio.run(before())
        first = next(i for i, r in enumerate(records) if r["event"] == "done")
        for n in range(first + 1, len(records) + 1):
            state = recover(records[:n], requeue=True)
            kept, over = server.taken_up(state, False)
            self.assertIsNotNone(kept, (n, records[n - 1]))
            self.assertEqual((kept.text, [t for t, _ in state["pending_turns"]]), ("first", ["second"]), records[n - 1])
        done = records[:first + 1]
        self.assertIsNone(server.taken_up(recover(done), False, unasked=False)[0])  # failover = "off"
        self.assertIsNone(server.taken_up(recover([*done[:-1], {**done[-1], "error": "You've hit your weekly limit, try again in 3 days"}]), False)[0])

    def test_left_alone_it_stays_so_over_a_restart(self):
        async def before():
            hub = self.hub(failover="off")
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            await self.until(lambda: chat._question is not None)
            asking = self._records(chat.id)
            await self.answered(chat, "Leave it")
            return hub, chat.id, asking

        hub, cid, asking = asyncio.run(before())
        self.assertIsNone(server.taken_up(recover(asking), False)[0])  # nobody has said to wait
        self.assertIsNone(self.restarted(hub).chats[cid].carry)

    def test_sent_as_vision_restarts_it_runs_at_once_not_with_the_wait(self):
        async def before():
            hub = self.hub()
            hub.exec_restart = Mock()
            chat = self.chat(hub, LIMIT)
            chat.queue("first", False, False)
            chat.queue("second", False, False)
            await self.answered(chat)
            hub.request_restart("test")
            self.assertTrue(hub.restarting)
            chat.queue("what time is it", False, False)
            return hub, chat.id

        async def after(hub, cid):
            chat = hub.chats[cid]
            self.assertEqual((hub._resume, chat.summary()["queued"]), ([(chat, [("what time is it", "")])], ["second"]))
            self.assertEqual(recover(self._records(cid), requeue=True)["pending"], ["second", "what time is it"])
            chat.brain.errors = [LIMIT]
            chat.resume_queued(hub._resume[0][1])
            await self.idle(chat)
            self.assertEqual((chat.brain.asked, chat.carry.text), (["what time is it"], "first"))

        hub, cid = asyncio.run(before())
        self.run_async(after(self.restarted(hub, graceful=True), cid))

    def test_words_said_on_a_call_dont_become_a_typed_message(self):
        async def before():
            hub = self.hub()
            chat = await self._cut_off(hub)
            chat.queue("then this", False, False)
            chat.queue("yes go ahead and delete it", False, True)
            chat.journal.release()
            chat.journal.append = lambda *a, **k: None
            chat.closed = True
            chat.brain.block.set()
            await self.idle(chat)
            return hub, chat.id

        hub, cid = asyncio.run(before())
        for _ in range(3):
            hub = self.restarted(hub)
            chat = hub.chats[cid]
            self.assertEqual((chat.carry.text, chat.summary()["queued"]), ("fix it", ["then this"]))
            self.assertEqual(str(self.rows(chat)).count("yes go ahead and delete it"), 1)  # listed as unsent, and stays so

    def test_the_tries_of_one_message_arent_anothers(self):
        now = time.time()
        worn = carry.Carry(at=now, why=carry.STOPPED, text="a", tries=1, picked=5).saved()
        records = [{"event": "chat", "at": 1.0}, {"event": "carry", "at": now, "carry": worn, "queue": []},
                   {"event": "start", "at": now, "text": "a", "voice": False, "carried": True}, {"event": "stop"}, {"event": "done", "error": "cancelled"},
                   {"event": "start", "at": now + 5, "text": "b", "voice": False}]
        kept, over = server.taken_up(recover(records), False)
        self.assertEqual((kept.text, kept.tries, kept.picked, over), ("b", 0, 0, ""))

    def test_what_the_user_sent_goes_before_a_goals_next_turn(self):
        async def before():
            hub = self.hub()
            chat = self.chat(hub)
            held, asked = threading.Event(), threading.Event()
            with patch("vision.oneshot.one_shot", lambda *_a, **_k: asked.set() or held.wait(20) and None):
                chat.queue("/goal it works", False, False)
                await self.until(asked.is_set)
                chat.queue("use the other folder", False, False)
                chat.journal.release()
                chat.journal.append = lambda *a, **k: None
                chat.closed = True
                held.set()
                await self.idle(chat)
            return hub, chat.id

        async def after(hub, cid):
            chat = hub.chats[cid]
            self.due(chat)
            with patch("vision.oneshot.one_shot", return_value='{"verdict": "met", "reason": "ok."}'):
                hub.carry_one()
                await self.idle(chat)
            self.assertEqual((chat.brain.asked, chat.goal), (["use the other folder"], None))

        hub, cid = asyncio.run(before())
        self.run_async(after(self.restarted(hub), cid))

    def test_the_same_words_twice_are_two_messages(self):
        async def before():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.queue("go on", False, False)
            await self.until(lambda: chat._question is not None)
            chat.queue("go on", False, False)
            await self.answered(chat)
            chat.brain.says, chat.brain.block = "going", threading.Event()
            self.due(chat)
            hub.carry_one()
            await self.until(lambda: chat.partial)
            chat.journal.release()
            chat.journal.append = lambda *a, **k: None
            chat.closed = True
            chat.brain.block.set()
            await self.idle(chat)
            return hub, chat.id

        hub, cid = asyncio.run(before())
        chat = self.restarted(hub).chats[cid]
        self.assertEqual((chat.carry.text, chat.summary()["queued"]), ("go on", ["go on"]))

    def test_a_message_listed_as_unsent_stays_listed(self):
        with patch("vision.cli._turn_brain", lambda brain, *_a, **_k: brain):
            hub, chat = self.crash(voice=True)
        chat.journal.append("queued", text="then this")
        for _ in range(3):
            hub = self.restarted(hub)
            rows = self.rows(hub.chats[chat.id])
            self.assertEqual(rows.count(("user", "then this")), 1)
            self.assertEqual(rows[rows.index(("user", "then this")) + 1][1], "Queued when Vision stopped. Send this again to run it.")
        hub = self.restarted(hub, graceful=True)
        self.assertEqual((hub._resume, hub.chats[chat.id].carry), ([], None))  # and it isn't run by surprise

    def test_a_scouts_chat_is_left_to_the_scout(self):
        hub, chat = self.crash()
        with patch.object(type(hub.projects), "by_chat", lambda _s, cid: {"id": "p1", "goal": "g", "title": "t"}):
            hub = self.restarted(hub)
        self.assertIsNone(hub.chats[chat.id].carry)


if __name__ == "__main__":
    unittest.main()
