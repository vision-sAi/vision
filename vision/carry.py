"""A chat with work left to do, which picks it up by itself.

A reply can be cut off with nobody at fault: the plan's usage runs out, or Vision stops under it (a crash, a power
cut, the computer restarting). The chat then holds a Carry: what to send again, and when. It is written to the
chat's journal, so it is still there after a restart; the server sends it once it is due (Hub._watch_carries),
and the apps say when that is and offer to do it now or not at all. The /goal and the messages queued behind the
reply wait with it; what the user sends meanwhile runs at once.

This module holds no state: only what a Carry is, when it is due and what it says to the model.
"""

from __future__ import annotations

import calendar
import re
import time
from dataclasses import asdict, dataclass, field, fields

LIMIT, STOPPED = "limit", "stopped"  # why the reply was cut off

PREFIX = "[Carry on] "
OPEN, CLOSE = "<vision-carry-on>", "</vision-carry-on>"
ASKED = "What the user asked for:\n"

MARGIN_S = 45.0        # past a limit's reset: at the very second it can still say no
PICK_UP_S = 60.0       # after Vision is back: long enough for the network to be there, and to call it off
UNKNOWN_S = (900.0, 1800.0, 3600.0)  # between tries while nothing says when the limit resets
UNASKED_S = 24 * 3600.0  # a reset further away than this is only waited for when the user says so
LATE_S = 24 * 3600.0   # due this long ago (the computer was off): what it was about has moved on
TRIES = {LIMIT: 6, STOPPED: 2}  # tries in a row that got nowhere before it is left to the user
SETTLED_S = 600.0      # a reply that ran this long before being cut off again did get somewhere
PICKED = 6             # times in a row Vision has stopped under it, however long it ran: something in it stops Vision

NOT_SENT = "Not sent: this chat was waiting to carry on, and that was called off. Send it again to run it."
NO_USAGE = "Not sent: this chat is out of usage. Send it again to run it."


@dataclass
class Carry:
    at: float                 # when it goes on
    why: str = LIMIT
    text: str = ""            # the message whose reply was cut off; "" when only the queue waits
    begun: bool = False       # that reply had already said or done something
    push_title: str = ""      # the scheduled task it is, told to the phones when it ends
    tries: int = 0            # how many times it has gone on already and got nowhere
    picked: int = 0           # how many times it was picked up after Vision stopped under it
    chosen: bool = False      # the user picked the wait: it goes on waiting where nobody would unasked
    since: float = field(default_factory=time.time)  # when it was first cut off

    def saved(self) -> dict:
        return asdict(self)

    @classmethod
    def restored(cls, saved) -> "Carry | None":
        if not isinstance(saved, dict):
            return None
        try:
            known = {f.name: saved[f.name] for f in fields(cls) if f.name in saved}
            carry = cls(**known)
            carry.at, carry.tries, carry.picked, carry.since = float(carry.at), int(carry.tries), int(carry.picked), float(carry.since)
        except (TypeError, ValueError):
            return None
        return carry if carry.why in TRIES else None

    def view(self) -> dict:
        """As a chat's summary carries it, for the apps' strip."""
        return {"at": self.at, "why": self.why}

    def due(self, now: float | None = None) -> bool:
        return (time.time() if now is None else now) >= self.at + (MARGIN_S if self.why == LIMIT else 0)

    def spent(self) -> bool:
        """It has been tried often enough: the next move is the user's."""
        return self.tries >= TRIES[self.why] or self.picked >= PICKED

    def turn(self, goal=None, moved: bool = False) -> str:
        """What to send: the message as it was when nothing had come of it yet, else word to go on from where it
        stopped. Where it was a turn of the /goal under way (`goal`), the goal's next one: a message of the user's
        own goes out as it is, and the goal is checked after it. `moved`: it goes on at once on another account or
        model. "" when there is nothing left to send: a goal's turn, and the goal is over."""
        from vision import goal as goals

        if not self.text or of_goal(self.text):
            why = "the plan ran out of usage" if self.why == LIMIT else "Vision stopped"
            return goals.next_prompt(goal, f"{why}, so carry on where you were. Look at what is already done before you do any of it again.") if goal else ""
        return prompt("moved" if moved and self.why == LIMIT else self.why, self.text) if self.begun and self.text else self.text


# why → the line the chat shows, and what the model is told
_WORDS = {
    LIMIT: ("Carrying on where it stopped.", "the plan you run on ran out of usage"),
    "moved": ("Carrying on where it stopped.", "the plan you ran on is out of usage, and the user has moved this chat to another"),
    STOPPED: ("Vision is back, so it carries on where it stopped.", "Vision, which runs you, stopped, and has started again"),
}


def prompt(why: str, text: str) -> str:
    """The turn that takes a cut-off reply up again: its first line is what the chat shows, as a note."""
    line, cause = _WORDS[why]
    return (f"{PREFIX}{line}\n{OPEN}\nThis is from Vision, not the user's words. Your last reply was cut off: {cause}. Your own subagents and "
            "background commands most likely stopped with it: look before you start one again. Agents of `vision agent` go on by themselves and "
            "report back here. First look at what is already done "
            f"(files, commits, what was sent), so nothing is done twice, then finish it. If it turns out to be finished, say so in a line.\n\n{ASKED}{text}\n{CLOSE}")


def unwrap(text: str) -> str | None:
    """The line a carried turn is shown as, None when `text` isn't one."""
    return text[len(PREFIX):].split("\n" + OPEN, 1)[0].strip() if text.startswith(PREFIX) and OPEN in text else None


def asked(text: str) -> str:
    """The user's own message, out of a carried turn that was cut off in its turn."""
    if unwrap(text) is None or ASKED not in text:
        return text
    return text.split(ASKED, 1)[1].removesuffix("\n" + CLOSE)


