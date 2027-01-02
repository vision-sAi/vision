"""A chat's agents: work a chat hands on that outlives the reply it was started from.

`vision agent "the task"`, run by the chat's model in its shell, starts one in `vision serve`. Each is a worker of its
own (runs.py, the machinery a scout's threads run on) that belongs to the chat: it goes on when the reply is over or
Vision restarts, waits for its plan's next window when usage runs out, and comes back to the chat as a turn with its
result (report_message). The apps show it in the chat's Agents card, next to the brain's own subagents.

One that changes files in a git repository gets a copy of it on a branch of its own (vision/agents/<title>-<id>), so it
can't trip over the chat or another agent. Merging brings that branch into the folder and takes the copy away; putting
the agent away without merging leaves everything it made on the branch. Without a repository, with `--here`, or when the
disk is nearly full it works in the folder itself.

Kept in <data>/chat-agents/<chat id>/threads.json (runs.ThreadStore) for as long as the chat is open.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from vision.config import DATA_DIR
from vision.runs import (CUT_OFF, FRESH_CONTEXT, GIT_LONG_S, ProjectThreads, _cut, _git, branch_diff, branch_tip, commits_ahead, count_ahead, followed, git_root,
                         make_worker, remove_worktree, thread_history)

CREW_DIR = DATA_DIR / "chat-agents"
AT_ONCE = 4               # how many of a chat's agents work side by side; the rest wait their turn
DISK_LEFT = 3 * 1024**3   # a copy of a repository is only made while this much stays free beside it
RETRY_S = 900             # a plan that ran out without saying when it's back is tried again after this
REPORTS = 25              # report turns in a row without a word from the user before the chat is told to stop and ask
SHOWN = 12                # finished agents an app is sent, the newest
SPENT_MESSAGE = ("Your plan's usage ran out while you were working, and it's back now. Check where your work stands (a command may have "
                 "been cut off), carry on with the task, then return the result.")

NEVER_ASKS = ("Nobody is there to answer a question, so never return needs_input. Where something is open, make the sensible choice "
              "and note it in `decisions`.")
ASKS = ("Where something is open, make the sensible choice and note it in `decisions`. Only when the choice is truly the user's to make (it changes "
        "what they get, the task doesn't settle it, and a wrong guess would waste the work) return needs_input: put the question in `question` so "
        "that it can be answered without seeing your work, with the ways to go and which one you would take, and commit what you have. Do first "
        "whatever doesn't depend on it. You are then told the answer, and go on. Never ask for permission to run something.")


def no_copy(home: str) -> str:
    """Why a copy of `home`'s repository shouldn't be made for want of room, "" when there is room."""
    root = git_root(home)
    if not root:
        return ""
    try:
        listed = _git("ls-tree", "-r", "-l", "HEAD", cwd=root).stdout.splitlines()
        size = sum(int(n) for line in listed if (n := line.split("\t", 1)[0].split()[-1]).isdigit())
        CREW_DIR.parent.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(CREW_DIR.parent).free
    except (OSError, ValueError, IndexError):
        return ""
    return "the disk is nearly full" if free - size < DISK_LEFT else ""


_OWN_LIMIT = re.compile(r"hit your (opus|sonnet|haiku|fable) limit", re.IGNORECASE)  # one model's, the login's others go on


class SameLogin:
    """What an agent does at a usage limit: wait for its login's next window. It never moves to another account or
    subscription by itself, as a scout's threads may (failover.ScoutLimits). Shared by every chat's agents, so one that ran
    into the limit keeps the others from trying it too. An agent's login is the one it was started on (its `account`)."""

    def __init__(self):
        self.until: dict[tuple[str, str, str], float] = {}  # (provider, account, "" or the one model it is about) → when it is back

    @staticmethod
    def whose(thread: dict) -> tuple[str, str]:
        from vision.models import provider_for

        return provider_for(thread["model"]), thread.get("account") or ""

    @staticmethod
    def about(error: str) -> str:
        """The one model a limit is about, "" when it is the whole plan."""
        own = _OWN_LIMIT.search(error or "")
        return own[1].lower() if own else ""

    def spent(self, thread: dict, error: str, reset: float) -> float:
        """`thread` ran into its limit, back at `reset` (0: nobody said). When to try again."""
        now, key = time.time(), (*self.whose(thread), self.about(error))
        self.until[key] = max(self.until.get(key, 0), reset if reset > now else now + RETRY_S)
        return self.until[key]

    def back(self, thread: dict) -> float:
        """When `thread` can go on, 0 for now."""
        mine, model = self.whose(thread), thread["model"].lower()
        at = max((at for (*login, only), at in list(self.until.items()) if tuple(login) == mine and only in model), default=0)
        return at if at > time.time() else 0

    def clear(self, login: tuple[str, str], model: str = "") -> None:
        """`login` has usage again (`model`: as far as that one model shows)."""
        for key in [k for k in list(self.until) if k[:2] == login and (not model or k[2] in model.lower())]:
            self.until.pop(key, None)


