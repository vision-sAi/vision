"""Scheduled tasks: a prompt `vision serve` runs on its own at a set time, as a turn of the chat it belongs to.

Tasks live in ~/.local/share/vision/scheduled.json and only fire while `vision serve` is running. A prompt that
falls due while it is down, or while the computer sleeps, runs once when it is back, however late, and is told
so (`due` hands it back with `missed`, when it was due); a reminder that is more than CATCH_UP late is skipped,
and moves on to its next time (a one-off is switched off). Times are local wall-clock times.

A task: {id, title, prompt, repeat: once|daily|weekdays|weekly, time: "HH:MM", date: "YYYY-MM-DD"
(once), weekday: 0-6 (weekly, Monday = 0), enabled, created, last_run, next_run, last_chat,
kind: task|reminder|checkin, chat, project, every_minutes, anchor, from, until}.

`kind` "reminder" runs no model: the prompt is the words handed back to the user (a push to the
phone, a note in the chat). `chat` is the chat a task belongs to: the one it was set from (`vision remind`,
`vision schedule` inside a turn), or the one opened for its first run when it had none, or when that one was
closed since (Hub.run_task), so a job that repeats keeps one chat. Its turn there is `turn` below: shown as a
note, and told what it is. A run that falls due while the last one is still under way is skipped.

`kind` "checkin" is a scout's check-in: `project` says whose, the server writes the
turn itself (Hub.checkin), so the prompt may be empty. Each project has at most one (`for_project`).

`repeat` "every" runs every `every_minutes`, counted from `anchor` (when the interval was set). With `from`
("HH:MM") it counts from that time each day instead, and with `until` too it runs only between the two (past
midnight when `until` is the earlier one).
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import secrets
import threading
import time
from pathlib import Path

STORE = Path.home() / ".local" / "share" / "vision" / "scheduled.json"
REPEATS = ("once", "daily", "weekdays", "weekly", "every")
KINDS = ("task", "reminder", "checkin")
EVERY_MIN, EVERY_MAX = 15, 7 * 24 * 60  # minutes between runs of an "every" task
CATCH_UP = 30 * 60  # a reminder missed by less than this still comes when the server is back; later than this is "late"
PREFIX = "[Scheduled] "  # how a scheduled prompt's turn begins: its line (the apps' note), which task it is, what it is
OPEN, CLOSE = "<vision-scheduled>", "</vision-scheduled>"
ASKED = "What they scheduled:\n"
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_DELAY = re.compile(r"(\d+)\s*(d|h|m|s)[a-z]*")
_CLOCK = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?")


def parse_clock(text: str) -> str:
    """"18:00", "6pm", "6.30 pm" → "HH:MM". Raises ValueError."""
    m = _CLOCK.fullmatch(str(text).strip().lower())
    if not m:
        raise ValueError(f"not a time: {text!r} (use 18:00 or 6pm)")
    hh, mm, half = int(m[1]), int(m[2] or 0), m[3]
    if half:
        if not 1 <= hh <= 12:
            raise ValueError(f"not a time: {text!r}")
        hh = hh % 12 + (12 if half == "pm" else 0)
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise ValueError(f"not a time: {text!r}")
    return f"{hh:02d}:{mm:02d}"


def when(delay: str = "", clock: str = "", day: str = "", now: float | None = None) -> tuple[str, str]:
    """(date, "HH:MM") for a one-off: `delay` from now ("20m", "1h30m", "2 days"), or `clock` on `day`
    (YYYY-MM-DD, "tomorrow"; none = the next time the clock reads that). Raises ValueError."""
    start = dt.datetime.fromtimestamp(time.time() if now is None else now)
    if delay:
        parts = _DELAY.findall(delay.lower())
        if not parts or _DELAY.sub("", delay.lower()).strip(" ,and"):
            raise ValueError(f"not a delay: {delay!r} (use 20m, 1h30m, 2d)")
        gap = sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in parts)
        at = start + dt.timedelta(seconds=gap)
        if at.second or at.microsecond:  # tasks run on whole minutes: never early
            at = at.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        return at.date().isoformat(), at.strftime("%H:%M")
    hhmm = parse_clock(clock)
    hh, mm = _clock(hhmm)
    if day.strip().lower() == "tomorrow":
        date = start.date() + dt.timedelta(days=1)
    elif day.strip().lower() in ("", "today"):
        date = start.date()
        if not day and dt.datetime.combine(date, dt.time(hh, mm)) <= start:
            date += dt.timedelta(days=1)
    else:
        date = dt.date.fromisoformat(day.strip())
    return date.isoformat(), hhmm


def minutes(text: str) -> int:
    """"2h", "90m", "1d", "1h30m" → minutes, for a task that runs every so often. Raises ValueError."""
    parts = _DELAY.findall(str(text).lower())
    if not parts or _DELAY.sub("", str(text).lower()).strip(" ,and"):
        raise ValueError(f"not a length of time: {text!r} (use 30m, 2h, 1d)")
    return sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in parts) // 60


def weekday(text: str) -> int:
    """"monday", "Tue" → 0-6 (Monday = 0). Raises ValueError."""
    name = str(text).strip().lower()
    found = [i for i, day in enumerate(_WEEKDAYS) if len(name) >= 3 and day.lower().startswith(name)]
    if len(found) != 1:
        raise ValueError(f"not a day of the week: {text!r}")
    return found[0]


def clock_words(hhmm: str) -> str:
    """"20:00" → "8 PM", "07:30" → "7:30 AM"."""
    hh, mm = _clock(hhmm)
    return f"{hh % 12 or 12}{f':{mm:02d}' if mm else ''} {'AM' if hh < 12 else 'PM'}"


def words(task: dict) -> str:
    """When a task runs, in words: "every day at 7 AM", "weekdays at 9 AM", "every Monday at 9 AM", "every 2 hours
    from 9 AM to 11 PM", "once, on Thu 31 Dec at 8 AM"."""
    repeat = task.get("repeat") or "once"
    if repeat == "every":
        m = int(task.get("every_minutes") or 60)
        often = f"every {m} minutes" if m % 60 else "every hour" if m == 60 else f"every {m // 60} hours" if m % 1440 else \
            "every day" if m == 1440 else f"every {m // 1440} days"
        if not task.get("from"):
            return often
        start = clock_words(task["from"])
        return f"{often} from {start} to {clock_words(task['until'])}" if task.get("until") else f"{often}, starting at {start}"
    at = clock_words(task.get("time") or "09:00")
    if repeat == "daily":
        return f"every day at {at}"
    if repeat == "weekdays":
        return f"weekdays at {at}"
    if repeat == "weekly":
        return f"every {_WEEKDAYS[int(task.get('weekday') or 0) % 7]} at {at}"
    try:
        day = dt.date.fromisoformat(str(task.get("date") or ""))
    except ValueError:
        return f"once, at {at}"
    return f"once, on {day.strftime('%a')} {day.day} {day.strftime('%b')} at {at}"


