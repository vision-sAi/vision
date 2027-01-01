"""Project threads (vision/runs.py): the thread store, threads starting outside any turn, queueing behind
max_threads, follow-ups and answers in the same session, restart and resume, worktrees, the server's
thread endpoints and frames, and the `vision thread` commands."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vision import projects, runs
from vision.brain import Turn
from vision.config import BrainConfig, Config
from vision.runs import ProjectThreads, ThreadStore

DONE = dict(status="completed", summary="Added the endpoint.", changes=["server.py"], checks=["tests: passed"], findings=[], question=None)
LOOKED = dict(status="completed", summary="Read it all.", changes=[], checks=[], findings=["it's fine"], question=None)
ASKS = dict(status="needs_input", summary="Need a choice.", changes=[], checks=[], findings=[], question="Postgres or SQLite?")


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting")


class FakeWorker:
    """A worker brain: each ask() takes the next scripted result (a dict, or an Event to block on first)."""

    def __init__(self, *script, session="s1"):
        self.script = list(script)
        self.prompts: list[dict] = []
        self.session_id = None
        self.session = session
        self.resumed = None
        self.cfg = SimpleNamespace(model="opus", effort="medium", denied_tools=[])
        self.cancelled = threading.Event()

    def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
        self.prompts.append(json.loads(prompt))
        step = self.script.pop(0) if self.script else DONE
        if isinstance(step, threading.Event):
            self.on_session(self.session)  # a real worker says its session at its first event
            if on_tool:
                on_tool(SimpleNamespace(name="Bash", detail="pytest -q"))
            step.wait(5)
            if self.cancelled.is_set():
                self.cancelled.clear()
                return Turn(is_error=True, error="cancelled", session_id=self.session)
            step = self.script.pop(0) if self.script else DONE
        self.session_id = self.session
        return Turn(data=step, session_id=self.session)

    def resume(self, session_id):
        self.resumed = session_id

    def cancel(self):
        self.cancelled.set()

    def steer(self, text):
        self.prompts.append(json.loads(text))
        return True


class ThreadsTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
        (self.tmp / "work").mkdir()
        self.workers: list[FakeWorker] = []
        self.built: list[tuple] = []
        p = patch.object(runs, "make_worker", side_effect=self._make)
        p.start()
        self.addCleanup(p.stop)
        self.changes: list[dict] = []
        self.stops: list[dict] = []
        self.addCleanup(self._join_workers)  # runs before the folder goes (cleanups run last-in first-out)

    @staticmethod
    def _join_workers():
        """Every thread's worker done writing its records before its project folder is removed."""
        for t in threading.enumerate():
            if t.name.startswith("thread-") and t is not threading.current_thread():
                t.join(5)

    def _make(self, cfg, workdir, model, effort, denied, note=""):
        w = self.workers.pop(0) if self.workers else FakeWorker()
        self.built.append((cfg, workdir, model, effort, list(denied or []), note, w))
        return w

    def threads(self, **settings) -> ProjectThreads:
        project = {"id": "p1", "title": "Calendar", "goal": "Add a calendar", "instructions": "Use CalDAV.",
                   "workdirs": [str(self.tmp / "work")], "status": "active",
                   "settings": {**projects.SETTINGS, "isolation": "shared", **settings}}
        base = BrainConfig(model="opus", effort="medium", workdir=str(self.tmp / "work"))
        return ProjectThreads(Config(), project, folder=self.tmp / "p1", base=lambda: base, on_change=self.changes.append,
                              on_stop=self.stops.append, worktrees=self.tmp / "worktrees")


class StoreTest(unittest.TestCase):
    def test_round_trip_and_the_run_log_is_capped(self):
        with tempfile.TemporaryDirectory() as d:
            store = ThreadStore(Path(d))
            store.update("t1", title="One", state="working", created=1)
            for i in range(runs.RUN_LOG + 5):
                store.log_run("t1", {"at": i, "kind": "continue"})
            again = ThreadStore(Path(d))
            t = again.get("t1")
            self.assertEqual(len(t["runs"]), runs.RUN_LOG)
            self.assertEqual(t["runs"][-1]["at"], runs.RUN_LOG + 4)  # the newest kept, the oldest dropped
            self.assertEqual(again.find("t")["id"], "t1")

    def test_a_broken_file_or_record_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "threads.json").write_text('[{"id": "x", "state": "dancing"}, {"id": "y", "state": "idle"}]')
            self.assertEqual([t["id"] for t in ThreadStore(Path(d)).list()], ["y"])
            (Path(d) / "threads.json").write_text("{nope")
            self.assertEqual(ThreadStore(Path(d)).list(), [])


class MakeWorkerTest(unittest.TestCase):
    def test_a_task_mode_worker_in_its_folder_with_the_note_in_its_prompt(self):
        from vision.delegation import worker_prompt

        with patch("vision.brain.create_brain", side_effect=lambda cfg, **kw: SimpleNamespace(cfg=cfg, task_mode=False, workdir="")):
            w = runs.make_worker(BrainConfig(model="opus", effort="low"), "/tmp/x", "sonnet", "high", ["Bash(git push:*)"],
                                 note="PROJECT THREAD\nYou are the thread.")
        self.assertTrue(w.task_mode)
        self.assertEqual((w.workdir, w.cfg.model, w.cfg.effort), ("/tmp/x", "sonnet", "high"))
        self.assertIn("Bash(git push:*)", w.cfg.denied_tools)
        prompt = worker_prompt(w.cfg, "/tmp/x", "claude")
        self.assertIn("PROJECT THREAD", prompt)
        self.assertIn("vision_task_continue", prompt)
        self.assertIn("vision_task_resume", prompt)


