"""One Conductor for all the user's computers.

Conductor (conductor.py) lives in one Vision, its home, and can work on other computers too: the Vision on each of those
helps it. The home dials a helper's /link WebSocket with a key the helper made for that and nothing else, and everything
goes over that one connection, both ways (Pipe). The work is done on the helper, by its own crew (crew.py), in the folders
that are there and by the rules that hold there. The home keeps a copy of each agent's record, so the notebook, the
checks, the reports and the overview are its own, whichever computer a job is on.

A helper's own Conductor steps back while it helps. The apps connected to the helper are given the home's in its place, as
if it were a chat of that computer: its frames are passed on both ways (Helping), and so are the requests about it (Relay).

- Computers, and a Computer for each helper: the home's side. A Computer does for the agents there what a Crew does here.
- Helping: the helper's side.

A computer that can't be reached is no failure: its jobs stand as they were last known, and a new one waits for it.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import inspect
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import AsyncIterable, Awaitable, Callable
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path

VERSION = 1                # of what the two say to each other; they must agree on it
MAX_BYTES = 16_000_000     # the longest single message, which is what the server's WebSocket takes
BODY_BYTES = 10_000_000    # the longest answer to a request that is passed on
PIECE = 1_000_000          # a file goes in pieces of this
JOBS_AT_ONCE = 20
ANSWER_S = 30.0
HEARD_S = 20.0             # news that mustn't be lost has been heard within this, or the line is dead and nobody has noticed yet
LONG_S = 2000.0            # copying or merging a big repository, and a command, take as long as they take
RETRY_S = 20.0             # the longest between two tries to reach a computer
LINK_S = 20.0              # a new link must stand within this
FRESH_S = 1.5              # an app that connects to a helper waits this long for how Conductor's chat stands now
FILES_KEPT_S = 30 * 86400
OUTPUT_CHARS = 60_000      # of what a command printed

# Frames of Conductor's chat that go to a helper whether an app is connected there or not: the rest is only worth sending
# to somebody who is looking.
ALWAYS = {"chat", "conductor"}


NOT_THERE = "That isn't possible there: update Vision on both computers."


class Away(ValueError):
    """The other computer can't be reached now, or went while it was asked."""


def _seal(token: str) -> str:
    """A phone's push token, to be compared and not read."""
    return hashlib.sha256(token.encode()).hexdigest()[:20]


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def slug_of(name: str, taken=()) -> str:
    """How a computer is written before a path ("studio:/home/me/site"): never one letter, which is a Windows drive."""
    base = re.sub(r"[^a-z0-9]+", "-", str(name or "").casefold()).strip("-") or "computer"
    base, n = base if len(base) > 1 else f"{base}-pc", 2
    out = base
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
    """Replaced whole, and for the user alone to read: there are keys in it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)  # (made readable by nobody else)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------- the connection
class Pipe:
    """One connection between two Visions. `tell` is news nobody answers, heard in the order it was told; `ask` is a call, and
    its answer, or news that mustn't be lost: that is answered once it has been heard, in its turn. Both ends do both. `does`
    are the calls this end answers, each on a thread unless it is a coroutine; `hears` the news it takes, on the event loop,
    one after the other."""

    def __init__(self, send: Callable[[str], Awaitable], does: dict[str, Callable], hears: dict[str, Callable], name: str = "the other computer",
                 log: Callable[[str], None] = lambda text: None):
        self._send, self.does, self.hears, self.name, self.log = send, does, hears, name, log
        self.loop = asyncio.get_running_loop()
        self.open = True
        self._n = 0
        self._asked: dict[int, asyncio.Future] = {}
        self._out: asyncio.Queue[str] = asyncio.Queue()
        self._answering: set[asyncio.Task] = set()
        self._over = asyncio.Event()

    def _put(self, message: dict) -> None:
        text = json.dumps(message, ensure_ascii=False)
        with contextlib.suppress(RuntimeError):  # (the loop is closed: Vision is stopping)
            self.loop.call_soon_threadsafe(self._out.put_nowait, text)

    def tell(self, what: str, **more) -> None:
        """From any thread. Lost when the connection is."""
        if self.open:
            self._put({"do": what, "with": more})

    def away(self) -> Away:
        return Away(f"{self.name} can't be reached right now.")

    async def ask(self, what: str, timeout: float = ANSWER_S, **more):
        """The other end's answer. KeyError and ValueError are its own; Away when there was none."""
        if not self.open:
            raise self.away()
        self._n += 1
        n, answer = self._n, self.loop.create_future()
        self._asked[n] = answer
        self._put({"do": what, "id": n, "with": more})
        try:
            return await asyncio.wait_for(answer, timeout)
        except asyncio.TimeoutError:
            raise Away(f"{self.name} didn't answer in time.") from None
        finally:
            self._asked.pop(n, None)

    def ask_now(self, what: str, timeout: float = ANSWER_S, **more):
        """The same, from a thread."""
        try:
            return asyncio.run_coroutine_threadsafe(self.ask(what, timeout, **more), self.loop).result(timeout + 5)
        except (TimeoutError, RuntimeError, asyncio.CancelledError, CancelledError):  # (the last: the loop stopped under it)
            raise self.away() from None

    async def run(self, messages: AsyncIterable[str]) -> None:
        """Until the connection ends, however it does."""
        async def read() -> None:
            async for text in messages:
                await self._took(text)
        reading, writing, over = asyncio.create_task(read()), asyncio.create_task(self._write_out()), asyncio.create_task(self._over.wait())
        try:
            await asyncio.wait({reading, writing, over}, return_when=asyncio.FIRST_COMPLETED)
            if reading.done():
                reading.result()  # raises what ended it
        finally:
            self.open = False
            for task in (reading, writing, over):
                task.cancel()
            for answer in list(self._asked.values()):
                if not answer.done():
                    answer.set_exception(self.away())
                    answer.exception()  # (nobody may be left to hear it)

    def close(self) -> None:
        """Ends it, from any thread, once what was said so far is on its way."""
        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(self.loop.call_later, 0.2, self._over.set)

    async def _write_out(self) -> None:
        while True:
            await self._send(await self._out.get())

    async def _took(self, text: str) -> None:
        try:
            m = json.loads(text)
            what, more, n = m.get("do"), m.get("with") or {}, m.get("id")
        except (ValueError, AttributeError):
            return
        if "re" in m:
            answer = self._asked.get(m["re"])
            if answer is not None and not answer.done():
                if "no" in m:
                    answer.set_exception(KeyError(m["no"]) if m.get("kind") == "key" else ValueError(m["no"]))
                else:
                    answer.set_result(m.get("got"))
        elif (hear := self.hears.get(what)) is not None:
            out = {"got": True}
            try:
                done = hear(**more)
                if inspect.isawaitable(done):
                    await done
            except Exception as e:  # noqa: BLE001  (one piece of news that can't be taken doesn't end the connection)
                self.log(f"{self.name}: {what}: {type(e).__name__}: {e}")
                out = {"no": str(e)}
            if n is not None:
                self._put({"re": n, **out})
        elif n is not None:
            task = asyncio.create_task(self._answer(n, what, more))
            self._answering.add(task)
            task.add_done_callback(self._answering.discard)

    async def _answer(self, n: int, what: str, more: dict) -> None:
        try:
            if (do := self.does.get(what)) is None:
                raise ValueError(NOT_THERE)
            got = await do(**more) if inspect.iscoroutinefunction(do) else await asyncio.to_thread(do, **more)
            out = {"re": n, "got": got}
        except KeyError as e:
            out = {"re": n, "no": str(e.args[0] if e.args else ""), "kind": "key"}
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
            out = {"re": n, "no": str(e)}
        except Exception as e:  # noqa: BLE001
            self.log(f"{self.name}: {what}: {type(e).__name__}: {e}")
            out = {"re": n, "no": f"{type(e).__name__}: {e}"}
        self._put(out)


# ---------------------------------------------------------------- files, and requests passed on
def files_dir() -> Path:
    from vision import conductor

    return conductor.FOLDER / "files"


def sweep_files() -> None:
    """Files that came from another computer a month ago go."""
    with contextlib.suppress(OSError):
        for path in files_dir().iterdir():
            if path.is_file() and path.stat().st_mtime < time.time() - FILES_KEPT_S:
                path.unlink()


def send_file(ask: Callable, path: str | Path, upload: bool = False) -> str:
    """A file to the other end of `ask` (Pipe.ask_now), in pieces. Where it is there."""
    path, ref, at = Path(path).expanduser(), secrets.token_hex(4), 0
    if not path.is_file():
        raise ValueError(f"no file {path}")
    size = path.stat().st_size
    with path.open("rb") as f:
        while True:
            data = f.read(PIECE)
            at += len(data)
            over = at >= size or not data
            there = ask("put", ANSWER_S if not (over and upload) else LONG_S, ref=ref, name=path.name, data=_b64(data), over=over, upload=upload)
            if over:
                return there


def take_piece(ref: str, name: str, data: str, over: bool, upload: bool = False, hub=None) -> str:
    """The other end of send_file. `upload`: it was attached to a message in an app, and goes where those go."""
    from vision import server

    if not re.fullmatch(r"[0-9a-f]{8}", ref):
        raise ValueError("no such file")
    name = re.sub(r"[^\w.\- ]", "_", Path(re.split(r"[\\/]", name)[-1]).name).strip(" .")[-120:] or "file"
    folder = server.UPLOAD_DIR if upload else files_dir()
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{ref}.part"
    with part.open("ab") as f:
        f.write(base64.b64decode(data))
        if f.tell() > server.MAX_FILE_BYTES:
            f.close()
            part.unlink()
            raise ValueError(f"{name} is too big to send over")
    if not over:
        return ""
    path = folder / name if upload else folder / f"{ref}-{name}"
    os.replace(part, path)
    if upload and path.suffix.lower() in server.VIDEO_TYPES:
        server.digest_video(path, getattr(hub, "transcribe_clip", None))  # as POST /upload does
    return str(path)


def read_piece(path: str, at: int) -> dict:
    file = Path(path).expanduser()
    if not file.is_file():
        raise ValueError(f"no file {path}")
    with file.open("rb") as f:
        f.seek(max(0, int(at)))
        return {"data": _b64(f.read(PIECE)), "size": file.stat().st_size, "name": file.name}


