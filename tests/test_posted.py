"""Keeping the user posted (vision/posted.py): what a job says at a turning point, how it gets into Conductor's chat, how much
of it the user wants, and the card under the reply that started the job."""

from __future__ import annotations

import threading
import time
import tomllib
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_conductor import FAILED, _Conducts
from test_runs import ASKS, DONE, FakeWorker

from vision import posted, server
from vision.brain import Turn
from vision.conductor import NOTE
from vision.config import DEFAULT_CONFIG, ConductorConfig
from vision.sessions import format_transcript


class WordsTests(unittest.TestCase):
    def test_an_update_is_told_from_the_rest(self):
        said = "The parser is done.\n\nUpdate: Found the cause: the login expires too early.\nNext I'm writing the fix."
        self.assertEqual(posted.split(said), (["Found the cause: the login expires too early."], "The parser is done.\n\nNext I'm writing the fix."))
        for line in ("**Update:** The tests pass.", "**Update: The tests pass.**", "- update : The tests pass.", "> Update: The tests pass."):
            self.assertEqual(posted.split(line)[0], ["The tests pass."], line)
        for line in ("I'll update: nothing", "Update the docs: first the guide", "Update:", "updated: yes", '{"summary": "Update: x"}'):
            self.assertEqual(posted.split(line), ([], line), line)
        self.assertEqual(posted.plain("Update: The tests pass.\nNow the docs."), "The tests pass.\nNow the docs.")

    def test_a_record_keeps_the_newest_each_once(self):
        t: dict = {}
        for i in range(posted.KEPT + 5):
            t["updates"] = posted.kept(t, [f"Step {i}", f"Step {i}"])
        self.assertEqual((len(t["updates"]), t["updates"][-1]["text"]), (posted.KEPT, f"Step {posted.KEPT + 4}"))
        ats = [u["at"] for u in t["updates"]]
        self.assertEqual(ats, sorted(set(ats)))

    def test_those_in_a_row_are_one_row(self):
        rows = [{"role": "user", "text": "Fix it"}, {"role": "assistant", "text": "On it."}]
        for text in ("One", "Two"):
            posted.add(rows, {"place": "Website", "title": "Menu", "text": text})
        self.assertEqual([r["role"] for r in rows], ["user", "assistant", "note"])
        self.assertEqual((rows[2]["text"], len(rows[2]["updates"])), ("Website, Menu: One\nWebsite, Menu: Two", 2))
        rows.append({"role": "note", "text": "Something else"})
        posted.add(rows, {"place": "", "title": "Menu", "text": "Three"})
        self.assertEqual((len(rows), rows[-1]["text"]), (5, "Menu: Three"))
        self.assertEqual(format_transcript(rows), "User: Fix it\n\nVision: On it.\n\nVision: Something else")  # not its model's words

    def test_how_much_in_words(self):
        for word, level in (("everything", "all"), ("Turning points", "points"), ("end", "end"), ("quiet", "end")):
            self.assertEqual(posted.level_of(word), level)
        self.assertRaises(ValueError, posted.level_of, "sometimes")
        self.assertEqual(posted.level_of("sometimes", "points"), "points")
        self.assertEqual((ConductorConfig().updates, tomllib.loads(DEFAULT_CONFIG)["conductor"]["updates"]), ("points", "points"))
        self.assertEqual([posted.minutes(s) for s in (4, 61, 14 * 60, 3600, 2 * 3600 + 300)], ["1 minute", "1 minute", "14 minutes", "1 hour", "2 hours 5 min"])


class _Says(FakeWorker):
    """Says each of `words` ahead of a call of its own, as `go` is set for it, then returns its result."""

    def __init__(self, *words, result=DONE, session="w1"):
        super().__init__(result, session=session)
        self.words, self.go, self.said = list(words), threading.Semaphore(0), 0

    def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
        self.on_session(self.session)
        while self.words:
            self.go.acquire(timeout=5)
            if self.cancelled.is_set():
                self.cancelled.clear()
                return Turn(is_error=True, error="cancelled", session_id=self.session)
            on_text(self.words.pop(0))
            self.said += 1
            on_tool(SimpleNamespace(id=f"c{self.said}", name="Bash", detail="pytest -q"))
        self.go.acquire(timeout=5)
        return super().ask(prompt, on_question, on_tool, on_text)


