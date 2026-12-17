"""Merging a thread's pull request on GitHub: what Merge does for finished work that was pushed with one open
(runs.Threads.land). Signs in with what git itself uses for github.com (its credential helper), else `gh`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
TIMEOUT_S = 15
MERGEABLE_TRIES = 6  # GitHub works out whether a pull request conflicts a moment after it's asked
FAILED = ("failure", "timed_out", "cancelled", "action_required", "startup_failure")


class Refused(Exception):
    """Why the pull request wasn't merged, in words for the user."""


def _git(*args: str, cwd: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}  # never a sign-in window
    return subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, text=True, timeout=60, check=False, env=env)


def repo_of(workdir: str) -> str:
    """The "owner/name" of the folder's GitHub remote (origin), "" when it has none."""
    url = _git("remote", "get-url", "origin", cwd=workdir).stdout.strip()
    m = re.search(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    return f"{m[1]}/{m[2]}" if m else ""


def was_pushed(workdir: str, thread: dict) -> bool:
    """Whether a thread's branch went to GitHub, as far as this computer knows: its remote branch is known here,
    or its result names a pull request. One that didn't is never looked up."""
    known = _git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{thread['branch']}", cwd=workdir).returncode == 0
    return known or bool(re.search(r"github\.com/[\w.-]+/[\w.-]+/pull/\d", json.dumps(thread.get("last_result") or {})))


def _token(workdir: str) -> str:
    out = _git("credential", "fill", cwd=workdir, stdin="protocol=https\nhost=github.com\n\n")
    if out.returncode == 0 and (m := re.search(r"^password=(.+)$", out.stdout, re.M)):
        return m[1].strip()
    if gh := shutil.which("gh"):
        out = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=20, check=False)
        if out.returncode == 0:
            return out.stdout.strip()
    return ""


def _call(token: str, method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "User-Agent": "Vision", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read()).get("message") or ""
        except (ValueError, AttributeError, OSError):
            said = ""
        raise Refused(f"GitHub said no: {said or f'error {e.code}'}") from None
    except (OSError, ValueError) as e:
        raise Refused(f"GitHub couldn't be reached ({getattr(e, 'reason', e)})") from None


def _has(workdir: str, branch: str, tip: str, pull: dict) -> bool:
    """Whether the pull request holds everything on the thread's branch here (it may hold more: a commit added on GitHub)."""
    if pull["head"]["sha"] == tip:
        return True
    if _git("fetch", "--quiet", "origin", branch, cwd=workdir).returncode != 0:
        return False
    return _git("merge-base", "--is-ancestor", tip, "FETCH_HEAD", cwd=workdir).returncode == 0


def merge(workdir: str, thread: dict) -> int | None:
    """Merge the pull request open for a thread's branch, a draft too, and return its number; one already merged
    on GitHub counts. None when the branch has no pull request. Raises Refused with why it couldn't."""
    branch = thread["branch"]
    if not (repo := repo_of(workdir)) or not was_pushed(workdir, thread):
        return None
    if not (token := _token(workdir)):
        raise Refused("this computer isn't signed in to GitHub: `git push` or `gh auth login` there signs it in")
    head = urllib.parse.quote(f"{repo.split('/')[0]}:{branch}", safe="")
    pulls = _call(token, "GET", f"/repos/{repo}/pulls?state=all&per_page=20&head={head}")
    tip = _git("rev-parse", "--verify", branch, cwd=workdir).stdout.strip()
    pull = next((p for p in pulls if p["state"] == "open"), None)
    if pull is None:
        done = next((p for p in pulls if p.get("merged_at") and p["head"]["sha"] == tip), None)
        return done["number"] if done else None
    number = pull["number"]
    if tip and not _has(workdir, branch, tip, pull):
        raise Refused(f"its branch has commits pull request #{number} doesn't: tell it to push them")
    at = f"/repos/{repo}/pulls/{number}"
    for n in range(MERGEABLE_TRIES):
        pull = _call(token, "GET", at)
        if pull.get("mergeable") is not None:
            break
        if n < MERGEABLE_TRIES - 1:
            time.sleep(1)
    base, sha = pull["base"]["ref"], pull["head"]["sha"]
    if pull.get("mergeable") is False:
        raise Refused(f"pull request #{number} conflicts with {base}: tell it to merge {base} into its branch and resolve them")
    if bad := _failed_checks(token, repo, sha):
        raise Refused(f"checks failed on pull request #{number} ({', '.join(bad[:3])}): tell it to fix them")
    if pull.get("draft"):
        out = _call(token, "POST", "/graphql", {"query": "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) "
                                                         "{ pullRequest { isDraft } } }", "variables": {"id": pull["node_id"]}})
        if out.get("errors"):
            raise Refused(f"GitHub said no: {out['errors'][0].get('message') or 'the draft could not be made ready'}")
    allowed = _call(token, "GET", f"/repos/{repo}")
    ways = {"squash": "allow_squash_merge", "merge": "allow_merge_commit", "rebase": "allow_rebase_merge"}
    how = next((way for way, setting in ways.items() if allowed.get(setting, True)), "merge")
    _call(token, "PUT", f"{at}/merge", {"merge_method": how, "sha": sha})
    return number


def _failed_checks(token: str, repo: str, sha: str) -> list[str]:
    try:
        runs = _call(token, "GET", f"/repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
    except (Refused, KeyError, TypeError):
        return []  # a sign-in that may not read checks: GitHub's own rules still hold
    return [r["name"] for r in runs if r.get("conclusion") in FAILED]
