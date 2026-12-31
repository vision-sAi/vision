import os
"""Scouts: every project's name, colour and trait (projects.suggest_scout), the
mood its buddy is shown in (projects.mood), its activity log, and how the server hands all three out."""
import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_projects import _Brain

from test_carry import _Chats as _ChatsBase

from vision import projects
from vision.projects import (ACTIVITY_KEEP, CHECKIN_PREFIX, PROUD_S, SCOUT_NAMES, TRAITS, ProjectStore,
                             activity, checkin_message, checkin_of, checkins, clean, log_activity, mood,
                             record_checkin, suggest_scout, thread_event, unwrap_turn)
from vision.runs import ProjectThreads


class SuggestTest(unittest.TestCase):
    def test_a_name_nobody_has_the_furthest_hue_and_the_rarest_trait(self):
        others = [{"name": "Atlas", "hue": 205, "trait": "antenna"}, {"name": "Wren", "hue": 30, "trait": "sprout"}]
        s = suggest_scout("Keep the homelab patched", others)
        self.assertIn(s["name"], SCOUT_NAMES)
        self.assertNotIn(s["name"], ("Atlas", "Wren"))
        self.assertIn(s["trait"], ("ears", "curl"))
        gap = min(min(abs(s["hue"] - h), 360 - abs(s["hue"] - h)) for h in (205, 30))
        self.assertGreaterEqual(gap, 60)
        self.assertEqual(suggest_scout("Keep the homelab patched", others), s)  # the same goal, the same scout

    def test_what_is_given_is_kept_and_names_run_out_gracefully(self):
        self.assertEqual(suggest_scout("g", [], {"name": "Bo", "hue": 7, "trait": "curl"}), {"name": "Bo", "hue": 7, "trait": "curl"})
        everyone = [{"name": n} for n in SCOUT_NAMES]
        name = suggest_scout("g", everyone)["name"]
        self.assertTrue(name.endswith(" 2") and name[:-2] in SCOUT_NAMES)

    def test_clean_checks_an_edit(self):
        p = clean({"goal": "g", "scout": {"name": "  Bo  ", "hue": 400, "trait": "ears"}})
        self.assertEqual(p["scout"], {"name": "Bo", "hue": 40, "trait": "ears"})
        self.assertEqual(clean({"scout": {"hue": 10}}, p)["scout"], {"name": "Bo", "hue": 10, "trait": "ears"})
        for bad in ({"name": ""}, {"name": "x" * 40}, {"hue": "red"}, {"trait": "wings"}, "Bo"):
            with self.assertRaises(ValueError, msg=bad):
                clean({"goal": "g", "scout": bad})


class BriefTest(unittest.TestCase):
    def test_when_it_runs_comes_out_of_the_sentence(self):
        cases = {
            "Keep the server tests green, check every morning": ("Keep the server tests green", {"repeat": "daily", "time": "08:00"}),
            "Triage new issues every 2 hours": ("Triage new issues", {"repeat": "every", "every_minutes": 120}),
            "Create 1 new feature every day at 8pm": ("Create 1 new feature", {"repeat": "daily", "time": "20:00"}),
            "Add a feature every 6 hours starting at 8pm": ("Add a feature", {"repeat": "every", "every_minutes": 360, "from": "20:00"}),
            "Every hour from 9am to 11pm, check the site": ("Check the site", {"repeat": "every", "every_minutes": 60, "from": "09:00", "until": "23:00"}),
            "Triage issues hourly between 9 and 5": ("Triage issues", {"repeat": "every", "every_minutes": 60, "from": "09:00", "until": "17:00"}),
            "Every 2 hours from 3 sites gather prices": ("From 3 sites gather prices", {"repeat": "every", "every_minutes": 120}),
            "Read the news weekday mornings": ("Read the news", {"repeat": "weekdays", "time": "08:00"}),
            "Review changes at 9": ("Review changes", {"repeat": "daily", "time": "09:00"}),
            "Summarise HN every weekday at 7:30": ("Summarise HN", {"repeat": "weekdays", "time": "07:30"}),
            "Digest new Rust crates every friday at 5pm": ("Digest new Rust crates", {"repeat": "weekly", "weekday": 4, "time": "17:00"}),
            "Ping me every evening at 6 with what changed": ("Ping me with what changed", {"repeat": "daily", "time": "18:00"}),
            "Every morning, read the news and give me three stories": ("Read the news and give me three stories", {"repeat": "daily", "time": "08:00"}),
            "Fix the flaky tests only when I ask": ("Fix the flaky tests", {"repeat": "off"}),
            "watch this page for a price drop": ("Watch this page for a price drop", {"repeat": "off"}),  # no time said: no schedule
        }
        for text, (goal, reports) in cases.items():
            self.assertEqual(projects.parse_brief(text), {"goal": goal, "reports": reports}, text)

    def test_numbers_and_descriptions_in_the_goal_are_not_schedules(self):
        for text in ("Look at 3 sites for bugs", "Look at 10 open issues", "Review the daily build", "Fix the weekly report",
                     "Check the service at 10.10.10.1", "Read daily news", "Check the weekday report", "Compare hourly rates", "Fix everyday bugs"):
            self.assertEqual(projects.parse_brief(text), {"goal": text, "reports": {"repeat": "off"}})
        self.assertEqual(projects.parse_brief("Review the weekly report every day at 8pm"),
                         {"goal": "Review the weekly report", "reports": {"repeat": "daily", "time": "20:00"}})

    def test_one_off_times_stay_on_the_requested_day(self):
        from datetime import datetime

        with patch("time.time", return_value=datetime(2026, 12, 31, 12).timestamp()):
            for words, day, clock in (("tonight at 9", "2026-12-31", "21:00"),
                                      ("today at 4 PM", "2026-12-31", "16:00"),
                                      ("tomorrow at 8 AM", "2027-01-01", "08:00"),
                                      ("tomorrow evening at 6", "2027-01-01", "18:00"),
                                      ("once at 9 AM", "2027-01-01", "09:00"),
                                      ("at 7:30 tomorrow", "2027-01-01", "07:30"),
                                      ("on 2027-01-03 at noon", "2027-01-03", "12:00")):
                with self.subTest(words=words):
                    brief = projects.parse_brief("Check the build " + words)
                    self.assertEqual(brief, {"goal": "Check the build",
                                             "reports": {"repeat": "once", "date": day, "time": clock}})
                    self.assertEqual(projects.parse_brief(projects.brief_text(**brief)), brief)

    def test_the_words_the_apps_show(self):
        w = lambda text: projects.brief_words(projects.parse_brief(text))  # noqa: E731
        self.assertEqual(w("Fix the tray icon"), "Runs when you start it")
        self.assertEqual(w("Read the news every morning"), "Runs every morning at 8 AM and does this each time")
        self.assertEqual(w("Triage issues hourly"), "Runs every hour (up to 24 times a day) and does this each time")
        self.assertEqual(w("Add a feature every 6 hours from 8pm"), "Runs every 6 hours, starting at 8 PM (up to 4 times a day) and does this each time")
        self.assertEqual(w("Check it every hour from 9am to 11:30pm"),
                         "Runs every hour from 9 AM to 11:30 PM (up to 15 times a day) and does this each time")
        self.assertEqual(w("Digest crates every friday at 5pm"), "Runs every Friday at 5 PM and does this each time")
        self.assertEqual(w("Fix the tests when I ask"), "Runs when you start it")

    def test_the_sentence_to_edit_reads_back_the_same(self):
        for text in ("Add a feature every day at 8pm", "Tidy up every weekday at 7:30", "Digest crates every friday at noon",
                     "Triage issues hourly", "Check it every 45 minutes", "Add one every 6 hours from 8pm",
                     "Watch the site every 2 hours from 9am to 11:30pm", "Back it up every night at 2am", "Fix the tray icon",
                     "Every morning, read the news. Give me three stories."):
            brief = projects.parse_brief(text)
            again = projects.brief_text(brief["goal"], brief["reports"])
            self.assertEqual(projects.parse_brief(again)["reports"], brief["reports"], again)
            self.assertEqual(projects.parse_brief(again)["goal"], brief["goal"], again)
        self.assertEqual(projects.brief_text("Add a feature", {"repeat": "daily", "time": "20:00"}), "Add a feature, every evening at 8 PM")

    def test_the_title_is_the_goals_until_one_is_written_or_given(self):
        p = clean({"goal": "Look into why the tray icon goes missing after the computer sleeps, and fix it"})
        self.assertEqual(p["title_by"], "goal")
        self.assertTrue(p["title"].startswith("Look into why") and p["title"].endswith("…"))
        self.assertEqual(clean({"goal": "Fix the menu"}, p)["title"], "Fix the menu")
        auto = {**p, "title": "Fix the tray icon", "title_by": "auto"}
        self.assertEqual(clean({"instructions": "be brief"}, auto)["title"], "Fix the tray icon")
        self.assertEqual(clean({"goal": "Fix the menu"}, auto)["title_by"], "goal")  # another job: named again
        own = clean({"title": "Tray"}, auto)
        self.assertEqual((own["title_by"], clean({"goal": "Fix the menu"}, own)["title"]), ("user", "Tray"))
        old = {k: v for k, v in p.items() if k != "title_by"}  # from before titles were written
        self.assertEqual(projects.title_by(old), "goal")
        self.assertEqual(projects.title_by({**old, "title": "Mine"}), "user")

    def test_a_written_title_never_replaces_the_users(self):
        with tempfile.TemporaryDirectory() as d:
            s = ProjectStore(Path(d))
            p = s.upsert({"goal": "Look into why the tray icon goes missing"})
            self.assertIsNone(s.set_title(p["id"], "Fix the tray", "another goal"))
            self.assertIsNone(s.set_title(p["id"], "", p["goal"]))
            self.assertEqual(s.set_title(p["id"], "Fix the tray", p["goal"])["title"], "Fix the tray")
            self.assertIsNone(s.set_title(p["id"], "Again", p["goal"]))
            mine = s.upsert({"goal": "Look into it", "title": "Mine"})
            self.assertIsNone(s.set_title(mine["id"], "Theirs", mine["goal"]))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name) / "projects"

    def test_every_project_gets_a_scout_of_its_own(self):
        s = ProjectStore(self.root)
        made = [s.upsert({"goal": f"goal {i}"}) for i in range(len(TRAITS) + 1)]
        names = [p["scout"]["name"] for p in made]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual({p["scout"]["trait"] for p in made[:len(TRAITS)]}, set(TRAITS))
        # An edit that leaves the scout out keeps it; one that renames it renames it.
        edited = s.upsert({"id": made[0]["id"], "instructions": "be brief"})
        self.assertEqual(edited["scout"], made[0]["scout"])
        self.assertEqual(s.upsert({"id": made[0]["id"], "scout": {"name": "Bo"}})["scout"]["name"], "Bo")
        self.assertEqual(ProjectStore(self.root).get(made[0]["id"])["scout"]["name"], "Bo")

    def test_projects_from_before_scouts_get_theirs_when_loaded(self):
        for pid, created in (("aaaa", 2), ("bbbb", 1)):
            (self.root / pid).mkdir(parents=True)
            (self.root / pid / "project.json").write_text(json.dumps({"id": pid, "goal": f"g {pid}", "created": created}))
        s = ProjectStore(self.root)
        a, b = s.get("aaaa")["scout"], s.get("bbbb")["scout"]
        self.assertNotEqual(a["name"], b["name"])
        self.assertEqual(b["hue"], projects.SCOUT_HUES[0])  # the oldest chose first
        self.assertEqual(json.loads((self.root / "aaaa" / "project.json").read_text())["scout"], a)  # and it's saved


