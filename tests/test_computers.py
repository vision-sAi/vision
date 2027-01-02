"""One Conductor for several computers (vision/computers.py): two Visions in one process, joined by a connection that can be
cut at any point. What each knows of the other, whose agent runs where, and what becomes of it all while one is away."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import shutil
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_conductor import _Conducts
from test_crew import git, make_repo
from test_runs import ASKS, DONE, LOOKED, FakeWorker
from typer.testing import CliRunner

from vision import computers, push, scheduled, server
from vision.computers import Away, FarClient, Pipe, call_app, slug_of
from vision.procs import WINDOWS
from vision.projects import strip_status, unwrap_turn


class _Wire:
    """The network between the two: `cut` ends what is connected, and nothing connects until `mend`."""

    def __init__(self):
        self.up, self.far, self.ends = True, {}, []
        self.lose = None  # a word said to the helper after which the line goes, before it is answered
        self.dead = False  # nothing gets through, and nobody has noticed yet

    async def connect(self, computer) -> None:
        helper = self.far.get(computer.machine)
        if not self.up or helper is None:
            raise OSError("no route to host")
        if not helper.helping.authorized(computer.link["key"]):
            from websockets.exceptions import ConnectionClosedError
            from websockets.frames import Close

            raise ConnectionClosedError(Close(4401, "not linked"), None)
        here, there = asyncio.Queue(), asyncio.Queue()
        self.ends += [here, there]

        async def words(q):
            while (text := await q.get()) is not None:
                yield text

        async def to_home(text):
            if not self.dead:
                await here.put(text)

        async def to_helper(text):
            if not self.dead:
                await there.put(text)
            if self.lose and f'"do": "{self.lose}"' in text:
                self.lose = None
                self.cut()
        serving = asyncio.create_task(helper.helping.serve(to_home, words(there)))
        try:
            await computer.hold(to_helper, words(here))
        finally:
            there.put_nowait(None), here.put_nowait(None)
            with contextlib.suppress(Exception):
                await serving

    def cut(self) -> None:
        self.up = self.dead = False
        for q in self.ends:
            q.put_nowait(None)
        self.ends = []


class _App:
    """An app connected to one of the two."""

    def __init__(self):
        self.got: list[dict] = []

    async def send_json(self, frame: dict) -> None:
        self.got.append(frame)

    def of(self, kind: str) -> list[dict]:
        return [f for f in self.got if f.get("type") == kind]


class _Two(_Conducts):
    """`home`, whose Conductor it is, on the computer Desk, and `far` on Studio."""

    def setUp(self):
        super().setUp()
        self.wire, self.shop = _Wire(), make_repo(self.tmp / "far" / "code" / "shop")
        (self.shop / "README.md").write_text("# Shop\n\nThe little shop.\n"), git(self.shop, "add", "."), git(self.shop, "commit", "-qm", "readme")
        wire = self.wire
        for p in (patch.object(computers.Computer, "_connect", lambda c: wire.connect(c)), patch.object(computers, "RETRY_S", 0.05),
                  patch.object(computers.Computers, "_grant", self._grant), patch.object(server, "UPLOAD_DIR", self.tmp / "uploads"),
                  patch.object(server.Hub, "warm_up", lambda self: None)):
            self.stack.enter_context(p)

    def _grant(self, urls, token, called):
        helper = next((h for h in self.wire.far.values() if self.wire.up and h.hub.token == token), None)
        if helper is None:
            raise ValueError(f"Desk couldn't reach {called}")
        return {**helper.helping.grant("m-desk", "Desk"), "url": urls[0]}

    def vision(self, name: str, **brain):
        """One of the two, with a place of its own on disk (the other may be made before or after it)."""
        own = self.tmp / name.lower()
        with patch("vision.conductor.FOLDER", own / "conductor"), patch("vision.turnjournal.JOURNAL_DIR", own / "journals"):
            hub = self.hub(**brain)
        hub.conductor.computers.me = {"machine": f"m-{name.lower()}", "name": name}
        hub.token = f"tok-{name.lower()}"
        if name != "Desk":
            self.wire.far[f"m-{name.lower()}"] = hub.conductor
        server.create_app(hub)
        hub.events = asyncio.Queue()
        hub.pumping = asyncio.create_task(self._pump(hub))
        self.stack.callback(hub.conductor.computers.stop)
        return hub

    async def _pump(self, hub):
        """What the server does with its events (Hub.pump), for the apps in hub.clients."""
        while True:
            ev = await hub.events.get()
            for ws in list(hub.clients):
                await ws.send_json(ev)

    async def two(self, link=True, **brain):
        home, far = self.vision("Desk", **brain), self.vision("Studio", **brain)
        if link:
            await self.link(home)
        return home, far

    async def link(self, home, token="tok-studio"):
        return await home.conductor.computers.link(["http://studio:8765"], token)

    def there(self, home):
        return next(iter(home.conductor.computers), None) or next(iter(home.conductor.computers.all.values()))

    async def cut(self, home, far):
        self.wire.cut()
        await self.until(lambda: not self.there(home).online and not far.conductor.helping.online, "the connection is still there")

    async def mend(self, home):
        self.wire.up = True
        self.there(home).try_now()
        await self.until(lambda: self.there(home).online, "it isn't back")

    async def start(self, hub, folder, title="Fix", task="Fix it", **more) -> dict:
        return await asyncio.to_thread(self.job, hub, folder, title, task, **more)

    async def do(self, fn, *args, **more):
        return await asyncio.to_thread(fn, *args, **more)

    async def ask(self, hub, method, path, body=None):
        """What an app gets that asks `hub` for something: (status, json)."""
        path, _, query = path.partition("?")
        got = await call_app(hub.app, hub.token, method, path, query, base64.b64encode(json.dumps(body).encode()).decode() if body is not None else "", "application/json")
        return got["status"], json.loads(base64.b64decode(got["body"]) or b"null")

    async def until(self, true, what="it never happened", seconds=10):
        await super().until(true, what, seconds)

    def prompts(self, hub):
        return [strip_status(unwrap_turn(t)[1] if unwrap_turn(t) else t) for t in hub.conductor.chat.brain.asked]


class LinkTests(_Two):
    def test_there_is_one_conductor_that_knows_the_projects_of_both(self):
        async def go():
            home, far = await self.two(link=False)
            for hub, folder in ((home, self.site), (far, self.shop)):
                await self.do(hub.conductor.book.add_place, str(folder))
            far.conductor.book.decide("Prices in euros", "Shop")
            far.conductor.book.ask("Open on Sundays?", [{"label": "Yes", "detail": ""}], "", "Shop")
            self.assertEqual((home.conductor.overview()["computers"], far.hello()["conductor"]["computers"]), ([], []))
            own = far.conductor.chat_id
            got = await self.link(home)
            self.assertEqual(got["added"], {"machine": "m-studio", "name": "Studio", "places": 1, "decisions": 1, "questions": 1, "jobs": 0})
            self.assertEqual([(c["name"], c["home"], c["online"], c["places"]) for c in got["computers"]], [("Desk", True, True, 1), ("Studio", False, True, 1)])
            self.assertEqual({(p["name"], p["path"], p.get("computer")) for p in home.conductor.view_places()},
                             {("Website", str(self.site), "Desk"), ("Shop", f"studio:{self.shop}", "Studio")})
            self.assertIn("Prices in euros", home.conductor.block())
            self.assertIn(f"studio:{self.shop}", home.conductor.block())
            over = home.conductor.overview()
            self.assertEqual(over["home"], {"machine": "m-desk", "name": "Desk", "here": True, "online": True})
            self.assertEqual([r["text"] for r in over["needs"]], ["Open on Sundays?"])
            # On the helper the same chat is there, in the place of its own.
            await self.until(lambda: far.conductor.helping.summary and (far.conductor.helping.overview or {}).get("needs"))
            hello = far.hello()
            ids = [c["chat"] for c in hello["chats"]]
            self.assertIn(home.conductor.chat_id, ids), self.assertNotIn(own, ids)
            self.assertEqual(hello["conductor"]["chat"], home.conductor.chat_id)
            self.assertEqual(hello["conductor"]["home"], {"machine": "m-desk", "name": "Desk", "here": False, "online": True})
            self.assertEqual([r["text"] for r in hello["conductor"]["needs"]], ["Open on Sundays?"])
            self.assertEqual([q["state"] for q in far.conductor.book["questions"]], ["withdrawn"])  # asked once
        self.run_async(go())

    def test_why_one_cant_be_linked(self):
        async def go():
            home, far = await self.two(link=False)
            links = home.conductor.computers
            for urls, token, why in (([], "tok-studio", "needs an address"), (["http://studio"], "", "its key"), (["http://studio"], "wrong", "couldn't reach")):
                with self.assertRaisesRegex(ValueError, why):
                    await links.link(urls, token)
            far.conductor.chat.busy = True
            with self.assertRaisesRegex(ValueError, "just answering something"):
                await self.link(home)
            far.conductor.chat.busy = False
            with self.assertRaisesRegex(ValueError, "That is Studio itself"):
                far.conductor.helping.grant("m-studio", "Studio")
            await self.link(home)
            with self.assertRaisesRegex(ValueError, "linked to the Conductor on Desk already"):
                far.conductor.helping.grant("m-attic", "Attic")
            with self.assertRaisesRegex(ValueError, "works on Studio itself. Unlink that first"):
                home.conductor.helping.grant("m-attic", "Attic")
            self.assertEqual([c["name"] for c in (await self.link(home))["computers"]], ["Desk", "Studio"])  # again: the same one, once
        self.run_async(go())

    def test_what_is_over_there_did_not_come_with_it(self):
        async def go():
            home, far = await self.two(link=False)
            for n, title in enumerate(("Merged", "Asked", "Open"), 1):
                t = await self.start(far, self.shop if title != "Asked" else self.tmp, title)  # (no repository: nothing to merge)
                await self.turns(far, n)
                if title == "Merged":
                    code, said = await self.ask(far, "POST", f"/chats/{far.conductor.chat_id}/agents/{t['id']}/merge", {})
                    self.assertEqual((code, said.get("merged")), (200, True), said)
            self.assertEqual([r["title"] for r in far.conductor.overview()["needs"]], ["Open"])
            self.assertEqual((await self.link(home))["added"]["jobs"], 1)
        self.run_async(go())

    def test_two_computers_of_one_name(self):
        async def go():
            home, far = self.vision("Desk"), self.vision("Studio")
            far.conductor.computers.me["name"] = "Desk"
            await self.link(home)
            c, all_ = self.there(home), home.conductor.computers
            self.assertEqual((all_.slug, c.slug, c.name), ("desk", "desk-2", "Desk"))
            self.assertEqual([all_.where(f"{w}:/x") for w in ("desk", "Desk", "desk-2", "m-studio")], [(None, "/x"), (None, "/x"), (c, "/x"), (c, "/x")])
            with self.assertRaisesRegex(ValueError, "this computer"):
                home.conductor._computer("Desk")
        self.run_async(go())

    def test_what_another_computer_answers_to_the_first_word(self):
        async def go():
            home = self.vision("Desk")
            links, said = home.conductor.computers, []
            self.stack.enter_context(patch.object(computers.Computers, "_grant", GRANT))

            def post(url, token, body):
                said.append(url)
                code, detail = answers[len(said) - 1]
                if code is None:
                    raise OSError("refused")
                raise urllib.error.HTTPError(url, code, "", {}, __import__("io").BytesIO(json.dumps({"detail": detail}).encode()))
            for answers, why in (([(401, "")], "didn't take that key"), ([(404, "not found")], "Update Vision on Attic first"), ([(None, ""), (None, "")], "couldn't reach Attic at a:1 or b:2"),
                                 ([(None, ""), (409, "Conductor is turned off on Attic.")], "^Conductor is turned off on Attic.$")):
                said.clear()
                with patch.object(computers, "_post", post), self.assertRaisesRegex(ValueError, why):
                    await links.link(["http://a:1", "http://b:2/"], "k", "Attic")
            self.assertEqual(links.all, {})
        self.run_async(go())

    def test_linking_is_the_users(self):
        async def go():
            home, far = await self.two(link=False)
            code, said = await self.ask(home, "POST", "/conductor/computers", {"urls": ["http://studio:8765"], "token": "tok-studio", "by": home.conductor.chat_id})
            self.assertEqual((code, "user's to do" in said["detail"]), (409, True))
            code, said = await self.ask(home, "POST", "/conductor/computers", {"urls": ["http://studio:8765"], "token": "tok-studio"})
            self.assertEqual((code, said["added"]["name"]), (200, "Studio"))
            self.assertEqual((await self.ask(home, "GET", "/conductor/computers"))[1]["computers"], said["computers"])
            self.assertEqual((await self.ask(home, "DELETE", "/conductor/computers/m-attic"))[0], 404)
            self.assertEqual(await self.ask(home, "DELETE", "/conductor/computers/m-studio"), (200, {"computers": []}))
            self.assertFalse(far.conductor.away)
        self.run_async(go())

    def test_the_keys_are_for_the_user_alone_to_read(self):
        async def go():
            home, far = await self.two()
            for path in (home.conductor.computers.path, far.conductor.helping.path):
                self.assertEqual(path.stat().st_mode & 0o077, 0 if os.name == "posix" else path.stat().st_mode & 0o077)
            self.assertNotIn(self.there(home).link["key"], json.dumps([home.hello(), far.hello()], default=str))
        self.run_async(go())

    def unlinked(self, where):
        async def go():
            home, far = await self.two()
            own = far.conductor.chat_id
            gate = threading.Event()
            self.workers = [FakeWorker(gate, DONE)]
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            await self.until(lambda: t["id"] in self.there(home).jobs)
            if where == "helper":
                self.assertEqual(await self.ask(far, "DELETE", "/conductor/computers/m-studio"), (200, {"computers": []}))
            elif where == "home":
                await home.conductor.computers.unlink("m-studio")
            else:
                await self.cut(home, far)
                self.assertEqual(await home.conductor.computers.unlink("m-studio"), {"computers": []})
                self.assertTrue(far.conductor.away)  # it hears of it once it can
                self.wire.up = True
                for c in list(home.conductor.computers.all.values()):
                    c.try_now()
            await self.until(lambda: not far.conductor.away and not home.conductor.computers.all, "still linked")
            self.assertIn(own, [c["chat"] for c in far.hello()["chats"]])
            self.assertNotIn(home.conductor.chat_id, [c["chat"] for c in far.hello()["chats"]])
            self.assertEqual((far.hello()["conductor"]["home"]["here"], far.hello()["conductor"]["chat"]), (True, own))
            gate.set()  # its agent is that computer's own again, and comes to its own Conductor
            await self.turns(far, 1)
            self.assertIn("Shelf", self.prompts(far)[0])
            await self.quiet(home, 0.2)
            self.assertEqual((home.conductor.chat.brain.asked, home.conductor.overview()["working"]), ([], []))
            self.assertFalse(far.conductor.helping.authorized("") or far.conductor.helping.home)
            await self.link(home)  # and back
            self.assertTrue(far.conductor.away)
        self.run_async(go())

    def test_unlinked_each_is_on_its_own_again(self):
        self.unlinked("home")

    def test_unlinked_on_the_computer_that_helped(self):
        self.unlinked("helper")

    def test_unlinked_while_it_is_away(self):
        self.unlinked("the home while it is away")

    def test_unlinked_on_the_computer_that_helped_while_the_home_is_away(self):
        async def go():
            home, far = await self.two()
            await self.do(far.conductor.book.add_place, str(self.shop))
            far.conductor.touch()
            await self.until(lambda: self.there(home).places)
            await self.cut(home, far)
            await self.start(home, f"studio:{self.shop}", "Shelf")
            self.assertEqual((await self.ask(far, "DELETE", "/conductor/computers/m-studio")), (200, {"computers": []}))
            self.assertFalse(far.conductor.away)
            self.wire.up = True
            self.there(home).try_now()
            await self.until(lambda: not home.conductor.computers.all, "it is still waited for")
            await self.until(lambda: home.conductor.overview()["done"])
            over = home.conductor.overview()
            self.assertEqual((over["computers"], over["working"], [(r["title"], r["line"]) for r in over["done"]]), ([], [], [("Shelf", "Never started: Studio isn't linked any more")]))
        self.run_async(go())


GRANT = computers.Computers._grant


class JobTests(_Two):
    def test_an_agent_there_reports_here(self):
        async def go():
            home, far = await self.two()
            await self.do(far.conductor.book.add_place, str(self.shop))
            t = await self.start(home, f"studio:{self.shop}", "Shelf", "Build the shelf")
            self.assertEqual((t["computer"], t["machine"], t["home"]), ("Studio", "m-studio", str(self.shop)))
            self.assertEqual(far.crews.find(far.conductor.chat, t["id"])["title"], "Shelf")
            await self.turns(home, 1)
            self.assertEqual(far.conductor.chat.brain.asked, [])  # its own Conductor isn't troubled
            self.assertIn("Shelf", self.prompts(home)[0])
            self.assertIn("vision conductor run <computer>", home.conductor.chat.brain.asked[0])  # how its work is looked at from here
            row, = home.conductor.overview()["needs"]
            self.assertEqual((row["agent"], row["state"], row["machine"], row["computer"], row["away"], row["place"]), (t["id"], "merge", "m-studio", "Studio", False, "Shop"))
            self.assertEqual([title for title, _ in self.told()][:1], [self.told()[0][0]])
            await self.quiet(home, 0.3), await self.quiet(far, 0.3)
            self.assertEqual((len(home.conductor.chat.brain.asked), far.conductor.chat.brain.asked), (1, []))  # once
            # Looked at, gone on with and merged from here.
            code, diff = await self.ask(home, "GET", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/diff")
            self.assertEqual((code, "work.txt" in json.dumps(diff)), (200, True))
            with patch("vision.runs.thread_history", lambda thread, limit=0: [{"role": "user", "text": thread["title"]}]):
                code, rows = await self.ask(home, "GET", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/history")
                self.assertEqual((code, rows["messages"]), (200, [{"role": "user", "text": "Shelf"}]))
                code, session = await self.ask(home, "GET", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/session?limit=5")
                self.assertEqual((code, [(r["role"], r["text"]) for r in session["rows"]], session["total"], "older" in session), (200, [("user", "Shelf")], 1, False))
                _, session = await self.ask(home, "GET", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/session?since={session['rev']}")
                self.assertEqual(session["rows"], [])
                with patch.object(far.conductor.helping.pipe, "does", {k: v for k, v in far.conductor.helping.pipe.does.items() if k != "session"}):
                    for ask, got in (("", ["Shelf"]), ("?since=0", ["Shelf"]), ("?since=1", []), ("?before=0", [])):  # its Vision is an older one
                        _, session = await self.ask(home, "GET", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/session{ask}")
                        self.assertEqual(([r["text"] for r in session["rows"]], session["older"]), (got, "Studio"), ask)
            await self.do(home.crews.tell, home.conductor.chat, t["id"], "Another board")
            await self.turns(home, 2)
            code, said = await self.ask(home, "POST", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/merge", {})
            self.assertEqual((code, said.get("merged")), (200, True), said)
            self.assertTrue((self.shop / "work.txt").exists())
            await self.until(lambda: not home.conductor.overview()["needs"])
        self.run_async(go())

    def test_how_an_agent_there_goes_is_told_here(self):
        from test_posted import _Says

        async def go():
            home, far = await self.two()
            self.workers.append(worker := _Says("Update: The old shelf is out.\nNow the new one.", "Update: The new one holds."))
            home.conductor.chat.brain.does = [lambda text: self.job(home, f"studio:{self.shop}", "Shelf", "Build the shelf") and "On it."]
            home.conductor.chat.queue("Build a shelf in the shop", False, False)
            await self.turns(home, 1)
            rows = lambda hub: [(u["place"], u["title"], u["text"]) for r in hub.conductor.chat.history(200) for u in r.get("updates") or []]  # noqa: E731
            card = lambda: next(r["cards"][0] for r in home.conductor.chat.history(200) if r.get("cards"))  # noqa: E731
            worker.go.release()
            await self.until(lambda: rows(home) == [("Shop", "Shelf", "The old shelf is out.")])
            self.assertEqual((card()["settled"], card()["line"], card()["computer"], card()["since"] > 0), ("", "Now the new one.", "Studio", True))
            worker.go.release()
            await self.until(lambda: len(rows(home)) == 2)
            worker.go.release()
            await self.turns(home, 2)
            self.assertEqual((rows(home)[1:], rows(far)), ([("Shop", "Shelf", "The new one holds.")], []))  # in the one chat there is
            self.assertEqual(card()["settled"], "Finished after 1 minute")
        self.run_async(go())

    def test_its_model_merges_only_what_the_user_asked_for_there_too(self):
        async def go():
            home, far = await self.two()
            t = await self.start(home, f"studio:{self.shop}")
            await self.turns(home, 1)
            code, said = await self.ask(home, "POST", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/merge", {"by": "chat"})
            self.assertEqual(code, 409, said)
            self.assertFalse((self.shop / "work.txt").exists())
        self.run_async(go())

    def test_a_question_of_an_agent_there(self):
        async def go():
            home, far = await self.two()
            self.workers = [worker := FakeWorker(ASKS, DONE)]
            t = await self.start(home, f"studio:{self.shop}")
            await self.turns(home, 1)
            row, = home.conductor.overview()["needs"]
            self.assertEqual((row["state"], row["computer"]), ("question", "Studio"))
            code, _ = await self.ask(home, "POST", f"/chats/{home.conductor.chat_id}/agents/{t['id']}/tell", {"text": "The blue one"})
            self.assertEqual(code, 200)
            await self.turns(home, 2)
            self.assertIn("The blue one", json.dumps(worker.prompts[1]))
            self.assertEqual([r["state"] for r in home.conductor.overview()["needs"]], ["merge"])
        self.run_async(go())

    def test_work_for_a_computer_that_is_off_waits_for_it(self):
        async def go():
            home, far = await self.two()
            await self.do(far.conductor.book.add_place, str(self.shop))
            far.conductor.touch()
            await self.until(lambda: self.there(home).places)
            await self.cut(home, far)
            self.assertEqual([(c["name"], c["online"], c["trouble"]) for c in home.conductor.overview()["computers"]],
                             [("Desk", True, ""), ("Studio", False, "Studio can't be reached right now.")])
            with self.assertRaisesRegex(ValueError, "no project on Studio is known at /nowhere, and studio can't be reached"):
                await self.start(home, "studio:/nowhere")
            t = await self.start(home, f"studio:{self.shop}", "Shelf", "Build the shelf")
            row, = home.conductor.overview()["working"]
            self.assertEqual((row["state"], row["line"], row["away"]), ("queued", "Waits for Studio to be back", True))
            self.assertIn("Shelf (on Studio): Waits for Studio to be back", home.conductor.status())
            await self.do(home.crews.tell, home.conductor.chat, t["id"], "In oak")
            await self.quiet(home, 0.2)
            self.assertEqual((self.built, home.conductor.chat.brain.asked), ([], []))
            await self.mend(home)
            await self.turns(home, 1)
            self.assertEqual(len(self.built), 1)
            self.assertIn("In oak", json.dumps(self.built[0].prompts[0]))
            # And one that has stopped is told once it is there again.
            await self.cut(home, far)
            told = await self.do(home.crews.tell, home.conductor.chat, t["id"], "And a second")
            self.assertEqual((told["state"], told["waits_on"]), ("working", "Studio"))
            await self.mend(home)
            await self.turns(home, 2)
            self.assertIn("And a second", json.dumps(self.built[-1].prompts[-1]))
        self.run_async(go())

    def test_one_that_waits_can_be_called_off(self):
        async def go():
            home, far = await self.two()
            await self.do(far.conductor.book.add_place, str(self.shop))
            far.conductor.touch()
            await self.until(lambda: self.there(home).places)
            await self.cut(home, far)
            one, two = [await self.start(home, f"studio:{self.shop}", n) for n in ("One", "Two")]
            self.assertEqual((await self.do(home.crews.stop, home.conductor.chat, one["id"]))["state"], "idle")
            self.assertEqual((await self.do(home.crews.close, home.conductor.chat, two["id"]))["state"], "resolved")
            await self.mend(home)
            await self.quiet(home, 0.3)
            self.assertEqual((self.built, home.conductor.chat.brain.asked, home.conductor.overview()["working"]), ([], [], []))
            await self.do(home.crews.tell, home.conductor.chat, one["id"], "Do it after all")
            await self.turns(home, 1)
            self.assertEqual(len(self.built), 1)
        self.run_async(go())

    def test_a_connection_that_goes_while_an_agent_is_started_starts_it_once(self):
        async def go():
            home, far = await self.two()
            self.wire.lose = "start"  # it got there, and its answer never came
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            self.assertEqual(t["id"], self.there(home).list()[0]["id"])
            await self.until(lambda: not self.there(home).online)
            await self.mend(home)
            await self.turns(home, 1)
            await self.quiet(home, 0.2)
            self.assertEqual(([x["id"] for x in far.crews.agents(far.conductor.chat)], len(self.built), len(home.conductor.chat.brain.asked)), ([t["id"]], 1, 1))
        self.run_async(go())

    def held(self, name: str, after: bool = False):
        """Something the helper does (`Helping.<name>`) stands still, before or `after` it is done, until `gate` is set."""
        real, entered, gate = getattr(computers.Helping, name), threading.Event(), threading.Event()

        def slow(helping, *a, **k):
            got = real(helping, *a, **k) if after else None
            entered.set(), gate.wait(5)
            return got if after else real(helping, *a, **k)
        self.stack.enter_context(patch.object(computers.Helping, name, slow))
        return entered, gate

    def test_what_is_said_while_the_last_is_passed_on_isnt_lost(self):
        async def go():
            home, far = await self.two()
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            await self.turns(home, 1)
            await self.cut(home, far)
            await self.do(home.crews.tell, home.conductor.chat, t["id"], "In oak")
            await self.do(home.crews.tell, home.conductor.chat, t["id"], "And waxed")
            entered, gate = self.held("_tell")
            self.wire.up = True
            self.there(home).try_now()
            await self.until(entered.is_set)
            more = asyncio.create_task(self.do(home.crews.tell, home.conductor.chat, t["id"], "With a back"))
            await asyncio.sleep(0.1)
            gate.set()
            self.assertNotIn("waits_on", await more)
            await self.turns(home, 2)
            await self.until(lambda: "With a back" in json.dumps([w.prompts for w in self.built]))
            said = json.dumps([w.prompts for w in self.built])
            self.assertIn("In oak\\n\\nAnd waxed", said.replace("\\\\", "\\"))
            self.assertEqual(self.there(home).words, {})
        self.run_async(go())

    def test_what_may_have_got_there_is_said_again_as_it_was(self):
        async def go():
            home, far = await self.two()
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            await self.turns(home, 1)
            self.wire.lose = "tell"  # it gets there, and the answer doesn't come back
            await self.do(home.crews.tell, home.conductor.chat, t["id"], "In oak")
            await self.until(lambda: not self.there(home).online)
            await self.do(home.crews.tell, home.conductor.chat, t["id"], "And waxed")
            self.assertEqual([w["text"] for w in self.there(home).words[t["id"]]], ["In oak", "And waxed"])
            told = []
            real = type(far.crews.of(far.conductor.chat)).tell
            with patch.object(type(far.crews.of(far.conductor.chat)), "tell", lambda crew, ref, text, users=True: told.append(text) or real(crew, ref, text, users)):
                await self.mend(home)
                await self.until(lambda: not self.there(home).words)
            self.assertEqual(told, ["And waxed"])
        self.run_async(go())

    def test_what_is_added_to_one_that_is_just_being_begun(self):
        async def go():
            home, far = await self.two()
            await self.do(far.conductor.book.add_place, str(self.shop))
            far.conductor.touch()
            await self.until(lambda: self.there(home).places)
            await self.cut(home, far)
            t = await self.start(home, f"studio:{self.shop}", "Shelf", "Build the shelf")
            works = threading.Event()
            self.workers = [FakeWorker(works, DONE)]  # at it until it has been told: nothing reaches one that is just stopping
            entered, gate = self.held("_start_it", after=True)
            self.wire.up = True
            self.there(home).try_now()
            await self.until(entered.is_set)
            more = asyncio.create_task(self.do(home.crews.tell, home.conductor.chat, t["id"], "In oak"))
            await self.until(lambda: self.built and self.built[0].prompts)
            await asyncio.sleep(0.1)
            gate.set()
            await more
            works.set()
            await self.until(lambda: "In oak" in json.dumps([w.prompts for w in self.built]), "it never heard of it")
            self.assertEqual(len(far.crews.agents(far.conductor.chat)), 1)
        self.run_async(go())

    def test_one_that_was_cut_short_as_its_copy_was_made_gets_one_all_the_same(self):
        async def go():
            home, far = await self.two()
            await self.do(far.conductor.book.add_place, str(self.shop))
            far.conductor.touch()
            await self.until(lambda: self.there(home).places)
            await self.cut(home, far)
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            # Vision there was asked for it before, and ended between making the copy and writing the agent down.
            crew = far.crews.of(far.conductor.chat, make=True)
            left = await self.do(crew._place, "Shelf", t["id"], True, home=str(self.shop), own=True)
            (Path(left["worktree"]) / "half").write_text("made")
            git(self.shop, "worktree", "lock", left["worktree"])  # as it is while it is being made
            await self.mend(home)
            await self.turns(home, 1)
            now = far.crews.find(far.conductor.chat, t["id"])
            self.assertEqual((now["branch"], now["worktree"], now["note"]), (left["branch"], left["worktree"], ""))
            self.assertFalse((Path(left["worktree"]) / "half").exists() or (self.shop / "work.txt").exists())
        self.run_async(go())

    def test_what_finished_while_the_home_was_away_is_told_when_it_is_back(self):
        async def go():
            home, far = await self.two()
            gate = threading.Event()
            self.workers = [FakeWorker(gate, DONE)]
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            await self.until(lambda: (self.there(home).find(t["id"]) or {}).get("activity") or self.built)
            await self.cut(home, far)
            row, = home.conductor.overview()["working"]
            self.assertTrue(row["away"])
            gate.set()
            await self.until(lambda: far.crews.find(far.conductor.chat, t["id"])["state"] == "ready_for_review")
            await self.quiet(far, 0.3)
            self.assertEqual((home.conductor.chat.brain.asked, far.conductor.chat.brain.asked), ([], []))
            await self.mend(home)
            await self.turns(home, 1)
            await self.quiet(home, 0.3)
            self.assertEqual(len(home.conductor.chat.brain.asked), 1)
        self.run_async(go())

    def test_over_a_restart_of_either(self):
        async def go():
            home, far = await self.two()
            t = await self.start(home, f"studio:{self.shop}", "Shelf")
            await self.turns(home, 1)
            await self.until(lambda: not any(x.name.startswith(("thread-", "crew-")) for x in threading.enumerate()))
            await self.until(lambda: far.crews.find(far.conductor.chat, t["id"]).get("reported"))

            async def again(hub, name):
                hub.conductor.computers.stop(), hub.pumping.cancel()
                hub.post, hub.push, hub.loop = (lambda ev: None), (lambda *a, **k: None), None
                hub.conductor.book.save = lambda: None
                for crew in hub.crews.all.values():
                    crew.suspend()
                for chat in hub.chats.values():
                    if chat.journal:
                        chat.journal.release()
                        chat.journal = None
                new = self.vision(name)
                with patch("vision.turnjournal.JOURNAL_DIR", self.tmp / name.lower() / "journals"):
                    new.restore_chats() if hasattr(new, "restore_chats") and not new.conductor.chat else None
                new.crews.restore()
                new.conductor.computers.start()
                return new
            self.wire.cut()
            far = await again(far, "Studio")
            self.assertTrue(far.conductor.away)
            self.assertEqual(far.conductor.helping.chat, home.conductor.chat_id)
            self.assertIn(home.conductor.chat_id, [c["chat"] for c in far.hello()["chats"]])  # known while the home is away
            self.assertFalse(far.hello()["conductor"]["home"]["online"])
            await self.mend(home)
            self.assertEqual([x["id"] for x in self.there(home).list()], [t["id"]])
            self.wire.cut()
            old, home = home, await again(home, "Desk")
            self.assertEqual(home.conductor.chat_id, old.conductor.chat_id)
            self.assertEqual([r["agent"] for r in home.conductor.overview()["needs"]], [t["id"]])  # before it is reached
            await self.mend(home)
            await self.quiet(home, 0.3), await self.quiet(far, 0.3)
            self.assertEqual((home.conductor.chat.brain.asked, far.conductor.chat.brain.asked), ([], []))  # brought once is enough
            await self.do(home.crews.merge, home.conductor.chat, t["id"])
            self.assertTrue((self.shop / "work.txt").exists())
        self.run_async(go())

    def test_a_project_that_is_on_both_says_where(self):
        async def go():
            home, far = await self.two()
            other = make_repo(self.tmp / "far" / "code" / "website")
            await self.do(home.conductor.book.add_place, str(self.site)), await self.do(far.conductor.book.add_place, str(other))
            far.conductor.touch()
            await self.until(lambda: self.there(home).places)
            rows = home.conductor.view_places("website")
            self.assertEqual({(r["computer"], r["path"]) for r in rows}, {("Desk", str(self.site)), ("Studio", f"studio:{other}")})
            self.assertIn(f"studio:{other}", home.conductor.block())
            self.assertIn(str(self.site), home.conductor.block())
        self.run_async(go())

    def test_a_model_that_isnt_set_up_there_gives_way(self):
        async def go():
            home, far = await self.two()
            with patch("vision.providers.ready", lambda name, cfg=None: False):
                t = await self.start(home, f"studio:{self.shop}")
                self.assertEqual(t["model"], far.cfg.brain.model)
            await self.turns(home, 1)
        self.run_async(go())

    def test_work_here_is_as_it_was(self):
        async def go():
            home, far = await self.two()
            t = await self.start(home, self.site)
            await self.turns(home, 1)
            row, = home.conductor.overview()["needs"]
            self.assertEqual((row["agent"], row["machine"], row["away"]), (t["id"], "m-desk", False))
            self.assertEqual(far.crews.agents(far.conductor.chat), [])
            self.assertTrue((await self.do(home.crews.merge, home.conductor.chat, t["id"]))["landed"])
        self.run_async(go())


class AppTests(_Two):
    """Conductor's chat in an app that is connected to the helper."""

    async def opened(self, hub):
        ws = _App()
        if hub.conductor.away:
            await hub.conductor.helping.fresh()
        hub.clients.add(ws)
        return ws

    def test_a_message_from_there(self):
        async def go():
            home, far = await self.two()
            ws, chat = await self.opened(far), home.conductor.chat_id
            await far.handle(ws, {"type": "message", "chat": chat, "text": "How is the shop?"})
            await self.turns(home, 1)
            await self.until(lambda: ws.of("done"))
            self.assertEqual(self.prompts(home), ["How is the shop?"])
            self.assertEqual({f["chat"] for f in ws.of("done") + ws.of("start")}, {chat})
            code, rows = await self.ask(far, "GET", f"/history?chat={chat}")
            self.assertEqual((code, [r["role"] for r in rows]), (200, ["user", "assistant"]))
            self.assertEqual((await self.ask(far, "GET", "/conductor"))[1]["chat"], chat)
            code, q = await self.ask(far, "POST", "/conductor/questions", {"text": "Blue?"})
            self.assertEqual((code, home.conductor.book["questions"][-1]["text"]), (200, "Blue?"))
            await self.until(lambda: any(f["needs"] for f in ws.of("conductor")))
            self.assertEqual(ws.of("conductor")[-1]["home"]["here"], False)
        self.run_async(go())

    def test_a_form_goes_to_the_app_there_and_its_answer_back(self):
        async def go():
            home, far = await self.two()
            ws, chat, got = await self.opened(far), home.conductor.chat, []
            form = [{"question": "Which one?", "options": [{"label": "A"}, {"label": "B"}]}]
            chat.brain.does = [lambda text: got.append(chat.brain.on_question(form)) or "ok"]
            await far.handle(ws, {"type": "message", "chat": chat.id, "text": "Pick"})
            await self.until(lambda: ws.of("question"))
            await far.handle(ws, {"type": "answer", "chat": chat.id, "answers": {"Which one?": "B"}})
            await self.until(lambda: got)
            self.assertEqual(got, [{"Which one?": "B"}])
        self.run_async(go())

    def test_with_the_home_away_it_says_so(self):
        async def go():
            home, far = await self.two()
            chat = home.conductor.chat_id
            await self.cut(home, far)
            ws = await self.opened(far)
            await far.handle(ws, {"type": "message", "chat": chat, "text": "Hello?"})
            self.assertEqual([(f["chat"], f["text"]) for f in ws.of("error")], [(chat, "Desk can't be reached right now, and Conductor is there.")])
            self.assertEqual(await self.ask(far, "GET", "/conductor"), (503, {"detail": "Desk can't be reached right now, and Conductor is there."}))
            self.assertEqual((await self.ask(far, "GET", f"/history?chat={chat}"))[0], 503)
            code, known = await self.ask(far, "GET", "/conductor/computers")  # enough to unlink it here
            self.assertEqual((code, [(c["machine"], c["online"]) for c in known["computers"]]), (200, [("m-desk", False), ("m-studio", True)]))
            self.assertEqual(far.hello()["conductor"]["home"]["online"], False)
            self.assertEqual([c["online"] for c in far.hello()["conductor"]["computers"]], [False, True])
        self.run_async(go())

    def test_on_a_line_that_is_dead_nothing_is_lost_without_a_word(self):
        async def go():
            home, far = await self.two()
            ws, chat = await self.opened(far), home.conductor.chat_id
            own = far.task_chat({"chat": far.conductor.chat_id})
            self.wire.dead = True
            with patch.object(computers, "HEARD_S", 0.2):
                await far.handle(ws, {"type": "message", "chat": chat, "text": "Hello?"})
                own.queue("Check the oven", push_title="Oven"), own.remind("Call the baker")
                await self.until(lambda: ws.of("error"))
                self.assertEqual(ws.of("error")[0]["text"], "Desk hasn't answered, so that may not have got there.")
                await self.cut(home, far)
                self.assertEqual([o["do"] for o in far.conductor.helping.owes], ["prompt", "remind"])
            await self.mend(home)
            await self.turns(home, 1)
            await self.until(lambda: not far.conductor.helping.owes)
            self.assertIn("Check the oven", self.prompts(home)[0])
            self.assertIn("Call the baker", json.dumps(home.conductor.chat.history(9)))
        self.run_async(go())

    def test_what_came_due_is_taken_on_once(self):
        async def go():
            home, far = await self.two()
            there = self.there(home)
            there._prompt("Check the oven", "Oven", "w1"), there._prompt("Check the oven", "Oven", "w1")
            await self.turns(home, 1)
            await self.quiet(home, 0.2)
            self.assertEqual(len(home.conductor.chat.brain.asked), 1)
            await self.until(lambda: "w1" in json.loads(there.path.read_text())["heard"])  # over a restart too
        self.run_async(go())

    def test_a_phone_there_can_be_asked_after_the_line_went(self):
        async def go():
            home, far = self.vision("Desk"), self.vision("Studio")
            ws = await self.opened(far)
            far.phones.add(ws)
            await far.handle(ws, {"type": "phone_can", "can": ["timer"]})  # before the two were linked, too
            await self.link(home)
            for _ in range(2):
                await self.until(lambda: home.phone_actions.phones(), "Conductor knows of no phone")
                asked = asyncio.create_task(self.ask(home, "POST", "/phone/action", {"action": "timer", "args": {"minutes": 3}}))
                await self.until(lambda: ws.of("phone_action"))
                self.assertEqual((await self.ask(far, "POST", "/phone/result", {"id": ws.of("phone_action")[-1]["id"], "ok": True, "text": "Set."}))[1], {"ok": True})
                self.assertEqual(await asked, (200, {"text": "Set."}))
                ws.got.clear()
                await self.cut(home, far)
                await self.until(lambda: not home.phone_actions.phones(), "a phone that can't be reached is still asked")
                await self.mend(home)
        self.run_async(go())

    def test_a_window_opens_where_the_app_is(self):
        async def go():
            home, far = await self.two()
            ws, opened = await self.opened(far), []
            with patch.object(server, "open_terminal", lambda chat, folder: opened.append(chat) or "xterm"):
                await far.handle(ws, {"type": "open_terminal", "chat": home.conductor.chat_id})
            self.assertEqual((opened, ws.of("toast")[-1]["text"]), ([home.conductor.chat_id], "Opened in a terminal on the computer."))
            self.assertEqual((list(far._opening), list(home._opening)), ([home.conductor.chat_id], []))
        self.run_async(go())

    def test_its_own_chats_are_untouched(self):
        async def go():
            home, far = await self.two()
            chat, ws = self.chat(far), await self.opened(far)
            await far.handle(ws, {"type": "message", "chat": chat.id, "text": "Hi"})
            await self.until(lambda: chat.brain.asked and not chat.busy)
            self.assertEqual(home.conductor.chat.brain.asked, [])
            self.assertEqual((await self.ask(far, "GET", f"/history?chat={chat.id}"))[0], 200)
            far.conductor.touch()
            # …and Conductor sees it, reads it and sends it something, over there.
            await self.until(lambda: any(c["id"] == chat.id for c in home.conductor.chats()))
            row = next(c for c in home.conductor.chats() if c["id"] == chat.id)
            self.assertEqual(row["computer"], "Studio")
            self.assertEqual((await self.do(home.conductor.read_chat, chat.id))["computer"], "Studio")
            await self.do(home.conductor.message, chat.id, "Ship it", False)
            await self.until(lambda: len(chat.brain.asked) == 2 and not chat.busy)
            self.assertIn("Ship it", chat.brain.asked[1])
            with home.conductor.book.changing() as book:
                book["messages"][0]["at"] -= 5  # (one that was only just sent isn't asked about yet)
            await self.do(home.conductor._replies)
            sent, = home.conductor.book["messages"]
            self.assertEqual((sent["state"], sent["reply"], sent["machine"]), ("back", "ok: Ship it", "m-studio"))
        self.run_async(go())

    def test_an_attached_picture_is_sent_along(self):
        async def go():
            home, far = await self.two()
            ws, there = await self.opened(far), self.tmp / "uploads-desk"
            pic = server.UPLOAD_DIR / "pic.png"
            pic.parent.mkdir(parents=True, exist_ok=True), pic.write_bytes(b"x" * (computers.PIECE + 5))
            take = computers.take_piece

            def elsewhere(**piece):  # (the two have one upload folder here)
                with patch.object(server, "UPLOAD_DIR", there):
                    return take(**piece)
            with patch.object(computers, "take_piece", elsewhere):
                await far.handle(ws, {"type": "message", "chat": home.conductor.chat_id, "text": "Look", "images": [str(pic)]})
                await self.turns(home, 1)
            self.assertEqual((there / "pic.png").read_bytes(), pic.read_bytes())
        self.run_async(go())

    def test_what_was_set_in_the_conductor_that_made_way_goes_to_the_one_there_is(self):
        async def go():
            home, far = await self.two()
            chat = far.task_chat({"chat": far.conductor.chat_id})
            self.assertIsInstance(chat, computers.HomesChat)
            chat.remind("Call the baker")
            await self.until(lambda: any("Call the baker" in json.dumps(r) for r in home.conductor.chat.history(9)))
            await self.cut(home, far)
            chat.queue("Check the oven", push_title="Oven")
            self.assertEqual(home.conductor.chat.brain.asked, [])
            await self.mend(home)
            await self.turns(home, 1)
            self.assertIn("Check the oven", home.conductor.chat.brain.asked[0])
        self.run_async(go())

    def test_a_phone_hears_of_it_once(self):
        async def go():
            home, far = await self.two()
            only = []
            far.push = lambda title, body, chat="", **more: only.append((title, chat, more.get("only")))
            with patch.object(push, "devices", lambda path=None: [{"token": "both"}, {"token": "studio"}]):
                sealed = [computers._seal("both")]
                with patch.object(computers, "_seal", computers._seal):
                    far.conductor.helping._push("Shelf is done", "", sealed, {})
            self.assertEqual(only, [("Shelf is done", home.conductor.chat_id, {"studio"})])
        self.run_async(go())

    def test_a_question_is_told_to_each_phone_once_after_its_own_wait(self):
        async def go():
            home, far = self.vision("Desk"), self.vision("Studio")
            desk = [{"token": "both"}, {"token": "slow", "prefs": {"ask_after": 300}}]
            studio = [{"token": "both"}, {"token": "studio"}, {"token": "patient", "prefs": {"ask_after": 300}}, {"token": "never", "prefs": {"ask_after": -1}}]
            told = []
            far.push = lambda title, body, chat="", **more: told.append((title, chat, more.get("kind"), more.get("only")))
            with patch.object(push, "devices", lambda path=None: desk):
                await self.link(home)
                chat = home.conductor.chat
                chat.brain.does = [lambda text: chat.brain.on_question([{"question": "Which one?", "options": [{"label": "A"}]}]) and "ok"]
                chat.queue("Pick", False, False)
                await self.until(lambda: far.conductor.helping.asking() and far.conductor.helping.asking()._questions)
                at = chat._asked
                self.assertEqual([only for c, _, only in home.asks_to_push(now=at + 61)], [{"both"}])
                home.push_ask(chat, chat._questions, {"both"}), home.push_ask(chat, chat._questions, {"slow"})
                await asyncio.sleep(0.1)
                self.assertEqual(told, [])  # the home's are the home's
            with patch.object(push, "devices", lambda path=None: studio):
                self.assertEqual(far.asks_to_push(now=at + 30), [])
                for after, whom in ((61, {"studio"}), (120, None), (301, {"patient"}), (9999, None)):
                    due = far.asks_to_push(now=at + after)
                    self.assertEqual([only for _, _, only in due], [whom] if whom else [])
                    for one in due:
                        far.push_ask(*one)
                self.assertEqual(told, [("Conductor has a question", chat.id, "ask", {"studio"}), ("Conductor has a question", chat.id, "ask", {"patient"})])
                chat.answer({"Which one?": "A"})
                await self.idle(chat)
                await self.until(lambda: not far.conductor.helping.asking()._questions)
                self.assertEqual(far.asks_to_push(now=at + 99999), [])
        self.run_async(go())


