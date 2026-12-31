"""Watchers: `vision serve` checks something on a timer, with no model, and tells the user when it turns.

A watch runs a command in the user's shell (`cmd`: PowerShell on Windows, $SHELL elsewhere) or fetches a page (`url`) every `every` seconds and fires on its `when`:
  change  what it printed (or the page's text) differs from last time; the first check only takes a baseline
  match   `pattern` (a regular expression, case-insensitive) is found in it, having not been at the check before
  ok      the command exits 0, having not before (e.g. `curl -fs https://site/health`)
  state   it goes down or comes back: a command is up while it exits 0, a page while it answers below 400 (one that
          can't be reached is down). Only once `confirm` checks in a row agree, so one slow answer isn't an outage
Firing pushes to the phones and notes the chat it was set from; with `then` (a prompt) that prompt runs as a turn
there (a fresh chat when that chat has gone) with what was seen. A watch fires once and switches off, unless
`keep`: then it carries on, and match / ok fire again only after it stopped matching in between.

A check that fails (the command errors in change / match, a timeout, the page unreachable) fires nothing and
leaves the baseline alone; the ERRORS_TELLth failure in a row is told once.

Watches live in ~/.local/share/vision/watches.json (0600: a command can hold a key): {id, title, cmd | url, every,
when, pattern, then, keep, chat, enabled, created, next_check, last_check, last_hash, last_output, matched, errors,
last_error, fired, last_fired}. One with a `project` is a scout's trigger: made, judged and shown by events.py,
kept and timed here, and left out of the watch list.
"""
from __future__ import annotations

import copy
import difflib
import hashlib
import html
import json
import os
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

STORE = Path.home() / ".local" / "share" / "vision" / "watches.json"
WHENS = ("change", "match", "ok", "state")
EVERY_MIN, EVERY_MAX, EVERY_DEFAULT = 30, 7 * 24 * 3600, 300  # seconds between checks
CMD_TIMEOUT, URL_TIMEOUT = 120, 30
KEEP_CHARS = 20_000  # of the last output, kept to say what changed
ERRORS_TELL = 3
MAX_WATCHES = 50
CONFIRM = 2  # checks in a row that must agree before `state` turns
NOT_RUN = (126, 127)  # a shell's exit codes for a command it couldn't start
_SPAN = re.compile(r"(\d+)\s*(d|h|m|s)[a-z]*")


def parse_every(text) -> int:
    """"5m", "90s", "1h30m", or a number of seconds → seconds. Raises ValueError."""
    raw = str(text).strip().lower()
    if raw.isdigit():
        return int(raw)
    parts = _SPAN.findall(raw)
    if not parts or _SPAN.sub("", raw).strip(" ,and"):
        raise ValueError(f"not an interval: {text!r} (use 90s, 5m, 1h)")
    return sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in parts)


def clean(body: dict) -> dict:
    """A new watch from `vision watch` or an app, checked. Raises ValueError."""
    if not isinstance(body, dict):
        raise ValueError("send {title, cmd | url, every, when, pattern?, then?, keep?}")
    cmd, url = str(body.get("cmd") or "").strip(), str(body.get("url") or "").strip()
    if bool(cmd) == bool(url):
        raise ValueError("give one of a command to run or a url to fetch")
    if url and not re.match(r"https?://", url, re.I):
        raise ValueError("the url must start with http:// or https://")
    every = parse_every(body.get("every") or EVERY_DEFAULT)
    if not EVERY_MIN <= every <= EVERY_MAX:
        raise ValueError(f"check at most every {EVERY_MIN}s and at least once a week")
    when = str(body.get("when") or ("match" if body.get("pattern") else "change"))
    if when not in WHENS:
        raise ValueError(f"when must be one of {', '.join(WHENS)}")
    if when == "ok" and not cmd:
        raise ValueError("`ok` is a command's exit code: watch a url with change or match")
    pattern = str(body.get("pattern") or "")
    if when == "match":
        if not pattern:
            raise ValueError("match needs a pattern")
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"not a regular expression: {e}") from None
    title = " ".join(str(body.get("title") or "").split())[:80] or (cmd or url)[:60]
    now = time.time()
    return {"id": secrets.token_hex(4), "title": title, **({"cmd": cmd} if cmd else {"url": url}), "every": every,
            "when": when, "pattern": pattern, "then": str(body.get("then") or "").strip(), "keep": bool(body.get("keep")),
            "chat": str(body.get("chat") or ""), "enabled": True, "created": now, "next_check": now, "last_check": 0.0,
            "last_hash": "", "last_output": "", "matched": False, "errors": 0, "last_error": "", "fired": 0,
            "last_fired": 0.0, **({"confirm": CONFIRM} if when == "state" else {})}


