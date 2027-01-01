"""Vision's chats on the iPhone's Lock Screen and in its Dynamic Island: a Live Activity.

Once a chat has been at work for AFTER_S, by its own reply or by agents it started, the phone shows a card: the
chat's name and how long it has been at it, that it needs you and what it asks, and, when it is finished, the reply.
Several chats at once are a line each. A finished card stays as it is for a while (HOLD_S, in the Dynamic Island
too), then ends, and leaves the Lock Screen LINGER_S after the last reply.

It is drawn on the phone by the app's VisionActivity extension (VisionThreadsAttributes, called so since it showed
project threads only). `vision serve` works out what it shows (`Board`) whenever a chat changes and, when that is
different, tells the app over the socket (a "threads_live" frame, so an open app starts or updates the card itself)
and Apple, so the card follows with the app shut: a push starts the card (the app hands over its push-to-start token)
and later ones update and end it (the app hands over each card's own token). Those pushes go through push.py's
connection to Apple, so they need [push] set up.

What goes through Apple (and a relay, if one is used) is the counts in the clear, which the phone's system needs to start
and light up the card, and the rows sealed like a notification (push.seal): each token comes with the key of
the phone it belongs to, and the extension unseals them as it draws the card. A token handed over
without a key (an older app) gets the counts alone; no name or reply ever travels readable. Over the paired
connection (a "threads_live" frame) the rows go as they are.

Tokens live in ~/.local/share/vision/live_activity.json (0600):
{"start": [{token, sandbox, key?, relay?, seen}], "cards": [{token, sandbox, key?, relay?, seen}]}.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import threading
import time
from pathlib import Path

from vision.config import DATA_DIR

TOKENS = DATA_DIR / "live_activity.json"
ATTRIBUTES_TYPE = "VisionThreadsAttributes"  # the Swift type the app's extension draws
SHOWN = ("working", "landing", "ready_for_review")  # on the card, in this order
ROWS = 4  # names on the card; the counts cover the rest
TITLE_MAX = 60
TEXT_MAX = 320  # characters of a reply that travel: more than the card has room for
LINE_MAX = 110  # …and of each of the others, which get a line or two
SEALED_MAX = 3300  # Apple carries 4 KB in all; the sealed rows are most of it
AFTER_S = 20  # at work this long before a card is worth it (as Hub.REPLY_PUSH_MS)
GAP_S = 60  # an agent that stopped comes back to its chat in a turn of its own: that long, the chat is still at it
HOLD_S = 3 * 60  # finished, the card stays up this long as it is
LINGER_S = 15 * 60  # …and on the Lock Screen this long
SETTLE_S = 0.3  # changes that come together go to the phones as one
APP_S = 4.0  # an app that is open starts the card itself: it has this long before Apple is asked to
GRACE_S = 45.0  # after a start, before a card left from the last run is taken down: its chats may be going on
EMPTY = {"rows": [], "working": 0, "needsYou": 0, "ready": 0, "open": False}

_lock = threading.Lock()


def summary(threads: list[dict]) -> dict:
    """Project threads as the Projects widget counts them (Hub.glance): {"rows": [{title, state}], "working", "needsYou",
    "ready"}. A thread being landed counts as working."""
    shown = [t for t in threads if t.get("state") in SHOWN]
    shown.sort(key=lambda t: (SHOWN.index(t["state"]), -(t.get("updated") or 0)))
    rows = [{"title": str(t.get("title") or "Thread")[:TITLE_MAX], "state": t["state"]} for t in shown[:ROWS]]
    count = lambda *states: sum(1 for t in threads if t.get("state") in states)  # noqa: E731
    return {"rows": rows, "working": count("working", "landing"), "needsYou": 0,  # the app's type has it
            "ready": count("ready_for_review")}


# -- a reply in a few lines
_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_TABLE = re.compile(r"^\s*\|.*\|\s*$", re.M)
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MARK = re.compile(r"^\s*(?:#{1,6}\s+|>\s?|[-*+•]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+|[-*_]{3,}\s*$)")
_EMPH = re.compile(r"(\*\*|__|~~|\*|(?<!\w)_)(?=\S)(.+?)(?<=\S)\1")
_SENTENCE = re.compile(r"(?<=[.!?:…。！？])[\"')\]]*\s+")


def plain(text: str) -> str:
    """A reply as running words: no code blocks, tables, pictures or markup, each line its own sentence."""
    text = _IMAGE.sub(" ", _TABLE.sub("", _FENCE.sub("\n", text or "")))
    text = _EMPH.sub(r"\2", _LINK.sub(r"\1", text).replace("`", ""))
    lines = []
    for raw in text.splitlines():
        line = " ".join(_MARK.sub("", raw).split())
        if line:
            lines.append(line if line[-1] in ".!?:;,…。！？" else line + ".")
    return " ".join(lines)


def cut(text: str, limit: int) -> tuple[str, bool]:
    """(`text` in at most `limit` characters, whether any was left out): whole sentences where enough of it is, else
    whole words and an ellipsis."""
    if len(text) <= limit:
        return text, False
    ends = [m.start() for m in _SENTENCE.finditer(text[:limit + 1]) if text[m.start() - 1] != ":"]
    if ends and ends[-1] >= limit * 0.4:
        return text[:ends[-1]].rstrip(), True
    return text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…", True


def asked(questions: list[dict]) -> str:
    """What an open form asks, in a line: the question, or the command it wants a yes for."""
    from vision.toolrules import ask_call, is_ask_question

    if len(questions) == 1 and is_ask_question(questions[0]):
        return f"Run {' '.join(ask_call(questions[0]).split())[:170]}" if ask_call(questions[0]) else "Run this?"
    first = str(questions[0].get("question") or "") if questions and isinstance(questions[0], dict) else ""
    return (" ".join(first.split())[:170] or "It's waiting on you.") + (f" (+{len(questions) - 1} more)" if len(questions) > 1 else "")


RUN_MAX = 80  # a command longer than this (or of several lines) isn't shown as it is, so it gets no Allow there: that is for the app
BUTTON_MAX = 24  # letters on a button: two of them share the width of the card


def _button(label: str, path: str, **body: str) -> dict:
    return {"label": label, "path": path, "body": body}


def _choices(options, multiple: bool = False) -> list[str]:
    """The answers of a question that fit on buttons, [] when they don't: one or two short ones, of which one is picked."""
    labels = [str(o.get("label") or "").strip() for o in options or [] if isinstance(o, dict)]
    return labels if not multiple and 0 < len(labels) <= 2 and all(0 < len(x) <= BUTTON_MAX for x in labels) else []


