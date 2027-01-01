"""A chat's agents (vision/crew.py): started from the chat's shell, at work on their own, waiting out a usage limit,
back over a restart, and their report as a turn in the chat; what the apps and `vision agent` ask of them."""

from __future__ import annotations

import asyncio
import atexit
import functools
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_carry import _Brain, _Chats
from test_runs import ASKS, DONE, LOOKED, FakeWorker, wait_for
from typer.testing import CliRunner

from vision import crew as crews
from vision import carry, goal, runs, scheduled
from vision.brain import Turn
from vision.config import BrainConfig, Config
from vision.crew import Crew, SameLogin, agent_view, report_message, state_of
from vision.persona import system_prompt
from vision.projects import unwrap_turn, users_own

SPENT = "You've hit your 5-hour limit · resets 6:20pm"


class _Spent(FakeWorker):
    """A worker whose plan runs out: at the door, or once it has got somewhere (`wrote` tokens)."""

    def __init__(self, *script, wrote=0, context=0):
        super().__init__(*script)
        self.wrote, self.fresh, self.context = wrote, True, (context, 200_000)

    def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
        if not self.fresh:
            return super().ask(prompt, on_question, on_tool)
        self.fresh = False
        self.prompts.append(json.loads(prompt))
        self.session_id = self.session if self.wrote else None
        if self.wrote < 0 and on_tool:  # it had got somewhere, though the error came without its tokens
            on_tool(SimpleNamespace(name="Bash", detail="pytest -q"))
        return Turn(is_error=True, error=SPENT, session_id=self.session_id, usage={"output_tokens": self.wrote} if self.wrote > 0 else None)


def git(folder, *args):
    out = runs._git("-c", "user.name=t", "-c", "user.email=t@t", *args, cwd=str(folder))
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


@functools.cache
def _a_repo() -> Path:
    """One repository every test copies: making one takes six runs of git, which are slow to start on Windows."""
    made = tempfile.TemporaryDirectory(prefix="vision-repo-", ignore_cleanup_errors=True)
    atexit.register(made.cleanup)
    folder = Path(made.name) / "repo"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main", "--template=")
    git(folder, "config", "user.name", "t")
    git(folder, "config", "user.email", "t@t")
    (folder / "a.txt").write_text("one\n", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "first")
    return folder


def make_repo(folder: Path) -> Path:
    shutil.copytree(_a_repo(), folder, dirs_exist_ok=True)
    return folder


def at_work(w, workdir):
    """A worker that commits what it says it changed, when it has a copy to itself."""
    ask = w.ask

    def go(*a, **k):
        turn = ask(*a, **k)
        if (turn.data or {}).get("changes") and "trees" in Path(workdir).parts:
            with open(Path(workdir) / "work.txt", "a", encoding="utf-8") as f:
                f.write("done\n")
            git(workdir, "add", "work.txt"), git(workdir, "commit", "-qm", "its work")
        return turn
    w.ask = go
    return w