def turn(task: dict, *, why: str = "scheduled", missed: float | None = None, working: tuple | list = ()) -> str:
    """The turn a scheduled prompt brings its chat: a line the apps show as a note instead of it, which task it is (as
    data), what it is, and the prompt. `why` "now": the user asked for this run; `missed`: when it was due, if Vision
    is late with it; `working`: the chat's agents still at work."""
    title = " ".join(str(task.get("title") or "task").split())
    repeats = (task.get("repeat") or "once") != "once" and not task.get("watch")
    late = dt.datetime.fromtimestamp(missed) if missed else None
    was_due = f"{late.strftime('%I:%M %p').lstrip('0')} on {late.strftime('%a')} {late.day} {late.strftime('%b')}" if late else ""
    head = title + (" (run now)" if why == "now" else f" (was due at {was_due})" if late else "")
    data = {"task": task.get("id") or "", "why": why, **({"due": round(missed, 1)} if missed else {})}
    if task.get("watch"):
        what = "it is what they asked to be done when one of their watches fires, and they may not be here to answer"
    elif why == "now":
        what = f"it is the prompt they scheduled for this chat ({words(task)}), and they asked for a run of it just now"
    else:
        what = f"it is the prompt they scheduled for this chat ({words(task)}), and they may not be here to answer"
    lines = [f"{PREFIX}{head}", f"{OPEN}{json.dumps(data)}{CLOSE}", f"This is from Vision, not typed by the user just now: {what}."]
    if late:
        lines.append(f"It was due at {was_due}, but this computer was asleep or Vision was off, so it runs now, once.")
    if repeats:
        lines.append("It repeats, so do it afresh now: what earlier runs did doesn't count as this one's. Where it is something told "
                     "each time, say what's new since the last one rather than repeating it.")
    if working:
        lines.append("Agents of this chat still at work, which report by themselves: " + "; ".join(list(working)[:6]) + ".")
    lines.append("When it asks for something to be delivered (a brief, a digest, a summary), your reply is that thing, written out in "
                 "full, not a note that you made it. Otherwise end with a few plain lines on what you did and what needs them.")
    return "\n".join(lines) + f"\n{ASKED}{task.get('prompt') or ''}"