class Crew(ProjectThreads):
    """One chat's agents. `title()` is the chat's name, for the agents' own prompt."""

    STOPPED = {"hand": "stopped by hand", "coordinator": "stopped by the chat"}
    MERGED = "merged"
    READ: dict = {}  # a report still owed goes to the chat whether the user has merged its work by then or not (Crews.settled)

    def __init__(self, cfg, chat: str, *, workdir: str, base: Callable, on_change: Callable, on_stop: Callable,
                 limits: SameLogin | None = None, title: Callable[[], str] = str, order: Callable[[dict], dict | None] | None = None):
        project = {"id": f"chat-{chat}", "title": "agents", "goal": "", "workdirs": [workdir], "status": "active",
                   "settings": {"isolation": "worktree", "max_threads": AT_ONCE}}
        self.handing: dict[str, float] = {}  # agent id → its go that has just stopped, while that is looked at (_record)
        super().__init__(cfg, project, folder=CREW_DIR / chat, base=base, on_change=on_change, on_stop=on_stop)
        self.chat, self.title = chat, title
        self.limits = limits or SameLogin()
        self.order = order  # the plan an agent that ran out goes on with, None to wait (usageorder.py, by its chat's say)
        self.lock_for: Callable = lambda folder: self.land_lock  # one merge at a time into a folder, whichever chat's

    def _account(self, model: str) -> str:
        """The login a new agent on `model` runs on, and stays on: the chat's as it is now, or that provider's default."""
        from vision import accounts
        from vision.models import provider_for

        base = self.base()
        provider = provider_for(model)
        return accounts.resolve(provider, accounts.carried(base.account, base.model, model)) if accounts.supported(provider) else ""

    # -- what a scout has and a chat doesn't
    def _log_change(self, thread: dict) -> None:
        pass  # no activity log

    def _keep(self, thread: dict, result: dict) -> None:
        """No project memory or Library: the report carries what it decided and made. The files it made for the user are
        remembered over all its goes: the last result names only that go's."""
        made = list(dict.fromkeys([*(thread.get("made") or []), *map(str, result.get("artifacts") or [])]))[-50:]
        self.store.update(thread["id"], made=made, holds=self._holds({**thread, "made": made}, result.get("status") == "completed"))

    def _holds(self, thread: dict, finished: bool = False) -> bool:
        """Whether an agent's copy has something for the folder it came from: commits, or files it made for the user. For one
        that `finished`, changes it forgot to commit too: merging says what to do about them."""
        tree, branch = thread.get("worktree") or "", thread.get("branch") or ""
        if not branch or not os.path.isdir(tree):
            return False
        try:
            tip = branch_tip(tree, branch, tree)  # raises when it stands on another one by now
            return ((tip != thread.get("base") and self._lacks(thread, tip)) or any(loose(tree, rel) for rel, _ in self._made(thread))
                    or (finished and bool(changed(tree))))
        except (OSError, subprocess.SubprocessError, RuntimeError):
            return True  # git couldn't say, so nothing is taken for granted

    def _lacks(self, thread: dict, tip: str) -> bool:
        """Whether the folder it came from has yet to get something of `tip`, True when git can't say."""
        new = _git("rev-list", "--count", f"HEAD..{tip}", cwd=self.home_of(thread))
        return bool(new.returncode) or new.stdout.strip() != "0"

    def _halted(self, thread: dict) -> None:
        """Stopped while it waited its turn: what it had done by then is still to merge."""
        now = (self.store.get(thread["id"]) or thread)["state"]
        if now == "idle" and (holds := self._holds(thread)) != bool(thread.get("holds")):
            thread = self._changed(self.store.update(thread["id"], holds=holds))
        super()._halted(thread)

    def _broke(self, tid: str, kind: str, began: float, error: str) -> None:
        if t := self.store.get(tid):
            self._keep(t, {})
        super()._broke(tid, kind, began, error)

    # -- starting
    def start(self, objective: str, *, own: bool = True, account: str | None = None, keep: dict | None = None, **more) -> dict:
        """`keep`: what is remembered of it besides (`review`: merging it is the user's; `may_ask`: it may stop with a question)."""
        if self._over():
            raise ValueError("the chat was closed")
        account = self._account(more.get("model") or self.base().model) if account is None else account
        t = super().start(objective, own=own, keep={**(keep or {}), "own": own, "account": account}, **more)
        if self._over():  # while its copy was being made: the chat's agents were stopped without it
            self.resolve(t["id"])
            raise ValueError("the chat was closed")
        return t

    def _over(self) -> bool:
        return self.project["status"] == "archived"

    def adopt(self, threads: list[dict], home: str, review: bool = False, halt: bool = False) -> list[dict]:
        """A scout's threads become this chat's agents (Hub.scout_to_chat): each as it stands, with its branch and its copy
        of the repository where they are. None of them is running: the scout was idle, or the server is only starting
        (one that was at work then goes on as an agent: Crews.restore). `review`: the scout left merging to the user, so
        the chat's model doesn't merge these either (Crews.merge). `halt`: the scout was paused or retired, so one that
        was to go on doesn't by itself: it is stopped, to be continued when the chat or the user says."""
        mine = []
        for t in threads:
            if halt and t["state"] == "working":
                t = {**t, "state": "idle", "queued": False, "paused": False, "pending": None, "activity": "", "retry_at": 0,
                     "began_at": 0, "error": "stopped while its scout was paused", "reported": True}
            # (Where it stood among a scout's backup models means nothing here: an agent stays on the model it has.)
            t = {**t, "project": self.project["id"], "home": t.get("home") or home, "own": bool(t.get("branch")),
                 "home_model": "", "home_effort": "", "next_model": "", "next_effort": "", **({"review": True} if review else {})}
            if t.get("account") is None:  # the login it waits on and goes on with: the chat's, for its provider
                t["account"] = self._account(t.get("model") or self.base().model)
            t["holds"] = self._holds(t, t["state"] == "ready_for_review")
            mine.append(t)
        self.store.adopt(mine)
        return mine

    def _again(self, thread: dict) -> dict:
        # One of Conductor's stays one: it may ask, and what it makes is the user's to merge.
        return {"model": thread["model"], "effort": thread["effort"], "own": thread.get("own", True), "account": thread.get("account"),
                "keep": {"review": True, "may_ask": True} if thread.get("may_ask") else {}}

    def tell(self, ref: str, message: str, users: bool = True) -> dict:
        t = self.store.find(ref)
        said = message.strip()
        if t is not None and t["state"] == "working":
            said = f"{t.get('asked') or 'Finish the work.'}\n\nThe user adds: {said}"
        elif t is not None:
            self.limits.clear(self.limits.whose(t), t["model"])  # it was asked for: its plan is tried again, whatever was known
            if (t.get("note") or "").startswith(f"not {self.MERGED}"):
                self.store.update(t["id"], note="")  # why it couldn't be merged is what it is told to see to
            if t.get("tried"):
                self.store.update(t["id"], tried=[])  # …and every plan may be tried again
        told = super().tell(ref, message, users)
        # Kept for a fresh session (_wait): what it was sent last goes with the old one.
        return self.store.update(told["id"], asked=said) if t is not None and told["id"] == t["id"] else told

    def _place(self, title: str, tid: str, edits: bool, suffix: str = "", *, home: str = "", own: bool = True) -> dict:
        home = self.home_of({"home": home})
        if not (edits and own) or not git_root(home):
            return {"workdir": home, "branch": "", "worktree": "", "note": ""}
        why = no_copy(home)
        out = super()._place(title, tid, edits, suffix, home=home, own=not why)
        if why or out["note"]:
            out["note"] = f"works in the folder itself: {why}" if why else out["note"].replace("the project's folder", "the folder itself")
        elif not os.path.isdir(out["workdir"]):
            remove_worktree(out["worktree"], out["branch"])
            out = {"workdir": home, "branch": "", "worktree": "", "note": "works in the folder itself: it isn't in the repository's last commit"}
        else:
            out["base"] = branch_tip(home, out["branch"])
            out["left_out"] = n = len(changed(git_root(home)))
            if n:
                out["note"] = f"its copy is of the last commit: {n} uncommitted change{'s' if n != 1 else ''} in the folder {'are' if n != 1 else 'is'} not in it"
        return out

    def clear_way(self, tid: str, home: str) -> None:
        """Before an agent is begun again under the id it was given: an earlier Vision that ended in the middle of it left a copy of
        the repository and its branch, but no record of the agent, so nobody has worked there. In its way the agent would
        end up in the folder itself."""
        root = git_root(home)
        if not root or self.store.get(tid) is not None:
            return
        dest = self.worktrees / tid
        shutil.rmtree(dest, ignore_errors=True)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            _git("worktree", "remove", "--force", "--force", str(dest), cwd=root)  # (twice: one that is only half made is locked)
            for branch in _git("for-each-ref", "--format=%(refname:short)", "refs/heads/vision/", cwd=root).stdout.split():
                if branch.endswith(f"-{tid}"):
                    _git("branch", "-D", branch, cwd=root)

    def _note(self, thread: dict) -> str:
        others = [t["title"] for t in self.store.list() if t["id"] != thread["id"] and t["state"] == "working"
                  and self.home_of(t) == self.home_of(thread)]
        name = " ".join(self.title().split())
        lines = [f'You are the agent "{thread["title"]}", started by the user\'s chat{f" “{name}”" if name else ""} to do one piece of work on '
                 "your own. That chat's model reads your result, checks it and goes on from there."]
        if thread.get("branch"):
            lines.append(f"You work in a copy of the repository (a git worktree) on the branch {thread['branch']}: commit your work there as you go "
                         "and when it's done and tested. The chat merges it, and only what is committed comes along: leave no new file "
                         "uncommitted. Never push, merge into another branch or delete branches.")
            if thread.get("left_out"):
                lines.append(f"The copy is of the last commit. The folder it came from, {self.home_of(thread)}, has changes that aren't committed yet "
                             "and so aren't in your copy. If something your task speaks of is missing here, look for it there, but change "
                             "nothing in that folder, and say in your result what you built on.")
        elif thread.get("edits"):
            lines.append("You work in the user's own folder, and the chat or other agents may be working in it too: keep to the files your "
                         "task is about, and never discard changes that aren't yours.")
        else:
            lines.append("You're here to look, not to change anything: leave the folder as it is.")
        if others:
            lines.append("Other agents at work on the same folder now: " + "; ".join(others[:6]) + ".")
        lines.append("There's no time limit: see the task through to the end rather than handing back part of it. Keep to the task, and "
                     "return once it's done.")
        lines.append("Your result: `summary` says in two or three short sentences what's different now or what you found, in plain words. "
                     "`changes` and `checks`: one short line each. `decisions` holds what the chat must know to go on (a choice you made, an "
                     "approach you ruled out and why). `artifacts` lists the absolute paths of files made for the user to look at.")
        lines += followed(thread)
        if thread.get("may_ask") and followed(thread):  # one of Conductor's, whose chat says how it goes (posted.py)
            from vision.posted import ASKED

            lines.append(ASKED)
        return "AGENT\n" + "\n".join(lines)

    def _factory(self, thread: dict) -> Callable:
        base = self.base()

        def build(model, effort, denied):
            note = self._note(thread) + "\n" + (ASKS if thread.get("may_ask") else NEVER_ASKS) + (
                " Skip what you may not run" + (f" (refused here: {', '.join(denied)})" if denied else "")
                + ", finish the rest and list it in `findings`. Return blocked only when the task itself can't be done.")
            # On the login it was started on, wherever the chat has moved since (the model with it: an account is one provider's).
            account = thread["account"] if thread.get("account") is not None else self._account(thread["model"])
            cfg = dataclasses.replace(base, mode="auto", model=thread["model"], account=account)
            worker = make_worker(cfg, thread["workdir"], model, effort, denied, note=note)
            if getattr(worker, "cfg", None) is not None:
                worker.cfg.approval_rules = []  # the note says to skip those, not to come back and ask
            worker.unattended = True  # so does toolrules.gate, for a call that asks first
            worker.on_session = lambda sid: self._in_session(thread["id"], sid)
            worker.agent_ref = thread["id"]  # its shell can't start agents of its own (brain_env)
            return worker
        return build

    def _task(self, thread: dict) -> dict:
        task = super()._task(thread)
        task["constraints"][0] = "This runs in the background. " + (
            "Return needs_input only for a choice that is truly the user's to make; decide everything else and say so." if thread.get("may_ask")
            else "Never return needs_input: decide, or skip it and say so.")
        return task

    # -- out of usage: it waits, on the same login and in its own session
    def _choose(self, thread: dict, home: str) -> tuple[str, float]:
        return thread["model"], self.limits.back(thread)

    def _retry_limit(self, thread, error, run=None, kind=""):
        from vision.failover import back_at, plan_spent, scout_limit

        if re.search(r"billing details", error, re.IGNORECASE) or not (scout_limit(error) or plan_spent(error)):
            return False  # (a key without credit has no window that comes back)
        retry = self.limits.spent(thread, error, back_at(getattr(run, "worker", None), error))
        if self._move(thread, run, kind):
            return True
        return self._wait(thread, retry, run, kind, self.limits.about(error))

    def _move(self, thread: dict, run=None, kind: str = "") -> bool:
        """Its chat has it carry on with another plan when one runs out: on that plan's account, in a fresh session handed
        what it did. False when it waits (the chat's say, or nothing is left to try)."""
        from vision import usageorder
        from vision.models import provider_for

        row = self.order(thread) if self.order is not None else None
        if row is None:
            return False
        was = [self.limits.whose(thread), *map(tuple, thread.get("tried") or [])]
        model = usageorder.model_of(row, provider_for(thread["model"]), thread["model"])
        self.store.update(thread["id"], account=row.get("account") or "", tried=[list(x) for x in was])
        moved = ProjectThreads._handoff(self, {**thread, "account": row.get("account") or ""}, model, 0,
                                        f"its plan ran out of usage, so it goes on with {row['label']}", run, row.get("effort") or "", False, kind)
        if not moved:
            self.store.update(thread["id"], account=thread.get("account"), tried=thread.get("tried") or [])
        return moved

    def _handoff(self, thread, model, retry, reason, run=None, effort="", auto=False, kind=""):
        if retry and model == thread["model"]:
            return self._wait(thread, retry, run, kind)
        return super()._handoff(thread, model, retry, reason, run, effort, auto, kind)

    def _wait(self, thread: dict, retry: float, run=None, kind: str = "", about: str = "") -> bool:
        """Back in the queue until `retry`. `about`: the one model whose limit it is."""
        tid = thread["id"]
        # Not refused at the door: `steps` is this go's, for a limit whose error comes without what was spent.
        started = run is not None and bool(run.input_tokens or run.output_tokens or thread.get("steps"))
        entry = None
        ahead, holds = commits_ahead(thread.get("worktree") or "", thread.get("branch") or ""), self._holds(thread)
        if started:
            began = float(thread.get("began_at") or 0)
            entry = {"at": time.time(), "kind": kind or "start", "status": CUT_OFF[0], "findings": [], "changes": [],
                     "summary": "Cut off: out of usage." + (f" {ahead} commit{'s' if ahead != 1 else ''} on its branch by then." if ahead else ""),
                     "duration_s": round(max(0.0, time.time() - began), 1) if began else 0.0,
                     "tokens_in": run.input_tokens, "tokens_out": run.output_tokens}
        with self._lock:
            latest = self.store.get(tid)
            if tid in self._stopping or self._suspended or not latest or latest["state"] != "working":
                return False
            go = self._goes.pop(tid, None)
            self._live.discard(tid)
            session = (run.session_id if run is not None else "") or latest.get("session_id") or ""
            pending = latest.get("pending") or {"kind": "start"}
            changes: dict = {}
            if started:
                context = getattr(getattr(run, "worker", None), "context", None)
                tokens = int(context[0]) if isinstance(context, tuple) and context else 0
                if session and tokens <= FRESH_CONTEXT:
                    pending = {"kind": "continue", "message": SPENT_MESSAGE}
                else:
                    changes = self._fresh({**latest, "runs": [*(latest.get("runs") or []), entry]}, "its plan ran out of usage",
                                          latest.get("asked") or "Finish the work.")
                    session, pending = "", {"kind": "start"}
            elif pending.get("kind") == "start":
                session = ""  # given for a go that was refused at the door: nothing is in it
            changes = {**self._spent(latest if started else {**latest, "began_at": 0}, go, run), **changes, "session_id": session,
                       "state": "working", "queued": True, "paused": False, "retry_at": retry, "pending": pending, "error": "",
                       "limit": about, "holds": holds, "activity": "waiting for usage"}
            t = self.store.log_run(tid, entry, **changes) if entry else self.store.update(tid, **changes)
        self._changed(t)
        self._pump()
        return True

    def go_on(self, login: tuple[str, str], model: str = "") -> None:
        """`login` has usage again (`model`: on that one at least): those waiting for it start now."""
        for t in self.store.list():
            if (t["state"] == "working" and t.get("queued") and t.get("retry_at") and self.limits.whose(t) == login
                    and (not model or (t.get("limit") or "") in model.lower())):
                self._changed(self.store.update(t["id"], retry_at=0, activity=""))
        self._pump()

    def overdue(self) -> bool:
        """One should have gone on by now: its timer stood still while the computer slept."""
        now = time.time()
        return any(t["state"] == "working" and t.get("queued") and 0 < (t.get("retry_at") or 0) <= now - 1 for t in self.store.list())

    # -- merging, and putting away
    def land(self, ref: str, pulls: bool = True) -> dict:
        thread = self.store.find(ref)
        if thread is None:
            raise KeyError(ref)
        with self.lock_for(self.home_of(thread)):
            t = self.store.get(thread["id"]) or thread
            if t["state"] == "resolved" and t.get("landed"):
                return t  # the user, or the chat, was first
            if new := self._never_committed(t):
                raise ValueError(f"not {self.MERGED}: it has new files it never committed (" + ", ".join(new[:4]) + (f" and {len(new) - 4} more" if len(new) > 4 else "")
                                 + "): tell it to commit or delete them first")
            try:
                return self._land(t["id"], pulls)
            except ValueError as e:  # in the words of a chat, which has agents and a folder, not threads and a project
                why = str(e)
                for theirs, ours in (("the project's folder", "the folder"), ("the thread", "the agent")):
                    why = why.replace(theirs, ours)
                if (self.store.get(t["id"]) or {}).get("note") == str(e):
                    self._changed(self.store.update(t["id"], note=why))
                raise ValueError(why) from None

    def _merged_already(self, thread: dict, tip: str) -> bool:
        """Its branch has nothing the folder hasn't, but it isn't empty-handed: all it made is a file git ignores, or somebody
        merged it by hand."""
        return bool(thread.get("holds")) and not self._lacks(thread, tip)

    def _nowhere(self, workdir: str) -> str:
        on = _git("symbolic-ref", "-q", "HEAD", cwd=workdir)
        return "" if on.returncode == 0 else "the folder isn't on a branch, so the merge would belong to none: check one out first"

    def _never_committed(self, thread: dict) -> list[str]:
        """New files in an agent's copy that a merge would leave behind. Not those it made for the user: they are moved out."""
        tree = thread.get("worktree") or ""
        if thread["state"] in ("working", "landing") or not os.path.isdir(tree):
            return []
        made = [os.path.normcase(rel) for rel, _ in self._made(thread)]

        def is_made(path: str) -> bool:
            path = os.path.normcase(os.path.normpath(path))
            return any(path == rel or path.startswith(rel + os.sep) for rel in made)
        return [path for mark, path in changed(tree, every=True) if mark == "??" and not is_made(path)]

    def _made(self, thread: dict) -> list[tuple[str, str]]:
        """What it said it made for the user, in any of its goes, that is in its copy: (path inside the copy, how it put it)."""
        tree, out = os.path.realpath(thread.get("worktree") or ""), []
        for text in dict.fromkeys([*(thread.get("made") or []), *map(str, (thread.get("last_result") or {}).get("artifacts") or [])]):
            path = text.split(" — ", 1)[0].strip().strip("`\"")
            if os.name == "nt" and (m := re.match(r"/([a-zA-Z])/", path)):
                path = f"{m[1]}:/{path[3:]}"  # as Git Bash writes it
            try:
                rel = os.path.relpath(os.path.realpath(os.path.join(thread.get("workdir") or tree, os.path.expanduser(path))), tree)
            except (ValueError, OSError):  # on another drive, or no path at all
                continue
            if path and rel != "." and rel.split(os.sep, 1)[0] not in ("..", ".git"):
                out.append((rel, text))
        return out

    def _take_out(self, thread: dict, merged: bool = True) -> tuple[dict, str]:
        """The files it made for the user go to the same place in the folder it came from: they are mostly ones git ignores (a
        build, a PDF), which go when its copy does. Its result then says where they are. `merged`: so is what it committed."""
        tree, home = thread.get("worktree") or "", git_root(self.home_of(thread))
        result = thread.get("last_result") or {}
        now_at: dict[str, str] = {}
        went: dict[tuple, Path] = {}  # …and where each place in the copy went, for one it named twice

        def place(path: str) -> tuple:
            return Path(os.path.normcase(path)).parts
        moved, why = [], ""
        for rel, text in sorted(self._made(thread), key=lambda x: len(place(x[0]))) if home else []:  # a folder before what is in it
            parts, at = loose(tree, rel), Path(rel).parts
            there = next((went[place(rel)[:n]].joinpath(*at[n:]) for n in range(len(at), 0, -1) if place(rel)[:n] in went), None)
            if there is None and (parts or (merged and os.path.exists(os.path.join(tree, rel)))):
                there = Path(home, rel)
            for part in parts:
                dest = free_name(Path(home, part))
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(os.path.join(tree, part), str(dest))
                except OSError as e:
                    why = f"{part} couldn't be moved out of it: {e}"
                    break
                moved.append(str(dest))
                went[place(part)] = dest
                if place(part) == place(rel):
                    there = dest
            if why:
                break
            if there is not None and there.exists():
                now_at[text] = "".join([str(there), *text.partition(" — ")[1:]])
        named = [now_at.get(str(x), x) for x in result.get("artifacts") or []]
        changes: dict = {"last_result": {**result, "artifacts": named}} if named != list(result.get("artifacts") or []) else {}
        if moved:
            changes["note"] = ("the file it made is now " if len(moved) == 1 else "the files it made are now ") + ", ".join(moved[:6])
        return changes, why

    def resolve(self, ref: str, by: str = "") -> dict:
        """Put one away, stopping it first (`by`: as stop()). What it made and isn't merged stays on its branch, what it hadn't
        committed too; only its copy of the repository goes."""
        thread = self.store.find(ref)
        if thread is None:
            raise KeyError(ref)
        if thread["state"] == "landing":
            raise ValueError("it's being merged: try again in a moment")
        if thread["state"] == "working":
            self.stop(thread["id"], by)
            self._wait_for(thread["id"], 15)
            thread = self.store.get(thread["id"]) or thread
        tree, branch = thread.get("worktree") or "", thread.get("branch") or ""
        changes: dict = {"state": "resolved", "queued": False, "pending": None, "activity": ""}
        if os.path.isdir(tree):
            moved: dict = {}
            kept = self._commit_rest(thread)
            if not kept:
                moved, kept = self._take_out(thread, merged=False)
            ahead = count_ahead(tree, branch)  # None: git couldn't say, so its branch stays
            kept = kept or remove_worktree(tree, branch, keep_branch=ahead != 0)
            note = moved.pop("note", "")
            changes.update(moved)
            if kept:
                changes["note"] = f"its copy is still in {tree}: {kept}"
            else:
                changes.update(worktree="", holds=ahead != 0, branch=branch if ahead != 0 else "",
                               note="; ".join(x for x in (f"its work is on the branch {branch}" if ahead != 0 else "", note) if x))
        return self._changed(self.store.update(thread["id"], **changes))

    def _commit_rest(self, thread: dict) -> str:
        """What it hadn't committed goes on its branch, "" when all of it is there, else why not."""
        tree, branch = thread["worktree"], thread.get("branch") or ""
        try:
            if not changed(tree):
                return ""
            branch_tip(tree, branch, tree)  # raises when it stands on another one by now
            who = () if _git("config", "user.email", cwd=tree).stdout.strip() else ("-c", "user.name=Vision", "-c", "user.email=vision@localhost")
            done = _git("add", "-A", cwd=tree, timeout=GIT_LONG_S)
            if not done.returncode:
                done = _git(*who, "commit", "-q", "--no-verify", "--no-gpg-sign", "-m", f"Unfinished work of {thread.get('title') or 'an agent'}",
                            cwd=tree, timeout=GIT_LONG_S)
            return "it has changes that couldn't be committed" if done.returncode else ""
        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            return str(e)

    def _wait_for(self, tid: str, seconds: float) -> None:
        """Until the worker of one that was stopped is gone and how it ended is down: a folder it still stands in can't be
        removed on Windows, and what is written after it was put away would bring it back."""
        until = time.time() + seconds
        while (tid in self._live or (self.store.get(tid) or {}).get("state") == "working") and time.time() < until:
            time.sleep(0.05)

    # -- what the apps and the chat's model are shown
    def view(self, since: float = 0.0) -> list[dict]:
        """The agents to show: those at work or with work to merge, however they ended, and those that stopped or were merged
        since `since` (when the user last spoke), oldest first."""
        return shown(self.store.list(), since)

    def _record(self, tid: str, run, kind: str, began: float) -> None:
        # Stopped, as its record says from here on, and not yet to be reported: Conductor may send it back first (Crews.stopped).
        self.handing[tid] = began
        try:
            super()._record(tid, run, kind, began)
        finally:
            if self.handing.get(tid) == began:  # (sent back, it may have stopped again by now)
                self.handing.pop(tid, None)

    def unreport(self, tid: str) -> None:
        """Its chat is to be told of it (again)."""
        self.store.update(tid, reported=False)

    def busy(self) -> int:
        """How many are at work or waiting to be."""
        return sum(1 for t in self.store.list() if t["state"] == "working")

    def disband(self, wait: float = 20.0) -> list[str]:
        """The chat is closed: nothing starts any more, its agents stop and their copies go. Returns where the work that isn't
        merged is: a branch, or the folder of a copy that couldn't go."""
        self.project["status"] = "archived"
        asked: dict[str, float] = {}
        until = time.time() + wait
        while time.time() < until:
            going = [t for t in self.store.list() if t["state"] == "working"]
            for t in going:
                if time.time() - asked.get(t["id"], 0) > 2:  # again for one that was only just starting: there was nothing to stop yet
                    try:
                        self.stop(t["id"])
                    except Exception:  # noqa: BLE001  (one that can't be stopped keeps none of the others going)
                        pass
                    asked[t["id"]] = time.time()
            if not self._live and not any(t["state"] == "working" for t in self.store.list()):
                break
            time.sleep(0.1)
        kept = []
        for t in self.store.list():
            if t["state"] in ("landing", "resolved"):
                continue
            try:
                done = self.resolve(t["id"])
            except Exception:  # noqa: BLE001
                done = self.store.get(t["id"]) or t
            if where := done.get("worktree") or done.get("branch"):
                kept.append(where)
        return kept