class _Posts(_Conducts):
    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch("vision.posted.STEP_GAP_S", 0.0))
        self.taken: dict[str, int] = {}  # agent → how many of its calls have been looked at, and what was due for them posted
        saw = posted.Posted.saw

        def seen(own, t):
            saw(own, t)
            self.taken[t["id"]] = len(t.get("calls") or [])
        self.stack.enter_context(patch.object(posted.Posted, "saw", seen))

    async def begin(self, hub, *words, result=DONE, title="Menu", reply="On it."):
        """The user asks, and Conductor starts a job on the website whose agent says `words`."""
        worker, chat, n = _Says(*words, result=result), hub.conductor.chat, len(hub.conductor.chat.brain.asked)
        self.workers.append(worker)

        def hand_on(text):
            worker.job = self.job(hub, self.site, title, "Fix the menu on phones")
            return reply
        chat.brain.does = [hand_on]
        chat.queue("Fix the menu on the website", False, False)
        await self.turns(hub, n + 1)
        return worker

    async def says(self, hub, worker):
        """Its next words are out, and have been taken in."""
        n = worker.said
        worker.go.release()
        await self.until(lambda: worker.said > n and self.taken.get(worker.job["id"], 0) >= worker.said)


class PostedTests(_Posts):
    def rows(self, hub):
        return [(u["kind"], u["text"]) for r in hub.conductor.chat.history(200) for u in r.get("updates") or []]

    def told_as(self, hub):
        return [e for e in hub.events_seen if e["type"] == "note" and e.get("update")]

    def test_a_turning_point_is_a_row_in_the_chat_and_no_notification(self):
        async def go():
            hub = self.hub()
            w = await self.begin(hub, "I'm reading the menu code.", "Update: Found the cause: it closes on scroll.\nI'm changing that now.", "Update: The fix is in, running the tests.")
            for _ in range(3):
                await self.says(hub, w)
            self.assertEqual(self.rows(hub), [("point", "Found the cause: it closes on scroll."), ("point", "The fix is in, running the tests.")])
            row = hub.conductor.chat.history()[-1]
            self.assertEqual((row["role"], len(row["updates"])), ("note", 2))
            self.assertEqual(row["text"].splitlines()[0], "Website, Menu: Found the cause: it closes on scroll.")
            frames = self.told_as(hub)
            self.assertEqual([f["text"] for f in frames], row["text"].splitlines())
            self.assertEqual({k: frames[0]["update"][k] for k in ("agent", "place", "title")}, {"agent": w.job["id"], "place": "Website", "title": "Menu"})
            self.assertEqual(hub.conductor.overview()["working"][0]["line"], "I'm changing that now.")  # and its row goes on telling the step
            self.assertEqual((self.pushed, len(hub.conductor.chat.brain.asked)), ([], 1), "no phone hears of it, and no model ran for it")
            w.go.release()
            await self.turns(hub, 2)
        self.run_async(go())

    def test_they_are_there_after_a_restart_and_none_comes_twice(self):
        async def go():
            hub = self.hub()
            w = await self.begin(hub, "Update: One.", "Update: Two.")
            await self.says(hub, w)
            await self.says(hub, w)
            before = hub.conductor.chat.history(200)
            self.theirs = {w.job["id"]: (again := _Says("Update: Three."))}
            hub = await self.up_again(hub)
            self.assertEqual([(r["role"], r["text"]) for r in hub.conductor.chat.history(200)], [(r["role"], r["text"]) for r in before])
            again.job = w.job
            await self.until(lambda: self.built and hub.crews.find(hub.conductor.chat, w.job["id"])["activity"])
            await self.says(hub, again)
            await self.quiet(hub, 0.2)
            self.assertEqual([t for _, t in self.rows(hub)], ["One.", "Two.", "Three."])
            again.go.release()
            await self.turns(hub, 1)
            w.go.release(9)  # (the one of before the restart waits for it otherwise)
        self.run_async(go())

    def test_one_that_comes_during_a_reply_stands_after_it(self):
        async def go():
            hub = self.hub()
            w, chat = await self.begin(hub, "Update: One.", "Update: Two."), hub.conductor.chat
            during = []
            chat.brain.does = [lambda text: (w.go.release(), _wait(lambda: self.taken.get(w.job["id"])), during.extend(chat.history(200)), "Lima.")[-1]]
            chat.queue("What's the capital of Peru?", False, False)
            await self.turns(hub, 2)
            self.assertEqual([(r["text"], r.get("late")) for r in during][2:], [("Website, Menu: One.", True)])  # its own turn isn't there yet
            self.assertEqual([(r["text"], r.get("late")) for r in chat.history(200)][2:], [("What's the capital of Peru?", None), ("Lima.", None), ("Website, Menu: One.", None)])
            await self.says(hub, w)
            self.assertEqual(len(chat.history(200)[-1]["updates"]), 2)
            hub = await self.up_again(hub)
            self.assertEqual([r["text"] for r in hub.conductor.chat.history(200)][2:], ["What's the capital of Peru?", "Lima.", "Website, Menu: One.\nWebsite, Menu: Two."])
            w.go.release(9)
        self.run_async(go())

    def test_the_user_says_how_much(self):
        async def go():
            hub = self.hub()
            c = hub.conductor
            with patch("vision.config.save_config_value") as saved:
                self.assertEqual(c.set_updates("everything"), {"level": "all"})
                saved.assert_called_once_with("conductor", "updates", '"all"')
                self.assertEqual(c.overview()["updates"], "all")
                w = await self.begin(hub, "I'm reading the menu code.", "Update: Found it.", "Now the tests.", "Update: They pass.", "Last, the docs.")
                for _ in range(3):
                    await self.says(hub, w)
                self.assertEqual(self.rows(hub), [("step", "I'm reading the menu code."), ("point", "Found it."), ("step", "Now the tests.")])
                self.assertEqual(c.set_updates("end", w.job["id"])["title"], "Menu")  # for this one
                await self.says(hub, w)
                await self.says(hub, w)
                self.assertEqual((len(self.rows(hub)), c.overview()["updates"]), (3, "all"))
                self.assertEqual(c.set_updates("", w.job["id"])["level"], "all")  # taken back: what was passed over stays so
                await self.quiet(hub, 0.2)
                self.assertEqual(len(self.rows(hub)), 3)
                self.assertRaises(ValueError, c.set_updates, "now and then")
            w.go.release()
            await self.turns(hub, 2)
        self.run_async(go())

    def test_one_nobody_has_heard_of_for_a_while_is_told_of_less_and_less_often(self):
        async def go():
            hub = self.hub()
            w = await self.begin(hub, "I'm building the app.")
            await self.says(hub, w)
            p, aid, crew = hub.conductor.posted, w.job["id"], hub.crews.of(hub.conductor.chat)
            p.tick()
            self.assertEqual(self.rows(hub), [])

            def later(minutes):  # that much time goes by
                crew.store.update(aid, began_at=crew.store.get(aid)["began_at"] - minutes * 60)
                p._jobs[aid]["at"] -= minutes * 60
                p.tick()
                return [t for _, t in self.rows(hub)]
            self.assertEqual(later(11), ["Still at it after 11 minutes: I'm building the app."])
            self.assertEqual(len(later(11)), 2)  # nothing new since
            self.assertEqual(len(later(11)), 2)
            self.assertEqual(later(11)[-1], "Still at it after 44 minutes: I'm building the app.")
            hub.conductor.book.keep_job(aid, updates="end")
            self.assertEqual(len(later(300)), 3)
            w.go.release()
            await self.turns(hub, 2)
        self.run_async(go())

    def test_a_plan_that_runs_out_and_is_back(self):
        async def go():
            hub = self.hub()
            w = await self.begin(hub, "I'm reading.")
            await self.says(hub, w)
            t = {**hub.crews.find(hub.conductor.chat, w.job["id"]), "retry_at": time.time() + 3600, "queued": True}
            hub.conductor.posted.saw(t)
            hub.conductor.posted.saw(t)
            hub.conductor.posted.saw({**t, "retry_at": 0, "queued": False})
            (kind, out), (_, back) = self.rows(hub)
            self.assertEqual(kind, "wait")
            self.assertTrue(out.startswith("Out of usage, goes on "), out)
            self.assertIn("has usage again", back)
            w.go.release()
            await self.turns(hub, 2)
        self.run_async(go())

    def test_its_agents_are_told_to_and_those_of_other_chats_arent(self):
        async def go():
            hub = self.hub()
            w = await self.begin(hub)
            crew = hub.crews.of(hub.conductor.chat)
            t = crew.find(w.job["id"])
            self.assertIn(posted.ASKED, crew._note(t))
            self.assertNotIn(posted.ASKED, crew._note({**t, "may_ask": False}))
            self.assertNotIn(posted.ASKED, crew._note({**t, "provider": "grok"}))  # whose words on the way aren't kept apart from its result
            w.go.release()
            await self.turns(hub, 2)
        self.run_async(go())
        self.assertIn("vision conductor updates", NOTE)