class ThreadRunTest(ThreadsTestBase):
    def test_quota_handoff(self):
        pt = self.threads(scout_backups="gpt-5.4")
        worker = FakeWorker()
        worker.ask = lambda *a, **kw: Turn(is_error=True, error="You've hit your 5-hour limit")
        self.workers = [worker, FakeWorker(session="second")]
        with patch("vision.providers.enabled", return_value=[SimpleNamespace(name="codex")]), patch("vision.providers.ready", return_value=True):
            t = pt.start("Add events")
            wait_for(lambda: self.stops)
            finished = pt.find(t["id"])
            self.assertEqual(finished["session_id"], "second")
            self.assertEqual(finished["model"], "gpt-5.4")
            self.assertEqual(len(self.stops), 1)
            self.assertEqual(self.built[0][1], self.built[1][1])
            _, retry = pt.limits.choose(pt.cfg, pt.project, "gpt-5.4", failed=True)
            self.assertGreater(retry, time.time())

    def test_auto_handoff_skips_spent_provider(self):
        pt = self.threads()  # no backup list: automatic
        on = [SimpleNamespace(name="claude"), SimpleNamespace(name="codex"), SimpleNamespace(name="grok")]
        quotas = {"codex": {"left": 1.0, "window": "5-hour window", "resets_at": time.time() + 3600},
                  "grok": {"left": 60.0, "window": "weekly allowance", "resets_at": None}}
        with patch("vision.providers.enabled", return_value=on), patch("vision.providers.ready", return_value=True), \
                patch("vision.failover.provider_quota", side_effect=quotas.get), \
                patch("vision.failover.auto_model", side_effect=lambda p, level="heavy": {"claude": "opus", "codex": "gpt-6.3-astra", "grok": "grok-4.7"}[p] if level == "heavy" else ""), \
                patch("vision.models.provider_for", side_effect=lambda m: "codex" if m.startswith("gpt") else "grok" if m.startswith("grok") else "claude"):
            model, retry = pt.limits.choose(pt.cfg, pt.project, "opus", failed=True)
            self.assertEqual((model, retry), ("grok-4.7", 0))
            quotas["grok"] = {"left": 0.0, "window": "weekly allowance", "resets_at": time.time() + 600}
            model, retry = pt.limits.choose(pt.cfg, pt.project, "opus")
            self.assertEqual(model, "opus")
            self.assertGreater(retry, time.time())

    def test_backup_list_first_then_auto_and_off(self):
        pt = self.threads(scout_backups="opus")
        on = [SimpleNamespace(name="claude"), SimpleNamespace(name="codex")]
        with patch("vision.providers.enabled", return_value=on), \
                patch("vision.failover.auto_model", side_effect=lambda p, level="heavy": {"claude": "opus", "codex": "gpt-6.3-astra"}[p] if level == "heavy" else ""):
            self.assertEqual(pt.limits.order(pt.cfg, pt.project, "fable"), ["opus", "gpt-6.3-astra"])
            pt.project["settings"]["scout_backups"] = "off"
            self.assertEqual(pt.limits.order(pt.cfg, pt.project, "fable"), [])

    def test_routine_worker_takes_a_cheap_model_and_never_waits(self):
        from vision import failover

        self.assertEqual([failover.tier(m) for m in ("gpt-6.2-sol", "sonnet", "opus", "gpt-6.3-astra", "fable")],
                         ["light", "light", "heavy", "heavy", "heavy"])
        self.assertEqual((failover.auto_model("claude", "light"), failover.auto_model("claude"), failover.auto_model("grok", "light")),
                         ("sonnet", "opus", ""))
        pt = self.threads()
        on = [SimpleNamespace(name="claude"), SimpleNamespace(name="codex")]
        with patch("vision.providers.enabled", return_value=on), patch("vision.providers.ready", return_value=True), \
                patch("vision.failover.provider_quota", return_value=None), \
                patch("vision.models.provider_for", side_effect=lambda m: "codex" if m.startswith("gpt") else "claude"):
            # a cheap model elsewhere: routine work moves to it at once, and never up to Opus
            self.assertEqual(pt.limits.choose(pt.cfg, pt.project, "gpt-6.2-sol", failed=True, reset=time.time() + 1200), ("sonnet", 0))
            pt.limits.until.clear()
        with patch("vision.providers.enabled", return_value=on), patch("vision.providers.ready", return_value=True), \
                patch("vision.failover.provider_quota", return_value=None), \
                patch("vision.failover.auto_model", side_effect=lambda p, level="heavy": {"claude": "opus", "codex": "gpt-6.3-astra"}[p] if level == "heavy" else ""), \
                patch("vision.models.provider_for", side_effect=lambda m: "codex" if m.startswith("gpt") else "claude"):
            # no cheap model free anywhere: nothing waits while any subscription has usage
            soon = time.time() + 1200
            self.assertEqual(pt.limits.choose(pt.cfg, pt.project, "gpt-6.2-sol", failed=True, reset=soon), ("opus", 0))
            pt.limits.until.clear()
            self.assertEqual(pt.limits.choose(pt.cfg, pt.project, "gpt-6.3-astra", failed=True, reset=soon), ("opus", 0))

    def test_worker_returns_to_its_first_model(self):
        pt = self.threads()
        worker = FakeWorker()
        worker.ask = lambda *a, **kw: Turn(is_error=True, error="You've hit your 5-hour limit")
        self.workers = [worker, FakeWorker(session="second"), FakeWorker(session="third")]
        on = [SimpleNamespace(name="claude"), SimpleNamespace(name="codex")]
        with patch("vision.providers.enabled", return_value=on), patch("vision.providers.ready", return_value=True), \
                patch("vision.failover.provider_quota", return_value=None), \
                patch("vision.failover.auto_model", side_effect=lambda p, level="heavy": {"claude": "opus", "codex": "gpt-5.4"}[p] if level == "heavy" else ""):
            t = pt.start("Add events")
            wait_for(lambda: self.stops)
            moved = pt.find(t["id"])
            self.assertEqual((moved["model"], moved["home_model"]), ("gpt-5.4", "opus"))
            pt.tell(t["id"], "One more thing")  # Claude still cooling down: stays put
            wait_for(lambda: len(self.stops) == 2)
            self.assertEqual(pt.find(t["id"])["model"], "gpt-5.4")
            pt.limits.until.clear()
            pt.tell(t["id"], "And another")
            wait_for(lambda: len(self.stops) == 3)
            back = pt.find(t["id"])
            self.assertEqual((back["model"], back["home_model"], back["effort"]), ("opus", "", "medium"))
            pt.switch(t["id"], "gpt-5.4")  # the user's own switch is the new home
            wait_for(lambda: len(self.stops) == 4)
            self.assertEqual(pt.find(t["id"])["home_model"], "")

    def test_a_thread_is_told_how_to_show_its_work(self):
        pt = self.threads()
        note = pt._note({"id": "98ec8f", "title": "The Dealer", "state": "working"})
        self.assertIn('`vision thread preview 98ec8f <picture> "<caption>" --project p1`', note)
        self.assertIn("Nothing waits on it", note)
        self.assertIn("never every screenshot", note)

    def test_switch_running_thread_waits_for_worker_exit(self):
        pt = self.threads()
        gate = threading.Event()
        worker = FakeWorker(gate)
        self.workers = [worker, FakeWorker(session="replacement")]
        t = pt.start("Continue editing")
        wait_for(lambda: worker.prompts)
        pt.switch(t["id"], "sonnet", "high")
        self.assertEqual(len(self.built), 1)
        gate.set()
        wait_for(lambda: self.stops)
        self.assertEqual(self.built[-1][2:4], ("sonnet", "high"))
        self.assertEqual(pt.find(t["id"])["session_id"], "replacement")
        self.assertEqual(len(self.stops), 1)

    def test_cooldown_can_be_stopped(self):
        pt = self.threads(scout_backups="opus")
        worker = FakeWorker()
        worker.ask = lambda *a, **kw: Turn(is_error=True, error="usage limit")
        self.workers = [worker]
        with patch("vision.providers.enabled", return_value=[]):
            t = pt.start("Check quota")
            wait_for(lambda: pt.find(t["id"]).get("retry_at"))
            self.assertTrue(pt.find(t["id"])["queued"])
            pt.stop(t["id"])
            pt._wake()
            self.assertEqual(pt.find(t["id"])["state"], "idle")
            self.assertEqual(len(self.built), 1)

    def test_a_go_cut_off_by_the_limit_is_in_the_record_and_a_stop_while_it_waits_says_so(self):
        # Hours of work, then the limit: the thread waits for the reset. Stopped there, it is a thread that
        # worked and was cut off, never one "stopped before it started".
        pt = self.threads(scout_backups="opus")
        gate = threading.Event()
        worker = FakeWorker(gate)
        asked = worker.ask

        def ask(*a, **kw):
            asked(*a, **kw)
            return Turn(is_error=True, error="You've hit your 5-hour limit · resets 6:20am", session_id="s1",
                        usage={"input_tokens": 900, "output_tokens": 40})
        worker.ask = ask
        self.workers = [worker]
        with patch("vision.providers.enabled", return_value=[]):
            t = pt.start("Sculpt the Dealer")
            wait_for(lambda: pt.find(t["id"]).get("session_id") or worker.prompts)
            gate.set()
            wait_for(lambda: pt.find(t["id"]).get("retry_at"))
            waiting = pt.find(t["id"])
            self.assertEqual([(r["kind"], r["status"]) for r in waiting["runs"]], [("start", "stopped_at_limit")])
            self.assertIn("opus reached its limit", waiting["runs"][0]["summary"])
            self.assertEqual(waiting["runs"][0]["tokens_out"], 40)
            self.assertIn("worked on that objective before", waiting["context"])  # what the next session is told
            pt.stop(t["id"])
            stopped = pt.find(t["id"])
            self.assertEqual((stopped["state"], stopped["error"]), ("idle", "stopped by hand"))
            self.assertEqual(self.stops, [])  # nothing failed: no report, no push

    def test_a_thread_stopped_before_it_ever_ran_still_says_so(self):
        pt = self.threads(scout_backups="opus")
        worker = FakeWorker()
        worker.ask = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("usage limit"))
        self.workers = [worker]
        with patch("vision.providers.enabled", return_value=[]):
            t = pt.start("Check quota", context="Look at the dashboard.")
            wait_for(lambda: pt.find(t["id"]).get("retry_at"))
            waiting = pt.find(t["id"])
            self.assertEqual(waiting.get("runs") or [], [])
            self.assertEqual(waiting["context"], "Look at the dashboard.")  # nothing claimed of work it never did
            pt.stop(t["id"])
            self.assertEqual(pt.find(t["id"])["error"], "stopped by hand before it started")

    def test_a_message_to_a_stopped_thread_with_no_session_reaches_its_worker(self):
        # Cut off by the limit, then stopped: no session is left to carry on in. What it is told next must
        # still arrive, in a fresh session that knows the thread has worked before.
        pt = self.threads(scout_backups="opus")
        first = FakeWorker()
        first.ask = lambda *a, **kw: Turn(is_error=True, error="You've hit your 5-hour limit", session_id="s1",
                                          usage={"input_tokens": 900, "output_tokens": 40})
        second = FakeWorker(session="second")
        self.workers = [first, second]
        with patch("vision.providers.enabled", return_value=[]):
            t = pt.start("Sculpt the Dealer", context="He is tall and thin.")
            wait_for(lambda: pt.find(t["id"]).get("retry_at"))
            pt.stop(t["id"])
        self.assertEqual(pt.find(t["id"])["session_id"], "")
        with patch.object(pt.limits, "choose", return_value=("opus", 0)):  # the window has reset
            pt.tell(t["id"], "Carry on, and make him taller.")
            wait_for(lambda: self.stops)
        self.assertEqual(second.prompts[0]["type"], "vision_task")
        context = second.prompts[0]["task"]["context"]
        self.assertIn("Carry on, and make him taller.", context)
        self.assertIn("He is tall and thin.", context)
        self.assertIn("worked on that objective before", context)
        self.assertEqual(context.count("Carry on, and make him taller."), 1)
        self.assertEqual(pt.find(t["id"])["session_id"], "second")

    def test_a_message_to_a_thread_that_never_got_going_is_added_to_its_brief(self):
        pt = self.threads(scout_backups="opus")
        first = FakeWorker()
        # Refused at the door, after a wait: the wait is no work, so it doesn't read as a thread that has had a go.
        first.ask = lambda *a, **kw: time.sleep(0.1) or Turn(is_error=True, error="You've hit your 5-hour limit")
        second = FakeWorker(session="second")
        self.workers = [first, second]
        with patch("vision.providers.enabled", return_value=[]):
            t = pt.start("Sculpt the Dealer", context="He is tall and thin.")
            wait_for(lambda: pt.find(t["id"]).get("retry_at"))
            pt.stop(t["id"])
        with patch.object(pt.limits, "choose", return_value=("opus", 0)):
            pt.tell(t["id"], "Make him taller.")
            wait_for(lambda: self.stops)
        context = second.prompts[0]["task"]["context"]
        self.assertIn("He is tall and thin.\nAdded before it started: Make him taller.", context)
        self.assertNotIn("worked on that objective before", context)

    def test_four_requested_workers_leave_default_alone(self):
        pt = self.threads(thread_model="opus", max_threads=2)
        for i in range(4):
            pt.start(f"Review section {i}", model="fable", effort="high")
        wait_for(lambda: len(self.stops) == 4)
        self.assertEqual([w[2:4] for w in self.built], [("fable", "high")] * 4)
        pt.start("Default")
        wait_for(lambda: len(self.stops) == 5)
        self.assertEqual(self.built[-1][2], "opus")

    def test_switch_only_selected_quota_waiter(self):
        pt = self.threads(thread_model="opus")
        a, b = pt.start("Hair"), pt.start("Dealer")
        wait_for(lambda: len(self.stops) == 2)
        for t in (a, b):
            pt.store.update(t["id"], state="working", queued=True, retry_at=time.time() + 600)
        pt.switch(a["id"], "gpt-5.4", "medium")
        wait_for(lambda: len(self.stops) == 3)
        self.assertEqual(self.built[-1][2:4], ("gpt-5.4", "medium"))
        self.assertEqual(pt.find(b["id"])["model"], "opus")
        self.assertTrue(pt.find(b["id"])["queued"])
        pt.project["status"] = "paused"
        with self.assertRaisesRegex(ValueError, "paused"):
            pt.switch(b["id"], "gpt-5.4")
        pt.stop(b["id"])

    def test_manual_switch(self):
        pt = self.threads()
        t = pt.start("Add events")
        wait_for(lambda: self.stops)
        pt.switch(t["id"], "sonnet")
        wait_for(lambda: len(self.stops) == 2)
        self.assertEqual(self.built[-1][2], "sonnet")
        self.assertEqual(self.built[0][1], self.built[-1][1])


    def test_a_thread_runs_outside_any_turn_and_records_its_result(self):
        pt = self.threads()
        t = pt.start("Add the events endpoint")
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        t = pt.find(t["id"])
        self.assertEqual(t["state"], "ready_for_review")  # finished with changes
        self.assertEqual(t["session_id"], "s1")
        self.assertEqual(t["last_result"]["summary"], "Added the endpoint.")
        self.assertEqual([(r["kind"], r["status"]) for r in t["runs"]], [("start", "completed")])
        wait_for(lambda: self.stops)  # the stop is reported just after the state is set
        self.assertEqual(self.stops[-1]["id"], t["id"])
        cfg, workdir, model, effort, denied, note, w = self.built[0]
        self.assertEqual((workdir, model, effort, cfg.mode), (str(self.tmp / "work"), "opus", "medium", "auto"))
        self.assertIn("Bash(git push:*)", denied)  # approval-only commands stay denied in the background
        scout = self.threads()
        scout.rules = lambda: (["Bash(sudo:*)"], [])  # a scout: its own rules decide what it may push or send
        t = scout.start("Add the feed endpoint")
        wait_for(lambda: scout.find(t["id"])["state"] != "working")
        cfg, _, _, _, denied, _, _ = self.built[-1]
        self.assertNotIn("Bash(git push:*)", denied)  # told it may push, it isn't stopped by the ask-first list
        self.assertNotIn("Bash(ssh:*)", denied)  # waiting for review, it still builds on the user's other machines
        alone = self.threads(leash="autonomous")
        alone.rules = lambda: ([], [])
        t = alone.start("Build it on the other machine")
        wait_for(lambda: alone.find(t["id"])["state"] != "working")
        denied = self.built[-1][4]
        self.assertNotIn("Bash(ssh:*)", denied)  # left on its own, it reaches the user's other machines
        self.assertIn("Bash(kubectl apply:*)", denied)  # a deploy is still refused
        self.assertNotIn("Bash(curl -X POST:*)", denied)  # it may publish, so a pull request by curl isn't refused
        self.assertEqual(self.built[-1][0].ask_tools, ["Bash(curl -X POST *)", "Bash(curl -d *)"])  # other posts ask
        self.assertIn("open its pull request without asking", self.built[-1][5])
        self.assertEqual((cfg.ask_tools, cfg.allow_tools), (["Bash(sudo:*)", "Bash(curl -X POST *)", "Bash(curl -d *)"], []))
        self.assertIn('thread "Add the events endpoint" of the user\'s project "Calendar"', note)
        self.assertIn("Use CalDAV.", note)
        self.assertEqual(w.prompts[0]["type"], "vision_task")
        self.assertTrue(json.loads((self.tmp / "p1" / "threads.json").read_text()))

    def test_without_changes_it_is_idle_and_a_failure_says_why(self):
        self.workers = [FakeWorker(LOOKED)]
        pt = self.threads()
        t = pt.start("Look around", edits=False)
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        self.assertEqual(pt.find(t["id"])["state"], "idle")
        runs.make_worker.side_effect = RuntimeError("no CLI")
        t = pt.start("Another")
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        t = pt.find(t["id"])
        self.assertEqual(t["state"], "idle")
        self.assertIn("no CLI", t["error"])
        self.assertEqual(t["runs"][-1]["status"], "failed")

    def test_extra_threads_queue_behind_max_threads(self):
        gate = threading.Event()
        self.workers = [FakeWorker(gate, DONE), FakeWorker(LOOKED)]
        pt = self.threads(max_threads=1)
        a = pt.start("First")
        wait_for(lambda: pt.find(a["id"])["activity"] == "running tests")
        b = pt.start("Second")
        self.assertTrue(pt.find(b["id"])["queued"])
        self.assertEqual(len(self.built), 1)
        gate.set()
        wait_for(lambda: pt.find(b["id"])["state"] == "idle")
        self.assertEqual(pt.find(a["id"])["state"], "ready_for_review")
        self.assertEqual(pt.find(a["id"])["tools"], 1)

    def test_what_it_does_is_kept_as_it_says_it(self):
        gate = threading.Event()

        class Telling(FakeWorker):
            def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
                call = SimpleNamespace(id="c1", name="Bash", detail="", input=[], done=False)
                on_text("Looking at "), on_text("the strap.")
                on_tool(call)  # as it starts, before what it is called with is known
                call.detail, call.input = "cd /shop && pytest -q", [["command", "cd /shop && pytest -q"]]
                for _ in range(3):  # (it prints)
                    on_tool(call)
                call.done = True
                on_tool(call)
                on_tool(SimpleNamespace(id="c2", name="Read", detail="/shop/strap.py", input=[], done=False))
                gate.wait(5)
                return super().ask(prompt)

        self.workers = [Telling(DONE)]
        pt = self.threads()
        t = pt.start("Fit the strap")
        wait_for(lambda: pt.find(t["id"])["tools"] == 2)
        now = pt.find(t["id"])
        self.assertEqual(now["calls"], [{"id": "c1", "name": "Bash", "detail": "pytest -q", "done": True}, {"id": "c2", "name": "Read", "detail": "/shop/strap.py", "done": False}])
        self.assertEqual((now["said"], now["activity"]), ("Looking at the strap.", "inspecting the workspace"))
        gate.set()
        wait_for(lambda: pt.find(t["id"])["state"] == "ready_for_review")

    def test_a_follow_up_goes_into_the_same_session(self):
        w = FakeWorker(DONE, LOOKED)
        self.workers = [w]
        pt = self.threads()
        t = pt.start("Set up storage")
        wait_for(lambda: pt.find(t["id"])["state"] == "ready_for_review")
        pt.tell(t["id"], "now add an index")
        wait_for(lambda: len(pt.find(t["id"])["runs"]) == 2)
        self.assertEqual(len(self.built), 1)  # one worker the whole way
        self.assertEqual([p["type"] for p in w.prompts], ["vision_task", "vision_task_continue"])
        self.assertEqual(w.prompts[1]["message"], "now add an index")
        self.assertEqual([r["kind"] for r in pt.find(t["id"])["runs"]], ["start", "continue"])

    def test_a_thread_never_stops_on_a_question(self):
        made = {**ASKS, "changes": ["db.py"]}
        for leash in ("on_call", "checkins", "autonomous"):
            for script, state, asked in (((ASKS, DONE), "ready_for_review", 1),  # told nobody's there, it goes on
                                         ((made,) * 3, "ready_for_review", 2),  # still asks, with work to look at
                                         ((ASKS,) * 3, "idle", 2)):  # still asks, with nothing: it couldn't finish
                with self.subTest(leash=leash, state=state, asked=asked):
                    w = FakeWorker(*script)
                    self.workers = [w]
                    pt = self.threads(leash=leash)
                    pt.rules = lambda: ([], [])
                    t = pt.start("Set up storage")
                    wait_for(lambda: pt.find(t["id"])["state"] != "working")
                    t = pt.find(t["id"])
                    self.assertEqual((t["state"], t["question"]), (state, ""))
                    self.assertEqual([p["answer"] for p in w.prompts[1:]], [runs.NOBODY_MESSAGE] * asked)
                    if asked == 2:
                        self.assertIn("Left open: Postgres or SQLite?", t["last_result"]["findings"])
                        self.assertEqual((t["last_result"]["status"], t["error"]),
                                         ("completed", "") if state == "ready_for_review" else ("blocked", "Postgres or SQLite?"))

    def test_a_message_steers_a_working_thread_and_stop_makes_it_idle(self):
        gate = threading.Event()
        w = FakeWorker(gate)
        self.workers = [w]
        pt = self.threads()
        t = pt.start("Long job")
        wait_for(lambda: pt.find(t["id"])["activity"] == "running tests")
        pt.tell(t["id"], "skip the docs")
        self.assertEqual(w.prompts[-1], {"type": "vision_task_update", "message": "skip the docs"})
        pt.stop(t["id"], "coordinator")
        gate.set()
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        self.assertEqual((pt.find(t["id"])["state"], pt.find(t["id"])["error"]), ("idle", "stopped by its scout"))

    def test_a_busy_go_runs_on_and_only_a_silent_one_is_stopped(self):
        class Busy(FakeWorker):
            def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
                self.prompts.append(json.loads(prompt))
                self.session_id = self.session
                for _ in range(8):  # twice the quiet limit in all, never silent for that long
                    on_tool(SimpleNamespace(name="Bash", detail="make"))
                    time.sleep(0.25)
                self.busy_done = not self.cancelled.is_set()
                self.cancelled.wait(10)
                return Turn(is_error=True, error="cancelled", session_id=self.session)

        w = Busy()
        self.workers = [w]
        with patch.object(runs, "QUIET_S", 1.0):
            pt = self.threads()
            t = pt.start("Port everything")
            wait_for(lambda: pt.find(t["id"])["state"] != "working", 10)
        self.assertTrue(w.busy_done)
        self.assertEqual(len(w.prompts), 1)  # never told to wrap up
        self.assertIn("no time limit", self.built[0][5])
        done = pt.find(t["id"])
        self.assertEqual(done["state"], "idle")  # nothing committed: it waits to be told to carry on
        self.assertIn("no sign of life", done["last_result"]["summary"])
        self.assertEqual(done["runs"][-1]["status"], "timed_out")
        wait_for(lambda: self.stops)  # the stop is reported just after the state is set
        self.assertEqual(self.stops[-1]["id"], t["id"])  # it reports and pushes, unlike a stop on purpose

    def test_a_follow_up_to_a_heavy_session_starts_a_fresh_one_with_a_handover(self):
        first, second = FakeWorker(DONE), FakeWorker(LOOKED, session="s2")
        self.workers = [first, second]
        pt = self.threads()
        t = pt.start("Build the scanner")
        wait_for(lambda: pt.find(t["id"])["state"] == "ready_for_review")
        pt.store.update(t["id"], context_tokens=runs.FRESH_CONTEXT + 1)
        pt.tell(t["id"], "rename the sheet")
        wait_for(lambda: len(pt.find(t["id"])["runs"]) == 2)
        self.assertEqual(len(self.built), 2)  # a new worker, on no session
        self.assertEqual(second.prompts[0]["type"], "vision_task")
        recent = json.dumps(second.prompts[0])
        self.assertIn("rename the sheet", recent)
        self.assertIn("Added the endpoint.", recent)  # what the last session came back with
        self.assertEqual(pt.find(t["id"])["session_id"], "s2")

    def test_restart_leaves_it_working_and_the_next_process_resumes_its_session(self):
        gate = threading.Event()
        self.workers = [FakeWorker(DONE, gate, session="s9")]
        pt = self.threads()
        t = pt.start("Migrate")
        wait_for(lambda: pt.find(t["id"])["state"] == "ready_for_review")
        pt.tell(t["id"], "and the tests")
        wait_for(lambda: pt.find(t["id"])["activity"] == "running tests")
        pt.suspend()
        gate.set()
        time.sleep(0.1)
        self.assertEqual(pt.find(t["id"])["state"], "working")  # the restart didn't record it as stopped
        w = FakeWorker(DONE, session="s9")
        self.workers = [w]
        again = self.threads()
        again.restore()
        wait_for(lambda: again.find(t["id"])["state"] == "ready_for_review")
        self.assertEqual(w.resumed, "s9")
        self.assertEqual(w.prompts[0]["type"], "vision_task_resume")
        self.assertEqual(again.find(t["id"])["runs"][-1]["kind"], "resume")

    def test_a_message_after_a_restart_goes_into_the_old_session(self):
        self.workers = [FakeWorker(LOOKED, session="s4")]
        pt = self.threads()
        t = pt.start("Pick storage")
        wait_for(lambda: pt.find(t["id"])["state"] == "idle")
        w = FakeWorker(DONE, session="s4")
        self.workers = [w]
        again = self.threads()  # a new process: no worker for it in memory
        again.tell(t["id"], "SQLite")
        wait_for(lambda: again.find(t["id"])["state"] == "ready_for_review")
        self.assertEqual(w.resumed, "s4")
        self.assertEqual(w.prompts[0], {"type": "vision_task_continue", "message": "SQLite"})

    def test_resolve_closes_it_and_a_message_starts_a_new_thread_after_it(self):
        first, second = FakeWorker(DONE), FakeWorker(LOOKED, session="s2")
        self.workers = [first, second]
        pt = self.threads()
        t = pt.start("Quick one", context="Keep it in the CLI.")
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        self.assertEqual(pt.resolve(t["id"])["state"], "resolved")
        self.assertEqual(pt.counts()["resolved"], 1)
        after = pt.tell(t["id"], "one more thing")
        self.assertNotEqual(after["id"], t["id"])
        self.assertEqual((after["follows"], after["title"], after["objective"]), (t["id"], "Quick one", "one more thing"))
        wait_for(lambda: pt.find(after["id"])["state"] == "idle")
        old = pt.find(t["id"])
        self.assertEqual((old["state"], old["followed_by"], len(old["runs"])), ("resolved", after["id"], 1))  # never reopened
        handed = json.dumps(second.prompts[0])
        self.assertIn("Keep it in the CLI.", handed)  # the old brief
        self.assertIn("Added the endpoint.", handed)  # and what it came back with, not its transcript
        self.assertIsNone(second.resumed)

    def test_a_follow_up_after_many_goes_or_a_long_wait_starts_a_fresh_session(self):
        w = FakeWorker(*[DONE] * runs.SESSION_GOES)
        self.workers = [w, FakeWorker(LOOKED, session="s2"), FakeWorker(LOOKED, session="s3")]
        pt = self.threads()
        t = pt.start("Build the scanner")
        for n in range(2, runs.SESSION_GOES + 1):
            wait_for(lambda n=n: pt.find(t["id"])["state"] == "ready_for_review" and len(pt.find(t["id"])["runs"]) == n - 1)
            pt.tell(t["id"], f"step {n}")
        wait_for(lambda: len(pt.find(t["id"])["runs"]) == runs.SESSION_GOES)
        self.assertEqual(len(self.built), 1)  # every go so far in the one session
        self.assertIn("goes", runs.ProjectThreads.why_fresh(pt.find(t["id"])))
        pt.tell(t["id"], "and one more")
        # The session id lands as the run starts, its run only when it ends.
        wait_for(lambda: pt.find(t["id"])["session_id"] == "s2" and len(pt.find(t["id"])["runs"]) == runs.SESSION_GOES + 1)
        fresh = pt.find(t["id"])
        self.assertEqual((len(self.built), fresh["runs"][-1]["kind"], runs.session_goes(fresh)), (2, "start", 1))
        handed = json.dumps(self.built[1][6].prompts[0])
        self.assertIn(f"{runs.SESSION_GOES} goes", handed)  # why it's fresh
        self.assertIn("What's asked now: and one more", handed)
        self.assertIn("Goes before that: Added the endpoint.", handed)  # the last few goes, in brief
        self.assertEqual(runs.ProjectThreads.why_fresh(fresh), "")
        runs_ = fresh["runs"]
        runs_[-1]["at"] -= runs.STALE_S + 60
        pt.store.update(t["id"], runs=runs_)
        self.assertIn("sat over", runs.ProjectThreads.why_fresh(pt.find(t["id"])))
        pt.tell(t["id"], "after the weekend")
        wait_for(lambda: pt.find(t["id"])["session_id"] == "s3")

    def test_sweep_closes_threads_long_finished_without_changes(self):
        pt = self.threads()
        long_ago, now = time.time() - runs.CLOSE_IDLE_S - 60, time.time()
        for tid, state, result, at, more in (
                ("look", "idle", LOOKED, long_ago, {}), ("built", "ready_for_review", DONE, long_ago, {}),
                ("recent", "idle", LOOKED, now, {}),
                ("failed", "idle", {**LOOKED, "status": "failed"}, long_ago, {}),
                ("unheard", "idle", LOOKED, long_ago, {"reported": False})):
            pt.store.update(tid, title=tid, state=state, last_result=result, runs=[{"at": at, "kind": "start"}],
                            workdir=str(self.tmp / "work"), created=at, **more)
        closed = pt.sweep()
        self.assertEqual([c["id"] for c in closed], ["look"])
        self.assertIn("idle", pt.find("look")["note"])
        self.assertEqual([pt.find(x)["state"] for x in ("built", "recent", "failed", "unheard")],
                         ["ready_for_review", "idle", "idle", "idle"])
        self.assertEqual(pt.sweep(), [])


