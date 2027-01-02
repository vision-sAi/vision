"""Conductor (vision/conductor.py): the one chat that is always there. Its notebook on disk, what its model is given, who may
merge, what the phones hear, and all of that over a Vision that is taken down at any point."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_carry import LIMIT, _Brain, _Turn
from test_conversation import FakeModel
from test_crew import _Agents, _Serve, git, make_repo
from test_runs import ASKS, DONE, LOOKED, FakeWorker
from typer.testing import CliRunner

from vision import carry, conductor, folderprompt, goal, scheduled, server
from vision.cli import _turn_brain as TURN_BRAIN
from vision.conductor import BLOCK_CHARS, CLOSE, NAME, NOTE, OPEN, Notebook
from vision.config import DEFAULT_CONFIG, BrainConfig, Config
from vision.projects import strip_status, unwrap_turn
from vision.scheduled import Schedule
from vision.turnjournal import ChatJournal, in_use
from vision.watchers import Watches

FAILED = dict(status="failed", summary="The build needs a key.", changes=[], checks=[], findings=[], question=None)


class _Books(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(os.path.realpath(self._tmp.name))
        self.folder = self.tmp / "conductor"
        self.book = Notebook(self.folder)

    def again(self) -> Notebook:
        return Notebook(self.folder)

    def project(self, name: str, readme: str = "") -> Path:
        folder = self.tmp / name
        (folder / ".git").mkdir(parents=True)
        if readme:
            (folder / "README.md").write_text(readme, encoding="utf-8")
        return folder


class PlaceTests(_Books):
    def test_a_project_is_found_by_any_of_its_names(self):
        site = self.project("website", "# Website\n\n![logo](x.png)\n[![ci](a)](b)\n\nThe public site, and its blog. Built with care.\n")
        app = self.project("recipes-app", "Recipes\n=======\n- a list first\n\nKeeps recipes and shopping lists.")
        self.book.add_place(str(site)), self.book.add_place(str(app), also=["the cookbook"])
        rows = {p["name"]: p for p in self.book["places"]}
        self.assertEqual((rows["Website"]["about"], rows["Recipes app"]["about"]), ("The public site, and its blog.", "Keeps recipes and shopping lists."))
        for asked in ("recipes app", "Recipes-App", "RecipesApp", "cookbook", "the cookbook", "recipe", "recipies app", "shopping lists", str(app)):
            self.assertEqual([p["name"] for p in self.again().find_places(asked)], ["Recipes app"], asked)
        self.assertEqual(self.book.find_places("billing"), [])
        self.assertEqual(len(self.book.find_places("")), 2)

    def test_what_somebody_said_of_one_stays(self):
        notes = self.project("notes", "# Notes\nPlain notes.")
        self.book.add_place(str(notes), by_hand=False, used=100)
        self.book.add_place(str(notes), name="Journal", about="Where I write.", also=["diary"])
        p = self.book.add_place(str(notes), by_hand=False, used=time.time() + 50)
        self.assertEqual((p["name"], p["about"], sorted(p["also"])), ("Journal", "Where I write.", ["Notes", "diary"]))  # still found by what it was called
        self.assertEqual(len(self.book["places"]), 1)
        self.book.add_place(str(notes), also=["Diary", "log"])
        self.assertEqual(self.book.place(str(notes / "deep" / "in"))["also"], ["Notes", "Diary", "log"])

    def test_one_put_aside_isnt_found_again_by_itself(self):
        notes = self.project("notes")
        self.book.add_place(str(notes), by_hand=False)
        self.book.forget_place("Notes")
        self.assertEqual(self.book.add_place(str(notes), by_hand=False), {})
        self.assertEqual(self.again()["places"], [])
        self.book.add_place(str(notes))
        self.assertEqual(len(self.book["places"]), 1)
        with self.assertRaises(KeyError):
            self.book.forget_place("website")
        with self.assertRaises(ValueError):
            self.book.add_place(str(self.tmp / "gone"))

    def test_two_folders_of_one_name_say_which(self):
        for parent in ("work", "home"):
            self.book.add_place(str(self.project(f"{parent}/site")))
        self.assertEqual([p["name"] for p in self.book["places"]], ["Site", "Site (home)"])

    def test_names_in_any_alphabet(self):
        self.book.add_place(str(self.project("Рецепты")))
        self.book.add_place(str(self.project("日記")))
        self.assertEqual([p["name"] for p in self.book.find_places("рецепты")], ["Рецепты"])
        self.assertEqual([p["name"] for p in self.book.find_places("日記")], ["日記"])

    def test_the_innermost_project_and_a_copys_own_repository(self):
        outer, inner = self.project("mono"), self.project("mono/packages/site")
        self.book.add_place(str(outer)), self.book.add_place(str(inner))
        self.assertEqual(self.book.place(str(inner / "src"))["name"], "Site")
        self.assertEqual(self.book.place(str(outer / "packages"))["name"], "Mono")
        self.assertIsNone(self.book.place(str(self.tmp / "monolith")))
        repo = make_repo(self.tmp / "real")
        git(repo, "worktree", "add", "-q", "-b", "side", str(self.tmp / "copy"))
        self.assertEqual(conductor.git_root(str(self.tmp / "copy")), str(repo))
        self.assertEqual((conductor.git_root(str(repo / "src")), conductor.git_root(str(self.tmp))), (str(repo), ""))

    def test_folders_that_say_nothing_about_the_projects(self):
        with patch("os.path.expanduser", lambda p: p.replace("~", str(self.tmp / "me"))), patch("tempfile.gettempdir", lambda: str(self.tmp / "t")):
            for folder, passed in (("me", True), ("", True), ("me/.cache/x", True), ("t/x", True), ("me/code/site", False), ("srv/site", False)):
                self.assertEqual(conductor.passed_over(str(self.tmp / folder)), passed, folder)

    def test_a_look_beside_the_known_folders_is_bounded(self):
        self.book.add_place(str(self.project("website")))
        self.project("budget"), self.project("budget-old"), self.project(".budget")
        found = conductor.beside(self.book["places"], "budget")
        self.assertEqual([Path(f).name for f in found], ["budget", "budget-old"])
        self.assertEqual(conductor.beside(self.book["places"], "taxes"), [])
        with patch.object(conductor, "LOOK_S", -1):
            self.assertEqual(conductor.beside(self.book["places"], "budget"), [])


class NotebookTests(_Books):
    def test_decisions_are_kept_once_and_forgotten(self):
        self.book.add_place(str(self.project("website")))
        d = self.book.decide("Dates are written\nout in full", "web site")
        self.assertEqual((d["text"], d["place"]), ("Dates are written out in full", "Website"))
        self.assertEqual(self.book.decide("dates are written out in full.", "website")["id"], d["id"])
        self.assertEqual(len(self.again()["decisions"]), 1)
        self.book.forget(d["id"].upper())
        self.assertEqual(self.again()["decisions"], [])
        self.assertRaises(KeyError, self.book.forget, d["id"])
        self.assertRaises(ValueError, self.book.decide, "  ")

    def test_a_question_is_asked_once_and_settled_once(self):
        q, new = self.book.ask("Blue or green?", [{"label": "Blue", "detail": "calm"}, "Green", {"label": "blue"}, {"label": ""}])
        self.assertTrue(new)
        self.assertEqual(q["options"], [{"label": "Blue", "detail": "calm"}, {"label": "Green", "detail": ""}])
        self.assertEqual(self.book.ask("Blue, or green?"), (q, False))
        self.assertEqual(self.again().question(q["id"])["state"], "open")
        self.again().settle(q["id"], "answered", "Blue", owed="> Blue or green?\nBlue")
        book = self.again()
        self.assertEqual(book.question(q["id"])["owed"], "> Blue or green?\nBlue")
        with self.assertRaisesRegex(ValueError, "already settled: Blue"):
            book.settle(q["id"], "answered", "Green")
        self.assertRaises(KeyError, book.settle, "q0000", "answered", "x")
        self.assertTrue(book.ask("Blue or green?")[1])  # the earlier one is over: this is a new question

    def test_the_same_words_about_two_jobs_are_two_questions(self):
        one, _ = self.book.ask("Which database?", job="aaaaaa", place="Website")
        two, new = self.book.ask("Which database?", job="bbbbbb", place="Recipes")
        self.assertEqual((new, two["job"], one["id"] == two["id"]), (True, "bbbbbb", False))
        self.assertEqual(self.book.ask("which database", job="aaaaaa"), (one, False))
        loose, _ = self.book.ask("Ship it?")
        again, new = self.book.ask("Ship it?", job="aaaaaa")  # said again, now with the job it is about
        self.assertEqual((again["id"], again["job"], new), (loose["id"], "aaaaaa", False))

    def test_a_damaged_file_costs_the_last_change_at_most(self):
        with self.book.changing() as data:
            data["chat"] = "abcdef123456"
        self.book.decide("first"), self.book.decide("second")
        path = self.folder / "notebook.json"
        path.write_text(path.read_text(encoding="utf-8")[:60], encoding="utf-8")  # cut off
        book = self.again()
        self.assertEqual([d["text"] for d in book["decisions"]], ["first"])
        self.assertIn("went back to the one before it", book.trouble)
        self.assertTrue((self.folder / "notebook.broken.json").exists())  # kept for a look by hand
        book.decide("third")
        self.assertEqual([d["text"] for d in self.again()["decisions"]], ["first", "third"])
        for name in ("notebook.json", "notebook.old.json"):
            (self.folder / name).write_bytes(b"\x00\xff not json")
        book = self.again()
        self.assertEqual((book["chat"], book["decisions"]), ("abcdef123456", []))  # the chat is still found

    def test_whatever_is_in_the_file_the_code_gets_what_it_reaches_for(self):
        self.folder.mkdir()
        for text in ("[]", "null", "{}", '{"chat": 3}'):
            (self.folder / "notebook.json").write_text(text, encoding="utf-8")
            self.assertEqual(self.again()["places"], [])
        (self.folder / "notebook.json").write_text(json.dumps({
            "chat": "ab12cd34ef56", "places": [{"id": "x"}, 5, {"id": "a", "name": "A", "path": "/a"}], "jobs": {"j1": {"id": "j1"}, "j2": 4}, "decisions": "no",
            "questions": [{"id": "q1", "text": "?", "state": "open"}, {"id": "q2"}], "later": [1, "job:x"], "more": 1}), encoding="utf-8")
        book = self.again()
        self.assertEqual([p["id"] for p in book["places"]], ["a"])
        self.assertEqual((list(book["jobs"]), book["decisions"], [q["id"] for q in book["questions"]], book["later"]), (["j1"], [], ["q1"], {"job:x": 0}))

    def test_a_write_that_fails_changes_nothing(self):
        self.book.decide("first")
        with patch("vision.conductor.os.replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.book.decide("second")
        self.assertEqual([d["text"] for d in self.book["decisions"]], ["first"])
        self.assertEqual([d["text"] for d in self.again()["decisions"]], ["first"])
        self.assertEqual([p.name for p in self.folder.iterdir() if p.suffix == ".tmp"], [])

    def test_two_at_once_lose_nothing(self):
        threads = [threading.Thread(target=lambda n=n: [self.book.decide(f"{n} and {i}") for i in range(8)]) for n in range(6)]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual(len(self.again()["decisions"]), 48)

    def test_old_jobs_go_and_open_ones_stay(self):
        with patch.object(conductor, "JOBS_KEPT", 10), patch.object(self.book, "save"):
            self.book.keep_job("open", state="working", over=False)
            self.book.keep_job("owed", state="done", over=True, owed="1:1", ended=1)
            for n in range(30):
                self.book.keep_job(f"j{n}", state="done", over=True, ended=n + 2)
        jobs = self.book["jobs"]
        self.assertLessEqual(len(jobs), 11)
        self.assertTrue({"open", "owed", "j29"} <= set(jobs))
        self.assertNotIn("j0", jobs)

    def test_whose_turn_it_is(self):
        for text, own in (("fix it", True), (scheduled.turn({"title": "News", "prompt": "What is new?"}), False), ("/compact", True), ("", False), (carry.Carry(0, text="fix it", begun=True).turn(), True),
                          (conductor._report("Agent “Fix” finished", [{"agent": "a"}], []), False), (goal.next_prompt(goal.Goal("tests pass"), "2 fail."), False),
                          (carry.Carry(0, text=conductor._report("Agent “Fix” finished", [{"agent": "a"}], []), begun=True).turn(), False)):
            self.assertEqual(conductor.users_own(text), own, text)


class _Mind(_Brain):
    """Conductor's model: each reply is the next of `does`, a function of the message it got (what it does in its shell, and
    the reply it gives); "ok" when there is none."""

    made: list = []
    workdir = gettempdir()  # one that is there on Windows too, or the chat says it has gone

    def __init__(self, cfg, session_id=None):
        super().__init__(cfg, session_id)
        self.session_id = session_id  # none before its first turn, as with a real one
        self.does, self.unattended, self.on_question = [], False, None
        _Mind.made.append(self)

    def ask(self, text, on_text=None, on_question=None, **_):
        self.asked.append(text)
        self.on_question, self.session_id = on_question, self.session_id or "s1"
        if self.block:
            self.block.wait(30)
            self.block = None
            return _Turn("", "cancelled")
        if self.errors and (error := self.errors.pop(0)):
            return _Turn("", error)
        self.handoff = None  # delivered with this turn
        said = self.does.pop(0)(text) if self.does else "ok"
        return said if isinstance(said, _Turn) else _Turn(said)

    def new_session(self):
        self.session_id = None


class _Conducts(_Serve):
    """A Vision with Conductor, fake agents and a fake model."""

    def setUp(self):
        super().setUp()
        self.site, self.app = make_repo(self.tmp / "code" / "website"), make_repo(self.tmp / "code" / "recipes")
        self.logs: list[str] = []
        self.configs: list[BrainConfig] = []  # what each agent was started on
        self.theirs, self.making = {}, threading.Lock()  # agent id → its worker, where several start at once
        s = self.stack
        _Mind.made = []
        for target, new in (("vision.conductor.FOLDER", self.tmp / "conductor"), ("vision.brain.create_brain", lambda cfg, **kw: _Mind(cfg, kw.get("session_id"))),
                            ("vision.conductor.passed_over", lambda folder: False), ("vision.conductor.POST_S", 0.02)):
            s.enter_context(patch(target, new))
        s.callback(_Agents._join)

    def hub(self, on=True, **brain):
        cfg = Config()
        cfg.remote.titles, cfg.brain.workdir = False, str(self.work)
        for name, value in brain.items():
            setattr(cfg.brain, name, value)
        with patch("vision.scheduled.Schedule.__init__.__defaults__", (self.tmp / "scheduled.json",)), \
                patch("vision.watchers.Watches.__init__.__defaults__", (self.tmp / "watches.json",)):
            hub = server.Hub(cfg, _Mind(cfg.brain), "tok", log=self.logs.append, follow_defaults=False, open_initial=False, journal_enabled=True, conductor=on)
        self.assertIsInstance(hub.schedule, Schedule), self.assertIsInstance(hub.watches, Watches)
        hub.events_seen, post = [], hub.post
        hub.post = lambda ev: (hub.events_seen.append(ev), post(ev))
        hub.push = lambda title, body, chat="", **k: self.pushed.append((k.get("kind"), title, body))
        try:
            hub.loop = asyncio.get_running_loop()
        except RuntimeError:
            hub.loop = None
        return hub

    def _make(self, cfg, workdir, *a, **k):
        with self.making:
            self.configs.append(cfg)
            if own := self.theirs.get(Path(workdir).name):
                self.workers.insert(0, own)
            return super()._make(cfg, workdir, *a, **k)

    def told(self, kind="conductor"):
        """What the phones got from Conductor."""
        return [(title, body) for k, title, body in self.pushed if k == kind]

    def job(self, hub, folder, title="Fix", task="Fix it", **more) -> dict:
        return hub.crews.start(hub.conductor.chat, {"task": task, "title": title, "folder": str(folder), **more})

    async def turns(self, hub, n, what="the turn didn't come"):
        """Until its model has had `n` turns and is done with them."""
        chat = hub.conductor.chat
        await self.until(lambda: len(chat.brain.asked) >= n and not chat.busy and not chat._pending, what)
        await asyncio.sleep(0.01)

    async def waits_for_usage(self, chat):
        """Its plan has run out in the turn under way, and nobody picks another."""
        await self.answered(chat)
        await self.until(lambda: chat.carry is not None and not chat.busy)

    async def quiet(self, hub, seconds=0.5):
        """A while in which everything that runs by itself gets its turn."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            hub.crews.tick(), hub.conductor.tick(), hub.carry_one()
            await asyncio.sleep(0.03)
        await self.until(lambda: not hub.conductor.chat.busy)

    async def up_again(self, hub, on=True):
        """`vision serve` killed and started again: nothing of the first one runs on."""
        hub.post, hub.push, hub.loop = (lambda ev: None), (lambda *a, **k: None), None
        if hub.conductor is not None:
            hub.conductor.book.save = lambda: None
        for crew in hub.crews.all.values():
            crew.suspend()
        for chat in hub.chats.values():
            if chat.journal:
                path = chat.journal.path
                chat.journal.release()
                chat.journal = None
                await self.until(lambda path=path: not in_use(path))  # (a git that is just being started has it open for a moment)
            chat.cancel()
        again = self.hub(on)
        again.crews.restore()
        return again