class RunTests(_Two):
    def test_a_command_there_by_both_computers_rules(self):
        async def go():
            home, far = await self.two()
            run = home.conductor.run
            got = await self.do(run, "studio", "basename $PWD; exit 3", str(self.shop))
            self.assertEqual((got["output"].strip(), got["code"]), ("shop", 3))
            with self.assertRaisesRegex(ValueError, "no other computer is called attic: there is studio"):
                await self.do(run, "attic", "ls")
            with self.assertRaisesRegex(ValueError, "is this computer"):
                await self.do(run, "Desk", "ls")
            for hub in (home, far):
                brain = hub.conductor.chat.brain.cfg
                brain.denied_tools, before = ["Bash(rm:*)"], brain.denied_tools
                with self.assertRaisesRegex(ValueError, "don't allow it"):
                    await self.do(run, "studio", "rm x", str(self.shop))
                brain.denied_tools, brain.ask_tools = before, ["Bash(git push:*)"]
                with self.assertRaisesRegex(ValueError, "asked first"):  # nobody is there to be asked
                    await self.do(run, "studio", "git push", str(self.shop))
                brain.ask_tools = []
            home.conductor.chat.brain.cfg.mode = "plan"
            with self.assertRaisesRegex(ValueError, "plan mode"):
                await self.do(run, "studio", "ls")
            self.assertEqual((await self.do(run, "studio", "echo hi", "", False))["output"].strip(), "hi")  # the user's own
        self.run_async(go())

    def test_what_asks_first_is_asked_in_the_users_turn(self):
        async def go():
            home, far = await self.two()
            far.conductor.chat.brain.cfg.ask_tools = ["Bash(echo:*)"]
            chat, got = home.conductor.chat, []

            def tries(text):
                try:
                    got.append(home.conductor.run("studio", "echo hi", str(self.shop))["output"].strip())
                except ValueError as e:
                    got.append(str(e))
                return "ok"
            for pick in ("Yes", "No"):
                chat.brain.does = [tries]
                await home.handle(_App(), {"type": "message", "chat": chat.id, "text": "Say hi"})
                await self.until(lambda: chat._question is not None)
                self.assertIn("Run this on Studio?", chat._questions[0]["question"])
                chat.answer({chat._questions[0]["question"]: pick})
                await self.idle(chat)
            self.assertEqual(got[0], "hi")
            self.assertNotEqual(got[1], "hi")
        self.run_async(go())

    def test_a_shell_there_is_conductors_too(self):
        async def go():
            home, far = await self.two()
            show = ("echo $env:VISION_CHAT $env:VISION_FAR; (Get-Command claude -ErrorAction SilentlyContinue).Source" if WINDOWS
                    else "echo $VISION_CHAT $VISION_FAR; command -v claude")
            with patch.dict(os.environ, {"VISION_CHAT": "", "VISION_FAR": ""}):
                got = (await self.do(home.conductor.run, "studio", show))["output"].split()
                self.assertEqual(got[:2], [home.conductor.chat_id, "1"])
                self.assertTrue(len(got) < 3 or "shim" in got[2] or str(Path(got[2]).parent) != str(Path(shutil.which("claude") or "/x").parent), got)
                self.assertNotIn(home.conductor.chat_id, (await self.do(home.conductor.run, "studio", show, "", False))["output"])  # the user's own
        self.run_async(go())

    def test_a_file_is_copied_by_the_rules_for_reading_it(self):
        async def go():
            home, far = await self.two()
            key = self.tmp / "far" / "secret" / "key.pem"
            key.parent.mkdir(parents=True), key.write_text("k")
            copy, rule = home.conductor.copy, f"Read({key.parent}/**)"
            for hub in (home, far):
                cfg = hub.conductor.chat.brain.cfg
                cfg.denied_tools, before = [rule], cfg.denied_tools
                with self.assertRaisesRegex(ValueError, "not copied: the user's rules don't allow it"):
                    await self.do(copy, f"studio:{key}")
                if hub is home:
                    with self.assertRaisesRegex(ValueError, "not copied"):
                        await self.do(copy, str(key), "studio")
                cfg.denied_tools, cfg.ask_tools = before, [rule]
                with self.assertRaisesRegex(ValueError, "not copied: .*asked first"):
                    await self.do(copy, f"studio:{key}")
                self.assertEqual(Path(await self.do(copy, f"studio:{key}", "", False)).read_text(), "k")  # the user's own
                cfg.ask_tools = []
            home.conductor.chat.brain.cfg.mode = "plan"
            with self.assertRaisesRegex(ValueError, "nothing is copied until the plan"):
                await self.do(copy, f"studio:{key}")
        self.run_async(go())

    def test_files_go_both_ways(self):
        async def go():
            home, far = await self.two()
            (self.shop / "plan.pdf").write_bytes(data := os.urandom(computers.PIECE * 2 + 7))
            here = await self.do(home.conductor.copy, f"studio:{self.shop / 'plan.pdf'}")
            self.assertEqual((Path(here).read_bytes() == data, here.endswith("-plan.pdf")), (True, True))
            there = await self.do(home.conductor.copy, str(self.site / "README.md") if (self.site / "README.md").exists() else here, "studio")
            self.assertTrue(there.startswith("studio:") and Path(there.partition(":")[2]).is_absolute() and Path(there.partition(":")[2]).is_file())
            with self.assertRaisesRegex(ValueError, "no file"):
                await self.do(home.conductor.copy, "studio:/nowhere.txt")
            self.assertRaises(ValueError, computers.take_piece, "../../x", "a", "", True)
            self.assertEqual(Path(computers.take_piece("0" * 8, "../../etc/passwd", "", True)).parent, computers.files_dir())
        self.run_async(go())

    def test_over_http_only_for_its_own_model(self):
        async def go():
            home, far = await self.two()
            self.assertEqual((await self.ask(home, "POST", "/conductor/run", {"computer": "studio", "command": "ls", "by": "another"}))[0], 409)
            code, got = await self.ask(home, "POST", "/conductor/run", {"computer": "studio", "command": "echo hi", "by": home.conductor.chat_id})
            self.assertEqual((code, got["output"].strip(), got["code"]), (200, "hi", 0))
            await self.cut(home, far)
            self.assertEqual(await self.ask(home, "POST", "/conductor/run", {"computer": "studio", "command": "ls"}),
                             (409, {"detail": "Studio can't be reached right now. That has to wait until it is back."}))
        self.run_async(go())