class CoordinationTest(ThreadsTestBase):
    """What threads hand on: results to later threads, decisions to the project memory, artifacts to its
    Library; reports owed to the coordinator; pausing and resuming the project."""

    def test_a_thread_builds_on_an_earlier_ones_results(self):
        pt = self.threads()
        first = pt.start("Design the schema")
        wait_for(lambda: pt.find(first["id"])["state"] != "working")
        with self.assertRaises(ValueError):
            pt.start("Build it", uses=["nope"])
        second = pt.start("Build it", uses=[first["id"]])
        self.assertIn('Earlier thread "Design the schema"', second["context"])
        self.assertIn("Result: Added the endpoint.", second["context"])
        self.assertIn("Changed: server.py", second["context"])
        wait_for(lambda: pt.find(second["id"])["state"] != "working")
        task = self.built[-1][6].prompts[0]["task"]
        self.assertIn("Design the schema", task["context"])

    def test_decisions_go_to_the_memory_and_artifacts_to_the_library(self):
        from vision.library import project_entries

        report = self.tmp / "work" / "report.md"
        report.write_text("# findings")
        shot = self.tmp / "work" / "login-dark.png"
        shot.write_bytes(b"png")
        result = {**DONE, "decisions": ["Dates are stored in UTC."],
                  "artifacts": [str(report), "/nowhere/gone.png", f"{shot} — Login screen, dark"],
                  "summary": "Done, see ![the chart](" + str(self.tmp / "work" / "chart.png") + ") and ![](" + str(shot) + ")"}
        (self.tmp / "work" / "chart.png").write_bytes(b"png")
        self.workers = [FakeWorker(result), FakeWorker(DONE)]
        pt = self.threads()
        t = pt.start("Research dates")
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        self.assertIn("Dates are stored in UTC. (thread Research dates)", projects.memory_lines(self.tmp / "p1")[0])
        shelf = {e["name"]: e for e in project_entries(self.tmp / "p1")}
        self.assertEqual(set(shelf), {"report.md", "chart.png", "login-dark.png"})  # what doesn't exist isn't indexed
        self.assertEqual((shelf["report.md"]["source"], shelf["report.md"]["thread"]), ("thread", t["id"]))
        self.assertEqual(shelf["chart.png"]["caption"], "the chart")
        self.assertEqual(shelf["login-dark.png"]["caption"], "Login screen, dark")  # a bare ![]() doesn't wipe it
        later = pt.start("Use them")
        wait_for(lambda: pt.find(later["id"])["state"] != "working")
        note = self.built[-1][5]
        self.assertIn("Dates are stored in UTC.", note)  # the next thread is told the memory and the Library
        self.assertIn("report.md", note)
        self.assertIn("`decisions`", note)

    def test_a_stop_is_owed_a_report_until_marked_and_a_stop_on_purpose_is_not(self):
        pt = self.threads()
        t = pt.start("Quick")
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        self.assertEqual([x["id"] for x in pt.unreported()], [t["id"]])
        pt.mark_reported([t["id"]])
        self.assertEqual(pt.unreported(), [])
        pt.tell(t["id"], "more")  # carrying on clears what was owed
        wait_for(lambda: pt.find(t["id"])["state"] != "working" and len(pt.find(t["id"])["runs"]) == 2)
        self.assertEqual(len(pt.unreported()), 1)
        wait_for(lambda: sum(x["id"] == t["id"] for x in self.stops) == 2)  # both runs have reported their stop
        gate = threading.Event()
        self.workers = [FakeWorker(gate)]
        stops = len(self.stops)
        s = pt.start("Long")
        wait_for(lambda: pt.find(s["id"])["activity"] == "running tests")
        pt.stop(s["id"])
        gate.set()
        wait_for(lambda: pt.find(s["id"])["state"] != "working")
        self.assertEqual(len(self.stops), stops)  # the user stopped it: no report, no push
        self.assertTrue(pt.find(s["id"])["reported"])
        self.assertEqual(pt.find(s["id"])["error"], "stopped by hand")  # its scout leaves that one alone
        self.assertGreater(pt.tokens_out(), -1)

    def test_time_and_tokens_show_while_it_works_and_add_up_over_its_goes(self):
        gate = threading.Event()
        w = FakeWorker(gate, DONE, gate, DONE)
        w.spent = (900, 40)
        ask = w.ask

        def counted(*a, **k):
            turn = ask(*a, **k)
            turn.usage = {"input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 50}
            return turn
        w.ask = counted
        self.workers = [w]
        pt = self.threads()
        t = pt.start("Count")
        wait_for(lambda: pt.find(t["id"])["activity"] == "running tests")
        now = pt.find(t["id"])
        self.assertEqual((now["tokens_in"], now["tokens_out"]), (900, 40))  # live, before the go has ended
        self.assertGreater(now["began_at"], 0)
        time.sleep(0.2)
        gate.set()
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        now = pt.find(t["id"])
        self.assertEqual((now["tokens_in"], now["tokens_out"], now["began_at"]), (1000, 50, 0))  # its own count, once
        pt.tell(t["id"], "more")
        wait_for(lambda: pt.find(t["id"])["state"] != "working" and len(pt.find(t["id"])["runs"]) == 2)
        now = pt.find(t["id"])
        self.assertEqual((now["tokens_in"], now["tokens_out"]), (2000, 100))
        self.assertGreater(now["worked_s"], 0)

    def test_pause_holds_working_threads_and_resume_carries_them_on(self):
        gate = threading.Event()
        w = FakeWorker(gate, DONE)
        self.workers = [w]
        pt = self.threads(max_threads=1)
        a = pt.start("Long")
        wait_for(lambda: pt.find(a["id"])["activity"] == "running tests")
        b = pt.start("Next")
        pt.project = {**pt.project, "status": "paused"}
        pt.pause()
        gate.set()
        wait_for(lambda: pt.find(a["id"]).get("paused"))
        a_now = pt.find(a["id"])
        self.assertEqual((a_now["state"], a_now["queued"], a_now["pending"]["kind"]), ("working", True, "continue"))
        self.assertTrue(pt.find(b["id"])["paused"])
        pt.tell(a["id"], "and skip the docs")  # said while paused: it goes with the carry-on
        self.assertIn("and skip the docs", pt.find(a["id"])["pending"]["message"])
        pt.start("Third")
        time.sleep(0.1)
        self.assertEqual(len(self.built), 1)  # nothing new started while paused
        self.assertEqual(self.stops, [])
        pt.project = {**pt.project, "status": "active"}
        pt.resume()
        wait_for(lambda: pt.find(a["id"])["state"] == "ready_for_review")
        self.assertEqual(w.prompts[-1]["type"], "vision_task_continue")
        self.assertIn("paused the project", w.prompts[-1]["message"])
        wait_for(lambda: pt.counts()["working"] == 0, timeout=10)


@unittest.skipUnless(shutil.which("git"), "git is needed for worktrees")
class WorktreeTest(ThreadsTestBase):
    def setUp(self):
        super().setUp()
        repo = self.tmp / "work"
        # For landing's own merge commits too: a CI runner has no git identity of its own.
        ident = patch.dict(os.environ, {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
        ident.start()
        self.addCleanup(ident.stop)
        self.git = lambda *a, cwd=repo: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)
        self.git("init", "-q", "-b", "main")
        (repo / "a.txt").write_text("a")
        self.git("add", ".")
        self.git("commit", "-qm", "first")

    def test_an_editing_thread_gets_its_own_worktree_and_branch(self):
        pt = self.threads(isolation="worktree")
        t = pt.start("Add events")
        self.assertTrue(t["branch"].startswith("vision/calendar/add-events-"))
        self.assertTrue(os.path.isfile(os.path.join(t["workdir"], "a.txt")))
        self.assertEqual(self.built[0][1] if self.built else t["workdir"], t["workdir"])
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        self.assertIn(t["branch"], self.built[0][5])  # the thread is told its branch
        r = pt.start("Just read", edits=False)
        self.assertEqual((r["workdir"], r["branch"]), (str(self.tmp / "work"), ""))

    def test_closing_removes_a_clean_worktree_and_keeps_one_with_work_in_it(self):
        pt = self.threads(isolation="worktree")
        clean = pt.start("Nothing to keep")
        wait_for(lambda: pt.find(clean["id"])["state"] != "working")
        self.assertEqual(pt.resolve(clean["id"])["note"], "worktree removed")
        self.assertFalse(os.path.exists(clean["worktree"]))
        kept = pt.start("Real work")
        wait_for(lambda: pt.find(kept["id"])["state"] != "working")
        Path(kept["workdir"], "b.txt").write_text("b")
        self.git("add", ".", cwd=kept["workdir"])
        self.git("commit", "-qm", "work", cwd=kept["workdir"])
        closed = pt.resolve(kept["id"])
        self.assertIn("aren't merged", closed["note"])
        self.assertTrue(os.path.isdir(kept["worktree"]))

    def _committed(self, pt, name, filename, text):
        t = pt.start(name)
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        Path(t["workdir"], filename).write_text(text)
        self.git("add", ".", cwd=t["workdir"])
        self.git("commit", "-qm", name, cwd=t["workdir"])
        return pt.find(t["id"])

    def test_a_thread_cut_off_at_its_limit_hands_on_what_it_committed(self):
        # Its first go commits twice and is cut off by the limit: the record counts the commits, and the
        # session that carries on is told their subjects, so it doesn't begin by finding them out.
        pt = self.threads(isolation="worktree", scout_backups="opus")
        worker = FakeWorker()

        def ask(prompt, **kw):
            where = json.loads(prompt)["task"]["context"].split("Workspace: ")[1].split(" (Vision's")[0]
            for name in ("Block out the body", "Dress him in the tailcoat"):
                Path(where, name.split()[0] + ".txt").write_text(name)
                self.git("add", ".", cwd=where)
                self.git("commit", "-qm", name, cwd=where)
            return Turn(is_error=True, error="You've hit your 5-hour limit · resets 6:20am", session_id="s1",
                        usage={"input_tokens": 900, "output_tokens": 40})
        worker.ask = ask
        self.workers = [worker]
        with patch("vision.providers.enabled", return_value=[]):
            t = pt.start("Sculpt the Dealer")
            wait_for(lambda: pt.find(t["id"]).get("retry_at"))
        waiting = pt.find(t["id"])
        self.assertIn("2 commits of its own on its branch by then", waiting["runs"][0]["summary"])
        self.assertIn("Its goes so far: Cut off: opus reached its limit. 2 commits", waiting["context"])
        self.assertIn("Its last commits, newest first: Dress him in the tailcoat · Block out the body", waiting["context"])
        self.assertEqual(runs.branch_commits(str(self.tmp / "work"), "no-such-branch"), [])
        pt.stop(t["id"])

    def test_the_diff_is_what_landing_would_bring_in(self):
        pt = self.threads(isolation="worktree")
        t = self._committed(pt, "Add b", "b.txt", "one\ntwo\n")
        (self.tmp / "work" / "a.txt").write_text("moved on")  # the base moving on isn't the thread's
        self.git("commit", "-qam", "base")
        out = runs.branch_diff(str(self.tmp / "work"), t["branch"], "b.txt")
        self.assertEqual((out["base"], out["commits"]), ("main", 1))
        self.assertEqual(out["files"], [{"path": "b.txt", "added": 2, "removed": 0}])
        self.assertIn("+two", out["patch"])
        self.assertFalse(out["cut"])
        self.assertEqual(runs.commits_ahead(t["worktree"], t["branch"]), 1)
        with self.assertRaises(RuntimeError):
            runs.branch_diff(str(self.tmp / "work"), "vision/nope")

    def test_landing_merges_the_branch_and_closes_the_thread(self):
        pt = self.threads(isolation="worktree")
        t = self._committed(pt, "Add b", "b.txt", "b")
        out = pt.land(t["id"])
        self.assertEqual(out["state"], "resolved")
        self.assertIn("landed", out["note"])
        self.assertEqual((self.tmp / "work" / "b.txt").read_text(), "b")  # on main now
        self.assertFalse(os.path.exists(t["worktree"]))  # merged, so its worktree and branch went
        self.assertNotIn(t["branch"], self.git("branch").stdout)
        with self.assertRaises(ValueError):
            pt.land(pt.start("Look", edits=False)["id"])  # no branch of its own

    def _pushed(self, pt, name="Add b", respond=None, **pull):
        """A committed thread whose branch is on "GitHub" with a pull request open, and what was asked of GitHub."""
        from vision import pulls

        t = self._committed(pt, name, "b.txt", "b")
        self.git("remote", "add", "origin", "https://github.com/me/app.git")
        tip = self.git("rev-parse", t["branch"]).stdout.strip()
        self.git("update-ref", f"refs/remotes/origin/{t['branch']}", tip)
        pr = {"number": 7, "state": "open", "draft": True, "node_id": "PR_7", "mergeable": True, "base": {"ref": "main"},
              "head": {"sha": tip, "ref": t["branch"], "repo": {"full_name": "me/app"}}, "merged_at": None, **pull}
        asked, checks = [], []

        def call(_token, method, path, body=None):
            asked.append((method, path.split("?")[0], body))
            if "/pulls?" in path:
                result = [pr]
            elif path.endswith("/pulls/7"):
                result = pr
            elif "/check-runs" in path:
                result = {"check_runs": checks}
            elif method == "PUT":
                result = {"merged": True}
            elif path == "/graphql":
                result = {"data": {"markPullRequestReadyForReview": {"pullRequest": {"isDraft": False}}}}
            else:
                result = {"allow_squash_merge": True}
            return respond(method, path, result) if respond else result

        # No network. A concurrent fetch can leave FETCH_HEAD pointing at the local tip,
        # even when the pull request itself no longer includes it.
        (self.tmp / "work" / ".git" / "FETCH_HEAD").write_text(tip + "\n")
        real = pulls._git

        def git(*args, **kw):
            if args[0] == "fetch":
                return subprocess.CompletedProcess(args, 0, "", "")
            return real(*args, **kw)

        for name_, value in (("_call", call), ("_token", lambda _dir: "t"), ("_git", git)):
            p = patch.object(pulls, name_, value)
            p.start()
            self.addCleanup(p.stop)
        return t, asked, checks

    def test_landing_merges_an_open_pull_request_and_leaves_the_folder_alone(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt)
        head = self.git("rev-parse", "HEAD").stdout
        out = pt.land(t["id"])
        self.assertEqual((out["state"], out["note"]), ("resolved", "merged pull request #7"))
        self.assertIn("/graphql", [path for _, path, _ in asked])  # the draft was made ready first
        self.assertEqual(asked[-1][:2], ("PUT", "/repos/me/app/pulls/7/merge"))
        self.assertEqual(asked[-1][2]["merge_method"], "squash")
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)
        self.assertFalse(os.path.exists(t["worktree"]))

    def test_a_pull_request_that_cant_be_merged_says_why_and_nothing_is_merged(self):
        for pull, failing, why in (({"mergeable": False}, [], "conflicts with main"),
                                   ({}, [{"name": "tests", "conclusion": "failure"}], "checks failed"),
                                   ({"head": {"sha": "0" * 40}}, [], "tell it to push")):
            with self.subTest(why):
                pt = self.threads(isolation="worktree")
                t, asked, checks = self._pushed(pt, **pull)
                checks.extend(failing)
                head = self.git("rev-parse", "HEAD").stdout
                with self.assertRaises(ValueError) as e:
                    pt.land(t["id"])
                self.assertIn(why, str(e.exception))
                self.assertEqual(pt.find(t["id"])["state"], "ready_for_review")
                self.assertEqual([m for m, path, _ in asked if m != "GET"], [])
                self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)
                self.git("remote", "remove", "origin")

    def _refused(self, pt, t, asked, why):
        base = self.git("rev-parse", "HEAD").stdout
        with self.assertRaisesRegex(ValueError, why):
            pt.land(t["id"])
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, base)
        self.assertTrue(os.path.isdir(t["worktree"]))
        self.git("rev-parse", "--verify", f"refs/heads/{t['branch']}")
        now = pt.find(t["id"])
        self.assertEqual(now["state"], "ready_for_review")
        self.assertFalse(now.get("landed"))
        self.assertRegex(now["note"], why)
        self.assertFalse(any(m != "GET" for m, _, _ in asked))

    def test_landing_checks_the_final_head_even_if_the_list_and_fetch_head_match(self):
        pt = self.threads(isolation="worktree")
        other = self.git("rev-parse", "HEAD").stdout.strip()

        def changed(method, path, result):
            return {**result, "head": {"sha": other}} if path.endswith("/pulls/7") else result

        t, asked, _ = self._pushed(pt, respond=changed)
        self._refused(pt, t, asked, "tell it to push")

    def test_landing_allows_a_newer_head_that_contains_the_local_tip(self):
        pt = self.threads(isolation="worktree")

        def changed(method, path, result):
            return {**result, "head": {"sha": newer}} if path.endswith("/pulls/7") else result

        t, asked, _ = self._pushed(pt, respond=changed)
        newer = self.git("commit-tree", "HEAD^{tree}", "-p", t["branch"], "-m", "added online").stdout.strip()
        self.assertEqual(pt.land(t["id"])["state"], "resolved")
        self.assertIn(("GET", f"/repos/me/app/commits/{newer}/check-runs", None), asked)
        self.assertEqual(asked[-1][2]["sha"], newer)

    def test_a_closed_unmerged_pull_request_never_lands_locally(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt, state="closed")
        self._refused(pt, t, asked, "closed")

    def test_two_open_pull_requests_for_the_branch_are_left_to_the_user(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt, respond=lambda m, path, r: [r[0], dict(r[0], number=8)] if "/pulls?" in path else r)
        self._refused(pt, t, asked, "2 pull requests open")

    def test_an_earlier_closed_pull_request_does_not_block_the_open_one(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt, respond=lambda m, path, r: [dict(r[0], number=3, state="closed"), r[0]] if "/pulls?" in path else r)
        pt.store.update(t["id"], last_result={"findings": ["https://github.com/me/app/pull/3 and https://github.com/me/app/pull/7"]})
        self.assertEqual(pt.land(t["id"])["note"], "merged pull request #7")

    def test_work_pushed_under_another_branch_name_does_not_land_locally(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt, respond=lambda m, path, r: [] if "/pulls?" in path else r)
        pt.store.update(t["id"], last_result={"findings": ["Draft https://github.com/me/app/pull/7"]})
        self._refused(pt, t, asked, "in pull request #7, from another branch")

    def test_a_pull_request_the_result_only_mentions_does_not_block_a_local_merge(self):
        pt = self.threads(isolation="worktree")
        base = self.git("rev-parse", "HEAD").stdout.strip()
        t, asked, _ = self._pushed(pt, respond=lambda m, path, r: [] if "/pulls?" in path else r, head={"sha": base})
        pt.store.update(t["id"], last_result={"findings": ["Like https://github.com/me/app/pull/7 and https://github.com/o/x/pull/1"]})
        self.assertEqual(pt.land(t["id"])["state"], "resolved")
        self.assertEqual((self.tmp / "work" / "b.txt").read_text(), "b")

    def test_a_stray_file_keeps_the_folder_but_the_merged_thread_still_closes(self):
        pt = self.threads(isolation="worktree")
        t, _, _ = self._pushed(pt)
        (Path(t["worktree"]) / "notes.tmp").write_text("scratch")
        done = pt.land(t["id"])
        self.assertEqual(done["state"], "resolved")
        self.assertIn("merged pull request #7 (worktree kept:", done["note"])
        self.assertTrue((Path(t["worktree"]) / "notes.tmp").exists())

    def test_a_thread_whose_folder_was_deleted_still_lands_what_it_committed(self):
        pt = self.threads(isolation="worktree")
        t, _, _ = self._pushed(pt)
        shutil.rmtree(t["worktree"])
        self.assertEqual(pt.land(t["id"])["note"], "merged pull request #7")

    def test_a_restart_in_the_middle_of_a_merge_puts_the_thread_back(self):
        pt = self.threads(isolation="worktree")
        t, _, _ = self._pushed(pt)
        pt.store.update(t["id"], state="landing", activity="merging")
        pt.restore()
        self.assertEqual(pt.find(t["id"])["state"], "ready_for_review")
        self.assertEqual(pt.land(t["id"])["state"], "resolved")

    def test_a_pushed_branch_without_any_pull_request_can_land_locally(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt, respond=lambda *args: [])
        self.assertEqual(pt.land(t["id"])["state"], "resolved")
        self.assertEqual([m for m, _, _ in asked], ["GET"])
        self.assertEqual((self.tmp / "work" / "b.txt").read_text(), "b")

    def test_landing_requires_github_to_confirm_the_merge(self):
        pt = self.threads(isolation="worktree")

        def unconfirmed(method, path, result):
            return response if method == "PUT" else result

        t, asked, _ = self._pushed(pt, respond=unconfirmed)
        for response in ({"merged": False}, {}, None):
            with self.subTest(response=response):
                with self.assertRaisesRegex(ValueError, "merge"):
                    pt.land(t["id"])
                self.assertEqual(asked[-1][0], "PUT")
                self.assertEqual(pt.find(t["id"])["state"], "ready_for_review")
                self.assertTrue(os.path.isdir(t["worktree"]))
                self.assertFalse((self.tmp / "work" / "b.txt").exists())

    def test_a_new_local_commit_during_checks_stops_the_merge(self):
        pt = self.threads(isolation="worktree")

        def commit(method, path, result):
            if "/check-runs" in path:
                self.git("commit", "--allow-empty", "-qm", "new work", cwd=t["worktree"])
            return result

        t, asked, _ = self._pushed(pt, respond=commit)
        self._refused(pt, t, asked, "changed")

    def test_a_new_commit_during_the_merge_keeps_the_thread_and_worktree(self):
        pt = self.threads(isolation="worktree")

        def commit(method, path, result):
            if method == "PUT":
                self.git("commit", "--allow-empty", "-qm", "new work", cwd=t["worktree"])
            return result

        t, _, _ = self._pushed(pt, respond=commit)
        with self.assertRaisesRegex(ValueError, "merged pull request #7.*changed"):
            pt.land(t["id"])
        self.assertEqual(pt.find(t["id"])["state"], "ready_for_review")
        self.assertEqual(self.git("log", "-1", "--format=%s", cwd=t["worktree"]).stdout.strip(), "new work")
        self.assertTrue(self.git("rev-parse", "--verify", t["branch"]).stdout)

    def test_a_switched_worktree_during_the_merge_is_left_alone(self):
        pt = self.threads(isolation="worktree")

        def switch(method, path, result):
            if method == "PUT":
                self.git("switch", "-qc", "other", cwd=t["worktree"])
            return result

        t, _, _ = self._pushed(pt, respond=switch)
        with self.assertRaisesRegex(ValueError, "merged pull request #7.*worktree"):
            pt.land(t["id"])
        self.assertEqual(self.git("branch", "--show-current", cwd=t["worktree"]).stdout.strip(), "other")
        self.assertTrue(self.git("rev-parse", "--verify", t["branch"]).stdout)

    def test_one_already_merged_on_github_just_closes(self):
        pt = self.threads(isolation="worktree")
        t, asked, _ = self._pushed(pt, state="closed", merged_at="2026-12-17T05:00:00Z")
        self.assertEqual(pt.land(t["id"])["note"], "merged pull request #7")
        self.assertEqual([m for m, _, _ in asked], ["GET"])

    def test_a_conflict_or_a_dirty_folder_leaves_everything_as_it_was(self):
        pt = self.threads(isolation="worktree")
        t = self._committed(pt, "Change a", "a.txt", "theirs")
        (self.tmp / "work" / "a.txt").write_text("dirty")
        with self.assertRaises(ValueError) as e:
            pt.land(t["id"])
        self.assertIn("uncommitted changes", str(e.exception))
        self.assertEqual(pt.find(t["id"])["state"], "ready_for_review")
        self.git("commit", "-qam", "ours")
        with self.assertRaises(ValueError) as e:
            pt.land(t["id"])
        self.assertIn("conflicts", str(e.exception))
        self.assertIn("a.txt", str(e.exception))
        self.assertEqual((self.tmp / "work" / "a.txt").read_text(), "dirty")  # the merge was aborted
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")
        t = pt.find(t["id"])
        self.assertEqual(t["state"], "ready_for_review")
        self.assertIn("not landed", t["note"])
        self.assertTrue(os.path.isdir(t["worktree"]))

    def test_a_folder_outside_git_falls_back_to_the_project_folder(self):
        for f in (self.tmp / "work" / ".git").rglob("*"):
            f.chmod(0o700 if f.is_dir() else 0o600)  # git's objects are read-only, and Windows won't delete those
        shutil.rmtree(self.tmp / "work" / ".git")
        pt = self.threads(isolation="worktree")
        t = pt.start("Edit things")
        self.assertEqual((t["workdir"], t["branch"]), (str(self.tmp / "work"), ""))
        self.assertIn("no worktree", t["note"])
        wait_for(lambda: pt.find(t["id"])["state"] != "working")  # done writing before the folder goes