class StartedCardTests(_Posts):
    def card(self, hub, n=0):
        """The nth card of a job where it was started, as an app gets it."""
        return [c for r in hub.conductor.chat.history(200) for c in r.get("cards") or [] if c.get("started")][n]

    def test_it_is_live_until_conductor_has_looked_at_the_work(self):
        async def go():
            hub = self.hub()
            w, chat = await self.begin(hub, "I'm reading the menu code."), hub.conductor.chat
            done = [e for e in hub.events_seen if e["type"] == "done"][-1]
            self.assertEqual([(c["agent"], c["state"], c["settled"]) for c in done["cards"]], [(w.job["id"], "working", "")])
            await self.says(hub, w)
            c = self.card(hub)
            self.assertEqual((c["line"], c["settled"], c["title"], c["place"]), ("I'm reading the menu code.", "", "Menu", "Website"))
            self.assertGreater(c["since"], time.time() - 30)
            seen = []
            chat.brain.does = [lambda text: (seen.append(self.card(hub)), "The menu stays open now.")[1]]
            w.go.release()
            await self.turns(hub, 2)
            self.assertEqual((seen[0]["line"], seen[0]["settled"]), ("Finished. Conductor is checking it.", ""))
            self.assertEqual(self.card(hub)["settled"], "Finished after 1 minute")
            report = chat.history(200)[-1]["cards"]
            self.assertEqual([(c["state"], c["settled"], "started" in c) for c in report], [("merge", "", False)])
            hub = await self.up_again(hub)
            self.assertEqual(self.card(hub)["settled"], "Finished after 1 minute")
        self.run_async(go())

    def test_one_sent_back_has_a_card_of_its_own(self):
        async def go():
            hub = self.hub()
            w, chat = await self.begin(hub, result=DONE), hub.conductor.chat
            w.script.append(hold := threading.Event())
            w.script.append(FAILED)

            def send_back(text):
                hub.crews.tell(chat, w.job["id"], "The tests are missing.", by_chat=True)
                return "It goes back for the tests."
            chat.brain.does = [send_back, lambda text: "It can't be built."]
            w.go.release(3)
            await self.turns(hub, 2)
            self.assertEqual((self.card(hub, 0)["settled"], self.card(hub, 1)["settled"]), ("Finished after 1 minute", ""))
            hold.set()
            await self.turns(hub, 3)
            self.assertEqual(self.card(hub, 1)["settled"], "Couldn't finish after 1 minute")
        self.run_async(go())

    def test_what_the_user_stops_or_closes(self):
        async def go():
            hub = self.hub()
            w = await self.begin(hub, "I'm reading.", "More.")
            await self.says(hub, w)
            hub.crews.stop(hub.conductor.chat, w.job["id"])
            w.go.release(3)
            await self.until(lambda: hub.crews.find(hub.conductor.chat, w.job["id"])["state"] != "working")
            self.assertEqual(self.card(hub)["settled"], "Stopped after 1 minute")
            w = await self.begin(hub, result=ASKS, title="Other")
            w.go.release(2)
            await self.turns(hub, 3)
            self.assertEqual(self.card(hub, 1)["settled"], "Came back with a question after 1 minute")
        self.run_async(go())


class HttpTests(_Conducts):
    def test_an_app_sets_it_and_another_chats_model_doesnt(self):
        from fastapi.testclient import TestClient

        for p in (patch("vision.link.LIVE_DIR", self.tmp / "live"), patch.object(server.Hub, "warm_up", lambda self: None), patch("vision.config.save_config_value")):
            self.stack.enter_context(p)
        with TestClient(server.create_app(self.hub()), headers={"Authorization": "Bearer tok"}) as app:
            self.assertEqual(app.get("/conductor").json()["updates"], "points")
            self.assertEqual(app.post("/conductor/updates", json={"level": "end"}).json(), {"level": "end"})
            self.assertEqual(app.get("/conductor").json()["updates"], "end")
            self.assertEqual(app.post("/conductor/updates", json={"level": "loud"}).status_code, 409)
            self.assertEqual(app.post("/conductor/updates", json={"level": "all", "job": "nope"}).status_code, 404)
            self.assertEqual(app.post("/conductor/updates", json={"level": "all", "by": "another"}).status_code, 409)


def _wait(until, seconds=5):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