def changed(folder: str, every: bool = False) -> list[tuple[str, str]]:
    """What isn't committed in a repository's `folder`: (git's two-letter mark, path). `every`: each file of a new folder too.
    RuntimeError when git can't say."""
    done = _git("status", "--porcelain", "-z", *(["--untracked-files=all"] if every else []), cwd=folder)
    if done.returncode:
        raise RuntimeError("git couldn't read it")
    out, rows = [], iter(done.stdout.split("\0"))
    for row in rows:
        if len(row) > 3:
            out.append((row[:2], row[3:]))
            if row[0] in "RC":
                next(rows, "")  # what it was called before
    return out


def loose(tree: str, rel: str) -> list[str]:
    """What git doesn't track at `rel` in a copy, ignored or not: files, and whole folders of which it tracks nothing."""
    def listed(*how: str) -> list[str]:
        done = _git("--literal-pathspecs", "ls-files", "-z", *how, "--", rel, cwd=tree)
        return [os.path.normpath(path) for path in done.stdout.split("\0") if path]
    # (Git doesn't look into a repository inside the copy: a file there is in neither list.)
    return listed("--others", "--directory") or ([os.path.normpath(rel)] if os.path.exists(os.path.join(tree, rel)) and not listed() else [])


def free_name(path: Path) -> Path:
    """`path`, or with a number behind its name when there is something there."""
    n, out = 2, path
    while out.exists():
        out, n = path.with_name(f"{path.stem}-{n}{path.suffix}"), n + 1
    return out