async def call_app(app, token: str, method: str, path: str, query: str = "", body: str = "", kind: str = "", span: str = "") -> dict:
    """What `app` answers to a request from another computer, made here without a socket: {status, type, headers, body}."""
    headers = [(b"authorization", f"Bearer {token}".encode()), (b"host", b"link")]
    data, sent = base64.b64decode(body) if body else b"", False
    for name, value in ((b"content-type", kind), (b"range", span), (b"content-length", str(len(data)) if data else "")):
        if value:
            headers.append((name, value.encode()))
    from urllib.parse import quote

    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
             "raw_path": quote(path).encode(), "query_string": query.encode(), "root_path": "", "headers": headers, "client": ("link", 0), "server": ("link", 80)}
    out: dict = {"status": 500, "headers": {}}
    parts: list[bytes] = []

    async def receive() -> dict:
        nonlocal sent
        if sent:
            await asyncio.Event().wait()  # nobody hangs up: the answer is waited for
        sent = True
        return {"type": "http.request", "body": data, "more_body": False}

    async def send(event: dict) -> None:
        if event["type"] == "http.response.start":
            out["status"] = event["status"]
            out["headers"] = {k.decode().lower(): v.decode() for k, v in event.get("headers") or []
                              if k.decode().lower() in ("content-type", "content-range", "accept-ranges")}
        elif event["type"] == "http.response.body" and (piece := event.get("body")):
            parts.append(piece)
    await app(scope, receive, send)
    whole = b"".join(parts)
    if len(whole) > BODY_BYTES:
        return {"status": 413, "headers": {"content-type": "application/json"}, "body": _b64(json.dumps({"detail": "That is too big to show from the other computer."}).encode())}
    return {**out, "body": _b64(whole)}


def _post(url: str, token: str, body: dict) -> dict:
    """The key goes to an http address only once what answers there has proved it is that computer, and then to its own
    HTTPS port (proven.py). One that can't prove it is not dialled: PermissionError."""
    from vision import proven

    way = proven.route(url, token)
    if way is None:
        raise PermissionError(f"{urllib.parse.urlsplit(url).hostname} didn't prove it is that computer, so its key wasn't sent")
    req = urllib.request.Request(way.url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8, context=way.ssl) as resp:  # noqa: S310  (an address the user's own app gave)
        return json.loads(resp.read().decode())


def addresses(urls) -> list[str]:
    """Those a Vision can be dialled at, each once. Not this computer's own loopback: that is never another one."""
    out = []
    for url in urls if isinstance(urls, list) else []:
        url = str(url or "").strip().rstrip("/")
        if re.match(r"https?://[^/\s]+", url) and url not in out:
            out.append(url)
    return out


def run_key(t: dict) -> str:
    from vision.conductor import run_key as key

    return key(t)


STOPPED = ("idle", "ready_for_review", "resolved")
HELD_S = 90.0              # what came back from a computer that has gone since is reported anyway, after this


