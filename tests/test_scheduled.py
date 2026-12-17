import datetime as dt
import tempfile
import unittest

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from pathlib import Path

from vision.scheduled import CATCH_UP, Schedule, clean, next_run


def at(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm).timestamp()


class NextRunTest(unittest.TestCase):
    def test_daily_rolls_to_tomorrow(self):
        t = {"repeat": "daily", "time": "08:30"}
        self.assertEqual(next_run(t, at(2026, 9, 25, 9, 0)), at(2026, 9, 26, 8, 30))
        self.assertEqual(next_run(t, at(2026, 9, 25, 8, 0)), at(2026, 9, 25, 8, 30))

    def test_weekdays_skip_weekend(self):
        t = {"repeat": "weekdays", "time": "07:00"}
        # Friday 25 Sep 2026 after 7 → Monday 28th
        self.assertEqual(next_run(t, at(2026, 9, 25, 9, 0)), at(2026, 9, 28, 7, 0))

    def test_weekly(self):
        t = {"repeat": "weekly", "time": "18:00", "weekday": 6}
        self.assertEqual(next_run(t, at(2026, 9, 25, 9, 0)), at(2026, 9, 27, 18, 0))

    def test_once_in_the_past_is_none(self):
        t = {"repeat": "once", "time": "07:00", "date": "2026-09-25"}
        self.assertIsNone(next_run(t, at(2026, 9, 25, 9, 0)))

    def test_clean_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            clean({"prompt": "", "repeat": "daily", "time": "08:00"})
        with self.assertRaises(ValueError):
            clean({"prompt": "x", "repeat": "hourly", "time": "08:00"})
        with self.assertRaises(ValueError):
            clean({"prompt": "x", "repeat": "daily", "time": "25:00"})


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "scheduled.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_due_moves_on_and_persists(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "weather", "repeat": "daily", "time": "08:00"})
        self.assertEqual(task["title"], "weather")
        when = task["next_run"]
        self.assertEqual([t["id"] for t in s.due(when + 1)], [task["id"]])
        self.assertEqual(s.due(when + 2), [])  # not twice
        again = Schedule(self.path).get(task["id"])
        self.assertGreater(again["next_run"], when)

    def test_missed_run_is_skipped(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "x", "repeat": "daily", "time": "08:00"})
        self.assertEqual(s.due(task["next_run"] + CATCH_UP + 60), [])
        self.assertGreater(s.get(task["id"])["next_run"], task["next_run"])

    def test_sleeping_through_yesterday_does_not_skip_today(self):
        s = Schedule(self.path)
        task = s.upsert({"kind": "reminder", "prompt": "tea", "repeat": "daily", "time": "08:00"})
        today = next_run(task, task["next_run"])
        now = today + CATCH_UP
        self.assertEqual([t["id"] for t in s.due(now)], [task["id"]])
        self.assertEqual(Schedule(self.path).due(now + 1), [])
        self.assertEqual(s.get(task["id"])["next_run"], next_run(task, now))

    def test_interval_catches_up_once_and_only_inside_the_window(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "check", "chat": "c1", "repeat": "every", "every_minutes": 60})
        recent = task["next_run"] + 3 * 3600
        self.assertEqual(s.due(recent + CATCH_UP + 1), [])
        self.assertEqual([t["id"] for t in s.due(recent + 7200 + 60)], [task["id"]])
        self.assertEqual(s.get(task["id"])["next_run"], recent + 10800)

    def test_once_switches_off_after_running(self):
        s = Schedule(self.path)
        tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        task = s.upsert({"prompt": "x", "repeat": "once", "time": "08:00", "date": tomorrow})
        self.assertEqual(len(s.due(task["next_run"])), 1)
        self.assertFalse(s.get(task["id"])["enabled"])

    def test_stale_one_off_stays_skipped(self):
        s = Schedule(self.path)
        tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        task = s.upsert({"prompt": "x", "repeat": "once", "time": "08:00", "date": tomorrow})
        self.assertEqual(s.due(task["next_run"] + CATCH_UP + 1), [])
        self.assertFalse(Schedule(self.path).get(task["id"])["enabled"])

    def test_edit_and_delete(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "x", "repeat": "daily", "time": "08:00"})
        s.upsert({"id": task["id"], "enabled": False})
        self.assertFalse(s.get(task["id"])["enabled"])
        self.assertIsNone(s.get(task["id"])["next_run"])
        self.assertTrue(s.delete(task["id"]))
        self.assertEqual(s.list(), [])

    def test_kind_and_chat_are_kept_through_an_edit(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "tea", "repeat": "daily", "time": "08:00", "kind": "reminder", "chat": "c1"})
        self.assertEqual((task["kind"], task["chat"]), ("reminder", "c1"))
        self.assertEqual(s.upsert({"prompt": "x", "repeat": "daily", "time": "08:00"})["kind"], "task")
        edited = s.upsert({"id": task["id"], "time": "09:00"})  # the phone's form knows neither field
        self.assertEqual((edited["kind"], edited["chat"]), ("reminder", "c1"))
        with self.assertRaises(ValueError):
            s.upsert({"prompt": "x", "repeat": "daily", "time": "08:00", "kind": "alarm"})