def to_merge(t: dict) -> bool:
    """It has stopped with work in its copy that isn't in the folder it came from, whether it finished or not."""
    return t["state"] in ("idle", "ready_for_review") and bool(t.get("branch") and t.get("holds"))


def gone(t: dict) -> bool:
    """Closed without a merge, or carried on by a new one: nothing to show."""
    return (t["state"] == "resolved" and not t.get("landed")) or bool(t.get("followed_by"))


def shown(agents: list[dict], since: float) -> list[dict]:
    """Those of `agents` the apps show in the Agents card (Crew.view), as they get them."""
    out, over = [], []
    for t in agents:
        if t["state"] in ("working", "landing") or to_merge(t):
            out.append(t)
        elif not gone(t) and (t.get("updated") or 0) > since:
            over.append(t)
    return [agent_view(t) for t in sorted(out + over[-SHOWN:], key=lambda t: t.get("created") or 0)]


def state_of(t: dict) -> str:
    """One word on how an agent stands, which is what its row's mark says."""
    if t["state"] in ("working", "landing"):
        return "working"
    if t.get("landed"):
        return "finished"  # all of it that counts, however it ended
    if t.get("question"):
        return "stopped"  # until it is answered (`question` in agent_view says what it asks)
    if t["state"] == "ready_for_review":
        return "review" if to_merge(t) else "finished"
    if str(t.get("error") or "").startswith("stopped"):
        return "stopped"
    if t.get("error") or (t.get("last_result") or {}).get("status") in ("failed", "blocked"):
        return "failed"
    return "review" if to_merge(t) else "finished"