# ---------------------------------------------------------------- the home's side
class Computer:
    """One computer that helps, as the home has it. What it was last known to have (its projects, its agents) is kept on disk
    and stands while it can't be reached. For the agents there it does what a Crew does for those here."""

    def __init__(self, computers: Computers, link: dict):
        self.computers, self.conductor, self.hub = computers, computers.conductor, computers.conductor.hub
        self.link = link
        self.pipe: Pipe | None = None
        self.trouble = ""       # why it can't be used, when that is more than that it is away
        self.watched = False    # an app is connected there, so what Conductor's chat is doing is worth sending
        self.path = computers.folder / f"{re.sub(r'[^0-9a-zA-Z]', '', link['machine'])[:40]}.json"
        self._lock = threading.RLock()
        kept = _read(self.path)
        self.places: list[dict] = [p for p in kept.get("places") or [] if isinstance(p, dict) and all(isinstance(p.get(k), str) for k in ("id", "name", "path"))]
        self.jobs: dict[str, dict] = {k: t for k, t in (kept.get("jobs") or {}).items() if isinstance(t, dict) and t.get("id") == k and t.get("state")}
        self.said: dict[str, list] = {k: v for k, v in (kept.get("said") or {}).items() if isinstance(v, list) and len(v) == 2}  # agent → (its stop, whether it has been brought)
        self.words: dict[str, list[dict]] = {k: w for k, w in (kept.get("words") or {}).items()  # agent → what it is told once it can be, in order
                                             if isinstance(w, list) and w and all(isinstance(x, dict) and x.get("text") for x in w)}
        self.heard: dict[str, None] = dict.fromkeys(w for w in kept.get("heard") or [] if isinstance(w, str))  # what came due there and has been taken on
        self._turns: dict[str, threading.RLock] = {}
        self.rows: list[dict] = []        # the other chats there and their agents, as Conductor.others has them
        self.background: list[dict] = []
        self.chats: list[dict] = []
        self.clients: dict[str, FarClient] = {}
        self._frames: asyncio.Queue | None = None
        self.task: asyncio.Task | None = None
        self.met = asyncio.Event()        # it has been reached, or it is known why not
        self._again = asyncio.Event()

    machine = property(lambda self: self.link["machine"])
    name = property(lambda self: self.link["name"])
    slug = property(lambda self: self.link["slug"])
    online = property(lambda self: self.pipe is not None and self.pipe.open)

    def at(self, path: str) -> str:
        return f"{self.slug}:{path}"

    def why(self) -> str:
        """Why it can't be used now, "" when it can."""
        return "" if self.online else self.trouble or f"{self.name} can't be reached right now."

    def save(self) -> None:
        with self._lock:
            ids = set(self.jobs)
            self.said = {k: v for k, v in self.said.items() if k in ids}
            self.words = {k: w for k, w in self.words.items() if k in ids}
            _write(self.path, {"places": self.places, "jobs": self.jobs, "said": self.said, "words": self.words, "heard": list(self.heard)})

    def _at(self, tid: str) -> threading.RLock:
        """Held while an agent is begun, told something or ended from here. What is asked meanwhile comes after it, and doesn't
        get lost under it."""
        with self._lock:
            return self._turns.setdefault(tid, threading.RLock())

    # -- staying in touch
    async def stay(self) -> None:
        """Connected for as long as it is linked: dialled again whenever it went, at most RETRY_S after it is back."""
        wait = 1.0
        while True:
            began = time.monotonic()
            try:
                await self._connect()
                if self.link.get("leaving"):
                    return
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                if _closed(e) == 4401:  # the user unlinked it over there, and this one couldn't be told
                    self.trouble = f"{self.name} isn't linked any more."
                    self.met.set()
                    self.computers.dropped(self)
                    return
                self._couldnt(e)
            was, self.pipe, self.watched = self.pipe, None, False
            for client in list(self.clients.values()):
                client.left()
            self.clients.clear()
            self.met.set()
            if was is not None:
                self.hub.log(f"conductor: {self.name} went away")
                wait = 1.0 if time.monotonic() - began > 30 else wait
                self.computers.changed()
            self._again.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._again.wait(), wait)
            wait = min(wait * 2, RETRY_S)

    def try_now(self) -> None:
        self._again.set()

    def _couldnt(self, e: Exception) -> None:
        from websockets.exceptions import ConnectionClosed, InvalidStatus

        before = self.trouble
        if _closed(e) == 4404:
            self.trouble = f"Conductor is turned off on {self.name}."
        elif isinstance(e, InvalidStatus) and e.response.status_code in (403, 404):
            self.trouble = f"Update Vision on {self.name} first."
        elif isinstance(e, _Differs):
            self.trouble = str(e)
        elif isinstance(e, OSError | asyncio.TimeoutError | ConnectionClosed | InvalidStatus | Away):
            self.trouble = ""
        else:
            self.hub.log(f"conductor: {self.name}: {type(e).__name__}: {e}")
        if self.trouble and self.trouble != before:
            self.hub.log(f"conductor: {self.trouble}")
            self.computers.changed()

    async def _connect(self) -> None:
        """Dialled at each of its addresses until one answers, and held until it goes."""
        from websockets.asyncio.client import connect

        last: Exception = OSError("no address")
        from vision import proven

        for url in list(self.link["urls"]):
            try:
                # Proved first, then over its own HTTPS port: the link's key and all Conductor says never cross in the clear.
                way = await asyncio.to_thread(proven.route, "ws" + url.removeprefix("http") + "/link", self.link["key"])
                if way is None:
                    raise PermissionError(f"{url} didn't prove it is {self.name}, so nothing was sent to it")
                ws = await connect(way.url, additional_headers={"Authorization": f"Bearer {self.link['key']}"}, ssl=way.ssl,
                                   open_timeout=8, close_timeout=2, ping_interval=15, ping_timeout=15, max_size=MAX_BYTES)
            except Exception as e:  # noqa: BLE001
                last = e
                continue
            if url != self.link["urls"][0]:  # the one that works is tried first from now on
                self.link["urls"] = [url, *(u for u in self.link["urls"] if u != url)]
                self.computers.save()
            async with ws:
                await self.hold(ws.send, ws)
            return
        raise last

    async def hold(self, send: Callable[[str], Awaitable], messages: AsyncIterable[str]) -> None:
        """The connection, from its first word to its last."""
        does = {"http": self._http, "put": self._put_here, "leave": self._left_us, "now": self._now}
        hears = {"state": self._state, "jobs": self._jobs_came, "said": self._client_said, "left": self._client_left, "watched": self._watched,
                 "prompt": self._prompt, "remind": self._remind, "phone_result": self._phone_result}
        pipe = Pipe(send, does, hears, self.name, self.hub.log)
        running = asyncio.create_task(pipe.run(messages))
        self._frames = asyncio.Queue()
        saying = asyncio.create_task(self._hear_clients(self._frames))
        try:
            await self._meet(pipe, running)
            await running
        finally:
            running.cancel(), saying.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await running

    async def _meet(self, pipe: Pipe, running: asyncio.Task) -> None:
        me, conductor = self.computers.me, self.conductor
        hi = asyncio.create_task(pipe.ask("hello", version=VERSION, machine=me["machine"], name=me["name"], chat=conductor.chat_id, phones=self.computers.phones()))
        await asyncio.wait({hi, running}, return_when=asyncio.FIRST_COMPLETED)
        if not hi.done():
            hi.cancel()
            await running  # says why it ended
            raise pipe.away()
        try:
            said = hi.result()
        except Away:
            if not pipe.open:
                await running  # the same
            raise
        if said["version"] != VERSION:
            older = said["version"] < VERSION
            raise _Differs(f"Update Vision on {self.name if older else me['name']} first.")
        if self.link.get("leaving"):
            await pipe.ask("leave")
            self.computers.dropped(self)
            pipe.close()
            return
        self.pipe, self.trouble = pipe, ""
        self.watched = bool(said.get("watched"))
        all_ = await pipe.ask("everything", LONG_S)
        ids = set(all_.pop("ids"))
        self._state(**all_)
        with self._lock:  # those it has let go of; what waits to begin there it never had
            for aid in [aid for aid, t in self.jobs.items() if aid not in ids and not t.get("waits") and not (t.get("never_there") and t["state"] != "resolved")]:
                del self.jobs[aid]
        self.hub.log(f"conductor: {self.name} is there")
        self.link["seen"] = time.time()
        await asyncio.to_thread(self._catch_up)
        self.computers.introduce(self)
        self.computers.changed()
        self.met.set()

    def _catch_up(self) -> None:
        """What was settled or started here while it was away."""
        self.save()
        told = {t["id"]: run_key(t) for t in list(self.jobs.values()) if t.get("reported") is False and self.said.get(t["id"]) == [run_key(t), True]}
        if told:
            self._tell_told(told)
        for t in [t for t in list(self.jobs.values()) if t.get("waits")]:
            self._begin(t["id"])
        for aid in list(self.words):
            self._pass_on(aid)

    def _state(self, **parts) -> None:
        for key in ("places", "rows", "background", "chats"):
            if isinstance(parts.get(key), list):
                setattr(self, key, [x for x in parts[key] if isinstance(x, dict)])
        if "places" in parts:
            self.computers.one(self.save)
        self.conductor.touch()

    async def _jobs_came(self, jobs: list[dict]) -> None:
        await self.computers.one(self._take, jobs)

    def _take(self, jobs: list[dict]) -> None:
        """Agents there as they stand now. Off the event loop, one batch after the other."""
        crews, chat, lasting = self.hub.crews, self.conductor.chat, False
        for t in jobs:
            t = {**t, "machine": self.machine}
            with self._lock:
                old = self.jobs.get(t["id"])
                if old == t:
                    continue
                self.jobs[t["id"]] = t
            if t["state"] == "resolved":
                self.words.pop(t["id"], None)
            lasting = lasting or old is None or any(old.get(k) != t.get(k) for k in ("state", "runs", "landed", "branch", "question", "error", "note",
                                                                                      "followed_by", "reported", "files", "waits"))
            if chat is None:
                continue
            crews.changed(chat, self.view(t))
            was_at_it = old is not None and (old["state"] in ("working", "landing") or run_key(old) != run_key(t))
            if t["state"] in STOPPED and (was_at_it or old is None) and self._owed(t):
                crews.back(chat, self.view(t))
            elif was_at_it and t["state"] == "idle" and str(t.get("error") or "").startswith("stopped"):
                crews.halted(chat, self.view(t))
        if lasting:
            self.save()

    # -- its agents, as a Crew has them
    def view(self, t: dict) -> dict:
        """An agent's record with what only this side knows: whose it is, whether it has been reported, what it waits for."""
        out, said = {**t, "computer": self.name, **({} if self.online else {"away": True})}, self.said.get(t["id"])
        if said and said[0] == run_key(t):
            out["reported"] = said[1]
        if t.get("waits"):
            out["waits_on"] = self.name
        elif t["id"] in self.words and t["state"] != "working":  # back at work, as soon as it can be told
            out.update(waits_on=self.name, state="working", queued=True, question="", error="", reported=True)
        return out

    def _owed(self, t: dict) -> bool:
        return self.view(t).get("reported") is False

    def list(self) -> list[dict]:
        with self._lock:
            return sorted((self.view(t) for t in self.jobs.values()), key=lambda t: t.get("created") or 0)

    def find(self, ref: str) -> dict | None:
        ref = (ref or "").strip().lower()
        with self._lock:
            hits = [self.jobs[ref]] if ref in self.jobs else [t for tid, t in self.jobs.items() if ref and tid.startswith(ref)]
        if len(hits) > 1:
            raise ValueError(f"{ref!r} fits more than one agent")
        return self.view(hits[0]) if hits else None

    def _get(self, ref: str) -> dict:
        if (t := self.find(ref)) is None:
            raise KeyError(ref)
        return t

    def _raw(self, ref: str) -> dict:
        """Its record as it came from there."""
        return dict(self.jobs[self._get(ref)["id"]])

    def home_of(self, t: dict) -> str:
        return t.get("home") or ""

    def busy(self) -> int:
        return sum(1 for t in self.list() if t["state"] == "working")

    def unreported(self) -> list[dict]:
        """Those that stopped and haven't been brought to Conductor, which has to look at them there."""
        return [t for t in self.list() if t.get("reported") is False and t["state"] in STOPPED
                and (self.online or time.time() - (t.get("updated") or 0) > HELD_S)]

    def mark_reported(self, ids) -> None:
        with self._lock:
            told = {tid: run_key(self.jobs[tid]) for tid in ids if tid in self.jobs}
            self.said.update({tid: [key, True] for tid, key in told.items()})
        if told:
            self.save()
            self._tell_told(told)

    def unreport(self, tid: str) -> None:
        """It is to be brought (again)."""
        with self._lock:
            if tid in self.jobs:
                self.said[tid] = [run_key(self.jobs[tid]), False]
        self.save()

    def _tell_told(self, told: dict[str, str]) -> None:
        if self.pipe is not None:
            self.pipe.tell("told", ids=told)

    def _ask(self, what: str, timeout: float = ANSWER_S, **more):
        pipe = self.pipe
        if pipe is None or not pipe.open:
            raise Away(self.trouble or f"{self.name} can't be reached right now. That has to wait until it is back.")
        return pipe.ask_now(what, timeout, **more)

    def _have(self, t: dict) -> dict:
        self._take([t])
        return self._get(t["id"])

    def start(self, body: dict) -> dict:
        """A new agent there, or one that waits for the computer to be back. `body` is Crews.start's, `folder` a path there."""
        from vision.conductor import _there

        folder = _there(body["folder"])
        if not body["folder"] or (not self.online and not any(folder == _there(p["path"]) or folder.startswith(_there(p["path"]) + "/") for p in self.places)):
            raise ValueError(f"no project on {self.name} is known at {body['folder'] or 'that folder'}" + ("" if self.online else f", and {self.why()[0].lower() + self.why()[1:]}"))
        taken = {t["id"] for t in self.conductor.agents()}
        while (tid := uuid.uuid4().hex[:6]) in taken:
            pass
        now = time.time()
        t = {"id": tid, "title": body["title"], "objective": body["task"], "state": "working", "queued": True, "edits": body["edits"], "model": body["model"],
             "effort": body["effort"], "home": body["folder"], "workdir": body["folder"], "branch": "", "worktree": "", "created": now, "updated": now,
             "activity": "", "tools": 0, "tokens_in": 0, "tokens_out": 0, "worked_s": 0, "began_at": 0, "last_result": None, "question": "", "error": "",
             "note": "", "runs": [], "review": True, "may_ask": True, "waits": {**body, "id": tid}}
        if self.online:
            try:
                return self._have(self._start_there(t["waits"]))
            except Away:  # it went while it was asked. Once it is back it is asked for the same one again, and begins it once
                pass
        return self._have(t)

    def _start_there(self, body: dict) -> dict:
        return self._ask("start", LONG_S, **{**body, "task": self.take_along(body["task"])})

    def _begin(self, tid: str) -> None:
        """One that waited for the computer, now that it is there."""
        with self._at(tid):
            t = self.jobs.get(tid)
            if t is None or not t.get("waits"):
                return  # called off, or begun meanwhile
            try:
                self._take([self._start_there(t["waits"])])
            except Away:
                return
            except (ValueError, KeyError) as e:
                why, now = str(e), time.time()
                result = {"status": "failed", "summary": why}
                self._take([{**t, "state": "idle", "queued": False, "waits": None, "never_there": t["waits"], "error": why, "last_result": result, "reported": False,
                             "updated": now, "runs": [*(t.get("runs") or []), {"at": now, "kind": "start", **result, "findings": [], "changes": []}]}])

    def take_along(self, text: str) -> str:
        """`text` for an agent there, with the files the user attached here sent over and called by where they are there."""
        from vision.server import UPLOAD_DIR

        def over(m: re.Match) -> str:
            path = m[0].rstrip(".,;:!?")
            return (send_file(self._ask, path) + m[0][len(path):]) if os.path.isfile(path) else m[0]
        return re.sub(re.escape(str(UPLOAD_DIR)) + r"[\\/][^\s`'\"<>()\[\]]+", over, text)

    def tell(self, ref: str, text: str, users: bool = True) -> dict:
        tid, text = self._get(ref)["id"], text.strip()
        if not text:
            raise ValueError("say something to it")
        with self._at(tid):
            t = self._raw(tid)
            if body := t.get("waits") or t.get("never_there"):  # nobody is at it yet: it is part of the brief
                self._have({**t, "waits": {**body, "task": f"{body['task']}\n\nThe user adds: {text}"}, "never_there": None, "state": "working", "queued": True,
                            "error": "", "last_result": None, "reported": None, "updated": time.time()})
                if self.online:
                    self._begin(tid)
                return self._get(tid)
            word = {"text": text, "users": users, "word": secrets.token_hex(6)}
            if self.online and tid not in self.words:
                word["tried"] = True
                with contextlib.suppress(Away):  # (it went while it was told: it is told again, and takes it once)
                    return self._have(self._ask("tell", LONG_S, id=tid, text=self.take_along(text), users=users, word=word["word"]))
            if t["state"] == "resolved":
                raise Away(f"{self.why()} It is closed, so that has to wait until then.")
            with self._lock:  # it is told once the computer is back. What is the user's word in it stays apart from what isn't
                held = self.words.setdefault(tid, [])
                if held and not (held[-1].get("tried") or word.get("tried")):
                    held[-1] = {**held[-1], "text": f"{held[-1]['text']}\n\n{text}", "users": users and held[-1]["users"]}
                else:  # (what may have got there is said again as it was, or it would be told that twice)
                    held.append(word)
            if not word.get("tried"):
                self._pass_on(tid)
            return self._show_again(tid)

    def _show_again(self, tid: str) -> dict:
        self.save()
        t = self._get(tid)
        if self.conductor.chat is not None:
            self.hub.crews.changed(self.conductor.chat, t)
        return t

    def _pass_on(self, tid: str) -> None:
        """What it was told while its computer was away."""
        with self._at(tid):
            while self.online and tid in self.jobs and (held := self.words.get(tid)):
                word = held[0]
                word["tried"] = True
                self.save()
                try:
                    told = self._ask("tell", LONG_S, id=tid, text=self.take_along(word["text"]), users=word["users"], word=word["word"])
                except Away:
                    return
                except (ValueError, KeyError) as e:
                    self._drop(tid, word)
                    self.hub.log(f"conductor: {self.name}: agent {tid} couldn't be told: {e}")
                    if (chat := self.conductor.chat) is not None:
                        chat.tell_model(f"The agent {tid} on {self.name} couldn't be given what you told it while that computer was away: {e}")
                    self._show_again(tid)
                    continue
                self._drop(tid, word)
                self._take([told])
                self.save()

    def _drop(self, tid: str, word: dict) -> None:
        with self._lock:
            if left := [w for w in self.words.get(tid) or [] if w is not word]:
                self.words[tid] = left
            else:
                self.words.pop(tid, None)

    def stop(self, ref: str, by: str = "") -> dict:
        tid = self._get(ref)["id"]
        with self._at(tid):
            t = self._raw(tid)
            if t.get("waits"):
                return self._never_begun(t, "stopped by " + ("the chat" if by else "hand") + " before it started", "idle")
            if tid in self.words and t["state"] != "working":
                self.words.pop(tid, None)
                return self._show_again(tid)
            return self._have(self._ask("stop", id=tid, by=by))

    def _never_begun(self, t: dict, why: str, state: str) -> dict:
        return self._have({**t, "waits": None, "never_there": t.get("waits") or t.get("never_there"), "state": state, "queued": False, "error": why, "reported": True,
                           "updated": time.time()})

    def land(self, ref: str, pulls: bool = True) -> dict:
        return self._have(self._ask("merge", LONG_S, id=self._get(ref)["id"], pulls=pulls))

    def resolve(self, ref: str, by: str = "") -> dict:
        tid = self._get(ref)["id"]
        with self._at(tid):
            t = self._raw(tid)
            if t.get("waits") or t.get("never_there"):
                return self._never_begun(t, "", "resolved")
            self.words.pop(tid, None)
            return self._have(self._ask("close", LONG_S, id=tid, by=by))

    def diff(self, ref: str, path: str = "") -> dict:
        return self._ask("diff", id=self._get(ref)["id"], path=path)

    def history(self, ref: str) -> list:
        t = self._raw(ref)
        return [] if t.get("waits") or t.get("never_there") else self._ask("history", id=t["id"])

    def session(self, ref: str, **which) -> dict:
        t = self._raw(ref)
        if t.get("waits") or t.get("never_there"):
            return {"rows": [], "total": 0, "rev": 0, "session": "", "working": False}
        try:
            return self._ask("session", id=t["id"], **which)
        except ValueError as e:
            if str(e) != NOT_THERE:
                raise
            words = self._ask("history", id=t["id"])  # its Vision is from before this: it can tell what was said, and no more
        since, before = which.get("since"), which.get("before")
        rows = [{"n": n, "role": m["role"], "text": m["text"], "at": 0, "tools": [], "rev": n + 1} for n, m in enumerate(words)]
        picked = rows[max(0, since):] if since is not None else rows[:max(0, before)] if before is not None else rows
        return {"rows": picked[-max(1, which.get("limit") or 30):], "total": len(rows), "rev": len(rows), "session": t.get("session_id") or "",
                "working": t.get("state") == "working", "older": self.name}

    # -- the rest of what is asked of it
    def add_place(self, **said) -> dict:
        return {**self._ask("place", **said), "machine": self.machine}

    def forget_place(self, pid: str) -> dict:
        return self._ask("forget_place", id=pid)

    def beside(self, asked: str) -> list[str]:
        return self._ask("beside", asked=asked)

    def run(self, command: str, folder: str = "", allowed: bool = False, by_model: bool = True) -> dict:
        return self._ask("run", LONG_S, command=command, folder=folder, allowed=allowed, by_model=by_model)

    def fetch(self, path: str, allowed: bool = False) -> dict:
        """A file from there: {path: where it is here now}, or {asks}, as `run`."""
        ref, at = secrets.token_hex(4), 0
        while True:
            got = self._ask("get", path=path, at=at, allowed=allowed)
            if got.get("asks"):
                return got
            at += len(base64.b64decode(got["data"]))
            over = at >= got["size"] or not got["data"]
            here = take_piece(ref, got["name"], got["data"], over)
            if over:
                return {"path": here}

    def send(self, path: str) -> str:
        return send_file(self._ask, path)

    def read_chat(self, ref: str) -> dict:
        return self._ask("read_chat", ref=ref)

    def message_chat(self, ref: str, text: str) -> dict:
        return self._ask("message_chat", ref=ref, text=text)

    def reply_of(self, message: dict) -> str | None:
        return self._ask("reply_of", message=message)

    # -- what it asks here
    async def _http(self, **request) -> dict:
        """A request about Conductor from an app that is connected there."""
        from urllib.parse import parse_qs

        path, chat = request["path"], self.conductor.chat_id
        about = parse_qs(request.get("query") or "").get("chat") == [chat]
        if not (path == "/conductor" or path.startswith(("/conductor/", f"/chats/{chat}/", "/uploads/", "/videos/", "/scheduled/", "/watches/"))
                or path in ("/image", "/audio", "/thumb", "/scheduled", "/watches", "/search/context") or (about and path in ("/history", "/models", "/usage"))):
            raise ValueError("That isn't Conductor's to answer.")
        return await call_app(self.hub.app, self.hub.token, **request)

    def _put_here(self, **piece) -> str:
        return take_piece(**piece, hub=self.hub)

    def _left_us(self) -> None:
        """Unlinked over there."""
        self.hub.log(f"conductor: {self.name} was unlinked there")
        self.hub.loop.call_soon_threadsafe(self.computers.dropped, self)

    def _watched(self, on: bool) -> None:
        self.watched = bool(on)

    async def _now(self) -> None:
        """An app connects there: how Conductor's chat stands this moment."""
        self.computers.introduce(self)

    def _was_heard(self, word: str) -> bool:
        """Whether this has been taken on already: it is said again when the answer to it never got there."""
        if word in self.heard:
            return True
        self.heard = {**dict.fromkeys(list(self.heard)[-100:]), word: None}
        self.computers.one(self.save)
        return False

    def _remind(self, text: str, word: str) -> None:
        if (chat := self.conductor.chat) is not None and not self._was_heard(word):
            chat.remind(text)

    def _prompt(self, text: str, title: str, word: str) -> None:
        """A prompt on a schedule, or a watch's, that was set in the Conductor that was there before."""
        if (chat := self.conductor.chat) is not None and not self._was_heard(word):
            chat.queue(text, speak=False, voice=False, push_title=title)

    def _phone_result(self, id: str, ok: bool, text: str) -> None:  # noqa: A002  (as the phone names it)
        self.hub.phone_actions.answered(id, ok, text)

    def _client_said(self, ref: str, frame: dict) -> None:
        if self._frames is not None and (frame.get("chat") == self.conductor.chat_id or frame.get("type") == "phone_can"):
            self._frames.put_nowait((ref, frame))

    def _client_left(self, ref: str) -> None:
        if (client := self.clients.pop(ref, None)) is not None:
            client.left()

    async def _hear_clients(self, frames: asyncio.Queue) -> None:
        """Frames the apps there sent about Conductor's chat, in order. Apart from the other news: some of them take a while."""
        while True:
            ref, frame = await frames.get()
            client = self.clients.setdefault(ref, FarClient(self, ref))
            try:
                if frame.get("type") == "phone_can":
                    self.hub.phone_actions.ready(client, frame.get("can"))
                else:
                    await self.hub.handle(client, frame)
            except Exception as e:  # noqa: BLE001
                self.hub.log(f"conductor: {self.name}: a message from an app there: {type(e).__name__}: {e}")