class _Agents(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(os.path.realpath(self.dir.name))  # (Windows can give it by its short name)
        self.work = make_repo(self.tmp / "work")
        self.workers, self.built, self.changes, self.stops, self.halts = [], [], [], [], []
        for p in (patch.object(crews, "make_worker", self._make), patch.object(crews, "CREW_DIR", self.tmp / "crews"),
                  patch.object(runs, "WORKTREE_DIR", self.tmp / "trees"), patch.object(crews, "DISK_LEFT", 0),
                  patch("vision.failover.back_at", lambda brain, error="", now=None: time.time() + self.back if self.back else 0),
                  patch("vision.accounts.resolve", lambda provider, account: account or "main")):
            p.start()
            self.addCleanup(p.stop)
        self.back = 0.0  # seconds from a limit to its reset (0: nobody says)
        self.addCleanup(self._join)
        self.base = BrainConfig(model="opus", effort="medium", workdir=str(self.work))

    @staticmethod
    def _join():
        """Until what Vision does in the background is done: Windows deletes no folder that a git is still running in."""
        for _ in range(3):  # (one can start another)
            for t in threading.enumerate():
                if t.name.startswith(("thread-", "crew-", "conductor-")) and t is not threading.current_thread():
                    t.join(5)

    def _make(self, cfg, workdir, model, effort, denied, note=""):
        w = at_work(self.workers.pop(0) if self.workers else FakeWorker(), workdir)
        self.built.append(SimpleNamespace(cfg=cfg, workdir=workdir, model=model, denied=list(denied or []), note=note, worker=w))
        return w

    def crew(self, cid="c1", limits=None) -> Crew:
        c = Crew(Config(), cid, workdir=str(self.work), base=lambda: self.base, on_change=self.changes.append, on_stop=self.stops.append,
                 limits=limits, title=lambda: "Fix the build")
        c.on_halt = self.halts.append
        return c

    def done(self, crew, tid, state=None):
        wait_for(lambda: crew.find(tid)["state"] != "working" and tid not in crew._live, 20)
        t = crew.find(tid)
        if state:
            self.assertEqual(state_of(t), state, t)
        return t


class _Cut(FakeWorker):
    """Its process goes mid-task."""

    def __init__(self):
        super().__init__()
        self.gone = threading.Event()

    def ask(self, prompt, on_question=None, on_tool=None, on_text=None):
        self.on_session(self.session)
        self.gone.set()
        return Turn(is_error=True, cut=True, error="Claude Code ended before its reply was over (exit code 1)", session_id=self.session)


class WorkTests(_Agents):
    def test_one_that_edits_gets_a_copy_and_its_branch_is_merged_back(self):
        c = self.crew()
        t = c.start("Fix the login\nit fails", title="Fix login", home=str(self.work))
        self.assertTrue(t["branch"].startswith("vision/agents/fix-login-"), t["branch"])
        t = self.done(c, t["id"], "review")
        b = self.built[0]
        self.assertEqual((Path(b.workdir), b.cfg.mode), (Path(t["worktree"]), "auto"))
        for said in ("the agent \"Fix login\"", "chat “Fix the build”", f"on the branch {t['branch']}", "Never push", "never return needs_input"):
            self.assertIn(said, b.note)
        self.assertNotIn("PROJECT", b.note)
        self.assertTrue(any("git push" in d for d in b.denied), b.denied)
        self.assertEqual((b.worker.unattended, b.worker.agent_ref), (True, t["id"]))
        (Path(t["worktree"]) / "b.txt").write_text("two\n", encoding="utf-8")
        git(t["worktree"], "add", "-A")
        git(t["worktree"], "commit", "-qm", "second")
        merged = c.land(t["id"], pulls=False)
        self.assertEqual((merged["state"], bool(merged["landed"]), merged["worktree"]), ("resolved", True, ""))
        self.assertTrue((self.work / "b.txt").exists())
        self.assertFalse(Path(t["worktree"]).exists())
        self.assertEqual((agent_view(merged)["state"], agent_view(merged)["merged"]), ("finished", True))

    def commit(self, t, name="b.txt", text="two\n", said="second"):
        (Path(t["worktree"]) / name).write_text(text, encoding="utf-8")
        git(t["worktree"], "add", "-A"), git(t["worktree"], "commit", "-qm", said)

    def test_names_that_arent_english(self):
        self.work = make_repo(self.tmp / "Größe работа")
        c = self.crew()
        t = self.done(c, c.start("Größe ändern", title="Größe ändern", home=str(self.work))["id"], "review")
        self.commit(t, "Übersicht.txt", said="Исправил вход")
        self.assertEqual([f["path"] for f in runs.branch_diff(str(self.work), t["branch"])["files"]], ["work.txt", "Übersicht.txt"])
        self.assertEqual(runs.branch_commits(str(self.work), t["branch"]), ["Исправил вход", "its work"])
        c.land(t["id"], pulls=False)
        self.assertTrue((self.work / "Übersicht.txt").exists())

    def test_a_new_file_it_never_committed_isnt_left_behind(self):
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        self.commit(t)
        (Path(t["worktree"]) / "new").mkdir()
        (Path(t["worktree"]) / "new" / "c.txt").write_text("three\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "new files it never committed.*c.txt"):
            c.land(t["id"], pulls=False)
        self.assertFalse((self.work / "b.txt").exists())
        gone = c.resolve(t["id"])  # put away instead: all of it is on its branch
        self.assertEqual((gone["branch"], gone["worktree"], Path(t["worktree"]).exists()), (t["branch"], "", False))
        self.assertEqual(git(self.work, "log", "--format=%s", f"main..{t['branch']}").splitlines(), ["Unfinished work of x", "second", "its work"])
        self.assertEqual(git(self.work, "show", f"{t['branch']}:new/c.txt"), "three")

    def test_the_files_it_made_for_the_user_come_out_of_its_copy(self):
        (self.work / ".gitignore").write_text("out/\n", encoding="utf-8")
        git(self.work, "add", "-A"), git(self.work, "commit", "-qm", "ignore")
        (self.work / "out").mkdir()
        (self.work / "out" / "report.pdf").write_text("the user's own", encoding="utf-8")
        c = self.crew()
        for put_away in (False, True):
            t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
            made = Path(t["worktree"]) / "out" / "report.pdf"
            made.parent.mkdir()
            made.write_text("made", encoding="utf-8")
            c.store.update(t["id"], last_result={**DONE, "artifacts": [f"{made} — the report", "out/none.pdf"]})
            self.commit(t, f"{put_away}.txt")
            over = c.resolve(t["id"]) if put_away else c.land(t["id"], pulls=False)
            there = self.work / "out" / f"report-{3 if put_away else 2}.pdf"
            self.assertEqual(there.read_text(encoding="utf-8"), "made")
            self.assertEqual(over["last_result"]["artifacts"], [f"{there} — the report", "out/none.pdf"])
            self.assertIn(str(there), over["note"])
            self.assertFalse(Path(t["worktree"]).exists())
        self.assertEqual((self.work / "out" / "report.pdf").read_text(encoding="utf-8"), "the user's own")

    def test_a_merged_one_told_more_goes_on_as_it_was(self):
        self.base.account = "max"
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work), model="sonnet", effort="low")["id"], "review")
        self.commit(t)
        c.land(t["id"], pulls=False)
        self.assertTrue(c.land(t["id"], pulls=False)["landed"])  # asked for twice, by the user and the chat: once is enough
        self.base.account = "pro"
        again = c.tell(t["id"], "and the docs")
        self.assertNotEqual((again["id"], again["branch"]), (t["id"], t["branch"]))
        self.assertEqual([again[k] for k in ("model", "effort", "own", "account")], ["sonnet", "low", True, "max"])
        self.done(c, again["id"], "review")
        self.assertTrue(agent_view(c.find(t["id"]))["gone"])

    def test_a_file_from_an_earlier_go(self):
        (self.work / ".gitignore").write_text("out/\n", encoding="utf-8")
        git(self.work, "add", "-A"), git(self.work, "commit", "-qm", "ignore")
        w = FakeWorker({**LOOKED, "artifacts": ["out/report.pdf"]}, {**LOOKED, "status": "failed", "summary": "No network."})
        ask = w.ask

        def makes(*a, **k):
            made = Path(self.built[-1].workdir) / "out" / "report.pdf"
            made.parent.mkdir(exist_ok=True)
            made.write_text("made", encoding="utf-8")
            return ask(*a, **k)
        w.ask, self.workers = makes, [w]
        c = self.crew()
        t = self.done(c, c.start("a report", home=str(self.work))["id"], "review")  # no commit, but there is something to bring in
        c.tell(t["id"], "fix the typo")
        t = self.done(c, t["id"], "failed")
        self.assertTrue(agent_view(t)["to_merge"])
        over = c.land(t["id"], pulls=False)
        self.assertEqual((self.work / "out" / "report.pdf").read_text(encoding="utf-8"), "made")
        self.assertIn(str(self.work / "out" / "report.pdf"), over["note"])
        self.assertEqual((over["state"], Path(t["worktree"]).exists(), git(self.work, "branch", "--list", "vision/agents/*")), ("resolved", False, ""))

    def test_a_file_it_named_twice_and_one_in_a_repository_of_its_own(self):
        (self.work / ".gitignore").write_text("out/\ndist/\nvendor/\n", encoding="utf-8")
        git(self.work, "add", "-A"), git(self.work, "commit", "-qm", "ignore")
        for old in ("out/r.pdf", "dist/app.exe"):  # the user has older ones
            (self.work / old).parent.mkdir()
            (self.work / old).write_text("old", encoding="utf-8")
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        tree = Path(t["worktree"])
        make_repo(tree / "vendor" / "tool")
        for new in ("out/r.pdf", "dist/app.exe", "vendor/tool/tool.exe"):
            (tree / new).parent.mkdir(exist_ok=True)
            (tree / new).write_text("new", encoding="utf-8")
        named = [f"{tree / 'out' / 'r.pdf'} — with the typo fixed", "dist/app.exe", "dist — the build", "vendor/tool/tool.exe"]
        c.store.update(t["id"], made=["out/r.pdf"], last_result={**DONE, "artifacts": named})
        over = c.land(t["id"], pulls=False)
        self.assertEqual(over["last_result"]["artifacts"], [f"{self.work / 'out' / 'r-2.pdf'} — with the typo fixed", str(self.work / "dist-2" / "app.exe"),
                                                            f"{self.work / 'dist-2'} — the build", str(self.work / "vendor" / "tool" / "tool.exe")])
        for item in over["last_result"]["artifacts"][:2] + over["last_result"]["artifacts"][3:]:
            self.assertEqual(Path(item.split(" — ")[0]).read_text(encoding="utf-8"), "new")
        self.assertEqual((self.work / "out" / "r.pdf").read_text(encoding="utf-8"), "old")

    def test_its_commits_on_a_branch_of_another_name_too(self):
        self.workers = [w := FakeWorker()]
        ask = w.ask
        w.ask = lambda *a, **k: (ask(*a, **k), self.commit({"worktree": self.built[-1].workdir}), git(self.built[-1].workdir, "branch", "fix/login"))[0]
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        self.assertIn(t["branch"], report_message([t], 1, []))
        c.land(t["id"], pulls=False)
        self.assertTrue((self.work / "b.txt").exists())
        hold = threading.Event()
        self.workers = [FakeWorker(hold, LOOKED)]
        t = c.start("look", home=str(self.work))
        git(self.work, "checkout", "-qb", "older", "HEAD~1")  # what the folder lacks now isn't the agent's work
        hold.set()
        self.done(c, t["id"], "finished")

    def test_a_stop_that_comes_too_late(self):
        w = FakeWorker(LOOKED)
        ask, self.workers = w.ask, [w]
        w.ask = lambda *a, **k: (ask(*a, **k), c.stop(t["id"]))[0]  # its result is in, but its process was still there
        c = self.crew()
        ready, start = threading.Event(), w.ask
        w.ask = lambda *a, **k: (ready.wait(5), start(*a, **k))[1]
        t = c.start("Look", edits=False)
        ready.set()
        t = self.done(c, t["id"], "finished")
        self.assertEqual((t["error"], len(self.stops), len(self.halts)), ("", 1, 0))

    def test_a_folder_it_made_with_a_tracked_file_in_it(self):
        (self.work / "dist").mkdir()
        (self.work / "dist" / "keep").write_text("", encoding="utf-8")
        (self.work / ".gitignore").write_text("*.exe\n", encoding="utf-8")
        git(self.work, "add", "-A"), git(self.work, "commit", "-qm", "dist")
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        dist = Path(t["worktree"]) / "dist"
        (dist / "app.exe").write_text("app", encoding="utf-8")
        (dist / "shot.png").write_text("png", encoding="utf-8")
        (Path(t["worktree"]) / "distant.txt").write_text("x", encoding="utf-8")
        c.store.update(t["id"], last_result={**DONE, "artifacts": [f"{dist} — the build"]})
        with self.assertRaisesRegex(ValueError, r"never committed \(distant.txt\)"):
            c.land(t["id"], pulls=False)
        (Path(t["worktree"]) / "distant.txt").unlink()
        over = c.land(t["id"], pulls=False)
        self.assertEqual(sorted(p.name for p in (self.work / "dist").iterdir()), ["app.exe", "keep", "shot.png"])
        self.assertEqual((over["last_result"]["artifacts"], Path(t["worktree"]).exists()), ([f"{self.work / 'dist'} — the build"], False))

    def test_nothing_to_merge(self):
        self.workers = [FakeWorker({**LOOKED, "changes": []})]
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "finished")
        self.assertFalse(agent_view(t)["to_merge"])
        with self.assertRaisesRegex(ValueError, "not merged: .*nothing that isn't on main already"):
            c.land(t["id"], pulls=False)
        t = self.done(c, c.start("y", home=str(self.work))["id"], "review")
        git(self.work, "merge", "-q", t["branch"])  # by hand
        self.assertEqual(agent_view(c.land(t["id"], pulls=False))["merged"], True)
        self.assertFalse(Path(t["worktree"]).exists())

    def test_why_it_couldnt_be_merged(self):
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        (self.work / "work.txt").write_text("mine", encoding="utf-8")  # the user's own, which git doesn't know
        with self.assertRaisesRegex(ValueError, "new files in the folder that aren't committed are in its way: work.txt"):
            c.land(t["id"], pulls=False)
        t = c.find(t["id"])
        self.assertEqual((t["note"][:10], (self.work / "work.txt").read_text(encoding="utf-8")), ("not merged", "mine"))
        self.assertEqual(c.tell(t["id"], "call it something else")["note"], "")  # not in its next report
        self.done(c, t["id"], "review")
        hold = threading.Event()
        self.workers = [FakeWorker(hold, DONE)]
        (self.work / "a.txt").write_text("changed", encoding="utf-8")
        t = c.start("y", home=str(self.work))
        with self.assertRaisesRegex(ValueError, "still working"):
            c.land(t["id"], pulls=False)
        self.assertIn("uncommitted change", c.find(t["id"])["note"])
        hold.set()
        self.done(c, t["id"], "review")

    @unittest.skipUnless(os.name == "nt", "a folder in use can be removed elsewhere")
    def test_a_process_left_standing_in_its_copy(self):
        import subprocess
        import sys

        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        left = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], cwd=t["worktree"], stdin=subprocess.PIPE)
        self.addCleanup(lambda: (left.stdin.close(), left.wait(10)))
        gone = c.resolve(t["id"])
        self.assertEqual((gone["worktree"], gone["branch"]), ("", t["branch"]))
        self.assertIn(f"its work is on the branch {t['branch']}", gone["note"])
        self.assertTrue(c.land(t["id"], pulls=False)["landed"])

    def test_a_stop_while_its_process_is_only_starting(self):
        class Slow(FakeWorker):
            up = False

            def cancel(self):
                if self.up:  # nothing to stop before
                    super().cancel()

            def ask(self, *a, **k):
                up.wait(5)
                self.up = True
                return super().ask(*a, **k)
        up, hold = threading.Event(), threading.Event()
        self.workers = [Slow(hold, DONE)]
        c = self.crew()
        t = c.start("Look", edits=False)
        wait_for(lambda: c.find(t["id"])["run_id"] and c.supervisor.runs[c.find(t["id"])["run_id"]].state == "running", 20)
        c.stop(t["id"])
        up.set()
        wait_for(lambda: self.built[0].worker.cancelled.is_set())
        hold.set()
        self.assertEqual(self.done(c, t["id"], "stopped")["error"], "stopped by hand")
        self.assertEqual(len(self.halts), 1)

    def test_put_away_by_the_chat_while_it_works(self):
        hold = threading.Event()
        self.workers = [FakeWorker(hold, DONE)]
        c = self.crew()
        t = c.start("Look", edits=False)
        wait_for(lambda: c.find(t["id"])["tools"], 20)
        threading.Timer(0.3, hold.set).start()
        keep = c._keep
        with patch.object(c, "_keep", lambda *a: (time.sleep(0.5), keep(*a))):  # a slow computer
            c.resolve(t["id"], "coordinator")
            self._join()
        self.assertEqual([h["error"] for h in self.halts], ["stopped by the chat"])
        self.assertEqual((c.find(t["id"])["state"], c.view(0)), ("resolved", []))  # it doesn't come back

    def test_put_away_when_its_worker_takes_too_long_to_go(self):
        hold = threading.Event()
        self.workers = [FakeWorker(hold, DONE)]
        c = self.crew()
        t = c.start("Look", edits=False)
        wait_for(lambda: c.find(t["id"])["tools"], 20)
        keep, reading = c._keep, threading.Event()
        with patch.object(c, "_keep", lambda *a: (reading.set(), time.sleep(0.5), keep(*a))), patch.object(c, "_wait_for", lambda *_a: reading.wait(5)):
            hold.set()
            c.resolve(t["id"])
            self._join()
        self.assertEqual((c.find(t["id"])["state"], c.view(0)), ("resolved", []))

    def test_where_a_merge_would_belong_to_no_branch(self):
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        self.commit(t)
        git(self.work, "checkout", "-q", "--detach")
        with self.assertRaisesRegex(ValueError, "isn't on a branch"):
            c.land(t["id"], pulls=False)
        git(self.work, "checkout", "-q", "main")
        c.land(t["id"], pulls=False)

    def test_its_copy_is_of_the_last_commit(self):
        (self.work / "a.txt").write_text("changed\n", encoding="utf-8")
        (self.work / "new").mkdir()
        (self.work / "new" / "b.txt").write_text("x", encoding="utf-8")
        c = self.crew()
        t = c.start("x", home=str(self.work))
        self.assertIn("2 uncommitted changes in the folder are not in it", t["note"])
        self.done(c, t["id"])
        self.assertIn("aren't committed yet", self.built[0].note)
        t = c.start("y", home=str(self.work / "new"))  # a folder that isn't in it at all
        self.assertEqual((t["branch"], Path(t["workdir"])), ("", self.work / "new"))
        self.assertIn("isn't in the repository's last commit", t["note"])
        self.done(c, t["id"])
        self.assertEqual(git(self.work, "branch", "--list", "vision/agents/y*"), "")

    def test_one_that_failed_with_work_on_its_branch(self):
        c = self.crew()
        self.workers = [FakeWorker({**DONE, "status": "failed", "summary": "No network."})]
        t = self.done(c, c.start("x", home=str(self.work))["id"], "failed")
        row, = c.view(time.time() + 1)  # it stays in sight: there is something to merge
        self.assertEqual((row["state"], row["to_merge"]), ("failed", True))
        self.assertIn(t["branch"], report_message([t], 1, []))
        self.assertIn(f"with work on {t['branch']}", crews.line_of(row))
        over = agent_view(c.land(t["id"], pulls=False))
        self.assertTrue((self.work / "work.txt").exists())
        self.assertEqual((over["state"], over["merged"], over["to_merge"], over["error"]), ("finished", True, False, ""))  # not in red any more
        self.assertEqual(c.view(time.time() + 1), [])

    def test_the_chat_closes_while_a_copy_is_made(self):
        c = self.crew()
        place = c._place

        def slow(*a, **k):
            out = place(*a, **k)
            c.disband()
            return out
        with patch.object(c, "_place", slow), self.assertRaisesRegex(ValueError, "closed"):
            c.start("x", home=str(self.work))
        self._join()
        self.assertEqual((c.busy(), git(self.work, "branch", "--list", "vision/agents/*")), (0, ""))
        self.assertEqual(len(git(self.work, "worktree", "list").splitlines()), 1)
        with self.assertRaisesRegex(ValueError, "closed"):
            c.start("y", home=str(self.work))

    def test_what_goes_wrong_in_vision_itself_fails_it(self):
        c = self.crew()
        with patch.object(Crew, "_note", side_effect=RuntimeError("oh no")):
            t = self.done(c, c.start("Look", edits=False)["id"], "failed")
        self.assertIn("oh no", t["error"])
        self.assertEqual((c.busy(), len(self.stops)), (0, 1))

    def test_when_it_works_in_the_folder_itself(self):
        c = self.crew()
        plain = self.tmp / "plain"
        plain.mkdir()
        for made, said in ((dict(edits=False, home=str(self.work)), "only"), (dict(own=False, home=str(self.work)), "user's own folder"),
                           (dict(home=str(plain)), "user's own folder")):
            t = c.start("Look", **made)
            self.assertEqual((t["branch"], Path(t["workdir"])), ("", Path(made["home"])))
            self.done(c, t["id"], "finished")  # nothing of it waits for a merge
            self.assertIn(said if said != "only" else "not to change anything", self.built[-1].note)
        with patch.object(crews, "DISK_LEFT", 1 << 60):
            t = c.start("Look", home=str(self.work))
        self.assertEqual((t["branch"], t["note"]), ("", "works in the folder itself: the disk is nearly full"))

    def test_the_chats_model_doesnt_merge_what_went_to_github(self):
        c = self.crew()
        t = self.done(c, c.start("x", home=str(self.work))["id"], "review")
        git(self.work, "remote", "add", "origin", "https://github.com/a/b.git")
        git(self.work, "update-ref", f"refs/remotes/origin/{t['branch']}", "HEAD")
        with self.assertRaisesRegex(ValueError, "the user's to do"):
            c.land(t["id"], pulls=False)
        self.assertEqual(state_of(c.find(t["id"])), "review")

    def test_only_so_many_at_once(self):
        hold = [threading.Event() for _ in range(5)]
        self.workers = [FakeWorker(h, LOOKED) for h in hold]
        c = self.crew()
        ids = [c.start(f"job {n}", edits=False)["id"] for n in range(5)]
        wait_for(lambda: len(self.built) == crews.AT_ONCE)
        self.assertEqual([bool(c.find(i)["queued"]) for i in ids], [False] * 4 + [True])
        self.assertEqual(c.busy(), 5)
        for h in hold:
            h.set()
        for i in ids:
            self.done(c, i, "finished")

    def test_stopped_by_hand_and_told_to_go_on(self):
        hold = threading.Event()
        self.workers = [FakeWorker(hold, DONE)]
        c = self.crew()
        t = c.start("Look", edits=False)
        wait_for(lambda: self.built and self.built[0].worker.prompts and c.find(t["id"])["run_id"])
        wait_for(lambda: c.supervisor.runs[c.find(t["id"])["run_id"]].state == "running")
        c.stop(t["id"])
        hold.set()
        t = self.done(c, t["id"], "stopped")
        self.assertEqual((t["error"], self.stops, len(self.halts)), ("stopped by hand", [], 1))
        c.tell(t["id"], "and the docs")
        t = self.done(c, t["id"], "finished")
        self.assertEqual(self.built[0].worker.prompts[-1]["message"], "and the docs")
        self.assertEqual(len(self.stops), 1)

    def test_what_is_shown(self):
        c = self.crew()
        old = self.done(c, c.start("old", edits=False)["id"])
        merge = self.done(c, c.start("merge me", home=str(self.work))["id"])
        self.workers = [FakeWorker({**LOOKED, "status": "failed", "summary": "No network."})]
        bad = self.done(c, c.start("bad", edits=False)["id"], "failed")
        said = time.time()
        self.assertEqual([a["id"] for a in c.view(0)], [old["id"], merge["id"], bad["id"]])
        self.assertEqual([a["id"] for a in c.view(said + 1)], [merge["id"]])  # the user has spoken since: only what waits for them stays
        c.resolve(merge["id"])
        self.assertEqual(c.view(said + 1), [])
        self.assertTrue(agent_view(c.find(merge["id"]))["gone"])

    def test_closing_the_chat_keeps_only_work_that_is_nowhere_else(self):
        c = self.crew()
        self.workers = [FakeWorker(LOOKED)]  # the first commits nothing
        a, b = (self.done(c, c.start(n, home=str(self.work))["id"]) for n in ("a", "b"))
        (Path(b["worktree"]) / "b.txt").write_text("two\n", encoding="utf-8")
        git(b["worktree"], "add", "-A")
        git(b["worktree"], "commit", "-qm", "second")
        hold = threading.Event()
        self.workers = [FakeWorker(hold, DONE)]
        going = c.start("c", home=str(self.work))
        wait_for(lambda: len(self.built) == 3 and self.built[2].worker.prompts)
        threading.Timer(0.2, hold.set).start()
        self.assertEqual(c.disband(), [b["branch"]])
        self.assertFalse(Path(a["worktree"]).exists() or Path(going["worktree"]).exists())
        self.assertEqual(c.busy(), 0)