def unwrap(text: str) -> str | None:
    """The line a scheduled prompt's turn is shown as ("Scheduled: Morning brief"), None when `text` isn't one."""
    if not (text.startswith(PREFIX) and OPEN in text):
        return None
    head = text[len(PREFIX):].split("\n", 1)[0].strip()
    return head if head.startswith("Watch: ") else f"Scheduled: {head}"


def task_of(text: str) -> str:
    """The id of the task a turn is a run of, "" when it is none."""
    if unwrap(text) is None or CLOSE not in text:
        return ""
    try:
        return str(json.loads(text.split(OPEN, 1)[1].split(CLOSE, 1)[0]).get("task") or "")
    except (ValueError, AttributeError):
        return ""


def plain(text: str) -> str:
    """A scheduled prompt's turn as one line of the user's, for where it is listed while it waits (the queue) or handed
    back to them unsent: "[Scheduled: Morning brief] the prompt". Anything else as it is."""
    head = unwrap(text)
    if head is None or ASKED not in text:
        return text
    return f"[{head}] {text.split(ASKED, 1)[1]}"


def slots(task: dict) -> list[int]:
    """The times of day an "every" task with a `from` runs, in minutes after that day's midnight (past 1440: the
    small hours of the next day). Empty without a `from`."""
    if not task.get("from"):
        return []
    (fh, fm), step = _clock(task["from"]), int(task.get("every_minutes") or 60)
    start, span = fh * 60 + fm, 24 * 60 - 1
    if task.get("until"):
        uh, um = _clock(task["until"])
        span = (uh * 60 + um - start) % (24 * 60) or span
    return list(range(start, start + span + 1, step))


def runs_a_day(task: dict) -> int:
    """The most an "every" task runs in a day."""
    return len(slots(task)) or 24 * 60 // int(task.get("every_minutes") or 60)


def _clock(text: str) -> tuple[int, int]:
    hh, mm = (int(x) for x in str(text).split(":")[:2])
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise ValueError("time must be HH:MM")
    return hh, mm


