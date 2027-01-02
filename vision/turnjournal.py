"""Crash recovery for Vision chats.

Each accepted event is appended and fsynced before it is shown or acted on. A
truncated final JSON line is ignored after a crash; earlier lines remain valid.
This protects Vision's received text, not bytes still in a provider or a tool.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from vision.config import DATA_DIR
from vision.procs import try_lock, unlock
from vision.scrub import scrub

JOURNAL_DIR = DATA_DIR / "chat-journals"
SCHEDULED_RESTORE_DAYS = 30
_SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]+$")


class ChatJournal:
    def __init__(self, chat_id: str, directory: Path | None = None):
        if not _SAFE_ID.fullmatch(chat_id):
            raise ValueError("invalid chat id")
        self.path = (directory or JOURNAL_DIR) / f"{chat_id}.jsonl"
        self._lock = threading.Lock()
        self._owner: int | None = None
        self._tail_clean = False

    def claim(self) -> bool:
        """Hold this chat for as long as this process runs, so another window doesn't take a live
        chat for a crashed one. The kernel drops the lock when the process dies. False when another
        running process already holds it."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self._owner is not None:
            return True
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        if not try_lock(fd):
            os.close(fd)
            return False
        self._owner = fd
        return True

    def release(self) -> None:
        if self._owner is not None:
            os.close(self._owner)
            self._owner = None
            self._tail_clean = False

    def append(self, kind: str, **fields) -> None:
        # Keys are taken out of what is kept (scrub.py): a journal outlives its chat, as plain text.
        record = scrub(json.dumps({"event": kind, "at": time.time(), **fields}, ensure_ascii=False)) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            owned = self._owner is not None
            fd = self._owner if owned else os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                # A prior process may have stopped mid-write. Trim that torn tail
                # before the next event, so valid records remain independently parseable.
                end = os.lseek(fd, 0, os.SEEK_END) if not self._tail_clean else 0
                if end:
                    os.lseek(fd, -1, os.SEEK_END)
                    if os.read(fd, 1) != b"\n":
                        pos = end
                        while pos:
                            pos -= 1
                            os.lseek(fd, pos, os.SEEK_SET)
                            if os.read(fd, 1) == b"\n":
                                pos += 1
                                break
                        os.ftruncate(fd, pos)
                data = record.encode("utf-8")
                while data:
                    written = os.write(fd, data)
                    if not written:
                        raise OSError("journal write made no progress")
                    data = data[written:]
                (getattr(os, "fdatasync", os.fsync))(fd)
                if owned:
                    self._tail_clean = True
            finally:
                if not owned:
                    os.close(fd)

    def read(self) -> list[dict]:
        try:
            with self.path.open(encoding="utf-8") as file:
                return [parsed for line in file if line.endswith("\n")
                        if (parsed := _parse_json(line)) is not None]
        except FileNotFoundError:
            return []


def compact_agent_frame(frame: dict, previous: dict | None) -> dict:
    """Journal only new agent steps; the live wire frame still has the full list."""
    saved = dict(frame)
    steps = saved.pop("steps", [])
    old = (previous or {}).get("steps") or []
    saved["steps_added"] = steps[len(old):] if steps[:len(old)] == old else steps
    return saved


def _parse_json(line: str) -> dict | None:
    try:
        parsed = json.loads(line)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def in_use(path: Path) -> bool:
    """True while a running Vision process holds this chat (ChatJournal.claim)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        if not try_lock(fd, shared=True):
            return True
        unlock(fd)  # Windows has only the exclusive lock: give it straight back
        return False
    finally:
        os.close(fd)


def closed(records: list[dict]) -> bool:
    """The user closed this chat. What it was in the middle of can still have written a line after that."""
    return any(r.get("event") == "close" for r in records)


def saved_chats(directory: Path | None = None, only: str = "") -> list[tuple[str, list[dict]]]:
    """The chats that weren't closed, with their records. `only`: that one, without reading the others."""
    root = directory or JOURNAL_DIR
    if not root.exists():
        return []
    chats = []
    for path in [root / f"{only}.jsonl"] if only else root.glob("*.jsonl"):
        # Scheduled runs create a new chat every time. Keep their journals on disk,
        # but stop opening old completed runs at every server startup.
        try:
            old = time.time() - path.stat().st_mtime > SCHEDULED_RESTORE_DAYS * 86400
            records = ChatJournal(path.stem, root).read()
        except (OSError, ValueError):
            continue
        if (records and records[0].get("event") == "chat" and records[0].get("source", "server") == "server"
                and not closed(records)):
            if old and any(r.get("event") == "scheduled" for r in records):
                state = recover(records)
                if not state["interrupted"] and not state["pending"] and not state["carry"]:
                    continue
            chats.append((path.stem, records))
    return chats