class LimitTests(_Agents):
    def test_it_waits_for_the_reset_and_goes_on_in_its_session(self):
        self.workers = [_Spent(DONE, wrote=500)]
        self.back = 1.2
        c = self.crew()
        t = c.start("Fix it", home=str(self.work))
        wait_for(lambda: c.find(t["id"]).get("retry_at"), 20)
        now = c.find(t["id"])
        self.assertEqual((now["state"], now["queued"], now["activity"], now["model"], now["session_id"]), ("working", True, "waiting for usage", "opus", "s1"))
        self.assertEqual(now["runs"][-1]["status"], "stopped_at_limit")
        self.assertEqual(self.stops, [])
        t = self.done(c, t["id"], "review")
        self.assertEqual(self.built[0].worker.prompts[-1], {"type": "vision_task_continue", "message": crews.SPENT_MESSAGE})
        self.assertEqual((len(self.built), len(self.stops)), (1, 1))

    def test_a_limit_that_doesnt_say_what_was_spent(self):
        self.workers = [_Spent(LOOKED, wrote=-1)]
        self.back = 0.5
        c = self.crew()
        t = self.done(c, c.start("Look", edits=False)["id"], "finished")
        self.assertEqual((len(self.built), self.built[0].worker.prompts[-1]["type"]), (1, "vision_task_continue"))

    def test_refused_at_the_door_it_starts_as_it_was_and_the_others_dont_try(self):
        self.workers = [_Spent()]
        self.back = 1.5
        limits = SameLogin()
        c = self.crew(limits=limits)
        a = c.start("first", edits=False)
        wait_for(lambda: c.find(a["id"]).get("retry_at"), 20)
        self.assertEqual(c.find(a["id"])["runs"], [])
        other = self.crew("c2", limits=limits)
        b = other.start("second", edits=False)
        wait_for(lambda: other.find(b["id"]).get("retry_at"), 20)
        self.assertEqual(len(self.built), 1)  # the spent plan isn't asked again
        self.done(c, a["id"], "finished"), self.done(other, b["id"], "finished")
        self.assertEqual([w.worker.prompts[-1]["type"] for w in self.built[1:]], ["vision_task"] * (len(self.built) - 1))

    def test_a_heavy_session_starts_afresh(self):
        self.workers = [_Spent(wrote=500, context=150_000)]
        self.back = 1
        c = self.crew()
        t = c.start("Fix it", home=str(self.work))
        t = self.done(c, t["id"], "review")
        self.assertEqual(len(self.built), 2)
        task = self.built[1].worker.prompts[0]
        self.assertEqual(task["type"], "vision_task")
        self.assertIn("its plan ran out of usage", json.dumps(task))

    def test_a_fresh_session_knows_what_was_asked_last(self):
        w = _Spent(wrote=500)
        w.fresh = False
        self.workers = [w, _Spent(DONE, wrote=500, context=150_000)]
        self.back = 0.4
        c = self.crew()
        t = self.done(c, c.start("Build the page", edits=False)["id"], "finished")
        w.fresh = True
        c.tell(t["id"], "Now add a dark mode")
        wait_for(lambda: c.find(t["id"]).get("retry_at") or len(w.prompts) > 2, 20)
        c.tell(t["id"], "and a switch for it")
        w.fresh, w.context = True, (150_000, 200_000)  # it runs out a second time, its session grown heavy
        self.done(c, t["id"], "finished")
        asked = json.dumps(self.built[1].worker.prompts[0])
        self.assertIn("Now add a dark mode", asked)
        self.assertIn("and a switch for it", asked)
        self.assertNotIn("Your plan's usage ran out while", asked)

    def test_a_limit_is_one_logins(self):
        limits, now = SameLogin(), time.time()
        mine, other = {"model": "opus", "account": "max"}, {"model": "opus", "account": "pro"}
        self.assertEqual((limits.back(mine), limits.spent(mine, SPENT, now + 500)), (0, now + 500))
        self.assertEqual((limits.back(mine), limits.back({**mine, "model": "sonnet"}), limits.back(other)), (now + 500, now + 500, 0))
        self.assertEqual(limits.back({"model": "gpt-6-astra", "account": "max"}), 0)
        self.assertAlmostEqual(limits.spent(other, SPENT, 0), now + crews.RETRY_S, delta=5)
        limits.clear(limits.whose(mine))
        self.assertEqual((limits.back(mine), bool(limits.back(other))), (0, True))
        limits.spent(mine, "You've hit your Opus limit · resets Jan 3", now + 500)  # that model's only
        self.assertEqual((limits.back(mine), limits.back({**mine, "model": "sonnet"})), (now + 500, 0))
        limits.clear(limits.whose(mine), "sonnet")
        self.assertEqual(limits.back(mine), now + 500)

    def test_it_stays_on_the_login_it_was_started_on(self):
        self.base.account = "max"
        c = self.crew()
        t = self.done(c, c.start("Look", edits=False)["id"], "finished")
        self.assertEqual((t["account"], self.built[0].cfg.account), ("max", "max"))
        self.base.account, self.base.model = "pro", "sonnet"  # the chat has moved
        again = self.crew()  # (over a restart, so on a worker of its own)
        again.tell(t["id"], "and the docs")
        self.done(again, t["id"], "finished")
        self.assertEqual((self.built[1].cfg.account, self.built[1].cfg.model), ("max", "opus"))
        self.assertEqual(self.done(again, again.start("New", edits=False)["id"])["account"], "pro")

    def test_usage_is_back_before_its_time(self):
        self.workers = [_Spent(LOOKED, wrote=500), FakeWorker(LOOKED)]
        self.back = 500
        limits = SameLogin()
        c = self.crew(limits=limits)
        a = c.start("a", edits=False)
        wait_for(lambda: c.find(a["id"]).get("retry_at"), 20)
        b = c.start("b", edits=False)  # not even tried
        wait_for(lambda: c.find(b["id"]).get("retry_at"), 20)
        c.go_on(("claude", "another"))
        self.assertTrue(c.find(a["id"])["retry_at"])
        c.tell(a["id"], "try now")  # the user says so
        limits.clear(("claude", "main"))
        c.go_on(("claude", "main"))
        self.done(c, a["id"], "finished"), self.done(c, b["id"], "finished")

    def test_its_timer_stood_still_while_the_computer_slept(self):
        self.workers = [_Spent(LOOKED, wrote=500)]
        self.back = 500
        c = self.crew()
        t = c.start("Look", edits=False)
        wait_for(lambda: c.find(t["id"]).get("retry_at") and t["id"] not in c._live, 20)
        self.assertFalse(c.overdue())
        c.limits.until.clear()
        c.store.update(t["id"], retry_at=time.time() - 60)
        self.assertTrue(c.overdue())
        c._wake()
        self.done(c, t["id"], "finished")

    def test_a_key_without_credit_has_no_window_to_wait_for(self):
        broke = FakeWorker()
        broke.ask = lambda *a, **k: Turn(is_error=True, error="You exceeded your current quota, please check your plan and billing details.")
        self.workers = [broke]
        c = self.crew()
        t = self.done(c, c.start("Look", edits=False)["id"], "failed")
        self.assertIn("billing details", t["error"])
        self.assertEqual(len(self.stops), 1)

    def test_over_a_restart(self):
        hold = threading.Event()
        self.workers = [FakeWorker(hold, DONE)]
        c = self.crew()
        t = c.start("Fix it", home=str(self.work))
        wait_for(lambda: c.find(t["id"])["tools"])
        c.suspend()
        hold.set()
        self._join()
        again = self.crew()
        self.assertEqual(again.busy(), 1)
        again.restore()
        self.done(again, t["id"], "review")
        self.assertEqual(self.built[-1].worker.resumed, "s1")

    def test_its_process_goes_together_with_vision(self):
        self.workers = [_Cut()]
        c = self.crew()
        t = c.start("Fix it", home=str(self.work))
        wait_for(lambda: self.built and self.built[0].worker.gone.is_set())
        c.suspend()  # Vision hears of the Ctrl-C a moment after the worker went
        self._join()
        self.assertEqual((c.find(t["id"])["state"], self.stops), ("working", []))
        again = self.crew()
        again.restore()
        self.done(again, t["id"], "review")
        self.assertEqual(self.built[-1].worker.resumed, "s1")

    def test_a_restart_that_looks_like_a_stop(self):
        w = _Cut()
        w.ask = lambda *a, **k: (w.on_session(w.session), w.gone.set(), Turn(is_error=True, cut=True, error="cancelled", session_id=w.session))[-1]
        self.workers = [w]
        c = self.crew()
        t = c.start("Fix it", home=str(self.work))
        wait_for(lambda: self.built and w.gone.is_set())
        c.suspend()
        self._join()
        self.assertEqual((c.find(t["id"])["state"], self.stops, self.halts), ("working", [], []))
        again = self.crew()
        again.restore()
        self.done(again, t["id"], "review")

    def test_its_process_goes_by_itself(self):
        self.workers = [_Cut()]
        c = self.crew()
        with patch.object(Crew, "STOPS_S", 0.1):
            t = c.start("Fix it", home=str(self.work))
            t = self.done(c, t["id"], "failed")
        self.assertIn("ended before its reply was over", t["error"])


