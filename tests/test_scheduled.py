import asyncio
import datetime as dt
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from pathlib import Path

from test_carry import _Chats

from vision import scheduled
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

    def test_one_run_put_off_or_passed_over(self):
        s, now = Schedule(self.path), time.time()
        daily = s.upsert({"prompt": "bins", "kind": "reminder", "repeat": "daily", "time": "08:00"})
        later = s.put_off(daily["id"], 60)
        self.assertEqual((later["next_run"], later["time"]), (daily["next_run"] + 3600, "08:00"), "its own time stays for the days after")
        self.assertEqual(s.skip(daily["id"])["next_run"], next_run(daily, daily["next_run"] + 3600))
        day = dt.datetime.fromtimestamp(now) + dt.timedelta(days=1)
        once = s.upsert({"prompt": "dentist", "kind": "reminder", "repeat": "once", "date": day.date().isoformat(), "time": "14:00"})
        later = s.put_off(once["id"], 60)
        self.assertEqual((later["time"], later["next_run"]), ("15:00", once["next_run"] + 3600))
        self.assertEqual(s.put_off(once["id"], 10, now=later["next_run"] + 50)["next_run"], later["next_run"] + 650, "from now, once it has gone by")
        done = s.skip(once["id"])
        self.assertEqual((done["enabled"], done["next_run"]), (False, None))
        self.assertIsNone(s.skip(once["id"]))
        self.assertFalse(Schedule(self.path).get(once["id"])["enabled"])

    def test_due_moves_on_and_persists(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "weather", "repeat": "daily", "time": "08:00"})
        self.assertEqual(task["title"], "weather")
        when = task["next_run"]
        self.assertEqual([t["id"] for t in s.due(when + 1)], [task["id"]])
        self.assertEqual(s.due(when + 2), [])  # not twice
        again = Schedule(self.path).get(task["id"])
        self.assertGreater(again["next_run"], when)

    def test_a_missed_reminder_is_skipped(self):
        s = Schedule(self.path)
        task = s.upsert({"kind": "reminder", "prompt": "x", "repeat": "daily", "time": "08:00"})
        self.assertEqual(s.due(task["next_run"] + CATCH_UP + 60), [])
        self.assertGreater(s.get(task["id"])["next_run"], task["next_run"])

    def test_a_missed_prompt_runs_once_late(self):
        s = Schedule(self.path)
        task = s.upsert({"prompt": "x", "repeat": "daily", "time": "08:00"})
        once = s.upsert({"prompt": "y", "repeat": "once", "time": "08:00", "date": (dt.date.today() + dt.timedelta(days=1)).isoformat()})
        woke = task["next_run"] + 3 * 86400 + 7200  # asleep for three days
        late = {t["id"]: t["missed"] for t in s.due(woke)}
        self.assertEqual(late, {task["id"]: task["next_run"], once["id"]: once["next_run"]})
        self.assertEqual(s.due(woke + 60), [])  # once, however many it missed
        self.assertEqual(s.get(task["id"])["next_run"], next_run(task, woke))
        self.assertNotIn("missed", s.due(s.get(task["id"])["next_run"] + 60)[0])  # on time again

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
        task = s.upsert({"kind": "reminder", "prompt": "check", "chat": "c1", "repeat": "every", "every_minutes": 60})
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
        task = s.upsert({"kind": "reminder", "prompt": "x", "repeat": "once", "time": "08:00", "date": tomorrow})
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

    def test_the_prompts_of_a_chat_and_one_that_moves_to_another(self):
        s = Schedule(self.path)
        # Half a day from now, whatever the time is. At a fixed "23:00" this failed in the quarter of an hour before it,
        # when "every 15 minutes" comes after 11 PM (a CI run at 22:50 UTC).
        far = dt.datetime.fromtimestamp(time.time() + 12 * 3600).strftime("%H:%M")
        late = s.upsert({"prompt": "late", "repeat": "daily", "time": far, "chat": "c1"})
        soon = s.upsert({"prompt": "soon", "repeat": "every", "every_minutes": 15, "chat": "c1"})
        s.upsert({"prompt": "tea", "repeat": "daily", "time": "08:00", "chat": "c1", "kind": "reminder"})
        s.upsert({"prompt": "off", "repeat": "daily", "time": "08:00", "chat": "c1", "enabled": False})
        s.upsert({"prompt": "other", "repeat": "daily", "time": "08:00", "chat": "c2"})
        self.assertEqual([t["id"] for t in s.for_chat("c1")], [soon["id"], late["id"]])
        s.move(late["id"], "c3")
        again = Schedule(self.path)
        self.assertEqual([t["id"] for t in again.for_chat("c3")], [late["id"]])
        self.assertEqual(again.get(late["id"])["next_run"], late["next_run"])