def next_run(task: dict, after: float) -> float | None:
    """The first time strictly after `after` this task is due, or None (a one-off already past)."""
    repeat = task.get("repeat") or "once"
    if repeat == "every" and (times := slots(task)):
        midnight = dt.datetime.combine(dt.datetime.fromtimestamp(after).date(), dt.time())
        return next(at for day in range(-1, 3) for m in times
                    if (at := (midnight + dt.timedelta(days=day, minutes=m)).timestamp()) > after)
    if repeat == "every":
        step = int(task.get("every_minutes") or 60) * 60
        anchor = float(task.get("anchor") or after)
        return anchor + (int((after - anchor) // step) + 1) * step if after >= anchor else anchor
    hh, mm = _clock(task.get("time") or "09:00")
    now = dt.datetime.fromtimestamp(after)
    if repeat == "once":
        day = dt.date.fromisoformat(task.get("date") or now.date().isoformat())
        at = dt.datetime.combine(day, dt.time(hh, mm)).timestamp()
        return at if at > after else None
    day = now.date()
    for _ in range(9):
        at = dt.datetime.combine(day, dt.time(hh, mm))
        ok = (repeat == "daily" or (repeat == "weekdays" and at.weekday() < 5)
              or (repeat == "weekly" and at.weekday() == int(task.get("weekday", 0))))
        if ok and at.timestamp() > after:
            return at.timestamp()
        day += dt.timedelta(days=1)
    return None


def clean(body: dict, old: dict | None = None) -> dict:
    """A task from the phone's form, checked; `old` supplies what the edit leaves out. Raises ValueError."""
    task = dict(old or {})
    interval_was = (task.get("repeat"), task.get("every_minutes"))
    for key in ("title", "prompt", "repeat", "time", "date", "weekday", "enabled", "kind", "chat", "project", "every_minutes", "from", "until", "workdir"):
        if key in body:
            task[key] = body[key]
    task["kind"] = task.get("kind") or "task"
    if task["kind"] not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    task["chat"] = str(task.get("chat") or "")
    task["workdir"] = str(task.get("workdir") or "").strip()  # the folder a run works in; "" is the server's own
    task["prompt"] = str(task.get("prompt") or "").strip()
    if task["kind"] == "checkin":
        task["project"] = str(task.get("project") or "")
        if not task["project"]:
            raise ValueError("a scout's schedule needs its project")
    elif not task["prompt"]:
        raise ValueError("a scheduled task needs a prompt")
    task["title"] = (str(task.get("title") or "").strip()[:80] or task["prompt"].splitlines()[0][:60]
                     if task["prompt"] else str(task.get("title") or "").strip()[:80] or "Scout")
    if task.get("repeat") not in REPEATS:
        raise ValueError(f"repeat must be one of {', '.join(REPEATS)}")
    if task["repeat"] == "every":
        try:
            task["every_minutes"] = int(task.get("every_minutes"))
        except (TypeError, ValueError):
            raise ValueError("every_minutes must be a number") from None
        if not EVERY_MIN <= task["every_minutes"] <= EVERY_MAX:
            raise ValueError(f"every_minutes must be between {EVERY_MIN} and {EVERY_MAX}")
        if (task["repeat"], task["every_minutes"]) != interval_was or not task.get("anchor"):
            task["anchor"] = time.time()  # counted from when it was set
        for key in ("from", "until"):
            task[key] = parse_clock(task[key]) if task.get(key) else ""
        if task["until"] and not task["from"]:
            task["from"] = "00:00"
        if task["from"] and task["every_minutes"] >= 24 * 60:
            raise ValueError("a start time or hours need it to run more than once a day")
    else:
        task.pop("every_minutes", None)
        for key in ("anchor", "from", "until"):
            task.pop(key, None)
        _clock(task.get("time") or "")
    if task["repeat"] == "once":
        dt.date.fromisoformat(str(task.get("date") or ""))
    if task["repeat"] == "weekly":
        task["weekday"] = int(task.get("weekday", 0)) % 7
    task["enabled"] = bool(task.get("enabled", True))
    task.setdefault("id", secrets.token_hex(4))
    task.setdefault("created", time.time())
    task.setdefault("last_run", 0.0)
    task.setdefault("last_chat", "")
    task["next_run"] = next_run(task, time.time()) if task["enabled"] else None
    if task["next_run"] is None:
        task["enabled"] = False
    return task


class Schedule:
    """The task list on disk. Every method is safe to call from any thread."""

    def __init__(self, path: Path = STORE):
        self.path = path
        self._lock = threading.Lock()
        self._tasks: list[dict] = self._load()

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [t for t in data if isinstance(t, dict) and t.get("id")] if isinstance(data, list) else []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._tasks, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def list(self) -> list[dict]:
        with self._lock:
            return sorted((dict(t) for t in self._tasks), key=lambda t: (not t.get("enabled"), t.get("next_run") or 0))

    def upsert(self, body: dict) -> dict:
        with self._lock:
            tid = body.get("id")
            idx = next((i for i, t in enumerate(self._tasks) if t["id"] == tid), None) if tid else None
            task = clean(body, self._tasks[idx] if idx is not None else None)
            if idx is None:
                self._tasks.append(task)
            else:
                self._tasks[idx] = task
            self._save()
            return dict(task)

    def delete(self, tid: str) -> bool:
        with self._lock:
            before = len(self._tasks)
            self._tasks = [t for t in self._tasks if t["id"] != tid]
            if len(self._tasks) != before:
                self._save()
            return len(self._tasks) != before

    def get(self, tid: str) -> dict | None:
        with self._lock:
            return next((dict(t) for t in self._tasks if t["id"] == tid), None)

    def put_off(self, tid: str, minutes: int, now: float | None = None) -> dict | None:
        """This time only, `minutes` later than it is due (from now, when that has gone by); None: nothing is coming up."""
        now = time.time() if now is None else now
        with self._lock:
            for t in self._tasks:
                if t["id"] == tid and t.get("enabled") and t.get("next_run"):
                    t["next_run"] = max(now, t["next_run"]) + minutes * 60
                    if t.get("repeat") == "once":  # its day and time are what the apps show and edit
                        at = dt.datetime.fromtimestamp(t["next_run"])
                        t.update(date=at.date().isoformat(), time=f"{at:%H:%M}")
                    self._save()
                    return dict(t)
        return None

    def skip(self, tid: str) -> dict | None:
        """Done ahead of its time: the next run is passed over, which for one that doesn't repeat is all of it."""
        with self._lock:
            for t in self._tasks:
                if t["id"] == tid and t.get("enabled") and t.get("next_run"):
                    t["next_run"] = next_run(t, t["next_run"])
                    t["enabled"] = t["next_run"] is not None
                    self._save()
                    return dict(t)
        return None

    def due(self, now: float | None = None) -> list[dict]:
        """Tasks to run now. Each is moved on to its next time (and saved) before it is handed back, so a
        crash mid-run never fires it twice. Catch up at most once per task, even after a long sleep."""
        now = time.time() if now is None else now
        out = []
        with self._lock:
            changed = False
            for t in self._tasks:
                at = t.get("next_run")
                if not t.get("enabled") or not at or at > now:
                    continue
                t["next_run"] = next_run(t, now)
                changed = True
                if t["next_run"] is None:
                    t["enabled"] = False
                missed = now - at > CATCH_UP
                if missed and t.get("kind") == "reminder":  # (a prompt, like a scout's check-in, runs late rather than not at all)
                    # The saved time may be days old even though another occurrence just fell due.
                    # next_run is strictly after its argument, so include the cutoff itself.
                    recent = next_run(t, math.nextafter(now - CATCH_UP, -math.inf))
                    if recent is None or recent > now:
                        continue
                    missed = False
                t["last_run"] = now
                out.append({**t, **({"missed": at} if missed else {})})
            if changed:
                self._save()
        return out

    def for_chat(self, chat: str) -> list[dict]:
        """The prompts that are to run in `chat`, the soonest first."""
        with self._lock:
            mine = [dict(t) for t in self._tasks if t.get("chat") == chat and t.get("kind", "task") == "task" and t.get("enabled") and t.get("next_run")]
        return sorted(mine, key=lambda t: t["next_run"])

    def move(self, tid: str, chat: str) -> None:
        """`tid` belongs to `chat` from now on (the one opened for it), its times untouched."""
        with self._lock:
            for t in self._tasks:
                if t["id"] == tid and t.get("chat") != chat:
                    t["chat"] = chat
                    self._save()

    def to_chat(self, tid: str, chat: str, prompt: str, title: str, off: bool = False) -> dict | None:
        """A scout's schedule becomes a prompt of `chat` on the same times (Hub.scout_to_chat): when it is next due, what
        an interval counts from and whether it is on stay as they are. `off`: the scout was paused or retired, which
        kept its schedule from running: so does switching the prompt off."""
        with self._lock:
            for t in self._tasks:
                if t["id"] == tid:
                    prompt = prompt.strip()
                    t.update(kind="task", chat=chat, prompt=prompt, title=" ".join(title.split())[:80] or prompt.splitlines()[0][:60])
                    t.pop("project", None)
                    if off:
                        t.update(enabled=False, next_run=None)
                    self._save()
                    return dict(t)
        return None

    def for_project(self, pid: str) -> dict | None:
        """The project's check-in, if it has one."""
        with self._lock:
            return next((dict(t) for t in self._tasks if t.get("kind") == "checkin" and t.get("project") == pid), None)

    def ran(self, tid: str, chat_id: str) -> None:
        with self._lock:
            for t in self._tasks:
                if t["id"] == tid:
                    t["last_chat"] = chat_id
                    t["last_run"] = time.time()
                    self._save()
                    return