class PipeTests(unittest.TestCase):
    def test_calls_and_news(self):
        async def go():
            a_in, b_in, heard, logs = asyncio.Queue(), asyncio.Queue(), [], []

            async def words(q):
                while (text := await q.get()) is not None:
                    yield text

            def fails():
                raise KeyError("x")

            def breaks():
                raise TypeError("oops")
            a = Pipe(b_in.put, {}, {}, "B")
            b = Pipe(a_in.put, {"add": lambda x, y: x + y, "fails": fails, "breaks": breaks, "slow": lambda: time.sleep(0.3)},
                     {"news": lambda n: heard.append(n), "bad": breaks}, "A", logs.append)
            runs = [asyncio.create_task(a.run(words(a_in))), asyncio.create_task(b.run(words(b_in)))]
            self.assertEqual(await a.ask("add", x=1, y=2), 3)
            self.assertEqual(await asyncio.to_thread(a.ask_now, "add", 5, x="a", y="b"), "ab")
            for what, error in (("fails", KeyError), ("breaks", ValueError), ("nothing", ValueError)):
                with self.assertRaises(error):
                    await a.ask(what)
            with self.assertRaises(Away):
                await a.ask("slow", 0.05)
            a.tell("bad")
            for n in range(5):
                a.tell("news", n=n)
            await a.ask("add", x=0, y=0)
            self.assertEqual((heard, len(logs)), ([0, 1, 2, 3, 4], 2))
            waiting = asyncio.create_task(a.ask("slow"))
            await asyncio.sleep(0.05)
            b_in.put_nowait(None), a_in.put_nowait(None)
            with self.assertRaises(Away):
                await waiting
            await asyncio.wait(runs, timeout=3)
            with self.assertRaises(Away):
                await a.ask("add", x=1, y=1)
            a.tell("news", n=9)  # lost, and no harm done
        asyncio.run(asyncio.wait_for(go(), 20))

    def test_names_before_a_path(self):
        self.assertEqual([slug_of(n) for n in ("Studio", "My Mac mini", "D", "", "Büro")], ["studio", "my-mac-mini", "d-pc", "computer", "b-ro"])
        self.assertEqual(slug_of("Studio", {"studio"}), "studio-2")


