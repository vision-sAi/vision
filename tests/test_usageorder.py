"""When usage runs out (vision/usageorder.py): the order of plans, what a chat and its agents do with it."""
import asyncio
import json
import threading
import time
import unittest
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones, and off the user's own order)
from test_carry import LIMIT, _Chats
from test_crew import _Serve, _Spent
from test_runs import LOOKED

from vision import server, usageorder
from vision.turnjournal import ChatJournal, recover

MAX = {"provider": "claude", "account": "main", "model": "opus", "effort": "", "label": "Claude · me@example.com", "plan": "Max", "bills": False}
PRO = {**MAX, "account": "w1", "label": "Claude · work@example.com", "plan": "Pro"}
KEY = {**MAX, "account": "k1", "label": "Claude · API key ····abcd", "plan": "Pay per use", "bills": True}
GPT = {"provider": "codex", "account": "main", "model": "gpt-6.3-astra", "effort": "", "label": "GPT · me@example.com", "plan": "Plus", "bills": False}


class OrderTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (patch.object(usageorder, "STORE", Path(self.dir.name) / "usage_order.json"),
                  patch.object(usageorder, "plans", lambda cfg: [dict(x) for x in (GPT, MAX, KEY, PRO)]),
                  patch("vision.accounts.resolve", lambda provider, account="": account or "main")):
            p.start()
            self.addCleanup(p.stop)

    def test_worked_out_it_stays_with_the_provider_first_and_never_bills(self):
        rows = usageorder.order(None, None, first="claude")
        self.assertEqual([(r["provider"], r["account"], r["model"]) for r in rows], [("claude", "main", "opus"), ("claude", "w1", "opus"), ("codex", "main", "gpt-6.3-astra")])
        self.assertEqual(usageorder.next_row(rows, "claude", "", set())["account"], "w1")
        self.assertEqual(usageorder.next_row(rows, "claude", "", {("claude", "w1")})["provider"], "codex")
        self.assertIsNone(usageorder.next_row(rows, "claude", "", {("claude", "w1"), ("codex", "main")}))
        self.assertEqual(usageorder.model_of(rows[1], "claude", "sonnet"), "opus")  # the model its row names, whatever the chat was on

    def test_the_users_own_list(self):
        self.assertEqual(usageorder.load(), {"on": False, "rows": None})
        usageorder.save(on=True, rows=[{"provider": "claude", "account": "k1", "model": "haiku", "effort": "low"}, {"provider": "codex", "account": "main"},
                                       {"provider": "claude", "account": "gone"}, {"provider": "claude", "account": "k1"}, "junk"])
        view = usageorder.view(None)
        self.assertEqual((view["on"], view["automatic"], view["can"], len(view["plans"])), (True, False, True, 4))
        self.assertEqual([(r["account"], r["model"], r["effort"], r["bills"]) for r in view["rows"]], [("k1", "haiku", "low", True), ("main", "gpt-6.3-astra", "", False)])
        self.assertEqual(usageorder.model_of(view["rows"][0], "claude", "opus"), "haiku")
        self.assertEqual([r["provider"] for r in usageorder.rows_for(None, "", [], "claude")], ["claude", "codex"])  # the switch is on
        self.assertEqual(usageorder.rows_for(None, "wait", [], "claude"), [])
        self.assertEqual([r["account"] for r in usageorder.rows_for(None, "custom", [{"provider": "claude", "account": "w1"}], "claude")], ["w1"])
        usageorder.save(on=False, automatic=True)
        self.assertEqual((usageorder.load(), usageorder.rows_for(None, "", [], "claude")), ({"on": False, "rows": None}, []))
        self.assertEqual(len(usageorder.rows_for(None, "default", [], "claude")), 3)  # this chat alone, with the switch off

    def test_one_plan_is_nowhere_to_go(self):
        with patch.object(usageorder, "plans", lambda cfg: [dict(MAX)]):
            self.assertEqual((usageorder.can(None), usageorder.view(None)["can"]), (False, False))