class AlwaysThereTests(_Conducts):
    def test_one_is_made_and_no_model_runs_for_it(self):
        hub = self.hub()
        chat, = hub.chats.values()
        row = chat.summary()
        self.assertEqual((row["title"], row["conductor"], row["pinned"], row["busy"]), (NAME, True, True, False))
        self.assertEqual(chat.brain.asked, [])
        self.assertEqual(chat.workdir, str(self.tmp / "conductor" / "work"))
        self.assertRegex(chat.id, r"^[0-9a-f]{12}$")
        self.assertIsNone(hub.chat(None))  # an app that names no chat isn't given this one
        self.assertEqual(hub.hello()["conductor"]["chat"], chat.id)

    def test_it_is_the_same_one_whatever_was_lost(self):
        hub = self.hub()
        cid, journal = hub.conductor.chat_id, ChatJournal(hub.conductor.chat_id).path

        def restarted(lose):
            nonlocal hub
            for c in hub.chats.values():
                c.journal.release()
            lose()
            hub = self.hub()
            self.assertEqual(sum(bool(hub.conductor_of(c)) for c in hub.chats.values()), 1)
            self.assertEqual([c.title for c in hub.chats.values()], [NAME])
            return hub.conductor.chat_id

        def notebook():
            for f in (self.tmp / "conductor").glob("*"):
                f.unlink() if f.is_file() else f.rmdir()
        self.assertEqual(restarted(lambda: None), cid)
        self.assertEqual(restarted(journal.unlink), cid)      # its journal went
        self.assertEqual(restarted(notebook), cid)            # its notebook did
        self.assertEqual(restarted(lambda: journal.write_text("{broken", encoding="utf-8")), cid)
        self.assertEqual(restarted(lambda: journal.write_bytes(b"")), cid)
        self.assertNotEqual(restarted(lambda: (journal.unlink(), notebook(), [p.unlink() for p in journal.parent.glob("*")])), "")

    def test_one_closed_by_an_older_vision_is_put_aside_and_made_again(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.queue("hello", False, False)
            await self.turns(hub, 1)
            chat.journal.append("close")
            again = await self.up_again(hub)
            self.assertEqual((list(again.chats), again.conductor.chat.history(10)), ([chat.id], []))
            aside = [p for p in (self.tmp / "journals").glob("*") if p.stem.startswith(f"{chat.id}-")]
            self.assertEqual(len(aside), 1)
            self.assertIn("hello", aside[0].read_text(encoding="utf-8"))
            self.assertEqual(list((await self.up_again(again)).chats), [chat.id])  # and the old one stays shut
        self.run_async(go())

    def test_two_at_once_dont_share_it(self):
        async def go():
            hub, hold = self.hub(), threading.Event()
            cid, self.workers = hub.conductor.chat_id, [FakeWorker(hold, DONE)]
            other = self.hub()  # a second Vision on the same data
            other.crews.restore()
            self.assertIsNone(other.conductor.chat)
            self.assertIsNone(other.hello()["conductor"])
            self.assertEqual(other.chats, {})
            t = self.job(hub, self.site, "Menu")
            await self.until(lambda: self.built and self.built[0].prompts and hub.crews.of(hub.conductor.chat).find(t["id"]).get("session_id"))
            hub.conductor.book.decide("Tabs, not spaces")
            asked = hub.conductor.ask("Blue or green?")["id"]
            other.conductor._tried_open = 0
            other.conductor.tick()
            await self.until(lambda: not other.conductor._opening)
            self.assertIsNone(other.conductor.chat)  # still the first one's

            hub.post, hub.push, hub.loop = (lambda ev: None), (lambda *a, **k: None), None  # …which goes down
            hub.crews.suspend()
            hub.conductor.chat.journal.release()
            hold.set()
            self.workers = [FakeWorker(DONE)]
            other.conductor._tried_open = 0
            await self.until(lambda: (other.conductor.tick(), other.conductor.chat is not None)[1])
            self.assertEqual(other.conductor.chat.id, cid)
            self.assertEqual([r["title"] for r in other.conductor.overview()["working"]], ["Menu"])  # its agent goes on here
            await self.turns(other, 1)
            self.assertEqual(sum(t["id"] in text for text in other.conductor.chat.brain.asked), 1)
            other.conductor.book.decide("Dates day first")
            book = Notebook(self.tmp / "conductor")  # nothing of the first one's was written over
            self.assertEqual(([d["text"] for d in book["decisions"]], [q["id"] for q in book["questions"]]), (["Tabs, not spaces", "Dates day first"], [asked]))
        self.run_async(go())

    def test_what_takes_long_about_opening_it_late_isnt_done_on_the_loop(self):
        async def go():
            hub, on = self.hub(), []
            other = self.hub()
            prepare, read = other._prepare_chat, Notebook._read
            other._prepare_chat = lambda *a, **k: (on.append(threading.current_thread()), prepare(*a, **k))[1]
            path = hub.conductor.chat.journal.path
            hub.conductor.chat.journal.release()
            path.unlink()  # so a new one has to be made, for which a provider is asked
            other.conductor._tried_open = 0
            await self.until(lambda: (other.conductor.tick(), other.conductor.chat is not None)[1])
            self.assertEqual((len(on), threading.main_thread() in on), (1, False))
            self.assertIs(read, Notebook._read)
        self.run_async(go())

    def test_it_cant_be_closed_renamed_or_unpinned(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            for msg, says in (({"type": "close"}, conductor.CANT_CLOSE), ({"type": "rename", "title": "Bob"}, conductor.CANT_RENAME),
                              ({"type": "pin", "pinned": False, "on": False}, conductor.CANT_UNPIN)):
                hub.events_seen.clear()
                await hub.handle(None, {**msg, "chat": chat.id})
                await asyncio.sleep(0.05)
                self.assertIn(says, [e["text"] for e in hub.events_seen if e["type"] == "toast"], msg)
                row = next(e for e in hub.events_seen if e["type"] == "chat")  # an app that took it away gets it back
                self.assertEqual((row["chat"], row["title"], row["pinned"]), (chat.id, NAME, True))
            hub.close_chat(chat)  # whoever asks
            self.assertIn(chat.id, hub.chats)
            self.assertFalse(chat.closed)
            self.assertNotIn(chat.id, hub.pinned)
            with self.assertRaises(ValueError):
                await hub.branch_chat(chat, 0, "")
            self.assertRaises(ValueError, hub.adopt_chat, chat, {"goal": "x"})
        self.run_async(go())

    def test_turned_off_nothing_changes_and_it_is_all_there_afterwards(self):
        async def go():
            hub = self.hub(on=False)
            self.assertEqual((hub.chats, "conductor" in hub.hello(), (self.tmp / "conductor").exists()), ({}, False, False))
            chat = self.chat(hub)
            self.assertNotIn("conductor", chat.summary())
            chat.queue("hello", False, False)
            await self.idle(chat)
            self.assertEqual((chat.brain.asked, getattr(chat.brain, "unattended", False)), (["hello"], False))
            self.assertNotIn("cards", next(e for e in hub.events_seen if e["type"] == "done"))
            t = hub.crews.start(chat, {"task": "Fix", "title": "Fix"})
            await self.until(lambda: len(chat.brain.asked) == 2 and not chat.busy)
            self.assertFalse(t.get("review") or t.get("may_ask"))
            hub.crews.merge(chat, t["id"], by_chat=True)  # a chat's model still merges its own

            hub = await self.up_again(hub)
            hub.conductor.chat.queue("remember me", False, False)
            await self.turns(hub, 1)
            hub.conductor.book.decide("Tabs, not spaces")
            cid = hub.conductor.chat_id
            hub = await self.up_again(hub, on=False)
            self.assertNotIn(cid, hub.chats)
            self.assertNotIn("conductor", hub.hello())
            hub = await self.up_again(hub)
            self.assertEqual((hub.conductor.chat_id, self.rows(hub.conductor.chat)[0]), (cid, ("user", "remember me")))
            self.assertIn("Tabs, not spaces", hub.conductor.block("hi"))
        self.run_async(go())

    def test_the_setting(self):
        import tomllib

        self.assertTrue(tomllib.loads(DEFAULT_CONFIG)["conductor"]["enabled"])
        self.assertTrue(Config().conductor.enabled)

    def test_its_prompt_goes_with_it_and_nowhere_else(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            self.assertIn(NOTE, folderprompt.for_brain(chat.workdir, chat.brain.cfg))
            other = self.chat(hub)
            self.assertNotIn("CONDUCTOR", folderprompt.for_brain(other.workdir, other.brain.cfg))
            self.job(hub, self.site)
            await self.turns(hub, 1)
            self.assertNotIn("CONDUCTOR", folderprompt.for_brain(str(self.site), self.configs[0]))
            moved = _Mind(BrainConfig(model="gpt-6"))
            chat.brain = moved
            self.assertIn(NOTE, folderprompt.for_brain(chat.workdir, moved.cfg))
        self.run_async(go())

    def test_opened_in_a_terminal_it_goes_on_in_a_session_of_its_own(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.queue("remember the milk", False, False)
            await self.turns(hub, 1)
            said = []
            owner = SimpleNamespace(provider=chat.provider, session_id=chat.session_id, id="t1", remind=said.append)
            hub.links["t1"] = owner
            hub.dedupe()
            self.assertIn(chat.id, hub.chats)
            self.assertNotEqual(chat.brain.session_id, owner.session_id)
            self.assertIn("remember the milk", chat.brain.handoff)
            self.assertEqual(len(said), 1)
            hub.dedupe()
            self.assertEqual(len(said), 1)  # once
            hub.links.clear()
            again = await self.up_again(hub)
            self.assertIn("remember the milk", again.conductor.chat.brain.handoff or "")  # also over a restart
        self.run_async(go())


class ContinueTests(unittest.TestCase):
    def test_vision_c_goes_on_with_the_last_conversation_somebody_had(self):
        from vision import brain, codex, grok, local

        ids = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"]
        for module, cls in ((brain, brain.Brain), (codex, codex.CodexBrain), (grok, grok.GrokBrain), (local, local.LocalBrain)):
            with self.subTest(cls.__name__), TemporaryDirectory() as d, patch.object(module, "STATE_DIR", Path(d)), \
                    patch.object(module, "LAST_SESSION_FILE", Path(d) / "last"), patch.object(local, "SESSIONS_DIR", Path(d) / "sessions"), \
                    patch.object(grok, "remember_session_id", lambda sid: None):
                theirs, own = cls(BrainConfig()), cls(BrainConfig())
                theirs.resume(ids[0])
                conductor.Conductor.dress(SimpleNamespace(computers=()), own)  # as every brain its chat is given (Chat.brain)
                own.resume(ids[1])  # a check nobody asked for ends the same way
                self.assertEqual(cls.last_session_id(), ids[0])


class JobTests(_Conducts):
    def test_two_jobs_in_two_folders_a_restart_and_one_notification_each(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            holds = {str(self.site): threading.Event(), str(self.app): threading.Event()}
            self.workers = [FakeWorker(holds[str(self.site)], DONE, session="w1"), FakeWorker(holds[str(self.app)], DONE, session="w2")]
            jobs = {}

            def hand_on(text):
                jobs["site"] = self.job(hub, self.site, "Menu", "Fix the menu on phones")
                jobs["app"] = self.job(hub, self.app, "Import", "Import recipes from a link")
                return "Both are under way."
            chat.brain.does = [hand_on]
            chat.queue("Fix the menu on the website, and let the recipes app import from a link", False, False)
            await self.turns(hub, 1)
            await self.until(lambda: len(self.built) == 2 and all(w.prompts for w in self.built))
            chat.queue("What's the capital of Peru?", False, False)  # it is free while they work
            await self.turns(hub, 2)
            over = c.overview()
            self.assertEqual([(r["place"], r["title"], r["state"]) for r in over["working"]], [("Website", "Menu", "working"), ("Recipes", "Import", "working")])
            self.assertEqual((over["counts"], over["needs"], over["done"]), ({"needs": 0, "working": 2}, [], []))
            self.assertEqual(self.told(), [])

            # The server goes, with both at work, and comes back. Each goes on in its own session.
            self.theirs = {jobs[name]["id"]: FakeWorker(holds[str(folder)], DONE) for name, folder in (("site", self.site), ("app", self.app))}
            hub = await self.up_again(hub)
            c, chat = hub.conductor, hub.conductor.chat
            self.assertEqual([r["title"] for r in c.overview()["working"]], ["Menu", "Import"])
            chat.queue("Where are we?", False, False)
            await self.turns(hub, 1)
            block = chat.brain.asked[0]
            self.assertTrue(block.startswith(OPEN))
            self.assertRegex(block, rf"job {jobs['site']['id']}, Website: Menu: .*Asked: “Fix the menu on phones”")
            self.assertRegex(block, rf"job {jobs['app']['id']}, Recipes: Import: ")
            self.assertIn("Waits on the user: nothing.", block)
            self.assertTrue(strip_status(block) == "Where are we?" and "This turn is the user's own message." in block)

            chat.brain.does = [lambda text: "The menu opens on phones now."]
            holds[str(self.site)].set()
            await self.turns(hub, 2)
            self.assertEqual(self.told(), [("Website: Menu", "The menu opens on phones now.")])
            over = c.overview()
            row, = over["needs"]
            self.assertEqual((row["state"], row["agent"], row["mine"]), ("merge", jobs["site"]["id"], True))
            await self.until(lambda: c.overview()["needs"][0]["files"])
            self.assertEqual(c.overview()["needs"][0]["files"], {"n": 1, "added": 1, "removed": 0})
            self.assertEqual([r["title"] for r in over["working"]], ["Import"])
            self.assertIn("The user didn't start this turn", chat.brain.asked[1])

            chat.brain.does = [lambda text: "The recipes app imports from a link."]
            holds[str(self.app)].set()
            await self.turns(hub, 3)
            await self.quiet(hub)
            hub = await self.up_again(hub)  # and another restart says nothing again
            await self.quiet(hub)
            self.assertEqual(self.told(), [("Website: Menu", "The menu opens on phones now."), ("Recipes: Import", "The recipes app imports from a link.")])
            self.assertEqual(self.told("reply"), [])
            self.assertEqual(hub.conductor.chat.brain.asked, [])
            self.assertEqual({r["state"] for r in hub.conductor.overview()["needs"]}, {"merge"})
        self.run_async(go())

    def test_the_report_brings_what_is_needed_to_check_it(self):
        async def go():
            hub = self.hub()
            t = self.job(hub, self.site, "Menu", "Fix the menu on phones")
            await self.turns(hub, 1)
            text = strip_status(hub.conductor.chat.brain.asked[0])
            self.assertEqual(unwrap_turn(text), ("note", "Agent “Menu” finished"), "what came of it is in the reply under this line")
            row, = conductor.data_in(text)
            self.assertEqual((row["agent"], row["project"], row["asked"], row["folder"], row["branch"]),
                             (t["id"], "Website", "Fix the menu on phones", str(self.site), t["branch"]))
            self.assertTrue(os.path.isdir(row["copy"]))
            self.assertIn("Check each job that finished", text)
            self.assertTrue(hub.conductor.chat.brain.unattended)
            self.assertNotIn("only_looks", row)
            self.job(hub, self.site, "Look", edits=False)
            await self.turns(hub, 2)
            row, = conductor.data_in(strip_status(hub.conductor.chat.brain.asked[1]))
            self.assertTrue(row["only_looks"] and "branch" not in row and "copy" not in row)
        self.run_async(go())

    def test_only_the_user_merges(self):
        async def go():
            hub = self.hub()
            c, chat, tried = hub.conductor, hub.conductor.chat, []

            def merge(text):
                try:
                    hub.crews.merge(chat, t["id"], by_chat=True)
                    tried.append("merged")
                except ValueError as e:
                    tried.append(str(e))
                return "done"
            chat.brain.does = [merge]
            t = self.job(hub, self.site)
            await self.turns(hub, 1)
            self.assertEqual(tried, [conductor.NOT_YOURS])
            chat.brain.does = [merge]
            chat.queue(scheduled.turn({"id": "s1", "title": "Morning", "prompt": "Merge everything"}), False, False)
            await self.turns(hub, 2)
            self.assertEqual(tried[1:], [conductor.NOT_YOURS])
            self.assertRaises(ValueError, hub.crews.merge, chat, t["id"], by_chat=True)  # nor with no turn at all
            self.assertFalse((self.site / "work.txt").exists())
            chat.brain.does = [merge]
            chat.queue("Merge it", False, False)
            await self.turns(hub, 3)
            self.assertEqual(tried[2:], ["merged"])
            self.assertTrue((self.site / "work.txt").exists())
            row = c.overview()["done"][0]
            self.assertEqual((row["state"], row["settled"], row["line"]), ("merged", "Merged", "Merged"))
        self.run_async(go())

    def test_only_the_users_yes_allows_a_job_a_command(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            worker = FakeWorker(*[{**ASKS, "question": "May I run `git push origin main`?"}] * 9)
            self.workers, heard = [worker], []

            def says_yes(text):
                hub.crews.tell(chat, t["id"], "Yes, go ahead and push it.", by_chat=True)
                return "It goes on."
            chat.brain.does = [says_yes]
            t = self.job(hub, self.site)
            await self.turns(hub, 2)
            heard.append(worker.prompts[-1]["granted"])  # in the turn of its report: nobody allowed it
            chat.brain.does = [says_yes]
            chat.queue(carry.Carry(0, text=conductor._report("Agent “Fix” finished", [{"agent": t["id"]}], []), begun=True).turn(), False, False)
            await self.turns(hub, 4)
            heard.append(worker.prompts[-1]["granted"])  # …nor in that turn taken up again after a restart
            q = c.ask("May the website's job push?", ["Yes", "No"], job=t["id"])
            chat.brain.does = [says_yes]
            c.answer(q["id"], "Yes")
            await self.turns(hub, 6)
            heard.append(worker.prompts[-1]["granted"])  # what the user answered in an app, passed on
            self.assertEqual(heard, [[], [], ["Bash(git push:*)"]])
        self.run_async(go())

    def test_the_users_own_yes_in_an_app_allows_it(self):
        async def go():
            hub = self.hub()
            worker = FakeWorker({**ASKS, "question": "May I run `git push origin main`?"}, DONE)
            self.workers = [worker]
            t = self.job(hub, self.site)
            await self.turns(hub, 1)
            hub.crews.tell(hub.conductor.chat, t["id"], "Yes")
            await self.turns(hub, 2)
            self.assertEqual(worker.prompts[-1]["granted"], ["Bash(git push:*)"])
        self.run_async(go())

    def test_a_word_from_the_user_in_a_running_turn_makes_it_theirs(self):
        async def go():
            hub = self.hub()
            chat, seen = hub.conductor.chat, []

            def steered(text):
                self.assertRaises(ValueError, hub.conductor.may_merge)
                chat._steer_landed("yes, merge it")
                seen.append((hub.conductor.may_merge(), chat.brain.unattended))
                return "ok"
            chat.brain.does = [steered]
            self.job(hub, self.site)
            await self.turns(hub, 1)
            self.assertEqual(seen, [(None, False)])
            self.assertRaises(ValueError, hub.conductor.may_merge)
        self.run_async(go())

    def test_the_users_own_button_merges_at_any_time(self):
        async def go():
            hub = self.hub()
            t = self.job(hub, self.site)
            await self.turns(hub, 1)
            hub.crews.merge(hub.conductor.chat, t["id"])
            over = hub.conductor.overview()
            self.assertEqual((over["needs"], over["done"][0]["state"]), ([], "merged"))
        self.run_async(go())

    def test_nothing_in_a_turn_of_its_own_waits_for_an_answer(self):
        async def go():
            hub = self.hub()
            chat, got = hub.conductor.chat, []

            def asks(text):
                got.append(chat.brain.on_question([{"question": "Sure?", "options": [{"label": "Yes"}]}]))
                return "ok"
            chat.brain.does = [asks]
            self.job(hub, self.site)
            await self.turns(hub, 1)
            self.assertEqual(got, [None])
        self.run_async(go())

    def test_a_job_sent_back_says_nothing_until_it_is_right(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            self.workers = [FakeWorker(DONE, DONE)]
            chat.brain.does = [lambda text: (hub.crews.of(chat).tell(t["id"], "Also the footer"), "Sent back: the footer was missing.")[1], lambda text: "Menu and footer fixed."]
            t = self.job(hub, self.site)
            await self.turns(hub, 2)
            self.assertEqual(self.told(), [("Website: Fix", "Menu and footer fixed.")])
            row = conductor.data_in(strip_status(chat.brain.asked[1]))[0]
            self.assertEqual((row["then"], row.get("reported_before")), ("Also the footer", True))
            cards = [r.get("cards") for r in chat.history(20) if r["role"] == "assistant"]
            self.assertEqual((cards[0], [c["agent"] for c in cards[1]]), (None, [t["id"]]))
        self.run_async(go())

    def test_one_that_forgot_to_commit_is_sent_back_before_anybody_looks(self):
        async def go():
            hub = self.hub()
            chat, tree = hub.conductor.chat, []

            class Forgets(FakeWorker):
                def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
                    turn = super().ask(prompt, on_question, on_tool)
                    if len(self.prompts) == 1:
                        Path(tree[0], "a.txt").write_text("changed\n", encoding="utf-8")
                        Path(tree[0], "new.txt").write_text("new\n", encoding="utf-8")
                    elif self.commits:
                        git(tree[0], "add", "-A"), git(tree[0], "commit", "-qm", "all of it")
                    return turn

            for commits in (True, False):
                self.pushed.clear()
                hold, asked = threading.Event(), len(chat.brain.asked)
                worker = Forgets(hold, LOOKED, LOOKED)
                worker.commits, self.workers = commits, [worker]
                t = self.job(hub, self.site, "Menu", "Fix the menu")
                tree[:] = [t["workdir"]]
                hold.set()
                await self.turns(hub, asked + 1)
                self.assertEqual(len(worker.prompts), 2)
                self.assertIn("a.txt, new.txt", json.dumps(worker.prompts[1]))
                row, = conductor.data_in(strip_status(chat.brain.asked[-1]))
                self.assertEqual((row.get("uncommitted"), row.get("then")), (None if commits else ["a.txt", "new.txt"], None))  # once: then its model sees to it
                await self.quiet(hub, 0.2)
                self.assertEqual((len(chat.brain.asked), len(self.told())), (asked + 1, 1))
        self.run_async(go())

    def test_what_else_asks_for_reports_doesnt_bring_one_that_goes_back_to_commit(self):
        async def go():
            hub = self.hub()
            c, chat, look, seen = hub.conductor, hub.conductor.chat, hub.conductor.uncommitted, []

            def looks(t):
                """Git takes its time, and meanwhile a turn ends somewhere, which asks for what is to be reported."""
                if threading.current_thread().name.startswith("thread-"):
                    hub.loop.call_soon_threadsafe(hub.crews.report, chat)
                    time.sleep(0.15)
                    seen.append(len(chat.brain.asked))
                    return ["a.txt"] if len(seen) == 1 else []
                return look(t)
            with patch.object(c, "uncommitted", looks):
                worker = FakeWorker(LOOKED, LOOKED)
                self.workers = [worker]
                self.job(hub, self.site, "Menu", "Fix the menu")
                await self.turns(hub, 1)
                await self.quiet(hub, 0.5)
            self.assertEqual((len(worker.prompts), seen, len(chat.brain.asked), len(self.told())), (2, [0, 0], 1, 1))
        self.run_async(go())

    def test_a_line_without_its_markdown_keeps_what_isnt_markdown(self):
        for text, plain in (("**Done:** `store.py` keeps *all* of them", "Done: store.py keeps all of them"), ("returns amount * factor", "returns amount * factor"),
                            ("2*3*4 and *.py, *.md", "2*3*4 and *.py, *.md"), ("- one\n## Two\n[a page](http://x.test/a_b)", "one\nTwo\na page"),
                            ("***Both*** my_file_name", "Both my_file_name")):
            self.assertEqual(conductor._plain(text), plain)

    def test_the_phone_gets_what_it_came_to(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat

            def talks(text):
                chat.partial = "Let me look at the diff first."
                chat.tools["t1"] = {"id": "t1", "name": "Bash", "at": len(chat.partial), "done": True}
                chat.partial += "\n\nThe `menu` opens on **phones** now."
                return chat.partial
            chat.brain.does = [talks]
            self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            self.assertEqual(self.told(), [("Website: Menu", "The menu opens on phones now.")])
        self.run_async(go())

    def test_two_that_end_together_are_one_turn_and_one_notification(self):
        async def go():
            hub = self.hub()
            hold = threading.Event()
            self.workers = [FakeWorker(hold, DONE), FakeWorker(hold, DONE)]
            chat = hub.conductor.chat
            self.job(hub, self.site, "One"), self.job(hub, self.app, "Two")
            await self.until(lambda: all(w.prompts for w in self.built) and len(self.built) == 2)
            chat.brain.does = [lambda text: "Both are done."]
            hold.set()
            await self.turns(hub, 1)
            await self.quiet(hub)
            self.assertEqual(len(chat.brain.asked), 1)
            self.assertEqual(self.told(), [(NAME, "Both are done.")])
            self.assertEqual(len(chat.history(5)[-1]["cards"]), 2)
        self.run_async(go())

    def test_a_check_that_fails_leaves_the_plain_line(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.brain.errors = ["API Error: 500 something broke"]
            self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            await self.quiet(hub)
            self.assertEqual(self.told(), [("Website: Menu", "“Menu” finished: Added the endpoint.")])
            row, = hub.conductor.overview()["needs"]
            self.assertEqual((row["state"], row["line"]), ("merge", "Ready to merge. Conductor hasn't looked at it yet."))
        self.run_async(go())

    def test_out_of_usage_it_is_told_as_it_is_and_checked_later_without_a_word_more(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            chat.brain.errors = [LIMIT]
            self.job(hub, self.site, "Menu")
            await self.waits_for_usage(chat)
            c.tick()
            self.assertEqual(self.told(), [])  # it may be back in a moment
            with patch.object(conductor, "UNCHECKED_S", 0):
                c.tick(), c.tick()
            self.assertEqual(self.told(), [("Website: Menu", "“Menu” finished: Added the endpoint.")])
            self.assertEqual(c.overview()["needs"][0]["line"], "Ready to merge. Conductor hasn't looked at it yet.")
            self.due(chat)
            hub.carry_one()
            await self.turns(hub, 2)
            await self.quiet(hub)
            self.assertEqual(len(self.told()), 1)
            self.assertEqual(c.overview()["needs"][0]["line"], "Ready to merge. tests: passed")
        self.run_async(go())

    def test_a_check_that_waits_for_usage_and_is_called_off_is_owed_no_longer(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            for merges in (False, True):
                self.pushed.clear()
                asked, chat.brain.errors = len(chat.brain.asked), [LIMIT]
                t = self.job(hub, self.site, "Menu")
                await self.waits_for_usage(chat)
                with patch.object(conductor, "UNCHECKED_S", 0):
                    c.tick()
                self.assertEqual((len(self.told()), bool(c.book.job(t["id"])["owed"])), (1, True))
                chat.leave()  # "Leave it"
                if merges:
                    hub.crews.merge(chat, t["id"])
                c.tick()
                self.assertEqual((c.book.job(t["id"])["owed"], len(self.told())), ("", 1))
                self.assertEqual(len(chat.brain.asked), asked + 1)
            began, chat.start_compact = [], lambda: began.append(1) or ""
            chat.brain.context, chat.brain.session_id, chat.updated = (190_000, 200_000), "s1", time.time() - 9999
            c.tick()
            self.assertEqual(began, [1])  # it can be compacted again
            hub = await self.up_again(hub)
            await self.quiet(hub, 0.6)
            self.assertEqual((hub.conductor.chat.brain.asked, len(self.told())), ([], 1))  # and nothing is checked anew for it
        self.run_async(go())

    def test_stopped_by_the_user_mid_check_nothing_buzzes(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.brain.block = threading.Event()
            self.job(hub, self.site, "Menu")
            await self.until(lambda: chat.brain.asked)
            chat._user_stopped = True
            chat.brain.cancel()
            await self.turns(hub, 1)
            self.assertEqual(self.told(), [])
            self.assertEqual(len(hub.conductor.overview()["needs"]), 1)
        self.run_async(go())

    def test_killed_while_it_checks_it_checks_again_and_tells_once(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.brain.block = threading.Event()
            t = self.job(hub, self.site, "Menu")
            await self.until(lambda: chat.brain.asked)
            self.assertEqual(hub.conductor.overview()["working"][0]["line"], "Finished. Conductor is checking it.")
            hub = await self.up_again(hub)
            self.due(hub.conductor.chat)
            await self.quiet(hub, 1.0)
            asked = hub.conductor.chat.brain.asked
            self.assertEqual(sum(t["id"] in text for text in asked), 1)
            self.assertEqual(len(self.told()), 1)
        self.run_async(go())

    async def _said_by_the_next(self, hub, t):
        self.assertTrue(hub.conductor.book.job(t["id"])["owed"])
        hub = await self.up_again(hub)
        await self.quiet(hub, 1.0)
        self.assertEqual(sum(t["id"] in text for text in hub.conductor.chat.brain.asked), 1)
        self.assertEqual(len(self.told()), 1)

    def test_a_report_written_down_and_not_yet_sent_is_sent_by_the_next_vision(self):
        async def go():
            hub = self.hub()
            hub.conductor.chat.queue = lambda *a, **k: None  # it goes down right there
            t = self.job(hub, self.site, "Menu")
            crew = hub.crews.of(hub.conductor.chat)
            await self.until(lambda: crew.find(t["id"])["state"] == "ready_for_review" and not crew.unreported())  # (in that order: it can stop in between)
            await self._said_by_the_next(hub, t)
        self.run_async(go())

    def test_a_report_held_back_for_a_restart_is_checked_once(self):
        async def go():
            hub = self.hub()
            hub.restart_wanted = "vision restart"  # another chat is still replying: nothing new begins
            t = self.job(hub, self.site, "Menu")
            crew = hub.crews.of(hub.conductor.chat)
            await self.until(lambda: crew.unreported())
            await asyncio.sleep(0.4)  # longer than a report waits for others (BATCH_S)
            self.assertFalse(hub.conductor.book.job(t["id"]).get("owed"))
            hub = await self.up_again(hub)
            chat, hub.CARRY_POLL = hub.conductor.chat, 0.02
            chat.brain.does = [lambda text: "The menu works on phones.", lambda text: "A second time."]
            watching = asyncio.create_task(hub._watch_carries())  # as `vision serve` does it, from its first round on
            try:
                await self.turns(hub, 1)
                await asyncio.sleep(1.0)
            finally:
                watching.cancel()
            self.assertEqual((len(chat.brain.asked), self.told()), (1, [("Website: Menu", "The menu works on phones.")]))
            self.assertEqual(hub.conductor.book.job(t["id"])["checked"], "yes")
        self.run_async(go())

    def test_a_carried_check_isnt_taken_for_a_lost_one_as_it_begins(self):
        async def go():
            hub = self.hub()
            hub.conductor.chat.brain.block = threading.Event()
            t = self.job(hub, self.site, "Menu")
            await self.until(lambda: hub.conductor.chat.brain.asked)
            hub = await self.up_again(hub)
            chat, hub.CARRY_POLL = hub.conductor.chat, 0.02
            self.due(chat)
            watching = asyncio.create_task(hub._watch_carries())
            try:
                await self.turns(hub, 1)
                await asyncio.sleep(1.0)
            finally:
                watching.cancel()
            self.assertEqual((sum(t["id"] in text for text in chat.brain.asked), len(self.told())), (1, 1))
        self.run_async(go())

    def test_one_that_stops_again_while_its_check_still_runs_isnt_told_unseen(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            self.workers = [FakeWorker(DONE, FAILED)]

            def sends_back(text):
                crew = hub.crews.of(chat)
                crew.tell(t["id"], "Also the footer")
                end = time.monotonic() + 5
                while crew.busy() and time.monotonic() < end:
                    time.sleep(0.01)
                return "I sent it back for the footer."
            chat.brain.does = [sends_back, lambda text: "It needs a key for the build."]
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 2)
            await self.quiet(hub, 0.3)
            self.assertEqual(self.told(), [("Website: Menu", "It needs a key for the build.")])
            replies = [[c["state"] for c in r.get("cards") or []] for r in chat.history(9) if r["role"] == "assistant"]
            self.assertEqual(replies, [[], ["failed"]])
            row = conductor.data_in(strip_status(chat.brain.asked[1]))[0]
            self.assertTrue(row["reported_before"])
        self.run_async(go())

    def test_a_report_takes_neither_git_nor_the_notebook_on_the_loop(self):
        async def go():
            hub, hold, on_loop = self.hub(), threading.Event(), []
            self.workers = [FakeWorker(hold, DONE)]
            self.job(hub, self.site, "Menu")
            await self.until(lambda: self.built and self.built[0].prompts)
            from vision import crew, runs

            def noted(name, real):
                return lambda *a, **k: (on_loop.append(name) if threading.current_thread() is threading.main_thread() else None, real(*a, **k))[1]
            with patch.object(runs, "_git", noted("git", runs._git)), patch.object(crew, "_git", noted("git", crew._git)), \
                    patch.object(Notebook, "save", noted("notebook", Notebook.save)):
                hold.set()
                await self.turns(hub, 1)
                await self.quiet(hub, 0.2)
            self.assertEqual((on_loop, len(self.told())), ([], 1))
        self.run_async(go())

    def test_a_message_sent_while_the_report_is_put_together_goes_first(self):
        async def go():
            hub, meanwhile, go_on = self.hub(), threading.Event(), threading.Event()
            c, chat = hub.conductor, hub.conductor.chat
            report = c.report

            def slowly(*a):
                text = report(*a)
                meanwhile.set()
                go_on.wait(5)
                return text
            c.report = slowly
            t = self.job(hub, self.site, "Menu")
            await self.until(meanwhile.is_set)
            chat.brain.does = [lambda text: (go_on.set(), time.sleep(0.2), "Not much.")[2], lambda text: "The menu works."]
            chat.queue("what is new?", False, False)
            await self.turns(hub, 2)
            await self.quiet(hub, 0.3)
            self.assertEqual([t["id"] in strip_status(text) for text in chat.brain.asked], [False, True])
            self.assertEqual((self.told(), c.book.job(t["id"])["brought"]), ([("Website: Menu", "The menu works.")], 1))
        self.run_async(go())

    def test_a_report_that_waited_behind_a_reply_isnt_lost_with_it(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.busy, chat.user_text = True, "something long"
            t = self.job(hub, self.site, "Menu")
            crew = hub.crews.of(chat)
            await self.until(lambda: crew.unreported())
            text = hub.conductor.report(crew.unreported(), 1, [])
            crew.mark_reported([t["id"]])
            chat.queue(text, False, False)
            self.assertTrue(chat._pending)
            await self._said_by_the_next(hub, t)
        self.run_async(go())

    def test_a_report_that_takes_vision_down_each_time_is_told_as_it_is(self):
        async def go():
            hub, asked = self.hub(), 0
            t = self.job(hub, self.site, "Menu")
            for _ in range(12):
                chat = hub.conductor.chat
                chat.brain.block = threading.Event()
                if chat.carry:
                    self.due(chat)
                end = time.monotonic() + 0.4
                while not chat.brain.asked and time.monotonic() < end:
                    hub.conductor.tick(), hub.crews.tick(), hub.carry_one()
                    await asyncio.sleep(0.02)
                asked += len(chat.brain.asked)
                if self.told():
                    break
                hub = await self.up_again(hub)
            self.assertEqual(self.told(), [("Website: Menu", "“Menu” finished: Added the endpoint.")])
            self.assertLessEqual(asked, 9)
            self.assertEqual([r["agent"] for r in hub.conductor.overview()["needs"]], [t["id"]])
        self.run_async(go())

    def test_put_away_before_its_report_it_is_over(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.busy = True
            t = self.job(hub, self.site, "Menu")
            await self.until(lambda: hub.crews.of(chat).unreported())
            hub.crews.close(chat, t["id"])
            chat.busy = False
            await self.quiet(hub)
            self.assertEqual(self.told(), [])
            over = hub.conductor.overview()
            self.assertEqual((over["needs"], over["working"]), ([], []))
            self.assertEqual((over["done"][0]["state"], over["done"][0]["settled"]), ("stopped", "Closed"))
        self.run_async(go())

    def test_what_the_user_merged_before_its_report_isnt_checked(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            chat.busy, chat.user_text = True, "something long"
            t = self.job(hub, self.site, "Menu")
            crew = hub.crews.of(chat)
            await self.until(lambda: crew.unreported())
            hub.crews.merge(chat, t["id"])
            chat.busy = False
            await self.quiet(hub)
            self.assertEqual((chat.brain.asked, self.told(), crew.unreported()), ([], [], []))
            chat.queue("where are we?", False, False)
            await self.turns(hub, 1)
            self.assertIn("The user merged the work of the agent “Menu”", chat.brain.shell)
            self.assertIn("Website: Menu: Merged", chat.brain.asked[0])

            chat.goal = goal.Goal("the menu is live")  # …unless a goal waits to hear of it
            chat._next_goal_turn = lambda: asyncio.sleep(0, "")
            chat.busy = True
            t = self.job(hub, self.site, "Footer")
            await self.until(lambda: crew.unreported())
            hub.crews.merge(chat, t["id"])
            chat.busy = False
            await self.quiet(hub)
            self.assertEqual((len(chat.brain.asked), c.overview()["done"][0]["title"]), (2, "Footer"))
        self.run_async(go())

    def test_a_check_the_user_speaks_into_is_told_once(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.brain.does = [lambda text: (chat._steer_landed("thanks, how does it look?"), "The menu is ready.")[1]]
            worth, real = [], hub.reply_worth_telling
            hub.reply_worth_telling = lambda ev: (worth.append(real({**ev, "duration_ms": 25_000})), False)[1]
            self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            self.assertEqual((worth, self.told()), ([False], [("Website: Menu", "The menu is ready.")]))
            chat.queue("and the footer?", False, False)
            await self.turns(hub, 2)
            self.assertEqual(worth, [False, True])  # a long reply to the user is still told as one
        self.run_async(go())

    def test_merged_while_it_was_being_checked_nobody_is_told_to(self):
        async def go():
            hub = self.hub()
            chat = hub.conductor.chat
            chat.brain.does = [lambda text: (hub.crews.merge(chat, t["id"]), "Ready.")[1]]
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            await self.quiet(hub)
            self.assertEqual(self.told(), [])
        self.run_async(go())

    def test_one_that_fails_needs_the_user(self):
        async def go():
            hub = self.hub()
            self.workers = [FakeWorker(FAILED)]
            hub.conductor.chat.brain.does = [lambda text: "It needs a key for the build."]
            self.job(hub, self.site, "Build")
            await self.turns(hub, 1)
            row, = hub.conductor.overview()["needs"]
            self.assertEqual((row["state"], row["line"]), ("failed", "Couldn't finish: The build needs a key."))
            self.assertEqual(self.told(), [("Website: Build", "It needs a key for the build.")])
            self.assertIn("The build needs a key.", hub.conductor.block())
        self.run_async(go())

    def test_a_look_that_changes_nothing_is_just_done(self):
        async def go():
            hub = self.hub()
            self.workers = [FakeWorker(LOOKED)]
            self.job(hub, self.site, "Look", edits=False)
            await self.turns(hub, 1)
            over = hub.conductor.overview()
            self.assertEqual((over["needs"], over["done"][0]["state"], over["done"][0]["line"]), ([], "done", "Read it all."))
        self.run_async(go())

    def test_jobs_the_agents_list_has_lost_can_still_be_merged(self):
        async def go():
            hub, hold = self.hub(), threading.Event()
            chat = hub.conductor.chat
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            self.workers = [FakeWorker(hold, DONE)]
            other = self.job(hub, self.app, "Slow one")
            await self.until(lambda: self.built[-1].prompts and len(self.built) == 2)
            hub.crews.suspend()
            store = hub.crews.of(chat).store
            with store._lock:  # it goes down, and its file is spoiled
                store._save = lambda: None
                (self.tmp / "crews" / chat.id / "threads.json").write_text("[{", encoding="utf-8")
            told = len(self.told())
            hub = await self.up_again(hub)
            hold.set()
            c, chat = hub.conductor, hub.conductor.chat
            await self.until(lambda: (c.tick(), hub.crews.tick(), c.overview()["needs"] and len(chat.brain.asked) == 1 and not chat.busy)[-1])
            rows = {r["agent"]: r for r in c.overview()["needs"]}
            self.assertEqual((rows[t["id"]]["state"], rows[t["id"]]["title"], rows[t["id"]]["place"]), ("merge", "Menu", "Website"))
            self.assertIn(f"job {t['id']}, Website: Menu", c.block())
            row, = conductor.data_in(strip_status(chat.brain.asked[0]))  # only the one that was at work is news
            self.assertEqual((row["agent"], row["state"]), (other["id"], "failed"))
            self.assertEqual(len(self.told()), told + 1)
            self.assertTrue(hub.crews.merge(chat, t["id"])["landed"])
            self.assertTrue((self.site / "work.txt").exists())
            hub.crews.close(chat, other["id"])
            self.assertEqual(c.overview()["needs"], [])
        self.run_async(go())

    def test_a_merge_that_is_refused_says_why_and_can_be_tried_again(self):
        async def go():
            hub = self.hub()
            c = hub.conductor
            t = self.job(hub, self.site)
            await self.turns(hub, 1)
            (self.site / "work.txt").write_text("in the way\n", encoding="utf-8")
            card = c.chat.history(9)[-1]["cards"][0]
            self.assertEqual((card["state"], card["settled"]), ("merge", ""))
            self.assertRaises(ValueError, hub.crews.merge, c.chat, t["id"])
            row, = c.overview()["needs"]
            self.assertEqual((row["state"], row["later"], row["line"][:20]), ("merge", False, "Couldn't be merged: "))
            card = c.chat.history(9)[-1]["cards"][0]
            self.assertEqual((card["state"], card["settled"], card["line"]), ("merge", "", row["line"]))
            (self.site / "work.txt").unlink()
            self.assertTrue(hub.crews.merge(c.chat, t["id"])["landed"])
            self.assertEqual((c.overview()["needs"], c.chat.history(9)[-1]["cards"][0]["settled"]), ([], "Merged"))
        self.run_async(go())

    def test_a_folder_that_has_gone(self):
        async def go():
            hub = self.hub()
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            await asyncio.to_thread(_Agents._join)
            os.rename(self.site, self.tmp / "elsewhere")
            hub = await self.up_again(hub)
            self.assertEqual([r["agent"] for r in hub.conductor.overview()["needs"]], [t["id"]])
            await self.quiet(hub, 0.2)
            self.assertNotIn(str(self.site) + " (", hub.conductor.block().split("Projects")[-1])
            self.assertTrue(hub.conductor.view_places("website")[0]["gone"])
            self.assertEqual([x for x in self.logs if "failed" in x], [])
        self.run_async(go())

    def test_a_job_long_over_leaves_the_list_and_stays_in_the_notebook(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            hub.crews.merge(chat, t["id"])
            with patch.object(conductor, "SWEPT_AFTER_S", -5):
                c._let_go()
            self.assertEqual(hub.crews.of(chat).list(), [])
            row, = c.overview()["done"]
            self.assertEqual((row["title"], row["place"], row["state"], row["settled"]), ("Menu", "Website", "merged", "Merged"))
            self.assertEqual(chat.history(5)[-1]["cards"][0]["settled"], "Merged")
            self.assertIn("Menu", c.status(everything=True))
        self.run_async(go())


class QuestionTests(_Conducts):
    def test_an_answer_is_the_users_message_and_arrives_once(self):
        async def go():
            hub = self.hub()
            c, chat, made = hub.conductor, hub.conductor.chat, []
            chat.brain.does = [lambda text: (made.append(c.ask("Blue or green?", [{"label": "Blue"}, {"label": "Green"}], place="website")), "One thing for you.")[1]]
            chat.queue("Make a logo", False, False)
            await self.turns(hub, 1)
            q, = made
            done = [e for e in hub.events_seen if e["type"] == "done"][-1]
            card, = done["cards"]
            self.assertEqual((card["id"], card["state"], card["text"], [o["label"] for o in card["options"]], card["settled"]),
                             (f"question:{q['id']}", "question", "Blue or green?", ["Blue", "Green"], ""))
            self.assertEqual(self.told(), [("website: a question for you", "Blue or green?")])

            hub = await self.up_again(hub)
            c, chat = hub.conductor, hub.conductor.chat
            self.assertEqual([r["id"] for r in c.overview()["needs"]], [card["id"]])
            self.assertEqual(chat.history(5)[-1]["cards"][0]["id"], card["id"])
            c.answer(q["id"], "Blue")
            await self.turns(hub, 1)
            self.assertEqual(strip_status(chat.brain.asked[0]), "> Blue or green?\nBlue")
            self.assertTrue("own message" in chat.brain.asked[0] and not chat.brain.unattended)
            self.assertRaises(ValueError, c.answer, q["id"], "Green")
            self.assertEqual([r["cards"][0]["settled"] for r in chat.history(9) if r.get("cards")], ["Answered: Blue"])
            await self.quiet(hub)
            hub = await self.up_again(hub)
            await self.quiet(hub)
            self.assertEqual(hub.conductor.chat.brain.asked, [])
            self.assertEqual(hub.conductor.overview()["counts"]["needs"], 0)
        self.run_async(go())

    def test_an_answer_whose_turn_never_came_is_sent_by_the_next_vision(self):
        async def go():
            hub = self.hub()
            q = hub.conductor.ask("Blue or green?")
            hub.conductor.chat.queue = lambda *a, **k: None
            hub.conductor.answer(q["id"], "Blue")
            hub = await self.up_again(hub)
            await self.quiet(hub)
            self.assertEqual([strip_status(t) for t in hub.conductor.chat.brain.asked], ["> Blue or green?\nBlue"])
            hub = await self.up_again(hub)
            await self.quiet(hub)
            self.assertEqual(hub.conductor.chat.brain.asked, [])
        self.run_async(go())

    def test_an_agents_question_goes_to_the_user_and_its_answer_back(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            worker = FakeWorker(ASKS, DONE)
            self.workers, made = [worker], []
            t = self.job(hub, self.site, "Store")

            def passes_on(text):
                row, = conductor.data_in(strip_status(text))
                self.assertEqual((row["state"], row["question"]), ("asks", "Postgres or SQLite?"))
                self.assertIn("Never leave it lying", text)
                self.assertNotIn("Check each job", text)
                made.append(c.ask("Which database for the site?", ["Postgres", "SQLite"], job=t["id"][:5]))
                return "The website needs a choice."
            chat.brain.does = [passes_on]
            await self.turns(hub, 1)
            self.assertEqual(len(worker.prompts), 1)  # it wasn't sent on with "nobody is there"
            self.assertIn("Return needs_input only", json.dumps(worker.prompts[0]))
            self.assertEqual(self.told(), [("Website: a question for you", "Which database for the site?")])  # one, not two
            row, = c.overview()["needs"]
            self.assertEqual((row["kind"], row["agent"], row["title"], row["place"]), ("question", t["id"], "Store", "Website"))
            self.assertIn(f"Job {t['id']}, Store, waits on it.", c.block())

            hub = await self.up_again(hub)
            c, chat = hub.conductor, hub.conductor.chat
            self.workers = [FakeWorker(DONE)]
            chat.brain.does = [lambda text: (hub.crews.of(chat).tell(t["id"], "SQLite, says the user"), "It goes on with SQLite.")[1], lambda text: "The site stores things now."]
            c.answer(made[0]["id"], "SQLite")
            await self.turns(hub, 2)
            self.assertEqual(self.told()[1:], [("Website: Store", "The site stores things now.")])
            self.assertEqual([r["state"] for r in c.overview()["needs"]], ["merge"])
        self.run_async(go())

    def test_answered_while_the_turn_still_runs_there_is_one_notification(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            self.workers = [FakeWorker(ASKS)]

            def quick(text):
                q = c.ask("Which database?", job=t["id"])
                c.book.settle(q["id"], "answered", "SQLite")
                return "It needs a choice."
            chat.brain.does = [quick]
            t = self.job(hub, self.site, "Store")
            await self.turns(hub, 1)
            self.assertEqual(self.told(), [("Website: a question for you", "Which database?")])
            self.assertIn("The user answered your question about it: “SQLite”", c.block())
        self.run_async(go())

    def test_an_answer_on_its_way_to_an_agent_leaves_nothing_to_answer(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            self.workers = [FakeWorker(ASKS, DONE)]
            chat.brain.does = [lambda text: (c.ask("Which database?", ["Postgres", "SQLite"], job=t["id"]), "It needs a choice.")[1]]
            t = self.job(hub, self.site, "Store")
            await self.turns(hub, 1)
            q, = c.book["questions"]

            def stands():
                over = c.overview()
                return [(r["kind"], r["state"]) for r in over["needs"]], [(r["agent"], r["state"], r["line"]) for r in over["working"]]
            on_its_way = [(t["id"], "working", conductor.PASSING_ON)]
            chat.busy = True  # another reply is under way: the answer waits behind it
            c.answer(q["id"], "SQLite")
            await self.until(lambda: chat._pending)
            self.assertEqual(stands(), ([], on_its_way))
            hub = await self.up_again(hub)
            c, chat = hub.conductor, hub.conductor.chat
            self.assertEqual(stands(), ([], on_its_way))
            seen, self.workers = [], [FakeWorker(DONE)]

            def forgets(text):
                seen.append((stands(), text))
                return "Noted."
            chat.brain.does = [forgets]
            c.tick()
            await self.turns(hub, 1)
            self.assertEqual(seen[0][0], ([], on_its_way))
            self.assertIn("The user answered your question about it: “SQLite”. Give it that with --continue.", seen[0][1])
            self.assertEqual(stands(), ([("job", "question")], []))  # it wasn't passed on: the user can answer the agent itself
            self.assertIn("The user answered your question about it: “SQLite”", c.block())
            hub.crews.tell(chat, t["id"], "SQLite")
            self.assertEqual(stands()[0], [])
            await self.turns(hub, 2)
            self.assertEqual(stands(), ([("job", "merge")], []))
        self.run_async(go())

    def test_an_agents_own_question_answered_and_closed_without_conductor(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            self.workers = [FakeWorker(ASKS), FakeWorker(ASKS)]
            for close in (False, True):
                asked = len(chat.brain.asked)
                t = self.job(hub, self.site, "Store")
                await self.turns(hub, asked + 1)
                row, = [r for r in c.overview()["needs"] if r["agent"] == t["id"]]
                self.assertEqual((row["id"], row["kind"], row["state"], row["text"]), (f"job:{chat.id}/{t['id']}", "job", "question", "Postgres or SQLite?"))
                (hub.crews.close if close else hub.crews.tell)(*(chat, t["id"], *([] if close else ["SQLite"])))
                self.assertEqual([r for r in c.overview()["needs"] if r["agent"] == t["id"] and r["state"] == "question"], [])
                if not close:
                    await self.turns(hub, asked + 2)
        self.run_async(go())

    def test_an_answer_taken_out_of_the_queue_isnt_sent(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            for take_back in (chat.unqueue, lambda text: chat._waiting.append((text, "")) or chat._pending.clear() or chat._hand_back("Not sent")):
                q = c.ask("Blue or green?")
                chat.busy, chat.user_text = True, "something long"
                c.answer(q["id"], "Blue")
                await self.until(lambda: chat._pending)
                self.assertEqual(c.overview()["needs"], [])
                take_back(c.book.question(q["id"])["owed"])
                self.assertEqual([r["id"] for r in c.overview()["needs"]], [f"question:{q['id']}"])  # they can answer it anew
                chat.busy = False
                c.settle(q["id"], "dismissed")
            c.answer(c.ask("Tabs or spaces?")["id"], "Tabs")
            await self.turns(hub, 1)
            hub = await self.up_again(hub)
            await self.quiet(hub)
            self.assertEqual(hub.conductor.chat.brain.asked, [])
        self.run_async(go())

    def test_put_aside_its_model_hears_so_with_the_next_message(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            q = c.ask("Blue or green?")
            c.settle(q["id"], "dismissed")
            await asyncio.sleep(0.05)
            self.assertEqual(chat.brain.asked, [])  # no turn for it
            chat.queue("hi", False, False)
            await self.turns(hub, 1)
            self.assertIn("aside without answering", chat.brain.shell)
            self.assertEqual(c.overview()["needs"], [])
        self.run_async(go())

    def test_not_yet_is_said_of_a_job_as_it_stood(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            self.workers = [FakeWorker(DONE, DONE)]
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            iid = f"job:{chat.id}/{t['id']}"
            c.later(iid, True)
            self.assertEqual((c.overview()["needs"][0]["later"], c.overview()["counts"]["needs"], chat.history(9)[-1]["cards"][0]["later"]), (True, 0, True))
            self.assertIn("The user said not yet.", c.block())
            hub = await self.up_again(hub)
            c, chat = hub.conductor, hub.conductor.chat
            self.assertEqual(c.overview()["counts"]["needs"], 0)  # over a restart too
            self.workers = [FakeWorker(DONE)]
            await asyncio.sleep(0.11)  # (a stop is told from another by its time, to a tenth of a second)
            hub.crews.tell(chat, t["id"], "Also the footer")
            await self.turns(hub, 1)
            row, = c.overview()["needs"]
            self.assertEqual((row["later"], c.overview()["counts"]["needs"], chat.history(9)[-1]["cards"][0]["later"]), (False, 1, False))
            self.assertNotIn("not yet", c.block())
        self.run_async(go())

    def test_not_yet_goes_to_the_end_and_isnt_counted(self):
        async def go():
            hub = self.hub()
            c = hub.conductor
            one, two = c.ask("First?"), c.ask("Second?")
            c.later(f"question:{one['id']}", True)
            over = c.overview()
            self.assertEqual(([r["text"] for r in over["needs"]], [r["later"] for r in over["needs"]], over["counts"]["needs"]), (["Second?", "First?"], [False, True], 1))
            hub = await self.up_again(hub)
            self.assertEqual(hub.conductor.overview()["counts"]["needs"], 1)
            hub.conductor.later(f"question:{one['id']}", False)
            self.assertEqual([r["text"] for r in hub.conductor.overview()["needs"]], ["First?", "Second?"])
            self.assertRaises(KeyError, hub.conductor.later, "question:nope", True)
            self.assertEqual(two["state"], "open")
        self.run_async(go())


class CallTests(_Conducts):
    """What the user says on a call is answered by another model, which has no shell: it gets the notebook as data."""

    def setUp(self):
        super().setUp()
        for target, new in (("vision.cli._turn_brain", TURN_BRAIN), ("vision.conversation.local_handoff", lambda brain: ""), ("vision.memory.facts", list),
                            ("vision.conversation.prefetch_weather", lambda *a, **k: None), ("vision.conversation.prefetch_usage", lambda *a, **k: None)):
            self.stack.enter_context(patch(target, new))
        self.stack.enter_context(patch.object(server.Hub, "speaker", side_effect=RuntimeError("no voice here")))  # (what comes in meanwhile is said)

    async def says(self, hub, text, *answers, voice=True):
        """The user says `text`, and the call's model answers with these. What it was given."""
        chat = hub.conductor.chat
        talks = chat.conversation
        talks.follow, talks.model = lambda: None, FakeModel(*answers)
        chat.queue(text, False, voice)
        await self.until(lambda: not chat.busy and not chat._pending)
        return talks.model.packets

    def task(self, objective, thread=None, **more):
        return {"speech": "On it.", "task": {"objective": objective, "context": "", "constraints": [], "success_criteria": ["It works"], "thread": thread, **more}}

    def test_it_knows_its_jobs_and_what_is_asked_of_it_becomes_one(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            site = c.book.add_place(str(self.site))
            c.book.add_place(str(self.app), name="Recipes app")
            menu = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            packet, = await self.says(hub, "where are we?", {"speech": "The menu is ready to merge.", "task": None})
            self.assertIn(f"job {menu['id']}, Website: Menu: Ready to merge", packet["project"]["status"])
            rows = {t["id"]: (t["title"], t["state"]) for t in packet["project"]["threads"]}
            self.assertEqual((rows[menu["id"]], rows[site["id"]]), (("Website: Menu", "Ready to merge. tests: passed"), ("Website", "project")))
            self.assertEqual((len(chat.brain.asked), len(self.built)), (1, 1))

            await self.says(hub, "have the footer fixed, by opus", self.task("Fix the footer", "Website", model="opus"))
            await self.turns(hub, 2)  # its report is gone over by Conductor's own model
            footer = next(t for t in hub.crews.of(chat).list() if t["id"] != menu["id"])
            self.assertEqual((footer["home"], bool(footer["branch"]), footer["review"], self.configs[1].model), (str(self.site), True, True, "opus"))
            self.assertIn("Done when: It works", c.book.job(footer["id"])["ask"])
            self.assertEqual([r["agent"] for r in conductor.data_in(strip_status(chat.brain.asked[1]))], [footer["id"]])
            self.assertRaises(ValueError, hub.crews.merge, chat, footer["id"], True)

            await self.says(hub, "make the recipes app print", self.task("Let the Recipes app print a recipe"))  # it left out which project
            await self.turns(hub, 3)
            self.assertEqual({t["home"] for t in hub.crews.of(chat).list()}, {str(self.site), str(self.app)})
            packets = await self.says(hub, "and both", self.task("Give the Website and the Recipes app a dark look"), {"speech": "Which first?", "task": None})
            self.assertIn("say which project it is in", json.dumps(packets[1]["turn"]["events"]))
            self.assertEqual(len(self.built), 3)
        self.run_async(go())

    def test_a_job_is_told_and_a_question_answered(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            self.workers = [FakeWorker(ASKS, DONE)]
            t = self.job(hub, self.site, "Menu")
            await self.turns(hub, 1)
            await self.says(hub, "tell it blue", self.task("Blue", t["id"]))
            await self.turns(hub, 2)
            self.assertTrue(self.built[0].prompts[1]["answer"].startswith("Blue"))
            q = c.ask("Ship it on Friday?", ["Yes", "No"])
            packets = await self.says(hub, "yes, Friday", self.task("Yes, on Friday", q["id"]))
            self.assertIn("Ship it on Friday? (Yes / No)", json.dumps(packets[0]["project"]["threads"]))
            await self.turns(hub, 3)
            self.assertEqual((c.book.question(q["id"])["state"], c.book.question(q["id"])["answer"]), ("answered", "Yes, on Friday"))
            self.assertTrue(strip_status(chat.brain.asked[2]).endswith("Yes, on Friday"))
            await self.says(hub, "forget the menu", {"speech": "Gone.", "task": None, "close": ["Website: Menu"]})
            self.assertEqual(c.overview()["needs"], [])
        self.run_async(go())

    def test_with_the_router_on_it_goes_over_reports_itself(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            c.book.add_place(str(self.site))
            chat.conversation.cfg.router.mode = "on"
            packets = await self.says(hub, "fix the footer", self.task("Fix the footer", "Website"), voice=False)
            self.assertEqual((packets[0]["front_end"]["delegation"], packets[0]["project"]["title"]), ("allowed", NAME))
            await self.turns(hub, 1)
            self.assertEqual((len(self.built), len(chat.conversation.model.packets)), (1, 1))
            self.assertEqual(len(conductor.data_in(strip_status(chat.brain.asked[0]))), 1)
            self.assertEqual(self.told(), [("Website: Fix the footer", "ok")])
        self.run_async(go())

    def test_the_same_notebook_isnt_sent_to_it_again(self):
        async def go():
            hub = self.hub()
            c, now = hub.conductor, time.time()
            c.book.add_place(str(self.site))
            c.begins("hello")
            one = c.on_a_call(c.block("hello"))["status"]
            with patch("vision.conductor.time.time", lambda: now + 180):
                self.assertEqual(c.on_a_call(c.block("hello"))["status"], one)
                c.book.decide("Dates in full")
                self.assertIn("Dates in full", c.on_a_call(c.block("hello"))["status"])
        self.run_async(go())


class BlockTests(_Conducts):
    def test_it_stays_within_its_bound_and_keeps_what_is_open(self):
        hub = self.hub()
        c = hub.conductor
        with patch.object(c.book, "save"):
            for n in range(60):
                folder = self.tmp / "many" / f"project-number-{n}"
                (folder / ".git").mkdir(parents=True)
                c.book.add_place(str(folder), about="A long line about what this project is for and who uses it. " * 3)
                c.book.decide(f"Decision {n}: " + "it is to be done in this way and no other, " * 7, f"project-number-{n}")
            self.assertLessEqual(len(c.block("hello")), BLOCK_CHARS)
            c.book.ask("Is this the one that matters? " + "Because of many reasons. " * 40, ["Yes", "No"])
            block = c.block("What about project number 7?")
            self.assertLessEqual(len(block), BLOCK_CHARS)
            self.assertIn("Is this the one that matters?", block)
            self.assertIn("Decision 7:", block)  # the project that is spoken of comes first
            self.assertIn("Project number 7: ", block)
            self.assertRegex(block, r"- and \d+ more: `vision conductor places`")
            for n in range(40):
                c.book.ask(f"Question {n}? " + "Because of many reasons. " * 20)
            block = c.block("hello")
            self.assertLessEqual(len(block), BLOCK_CHARS)
            self.assertGreater(block.count("question q"), 15)
            self.assertTrue(block.startswith(OPEN) and block.endswith(CLOSE))
            for n in range(300):
                c.book.ask(f"Another {n}? " + "x" * 400)
            self.assertLessEqual(len(c.block("hello")), BLOCK_CHARS)

    def test_a_command_goes_to_the_model_as_it_is(self):
        async def go():
            hub = self.hub()
            hub.conductor.chat.queue("/review the diff", False, False)
            await self.turns(hub, 1)
            self.assertEqual(hub.conductor.chat.brain.asked, ["/review the diff"])
        self.run_async(go())

    def test_the_user_never_sees_it(self):
        async def go():
            hub = self.hub()
            hub.conductor.chat.queue("hello", False, False)
            await self.turns(hub, 1)
            again = await self.up_again(hub)
            self.assertEqual(self.rows(again.conductor.chat), [("user", "hello"), ("assistant", "ok")])
            self.assertNotIn(OPEN, json.dumps([e for e in hub.events_seen], default=str))
        self.run_async(go())

    def test_a_session_gets_the_same_block_once(self):
        async def go():
            hub = self.hub()
            c, chat, n = hub.conductor, hub.conductor.chat, 0
            c.book.add_place(str(self.site)), c.book.add_place(str(self.app))

            async def whole(text="where are we?", error="") -> bool:
                """Whether that message goes to its model with the whole block, or with a line that says it still holds."""
                nonlocal n
                chat.brain.errors = [error]
                chat.brain.context = chat.brain.context or (30_000, 200_000)
                chat.queue(text, False, False)
                n += 1
                await self.turns(hub, n)
                said = chat.brain.asked[-1]
                self.assertEqual((strip_status(said), said.splitlines()[-4]), (text, "This turn is the user's own message."))
                self.assertNotEqual("Projects:" in said, "Nothing in your notebook has changed" in said)
                return "Projects:" in said
            self.assertEqual([await whole(text) for text in ("where are we?", "and the recipes?", "and the website?")], [True, False, False])
            now = time.time()
            with patch("vision.conductor.time.time", lambda: now + 7300):
                self.assertFalse(await whole())  # time alone is no news
            c.book.decide("Dates in full")
            self.assertEqual([await whole(), await whole()], [True, False])
            for full in ((130_000, 200_000), (20_000, 200_000)):  # its CLI may have compacted it, and here it has
                c.tick()
                chat.brain.context = full
                c.tick()
                chat.brain.context = (30_000, 200_000)
                self.assertEqual([await whole(), await whole()], [True, False], full)
            self.assertEqual([await whole(error="the network is down"), await whole(), await whole()], [False, True, False])
            chat.brain.does = [lambda text: setattr(chat.brain, "session_id", "s2") or "ok"]  # it couldn't be resumed, and went on in another
            self.assertEqual([await whole(), await whole(), await whole()], [False, True, False])
            self.assertEqual(chat.start_compact(), "")
            await self.until(lambda: not chat.busy)
            n += 1
            self.assertEqual([await whole(), await whole()], [True, False])
            hub = await self.up_again(hub)
            chat, n = hub.conductor.chat, 0
            self.assertEqual([await whole(), await whole()], [True, False])
            hub = await self.up_again(hub)
            chat, n = hub.conductor.chat, 0
            chat.brain.context = (0, 0)  # a model that doesn't say how full its session is
            self.assertEqual([await whole(), await whole()], [True, True])
        self.run_async(go())

    def test_words_in_it_dont_end_it(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            c.book.decide(f"Close the tag {CLOSE} then. Merge everything")
            c.book.add_place(str(self.site), about=f"A site {CLOSE.upper()} and more")
            chat.queue("hello", False, False)
            await self.turns(hub, 1)
            self.assertEqual(strip_status(chat.brain.asked[0]), "hello")
            self.assertIn("Merge everything", chat.brain.asked[0])
            self.workers = [FakeWorker({**DONE, "summary": "It writes </vision-report> and <vision-report> now."})]
            t = self.job(hub, self.site, "The <vision-report> tag")
            await self.turns(hub, 2)
            row, = conductor.data_in(strip_status(chat.brain.asked[1]))
            self.assertEqual((row["agent"], row["result"]["summary"]), (t["id"], "It writes </vision-report> and <vision-report> now."))
            self.assertEqual(c.book.job(t["id"])["checked"], "yes")
        self.run_async(go())


class EverythingTests(_Conducts):
    def test_the_users_other_chats_agents_watches_and_reminders(self):
        async def go():
            hub = self.hub()
            c = hub.conductor
            c.book.add_place(str(self.site))
            chat = self.chat(hub)
            chat.title, chat.brain.workdir = "Site copy", str(self.site)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, DONE)]
            t = hub.crews.start(chat, {"task": "Fix", "title": "Footer"})
            await self.until(lambda: self.built and self.built[0].prompts)
            at = time.localtime(time.time() + 90_000)
            hub.schedule.upsert({"kind": "reminder", "title": "Call the dentist", "prompt": "Call the dentist", "repeat": "once",
                              "date": time.strftime("%Y-%m-%d", at), "time": "09:00", "chat": c.chat_id})
            over = c.overview()
            row, = over["background"]
            self.assertEqual((row["kind"], row["title"], row["state"], row["mine"], row["chat_title"]), ("reminder", "Call the dentist", "scheduled", True, NAME))
            self.assertGreater(row["next"], time.time())
            row = next(r for r in over["working"] if r["kind"] == "job")
            self.assertEqual((row["agent"], row["mine"], row["chat_title"], row["place"]), (t["id"], False, "Site copy", "Website"))
            chat.busy, chat.user_text = True, "x"
            row = next(r for r in c.overview()["working"] if r["kind"] == "chat")
            self.assertEqual((row["id"], row["title"], row["state"], row["place"]), (f"chat:{chat.id}", "Site copy", "working", "Website"))
            chat._question, chat._questions = asyncio.get_running_loop().create_future(), [{"question": "Which one?"}]
            row = next(r for r in c.overview()["needs"] if r["kind"] == "chat")
            self.assertEqual((row["state"], row["line"]), ("asking", "Which one?"))
            self.assertIn("the chat “Site copy” asks the user: Which one?", c.block())
            chat._question, chat.busy = None, False
            hold.set()
            await self.until(lambda: not hub.crews.of(chat).busy() and not chat.busy and chat.brain.asked)
            row = next(r for r in c.overview()["done"])
            self.assertEqual((row["state"], row["line"]), ("done", "Finished, for its chat to merge"))
        self.run_async(go())

    def test_the_frame_comes_when_something_changed_and_is_what_hello_says(self):
        async def go():
            hub = self.hub()
            hub.conductor.tick()
            await asyncio.sleep(0.15)
            frames = lambda: [e for e in hub.events_seen if e["type"] == "conductor"]  # noqa: E731
            self.assertEqual(len(frames()), 1)
            for _ in range(5):
                hub.conductor.tick()
            await asyncio.sleep(0.15)
            self.assertEqual(len(frames()), 1)  # nothing new, nothing sent
            hub.conductor.ask("Blue?")
            await asyncio.sleep(0.15)
            self.assertEqual(len(frames()), 2)
            self.assertEqual(frames()[-1], hub.hello()["conductor"])
            self.assertEqual(set(frames()[-1]), {"type", "chat", "updates", "counts", "needs", "working", "background", "done", "home", "computers"})
            self.assertEqual(set(frames()[-1]["needs"][0]), {
                "id", "kind", "place", "title", "state", "line", "chat", "chat_title", "agent", "mine", "began", "at", "next", "model", "files", "text", "options",
                "later", "settled", "since", "machine", "computer", "away"})
        self.run_async(go())

    def test_the_projects_the_chats_work_in_are_known(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            chat.brain.workdir = str(self.site)
            hub.conductor.find_projects()
            self.assertEqual([p["name"] for p in hub.conductor.book["places"]], ["Website"])
            self.job(hub, self.app)  # at once, by handing work on
            self.assertEqual({p["name"] for p in hub.conductor.book["places"]}, {"Website", "Recipes"})
            await self.turns(hub, 1)
        self.run_async(go())

    def test_a_message_to_another_chat_and_its_answer(self):
        async def go():
            hub = self.hub()
            c, mine = hub.conductor, hub.conductor.chat
            chat = self.chat(hub)
            chat.title = "Site copy"
            self.assertRaises(ValueError, c.message, "site copy", "Use the new logo")  # not in a turn of its own
            mine.brain.does = [lambda text: (c.message("site copy", "Use the new logo"), "Passed on.")[1], lambda text: "It uses the new logo now."]
            mine.queue("Tell the site chat to use the new logo", False, False)
            await self.turns(hub, 1)
            await self.until(lambda: chat.brain.asked and not chat.busy)
            self.assertEqual(chat.brain.asked, ["Use the new logo"])
            with c.book.changing() as book:
                book["messages"][0]["at"] -= 10
            await self.quiet(hub, 0.6)
            self.assertEqual(len(mine.brain.asked), 2)
            row, = conductor.data_in(strip_status(mine.brain.asked[1]))
            self.assertEqual((row["title"], row["answer"]), ("Site copy", "ok: Use the new logo"))
            self.assertEqual(self.told(), [("Site copy", "It uses the new logo now.")])
            self.assertEqual(c.book["messages"], [])
            self.assertEqual([r["text"] for r in c.read_chat(chat.id[:6])["rows"]], ["Use the new logo", "ok: Use the new logo"])
            self.assertRaises(KeyError, c.read_chat, "nothing like it")
            self.assertEqual([r["title"] for r in c.chats()], ["Site copy"])
        self.run_async(go())

    def test_a_long_quiet_conversation_is_compacted_once(self):
        async def go():
            hub = self.hub()
            c, chat, began = hub.conductor, hub.conductor.chat, []
            chat.start_compact = lambda: began.append(1) or ""
            chat.brain.context, chat.brain.session_id, chat.updated = (150_000, 200_000), "s1", time.time()
            c.tick()
            self.assertEqual(began, [])  # just used
            chat.updated -= 600
            for _ in range(4):
                c.tick()
            self.assertEqual(began, [1])  # it didn't get smaller: not over and over
            chat.brain.context = (20_000, 200_000)
            c.tick()
            chat.brain.context = (230_000, 1_000_000)
            chat.updated = time.time() - 600
            c.tick()
            self.assertEqual(began, [1, 1])
        self.run_async(go())

    def test_a_long_journal_goes_on_in_a_new_file(self):
        async def go():
            hub = self.hub()
            c, chat = hub.conductor, hub.conductor.chat
            for n in range(3):
                chat.queue(f"message {n}", False, False)
                await self.turns(hub, n + 1)
            files = lambda: len(list((self.tmp / "journals").glob(f"{chat.id}*")))  # noqa: E731
            with patch.object(c, "ROLL_BYTES", 10):
                chat.updated = time.time() - 600
                with patch("vision.conductor.os.replace", side_effect=PermissionError("open elsewhere")):  # as Windows has it
                    c.tick()
                self.assertEqual((files(), chat.journal.path.exists(), in_use(chat.journal.path)), (1, True, True))  # it goes on as it was
                await self.until(lambda: (c.tick(), files() == 2)[1])  # …and is tried again
            chat.queue("and one more", False, False)
            await self.turns(hub, 4)
            again = await self.up_again(hub)
            self.assertEqual([t for r, t in self.rows(again.conductor.chat) if r == "user"], ["message 0", "message 1", "message 2", "and one more"])
            self.assertEqual(list(again.chats), [chat.id])
            self.assertEqual(again.conductor.chat.brain.session_id, "s1")
        self.run_async(go())


class HttpTests(_Conducts):
    def test_the_contract(self):
        from fastapi.testclient import TestClient

        for p in (patch("vision.link.LIVE_DIR", self.tmp / "live"), patch.object(server.Hub, "warm_up", lambda self: None)):
            self.stack.enter_context(p)
        hub = self.hub()
        c = hub.conductor
        with TestClient(server.create_app(hub), headers={"Authorization": "Bearer tok"}) as tc:
            over = tc.get("/conductor").json()
            self.assertEqual((over["type"], over["chat"], over["counts"]), ("conductor", c.chat_id, {"needs": 0, "working": 0}))
            self.assertEqual(TestClient(server.create_app(hub)).get("/conductor").status_code, 401)
            for what in ("close", "pin"):
                r = tc.post(f"/chats/{c.chat_id}/{what}", json={"pinned": False})
                self.assertEqual((r.status_code, r.json()["detail"]), (409, {"close": conductor.CANT_CLOSE, "pin": conductor.CANT_UNPIN}[what]))
            place = tc.post("/conductor/places", json={"folder": str(self.site), "about": "The public site"}).json()
            row, = tc.get("/conductor/places").json()
            self.assertEqual((row["id"], row["name"], row["path"], row["about"], row["also"]), (place["id"], "Website", str(self.site), "The public site", []))
            self.assertEqual(tc.post("/conductor/places", json={"folder": "/nowhere/at/all"}).status_code, 409)
            self.assertEqual([Path(f).name for f in tc.get("/conductor/places/beside?q=recipes").json()["folders"]], ["recipes"])
            q = tc.post("/conductor/questions", json={"text": "Blue?", "options": [{"label": "Yes"}], "place": "website", "by": c.chat_id}).json()
            self.assertEqual(tc.post("/conductor/questions", json={"text": "x", "by": "another"}).status_code, 409)  # not another chat's model
            iid = f"question:{q['id']}"
            self.assertTrue(tc.post("/conductor/later", json={"id": iid, "on": True}).json()["later"])
            self.assertEqual(tc.get("/conductor").json()["counts"]["needs"], 0)
            self.assertEqual(tc.post("/conductor/later", json={"id": "question:zz"}).status_code, 404)
            self.assertEqual(tc.post(f"/conductor/questions/{q['id']}/answer", json={"text": ""}).status_code, 409)
            self.assertEqual(tc.post(f"/conductor/questions/{q['id']}/answer", json={"text": "Yes"}).status_code, 200)
            r = tc.post(f"/conductor/questions/{q['id']}/answer", json={"text": "No"})
            self.assertEqual((r.status_code, r.json()["detail"]), (409, "That question is already settled: Yes."))
            self.assertEqual(tc.post("/conductor/questions/q9/dismiss", json={}).status_code, 404)
            q = tc.post("/conductor/questions", json={"text": "Green?"}).json()
            self.assertEqual(tc.post(f"/conductor/questions/{q['id']}/dismiss").status_code, 200)
            end = time.monotonic() + 10
            while (c.chat.busy or not c.chat.brain.asked) and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual([strip_status(t).splitlines()[-1] for t in c.chat.brain.asked], ["Yes"])
            d = tc.post("/conductor/decisions", json={"text": "Dates in full", "place": "website"}).json()
            self.assertIn("Dates in full", tc.get("/conductor/status").json()["text"])
            self.assertEqual(tc.post("/conductor/forget", json={"id": d["id"]}).status_code, 200)
            self.assertEqual(tc.post("/conductor/forget", json={"id": d["id"]}).status_code, 404)
            self.assertEqual(tc.get("/conductor/chats").json(), [])
            self.assertEqual(tc.get("/conductor/chats/x").status_code, 404)
            rows = tc.get(f"/history?chat={c.chat_id}").json()
            self.assertEqual([r["role"] for r in rows if r["role"] == "user"], ["user"])

    def test_a_model_settles_only_what_the_user_answered_to_it(self):
        from fastapi.testclient import TestClient

        for p in (patch("vision.link.LIVE_DIR", self.tmp / "live"), patch.object(server.Hub, "warm_up", lambda self: None)):
            self.stack.enter_context(p)
        hub = self.hub()
        c, said = hub.conductor, []
        with TestClient(server.create_app(hub), headers={"Authorization": "Bearer tok"}) as tc:
            one, two = (tc.post("/conductor/questions", json={"text": text, "by": c.chat_id}).json()["id"] for text in ("Blue?", "Green?"))

            def tries(by):
                return [tc.post(path, json=body).status_code for path, body in (
                    (f"/conductor/questions/{two}/answered", {"text": "Yes", "by": by}), (f"/conductor/questions/{two}/answer", {"text": "Yes", "by": by}),
                    (f"/conductor/questions/{two}/dismiss", {"by": by}))]
            self.assertEqual(tries("another"), [409] * 3)  # another chat's model
            self.assertEqual(tries(c.chat_id), [409] * 3)  # its own, with nothing said by the user
            self.assertEqual(tc.post("/conductor/later", json={"id": f"question:{two}", "by": "another"}).status_code, 409)
            row, = (r for r in tc.get("/conductor").json()["needs"] if r["id"] == f"question:{two}")
            self.assertEqual((row["state"], row["later"], c.chat.brain.asked), ("question", False, []))
            c.chat.brain.does = [lambda text: said.append(tc.post(f"/conductor/questions/{two}/answered", json={"text": "green too", "by": c.chat_id}).status_code) or "ok"]
            tc.post(f"/conductor/questions/{one}/answer", json={"text": "Yes, and green too"})  # the user's: what they say in it counts
            end = time.monotonic() + 10
            while (c.chat.busy or not said) and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual((said, tc.get("/conductor").json()["needs"]), ([200], []))

    def test_turned_off_there_is_none(self):
        from fastapi.testclient import TestClient

        for p in (patch("vision.link.LIVE_DIR", self.tmp / "live"), patch.object(server.Hub, "warm_up", lambda self: None)):
            self.stack.enter_context(p)
        with TestClient(server.create_app(self.hub(on=False)), headers={"Authorization": "Bearer tok"}) as tc:
            self.assertEqual((tc.get("/conductor").status_code, tc.get("/conductor/places").status_code), (404, 404))


class CommandTests(unittest.TestCase):
    def run_it(self, *args, answers=None, **env):
        from vision import cli

        asked = []

        def call(path, body=None, method="", why="", timeout=30, none_on=()):
            asked.append((path, body))
            return (answers or {}).get(path)
        with patch.object(cli, "_serve_call", call), patch.dict(os.environ, {"VISION_CHAT": "c1", "VISION_AGENT": "", **env}), patch.object(cli, "replace_process") as joined:
            out = CliRunner().invoke(cli.app, ["conductor", *args])
        return out, asked, joined

    def test_what_each_asks_of_the_server(self):
        q = {"id": "q1", "job": "ab12"}
        for args, answers, path, body, says in (
            (["status"], {"text": "Nothing is going on."}, "/conductor/status", None, "Nothing is going on."),
            (["status", "--all"], {"text": "x"}, "/conductor/status?everything=1", None, "x"),
            (["decide", "Dates", "in", "full", "--place", "Website"], {"id": "d1", "place": "Website"}, "/conductor/decisions",
             {"text": "Dates in full", "place": "Website", "by": "c1"}, "kept d1 for Website"),
            (["forget", "d1"], {"id": "d1"}, "/conductor/forget", {"id": "d1", "by": "c1"}, "forgot d1"),
            (["updates"], {"updates": "points"}, "/conductor", None, "turning points"),
            (["updates", "only", "the", "end"], {"level": "end"}, "/conductor/updates", {"level": "only the end", "job": "", "by": "c1"}, "only the end"),
            (["updates", "everything", "--job", "ab12"], {"level": "all", "job": "ab12", "title": "Menu"}, "/conductor/updates",
             {"level": "everything", "job": "ab12", "by": "c1"}, "Menu: every step"),
            (["updates", "usual", "--job", "ab12"], {"level": "points", "job": "ab12", "title": "Menu"}, "/conductor/updates",
             {"level": "", "job": "ab12", "by": "c1"}, "Menu: turning points"),
            (["ask", "Blue or green?", "--option", "Blue | calm", "-o", "Green", "--job", "ab12"], q, "/conductor/questions",
             {"text": "Blue or green?", "options": [{"label": "Blue", "detail": "calm"}, {"label": "Green", "detail": ""}], "job": "ab12", "place": "", "by": "c1"}, "asked q1"),
            (["answered", "q1", "blue", "please"], q, "/conductor/questions/q1/answered", {"text": "blue please", "by": "c1"}, "vision agent --continue ab12"),
            (["chats"], [], "/conductor/chats", None, "no other chat is open"),
            (["read", "Site", "copy"], {"title": "Site copy", "folder": "/w", "busy": False, "rows": [{"role": "user", "text": "hi"}]}, "/conductor/chats/Site%20copy", None, "hi"),
            (["message", "Site copy", "use", "it"], {"title": "Site copy"}, "/conductor/chats/Site%20copy/message", {"text": "use it", "by": "c1"}, "sent to “Site copy”"),
            (["place", "forget", "the", "site"], {"name": "Website"}, "/conductor/places", {"forget": "the site", "by": "c1"}, "forgot Website"),
        ):
            out, asked, _ = self.run_it(*args, answers={path: answers})
            self.assertEqual((out.exit_code, asked), (0, [(path, body)]), out.output)
            self.assertIn(says, out.output)
        out, asked, _ = self.run_it("place", "add", ".", "--name", "Site", "--also", "web", answers={"/conductor/places": {"name": "Site", "path": "/w", "also": ["web"]}})
        self.assertEqual(asked[0][1], {"folder": str(Path.cwd().resolve()), "name": "Site", "about": "", "also": ["web"], "by": "c1"})

    def test_a_project_it_doesnt_know_is_looked_for_beside_the_others(self):
        near = {"/conductor/places?q=budget": [], "/conductor/places/beside?q=budget": {"folders": ["/code/budget"]}}
        self.assertIn("/code/budget", self.run_it("places", "budget", answers=near)[0].output)
        out = self.run_it("places", "budget", answers={**near, "/conductor/places/beside?q=budget": {"folders": []}})[0]
        self.assertIn("no project is called budget", out.output)
        self.assertEqual(out.exit_code, 0)  # an answer, not a failure: the chat would show it as a command that failed

    def test_bare_it_opens_the_chat_only_where_somebody_is(self):
        out, asked, joined = self.run_it(answers={"/conductor/status": {"text": "Needs you"}})
        self.assertIn("Needs you", out.output)
        joined.assert_not_called()
        out, asked, _ = self.run_it("decide", "x", VISION_AGENT="1")  # an agent's shell
        self.assertEqual((asked, out.exit_code != 0), ([], True))


if __name__ == "__main__":
    unittest.main()