class _Brain:
    provider = "claude"
    asked: list = []  # every prompt a chat's brain was sent, across instances

    def __init__(self, cfg, session_id=None, **_):
        self.cfg, self.session_id, self.handoff = cfg, session_id, None
        self.workdir = os.path.abspath(cfg.workdir) if cfg.workdir else os.getcwd()

    def resolved_model(self):
        return self.cfg.model

    def ask(self, prompt, **_):
        _Brain.asked.append(prompt)
        return Turn(text="Noted.", session_id=self.session_id or "c1")

    def new_session(self):
        self.session_id, self.context = None, None

    def cancel(self):
        pass


class ServerTest(ThreadsTestBase):
    def setUp(self):
        super().setUp()
        from vision import server

        for p in (patch.object(projects, "STORE_DIR", self.tmp / "projects"),
                  patch.object(runs, "WORKTREE_DIR", self.tmp / "worktrees"),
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

    def _drain(self, ws, until, limit=60):
        seen = []
        for _ in range(limit):
            seen.append(ws.receive_json())
            if until(seen[-1]):
                return seen
        raise AssertionError(f"never saw the frame; got {[e['type'] for e in seen]}")

    def test_switch_worker_by_astra_name(self):
        from fastapi.testclient import TestClient

        tabs = [("GPT", [("gpt-6.3-astra", "GPT-6.3 Astra", "")], "")]
        with TestClient(self.server.create_app(self.hub), headers=self.auth) as tc:
            p = tc.post("/projects", json={"goal": "Check calendar", "workdir": str(self.tmp / "work")}).json()
            pt = self.hub.project_threads(self.hub.projects.get(p["id"]))
            path = f"/projects/{p['id']}/threads/111470/model"
            t = {"id": "111470", "model": "opus"}
            with patch("vision.providers.model_tabs", return_value=tabs), patch.object(pt, "find", return_value=t), \
                    patch.object(pt, "switch", return_value=t) as switch:
                self.assertEqual(tc.post(path, json={"model": "unknown"}).status_code, 400)
                response = tc.post(path, json={"model": "Astra 6.3", "effort": "medium"})
                self.assertEqual(response.status_code, 200, response.text)
                switch.assert_called_once_with("111470", "gpt-6.3-astra", "medium")

    def test_a_thread_preview_goes_into_the_chat_and_comes_back_after_a_reload(self):
        from fastapi.testclient import TestClient

        work = self.tmp / "work"
        work.mkdir(parents=True, exist_ok=True)
        shot = work / "shot.png"
        shot.write_bytes(b"\x89PNG first")
        with TestClient(self.server.create_app(self.hub), headers=self.auth) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()  # hello
            p = tc.post("/projects", json={"goal": "Dress the dealer", "workdir": str(work)}).json()
            chat = tc.post(f"/projects/{p['id']}/open", json={}).json()
            pt = self.hub.project_threads(self.hub.projects.get(p["id"]))
            pt.store.update("98ec8f", title="The Dealer", state="working", branch="vision/dealer")
            url = f"/projects/{p['id']}/threads/98ec8f/preview"
            with patch.object(_Brain, "ask", side_effect=AssertionError("a preview runs no model")):
                r = tc.post(url, json={"path": str(shot), "caption": "first   skin pass"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["shown"], "The Dealer: first skin pass")
            note = self._drain(ws, lambda e: e["type"] == "note" and e.get("picture"))[-1]
            self.assertEqual((note["chat"], note["thread"], note["text"]), (chat["chat"], "98ec8f", "The Dealer: first skin pass"))
            kept = Path(note["picture"])
            self.assertEqual(kept.parent, self.hub.projects.root / p["id"] / "previews")
            shot.write_bytes(b"\x89PNG second")  # the thread goes on changing its own file
            self.assertEqual(kept.read_bytes(), b"\x89PNG first")
            row = {"role": "note", "text": "The Dealer: first skin pass", "picture": str(kept), "thread": "98ec8f"}
            self.assertEqual(tc.get(f"/history?chat={chat['chat']}").json()[-1], row)
            # The coordinator reads which thread showed what, and the Library has the picture with its caption.
            status = self.hub.project_status(p["id"])
            self.assertIn("Previews threads have shown the user", status)
            self.assertIn(f"- 98ec8f · The Dealer · “first skin pass” · just now · {kept}", status)
            self.assertNotIn("Library (newest)", status)  # listed once, as a preview
            library = tc.get(f"/library?project={p['id']}").json()
            self.assertEqual([(e["caption"], e.get("thread")) for e in library if e["path"] == str(kept)], [("first skin pass", "98ec8f")])
            # One a minute from a thread; only pictures; only from a thread still open.
            again = tc.post(url, json={"path": str(shot)})
            self.assertEqual(again.status_code, 429)
            self.assertIn("visibly changed", again.json()["detail"])
            (work / "notes.txt").write_text("x")
            self.assertEqual(tc.post(url, json={"path": str(work / "notes.txt")}).status_code, 400)
            self.assertEqual(tc.post(url, json={"path": str(work / "nope.png")}).status_code, 404)
            # A restart reads the chat from its session, which keeps no notes: the preview is put back.
            live = self.hub.project_chat(self.hub.projects.get(p["id"]))
            live.reset_history()
            said = [{"role": "user", "text": "make him look dead a week"}, {"role": "assistant", "text": "On it."}]
            with patch("vision.sessions.session_history", return_value=list(said)):
                self.assertEqual(live.history(), [*said, row])
                self.assertEqual(live.history(), [*said, row])  # once, however often it's read
            live._transcript, live._previews_in = list(said), False  # as a restart's journal hands it over
            self.assertEqual(live.history(), [*said, row])
            pt.store.update("98ec8f", state="resolved")
            self.assertEqual(tc.post(url, json={"path": str(shot)}).status_code, 409)

    def test_scout_coordination_stays_in_the_folder(self):
        a, b, c = [self.hub.project_threads({"id": name, "title": name, "workdirs": [str(self.tmp / folder)]})
                   for name, folder in (("first", "work"), ("second", "work"), ("other", "elsewhere"))]
        self.assertIs(a.land_lock, b.land_lock)
        self.assertIsNot(a.land_lock, c.land_lock)
        for pt in (a, b, c):
            pt.changed_paths = lambda t: {"scene.gd"}
            pt.store.update(pt.project["id"], state="working", title=pt.project["title"], created=1)
        with patch.object(self.hub, "scout_notice") as notify:
            peers = self.hub.scout_peers("first", a.list()[0])
            self.hub.scout_peers("first", a.list()[0])
            self.assertIn("second", peers)
            self.assertNotIn("other", peers)
            self.assertEqual(notify.call_count, 2)

    def test_coordinator_handoff(self):
        from fastapi.testclient import TestClient
        from unittest.mock import AsyncMock

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Check calendar", "workdir": str(self.tmp / "work")}, headers=self.auth).json()
            tc.post(f"/projects/{p['id']}/open", json={}, headers=self.auth)
            chat = self.hub.project_chat(self.hub.projects.get(p["id"]))
            with patch.object(self.hub.scout_limits, "choose", return_value=("gpt-5.4", 0)), \
                    patch.object(chat, "switch_model", new_callable=AsyncMock, return_value=True) as switch, \
                    patch.object(chat.brain, "ask", side_effect=[Turn(is_error=True, error="usage limit"), Turn(text="Done")]) as ask, \
                    patch("vision.server._signed_out", return_value=""):
                import asyncio
                asyncio.run_coroutine_threadsafe(chat.run_turn("Check calendar", False, False), self.hub.loop).result(6)
                switch.assert_awaited_once()
                self.assertEqual(ask.call_count, 2)
                self.assertIn("Check calendar", ask.call_args.args[0])

    def test_start_list_tell_and_close_over_http_with_frames_and_a_report(self):
        from fastapi.testclient import TestClient

        self.workers = [FakeWorker(LOOKED, DONE)]
        _Brain.asked.clear()
        self.hub.REPORT_BATCH_S = 0.05
        with TestClient(self.server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()  # hello
            p = tc.post("/projects", json={"goal": "Add a calendar", "workdir": str(self.tmp / "work"),
                                           "settings": {"isolation": "shared"}}, headers=self.auth).json()
            chat = tc.post(f"/projects/{p['id']}/open", json={}, headers=self.auth).json()
            t = tc.post(f"/projects/{p['id']}/threads", json={"objective": "Set up storage"}, headers=self.auth).json()
            self.assertEqual(t["title"], "Set up storage")
            self.assertNotIn("pending", t)
            frames = self._drain(ws, lambda e: e["type"] == "thread" and e["thread"]["state"] == "idle")
            self.assertNotIn("runs", frames[-1]["thread"])  # frames stay small
            # The coordinator gets a report turn: the phone shows its line as a note, the brain gets the data.
            start = self._drain(ws, lambda e: e["type"] == "start" and e.get("note"))[-1]
            self.assertEqual(start["chat"], chat["chat"])
            self.assertIn("“Set up storage” finished: ", start["note"])
            self.assertTrue(start["text"].startswith(projects.REPORT_PREFIX))
            self._drain(ws, lambda e: e["type"] == "done")
            sent = _Brain.asked[-1]
            self.assertTrue(sent.startswith(projects.STATUS_OPEN))  # the live status block rides ahead of it
            self.assertIn("idle · Set up storage", sent)
            history = tc.get(f"/history?chat={chat['chat']}", headers=self.auth).json()
            self.assertEqual([m["role"] for m in history][-2:], ["note", "assistant"])  # never shown as the user's words
            self.assertEqual(self.hub.threads[p["id"]].unreported(), [])
            listed = tc.get(f"/projects/{p['id']}/threads", headers=self.auth).json()
            self.assertEqual(len(listed[0]["runs"]), 1)
            self.assertEqual(tc.get(f"/projects/{p['id']}", headers=self.auth).json()["threads"]["idle"], 1)
            tc.post(f"/projects/{p['id']}/threads/{t['id']}/message", json={"text": "SQLite"}, headers=self.auth)
            self._drain(ws, lambda e: e["type"] == "thread" and e["thread"]["state"] == "ready_for_review")
            closed = tc.post(f"/projects/{p['id']}/threads/{t['id'][:3]}/resolve", json={}, headers=self.auth).json()
            self.assertEqual(closed["state"], "resolved")
            self.assertEqual(tc.get(f"/projects/{p['id']}/threads/nope", headers=self.auth).status_code, 404)
            self.assertEqual(tc.get(f"/projects?chat={chat['chat']}", headers=self.auth).json()[0]["id"], p["id"])

    def test_a_heavy_coordinator_session_starts_afresh_with_a_recap(self):
        from fastapi.testclient import TestClient

        _Brain.asked.clear()
        with TestClient(self.server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()
            p = tc.post("/projects", json={"goal": "Add a calendar", "workdir": str(self.tmp / "work"),
                                           "settings": {"isolation": "shared"}}, headers=self.auth).json()
            chat_id = tc.post(f"/projects/{p['id']}/open", json={}, headers=self.auth).json()["chat"]
            chat = self.hub.chats[chat_id]
            chat._transcript = [{"role": "user", "text": "Keep dates in UTC"}, {"role": "assistant", "text": "Will do."},
                                {"role": "note", "text": "“Storage” finished: tables in place"}]
            chat.brain.session_id, chat.brain.context = "old", (60_000, 200_000)
            ws.send_json({"type": "message", "chat": chat_id, "text": "How's it going?"})
            self._drain(ws, lambda e: e["type"] == "done")
            self.assertNotIn("fresh session", _Brain.asked[-1])  # light: its own session carries on
            self.assertEqual(chat.brain.session_id, "old")

            chat.brain.context = (130_000, 200_000)
            ws.send_json({"type": "message", "chat": chat_id, "text": "And now?"})
            self._drain(ws, lambda e: e["type"] == "done")
            sent = _Brain.asked[-1]
            self.assertIsNone(chat.brain.session_id)  # a new session, not --resume of the heavy one
            status, said = sent.split(projects.STATUS_CLOSE, 1)
            self.assertIn("fresh session", status)
            self.assertIn("User: Keep dates in UTC", status)  # the recap rides in the hidden block
            self.assertNotIn("tables in place", status)  # reports aren't recapped: the threads are listed anyway
            self.assertEqual(said.strip(), "And now?")
            history = tc.get(f"/history?chat={chat_id}", headers=self.auth).json()
            self.assertEqual(history[0]["text"], "Keep dates in UTC")  # the phone still shows what came before

    def test_finished_threads_wait_to_report_together_but_a_failure_comes_at_once(self):
        p = self.hub.projects.upsert({"goal": "Calendar", "workdirs": [str(self.tmp / "work")]})
        with patch.object(self.hub, "push"), patch.object(self.hub, "report_soon") as soon:
            self.hub.thread_stopped(p["id"], {"id": "t1", "title": "A", "state": "ready_for_review", "last_result": DONE})
            self.assertEqual(soon.call_args[1]["delay"], self.hub.REPORT_BATCH_S)
            self.hub.thread_stopped(p["id"], {"id": "t2", "title": "B", "state": "idle", "error": "tests failed"})
            self.assertEqual(soon.call_args[1]["delay"], self.hub.REPORT_URGENT_S)

    def test_a_push_goes_out_for_work_to_review_and_for_a_failure(self):
        p = self.hub.projects.upsert({"goal": "Calendar", "workdirs": [str(self.tmp / "work")]})
        with patch.object(self.hub, "push") as push:
            self.hub.thread_stopped(p["id"], {"id": "t1", "title": "A", "state": "idle", "last_result": LOOKED})
            push.assert_not_called()
            ready = {"id": "t2", "title": "B", "state": "ready_for_review", "last_result": DONE}
            self.hub.thread_stopped(p["id"], ready)
            push.assert_called_once()
            self.assertIn("“B” is ready for review", push.call_args[0][1])
            self.assertEqual(push.call_args[1], {"project": p["id"], "thread": "t2", "kind": "scout"})  # a tap opens the thread
            self.hub.projects.upsert({"id": p["id"], "settings": {"leash": "autonomous"}})
            self.hub.thread_stopped(p["id"], ready)  # it merges this itself: nothing to review
            push.assert_called_once()
            failing = {"id": "t3", "title": "C", "state": "idle", "error": "tests failed"}
            self.hub.thread_stopped(p["id"], failing)
            self.assertEqual(push.call_count, 2)
            self.hub.thread_stopped(p["id"], {**failing, "last_stop": "failed"})  # still failing: no second push
            self.assertEqual(push.call_count, 2)

    def test_the_push_of_a_stopped_thread_carries_the_picture_it_showed_last(self):
        from vision.projects import add_preview

        p = self.hub.projects.upsert({"goal": "Calendar", "workdirs": [str(self.tmp / "work")]})
        folder = self.hub.projects.root / p["id"]
        shot = self.tmp / "shot.png"
        shot.write_bytes(b"png")
        add_preview(folder, {"id": "t1", "title": "A"}, shot, "first pass")
        mine, _ = add_preview(folder, {"id": "t2", "title": "B"}, shot, "the month view")
        ready = {"id": "t2", "title": "B", "state": "ready_for_review", "last_result": DONE}
        with patch.object(self.hub, "push") as push:
            self.hub.thread_stopped(p["id"], ready)
            self.assertEqual(push.call_args[1], {"project": p["id"], "thread": "t2", "kind": "scout", "picture": mine["path"]})
            os.remove(mine["path"])  # dropped since: the notification goes without one
            self.hub.thread_stopped(p["id"], ready)
            self.assertEqual(push.call_args[1], {"project": p["id"], "thread": "t2", "kind": "scout"})

    def test_memory_pause_and_the_project_library_over_http(self):
        from fastapi.testclient import TestClient

        upload_dir = self.tmp / "uploads"
        upload_dir.mkdir()
        sent = upload_dir / "20261011-101010-abcdef-brief.pdf"
        sent.write_bytes(b"pdf")
        made = self.tmp / "work" / "report.md"
        made.write_text("r")
        with patch.object(self.server, "UPLOAD_DIR", upload_dir), TestClient(self.server.create_app(self.hub)) as tc, \
                tc.websocket_connect("/ws", headers=self.auth) as ws:
            ws.receive_json()
            p = tc.post("/projects", json={"goal": "Calendar", "workdir": str(self.tmp / "work"),
                                           "settings": {"isolation": "shared"}}, headers=self.auth).json()
            # memory
            r = tc.post(f"/projects/{p['id']}/memory", json={"fact": "Use UTC."}, headers=self.auth).json()
            self.assertEqual(len(r["added"]), 1)
            self.assertEqual(tc.get(f"/projects/{p['id']}/memory", headers=self.auth).json()["facts"][0][-8:], "Use UTC.")
            self.assertEqual(tc.delete(f"/projects/{p['id']}/memory/1", headers=self.auth).json()["facts"], [])
            self.assertEqual(tc.delete(f"/projects/{p['id']}/memory/1", headers=self.auth).status_code, 404)
            # pause and resume
            self.assertEqual(tc.post(f"/projects/{p['id']}/pause", json={}, headers=self.auth).json()["status"], "paused")
            t = tc.post(f"/projects/{p['id']}/threads", json={"objective": "Wait"}, headers=self.auth).json()
            time.sleep(0.1)
            self.assertTrue(self.hub.threads[p["id"]].find(t["id"])["queued"])  # nothing starts while paused
            self.assertIn("PAUSED", self.hub.project_status(p["id"]))
            self.assertEqual(tc.post(f"/projects/{p['id']}/resume", json={}, headers=self.auth).json()["status"], "active")
            wait_for(lambda: self.hub.threads[p["id"]].find(t["id"])["state"] != "working")
            # the project's Library: sent in its chat, and made by a thread
            chat = tc.post(f"/projects/{p['id']}/open", json={}, headers=self.auth).json()
            ws.send_json({"type": "message", "chat": chat["chat"], "text": "see this", "images": [str(sent)]})
            wait_for(lambda: (self.tmp / "projects" / p["id"] / "library.json").exists())
            from vision.library import index_project

            index_project(self.tmp / "projects" / p["id"], [{"path": str(made), "source": "thread", "thread": t["id"]}])
            items = tc.get(f"/library?project={p['id']}", headers=self.auth).json()
            self.assertEqual({i["name"]: i["source"] for i in items}, {"brief.pdf": "you", "report.md": "thread"})
            self.assertEqual(tc.delete(f"/library?project={p['id']}&path={made}", headers=self.auth).status_code, 200)
            self.assertTrue(made.exists())  # a thread's file stays: only its entry went
            self.assertEqual(tc.delete(f"/library?project={p['id']}&path={sent}", headers=self.auth).status_code, 200)
            self.assertFalse(sent.exists())  # something sent from the phone goes for good
            self.assertEqual(tc.get(f"/library?project={p['id']}", headers=self.auth).json(), [])

    def test_a_report_on_a_call_is_spoken_by_the_calls_model(self):
        p = self.hub.projects.upsert({"goal": "Calendar", "workdirs": [str(self.tmp / "work")], "settings": {"isolation": "shared"}})
        pt = self.hub.project_threads(p)
        t = pt.start("Quick")
        wait_for(lambda: pt.find(t["id"])["state"] != "working")
        chat = SimpleNamespace(busy=False, _pending=[], closed=False, retry_at=0.0, auto_steps=0, on_call=lambda: True, queued=[])
        chat.queue = lambda text, speak, voice: chat.queued.append((text, speak, voice))
        import asyncio

        with patch.object(self.hub, "project_chat", return_value=chat):
            asyncio.run(self.hub.report(p["id"]))
        text, speak, voice = chat.queued[0]
        self.assertTrue(text.startswith(projects.REPORT_PREFIX))
        self.assertEqual((speak, voice), (True, True))
        self.assertEqual(chat.auto_steps, 1)
        self.assertEqual(pt.unreported(), [])
        asyncio.run(self.hub.report(p["id"]))  # nothing more owed: no second turn
        self.assertEqual(len(chat.queued), 1)

    def test_a_restarted_hub_resumes_working_threads(self):
        p = self.hub.projects.upsert({"goal": "Calendar", "workdirs": [str(self.tmp / "work")], "settings": {"isolation": "shared"}})
        ThreadStore(self.tmp / "projects" / p["id"]).update(
            "t1", project=p["id"], title="Migrate", objective="Migrate", state="working", queued=False, model="opus",
            effort="medium", session_id="s7", workdir=str(self.tmp / "work"), created=1, runs=[])
        w = FakeWorker(DONE, session="s7")
        self.workers = [w]
        from fastapi.testclient import TestClient

        # As the server starts its scout becomes a chat (Hub.scouts_to_chats), and the thread goes on as that chat's agent.
        with patch("vision.crew.CREW_DIR", self.tmp / "crews"), patch("vision.crew.make_worker", self._make), \
                TestClient(self.server.create_app(self.hub)):
            crew, = self.hub.crews.all.values()
            wait_for(lambda: crew.find("t1")["state"] == "ready_for_review", 20)
            self.assertEqual((self.hub.projects.get(p["id"]), self.hub.threads), (None, {}))
        self.assertEqual(w.resumed, "s7")

    def test_restart_does_not_wait_for_threads(self):
        gate = threading.Event()
        self.workers = [FakeWorker(gate)]
        p = self.hub.projects.upsert({"goal": "Calendar", "workdirs": [str(self.tmp / "work")], "settings": {"isolation": "shared"}})
        pt = self.hub.project_threads(p)
        t = pt.start("Long")
        wait_for(lambda: pt.find(t["id"])["activity"] == "running tests")
        self.assertEqual(self.hub.request_restart("test"), 0)
        self.hub.cancel()
        gate.set()
        time.sleep(0.1)
        self.assertEqual(pt.find(t["id"])["state"], "working")


class CliTest(unittest.TestCase):
    def _run(self, *args, answers=(), env=None):
        from typer.testing import CliRunner

        from vision import cli

        calls, answers = [], list(answers)

        def call(path, body=None, method="", why=""):
            calls.append((path, body, method))
            return answers.pop(0)

        with patch.object(cli, "_serve_call", side_effect=call), patch.dict(os.environ, env or {}, clear=False):
            result = CliRunner().invoke(cli.app, ["thread", *args])
        return result, calls

    def test_new_worker_with_model(self):
        t = {"id": "111470", "title": "Hair"}
        result, calls = self._run("new", "Hair", "--model", "fable", "--effort", "high",
                                  answers=[[{"id": "p1", "title": "Cast"}], t], env={"VISION_CHAT": "c9"})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(calls[1][1]["model"], "fable")
        self.assertEqual(calls[1][1]["effort"], "high")

    def test_preview_sends_the_picture_by_its_full_path(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            shot = Path(d) / "shot.png"
            shot.write_bytes(b"png")
            result, calls = self._run("preview", "98ec8f", str(shot), "first", "skin", "pass", "--project", "p1",
                                      answers=[{"id": "p1", "title": "Cast"}, {"shown": "The Dealer: first skin pass", "path": "x"}])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(calls[1][:2], ("/projects/p1/threads/98ec8f/preview",
                                            {"path": os.path.abspath(str(shot)), "caption": "first skin pass"}))
            self.assertIn("The Dealer: first skin pass", result.output)
            result, calls = self._run("preview", "98ec8f", str(Path(d) / "none.png"), answers=[])
            self.assertNotEqual(result.exit_code, 0)
            self.assertEqual(calls, [])  # nothing is asked of the server for a file that isn't there

    def test_switch_thread_from_coordinator(self):
        t = {"id": "111470", "model": "gpt-6.3-astra", "effort": "medium", "state": "working"}
        result, calls = self._run("model", "111470", "Astra 6.3", "--effort", "medium",
                                  answers=[[{"id": "p1"}], t], env={"VISION_CHAT": "c9"})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(calls[1][:2], ("/projects/p1/threads/111470/model", {"model": "Astra 6.3", "effort": "medium"}))

    def test_new_from_a_project_chat_finds_its_project(self):
        p = {"id": "ab12", "title": "Calendar"}
        t = {"id": "t1", "title": "Add events", "state": "working", "queued": True}
        result, calls = self._run("new", "Add", "events", "--read-only", answers=[[p], t], env={"VISION_CHAT": "c9"})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(calls[0][0], "/projects?chat=c9")
        self.assertEqual(calls[1][:2], ("/projects/ab12/threads", {"objective": "Add events", "title": "", "edits": False, "after": []}))
        self.assertIn("queued behind the others", result.output)

    def test_list_show_tell_and_close(self):
        p = {"id": "ab12", "title": "Calendar"}
        t = {"id": "t1", "title": "Add events", "objective": "Add events", "state": "idle", "error": "Which?",
             "folder": "~/x", "model": "opus", "effort": "high", "updated": 0,
             "runs": [{"at": 0, "kind": "start", "status": "waiting_for_user", "duration_s": 3, "summary": "Need a choice."}]}
        result, calls = self._run("list", "-p", "ab", answers=[p, [t]], env={"VISION_CHAT": ""})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(calls[1][0], "/projects/ab12/threads")
        self.assertIn("Add events", result.output)
        result, _ = self._run("show", "t1", "-p", "ab", answers=[p, t])
        self.assertIn("Which?", result.output)
        result, calls = self._run("tell", "t1", "SQLite", "-p", "ab", answers=[p, {**t, "state": "working"}], env={"VISION_CHAT": ""})
        self.assertEqual(calls[1][:2], ("/projects/ab12/threads/t1/tell", {"text": "SQLite", "direct": True}))  # from a terminal of the user's own
        result, calls = self._run("close", "t1", "-p", "ab", answers=[p, {**t, "state": "resolved", "note": "worktree removed"}])
        self.assertIn("worktree removed", result.output)

    def test_with_several_projects_it_asks_which(self):
        result, _ = self._run("list", answers=[[{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]], env={"VISION_CHAT": ""})
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("--project", result.output)


if __name__ == "__main__":
    unittest.main()