_BRAINS_CACHE: dict[Path, tuple[float, int, dict[str, tuple[str, str]], dict[str, str], dict[Path, dict]]] = {}
# The records a session's facts are made of. A journal is nearly all streamed pieces (delta, tool, agent), and
# parsing those too took 19 s for 660 chats: `append` writes the event first, so the others are passed over unparsed.
_FACT_LINE = re.compile(rb'\{"event": "(?:chat|model|title|base|start|done)"')


def _fact_records(path: Path) -> list[dict]:
    with path.open("rb") as file:
        return [parsed for line in file if line.endswith(b"\n") and _FACT_LINE.match(line)
                if (parsed := _parse_json(line.decode("utf-8", "replace"))) is not None]


def _session_facts(directory: Path | None, which: int) -> dict:
    """What every chat's journal says of the provider sessions it ran: their models (`which` 2), their titles
    (3), or what each chat ran, by its file (4, see kept_sessions). A file is re-read only when it has changed
    since the last call."""
    from vision.sessions import HISTORY_LIMIT

    root = directory or JOURNAL_DIR
    out: dict = {}
    if not root.exists():
        return out
    hits = []
    for path in root.glob("*.jsonl"):
        try:
            st = path.stat()
            hit = _BRAINS_CACHE.get(path)
            if not hit or hit[:2] != (st.st_mtime, st.st_size):
                found: dict[str, tuple[str, str]] = {}
                sids: list[str] = []
                model = effort = title = given = first = workdir = began = ""
                opened = 0.0
                last = {"id": "", "model": "", "at": 0.0}  # the session the chat ran last, and when
                ran: dict[str, float] = {}  # session → its last reply here
                cut = False  # opened on a conversation too long to be given whole (session_files)
                for r in _fact_records(path):
                    if r.get("event") == "chat":
                        given, workdir, began = r.get("title") or "", r.get("workdir") or "", r.get("session_id") or ""
                        opened = r.get("at") or 0.0
                    elif r.get("event") == "base":
                        base = r.get("history") or []
                        cut = len(base) >= HISTORY_LIMIT
                        first = first or next((m["text"] for m in base if m.get("role") == "user" and m.get("text")), "")
                    elif not first and r.get("event") == "start":
                        first = r.get("text") or ""
                    if r.get("event") in ("chat", "model"):
                        model, effort = r.get("model") or model, r.get("effort") or ""
                    if r.get("event") == "title":
                        title = r.get("title") or title
                    sid = r.get("session_id")
                    if sid and r.get("event") in ("done", "model"):
                        sids.append(sid)
                        if model:
                            found[sid] = (model, effort)
                        if r["event"] == "done" and (r.get("text") or not r.get("error")):
                            last = {"id": sid, "model": model, "at": r.get("at") or st.st_mtime}
                            ran[sid] = last["at"]
                        elif r["event"] == "done":  # failed without a word: it may be a try to resume a deleted session
                            ran.setdefault(sid, 0.0)  # so any other chat's record of that one comes before this
                kept = {path: {**last, "title": title or given, "first": first, "workdir": workdir, "began": began,
                               "opened": opened, "ran": ran, "cut": cut}}
                hit = _BRAINS_CACHE[path] = (st.st_mtime, st.st_size, found, {sid: title for sid in sids} if title else {}, kept)
        except (OSError, ValueError):
            continue
        hits.append(hit)
    for hit in sorted(hits, key=lambda h: h[0]):  # of several chats that ran one session, the last to write has the say
        out.update(hit[which])
    return out


def session_brains(directory: Path | None = None) -> dict[str, tuple[str, str]]:
    """The model and effort each provider session last ran on, from every chat's journal: {session_id: (model,
    effort)}."""
    return _session_facts(directory, 2)