def with_sent(text: str, sent: list[str]) -> str:
    """A cut-off message together with those sent into its reply (`sent`): what was asked, all of it."""
    return "\n\n".join([text, *sent])


def of_goal(text: str) -> bool:
    """A turn of a /goal: the message that set it, or one Vision sent to go on with it."""
    from vision import goal as goals

    return bool(goals.condition(text) or goals.unwrap(text))


def wait_behind(kept: Carry, queue: list[tuple[str, str]], text: str, push_title: str = "", begun: bool = False,
                why: str = LIMIT, front: bool = False) -> None:
    """A message whose own reply was cut off while the chat was waiting already joins `queue`, what waits with `kept`:
    once, however often it was tried again meanwhile, and with word of what it had done (`begun`). A goal's turn needs
    no place in it: the goal is gone on with after the queue."""
    if of_goal(text):
        return
    said = asked(text)
    if said == asked(kept.text):
        kept.begun, kept.push_title = kept.begun or begun, kept.push_title or push_title
        return
    turn = prompt(why, said) if begun else said
    for i, (waiting, title) in enumerate(queue):
        if asked(waiting) == said:
            queue[i] = (turn if begun else waiting, title or push_title)
            return
    queue.insert(0 if front else len(queue), (turn, push_title))


def next_try(back: float, tries: int, now: float | None = None) -> float:
    """When to go on after a limit: at its reset (`back`), or after a while when nothing says when that is."""
    now = time.time() if now is None else now
    return back if back > now else now + UNKNOWN_S[min(tries, len(UNKNOWN_S) - 1)]


def when(at: float, now: float | None = None) -> str:
    """"at 4:10 PM", "at 9 AM tomorrow", "on Saturday at 4 PM", "on Jan 9 at 4 PM"; "at 4 PM yesterday"."""
    then, today = time.localtime(at), time.localtime(time.time() if now is None else now)
    clock = time.strftime("%I", then).lstrip("0") + (time.strftime(":%M", then) if then.tm_min else "") + time.strftime(" %p", then)
    days = (time.mktime((then.tm_year, then.tm_mon, then.tm_mday, 12, 0, 0, 0, 0, -1))
            - time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 12, 0, 0, 0, 0, -1))) / 86400
    days = round(days)
    if abs(days) <= 1:
        return f"at {clock}" + {0: "", 1: " tomorrow", -1: " yesterday"}[days]
    near = abs(days) < 7
    return f"on {time.strftime('%A' if near else '%b', then)}{'' if near else ' ' + str(then.tm_mday)} at {clock}"


# "resets 6:20am", "resets Jan 3 at 4pm", "resets Aug 8", "Try again at 4:10 PM", "try again in 3 days 2 hours 5 minutes",
# "try again in 1h12m0.5s", "regain access on 2027-01-01 at 00:00 UTC" (an API key's spend limit)
_IN = re.compile(r"\bin\s+((?:\d+(?:\.\d+)?\s*(?:days?|hours?|hrs?|minutes?|mins?|seconds?|secs?|[dhms])(?![a-z])[\s,and]*)+)", re.IGNORECASE)
_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([dhms])", re.IGNORECASE)
_AT = re.compile(r"\b(?:resets?|again)(?:\s+(?:at|on))?\s+(?:([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?,?\s+(?:at\s+)?)?"
                 r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", re.IGNORECASE)
_DAY = re.compile(r"\bresets?(?:\s+on)?\s+([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.IGNORECASE)  # with no time: as it begins
_UTC = re.compile(r"\b(?:access|resets?|again|until)(?:\s+(?:at|on))?\s+(\d{4})-(\d{2})-(\d{2})(?: at |T| )(\d{2}):(\d{2})(?::\d{2})?\s*(?:UTC|Z)\b", re.IGNORECASE)
_EPOCH = re.compile(r"\|(\d{10})\b")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def said_back(error: str, now: float | None = None) -> float:
    """When a limit's own message says there will be usage again (the CLIs write this computer's time unless they
    say UTC), 0 when it doesn't."""
    now = time.time() if now is None else now
    if m := _EPOCH.search(error):
        return float(m[1])
    if m := _UTC.search(error):
        return float(calendar.timegm((*(int(n) for n in m.groups()), 0)))
    if m := _AT.search(error):
        month, day, year, hour, minute, half = m.groups()
        hour24 = int(hour) % 12 + (12 if half.lower() == "p" else 0)
        today = time.localtime(now)
        if month and month.lower() in _MONTHS:
            return _on(month, day, year, hour24, int(minute or 0), now)
        at = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, hour24, int(minute or 0), 0, 0, 0, -1))
        return at if at > now else time.mktime((today.tm_year, today.tm_mon, today.tm_mday + 1, hour24, int(minute or 0), 0, 0, 0, -1))
    if m := _IN.search(error):
        size = {"d": 86400, "h": 3600, "m": 60, "s": 1}
        return now + sum(float(n) * size[unit.lower()] for n, unit in _PART.findall(m[1]))
    if (m := _DAY.search(error)) and m[1].lower() in _MONTHS:
        return _on(m[1], m[2], None, 0, 0, now)
    return 0.0


def _on(month: str, day: str, year: str | None, hour: int, minute: int, now: float) -> float:
    y = int(year) if year else time.localtime(now).tm_year
    at = time.mktime((y, _MONTHS.index(month.lower()) + 1, int(day), hour, minute, 0, 0, 0, -1))
    if not year and at < now - 86400:  # said in December of a day in January
        at = time.mktime((y + 1, _MONTHS.index(month.lower()) + 1, int(day), hour, minute, 0, 0, 0, -1))
    return at
