"""Projects (vision/projects.py): the store, what a project's chat is told, the server's endpoints and
frames, re-tagging after a restart, and the `vision project` commands."""
import json
import os
import tempfile
import unittest

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from held_journals import released_journals
from pathlib import Path
from unittest.mock import patch

from vision import projects
from vision.projects import SETTINGS, ProjectStore, clean, prompt_section

A, B = os.path.abspath("/a"), os.path.abspath("/b")  # what a stored folder becomes: D:\a on Windows


class CleanTest(unittest.TestCase):
    def test_a_goal_is_needed_and_makes_the_title(self):
        with self.assertRaises(ValueError):
            clean({"goal": "  "})
        p = clean({"goal": "Ship the iPhone widget.\nWith tests.", "workdir": "~/x"})
        self.assertEqual(p["title"], "Ship the iPhone widget")
        self.assertEqual(p["workdirs"], [os.path.abspath(os.path.expanduser("~/x"))])
        self.assertEqual((p["status"], p["chat"], p["instructions"]), ("active", "", ""))
        self.assertEqual(p["settings"], SETTINGS)
        long = clean({"goal": "word " * 40})
        self.assertLessEqual(len(long["title"]), projects.TITLE_CHARS + 1)
        self.assertTrue(long["title"].endswith("…"))

    def test_an_edit_keeps_what_it_leaves_out(self):
        p = clean({"goal": "g", "title": "T", "instructions": "be brief", "workdirs": ["/a", "/a", "/b"]})
        self.assertEqual(p["workdirs"], [A, B])
        edited = clean({"instructions": "", "settings": {"max_threads": "5"}}, p)
        self.assertEqual((edited["id"], edited["title"], edited["goal"], edited["instructions"]), (p["id"], "T", "g", ""))
        self.assertEqual(edited["settings"]["max_threads"], 5)
        self.assertEqual(edited["settings"]["notify"], "needs_you")
        self.assertEqual(clean({"settings": {"max_threads": 40}}, p)["settings"]["max_threads"], 40, "no upper limit")

    def test_bad_settings_and_status_are_refused(self):
        for body in ({"goal": "g", "settings": {"max_threads": 0}}, {"goal": "g", "settings": {"notify": "loud"}},
                     {"goal": "g", "status": "gone"}, {"goal": "g", "workdirs": 3}):
            with self.assertRaises(ValueError, msg=body):
                clean(body)
        self.assertNotIn("bogus", clean({"goal": "g", "settings": {"bogus": 1}})["settings"])


class PromptSectionTest(unittest.TestCase):
    def test_the_goal_and_instructions_reach_the_prompt(self):
        self.assertEqual(prompt_section(None), "")
        p = clean({"goal": "Fix the build", "title": "Build", "instructions": "Never push.", "workdirs": ["/a", "/b"]})
        text = prompt_section(p)
        self.assertNotIn("Build", text)  # the title can be written while the first turn runs: it mustn't restart it
        self.assertIn("Goal: Fix the build", text)
        self.assertIn("Never push.", text)
        self.assertIn(f"{A}, {B}", text)

    def test_every_provider_puts_it_in_the_system_prompt(self):
        from vision.persona import system_prompt

        section = prompt_section(clean({"goal": "Fix the build"}))
        self.assertIn("Goal: Fix the build", system_prompt(False, memory="", project=section))
        self.assertNotIn("PROJECT", system_prompt(False, memory=""))