class WordsTests(unittest.TestCase):
    def test_a_report(self):
        t = {"id": "ab12cd", "title": "Fix login", "state": "ready_for_review", "branch": "vision/agents/fix-ab12cd", "holds": True, "workdir": "/w", "last_result": DONE}
        text = report_message([t], 1, [])
        self.assertEqual(unwrap_turn(text), ("note", "Agent “Fix login” finished: Added the endpoint."))
        self.assertIn("vision agent --merge <id>", text)
        failed = {"id": "x", "title": "Look", "state": "idle", "error": "No network.", "last_result": None}
        text = report_message([t, failed], 1, ["Docs"])
        self.assertEqual(unwrap_turn(text)[1], "2 agents are back: “Fix login” finished · “Look” couldn't finish: No network.")
        self.assertIn("Still at work, and they report by themselves: Docs.", text)
        self.assertNotIn("--merge", report_message([failed], 1, []))
        self.assertIn("don't start or continue any agent now", report_message([t], crews.REPORTS + 1, []))
        self.assertNotIn("don't start or continue any agent now", report_message([t], crews.REPORTS + 1, [], goal=True))

    def test_how_one_ended(self):
        stopped = {"id": "x", "title": "Look", "state": "idle", "error": "stopped by hand", "last_result": {"summary": "cancelled", "status": "failed"}}
        self.assertEqual(crews.stop_line(stopped), ("“Look” was stopped by hand", False))
        self.assertEqual(unwrap_turn(report_message([stopped, stopped], 1, []))[1], "2 agents are back: “Look” was stopped by hand · “Look” was stopped by hand")
        merged = {**stopped, "state": "resolved", "landed": 5, "error": "No network."}  # by the user, before its chat heard of it
        self.assertEqual(crews.stop_line(merged), ("“Look” couldn't finish: No network.", True))

    def test_why_one_isnt_at_work(self):
        a = {"id": "x", "title": "Look", "state": "working", "queued": True, "activity": "waiting for usage", "model": "Opus 5.6", "branch": ""}
        self.assertIn("out of usage, goes on at ", crews.line_of({**a, "retry_at": time.time() + 5}))
        self.assertIn("waiting for one of the others to finish", crews.line_of({**a, "retry_at": time.time() - 5}))
        self.assertIn("reading", crews.line_of({**a, "queued": False, "retry_at": 0, "activity": "reading"}))

    def test_what_the_model_is_told(self):
        told = system_prompt(False, tools=["Bash"], crew=True, opened=["claude"])
        for said in ("`vision agent \"the task\"", "keep them informed", "of the same provider", "`codex`, `grok` are blocked"):
            self.assertIn(said, told)
        self.assertIn("the Codex subscription", system_prompt(False, tools=["Bash"], crew=True, opened=["codex"]))
        for kind in (dict(project="# A project"), dict(mode="plan"), dict(crew=False)):
            self.assertNotIn("vision agent", system_prompt(False, tools=["Bash"], **{"crew": True, **kind}))


