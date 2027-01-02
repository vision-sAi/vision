"""Project threads: work that belongs to a project, not to a turn.

A thread is one supervised worker (supervisor.py) with its own provider session. It starts outside any
chat turn, keeps going while nobody is looking, and can be handed more work after it stops: while its
session is still light the follow-up goes into it, so it carries on from what it already knows.

Each project keeps its threads in <project folder>/threads.json:
{id, project, title, objective, state, queued, edits, run_id, provider, model, effort, session_id,
workdir, branch, worktree, created, updated, activity, tools, last_result, question, error, runs: [RUN],
tokens_in / tokens_out (read, the cache included, and written; live while it works), worked_s (time spent working
in goes that ended), began_at (when the go under way began, else 0), context_tokens (its context when the last go ended), brief (the context it started with), note,
follows / followed_by (the closed thread it carries on from, the one that carried it on), landed (when it was),
allowed (calls the user approved, each let through once: a scout's approvals, projects.py)}
A RUN is one start, continuation or resume: {at, kind, status, summary, findings, changes, duration_s,
tokens_in, tokens_out}, the newest last and at most RUN_LOG of them.

Usage: a go runs until its work is done, however long that takes; only one that has gone silent for QUIET_S is
stopped, which leaves it ready for review when it has committed something. A follow-up to a thread whose context grew past
FRESH_CONTEXT, whose session has had SESSION_GOES goes, or that has sat STALE_S starts a fresh session with
a short handover (its brief, latest result, earlier goes, files touched) instead of rereading the old one.
A closed thread isn't reopened: a message to it starts a new thread (`follows` it) with that handover, and
`sweep()` closes threads that finished without changes and sat CLOSE_IDLE_S.

States: working (a worker is at it, or `queued` for a slot), ready_for_review
(finished with changes), landing (its branch being merged into the project's folder),
idle (finished without changes, failed or stopped: it can be continued), resolved (closed by the user,
landed or swept; a message starts a new thread after it).

When a thread stops it's marked `reported: false` until the project's coordinator has had a report turn
about it (server.py), so a report owed when Vision stops is still made after the restart. A result's
`decisions` go into the project memory (projects.py), and its `artifacts` into the project's Library. Every
change of state is a line in the project's activity log (projects.log_activity), for the apps' scout page.

Pausing a project (`pause`) stops its workers and leaves their threads `working` and `paused`; nothing
starts until `resume`, which carries each on in its own session.

With the project's `isolation = "worktree"` and a folder in a git repo, a thread that may edit gets a
git worktree of its own on a branch of its own (vision/<project>/<thread>), so threads never trip over
each other's files; read-only threads share the project's folder. A worktree is only removed when its
thread is resolved with nothing in it that isn't on another branch already.

A restart doesn't wait for threads (they may run for hours): `suspend()` stops the workers and leaves
their records `working`, and the next process's `restore()` picks each up in its own session.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from vision.config import DATA_DIR

WORKTREE_DIR = DATA_DIR / "worktrees"
STATES = ("working", "ready_for_review", "landing", "idle", "resolved")
RUN_LOG = 30
QUIET_S = 4 * 3600  # a go has no time limit; one with no tool call for this long is taken for hung and stopped
SUMMARY_CHARS = 300
FINDING_CHARS = 200
PAUSED_MESSAGE = ("The user paused the project while you were working and has now resumed it. Check where your work "
                  "stands (a command may have been cut off), carry on with the task, then return the result.")
# A follow-up starts a fresh session, handed what the thread did, once the last go ended with more than
# this in its context: carrying a bloated conversation on is the other way a thread eats a plan.
FRESH_CONTEXT = 120_000
# So does one whose session has had SESSION_GOES goes already, or has sat STALE_S since its last (its prompt
# cache long gone, carrying on would reread all of it at full price). An answer to the thread's own question
# always goes into the session that asked it.
SESSION_GOES = 6
STALE_S = 12 * 3600
# A thread that finished without changes (a look, an answer) and has sat this long is closed, not kept
# open to be reused; a message to a closed thread starts a new one, handed what the old one did.
CLOSE_IDLE_S = 24 * 3600
HANDOVER_FILES = 12
HANDOVER_COMMITS = 8
CUT_OFF = ("stopped_at_limit", "switched")  # a go's status in the run log when a limit or a model switch ended it
# What a thread stopped on purpose says of itself, by who stopped it: the user (an app's Stop, `vision thread
# stop` in a terminal) or its scout. The scout carries on threads that stall, never one stopped by hand.
STOPPED = {"hand": "stopped by hand", "coordinator": "stopped by its scout"}
DIFF_FILES = 200
PATCH_CHARS = 60_000
# A thread never stops to ask the user: one that asks anyway is sent on with this, at most UNASKED times a go,
# and then stops with what it has (_record). One started with `may_ask` (Conductor's agents) stops with its question.
UNASKED = 2
NOBODY_MESSAGE = ("Nobody is there to answer. If it's a choice, make the sensible one and note it in `decisions`. If it's something you "
                  "may not run, skip it and list it in `findings`. Finish everything else and return your result; if the task "
                  "can't be finished without it, return status blocked and say why.")


# The apps show a worker's session as it goes (worklog.py), where "cd … && python3 - <<'EOF'" says nothing to anybody.
FOLLOWED = ("The user can follow your session as it happens. So, as the one exception to not narrating, say in one short plain sentence what you are "
            "about to do and why before each new part of the work (not before every call), and give a shell command its `description` where the tool "
            "takes one. Your result still goes in the JSON object alone.")


def followed(thread: dict) -> list[str]:
    """Only for those whose session can be read, which also keep their result apart from what they say on the way to it."""
    from vision.worklog import READS

    return [FOLLOWED] if (thread.get("provider") or "claude") in READS else []


def make_worker(base, workdir: str, model: str | None, effort: str | None, denied: list[str] | None, note: str = ""):
    """A task-mode worker brain on a copy of `base` (a BrainConfig): the model and effort asked for, the
    approval-only rules on its deny list, `note` added to its prompt, working in `workdir`. The voice
    conversation's supervised runs and project threads both get theirs here."""
    from vision.brain import create_brain
    from vision.supervisor import worker_config

    cfg = worker_config(base, model, effort, denied)
    if note:
        cfg.thread_note = note
    worker = create_brain(cfg, voice_mode=False)
    worker.task_mode = True
    worker.workdir = workdir
    return worker


def thread_state(run) -> str:
    """A thread's state from its supervisor run's."""
    if run.state in ("queued", "starting", "running"):
        return "working"
    if run.state == "completed" and (run.result or {}).get("changes"):
        return "ready_for_review"
    return "idle"


def session_goes(thread: dict) -> int:
    """The goes a thread's current session has had: its runs back to the newest that began a session."""
    n = 0
    for r in reversed(thread.get("runs") or []):
        n += 1
        if r.get("kind") == "start":
            break
    return n


def slug(text: str, n: int = 32) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:n].rstrip("-") or "work"


def _cut(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _git(*args: str, cwd: str, timeout: float = 60) -> subprocess.CompletedProcess:
    # Git writes UTF-8 whatever the system's own encoding is (names of branches and files, commit messages), names as they are.
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)


GIT_LONG_S = 1800  # a checkout or a merge: a big repository, or hooks that install and build


def git_root(path: str) -> str:
    """The top of the git repo `path` is in, "" when it isn't in one with a commit to branch from."""
    try:
        top = _git("rev-parse", "--show-toplevel", cwd=path)
        head = _git("rev-parse", "--verify", "HEAD", cwd=path)
    except (OSError, subprocess.SubprocessError):
        return ""
    # normpath: git on Windows writes C:/..., where every other path Vision holds is C:\...
    return os.path.normpath(top.stdout.strip()) if top.returncode == 0 and head.returncode == 0 else ""


def add_worktree(workdir: str, dest: Path, branch: str) -> tuple[str, str]:
    """A worktree of `workdir`'s repo at `dest` on a new `branch` from HEAD. Returns (the folder to work
    in: the same place inside the repo as `workdir`, the branch). Raises RuntimeError."""
    root = git_root(workdir)
    if not root:
        raise RuntimeError("not a git repo with a commit")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        done = _git("worktree", "add", "-b", branch, str(dest), "HEAD", cwd=root, timeout=GIT_LONG_S)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError, subprocess.SubprocessError):  # nothing half made stays behind
            _git("worktree", "remove", "--force", str(dest), cwd=root)
            _git("branch", "-D", branch, cwd=root)
        raise RuntimeError("git took too long to make a copy") from None
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip().splitlines()[-1] if (done.stderr or done.stdout).strip() else "git worktree add failed")
    rel = os.path.relpath(os.path.realpath(workdir), os.path.realpath(root))
    return (str(dest) if rel == "." else str(dest / rel)), branch


def branch_tip(workdir: str, branch: str, worktree: str = "") -> str:
    """Read the local branch (never a same-named tag) and check that this is still its worktree."""
    ref = f"refs/heads/{branch}"
    args = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    local = _git(*args, "--verify", ref, cwd=workdir)
    if local.returncode or len(local.stdout.splitlines()) != 2:
        raise RuntimeError(f"couldn't find the local branch {branch}")
    common, tip = local.stdout.splitlines()
    if worktree:
        if not os.path.isdir(worktree):
            raise RuntimeError("the thread's worktree is missing")
        here = _git(*args, "--show-toplevel", "--symbolic-full-name", "--verify", "HEAD", cwd=worktree)
        paths = here.stdout.splitlines()
        if (here.returncode or len(paths) != 3 or paths[2] != ref or not os.path.samefile(paths[0], common)
                or not os.path.samefile(paths[1], worktree)):
            raise RuntimeError(f"the thread's worktree changed or is no longer on {branch}")
    return tip


