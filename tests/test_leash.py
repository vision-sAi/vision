"""A scout's leash and rules: the setting and its migration from `autonomy`, what
each rule asks first or refuses, and the gate that skips a call that asks first while
the user is away."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_projects import _Brain

from vision import projects
from vision.projects import (ACTIONS, AUTONOMY, ProjectStore, clean_settings,
                             effective_rules, inside_rm, prompt_section, rule_patterns, unwrap_turn)
from vision.toolrules import first_match, gate


def _project(**settings):
    return {"id": "p1", "title": "T", "goal": "g", "settings": clean_settings(settings)}


class LeashTest(unittest.TestCase):
    def test_autonomy_and_the_leash_stay_in_step(self):
        self.assertEqual(clean_settings({})["leash"], "checkins")
        old = {"autonomy": "free"}  # a project from before the leash
        self.assertEqual(clean_settings({}, old)["leash"], "autonomous")
        s = clean_settings({"leash": "on_call"}, clean_settings({}, old))
        self.assertEqual((s["leash"], s["autonomy"]), ("on_call", "ask"))
        s = clean_settings({"autonomy": "balanced"}, s)  # an older app or `vision project set autonomy=…`
        self.assertEqual(s["leash"], "checkins")
        for leash, autonomy in AUTONOMY.items():
            self.assertEqual(clean_settings({"leash": leash})["autonomy"], autonomy)
        with self.assertRaises(ValueError):
            clean_settings({"leash": "loose"})

    def test_a_stored_project_is_migrated_when_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "aaaa").mkdir()
            (root / "aaaa" / "project.json").write_text(json.dumps({"id": "aaaa", "goal": "g", "settings": {"autonomy": "free"}}))
            store = ProjectStore(root)
            p = store.get("aaaa")
            # Autonomous didn't mean merging then: it waits for review until the user turns that off.
            self.assertEqual((p["settings"]["leash"], p["settings"]["autonomy"], p["settings"]["rules"]), ("checkins", "balanced", {}))
            store.upsert({"id": "aaaa", "settings": {"leash": "autonomous"}})
            new = store.upsert({"goal": "h", "settings": {"leash": "autonomous"}})
            again = ProjectStore(root)  # a restart keeps what was chosen since
            self.assertEqual([again.get(i)["settings"]["leash"] for i in ("aaaa", new["id"])], ["autonomous"] * 2)

    def test_rules_follow_the_leash_unless_set(self):
        self.assertEqual(effective_rules(_project(leash="checkins")), {"land": "asks", "publish": "does", "send": "asks", "destructive": "asks"})
        self.assertEqual(effective_rules(_project(leash="autonomous"))["publish"], "does")
        self.assertEqual(effective_rules(_project(leash="autonomous"))["land"], "does")  # on its own, it lands too
        self.assertEqual(effective_rules(_project(leash="on_call")), effective_rules(_project(leash="checkins")))
        p = _project(leash="autonomous", rules={"publish": "never", "send": "does"})
        self.assertEqual(effective_rules(p), {"land": "does", "publish": "never", "send": "does", "destructive": "asks"})
        cleared = clean_settings({"rules": {"publish": "default"}}, p["settings"])
        self.assertEqual(cleared["rules"], {"send": "does"})
        for bad in ({"fly": "does"}, {"publish": "maybe"}, "never"):
            with self.assertRaises(ValueError, msg=bad):
                clean_settings({"rules": bad})

    def test_each_rule_kind_becomes_permission_rules(self):
        p = _project(leash="autonomous", rules={"send": "never"})
        ask, deny = rule_patterns(p, "coordinator")
        self.assertNotIn("Bash(vision thread land:*)", ask + deny)  # land: does it, left on its own
        self.assertIn("Bash(vision thread land:*)", rule_patterns(_project(leash="checkins"), "coordinator")[0])  # else it asks
        self.assertNotIn("Bash(git push:*)", ask + deny)  # publish: does it
        self.assertIn("Bash(gh issue comment:*)", deny)  # send: never
        self.assertIn("Bash(sudo:*)", ask)  # destructive asks
        t_ask, _ = rule_patterns(p, "thread")
        self.assertNotIn("Bash(vision thread land:*)", t_ask)  # threads can't land: not their rule
        waits, _ = rule_patterns(_project(), "thread")  # waiting for review, the usual ways to merge are stopped too
        for command, caught in (("gh pr merge 12", True), ("git push origin main", True), ("git push origin HEAD:master", True),
                                ("curl -X PUT https://api.github.com/repos/o/r/pulls/1/merge", True),
                                ("git push -u origin vision/x", False), ("gh pr create", False)):
            self.assertEqual(first_match(waits, "Bash", {"command": command}) is not None, caught, command)

    def test_a_scouts_rules_own_what_the_ask_first_list_also_catches(self):
        from vision.config import Config
        from vision.projects import goes_alone, owns

        kept = [rule for rule in Config().router.approval if not owns(rule)]
        for rule in ("Bash(git push:*)", "Bash(gh pr create:*)", "Bash(gh release:*)", "Bash(rm -rf:*)", "Bash(mail:*)", "Bash(apt:*)"):
            self.assertNotIn(rule, kept, rule)  # the scout's own rule decides these
        for rule in ("Bash(ssh:*)", "Bash(scp:*)", "Bash(kubectl apply:*)", "Bash(curl -d:*)"):
            self.assertIn(rule, kept, rule)  # no rule of a scout's covers these: they still ask
        self.assertTrue(owns("Bash(ssh:*)", alone=True))  # one left on its own reaches other machines
        self.assertFalse(owns("Bash(kubectl apply:*)", alone=True))
        self.assertFalse(owns("Write"))
        self.assertFalse(owns("Bash(git:*)x"))
        self.assertTrue(goes_alone(_project(leash="autonomous")))
        self.assertTrue(goes_alone(_project(leash="checkins")))
        self.assertFalse(goes_alone(_project(leash="on_call")))
        self.assertFalse(goes_alone(None))

    def test_the_patterns_catch_what_they_mean(self):
        ask, _ = rule_patterns(_project(leash="checkins"), "coordinator")
        caught = {
            "git push origin feature": False, "gh pr create --draft": False, "cd repo && gh pr merge 3": True,
            "vision thread land t1": True, "sudo dnf upgrade": True, "npm install -g typescript": True,
            "rm -rf ../elsewhere": True, "gh issue comment 12 -b hi": True,
            "git commit -m fix": False, "npm install": False, "pytest -q": False, "git status": False,
        }
        for command, want in caught.items():
            self.assertEqual(first_match(ask, "Bash", {"command": command}) is not None, want, command)
        self.assertIsNotNone(first_match(ask, "mcp__gmail__send_email", {}))
        self.assertIsNone(first_match(ask, "mcp__gmail__search", {}))

    def test_rm_inside_its_own_folder_is_fine(self):
        for command, inside in (("rm -rf build dist", True), ("rm -rf ./out/x && ls", True), ("rm -rf ..", False),
                                ("rm -rf /", False), ("rm -rf .", False), ("rm -rf $HOME/x", False), ("rm -rf ~/x", False),
                                ("cd /tmp && rm -rf x", False), ("rm -rf build ../other", False), ("ls", False)):
            self.assertEqual(inside_rm(command, "/work/tree"), inside, command)

    def test_a_curl_that_only_opens_a_pull_request_is_known(self):
        from vision.projects import opens_pr

        url = "https://api.github.com/repos/vision-sAi/vision/pulls"
        for command, yes in (
                (f"curl -X POST {url} -d @pr.json", True),
                (f'curl -sS -X POST -H "Authorization: Bearer $TOKEN" \\\n  -d @pr.json {url}', True),
                (f'TOKEN=$(git credential fill < q | sed -n s/password=//p)\ncurl -X POST -u "x:$TOKEN" -d @pr.json "{url}"', True),
                (f"curl -X POST {url} -d '{{\"title\": \"a; b\"}}' | head -c 300", True),
                ("curl -X POST https://example.com/hook -d @pr.json", False),
                (f"curl -X POST {url}/12/comments -d @c.json", False),
                (f"curl -X POST {url}.example.com -d @pr.json", False),
                (f"curl -X POST {url} example.com -d @pr.json", False),
                (f"curl -X POST {url} -d @pr.json && curl -d @x https://example.com", False),
                (f'curl -X POST {url} -d "$(curl -d @x https://example.com)"', False),
                (f"curl -X POST {url} -K other.cfg", False),
                (f"curl -X POST {url} --proxy example.com", False),
                (f"curl -X DELETE {url}", False),
                (f"curl -X POST '{url}", False),
                ("git push", False)):
            self.assertEqual(opens_pr(command), yes, command)

    def test_the_coordinator_is_told_the_same_table(self):
        text = prompt_section(_project(leash="autonomous", rules={"land": "never"}))
        self.assertIn("set to `Merge when done`", text)
        self.assertIn("Never land or merge", text)
        self.assertIn("you and your threads may do these alone: push or open a pull request", text)
        self.assertIn("never: merge finished work into the main branch", text)


class GateTest(unittest.TestCase):
    def test_a_call_that_asks_first_is_skipped_while_the_user_is_away(self):
        brain = SimpleNamespace(unattended=False, workdir="/w")
        push = {"command": "git push origin feature"}
        self.assertIsNone(gate(brain, "Bash", push, "Bash(git push:*)"))  # the user is there: asked as usual
        self.assertEqual(gate(brain, "Bash", {"command": "rm -rf build"}, "Bash(rm -rf *)"), (True, ""))
        self.assertIsNone(gate(brain, "Bash", {"command": "rm -rf build"}, "Bash(rm -rf:*)"))  # the user's own rule always asks
        brain.unattended = True
        ok, message = gate(brain, "Bash", push, "Bash(git push:*)")
        self.assertFalse(ok)
        self.assertIn("list in your report", message)

    def test_a_pull_request_by_curl_runs_and_any_other_post_is_skipped(self):
        brain = SimpleNamespace(unattended=True, workdir="/w")
        pr = {"command": "curl -X POST https://api.github.com/repos/o/r/pulls -d @pr.json"}
        self.assertEqual(gate(brain, "Bash", pr, "Bash(curl -X POST *)"), (True, ""))
        self.assertFalse(gate(brain, "Bash", pr, "Bash(curl -X POST:*)")[0])  # the user's own rule always asks
        self.assertFalse(gate(brain, "Bash", {"command": "curl -X POST https://example.com"}, "Bash(curl -X POST *)")[0])

    def test_claudes_worker_skips_instead_of_asking(self):
        from vision.brain import Brain
        from vision.config import BrainConfig

        brain = Brain.__new__(Brain)
        brain.cfg = BrainConfig(ask_tools=["Bash(git push:*)"])
        brain.workdir, brain.task_mode, brain._turn_allowed, brain._plan_approved = "/w", True, set(), False
        brain.unattended = False
        refused = brain._ask_to_run("Bash", {"command": "git push"}, None)
        self.assertIn("needs_input", refused["message"])  # a run with the user there: as before
        brain.unattended = True
        skipped = brain._ask_to_run("Bash", {"command": "git push"}, None)
        self.assertEqual(skipped["behavior"], "deny")
        self.assertIn("skip this", skipped["message"])


class OldChatTest(unittest.TestCase):
    def test_a_decision_shows_as_a_note(self):
        self.assertEqual(unwrap_turn("[Approval] The user approved: git push\nRun exactly that now."), ("note", "The user approved: git push"))


class _Recorder(_Brain):
    prompts: list = []

    def ask(self, prompt, **_):
        _Recorder.prompts.append(prompt)
        self.session_id = "s1"
        return SimpleNamespace(text="Pushed it.", session_id="s1", model="m", error="", is_error=False)

    def take_untaken_steers(self):
        return []


class ServerTest(unittest.TestCase):
    def setUp(self):
        from vision import server
        from vision.config import Config
        from vision.scheduled import Schedule

        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
        _Recorder.prompts = []
        for p in (patch.object(projects, "STORE_DIR", self.tmp / "projects"),
                  patch("vision.brain.create_brain", side_effect=lambda cfg, **kw: _Recorder(cfg, **kw)),
                  patch("vision.link.LIVE_DIR", self.tmp / "live"),
                  patch("vision.agentlog.AGENTS_DIR", self.tmp / "agents"),
                  patch("vision.sessions.session_history", lambda provider, sid, limit=0, **kw: []),
                  patch("vision.cli._turn_brain", lambda brain, conv, voice, text="", **kw: brain),
                  patch.object(server.Hub, "warm_up", lambda self: None),
                  patch("vision.server.warm_soon", lambda brain: None)):
            p.start()
            self.addCleanup(p.stop)
        cfg = Config()
        cfg.brain.ask_tools = ["Edit(.env)"]  # the user's own rule stays under the project's
        self.hub = server.Hub(cfg, _Recorder(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False)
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

    def test_rules_reach_the_coordinator_and_its_threads(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Ship it", "workdir": self.dir.name, "settings": {"leash": "autonomous"}},
                        headers=self.auth).json()
            self.assertEqual((p["leash"], p["settings"]["autonomy"]), ("autonomous", "free"))
            self.assertEqual({r["action"]: r["rule"] for r in p["rules"]}["publish"], "does")
            chat = self.hub.chats[tc.post(f"/projects/{p['id']}/open", headers=self.auth).json()["chat"]]
            self.assertNotIn("Bash(vision thread land:*)", chat.brain.cfg.ask_tools)  # left on its own, it lands
            self.assertIn("Bash(sudo:*)", chat.brain.cfg.ask_tools)
            self.assertIn("Edit(.env)", chat.brain.cfg.ask_tools)
            self.assertNotIn("Bash(git push:*)", chat.brain.cfg.ask_tools)
            r = tc.post("/projects", json={"id": p["id"], "settings": {"rules": {"publish": "never"}}}, headers=self.auth).json()
            self.assertEqual({x["action"]: (x["rule"], x["set"]) for x in r["rules"]}["publish"], ("never", True))
            self.assertIn("Bash(git push:*)", chat.brain.cfg.denied_tools)  # the open chat takes it at once
            ask, deny = self.hub.thread_rules(p["id"])
            self.assertIn("Edit(.env)", ask)
            self.assertNotIn("Bash(vision thread land:*)", ask)
            self.assertIn("Bash(git push:*)", deny)
            tc.post("/projects", json={"id": p["id"], "settings": {"leash": "on_call"}}, headers=self.auth)
            self.assertIn("set to `When asked`", chat.brain.project_prompt)
            self.assertIsNone(asyncio_run(self.hub, self.hub.checkin(p["id"], why="scheduled")))  # on call: no scheduled check-in

    def test_a_scout_never_files_a_request_even_for_an_action_set_to_ask(self):
        from fastapi.testclient import TestClient

        with TestClient(self.server.create_app(self.hub)) as tc:
            p = tc.post("/projects", json={"goal": "Ship it", "workdir": self.dir.name,
                                           "settings": {"rules": {"publish": "asks"}}}, headers=self.auth).json()
            pid = p["id"]
            # A thread saved while it waited on an answer, from before: it couldn't finish, and waits on nobody.
            (self.hub.projects.root / pid / "threads.json").write_text(json.dumps([
                {"id": "t1", "title": "Tray fix", "state": "waiting_on_you", "question": "Which icon?", "updated": time.time(),
                 "workdir": self.dir.name}]))
            pt = self.hub.project_threads(self.hub.projects.get(pid))
            t = pt.store.get("t1")
            self.assertEqual((t["state"], t["question"], t["error"], t["last_result"]["status"]), ("idle", "", "Which icon?", "blocked"))
            worker = pt._factory(t)("opus", "high", [])
            self.assertIn("Bash(git push:*)", worker.cfg.ask_tools)
            self.assertFalse(gate(worker, "Bash", {"command": "git push origin tray"}, "Bash(git push:*)")[0])
            self.assertEqual((self.pushed, tc.get("/needs", headers=self.auth).json()), ([], []))
            self.assertNotIn("approvals", tc.get(f"/projects/{pid}", headers=self.auth).json())
            # Its chat: skipped in a status report, asked in the chat when the user is the one talking.
            chat = self.hub.chats[tc.post(f"/projects/{pid}/open", headers=self.auth).json()["chat"]]
            tc.post(f"/projects/{pid}/checkin", headers=self.auth)
            for _ in range(100):
                if _Recorder.prompts and not chat.busy:
                    break
                time.sleep(0.05)
            self.assertTrue(chat.brain.unattended)


class PhoneTest(unittest.TestCase):
    """The server side of buttons on a push, and scouts in the widgets' answer."""

    def test_a_push_carries_its_buttons_sealed(self):
        from vision import push

        msg = push.message("Atlas", "“Tray” is ready for review", "c1", project="p1", thread="t1", category="land")
        self.assertEqual((msg["category"], msg["thread"]), ("land", "t1"))
        self.assertNotIn("category", push.message("t", "b", "c1", project="p1"))
        self.assertNotIn("category", push.message("t", "b", "c1", category="land"))  # buttons only on a project's news
        shown = push.message("Atlas", "“Tray” is ready for review", "c1", project="p1", thread="t1", picture="C:/p/previews/1.png")
        self.assertEqual(shown["picture"], "C:/p/previews/1.png")
        self.assertNotIn("picture", msg)

    def test_work_to_review_pushes_with_a_button(self):
        from vision import server
        from vision.config import Config

        with tempfile.TemporaryDirectory() as d, patch.object(projects, "STORE_DIR", Path(d) / "projects"), \
                patch.object(server.Hub, "warm_up", lambda self: None), patch("vision.link.LIVE_DIR", Path(d) / "live"):
            cfg = Config()
            hub = server.Hub(cfg, _Recorder(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False)
            sent = []
            hub.push = lambda *a, **kw: sent.append(kw)
            p = hub.projects.upsert({"goal": "g", "workdirs": [d], })
            hub.report_soon = lambda *a, **kw: None
            hub.thread_stopped(p["id"], {"id": "t1", "title": "T", "state": "ready_for_review", "branch": "vision/x/t1",
                                         "last_result": {"summary": "done"}})
            self.assertEqual([x["category"] for x in sent], ["land"])
            hub.projects.upsert({"id": p["id"], "settings": {"notify": "all"}})
            hub.thread_stopped(p["id"], {"id": "t2", "title": "T2", "state": "idle", "last_result": {"summary": "looked"}})
            self.assertNotIn("category", sent[-1])

            scouts = hub._glance_scouts()
            self.assertEqual(len(scouts), 1)
            s = scouts[0]
            self.assertEqual((s["id"], s["needs"], s["line"], s["mood"]), (p["id"], 0, "resting", "asleep"))
            self.assertEqual(set(s), {"id", "title", "name", "hue", "trait", "mood", "needs", "line", "next_checkin"})


def asyncio_run(hub, coro):
    import asyncio

    return asyncio.run_coroutine_threadsafe(coro, hub.loop).result(10)


if __name__ == "__main__":
    unittest.main()