class _Serve(_Chats):
    def setUp(self):
        super().setUp()
        self.work = make_repo(self.tmp / "work")
        self.workers, self.built = [], []
        s = self.stack
        for target, new in (("vision.crew.make_worker", self._make), ("vision.crew.CREW_DIR", self.tmp / "crews"), ("vision.runs.WORKTREE_DIR", self.tmp / "trees"),
                            ("vision.crew.DISK_LEFT", 0), ("vision.crew.Crews.SOON_S", 0.02), ("vision.crew.Crews.BATCH_S", 0.3), ("vision.crew.Crews.HEARD_S", 1.0)):
            s.enter_context(patch(target, new))
        s.callback(_Agents._join)

    def _make(self, cfg, workdir, model, effort, denied, note=""):
        w = at_work(self.workers.pop(0) if self.workers else FakeWorker(), workdir)
        self.built.append(w)
        return w

    def hub(self, **brain):
        hub = super().hub(workdir=str(self.work), **brain)
        hub.loop = asyncio.get_running_loop()
        return hub

    def chat(self, hub, *errors, says=""):
        chat = super().chat(hub, *errors, says=says)
        chat.brain.workdir = str(self.work)
        return chat

    async def back_in(self, chat, n=1):
        await self.until(lambda: len(chat.brain.asked) >= n and not chat.busy, "no report came")


