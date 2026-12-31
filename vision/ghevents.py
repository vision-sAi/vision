"""A scout's GitHub triggers: new issues, and CI going red. Asked every couple of minutes, so it needs no address the internet
can reach, with the sign-in git or `gh` already has here (pulls._token). github.com only.

The first check only takes in what is there. After that an issue is new once; a workflow is an event when its newest finished
run on the branch went from green to red, and the next only after it has been green again. Going by each workflow's newest run
means one that finishes late, or an old one run again, can't turn it.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from vision import events
from vision.pulls import API, TIMEOUT_S, Refused, _token

RED = ("failure", "timed_out", "startup_failure")  # cancelled is somebody's choice
MEMBERS = ("OWNER", "MEMBER", "COLLABORATOR")
SEEN = 1000
LOG_TAIL, LOG_JOBS = 4000, 3
LOG_BYTES = 20 * 1024 * 1024
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")


def token(folder: str) -> str:
    return _token(folder)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def get(tok: str, path: str, etag: str = "") -> tuple[int, object, dict]:
    """(status, data, headers) of a GET: 200, 304 (nothing new, and free) or a redirect, unfollowed. Raises Refused."""
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {tok}", "User-Agent": "Vision",
                                                      **({"If-None-Match": etag} if etag else {})})
    try:
        with urllib.request.build_opener(_Stay).open(req, timeout=TIMEOUT_S) as r:
            return r.status, json.loads(r.read() or b"null"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        head = {k.lower(): v for k, v in (e.headers or {}).items()}
        if e.code in (301, 302, 304, 307, 308):
            return e.code, None, head
        if e.code in (403, 429) and head.get("x-ratelimit-remaining") == "0":
            raise Refused("GitHub's hourly limit is used up") from None
        raise Refused({401: "GitHub didn't take this computer's sign-in", 404: "GitHub can't find that repository (or this sign-in can't see it)"}.get(
            e.code, f"GitHub said no (error {e.code})")) from None
    except (OSError, ValueError) as e:
        raise Refused(f"GitHub couldn't be reached ({getattr(e, 'reason', e)})") from None


def check(t: dict, tok: str, now: float) -> tuple[list[dict], dict]:
    """What is new for trigger `t`: (events, what to change on it). Raises Refused."""
    if not tok:
        raise Refused("this computer isn't signed in to GitHub: `gh auth login` there signs it in")
    return (_issues if t["events"] == "issues" else _ci)(t, tok, now)


def _issues(t: dict, tok: str, now: float) -> tuple[list[dict], dict]:
    # state=all: closing issues must not slide old ones into the page, where they would look new.
    query = {"state": "all", "sort": "created", "direction": "desc", "per_page": 100, **({"labels": t["label"]} if t.get("label") else {})}
    status, got, head = get(tok, f"/repos/{t['repo']}/issues?{urllib.parse.urlencode(query)}", t.get("etag") or "")
    if status == 304:
        return [], {}
    if not isinstance(got, list):
        raise Refused("GitHub's answer couldn't be read")
    rows = [i for i in got if isinstance(i, dict) and type(i.get("number")) is int]
    seen = t.get("seen")
    numbers = [i["number"] for i in rows]  # pull requests are listed among the issues, and numbered with them
    change = {"etag": head.get("etag", ""), "seen": sorted({*(seen or []), *numbers})[-SEEN:]}
    if seen is None:
        return [], change
    # Without a label only a higher number is new; with one, an older issue is when it gets the label.
    top, known = max(seen, default=0), set(seen)
    fresh = [i for i in rows if i["number"] not in known and (t.get("label") or i["number"] > top)]
    out = []
    for i in reversed(fresh):
        if "pull_request" in i or i.get("state") == "closed" or (t.get("from") == "members" and i.get("author_association") not in MEMBERS):
            continue
        out.append(events._event(f"issue {i['number']}", "new", f"issue #{i['number']} was opened on {t['repo']}", {
            "number": i["number"], "title": i.get("title"), "author": (i.get("user") or {}).get("login"), "author_is": i.get("author_association"),
            "labels": [x.get("name") for x in i.get("labels") or [] if isinstance(x, dict)], "url": i.get("html_url"),
            "body": events.clip(str(i.get("body") or ""), 5000)}, now, brief=i.get("title") or ""))
    return out, change


def _ci(t: dict, tok: str, now: float) -> tuple[list[dict], dict]:
    change: dict = {}
    branch = t.get("branch") or t.get("main") or ""
    if not branch:
        _, repo, _ = get(tok, f"/repos/{t['repo']}")
        branch = change["main"] = str((repo or {}).get("default_branch") or "main") if isinstance(repo, dict) else "main"
    query = urllib.parse.urlencode({"branch": branch, "status": "completed", "per_page": 100, "exclude_pull_requests": "true"})
    status, got, head = get(tok, f"/repos/{t['repo']}/actions/runs?{query}", t.get("etag") or "")
    if status == 304:
        return [], change
    rows = got.get("workflow_runs") if isinstance(got, dict) else None
    if not isinstance(rows, list):
        raise Refused("GitHub's answer couldn't be read")
    newest: dict[str, dict] = {}
    for run in rows:
        # A fork's branch can be called main too: only this repository's own runs count.
        if not isinstance(run, dict) or run.get("event") == "pull_request" or \
                str((run.get("head_repository") or {}).get("full_name") or "").lower() != t["repo"].lower():
            continue
        if run.get("conclusion") != "success" and run.get("conclusion") not in RED:
            continue
        key = str(run.get("workflow_id"))
        if key not in newest or run.get("run_number", 0) > newest[key].get("run_number", 0):
            newest[key] = run
    seen = t.get("seen")
    now_is = {key: "red" if run["conclusion"] in RED else "green" for key, run in newest.items()}
    change.update(etag=head.get("etag", ""), seen={**(seen or {}), **now_is})
    out = []
    for key, run in newest.items():
        was = (seen or {}).get(key)
        name = str(run.get("name") or "a workflow")
        data = {"workflow": name, "run": run.get("id"), "number": run.get("run_number"), "attempt": run.get("run_attempt"), "conclusion": run.get("conclusion"),
                "branch": branch, "commit": run.get("head_sha"), "message": events.clip(str((run.get("head_commit") or {}).get("message") or ""), 1000),
                "started_by": run.get("event"), "url": run.get("html_url")}
        if now_is[key] == "green":
            if was != "green":
                out.append(events._event(f"ci {key}", "off", f"CI is green again on {branch}", data, now))
        elif seen is not None and was != "red":
            out.append(events._event(f"ci {key}", "on", f"CI failed on {branch} of {t['repo']}", data, now, alarm=True, brief=f"{name}: {run.get('conclusion')}"))
    return out, change


def details(t: dict, rec: dict, tok: str) -> list:
    """What the look needs and can't fetch itself: for a failed run its failed jobs, steps and the end of their logs (an issue
    came whole). Whatever can't be had is said, never raised."""
    out: list = []
    if t.get("events") != "ci":
        return out
    for ev in rec.get("events") or []:
        run = (ev.get("data") or {}).get("run") if isinstance(ev.get("data"), dict) else None
        if type(run) is not int or len(out) >= LOG_JOBS:
            continue
        try:
            _, got, _ = get(tok, f"/repos/{t['repo']}/actions/runs/{run}/jobs?per_page=100")
            jobs = [j for j in (got or {}).get("jobs") or [] if isinstance(j, dict) and j.get("conclusion") in RED]
        except Refused as e:
            out.append({"run": run, "jobs": str(e)})
            continue
        for job in jobs[:LOG_JOBS - len(out)]:
            steps = [s.get("name") for s in job.get("steps") or [] if isinstance(s, dict) and s.get("conclusion") in RED]
            out.append({"run": run, "job": job.get("name"), "failed_steps": steps, "end_of_log": _log(t["repo"], job.get("id"), tok)})
    return out


def _log(repo: str, job, tok: str) -> str:
    try:
        status, _, head = get(tok, f"/repos/{repo}/actions/jobs/{int(job)}/logs")
        where = head.get("location") or ""
        if status not in (301, 302, 307, 308) or not where.startswith("https://"):
            return "no log"
        # The address is another host's and signed already: the token stays with GitHub.
        with urllib.request.urlopen(urllib.request.Request(where, headers={"User-Agent": "Vision"}), timeout=TIMEOUT_S * 2) as r:  # noqa: S310
            text = r.read(LOG_BYTES).decode("utf-8", "replace")
    except (Refused, OSError, ValueError, TypeError) as e:
        return f"the log couldn't be read ({e})"
    return tail(text)


def tail(log: str) -> str:
    """The end of the part that failed: GitHub writes the cleanup of the steps after it below it, often more than LOG_TAIL of it."""
    lines = [STAMP.sub("", line) for line in log.lstrip("\ufeff").splitlines()]
    last = max((i for i, line in enumerate(lines) if line.startswith("##[error]")), default=len(lines) - 1)
    return "\n".join(lines[:last + 1])[-LOG_TAIL:]