def ask_card(chat) -> dict:
    """What a chat's open form asks, for the card and the widgets: {text, run?: it is a command that wants a yes, buttons?:
    [{label, path, body}]}, a button being a POST to this computer. They answer this asking only (Hub.answer_ask). A
    form with more to it, a plan among them, has none: it is for the app."""
    from vision.planvoice import plan_question
    from vision.toolrules import ask_call, is_ask_question

    questions = list(getattr(chat, "_questions", None) or [])
    out: dict = {"text": asked(questions)}
    since = float(getattr(chat, "_asked", 0.0) or 0.0)
    if not since or len(questions) != 1 or not isinstance(questions[0], dict) or plan_question(questions):
        return out
    q, path, token = questions[0], f"chats/{chat.id}/answer", f"{since:.3f}"
    if is_ask_question(q):
        if ask_call(q):
            out["run"] = True
            if len(ask_call(q)) > RUN_MAX or "\n" in ask_call(q):
                return out
        out["buttons"] = [_button("Allow", path, asked=token, decision="allow"), _button("Deny", path, asked=token, decision="deny")]
    elif labels := _choices(q.get("options"), bool(q.get("multiSelect"))):
        out["buttons"] = [_button(label, path, asked=token, choice=label) for label in labels]
    return out


def widget_rows(over: dict) -> dict:
    """Conductor's overview as the Vision widget lists it: {needs, working, done}, each [{id, title, place, state, text, chat,
    since, at, machine?, run?, buttons?}], in the states of the card's rows. What the user put off isn't asked again."""
    home = over.get("home") or {}

    def row(r: dict, state: str, text: str) -> dict:
        # A row of Conductor's own is in its chat, which is on its home; another chat's is on the computer that chat is on.
        machine = r.get("machine") if not r.get("mine") else "" if home.get("here", True) else home.get("machine")
        return {"id": r["id"], "title": r["title"], "place": r.get("place") or "", "state": state, "text": text[:TEXT_MAX],
                "chat": r["chat"], "since": r.get("began") or 0, "at": r.get("at") or 0, **({"machine": machine} if machine else {})}

    needs = []
    for r in over.get("needs") or []:
        if r.get("later"):
            continue
        what, buttons = r["state"], []
        if what == "asking":
            needs.append({**row(r, "waiting_on_you", r["line"]), **(r.get("card") or {})})
            continue
        if what == "merge" and not r.get("away"):
            buttons = [_button("Merge", f"chats/{r['chat']}/agents/{r['agent']}/merge"), _button("Not yet", "conductor/later", id=r["id"])]
        elif what == "question" and r["id"].startswith("question:"):
            path = f"conductor/questions/{r['id'].partition(':')[2]}/answer"
            buttons = [_button(label, path, text=label) for label in _choices(r.get("options"))]
        state = {"merge": "ready_for_review", "failed": "failed"}.get(what, "waiting_on_you")
        needs.append({**row(r, state, r.get("text") or r["line"] if what == "question" else r["line"]), **({"buttons": buttons} if buttons else {})})
    return {"needs": needs, "working": [row(r, "working", r["line"]) for r in over.get("working") or []],
            "done": [row(r, "done", r["line"]) for r in over.get("done") or []]}