def remove_worktree(worktree: str, branch: str, *, merged_tip: str = "", workdir: str = "", keep_branch: bool = False) -> str:
    """Remove a thread's worktree and branch when nothing in them would be lost: no uncommitted changes
    and no commits that no other branch has. A confirmed merge covers only `merged_tip`. `keep_branch`: only the
    worktree goes, so what is committed stays."""
    if not worktree or not os.path.isdir(worktree):
        return "the thread's worktree is missing" if merged_tip else ""
    try:
        dirty = _git("status", "--porcelain", cwd=worktree)
        if dirty.returncode != 0:
            return "git couldn't read it"
        if dirty.stdout.strip():
            return "it has uncommitted changes"
        # Asked of the repository itself: a submodule's, or a bare one's, isn't in the folder that is checked out.
        common = _git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=worktree).stdout.strip()
        if not common:
            return "git couldn't read it"
        tip = branch_tip(workdir or common, branch, worktree)
        if merged_tip and tip != merged_tip:
            return f"{branch} changed during merge"
        if not merged_tip and not keep_branch:
            ahead = count_ahead(worktree, branch)
            if ahead is None:
                return f"git couldn't compare {branch}"
            if ahead:
                return f"{branch} has commits that aren't merged anywhere"
        record = _git("rev-parse", "--absolute-git-dir", cwd=worktree).stdout.strip()
        if _git(f"--git-dir={common}", "worktree", "remove", worktree, cwd=common, timeout=GIT_LONG_S).returncode != 0:
            if not record or os.path.isdir(record):
                return "git wouldn't remove it"
            shutil.rmtree(worktree, ignore_errors=True)  # it is gone for git: a process left standing in the folder keeps only that
        # Even after removal a writer can advance the branch. Delete only the commit we checked.
        if not keep_branch and _git(f"--git-dir={common}", "update-ref", "-d", f"refs/heads/{branch}", tip, cwd=common).returncode:
            return f"couldn't remove {branch} safely, check its latest commits"
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as e:
        return str(e)
    return ""


def uncommitted(worktree: str) -> str:
    """Why a thread's work can't be merged yet: changes in its worktree it hasn't committed ("" when there are none)."""
    if worktree and os.path.isdir(worktree):
        mine = _git("status", "--porcelain", "--untracked-files=no", cwd=worktree)
        if mine.returncode:
            return "git couldn't read the thread's worktree"
        if mine.stdout.strip():
            return "the thread has uncommitted changes in its worktree: tell it to commit them first"
    return ""


def merge_branch(workdir: str, branch: str, worktree: str = "", *, tip: str = "") -> str:
    """Merge `branch` into whatever `workdir`'s repo has checked out (a merge commit, so it can be undone
    in one step). Refuses when either side has uncommitted changes; a conflict is aborted, leaving
    everything as it was. Returns "" when merged, else why not. Raises RuntimeError for no repo."""
    root = git_root(workdir)
    if not root:
        raise RuntimeError("the project's folder isn't a git repo")
    if why := uncommitted(worktree):
        return why
    dirty = _git("status", "--porcelain", "--untracked-files=no", cwd=root)
    if dirty.returncode != 0:
        return "git couldn't read the project's folder"
    if dirty.stdout.strip():
        return "the project's folder has uncommitted changes: commit or stash them first"
    current = branch_tip(root, branch, worktree)
    if tip and current != tip:
        return f"{branch} changed during merge"
    base = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=root).stdout.strip() or "HEAD"
    ahead = _git("rev-list", "--count", f"HEAD..{current}", cwd=root)
    if ahead.returncode == 0 and int(ahead.stdout.strip() or 0) == 0:
        return f"{branch} has nothing that isn't on {base} already"
    try:
        done = _git("merge", "--no-ff", "--no-edit", "-m", f"Merge {branch}", current, cwd=root, timeout=GIT_LONG_S)
    except subprocess.TimeoutExpired:  # a hook that never came back
        if _git("merge-base", "--is-ancestor", current, "HEAD", cwd=root).returncode == 0:
            return ""  # …after the merge itself was made
        if _git("merge", "--abort", cwd=root).returncode != 0:
            _git("reset", "--merge", cwd=root)
        return "git took too long to merge it, so it was undone"
    if done.returncode != 0:
        conflicts = _git("diff", "--name-only", "--diff-filter=U", cwd=root).stdout.splitlines()
        _git("merge", "--abort", cwd=root)
        if conflicts:
            return (f"it conflicts with {base} in " + ", ".join(conflicts[:8]) + (" and more" if len(conflicts) > 8 else "")
                    + f": tell the thread to merge {base} into its branch and resolve them")
        if in_the_way := [line.strip() for line in done.stderr.splitlines() if line.startswith("\t")]:  # as git lists them
            return ("new files in the project's folder that aren't committed are in its way: " + ", ".join(in_the_way[:4])
                    + (" and more" if len(in_the_way) > 4 else "") + ": move or commit them first")
        return (done.stderr or done.stdout).strip().splitlines()[-1] if (done.stderr or done.stdout).strip() else "git merge failed"
    return ""


def worked(thread: dict, until: float | None = None) -> float:
    """Seconds a thread has spent working, all its goes told, the one under way counted up to `until` (now)."""
    began = float(thread.get("began_at") or 0)
    going = max(0.0, (time.time() if until is None else until) - began) if began else 0.0
    return round(float(thread.get("worked_s") or 0) + going, 1)


def count_ahead(worktree: str, branch: str) -> int | None:
    """Commits on a thread's `branch` that no other branch has, None when git couldn't say: then nothing of it may go."""
    try:
        ahead = _git("rev-list", "--count", f"refs/heads/{branch}", "--not", f"--exclude={branch}", "--branches", cwd=worktree)
        return int(ahead.stdout.strip()) if ahead.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def commits_ahead(worktree: str, branch: str) -> int:
    """…what it has committed of its own, 0 when there is nothing to read."""
    if not worktree or not branch or not os.path.isdir(worktree):
        return 0
    return count_ahead(worktree, branch) or 0


def branch_commits(workdir: str, branch: str, n: int = HANDOVER_COMMITS) -> list[str]:
    """The newest `n` commits `branch` has that `workdir`'s checked-out branch hasn't, as their subject
    lines, newest first ([] when there's no repo or branch)."""
    root = git_root(workdir) if workdir and branch else ""
    if not root:
        return []
    try:
        log = _git("log", f"-n{n}", "--format=%s", f"HEAD..{branch}", cwd=root)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in log.stdout.splitlines() if line.strip()] if log.returncode == 0 else []


def has_worked(thread: dict) -> bool:
    """Whether a thread has ever had a go, finished or cut off: one that has is never "not started"."""
    return bool(thread.get("session_id") or thread.get("runs") or worked(thread) or thread.get("tokens_out"))


def branch_diff(workdir: str, branch: str, path: str = "") -> dict:
    """What landing `branch` would bring into `workdir`'s checked-out branch: {base, commits, files:
    [{path, added, removed}] (binary files count -1), more: files left out past DIFF_FILES}; with `path`,
    that one file's patch too ({patch, cut}). Raises RuntimeError when there's no repo or branch."""
    root = git_root(workdir)
    if not root:
        raise RuntimeError("the project's folder isn't a git repo")
    if _git("rev-parse", "--verify", branch, cwd=root).returncode != 0:
        raise RuntimeError(f"there's no branch {branch}")
    base = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=root).stdout.strip() or "HEAD"
    span = f"HEAD...{branch}"  # since they parted: what the branch adds, not what the base has moved on by
    commits = _git("rev-list", "--count", f"HEAD..{branch}", cwd=root)
    out: dict = {"base": base, "commits": int(commits.stdout.strip() or 0) if commits.returncode == 0 else 0, "files": [], "more": 0}
    for line in _git("diff", "--numstat", "-M", span, cwd=root).stdout.splitlines():
        added, removed, name = (line.split("\t", 2) + ["", ""])[:3]
        if " => " in name:  # a rename: {old => new} or old => new; the phone shows where it went
            name = re.sub(r"\{[^{}]* => ([^{}]*)\}", r"\1", name).split(" => ")[-1].replace("//", "/")
        out["files"].append({"path": name, "added": int(added) if added.isdigit() else -1,
                             "removed": int(removed) if removed.isdigit() else -1})
    out["files"].sort(key=lambda f: -(max(f["added"], 0) + max(f["removed"], 0)))
    out["more"] = max(0, len(out["files"]) - DIFF_FILES)
    out["files"] = out["files"][:DIFF_FILES]
    if path:
        patch = _git("diff", "-M", span, "--", path, cwd=root).stdout
        out["patch"], out["cut"] = patch[:PATCH_CHARS], len(patch) > PATCH_CHARS
    return out


CARRIED_ON = "Vision restarted: carry on where you were."


def _task_words(text: str) -> str:
    """A message Vision sent a thread's worker, in plain words."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return text
    if not isinstance(data, dict):
        return text
    kind = data.get("type")
    if kind == "vision_task":
        task = data.get("task") or {}
        parts = [str(task.get("objective") or "").strip()]
        if ctx := str(task.get("context") or "").strip():
            parts.append(ctx)
        return "\n\n".join(p for p in parts if p)
    if kind in ("vision_task_continue", "vision_task_update"):
        return str(data.get("message") or "")
    if kind == "vision_task_answer":
        return str(data.get("answer") or "")
    if kind == "vision_task_resume":
        return CARRIED_ON
    return ""  # vision_peer_started and the like: Vision's own business


def _result_words(text: str) -> str:
    """A result a thread's worker returned, in plain words."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return text
    if not isinstance(data, dict) or "summary" not in data:
        return text
    lines = [str(data.get("summary") or "").strip()]
    for label, key in (("Changed", "changes"), ("Checked", "checks"), ("Found", "findings"), ("Decided", "decisions")):
        if items := [str(x) for x in data.get(key) or [] if str(x).strip()]:
            lines.append(f"{label}:\n" + "\n".join(f"- {x}" for x in items))
    if q := str(data.get("question") or "").strip():
        lines.append(f"Asks: {q}")
    return "\n\n".join(x for x in lines if x)