def _closed(e: Exception) -> int:
    """The code the other end closed the connection with, 0 when that isn't what ended it."""
    from websockets.exceptions import ConnectionClosed

    return e.rcvd.code if isinstance(e, ConnectionClosed) and e.rcvd is not None else 0


class _Differs(Exception):
    """The two Visions don't speak the same version of this."""


class FarClient:
    """An app connected to a helper, in the place of its socket (Hub.handle)."""

    def __init__(self, computer: Computer, ref: str):
        self.computer, self.ref = computer, ref

    async def send_json(self, frame: dict) -> None:
        if (pipe := self.computer.pipe) is None or not pipe.open:
            raise ConnectionError("the computer it is connected to is away")
        pipe.tell("to", ref=self.ref, frame=frame)

    def left(self) -> None:
        self.computer.hub.phone_actions.left(self)


class Computers:
    """The computers Conductor works on besides its own. Empty in a Vision that helps, or that knows only itself."""

    def __init__(self, conductor):
        from vision.config import machine_id
        from vision.server import machine_name

        self.conductor, self.hub = conductor, conductor.hub
        self.me = {"machine": machine_id(), "name": machine_name() or "this computer"}
        self.path, self.folder = conductor.book.folder / "computers.json", conductor.book.folder / "computers"
        self.all: dict[str, Computer] = {}
        self._linking = asyncio.Lock()
        self._one: ThreadPoolExecutor | None = None  # what several connections bring is written down by one thread, in turn
        for link in _read(self.path).get("computers") or []:
            if isinstance(link, dict) and all(isinstance(link.get(k), str) and link[k] for k in ("machine", "name", "slug", "key")) and link.get("urls"):
                self.all[link["machine"]] = Computer(self, link)

    slug = property(lambda self: slug_of(self.me["name"]))

    def __bool__(self) -> bool:
        return any(not c.link.get("leaving") for c in self.all.values())

    def __iter__(self):
        return iter([c for c in list(self.all.values()) if not c.link.get("leaving")])

    def save(self) -> None:
        _write(self.path, {"computers": [c.link for c in self.all.values()]})

    def one(self, fn: Callable, *args):
        """`fn` on the one thread that writes, awaitable on the event loop."""
        if self._one is None:
            self._one = ThreadPoolExecutor(1, "conductor-far")
        return asyncio.wrap_future(self._one.submit(fn, *args), loop=self.hub.loop) if self.hub.loop else self._one.submit(fn, *args)

    def start(self) -> None:
        """On the event loop, as Vision starts."""
        for c in self.all.values():
            c.task = asyncio.create_task(c.stay())

    def stop(self) -> None:
        for c in self.all.values():
            if c.task is not None:
                c.task.cancel()
        one, self._one = self._one, None
        if one is not None:
            one.shutdown(wait=False)

    # -- finding one
    def named(self, word: str) -> Computer | None:
        word = str(word or "").strip().casefold()
        for c in self:
            if word and word in (c.slug, c.machine):
                return c
        if word == self.me["name"].casefold():
            return None  # two can have one name: it is this one's first, the other goes by its slug
        return next((c for c in self if word and word == c.name.casefold()), None)

    def get(self, machine: str | None) -> Computer | None:
        return self.all.get(machine or "")

    def of(self, t: dict) -> Computer | None:
        """The computer an agent is on, None when that is this one."""
        return self.all.get(t.get("machine") or "")

    def where(self, text: str) -> tuple[Computer | None, str]:
        """(computer, path) of "studio:/home/me/site": None for this one, also when it is named."""
        word, colon, path = str(text or "").partition(":")
        if colon and len(word) > 1:
            if (c := self.named(word)) is not None:
                return c, path
            if self and word.casefold() in (self.slug, self.me["name"].casefold()):
                return None, path
        return None, str(text or "")

    # -- what the apps are shown
    def view(self) -> list[dict]:
        if not self:
            return []
        places = len(self.conductor.book["places"])
        return [{**self.me, "home": True, "online": True, "trouble": "", "places": places},
                *({"machine": c.machine, "name": c.name, "home": False, "online": c.online, "trouble": c.why(), "places": len(c.places)} for c in self)]

    def changed(self) -> None:
        """A computer came, went, or is there no more."""
        self.conductor.linked()

    def relay(self, ev: dict) -> None:
        """A frame went out (Hub.post): what is about Conductor's chat goes to the apps connected to the helpers too."""
        if ev.get("chat") != self.conductor.chat_id and ev.get("type") != "conductor":
            return
        for c in self.all.values():
            if c.online and (c.watched or ev.get("type") in ALWAYS):
                c.pipe.tell("frame", frame=ev)

    def push(self, title: str, body: str, **more) -> None:
        """A notification about Conductor's chat, for phones that are paired with one of the helpers and not with this one."""
        online = [c for c in self.all.values() if c.online]
        reached = self.phones() if online else []
        for c in online:
            c.pipe.tell("push", title=title, body=body, reached=reached, more=more)

    @staticmethod
    def phones() -> list[str]:
        """Those this Vision tells itself."""
        from vision import push

        return [_seal(d["token"]) for d in push.devices()]

    def introduce(self, c: Computer) -> None:
        """A helper that has just come is given Conductor's chat and its overview."""
        if self.conductor.chat is not None and c.pipe is not None:
            c.pipe.tell("frame", frame=self.conductor.chat.summary())
            if (now := self.conductor.shown()) is not None:
                c.pipe.tell("frame", frame=now)

    # -- linking
    async def link(self, urls, token: str, name: str = "") -> dict:
        """Another computer's Vision helps from now on. `token`, its pairing key, is used once, to have it make a key for this.
        ValueError says why not, in a sentence for the user."""
        async with self._linking:
            return await self._link(urls, token, name)

    async def _link(self, urls, token: str, name: str) -> dict:
        mine, wanted = self.me["name"], " ".join(str(name or "").split())[:40]
        called = wanted or "that computer"
        urls = addresses(urls)
        if not urls or not str(token or "").strip():
            raise ValueError(f"{mine} needs an address of {called} and its key.")
        granted = await asyncio.to_thread(self._grant, urls, str(token).strip(), called)
        machine = str(granted["machine"])
        if machine == self.me["machine"]:
            raise ValueError(f"That is {mine} itself.")
        old = self.all.pop(machine, None)
        if old is not None:
            await self._let_go(old)
        name = wanted or str(granted.get("name") or "") or "the other computer"
        taken = {self.slug, *(c.slug for c in self.all.values())}
        c = self.all[machine] = Computer(self, {"machine": machine, "name": name, "slug": slug_of(name, taken), "key": str(granted["key"]), "since": time.time(),
                                                "urls": [granted["url"], *(u for u in urls if u != granted["url"])]})
        c.task = asyncio.create_task(c.stay())
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(c.met.wait(), LINK_S)
        if not c.online:
            why = c.trouble or f"{mine} couldn't reach {name}. Both have to be on, and able to reach each other."
            self.all.pop(machine, None)
            await self._let_go(c)
            raise ValueError(why)
        self.save()
        joined = await self._join(c)
        self.hub.log(f"conductor: linked {name}")
        self.changed()
        return {"added": {"machine": machine, "name": name, "places": len(c.places), **joined}, "computers": self.view()}

    def _grant(self, urls: list[str], token: str, called: str) -> dict:
        for url in urls:
            try:
                return {**_post(f"{url}/conductor/grant", token, self.me), "url": url}
            except urllib.error.HTTPError as e:
                detail = ""
                with contextlib.suppress(ValueError, OSError, AttributeError):
                    detail = json.loads(e.read().decode()).get("detail") or ""
                if e.code == 401:
                    raise ValueError(f"{called} didn't take that key. Pair this app with it again, then link it.") from None
                if e.code in (404, 405) and detail in ("", "not found", "Not Found", "Method Not Allowed"):
                    raise ValueError(f"Update Vision on {called} first.") from None
                raise ValueError(str(detail or f"{called} said no ({e.code}).")) from None
            except (OSError, ValueError):
                continue
        raise ValueError(f"{self.me['name']} couldn't reach {called} at " + " or ".join(re.sub(r"^https?://", "", u) for u in urls) + ". Both have to be on, and able to reach each other.")

    async def _join(self, c: Computer) -> dict:
        """What the Conductor there had settled and still had open comes here, so that nothing is lost."""
        had = await c.pipe.ask("join")
        book = self.conductor.book

        def take() -> dict:
            from vision.conductor import NEEDS, WORKING, stands

            known = {(d["text"], d.get("place") or "") for d in book["decisions"]}
            new = [d for d in had.get("decisions") or [] if d.get("text") and (d["text"], d.get("place") or "") not in known]
            for d in new:
                book.decide(d["text"], d.get("place") or "", at=d.get("at"))
            asked = [q for q in had.get("questions") or [] if q.get("text")]
            for q in asked:
                book.ask(q["text"], q.get("options") or [], q.get("job") or "", q.get("place") or "", at=q.get("at"))
            open_ = sum(1 for t in c.list() if stands(t)[0] in (*NEEDS, *WORKING) and not t.get("followed_by"))  # (what is over is history)
            return {"decisions": len(new), "questions": len(asked), "jobs": open_}
        return await asyncio.to_thread(take)

    async def _let_go(self, c: Computer) -> None:
        if c.task is not None:
            c.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await c.task

    async def unlink(self, machine: str) -> dict:
        """That computer is on its own again, and so is the Conductor there. One that is away is told when it is back."""
        c = self.all.get(machine)
        if c is None or c.link.get("leaving"):
            raise KeyError(machine)
        try:
            if c.pipe is None:
                raise Away
            await c.pipe.ask("leave", 10)
            self.dropped(c)
        except (Away, ValueError):
            c.link["leaving"] = True
            self.save()
            await asyncio.to_thread(self._jobs_over, c)
            self.changed()
        return {"computers": self.view()}

    def dropped(self, c: Computer) -> None:
        """It isn't linked any more."""
        if self.all.pop(c.machine, None) is None:
            return
        self.save()
        if c.task is not None and c.task is not asyncio.current_task():
            c.task.cancel()
        threading.Thread(target=self._jobs_over, args=(c, True), daemon=True, name="conductor-far-over").start()
        self.hub.log(f"conductor: {c.name} isn't linked any more")
        self.changed()

    def _jobs_over(self, c: Computer, for_good: bool = False) -> None:
        """Its jobs are that computer's own again: the notebook has them as history. One that still waited to begin there is nobody's,
        so the user is shown that it came to nothing."""
        open_ = {j["id"]: {"over": True, "owed": "", "state": "stopped", "line": f"{c.name} isn't linked any more", "ended": 0} for j in self.conductor.book["jobs"].values()
                 if j.get("machine") == c.machine and not j.get("over")}
        for aid in [aid for aid in open_ if (c.jobs.get(aid) or {}).get("waits")]:
            open_[aid].update(line=f"Never started: {c.name} isn't linked any more", ended=time.time())
        if open_:
            self.conductor.book.keep_jobs(open_)
        if for_good:
            with contextlib.suppress(OSError):
                c.path.unlink()
        self.conductor.touch()