class ChatTest(_Chats):
    def setUp(self):
        super().setUp()
        self.plans = [dict(MAX), dict(PRO)]
        for target, new in (("vision.usageorder.STORE", self.tmp / "usage_order.json"), ("vision.usageorder.plans", lambda cfg: [dict(p) for p in self.plans])):
            self.stack.enter_context(patch(target, new))

    def test_with_nobody_there_it_moves_to_the_next_plan_and_sends_it_again(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub, LIMIT)
            chat.set_when_out("default")
            chat.queue("first", False, False)
            await self.until(lambda: len(chat.brain.asked) == 2 and not chat.busy)
            self.assertEqual((chat.brain.moves, chat.brain.asked, chat.carry, chat._question), (["w1"], ["first", "first"], None, None))
            self.assertIn(("note", "me@example.com is out of usage. Carrying on with Claude · work@example.com."), self.rows(chat))
            # That one runs out too: nothing is left to try, so it waits as it always did.
            chat.brain.errors = [LIMIT]
            chat.queue("second", False, False)  # (their word, but the first plan is still known to be out)
            await self.until(lambda: chat._question is not None)
            self.assertEqual(chat.brain.moves, ["w1"])
            await self.answered(chat)
        self.run_async(go())

    def test_with_someone_there_it_asks_first_and_moves_when_nobody_answers(self):
        async def go():
            hub = self.hub()
            hub.clients = {object()}
            chat = self.chat(hub, LIMIT, LIMIT)
            usageorder.save(on=True)
            with patch.object(type(chat), "OUT_ASK_S", 0.3):
                chat.queue("first", False, False)
                await self.until(lambda: chat._question is not None)
                self.assertEqual(chat.brain.moves, [])
                await self.until(lambda: chat.brain.moves == ["w1"], seconds=10)
                # Asked again on the next plan, they say to leave it: it stays where it is.
                await self.answered(chat, "Leave")
            self.assertEqual((chat.brain.moves, chat.carry), (["w1"], None))
        self.run_async(go())

    def test_the_form_says_what_happens_when_nobody_answers(self):
        async def go():
            hub = self.hub()
            hub.clients = {object()}
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            self.assertNotIn("With no answer", (await self.answered(chat, "Leave"))["question"])  # it waits: nothing to say
            chat.set_when_out("default")
            chat.queue("second", False, False)
            form = await self.answered(chat, "Leave")
            self.assertTrue(form["question"].endswith("With no answer in 90 seconds it carries on with Claude · work@example.com."), form)
            self.assertEqual(chat.brain.moves, [])
        self.run_async(go())

    def test_on_another_provider_it_runs_on_the_very_account_its_row_names(self):
        async def go():
            hub = self.hub()
            self.plans = [dict(MAX), {**GPT, "account": "work"}]
            self.stack.enter_context(patch("vision.providers.unavailable_reason", lambda *_a: ""))
            made = []
            create = server.Chat.switch_model

            async def switch(chat, model, effort, **kw):
                made.append((model, kw.get("account")))
                return await create(chat, model, effort, **kw)
            with patch.object(server.Chat, "switch_model", switch):
                chat = self.chat(hub, LIMIT)
                chat.set_when_out("default")
                chat.queue("first", False, False)
                await self.until(lambda: made and not chat.busy)
            self.assertEqual((made, chat.cfg.brain.account, chat.brain.asked, chat.brain.moves), ([("gpt-6.3-astra", "work")], "work", ["first"], []))
        self.run_async(go())

    def test_an_account_that_is_gone_is_not_swapped_for_its_providers_default(self):
        async def go():
            hub = self.hub()
            self.plans = [dict(MAX), {**GPT, "account": "gone"}]
            chat = self.chat(hub, LIMIT)
            chat.set_when_out("default")
            # Signed out of between the order being read and the move: the default, maybe a key, would be next in line.
            with patch("vision.accounts.resolve", lambda provider, account="": "k1" if account == "gone" else account or "main"):
                chat.queue("first", False, False)
                await self.until(lambda: not chat.busy)
            self.assertEqual((chat.brain.provider, chat.cfg.brain.model, chat.brain.asked), ("claude", hub.cfg.brain.model, ["first"]))
            self.assertIsNotNone(chat.carry)  # it waits for the reset
        self.run_async(go())

    def test_waiting_comes_before_the_configs_own_list(self):
        async def go():
            self.models = [("gpt-6.3-astra", "GPT")]
            hub = self.hub(failover=["codex"])
            chat = self.chat(hub, LIMIT)
            chat.set_when_out("wait")
            chat.queue("first", False, False)
            await self.answered(chat)
            self.assertEqual((chat.cfg.brain.model, chat.brain.asked), (hub.cfg.brain.model, ["first"]))
            self.assertIsNotNone(chat.carry)
        self.run_async(go())

    def test_a_chat_already_waiting_goes_on_once_it_is_told_to_use_another(self):
        async def go():
            hub = self.hub()
            hub.clients = {object()}
            quiet, told, picked = (self.chat(hub, LIMIT) for _ in range(3))
            for chat, answer in ((quiet, None), (told, "Carry on here"), (picked, "Carry on here")):
                chat.queue("first", False, False)
                await self.answered(chat, answer)
                self.assertIsNotNone(chat.carry)
            usageorder.save(on=True)
            hub._plans_out.clear()
            hub.use_other_plans()
            await self.until(lambda: len(quiet.brain.asked) == 2 and not quiet.busy and not hub._moving)
            self.assertEqual((quiet.brain.moves, quiet.carry), (["w1"], None))
            self.assertEqual(picked.brain.moves, [])  # the wait was picked for it, and the switch is for every chat
            told.set_when_out("default")
            await told.go_elsewhere(asked=True)
            await self.until(lambda: len(told.brain.asked) == 2 and not told.busy)
            self.assertEqual((told.brain.moves, told.carry), (["w1"], None))
        self.run_async(go())

    def test_an_order_of_its_own_counts_from_the_next_try(self):
        async def go():
            hub = self.hub()
            hub.clients = {object()}
            chat = self.chat(hub, LIMIT, LIMIT)
            chat.queue("first", False, False)
            await self.answered(chat)
            chat.set_when_out("custom", [{"provider": "claude", "account": "w1"}])
            self.assertEqual(chat.brain.moves, [])
            self.due(chat)
            chat.carry_on()
            await self.until(lambda: len(chat.brain.asked) == 3 and not chat.busy)
            self.assertEqual((chat.brain.moves, chat.carry), (["w1"], None))
        self.run_async(go())

    def test_a_chat_that_waits_and_what_it_keeps_over_a_restart(self):
        async def go():
            hub = self.hub()
            usageorder.save(on=True)
            chat = self.chat(hub, LIMIT)
            chat.set_when_out("wait")
            chat.queue("first", False, False)
            await self.answered(chat)
            self.assertEqual(chat.brain.moves, [])
            chat.set_when_out("custom", [{"provider": "claude", "account": "w1", "model": "haiku", "effort": "low"}, "junk"])
            self.assertEqual(chat.summary()["when_out"], {"mode": "custom", "rows": [{"provider": "claude", "account": "w1", "model": "haiku", "effort": "low"}]})
            state = recover(ChatJournal(chat.id, self.tmp / "journals").read())
            self.assertEqual(state["when_out"], chat.summary()["when_out"])
            back = self.restarted(hub).chats[chat.id]
            self.assertEqual((back.when_out, back.out_rows), ("custom", chat.out_rows))
        self.run_async(go())