class Board:
    """What the card shows, worked out from the chats `hub` has open. `heard` takes the frames that say how a reply
    ended (from any thread); `look` the rest, as it stands."""

    def __init__(self, hub):
        self.hub = hub
        self._began: dict[str, float] = {}   # chat → since when it is at work
        self._quiet: dict[str, float] = {}   # …its reply over and an agent's result on its way to it, since then
        self._said: dict[str, tuple[str, str]] = {}  # …(its last reply, how that failed)
        self._done: dict[str, dict] = {}     # a chat that finished → {state, text, more, at}
        self._shown: set[str] = set()        # the chats on the card
        self._up = False

    def heard(self, ev: dict) -> None:
        if ev.get("type") != "done" or not ev.get("chat") or ev.get("goal") or ev.get("handed_back"):
            return  # (a goal's line and messages handed back aren't replies: the one before them stands)
        if ev.get("compacted"):
            self._said.pop(ev["chat"], None)
        else:
            self._said[ev["chat"]] = (str(ev.get("text") or ""), str(ev.get("error") or ""))

    def _at_work(self, chat, agents: int) -> bool:
        """By a turn the user is waiting for, or by its agents. A scheduled prompt and what Conductor does unasked have
        notifications of their own; one that follows on what the user asked for is still that."""
        if getattr(chat, "_questions", None) or agents:
            return True
        if not chat.busy or getattr(chat, "_over", False):
            return False
        if chat.id in self._began:
            return True
        conductor = self._conductor(chat)
        return not getattr(chat, "_push_title", "") and (conductor is None or bool(conductor.users_turn))

    def _conductor(self, chat):
        return self.hub.conductor_of(chat) if hasattr(self.hub, "conductor_of") else None

    def _agents(self, chat) -> tuple[int, bool]:
        """(how many of its agents are at work, whether one that stopped hasn't been told to it yet)."""
        crews = getattr(self.hub, "crews", None)
        if crews is None or getattr(chat, "source", "") == "terminal":
            return 0, False
        return crews.busy(chat), bool(crews.unreported(chat))

    def _forget(self, cid: str) -> None:
        for kept in (self._began, self._quiet, self._said, self._done):
            kept.pop(cid, None)
        self._shown.discard(cid)

    def look(self, now: float | None = None) -> tuple[dict | None, float | None]:
        """(the card as it should be, when to look again though nothing happens). The card: {"rows": [{title, state,
        chat, since?, agents?, text?, more?, run?, buttons?}], "working", "needsYou", "ready", "open", "until"?}, the keys of the app's
        VisionThreadsAttributes.ContentState; None while there is none. A row's `state`: "waiting_on_you" (`text` is
        what it asks, `run` and `buttons` as in ask_card), "working" (`since`; a button that stops it while it replies), "done" (`text` is the reply, `more`: not all of it) or "failed". `open`
        False: the last look at a card that ends now, off the Lock Screen by `until`."""
        now = time.time() if now is None else now
        chats, again = dict(self.hub.chats), []
        for cid in {*self._began, *self._said, *self._done} - chats.keys():
            self._forget(cid)
        needs, working = [], []
        for cid, chat in chats.items():
            if (conductor := self._conductor(chat)) is not None and conductor.away:
                self._forget(cid)  # it is another computer's now, which has a card of its own
                continue
            agents, due = self._agents(chat)
            if self._at_work(chat, agents):
                self._quiet.pop(cid, None)
            elif cid in self._began and due and now - self._quiet.setdefault(cid, now) < GAP_S:
                again.append(self._quiet[cid] + GAP_S)
            else:
                if cid in self._began:
                    self._finish(cid, now)
                continue
            began = self._began.setdefault(cid, now)
            if cid not in self._shown and now - began < AFTER_S:
                again.append(began + AFTER_S)
                continue
            self._shown.add(cid)
            self._done.pop(cid, None)
            row = self._row(chat, agents, began)
            (needs if row["state"] == "waiting_on_you" else working).append(row)
        for cid in [c for c, d in self._done.items() if now - d["at"] >= LINGER_S]:
            self._forget(cid)
        over = sorted(self._done.items(), key=lambda kv: -kv[1]["at"])
        held = [d["at"] + HOLD_S for _, d in over if d["at"] + HOLD_S > now]
        again += [*held, *(d["at"] + LINGER_S for _, d in over)]
        rows = [*sorted(needs, key=lambda r: r["since"]), *sorted(working, key=lambda r: r["since"]),
                *({"title": self._title(chats[cid]), "chat": cid, **{k: v for k, v in d.items() if k != "at"}} for cid, d in over)]
        for i, row in enumerate(r for r in rows if r["state"] == "done"):
            if i:  # the newest has the room
                row["text"], short = cut(row["text"], LINE_MAX)
                row["more"] = row["more"] or short
        opened, was_up = bool(needs or working or held), self._up
        state = {"rows": rows[:ROWS], "working": len(working), "needsYou": len(needs), "ready": 0, "open": opened}
        self._up = opened
        if not opened:
            if over:
                state["until"] = int(over[0][1]["at"] + LINGER_S)
            self._done.clear()
            self._shown.clear()
            again = [t for t in again if t > now and self._began]
        return (state if opened or was_up else None), min(again, default=None)

    def _row(self, chat, agents: int, began: float) -> dict:
        """The row of a chat at work."""
        row = {"title": self._title(chat), "state": "working", "chat": chat.id, "since": int(began)}
        if getattr(chat, "_questions", None):
            return {**row, "state": "waiting_on_you", **ask_card(chat)}
        return {**row, **({"agents": agents} if agents else {}),
                **({"buttons": [_button("Stop", f"chats/{chat.id}/stop")]} if chat.busy else {})}

    def now(self) -> dict:
        """The chats at work as the Vision widget lists them (widget_rows), for a Vision without Conductor."""
        out: dict = {"needs": [], "working": [], "done": []}
        for cid, chat in list(self.hub.chats.items()):
            agents, _ = self._agents(chat)
            if self._at_work(chat, agents):
                r = self._row(chat, agents, self._began.get(cid) or time.time())
                text = r.get("text") or (f"{agents} agent{'s' * (agents != 1)} at work" if agents else "Replying")
                out["needs" if r["state"] == "waiting_on_you" else "working"].append({**r, "id": f"chat:{cid}", "place": "", "text": text, "at": r["since"]})
        return out

    def _finish(self, cid: str, now: float) -> None:
        began, said = self._began.pop(cid), self._said.pop(cid, None)
        self._quiet.pop(cid, None)
        if cid not in self._shown and now - began < AFTER_S:
            return
        text, error = said or ("", "")
        if error == "cancelled" or not (text or error):
            self._shown.discard(cid)  # the user stopped it, or there is no reply to show
            return
        words, more = cut(plain(error or text), TEXT_MAX)
        self._shown.add(cid)
        self._done[cid] = {"state": "failed" if error else "done", "text": words, "more": more, "at": now}

    @staticmethod
    def _title(chat) -> str:
        return " ".join(str(chat.title or "New chat").split())[:TITLE_MAX]


