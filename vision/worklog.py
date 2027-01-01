"""What a worker has been doing, as the apps draw it: its own session, read from the file its provider keeps, in the rows a
chat's history has (what it said, and under it the commands it ran, the files it read and changed, and what came back).

Nothing is recorded for this. Claude Code and Codex write all of it down as it happens, so a job from last week shows its
steps as well as one that is at work, and a page that nobody opens costs nothing. For a provider whose file has only the
words, those are shown with the newest calls its worker reported (`calls` of the thread's record, runs.py).

A row: {n, role: "user" | "assistant" | "note", text, at, tools: [a chat's tool frames], rev}. `rev` goes up each time a row
changes, so an app that follows a session asks for what is new `since` the last one it has."""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import threading
from datetime import datetime

from vision.brain import ToolCall, edit_diff, line_diff, one_line, result_text, tool_detail, tool_frame, tool_input, unified_diff_hunks

ROW_CALLS = 15           # calls under one thing it said, before they go on in a row of their own: a row is sent again whole when it changes
PAGE_ROWS = 30
PAGE_CHARS = 200_000     # the rows of one answer, which a phone may have to fetch over a slow line
OUTPUT_CHARS = 2000      # the end of what a call gave back
READS = ("claude", "codex")  # whose files have the calls in them
KEPT = 6                 # sessions kept read: a page that follows one asks every second or two
SUMMED_UP = "Its conversation had grown long, so it was summarised here."


def plain_detail(name: str, args: dict) -> str:
    """tool_detail, with a shell command that came without a description told by what it is for: the comment it starts
    with, or else its first line past the steps into a folder."""
    if name != "Bash" or not isinstance(args, dict) or args.get("description"):
        return tool_detail(name, args)
    return plain_command(args.get("command"))


_INTO = re.compile(r"""\s*(?:(?:cd|pushd)\s+(?:"[^"]*"|'[^']*'|[^\s;&|]+)|set\s+[-+]\w+|mkdir\s[^\n;&|<>]*|source\s+\S+|(?:export\s+)?\w+=(?:"[^"$`]*"|'[^']*'|[^\s"'$`]*)(?=\s*(?:;|&&|\n)))\s*(?:&&|;|\n|$)""")
_SCRIPT = re.compile(r"""(?:^|[\s/])(python|node|ruby|perl|bash|sh|osascript)[\d.]*\b[^\n|;&]*<<-?\s*(['"]?)(\w+)\2[^\n]*\n(.*)""", re.S)
_NAMES = {"python": "Python", "node": "JavaScript", "ruby": "Ruby", "perl": "Perl", "osascript": "AppleScript"}


_LOOKS = {"cat", "head", "tail", "less", "sed", "grep", "egrep", "rg", "ls", "wc", "cut", "sort", "uniq", "tr", "nl", "file", "stat", "du", "df", "find", "tree", "pwd", "date",
          "echo", "printf", "ps", "pgrep", "uptime", "which", "test", "[", "true"}
_SHELL = {"for", "while", "until", "do", "done", "if", "then", "else", "elif", "fi", "break", "sleep", "!"}
_LINES = r"(?:\d+|\$|/[^/]*/)(?:,(?:\+?\d+|\$|/[^/]*/))?p"  # the lines `sed -n` prints: its scripts can write and run things too
_WRITES = {"find": ("-delete", "-exec", "-ok", "-fprint", "-fls"), "sort": ("-o", "--o"), "tree": ("-o",), "rg": ("--pre",), "sed": ("-i", "--i", "-e", "-f", "--e", "--f")}