def session_titles(directory: Path | None = None) -> dict[str, str]:
    """The title a chat gave each provider session it ran, where it has one of its own (the user's rename, or
    the one vision/titles.py wrote): {session_id: title}. The session's file only knows its first message."""
    return _session_facts(directory, 3)


def kept_sessions(directory: Path | None = None) -> list[dict]:
    """The provider session each chat ran last, oldest first, for finding a chat whose session file is gone
    (Claude Code deletes them after 30 days): {id, model, at, title, first (the first message), workdir, began
    (the session the chat was opened on, which it may have left for a new one), opened (when)}. A session
    several chats ran is here once for each."""
    return sorted((r for r in _session_facts(directory, 4).values() if r["id"]), key=lambda r: r["at"])


def session_files(directory: Path | None = None) -> dict[str, list[Path]]:
    """The journals that hold each provider session's conversation: that of the chat that ran it last, then,
    where that chat was opened on an earlier conversation and given only its last rows, those with the rest."""
    chats = _session_facts(directory, 4)
    by_session: dict[str, list[Path]] = {}
    for path, sid in sorted(((p, sid) for p, r in chats.items() for sid in r["ran"]), key=lambda k: -chats[k[0]]["ran"][k[1]]):
        by_session.setdefault(sid, []).append(path)
    out = {}
    for sid, paths in by_session.items():
        files = out[sid] = paths[:1]
        while chats[files[-1]]["cut"]:
            older = next((p for p in by_session.get(chats[files[-1]]["began"], []) if p not in files), None)
            if older is None:
                break
            files.append(older)
    return out


def session_turns(session_id: str, directory: Path | None = None, files: list[Path] | None = None) -> list[dict]:
    """The conversation as the chats that ran this provider session kept it, up to that session's last reply; []
    when no chat here did. For a session whose own file is gone. `files`: its session_files, when at hand."""
    files = session_files(directory).get(session_id, []) if files is None else files
    parts = []
    for path in files:
        try:
            records = ChatJournal(path.stem, path.parent).read()
        except (OSError, ValueError):
            break
        records = _through(records, session_id, running=in_use(path))
        if not records:
            break
        # `requeue`: a message still waiting at that point is no part of the conversation yet.
        parts.append(recover(records, requeue=True)["history"])
        session_id = records[0].get("session_id") or ""
    rows: list[dict] = []
    for part in reversed(parts):
        rows = _joined(rows, part)
    return rows


def _through(records: list[dict], session_id: str, running: bool) -> list[dict]:
    """A chat's records up to the end of that session: its last reply there, and a turn after it that was cut
    off. Not one still under way, which a running chat's (`running`) newest is taken for."""
    ends = [i for i, r in enumerate(records) if r.get("event") == "done" and r.get("session_id") == session_id]
    if not ends or records[0].get("event") != "chat":
        return []
    after = range(ends[-1] + 1, len(records))
    end = next((i for i in after if records[i].get("event") in ("done", "model", "compacted")), len(records))
    if running if end == len(records) else records[end].get("event") == "done":  # that one's turn is another session's
        end = max((i for i in after if i < end and records[i].get("event") == "start"), default=end)
    return records[:end]


def _joined(earlier: list[dict], rows: list[dict]) -> list[dict]:
    """`rows`, with what came before them put back from `earlier`, an older record of the same conversation:
    the two meet at the first messages in `rows`. As they are when they don't."""
    def said(turns):  # a note is one too: the rounds of a /goal are, and can be all there is
        return [(i, m.get("text")) for i, m in enumerate(turns) if m.get("role") in ("user", "note")]

    here, there = said(rows), said(earlier)
    # Three in a row where there are, but one record can have a message the other lacks (sent during a reply)
    # or has in other words (its attachments).
    for size in (3, 2, 1):
        for k in range(min(3, len(here) - size + 1)):
            want = [text for _, text in here[k:k + size]]
            for n in range(len(there) - size, -1, -1):
                if [text for _, text in there[n:n + size]] == want:
                    return earlier[:there[n][0]] + rows[here[k][0]:]
    return rows