class CheckinScheduleTest(unittest.TestCase):
    """A scout's check-in: tied to a project, may repeat every N minutes, and a missed
    one runs once when Vision is back instead of being skipped."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "scheduled.json"

    def test_a_checkin_needs_its_project_but_no_prompt(self):
        with self.assertRaises(ValueError):
            clean({"kind": "checkin", "repeat": "daily", "time": "08:00"})
        t = clean({"kind": "checkin", "project": "p1", "repeat": "daily", "time": "08:00"})
        self.assertEqual((t["title"], t["prompt"], t["project"]), ("Scout", "", "p1"))

    def test_a_folder_is_optional_and_kept_through_an_edit(self):
        news = clean({"prompt": "USA news brief", "repeat": "daily", "time": "07:00"})
        self.assertEqual(news["workdir"], "")
        t = clean({"prompt": "check the build", "repeat": "daily", "time": "08:00", "workdir": "/tmp/repo"})
        self.assertEqual(clean({"time": "09:00"}, t)["workdir"], "/tmp/repo")
        self.assertEqual(clean({"workdir": ""}, t)["workdir"], "")

    def test_an_interval_can_start_at_a_time_and_keep_to_hours(self):
        import datetime as dt

        at = lambda d, h, m=0: dt.datetime(2026, 12, d, h, m).timestamp()  # noqa: E731
        body = {"kind": "checkin", "project": "p", "repeat": "every"}
        six = clean({**body, "every_minutes": 360, "from": "8pm"})
        self.assertEqual([next_run(six, at(16, h, 1)) for h in (1, 2, 13, 20)], [at(16, 2), at(16, 8), at(16, 14), at(17, 2)])
        day = clean({**body, "every_minutes": 60, "from": "09:00", "until": "23:00"})
        self.assertEqual([next_run(day, at(16, h)) for h in (3, 9, 22, 23)], [at(16, 9), at(16, 10), at(16, 23), at(17, 9)])
        night = clean({**body, "every_minutes": 120, "from": "22:00", "until": "04:00"})
        self.assertEqual([next_run(night, at(16, h)) for h in (1, 4, 22)], [at(16, 2), at(16, 22), at(17, 0)])
        self.assertEqual(clean({"every_minutes": 120}, day)["until"], "23:00")  # an edit that leaves the hours out keeps them
        self.assertEqual(clean({"from": "", "until": ""}, day)["from"], "")
        self.assertNotIn("from", clean({"repeat": "daily", "time": "08:00"}, day))
        with self.assertRaises(ValueError):
            clean({**body, "every_minutes": 2880, "from": "09:00"})

    def test_every_n_minutes_counts_from_when_it_was_set(self):
        with self.assertRaises(ValueError):
            clean({"kind": "checkin", "project": "p", "repeat": "every", "every_minutes": 5})
        t = clean({"kind": "checkin", "project": "p", "repeat": "every", "every_minutes": 120})
        self.assertAlmostEqual(t["next_run"], t["anchor"] + 7200, delta=1)
        self.assertEqual(next_run(t, t["anchor"] + 7200 * 3 + 10), t["anchor"] + 7200 * 4)
        kept = clean({"enabled": True}, t)  # an edit that leaves the interval alone keeps its rhythm
        self.assertEqual(kept["anchor"], t["anchor"])
        daily = clean({"repeat": "daily", "time": "08:00"}, t)
        self.assertNotIn("every_minutes", daily)

    def test_a_missed_checkin_runs_once_late(self):
        s = Schedule(self.path)
        task = s.upsert({"kind": "checkin", "project": "p1", "repeat": "daily", "time": "08:00"})
        late = task["next_run"] + 3 * 86400 + 60  # three days asleep
        due = s.due(late)
        self.assertEqual([(t["id"], t["missed"]) for t in due], [(task["id"], task["next_run"])])
        self.assertEqual(s.due(late + 1), [])  # once, not three times
        self.assertGreater(s.get(task["id"])["next_run"], late)
        self.assertEqual(s.for_project("p1")["id"], task["id"])
        self.assertIsNone(s.for_project("p2"))


class WhenTest(unittest.TestCase):
    def test_clock_spellings(self):
        from vision.scheduled import parse_clock

        self.assertEqual([parse_clock(t) for t in ("18:00", "6pm", "6.30 PM", "12am", "12pm", "7")],
                         ["18:00", "18:00", "18:30", "00:00", "12:00", "07:00"])
        for bad in ("25:00", "13pm", "soon", ""):
            with self.assertRaises(ValueError):
                parse_clock(bad)

    def test_delay_rounds_up_to_the_minute(self):
        from vision.scheduled import when

        now = dt.datetime(2026, 10, 5, 23, 50, 30).timestamp()
        self.assertEqual(when("20m", now=now), ("2026-10-06", "00:11"))
        self.assertEqual(when("1h30m", now=at(2026, 10, 5, 9, 0)), ("2026-10-05", "10:30"))
        self.assertEqual(when("2 days", now=at(2026, 10, 5, 9, 0)), ("2026-10-07", "09:00"))
        with self.assertRaises(ValueError):
            when("a while", now=now)

    def test_clock_means_its_next_occurrence_unless_a_day_is_named(self):
        from vision.scheduled import when

        now = at(2026, 10, 5, 15, 0)
        self.assertEqual(when(clock="6pm", now=now), ("2026-10-05", "18:00"))
        self.assertEqual(when(clock="9:00", now=now), ("2026-10-06", "09:00"))
        self.assertEqual(when(clock="9:00", day="tomorrow", now=now), ("2026-10-06", "09:00"))
        self.assertEqual(when(clock="9:00", day="2026-10-20", now=now), ("2026-10-20", "09:00"))


class FiringTest(unittest.TestCase):
    """Hub.run_task: a task goes back to the chat it was set from; a reminder runs no model."""

    def _hub(self, d):
        from unittest.mock import Mock

        from vision import server
        from vision.config import Config

        cfg = Config()
        hub = server.Hub(cfg, Mock(session_id=None), "tok", log=lambda *_: None, follow_defaults=False,
                         open_initial=False, journal_enabled=False)
        hub.schedule = Schedule(Path(d) / "s.json")
        hub.pushed = []
        hub.push = lambda title, body, chat="", **kw: hub.pushed.append((title, body, chat))
        return hub

    def test_one_failed_task_does_not_drop_the_rest_of_the_batch(self):
        import asyncio
        from unittest.mock import Mock, patch

        with tempfile.TemporaryDirectory() as d, patch("vision.server.shutil.which", return_value=None):
            hub = self._hub(d)
            chat = Mock(id="c1", closed=False)
            chat.remind.side_effect = OSError("chat disconnected")
            hub.chats = {"c1": chat}
            reminder = {"kind": "reminder", "repeat": "daily", "time": "08:00"}
            hub.schedule.upsert({**reminder, "prompt": "one", "chat": "c1"})
            second = hub.schedule.upsert({**reminder, "prompt": "two"})
            batch = hub.schedule.due(second["next_run"])
            with patch.object(hub.schedule, "due", return_value=batch), \
                    patch("asyncio.sleep", side_effect=asyncio.CancelledError), self.assertRaises(asyncio.CancelledError):
                asyncio.run(hub._watch_schedule())
            chat.remind.assert_called_once()
            self.assertEqual(hub.pushed, [("Reminder", "two", "")])

    def test_a_task_runs_in_its_chat_and_pushes_that_reply(self):
        from unittest.mock import Mock, patch

        from vision.server import LinkedChat

        with tempfile.TemporaryDirectory() as d:
            hub = self._hub(d)
            chat = LinkedChat(hub, {"pid": 1})
            chat.link = Mock()
            hub.chats = {chat.id: chat}
            chat.on_event({"type": "start", "text": "earlier"})
            task = hub.schedule.upsert({"prompt": "check the build", "repeat": "daily", "time": "08:00", "chat": chat.id})
            self.assertIs(hub.run_task(task), chat)
            prompt = chat.link.send.call_args.args[0]["text"]
            self.assertEqual(prompt, f"[Scheduled: {task['title']}] check the build")
            self.assertEqual(hub.schedule.get(task["id"])["last_chat"], chat.id)
            chat.on_event({"type": "done", "text": "the reply already under way"})
            chat.on_event({"type": "start", "text": "unrelated"})
            chat.on_event({"type": "done", "text": "another reply"})
            self.assertEqual(hub.pushed, [])
            chat.on_event({"type": "start", "text": prompt})
            chat.on_event({"type": "done", "text": "build is green"})
            hub.run_task(task)
            self.assertTrue(chat.unqueue(prompt))
            chat.on_event({"type": "start", "text": prompt})
            chat.on_event({"type": "done", "text": "a later turn"})
            self.assertEqual(hub.pushed, [(task["title"], "build is green", chat.id)])
            # Its chat has gone: a fresh one, as a task from the phone's form gets.
            hub.chats = {}
            fresh = Mock(id="c2", journal=None, title="t")
            with patch.object(hub, "open_chat", return_value=fresh) as opened:
                self.assertIs(hub.run_task(task, brain=Mock(), cfg=hub.cfg), fresh)
            opened.assert_called_once()
            fresh.queue.assert_called_once_with("check the build", speak=False, voice=False, push_title=task["title"])

    def test_each_scheduled_turn_pushes_its_own_reply_in_a_busy_chat(self):
        import asyncio
        from unittest.mock import Mock, patch

        from tests.test_server import _StubBrain

        async def run(hub):
            hub.cfg.brain.checkpoints = False
            brain = _StubBrain(hub.cfg.brain, delay=0)
            chat = hub.open_chat(brain, hub.cfg, title="Builds")
            chat.queue("in progress", speak=False, voice=False)
            for title in ("first", "removed", "last"):
                task = hub.schedule.upsert({"prompt": title, "chat": chat.id, "repeat": "daily", "time": "08:00"})
                hub.run_task(task)
                chat.queue("ordinary", speak=False, voice=False)
            self.assertTrue(chat.unqueue("[Scheduled: removed] removed"))
            await chat._turn_task
            self.assertEqual(hub.pushed, [(t, f"echo: [Scheduled: {t}] {t}", chat.id) for t in ("first", "last")])

            # A scheduled task needs a separate reply even when this model accepts mid-turn input.
            chat.queue("busy", speak=False, voice=False)
            chat._driver = Mock()
            hub.run_task(task)
            chat._driver.steer.assert_not_called()
            await chat._turn_task
            self.assertEqual(hub.pushed[2:], [("last", "echo: [Scheduled: last] last", chat.id)])

        with tempfile.TemporaryDirectory() as d, patch("vision.server.warm_soon"), \
                patch("vision.usage.usage_seen", return_value=None), patch("vision.server._record_agents"):
            asyncio.run(run(self._hub(d)))

    def test_a_reminder_notes_its_chat_and_pushes_without_a_turn(self):
        from unittest.mock import Mock, patch

        from vision import server

        with tempfile.TemporaryDirectory() as d, patch.object(server.shutil, "which", lambda _: None):
            hub = self._hub(d)
            chat = Mock(id="c1", closed=False)
            hub.chats = {"c1": chat}
            task = hub.schedule.upsert({"prompt": "tea", "repeat": "daily", "time": "08:00", "chat": "c1", "kind": "reminder"})
            hub.run_task(task)
            chat.remind.assert_called_once_with("Reminder: tea")
            chat.queue.assert_not_called()
            self.assertEqual(hub.pushed, [("Reminder", "tea", "c1")])
            hub.chats = {}
            self.assertIsNone(hub.run_task(task))  # no chat is opened for a reminder
            self.assertEqual(hub.pushed[-1], ("Reminder", "tea", ""))


if __name__ == "__main__":
    unittest.main()


class EndpointTest(unittest.TestCase):
    def test_library_thumb_and_scheduled_routes(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from fastapi.testclient import TestClient
        from PIL import Image

        from vision import library, server

        with tempfile.TemporaryDirectory() as d:
            uploads = Path(d) / "uploads"
            uploads.mkdir()
            Image.new("RGB", (800, 600), (200, 30, 30)).save(uploads / "20260925-101010-abcdef.jpg")
            (uploads / "20260925-101011-abcdef-notes.txt").write_text("hi")
            posted = []
            notes = []
            chat = SimpleNamespace(post=notes.append)
            hub = SimpleNamespace(authorized=lambda t: t == "t", log=lambda _: None, post=posted.append,
                                  schedule=Schedule(Path(d) / "s.json"),
                                  task_chat=lambda task: chat if task.get("chat") == "c1" else None)
            client = TestClient(server.create_app(hub))
            auth = {"Authorization": "Bearer t"}
            with patch.object(server, "UPLOAD_DIR", uploads), patch.object(library, "THUMB_DIR", Path(d) / "thumbs"), \
                    patch.object(library, "_session_logs", lambda: []):
                items = client.get("/library", headers=auth).json()
                self.assertEqual({(i["kind"], i["name"]) for i in items},
                                 {("image", "20260925-101010-abcdef.jpg"), ("file", "notes.txt")})
                pic = next(i for i in items if i["kind"] == "image")["path"]
                r = client.get("/thumb", params={"path": pic, "size": 100}, headers=auth)
                self.assertEqual(r.status_code, 200)
                import io
                self.assertEqual(max(Image.open(io.BytesIO(r.content)).size), 100)
                self.assertEqual(client.get("/thumb", params={"path": "/etc/hostname"}, headers=auth).status_code, 404)
                # A listed file comes back whole, under its own name, to open or save on the phone; nothing else does.
                notes_path = next(i for i in items if i["kind"] == "file")["path"]
                got = client.get("/library/file", params={"path": notes_path}, headers=auth)
                self.assertEqual((got.status_code, got.content), (200, b"hi"))
                self.assertIn('filename="notes.txt"', got.headers["content-disposition"])
                self.assertEqual(client.get("/library/file", params={"path": "/etc/hostname"}, headers=auth).status_code, 404)
                self.assertEqual(client.get("/library/file", params={"path": notes_path}).status_code, 401)

            # One set from a chat (one on its own becomes a scout: test_scouts).
            r = client.post("/scheduled", json={"prompt": "news", "repeat": "daily", "time": "07:15", "chat": "c1"},
                            headers=auth)
            self.assertEqual(r.status_code, 200)
            tid = r.json()["id"]
            self.assertEqual(len(notes), 1)  # the chat it was set from says so
            self.assertTrue(notes[0]["text"].startswith("Scheduled for ") and notes[0]["text"].endswith(", daily: news"), notes)
            # One that repeats by the minute has no clock time to name.
            r = client.post("/scheduled", json={"prompt": "stretch", "kind": "reminder", "repeat": "every", "every_minutes": 90}, headers=auth)
            self.assertEqual((r.status_code, r.json()["every_minutes"]), (200, 90))
            client.delete(f"/scheduled/{r.json()['id']}", headers=auth)
            self.assertEqual(client.post("/scheduled", json={"prompt": "x", "repeat": "daily", "time": "7", "chat": "c1"},
                                         headers=auth).status_code, 400)
            self.assertEqual([t["id"] for t in client.get("/scheduled", headers=auth).json()], [tid])
            self.assertEqual(client.delete(f"/scheduled/{tid}", headers=auth).status_code, 200)
            self.assertEqual(client.get("/scheduled", headers=auth).json(), [])
            self.assertIn({"type": "scheduled"}, posted)