class AgentTest(_Serve):
    def test_an_agent_goes_on_with_its_chats_next_plan(self):
        async def go():
            self.back = time.time() + 500
            plans = [dict(MAX), dict(PRO)]
            with patch("vision.usageorder.STORE", self.tmp / "usage_order.json"), patch("vision.usageorder.plans", lambda cfg: [dict(p) for p in plans]):
                hub = self.hub()
                chat = self.chat(hub)
                chat.set_when_out("default")
                self.workers = [_Spent(wrote=500)]
                t = hub.crews.start(chat, {"task": "Look", "title": "Look", "edits": False})
                await self.back_in(chat)
                done = hub.crews.find(chat, t["id"])
                self.assertEqual((done["account"], done["tried"], len(self.built)), ("w1", [["claude", "main"]], 2))
                self.assertIn("“Look” finished", chat.brain.asked[0])
                # A chat that waits has its agents wait.
                chat.set_when_out("wait")
                self.workers = [_Spent(LOOKED, wrote=500)]
                t = hub.crews.start(chat, {"task": "Wait", "title": "Wait", "edits": False})
                await self.until(lambda: hub.crews.find(chat, t["id"]).get("retry_at"))
                hub.crews.stop(chat, t["id"])
        self.run_async(go())


class HttpTest(unittest.TestCase):
    def test_settings_read_and_change_it(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace

        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as d, patch.object(usageorder, "STORE", Path(d) / "u.json"), \
                patch.object(usageorder, "plans", lambda cfg: [dict(MAX), dict(PRO), dict(KEY)]):
            posted = []
            turned_on = []
            hub = SimpleNamespace(authorized=lambda t: t == "t", log=lambda _: None, post=posted.append, cfg=None, use_other_plans=lambda: turned_on.append(1))
            self.enterContext(patch("vision.providers.model_tabs", lambda cfg, **kw: []))
            tc = TestClient(server.create_app(hub), headers={"Authorization": "Bearer t"})
            view = tc.get("/usage_order").json()
            self.assertEqual((view["on"], view["automatic"], view["can"], [r["account"] for r in view["rows"]]), (False, True, True, ["main", "w1"]))
            view = tc.post("/usage_order", json={"on": True, "rows": [{"provider": "claude", "account": "w1", "model": "sonnet"}, {"provider": "claude", "account": "k1"}]}).json()
            self.assertEqual((view["on"], view["automatic"], [(r["account"], r["bills"]) for r in view["rows"]]), (True, False, [("w1", False), ("k1", True)]))
            self.assertEqual((posted[-1]["type"], posted[-1]["on"]), ("usage_order", True))
            self.assertTrue(tc.post("/usage_order", json={"automatic": True}).json()["automatic"])
            self.assertEqual(json.loads((Path(d) / "u.json").read_text()), {"on": True, "rows": None})
            self.assertEqual(turned_on, [1])  # when it was turned on, not at every change after


if __name__ == "__main__":
    unittest.main()