class CoordinatorTest(unittest.TestCase):
    """What the coordinator is told: its rules (system prompt), the live status block (each turn), thread
    reports; and the project memory and the push rule."""

    def test_the_rules_follow_the_settings(self):
        ask = prompt_section(clean({"goal": "g", "settings": {"autonomy": "ask", "max_threads": 5}}))
        self.assertIn("is set to `When asked`", ask)
        self.assertIn("at most 5 at once", ask)
        self.assertIn("vision thread land", ask)
        self.assertIn("Don't land or merge anything on your own", ask)
        free = prompt_section(clean({"goal": "g", "settings": {"autonomy": "free", "updates": "needs_you"}}))
        self.assertIn("You're set to `Merge when done`", free)
        self.assertIn("merge it yourself", free)
        waits = prompt_section(clean({"goal": "g"}))
        self.assertIn("You're set to `Wait for review`", waits)
        self.assertIn("Don't land or merge anything on your own", waits)
        for text in (free, waits):  # neither stops to ask
            self.assertIn("Never end a turn with a question", text)
            self.assertIn("Nobody needs to answer for you to go on", text)
            self.assertNotIn("reports in a row without a word", text)
        self.assertNotIn("Never end a turn with a question", ask)
        self.assertIn(f"After {projects.AUTO_STEPS} reports in a row without a word", ask)
        for text in (ask, free):  # what every scout is told, whatever it may do alone
            self.assertIn("Do what the goal says, then stop.", text)
            self.assertIn("Work is run before it's pushed or becomes a pull request", text)
            self.assertIn("is yours to get going again", text)
            self.assertIn("stopped by hand stays stopped", text)
            self.assertIn("Use as few threads as the work needs.", text)
        landing = prompt_section(clean({"goal": "g", "settings": {"autonomy": "free", "rules": {"land": "does"}}}))
        self.assertIn("merge it yourself", landing)
        self.assertIn("Updates are `needs_you`", free)

    def test_the_status_block_lists_threads_memory_and_library(self):
        p = clean({"goal": "g"})
        threads = [{"id": "a1", "title": "Tests", "state": "working", "activity": "running pytest", "branch": "vision/x/tests-a1"},
                   {"id": "b2", "title": "Docs", "state": "idle", "error": "Which style?", "told": "use the old one"},
                   {"id": "c3", "title": "Old", "state": "resolved"}]
        block = projects.status_block(p, threads, ["- 2026-10-11: SQLite, not Postgres (thread Storage)"],
                                      [{"name": "plan.md", "path": "/w/plan.md"}])
        self.assertTrue(block.startswith(projects.STATUS_OPEN) and block.endswith(projects.STATUS_CLOSE))
        self.assertIn("- a1 · working (running pytest) · Tests · vision/x/tests-a1", block)
        self.assertIn("b2 · idle · Docs · Which style?", block)
        self.assertIn("the user told it directly: “use the old one”", block)
        self.assertIn("Closed: 1 (Old)", block)
        self.assertIn("SQLite, not Postgres", block)
        self.assertIn("plan.md (/w/plan.md)", block)
        paused = projects.status_block({**p, "status": "paused"}, [], [])
        self.assertIn("PAUSED", paused)
        self.assertIn("No threads yet.", paused)
        self.assertEqual(projects.strip_status(block + "\n\nhow's it going?"), "how's it going?")
        self.assertEqual(projects.strip_status("plain"), "plain")

    def test_a_report_shows_one_line_and_carries_the_results(self):
        done = {"id": "a1", "title": "Tests", "state": "ready_for_review", "branch": "vision/x/tests-a1",
                "last_result": {"status": "completed", "summary": "All green.", "changes": ["a.py"], "question": None}}
        stuck = {"id": "b2", "title": "Docs", "state": "idle", "error": "Which style?"}
        text = projects.report_message([done, stuck], step=1)
        note = projects.report_note(text)
        self.assertEqual(note, "2 threads stopped: “Tests” is ready for review · “Docs” stopped: Which style?")
        self.assertIn('"branch": "vision/x/tests-a1"', text)
        self.assertIn('"changes": [', text)
        self.assertNotIn('"question": null', text)  # empty fields stay out
        self.assertEqual(projects.unwrap_turn(text), ("note", note))
        self.assertEqual(projects.unwrap_turn("<vision-project>\nx\n</vision-project>\n\nhi"), ("user", "hi"))
        self.assertIsNone(projects.report_note("[Thread] not one"))
        capped = projects.report_message([done], step=projects.AUTO_STEPS)
        self.assertIn("don't start or continue any thread now", capped)
        alone = projects.report_message([done], step=projects.AUTO_STEPS + 5, alone=True)
        self.assertNotIn("don't start or continue any thread now", alone)  # left on its own, it isn't stopped to ask
        self.assertIn("Review this and decide what's next", alone)

    def test_reports_read_back_from_a_session_as_notes(self):
        from vision.sessions import _append_turn

        out = []
        _append_turn(out, "user", projects.report_message([{"id": "a", "title": "T", "state": "idle", "error": "boom"}], 1))
        _append_turn(out, "assistant", "It broke; I'll look.")
        _append_turn(out, "user", projects.STATUS_OPEN + "\n- x\n" + projects.STATUS_CLOSE + "\n\nand now?")
        self.assertEqual(out, [{"role": "note", "text": "Thread “T” stopped: boom"},
                               {"role": "assistant", "text": "It broke; I'll look."}, {"role": "user", "text": "and now?"}])

    def test_a_plan_window_past_80_percent_warns_while_threads_work(self):
        usage = {"info": {"unifiedWindows": {"five_hour": {"utilization": 0.5}, "seven_day": {"utilization": 0.86}}}}
        working = [{"id": "a1", "title": "Tests", "state": "working"}]
        warning = projects.usage_warning(usage, working)
        self.assertIn("the week at 86%", warning)
        self.assertNotIn("five-hour", warning)
        self.assertEqual(projects.usage_warning(usage, [{"state": "idle"}]), "")  # nothing running: nothing to warn of
        self.assertEqual(projects.usage_warning(None, working), "")
        self.assertIn(warning, projects.status_block(clean({"goal": "g"}), working, [], warning=warning))

    def test_the_push_rule(self):
        self.assertTrue(projects.should_push("needs_you", "review"))
        self.assertTrue(projects.should_push("needs_you", "failed"))
        self.assertFalse(projects.should_push("needs_you", "failed", last="failed"))  # still failing: once is enough
        self.assertTrue(projects.should_push("needs_you", "failed", last="done"))
        self.assertFalse(projects.should_push("needs_you", "done"))
        self.assertTrue(projects.should_push("all", "done"))
        self.assertFalse(projects.should_push("none", "review"))
        self.assertEqual(projects.push_kind({"state": "idle", "last_result": {"status": "blocked"}}), "failed")
        self.assertEqual(projects.push_kind({"state": "ready_for_review"}), "review")

    def test_memory_is_dated_deduped_capped_and_forgettable(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            added = projects.remember(folder, ["Use SQLite.", "  ", "Keep the API v1."], source="thread Storage")
            self.assertEqual(len(added), 2)
            self.assertRegex(added[0], r"^- \d{4}-\d{2}-\d{2}: Use SQLite\. \(thread Storage\)$")
            self.assertEqual(projects.remember(folder, ["use sqlite."]), [])  # already there, whoever said it
            self.assertEqual(len(projects.memory_lines(folder)), 2)
            self.assertTrue((folder / projects.MEMORY_FILE).read_text().startswith("# Project memory"))
            self.assertIn("Use SQLite.", projects.forget(folder, 1))
            with self.assertRaises(IndexError):
                projects.forget(folder, 5)
            with patch.object(projects, "MEMORY_MAX", 300):
                projects.remember(folder, [f"fact number {i} " + "x" * 40 for i in range(10)])
            lines = projects.memory_lines(folder)
            self.assertLessEqual(sum(len(x) + 1 for x in lines), 300)
            self.assertIn("fact number 9", lines[-1])  # the newest kept, the oldest dropped
            with patch.object(projects, "MEMORY_SHOWN", 120):
                shown = projects.memory_shown(lines)
            self.assertEqual(shown[-1], lines[-1])
            self.assertLess(len(shown), len(lines))


class PreviewsTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name) / "p1"
        self.shot = Path(d.name) / "shot.png"
        self.shot.write_bytes(b"png")

    def test_two_kept_in_the_same_instant_have_files_of_their_own(self):
        with patch.object(projects.time, "time", return_value=1_797_800_000.0):
            kept = [projects.add_preview(self.folder, {"id": "aa", "title": "Dealer"}, self.shot, str(n))[0] for n in range(3)]
        self.assertEqual(len({p["path"] for p in kept}), 3)
        self.assertTrue(all(Path(p["path"]).is_file() for p in kept))

    def test_kept_copies_are_capped_and_the_oldest_go(self):
        with patch.object(projects, "PREVIEW_KEEP", 2):
            first, dropped = projects.add_preview(self.folder, {"id": "aa", "title": "Dealer"}, self.shot, "  one\n two ")
            self.assertEqual((first["caption"], dropped), ("one two", []))
            projects.add_preview(self.folder, {"id": "aa", "title": "Dealer"}, self.shot, "two")
            _, dropped = projects.add_preview(self.folder, {"id": "bb", "title": "Chaser"}, self.shot, "")
        self.assertEqual(dropped, [first["path"]])
        self.assertFalse(Path(first["path"]).exists())
        kept = projects.previews(self.folder)
        self.assertEqual([(p["thread"], p["caption"]) for p in kept], [("aa", "two"), ("bb", "")])
        self.assertTrue(all(Path(p["path"]).is_file() for p in kept))
        self.assertEqual(projects.preview_text(kept[1]), "Chaser")

    def test_a_reloaded_chat_gets_its_previews_back_where_they_were(self):
        rows = [{"role": "user", "text": "make him  look dead"}, {"role": "assistant", "text": "On it."},
                {"role": "user", "text": "and the eyes"}, {"role": "assistant", "text": "Clouding them."}]
        now = 1_000_000.0
        recs = [dict(at=now - 50, thread="aa", title="Dealer", caption="skin", path=str(self.shot), after=projects.row_mark(rows[1])),
                dict(at=now - 40, thread="aa", title="Dealer", caption="eyes", path=str(self.shot) + "2", after=projects.row_mark(rows[1])),
                dict(at=now - 30, thread="aa", title="Dealer", caption="gone", path=str(self.shot) + "-missing", after=""),
                dict(at=now - 20, thread="bb", title="Chaser", caption="run", path=str(self.shot) + "3", after="user:not-in-this-chat"),
                dict(at=now - 3 * 86400, thread="bb", title="Chaser", caption="old", path=str(self.shot) + "4", after="user:not-in-this-chat")]
        for n in "234":
            Path(str(self.shot) + n).write_bytes(b"png")
        out = projects.with_previews(rows, recs, now=now)
        self.assertEqual([r.get("text") for r in out],
                         ["make him  look dead", "On it.", "Dealer: skin", "Dealer: eyes", "and the eyes", "Clouding them.", "Chaser: run"])
        self.assertEqual(out[2], {"role": "note", "text": "Dealer: skin", "picture": str(self.shot), "thread": "aa"})
        self.assertEqual(projects.with_previews(out, recs, now=now), out)  # one already there isn't added twice
        # Whitespace laid out differently by a reload still finds its row.
        self.assertEqual(projects.row_mark({"role": "user", "text": "make him look\n dead"}), projects.row_mark(rows[0]))

    def test_the_coordinator_is_told_the_newest_few(self):
        now = 1_000_000.0
        recs = [dict(at=now - 2 * 86400, thread="aa", title="Dealer", caption="stale", path="/p/0.png")]
        recs += [dict(at=now - 120 * (7 - n), thread="aa", title="Dealer", caption=f"pass {n}", path=f"/p/{n}.png") for n in range(1, 8)]
        lines = projects.previews_shown(recs, now=now)
        self.assertEqual(lines[0], "- aa · Dealer · “pass 7” · just now · /p/7.png")
        self.assertEqual(lines[1], "- aa · Dealer · “pass 6” · 2 min ago · /p/6.png")
        self.assertEqual(len(lines), 5)
        self.assertFalse(any("stale" in line for line in lines))
        with patch.object(projects.time, "time", return_value=now):
            block = projects.status_block({"id": "p1"}, [], [], [{"name": "7.png", "path": "/p/7.png"}, {"name": "plan.md", "path": "/p/plan.md"}], shows=recs)
        self.assertIn("- aa · Dealer · “pass 7” · just now · /p/7.png", block)
        self.assertIn("Library (newest): plan.md (/p/plan.md)", block)
        self.assertNotIn("7.png (/p/7.png)", block)

    def test_the_coordinator_is_told_what_to_do_with_a_reaction(self):
        text = prompt_section({"id": "p1", "title": "Cast", "goal": "Dress the dealer", "settings": dict(SETTINGS)})
        self.assertIn("Threads show the user previews as they work", text)
        self.assertIn("pass it on to that thread at once with `vision thread tell <id>", text)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name) / "projects"

    def tearDown(self):
        self.dir.cleanup()

    def test_round_trip_one_folder_each(self):
        s = ProjectStore(self.root)
        a = s.upsert({"goal": "first", "workdir": "/a"})
        b = s.upsert({"goal": "second"})
        self.assertTrue((self.root / a["id"] / "project.json").is_file())
        self.assertFalse(list(self.root.rglob("*.tmp")))
        again = ProjectStore(self.root)
        self.assertEqual({p["id"] for p in again.list()}, {a["id"], b["id"]})
        self.assertEqual(again.get(a["id"])["workdirs"], [A])
        with self.assertRaises(KeyError):
            s.upsert({"id": "nope", "goal": "x"})

    def test_find_takes_a_prefix(self):
        s = ProjectStore(self.root)
        with patch("vision.projects.secrets.token_hex", side_effect=["ab12", "ab34", "cd56"]):
            s.upsert({"goal": "one"})
            s.upsert({"goal": "two"})
            s.upsert({"goal": "three"})
        self.assertEqual(s.find("cd")["goal"], "three")
        self.assertEqual(s.find("ab12")["goal"], "one")
        self.assertIsNone(s.find("zz"))
        with self.assertRaises(ValueError):
            s.find("ab")

    def test_archive_hides_it_and_keeps_its_chat(self):
        s = ProjectStore(self.root)
        p = s.upsert({"goal": "g"})
        s.set_chat(p["id"], "chat1")
        self.assertEqual(s.by_chat("chat1")["id"], p["id"])
        s.archive(p["id"])
        self.assertEqual(s.list(), [])
        self.assertEqual([x["id"] for x in s.list(include_archived=True)], [p["id"]])
        self.assertEqual(s.by_chat("chat1")["id"], p["id"])  # still its chat, for when it's brought back
        self.assertTrue((self.root / p["id"] / "project.json").is_file())  # nothing deleted

    def test_a_broken_file_is_skipped(self):
        (self.root / "bad").mkdir(parents=True)
        (self.root / "bad" / "project.json").write_text("{", encoding="utf-8")
        (self.root / "odd").mkdir()
        (self.root / "odd" / "project.json").write_text(json.dumps({"id": "other", "goal": "g"}), encoding="utf-8")
        self.assertEqual(ProjectStore(self.root).list(), [])