# ---------------------------------------------------------------- the helper's side
class Helping:
    """This Vision helps the Conductor on another computer, while `active`. Its own stays where it is, with its notebook, and
    is there again once it is unlinked."""

    def __init__(self, conductor):
        self.conductor, self.hub = conductor, conductor.hub
        self.path = conductor.book.folder / "home.json"
        kept = _read(self.path)
        self.home: dict = kept.get("home") if isinstance(kept.get("home"), dict) else {}  # {machine, name, key, chat}
        self.active = bool(kept.get("active") and self.home.get("key") and self.home.get("chat"))
        self.overview: dict | None = kept.get("overview") if isinstance(kept.get("overview"), dict) else None  # Conductor's, as the home sent it last
        self.summary: dict | None = kept.get("summary") if isinstance(kept.get("summary"), dict) else None     # …and its chat's frame
        self.owes: list[dict] = [p for p in kept.get("owes") or [] if isinstance(p, dict) and p.get("do")]  # what came due, until the home says it has it
        self._paying = False
        self._passing: set[asyncio.Task] = set()
        self._reached: set[str] = set()      # the phones the home tells itself (_seal)
        self.pipe: Pipe | None = None
        self._refs: dict[str, object] = {}
        self._sent: dict[str, str] = {}      # what the home has: each part, and each agent's record
        self._sent_jobs: dict[str, str] = {}
        self._attached_at: dict[str, str] = {}   # something attached to a message → where it is at the home
        self._left: dict[tuple, list[str]] = {}  # (agent, its stop) → what it left uncommitted
        self._under_way: dict[str, threading.Lock] = {}  # agents being started, and words being passed on: each is done once
        self._heard: dict[str, None] = {}  # the words that were (Computer.tell)
        self._lock = threading.Lock()  # held while it is worked out what the home hasn't got, which asks git: never waited for on the event loop
        self._sharing, self._share_again, self._flag = False, False, threading.Lock()

    chat = property(lambda self: self.home.get("chat") or "")
    online = property(lambda self: self.pipe is not None and self.pipe.open)

    def away_line(self) -> str:
        return f"{self.home.get('name') or 'The other computer'} can't be reached right now, and Conductor is there."

    def save(self) -> None:
        _write(self.path, {"home": self.home, "active": self.active, "overview": self.overview, "summary": self.summary, "owes": self.owes})

    def authorized(self, key: str | None) -> bool:
        return bool(key) and bool(self.home.get("key")) and secrets.compare_digest(key, self.home["key"])

    def grant(self, machine: str, name: str) -> dict:
        """A key for the Conductor on another computer, asked for with this computer's own. Nothing changes until it is used.
        ValueError says why not."""
        mine = self.conductor.computers.me
        if not machine or machine == mine["machine"]:
            raise ValueError(f"That is {mine['name']} itself.")
        if self.conductor.computers:
            others = " and ".join(c.name for c in self.conductor.computers)
            raise ValueError(f"The Conductor on {mine['name']} works on {others} itself. Unlink {'that' if len(list(self.conductor.computers)) == 1 else 'those'} first.")
        if (chat := self.conductor.chat) is not None and chat.busy and not self.active:
            raise ValueError(f"The Conductor on {mine['name']} is just answering something. Try again when it is done.")
        if self.active and self.home.get("machine") != machine:
            raise ValueError(f"{mine['name']} is linked to the Conductor on {self.home.get('name')} already. Unlink it there first.")
        self.home = {**(self.home if self.active else {}), "machine": machine, "name": name or "the other computer", "key": secrets.token_urlsafe(32)}
        self.save()
        return {"key": self.home["key"], "machine": mine["machine"], "name": mine["name"], "version": VERSION}

    # -- the connection, which the home makes
    async def serve(self, send: Callable[[str], Awaitable], messages: AsyncIterable[str]) -> None:
        does = {"hello": self._hello, "everything": self._everything, "join": self._join, "leave": self._leave, "http": self._http,
                "put": take_piece, "get": self._get, "start": self._start, "tell": self._tell, "stop": self._stop, "merge": self._merge, "close": self._close,
                "diff": self._diff, "history": self._history, "session": self._session, "place": self._place, "forget_place": self._forget_place, "beside": self._beside, "run": self._run,
                "read_chat": self._read_chat, "message_chat": self._message_chat, "reply_of": self._reply_of}
        hears = {"frame": self._frame, "to": self._to, "told": self._told, "push": self._push}
        pipe = Pipe(send, does, hears, self.home.get("name") or "the other computer", self.hub.log)
        before, self.pipe = self.pipe, pipe  # (a connection that died without a word is still there when the next one comes)
        if before is not None:
            before.close()
        self._sent, self._sent_jobs = {}, {}
        try:
            await pipe.run(messages)
        finally:
            if self.pipe is pipe:
                self.pipe = None
                self.hub.log(f"conductor: {self.home.get('name')} went away")
                self._show()

    async def _hello(self, version: int, machine: str, name: str, chat: str, phones: list[str] = ()) -> dict:
        if version == VERSION and chat:
            self._reached = set(phones)
            if fresh := not self.active or self.home.get("chat") != chat:
                self.overview = self.summary = None  # (the apps hear of it once these are here: _frame)
            self.home.update(machine=machine, chat=chat)
            self.active = True
            self.hub.log(f"conductor: helps the one on {self.home['name']}")
            await asyncio.to_thread(self._step_back if fresh else self.save)
        return {"version": VERSION, "watched": bool(self.hub.clients)}

    def _step_back(self) -> None:
        """This computer's own Conductor makes way. What its model was still to look over, the home's does."""
        self.save()
        crew, jobs = self.hub.crews.of(self.conductor.chat) if self.conductor.chat is not None else None, self.conductor.book["jobs"]
        for t in crew.list() if crew is not None else []:
            if (jobs.get(t["id"]) or {}).get("owed") and t["state"] in STOPPED:
                crew.store.update(t["id"], reported=False)
                self.conductor.book.keep_job(t["id"], owed="")

    def _leave(self) -> None:
        self.hub.loop.call_soon_threadsafe(self.leave)

    def leave(self) -> None:
        """On the event loop: on its own again, with its own Conductor."""
        pipe, self.pipe = self.pipe, None
        name = self.home.get("name")
        self.active, self.home, self.overview, self.summary, self.owes = False, {}, None, None, []
        self.save()
        if pipe is not None:
            pipe.close()
        self.hub.log(f"conductor: doesn't help the one on {name} any more")
        self.conductor.stepped(False)

    async def unlink(self) -> None:
        """The user unlinks it here."""
        with contextlib.suppress(Away, ValueError):
            if self.pipe is not None:
                await self.pipe.ask("leave", 5)
        self.leave()

    # -- what this computer has, for the home
    def _others(self) -> dict:
        from vision.conductor import view_place

        c = self.conductor
        places = c.book["places"]
        here = {p["id"]: os.path.isdir(p["path"]) for p in places}
        return {"places": [{**view_place(p), "used": p.get("used") or 0} for p in places if here[p["id"]]],
                "rows": c.others(places), "background": c.background(places), "chats": c.chats()}

    def _everything(self) -> dict:
        """All of it. The agents come ahead of the answer, as news, a few at a time."""
        with self._lock:
            parts, jobs = self._others(), self._records()
            self._sent = {k: json.dumps(v) for k, v in parts.items()}
            self._sent_jobs = {}
            self._send_jobs(jobs)
        self.hub.loop.call_soon_threadsafe(self._catch_up)
        return {**parts, "ids": [t["id"] for t in jobs]}

    def _catch_up(self) -> None:
        """The home is there (again): what came due meanwhile, and the phones that can be asked to do something here."""
        for ws, can in self.hub.phone_actions.phones():
            self.phone_can(ws, {"type": "phone_can", "can": sorted(can)})
        self._pay()

    def _crew(self, make: bool = False):
        if self.conductor.chat is None:
            raise ValueError("Vision is only just starting there. Try again in a minute.")
        return self.hub.crews.of(self.conductor.chat, make=make)

    def _records(self) -> list[dict]:
        crew = self._crew()
        return [self._record(crew, t) for t in crew.list() if t["id"] not in crew.handing] if crew is not None else []

    def _record(self, crew, t: dict) -> dict:
        """An agent's record as the home gets it, with what it can't ask git there for."""
        out = {k: v for k, v in t.items() if k not in ("context", "brief", "pending")}
        out["home"] = crew.home_of(t)
        if t["state"] in ("idle", "ready_for_review"):
            key = (t["id"], run_key(t))
            if key not in self._left:
                self._left = {k: v for k, v in self._left.items() if k[0] != t["id"]} | {key: self.conductor.uncommitted(t)[:12]}
            out["uncommitted"] = self._left[key]
            if t.get("branch") and t.get("holds"):
                out["files"] = self.conductor.changed_files(t, out["home"])
        return out

    def _send_jobs(self, jobs: list[dict]) -> None:
        new = []
        for t in jobs:
            if self._sent_jobs.get(t["id"]) != (text := json.dumps(t, sort_keys=True)):
                self._sent_jobs[t["id"]] = text
                new.append(t)
        for i in range(0, len(new), JOBS_AT_ONCE):
            self.pipe.tell("jobs", jobs=new[i:i + JOBS_AT_ONCE])

    def share(self) -> None:
        """Something changed here (Conductor.touch, once a second at most): the home gets what is new, on a thread."""
        if not self.online or not self._sent:
            return
        with self._flag:
            if self._sharing:
                self._share_again = True
                return
            self._sharing = True

        def go() -> None:
            again = False
            try:
                with self._lock:
                    parts = {k: v for k, v in self._others().items() if self._sent.get(k) != json.dumps(v)}
                    self._sent.update({k: json.dumps(v) for k, v in parts.items()})
                    if self.pipe is not None:
                        if parts:
                            self.pipe.tell("state", **parts)
                        self._send_jobs(self._records())
            except Exception as e:  # noqa: BLE001
                self.hub.log(f"conductor: couldn't say how things stand here: {type(e).__name__}: {e}")
            finally:
                with self._flag:
                    self._sharing, again, self._share_again = False, self._share_again, False
                if again:
                    self.conductor.touch()
        threading.Thread(target=go, daemon=True, name="conductor-share").start()

    def _join(self) -> dict:
        """What the Conductor here had settled and was still asking, which the home's takes on."""
        book = self.conductor.book
        open_ = [q for q in book["questions"] if q["state"] == "open"]
        out = {"decisions": [{k: d.get(k) for k in ("text", "place", "at")} for d in book["decisions"]],
               "questions": [{k: q.get(k) for k in ("text", "options", "job", "place", "at")} for q in open_]}
        for q in open_:
            book.settle(q["id"], "withdrawn")
        return out

    # -- what the home asks for (all but `_http` off the event loop)
    def _agent(self, aid: str) -> dict:
        crew = self._crew()
        if crew is None or (t := crew.find(aid)) is None:
            raise KeyError(aid)
        return t

    def _stands(self, t: dict) -> dict:
        crew = self._crew()
        return self._record(crew, crew.store.get(t["id"]) or t)

    def _start(self, id: str, task: str, title: str, folder: str, model: str, effort: str, edits: bool, own: bool, named: bool = False) -> dict:  # noqa: A002
        """An agent in a folder here. Asked for the same one again, after a connection that broke, it is begun once. A model that
        isn't set up here gives way to this computer's own, unless the user `named` it."""
        with self._once(id):
            return self._start_it(id, task, title, folder, model, effort, edits, own, named)

    def _once(self, what: str) -> threading.Lock:
        """Held while `what` is done: asked for again after a connection that broke, it may still be under way."""
        with self._flag:
            while len(self._under_way) > 200:
                self._under_way.pop(next(iter(self._under_way)))
            return self._under_way.setdefault(what, threading.Lock())

    def _start_it(self, id: str, task: str, title: str, folder: str, model: str, effort: str, edits: bool, own: bool, named: bool) -> dict:  # noqa: A002
        from vision import providers
        from vision.models import find, provider_for, provider_label

        crew, chat = self._crew(make=True), self.conductor.chat
        if (t := crew.store.get(id)) is not None:
            return self._record(crew, t)
        note, provider = "", provider_for(model)
        if not named and not (find(model) and provider in {p.name for p in providers.enabled(self.hub.cfg)} and providers.ready(provider, self.hub.cfg)):
            if provider != chat.brain.provider:
                note = f"{provider_label(provider)} isn't set up on {self.conductor.computers.me['name']}, so it runs on that computer's own model"
            model, effort = "", ""
        crew.clear_way(id, os.path.expanduser(folder))
        t = self.hub.crews.start(chat, {"id": id, "task": task, "title": title, "folder": folder, "model": model, "effort": effort, "edits": edits, "own": own})
        if note:
            t = crew.store.update(t["id"], note="; ".join(x for x in (note, t.get("note")) if x))
        return self._record(crew, t)

    def _tell(self, id: str, text: str, users: bool, word: str) -> dict:  # noqa: A002
        """`word`: which word this is. Said again because the answer never got there, it has been passed on already."""
        with self._once(word):
            t = self._agent(id)
            if word not in self._heard:
                t = self._crew().tell(t["id"], text, users=users)
                self._heard = {**dict(list(self._heard.items())[-100:]), word: None}
            return self._stands(t)

    def _stop(self, id: str, by: str) -> dict:  # noqa: A002
        return self._stands(self._crew().stop(self._agent(id)["id"], by))

    def _merge(self, id: str, pulls: bool) -> dict:  # noqa: A002
        return self._stands(self._crew().land(self._agent(id)["id"], pulls=pulls))

    def _close(self, id: str, by: str) -> dict:  # noqa: A002
        crew, t = self._crew(), self._agent(id)
        if not by:
            crew.store.update(t["id"], closed_by_user=time.time())
        return self._stands(crew.resolve(t["id"], by))

    def _told(self, ids: dict[str, str]) -> None:
        """The home's Conductor has been brought these."""
        def mark() -> None:
            crew = self._crew()
            crew.mark_reported([t["id"] for t in crew.list() if ids.get(t["id"]) == run_key(t)] if crew is not None else [])
            self.conductor.touch()
        threading.Thread(target=mark, daemon=True, name="conductor-told").start()

    def _diff(self, id: str, path: str) -> dict:  # noqa: A002
        from vision.runs import branch_diff

        t = self._agent(id)
        if not t.get("branch"):
            raise ValueError("it worked in the folder itself, so there's no branch to compare")
        return branch_diff(self._crew().home_of(t), t["branch"], path)

    def _history(self, id: str) -> list:  # noqa: A002
        from vision.runs import thread_history

        return thread_history(self._agent(id))

    def _session(self, id: str, **which) -> dict:  # noqa: A002
        from vision import worklog

        return worklog.view(self._agent(id), **which)

    def _place(self, folder: str, name: str, about: str, also: list[str]) -> dict:
        from vision.conductor import view_place

        p = self.conductor.book.add_place(folder, name, about, also)
        self.conductor.touch()
        return view_place(p)

    def _forget_place(self, id: str) -> dict:  # noqa: A002
        from vision.conductor import view_place

        p = self.conductor.book.forget_place(id)
        self.conductor.touch()
        return view_place(p)

    def _beside(self, asked: str) -> list[str]:
        from vision.conductor import beside

        return beside(self.conductor.book["places"], asked)

    def _run(self, command: str, folder: str, allowed: bool, by_model: bool) -> dict:
        """A command of Conductor's in a folder here: {output, code}, or {asks: rule} when this computer's rules have the user
        asked first and they haven't been (`allowed`). Its model's runs in the same surroundings as one in a chat's shell here."""
        brain = self.conductor.chat.brain
        if (rule := refused(self.conductor.chat, "Bash", {"command": command}, folder)) and not allowed:
            return {"asks": rule}
        from vision.brain import brain_env

        env = {**brain_env(brain.provider, self.chat, denied=brain.cfg.denied_tools), "VISION_FAR": "1"} if by_model else None
        return run_command(command, folder, env)

    def _get(self, path: str, at: int, allowed: bool) -> dict:
        """A piece of a file here, by the same rules as reading it in a chat."""
        if (rule := refused(self.conductor.chat, "Read", {"file_path": path}, "")) and not allowed:
            return {"asks": rule}
        return read_piece(path, at)

    def _read_chat(self, ref: str) -> dict:
        return self.conductor.read_chat(ref)

    def _message_chat(self, ref: str, text: str) -> dict:
        c = self.conductor.find_chat(ref)
        self.conductor.on_loop(lambda: c.queue(text, speak=False, voice=False))
        return {"id": c.id, "title": c.title or "New chat"}

    def _reply_of(self, message: dict) -> str | None:
        return self.conductor.reply_to(message)

    async def _http(self, **request) -> dict:
        """A request from an app connected to the home, about something that is here."""
        path = request["path"]
        cid = (re.match(r"/chats/([0-9a-zA-Z_-]+)/", path) or [None, ""])[1]
        if not (path in ("/image", "/audio") or path.startswith(("/scheduled/", "/watches/")) or (cid in self.hub.chats and cid != self.conductor.chat_id)):
            raise ValueError("That isn't here.")
        return await call_app(self.hub.app, self.hub.token, **request)

    # -- Conductor's chat, for the apps connected here
    def shown(self) -> dict:
        """The home's overview, as this computer's apps get it."""
        home = {"machine": self.home.get("machine") or "", "name": self.home.get("name") or "", "here": False, "online": self.online}
        now = self.overview or {"type": "conductor", "chat": self.chat, "counts": {"needs": 0, "working": 0}, "needs": [], "working": [], "background": [], "done": [],
                                "computers": []}
        rows = [{**c, **({} if self.online or not c.get("home") else {"online": False, "trouble": f"{c.get('name')} can't be reached right now."})}
                for c in now.get("computers") or []]
        return {**now, "home": home, "computers": rows}

    def _out(self, frame: dict) -> None:
        """To the apps connected here as it is (Hub.post is for what happens in this computer's own chats)."""
        if self.hub.events is not None:
            self.hub.events.put_nowait(frame)

    def _show(self) -> None:
        if self.active:
            self._out(self.shown())

    def _frame(self, frame: dict) -> None:
        kind = frame.get("type")
        if kind == "conductor":
            self.overview = frame
            frame = self.shown()
            self.conductor.computers.one(self.save)
        elif kind == "chat":
            new, self.summary = self.summary is None, frame
            if new:
                self.conductor.computers.one(self.save)
                self.conductor.stepped(True)
                return
        elif kind == "delta" and self.summary is not None:
            self.summary["partial"] = (self.summary.get("partial") or "") + str(frame.get("text") or "")
        elif kind == "start" and self.summary is not None:
            self.summary["partial"] = ""
        self._out(frame)

    async def _to(self, ref: str, frame: dict) -> None:
        if (ws := self._refs.get(ref)) is not None:
            with contextlib.suppress(Exception):  # (it went: its own loop sees to that)
                await ws.send_json(frame)

    async def fresh(self) -> None:
        """An app connects: how Conductor's chat stands this moment, when the home says so quickly."""
        if self.online:
            pipe = self.pipe
            pipe.tell("watched", on=True)
            with contextlib.suppress(Away, ValueError, KeyError):
                await pipe.ask("now", FRESH_S)  # it comes as news, ahead of the answer (_frame)

    def listed(self, chats: list[dict]) -> list[dict]:
        """The chats of this computer as its apps get them: the home's Conductor in the place of its own."""
        out = [c for c in chats if c["chat"] != self.conductor.chat_id]
        if not self.summary:
            return out
        now = self.summary if self.online else {**self.summary, "busy": False, "partial": "", "user_text": ""}
        return [now, *out]

    def _push(self, title: str, body: str, reached: list[str], more: dict) -> None:
        from vision import push

        self._reached = set(reached)
        if only := {d["token"] for d in push.devices() if not self.reaches(d["token"])}:
            self.hub.push(title, body, self.chat, only=only, **more)

    def reaches(self, token: str) -> bool:
        """Whether the home tells this phone itself."""
        return _seal(token) in self._reached

    def asking(self) -> HomesChat | None:
        """Conductor's chat as Hub.asks_to_push wants it: what it waits on the user for is told to this computer's phones from here,
        each after its own wait. None while nothing could be answered."""
        return HomesChat(self) if self.online and self.summary is not None else None

    async def pass_on(self, ws, frame: dict) -> None:
        """A frame an app sent about Conductor's chat."""
        if not self.online:
            await ws.send_json({"type": "error", "chat": self.chat, "text": self.away_line()})
            return
        try:
            if isinstance(frame.get("images"), list) and frame["images"] and frame.get("type") in ("message", "steer", "branch", "unqueue"):
                frame = {**frame, "images": [await self._attached(p, frame["type"]) for p in frame["images"] if isinstance(p, str)]}
        except (ValueError, KeyError, OSError) as e:
            await ws.send_json({"type": "error", "chat": self.chat, "text": str(e)})
            return
        self._refs[str(id(ws))] = ws
        said = asyncio.ensure_future(self._said(ws, frame))  # (not waited for: this app's other chats go on. They leave in order)
        self._passing.add(said)
        said.add_done_callback(self._passing.discard)

    async def _said(self, ws, frame: dict) -> None:
        try:
            if (pipe := self.pipe) is None:
                raise Away
            await pipe.ask("said", HEARD_S, ref=str(id(ws)), frame=frame)
        except Away:
            why = self.away_line() if not self.online else f"{self.home.get('name') or 'The other computer'} hasn't answered, so that may not have got there."
            with contextlib.suppress(Exception):  # (it went: its own loop sees to that)
                await ws.send_json({"type": "error", "chat": self.chat, "text": why})
        except (ValueError, KeyError) as e:
            self.hub.log(f"conductor: {self.home.get('name')} couldn't take a message from an app here: {e}")

    async def _attached(self, path: str, kind: str) -> str:
        """Where something attached to a message is over there: sent along with the message, and only named by any other frame."""
        from vision.server import UPLOAD_DIR

        known = self._attached_at.get(path)
        if known is None and kind == "message" and Path(path).parent == UPLOAD_DIR:
            known = self._attached_at[path] = await asyncio.to_thread(send_file, self.pipe.ask_now, path, True)
        return known or path

    def phone_can(self, ws, frame: dict) -> None:
        """What a phone connected here can be asked to do: Conductor may ask for it too."""
        if self.online:
            self._refs[str(id(ws))] = ws
            self.pipe.tell("said", ref=str(id(ws)), frame=frame)

    def client_left(self, ws) -> None:
        if self._refs.pop(str(id(ws)), None) is not None and self.online:
            self.pipe.tell("left", ref=str(id(ws)))
        if self.online and not self.hub.clients:
            self.pipe.tell("watched", on=False)

    def pass_later(self, what: str, **more) -> None:
        """Something that came due here for Conductor's chat. It is kept until the home says it has it, now or once it can be reached."""
        with self._flag:
            self.owes = [*self.owes, {"do": what, "with": {**more, "word": secrets.token_hex(6)}}][-50:]
        self.save()
        self.hub.loop.call_soon_threadsafe(self._pay)

    def _pay(self) -> None:
        if self.owes and self.online and not self._paying:
            self._paying = True
            paying = asyncio.ensure_future(self._pay_all())
            self._passing.add(paying)
            paying.add_done_callback(self._passing.discard)

    async def _pay_all(self) -> None:
        try:
            while self.owes and (pipe := self.pipe) is not None:
                owed = self.owes[0]
                try:
                    await pipe.ask(owed["do"], HEARD_S, **owed["with"])
                except Away:
                    if pipe.open:  # it is slow: tried again, and taken on once
                        self.hub.loop.call_later(HEARD_S, self._pay)
                    return
                except (ValueError, KeyError) as e:
                    self.hub.log(f"conductor: {self.home.get('name')} couldn't take what came due here: {e}")
                with self._flag:
                    self.owes = [o for o in self.owes if o is not owed]
                await asyncio.to_thread(self.save)
        finally:
            self._paying = False


