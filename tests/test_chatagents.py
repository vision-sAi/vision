"""`vision agent`: a chat's agents on another subscription. Who may (the deny list), the blocked commands, what
the model is told, the run with its report, and the row in the chat with its Stop."""
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_server import _StubBrain
from typer.testing import CliRunner

from vision import brain as brain_mod
from vision import chatagents, server
from vision.config import BrainConfig, Config
from vision.persona import system_prompt

SHIPPED = BrainConfig().denied_tools
CODEX_OPEN = [r for r in SHIPPED if r != "Bash(codex:*)"]
RESULT = {"status": "completed", "summary": "Two tests added.", "changes": ["tests/test_a.py"], "checks": ["suite: 12 passed"],
          "findings": [], "question": None}


class OpenTest(unittest.TestCase):
    def test_only_a_rule_the_user_took_off_opens_a_provider(self):
        self.assertEqual(brain_mod.open_providers(SHIPPED), [])
        self.assertEqual(brain_mod.open_providers(CODEX_OPEN), ["codex"])
        self.assertEqual(brain_mod.open_providers(None), [])  # nobody said
        self.assertEqual(brain_mod.open_providers(["Bash"]), [])  # no shell at all
        self.assertEqual(brain_mod.open_providers([]), ["claude", "codex", "grok"])

    def test_a_cli_that_never_had_a_rule_stays_blocked(self):
        from vision.providers import REGISTRY

        extra = SimpleNamespace(name="acme", cli="acme", home_env="", turn_env=(), logins=False, key_env="")
        with patch.dict(REGISTRY, {"acme": extra}):
            self.assertNotIn("acme", brain_mod.open_providers([]))

    def test_the_command_and_its_login_come_back_for_that_provider_alone(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(brain_mod, "DATA_DIR", Path(tmp)), \
                patch.dict(os.environ, {"PATH": "/usr/bin", "CODEX_HOME": "/mine", "GROK_HOME": "/mine"}):
            shut, opened = brain_mod.brain_env("claude"), brain_mod.brain_env("claude", denied=CODEX_OPEN)
            folder = Path(opened["PATH"].split(os.pathsep)[0])
            self.assertEqual((opened["CODEX_HOME"], Path(opened["GROK_HOME"]).name), ("/mine", "no-credentials"))
            self.assertEqual(Path(shut["CODEX_HOME"]).name, "no-credentials")
            self.assertFalse((folder / "codex").exists())
            self.assertTrue((folder / "grok").exists())
            self.assertTrue((folder / "vision").exists())
            self.assertTrue((Path(tmp) / "shims" / "codex").exists())  # another chat's block is untouched
            # Every folder is taken off a PATH that leaves the turn, one with nothing blocked in it too.
            everything = brain_mod.brain_env("claude", denied=[])["PATH"].split(os.pathsep)[0]
            self.assertEqual(brain_mod.without_shims(os.pathsep.join([str(folder), everything, "/usr/bin"])), "/usr/bin")

    def test_a_worker_and_a_project_open_nothing(self):
        cfg = SimpleNamespace(denied_tools=CODEX_OPEN)
        self.assertEqual(brain_mod.turn_denied(SimpleNamespace(cfg=cfg, task_mode=False)), CODEX_OPEN)
        self.assertIsNone(brain_mod.turn_denied(SimpleNamespace(cfg=cfg, task_mode=True)))
        self.assertIsNone(brain_mod.turn_denied(SimpleNamespace(cfg=cfg, task_mode=False, project_prompt="# A project")))

    def test_what_the_model_is_told(self):
        for provider in ("claude", "codex"):
            shut = system_prompt(False, tools=["Bash"], provider=provider)
            self.assertIn("Never run a model CLI directly", shut)
            self.assertNotIn("vision agent", shut)
        told = system_prompt(False, tools=["Bash"], opened=["codex"])
        self.assertIn("vision agent", told)
        self.assertIn("`claude`, `grok` stay blocked", told)
        self.assertNotIn("Never run a model CLI directly", told)
        self.assertNotIn("vision agent", system_prompt(False, tools=["Bash"], opened=["codex"], project="# A project"))  # it has threads
        self.assertNotIn("vision agent", system_prompt(False, tools=["Bash"], opened=["codex"], mode="plan"))

    def test_who_is_refused(self):
        with patch.dict(os.environ):
            os.environ.pop("VISION_AGENT", None)
            self.assertIn("Bash(codex:*)", chatagents.refusal("gpt-6-astra", SHIPPED))
            self.assertEqual(chatagents.refusal("gpt-6-astra", CODEX_OPEN), "")
            self.assertIn("blocked", chatagents.refusal("opus", CODEX_OPEN))
            os.environ["VISION_AGENT"] = "plan-00000000"
            self.assertIn("agents of its own", chatagents.refusal("gpt-6-astra", CODEX_OPEN))


class _Worker:
    """Makes one tool call and returns its result; `hold` keeps it at work until it is cancelled."""

    def __init__(self, result=None, hold=False):
        self.result, self.hold = result or RESULT, hold
        self.session_id, self.resumed, self.prompts = "s-1", "", []
        self.cfg = SimpleNamespace(model="gpt-6-astra", effort="medium")
        self._cancelled = threading.Event()

    def resume(self, session):
        self.resumed = session

    def cancel(self):
        self._cancelled.set()

    def ask(self, prompt, on_tool=None, **kw):
        self.prompts.append(json.loads(prompt))
        on_tool(brain_mod.ToolCall("t1", "Bash", "pytest"))
        if self.hold:
            self._cancelled.wait(10)
            return brain_mod.Turn(session_id="s-1", is_error=True, error="cancelled")
        return brain_mod.Turn(session_id="s-1", data=dict(self.result))


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (patch.object(chatagents, "KEPT_DIR", self.dir / "kept"), patch("vision.supervisor.ROUTING_LOG", self.dir / "log.jsonl"),
                  patch.object(chatagents, "BEAT_S", 0.05), patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("VISION_AGENT", None)
        self.cfg = Config()
        self.cfg.brain.model, self.cfg.brain.effort = "gpt-6-astra", "medium"

    def _run(self, task, worker, **kw):
        frames = []
        send = kw.pop("send", None) or (lambda frame: frames.append(frame) or {"shown": True})
        ref, run = chatagents.start(self.cfg, task, workdir=str(self.dir), send=send, factory=lambda *a: worker, **kw)
        return ref, run, frames

    def test_the_row_the_report_and_going_on_with_it(self):
        ref, run, frames = self._run("Add tests for a.py", _Worker(), title="tests")
        self.assertRegex(ref, chatagents.ID)
        self.assertEqual((frames[0]["label"], frames[0]["done"], frames[0]["model"]), ("tests", False, "GPT-6 Astra"))
        last = frames[-1]
        self.assertEqual((last["done"], last["failed"], last["summary"]), (True, False, "Two tests added."))
        self.assertEqual(last["steps"], [{"tool": "Bash", "detail": "pytest"}])
        text = chatagents.report(run, ref)
        for part in ("completed", "Two tests added.", "- tests/test_a.py", "- suite: 12 passed", f"--continue {ref[5:]}"):
            self.assertIn(part, text)
        self.assertEqual(os.environ["VISION_AGENT"], ref)  # its shell can't start another

        before, worker = chatagents.kept(ref[5:]), _Worker()
        self._run("Now b.py", worker, before=before)
        self.assertEqual(worker.resumed, "s-1")
        self.assertEqual(worker.prompts[0], {"type": "vision_task_continue", "message": "Now b.py"})
        with self.assertRaises(ValueError):
            chatagents.kept("../../etc")

    def test_a_question_and_a_failure_are_said(self):
        _, run, frames = self._run("x", _Worker({**RESULT, "status": "needs_input", "question": "Which port?"}))
        self.assertIn("Asks: Which port?", chatagents.report(run, "plan-00000001"))
        _, run, frames = self._run("x", _Worker({**RESULT, "status": "failed", "summary": "No network."}))
        self.assertTrue(frames[-1]["failed"])
        self.assertIn("No network.", chatagents.report(run, "plan-00000001"))

    def test_stop_from_the_chat_ends_the_worker(self):
        started = time.monotonic()
        _, run, _ = self._run("x", _Worker(hold=True), send=lambda frame: {"shown": True, "stop": True})
        self.assertEqual(run.state, "cancelled")
        self.assertLess(time.monotonic() - started, 5)

    def test_no_server_no_row_and_the_work_goes_on(self):
        for answer in (None, {"shown": False}):
            _, run, _ = self._run("x", _Worker(), send=lambda frame, answer=answer: answer)
            self.assertEqual(run.state, "completed")

    def test_only_the_newest_are_kept(self):
        with patch.object(chatagents, "KEEP", 2):
            for n in range(4):
                chatagents.keep({"id": f"plan-0000000{n}", "session": "s"})
        self.assertEqual(len(list((self.dir / "kept").glob("*.json"))), 2)


class CommandTest(unittest.TestCase):
    def test_it_says_no_before_anything_starts(self):
        from vision import cli

        def run(*args, denied=SHIPPED, **env):
            cfg = Config()
            cfg.brain.denied_tools = list(denied)
            with patch.object(cli, "load_config", lambda: cfg), patch.object(chatagents, "start", side_effect=AssertionError("started")), \
                    patch.dict(os.environ, env):
                if not env:
                    os.environ.pop("VISION_AGENT", None)
                os.environ.pop("VISION_CHAT", None)  # run from a chat's shell, `agent` would start a real one there
                r = CliRunner().invoke(cli.app, ["agent", *args])
            self.assertNotEqual(r.exit_code, 0)
            return f"{r.output} {r.exception}"

        self.assertIn("never-allowed list", run("do it", "--model", "gpt-6-astra"))
        self.assertIn("--model", run("do it", denied=CODEX_OPEN))
        self.assertIn("agents of its own", run("do it", "--model", "gpt-6-astra", denied=CODEX_OPEN, VISION_AGENT="plan-1"))
        self.assertIn("no agent", run("go on", "--continue", "nope", denied=CODEX_OPEN))

    def test_a_background_command_that_is_an_agent(self):
        for command in ('vision agent "x" --model gpt', 'cd /a && vision agent x', '"C:/x/vision.cmd" agent x', "/home/me/bin/vision agent x"):
            self.assertTrue(chatagents.COMMAND.search(command), command)
        for command in ("vision agents", "npm run dev", "television agent x", 'echo "vision"'):
            self.assertFalse(chatagents.COMMAND.search(command), command)


class ChatRowTest(unittest.TestCase):
    """The row in a served chat, over HTTP as the command posts it."""

    def test_drawn_stopped_kept_and_closed_when_its_command_dies(self):
        from fastapi.testclient import TestClient

        auth, go, end = {"Authorization": "Bearer tok"}, threading.Event(), threading.Event()
        job = {"id": "b1", "label": "Codex: tests", "command": 'vision agent "x" --model gpt-6-astra', "started": 1.0, "can_stop": True}
        other = {**job, "id": "b2", "command": "npm run dev"}

        def ask(brain, prompt, on_text=None, on_agent=None, **kw):
            brain.on_jobs([job, other])
            on_text("On it.")
            go.set()
            end.wait(10)
            return SimpleNamespace(text="On it.", session_id="s", model="m", is_error=False, error="")

        def frame(ref, **more):
            return {"type": "agent", "id": ref, "kind": "GPT-6 Astra", "label": "tests", "done": False, "tools": 0, "model": "GPT-6 Astra",
                    "effort": "medium", "started": time.time(), "steps": [], "prompt": "x", "summary": "", **more}

        a, b, c = "plan-0000000a", "plan-0000000b", "plan-0000000c"
        cfg = Config()
        cfg.weather.enabled = False
        with tempfile.TemporaryDirectory() as live, patch("vision.link.LIVE_DIR", Path(live)), \
                patch.object(server.Hub, "warm_up", lambda self: None), patch.object(chatagents, "LOST_S", 0.3), \
                patch("vision.sessions.session_history", lambda provider, sid, limit=0, **kw: []), \
                patch("vision.agentlog.AGENTS_DIR", Path(live) / "agents"), \
                patch("vision.brain.create_brain", side_effect=lambda cfg, **kw: _StubBrain(cfg)), patch.object(_StubBrain, "ask", ask), \
                patch("vision.cli._turn_brain", lambda brain, conv, voice, text="", **kw: brain):
            hub = server.Hub(cfg, _StubBrain(cfg.brain), "tok", log=lambda *a: None)
            with TestClient(server.create_app(hub)) as tc, tc.websocket_connect("/ws", headers=auth) as ws:
                chat = ws.receive_json()["chats"][0]["chat"]

                def post(body):
                    r = tc.post(f"/chats/{chat}/agent", json=body, headers=auth)
                    return r.json() if r.status_code == 200 else r.status_code

                def now():
                    return tc.get("/chats", headers=auth).json()[0]

                self.assertEqual(post(frame(a)), {"shown": False, "stop": False})  # no reply to show it in
                ws.send_json({"type": "message", "chat": chat, "text": "one"})
                self.assertTrue(go.wait(5))
                self.assertEqual([j["id"] for j in now()["jobs"]], ["b1", "b2"])
                self.assertEqual(post(frame(a)), {"shown": True, "stop": False})
                row = now()["agents"][0]
                self.assertEqual((row["label"], row["can_stop"], row["at"]), ("tests", True, len("On it.")))
                self.assertEqual([j["id"] for j in now()["jobs"]], ["b2"])  # an agent, not a job as well
                self.assertEqual(post(frame("toolu_1")), 400)  # never one of Claude's own rows
                self.assertEqual(tc.post(f"/chats/{chat}/agent", json=frame(a)).status_code, 401)

                ws.send_json({"type": "stop_agent", "chat": chat, "id": a})
                for _ in range(100):
                    if post(frame(a))["stop"]:
                        break
                    time.sleep(0.02)
                self.assertTrue(post(frame(a, done=True, failed=True, cut_off=True, status="1s", details=[]))["stop"])
                self.assertNotIn("can_stop", now()["agents"][0])

                post(frame(b))
                time.sleep(0.4)
                hub.chat(chat)._jobs_changed([])  # its command was killed: nothing more is heard from it
                for _ in range(100):
                    if now()["agents"][1]["done"]:
                        break
                    time.sleep(0.05)
                self.assertTrue(now()["agents"][1]["cut_off"])

                post(frame(c))
                end.set()
                while ws.receive_json()["type"] != "done":
                    pass
                rows = [a for m in tc.get("/history", params={"chat": chat}, headers=auth).json() for a in m.get("agents") or []]
                self.assertEqual([(r["id"], r["done"]) for r in rows], [(a, True), (b, True), (c, True)])  # kept, and none left spinning
                self.assertFalse(post(frame(c))["shown"])


if __name__ == "__main__":
    unittest.main()