def page_text(raw: str, content_type: str = "") -> str:
    """A page as the words on it: an HTML page loses its scripts, styles and tags; whitespace is collapsed."""
    if "html" in content_type.lower() or re.search(r"<html|<body|<div", raw[:2000], re.I):
        raw = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw)
        raw = re.sub(r"(?s)<!--.*?-->", " ", raw)
        raw = html.unescape(re.sub(r"(?s)<[^>]+>", "\n", raw))
    lines = (" ".join(line.split()) for line in raw.splitlines())
    return "\n".join(line for line in lines if line)


def check(watch: dict) -> tuple[bool, str, str]:
    """Run one check: (ok, text, error). `ok` is a command's exit 0 (a page that loaded); `error` is set when
    the check itself failed, so nothing can be said about it this time."""
    state = watch.get("when") == "state"  # here a failure is the answer, not a broken check
    if watch.get("cmd"):
        from vision.procs import user_shell

        try:
            done = subprocess.run(user_shell(watch["cmd"]), capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=CMD_TIMEOUT, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            if state:
                return False, f"no answer in {CMD_TIMEOUT}s", ""
            return False, "", f"the command took over {CMD_TIMEOUT}s"
        except OSError as e:
            return False, "", f"the command didn't run: {e}"
        text = ((done.stdout or "") + (done.stderr or "")).strip()
        if state and done.returncode in NOT_RUN:
            return False, text, f"the command didn't run (exit {done.returncode}): {text[-200:]}"
        if done.returncode != 0 and watch.get("when") not in ("ok", "state"):
            return False, text, f"the command failed (exit {done.returncode}): {text[-200:]}"
        return done.returncode == 0, text, ""
    import httpx

    try:
        resp = httpx.get(watch["url"], follow_redirects=True, timeout=URL_TIMEOUT,
                         headers={"User-Agent": "Mozilla/5.0 (compatible; Vision watch)"})
    except httpx.HTTPError as e:
        if state:
            return False, f"couldn't reach it: {e}", ""
        return False, "", f"couldn't fetch it: {e}"
    if resp.status_code >= 400 and state:
        return False, f"answered {resp.status_code}\n{page_text(resp.text, resp.headers.get('content-type', ''))[:2000]}", ""
    if resp.status_code >= 400:
        return False, "", f"the page answered {resp.status_code}"
    return True, page_text(resp.text, resp.headers.get("content-type", "")), ""


def changes(before: str, after: str, limit: int = 30) -> str:
    """What changed between two outputs, as the lines added (+) and gone (-)."""
    out = [line for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
           if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return "\n".join(out[:limit]) + (f"\n… and {len(out) - limit} more lines" if len(out) > limit else "")


def judge(watch: dict, ok: bool, text: str, error: str, now: float | None = None) -> dict | None:
    """Apply one check's result to `watch` (in place). Returns what to tell: {kind: fired | failing, text,
    detail} or None. A scout's trigger (`project`) also hears when a match or ok stops holding: {kind: cleared}."""
    now = time.time() if now is None else now
    watch["last_check"] = now
    if error:
        watch["errors"] = int(watch.get("errors") or 0) + 1
        watch["last_error"] = error
        if watch["errors"] == ERRORS_TELL:
            return {"kind": "failing", "text": f"has failed {ERRORS_TELL} checks in a row: {error}", "detail": error}
        return None
    watch["errors"], watch["last_error"] = 0, ""
    before = str(watch.get("last_output") or "")
    digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
    fired = None
    when = watch.get("when")
    if when == "change":
        if watch.get("last_hash") and digest != watch["last_hash"]:
            fired = {"kind": "fired", "text": "changed", "detail": changes(before, text) or text[-1500:]}
    else:
        if when == "state":
            fired = _judge_state(watch, ok, text, now)
            now_matched = watch["matched"]
        elif when == "match":
            hit = re.search(watch.get("pattern") or "", text, re.I | re.M)
            now_matched, line = bool(hit), _line_of(text, hit) if hit else ""
        else:
            now_matched, line = ok, text[-1500:]
        if when != "state" and watch.get("project") and watch.get("matched") and not now_matched:
            watch["matched"] = False
            watch["last_hash"], watch["last_output"] = digest, text[-KEEP_CHARS:]
            return {"kind": "cleared", "text": "stopped matching" if when == "match" else "stopped succeeding", "detail": text[-1500:]}
        if when != "state" and now_matched and not watch.get("matched"):
            fired = {"kind": "fired", "text": "matched" if when == "match" else "succeeded", "detail": line or text[-1500:]}
        watch["matched"] = now_matched
    watch["last_hash"], watch["last_output"] = digest, text[-KEEP_CHARS:]
    if fired:
        watch["fired"] = int(watch.get("fired") or 0) + 1
        watch["last_fired"] = now
        if not watch.get("keep"):
            watch["enabled"] = False
            watch["next_check"] = None
    return fired


def _judge_state(watch: dict, ok: bool, text: str, now: float) -> dict | None:
    """`state`: `matched` is "it is down", `state` "" until the first check has taken the baseline, `turning` how
    many checks in a row said otherwise and `since` when the first of them did."""
    down = not ok
    if not watch.get("state"):
        watch["matched"], watch["state"], watch["turning"], watch["since"] = down, "down" if down else "up", 0, now
        return None
    if down == bool(watch.get("matched")):
        watch["turning"] = 0
        return None
    watch["turning"] = int(watch.get("turning") or 0) + 1
    if watch["turning"] == 1:
        watch["turned"] = now
    if watch["turning"] < int(watch.get("confirm") or CONFIRM):
        return None
    watch["matched"], watch["state"], watch["turning"], watch["since"] = down, "down" if down else "up", 0, watch.get("turned") or now
    return {"kind": "fired", "text": "went down" if down else "came back up", "detail": text[-1500:]}


def _line_of(text: str, hit: re.Match) -> str:
    start = text.rfind("\n", 0, hit.start()) + 1
    end = text.find("\n", hit.end())
    return text[start:end if end >= 0 else len(text)][:500]


class Watches:
    """The watch list on disk. Every method is safe to call from any thread."""

    def __init__(self, path: Path = STORE):
        self.path = path
        self._lock = threading.Lock()
        self._watches: list[dict] = self._load()
        self._running: set[str] = set()

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [w for w in data if isinstance(w, dict) and w.get("id")] if isinstance(data, list) else []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._watches, indent=1), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    @staticmethod
    def public(w: dict) -> dict:
        """A watch as listed: without the output it keeps to compare against."""
        return {k: v for k, v in w.items() if k not in ("last_output", "last_hash", "turning", "turned")}

    def list(self) -> list[dict]:
        with self._lock:
            return sorted((self.public(w) for w in self._watches if not w.get("project")), key=lambda w: (not w.get("enabled"), -w.get("created", 0)))

    def get(self, wid: str) -> dict | None:
        with self._lock:
            return next((dict(w) for w in self._watches if w["id"] == wid), None)

    def add(self, body: dict) -> dict:
        watch = clean(body)
        with self._lock:
            live = [w for w in self._watches if w.get("enabled") and not w.get("project")]
            if len(live) >= MAX_WATCHES:
                raise ValueError(f"{MAX_WATCHES} watches are on already: cancel one first")
            self._watches.append(watch)
            self._save()
        return self.public(watch)

    def delete(self, wid: str) -> bool:
        with self._lock:
            before = len(self._watches)
            self._watches = [w for w in self._watches if w["id"] != wid]
            if len(self._watches) != before:
                self._save()
            return len(self._watches) != before

    # -- a scout's triggers (events.py): the same store and clock, never in the lists above
    def triggers(self, project: str = "") -> list[dict]:
        """The triggers of one scout, or of all, oldest first."""
        with self._lock:
            return [copy.deepcopy(w) for w in self._watches if w.get("project") and project in ("", w["project"])]

    def put(self, trigger: dict) -> None:
        with self._lock:
            self._watches.append(trigger)
            self._save()

    def change(self, wid: str, fn: Callable[[dict], object]) -> object:
        """Run `fn` on the stored watch itself and save: what it returned, or None when the watch has gone."""
        with self._lock:
            w = next((w for w in self._watches if w["id"] == wid), None)
            if w is None:
                return None
            out = fn(w)
            self._save()
            return out

    def checked(self, wid: str) -> None:
        """A trigger's check has ended (`record` says so for the watches it judges)."""
        with self._lock:
            self._running.discard(wid)

    def due(self, now: float | None = None, held: Callable[[dict], bool] | None = None) -> list[dict]:
        """Watches to check now, each moved on to its next check first (and not handed out again while its
        check is still running). `held`: triggers to leave for now (their scout is paused, the network is waking)."""
        now = time.time() if now is None else now
        out = []
        with self._lock:
            for w in self._watches:
                at = w.get("next_check")
                if not w.get("enabled") or at is None or at > now or w["id"] in self._running:
                    continue
                if w.get("project") and held is not None and held(w):
                    continue
                w["next_check"] = now + int(w.get("every") or EVERY_DEFAULT)
                self._running.add(w["id"])
                out.append(dict(w))
        return out

    def record(self, wid: str, ok: bool, text: str, error: str, now: float | None = None) -> tuple[dict, dict | None] | None:
        """A check's result: (the watch as it is now, what to tell or None); None if it was cancelled meanwhile."""
        with self._lock:
            self._running.discard(wid)
            w = next((w for w in self._watches if w["id"] == wid), None)
            if w is None:
                return None
            told = judge(w, ok, text, error, now)
            self._save()
            return self.public(w), told