class HomesChat:
    """Conductor's chat on the home, in the place of this computer's own: for the reminders, prompts and watches that one had set
    (Hub.task_chat), what it asks the user (Hub.asks_to_push) and a window onto it here (Hub.open_in_terminal)."""
    closed, title, source, workdir = False, "Conductor", "server", ""

    def __init__(self, helping: Helping):
        self.helping, self.id = helping, helping.chat
        now = helping.summary or {}
        self._questions, self._asked = now.get("questions") or [], float(now.get("asked") or 0)

    def log(self, text: str) -> None:
        self.helping.hub.log(f"conductor: {text}")

    def remind(self, text: str) -> None:
        self.helping.pass_later("remind", text=text)

    def queue(self, text: str, speak: bool = False, voice: bool = False, talk: bool = False, push_title: str = "") -> None:
        self.helping.pass_later("prompt", text=text, title=push_title)


# ---------------------------------------------------------------- commands
def refused(chat, tool: str, call: dict, folder: str) -> str:
    """The rule by which the user is to be asked before this is done (a command, or a file that is read), "" for none. ValueError
    when they have ruled it out. The same rules as for what the chat does by itself (toolrules.py)."""
    from vision.toolrules import first_match

    cfg = chat.brain.cfg
    if rule := first_match(cfg.denied_tools, tool, call, folder):
        raise ValueError(f"not {'run' if tool == 'Bash' else 'copied'}: the user's rules don't allow it ({rule}). Don't work around it")
    rule = first_match(getattr(cfg, "ask_tools", None), tool, call, folder)
    return rule if rule and not first_match(getattr(cfg, "allow_tools", None), tool, call, folder) else ""