def active(state: dict | None) -> bool:
    """A card is up: something is at work, or has only just finished."""
    return bool(state) and bool(state["open"])


def tokens(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or TOKENS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"start": list(data.get("start") or []), "cards": list(data.get("cards") or [])}


def _save(data: dict, path: Path | None = None) -> None:
    path = path or TOKENS
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def register(body: dict, path: Path | None = None) -> bool:
    """A token from the app: {kind: "start" (it may start a card) or "card" (one card's own), token (hex),
    sandbox?, key? (the phone's push key, base64, which the rows are sealed with), relay? ({url, secret}: where
    a build of the app that comes with a relay is reached, as push.register)}. Whether it is one not handed over
    before. Raises ValueError."""
    from vision import push

    kind = body.get("kind")
    if kind not in ("start", "card"):
        raise ValueError('kind must be "start" or "card"')
    token = str(body.get("token") or "").strip().lower()
    if not token or len(token) > 400 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("token must be hex")
    entry = {"token": token, "sandbox": bool(body.get("sandbox")), "seen": time.time()}
    if body.get("key"):
        try:
            raw = base64.b64decode(str(body["key"]), validate=True)
        except ValueError:
            raw = b""
        if len(raw) != 32:
            raise ValueError("key must be 32 random bytes in base64")
        entry["key"] = base64.b64encode(raw).decode()
    relay = push.relay_named(body)
    if relay:
        entry["relay"] = relay
    with _lock:
        data = tokens(path)
        key = "start" if kind == "start" else "cards"
        new = all(t["token"] != token for t in data[key])
        # One start token per phone install is all Apple gives; the newest replaces the rest from the same phone.
        same = entry.get("key") if kind == "start" else None
        data[key] = [t for t in data[key] if t["token"] != token and not (same and t.get("key") == same)] + [entry]
        _save(data, path)
        return new