def interrupted_journals(directory: Path | None = None) -> list[tuple[str, dict]]:
    """All chats with a turn that started but never reached a durable done event, or that wait to carry on
    (state["carry"]: what is queued in those is sent, not lost)."""
    root = directory or JOURNAL_DIR
    if not root.exists():
        return []
    out = []
    for path in root.glob("*.jsonl"):
        if in_use(path):
            continue
        try:
            records = ChatJournal(path.stem, root).read()
        except (OSError, ValueError):
            continue
        if records and records[0].get("event") == "chat" and not closed(records):
            state = recover(records)
            if state["carry"]:
                state = recover(records, requeue=True)
            if state["cut_off"] or state["pending"] or state["carry"]:
                out.append((path.stem, state))
    return sorted(out, key=lambda item: item[1]["updated"], reverse=True)


def latest_terminal_recovery(directory: Path | None = None) -> tuple[str, dict] | None:
    """Recover only when the latest terminal conversation stopped mid-turn."""
    root = directory or JOURNAL_DIR
    if not root.exists():
        return None
    paths = sorted(root.glob("terminal-*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in paths:
        if in_use(path):  # still open in another window, not interrupted
            continue
        try:
            records = ChatJournal(path.stem, root).read()
        except (OSError, ValueError):
            continue
        if not any(r.get("event") in ("queued", "start", "steer_attempt") for r in records):
            continue
        state = recover(records)
        return (path.stem, state) if state["interrupted"] or state["pending"] else None
    return None


# The records a running reply leaves: the last of them is when it was still alive.
_TURN_EVENTS = {"delta", "tool", "agent", "question", "answered", "steer_attempt", "steered", "steer_failed"}


UNSENT = "Queued when Vision stopped. Send this again to run it."


def recover(records: list[dict], requeue: bool = False) -> dict:
    """Rebuild the visible transcript and state of one journalled chat. `requeue`: the last process
    restarted on purpose, so messages still queued are left in `pending` to run, not shown as lost."""
    from vision.agentlog import turn_entries
    from vision.failover import plan_spent

    meta = records[0]
    history: list[dict] = []
    pending_turns: list[tuple[str, str]] = []  # text, scheduled notification title

    def take_pending(text: str) -> str:
        for i, (prompt, push_title) in enumerate(pending_turns):
            if prompt == text:
                del pending_turns[i]
                return push_title
        return ""

    steer_attempts: list[str] = []
    spoken: list[str] = []  # of what is queued, what was said on a call
    sent_since: list[str] = []  # …and what was sent after the chat began to wait: it doesn't wait with it
    active: dict | None = None
    limited = None  # the last turn, when it ended on its plan's limit and nothing yet says how the chat goes on
    has_base = False
    session_id = meta.get("session_id")
    model = meta.get("model")
    effort = meta.get("effort")
    account = meta.get("account") or ""  # of the model's provider (accounts.py); "" in journals from before, and for the default
    switched = False  # the account changed since the session began: its resume says so (Brain.switched)
    mode = ""  # auto or plan, once the phone has set it ("" = the configured one)
    title = meta.get("title") or ""
    title_by, title_auto = ("given" if title else ""), 0  # who named it (server.Chat._title_by), and titles.py's count
    goal = None  # the /goal under way (goal.Goal.saved)
    handoff = ""  # compacted since the last turn: the summary the next fresh session starts from
    carry = carried = None  # what the chat is waiting to send again (carry.Carry.saved), and what it last sent that way
    carried_at = 0.0
    replied = False  # nothing has happened since a reply that went through: a goal's check comes next
    spoke = 0.0  # when the user last said something that ran
    told: list[str] = []  # what the model is still to be told with its next turn (server.Chat.tell_model)
    when_out: dict = {}  # what the chat does when its plan runs out, once it has its own say (usageorder.py)
    cut_at: int | None = None  # where in `history` the reply it takes up again begins: nothing has run since
    updated = meta.get("at") or time.time()
    from vision import scheduled
    from vision.projects import unwrap_turn

    from vision import posted

    def cut_short(turn: dict) -> None:
        history.extend(_interrupted(turn))
        for update in turn["posted"]:
            posted.add(history, update)

    for record in records[1:]:
        kind = record.get("event")
        if kind == "posted":  # how a job of Conductor's went: what came during a reply stands after it (server.Chat.posted)
            if isinstance(record.get("update"), dict):
                active["posted"].append(record["update"]) if active else posted.add(history, record["update"])
            continue
        if kind != "title":  # a rename doesn't move the chat up the list
            updated = record.get("at") or updated
        if active and kind in _TURN_EVENTS:
            active["at"] = updated
        if kind == "base":
            history = list(record.get("history") or [])
            has_base = True
        elif kind == "queued":
            turn = (record.get("text") or "", record.get("push_title") or "")
            if record.get("voice"):
                spoken.append(turn[0])
            sent_since.append(turn[0])
            if record.get("front"):
                pending_turns.insert(0, turn)
            else:
                pending_turns.append(turn)
        elif kind == "unqueued":
            take_pending(record.get("text") or "")
        elif kind == "steer_attempt":
            steer_attempts.append(record.get("text") or "")
        elif kind in ("steered", "steer_failed"):
            text = record.get("text") or ""
            if text in steer_attempts:
                steer_attempts.remove(text)
            if active and kind == "steered":
                active["steers"].append((len(active["partial"]), text, len(active["agents"])))
        elif kind == "start":
            if active:
                cut_short(active)
            text = record.get("text") or ""
            limited = None
            if record.get("carried"):  # it takes up what the chat was waiting to send: this ends the wait
                carry, carried, carried_at = None, carry, updated  # it was never in the queue, though its like may be
                push_title = (carried or {}).get("push_title") or ""
            else:
                carried, push_title = None, take_pending(text)
            # `voice` is None in journals from before a reply that was cut off was taken up again: those are left alone.
            active = {"text": text, "partial": "", "agents": {}, "tools": {}, "steers": [], "posted": [], "push_title": push_title,
                      "voice": record.get("voice"), "at": updated, "stopped": False}
            cut_at, replied = None, False
            if unwrap_turn(text)[0] != "note" or scheduled.unwrap(text) is not None:  # (what they scheduled is their word too)
                spoke = updated
            if not record.get("voice"):
                told.clear()  # the chat's own model took them in with this turn
        elif active and kind == "stop":
            active["stopped"] = True  # by the user: if Vision goes before the reply has ended, it stays stopped
        elif active and kind == "delta":
            active["partial"] += record.get("text") or ""
        elif active and kind in ("agent", "tool"):
            frame = record.get("frame") or {}
            if frame.get("id"):
                if kind == "agent" and "steps_added" in frame:
                    previous = active["agents"].get(frame["id"]) or {}
                    frame = {**frame, "steps": (previous.get("steps") or []) + (frame["steps_added"] or [])}
                    frame.pop("steps_added", None)
                active[kind + "s"][frame["id"]] = frame
        elif kind == "done":
            session_id = record.get("session_id") or session_id
            handoff = "" if session_id else handoff  # a turn ran on the fresh session: it has the summary now
            if not record.get("error"):
                carried = None  # it got somewhere: the tries are counted afresh
            replied = not record.get("error")
            if active and active["voice"] is False and not active["stopped"] and plan_spent(record.get("error") or ""):
                limited = {"text": active["text"], "push_title": active["push_title"], "error": record["error"], "at": updated,
                           "begun": bool(active["partial"] or active["tools"] or active["agents"])}
            if active:
                rows = turn_entries(active["text"], record.get("text") or active["partial"],
                                    record.get("error") or "", active["partial"],
                                    list(active["agents"].values()), active["steers"],
                                    list(active["tools"].values()))
                if record.get("cards") and (row := next((r for r in reversed(rows) if r["role"] == "assistant"), None)):
                    row["cards"] = record["cards"]  # what a reply of Conductor's reported on, shown under it
                history.extend(rows)
                for update in active["posted"]:
                    posted.add(history, update)
                active = None
        elif kind == "model":
            from vision.models import provider_for

            if provider_for(record.get("model") or model) != provider_for(model):
                switched = False  # another provider: a session of its own, begun on the account it is on
            model = record.get("model") or model
            effort = record.get("effort") or effort
            session_id = record.get("session_id")
            account = record.get("account", account) or ""
        elif kind == "account":
            account, switched = record.get("account") or "", True
        elif kind == "mode":
            mode = record.get("mode") or mode
        elif kind == "goal":
            goal = record.get("goal")
        elif kind == "carry":
            if record.get("cut"):  # written as Vision started again
                steer_attempts.clear()  # each is in the queue below, or went in
                if active:  # the reply Vision stopped under: taken up again since, or given up on
                    cut_at = len(history)
                    cut_short(active)
                    active = None
            carry, limited = record.get("carry"), None
            if carry is None:
                carried = None
            if "queue" in record:  # all that is queued as this is written, in its order
                pending_turns[:] = [(text, push_title) for text, push_title, *_ in record["queue"]]
                spoken[:] = [text for text, _, *said in record["queue"] if said]
                sent_since.clear()
            for text in record.get("returned") or []:  # called off: what waited with it is handed back, not sent
                history.extend(turn_entries(text, "", record.get("error") or "", "", [], [], []))
        elif kind == "told":
            told.append(record.get("text") or "")
            if record.get("acted"):  # with something the user did that counts as their word (a scout turned into this chat)
                spoke = updated
        elif kind == "when_out":
            when_out = {"mode": record.get("mode") or "", "rows": record.get("rows") or []}
        elif kind == "title":
            title = record.get("title") or title  # renamed by the user, or written by titles.py (`auto`)
            title_auto = int(record.get("auto") or 0)
            title_by = "auto" if title_auto else "user"
        elif kind == "compacted":
            session_id, handoff = None, record.get("handoff") or ""
            switched = False  # a fresh session, begun on the account the chat is on
            if record.get("row"):
                history.append(record["row"])
    recovery_start = len(history) if cut_at is None else cut_at
    if active:
        cut_short(active)
    pending = [text for text, _ in pending_turns]
    for text in steer_attempts:
        if text and text not in pending:
            pending_turns.append((text, ""))
            pending.append(text)
    from vision.carry import asked

    # A project's threads reporting in (or a goal's next turn) is not something the user asked: nothing to send again.
    # (A prompt they scheduled is: it is listed as it was while it waited.)
    unsent = [scheduled.plain(text) for text in map(asked, pending) if unwrap_turn(text)[0] != "note" or scheduled.unwrap(text) is not None]
    for text in [] if requeue else unsent:
        history.extend(({"role": "user", "text": text}, {"role": "assistant", "text": "", "error": UNSENT}))
    return {"history": history, "session_id": session_id, "model": model, "effort": effort, "mode": mode,
            "title": title, "title_by": title_by, "title_auto": title_auto,
            "workdir": meta.get("workdir") or "",  # "" in journals from before it was saved
            "created": meta.get("at") or updated,
            "updated": updated, "interrupted": bool(active), "pending": pending, "has_base": has_base,
            "pending_turns": pending_turns, "recovery_rows": history[recovery_start:], "handoff": handoff,
            "goal": goal, "account": account, "switched": switched,
            # for a chat that goes on by itself (vision/carry.py)
            "carry": carry, "carried": carried, "carried_at": carried_at, "cut_off": bool(active) or cut_at is not None,
            "active": active, "replied": replied, "limited": limited, "unsent": unsent,
            "spoken": [text for text in spoken if text in pending], "sent_since": [text for text in sent_since if text in pending],
            "spoke": spoke, "told": [text for text in told if text], "when_out": when_out}


def _interrupted(active: dict) -> list[dict]:
    from vision.agentlog import turn_entries

    agents = []
    for frame in active["agents"].values():
        row = dict(frame)
        if not row.get("done"):
            row.update(done=True, failed=True, cut_off=True,
                       status=row.get("status") or "Interrupted when Vision stopped")
        agents.append(row)
    tools = []
    for frame in active["tools"].values():
        row = dict(frame)
        if not row.get("done"):
            row.update(done=True, is_error=True, cut_off=True,
                       output=row.get("output") or "Interrupted while this tool was running")
        tools.append(row)
    return turn_entries(active["text"], active["partial"],
                        "Vision stopped during this reply. Check any tool changes before retrying.",
                        active["partial"], agents, active["steers"], tools)


def recovery_context(history: list[dict], activity: list[dict] | None = None) -> str:
    """Conversation text plus interrupted tool activity for a fresh model context."""
    from vision.sessions import format_transcript

    text = format_transcript(history)
    lines = []
    for row in history if activity is None else activity:
        for tool in row.get("tools") or []:
            status = "interrupted" if tool.get("cut_off") else "failed" if tool.get("is_error") else "completed"
            label = " ".join(part for part in (tool.get("name"), tool.get("detail")) if part)
            lines.append(f"- {label or 'Tool'}: {status}")
            if output := (tool.get("output") or "").strip():
                lines.append(f"  Output: {output[-4000:]}")
    if lines:
        text += "\n\nTool activity before Vision stopped:\n" + "\n".join(lines)
    return text