def run_command(command: str, folder: str, env: dict[str, str] | None = None) -> dict:
    from vision import shellmode

    where = os.path.expanduser(folder or "~")
    if not os.path.isdir(where):
        raise ValueError(f"no folder {folder}")
    output, code = shellmode.run(command, where, env=env)
    if len(output) > OUTPUT_CHARS:
        output = f"{output[:OUTPUT_CHARS // 3]}\n(… {len(output) - OUTPUT_CHARS} characters left out …)\n{output[-2 * OUTPUT_CHARS // 3:]}"
    return {"output": output, "code": code}


# ---------------------------------------------------------------- requests
class _TooBig(Exception):
    """A body no link carries."""


class Relay:
    """Requests that another computer answers, in front of the app (ASGI): those about Conductor from an app that is connected
    to a helper, and those about a helper's own chats from one connected to the home."""

    SEEN = ("/image", "/audio", "/thumb")       # a path on the computer where it was made: asked there when it isn't here
    SENT = ("/uploads/", "/videos/")
    BY_BODY = ("/search/context", "/scheduled", "/watches")

    def __init__(self, app, hub):
        self.app, self.hub = app, hub

    async def __call__(self, scope, receive, send) -> None:
        conductor = getattr(self.hub, "conductor", None) if scope["type"] == "http" else None
        if conductor is None or not (conductor.away or conductor.computers):
            return await self.app(scope, receive, send)
        from starlette.datastructures import Headers

        from vision.server import bearer_token

        if not self.hub.authorized(bearer_token(Headers(scope=scope))):
            return await self.app(scope, receive, send)  # which says so
        try:
            await self._relay(conductor, scope, receive, send)
        except _TooBig:
            await self._answer(send, 413, "That is too big to send to the other computer.")

    async def _relay(self, conductor, scope, receive, send) -> None:
        body = None
        if scope["path"] in self.BY_BODY and scope["method"] == "POST" and conductor.away:  # what it is about is in its body
            body = await self._body(receive)
        if (pipes := self._whose(conductor, scope, body)) is not None:
            return await self._pass(pipes, scope, await self._body(receive) if body is None else body, send, conductor)
        if scope["method"] == "GET" and scope["client"] != ("link", 0) and (scope["path"] in self.SEEN or scope["path"].startswith(self.SENT)):
            return await self._here_or_there(conductor, scope, receive, send)
        if body is not None:
            receive = self._again(body, receive)
        await self.app(scope, receive, send)

    def _whose(self, conductor, scope: dict, body: bytes | None) -> list | None:
        """The connections to ask, None for a request this Vision answers. [None]: it can't be reached."""
        from urllib.parse import parse_qs

        path, query, helping = scope["path"], parse_qs(scope["query_string"].decode("latin-1")), conductor.helping
        about = (query.get("chat") or [""])[0]
        if body is not None:
            with contextlib.suppress(ValueError, AttributeError):
                about = str(json.loads(body or b"{}").get("chat") or "")
        if conductor.away:
            own = scope["method"] == "DELETE" and path == f"/conductor/computers/{conductor.computers.me['machine']}" or (
                scope["method"] == "GET" and path == "/conductor/computers" and not helping.online)  # (so that it can be unlinked here then)
            if (path == "/conductor" or path.startswith("/conductor/")) and path != "/conductor/grant" and not own:
                return [helping.pipe]
            if path.startswith(f"/chats/{helping.chat}/") or (about == helping.chat and path in ("/history", "/models", "/usage", *self.BY_BODY)):
                return [helping.pipe]
            far = conductor.set_elsewhere(path)
            return [helping.pipe] if far else None
        if m := re.match(r"/chats/([0-9a-zA-Z_-]+)/", path):
            if m[1] not in self.hub.chats and (c := next((c for c in conductor.computers if any(x.get("id") == m[1] for x in c.chats)), None)) is not None:
                return [c.pipe]
        elif (machine := conductor.set_elsewhere(path)) and (c := conductor.computers.get(machine)) is not None:
            return [c.pipe]
        return None

    async def _here_or_there(self, conductor, scope, receive, send) -> None:
        """A picture or a file by its path: from here, or else from the computer it was made on."""
        missing = False

        async def watch(event: dict) -> None:
            nonlocal missing
            if event["type"] == "http.response.start" and event["status"] == 404:
                missing = True
            elif not missing:
                await send(event)
        await self.app(scope, receive, watch)
        if missing:
            pipes = [conductor.helping.pipe] if conductor.away else [c.pipe for c in conductor.computers if scope["path"] in ("/image", "/audio")]
            await self._pass([p for p in pipes if p is not None and p.open], scope, b"", send, conductor, missing=True)

    async def _pass(self, pipes: list, scope: dict, body: bytes, send, conductor, missing: bool = False) -> None:
        from starlette.datastructures import Headers

        headers, got = Headers(scope=scope), None
        why = conductor.helping.away_line() if conductor.away else "That computer can't be reached right now."
        for pipe in pipes:
            try:
                if pipe is None:
                    raise Away(why)
                got = await pipe.ask("http", LONG_S if scope["method"] != "GET" else 60.0, method=scope["method"], path=scope["path"],
                                     query=scope["query_string"].decode("latin-1"), body=_b64(body) if body else "", kind=headers.get("content-type") or "",
                                     span=headers.get("range") or "")
                if got["status"] != 404:
                    break
            except Away:
                got = got or {"status": 503, "headers": {"content-type": "application/json"}, "body": _b64(json.dumps({"detail": why}).encode())}
            except (KeyError, ValueError) as e:
                got = got or {"status": 404, "headers": {"content-type": "application/json"}, "body": _b64(json.dumps({"detail": str(e)}).encode())}
        if got is None or (missing and got["status"] == 503):
            got = {"status": 404, "headers": {"content-type": "application/json"}, "body": _b64(b'{"detail": "not found"}')}
        data = base64.b64decode(got.get("body") or "")
        out = [(k.encode(), v.encode()) for k, v in (got.get("headers") or {}).items()] + [(b"content-length", str(len(data)).encode())]
        await send({"type": "http.response.start", "status": got["status"], "headers": out})
        await send({"type": "http.response.body", "body": data})

    @staticmethod
    async def _answer(send, status: int, detail: str) -> None:
        data = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
        await send({"type": "http.response.body", "body": data})

    @staticmethod
    async def _body(receive) -> bytes:
        parts = []
        while True:
            event = await receive()
            if event["type"] != "http.request":
                return b"".join(parts)
            parts.append(event.get("body") or b"")
            if sum(map(len, parts)) > BODY_BYTES:
                raise _TooBig
            if not event.get("more_body"):
                return b"".join(parts)

    @staticmethod
    def _again(body: bytes, receive):
        """`receive` for the app, where the body has been read already."""
        given = False

        async def again() -> dict:
            nonlocal given
            if given:
                return await receive()
            given = True
            return {"type": "http.request", "body": body, "more_body": False}
        return again