class SocketTests(_Conducts):
    """Two servers on real ports: what the connection itself does."""

    async def up(self, name, port=0):
        import uvicorn

        own = self.tmp / name.lower()
        with patch("vision.conductor.FOLDER", own / "conductor"), patch("vision.turnjournal.JOURNAL_DIR", own / "journals"):
            hub = self.hub()
        hub.conductor.computers.me = {"machine": f"m-{name.lower()}", "name": name}
        hub.token = f"tok-{name.lower()}"
        s = uvicorn.Server(uvicorn.Config(server.create_app(hub), port=port, log_level="error", ws="websockets-sansio"))
        s.install_signal_handlers = lambda: None
        s.capture_signals = contextlib.nullcontext
        task = asyncio.create_task(s.serve())
        await self.until(lambda: s.started)
        return hub, s, task, s.servers[0].sockets[0].getsockname()[1]

    def setUp(self):
        super().setUp()
        for p in (patch("vision.link.LIVE_DIR", self.tmp / "live"), patch.object(server.Hub, "warm_up", lambda self: None), patch.object(computers, "RETRY_S", 0.2)):
            self.stack.enter_context(p)

    def test_over_the_network(self):
        self.shop = make_repo(self.tmp / "far" / "shop")

        async def go():
            (home, one, t1, _), (far, two, t2, port) = await self.up("Desk"), await self.up("Studio")
            links = home.conductor.computers
            with self.assertRaisesRegex(ValueError, "didn't take that key"):
                await links.link([f"http://127.0.0.1:{port}"], "wrong", "Studio")
            got = await links.link(["http://127.0.0.1:9", f"http://127.0.0.1:{port}"], "tok-studio", "Studio")
            self.assertEqual(got["added"]["name"], "Studio")
            self.assertEqual(links.get("m-studio").link["urls"][0], f"http://127.0.0.1:{port}")
            t = await asyncio.to_thread(self.job, home, f"studio:{self.shop}")
            await self.turns(home, 1)
            self.assertEqual(home.conductor.overview()["needs"][0]["agent"], t["id"])
            # A key that isn't known there any more, and one that is for nothing but this.
            from websockets.asyncio.client import connect

            async with connect(f"ws://127.0.0.1:{port}/link", additional_headers={"Authorization": "Bearer nope"}) as ws:
                with contextlib.suppress(Exception):
                    await ws.recv()
                self.assertEqual(ws.close_code, 4401)
            self.assertFalse(far.authorized(links.get("m-studio").link["key"]))
            two.should_exit = True
            await t2
            await self.until(lambda: not links.get("m-studio").online)
            one.should_exit = True
            await t1
        self.run_async(go())

    def test_unlinked_there_before_the_home_is_back(self):
        """The key is refused as the connection begins, which has to be told from a computer that can't be reached."""
        async def go():
            (home, one, t1, _), (far, two, t2, port) = await self.up("Desk"), await self.up("Studio")
            links = home.conductor.computers
            await links.link([f"http://127.0.0.1:{port}"], "tok-studio", "Studio")
            far.conductor.helping.leave()  # as DELETE there does when the home can't be told
            await self.until(lambda: not links.all, "it is still waited for")
            self.assertEqual(json.loads(links.path.read_text()), {"computers": []})
            await links.link([f"http://127.0.0.1:{port}"], "tok-studio", "Studio")
            self.assertTrue(links.get("m-studio").online)
            two.should_exit = one.should_exit = True
            await t2, await t1
        self.run_async(go())