def _only_looks(text: str) -> str:
    """What a command that only reads is for ("Read parts.py", "Search guide.md", "Wait for it to finish"), "" for any
    other: one that changes something is always shown as it is."""
    text = re.sub(r"\$\(seq [\d ]+\)", "1", text)
    if "<<" in text or "`" in text or "$(" in text or "<(" in text:
        return ""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|<>()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return ""
    steps: list[list[str]] = [[]]
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if set(token) & set("()") and set(token) <= set(";&|<>()\n"):
            return ""
        if set(token) <= set("<>&") and set(token) & set("<>"):  # only what goes nowhere, or into the output
            i += 1
            if i >= len(tokens) or (">" in token and tokens[i] not in ("/dev/null", "1", "2")) or (tokens[i] in "12" and "&" not in token):
                return ""
        elif set(token) <= set(";&|\n"):
            steps.append([])
        elif token in _SHELL and not steps[-1]:
            steps[-1].append(token)
            if token not in ("for", "sleep"):  # the rest of its line is a command again
                steps.append([])
        else:
            steps[-1].append(token)
        i += 1
    steps = [step for step in steps if step]
    for step in steps:
        if step[0] not in _LOOKS | _SHELL or any(a.startswith(_WRITES.get(step[0], ("\n",))) for a in step[1:]):
            return ""
        if step[0] == "sed" and (step[1:2] != ["-n"] or not re.fullmatch(rf"{_LINES}(?:\s*;\s*{_LINES})*", "".join(step[2:3]))):
            return ""
    if any(step[0] == "sleep" for step in steps):
        return "Wait for it to finish"
    for step in steps:
        plain = [a for a in step[1:] if not a.startswith("-")]
        searches = step[0] in ("grep", "egrep", "rg")
        files = plain[1:] if searches or step[0] == "sed" else plain if step[0] in ("cat", "head", "tail", "less", "nl") else []
        files = [os.path.basename(f.rstrip("/")) for f in files if "$" not in f and not f.isdigit()]
        if files:
            return f"{'Search' if searches else 'Read'} {files[0]}" + (f" and {len(files) - 1} more" if len(files) > 1 else "")
    return ""


def _comment(text: str) -> str:
    """The comment a script opens with, as a sentence, "" without one."""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#!")), "")
    said = first.strip("#/ \t-=") if first.startswith(("#", "//")) else ""
    return said[:1].upper() + said[1:] if " " in said else ""


def plain_command(command) -> str:
    text = rest = str(command or "").strip()
    while (m := _INTO.match(rest)) and m.end() and rest[m.end():].strip():
        rest = rest[m.end():].lstrip()
    if said := _comment(text) or _comment(rest):
        return one_line(said)
    first = rest.split("\n", 1)[0]
    if (m := _SCRIPT.search(rest)) and "<<" in first:
        return one_line(_comment(m.group(4)) or f"Run a short {_NAMES.get(m.group(1), 'shell')} script")
    if m := re.match(r"(?:cat|tee)\s*>{0,2}\s*(\S+)\s*<<", first):
        return one_line(f"Write {m.group(1)}")
    return one_line(_only_looks(rest) or re.sub(r"^#![^\n]*\n\s*", "", rest))


def call_of(call) -> dict:
    """A call as a thread's record keeps it (`calls`), from the worker's own word on it."""
    name, detail = getattr(call, "name", "") or "", getattr(call, "detail", "") or ""
    args = dict(getattr(call, "input", None) or [])
    if name == "Bash" and args.get("command"):
        detail = plain_detail(name, args)
    return {"id": getattr(call, "id", "") or "", "name": name, "detail": detail, "done": bool(getattr(call, "done", False))}


def words_of(text: str) -> str:
    """What a worker said before a call, for a line: "" when it said nothing, or handed in its result."""
    text = " ".join(text.split())
    return "" if text[:1] in "{[" else text if len(text) <= 600 else text[:599].rstrip() + "…"