def thread_history(thread: dict, limit: int = 200) -> list[dict]:
    """A thread's conversation as its provider keeps it ({role, text}, oldest first), in plain words: the
    task and messages it was given, the results it returned. [] when its session can't be read."""
    from vision.sessions import session_history

    sid = thread.get("session_id") or ""
    if not sid:
        return []
    try:
        messages = session_history(thread.get("provider") or "claude", sid, 0, include_context=True)
    except Exception:  # noqa: BLE001  (a store that can't be read: the run log tells the story instead)
        return []
    out = []
    for m in messages:
        text = (_task_words if m.get("role") == "user" else _result_words)(str(m.get("text") or "")).strip()
        if text:
            out.append({"role": m.get("role") or "assistant", "text": text})
    return out[-limit:]


def left_open(result: dict, question: str, made: bool) -> dict:
    """What a thread that still asked something stops with: its result, the question among its findings, and
    completed when it `made` something to review, else blocked."""
    return {**result, "status": "completed" if made else "blocked", "question": None,
            "findings": [*(result.get("findings") or []), f"Left open: {question}"]}


def _said(kind: str, message: str, yes: str | None) -> dict:
    """What a thread waits to be told. `yes`: which of its words are the user's, kept when that isn't all of them."""
    return {"kind": kind, "message": message, **({} if yes is None else {"yes": yes})}


def _left_open(thread: dict) -> dict:
    """A saved thread that was waiting on an answer, as one that has work to review or couldn't finish."""
    result = thread.get("last_result") or {}
    question = thread.get("question") or result.get("question") or "it had a question"
    made = bool(result.get("changes")) or bool(commits_ahead(thread.get("worktree") or "", thread.get("branch") or ""))
    return {**thread, "state": "ready_for_review" if made else "idle", "question": "", "error": "" if made else question,
            "last_result": left_open(result, question, made)}


class ThreadStore:
    """One project's threads.json. Safe to call from any thread."""

    def __init__(self, folder: Path):
        self.path = folder / "threads.json"
        self._lock = threading.Lock()
        self._threads: dict[str, dict] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        for t in data if isinstance(data, list) else []:
            if isinstance(t, dict) and t.get("id") and t.get("state") in STATES:
                self._threads[t["id"]] = t
            elif isinstance(t, dict) and t.get("id") and t.get("state") == "waiting_on_you":
                self._threads[t["id"]] = _left_open(t)  # from before threads stopped asking

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A temp file of its own each time: two stores on one project (the process before a restart and the
        # one after) saving at once would otherwise rename the same temp file out from under each other.
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(list(self._threads.values()), indent=1))
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def list(self) -> list[dict]:
        """Oldest first, as they were started."""
        with self._lock:
            return sorted((dict(t) for t in self._threads.values()), key=lambda t: t.get("created") or 0)

    def get(self, tid: str) -> dict | None:
        with self._lock:
            t = self._threads.get(tid)
            return dict(t) if t else None

    def find(self, ref: str) -> dict | None:
        """By id or the start of one; ValueError when the start fits several."""
        ref = (ref or "").strip().lower()
        with self._lock:
            if ref in self._threads:
                return dict(self._threads[ref])
            hits = [t for tid, t in self._threads.items() if ref and tid.startswith(ref)]
        if len(hits) > 1:
            raise ValueError(f"{ref!r} fits more than one thread")
        return dict(hits[0]) if hits else None

    def adopt(self, threads: list[dict]) -> None:
        """Take in records kept elsewhere, as they are (a scout's threads, when it becomes a chat)."""
        with self._lock:
            for t in threads:
                self._threads[t["id"]] = dict(t)
            self._save()

    def drop(self, ids: list[str]) -> None:
        """Forget threads that are over."""
        with self._lock:
            if [tid for tid in ids if self._threads.pop(tid, None) is not None]:
                self._save()

    def update(self, tid: str, **changes) -> dict:
        with self._lock:
            t = self._threads.setdefault(tid, {"id": tid})
            t.update(changes)
            t["updated"] = time.time()
            self._save()
            return dict(t)

    def log_run(self, tid: str, entry: dict, **changes) -> dict:
        """Add a go to the run log, with any `changes` in the same write: a go's end state and its log
        entry land together, so nobody reads a finished thread whose run isn't logged yet."""
        with self._lock:
            t = self._threads.setdefault(tid, {"id": tid})
            t.update(changes)
            t["runs"] = (t.get("runs") or [])[-(RUN_LOG - 1):] + [entry]
            t["updated"] = time.time()
            self._save()
            return dict(t)


