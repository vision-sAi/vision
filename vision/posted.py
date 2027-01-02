"""Keeping the user posted: what Conductor's jobs say while they are at work, as rows in its chat (conductor.py).

A job's agent says so itself when it reaches a turning point, on a line that begins with `Update:` (ASKED, taken out of what
it says by split). That costs no turn of any model, and Conductor stays free to talk to the user. What the code can see for
itself is added: a plan that ran out and is back, and a job nobody has heard of for a while. Nothing here notifies a phone:
done, stuck and asking do that, as ever.

How much of it there is, `[conductor] updates`, and for one job the user's own word on it:
    all      also each new step, in the agent's own words
    points   the turning points
    end      nothing until it is over

An update: {agent, chat, place, title, text, at, kind: "point" | "step" | "wait" | "still"}. Those that come one after the
other are one row of the chat, {role: "note", text, updates: [...]}, so that a long job doesn't push the conversation out of
it. `text` is the same in plain lines, for an app that doesn't draw updates."""

from __future__ import annotations

import re
import threading
import time

LEVELS = ("all", "points", "end")
DEFAULT = "points"
_WORDS = {"all": "all", "everything": "all", "every": "all", "points": "points", "point": "points", "turning": "points", "turning points": "points",
          "turning-points": "points", "normal": "points", "default": "points", "end": "end", "only the end": "end", "quiet": "end", "off": "end", "none": "end"}
SAYS = {"all": "every step", "points": "turning points", "end": "only the end"}

KEPT = 30            # updates an agent's record holds, the newest
ROW_KEEPS = 60       # …and one row of the chat
TEXT_CHARS = 280
PLAIN_LINES = 5      # of a row, for an app that doesn't draw updates
STEP_GAP_S = 20.0    # between two steps of one job: the last of those in between is the one told
STILL_S = 600.0      # a job at work that has said nothing for this long is told of anyhow, and then less and less often
STILL_MAX_S = 3600.0
AT_ONCE = 5          # of what one job says at once (its computer was away), the newest

# What an agent of Conductor's is told (Crew._note), where what it says can be told from its result (runs.followed).
ASKED = ("The user is kept posted in their chat while you work. At a turning point, put one line of its own in what you say before your next call, "
         "beginning with `Update:`, for instance `Update: Found the cause: the login expires a minute too early.` Turning points are: you know the "
         "cause or have settled on a way, the main part stands, the checks passed or failed, something turned out otherwise than expected or will "
         "take much longer. One plain sentence of at most 20 words for somebody who doesn't read code: no paths, no names from the code. A few in a "
         "whole job, and only what is true by then: none as you begin, none for a mere step, none for your result, which they get anyway.")

_LINE = re.compile(r"^[\s>*_#-]*update[\s*_]*:[\s*_]*(\S.*?)[\s*_]*$", re.IGNORECASE)


def level_of(word, default: str | None = None) -> str:
    """One of LEVELS for what somebody wrote. ValueError for anything else, unless there is a `default`."""
    found = _WORDS.get(" ".join(str(word or "").lower().split()))
    if found is None:
        if default is not None:
            return default
        raise ValueError("how much to hear of a job is one of: everything, points (its turning points) or end (only how it ended)")
    return found