def _t(state, **kw):
    return {"id": kw.pop("id", state), "title": kw.pop("title", "Fix it"), "state": state, **kw}


class MoodTest(unittest.TestCase):
    NOW = 1_000_000.0

    def test_by_precedence(self):
        p = {"status": "active"}
        cases = [
            ([], "asleep"),
            ([_t("resolved", landed=self.NOW - 60)], "proud"),
            ([_t("resolved", landed=self.NOW - PROUD_S - 1)], "asleep"),
            ([_t("working", activity="inspecting the workspace")], "curious"),
            ([_t("working", activity="inspecting the workspace", id="a"), _t("working", activity="editing files", id="b")], "focused"),
            ([_t("working", activity="running tests"), _t("resolved", landed=self.NOW)], "focused"),
            ([_t("working", paused=True, activity="paused")], "asleep"),
            ([_t("ready_for_review", updated=self.NOW - 60), _t("working")], "focused"),
            ([_t("ready_for_review", updated=self.NOW - 24 * 3600)], "proud"),  # done, not stuck
            ([_t("ready_for_review", updated=self.NOW, id="a"), _t("idle", error="boom", id="b")], "proud"),
            ([_t("idle", error="boom"), _t("working", activity="editing files")], "focused"),
            ([_t("idle", last_result={"status": "blocked"})], "worried"),
            ([_t("idle", last_result={"status": "done"})], "asleep"),
            ([_t("resolved", error="boom")], "asleep"),  # closed: no longer anyone's worry
        ]
        for threads, want in cases:
            self.assertEqual(mood(p, threads, now=self.NOW), want, threads)
        self.assertEqual(mood({"status": "paused"}, [_t("working", activity="editing files")], now=self.NOW), "asleep")


class ActivityTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)

    def test_newest_first_and_kept_small(self):
        for i in range(ACTIVITY_KEEP + 60):
            log_activity(self.folder, "started", f"event {i}", at=1000 + i)
        events = activity(self.folder)
        self.assertEqual(len(events), ACTIVITY_KEEP)
        self.assertEqual(events[0]["text"], f"event {ACTIVITY_KEEP + 59}")
        self.assertLessEqual(len((self.folder / projects.ACTIVITY_FILE).read_text().splitlines()), ACTIVITY_KEEP * 5 // 4)
        self.assertEqual([e["text"] for e in activity(self.folder, limit=2)], [f"event {ACTIVITY_KEEP + 59}", f"event {ACTIVITY_KEEP + 58}"])
        self.assertEqual(len(activity(self.folder, since=1000 + ACTIVITY_KEEP + 50)), 10)
        self.assertEqual(activity(self.folder / "nowhere"), [])

    def test_what_a_change_of_state_says(self):
        self.assertEqual(thread_event(None, _t("working", title="Tray")), ("started", "Started “Tray”"))
        self.assertIsNone(thread_event("working", _t("working")))
        self.assertIsNone(thread_event("working", _t("landing")))
        self.assertEqual(thread_event("idle", _t("working", title="Tray"))[0], "continued")
        self.assertEqual(thread_event("working", _t("ready_for_review", last_result={"summary": "fixed"}))[0], "ready")
        self.assertEqual(thread_event("working", _t("idle", error="boom"))[0], "failed")
        self.assertEqual(thread_event("working", _t("idle", last_result={"summary": "looked"}))[0], "finished")
        self.assertEqual(thread_event("landing", _t("resolved", title="Tray", landed=1.0)), ("landed", "Landed “Tray”"))
        self.assertEqual(thread_event("idle", _t("resolved", title="Tray")), ("closed", "Closed “Tray”"))
        self.assertEqual(thread_event("landing", _t("ready_for_review", note="not landed: conflict"))[0], "not_landed")

    def test_a_projects_threads_log_their_changes(self):
        seen = []
        pt = SimpleNamespace(_states={"old": "working"}, _states_lock=threading.Lock(), folder=self.folder, on_activity=seen.append)
        log = ProjectThreads._log_change
        log(pt, _t("working", id="new", title="New"))
        log(pt, _t("working", id="new", title="New", activity="editing files"))  # a tool call: no line
        log(pt, _t("ready_for_review", id="old", title="Old"))
        self.assertEqual([e["kind"] for e in seen], ["started", "ready"])
        self.assertEqual([e["kind"] for e in activity(self.folder)], ["ready", "started"])
        self.assertEqual(seen[1]["thread"], "old")


class _Threads:
    """Enough of a ProjectThreads for the hub: a list of threads."""

    def __init__(self, threads):
        self.project = {"workdirs": []}
        self.threads = threads

    def list(self):
        return list(self.threads)

    def counts(self):
        out = {}
        for t in self.threads:
            out[t["state"]] = out.get(t["state"], 0) + 1
        return out

    def tokens_out(self):
        return 0

    def unreported(self):
        return []

    def sweep(self):
        return False

    def suspend(self):
        pass


class ServerTest(unittest.TestCase):
    def setUp(self):
        from vision import server
        from vision.config import Config

        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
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

    def test_the_scout_its_mood_leash_and_activity(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()
            r = tc.post("/projects", json={"goal": "Triage issues", "workdir": self.dir.name,
                                           "scout": {"trait": "sprout"}, "settings": {"autonomy": "free"}}, headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            p = r.json()
            self.assertEqual((p["scout"]["trait"], p["mood"], p["leash"]), ("sprout", "asleep", "autonomous"))
            self.assertIn(p["scout"]["name"], SCOUT_NAMES)
            self.assertEqual(tc.post("/projects", json={"id": p["id"], "scout": {"trait": "wings"}}, headers=self.auth).status_code, 400)

            # A thread finishes: the project goes out again with its new mood.
            pid = p["id"]
            self.hub.threads[pid] = _Threads([_t("ready_for_review", updated=time.time())])
            self.hub.thread_changed(pid, _t("ready_for_review"))
            frame = None
            for _ in range(20):
                frame = ws.receive_json()
                if frame["type"] == "project" and frame["project"]["mood"] == "proud":
                    break
            self.assertEqual(frame["project"]["mood"], "proud")
            # Time alone can change it: an hour after landing, it rests.
            self.hub.threads[pid] = _Threads([_t("resolved", landed=time.time() - PROUD_S - 5)])
            self.hub.moods_changed()
            for _ in range(20):
                frame = ws.receive_json()
                if frame["type"] == "project":
                    break
            self.assertEqual(frame["project"]["mood"], "asleep")

            log_activity(self.hub.projects.root / pid, "started", "Started “A”", at=10)
            log_activity(self.hub.projects.root / pid, "ready", "“A” is ready for review: ok", at=20)
            events = tc.get(f"/projects/{pid}/activity", headers=self.auth).json()["events"]
            self.assertEqual([e["at"] for e in events], [20, 10])
            self.assertEqual(len(tc.get(f"/projects/{pid}/activity", params={"since": 15}, headers=self.auth).json()["events"]), 1)
            self.assertEqual(tc.get("/projects/zzzz/activity", headers=self.auth).status_code, 404)



class CheckinTurnTest(unittest.TestCase):
    """A check-in: the turn it brings the coordinator and the card it makes."""

    def test_the_turn_says_what_changed_and_how_late(self):
        started = 1_000_000.0
        text = checkin_message(started, started - 14 * 3600, ["“Tray” finished: fixed"], missed=started - 3600, asleep_s=7200)
        self.assertTrue(text.startswith(CHECKIN_PREFIX))
        self.assertIn("14 hours ago", text)
        self.assertIn("slept for 2 hours", text)
        self.assertIn("runs now, once", text)
        self.assertIn("- “Tray” finished: fixed", text)
        info = checkin_of(text)
        self.assertEqual((info["started"], info["why"]), (started, "scheduled"))
        self.assertIn("This is its first run on the schedule", checkin_message(started, None, []))
        self.assertIn("do it afresh now", text)  # on a schedule, the goal is each run's
        self.assertNotIn("do it afresh now", checkin_message(started, None, [], why="now", repeats=False))
        self.assertIsNone(checkin_of("hello"))
        self.assertEqual(unwrap_turn(text), ("note", "Scheduled run"))

    def test_a_checkin_is_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            record_checkin(Path(d), {"started": 500.0, "ended": 530.0, "needs_you": 2})
            self.assertEqual([r["needs_you"] for r in checkins(Path(d))], [2])

    def test_turn_entries_mark_the_checkin(self):
        from vision.agentlog import turn_entries

        rows = turn_entries(checkin_message(500.0, None, []), "Did it.", "", "Did it.", [], [])
        self.assertEqual([(r["role"], r["text"]) for r in rows], [("note", "Scheduled run"), ("assistant", "Did it.")])


class _Reporter(_Brain):
    """A coordinator that answers a check-in with a short report."""

    prompts: list = []
    alone: list = []  # whether each ran with nobody there to ask

    def ask(self, prompt, **_):
        _Reporter.prompts.append(prompt)
        _Reporter.alone.append(getattr(self, "unattended", False))
        self.session_id = "s1"
        return SimpleNamespace(text="Fixed the tray icon on its branch.\nThe change is ready for your review.", session_id="s1",
                               model="m", error="", is_error=False)

    def take_untaken_steers(self):
        return []


class CheckinServerTest(unittest.TestCase):
    def setUp(self):
        from vision import server
        from vision.config import Config
        from vision.scheduled import Schedule

        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
        _Reporter.prompts = []
        for p in (patch.object(projects, "STORE_DIR", self.tmp / "projects"),
                  patch("vision.brain.create_brain", side_effect=lambda cfg, **kw: _Reporter(cfg, **kw)),
                  patch("vision.link.LIVE_DIR", self.tmp / "live"),
                  patch("vision.agentlog.AGENTS_DIR", self.tmp / "agents"),
                  patch("vision.sessions.session_history", lambda provider, sid, limit=0, **kw: []),
                  patch("vision.cli._turn_brain", lambda brain, conv, voice, text="", **kw: brain),
                  patch.object(server.Hub, "warm_up", lambda self: None),
                  patch("vision.server.warm_soon", lambda brain: None)):
            p.start()
            self.addCleanup(p.stop)
        cfg = Config()
        self.hub = server.Hub(cfg, _Reporter(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False)
        self.hub.schedule = Schedule(self.tmp / "scheduled.json")
        self.pushed = []
        self.hub.push = lambda title, body, chat="", project="", thread="", **kw: self.pushed.append((title, body))
        self.server = server
        self.auth = {"Authorization": "Bearer tok"}

    def _until(self, ws, pred, limit=60):
        for _ in range(limit):
            ev = ws.receive_json()
            if pred(ev):
                return ev
        raise AssertionError("never came")

    def _idle(self, chat: str) -> None:
        end = time.time() + 10
        while (self.hub.chats[chat].busy or self.hub.chats[chat]._pending) and time.time() < end:
            time.sleep(0.02)

    def test_a_scout_at_work_isnt_started_again(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Inbox", "workdir": self.dir.name}, headers=self.auth).json()
            for state in ("working", "landing"):
                self.hub.threads[p["id"]] = _Threads([_t(state, updated=time.time())])
                self.assertEqual(tc.post(f"/projects/{p['id']}/checkin", headers=self.auth).status_code, 409, state)

    def test_a_scheduled_run_leaves_a_busy_chat_alone(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/scouts", json={"text": "Triage issues hourly", "workdir": self.dir.name}, headers=self.auth).json()
            chat = asyncio_run(self.hub, self.hub.open_project_chat(p))
            with patch.object(chat, "busy", True), patch.object(chat, "queue") as queue:
                self.assertIsNone(asyncio_run(self.hub, self.hub.checkin(p["id"], why="scheduled")))
                queue.assert_not_called()
                self.assertEqual(tc.get(f"/projects/{p['id']}", headers=self.auth).json()["mood"], "focused")
                self.assertEqual(self.hub._glance_scouts()[0]["line"], "working")
            self.assertEqual(tc.get(f"/projects/{p['id']}", headers=self.auth).json()["mood"], "asleep")
            self.assertIsNone(self.hub.checkin_view(self.hub.projects.get(p["id"]))["running"])

    def test_a_run_reserves_the_scout_and_rechecks_it_after_reading_changes(self):
        import asyncio

        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/scouts", json={"text": "Triage issues hourly", "workdir": self.dir.name}, headers=self.auth).json()
            pid = p["id"]
            chat = asyncio_run(self.hub, self.hub.open_project_chat(p))
            reading, release = threading.Event(), threading.Event()

            def changes(*args):
                if not reading.is_set():
                    reading.set()
                    release.wait(5)
                return []

            with patch.object(self.hub, "checkin_changes", changes), patch.object(chat, "queue") as queue:
                first = asyncio.run_coroutine_threadsafe(self.hub.checkin(pid, why="scheduled"), self.hub.loop)
                try:
                    self.assertTrue(reading.wait(5))
                    self.assertEqual(tc.post(f"/projects/{pid}/checkin", headers=self.auth).status_code, 409)
                    tc.post(f"/projects/{pid}/pause", headers=self.auth)
                finally:
                    release.set()
                self.assertIsNone(first.result(5))
                queue.assert_not_called()
            tc.post(f"/projects/{pid}/resume", headers=self.auth)
            self.assertEqual(tc.post(f"/projects/{pid}/checkin", headers=self.auth).status_code, 200)
            self._idle(chat.id)

    def test_a_scheduled_run_is_skipped_while_the_last_ones_threads_work(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Inbox", "workdir": self.dir.name}, headers=self.auth).json()
            tc.post(f"/projects/{p['id']}/checkins", json={"repeat": "every", "every_minutes": 60}, headers=self.auth)
            run = lambda: asyncio_run(self.hub, self.hub.run_task_off_loop(self.hub.schedule.for_project(p["id"])))  # noqa: E731
            self.hub.threads[p["id"]] = _Threads([_t("working", updated=time.time())])
            self.assertIsNone(run())
            self.hub.threads[p["id"]] = _Threads([_t("ready_for_review", updated=time.time())])
            self.assertIsNotNone(run())

    def test_check_in_now_runs_a_turn_like_any_other(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()
            p = tc.post("/projects", json={"goal": "Triage issues", "workdir": self.dir.name, "scout": {"name": "Atlas"}},
                        headers=self.auth).json()
            self.hub.threads[p["id"]] = _Threads([_t("ready_for_review", updated=time.time())])
            r = tc.post(f"/projects/{p['id']}/checkin", headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            first = self._until(ws, lambda ev: ev["type"] == "start")  # the first run is the goal itself
            self.assertEqual((first["text"], first.get("note")), ("Triage issues", None))
            self._until(ws, lambda ev: ev["type"] == "done")
            self._idle(r.json()["chat"])
            r = tc.post(f"/projects/{p['id']}/checkin", headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            started = self._until(ws, lambda ev: ev["type"] == "checkin")
            self.assertEqual(started["state"], "started")
            begun = self._until(ws, lambda ev: ev["type"] == "start")
            self.assertEqual(begun["note"], "You started a run")  # shown as a note, not as the user's words
            done = self._until(ws, lambda ev: ev["type"] == "checkin")
            self.assertEqual((done["state"], done["needs_you"]), ("done", 1))
            self.assertIn("Fixed the tray icon", done["summary"])
            self.assertIn(CHECKIN_PREFIX, _Reporter.prompts[-1])
            self.assertIn("<vision-project>", _Reporter.prompts[-1])  # with the project's status, like any turn
            # The history has a quiet line and an ordinary reply; the project knows its last check-in.
            rows = tc.get("/history", params={"chat": r.json()["chat"]}, headers=self.auth).json()
            self.assertEqual([x["role"] for x in rows], ["user", "assistant", "note", "assistant"])
            self.assertEqual(tc.get(f"/projects/{p['id']}", headers=self.auth).json()["checkin"]["last"]["needs_you"], 1)
            # One push, because there's work to review (notify is needs_you).
            self.assertEqual(self.pushed, [("Triage issues · 1 to review", "Fixed the tray icon on its branch.")])

    def test_schedule_skips_and_catch_up(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Inbox", "workdir": self.dir.name, "settings": {"autonomy": "ask"}},
                        headers=self.auth).json()
            pid = p["id"]
            view = tc.post(f"/projects/{pid}/checkins", json={"repeat": "daily", "time": "08:00"}, headers=self.auth).json()
            self.assertEqual(view["checkin"]["schedule"]["repeat"], "daily")
            self.assertEqual(tc.post(f"/projects/{pid}/checkins", json={"repeat": "every", "every_minutes": 1}, headers=self.auth).status_code, 400)
            task = self.hub.schedule.for_project(pid)
            run = lambda **kw: asyncio_run(self.hub, self.hub.run_task_off_loop(task, **kw))  # noqa: E731
            self.assertIsNone(run())  # on call: a scheduled check-in doesn't run
            self.assertIsNotNone(run(why="now"))  # asked for, it does
            view = tc.post(f"/projects/{pid}/checkins", json={"repeat": "every", "every_minutes": 360, "from": "20:00"}, headers=self.auth).json()
            self.assertEqual((view["checkin"]["schedule"]["from"], view["checkin"]["schedule"]["until"]), ("20:00", ""))
            tc.post(f"/projects/{pid}/pause", headers=self.auth)
            self.assertEqual(tc.post(f"/projects/{pid}/checkin", headers=self.auth).status_code, 409)
            self.assertIsNone(run(why="now"))
            tc.post(f"/projects/{pid}/checkins", json={"repeat": "off"}, headers=self.auth)
            self.assertIsNone(self.hub.schedule.for_project(pid))
            # Retiring a scout keeps its schedule (for when it's brought back); deleting it drops it.
            tc.post(f"/projects/{pid}/checkins", json={"repeat": "weekdays", "time": "09:00"}, headers=self.auth)
            tc.delete(f"/projects/{pid}", headers=self.auth)
            self.assertIsNotNone(self.hub.schedule.for_project(pid))
            tc.post(f"/projects/{pid}/delete", headers=self.auth)
            self.assertIsNone(self.hub.schedule.for_project(pid))

    def test_a_job_on_its_own_is_no_scout(self):
        from fastapi.testclient import TestClient

        # It is a prompt that gets a chat of its own at its first run: nothing makes a scout of it, at the start or later.
        old = self.hub.schedule.upsert({"prompt": "USA news brief", "repeat": "daily", "time": "07:00"})
        with TestClient(self.server.create_app(self.hub)) as tc:
            self.assertEqual([(t["id"], t["kind"]) for t in self.hub.schedule.list()], [(old["id"], "task")])
            r = tc.post("/scheduled", json={"prompt": "Check overnight", "repeat": "every", "every_minutes": 120, "from": "22:00",
                                            "until": "04:00", "workdir": self.dir.name}, headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            task = r.json()
            self.assertEqual((task["kind"], task["chat"], task["from"], task["until"]), ("task", "", "22:00", "04:00"))
            self.assertEqual(task["workdir"], os.path.abspath(self.dir.name))
            self.assertEqual(tc.post("/scheduled", json={"prompt": "x", "repeat": "daily", "time": "7"}, headers=self.auth).status_code, 400)
            self.assertEqual(self.hub.projects.list(), [])

    def test_on_call_becomes_its_schedule_off(self):
        from fastapi.testclient import TestClient

        p = self.hub.projects.upsert({"goal": "Inbox", "workdirs": [self.dir.name], "settings": {"leash": "on_call"}})
        self.hub.schedule.upsert({"kind": "checkin", "project": p["id"], "repeat": "daily", "time": "08:00"})
        self.hub.retire_on_call()
        self.assertEqual(self.hub.projects.get(p["id"])["settings"]["leash"], "checkins")
        self.assertFalse(self.hub.schedule.for_project(p["id"])["enabled"])

    def test_on_call_turned_into_a_chat_keeps_its_schedule_off(self):
        from fastapi.testclient import TestClient

        p = self.hub.projects.upsert({"goal": "Inbox", "workdirs": [self.dir.name], "settings": {"leash": "on_call"}})
        self.hub.schedule.upsert({"kind": "checkin", "project": p["id"], "repeat": "daily", "time": "08:00"})
        with TestClient(self.server.create_app(self.hub)) as tc:  # as the server starts it becomes a chat
            task, = self.hub.schedule.list()
            self.assertEqual((task["kind"], task["enabled"], self.hub.projects.list(include_archived=True)), ("task", False, []))
            rows = tc.get("/history", params={"chat": task["chat"]}, headers=self.auth).json()
            self.assertIn("its schedule (switched off, as it was on call: Coming up turns it on)", rows[-1]["text"])


class QuickScoutTest(unittest.TestCase):
    setUp = CheckinServerTest.setUp

    def _said(self, project: dict) -> str:
        """The first thing said in a project's chat, once its turn has run."""
        chat = self.hub.chats[self.hub.projects.get(project["id"])["chat"]]
        end = time.time() + 30
        while time.time() < end:  # queued before it runs, so an idle chat with nothing in it hasn't got there yet
            if not chat.busy and (said := [r["text"] for r in chat.history() if r["role"] == "user"]):
                return said[0]
            time.sleep(0.02)
        self.fail("nothing was said in its chat")

    def test_cli_creates_edits_and_runs_the_same_scout_as_desktop(self):
        from fastapi.testclient import TestClient
        from typer.testing import CliRunner

        from vision import cli

        def serve(path, body=None, method="", **kwargs):
            response = tc.request(method or ("GET" if body is None else "POST"), path, json=body, headers=self.auth)
            response.raise_for_status()
            return response.json()

        def run(*args):
            result = CliRunner().invoke(cli.app, ["project", *args])
            self.assertEqual(result.exit_code, 0, (result.output, result.exception))
            return result.output

        with TestClient(self.server.create_app(self.hub)) as tc, patch.object(cli, "_serve_call", serve):
            run("new", "Triage issues every day at 8pm", "--dir", self.dir.name, "--instructions", "Only read")
            p, = self.hub.projects.list()
            pid = p["id"]
            self.assertEqual((p["goal"], p["instructions"], p["chat"]), ("Triage issues", "Only read", ""))
            self.assertIn("every evening at 8 PM", run("show", pid))
            run("edit", pid, "--title", "Triage")
            self.assertEqual(self.hub.schedule.for_project(pid)["time"], "20:00")
            run("edit", pid, "--goal", "Triage issues every hour")
            due = self.hub.schedule.for_project(pid)["next_run"]
            run("run", pid[:5])
            self.assertEqual(self._said(p), "Triage issues")
            self.assertEqual(self.hub.schedule.for_project(pid)["next_run"], due)
            run("edit", pid, "--goal", "Triage issues")
            self.assertIsNone(self.hub.schedule.for_project(pid))

    def test_a_long_goal_gets_a_short_title(self):
        from fastapi.testclient import TestClient

        with patch("vision.titles.ask", return_value="Fix the tray icon"), TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/scouts", json={"text": "Look into why the tray icon goes missing after sleep and fix it"}, headers=self.auth).json()
            chat = tc.post(f"/projects/{p['id']}/open", headers=self.auth).json()["chat"]
            end = time.time() + 5
            while self.hub.projects.get(p["id"])["title_by"] != "auto" and time.time() < end:
                time.sleep(0.02)
            self.assertEqual(self.hub.projects.get(p["id"])["title"], "Fix the tray icon")
            self.assertEqual(self.hub.chats[chat].title, "Fix the tray icon")

    def test_one_sentence_makes_a_scout_with_its_schedule(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            draft = tc.post("/scouts/draft", json={"text": "Tidy the notes every weekday at 9"}, headers=self.auth).json()
            self.assertEqual((draft["goal"], draft["words"]), ("Tidy the notes", "Runs weekdays at 9 AM and does this each time"))
            self.assertIn(draft["scout"]["name"], SCOUT_NAMES)
            p = tc.post("/scouts", json={"text": "Tidy the notes every weekday at 9", "workdir": self.dir.name}, headers=self.auth).json()
            self.assertEqual((p["goal"], p["scout"]["name"]), ("Tidy the notes", draft["scout"]["name"]))
            task = self.hub.schedule.for_project(p["id"])
            self.assertEqual((task["repeat"], task["time"]), ("weekdays", "09:00"))
            self.assertEqual(p["chat"], "")  # nothing has run
            self.assertEqual(tc.post(f"/projects/{p['id']}/checkin", headers=self.auth).status_code, 200)
            self.assertEqual(self._said(p), "Tidy the notes")  # Run now: its goal is the first message
            self.assertTrue(_Reporter.alone[-1])  # with nobody there to ask
            once = tc.post("/scouts", json={"text": "Fix the tray icon", "title": "Tray"}, headers=self.auth).json()
            self.assertEqual((once["title"], once["chat"]), ("Tray", ""))
            self.assertIsNone(self.hub.schedule.for_project(once["id"]))  # nothing said about when: no schedule
            asked = tc.post("/scouts", json={"text": "Fix the flaky test when I ask", "scout": {"name": "Bo"}}, headers=self.auth).json()
            self.assertEqual(asked["chat"], "")
            self.assertEqual(asked["scout"]["name"], "Bo")
            self.assertIsNone(self.hub.schedule.for_project(asked["id"]))
            self.assertEqual(asked["leash"], "checkins")
            alone = tc.post("/scouts", json={"text": "Fix the flaky test", "settings": {"leash": "autonomous"}}, headers=self.auth).json()
            self.assertEqual(alone["leash"], "autonomous")
            self.assertEqual(tc.post("/scouts", json={"text": "every morning"}, headers=self.auth).status_code, 400)

    def test_editing_a_one_off_keeps_it_a_one_off(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            made = tc.post("/scouts", json={"text": "Check the build that runs every Friday. Once on 2099-01-02 at 8:30 PM."}, headers=self.auth)
            self.assertEqual(made.status_code, 200, made.text)
            pid = made.json()["id"]
            job = self.hub.schedule.for_project(pid)
            brief = tc.get(f"/projects/{pid}", headers=self.auth).json()["brief"]
            changed = brief.replace("the build", "the release")
            draft = tc.post("/scouts/draft", json={"text": changed}, headers=self.auth).json()
            edit = tc.post("/projects", json={"id": pid, "brief": changed}, headers=self.auth).json()
            task = self.hub.schedule.for_project(pid)
            self.assertEqual(task["repeat"], "once", brief)
            self.assertEqual(task["next_run"], job["next_run"])
            self.assertEqual(edit["goal"], "Check the release that runs every Friday.")
            self.assertEqual(edit["checkin"]["schedule"]["date"], "2099-01-02")
            self.assertEqual(draft["words"], "Runs once on 2099-01-02 at 8:30 PM")
            self.assertEqual(len(self.hub.schedule.due(job["next_run"])), 1)
            self.assertEqual(self.hub.schedule.due(job["next_run"] + 86400), [])

    def test_past_task_creates_no_scout(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            job = {"prompt": "Check the build", "repeat": "once", "date": "2000-01-01", "time": "08:00"}
            res = tc.post("/scheduled", json=job, headers=self.auth)
            self.assertEqual(res.status_code, 400)
            self.assertEqual(self.hub.projects.list(), [])
            self.assertEqual(self.hub.schedule.list(), [])

    def test_invalid_schedule_does_not_change_the_project(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/scouts", json={"text": "Check the build hourly"}, headers=self.auth).json()
            original = self.hub.schedule.for_project(p["id"])
            for text in ("Every morning.", "Run checks on 2099-02-30 at noon", "Run checks on 2000-01-01 at 9 AM",
                         "Run checks every day at 9:99 AM"):
                with self.subTest(text=text):
                    r = tc.post("/projects", json={"id": p["id"], "brief": text}, headers=self.auth)
                    self.assertEqual(r.status_code, 400)
                    self.assertEqual(self.hub.projects.get(p["id"])["goal"], p["goal"])
                    self.assertEqual(self.hub.schedule.for_project(p["id"]), original)

    def test_the_schedule_is_changed_in_the_goals_words(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            post = lambda path, body: tc.post(path, json=body, headers=self.auth)  # noqa: E731
            p = post("/scouts", {"text": "Add 1 feature every day at 8pm", "workdir": self.dir.name}).json()
            self.assertEqual((p["goal"], p["brief"]), ("Add 1 feature", "Add 1 feature, every evening at 8 PM"))
            p = post("/projects", {"id": p["id"], "brief": "Add 1 feature, every 6 hours from 9am to 11pm"}).json()
            self.assertEqual((p["goal"], p["brief"]), ("Add 1 feature", "Add 1 feature, every 6 hours from 9 AM to 11 PM"))
            p = post("/projects", {"id": p["id"], "brief": "Add 1 feature every 2 hours"}).json()
            self.assertEqual(p["checkin"]["schedule"]["from"], "")  # the hours went with the words
            p = post("/projects", {"id": p["id"], "goal": "Add 2 features"}).json()  # an older app: the schedule stays
            self.assertEqual(p["brief"], "Add 2 features, every 2 hours")
            p = post("/projects", {"id": p["id"], "brief": "Add 1 feature"}).json()
            self.assertEqual((p["brief"], p["checkin"]["schedule"]), ("Add 1 feature", None))
            self.assertEqual(post("/projects", {"id": p["id"], "brief": "every morning"}).status_code, 400)

    def test_needs_gathers_every_scouts_work_to_review(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            a = tc.post("/projects", json={"goal": "Ship it", "workdir": self.dir.name, "scout": {"name": "Atlas"}}, headers=self.auth).json()
            b = tc.post("/projects", json={"goal": "Docs", "workdir": self.dir.name, "scout": {"name": "Wren"}}, headers=self.auth).json()
            now = time.time()
            (self.hub.projects.root / a["id"] / "threads.json").write_text(json.dumps([
                {"id": "t1", "title": "Tray fix", "state": "ready_for_review", "branch": "vision/tray", "updated": now - 60,
                 "workdir": self.dir.name, "last_result": {"summary": "Fixed the tray"}},
                {"id": "t2", "title": "Icons", "state": "working", "updated": now, "workdir": self.dir.name}]))
            (self.hub.projects.root / b["id"] / "threads.json").write_text(json.dumps([
                {"id": "t3", "title": "Style", "state": "ready_for_review", "last_result": {"summary": "British spelling"},
                 "updated": now - 30, "workdir": self.dir.name}]))
            needs = tc.get("/needs", headers=self.auth).json()
            self.assertEqual([(n["kind"], n["name"], n["id"]) for n in needs],
                             [("review", "Wren", "t3"), ("review", "Atlas", "t1")])
            self.assertEqual((needs[0]["text"], needs[0]["can_apply"], needs[1]["can_apply"]), ("British spelling", False, True))


class ToChatTest(unittest.TestCase):
    """A scout turned into an ordinary chat (Hub.scout_to_chat)."""

    setUp = CheckinServerTest.setUp
    _idle = CheckinServerTest._idle

    def test_it_keeps_its_conversation_schedule_and_threads(self):
        from fastapi.testclient import TestClient
        from test_crew import git, make_repo

        from vision import crew as crews
        from vision import runs

        work = make_repo(self.tmp / "work")
        with patch.object(crews, "CREW_DIR", self.tmp / "crews"), patch.object(runs, "WORKTREE_DIR", self.tmp / "trees"), \
                TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Triage new issues", "instructions": "Never close an issue.", "workdir": str(work),
                                           "scout": {"name": "Atlas"}}, headers=self.auth).json()
            pid = p["id"]
            tc.post(f"/projects/{pid}/checkins", json={"repeat": "daily", "time": "07:00"}, headers=self.auth)
            due = self.hub.schedule.for_project(pid)["next_run"]
            folder = self.hub.projects.root / pid
            projects.remember(folder, ["Use the triage label."], source="thread Fix login")
            pt = self.hub.project_threads(self.hub.projects.get(pid))
            tree, branch = runs.add_worktree(str(work), self.tmp / "trees" / pid / "ab12cd", "vision/fix-login-ab12cd")
            (Path(tree) / "b.txt").write_text("two\n", encoding="utf-8")
            git(tree, "add", "-A"), git(tree, "commit", "-qm", "second")
            done = {"status": "completed", "summary": "Fixed it.", "changes": ["b.txt"]}
            pt.store.update("ab12cd", title="Fix login", objective="Fix the login", state="ready_for_review", model="opus", effort="", edits=True,
                            branch=branch, worktree=tree, workdir=tree, created=1, last_result=done, reported=True)
            pt.store.update("cd34ef", title="Read the issues", objective="Read", state="idle", model="opus", effort="", edits=False,
                            branch="", worktree="", workdir=str(work), created=2, last_result={**done, "changes": []}, reported=True,
                            home_model="gpt-6.3-astra", home_effort="high")  # it had moved to a backup model at a limit
            seen = pt.store.get("cd34ef")["updated"]
            cid = tc.post(f"/projects/{pid}/open", headers=self.auth).json()["chat"]
            chat = self.hub.chats[cid]

            # At work, it stays a scout; paused in the middle of something too.
            pt.store.update("cd34ef", state="working")
            r = tc.post(f"/projects/{pid}/to_chat", headers=self.auth)
            self.assertEqual((r.status_code, r.json()["detail"]), (409, "it's working: turn it into a chat once it has stopped"))
            self.hub.projects.upsert({"id": pid, "status": "paused"})
            self.assertIn("it's paused with work that isn't finished", tc.post(f"/projects/{pid}/to_chat", headers=self.auth).json()["detail"])
            self.hub.projects.upsert({"id": pid, "status": "active"})
            pt.store.adopt([{**pt.store.get("cd34ef"), "state": "idle", "updated": seen}])
            self.assertEqual(self.hub.projects.get(pid)["chat"], cid)
            chat.retry_at = time.time() + 600  # its coordinator waits for usage
            self.assertIn("waiting for usage", tc.post(f"/projects/{pid}/to_chat", headers=self.auth).json()["detail"])
            chat.retry_at = 0.0
            self.assertFalse(chat.busy)

            r = tc.post(f"/projects/{pid}/to_chat", headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            view = r.json()["chat"]
            self.assertEqual((view["chat"], view["project"], view["title"]), (cid, "", "Triage new issues"))
            self.assertEqual([(t["title"], t["words"], t["next"]) for t in view["scheduled"]], [("Triage new issues", "every day at 7 AM", round(due, 1))])
            self.assertEqual([(a["id"], a["state"], a["to_merge"]) for a in view["crew"]], [("ab12cd", "review", True)])

            # The scout is gone from every list, and can't be brought back beside its chat.
            self.assertEqual(tc.get("/projects", params={"all": True}, headers=self.auth).json(), [])
            for path in (f"/projects/{pid}", f"/projects/{pid}/threads"):
                self.assertEqual(tc.get(path, headers=self.auth).status_code, 404)
            self.assertEqual(tc.post(f"/projects/{pid}/resume", headers=self.auth).status_code, 404)
            self.assertEqual(tc.post(f"/projects/{pid}/to_chat", headers=self.auth).status_code, 404)
            self.assertEqual(tc.post("/projects", json={"id": pid, "status": "active"}, headers=self.auth).status_code, 404)
            self.assertEqual((self.hub.projects.by_chat(cid), self.hub.projects.get(pid)), (None, None))
            self.assertEqual(projects.ProjectStore(self.hub.projects.root).list(include_archived=True), [])  # nor after a restart
            # Nothing it kept is deleted.
            self.assertEqual(sorted(x.name for x in folder.iterdir() if x.suffix != ".jsonl"), ["memory.md", "project.json", "threads.moved.json"])

            task, = self.hub.schedule.list()
            self.assertEqual((task["kind"], task["chat"], task["next_run"], task.get("project")), ("task", cid, due, None))
            self.assertEqual(task["prompt"], "Triage new issues\n\nStanding instructions:\nNever close an issue.")
            mine = self.hub.crews.of(chat).list()
            self.assertEqual([(t["id"], t["project"], t["holds"], t["own"]) for t in mine], [("ab12cd", f"chat-{cid}", True, True), ("cd34ef", f"chat-{cid}", False, False)])
            self.assertEqual(mine[1]["updated"], seen)  # as it was: it doesn't look like something that just ended
            self.assertEqual((mine[1]["home_model"], mine[1]["home_effort"], mine[1]["model"]), ("", "", "opus"))  # an agent stays on the model it has
            self.assertTrue(all(t.get("account") is not None for t in mine))  # the login it waits on, and is woken for
            # It waited for the user's review: its work is still theirs to merge, and the model is told so.
            self.assertTrue(all(t["review"] for t in mine))
            with self.assertRaisesRegex(ValueError, "the user's to merge"):
                self.hub.crews.merge(chat, "ab12cd", by_chat=True)
            report = crews.report_message([mine[0]], 1, [])
            self.assertIn('"merge": "the user\'s to do: it waits for their review"', report)
            self.assertIn("leave it unmerged", report)
            self.assertNotIn("then bring it in with", report)

            told, = chat.shell_notes
            for said in ("it was the scout “Atlas” (Triage new issues)", "Its 2 threads are this chat's own agents now", "Its goal was: Triage new issues",
                         "which still hold: Never close an issue.", "scheduled prompt now (every day at 7 AM;", f"{folder / 'memory.md'} (1 line)",
                         "Their work is the user's to merge, as it was", "merge finished work into the main branch only when the user tells you to"):
                self.assertIn(said, told)
            self.assertNotIn("`--merge <id>` brings", told)
            rows = tc.get("/history", params={"chat": cid}, headers=self.auth).json()
            self.assertEqual(rows[-1]["text"], "This scout is a chat now. Its conversation, its schedule and its agents came with it.")

            # From here on it is a chat like any other: no project status with its turns, its agent's work merges, its prompt runs there.
            self.hub.loop.call_soon_threadsafe(chat.queue, "hi", False, False)
            time.sleep(0.2)
            self._idle(cid)
            self.assertEqual(_Reporter.prompts[-1], "hi")
            self.assertEqual(tc.post(f"/chats/{cid}/agents/ab12cd/merge", json={}, headers=self.auth).status_code, 200)
            self.assertTrue((work / "b.txt").exists())
            asyncio_run(self.hub, self.hub.run_task_off_loop(self.hub.schedule.get(task["id"])))
            self._idle(cid)
            self.assertTrue(_Reporter.prompts[-1].startswith("[Scheduled] Triage new issues"))
            self.assertNotIn("<vision-project>", _Reporter.prompts[-1])

    def test_one_that_was_paused_keeps_its_schedule_off_and_one_that_merged_by_itself_still_may(self):
        from fastapi.testclient import TestClient

        from vision import crew as crews

        with patch.object(crews, "CREW_DIR", self.tmp / "crews"), TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Inbox", "workdir": self.dir.name, "settings": {"leash": "autonomous"}}, headers=self.auth).json()
            tc.post(f"/projects/{p['id']}/checkins", json={"repeat": "daily", "time": "07:00"}, headers=self.auth)
            pt = self.hub.project_threads(self.hub.projects.get(p["id"]))
            pt.store.update("ab12cd", title="Sort it", objective="Sort", state="idle", model="opus", effort="", edits=False, branch="", worktree="",
                            workdir=self.dir.name, created=1, last_result={"status": "completed", "summary": "Sorted."}, reported=True)
            tc.post(f"/projects/{p['id']}/pause", headers=self.auth)
            r = tc.post(f"/projects/{p['id']}/to_chat", headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            chat = self.hub.chats[r.json()["chat"]["chat"]]
            task, = self.hub.schedule.list()
            self.assertEqual((task["kind"], task["chat"], task["enabled"], task["next_run"]), ("task", chat.id, False, None))
            self.assertEqual(self.hub.schedule.due(time.time() + 3 * 86400), [])  # paused, it didn't run: nor does it now
            self.assertEqual(r.json()["chat"]["scheduled"], [])
            self.assertIn("(every day at 7 AM, switched off;", chat.shell_notes[0])
            rows = tc.get("/history", params={"chat": chat.id}, headers=self.auth).json()
            self.assertEqual(rows[-1]["text"], "This scout is a chat now. Its conversation, its schedule (switched off, as it was paused: Coming up turns it on) "
                                               "and its agents came with it.")
            mine, = self.hub.crews.of(chat).list()
            self.assertNotIn("review", mine)  # it merged its work by itself: so may the chat
            self.assertIn("`--merge <id>` brings its work in", chat.shell_notes[0])
            self.assertNotIn("merge finished work", chat.shell_notes[0])

    def test_one_that_never_ran_and_has_nothing(self):
        from fastapi.testclient import TestClient

        from vision import crew as crews

        with patch.object(crews, "CREW_DIR", self.tmp / "crews"), TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Look into it", "workdir": self.dir.name}, headers=self.auth).json()
            r = tc.post(f"/projects/{p['id']}/to_chat", headers=self.auth)
            self.assertEqual(r.status_code, 200, r.text)
            chat = self.hub.chats[r.json()["chat"]["chat"]]
            self.assertEqual((chat.project, chat.title, self.hub.schedule.list(), chat.summary()["crew"]), ("", "Look into it", [], []))
            self.assertIn("Its goal was: Look into it", chat.shell_notes[0])
            self.assertNotIn("thread", chat.shell_notes[0].split("this chat.", 1)[1])
            self.assertEqual(tc.get("/history", params={"chat": chat.id}, headers=self.auth).json()[-1]["text"], "This scout is a chat now. Its conversation came with it.")
            p = tc.post("/projects", json={"goal": "Tell me the news", "workdir": self.dir.name}, headers=self.auth).json()
            tc.post(f"/projects/{p['id']}/checkins", json={"repeat": "weekdays", "time": "08:00"}, headers=self.auth)
            cid = tc.post(f"/projects/{p['id']}/to_chat", headers=self.auth).json()["chat"]["chat"]
            self.assertEqual(tc.get("/history", params={"chat": cid}, headers=self.auth).json()[-1]["text"],
                             "This scout is a chat now. Its conversation and its schedule came with it.")


class GoneTest(unittest.TestCase):
    """Scouts are chats now: the ones left become chats as the server starts, and no new one is made."""

    setUp = CheckinServerTest.setUp
    _idle = CheckinServerTest._idle

    def thread(self, pid, tid, state, **more):
        pt = self.hub.project_threads(self.hub.projects.get(pid))
        return pt.store.update(tid, title=more.pop("title", tid), objective="Do it", state=state, model="opus", effort="", edits=False, branch="",
                               worktree="", workdir=self.dir.name, created=1, last_result=None, reported=True, **more)

    def test_as_the_server_starts_each_becomes_a_chat(self):
        import asyncio

        from fastapi.testclient import TestClient
        from test_runs import DONE, FakeWorker

        from vision import crew as crews

        make = lambda goal, **more: self.hub.projects.upsert({"goal": goal, "workdirs": [self.dir.name], **more})  # noqa: E731
        daily = lambda p: self.hub.schedule.upsert({"kind": "checkin", "project": p["id"], "title": p["title"], "prompt": "", "repeat": "daily", "time": "07:00"})  # noqa: E731
        working = make("Fix the build")  # it was at work when Vision stopped
        daily(working)
        self.thread(working["id"], "aa11aa", "working", queued=False, session_id="s1", pending=None, title="Fix it")
        paused = make("Sort the inbox")
        daily(paused)
        self.thread(paused["id"], "bb22bb", "working", queued=True, paused=True, session_id="s1", pending={"kind": "resume"})
        self.hub.projects.upsert({"id": paused["id"], "status": "paused"})
        retired = make("Old news")
        daily(retired)
        asyncio.run(self.hub.open_project_chat(retired))
        self.hub.projects.archive(retired["id"])
        shelved = make("Never ran")
        self.hub.projects.archive(shelved["id"])
        stuck = make("Can't be turned")
        turn = self.hub.scout_to_chat

        async def turn_or_fail(pid, starting=False):
            if pid == stuck["id"]:
                raise RuntimeError("its folder can't be read")
            return await turn(pid, starting)
        workers = []

        def worker(cfg, workdir, model, effort, denied, note=""):
            workers.append(FakeWorker(DONE))
            return workers[-1]
        with patch.object(crews, "CREW_DIR", self.tmp / "crews"), patch.object(crews, "make_worker", worker), \
                patch.object(self.hub, "scout_to_chat", turn_or_fail), TestClient(self.server.create_app(self.hub)) as tc:
            left = {p["id"]: p["status"] for p in self.hub.projects.list(include_archived=True)}
            self.assertEqual(left, {shelved["id"]: "archived", stuck["id"]: "active"})  # one put away unrun, one that failed: as they were
            chats = {c["title"]: c for c in tc.get("/chats", headers=self.auth).json()}
            self.assertEqual({t: c["project"] for t, c in chats.items()}, {"Fix the build": "", "Sort the inbox": "", "Old news": ""})
            tasks = {t["title"]: t for t in self.hub.schedule.list() if t["kind"] == "task"}
            self.assertEqual({t: (x["chat"], x["enabled"]) for t, x in tasks.items()},
                             {"Fix the build": (chats["Fix the build"]["chat"], True), "Sort the inbox": (chats["Sort the inbox"]["chat"], False),
                              "Old news": (chats["Old news"]["chat"], False)})
            # What was at work goes on as the chat's agent, and reports there; what was paused stays stopped.
            fix = self.hub.chats[chats["Fix the build"]["chat"]]
            end = time.time() + 20
            while time.time() < end and not any(str(x).startswith("[Thread report] Agent “Fix it” finished") for x in _Reporter.prompts):
                time.sleep(0.05)
            self.assertTrue(any(str(x).startswith("[Thread report] Agent “Fix it” finished") for x in _Reporter.prompts), _Reporter.prompts)
            self.assertEqual((len(workers), workers[0].resumed), (1, "s1"))
            self._idle(fix.id)
            held, = self.hub.crews.of(self.hub.chats[chats["Sort the inbox"]["chat"]]).list()
            self.assertEqual((held["state"], held["error"], held["session_id"], held["queued"]), ("idle", "stopped while its scout was paused", "s1", False))

    def test_what_was_due_while_vision_was_off_runs_in_the_chats(self):
        from fastapi.testclient import TestClient

        from vision import crew as crews

        for goal in ("Morning brief", "Check the build"):
            p = self.hub.projects.upsert({"goal": goal, "workdirs": [self.dir.name]})
            self.hub.schedule.upsert({"kind": "checkin", "project": p["id"], "title": p["title"], "prompt": "", "repeat": "daily", "time": "07:00"})
        for t in self.hub.schedule._tasks:  # both fell due two hours ago, with Vision off
            t["next_run"] = time.time() - 7200
        with patch.object(crews, "CREW_DIR", self.tmp / "crews"), TestClient(self.server.create_app(self.hub)):
            end = time.time() + 20
            ran = lambda: sorted(str(x).splitlines()[0].split(" (was due")[0] for x in _Reporter.prompts if str(x).startswith("[Scheduled] "))  # noqa: E731
            while time.time() < end and len(ran()) < 2:
                time.sleep(0.05)
            self.assertEqual(ran(), ["[Scheduled] Check the build", "[Scheduled] Morning brief"])  # neither lost, neither run as a scout's
            self.assertEqual(self.hub.projects.list(include_archived=True), [])
            self.assertFalse(any(str(x).startswith(CHECKIN_PREFIX) for x in _Reporter.prompts))

    def test_no_new_one_is_made(self):
        from fastapi.testclient import TestClient

        from vision.persona import system_prompt

        left = self.hub.projects.upsert({"goal": "Never ran", "workdirs": [self.dir.name]})
        self.hub.projects.archive(left["id"])
        with patch.object(projects, "NEW_SCOUTS", False), TestClient(self.server.create_app(self.hub)) as tc:
            for path, body in (("/scouts", {"text": "Triage issues every morning"}),
                               ("/projects", {"goal": "Triage issues", "workdir": self.dir.name}), ("/projects/adopt", {"chat": "c1"})):
                r = tc.post(path, json=body, headers=self.auth)
                self.assertEqual((r.status_code, r.json()["detail"]), (410, projects.NO_SCOUTS), path)
            self.assertEqual(self.hub.projects.list(), [])
            # One that is left can still be edited (an older app), and is turned into a chat when it is brought back and Vision next starts.
            self.assertEqual(tc.post("/projects", json={"id": left["id"], "title": "Shelved"}, headers=self.auth).json()["title"], "Shelved")
            draft = tc.post("/scouts/draft", json={"text": "Triage issues every morning at 8"}, headers=self.auth)  # its edit sheet asks as it is typed
            self.assertEqual((draft.status_code, draft.json()["words"]), (200, "Runs every morning at 8 AM and does this each time"))
        self.assertNotIn("vision project", system_prompt(False, tools=["Bash"], crew=True, opened=["claude"]))


class ToChatRestartTest(_ChatsBase):
    """What turning a scout into a chat sets is still so when Vision has started again."""

    def test_over_a_restart(self):
        from test_carry import LIMIT

        from vision import crew as crews
        from vision.scheduled import Schedule

        async def go():
            for target, new in ((projects, self.tmp / "projects"), (crews, self.tmp / "crews")):
                self.stack.enter_context(patch.object(target, "STORE_DIR" if target is projects else "CREW_DIR", new))
            hub = self.hub()
            hub.schedule = Schedule(self.tmp / "scheduled.json")
            project = hub.projects.upsert({"goal": "Triage new issues\nand label them", "title": "Triage", "workdirs": [str(self.tmp)]})
            chat = await hub.open_project_chat(project)
            # Its last turn ran into the plan's limit, which a project's chat doesn't settle in its journal.
            chat.journal.append("start", text="[Check-in] Scheduled run", voice=False)
            chat.journal.append("done", text="", error=LIMIT, session_id="s1")
            turned = await hub.scout_to_chat(project["id"])
            self.assertIs(turned, chat)
            told, = chat.shell_notes
            again = self.restarted(hub)
            again.schedule = Schedule(self.tmp / "scheduled.json")
            back = again.chats[chat.id]
            await asyncio.sleep(0.2)
            self.assertEqual((back.project, back.title, back.carry, back.brain.asked), ("", "Triage", None, []))  # the old turn isn't taken up again
            self.assertEqual(back.shell_notes, [told])  # the model is still to be told what it is now
            self.assertGreater(back.spoke_at, 0)
            self.assertIsNone(again.projects.get(project["id"]))
            back.queue("hello", False, False)
            await self.idle(back)
            self.assertEqual((back.brain.asked, back.shell_notes), (["hello"], []))
            later = self.restarted(again)
            self.assertEqual(later.chats[chat.id].shell_notes, [])  # told once
        self.run_async(go())


class ToChatCommandTest(unittest.TestCase):
    def test_the_command_asks_the_server(self):
        from typer.testing import CliRunner

        from vision import cli

        asked = []

        def call(path, body=None, method="", **_):
            asked.append((path, body))
            return {"chat": {"chat": "c1", "title": "Triage new issues"}}
        with patch.object(cli, "_serve_call", call):
            out = CliRunner().invoke(cli.app, ["project", "to-chat", "ab12"])
        self.assertEqual((out.exit_code, asked), (0, [("/projects/ab12/to_chat", {})]), out.output)
        self.assertIn("Triage new issues is a chat now", out.output)

    def test_a_chats_shell_never_lands_in_the_one_scout_that_is_left(self):
        from vision import cli

        left = [{"id": "ab12", "title": "Old news"}]
        with patch.object(cli, "_project_call", lambda path, body=None, method="", query="": [] if query else left):
            with patch.dict(os.environ, {"VISION_CHAT": "c1"}), self.assertRaisesRegex(SystemExit, "this chat is no scout's .*ab12 \\(Old news\\)"):
                cli._thread_project("")
            with patch.dict(os.environ, {"VISION_CHAT": ""}):
                self.assertEqual(cli._thread_project(""), left[0])  # a plain terminal means the only one there is
        with patch.object(cli, "_project_call", lambda path, body=None, method="", query="": []), patch.dict(os.environ, {"VISION_CHAT": ""}), \
                self.assertRaisesRegex(SystemExit, "scouts are chats now"):
            cli._thread_project("")


def asyncio_run(hub, coro):
    """Run a hub coroutine on the server's own loop (TestClient runs it in another thread)."""
    import asyncio

    return asyncio.run_coroutine_threadsafe(coro, hub.loop).result(10)


if __name__ == "__main__":
    unittest.main()