class _Brain:
    """Enough of a brain for a chat: it works where its config says."""

    provider = "claude"

    def __init__(self, cfg, session_id=None, **_):
        self.cfg, self.session_id, self.handoff = cfg, session_id, None
        self.workdir = os.path.abspath(cfg.workdir) if cfg.workdir else os.getcwd()

    def resolved_model(self):
        return self.cfg.model

    def cancel(self):
        pass

    def resume(self, session_id):
        self.session_id = session_id

    def new_session(self):
        self.session_id = None


class ServerTest(unittest.TestCase):
    def setUp(self):
        from vision import server
        from vision.config import Config

        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
        (self.tmp / "work").mkdir()
        for p in (patch.object(projects, "STORE_DIR", self.tmp / "projects"),
                  patch("vision.brain.create_brain", side_effect=lambda cfg, **kw: _Brain(cfg, **kw)),
                  patch("vision.link.LIVE_DIR", self.tmp / "live"),
                  patch.object(server.Hub, "warm_up", lambda self: None),
                  patch("vision.server.warm_soon", lambda brain: None)):
            p.start()
            self.addCleanup(p.stop)
        cfg = Config()
        self.hub = server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False)
        self.server = server
        self.auth = {"Authorization": "Bearer tok"}

    def _drain(self, ws, until, limit=40):
        seen = []
        for _ in range(limit):
            seen.append(ws.receive_json())
            if until(seen[-1]):
                return seen
        raise AssertionError(f"never saw the frame; got {[e['type'] for e in seen]}")

    def test_make_open_edit_and_archive(self):
        from fastapi.testclient import TestClient

        work = str(self.tmp / "work")
        with TestClient(self.server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            self.assertEqual(ws.receive_json()["projects"], [])
            r = tc.post("/projects", json={"goal": "Fix the flaky tests", "workdir": work, "chat": "forged"}, headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            p = r.json()
            self.assertEqual((p["title"], p["workdirs"], p["chat"]), ("Fix the flaky tests", [work], ""))
            self.assertEqual(p["folder"], self.server.tilde(work))
            self.assertEqual(self._drain(ws, lambda ev: ev["type"] == "project")[-1]["project"]["id"], p["id"])
            self.assertEqual(tc.post("/projects", json={"goal": "x", "workdir": str(self.tmp / "nope")}, headers=self.auth).status_code, 400)
            self.assertEqual(tc.post("/projects", json={"goal": ""}, headers=self.auth).status_code, 400)
            self.assertEqual(tc.post("/projects", json={"id": "nope", "goal": "x"}, headers=self.auth).status_code, 404)
            self.assertEqual(tc.get(f"/projects/{p['id'][:3]}", headers=self.auth).json()["id"], p["id"])
            self.assertEqual(tc.get("/projects/zzzz", headers=self.auth).status_code, 404)

            # The phone opens it: a chat in the project's folder, tagged, whose brain knows the goal.
            ws.send_json({"type": "new", "project": p["id"]})
            opened = self._drain(ws, lambda ev: ev["type"] == "chat" and ev.get("opened"))[-1]
            chat = self.hub.chats[opened["chat"]]
            self.assertEqual((opened["project"], opened["workdir"], opened["title"]), (p["id"], work, "Fix the flaky tests"))
            self.assertIn("Goal: Fix the flaky tests", chat.brain.project_prompt)
            self.assertEqual(self.hub.projects.get(p["id"])["chat"], chat.id)
            # Opening it again, from anywhere, finds the same chat.
            self.assertEqual(tc.post(f"/projects/{p['id']}/open", headers=self.auth).json()["chat"], chat.id)
            ws.send_json({"type": "new", "project": p["id"]})
            self.assertEqual(self._drain(ws, lambda ev: ev["type"] == "chat" and ev.get("opened"))[-1]["chat"], chat.id)
            self.assertEqual(len(self.hub.chats), 1)

            # An edit reaches the open chat's prompt and title.
            r = tc.post("/projects", json={"id": p["id"], "instructions": "Never push.", "title": "Flaky"}, headers=self.auth)
            self.assertEqual(r.json()["workdirs"], [work])  # left out of the edit, so kept
            self.assertIn("Never push.", chat.brain.project_prompt)
            self.assertEqual(chat.title, "Flaky")

            # A switch of model keeps the project in the new brain's prompt.
            chat.brain = _Brain(chat.cfg.brain)
            self.assertIn("Never push.", chat.brain.project_prompt)

            # Retired: off the list, but its chat stays its own and still opens.
            tc.post(f"/projects/{p['id']}/checkins", json={"repeat": "daily", "time": "09:00"}, headers=self.auth)
            self.assertEqual(tc.delete(f"/projects/{p['id']}", headers=self.auth).status_code, 200)
            self._drain(ws, lambda ev: ev["type"] == "project_removed" and ev["project"] == p["id"])
            self.assertEqual(tc.get("/projects", headers=self.auth).json(), [])
            retired = tc.get("/projects", params={"all": 1}, headers=self.auth).json()
            self.assertEqual([x["status"] for x in retired], ["archived"])
            self.assertEqual(chat.project, p["id"])
            self.assertIn("Never push.", chat.brain.project_prompt)
            self.assertEqual(tc.post(f"/projects/{p['id']}/open", headers=self.auth).json()["chat"], chat.id)
            self.assertIsNotNone(retired[0]["checkin"]["schedule"])  # kept, skipped while it's retired

            # Brought back: on the list again, as it was.
            r = tc.post(f"/projects/{p['id']}/resume", headers=self.auth)
            self.assertEqual((r.json()["status"], r.json()["chat"]), ("active", chat.id))
            self._drain(ws, lambda ev: ev["type"] == "project" and ev["project"]["id"] == p["id"])
            self.assertEqual([x["id"] for x in tc.get("/projects", headers=self.auth).json()], [p["id"]])

            # Deleted: only once it's retired, and then its chat, check-ins and folder go too.
            self.assertEqual(tc.post(f"/projects/{p['id']}/delete", headers=self.auth).status_code, 409)
            tc.delete(f"/projects/{p['id']}", headers=self.auth)
            r = tc.post(f"/projects/{p['id']}/delete", headers=self.auth)
            self.assertEqual(r.json(), {"deleted": p["id"], "kept": []})
            self._drain(ws, lambda ev: ev["type"] == "chat_closed" and ev["chat"] == chat.id)
            self.assertNotIn(chat.id, self.hub.chats)
            self.assertIsNone(self.hub.schedule.for_project(p["id"]))
            self.assertFalse((self.hub.projects.root / p["id"]).exists())
            self.assertEqual(tc.get(f"/projects/{p['id']}", headers=self.auth).status_code, 404)
            self.assertTrue(Path(work).is_dir())  # its work folder is never touched

    def test_an_open_chat_becomes_a_project_as_it_is(self):
        from fastapi.testclient import TestClient

        work = str(self.tmp / "work")
        with TestClient(self.server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()
            ws.send_json({"type": "new", "workdir": work})
            opened = self._drain(ws, lambda ev: ev["type"] == "chat" and ev.get("opened"))[-1]
            chat = self.hub.chats[opened["chat"]]
            # Nothing said yet and no goal given: nothing to make a project of.
            r = tc.post("/projects/adopt", json={"chat": chat.id}, headers=self.auth)
            self.assertEqual(r.status_code, 409, r.text)
            self.assertEqual(tc.post("/projects/adopt", json={}, headers=self.auth).status_code, 400)
            self.assertEqual(tc.post("/projects/adopt", json={"chat": "nope"}, headers=self.auth).status_code, 404)
            # What the user first asked for is the goal; the chat's title stays; the chat keeps its folder.
            chat._transcript = [{"role": "user", "text": "Fix the flaky server tests,\n  then the slow ones"},
                                {"role": "assistant", "text": "On it."}]
            chat.title = "Flaky tests"
            r = tc.post("/projects/adopt", json={"chat": chat.id, "instructions": "Never push."}, headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            p, c = r.json()["project"], r.json()["chat"]
            self.assertEqual((p["goal"], p["title"], p["workdirs"], p["chat"], p["instructions"]),
                             ("Fix the flaky server tests, then the slow ones", "Flaky tests", [work], chat.id, "Never push."))
            self.assertEqual((c["chat"], c["project"], c["title"]), (chat.id, p["id"], "Flaky tests"))
            self.assertEqual(chat.project, p["id"])
            self.assertIn("Goal: Fix the flaky server tests", chat.brain.project_prompt)
            self.assertIn("Never push.", chat.brain.project_prompt)
            self.assertEqual(self.hub.projects.get(p["id"])["chat"], chat.id)
            self._drain(ws, lambda ev: ev["type"] == "project" and ev["project"]["id"] == p["id"])
            self.assertEqual(len(self.hub.chats), 1)
            # Once is enough.
            r = tc.post("/projects/adopt", json={"chat": chat.id, "goal": "again"}, headers=self.auth)
            self.assertEqual(r.status_code, 409, r.text)
            self.assertIn("Flaky tests", r.json()["detail"])
            # A goal given wins over the conversation; the title comes from it when the chat has none.
            ws.send_json({"type": "new", "workdir": work})
            other = self.hub.chats[self._drain(ws, lambda ev: ev["type"] == "chat" and ev.get("opened"))[-1]["chat"]]
            other.title = ""
            r = tc.post("/projects/adopt", json={"chat": other.id, "goal": "Ship the events endpoint."}, headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual((r.json()["project"]["title"], other.title), ("Ship the events endpoint", "Ship the events endpoint"))

    def test_a_terminals_conversation_is_opened_here_and_adopted(self):
        from fastapi.testclient import TestClient

        from vision.sessions import SessionInfo

        work = str(self.tmp / "work")
        info = SessionInfo(id="abcd1234", provider="claude", title="Flaky tests", last_active=0, cwd=work)
        history = [{"role": "user", "text": "Fix the flaky tests"}, {"role": "assistant", "text": "Sure."}]
        with patch("vision.sessions.find_session", side_effect=lambda provider, sid, **_: info if sid == "abcd" else None), \
                patch("vision.sessions.find_any_session", return_value=None), \
                patch("vision.sessions.session_history", side_effect=lambda provider, sid, *a, **k: history if sid == info.id else []), \
                TestClient(self.server.create_app(self.hub)) as tc:
            r = tc.post("/projects/adopt", json={"session_id": "zzzz", "provider": "claude"}, headers=self.auth)
            self.assertEqual(r.status_code, 404, r.text)
            r = tc.post("/projects/adopt", json={"session_id": "abcd", "provider": "claude"}, headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            p, c = r.json()["project"], r.json()["chat"]
            chat = self.hub.chats[c["chat"]]
            # The conversation carries on here, in its own folder, as the project's chat.
            self.assertEqual((chat.brain.session_id, chat.workdir, chat.title), (info.id, work, "Flaky tests"))
            self.assertEqual((p["goal"], p["title"], p["workdirs"], p["chat"]), ("Fix the flaky tests", "Flaky tests", [work], chat.id))
            self.assertEqual((c["project"], c["session_id"]), (p["id"], info.id))
            self.assertIn("Goal: Fix the flaky tests", chat.brain.project_prompt)
            # Asked again for the same conversation: the chat it already has, which is a project's already.
            r = tc.post("/projects/adopt", json={"session_id": "abcd", "provider": "claude"}, headers=self.auth)
            self.assertEqual(r.status_code, 409, r.text)
            self.assertEqual(len(self.hub.chats), 1)

    def test_a_closed_chat_is_replaced_and_a_missing_folder_falls_back(self):
        import asyncio

        gone = self.tmp / "gone"
        gone.mkdir()
        p = self.hub.projects.upsert({"goal": "g", "workdir": str(gone)})
        gone.rmdir()

        async def go():
            first = await self.hub.open_project_chat(p)
            self.hub.close_chat(first)
            second = await self.hub.open_project_chat(self.hub.projects.get(p["id"]))
            both = await asyncio.gather(self.hub.open_project_chat(p), self.hub.open_project_chat(p))
            return first, second, both

        first, second, both = asyncio.run(go())
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(self.hub.projects.get(p["id"])["chat"], second.id)
        self.assertEqual(both, [second, second])
        self.assertEqual(second.workdir, os.getcwd())  # the folder went: the default one

    def test_send_reaches_a_busy_coordinator_and_queues_once_if_it_cannot_take_it(self):
        import asyncio
        from unittest.mock import Mock

        p = self.hub.projects.upsert({"goal": "Check the build", "workdir": str(self.tmp / "work")})

        async def go():
            chat = await self.hub.open_project_chat(p)
            chat.busy, chat._driver = True, chat.brain
            chat.brain.steer = Mock(side_effect=[True, False])
            with patch.object(chat, "post") as post, patch.object(self.hub, "post"):
                for text in ("Why five runs?", "Check the last log too"):
                    await self.hub.handle(None, {"type": "message", "chat": chat.id, "text": text})
                self.assertEqual([c.args[0] for c in chat.brain.steer.call_args_list], ["Why five runs?", "Check the last log too"])
                post.assert_called_once_with({"type": "steered", "text": "Why five runs?"})
                self.assertEqual(chat.summary()["queued"], ["Check the last log too"])
                # A driver with replay can acknowledge before its write returns.
                chat.brain.take_untaken_steers = lambda: []
                chat.brain.steer = lambda text: chat._steer_landed(text) or True
                await self.hub.handle(None, {"type": "message", "chat": chat.id, "text": "How far along?"})
                self.assertEqual(chat.summary()["sent"], [])
                self.assertEqual(chat.summary()["queued"], ["Check the last log too"])
                # An app that was away for the `steered` frames finds them in the snapshot, until the turn is over.
                self.assertEqual([s["text"] for s in chat.summary()["steers"]], ["Why five runs?", "How far along?"])

        asyncio.run(go())

    def test_two_phones_opening_at_once_get_one_chat(self):
        import asyncio

        p = self.hub.projects.upsert({"goal": "g", "workdir": str(self.tmp / "work")})

        async def go():
            return await asyncio.gather(self.hub.open_project_chat(p), self.hub.open_project_chat(p))

        a, b = asyncio.run(go())
        self.assertIs(a, b)
        self.assertEqual(len(self.hub.chats), 1)

    def _open_while_editing(self, project, *edits):
        """One edit just before each preparation returns. The last edit needs no retry."""
        import asyncio

        prepare = self.hub._prepare_chat
        changes = iter(edits)

        def edited(*args):
            ready = prepare(*args)
            if change := next(changes, None):
                self.hub.projects.upsert({"id": project["id"], **change})
            return ready

        async def go():
            return await asyncio.gather(self.hub.open_project_chat(project), self.hub.open_project_chat(project))

        warmed = []
        with patch.object(self.hub, "_prepare_chat", side_effect=edited) as preparing, \
                patch("vision.providers.settle", return_value=""), \
                patch("vision.server.warm_soon", lambda brain: warmed.append((brain, brain.project_prompt))):
            a, b = asyncio.run(go())
        self.assertIs(a, b)
        self.assertEqual(list(self.hub.chats), [a.id])
        saved = self.hub.projects.get(project["id"])
        self.assertEqual((a.id, a.title), (saved["chat"], saved["title"]))
        self.assertEqual(preparing.call_count, len(edits))
        self.assertEqual(warmed, [(a.brain, prompt_section(saved))])
        return a

    def test_opening_chat_takes_edits_to_the_title_prompt_and_rules(self):
        p = self.hub.projects.upsert({"title": "Old", "goal": "Old goal", "instructions": "Old instructions"})
        chat = self._open_while_editing(p, {"title": "New", "goal": "New goal", "instructions": "New instructions",
                                            "settings": {"rules": {"land": "never"}}})
        self.assertEqual(chat.brain.project_prompt, prompt_section(self.hub.projects.get(p["id"])))
        self.assertIn(projects.LAND_RULE, chat.brain.cfg.denied_tools)
        self.assertNotIn(projects.LAND_RULE, chat.brain.cfg.ask_tools)

    def test_opening_chat_retries_for_folder_model_and_effort_edits(self):
        p = self.hub.projects.upsert({"goal": "g", "workdir": str(self.tmp),
                                      "settings": {"coordinator_model": "opus", "coordinator_effort": "low"}})
        work = str(self.tmp / "work")
        chat = self._open_while_editing(p, {"workdir": work}, {"settings": {"coordinator_model": "sonnet"}},
                                        {"settings": {"coordinator_effort": "high"}}, {"title": "Ready"})
        self.assertEqual((chat.workdir, chat.brain.cfg.model, chat.brain.cfg.effort, chat.title),
                         (work, "sonnet", "high", "Ready"))

    def test_deleted_while_opening_leaves_no_chat(self):
        import asyncio

        from fastapi.testclient import TestClient

        p = self.hub.projects.upsert({"goal": "g", "status": "archived"})
        prepare = self.hub._prepare_chat

        def deleted(*args):
            ready = prepare(*args)
            self.hub.delete_project(p)
            return ready

        with TestClient(self.server.create_app(self.hub)) as tc, patch.object(self.hub, "_prepare_chat", deleted), \
                patch("vision.server.warm_soon") as warm:
            response = tc.post(f"/projects/{p['id']}/open", headers=self.auth)
            self.assertEqual(response.status_code, 404, response.text)
            warm.assert_not_called()
        with self.assertRaises(LookupError):
            asyncio.run(self.hub.open_project_chat(p))
        self.assertFalse(self.hub.chats)
        self.assertFalse(self.hub._project_opening)

    def test_delete_closes_a_chat_opened_since_the_delete_request(self):
        import asyncio

        p = self.hub.projects.upsert({"goal": "g", "status": "archived"})
        chat = asyncio.run(self.hub.open_project_chat(p))
        self.hub.delete_project(p)
        self.assertTrue(chat.closed)
        self.assertFalse(self.hub.chats)


class RestoreTest(unittest.TestCase):
    def test_a_restored_chat_is_its_project_chat_again(self):
        from vision.config import Config
        from vision.server import Hub
        from vision.turnjournal import ChatJournal

        with tempfile.TemporaryDirectory() as tmp, released_journals(), patch("vision.turnjournal.JOURNAL_DIR", Path(tmp)), \
                patch.object(projects, "STORE_DIR", Path(tmp) / "projects"), \
                patch("vision.brain.create_brain", side_effect=lambda cfg, **kw: _Brain(cfg, **kw)):
            store = ProjectStore()
            p = store.upsert({"goal": "Keep going", "workdir": tmp})
            store.set_chat(p["id"], "chat8")  # closed since, and opened again as chat9
            earlier = ChatJournal("chat8", Path(tmp))
            earlier.append("chat", title="Keep going", model="opus", effort="high", session_id=None)
            earlier.append("close")
            store.set_chat(p["id"], "chat9")
            journal = ChatJournal("chat9", Path(tmp))
            journal.append("chat", title="Keep going", model="opus", effort="high", session_id="s1")
            journal.append("base", history=[])
            cfg = Config()
            hub = Hub(cfg, _Brain(cfg.brain), "token", log=lambda *_: None, open_initial=False, journal_enabled=True)
            chat = hub.chats["chat9"]
            self.assertEqual(chat.summary()["project"], p["id"])
            self.assertIn("Goal: Keep going", chat.brain.project_prompt)
            self.assertEqual(hub.hello()["projects"][0]["id"], p["id"])

            # Deleted for good: its chat goes from History too, which would list it from its journal.
            hub.delete_project(p)
            self.assertNotIn("chat9", hub.chats)
            self.assertFalse(journal.path.exists() or earlier.path.exists())


class CliTest(unittest.TestCase):
    def _run(self, *args, answers=()):
        from typer.testing import CliRunner

        from vision import cli

        calls, answers = [], list(answers)

        def call(path, body=None, method="", why=""):
            calls.append((path, body, method))
            return answers.pop(0)

        with patch.object(cli, "_serve_call", side_effect=call):
            result = CliRunner().invoke(cli.app, ["project", *args])
        return result, calls

    def test_new_sends_the_goal_and_this_folder(self):
        p = {"id": "ab12", "title": "Fix it", "goal": "Fix it", "workdirs": [os.getcwd()], "chat": "", "status": "active"}
        result, calls = self._run("new", "Fix", "it", "--title", "Fix it", answers=[p])
        self.assertEqual(result.exit_code, 0, result.output)
        path, body, _ = calls[0]
        self.assertEqual(path, "/projects")
        self.assertEqual((body["brief"], body["title"], body["workdir"]), ("Fix it", "Fix it", os.getcwd()))
        self.assertIn("vision project run ab12", result.output)
        self.assertIn("vision project open ab12", result.output)

    def test_list_edit_and_archive(self):
        p = {"id": "ab12", "title": "Fix it", "goal": "Fix it", "workdirs": ["/w"], "folder": "/w", "chat": "", "status": "active",
             "updated": 0}
        result, calls = self._run("list", "--all", answers=[[p]])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(calls[0][0], "/projects?all=1")
        self.assertIn("Fix it", result.output)
        result, calls = self._run("edit", "ab", "--instructions", "", answers=[p, p])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(calls[0][0], "/projects/ab")
        self.assertEqual(calls[1][1], {"instructions": "", "id": "ab12"})
        result, calls = self._run("archive", "ab", answers=[p])
        self.assertEqual((calls[0][0], calls[0][2]), ("/projects/ab", "DELETE"))
        self.assertIn("archived Fix it", result.output)

    def test_list_shows_each_scout_and_what_it_is_up_to(self):
        scout = {"id": "cd34", "title": "Ship it", "folder": "/s", "status": "active", "updated": 0, "leash": "on_call",
                 "scout": {"name": "Atlas", "hue": 210, "trait": "antenna"}, "mood": "proud", "threads": {"ready_for_review": 2},
                 "checkin": {"schedule": None}}
        plain = {"id": "ab12", "title": "Fix it", "folder": "/w", "status": "active", "updated": 0, "mood": "worried"}
        result, _ = self._run("list", answers=[[scout, plain]])
        self.assertEqual(result.exit_code, 0, result.output)
        for words in ("Atlas", "2 to review", "on call", "Ship it", "Fix it", "something failed", "ab12"):
            self.assertIn(words, result.output)


if __name__ == "__main__":
    unittest.main()