class WordsTest(unittest.TestCase):
    def test_when_it_runs(self):
        for task, said in (({"repeat": "daily", "time": "07:00"}, "every day at 7 AM"), ({"repeat": "weekdays", "time": "09:30"}, "weekdays at 9:30 AM"),
                           ({"repeat": "weekly", "weekday": 6, "time": "18:00"}, "every Sunday at 6 PM"),
                           ({"repeat": "every", "every_minutes": 45}, "every 45 minutes"), ({"repeat": "every", "every_minutes": 60}, "every hour"),
                           ({"repeat": "every", "every_minutes": 120, "from": "09:00", "until": "23:00"}, "every 2 hours from 9 AM to 11 PM"),
                           ({"repeat": "every", "every_minutes": 360, "from": "20:00"}, "every 6 hours, starting at 8 PM"),
                           ({"repeat": "every", "every_minutes": 2880}, "every 2 days"),
                           ({"repeat": "once", "date": "2026-12-31", "time": "08:00"}, "once, on Thu 31 Dec at 8 AM")):
            self.assertEqual(scheduled.words(task), said)

    def test_what_the_command_line_takes(self):
        self.assertEqual([scheduled.minutes(t) for t in ("30m", "2h", "1d", "1h30m", "90 minutes")], [30, 120, 1440, 90, 90])
        self.assertEqual([scheduled.weekday(t) for t in ("monday", "Tue", "sun")], [0, 1, 6])
        for bad in ("soon", "2 potatoes", ""):
            with self.assertRaises(ValueError):
                scheduled.minutes(bad)
        for bad in ("m", "t", "funday", ""):
            with self.assertRaises(ValueError):
                scheduled.weekday(bad)

    def test_the_turn_it_brings_its_chat(self):
        task = {"id": "ab12", "title": "Morning brief", "prompt": "Give me the news.\nWhat they scheduled:\nshort", "repeat": "daily", "time": "07:00"}
        text = scheduled.turn(task, working=["Fix login"])
        self.assertEqual((scheduled.unwrap(text), scheduled.task_of(text)), ("Scheduled: Morning brief", "ab12"))
        self.assertEqual(scheduled.plain(text), "[Scheduled: Morning brief] " + task["prompt"])
        for said in ("not typed by the user just now", "(every day at 7 AM)", "do it afresh now", "still at work, which report by themselves: Fix login."):
            self.assertIn(said, text)
        self.assertTrue(text.endswith(task["prompt"]))
        late = scheduled.turn({**task, "repeat": "once", "date": "2026-12-31"}, missed=dt.datetime(2026, 12, 31, 7).timestamp())
        self.assertEqual(scheduled.unwrap(late), "Scheduled: Morning brief (was due at 7:00 AM on Thu 31 Dec)")
        self.assertIn("this computer was asleep or Vision was off, so it runs now, once", late)
        self.assertNotIn("afresh", late)  # there is one run of it
        now = scheduled.turn(task, why="now")
        self.assertEqual(scheduled.unwrap(now), "Scheduled: Morning brief (run now)")
        self.assertIn("they asked for a run of it just now", now)
        watch = scheduled.turn({"id": "w1", "watch": True, "title": "Watch: build", "prompt": "say what broke"})
        self.assertEqual((scheduled.unwrap(watch), scheduled.task_of(watch)), ("Watch: build", "w1"))
        self.assertIn("one of their watches fires", watch)
        for other in ("[Scheduled: Backup] back it up", "hello", "[Scheduled] no data"):
            self.assertEqual((scheduled.unwrap(other), scheduled.task_of(other), scheduled.plain(other)), (None, "", other))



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
            # One still waiting to start there isn't sent a second time beside it.
            hub.run_task(task)
            hub.run_task(task)
            self.assertEqual(len(chat._scheduled), 1)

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
            self.assertEqual([(title, body.rsplit("\n", 1)[-1], cid) for title, body, cid in hub.pushed], [(t, t, chat.id) for t in ("first", "last")])

            # A scheduled task needs a separate reply even when this model accepts mid-turn input.
            chat.queue("busy", speak=False, voice=False)
            chat._driver = Mock()
            hub.run_task(task)
            chat._driver.steer.assert_not_called()
            await chat._turn_task
            self.assertEqual([(title, cid) for title, _, cid in hub.pushed[2:]], [("last", chat.id)])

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
            self.assertEqual([r["text"] for r in hub.reminded], ["Reminder: tea"])  # for windows that only look in
            hub.chats = {}
            self.assertIsNone(hub.run_task(task))  # no chat is opened for a reminder
            self.assertEqual(hub.pushed[-1], ("Reminder", "tea", ""))