class _Session:
    """One session's rows, and how far its file has been read."""

    def __init__(self, provider: str) -> None:
        self.take = {"claude": self._claude, "codex": self._codex}[provider]
        self.offset = self.size = self.mtime_ns = self.rev = 0
        self.rows: list[dict] = []
        self.calls: dict[str, tuple[dict, int]] = {}  # the calls still under way, by id: where each is in its row

    def read(self, path: str) -> None:
        st = os.stat(path)
        if (st.st_size, st.st_mtime_ns) == (self.size, self.mtime_ns):
            return
        with open(path, "rb") as f:
            f.seek(self.offset)
            data = f.read()
        self.size, self.mtime_ns = st.st_size, st.st_mtime_ns
        whole = data.rfind(b"\n") + 1  # what comes after is still being written
        for line in data[:whole].splitlines():
            self.rev += 1
            if not any(kind in line[:6000] for kind in self.KINDS):  # a file is mostly other records, some of them megabytes
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                self.take(ev)
        self.offset += whole

    KINDS = (b'"user"', b'"assistant"', b'"queued_command"', b'"item_completed"')

    # -- the rows
    def say(self, role: str, text: str, at: float) -> None:
        if text := text.strip():
            self.rows.append({"n": len(self.rows), "role": role, "text": text, "at": at, "tools": [], "rev": self.rev})

    def call(self, call: ToolCall, at: float) -> None:
        row = self.rows[-1] if self.rows else None
        if row is None or row["role"] != "assistant" or len(row["tools"]) >= ROW_CALLS:
            row = {"n": len(self.rows), "role": "assistant", "text": "", "at": at, "tools": [], "rev": self.rev}
            self.rows.append(row)
        row["tools"].append({**tool_frame(call), "output": call.output[-OUTPUT_CHARS:], "at": len(row["text"])})
        row["rev"] = self.rev
        if not call.done:
            self.calls[call.id] = row, len(row["tools"]) - 1

    def came_back(self, ref: str, output: str, is_error: bool, diff: list) -> None:
        row, i = self.calls.pop(ref, (None, 0))
        if row is None:
            return
        frame = row["tools"][i]
        frame.update(done=True, is_error=is_error, output=output[-OUTPUT_CHARS:], **({"diff": diff} if diff else {}))
        row["rev"] = self.rev

    # -- Claude Code's file
    def _claude(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "attachment" and (queued := ev.get("attachment") or {}).get("type") == "queued_command":  # said to it as it worked
            kind, ev = "user", {**ev, "message": {"content": queued.get("prompt")}}
        if kind not in ("user", "assistant") or ev.get("isMeta") or ev.get("isSidechain"):
            return
        at, content = _epoch(ev.get("timestamp")), (ev.get("message") or {}).get("content")
        if ev.get("isCompactSummary"):
            return self.say("note", SUMMED_UP, at)
        for block in content if isinstance(content, list) else [{"type": "text", "text": content}]:
            if not isinstance(block, dict):
                continue
            what = block.get("type")
            if what == "text":
                self._words(kind, str(block.get("text") or ""), at)
            elif what == "tool_result":
                self.came_back(block.get("tool_use_id") or "", result_text(block.get("content")), bool(block.get("is_error")), edit_diff(ev.get("toolUseResult")))
            elif what == "tool_use":
                name, args = str(block.get("name") or "tool"), block.get("input") or {}
                if name == "StructuredOutput":  # how it hands in its result, which is its last word
                    self._words("assistant", json.dumps(args), at)
                    continue
                call = ToolCall(str(block.get("id") or ""), name, plain_detail(name, args), input=tool_input(name, args))
                if name == "Edit" and isinstance(args.get("old_string"), str):  # until the result brings the real one
                    call.diff = [{"old": 0, "new": 0, "lines": line_diff(args["old_string"].splitlines(), str(args.get("new_string") or "").splitlines())[:400]}]
                self.call(call, at)

    # -- Codex's file: an item is written once it is over
    _CODEX = {"CommandExecution": "Bash", "FileChange": "Edit", "ImageView": "Read", "Extension": "WebSearch", "McpToolCall": "MCP"}

    def _codex(self, ev: dict) -> None:
        said = ev.get("payload") or {}
        item = said.get("item") or {}
        if ev.get("type") != "event_msg" or said.get("type") != "item_completed":
            return
        at, kind = _epoch(ev.get("timestamp")), item.get("type")
        if kind in ("UserMessage", "AgentMessage"):
            words = "\n\n".join(str(b.get("text") or "") for b in item.get("content") or [] if isinstance(b, dict))
            self._words("user" if kind == "UserMessage" else "assistant", words, at)
        elif kind == "ContextCompaction":
            self.say("note", SUMMED_UP, at)
        elif name := self._CODEX.get(kind):
            args, diff = {}, []
            if kind == "CommandExecution":
                command = item.get("command")
                args = {"command": command[-1] if isinstance(command, list) and command else str(command or "")}
            elif kind == "FileChange":
                changes = item.get("changes") if isinstance(item.get("changes"), dict) else {}
                args = {"file_path": ", ".join(changes)}
                for c in changes.values():
                    text = str(c.get("unified_diff") or "")
                    diff += unified_diff_hunks(text) if text else [
                        {"old": 0, "new": 1, "lines": ["+" + ln for ln in str(c.get("content") or "").splitlines()[:400]]}] if c.get("type") == "add" else []
            elif kind == "ImageView":
                args = {"file_path": str(item.get("path") or "").removeprefix("file://")}
            elif kind == "Extension":
                args = {"query": str(item.get("query") or "")}
                name = name if str(item.get("kind") or "").startswith("web") else str(item.get("kind") or "MCP")
            else:
                name, args = str(item.get("tool") or name), {"arguments": item.get("arguments")}
            failed = item.get("status") == "failed" or item.get("exit_code") not in (None, 0)
            self.call(ToolCall(str(item.get("id") or self.rev), name, plain_detail(name, args), done=True, is_error=failed,
                               output=str(item.get("aggregated_output") or ""), diff=diff, input=tool_input(name, args)), at)

    def _words(self, role: str, text: str, at: float) -> None:
        from vision.posted import plain
        from vision.runs import CARRIED_ON, _result_words, _task_words

        if role == "user" and text.lstrip().startswith("<"):  # the CLI's own notes to the model
            return
        if role == "user" and (words := _task_words(text)) == CARRIED_ON:
            return self.say("note", "Vision restarted here, and it picked up where it was.", at)
        self.say(role, words if role == "user" else plain(_result_words(text)), at)


def _epoch(stamp) -> float:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


# ---------------------------------------------------------------- a thread's session
_read: dict[str, _Session] = {}
_lock = threading.Lock()


def _path(provider: str, session_id: str) -> str | None:
    from vision import sessions

    if provider == "claude":
        found = glob.glob(os.path.join(sessions.CLAUDE_PROJECTS, "*", f"{glob.escape(session_id)}.jsonl"))
        return max(found, key=os.path.getmtime) if found else None
    return sessions._codex_rollout_path(session_id) if provider == "codex" else None


def _rows(thread: dict) -> list[dict]:
    """All of a thread's rows, its own copies. [] when its session can't be read (any more)."""
    from vision.runs import thread_history

    sid, provider = thread.get("session_id") or "", thread.get("provider") or "claude"
    if not sid:
        return []
    try:
        path = _path(provider, sid)
        if path:
            with _lock:
                session = _read.pop(path, None)
                if session is None or os.path.getsize(path) < session.offset:
                    session = _Session(provider)
                session.read(path)
                _read[path] = session  # the newest last
                while len(_read) > KEPT:
                    _read.pop(next(iter(_read)))
                rows = [{**r, "tools": [dict(t) for t in r["tools"]]} for r in session.rows]
            if any(r["role"] == "assistant" for r in rows):
                return rows
    except OSError:
        pass
    # Only its words are kept, or it is a file from before its provider wrote the calls down.
    return [{"n": n, "role": m["role"], "text": m["text"], "at": 0, "tools": [], "rev": n + 1} for n, m in enumerate(thread_history(thread, 0))]


def view(thread: dict, since: int | None = None, before: int | None = None, limit: int = PAGE_ROWS, brief: bool = False) -> dict:
    """{rows, total, rev, session, working}: a thread's newest `limit` rows, the ones `before` a row, or those that changed
    `since` a `rev`. `brief`: what it did without what came back, for a page that shows only the last of it. `session` is
    another one once it began afresh, and then nothing that was fetched before belongs to it."""
    rows, working = _rows(thread), thread.get("state") == "working"
    rev = max((r["rev"] for r in rows), default=0)
    calls = {t["id"] for r in rows for t in r["tools"]}
    # What the file doesn't have (yet): the call that is under way, or, where a file has only words, the last ones.
    told = [c for c in thread.get("calls") or [] if c.get("id") not in calls]
    if working and told and (not calls or not told[-1].get("done")):
        new = told if not calls else told[-1:]
        if not rows or rows[-1]["role"] != "assistant":
            rows.append({"n": len(rows), "role": "assistant", "text": "", "at": 0, "tools": [], "rev": rev})
        last = rows[-1]
        last["tools"] += [{"type": "tool", "is_error": False, "output": "", "at": len(last["text"]), **c} for c in new]
        last["rev"] = rev + 1  # (not `rev`, which is the file's: whatever it gets next is newer than that)
    if not working:  # cut off in the middle of one
        for r in rows:
            for t in r["tools"]:
                t["done"] = True
    total = len(rows)
    if since is not None:
        rows = [r for r in rows if r["rev"] > since]
    elif before is not None:
        rows = rows[:max(0, before)]
    out: list[dict] = []
    size = 0
    for r in reversed(rows[-max(1, min(limit, 200)):]):
        if brief:
            r["tools"] = [{k: v for k, v in t.items() if k not in ("output", "input", "diff")} for t in r["tools"]]
        size += len(r["text"]) + sum(len(json.dumps(t)) for t in r["tools"])
        if out and size > PAGE_CHARS:
            break
        out.append(r)
    return {"rows": out[::-1], "total": total, "rev": rev, "session": thread.get("session_id") or "", "working": working}