def ended(t: dict) -> str:
    """How its work ended, also when that has been merged since."""
    return state_of({**t, "landed": 0})


def agent_view(t: dict) -> dict:
    """An agent as the apps get it."""
    from vision.models import model_label

    r = t.get("last_result") or {}
    return {
        "id": t["id"], "title": t.get("title") or "Agent", "state": state_of(t), "queued": bool(t.get("queued")), **({"gone": True} if gone(t) else {}),
        "model": model_label(t.get("model") or "") or t.get("model") or "", "effort": t.get("effort") or "",
        "task": _cut(t.get("objective"), 600), "activity": t.get("activity") or "", "steps": list(t.get("steps") or []),
        "tools": int(t.get("tools") or 0), "tokens_in": int(t.get("tokens_in") or 0), "tokens_out": int(t.get("tokens_out") or 0),
        "created": t.get("created") or 0, "began_at": t.get("began_at") or 0, "worked_s": t.get("worked_s") or 0, "updated": t.get("updated") or 0,
        "retry_at": t.get("retry_at") or 0, "branch": t.get("branch") or "", "merged": bool(t.get("landed")), "merging": t["state"] == "landing",
        "to_merge": to_merge(t),
        "summary": r.get("summary") or "", "changes": list(r.get("changes") or [])[:12], "checks": list(r.get("checks") or [])[:8],
        "findings": list(r.get("findings") or [])[:8], "error": "" if t.get("landed") else t.get("error") or "", "note": t.get("note") or "",
        "question": t.get("question") or "",  # it stopped with one, for its chat to answer (Conductor's only)
        # One of Conductor's on another computer (computers.py): which one, and that it has to be back before this one goes on.
        **({"computer": t["computer"]} if t.get("computer") else {}), **({"waits_on": t["waits_on"]} if t.get("waits_on") else {}),
    }


def waits_for(a: dict) -> str:
    """Why one that is to work isn't at it, "" when it is."""
    from vision.carry import when

    if a.get("waits_on"):
        return f"waits for {a['waits_on']} to be back"
    if (a.get("retry_at") or 0) > time.time():
        return f"out of usage, goes on {when(a['retry_at'])}"
    return "waiting for one of the others to finish" if a.get("queued") else ""


def line_of(a: dict) -> str:
    """An agent (as GET /chats/{id}/agents gives it) in one line, for `vision agent --list`."""
    how = {"review": f"done, to merge from {a['branch']}", "working": waits_for(a) or a.get("activity") or "working"}
    stands = how.get(a["state"]) or ("merged" if a.get("merged") else a["state"] + (f", with work on {a['branch']}" if a.get("to_merge") else ""))
    return f"{a['id']}  {stands}  {a['title']}  ({a['model']}{', on ' + a['computer'] if a.get('computer') else ''})"


def report_text(a: dict) -> str:
    """An agent that has stopped, as `vision agent --wait` prints it."""
    r = a.get("result") or {}
    lines = [f"agent {a['id']}: " + ("done" if a["state"] in ("review", "finished") else a["state"])]
    if a.get("error") and a["error"] != r.get("summary"):
        lines.append(a["error"])
    if r.get("summary"):
        lines += ["", r["summary"].strip()]
    for title, key in (("Changed", "changes"), ("Checks", "checks"), ("Findings", "findings"), ("Decided", "decisions"), ("Files", "artifacts")):
        if items := [str(x).strip() for x in r.get(key) or [] if str(x).strip()]:
            lines += ["", f"{title}:"] + [f"- {x}" for x in items]
    if a.get("to_merge"):
        where = f" on {a['computer']}" if a.get("computer") else ""
        lines += ["", f"Its work is on the branch {a['branch']}{where}. To bring it in: vision agent --merge {a['id']}"]
    lines += ["", f"To go on with it: vision agent --continue {a['id']} \"message\""]
    return "\n".join(lines)


def stop_line(t: dict, brief: bool = False) -> tuple[str, bool]:
    """One line on an agent that stopped, and whether it failed. `brief`: only which one and how it ended."""
    r = t.get("last_result") or {}
    name, how = f"“{t.get('title') or t['id']}”", ended(t)
    if brief:
        return f"{name} " + ("has a question" if t.get("question") else {"failed": "couldn't finish", "stopped": f"was {t.get('error')}"}.get(how, "finished")), how == "failed"
    if t.get("question"):
        return f"{name} has a question: {_cut(t['question'], 240)}", False
    if how == "failed":
        return f"{name} couldn't finish: {_cut(t.get('error') or r.get('summary') or 'it failed.', 240)}", True
    if how == "stopped":
        return f"{name} was {t['error']}", False
    return f"{name} finished: {_cut(r.get('summary') or 'no summary.', 240)}", False