class InAChatTest(_Chats):
    """A scheduled prompt as a turn of an ordinary chat (Hub.run_task)."""

    def hub(self, **brain):
        hub = super().hub(**brain)
        hub.schedule = Schedule(self.tmp / "scheduled.json")
        return hub

    def job(self, hub, chat=None, **more):
        return hub.schedule.upsert({"prompt": "Give me the news", "title": "Morning brief", "repeat": "daily", "time": "07:00",
                                    **({"chat": chat.id} if chat else {}), **more})

    @staticmethod
    def held(chat):
        """The chat's replies last until what is returned is set."""
        going, ask = threading.Event(), chat.brain.ask
        chat.brain.ask = lambda *a, **k: (ask(*a, **k), going.wait(20))[0]
        return going

    def test_it_is_a_note_there_and_told_what_it_is(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            task = self.job(hub, chat)
            self.assertEqual(chat.summary()["scheduled"], [{"id": task["id"], "title": "Morning brief", "words": "every day at 7 AM",
                                                             "next": round(task["next_run"], 1)}])
            chat.auto_steps = 30  # reports of its agents, with nobody saying a word
            self.assertIs(hub.run_task(task), chat)
            await self.idle(chat)
            asked, = chat.brain.asked
            self.assertEqual((scheduled.unwrap(asked), scheduled.task_of(asked)), ("Scheduled: Morning brief", task["id"]))
            self.assertTrue(asked.endswith("What they scheduled:\nGive me the news"))
            row = chat.history(10)[0]
            self.assertEqual((row["role"], row["text"]), ("note", "Scheduled: Morning brief"))
            starts = [e for e in hub.events_seen if e["type"] == "start"]
            self.assertEqual(starts[-1]["note"], "Scheduled: Morning brief")
            (title, body, cid), kind = self.pushed[-1]
            self.assertEqual((title, body, cid, kind["kind"]), ("Morning brief", f"ok: {asked}", chat.id, "scheduled"))
            self.assertEqual((chat.auto_steps, chat.spoke_at > 0), (0, True))  # it is their word, said ahead of time
            hub.run_task({**task, "missed": dt.datetime(2026, 12, 31, 7).timestamp()})
            await self.idle(chat)
            hub.run_task(task, why="now")
            await self.idle(chat)
            self.assertEqual([scheduled.unwrap(t) for t in chat.brain.asked[1:]],
                             ["Scheduled: Morning brief (was due at 7:00 AM on Thu 31 Dec)", "Scheduled: Morning brief (run now)"])
        self.run_async(go())

    def test_a_run_isnt_doubled_while_the_last_one_is_going_or_waiting(self):
        async def go():
            from vision.carry import Carry

            hub = self.hub()
            chat = self.chat(hub)
            task, other = self.job(hub, chat), self.job(hub, chat, title="Evening brief", time="19:00")
            going = self.held(chat)
            hub.run_task(task)
            await self.until(lambda: chat.brain.asked)
            hub.run_task(task)  # the last one is still being answered
            self.assertEqual(len(chat._pending), 0)
            hub.run_task(other)  # another one is not what it is waiting for
            hub.run_task(other)
            line = "[Scheduled: Evening brief] Give me the news"
            self.assertEqual(chat.summary()["queued"], [line])
            self.assertTrue(chat.unqueue(line))
            hub.run_task(other)  # taken back out: it may be sent again
            self.assertEqual(chat.summary()["queued"], [line])
            going.set()
            await self.idle(chat)
            self.assertEqual([scheduled.task_of(t) for t in chat.brain.asked], [task["id"], other["id"]])
            # Out of usage, the run waits with the chat: the next one doesn't join it.
            chat.carry = Carry(at=time.time() + 500, text=chat.brain.asked[0])
            hub.run_task(task)
            self.assertEqual((chat.busy, len(chat.brain.asked)), (False, 2))
            # Busy for another reason once its run is over (a model being switched), it is not that run still going.
            chat.carry, chat.busy = None, True
            self.assertFalse(chat.runs_task(task["id"]))
            chat.busy = False
        self.run_async(go())

    def test_every_firing_of_a_watch_gets_its_turn(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            going = self.held(chat)
            fired = {"id": "w1", "kind": "task", "watch": True, "title": "Watch: build", "chat": chat.id}
            hub.run_task({**fired, "prompt": "say what broke (it saw: one)"})
            await self.until(lambda: chat.brain.asked)
            self.assertEqual((chat.summary()["user_note"], chat.summary()["user_text"]), ("Watch: build", ""))  # no bubble of the user's on a phone
            hub.run_task({**fired, "prompt": "say what broke (it saw: two)"})  # it kept watching, and saw something else
            going.set()
            await self.until(lambda: len(chat.brain.asked) == 2 and not chat.busy)
            self.assertTrue(chat.brain.asked[1].endswith("(it saw: two)"))
        self.run_async(go())

    def test_a_job_of_its_own_gets_a_chat_and_keeps_it(self):
        async def go():
            hub = self.hub()
            task = self.job(hub)
            chat = await hub.run_task_off_loop(task)
            await self.idle(chat)
            self.assertEqual((chat.title, hub.schedule.get(task["id"])["chat"]), ("Morning brief", chat.id))
            self.assertEqual(scheduled.unwrap(chat.brain.asked[0]), "Scheduled: Morning brief")
            self.assertIs(await hub.run_task_off_loop(hub.schedule.get(task["id"])), chat)
            await self.idle(chat)
            self.assertEqual((len(chat.brain.asked), len(hub.chats)), (2, 1))
            await hub.close_from_app(chat)
            toasts = [e["text"] for e in hub.events_seen if e["type"] == "toast"]
            self.assertEqual(toasts[-1], "“Morning brief” still runs every day at 7 AM, in a new chat. Cancel under Coming up.")
            new = await hub.run_task_off_loop(hub.schedule.get(task["id"]))
            await self.idle(new)
            self.assertEqual((new is chat, hub.schedule.get(task["id"])["chat"]), (False, new.id))
            hub.schedule.delete(task["id"])
            before = len([e for e in hub.events_seen if e["type"] == "toast"])
            await hub.close_from_app(new)
            self.assertEqual(len([e for e in hub.events_seen if e["type"] == "toast"]), before)  # nothing left to say
        self.run_async(go())

    def test_set_changed_and_removed_over_http(self):
        from fastapi.testclient import TestClient

        from vision import server

        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            return hub, chat
        hub, chat = asyncio.run(go())
        self.stack.enter_context(patch_warm_up(server))
        with TestClient(server.create_app(hub), headers={"Authorization": "Bearer tok"}) as tc:
            made = tc.post("/scheduled", json={"prompt": "Check the build", "repeat": "every", "every_minutes": 120, "from": "09:00",
                                              "until": "23:00", "chat": chat.id}).json()
            self.assertEqual([t["time"] for t in tc.get("/scheduled").json()], [""])  # the iPhone's list wants one on every task
            shown = [e for e in hub.events_seen if e.get("type") == "chat" and e.get("chat") == chat.id][-1]["scheduled"]
            self.assertEqual([(t["id"], t["words"]) for t in shown], [(made["id"], "every 2 hours from 9 AM to 11 PM")])
            tc.post("/scheduled", json={"id": made["id"], "enabled": False})
            self.assertEqual([e for e in hub.events_seen if e.get("type") == "chat"][-1]["scheduled"], [])
            tc.post("/scheduled", json={"id": made["id"], "enabled": True})
            self.assertEqual(tc.post(f"/scheduled/{made['id']}/later", json={"minutes": "x"}).status_code, 400)
            self.assertEqual(tc.post(f"/scheduled/{made['id']}/later", json={"minutes": 30}).json()["id"], made["id"])
            self.assertEqual(tc.post(f"/scheduled/{made['id']}/sooner", json={}).status_code, 404)
            with patch.object(hub, "run_task_off_loop", AsyncMock(return_value=None)) as run:
                self.assertEqual(tc.post(f"/scheduled/{made['id']}/run").json(), {}, "run is its own route")
            run.assert_awaited_once()
            self.assertEqual(tc.delete(f"/scheduled/{made['id']}").status_code, 200)
            self.assertEqual([e for e in hub.events_seen if e.get("type") == "chat"][-1]["scheduled"], [])
            past = {"prompt": "x", "repeat": "once", "date": "2000-01-01", "time": "08:00"}
            self.assertEqual(tc.post("/scheduled", json=past).status_code, 400)  # a job of its own that would never run
            self.assertEqual(hub.schedule.list(), [])


class CommandTest(unittest.TestCase):
    """`vision schedule` and `vision remind`: what they send the server."""

    def run_it(self, *args):
        import os
        from unittest.mock import patch

        from typer.testing import CliRunner

        from vision import cli

        sent = []

        def call(path, body=None, method="", **_):
            sent.append(body)
            return {**body, "id": "ab12", "title": "x", "next_run": dt.datetime(2026, 12, 31, 9).timestamp()}
        with patch.object(cli, "_serve_call", call), patch.object(cli, "_ancestors", return_value=[]), patch.dict(os.environ, {"VISION_CHAT": "c1"}):
            out = CliRunner().invoke(cli.app, list(args))
        return out, sent

    def test_every_so_often_within_hours(self):
        out, (body,) = self.run_it("schedule", "look", "at", "the", "queue", "--every", "2h", "--from", "9am", "--until", "11pm")
        self.assertEqual(out.exit_code, 0, out.output)
        self.assertEqual({k: body[k] for k in ("kind", "prompt", "chat", "repeat", "every_minutes", "from", "until")},
                         {"kind": "task", "prompt": "look at the queue", "chat": "c1", "repeat": "every", "every_minutes": 120, "from": "09:00", "until": "23:00"})
        self.assertIn("ab12: task set for Thu 31 Dec 09:00 AM, then every 2 hours from 9 AM to 11 PM", out.output)
        out, (body,) = self.run_it("remind", "stretch", "--every", "45m")
        self.assertEqual((body["kind"], body["every_minutes"], "from" in body), ("reminder", 45, False))

    def test_a_weekly_one_names_its_day(self):
        out, (body,) = self.run_it("schedule", "the week ahead", "--repeat", "weekly", "--at", "9am", "--on", "monday")
        self.assertEqual((out.exit_code, body["repeat"], body["weekday"], body["time"]), (0, "weekly", 0, "09:00"))
        self.assertIn("then every Monday at 9 AM", out.output)
        _, (body,) = self.run_it("schedule", "the week ahead", "--repeat", "weekly", "--at", "9am")
        self.assertEqual(body["weekday"], dt.datetime.now().weekday())

    def test_what_doesnt_go_together(self):
        for args, why in ((("--every", "2h", "--at", "9am"), "--every goes with"), (("--from", "9am", "--at", "10am"), "go with --every"),
                          (("--every", "soon"), "not a length of time"), (("--repeat", "daily", "--at", "9am", "--on", "monday"), "takes --at only"),
                          (("--repeat", "weekly", "--at", "9am", "--on", "funday"), "not a day of the week"), ((), "give one of")):
            out, sent = self.run_it("schedule", "x", *args)
            self.assertEqual((out.exit_code != 0, sent), (True, []), args)
            self.assertIn(why, out.output + str(out.exception))


def patch_warm_up(server):
    from unittest.mock import patch

    return patch.object(server.Hub, "warm_up", lambda self: None)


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
                                  schedule=Schedule(Path(d) / "s.json"), scheduled_changed=lambda *tasks: posted.append({"type": "scheduled"}),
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

            # One set from a chat (one on its own gets a chat at its first run: InAChatTest).
            r = client.post("/scheduled", json={"prompt": "news", "repeat": "daily", "time": "07:15", "chat": "c1"},
                            headers=auth)
            self.assertEqual(r.status_code, 200)
            tid = r.json()["id"]
            self.assertEqual(len(notes), 1)  # the chat it was set from says so
            self.assertTrue(notes[0]["text"].startswith("Scheduled for ") and notes[0]["text"].endswith(", then every day at 7:15 AM: news"), notes)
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