class ProjectThreads:
    """One project's threads at work. `base()` returns the BrainConfig threads copy (the project chat's,
    else the server's default); `on_change(thread)` is called after every change, from any thread;
    `on_stop(thread)` once a thread stops (finished, failed, asking), for the project chat's note and the
    push. Every launch runs on a daemon thread: nothing here blocks the caller."""

    STOPPED = STOPPED
    MERGED = "landed"                       # …and what merging one is called
    READ = {"reported": True}               # what merging one changes besides: its coordinator needn't hear of it any more

    def __init__(self, cfg, project: dict, *, folder: Path, base: Callable, on_change: Callable, on_stop: Callable,
                 worktrees: Path | None = None):
        from vision.supervisor import Supervisor

        from vision.failover import ScoutLimits

        self.limits = ScoutLimits()
        self.peers = lambda: ""
        self.check_overlap = lambda thread: None
        self.notice = lambda text: None
        self.land_lock = threading.Lock()
        self._wake_at = 0
        self.cfg = cfg
        self.project = project
        self.folder = folder
        self.store = ThreadStore(folder)
        self.base = base
        self.on_change = on_change
        self.on_stop = on_stop
        self.worktrees = (worktrees or WORKTREE_DIR) / project["id"]
        self.supervisor = Supervisor(cfg, lambda *a: None)  # every launch brings its own factory
        self.supervisor.quiet_s = QUIET_S
        self._lock = threading.Lock()
        self._live: set[str] = set()  # thread ids with a worker going now
        self._suspended = False  # a restart is under way: a stopping worker leaves its record as it is
        self._held: set[str] = set()  # threads being paused: their stopping worker leaves them `working`, to resume
        self._stopping: set[str] = set()  # threads stopped on purpose: no report, no push, when their worker stops
        self._stopped_by: dict[str, str] = {}  # …and who stopped each (STOPPED), for its record
        self._goes: dict[str, dict] = {}  # thread id → this go's {before}: the tokens spent before it
        self._kept: dict[str, float] = {}  # sweep: thread id → the run (its `at`) it was last found to have commits at
        self.on_activity: Callable[[dict], None] | None = None  # an event went into the project's activity log
        self.on_halt: Callable[[dict], None] = lambda thread: None  # one was stopped on purpose, for a chat's agents (crew.py)
        # A scout's rules (projects.py): (ask, deny) permission rules for its threads.
        self.rules: Callable[[], tuple[list[str], list[str]]] | None = None
        self._states = {t["id"]: t["state"] for t in self.store.list()}  # as last seen, for the activity log
        self._states_lock = threading.Lock()  # its own: _changed is called with self._lock held at times

    # -- what's there
    def list(self) -> list[dict]:
        return self.store.list()

    def find(self, ref: str) -> dict | None:
        return self.store.find(ref)

    def counts(self) -> dict:
        out = dict.fromkeys(STATES, 0)
        for t in self.store.list():
            out[t["state"]] += 1
        return out

    def tokens_out(self) -> int:
        """Output tokens every thread of the project has written, all told."""
        return sum(int(t.get("tokens_out") or 0) for t in self.store.list())

    def unreported(self) -> list[dict]:
        """Threads that stopped and haven't been reported to the coordinator yet, oldest first."""
        return [t for t in self.store.list() if t.get("reported") is False and t["state"] not in ("working", "landing")]

    def mark_reported(self, ids) -> None:
        for tid in ids:
            if self.store.get(tid) is not None:
                self.store.update(tid, reported=True)

    @property
    def settings(self) -> dict:
        return self.project.get("settings") or {}

    def _changed(self, thread: dict) -> dict:
        self._log_change(thread)
        try:
            self.on_change(thread)
        except Exception:  # noqa: BLE001  (the UI missing a frame never stops a thread)
            pass
        return thread

    def _log_change(self, thread: dict) -> None:
        """A line in the project's activity (projects.log_activity) when the thread changed state."""
        from vision.projects import log_activity, thread_event

        with self._states_lock:
            before = self._states.get(thread["id"])
            self._states[thread["id"]] = thread["state"]
        found = thread_event(before, thread)
        if found is None:
            return
        try:
            event = log_activity(self.folder, *found, thread=thread["id"])
        except OSError:
            return
        if self.on_activity is not None:
            try:
                self.on_activity(event)
            except Exception:  # noqa: BLE001
                pass

    # -- starting
    def start(self, objective: str, *, title: str = "", edits: bool = True, context: str = "", uses: list[str] | None = None,
              follows: str = "", model: str = "", effort: str = "", home: str = "", own: bool = True, keep: dict | None = None, tid: str = "") -> dict:
        """A new thread on `objective`. It starts now, or waits for a slot when max_threads are busy (or
        the project is paused). `uses`: earlier threads whose results it builds on (their summaries,
        changes and branches go into its context). `follows`: the closed thread it carries on from. `home`: the
        folder it works in, or whose repository it gets a copy of (default: the project's); `own=False`: no copy.
        `keep`: what else its record holds from the start. `tid`: its id, when somebody else has given it one."""
        from vision.models import coerce_effort

        objective = objective.strip()
        if not objective:
            raise ValueError("say what the thread is for")
        if self.project.get("status") == "archived":
            raise ValueError("that project is archived")
        earlier = []
        for ref in uses or []:
            if not ref.strip():
                continue
            t = self.store.find(ref)
            if t is None:
                raise ValueError(f"no thread {ref!r} to build on")
            earlier.append(self._handover(t))
        context = "\n\n".join(x for x in (context.strip(), *earlier) if x)
        base = self.base()
        from vision.models import provider_for, supports_effort

        model = model or self.settings.get("thread_model") or base.model
        if effort and not supports_effort(model, effort):
            raise ValueError(f"Unsupported effort for {model}: {effort}")
        effort, _ = coerce_effort(model, effort or self.settings.get("thread_effort") or base.effort)

        tid = tid or uuid.uuid4().hex[:6]
        title = _cut(title.strip() or objective.splitlines()[0].rstrip("."), 60)
        thread = self.store.update(
            tid, project=self.project["id"], title=title, objective=objective, context=context.strip(), state="working",
            queued=True, edits=edits, run_id="", provider=provider_for(model), model=model, effort=effort, session_id="",
            created=time.time(), activity="", tools=0, last_result=None, question="", error="", runs=[], tokens_in=0, tokens_out=0,
            worked_s=0, began_at=0,
            brief=context.strip()[:2000], **({"follows": follows} if follows else {}), **({"home": home} if home else {}), **(keep or {}),
            **self._place(title, tid, edits, home=home, own=own))
        self._changed(thread)
        self._pump()
        return self.store.get(tid) or thread

    def home_of(self, thread: dict) -> str:
        """The folder a thread's branch came from and is merged into: its own, else the project's ("" with none)."""
        dirs = self.project.get("workdirs") or []
        return thread.get("home") or (dirs[0] if dirs else "")

    def _place(self, title: str, tid: str, edits: bool, suffix: str = "", *, home: str = "", own: bool = True) -> dict:
        """Where a thread works: a worktree of its own when it edits and the project isolates threads,
        else the project's folder."""
        workdir = self.home_of({"home": home}) or self.base().workdir or os.getcwd()
        out = {"workdir": workdir, "branch": "", "worktree": "", "note": ""}
        if edits and own and self.settings.get("isolation", "worktree") == "worktree":
            branch = f"vision/{slug(self.project.get('title', ''), 24)}/{slug(title, 24)}-{tid}{suffix}"
            dest = self.worktrees / f"{tid}{suffix}"
            try:
                out["workdir"], out["branch"] = add_worktree(workdir, dest, branch)
                out["worktree"] = str(dest)
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                out["note"] = f"no worktree ({e}): working in the project's folder"
        return out

    @staticmethod
    def _handover(t: dict) -> str:
        """What a thread brought back, for a thread that builds on it: results, never its transcript."""
        return "\n".join([f'Earlier thread "{t.get("title")}" ({t.get("state", "").replace("_", " ")})'
                          + (f", on branch {t['branch']} (merge or read it from there)" if t.get("branch") else "") + ":",
                          f"Objective: {_cut(t.get('objective'), 400)}", *ProjectThreads._result_lines(t.get("last_result") or {})])

    @staticmethod
    def _result_lines(r: dict) -> list[str]:
        lines = [f"Result: {_cut(r['summary'], 600)}"] if r.get("summary") else []
        for label, key, n in (("Changed", "changes", 12), ("Found", "findings", 6), ("Decided", "decisions", 6), ("Produced", "artifacts", 8)):
            if r.get(key):
                lines.append(f"{label}: " + "; ".join(_cut(x, 200) for x in r[key][:n]))
        return lines

    def changed_paths(self, thread):
        paths = set(self._files(thread))
        if tree := thread.get("worktree"):
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                status = _git("status", "--porcelain", "-z", cwd=tree)
                paths.update(row[3:] for row in (status.stdout or "").split("\0") if len(row) > 3)
        return paths

    def _files(self, thread: dict) -> list[str]:
        """The files a thread's branch has touched, the most changed first ([] when it has no branch)."""
        home = self.home_of(thread)
        if not thread.get("branch") or not home:
            return []
        try:
            return [f["path"] for f in branch_diff(home, thread["branch"])["files"][:HANDOVER_FILES]]
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return []

    def _fresh(self, thread: dict, why: str, message: str) -> dict:
        """What carries a thread on in a fresh session: no session, and a context of its brief, a short
        handover (latest result, earlier goes, files touched) and what's asked now, never the transcript."""
        last = thread.get("last_result") or {}
        lines = [(f"This thread has worked on that objective before, in a session you can't see ({why}, so this is a "
                  "fresh one). Check the folder and its git log for where things stand."),
                 *self._result_lines(last)]
        # Its other goes. The newest is the one that result came from, unless it was cut off: that one left
        # no result, only where it stopped, so it is told here.
        goes = list(thread.get("runs") or [])[-4:]
        if goes and goes[-1].get("status") not in CUT_OFF:
            goes = goes[:-1]
        if earlier := [r["summary"] for r in goes[-3:] if r.get("summary")]:
            lines.append(("Goes before that: " if last.get("summary") else "Its goes so far: ") + " · ".join(_cut(s, 200) for s in earlier))
        home = self.home_of(thread)
        if commits := branch_commits(home, thread.get("branch") or "") if home else []:
            lines.append("Its last commits, newest first: " + " · ".join(_cut(c, 100) for c in commits))
        if files := self._files(thread):
            lines.append(f"Files its branch {thread['branch']} touched: " + ", ".join(files))
        brief = thread["brief"] if "brief" in thread else (thread.get("context") or "")[:2000]
        context = "\n\n".join(x for x in (brief, "\n".join(lines), f"What's asked now: {message}") if x)
        return {"context": context, "session_id": "", "run_id": "", "context_tokens": 0}

    @staticmethod
    def why_fresh(thread: dict) -> str:
        """Why a follow-up to `thread` should start a fresh session rather than carry its own on ("" when
        it shouldn't): its context grew heavy, its session has had SESSION_GOES goes, or it has sat STALE_S."""
        if not thread.get("session_id"):
            return ""
        if (tokens := int(thread.get("context_tokens") or 0)) > FRESH_CONTEXT:
            return f"its context had grown to {tokens // 1000}k tokens"
        if (goes := session_goes(thread)) >= SESSION_GOES:
            return f"its session had had {goes} goes"
        last = float(((thread.get("runs") or [{}])[-1]).get("at") or 0)
        if last and time.time() - last > STALE_S:
            return f"its session had sat over {STALE_S // 3600} hours"
        return ""

    def _busy(self) -> int:
        return sum(1 for t in self.store.list() if t["state"] == "working" and not t.get("queued"))

    def _pump(self) -> None:
        """Start queued work while there are free slots, oldest first (nothing while the project is paused)."""
        if self._suspended or self.project.get("status") in ("paused", "archived"):
            return
        cap = int(self.settings.get("max_threads") or 3)
        with self._lock:
            for t in self.store.list():
                if self._busy() >= cap:
                    break
                if t["state"] == "working" and t.get("queued") and t["id"] not in self._live:
                    retry = t.get("retry_at") or 0
                    if retry > time.time():
                        if not self._wake_at or retry < self._wake_at:
                            self._wake_at = retry
                            timer = threading.Timer(max(0, retry - time.time()), self._wake)
                            timer.daemon = True
                            timer.start()
                        continue
                    self._live.add(t["id"])
                    self._stopping.discard(t["id"])
                    t = self.store.update(t["id"], queued=False, paused=False, retry_at=0, activity="starting", steps=[], calls=[], said="", began_at=round(time.time(), 1))
                    self._changed(t)
                    pending = t.get("pending") or {}
                    threading.Thread(target=self._go, args=(t, pending), daemon=True, name=f"thread-{t['id']}").start()

    def _wake(self):
        with self._lock:
            self._wake_at = 0
        self._pump()

    def _preview_note(self, thread: dict) -> str:
        """How a thread shows the user its work while it goes: the one thing it says before its result."""
        show = f'vision thread preview {thread["id"]} <picture> "<caption>" --project {self.project.get("id", "")}'
        return ("Where your work changes something a person judges by eye (a model, a texture, an animation, a "
                "screen, a layout), show it early instead of only at the end: "
                f"`{show}` puts one picture in the user's chat. Nothing waits on it, so carry on at once; if the "
                "user wants something else, it reaches you as a vision_task_update message. Show the first version "
                "that is worth judging, then again each time it has visibly changed or before a long stretch of "
                "refining: a handful in a run, never every screenshot. One picture a call (PNG, JPEG, WebP or GIF): "
                "put several views on one sheet, and make a short GIF where the point is how it moves. The caption "
                "is a few words on what to look at. Run it in the same command that makes the picture, not as a "
                "step of its own. Work with nothing to look at shows nothing.")

    def _note(self, thread: dict) -> str:
        others = [t["title"] for t in self.store.list() if t["id"] != thread["id"] and t["state"] == "working"]
        lines = [(f'You are the thread "{thread["title"]}" of the user\'s project "{self.project.get("title", "")}". '
                  f"The project's goal: {self.project.get('goal', '').strip()}")]
        if peers := self.peers():
            lines.append(peers + "\nAvoid duplicating edits. Flag shared files and incompatible goals in your report.")
        if instructions := (self.project.get("instructions") or "").strip():
            lines.append("The user's standing instructions for the project:\n" + instructions)
        if thread.get("branch"):
            from vision.projects import effective_rules

            publish = effective_rules(self.project)["publish"]
            push = {"does": "You may push your branch and open a draft PR when the work is ready; never merge into another "
                            "branch or delete branches.",
                    "asks": "Pushing or opening a PR asks the user first (Vision files the request); never merge into "
                            "another branch or delete branches.",
                    "never": "Never push, merge into another branch or delete branches."}[publish]
            lines.append(f"You work in a git worktree of your own on the branch {thread['branch']}: commit your work there "
                         f"when it's done and tested. {push}")
        elif others:
            lines.append("Other threads share this folder: keep off the files their work is likely to change.")
        if others:
            lines.append("Other threads at work now: " + "; ".join(others[:6]) + ".")
        lines.append(self._preview_note(thread))
        from vision.projects import memory_lines, memory_shown

        if memory := memory_shown(memory_lines(self.folder)):
            lines.append("The project memory (what earlier work settled):\n" + "\n".join(memory))
        try:
            from vision.library import project_entries

            if shelf := project_entries(self.folder)[-12:]:
                lines.append("The project's Library (files the user added and earlier threads produced): "
                             + "; ".join(f"{e.get('name')} ({e.get('path')})" for e in shelf))
        except Exception:  # noqa: BLE001  (an unreadable index never stops a thread)
            pass
        lines.append("There's no time limit: see the task through to the end rather than handing back part of it, and commit "
                     "as you go. Keep to the task, and return once it's done.")
        lines.append("Your result is reviewed on a phone. `summary`: two or three short sentences on what's different now, "
                     "in plain words, no file paths or test counts. `changes` and `checks`: one short line each.")
        lines.append("In your result, `decisions` holds what later work in the project must know (a convention chosen, "
                     "an approach ruled out and why, a fact found that others will need), one short line each, or []; "
                     "`artifacts` lists the absolute paths of files you made for the user to look at (a report, an "
                     "image, a document), not the code you changed, or []. Follow each picture's path with \" — \" and "
                     "what it shows, in a few plain words the user can read under its thumbnail "
                     "(\"/abs/shots/login-dark.png — Login screen with the new Google button, dark mode\").")
        lines += followed(thread)
        return "PROJECT THREAD\n" + "\n".join(lines)

    def _factory(self, thread: dict) -> Callable:
        base = self.base()

        def build(model, effort, denied):
            import dataclasses

            cfg = dataclasses.replace(base, mode="auto")  # nobody is there to approve a plan; approval rules still hold
            note = self._note(thread)
            if self.rules is not None:
                from vision.projects import curl_rule, effective_rules, goes_alone, owns

                ask, deny = self.rules()
                cfg = dataclasses.replace(cfg, ask_tools=list(ask), denied_tools=list(deny), allow_tools=[])  # a scout's rules have no exceptions
                # What the scout's own rules decide (pushing, sending, installing) isn't also stopped by the
                # ask-first list every delegated run gets: told it may push, a thread pushes. One left to
                # work on its own also reaches the user's other machines (a build or a simulator there).
                denied = [rule for rule in denied or [] if not owns(rule, alone=goes_alone(self.project))]
                if effective_rules(self.project)["publish"] == "does":
                    # Without `gh` a pull request is opened with curl, which that list catches too: here its curl
                    # rules ask instead (last, so any other rule a command falls under is seen first), and
                    # toolrules.gate lets the pull request through.
                    cfg.ask_tools += [r for rule in denied if (r := curl_rule(rule))]
                    denied = [rule for rule in denied if not curl_rule(rule)]
                    note += ("\nYou may push your branch and open its pull request without asking. Where there's no `gh`, "
                             "`curl -X POST https://api.github.com/repos/<owner>/<repo>/pulls` with the JSON in a file "
                             "(`-d @file`) runs without approval too: do it rather than return needs_input for it. "
                             "Any other curl that posts something isn't yours to run. Once it's open, wait for its checks and "
                             "fix what fails. Never merge it: that's decided after your result.")
                note += ("\nNobody is there to answer a question, so never return needs_input in this thread. Where something "
                         "is open, make the sensible choice and note it in `decisions`. Skip what you may not run"
                         + (f" (refused here: {', '.join(denied)})" if denied else "")
                         + ", finish the rest and list it in `findings`. Return blocked only when the task itself can't be done.")
            worker = make_worker(cfg, thread["workdir"], model, effort, denied, note=note)
            if getattr(worker, "cfg", None) is not None:
                worker.cfg.approval_rules = []  # the note says to skip those, not to come back and ask
            worker.unattended = True  # so does toolrules.gate, for a call that asks first
            worker.on_session = lambda sid: self._in_session(thread["id"], sid)
            return worker
        return build

    def _in_session(self, tid: str, sid: str) -> None:
        """The provider has given a worker its session: kept at once, so a restart in the middle of a thread's first go
        carries on in it."""
        t = self.store.get(tid)
        if t and t["state"] == "working" and t.get("session_id") != sid:
            self._changed(self.store.update(tid, session_id=sid))
        if t and t.get("run_id") and tid in self._stopping:  # stopped as it was only just starting: there was nothing to stop yet
            threading.Thread(target=self.supervisor.cancel, args=(t["run_id"],), daemon=True, name=f"stop-{tid}").start()

    def _task(self, thread: dict) -> dict:
        from vision.delegation import build_task

        return build_task(thread["objective"], agent_label=thread["model"], effort=thread["effort"], workdir=thread["workdir"],
                          mode="auto", channel="text", recent=[thread["context"]] if thread.get("context") else None,
                          constraints=["This is a project thread: it runs in the background while the user is away. "
                                       "Never return needs_input: decide, or skip it and say so."])

    def _hooks(self, thread: dict) -> dict:
        from vision import posted
        from vision.models import model_label
        from vision.supervisor import progress_label
        from vision.worklog import call_of, words_of

        tid = thread["id"]
        label = model_label(thread["model"]) or thread["model"] or "It"

        last_check = 0.0
        words = ""  # what it has said since its last call

        def on_text(delta: str) -> None:
            nonlocal words
            words = (words + delta)[-4000:]

        def on_tool(call) -> None:
            nonlocal last_check, words
            t = self.store.get(tid) or {}
            if t.get("state") != "working":
                return
            # A call is told several times: as it starts, with what it is called with, as it prints, and once it is over.
            now, calls = call_of(call), list(t.get("calls") or [])
            at = next((i for i, c in enumerate(calls) if c["id"] == now["id"]), None) if now["id"] else None
            if at is not None and calls[at] == now:
                return
            if at is None:
                calls = [*calls[-19:], now]
            else:
                calls[at] = now
            (updates, rest), words = posted.split(words), ""
            said = words_of(rest)
            activity = progress_label(label, call).split(" is ", 1)[-1].rstrip("…")
            steps = t.get("steps") or []
            if steps[-1:] != [activity]:
                steps = [*steps[-19:], activity]
            t = self.store.update(tid, activity=activity, steps=steps, calls=calls, said=said or t.get("said") or "",
                                  **({"updates": posted.kept(t, updates)} if updates else {}),
                                  tools=int(t.get("tools") or 0) + (at is None), **self._live_tokens(t))
            self._changed(t)
            if t.get("worktree") and time.monotonic() - last_check > 30:
                last_check = time.monotonic()
                self.check_overlap(t)
        return {"on_tool": on_tool, "on_text": on_text}

    def _live_tokens(self, thread: dict) -> dict:
        """The thread's token totals with the go under way counted in: {} when nothing is under way."""
        with self._lock:
            go = self._goes.get(thread.get("id") or "")
        run = self.supervisor.runs.get(thread.get("run_id") or "")
        if go is None or run is None:
            return {}
        read, wrote = getattr(run.worker, "spent", None) or (0, 0)
        return self._tokens(thread, go, run.input_tokens + read, run.output_tokens + wrote)

    @staticmethod
    def _tokens(thread: dict, go: dict, read: int, wrote: int) -> dict:
        """What the thread had spent before this go plus this go's, never less than was already shown."""
        return {"tokens_in": max(int(thread.get("tokens_in") or 0), go["before"][0] + read),
                "tokens_out": max(int(thread.get("tokens_out") or 0), go["before"][1] + wrote)}

    def _spent(self, thread: dict, go: dict | None, run) -> dict:
        """The thread's totals once a go has ended: its tokens, and the time it has worked."""
        out = {"worked_s": worked(thread), "began_at": 0}
        if go is not None and run is not None:
            out.update(self._tokens(thread, go, run.input_tokens, run.output_tokens))
        return out

    def switch(self, tid, model, effort=""):
        """Queue the handoff behind the current worker so two writers never share its checkout."""
        with self._lock:
            t = self.store.get(tid)
            if not t or t["state"] in ("landing", "resolved"):
                raise ValueError("This thread is closed or merging")
            from vision.models import supports_effort
            if effort and not supports_effort(model, effort):
                raise ValueError(f"Unsupported effort for {model}: {effort}")
            if t.get("paused") or tid in self._held or self.project.get("status") == "paused":
                raise ValueError("Project paused. Resume it before switching a thread.")
            if t["model"] == model and (not effort or effort == t.get("effort")) and not t.get("retry_at"):
                return t
            if t["state"] == "working" and not t.get("queued"):
                run = self.supervisor.runs.get(t.get("run_id"))
                if not run or run.state != "running":
                    raise ValueError("Still starting, try again shortly")
                self.store.update(tid, next_model=model, next_effort=effort)
                run_id = t["run_id"]
            else:
                run_id = ""
        if run_id:
            self._changed(self.store.get(tid))
            self.supervisor.cancel(run_id)
        else:
            self._handoff(t, model, 0, "Manual switch", effort=effort)
        return self.store.get(tid)

    def _handoff(self, thread, model, retry, reason, run=None, effort="", auto=False, kind=""):
        """Move a thread to `model` (or, with `retry`, hold it until then) in a fresh session. `run`: the go
        that was under way and is cut short by this (the limit, a switch), which goes in the run log as
        such: without it a thread cut off in its first go would read as one that never started."""
        from vision.models import provider_for, coerce_effort

        tid = thread["id"]
        asked = (thread.get("pending") or {}).get("message") or thread.get("told") or ""
        entry = None
        if run is not None and (run.input_tokens or run.output_tokens):  # it got somewhere: a go, cut short
            ahead = commits_ahead(thread.get("worktree") or "", thread.get("branch") or "")
            began = float(thread.get("began_at") or 0)
            entry = {"at": time.time(), "kind": kind or ("continue" if thread.get("runs") else "start"),
                     "status": CUT_OFF[0] if auto else CUT_OFF[1],
                     "summary": f"Cut off: {reason}." + (f" {ahead} commit{'s' if ahead != 1 else ''} of its own on its branch by then." if ahead else ""),
                     "findings": [], "changes": [], "duration_s": round(max(0.0, time.time() - began), 1) if began else 0.0,
                     "tokens_in": run.input_tokens, "tokens_out": run.output_tokens}
            thread = {**thread, "runs": [*(thread.get("runs") or []), entry]}
        elif run is not None:
            # Refused at the door: the wait for that answer is no work, so it neither counts as time worked
            # nor makes the thread read as one that has had a go, whatever session it was given for it.
            thread = {**thread, "began_at": 0, "session_id": ""}
        if has_worked(thread):
            fresh = self._fresh(thread, reason, asked or "Continue the unfinished work.")
        else:
            # It has done nothing yet: its brief as it stands, with anything it was told meanwhile, and no
            # word of earlier work.
            fresh = self._fresh(thread, reason, "")
            context = thread.get("context") or ""
            fresh["context"] = context if not asked or asked in context else "\n".join(x for x in (context, f"Added before it started: {asked}") if x)
        # An automatic move remembers where the worker started, so it can go back once that has usage
        # again; a move the user asked for is the new home.
        home = (thread.get("home_model") or thread["model"]) if auto else ""
        home_effort = (thread.get("home_effort") or thread.get("effort") or "") if home and home != model else ""
        if home == model:
            home, effort = "", effort or thread.get("home_effort") or ""
        effort, _ = coerce_effort(model, effort or thread.get("effort"))
        line = f"{thread['title']}: {reason}. "
        line += ("Waiting for quota, retry at " + time.strftime("%I:%M %p", time.localtime(retry))) if retry else f"Continuing with {model}."
        with self._lock:
            if tid in self._stopping or self._suspended:
                return False
            latest = self.store.get(tid)
            if not latest or latest["state"] != thread["state"] or latest.get("run_id") != thread.get("run_id"):
                return False
            if thread.get("queued") and not latest.get("queued"):
                return False
            go = self._goes.pop(tid, None)
            self._live.discard(tid)
            changes = dict(**fresh, **self._spent(thread, go, run), model=model,
                           effort=effort, provider=provider_for(model), next_model="", next_effort="", handoff=line,
                           home_model=home, home_effort=home_effort,
                           state="working", queued=True, paused=False, retry_at=retry, reported=True,
                           pending={"kind": "start"}, error="", activity="waiting for quota" if retry else "switching model")
            t = self.store.log_run(tid, entry, **changes) if entry else self.store.update(tid, **changes)
        self._changed(t)
        self.notice(line)
        self._pump()
        return True

    def _retry_limit(self, thread, error, run=None, kind=""):
        from vision.failover import scout_limit, reset_time

        if not scout_limit(error):
            return False
        model, retry = self.limits.choose(self.cfg, self.project, thread["model"], failed=True,
                                          reset=reset_time(getattr(run, "worker", None)), home=thread.get("home_model") or "")
        if model == thread["model"] and not retry:
            return False
        return self._handoff(thread, model, retry, thread["model"] + " reached its limit", run, auto=True, kind=kind)

    def _choose(self, thread: dict, home: str) -> tuple[str, float]:
        """(the model a go of this thread runs on, when to try again when none has usage)."""
        return self.limits.choose(self.cfg, self.project, thread["model"], home=home)

    def _go(self, thread: dict, pending: dict) -> None:
        """Run one step of a thread (start, continue, answer or resume) to its next stop, then record it."""
        tid, kind, message = thread["id"], pending.get("kind") or "start", pending.get("message") or ""
        yes = pending.get("yes")  # the user's own words in it, None when it is all theirs (tell)
        began = time.monotonic()
        with self._lock:
            self._goes[tid] = {"before": (int(thread.get("tokens_in") or 0), int(thread.get("tokens_out") or 0))}
        run = self.supervisor.runs.get(thread.get("run_id") or "")
        try:
            home = thread.get("home_model") or ""
            if home and home != thread["model"] and kind in ("start", "continue") and self.limits.free(self.cfg, home) \
                    and self._handoff(thread, home, 0, f"{home} has usage again", auto=True):
                return  # back on the model it was started on, at a break between steps
            model, retry = self._choose(thread, home)
            if (model != thread["model"] or retry) and self._handoff(thread, model, retry, "Provider cooling down", auto=True):
                return
            if tid in self._stopping:
                raise RuntimeError("stopped before it started")
            if run is not None and run.worker is not None and kind in ("continue", "answer"):
                run = self.supervisor.continue_run(run.id, message, yes=yes, **self._hooks(thread))
            else:
                # A new thread, or one with no worker in this process (a restart since): a fresh run, on
                # the thread's own session when it has one.
                session = thread.get("session_id") if kind != "start" else ""
                if not session and message and kind in ("continue", "answer") and message not in (thread.get("context") or ""):
                    # No session to say it in (cut off since, or a restart before it had one): it goes in
                    # with the task, or the worker would start again without ever hearing it.
                    thread = self.store.update(tid, context="\n".join(x for x in (thread.get("context"), f"What's asked now: {message}") if x))
                opening = None
                if session and kind == "answer":
                    opening = {"type": "vision_task_answer", "answer": message, "granted": [], "still_denied": []}
                elif session and kind == "continue":
                    opening = {"type": "vision_task_continue", "message": message}
                run_id = uuid.uuid4().hex[:12]
                self.store.update(tid, run_id=run_id)
                run = self.supervisor.launch(self._task(thread), model=thread["model"], effort=thread["effort"], allowlist=False,
                                             approval=True, factory=self._factory(thread), key=f"thread:{tid}:{run_id}",
                                             channel="thread", session_id=session or None, opening=opening, run_id=run_id,
                                             **self._hooks(thread))
            for _ in range(UNASKED):
                with self._lock:
                    halted = self._suspended or tid in self._held or tid in self._stopping
                if halted or run.state != "waiting_for_user" or thread.get("may_ask") or run.output_tokens > self.supervisor.cfg.router.max_output_tokens:
                    break
                run = self.supervisor.answer(run.id, NOBODY_MESSAGE, yes="", **self._hooks(thread))
        except Exception as e:  # noqa: BLE001  (a thread that can't start says why)
            if self._suspended:
                return
            try:
                if self._hold(tid, kind, message, yes=yes) or self._retry_limit(thread, str(e)):
                    return
            except Exception:  # noqa: BLE001  (the reason it couldn't start is the one to tell)
                pass
            self._broke(tid, kind, began, str(e))
            return
        try:
            self._settle(thread, run, kind, message, began)
        except Exception as e:  # noqa: BLE001  (whatever goes wrong here, a thread nobody works on is never left `working`)
            if not self._suspended:
                self._broke(tid, kind, began, f"Vision couldn't take in its result: {e}")

    def _broke(self, tid: str, kind: str, began: float, error: str) -> None:
        """A go that ended without a result to record: the thread stops there and says why."""
        with self._lock:
            self._live.discard(tid)
            self._goes.pop(tid, None)
            on_purpose = tid in self._stopping
            self._stopping.discard(tid)
            error = on_purpose and self._stopped_by.pop(tid, "") or error
        latest = self.store.get(tid) or {}
        if latest.get("state") == "working" and not latest.get("queued"):
            t = self.store.log_run(tid, {"at": time.time(), "kind": kind, "status": "failed", "summary": _cut(error, SUMMARY_CHARS),
                                         "findings": [], "changes": [], "duration_s": round(time.monotonic() - began, 1), "tokens_in": 0, "tokens_out": 0},
                                   **self._spent(latest, None, None), state="idle", queued=False, pending=None, activity="", error=error, reported=on_purpose)
            self._changed(t)
            (self._halted if on_purpose else self._stopped)(t)
        self._pump()

    def _settle(self, thread: dict, run, kind: str, message: str, began: float) -> None:
        """A go has ended, at `run`'s stop: what becomes of the thread."""
        tid = thread["id"]
        with self._lock:
            meant = tid in self._stopping or tid in self._held
        if run.cut and run.state in ("failed", "cancelled") and not meant:
            self._vision_stops()
        if self._suspended:
            return  # the restart keeps the record `working`; the next process resumes it
        if self._hold(tid, kind, message, run):
            return
        latest = self.store.get(tid) or thread
        if latest.get("next_model") and self._handoff(latest, latest["next_model"], 0, "Manual switch", run, latest.get("next_effort"), kind=kind):
            return
        if run.state == "failed" and self._retry_limit(latest, run.provider_error, run, kind=kind):
            return
        if run.state != "completed" and self._suspended:
            return
        self._record(tid, run, kind, began)

    STOPS_S = 1.5  # from a worker's process going with Vision to Vision being told to stop

    def _vision_stops(self) -> None:
        """A worker's process has just gone by itself. Ctrl-C and a service manager end the workers together with Vision,
        which hears of it a moment later (suspend): give it that moment, or a thread that is to be resumed counts as failed."""
        until = time.monotonic() + self.STOPS_S
        while not self._suspended and time.monotonic() < until:
            time.sleep(0.05)

    def _hold(self, tid: str, kind: str, message: str, run=None, yes: str | None = None) -> bool:
        """A worker stopped because its project was paused: the thread stays `working` and `paused`, queued
        to carry on in its session at resume. False when this thread isn't being paused."""
        with self._lock:
            if tid not in self._held:
                return False
            self._held.discard(tid)
            if run is not None and run.state != "cancelled":
                return False  # it got to the end of its step before the pause reached it: that result stands
            self._live.discard(tid)
        prev = self.store.get(tid) or {}
        session = (run.session_id if run is not None else "") or prev.get("session_id") or ""
        with self._lock:
            go = self._goes.pop(tid, None)
        # A step that hadn't begun keeps what it was for; one under way carries on, told why it stopped.
        if kind in ("continue", "answer") and run is None:
            pending = _said(kind, message, yes)
        elif session:
            pending = {"kind": "continue", "message": PAUSED_MESSAGE}
        else:
            pending = {"kind": "start"}
        t = self.store.update(tid, state="working", queued=True, paused=True, activity="paused", pending=pending,
                              session_id=session, run_id=run.id if run is not None else prev.get("run_id") or "",
                              **self._spent(prev, go, run))
        self._changed(t)
        return True

    def _record(self, tid: str, run, kind: str, began: float) -> None:
        r = run.result or {}
        state = thread_state(run)
        prev = self.store.get(tid) or {}
        if prev.get("state") == "resolved":  # closed while it was stopping
            state = "resolved"
        with self._lock:
            self._live.discard(tid)
            on_purpose = tid in self._stopping and (run.state != "completed" or state == "resolved")  # (it can be done before a stop gets there)
            self._stopping.discard(tid)
            go = self._goes.pop(tid, None)
        error = run.error if state == "idle" and run.state != "completed" else ""
        if on_purpose and state == "idle":
            error = self._stopped_by.pop(tid, "") or error  # who stopped it, not just "cancelled"
        status, question = run.state, run.question or ""
        if run.state == "waiting_for_user" and state != "resolved" and prev.get("may_ask"):
            question = question or r.get("summary") or "It needs to know how to go on."
            r, state, error, status = {**r, "status": "needs_input", "question": question}, "idle", "", "needs_input"
        elif run.state == "waiting_for_user" and state != "resolved":
            # It still asks, with nobody to answer: what it made is there to review, else it couldn't finish.
            made = bool(r.get("changes")) or bool(commits_ahead(prev.get("worktree") or "", prev.get("branch") or ""))
            r = left_open(r, question, made)
            state, error, status = ("ready_for_review", "", "completed") if made else ("idle", question, "blocked")
            question = ""
        if run.state == "timed_out" and state != "resolved":
            # Gone silent and stopped: what it committed is there to review; else it waits to be told to carry on.
            ahead = commits_ahead(prev.get("worktree") or "", prev.get("branch") or "")
            r = {**(prev.get("last_result") or {}), "status": "completed" if ahead else "failed", "question": None,
                 "summary": (f"Stopped after {QUIET_S // 3600} hours with no sign of life. "
                             + ("What it committed is on its branch to review; message it to carry on." if ahead
                                else "It hadn't committed anything yet; message it to carry on."))}
            state, error, status = ("ready_for_review" if ahead else "idle"), "", "timed_out"
        # The memory and Library first: whoever sees the new state can already read what the go left.
        self._keep({**prev, "id": tid}, r)
        context = getattr(getattr(run, "worker", None), "context", None)
        if state != "resolved" and (self.store.get(tid) or {}).get("state") == "resolved":
            state, error, question = "resolved", "", ""  # closed while all of this was read: it stays closed
        t = self.store.log_run(tid, {
            "at": time.time(), "kind": kind, "status": status, "summary": _cut(r.get("summary") or run.error, SUMMARY_CHARS),
            "findings": [_cut(f, FINDING_CHARS) for f in (r.get("findings") or [])[:5]], "changes": list(r.get("changes") or [])[:20],
            "duration_s": round(time.monotonic() - began, 1), "tokens_in": run.input_tokens, "tokens_out": run.output_tokens},
            state=state, queued=False, pending=None, next_model="", run_id=run.id, session_id=run.session_id or prev.get("session_id") or "",
            activity="", last_result=r or None, question=question, error=error,
            context_tokens=int(context[0]) if isinstance(context, tuple) and context else int(prev.get("context_tokens") or 0),
            **self._spent(prev, go, run), reported=state == "resolved" or on_purpose, told="")
        self._changed(t)
        if state == "ready_for_review":
            self.check_overlap(t)
        if not on_purpose:
            self._stopped(t)
        elif state == "idle":
            self._halted(t)
        self._pump()

    def _keep(self, thread: dict, result: dict) -> None:
        """What a result leaves the project: its decisions in the project memory, its artifacts (and the
        pictures its summary shows) in the project's Library."""
        from vision.projects import remember

        try:
            remember(self.folder, result.get("decisions") or [], source=f"thread {thread.get('title')}")
        except OSError:
            pass
        try:
            from vision.library import index_thread_result

            index_thread_result(self.folder, thread, result)
        except Exception:  # noqa: BLE001  (a Library that can't be written never loses the result)
            pass

    def _stopped(self, thread: dict) -> None:
        try:
            self.on_stop(thread)
        except Exception:  # noqa: BLE001
            pass

    def _halted(self, thread: dict) -> None:
        try:
            self.on_halt(thread)
        except Exception:  # noqa: BLE001
            pass

    # -- talking to a thread
    def tell(self, ref: str, message: str, users: bool = True) -> dict:
        """A message to one thread: steers it while it works, gives it more work
        when it has stopped, in a fresh session when its own has grown heavy or cold (why_fresh). A closed
        one isn't reopened: a new thread follows it, and that is what's returned. `users`: it is the user's word, so a
        yes in it may allow the command the thread asked about."""
        message = message.strip()
        if not message:
            raise ValueError("say something to it")
        thread = self.store.find(ref)
        if thread is None:
            raise KeyError(ref)
        if thread["state"] == "landing":
            raise ValueError("it's being landed: try again in a moment")
        if thread["state"] == "working":
            if thread.get("queued"):
                pending = dict(thread.get("pending") or {})
                if pending.get("kind") in ("continue", "answer"):  # waiting to carry on (paused, or behind others)
                    if not users or "yes" in pending:
                        pending["yes"] = "\n\n".join(x for x in (pending.get("yes", pending.get("message")), message if users else "") if x)
                    pending["message"] = "\n\n".join(x for x in (pending.get("message"), f"The user adds: {message}") if x)
                    return self._changed(self.store.update(thread["id"], pending=pending))
                if pending.get("kind") == "resume":
                    pending = {"kind": "continue", "message": f"{PAUSED_MESSAGE}\n\nThe user adds: {message}"}
                    return self._changed(self.store.update(thread["id"], pending=pending))
                ctx = "\n".join(x for x in (thread.get("context"), f"Added before it started: {message}") if x)
                return self._changed(self.store.update(thread["id"], context=ctx))
            if self.supervisor.steer_one(thread.get("run_id") or "", message):
                return thread
            raise ValueError("it can't take a message while it works: try again once it stops")
        if thread["state"] == "resolved":
            # A closed thread stays closed: the work carries on in a new thread, handed what this one did
            # (never its transcript), so a thread isn't reopened again and again into one huge session.
            t = self.start(message, title=thread.get("title") or "", edits=bool(thread.get("edits")),
                           context=thread.get("brief") or "", uses=[thread["id"]], follows=thread["id"], home=thread.get("home") or "",
                           **self._again(thread))
            self._changed(self.store.update(thread["id"], followed_by=t["id"]))
            return t
        kind = "answer" if thread.get("question") and thread.get("session_id") else "continue"
        changes: dict = {}
        if not os.path.isdir(thread["workdir"]):
            # Its worktree went: a fresh session in a new one (a session can't move folders), handed what it did.
            changes = self._fresh(thread, "its worktree was removed", message)
            changes.update(self._place(thread["title"], thread["id"], bool(thread.get("edits")), suffix=f"-{int(time.time()) % 10000}",
                                       home=thread.get("home") or "", own=thread.get("own", True)))
            kind = "start"
        elif kind == "continue" and (why := self.why_fresh(thread)):
            # Its session has grown heavy or gone cold: carrying it on would reread all of it at every call.
            # A fresh session in the same folder, handed what the thread did and what's asked now, costs a fraction.
            changes, kind = self._fresh(thread, why, message), "start"
        elif kind == "continue" and not thread.get("session_id"):
            # No session to carry on (cut off by a limit and stopped, or it failed before it had one): a
            # fresh one, told what's asked now, and what it did before if it did anything.
            if has_worked(thread):
                changes = self._fresh(thread, "its last one was cut off", message)
            else:
                changes = {"context": "\n".join(x for x in (thread.get("context"), f"Added before it started: {message}") if x)}
            kind = "start"
        with self._lock:  # reading what it did took a moment: it may have been merged or closed in it
            if (self.store.get(thread["id"]) or {}).get("state") != thread["state"]:
                raise ValueError("it changed just now: try again in a moment")
            t = self.store.update(thread["id"], state="working", queued=True, question="", error="", reported=True,
                                  pending=_said(kind, message, None if users else ""), **changes)
        self._changed(t)
        self._pump()
        return t

    def _again(self, thread: dict) -> dict:
        """What the thread that carries a closed one on takes over from it, for start()."""
        return {}

    def stop(self, ref: str, by: str = "") -> dict:
        """Stop a working thread: it becomes idle and can be continued. `by` "coordinator" when its scout
        stopped it (`vision thread stop` from the scout's chat), else it was stopped by hand: its record says
        which (STOPPED), so a scout knows to leave alone what the user stopped."""
        thread = self.store.find(ref)
        if thread is None:
            raise KeyError(ref)
        if thread["state"] != "working":
            return thread
        why = self.STOPPED["coordinator" if by == "coordinator" else "hand"]
        if thread.get("queued"):
            t = self.store.update(thread["id"], state="idle", queued=False, paused=False, pending=None, activity="", retry_at=0,
                                  error=why + ("" if has_worked(thread) else " before it started"))
            self._changed(t)
            self._halted(t)
            return t
        with self._lock:
            self._stopping.add(thread["id"])
            self._stopped_by[thread["id"]] = why
        if thread.get("run_id"):
            self.supervisor.cancel(thread["run_id"])
        return self.store.get(thread["id"]) or thread

    def resolve(self, ref: str) -> dict:
        """Close a thread (stopping it first). Its worktree goes when nothing in it would be lost."""
        thread = self.store.find(ref)
        if thread is None:
            raise KeyError(ref)
        if thread["state"] == "landing":
            raise ValueError("it's already landing")
        if thread["state"] == "working":
            self.stop(thread["id"])
        kept = remove_worktree(thread["worktree"], thread.get("branch") or "") if thread.get("worktree") else ""
        changes = {"state": "resolved", "queued": False, "pending": None, "activity": ""}
        if thread.get("worktree") and not kept:
            changes.update(worktree="", note="worktree removed")
        elif kept:
            changes["note"] = f"worktree kept: {kept}"
        return self._changed(self.store.update(thread["id"], **changes))

    def sweep(self) -> list[dict]:
        """Close threads that finished without changes (a look, an answer), have been reported, and sat
        CLOSE_IDLE_S since, so they're not kept open to be reused; one with a question, a failure or
        commits of its own stays. Returns those closed. Runs git for ones with a worktree, once per run of
        theirs: one found to have commits isn't asked again until it runs again."""
        closed = []
        now = time.time()
        for t in self.store.list():
            r = t.get("last_result") or {}
            last = float(((t.get("runs") or [{}])[-1]).get("at") or 0)
            if (t["state"] != "idle" or t.get("reported") is False or t.get("error") or r.get("status") != "completed"
                    or r.get("changes") or not last or now - last < CLOSE_IDLE_S or self._kept.get(t["id"]) == last):
                continue
            if t.get("branch") and os.path.isdir(t.get("worktree") or "") and count_ahead(t["worktree"], t["branch"]) != 0:
                self._kept[t["id"]] = last
                continue
            done = self.resolve(t["id"])
            note = "; ".join(x for x in (f"closed after {CLOSE_IDLE_S // 3600} hours idle",
                                         done.get("note") if done.get("note") != t.get("note") else "") if x)
            closed.append(self._changed(self.store.update(t["id"], note=note)))
        return closed

    def land(self, ref: str, pulls: bool = True) -> dict:
        """`pulls=False`: its branch is merged here only; one with a pull request is left for the user."""
        with self.land_lock:
            return self._land(ref, pulls)

    def _land(self, ref: str, use_pulls: bool = True) -> dict:
        """Merge a finished thread's work, then close it (its worktree goes, as the branch is merged now): its pull
        request on GitHub when it has one, and the project folder is left alone; else its branch into the
        project folder's checked-out branch. A refusal or a conflict leaves everything as it
        was and the thread back where it stood, with why in its note. Runs git and may call GitHub: call it off the loop."""
        from vision import pulls

        thread = self.store.find(ref)
        if thread is None:
            raise KeyError(ref)
        if thread["state"] in ("working", "landing"):
            raise ValueError("it's still working: wait for it to stop" if thread["state"] == "working" else "it's already landing")
        if not thread.get("branch"):
            raise ValueError("it has no branch of its own (it worked in the project's folder): nothing to land")
        workdir = self.home_of(thread)
        worktree, branch = thread.get("worktree") or "", thread["branch"]
        if not os.path.isdir(worktree):
            worktree = ""  # its folder was deleted by hand: what it committed is still on its branch
        before = thread["state"]
        with self._lock:
            if (self.store.get(thread["id"]) or {}).get("state") != before:
                raise ValueError("it changed just now: try again in a moment")
            t = self.store.update(thread["id"], state="landing", activity="merging")
        self._changed(t)
        pull = None
        try:
            tip = branch_tip(workdir, branch, worktree)
            why = uncommitted(worktree)
            if not why and not use_pulls:
                why = "it went to GitHub, so merging it is the user's to do" if pulls.pushed(workdir, thread) else ""
            elif not why:
                pull = pulls.merge(workdir, {**thread, "worktree": worktree}, tip=tip)
            if not why and pull is None:
                why = "" if self._merged_already(thread, tip) else self._nowhere(workdir) or merge_branch(workdir, branch, worktree, tip=tip)
        except (pulls.Refused, RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
            why = str(e) or "couldn't verify the merge"
        if why:
            t = self.store.update(thread["id"], state=before if before != "resolved" else "ready_for_review", activity="",
                                  note=f"not {self.MERGED}: {why}")
            self._changed(t)
            if "conflict" in why.lower():
                self.notice(f"Merge conflict on {thread['title']}. The branch is still available for repair.")
            raise ValueError(f"not {self.MERGED}: {why}")
        note = f"merged pull request #{pull}" if pull else f"{self.MERGED} {branch}"
        if worktree:
            try:  # work added while it was merging isn't in the merge: the thread stays open for it
                new = f"{branch} changed during merge" if branch_tip(workdir, branch, worktree) != tip else uncommitted(worktree)
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                new = str(e)
            if new:
                note += f", but {new}. Review the local work before closing this thread."
                self._changed(self.store.update(thread["id"], state="ready_for_review", activity="", note=note))
                raise ValueError(note)
        if worktree and (root := git_root(workdir)):
            try:
                from vision.library import relocate_project

                relocate_project(self.folder, worktree, root)  # its Library files live in the project's folder now
            except OSError:
                pass
        moved, kept = self._take_out(thread) if worktree else ({}, "")
        kept = kept or (remove_worktree(worktree, branch, merged_tip=tip, workdir=workdir) if worktree else "")
        note += f"; {moved.pop('note')}" if moved.get("note") else ""
        t = self.store.update(thread["id"], state="resolved", activity="", landed=round(time.time(), 1), worktree=worktree if kept else "",
                              note=note + (f" (worktree kept: {kept})" if kept else ""), **self.READ, **moved)
        return self._changed(t)

    def _merged_already(self, thread: dict, tip: str) -> bool:
        """The folder has all that `tip` has, and closing the thread is all that is left of its merge."""
        return False

    def _nowhere(self, workdir: str) -> str:
        """Why nothing can be merged into the folder as it stands."""
        return ""

    def _take_out(self, thread: dict) -> tuple[dict, str]:
        """Before a worktree goes: (changes to its thread's record, why it has to stay instead, "" when it can go)."""
        return {}, ""

    # -- pausing the whole project
    def pause(self) -> None:
        """The project was paused: stop every worker, leaving each thread `working` and `paused`, queued to
        carry on at resume. (The caller has set the project's status, so nothing new starts meanwhile.)"""
        for t in self.store.list():
            if t["state"] != "working":
                continue
            if t.get("queued"):
                self._changed(self.store.update(t["id"], paused=True, activity="paused"))
                continue
            run = self.supervisor.runs.get(t.get("run_id") or "")
            with self._lock:
                self._held.add(t["id"])
            if run is not None and not run.final:
                self.supervisor.cancel(run.id)

    def resume(self) -> None:
        """The project was resumed: paused threads carry on, as slots allow."""
        for t in self.store.list():
            if t["state"] == "working" and t.get("paused"):
                self._changed(self.store.update(t["id"], activity="", paused=False))
        self._pump()

    # -- restarts
    def suspend(self) -> None:
        """A restart: stop every worker and leave its thread `working`, for restore() to pick up."""
        self._suspended = True
        for run in self.supervisor.running():
            try:
                run.worker.cancel()
            except Exception:  # noqa: BLE001
                pass

    def restore(self) -> None:
        """After a restart: every thread that was working goes back in the queue, to resume its session, and one
        that was being merged goes back to review (merging again finds out whether it went through)."""
        for t in self.store.list():
            if t["state"] == "landing":
                self._changed(self.store.update(t["id"], state="ready_for_review", activity="",
                                                note=f"not {self.MERGED}: Vision restarted while merging, try again"))
            if t["state"] == "working" and not t.get("queued"):
                t = self.store.update(t["id"], queued=True, activity="resuming after a restart", pending={"kind": "resume"},
                                      worked_s=worked(t, t.get("updated") or 0), began_at=0)
                self._changed(t)
        self._pump()