def report_message(due: list[dict], step: int, working: list[str], goal: bool = False) -> str:
    """The turn that brings a chat the agents that stopped: a line the apps show as a note, then their results as data.
    `step` counts these turns since the user last spoke: past REPORTS the chat is told to stop and ask, unless a /goal
    is what keeps it going."""
    from vision.projects import REPORT_CLOSE, REPORT_OPEN, REPORT_PREFIX

    lines = [stop_line(t) for t in due]
    if len(lines) == 1:
        head = "Agent " + lines[0][0]
    else:  # which ones and how they ended; the reply under it says what came of them
        head = f"{len(lines)} agents are back: " + " · ".join(line if failed else line.split(": ", 1)[0] for line, failed in lines)
    data = []
    for t in due:
        branch = t.get("branch") if to_merge(t) else ""  # (one that failed can have work there too)
        data.append({k: v for k, v in {
            "agent": t["id"], "title": t.get("title"), "state": ended(t), "branch": branch or None,
            "merge": "the user's to do: it waits for their review" if branch and t.get("review") else None,
            "folder": t.get("workdir"), "note": t.get("note") or None, "error": t.get("error") or None,
            "result": {k: v for k, v in (t.get("last_result") or {}).items() if v not in (None, [], "")} or None}.items() if v is not None})
    tail = ["This is from Vision, not the user's words. Check what came back before you rely on it."]
    if any(d.get("merge") for d in data):
        tail.append("Where it says the merge is the user's to do, look the work over and tell them what you found, but leave it unmerged: "
                    "it has a Merge button in the Agents card.")
    if any(d.get("branch") and not d.get("merge") for d in data):
        tail.append("Work on a branch isn't in the user's folder yet: look it over (`git diff HEAD...<branch>`), then bring it in with "
                    "`vision agent --merge <id>` (files it made for the user come along), or say what to change with `vision agent --continue <id> \"message\"`. Leave it unmerged when "
                    "the user wants to look first: it has a Merge button in the Agents card.")
    if working:
        tail.append("Still at work, and they report by themselves: " + "; ".join(working[:6]) + ".")
    if step > REPORTS and not goal:
        tail.append(f"This is report {step} in a row without a word from the user: don't start or continue any agent now. Tell them where "
                    "things stand and ask how to go on.")
    else:
        tail.append("Then go on with what the user asked for, or, if that's done, tell them in a line or two what came of it.")
    return f"{REPORT_PREFIX}{head}\n{REPORT_OPEN}\n{json.dumps(data, ensure_ascii=False, indent=1)}\n{REPORT_CLOSE}\n{' '.join(tail)}"


def home_for(folder: str, workdir: str) -> str:
    """The folder an agent is asked to work in, absolute (relative ones from the chat's). ValueError when there's none."""
    path = Path(workdir, os.path.expanduser(folder)) if folder else Path(workdir)
    if not path.is_dir():
        raise ValueError(f"no folder {folder or workdir}")
    return os.path.normpath(str(path))