def unregister(token: str, path: Path | None = None) -> bool:
    """Forget a token (the card turned off in the app's settings); whether it was known."""
    with _lock:
        data = tokens(path)
        kept = {k: [t for t in v if t["token"] != token.strip().lower()] for k, v in data.items()}
        if kept != data:
            _save(kept, path)
        return kept != data


def sealed(state: dict, key: str = "") -> dict:
    """The card's state as Apple carries it: the counts, no rows, and with the phone's `key` the rows sealed
    as `enc`, which the app's extension opens (VisionThreadsAttributes.ContentState)."""
    from vision import push

    out = {**state, "rows": []}
    if key and state["rows"]:
        rows = [dict(r) for r in state["rows"]]
        while len(enc := push.seal(key, rows)) > SEALED_MAX:  # (a script that takes three or four bytes a letter)
            longest = max(rows, key=lambda r: len((r.get("text") or "").encode()))
            if not longest.get("text"):
                rows.pop()
                continue
            longest["text"], longest["more"] = cut(longest["text"], len(longest["text"]) * 3 // 4)[0], True
            if len(longest["text"]) < 12:
                longest["text"] = ""
        out["enc"] = enc
    return out


def hidden(state: dict) -> dict:
    """The card for a phone that shows no words on its Lock Screen (Settings › Notifications): how things stand, not
    what they are about, and no button to say yes to something unseen."""
    return {**state, "rows": [{**{k: v for k, v in r.items() if k not in ("text", "more", "run", "buttons")}, "title": "A chat"} for r in state["rows"]]}


def payload(event: str, state: dict, now: float | None = None, key: str = "") -> dict:
    """What Apple carries for one change of the card: `event` is "start", "update" or "end"; the rows are
    sealed with `key`, the phone's, and left out without one."""
    from vision.config import machine_id

    now = time.time() if now is None else now
    aps: dict = {"timestamp": int(now), "event": event, "content-state": sealed(state, key)}
    if event == "start":
        aps["attributes-type"] = ATTRIBUTES_TYPE
        aps["attributes"] = {"machine": machine_id()}  # whose card it is, for a phone paired with several computers
        aps["alert"] = {"title": "Vision", "body": headline(state)}
    elif event == "end":
        aps["dismissal-date"] = int(state.get("until") or now + LINGER_S)
    return {"aps": aps}


def headline(state: dict) -> str:
    """"2 chats working", "1 chat needs you · 1 working", "Done"."""
    needs, working = state["needsYou"], state["working"]
    parts = []
    if needs:
        parts.append(f"{needs} chat{'s need' if needs != 1 else ' needs'} you")
    if working:
        parts.append(f"{working} working" if needs else f"{working} chat{'s' * (working != 1)} working")
    return " · ".join(parts) or "Done"


class Feed:
    """Keeps the phones' cards in step for `vision serve`: `follow` runs beside it, woken by `heard`."""

    def __init__(self, push_cfg, path: Path | None = None, post=None, log=lambda *_: None, board: Board | None = None):
        self._cfg = push_cfg  # callable → PushConfig, read when sending (the config can change under a running server)
        self._path = path
        self._post = post
        self._log = log
        self.board = board
        self._last: dict | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self._sending = threading.Lock()  # one change at a time: an end never overtakes the update before it

    @property
    def last(self) -> dict | None:
        return self._last

    HEARD = ("chat", "start", "done", "question", "answered", "chat_closed")  # the frames that can change the card

    def heard(self, ev: dict) -> None:
        """A frame on its way to the apps, from any thread."""
        if self.board is None or ev.get("type") not in self.HEARD:
            return
        self.board.heard(ev)
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._wake.set)

    async def follow(self, tell, apps) -> None:
        """Look at the chats whenever one changes, or when time alone changes the card, and take what is new to the
        phones: `tell(state)` to the apps that are open, `apps()` being how many, and through Apple."""
        self._loop, self._wake = asyncio.get_running_loop(), asyncio.Event()
        started = again = time.time()
        while True:
            if self._last is None:
                again = min(again or started + GRACE_S, max(time.time(), started + GRACE_S))
            try:
                await asyncio.wait_for(self._wake.wait(), None if again is None else max(0.05, again - time.time()))
                await asyncio.sleep(SETTLE_S)
            except TimeoutError:
                pass
            self._wake.clear()
            try:
                state, again = self.board.look()
                if state is None and self._last is None and time.time() - started >= GRACE_S:
                    state = EMPTY  # a card from before this start has nobody left to end it
                if state is None or not (event := self.changed(state)):
                    continue
                tell(state)
                if event == "start" and apps():
                    await asyncio.sleep(APP_S)
                await asyncio.to_thread(self.push, event, state)
            except Exception as e:  # noqa: BLE001  (the card is never worth the server)
                self._log(f"lock screen card: {e}")
                again = time.time() + 30

    def changed(self, state: dict) -> str:
        """What the phones have to do about the card being `state` now: "start", "update" or "end"; "" when it is as
        it was."""
        was, before = self._last is not None and active(self._last), self._last
        if before is None:
            was = bool(tokens(self._path)["cards"])  # one may be up from before a restart
        if state == before:
            return ""
        self._last = state
        if active(state):
            return "update" if was else "start"
        return "end" if was else ""

    def greet(self, token: str) -> None:
        """A card has just handed over its own token: it gets what it missed on the way, its chat having finished, say."""
        if self._last is not None:
            self.push("update" if active(self._last) else "end", self._last, only=token)

    def push(self, event: str, state: dict, only: str = "") -> None:
        """Tell Apple; never raises (a card that misses a change catches up with the next one). `only`: this card."""
        from vision import push

        cfg = self._cfg()
        if not push.ready(cfg):
            return
        with self._sending:
            data = tokens(self._path)
            cards = [t for t in data["cards"] if not only or t["token"] == only]
            sends = [("update" if event == "start" else event, t) for t in cards]
            if event == "start":  # …but where a card is up already, the app having started it itself
                up = {t.get("key") for t in cards if t.get("key")}
                sends += [("start", t) for t in data["start"] if not (up and t.get("key") in up)]
            phones = {d["key"]: push.prefs(d.get("prefs")) for d in push.devices()}
            gone = []
            for what, entry in sends:
                wants = phones.get(entry.get("key") or "")
                if wants and what == "start" and (wants["muted"] or push.quiet_now(wants)):
                    continue  # a new card lights the screen up
                shown = hidden(state) if wants and not wants["preview"] else state
                body = json.dumps(payload(what, shown, key=entry.get("key") or ""), separators=(",", ":"))
                try:
                    via = {"relay": entry["relay"]} if entry.get("relay") else {}
                    status, reason = (self._post or push._post)(cfg, entry["token"], entry["sandbox"], body, 10, kind="liveactivity", **via)
                except push.PushError as e:
                    self._log(f"lock screen card: {e}")
                    continue
                if status == 410 or reason in push.GONE:
                    gone.append(entry["token"])
                elif status != 200:
                    self._log(f"lock screen card: {status} {reason}".rstrip())
            if event == "end":
                gone += [t["token"] for t in cards]  # an ended card's token is spent; the next card brings its own
            if gone:
                with _lock:
                    data = tokens(self._path)
                    _save({k: [t for t in v if t["token"] not in gone] for k, v in data.items()}, self._path)
