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
    return subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                          check=False, env=env)


def repo_of(workdir: str) -> str:
    """The "owner/name" of the folder's GitHub remote (origin), "" when it has none."""
    url = _git("remote", "get-url", "origin", cwd=workdir).stdout.strip()
    m = re.search(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    return f"{m[1]}/{m[2]}" if m else ""


def _linked(thread: dict, repo: str) -> list[int]:
    """The pull requests in this repo a thread's results name, its own or ones it only mentions."""
    results = json.dumps([thread.get("last_result"), thread.get("runs")])
    links = re.findall(r"github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)", results)
    return sorted({int(number) for source, number in links if source.lower() == repo.lower()})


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


def _has(workdir: str, tip: str, sha: str) -> bool:
    """Prove ancestry against the exact commit sent to GitHub. Neither the branch nor FETCH_HEAD is stable."""
    if sha == tip:
        return True
    if not sha:
        return False
    if _git("cat-file", "-e", sha, cwd=workdir).returncode != 0:
        if _git("fetch", "--quiet", "--no-write-fetch-head", "origin", sha, cwd=workdir).returncode != 0:
            return False
    return _git("--no-replace-objects", "merge-base", "--is-ancestor", tip, sha, cwd=workdir).returncode == 0


def _head(pull: dict, repo: str, branch: str, number: int) -> str:
    """Check the identity again on each read, including when a pull request closed while we waited."""
    if not isinstance(pull, dict) or pull.get("number") != number or pull.get("state") not in ("open", "closed"):
        raise Refused(f"couldn't verify pull request #{number}")
    head = pull.get("head")
    if not isinstance(head, dict) or not isinstance(head.get("sha"), str) or not re.fullmatch("[0-9a-f]{40}", head["sha"]):
        raise Refused(f"couldn't verify the head of pull request #{number}")
    source = head.get("repo", {"full_name": repo})
    if head.get("ref", branch) != branch or not isinstance(source, dict) or str(source.get("full_name")).lower() != repo.lower():
        raise Refused(f"pull request #{number} doesn't match the thread's branch")
    if pull["state"] == "closed" and pull.get("merged", bool(pull.get("merged_at"))) is not True:
        raise Refused(f"pull request #{number} was closed without merging")
    return head["sha"]


def pushed(workdir: str, thread: dict) -> bool:
    """Whether a thread's branch went to GitHub, or its results name a pull request there. Asks nobody but git."""
    repo = repo_of(workdir)
    known = _git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{thread['branch']}", cwd=workdir) if repo else None
    return bool(repo) and (known.returncode == 0 or bool(_linked(thread, repo)))


def merge(workdir: str, thread: dict, *, tip: str = "") -> int | None:
    """Merge the pull request open for a thread's branch, a draft too, and return its number; one already merged
    on GitHub counts. None when the branch has no pull request. Raises Refused with why it couldn't."""
    from vision.runs import branch_tip, uncommitted

    branch, worktree = thread["branch"], thread.get("worktree") or ""
    repo = repo_of(workdir)
    if not repo:
        return None
    linked = _linked(thread, repo)
    if not linked:
        known = _git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}", cwd=workdir)
        if known.returncode == 1:
            return None  # no sign this branch went to GitHub
        if known.returncode:
            raise Refused("couldn't check whether the branch went to GitHub")
    tip = tip or branch_tip(workdir, branch, worktree)

    def check_local():
        if branch_tip(workdir, branch, worktree) != tip:
            raise Refused("the thread's branch changed during merge, review its commits first")
        if why := uncommitted(worktree):
            raise Refused(why)

    if not (token := _token(workdir)):
        raise Refused("this computer isn't signed in to GitHub: `git push` or `gh auth login` there signs it in")
    head = urllib.parse.quote(f"{repo.split('/')[0]}:{branch}", safe="")
    pulls = _call(token, "GET", f"/repos/{repo}/pulls?state=all&per_page=20&head={head}")
    if not isinstance(pulls, list) or not all(isinstance(p, dict) and type(p.get("number")) is int for p in pulls):
        raise Refused("couldn't read the branch's pull requests")
    if not pulls:
        # Its work may have been pushed under another name. One its results only mention doesn't hold its commits.
        for n in linked:
            other = _call(token, "GET", f"/repos/{repo}/pulls/{n}")
            if _has(workdir, tip, str(((other or {}).get("head") or {}).get("sha") or "")):
                raise Refused(f"its work is in pull request #{n}, from another branch: merge that one on GitHub")
        return None
    # A branch can have had earlier ones, merged or closed: the open one counts, else the newest.
    live = [p for p in pulls if p.get("state") == "open"]
    if len(live) > 1:
        raise Refused(f"its branch has {len(live)} pull requests open: merge the right one on GitHub")
    pull = live[0] if live else max(pulls, key=lambda p: p["number"])
    number = pull["number"]
    at = f"/repos/{repo}/pulls/{number}"
    sha = _head(pull, repo, branch, number)
    if pull["state"] == "open":
        for n in range(MERGEABLE_TRIES):
            pull = _call(token, "GET", at)
            sha = _head(pull, repo, branch, number)
            if pull["state"] == "closed" or pull.get("mergeable") is not None:
                break
            if n < MERGEABLE_TRIES - 1:
                time.sleep(1)
    if not _has(workdir, tip, sha):
        raise Refused(f"couldn't verify pull request #{number} includes its local commits: tell it to push them")
    if pull["state"] == "closed":
        check_local()
        return number
    if pull.get("mergeable") is False:
        base = (pull.get("base") or {}).get("ref") or "the base branch"
        raise Refused(f"pull request #{number} conflicts with {base}: tell it to merge {base} into its branch and resolve them")
    if bad := _failed_checks(token, repo, sha):
        raise Refused(f"checks failed on pull request #{number} ({', '.join(bad[:3])}): tell it to fix them")
    if pull.get("draft"):
        if not pull.get("node_id"):
            raise Refused(f"couldn't verify draft pull request #{number}")
        check_local()
        out = _call(token, "POST", "/graphql", {"query": "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) "
                                                         "{ pullRequest { isDraft } } }", "variables": {"id": pull["node_id"]}})
        if not isinstance(out, dict):
            raise Refused(f"couldn't make draft pull request #{number} ready")
        if out.get("errors"):
            raise Refused(f"GitHub said no: {out['errors'][0].get('message') or 'the draft could not be made ready'}")
    allowed = _call(token, "GET", f"/repos/{repo}")
    if not isinstance(allowed, dict):
        raise Refused("couldn't verify the repository's merge settings")
    ways = {"squash": "allow_squash_merge", "merge": "allow_merge_commit", "rebase": "allow_rebase_merge"}
    how = next((way for way, setting in ways.items() if allowed.get(setting, True)), "merge")
    check_local()
    result = _call(token, "PUT", f"{at}/merge", {"merge_method": how, "sha": sha})
    if not isinstance(result, dict) or result.get("merged") is not True:
        raise Refused(f"GitHub didn't confirm the merge of pull request #{number}")
    return number


def _failed_checks(token: str, repo: str, sha: str) -> list[str]:
    try:
        runs = _call(token, "GET", f"/repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
    except (Refused, KeyError, TypeError):
        return []  # a sign-in that may not read checks: GitHub's own rules still hold
    return [r["name"] for r in runs if r.get("conclusion") in FAILED]