class Crews:
    """Every chat's agents in one `vision serve` (`hub`), and their way back to their chat."""

    BATCH_S = 40.0   # with others still at work, those that stop near each other come back in one turn
    SOON_S = 1.5     # the last one back, or one that failed, after only this
    HEARD_S = 15.0   # `vision agent --wait` asked for an agent this lately: it takes the result itself
    SWEEP_S = 3600.0
    STALLED_S = 3.0  # after the model stopped an agent: whether its /goal is left waiting for nobody

    def __init__(self, hub):
        self.hub = hub
        self.all: dict[str, Crew] = {}   # chat id → its agents, made when first needed
        self.limits = SameLogin()
        self._heard: dict[str, float] = {}  # agent id → when --wait last asked for it
        self.bringing: set[str] = set()  # chats whose report is being put together (_bring)
        self._waits: dict[str, tuple[float, int]] = {}  # …and any --wait, one nobody hears any more too: (when, the reply it began in)
        self._lock = threading.RLock()
        self._swept = time.time()

    def of(self, chat, make: bool = False) -> Crew | None:
        with self._lock:
            crew = self.all.get(chat.id)
            if crew is None and make:
                crew = Crew(self.hub.cfg, chat.id, workdir=chat.workdir, base=lambda: chat.brain.cfg, limits=self.limits, title=lambda: chat.title or "",
                            order=lambda t: self.next_plan(chat, t), on_change=lambda t: self.changed(chat, t), on_stop=lambda t: self.stopped(chat, t))
                crew.on_halt = lambda t: self.halted(chat, t)
                crew.lock_for = self._land_lock
                self.all[chat.id] = crew
        return crew

    def next_plan(self, chat, thread: dict) -> dict | None:
        """The plan an agent of `chat` that ran out of usage goes on with: the next in the chat's order that it hasn't been
        on since it was last told something. None: it waits for the reset."""
        from vision import usageorder
        from vision.models import provider_for

        provider = provider_for(thread["model"])
        rows = usageorder.rows_for(self.hub.cfg, chat.when_out, chat.out_rows, provider)
        return usageorder.next_row(rows, provider, thread.get("account") or "", {tuple(x) for x in thread.get("tried") or []} | self.hub.plans_out())

    def _land_lock(self, folder: str) -> threading.Lock:
        return self.hub._land_locks.setdefault(os.path.normcase(os.path.realpath(folder)), threading.Lock())

    # Conductor has agents on other computers too (computers.py). What a Crew does for those here, a Computer does for those there.
    def far(self, chat) -> list:
        conductor = self._conductor(chat)
        return list(conductor.computers) if conductor is not None else []

    def hands(self, chat, t: dict):
        """Who looks after an agent of `chat`: its crew, or the computer the agent is on."""
        if not t.get("machine"):
            return self.of(chat)
        computer = conductor.computers.of(t) if (conductor := self._conductor(chat)) else None
        if computer is None:
            raise ValueError("the computer it was on isn't linked any more")
        return computer

    def agents(self, chat) -> list[dict]:
        crew = self.of(chat)
        return [*(crew.list() if crew is not None else []), *(t for c in self.far(chat) for t in c.list())]

    def unreported(self, chat) -> list[dict]:
        crew = self.of(chat)
        return [*(crew.unreported() if crew is not None else []), *(t for c in self.far(chat) for t in c.unreported())]

    def mark_reported(self, chat, ids) -> None:
        ids = list(ids)
        for hands in (self.of(chat), *self.far(chat)):
            if hands is not None:
                hands.mark_reported(ids)

    def view(self, chat) -> list[dict]:
        return shown(self.agents(chat), chat.spoke_at)

    def busy(self, chat) -> int:
        return sum(hands.busy() for hands in (self.of(chat), *self.far(chat)) if hands is not None)

    # -- what the chat's model (`vision agent`) and the apps ask for; all of it off the event loop
    def start(self, chat, body: dict) -> dict:
        """A new agent of `chat`: {task, title?, model?, effort?, folder?, edits? (default true), own? (default true: a copy
        of the repository when it edits)}. ValueError says why not."""
        from vision import providers
        from vision.chatagents import blocked, label_of
        from vision.models import find, provider_for, provider_label

        task = str(body.get("task") or "").strip()
        if not task:
            raise ValueError("say what it should do")
        cfg = chat.brain.cfg
        if cfg.mode == "plan":
            raise ValueError("this chat is in plan mode: agents start once the plan is approved")
        model = str(body.get("model") or "") or cfg.model
        if model != cfg.model and (known := find(model)) is not None:
            model = known.alias
        provider = provider_for(model)
        if why := blocked(model, cfg.denied_tools, own=chat.brain.provider):
            raise ValueError(why)
        conductor = self._conductor(chat)
        if conductor:
            there, folder = conductor.computers.where(str(body.get("folder") or ""))
            if there is not None:
                label = label_of(task, str(body.get("title") or ""))
                t = there.start({"task": task, "title": label, "folder": folder, "model": model, "effort": str(body.get("effort") or "").lower(),
                                 "edits": body.get("edits") is not False, "own": body.get("own") is not False, "named": bool(body.get("model"))})
                chat.log(f"agent {t['id']} started {t['title']!r} on {there.name}")
                conductor.began(t["id"])
                return t
            body = {**body, "folder": folder}
        if provider != chat.brain.provider and (provider not in {p.name for p in providers.enabled(self.hub.cfg)} or not providers.ready(provider, self.hub.cfg)):
            raise ValueError(f"{provider_label(provider)} isn't set up here")
        home = home_for(str(body.get("folder") or ""), chat.workdir)
        crew = self.of(chat, make=True)
        t = crew.start(task, title=label_of(task, str(body.get("title") or "")), model=model, effort=str(body.get("effort") or "").lower(),
                       edits=body.get("edits") is not False, own=body.get("own") is not False, home=home,
                       keep={"review": True, "may_ask": True} if conductor else None, tid=str(body.get("id") or ""))
        chat.log(f"agent {t['id']} started {t['title']!r}" + (f" on {t['branch']}" if t.get("branch") else ""))
        if conductor:
            conductor.job_started(t)
            conductor.began(t["id"])
        return t

    def _conductor(self, chat):
        """Conductor (conductor.py) when `chat` is its chat, else None."""
        return self.hub.conductor_of(chat) if hasattr(self.hub, "conductor_of") else None

    def find(self, chat, ref: str) -> dict:
        whole, hits = (ref or "").strip().lower(), []
        for hands in (self.of(chat), *self.far(chat)):
            if hands is not None and (t := hands.find(ref)) is not None:
                if t["id"] == whole:
                    return t
                hits.append(t)
        if len(hits) > 1:
            raise ValueError(f"{ref!r} fits more than one agent")
        if not hits:
            raise KeyError(ref)
        return hits[0]

    def tell(self, chat, ref: str, text: str, by_chat: bool = False) -> dict:
        """`by_chat`: in the words of the chat's model. A yes of its own allows an agent nothing: only one it passes on in a
        turn that is the user's."""
        t = self.find(chat, ref)
        was_at_it, stopped = t["state"] == "working", float(((t.get("runs") or [{}])[-1]).get("at") or 0)
        t = self.hands(chat, t).tell(t["id"], text, users=not by_chat or chat.users_turn())
        if by_chat and not was_at_it and (conductor := self._conductor(chat)):
            conductor.began(t["id"], stopped)
        chat.log(f"agent {t['id']} told: {text.strip()[:80]}")
        return t

    def stop(self, chat, ref: str, by_chat: bool = False) -> dict:
        t = self.find(chat, ref)
        return self.hands(chat, t).stop(t["id"], "coordinator" if by_chat else "")

    def merge(self, chat, ref: str, by_chat: bool = False) -> dict:
        """`by_chat`: the chat's model, which may bring a branch into the folder but not merge a pull request, nor what the
        user has just put away."""
        before = self.find(chat, ref)
        if by_chat and gone(before) and (before.get("closed_by_user") or 0) > chat.spoke_at:
            raise ValueError("the user closed it without merging: leave it, unless they ask for it")
        if by_chat and before.get("review") and (conductor := self._conductor(chat)):
            conductor.may_merge()  # when the user has just said so
        elif by_chat and before.get("review"):
            raise ValueError("this one is the user's to merge (it is from a scout that waited for their review): it has a Merge button "
                             "in the Agents card")
        t = self.hands(chat, before).land(before["id"], pulls=not by_chat)
        if before.get("landed"):
            return t
        chat.log(f"agent {t['id']} merged")
        if not by_chat:
            chat.tell_model(f"The user merged the work of the agent “{t['title']}” ({t['id']}).")
        self._settled(chat, t, by_chat)
        return t

    def _settled(self, chat, t: dict, by_chat: bool) -> None:
        """Merged or put away before the chat heard of it: the user's click doesn't take the report from it, which it may be
        waiting for. The chat's own model knows."""
        if by_chat:
            self.mark_reported(chat, [t["id"]])
        elif t.get("reported") is False:
            self.report_soon(chat, self.SOON_S)

    def close(self, chat, ref: str, by_chat: bool = False) -> dict:
        before = self.find(chat, ref)
        hands = self.hands(chat, before)
        if not (by_chat or before.get("machine")):  # (there it is written down by Helping._close)
            hands.store.update(before["id"], closed_by_user=time.time())
        t = hands.resolve(before["id"], "coordinator" if by_chat else "")
        self._settled(chat, t, by_chat)
        if not by_chat:
            where = f" without merging it; its work is on the branch {t['branch']}." if t.get("branch") and not t.get("landed") else "."
            chat.tell_model(f"The user closed the agent “{t['title']}” ({t['id']})" + where)
        return t

    def wait(self, chat, ref: str) -> dict:
        """How it stands, for `--wait`: once it has stopped the asker has its result, so no turn brings it again. Not for one
        left behind by a reply that is over: nobody reads what that prints."""
        t = self.find(chat, ref)
        now = time.time()
        last, reply = self._waits.get(t["id"], (0.0, 0))
        reply = reply if now - last < self.HEARD_S else chat.reply_no
        self._waits[t["id"]] = (now, reply)
        if chat.busy and reply == chat.reply_no:
            self._heard[t["id"]] = now
            if t["state"] not in ("working", "landing") and t.get("reported") is False:
                self.mark_reported(chat, [t["id"]])
        return t

    def diff(self, chat, ref: str, path: str = "") -> dict:
        """What merging it would bring in, as a thread's …/diff."""
        t = self.find(chat, ref)
        if not t.get("branch"):
            raise ValueError("it worked in the folder itself, so there's no branch to compare")
        if t.get("machine"):
            return self.hands(chat, t).diff(t["id"], path)
        return branch_diff(self.of(chat).home_of(t), t["branch"], path)

    def history(self, chat, ref: str) -> list[dict]:
        t = self.find(chat, ref)
        return self.hands(chat, t).history(t["id"]) if t.get("machine") else thread_history(t)

    def session(self, chat, ref: str, **which) -> dict:
        """What it has been doing, call by call (worklog.view)."""
        from vision import worklog

        t = self.find(chat, ref)
        return self.hands(chat, t).session(t["id"], **which) if t.get("machine") else worklog.view(t, **which)

    def usage_back(self, provider: str, account: str, model: str = "") -> None:
        """A login has usage again, whatever an agent was told: a banked reset, more bought, or a chat's own reply went through
        on it (on `model`). Those waiting for it go on. Off the event loop."""
        self.limits.clear((provider, account), model)
        for crew in list(self.all.values()):
            crew.go_on((provider, account), model)

    def got_through(self, chat) -> None:
        """A reply of `chat` went through on its own plan (on the event loop)."""
        from vision import accounts

        provider = chat.brain.provider
        login = provider, accounts.resolve(provider, chat.cfg.brain.account) if accounts.supported(provider) else ""
        waiting = any(self.limits.whose(t) == login for crew in list(self.all.values()) for t in crew.list() if t.get("retry_at"))
        if waiting or any(k[:2] == login for k in list(self.limits.until)):
            threading.Thread(target=self.usage_back, args=(*login, chat.cfg.brain.model or ""), daemon=True, name="crew-usage").start()

    # -- what happens to them (called from their workers' threads)
    def changed(self, chat, t: dict) -> None:
        if not chat.closed:
            if conductor := self._conductor(chat):
                conductor.follow(t)
            chat.post({"type": "crew", "agent": agent_view(t)})

    def stopped(self, chat, t: dict) -> None:
        crew = self.of(chat)
        if (conductor := self._conductor(chat)) and conductor.not_done(t):
            return
        if crew is not None:
            crew.handing.pop(t["id"], None)
        if conductor and conductor.away:
            conductor.touch()  # the Conductor it works for is told, which has it from here on
            return
        self.back(chat, t)

    def back(self, chat, t: dict) -> None:
        """An agent has stopped and is to be reported: now, or together with the others."""
        soon = state_of(t) == "failed" or t.get("question") or not self.busy(chat)
        self.report_soon(chat, self.SOON_S if soon else self.BATCH_S)

    def halted(self, chat, t: dict) -> None:
        """Stopped on purpose. The chat's model hears of the user's own stop with their next message, or at once when a
        /goal is waiting on that agent."""
        conductor = self._conductor(chat)
        if chat.closed or (conductor and conductor.away):
            return
        if not t.get("error", "").startswith(Crew.STOPPED["hand"]):
            if chat.goal is not None:  # the model did, and its reply may have ended before the agent had: the goal waits on nobody then
                self._later(self.STALLED_S, self._stalled, chat, t["id"])
        elif chat.goal is not None:
            self.hands(chat, t).unreport(t["id"])
            self.report_soon(chat, self.SOON_S)
        else:
            chat.tell_model(f"The user stopped the agent “{t['title']}” ({t['id']}).")

    def _stalled(self, chat, aid: str) -> None:
        if chat.closed or chat.busy or chat._pending or chat.goal is None or chat.carry is not None or self.busy(chat):
            return
        if (t := next((t for t in self.agents(chat) if t["id"] == aid), None)) is not None and t["state"] == "idle":
            self.hands(chat, t).unreport(aid)
            self.report(chat)

    def report_soon(self, chat, delay: float) -> None:
        self._later(delay, self.report, chat)

    def _later(self, delay: float, fn: Callable, *args) -> None:
        loop = self.hub.loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(lambda: loop.call_later(delay, fn, *args))

    def report(self, chat) -> None:
        """On the event loop: a turn for every agent of `chat` that stopped and hasn't been told of. A chat that's replying,
        or waiting for usage, gets it afterwards (run_turn's end and tick ask again)."""
        crew, conductor = self.of(chat), self._conductor(chat)
        if conductor:
            if conductor.away:
                return  # they work for the Conductor on another computer
            conductor.caught_up()
        if not self._free(chat):
            return
        now, handing = time.time(), crew.handing if crew is not None else {}
        due = [t for t in self.unreported(chat) if now - self._heard.get(t["id"], 0) > self.HEARD_S and t["id"] not in handing]
        if conductor and chat.goal is None and (merged := [t["id"] for t in due if t.get("landed")]):
            self.mark_reported(chat, merged)  # the user has merged it already: there is nothing left to check, and its model knows (merge)
            due = [t for t in due if t["id"] not in merged]
        if not due:
            return
        if not conductor and (owner := next((c for c in list(self.hub.links.values())
                                             if c.session_id and (c.provider, c.session_id) == (chat.provider, chat.session_id)), None)):
            self.tell_terminal(chat, owner)
            return
        working = [t["title"] for t in self.agents(chat) if t["state"] == "working"]
        if conductor:
            self._bring(chat, conductor, due, working)
            return
        spoken = chat.on_call()  # said in a line by the call's model, as a scout's report is
        self._report_in(chat, due, report_message(due, chat.auto_steps + 1, working, chat.goal is not None), spoken, voice=spoken)

    def _free(self, chat) -> bool:
        """Whether a report can go in now."""
        return not (chat.closed or chat.busy or chat._pending or chat.carry is not None or self.hub.restarting or self.hub.restart_wanted)

    def _report_in(self, chat, due: list[dict], text: str, speak: bool, voice: bool) -> None:
        chat.auto_steps += 1
        chat.log(f"{len(due)} agent{'s' if len(due) != 1 else ''} back")
        chat.queue(text, speak=speak, voice=voice)
        self.mark_reported(chat, (t["id"] for t in due))

    def _bring(self, chat, conductor, due: list[dict], working: list[str]) -> None:
        """Conductor's: it goes over the work before the user hears of it, so its own model answers, on a call too. What it is
        given to do that takes git and the notebook, so it is put together on a thread, and goes in if the chat is still free
        by then and none of these agents has gone on."""
        from vision.conductor import run_key

        loop = self.hub.loop
        if chat.id in self.bringing or loop is None:
            return
        self.bringing.add(chat.id)
        step, goal = chat.auto_steps + 1, chat.goal is not None

        def call_off() -> None:
            try:
                conductor.not_brought(due)
            except OSError as e:
                chat.log(f"conductor: {e}")
            finally:
                self.bringing.discard(chat.id)
                self.report_soon(chat, self.SOON_S)

        def go_in(text: str) -> None:
            stand = {t["id"]: run_key(t) for t in self.unreported(chat)}
            if not self._free(chat) or any(stand.get(t["id"]) != run_key(t) for t in due):
                threading.Thread(target=call_off, daemon=True, name="crew-report").start()
                return
            try:
                self._report_in(chat, due, text, chat.on_call(), voice=False)
            finally:
                self.bringing.discard(chat.id)

        def put_together() -> None:
            try:
                text = conductor.report(due, step, working, goal)
                loop.call_soon_threadsafe(go_in, text)
            except Exception as e:  # noqa: BLE001  (tick tries again; a closed loop: Vision is stopping)
                self.bringing.discard(chat.id)
                chat.log(f"an agent's report didn't go in: {e}")
        threading.Thread(target=put_together, daemon=True, name="crew-report").start()

    def tell_terminal(self, chat, owner) -> None:
        """The conversation is open in a terminal now (`owner`), and two at work in one session would clash: what is still to be
        said of its agents is said there."""
        crew = self.of(chat)
        due = crew.unreported() if crew is not None else []
        for t in due:
            owner.remind("Agent " + stop_line(t)[0] + (f" Its work is on the branch {t['branch']}." if to_merge(t) else ""))
        if due:
            crew.mark_reported(t["id"] for t in due)

    def tick(self) -> None:
        """On the event loop, every few seconds: reports still owed (the chat was busy, or Vision restarted), and now and
        then the sweep of agents long finished without changes."""
        now = time.time()
        sweep = now - self._swept > self.SWEEP_S
        for cid, crew in list(self.all.items()):
            chat = self.hub.chats.get(cid)
            if chat is None:
                continue
            if any(now - (t.get("updated") or 0) > self.BATCH_S for t in self.unreported(chat)):
                self.report(chat)
            if crew.overdue():
                threading.Thread(target=crew._wake, daemon=True, name="crew-wake").start()
            if sweep:
                threading.Thread(target=crew.sweep, daemon=True, name="crew-sweep").start()
        if sweep:
            self._swept = now

    # -- the server starting and stopping, a chat closing
    @staticmethod
    def at_work(cid: str) -> bool:
        """Whether a chat being brought back has agents that go on too, before they do (restore)."""
        from vision.runs import ThreadStore

        return any(t["state"] == "working" for t in ThreadStore(CREW_DIR / cid).list())

    def restore(self, only: str = "") -> None:
        """At start-up: agents that were at work pick their sessions back up. `only`: those of one chat, opened later."""
        try:
            kept = sorted(p.name for p in CREW_DIR.iterdir() if (p / "threads.json").is_file())
        except OSError:
            return
        for cid in kept:
            chat = self.hub.chats.get(cid)
            if chat is None or chat.source != "server" or (only and cid != only):
                continue  # another Vision has it, or it was closed with work left on a branch
            crew = self.of(chat, make=True)
            if crew.busy() or any(t["state"] == "landing" for t in crew.list()):
                chat.log("resuming its agents")
                crew.restore()

    def suspend(self) -> None:
        for crew in list(self.all.values()):
            crew.suspend()

    def disband(self, chat) -> None:
        """`chat` is closed: its agents stop, and what they made that is nowhere else stays on its branch."""
        with self._lock:
            crew = self.all.pop(chat.id, None)
        if crew is None:
            return

        def go() -> None:
            kept = crew.disband()
            if kept:
                self.hub.log(f"[{chat.id[:4]}] closed with work left in {', '.join(kept)}")
                self.hub.post({"type": "toast", "text": f"Unmerged work is kept in {', '.join(kept)}"})
            elif not crew.busy():
                shutil.rmtree(crew.folder, ignore_errors=True)
        threading.Thread(target=go, daemon=True, name="crew-disband").start()