def one_line(text, chars: int = TEXT_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= chars else text[:chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def split(text: str) -> tuple[list[str], str]:
    """(the updates in what an agent said, the rest of it)."""
    if "pdate" not in text and "PDATE" not in text:
        return [], text
    updates, rest = [], []
    for line in text.splitlines():
        if m := _LINE.match(line):
            updates.append(one_line(m[1]))
        else:
            rest.append(line)
    return updates, "\n".join(rest)


def plain(text: str) -> str:
    """What an agent said, for a page that shows all of it: an update is a sentence like any other there."""
    return "\n".join(m[1] if (m := _LINE.match(line)) else line for line in text.splitlines()) if "pdate" in text or "PDATE" in text else text


def kept(thread: dict, said: list[str]) -> list[dict]:
    """A thread's `updates` with what it has just said."""
    last, now = list(thread.get("updates") or []), time.time()
    for text in said:
        if text and text not in [u["text"] for u in last[-3:]]:
            # (Each later than the one before, however quick: the time is what tells which have been posted.)
            last.append({"at": round(max(now, last[-1]["at"] + 0.001 if last else 0), 3), "text": text})
    return last[-KEPT:]


# ---------------------------------------------------------------- the chat's rows
def line_of(update: dict) -> str:
    """One update as a line: "Website, Menu: Found the cause"."""
    name = ", ".join(x for x in (update.get("place"), update.get("title")) if x)
    return f"{name}: {update.get('text') or ''}" if name else str(update.get("text") or "")


def add(rows: list[dict], update: dict) -> None:
    """Put an update at the end of a chat's rows: into the last one when that is updates too."""
    before = (rows[-1].get("updates") or []) if rows else []
    updates = [*before, update][-ROW_KEEPS:]
    row = {"role": "note", "text": "\n".join(line_of(u) for u in updates[-PLAIN_LINES:]), "updates": updates}
    rows[len(rows) - bool(before):] = [row]  # (a new row: the one that was there may have been handed out)


# ---------------------------------------------------------------- what of it is posted, and when
class Posted:
    """Decides what of a job's progress goes into Conductor's chat. `saw` is called on every change of a job, from any
    thread; `tick` every few seconds."""

    def __init__(self, conductor):
        self.conductor = conductor
        self._lock = threading.RLock()
        self._jobs: dict[str, dict] = {}  # agent id → {at, text, step, state, still}: what was last said of it, and when

    def level(self, aid: str = "") -> str:
        job = self.conductor.book.job(aid) if aid else None
        return level_of((job or {}).get("updates") or self.conductor.hub.cfg.conductor.updates, DEFAULT)

    def saw(self, t: dict) -> None:
        from vision.conductor import stands

        c, aid = self.conductor, t["id"]
        if c.away or c.chat is None:
            return
        with self._lock:
            level, job, now = self.level(aid), c.book.job(aid) or {}, time.time()
            new = [u for u in t.get("updates") or [] if u["at"] > (job.get("posted") or 0)]
            if new:
                c.book.keep_job(aid, posted=new[-1]["at"])
            seen = self._jobs.setdefault(aid, {"at": 0.0, "text": "", "step": _step_of(t), "state": "", "still": STILL_S})
            if t["state"] != "working":
                if level != "end":  # what it said right before it stopped still belongs to how it went
                    self._say(t, new, seen)
                self._jobs.pop(aid, None)
                return
            state, line, _ = stands(t)
            was, seen["state"] = seen["state"], state
            if level == "end":
                seen["step"] = _step_of(t)
                return
            self._say(t, new, seen)
            if state == "usage" and was in ("working", "queued"):
                self._post(t, line, "wait", seen)
            elif state == "working" and was == "usage":
                self._post(t, "Its plan has usage again, so it goes on", "wait", seen)
            if level == "all" and state == "working":
                self._step(t, seen, now)

    def _say(self, t: dict, new: list[dict], seen: dict) -> None:
        for u in new[-AT_ONCE:]:
            self._post(t, u["text"], "point", seen)

    def _step(self, t: dict, seen: dict, now: float) -> None:
        from vision.conductor import doing_now

        step = _step_of(t)
        if not step or step == seen["step"] or now - seen["at"] < STEP_GAP_S:
            return
        seen["step"] = step
        self._post(t, doing_now(t), "step", seen)

    def _post(self, t: dict, text: str, kind: str, seen: dict) -> None:
        if not text or text == seen["text"]:
            return
        c = self.conductor
        seen.update(at=time.time(), text=text, **({} if kind == "still" else {"still": STILL_S}))
        c.chat.posted({"agent": t["id"], "chat": c.chat_id, "place": c.place_of(t), "title": t.get("title") or "Agent", "text": one_line(text),
                       "at": round(seen["at"], 1), "kind": kind})

    def tick(self) -> None:
        """Steps that came too soon after the one before, and jobs nobody has heard of for a while."""
        from vision.conductor import doing_now, stands

        c, now = self.conductor, time.time()
        if c.away or c.chat is None:
            return
        for t in c.agents():
            if t["state"] != "working" or t.get("away") or stands(t)[0] != "working" or (level := self.level(t["id"])) == "end":
                continue
            with self._lock:
                seen = self._jobs.get(t["id"])
                if seen is None:  # Vision has only just started: it is heard of from here on
                    self.saw(t)
                    continue
                if level == "all":
                    self._step(t, seen, now)
                began = float(t.get("began_at") or 0)
                if not began or now - max(seen["at"], began) < seen["still"]:
                    continue
                is_on, far = doing_now(t), minutes(now - began)
                fresh = bool(t.get("said")) and is_on != seen.get("told_still")
                seen["still"] = STILL_S if fresh else min(seen["still"] * 2, STILL_MAX_S)
                seen["told_still"] = is_on
                self._post(t, f"Still at it after {far}: {is_on[:1].lower() + is_on[1:] if is_on[1:2].islower() else is_on}", "still", seen)


def _step_of(t: dict) -> str:
    """What an agent is on, to tell one step from the next: its own words, or what it does when its provider keeps those back."""
    return t.get("said") or (t.get("activity") or "").removeprefix("starting")


def minutes(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    if m < 60:
        return f"{m} minute{'s' if m != 1 else ''}"
    h, m = divmod(m, 60)
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {m} min" if m else "")