class CommandTests(unittest.TestCase):
    """What Conductor's model and the user type."""

    def call(self, args, answer, env=None, **more):
        from vision import cli

        calls = []

        def serve(path, body=None, method="", **k):
            calls.append((path, body, method))
            return answer(path, body) if callable(answer) else answer
        with patch.object(cli, "_serve_call", serve):
            got = CliRunner().invoke(cli.app, args, env={"VISION_CHAT": "", "VISION_AGENT": "", **(env or {})}, **more)
        return got, calls

    def test_a_command_there(self):
        got, calls = self.call(["conductor", "run", "studio", "--dir", "/srv/shop", "make test"], {"output": "ok", "code": 2}, {"VISION_CHAT": "c1"})
        self.assertEqual((got.output, got.exit_code), ("ok\n", 2))
        self.assertEqual(calls, [("/conductor/run", {"computer": "studio", "command": "make test", "folder": "/srv/shop", "by": "c1"}, "")])

    def test_in_a_shell_on_another_computer(self):
        env = {"VISION_CHAT": "c1", "VISION_FAR": "1"}
        for args in (["conductor", "run", "studio", "git push"], ["conductor", "link", "attic:8765", "--token", "k"], ["conductor", "status"], ["agent", "Build it"]):
            got, calls = self.call(args, {}, env)
            self.assertEqual((got.exit_code, calls), (1, []), args)
        got, calls = self.call(["remind", "Look at the build", "--in", "5m"], {"id": "s1", "next_run": time.time() + 300, "title": "Look", "kind": "reminder", "repeat": "once"}, env)
        self.assertEqual(calls[0][1]["chat"], "")  # that computer's own

    def test_linking(self):
        added = {"added": {"name": "Studio", "places": 2, "jobs": 1, "questions": 0, "decisions": 0}}
        got, calls = self.call(["conductor", "link", "studio:8765"], added, input="k3y\n")
        self.assertEqual(got.exit_code, 0, got.output)
        self.assertEqual(calls, [("/conductor/computers", {"urls": ["http://studio:8765"], "token": "k3y", "name": ""}, "")])
        self.assertIn("Conductor works on Studio too now: 2 projects, 1 job came with it", got.output)
        self.assertNotIn("k3y", got.output)
        code = json.dumps({"url": "https://studio.example", "token": "k", "local": "http://10.0.0.2:8765", "name": "Studio"})
        self.assertEqual(self.call(["conductor", "link", code], added)[1][0][1], {"urls": ["https://studio.example", "http://10.0.0.2:8765"], "token": "k", "name": "Studio"})
        got, calls = self.call(["conductor", "link", "studio:8765", "--token", "k"], added, {"VISION_CHAT": "c1"})
        self.assertEqual((got.exit_code, calls), (1, []))

    def test_unlinking(self):
        listed = {"home": {"name": "Desk"}, "computers": [{"name": "Desk", "machine": "a", "home": True, "online": True, "trouble": "", "places": 1},
                                                          {"name": "Studio", "machine": "b", "home": False, "online": False, "trouble": "Studio can't be reached right now.", "places": 2}]}
        got, calls = self.call(["conductor", "unlink", "studio"], listed)
        self.assertEqual((got.output, calls[1]), ("unlinked Studio\n", ("/conductor/computers/b", None, "DELETE")))
        self.assertEqual(self.call(["conductor", "unlink", "desk"], listed)[0].exit_code, 1)
        self.assertIn("Studio  Studio can't be reached right now.  2 projects", self.call(["conductor", "computers"], listed)[0].output)

    def test_an_agent_in_a_folder_there(self):
        from vision import remote

        found = {"id": "ab12cd", "state": "working", "model": "opus", "branch": "", "folder": "/srv/shop", "computer": "Studio", "waits_on": "Studio", "title": "Shelf"}
        with patch.object(remote, "running_server", lambda: {"url": "http://x", "token": "t"}):
            got, calls = self.call(["agent", "Build it", "--dir", "studio:/srv/shop"], found, {"VISION_CHAT": "c1"})
        self.assertEqual(got.exit_code, 0, got.output)
        self.assertEqual(calls[0][1]["folder"], "studio:/srv/shop")
        self.assertIn("agent ab12cd is set to start, on opus, in /srv/shop, on Studio", got.output)
        self.assertIn("Right now it waits for Studio to be back.", got.output)


if __name__ == "__main__":
    unittest.main()