class ChatTests(_Serve):
    """In `vision serve`: started, back in the chat, over a restart."""

    def test_one_under_review_that_went_on_after_it_was_closed_is_merged_as_before(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)  # made from an old scout: what its agents brought back was the user's to look at
            t = hub.crews.start(chat, {"task": "Fix the login", "title": "Fix login"})
            await self.back_in(chat)
            crew = hub.crews.of(chat)
            crew.store.update(t["id"], review=True)
            hub.crews.close(chat, t["id"])
            again = crew.tell(t["id"], "And the logout")
            await self.back_in(chat, 2)
            self.assertNotEqual(again["id"], t["id"])
            self.assertTrue(hub.crews.merge(chat, again["id"], by_chat=True)["landed"])
        self.run_async(go())

    def test_its_report_is_a_turn_once_the_chat_is_free(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            t = hub.crews.start(chat, {"task": "Fix the login", "title": "Fix login"})
            await self.back_in(chat)
            self.assertEqual(unwrap_turn(chat.brain.asked[0]), ("note", "Agent “Fix login” finished: Added the endpoint."))
            self.assertIn(t["id"], chat.brain.asked[0])
            row, = chat.summary()["crew"]
            self.assertEqual((row["id"], row["state"], row["branch"]), (t["id"], "review", t["branch"]))
            frames = [e for e in hub.events_seen if e["type"] == "crew"]
            self.assertTrue(frames and all(f["chat"] == chat.id for f in frames))
            self.assertTrue(hub.reply_worth_telling({"chat": chat.id, "duration_ms": 10}))  # what was asked for is done
            await asyncio.sleep(0.4)
            hub.crews.tick()
            await self.idle(chat)
            self.assertEqual(len(chat.brain.asked), 1)  # once
        self.run_async(go())

    def test_a_busy_chat_and_one_out_of_usage_get_it_afterwards(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            chat.busy = True
            hub.crews.start(chat, {"task": "Look", "edits": False})
            await self.until(lambda: hub.crews.of(chat).unreported())
            await asyncio.sleep(0.1)
            self.assertEqual(chat.brain.asked, [])
            chat.busy = False
            from vision.carry import Carry

            chat.carry = Carry(at=time.time() + 500, text="x")
            hub.crews.report(chat)
            self.assertEqual(chat.brain.asked, [])
            chat.carry = None
            await asyncio.sleep(0.3)
            hub.crews.tick()
            await self.back_in(chat)
        self.run_async(go())

    def test_two_that_stop_together_come_in_one_turn_and_a_goal_waits_for_them(self):
        async def go():
            from vision import goal

            hub = self.hub()
            chat = self.chat(hub)
            holds = [threading.Event(), threading.Event()]
            self.workers = [FakeWorker(h, LOOKED) for h in holds]
            for n in "ab":
                hub.crews.start(chat, {"task": n, "edits": False})
            chat.set_goal(goal.Goal("both are done"))
            checked = []
            with patch("vision.goal.check", lambda *a, **k: checked.append(1) or (False, "Goal met: yes.", "")):
                chat.queue("go", False, False)
                await self.idle(chat)
                self.assertEqual((checked, chat.goal is not None), ([], True))
                for h in holds:
                    h.set()
                await self.back_in(chat, 2)
                await self.until(lambda: chat.goal is None)
            self.assertEqual(unwrap_turn(chat.brain.asked[1])[1], "2 agents are back: “a” finished · “b” finished")
            self.assertEqual(checked, [1])
        self.run_async(go())

    def test_what_may_not_start(self):
        async def go():
            hub = self.hub(denied_tools=["Bash(codex:*)", "Bash(claude:*)"])
            chat = self.chat(hub)
            for body, why in (({"task": " "}, "say what"), ({"task": "x", "model": "gpt-6-astra"}, "that is blocked"), ({"task": "x", "folder": "nowhere"}, "no folder"),
                              ({"task": "x", "effort": "absurd"}, "Unsupported effort")):
                with self.assertRaisesRegex(ValueError, why):
                    hub.crews.start(chat, body)
            chat.brain.cfg.mode = "plan"
            with self.assertRaisesRegex(ValueError, "plan mode"):
                hub.crews.start(chat, {"task": "x"})
            self.assertEqual(self.built, [])
        self.run_async(go())

    def test_what_the_user_does_reaches_the_model_with_their_next_message(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            t = hub.crews.start(chat, {"task": "Fix", "title": "Fix"})
            await self.back_in(chat)
            tree = Path(hub.crews.find(chat, t["id"])["worktree"])
            (tree / "b.txt").write_text("two\n", encoding="utf-8")
            git(tree, "add", "-A"), git(tree, "commit", "-qm", "second")
            hub.crews.merge(chat, t["id"], by_chat=False)
            self.assertIn("The user merged the work of the agent “Fix”", chat.shell_notes[0])
            row, = chat.summary()["crew"]
            self.assertTrue(row["merged"])
            chat.queue("thanks", False, False)
            await self.idle(chat)
            self.assertEqual((chat.summary()["crew"], chat.shell_notes), ([], []))
        self.run_async(go())

    def test_a_goal_isnt_left_waiting_for_one_stopped_by_hand(self):
        async def go():
            from vision import goal

            hub = self.hub()
            chat = self.chat(hub)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, LOOKED)]
            t = hub.crews.start(chat, {"task": "a", "edits": False})
            chat.set_goal(goal.Goal("done"))
            await self.until(lambda: hub.crews.find(chat, t["id"])["tools"])
            with patch("vision.goal.check", lambda *a, **k: (False, "Goal met: yes.", "")):
                hub.crews.stop(chat, t["id"])
                hold.set()
                await self.back_in(chat)
            self.assertIn("stopped by hand", chat.brain.asked[0])
        self.run_async(go())

    def test_over_a_restart_it_goes_on_and_reports_there(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            chat.queue("hi", False, False)
            await self.idle(chat)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, DONE)]
            t = hub.crews.start(chat, {"task": "Fix", "title": "Fix"})
            await self.until(lambda: hub.crews.find(chat, t["id"])["tools"])
            hub.crews.suspend()
            hold.set()
            await asyncio.to_thread(_Agents._join)
            again = self.restarted(hub)
            back = again.chats[chat.id]
            self.assertAlmostEqual(back.spoke_at, chat.spoke_at, delta=2)
            again.crews.restore()
            await self.back_in(back)
            self.assertIn("“Fix” finished", back.brain.asked[0])
        self.run_async(go())

    def test_a_goal_hears_of_one_that_stops_while_the_chat_replies(self):
        async def go():
            from vision import goal

            hub = self.hub()
            chat = self.chat(hub)
            replying, ask = threading.Event(), chat.brain.ask
            chat.brain.ask = lambda *a, **k: (ask(*a, **k), replying.wait(20))[0]
            checked = []
            with patch("vision.goal.check", lambda *a, **k: checked.append(len(chat.brain.asked)) or (False, "Goal met: yes.", "")):
                chat.set_goal(goal.Goal("it's done"))
                chat.queue("go", False, False)
                await self.until(lambda: chat.brain.asked)
                hub.crews.start(chat, {"task": "a", "title": "a", "edits": False})
                await self.until(lambda: hub.crews.of(chat).unreported())
                replying.set()
                await self.until(lambda: chat.goal is None)
            self.assertIn("“a” finished", chat.brain.asked[1])
            self.assertEqual(checked, [2])  # after its report, not before
        self.run_async(go())

    def test_the_users_click_doesnt_take_the_report_away(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            for n, act in enumerate((hub.crews.merge, hub.crews.close), 1):
                chat.busy = True
                t = hub.crews.start(chat, {"task": f"Fix {n}", "title": f"Fix {n}"})
                await self.until(lambda: hub.crews.of(chat).unreported())
                await asyncio.to_thread(act, chat, t["id"])
                chat.busy = False
                hub.crews.report(chat)
                await self.back_in(chat, n)
                self.assertIn(f"“Fix {n}” finished: Added the endpoint.", chat.brain.asked[-1])
                self.assertNotIn("vision agent --merge", chat.brain.asked[-1])
            chat.busy = True
            t = hub.crews.start(chat, {"task": "x", "title": "x"})
            await self.until(lambda: hub.crews.of(chat).unreported())
            hub.crews.merge(chat, t["id"], by_chat=True)  # the model did: it has seen it
            self.assertEqual(hub.crews.of(chat).unreported(), [])
        self.run_async(go())

    def test_a_message_into_the_running_reply_is_the_users_word_too(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            t = hub.crews.start(chat, {"task": "Fix", "title": "Fix"})
            await self.back_in(chat)
            hub.crews.close(chat, t["id"])
            with self.assertRaisesRegex(ValueError, "closed it without merging"):
                hub.crews.merge(chat, t["id"], by_chat=True)
            chat._steer_landed("merge it after all")
            self.assertTrue(hub.crews.merge(chat, t["id"], by_chat=True)["landed"])
        self.run_async(go())

    def test_whose_turn_it_is(self):
        report = report_message([{"id": "a", "title": "Fix", "state": "review", "last_result": {"summary": "Done."}}], 1, [])
        for text, own in (("fix it", True), ("/compact", True), ("", False), (carry.Carry(0, text="fix it", begun=True).turn(), True),
                          (report, False), (carry.Carry(0, text=report, begun=True).turn(), False),
                          (scheduled.turn({"title": "News", "prompt": "What is new?"}), False),
                          (goal.next_prompt(goal.Goal("tests pass"), "2 fail."), False)):
            self.assertEqual(users_own(text), own, text)

    def test_a_yes_of_the_chats_model_allows_an_agent_nothing(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            worker, push = FakeWorker(*[{**ASKS, "question": "May I run `git push origin main`?"}] * 30), "Bash(git push:*)"
            self.workers = [worker]
            t = hub.crews.start(chat, {"task": "Publish it", "title": "Publish"})
            crew, ask = hub.crews.of(chat), chat.brain.ask

            async def all_quiet():
                await self.until(lambda: not (crew.busy() or crew.unreported() or chat.busy or chat._pending))

            async def told(prompt, steered=""):
                """What a yes of the chat's model allows in a turn that starts with `prompt`."""
                await all_quiet()
                n = len(worker.prompts)

                def tells(message, **k):
                    chat.brain.ask = ask
                    if steered:
                        chat._steer_landed(steered)
                    hub.crews.tell(chat, t["id"], "Yes, go ahead.", by_chat=True)
                    return ask(message, **k)
                chat.brain.ask = tells
                chat.queue(prompt, False, False)
                await self.until(lambda: len(worker.prompts) > n)
                return worker.prompts[n]["granted"]
            await all_quiet()
            report = report_message([crew.find(t["id"])], 1, [])
            self.assertEqual(await told(report), [])
            self.assertEqual(await told(scheduled.turn({"title": "Morning", "prompt": "Publish what is ready"})), [])
            await all_quiet()
            n = len(worker.prompts)
            hub.crews.tell(chat, t["id"], "Yes, go ahead.", by_chat=True)  # with no turn at all
            await all_quiet()
            self.assertEqual(worker.prompts[n]["granted"], [])
            self.assertEqual(await told(report, steered="it may push"), [push])  # the user's, passed on
        self.run_async(go())

    def test_what_waits_to_be_told_keeps_whose_words_they_are(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            asks = {**ASKS, "question": "May I run `git push origin main`?"}
            for lines, granted in (([("Yes, go ahead.", True)], 0), ([("Yes, go ahead.", True), ("not that branch", False)], 0),
                                   ([("Look again.", True), ("Yes", False)], 1), ([("Yes", False), ("And the docs.", True)], 1)):
                worker = FakeWorker(*[asks] * 9)
                self.workers = [worker]
                t = hub.crews.start(chat, {"task": "Publish it", "title": "Publish"})
                crew = hub.crews.of(chat)
                await self.until(lambda: not crew.busy())
                n = len(worker.prompts)
                with patch("vision.crew.Crew._pump", lambda self: None):  # the others are at it: it waits its turn
                    for text, by_chat in lines:
                        hub.crews.tell(chat, t["id"], text, by_chat)
                crew._pump()
                await self.until(lambda: not crew.busy())
                self.assertEqual(len(worker.prompts[n]["granted"]), granted, lines)
        self.run_async(go())

    def test_a_chat_opened_in_a_terminal_doesnt_carry_on_beside_it(self):
        async def go():
            from vision.carry import Carry

            hub = self.hub()
            chat = self.chat(hub)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, LOOKED)]
            t = hub.crews.start(chat, {"task": "a", "title": "a", "edits": False})
            await self.until(lambda: hub.crews.find(chat, t["id"])["tools"])
            said = []
            hub.links[1] = SimpleNamespace(id="term", source="terminal", pid=1, provider=chat.provider, session_id=chat.session_id, remind=said.append)
            chat.set_carry(Carry(at=time.time() + 500, text="go on"))
            hub.dedupe()
            self.assertEqual((chat.carry, chat.closed, len(said)), (None, False, 1))
            self.assertIn("so it won't", said[0])
            hub.dedupe()
            self.assertEqual(len(said), 1)
            hold.set()
            await self.until(lambda: not hub.crews.busy(chat))
            hub.dedupe()
            self.assertEqual((said[1:], chat.closed), (["Agent “a” finished: Read it all."], True))
            await self.until(lambda: not (self.tmp / "crews" / chat.id).exists())
        self.run_async(go())

    def test_a_goal_over_a_restart_while_they_work(self):
        async def go():
            from vision import goal

            hub = self.hub()
            chat = self.chat(hub)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, DONE)]
            with patch("vision.goal.check", lambda *a, **k: (False, "Goal met: yes.", "")):
                chat.set_goal(goal.Goal("it's done"))
                t = hub.crews.start(chat, {"task": "Fix", "title": "Fix"})
                await self.until(lambda: hub.crews.find(chat, t["id"])["tools"])
                chat.queue("go", False, False)
                await self.idle(chat)
                hub.crews.suspend()
                hold.set()
                await asyncio.to_thread(_Agents._join)
                again = self.restarted(hub)
                back = again.chats[chat.id]
                self.assertIsNotNone(back.goal)
                await asyncio.sleep(0.2)
                self.assertEqual((back.brain.asked, back.carry), ([], None))  # nothing is sent for it: its agent's report comes
                again.crews.restore()
                await self.back_in(back)
                await self.until(lambda: back.goal is None)
        self.run_async(go())

    def test_what_the_user_put_away_isnt_merged_by_the_model(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            t = hub.crews.start(chat, {"task": "Fix", "title": "Fix"})
            await self.back_in(chat)
            tree = Path(hub.crews.find(chat, t["id"])["worktree"])
            (tree / "b.txt").write_text("two\n", encoding="utf-8")
            hub.crews.close(chat, t["id"])
            self.assertIn(f"its work is on the branch {t['branch']}", chat.shell_notes[0])
            self.assertEqual(chat.summary()["crew"], [])
            with self.assertRaisesRegex(ValueError, "closed it without merging"):
                hub.crews.merge(chat, t["id"], by_chat=True)
            self.assertFalse((self.work / "b.txt").exists())
            chat.queue("merge it after all", False, False)
            await self.idle(chat)
            hub.crews.merge(chat, t["id"], by_chat=True)
            self.assertTrue((self.work / "b.txt").exists())
        self.run_async(go())

    def test_a_wait_nobody_hears_any_more(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, LOOKED)]
            t = hub.crews.start(chat, {"task": "a", "title": "a", "edits": False})
            chat.busy, chat.reply_no = True, 1
            hub.crews.wait(chat, t["id"])
            chat.busy = False  # the reply was stopped, its shell's --wait asks on
            hold.set()
            await self.until(lambda: hub.crews.find(chat, t["id"])["state"] != "working")
            hub.crews.wait(chat, t["id"])
            self.assertEqual(len(hub.crews.of(chat).unreported()), 1)
            chat.busy, chat.reply_no = True, 2
            hub.crews.wait(chat, t["id"])
            self.assertEqual(len(hub.crews.of(chat).unreported()), 1)
            chat.busy = False
            hub.crews._heard.clear()
            hub.crews.report(chat)
            await self.back_in(chat)
        self.run_async(go())

    def test_a_reply_that_goes_through_frees_those_waiting_for_usage(self):
        async def go():
            self.back = time.time() + 500
            hub = self.hub()
            chat = self.chat(hub)
            self.workers = [_Spent(LOOKED, wrote=500)]
            t = hub.crews.start(chat, {"task": "a", "title": "a", "edits": False})
            await self.until(lambda: hub.crews.find(chat, t["id"]).get("retry_at"))
            row, = chat.summary()["crew"]
            self.assertEqual((row["state"], row["retry_at"]), ("working", self.back))
            chat.queue("hi", False, False)
            await self.back_in(chat, 2)
            self.assertIn("“a” finished", chat.brain.asked[1])
        self.run_async(go())

    def test_its_report_is_shown_as_a_note_while_it_is_answered(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            chat.brain.block = threading.Event()
            hub.crews.start(chat, {"task": "a", "title": "a", "edits": False})
            await self.until(lambda: chat.brain.asked)
            self.assertEqual(chat.summary()["user_note"], "Agent “a” finished: Added the endpoint.")
            self.assertEqual(chat.summary()["user_text"], "")  # (a phone draws that as the user's bubble)
            chat.brain.block.set()
            await self.idle(chat)
            self.assertEqual(chat.summary()["user_note"], "")
        self.run_async(go())

    def test_its_chat_goes_on_in_a_terminal(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            said = []
            owner = SimpleNamespace(remind=said.append)
            chat.busy = True
            hub.crews.start(chat, {"task": "a", "title": "a", "edits": False})
            await self.until(lambda: hub.crews.of(chat).unreported())
            hub.crews.tell_terminal(chat, owner)
            hub.crews.tell_terminal(chat, owner)
            self.assertEqual(said, ["Agent “a” finished: Added the endpoint."])
        self.run_async(go())

    def test_the_model_stops_the_one_its_goal_waits_for(self):
        async def go():
            from vision import goal

            hub = self.hub()
            chat = self.chat(hub)
            hold = threading.Event()
            self.workers = [FakeWorker(hold, LOOKED)]
            t = hub.crews.start(chat, {"task": "a", "edits": False})
            chat.set_goal(goal.Goal("done"))
            await self.until(lambda: hub.crews.find(chat, t["id"])["tools"])
            with patch("vision.goal.check", lambda *a, **k: (False, "Goal met: yes.", "")), patch.object(crews.Crews, "STALLED_S", 0.05):
                hub.crews.stop(chat, t["id"], by_chat=True)
                hold.set()
                await self.back_in(chat)
            self.assertIn("stopped by the chat", chat.brain.asked[0])
        self.run_async(go())

    def test_a_closed_chat_takes_its_agents_with_it(self):
        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            self.workers = [FakeWorker(LOOKED)]
            t = hub.crews.start(chat, {"task": "Fix"})
            await self.back_in(chat)
            folder = hub.crews.of(chat).folder
            self.assertTrue(folder.exists())
            hub.close_chat(chat)
            await self.until(lambda: not folder.exists() and not Path(t["worktree"]).exists())
            self.assertEqual(hub.crews.all, {})
        self.run_async(go())


class HttpTests(_Serve):
    def test_asked_for_over_http(self):
        from fastapi.testclient import TestClient

        from vision import server

        cfg = Config()
        cfg.remote.titles, cfg.brain.workdir = False, str(self.work)
        for p in (patch("vision.link.LIVE_DIR", self.tmp / "live"), patch.object(server.Hub, "warm_up", lambda self: None)):
            self.stack.enter_context(p)
        hub = server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False, journal_enabled=False)
        with TestClient(server.create_app(hub), headers={"Authorization": "Bearer tok"}) as tc:
            chat = hub.open_chat(_Brain(cfg.brain), cfg)
            chat.brain.workdir = str(self.work)
            at = f"/chats/{chat.id}/agents"
            self.assertEqual(tc.get(at).json(), [])
            self.assertEqual(tc.post("/chats/nope/agents", json={"task": "x"}).status_code, 404)
            for what in ("stop", "merge", "close", "tell"):  # it has never had one
                self.assertEqual(tc.post(f"{at}/ab12/{what}", json={"text": "x"}).status_code, 404)
            self.assertEqual(tc.post(at, json={"task": ""}).status_code, 409)
            made = tc.post(at, json={"task": "Fix", "title": "Fix"}).json()
            self.assertEqual((made["title"], made["state"]), ("Fix", "working"))
            self.assertEqual(tc.post(f"{at}/{made['id']}/merge", json={}).status_code, 409)  # still at it
            chat.busy = True  # `--wait` runs in a reply's shell
            wait_for(lambda: tc.get(f"{at}/{made['id']}?wait=1").json()["state"] == "review", 20)
            chat.busy = False
            self.assertEqual(hub.crews.of(chat).unreported(), [])  # who waited for it has the result
            one = tc.get(f"{at}/{made['id']}").json()
            self.assertEqual(one["result"]["changes"], ["server.py"])
            self.assertIn("vision agent --merge", crews.report_text(one))
            self.assertIn("to merge from", crews.line_of(one))
            self.assertEqual([f["path"] for f in tc.get(f"{at}/{made['id']}/diff").json()["files"]], ["work.txt"])
            with patch("vision.runs.thread_history", lambda thread, limit=0: [{"role": "user", "text": "Fix"}, {"role": "assistant", "text": "Fixed."}]):
                session = tc.get(f"{at}/{made['id']}/session").json()
                self.assertEqual(([r["text"] for r in session["rows"]], session["working"]), (["Fix", "Fixed."], False))
                self.assertEqual([r["text"] for r in tc.get(f"{at}/{made['id']}/session?before=1").json()["rows"]], ["Fix"])
                self.assertEqual(tc.get(f"{at}/{made['id']}/session?since={session['rev']}&brief=1").json()["rows"], [])
            self.assertEqual(tc.get(f"{at}/zzz/session").status_code, 404)
            with patch.object(hub.crews, "tell", side_effect=lambda chat, ref, text, by_chat: (heard.append((text, by_chat)), hub.crews.find(chat, ref))[1]):
                heard = []
                tc.post(f"{at}/{made['id']}/tell", json={"text": "Yes"}), tc.post(f"{at}/{made['id']}/tell", json={"text": "Yes", "by": "chat"})
            self.assertEqual(heard, [("Yes", False), ("Yes", True)])  # an app's word is the user's
            self.assertEqual(tc.post(f"{at}/{made['id']}/dance", json={}).status_code, 404)
            self.assertEqual(tc.post(f"{at}/zzz/stop", json={}).status_code, 404)
            self.assertTrue(tc.post(f"{at}/{made['id']}/close", json={}).json()["gone"])
            self.assertEqual(tc.get(at).json(), [])
            chat.project = "p1"
            self.assertEqual(tc.post(at, json={"task": "x"}).json(), {"threads": True})


class CommandTests(unittest.TestCase):
    def run_it(self, *args, chat="c1", answers=None, **env):
        from vision import cli

        asked = []

        def call(path, body=None, method="", why="", timeout=30, none_on=()):
            asked.append((path, body))
            return (answers or {}).get(path)
        with patch.object(cli, "_serve_call", call), patch("vision.remote.running_server", return_value={"url": "u", "token": "t"}), \
                patch.object(cli, "_agent_here") as here, patch.object(cli.time, "sleep"), patch.dict(os.environ, {"VISION_CHAT": chat, "VISION_AGENT": "", **env}):
            out = CliRunner().invoke(cli.app, ["agent", *args])
        return out, asked, here

    ROW = {"id": "ab12cd", "title": "Fix", "state": "working", "model": "Opus 5.6", "branch": "vision/agents/fix-ab12cd", "folder": "~/w"}

    def test_it_starts_in_the_server_and_doesnt_wait(self):
        out, asked, here = self.run_it("Fix", "the", "login", "--title", "Fix", "--read", answers={"/chats/c1/agents": self.ROW})
        self.assertEqual(out.exit_code, 0, out.output)
        (path, body), = asked
        self.assertEqual((path, body["task"], body["title"], body["edits"], body["own"], body["folder"]), ("/chats/c1/agents", "Fix the login", "Fix", False, True, os.getcwd()))
        self.assertIn("agent ab12cd started, on Opus 5.6, in a copy of the repository", out.output)
        self.assertIn("don't wait for it", out.output)
        here.assert_not_called()

    def test_with_wait_it_prints_the_report(self):
        done = {**self.ROW, "state": "review", "result": DONE}
        out, asked, _ = self.run_it("Fix", "--wait", answers={"/chats/c1/agents": self.ROW, "/chats/c1/agents/ab12cd?wait=1": done})
        self.assertEqual(out.exit_code, 0, out.output)
        self.assertIn("Added the endpoint.", out.output)

    def test_the_rest_of_it(self):
        for args, path, body in ((("--merge", "ab12"), "/ab12/merge", {"by": "chat"}), (("--stop", "ab12"), "/ab12/stop", {"by": "chat"}),
                                 (("--continue", "ab12cd", "and", "docs"), "/ab12cd/tell", {"text": "and docs", "by": "chat"})):
            out, asked, here = self.run_it(*args, answers={"/chats/c1/agents" + path: self.ROW})
            self.assertEqual((out.exit_code, asked), (0, [("/chats/c1/agents" + path, body)]), out.output)
        self.assertNotEqual(self.run_it("--merge", "zz")[0].exit_code, 0)
        self.assertIn("ab12cd  working  Fix", self.run_it("--list", answers={"/chats/c1/agents": [self.ROW]})[0].output)

    def test_a_terminals_chat_and_a_scouts_run_it_themselves(self):
        for answers in ({}, {"/chats/c1/agents": {"threads": True}}):
            _, _, here = self.run_it("Fix", "--model", "opus", answers=answers)
            here.assert_called_once_with("Fix", "opus", None, "", "", "")
        _, asked, here = self.run_it("go on", "--continue", "plan-0123abcd", answers={})
        self.assertEqual(asked, [])
        here.assert_called_once()

    def test_an_agent_starts_none(self):
        out, asked, _ = self.run_it("Fix", VISION_AGENT="ab12cd")
        self.assertEqual((out.exit_code != 0, asked), (True, []))


if __name__ == "__main__":
    unittest.main()
