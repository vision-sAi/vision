"""A stand-in for `vision serve` for the iPhone app's UI tests: it plays out a scene on cue and records what
the app sends back, with no model behind it.

    .venv/bin/python ios/fake_server.py --port 8799

The UI tests drive it over plain HTTP (the test runner can make requests; the app under test can't see them):
  POST /_scene {"chats": [snapshot…], "history": {chat: [item…]}, "status": {rows, problems}, "voices": {voice, voices},
                "projects": [project…], "threads": {project: [thread…]}, "memory": {project: [line…]},
                "library": {project or "": [item…]}, "files": {path: text}, "thread_history": {thread: [{role, text}…]},
                "diffs": {thread: {commits, files: [{path, added, removed}…], patches: {path: text}}},
                "activity": {project: [event…]} (a project may carry scout, mood, leash, checkin; status "archived": a retired one),
                "protocol": n or null, "update": "what to run", "shell": bool, "voice_on": bool, "read_aloud": bool,
                "server_update": {state, detail, error} (hello's; POST /update begins one; None: can't be updated from an app),
                "voice_setup": {state, …} (GET/POST /voice/setup; None: a Vision from before it),
                "transcribe": bool, "heard": "the words POST /transcribe answers",
                "compact": bool (hello's "compact": a `compact` frame plays a compaction out, as the server shows one),
                "phone_actions": bool (hello's "phone_actions": the app says what it can do, and answers `phone_action` frames),
                "widgets": {threads, usage, next, board: {needs, working, done}, old: true (from before the board)} (what GET /widgets answers; None: a Vision from before it, 404),
                "sessions": [earlier conversation…] (GET /sessions), "sessions_down": seconds (it fails, after that long),
                "usage": [provider row…] (GET /usage), "usage_down": [provider…] (whose read fails), "accounts": {model tab: [account row…]} (vision/accounts.py listing), "scheduled": [task…] (GET /scheduled),
                "permissions": {allow, ask, deny, builtin, scouts, claude} (GET/POST /permissions),
                "vision_memory": {topic ("" = the core): {about, facts: [line…]}} (GET/POST /memory…),
                "name": "what the computer calls itself", "machine": "its machine id", "kind": "laptop", "desktop" or "server", "version": "0.9.31",
                "continue": bool (hello's "continue": POST /chats/continue and /chats/{id}/note answer),
                "conductor": {"chat": id, "needs": [item…], "working": […], "background": […], "done": […]} (hello's
                "conductor" and its frame; an item needs an id, and what a test looks at; None: a Vision from before it).
                One for several computers: "home": {machine, name, here, online} and "computers": [{machine, name, home, online,
                trouble, places}…] beside them (no "home": a Vision from before that, which each have their own), and an item's
                "machine", "computer" and "away". With a home that isn't "online" nothing about Conductor is answered (503),
                "updates": how much its jobs say in its chat, "all", "points" or "end" (none: a Vision from before they did),
                "joins": {machine, name, places, decisions, jobs, questions} (the computer POST /conductor/computers links next),
                "pairing": {url, local, name} (GET /pairing; some made-up addresses unless given),
                "agents": {"<chat>/<agent>": agent (task, steps, result, question: vision/crew.py agent_full)} (its chat's crew too),
                "worklogs": {"<chat>/<agent>": {"rows": [{role, text, tools}…], "older": "its computer's name"}} (GET …/session, as
                vision/worklog.py answers it; an agent without one: a Vision from before it, 405),
                "places": [{"name": …}] (GET /conductor/places),
                "refuse": {action: "why not"} (the next answer, dismiss, later, updates, cancel, merge, tell, stop, close, link or unlink: a
                409, once)}
                                                                     reset: what the next hello and /health carry
An agent's changes are in "diffs" under its key, as a thread's are under its id. What the app asks of Conductor lands in
/_frames as "_conductor_…" and "_agent_…" frames and moves the item as the real server would: a merge says "Merging" first,
and the `conductor` frame comes a moment after the answer, once a second at most. A question's title and line are the
server's (its job's title, or its own first words), whatever the test called it. A card is worked out each time the history
is read; one whose thing is on no list stays as the test gave it. One with `started` is the card of a job where it was
started: how it goes, then how it went.
Two of these on two ports stand for two paired computers (the app's light links, Continue on…). HTTP calls the
app makes that a test checks (push/register, chats/continue, chats/{id}/note) land in /_frames as "_http" frames.
  POST /_push  {frame}                                               send a frame to every connected app (a `conductor` one is the list from
                                                                     then on; of a `hello` the type is enough; a `note` with an
                                                                     `update` is a job's word, kept in the chat's history too: as
                                                                     `late` from a `start` pushed there until its `done`)
  POST /_merged {"agent": "<chat>/<agent>", "why": "…"}              end a merge the scene began with (an agent that is `merging`): refused, or done without a why
  POST /_history {"chat": id, "rows": [item…]}                       add rows to a chat's history, telling no app
  POST /_worklog {"agent": "<chat>/<agent>", "rows": [row…], "last": row}   its worker says and does more: rows added, or the last one as it is now
  POST /_off {"off": bool}                                           the computer is off (every connection is cut, nothing but these is
                                                                     answered), or back
  GET  /_frames                                                      every frame the app sent, oldest first
Everything else answers the way the app expects enough of for the screen to draw (history, uploads).
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import io
import time

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

app = FastAPI()
# What a chat is cut to in GET /health?rows=1 (vision/server.py chat_row).
ROW = ("type", "chat", "source", "title", "provider", "model", "model_id", "effort", "mode", "folder", "scheduled", "project",
       "pinned", "conductor", "busy", "waiting", "created", "updated")
PROTOCOL = 1  # the app's VisionClient.protocolVersion: a scene that says nothing fits the app
scene: dict = {"chats": [], "history": {}, "status": None, "agents": {}, "ended": {}, "refuse": {}, "late": {}}
frames: list[dict] = []
sockets: set[WebSocket] = set()


def not_found() -> JSONResponse:
    """What the real server answers for anything it doesn't have, whatever was missing."""
    return JSONResponse({"detail": "not found"}, status_code=404)


def _jpeg() -> bytes:
    """A small solid picture for any upload the app asks for."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (120, 90), (220, 140, 60)).save(out, "JPEG")
    return out.getvalue()


@app.post("/_scene")
async def set_scene(request: Request) -> dict:
    body = await request.json()
    scene["chats"] = body.get("chats", [])
    scene["history"] = body.get("history", {})
    scene["search_context_failure"] = body.get("search_context_failure", False)
    scene["history_limit"] = body.get("history_limit", False)
    scene["saved_search"] = body.get("saved_search", [])
    scene["search_delays"] = body.get("search_delays", {})
    scene["status"] = body.get("status")  # None: a Vision from before /health reported it
    scene["folders"] = body.get("folders", {})  # path ("" = where the picker starts) → that folder's listing
    scene["voices"] = body.get("voices")  # what /voice answers; None: a Vision from before the voice could be picked
    scene["projects"] = body.get("projects", [])
    # project id → its threads, oldest first; each filled out to the real server's shape
    scene["threads"] = {pid: [_thread(pid, t) for t in ts] for pid, ts in (body.get("threads") or {}).items()}
    scene["memory"] = body.get("memory") or {}  # project id → its memory lines ("- 2026-10-11: fact")
    scene["vision_memory"] = body.get("vision_memory") or {}  # Vision's own memory: topic ("" = core) → {about, facts}
    scene["library"] = body.get("library") or {}  # project id → its Library items
    scene["files"] = body.get("files") or {}  # a Library item's path → what is in it (GET /library/file)
    scene["activity"] = body.get("activity") or {}  # project id → its activity events, newest first
    scene["diffs"] = body.get("diffs") or {}  # thread id → {commits, files, patches: {path: text}}
    scene["thread_history"] = body.get("thread_history") or {}  # thread id → its conversation [{role, text}]
    scene["protocol"] = body.get("protocol", PROTOCOL)  # None: a Vision from before the number
    scene["update"] = body.get("update")  # what to run on the computer when a newer Vision is out
    scene["server_update"] = body.get("server_update")  # None: it can't be updated from an app
    scene["name"] = body.get("name", "")  # hello's "name": what the app lists this computer under
    scene["machine"] = body.get("machine", "")  # hello's "machine": its id, which notifications name
    scene["kind"] = body.get("kind", "")  # hello's "kind": "laptop", "desktop" or "server"
    scene["version"] = body.get("version", "")  # hello's "version": of its Vision
    scene["off"] = False  # POST /_off
    scene["continue"] = body.get("continue", False)  # hello's "continue": takes a chat from another computer
    scene["shell"] = body.get("shell", False)  # hello's "shell": the computer runs shell-mode commands
    scene["goal"] = body.get("goal", False)  # hello's "goal": a message `/goal …` keeps a chat working
    scene["voice_on"] = body.get("voice_on")  # hello's "voice_on" (None: a Vision from before the voice switch)
    scene["voice_warm"] = body.get("voice_warm")  # hello's "voice_warm": Keep voice loaded (None: a Vision from before it)
    scene["voice_mode"] = body.get("voice_mode", True)  # hello's "voice_mode": takes `voice_mode` frames
    scene["voice_setup"] = body.get("voice_setup")  # what GET /voice/setup answers (None: a Vision from before it)
    scene["read_aloud"] = body.get("read_aloud", False)  # hello's "read_aloud": /speak/pieces is there
    scene["transcribe"] = body.get("transcribe")  # hello's "transcribe" (None: a Vision from before it)
    scene["heard"] = body.get("heard", "")  # the words POST /transcribe answers
    scene["previews"] = body.get("previews")  # False: no GPU, so no words while talking
    scene["compact"] = body.get("compact", False)  # hello's "compact": the computer takes `compact` frames
    scene["phone_actions"] = body.get("phone_actions", False)
    scene["widgets"] = body.get("widgets")  # what GET /widgets answers; None: a Vision from before the widgets
    scene["sessions"] = body.get("sessions") or []  # GET /sessions's earlier conversations, newest first
    scene["sessions_down"] = body.get("sessions_down")  # GET /sessions fails, after this many seconds
    scene["usage"] = body.get("usage") or []  # GET /usage's provider rows
    scene["accounts"] = body.get("accounts") or {}  # {model tab: [account row…]}; none: a Vision from before accounts
    scene["usage_down"] = body.get("usage_down") or []  # providers whose GET /usage fails
    scene["scheduled"] = body.get("scheduled") or []  # GET /scheduled's tasks
    scene["permissions"] = body.get("permissions")  # GET /permissions' rules; None: a Vision from before them
    scene["agents"] = {key: _agent(key, a) for key, a in (body.get("agents") or {}).items()}  # before the list, which names them
    scene["worklogs"] = {key: _worklog(log) for key, log in (body.get("worklogs") or {}).items()}
    scene["ended"] = {}  # question id → how it ended, for the cards about it
    board = body.get("conductor")  # None: a Vision from before Conductor, or one with it turned off
    scene["home"] = (board or {}).get("home")  # before the items, which say whose they are with it; None: a Vision from before that
    scene["computers"] = (board or {}).get("computers") or []
    scene["joins"] = body.get("joins") or {}  # the computer the next POST /conductor/computers links
    scene["pairing"] = body.get("pairing") or {}  # GET /pairing
    scene["late"] = {}  # chat → what its jobs said since a reply there began
    scene["conductor"] = None if board is None else {"chat": board["chat"], "updates": board.get("updates"), **{
        part: [_item(board["chat"], i) for i in board.get(part) or []] for part in PARTS}}
    posting.update(at=0.0, last=None)
    for rows in scene["history"].values() if board else ():
        for row in rows:
            if row.get("cards"):
                row["cards"] = [_item(board["chat"], c) for c in row["cards"]]
    scene["places"] = body.get("places") or []  # GET /conductor/places
    scene["refuse"] = body.get("refuse") or {}  # what the next of these is refused with
    new_chat.update({"model": "opus", "effort": "high", "workdir": "", "mode": "auto"})
    frames.clear()
    return {"ok": True}


def _thread(pid: str, given: dict) -> dict:
    """A thread as the real server sends one (vision/projects.py), from the few fields a test names."""
    thread = {"id": "", "project": pid, "title": "", "objective": "", "state": "idle", "queued": False, "edits": True,
              "run_id": None, "provider": "claude", "model": "Opus", "effort": "high", "session_id": None,
              "workdir": "/home/me/code/vision", "folder": "~/code/vision", "branch": None, "worktree": None,
              "created": 0.0, "updated": 0.0, "activity": "", "tools": 0, "last_result": None, "question": None,
              "error": None, "note": None, "tokens_out": 0, "runs": [], "context": None}
    thread.update(given)
    return thread


PARTS = ("needs", "working", "background", "done")  # of Conductor's list, as the app shows them
ENDS = {"merged": "Merged", "stopped": "Closed", "done": "Done"}  # vision/conductor.py SETTLED: how a job ended
PASSING_ON = "Conductor is passing your answer on"  # its line on a job, from the answer until the agent has it


def _line(text: str, chars: int) -> str:
    """vision/conductor.py _line: on one line, cut at a word."""
    text = " ".join(text.split())
    return text if len(text) <= chars else text[:chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _item(chat: str, given: dict) -> dict:
    """An item of Conductor's list or a card under its reply, filled out from the few fields a test names. A job's chat
    and agent come from its id, and its kind from the id's first word."""
    kind, _, rest = given["id"].partition(":")
    owner, _, agent = rest.partition("/") if kind == "job" else (chat, "", "")
    if kind == "chat":
        owner = rest
    item = {"id": given["id"], "kind": "prompt" if kind == "scheduled" else kind, "place": "", "title": "", "state": "",
            "line": "", "chat": owner, "chat_title": "Conductor" if owner == chat else "", "agent": agent, "mine": owner == chat,
            "began": 0.0, "at": 0.0, "next": 0.0, "model": "Opus", "files": None, "text": "", "options": [], "later": False,
            "settled": "", "since": 0.0}
    if scene.get("home"):
        item.update(machine="", computer="", away=False)
    item.update(given)
    if item["kind"] == "question":
        about = scene["agents"].get(f"{chat}/{item['agent']}")
        item.update(title=about["title"] if about else _line(item["text"], 60), agent=about["id"] if about else "",
                    line=_line(item["text"], 160) if about else "Has a question for you")
    elif item["kind"] == "job" and item["state"] == "question":
        words = item["text"] or (scene["agents"].get(f"{owner}/{agent}") or {}).get("question", "")
        item.update(text=words, line=f"Asks: {_line(words, 160)}")
    if item["kind"] == "job" and item["state"] in ENDS and not item.get("started"):
        item["settled"] = ENDS[item["state"]]
    return item


def _agent(key: str, given: dict) -> dict:
    """An agent as vision/crew.py's agent_full answers with one."""
    agent = {"id": key.partition("/")[2], "title": "", "state": "working", "queued": False, "model": "Opus", "effort": "high",
             "task": "", "activity": "", "steps": [], "tools": 0, "tokens_in": 0, "tokens_out": 0, "created": 0.0, "began_at": 0.0,
             "worked_s": 0.0, "updated": 0.0, "retry_at": 0.0, "folder": "~/code/website", "branch": "", "merged": False,
             "merging": False, "to_merge": False, "summary": "", "error": "", "note": "", "question": "", "result": None}
    agent.update(given)
    return agent


def _threads(pid: str) -> list[dict]:
    return scene.setdefault("threads", {}).setdefault(pid, [])


def _counted(project: dict) -> dict:
    """A project with its threads counted by state, as the hello and `project` frames carry it."""
    counts = {s: 0 for s in ("working", "waiting_on_you", "ready_for_review", "landing", "idle", "resolved")}
    for t in (scene.get("threads") or {}).get(project["id"], []):
        counts[t["state"]] = counts.get(t["state"], 0) + 1
    return {**project, "threads": counts}


async def _send_all(frame: dict) -> None:
    for ws in list(sockets):
        try:
            await ws.send_json(frame)
        except Exception:  # noqa: BLE001
            sockets.discard(ws)


async def _compact(chat_id: str) -> None:
    """A `compact` frame: what vision/server.py Chat.compact sends, from start to done, with the note it leaves in
    the history and the context emptied."""
    chat = next((c for c in scene["chats"] if c.get("chat") == chat_id), None)
    if chat is None:
        return
    before = (chat.get("context") or {}).get("tokens", 0)
    await _send_all({"type": "start", "chat": chat_id, "text": "", "note": "Compacting the conversation"})
    await _send_all({"type": "status", "chat": chat_id, "tool": "", "label": "Summarising the conversation…"})
    await _send_all({"type": "chat", **chat, "busy": True})
    await asyncio.sleep(3)  # long enough for a test to see it under way
    scene["history"].setdefault(chat_id, []).append(
        {"role": "note", "text": f"Compacted the conversation ({before // 1000}k tokens) into a summary; Vision carries on from it in a fresh session.",
         "compacted": True, "summary": "", "duration_ms": 500})
    if chat.get("context"):
        chat["context"] = {**chat["context"], "tokens": 3900}
    await _send_all({"type": "done", "chat": chat_id, "text": "", "error": "", "busy": False, "compacted": True,
                     "session_id": None, "duration_ms": 500})
    await _send_all({"type": "chat", **chat, "busy": False})


async def _changed(thread: dict) -> None:
    """What the real server sends on every change to a thread: the thread (without runs) and its project's counts."""
    await _send_all({"type": "thread", "project": thread["project"],
                     "thread": {k: v for k, v in thread.items() if k not in ("runs", "context")}})
    project = next((p for p in scene.get("projects", []) if p["id"] == thread["project"]), None)
    if project is not None:
        await _send_all({"type": "project", "project": _counted(project)})


@app.post("/voice/power")
async def voice_power(request: Request) -> dict:
    body = await request.json()
    frames.append({"type": "_voice_power", **body})
    scene["voice_on"] = bool(body.get("on"))
    await _send_all({"type": "voice_power", "on": scene["voice_on"]})
    return {"on": scene["voice_on"]}


@app.post("/voice/warm")
async def voice_warm(request: Request) -> dict:
    body = await request.json()
    frames.append({"type": "_voice_warm", **body})
    scene["voice_warm"] = bool(body.get("on"))
    await _send_all({"type": "voice_warm", "on": scene["voice_warm"]})
    return {"on": scene["voice_warm"]}


@app.post("/update")
async def update_start() -> dict:
    """Begins it; the test moves it on with /_server_update."""
    frames.append({"type": "_update"})
    return await set_server_update(_Body({"state": "installing", "detail": "", "error": ""}))


@app.post("/_server_update")
async def set_server_update(request: Request) -> dict:
    """The update's state from now on, sent to the apps. `restart`: every app is cut off instead, and finds the
    new state, and no update waiting, when it reconnects."""
    body = await request.json()
    cut = body.pop("restart", False)
    scene["server_update"] = body
    if cut:
        scene["update"] = None
        for ws in list(sockets):
            await ws.close()
    else:
        await _send_all({"type": "server_update", **body})
    return body


@app.get("/voice/setup")
async def voice_setup() -> JSONResponse:
    return JSONResponse(scene["voice_setup"]) if scene.get("voice_setup") else not_found()


@app.post("/voice/setup")
async def voice_setup_start() -> dict:
    """Begins it; the test moves it on with /_voice_setup."""
    frames.append({"type": "_voice_setup_start"})
    return await set_voice_setup(_Body({"state": "installing", "step": "packages", "detail": "", "elapsed_s": 0, "fetched": 0}))


@app.post("/voice/setup/stop")
async def voice_setup_stop() -> dict:
    """Stopped, and offered again, as the real server answers."""
    frames.append({"type": "_voice_setup_stop"})
    scene["voice_setup"] = {"state": "offered", "hardware": "Apple Silicon", "download": "about 1 GB of packages", "warnings": []}
    await _send_all({"type": "voice_setup", "state": ""})
    return {"ok": True}


@app.post("/_voice_setup")
async def set_voice_setup(request: Request) -> dict:
    """The setup's state from now on, sent to the apps as the real server does. `restart`: no frame; every app is
    cut off instead, and finds the new state when it reconnects."""
    body = await request.json()
    cut = body.pop("restart", False)
    scene["voice_setup"] = body
    if cut:
        for ws in list(sockets):
            await ws.close()
    else:
        await _send_all({"type": "voice_setup", **body})
    return body


@app.post("/_history")
async def add_history(request: Request) -> dict:
    """Rows the machine gained while the app wasn't listening (a thread's preview): in /history, in no frame."""
    body = await request.json()
    rows = scene["history"].setdefault(body.get("chat", ""), [])
    for row in body.get("rows") or []:
        if row.get("cards") and scene.get("conductor"):
            row["cards"] = [_item(scene["conductor"]["chat"], c) for c in row["cards"]]
        rows.append(row)
    return {"rows": len(rows)}


def _said(cid: str, update: dict) -> dict:
    """A job's word (vision/posted.py), kept as the server keeps it: in the chat's last row when that is more of the same. The
    frame that says it."""
    update = {"agent": "", "chat": cid, "place": "", "title": "", "text": "", "at": round(time.time(), 1), "kind": "point", **update}
    late = scene["late"].get(cid)
    rows = scene["history"].setdefault(cid, []) if late is None else late
    before = (rows[-1].get("updates") or []) if rows else []
    words = [f"{u['place']}, {u['title']}: {u['text']}" for u in [*before, update]]
    rows[len(rows) - bool(before):] = [{"role": "note", "text": "\n".join(words[-5:]), "updates": [*before, update]}]
    return {"type": "note", "chat": cid, "text": words[-1], "update": update}


@app.post("/_push")
async def push(request: Request) -> dict:
    frame = await request.json()
    if frame.get("type") == "note" and frame.get("update"):
        frame = _said(frame["chat"], frame["update"])
    elif frame.get("type") == "start":
        scene["late"][frame.get("chat")] = []
    elif frame.get("type") == "done":
        scene["history"].setdefault(frame.get("chat"), []).extend(scene["late"].pop(frame.get("chat"), None) or [])
    if frame.get("type") == "hello":  # everything anew, as when this computer is linked to another's Conductor, or let go
        frame = _hello()
    if frame.get("cards") and scene.get("conductor"):
        frame["cards"] = [_item(scene["conductor"]["chat"], c) for c in frame["cards"]]
    if frame.get("type") == "conductor" and scene.get("conductor"):
        chat = scene["conductor"]["chat"] = frame.get("chat") or scene["conductor"]["chat"]  # another computer's, once linked to it
        scene.update({key: frame[key] for key in ("home", "computers") if key in frame})
        scene["conductor"].update({part: [_item(chat, i) for i in frame.get(part) or []] for part in PARTS})
        if "updates" in frame:
            scene["conductor"]["updates"] = frame["updates"]
        frame = posting["last"] = copy.deepcopy(_board())
    agent = scene["agents"].get(f"{frame.get('chat')}/{(frame.get('agent') or {}).get('id')}") if frame.get("type") == "crew" else None
    if agent is not None:  # one the scene has: that is how it stands from now on
        agent.update(frame["agent"])
        await _crew(frame["chat"], agent)
    else:
        await _send_all(frame)
    return {"sent": len(sockets)}


@app.post("/phone/result")
async def phone_result(request: Request) -> dict:
    frames.append({"type": "_phone_result", **await request.json()})
    return {"ok": True}


@app.get("/_frames")
async def get_frames() -> list[dict]:
    return frames


@app.get("/health")
async def health(rows: bool = False) -> dict:
    """What hello says and the status; `rows`: only what a list of computers and chats shows of it."""
    h = {**_hello(), "type": "health", "workdir": "/tmp"}
    if rows:
        h["chats"] = [{k: v for k, v in c.items() if k in ROW} for c in h["chats"]]
        h.pop("projects")
        if h.get("conductor"):
            h["conductor"] = {k: h["conductor"][k] for k in ("chat", "counts", "home", "computers") if k in h["conductor"]}
    if scene["status"] is not None:
        h["status"] = scene["status"]
    return h


@app.get("/chats")
async def chats() -> list[dict]:
    return scene["chats"]


@app.post("/push/register")
async def push_register(request: Request) -> dict:
    body = await request.json()
    frames.append({"type": "_http", "path": "push/register", "token": body.get("token", ""), "prefs": body.get("prefs")})
    return {"ok": True}


@app.post("/push/test")
async def push_test() -> dict:
    """As vision/server.py: one phone, reached."""
    frames.append({"type": "_http", "path": "push/test"})
    return {"devices": 1, "failed": []}


@app.post("/chats/continue")
async def continue_chat(request: Request) -> JSONResponse:
    """vision/server.py Hub.continue_chat over the scene: a new chat showing the rows sent."""
    if not scene.get("continue"):
        return not_found()
    body = await request.json()
    frames.append({"type": "_http", "path": "chats/continue", **body})
    new = {"type": "chat", "chat": f"c{len(scene['chats']) + 1:03d}", "title": body.get("title", ""),
           "model": "Opus 5.5", "effort": "high", "busy": False, "folder": body.get("workdir", ""),
           "created": 1_800_000_000, "updated": 1_800_000_100}
    scene["chats"].append(new)
    scene["history"][new["chat"]] = [{"role": r["role"], "text": r["text"]} for r in body.get("rows", [])]
    await _send_all(new)
    return JSONResponse(new)


@app.post("/chats/{cid}/note")
async def chat_note(cid: str, request: Request) -> dict:
    text = (await request.json()).get("text", "")
    frames.append({"type": "_http", "path": f"chats/{cid}/note", "text": text})
    scene["history"].setdefault(cid, []).append({"role": "note", "text": text})
    await _send_all({"type": "note", "chat": cid, "text": text})
    return {"ok": True}


@app.post("/chats/{cid}/pin")
async def chat_pin(cid: str, request: Request) -> dict:
    """Pin from a phone using another computer (vision/server.py's POST /chats/{id}/pin)."""
    on = bool((await request.json()).get("pinned", True))
    frames.append({"type": "_http", "path": f"chats/{cid}/pin", "pinned": on})
    for c in scene["chats"]:
        if c.get("chat") == cid:
            c["pinned"] = on
    return {"ok": True}


@app.post("/chats/{cid}/close")
async def chat_close(cid: str) -> dict:
    """Close from a phone using another computer: the chat leaves the list."""
    frames.append({"type": "_http", "path": f"chats/{cid}/close"})
    scene["chats"] = [c for c in scene["chats"] if c.get("chat") != cid]
    await _send_all({"type": "chat_closed", "chat": cid})
    return {"ok": True}


@app.get("/history")
async def history(chat: str = "", limit: int = 60) -> list[dict]:
    rows = [{**row, "cards": [_card(c) for c in row["cards"]]} if row.get("cards") else row for row in scene["history"].get(chat, [])]
    rows += [{**row, "late": True} for row in scene["late"].get(chat) or []]
    frames.append({"type": "_history_read", "chat": chat, "rows": len(rows)})
    return rows[-limit:] if scene.get("history_limit") else rows


@app.post("/search/context")
async def search_context(request: Request):
    from vision.chatsearch import row_ref
    body = await request.json()
    frames.append({"type": "_search_context", **body})
    saved = next((s for s in scene.get("saved_search", []) if s.get("id") == body.get("session_id")
                  and s.get("provider") == body.get("provider")), None)
    rows = saved.get("rows", []) if saved else scene["history"].get(body.get("chat"), [])
    index = next((i for i in range(len(rows) - 1, -1, -1) if row_ref(rows[i]) == body.get("ref")), None)
    if index is None or scene.get("search_context_failure"):
        return not_found()
    start = max(0, index - 20)
    return {"rows": rows[start:index + 21], "target": index - start, "start": start}


@app.get("/search")
async def search(q: str = "", limit: int = 30, model: str = "") -> list[dict]:
    """Search the scene using the same matching and relevance as the server."""
    from vision.chatsearch import match, row_ref
    from vision.server import snippet
    frames.append({"type": "_search", "q": q, "model": model})
    if delay := scene.get("search_delays", {}).get(q):
        await asyncio.sleep(float(delay))
    if len(q.strip()) < 2:
        return []

    def best(rows, title):
        found = None
        for row in reversed(rows):
            if row.get("role") not in ("user", "assistant", "note"):
                continue
            text = str(row.get("text") or "")
            result = match(text, q)
            if result and (found is None or result[0] > found[0]):
                found = (result[0], {"role": row.get("role", ""), "snippet": snippet(text, result[1]), "ref": row_ref(row)})
        result = match(title, q)
        if result and (found is None or result[0] > found[0]):
            found = (result[0], {"role": "title", "snippet": ""})
        return found

    hits = []
    for c in scene["chats"]:
        if model and c.get("model", "") != model:
            continue
        title = c.get("title", "")
        found = best(scene["history"].get(c["chat"], []), title)
        if found:
            hits.append((found[0], c.get("updated", 0), {"chat": c["chat"], "title": title,
                         "project": c.get("project", ""), "model": c.get("model", ""), **found[1]}))
    for saved in scene.get("saved_search", []):
        if model and saved.get("model", "") != model:
            continue
        title = saved.get("title", "")
        found = best(saved.get("rows", []), title)
        if found:
            hits.append((found[0], saved.get("updated", 0), {"chat": "", "title": title, "project": "",
                         "provider": saved["provider"], "session_id": saved["id"], "model": saved.get("model", ""), **found[1]}))
    hits.sort(key=lambda hit: (hit[0], hit[1]), reverse=True)
    return [hit[2] for hit in hits[:limit]]


@app.get("/providers")
async def providers() -> dict:
    return {"providers": [{"name": row["provider"], "label": row["label"], "source": "builtin",
                           "icon": "sparkles", "tint": "#6161ED", "enabled": True, "has_usage": True}
                          for row in {r["provider"]: r for r in scene.get("usage", [])}.values()]}


@app.get("/sessions")
async def sessions():
    if scene.get("sessions_down") is not None:
        await asyncio.sleep(float(scene["sessions_down"]))
        return JSONResponse({"detail": "timed out"}, status_code=504)
    return scene.get("sessions") or []


@app.get("/folders")
async def folders(path: str = "") -> JSONResponse:
    listing = (scene.get("folders") or {}).get(path)
    return JSONResponse(listing) if listing is not None else not_found()


MODELS = {"tabs": [{"tab": "Claude", "models": [{"id": "opus", "label": "Opus 5.5", "description": "Most capable"},
                                                {"id": "sonnet", "label": "Sonnet 5.5", "description": "Fast and capable"}]},
                   {"tab": "Codex", "models": [{"id": "gpt-5.5-codex", "label": "GPT-5.5 Codex", "description": "OpenAI's coding model"}]}],
          "efforts": [{"id": e, "label": e.capitalize(), "description": ""} for e in ("low", "medium", "high", "max")]}


def _account(rows: list[dict], wanted: str | None = None) -> dict | None:
    """The account of that id, else the default."""
    return next((a for a in rows if a["id"] == wanted), None) or next((a for a in rows if a.get("default")), None)


def _tabs(chat: str = "") -> list[dict]:
    """The model tabs, each with its provider's accounts when the scene has them, as tab_account in vision/server.py."""
    row = next((c for c in scene["chats"] if c.get("chat") == chat), {})
    out = []
    for tab in MODELS["tabs"]:
        rows, name = (scene.get("accounts") or {}).get(tab["tab"]), tab["tab"].lower()
        if rows is not None:
            mine = (row.get("account") or {}).get("id") if row.get("provider") == name else None
            tab = {**tab, "provider": name, "account": _account(rows, mine), "accounts": rows}
        out.append(tab)
    return out


def _accounts() -> dict:
    return {"providers": [{"provider": tab.lower(), "label": tab, "accounts": rows, "can_add": {"login": tab == "Claude", "key": True}}
                          for tab, rows in (scene.get("accounts") or {}).items()], "signing_in": [], "sign_in_pages": {}}


@app.get("/accounts")
async def get_accounts() -> JSONResponse:
    return JSONResponse(_accounts()) if scene.get("accounts") else not_found()


@app.post("/accounts/{what}")
async def change_accounts(what: str, request: Request) -> JSONResponse:
    """default and remove change the scene's rows; key takes any `sk-ant-api…` as Claude's and refuses the rest."""
    body = await request.json()
    frames.append({"type": f"_accounts_{what}", **body})
    tab = next((t for t in scene["accounts"] if t.lower() == body.get("provider")), "Claude")
    rows = scene["accounts"][tab]
    if what == "key":
        if not body["key"].startswith("sk-ant-api"):
            return JSONResponse({"detail": "Vision doesn't know whose key that is."}, status_code=400)
        rows.append({"id": f"k{len(rows)}", "kind": "key", "label": "…" + body["key"][-4:], "plan": "Pay per use", "default": False})
        await _send_all({"type": "accounts", "ok": True, "text": ""})
        return JSONResponse({"provider": "claude", "label": "Claude"})
    if what == "default":
        for a in rows:
            a["default"] = a["id"] == body["account"]
    elif what == "remove":
        scene["accounts"][tab] = [a for a in rows if a["id"] != body["account"]]
    await _send_all({"type": "accounts", "ok": True, "text": ""})
    return JSONResponse(_accounts())


async def _switch_account(msg: dict) -> None:
    """As vision/server.py: the chat on another of its provider's accounts, on every app."""
    chat = next((c for c in scene["chats"] if c["chat"] == msg.get("chat")), None)
    rows = next((r for t, r in (scene.get("accounts") or {}).items() if chat and t.lower() == chat.get("provider")), [])
    if chat is not None and rows:
        chat["account"] = _account(rows, msg.get("account"))
        await _send_all({"type": "chat", **chat})


@app.get("/models")
async def models(chat: str = "", model: str = "", effort: str = "") -> dict:
    """The model picker's list. As the real server does, asked about no chat and no pick it answers for the latest chat."""
    if not (chat or model or effort) and scene["chats"]:
        chat = scene["chats"][-1].get("chat")
    current = model or next((c.get("model_id") for c in scene["chats"] if c.get("chat") == chat), None) or "opus"
    return {**MODELS, "tabs": _tabs(chat), "current": current, "effort": effort or "high", **({} if chat else _new_chat())}


new_chat = {"model": "opus", "effort": "high", "workdir": "", "mode": "auto"}  # what POST /defaults saved


def _new_chat() -> dict:
    """Where a new chat starts and in which mode, as the real server's defaults_payload adds them."""
    folder = new_chat["workdir"] or "/tmp"
    return {"workdir": folder, "folder": folder, "mode": new_chat["mode"]}


@app.get("/defaults")
async def get_defaults() -> dict:
    return {**MODELS, "tabs": _tabs(), "current": new_chat["model"], "effort": new_chat["effort"], **_new_chat()}


@app.post("/defaults")
async def set_defaults(request: Request) -> dict:
    """{model?, effort?, workdir?, mode?}: each left alone when missing, as in vision/server.py."""
    body = await request.json()
    new_chat.update({k: body[k] for k in ("model", "effort", "workdir", "mode") if k in body})
    frames.append({"type": "_defaults", **body})
    return await get_defaults()


@app.get("/voice/rate")
async def voice_rate() -> JSONResponse:
    return JSONResponse({"rate": 1.0}) if scene.get("voices") else not_found()


@app.get("/voice")
async def voice() -> JSONResponse:
    return JSONResponse(scene["voices"]) if scene.get("voices") else not_found()


@app.get("/permissions")
async def permissions() -> JSONResponse:
    return JSONResponse(scene["permissions"]) if scene.get("permissions") else not_found()


@app.post("/permissions")
async def permissions_save(request: Request) -> JSONResponse:
    """The lists given replace the scene's, and scouts' defaults are set (or "default" taken off), unchecked."""
    if not scene.get("permissions"):
        return not_found()
    body = await request.json()
    held = scene["permissions"]
    for kind in ("allow", "ask", "deny"):
        if isinstance(body.get(kind), list):
            held[kind] = list(body[kind])
    for row in held.get("scouts") or []:
        if row.get("action") in (body.get("scouts") or {}):
            choice = body["scouts"][row["action"]]
            row["rule"] = "" if choice == "default" else choice
    return JSONResponse(held)


def _silence(seconds: float) -> bytes:
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(bytes(2 * int(24000 * seconds)))
    return out.getvalue()


@app.get("/voice/sample")
async def voice_sample(voice: str = "") -> Response:
    """Three seconds of silence as that voice's sample; /voice then says which was asked for last ("sampled")."""
    if not scene.get("voices"):
        return not_found()
    scene["voices"]["sampled"] = voice
    return Response(_silence(3), media_type="audio/wav")


@app.get("/widgets")
async def widgets() -> JSONResponse:
    """The Home Screen widgets' answer, filled out from the scene's `widgets`; 404 as a Vision from before them."""

    given = scene.get("widgets")
    if given is None:
        return not_found()
    frames.append({"type": "_widgets"})
    threads = {"working": 0, "needsYou": 0, "ready": 0, "rows": [], "projects": 0, **(given.get("threads") or {})}
    board = {"needs": [], "working": [], "done": [], **(given.get("board") or {})}
    board = {"needs_count": len(board["needs"]), "working_count": len(board["working"]), **{
        part: [{"id": item.get("chat", "c1"), "title": "", "place": "", "text": "", "chat": "c1", "since": 0, "at": 0, "state": state, **item}
               for item in board[part]] for part, state in (("needs", "waiting_on_you"), ("working", "working"), ("done", "done"))}}
    upcoming = given.get("upcoming") or ([given["next"]] if given.get("next") else [])
    return JSONResponse({"name": "fake", "at": time.time(), "usage_at": time.time(), "usage": given.get("usage") or [],
                         "next": given.get("next"), "upcoming": upcoming, "threads": threads,
                         "chats": given.get("chats") or [], "computer": given.get("computer"), "scouts": given.get("scouts") or [],
                         "board": None if given.get("old") else board, "machine": scene.get("machine") or "fake"})


@app.post("/chats/{cid}/{what}")
async def press(cid: str, what: str, request: Request) -> JSONResponse:
    """A widget's or the card's button (answer, stop); recorded as `_http`. An answer is over with its asking, as in the real one."""
    if what not in ("answer", "stop"):
        return not_found()
    body = await request.json()
    frames.append({"type": "_http", "path": f"chats/{cid}/{what}", **body})
    board = (scene.get("widgets") or {}).get("board") or {}
    board["needs"] = [i for i in board.get("needs") or [] if i.get("chat") != cid]
    return JSONResponse({"ok": True})


@app.post("/speak/pieces")
async def speak_pieces(request: Request) -> dict:
    """A reply cut at its sentences, as the real one (tts.read_aloud_pieces) roughly does; recorded as `_speak_pieces`."""
    import re

    text = (await request.json()).get("text") or ""
    frames.append({"type": "_speak_pieces", "text": text})
    return {"pieces": [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]}


@app.post("/speak")
async def speak(request: Request) -> Response:
    """Three seconds of silence per piece, recorded as `_speak`; with the scene's voice off, the real server's 503."""
    body = await request.json()
    frames.append({"type": "_speak", **body})
    if scene.get("voice_on") is False:
        return JSONResponse({"detail": "the voice is off on this computer"}, status_code=503)
    return Response(_silence(3), media_type="audio/wav")


@app.post("/transcribe")
async def transcribe(request: Request) -> JSONResponse:
    """The scene's `heard`, recorded as `_transcribe` with the recording's size; the real server's 503 with the
    voice off or no Whisper installed. A preview hears one word of it for each half second of sound, or gets the
    409 of a computer without a GPU (`"previews": false`)."""
    preview = request.query_params.get("preview") == "1"
    upload = (await request.form()).get("file")
    data = await upload.read() if upload is not None and not isinstance(upload, str) else b""
    frames.append({"type": "_transcribe", "bytes": len(data), "wav": data[:4] == b"RIFF", "preview": preview})
    if not data:
        return JSONResponse({"detail": "empty audio"}, status_code=400)
    if scene.get("voice_on") is False:
        return JSONResponse({"detail": "The voice is off on the computer."}, status_code=503)
    if scene.get("transcribe") is False:
        return JSONResponse({"detail": "Speech recognition isn't installed on the computer."}, status_code=503)
    if preview and scene.get("previews") is False:
        return JSONResponse({"detail": "live preview needs Whisper on the GPU"}, status_code=409)
    heard = scene.get("heard", "")
    if preview:
        heard = " ".join(heard.split()[:(len(data) - 44) // 16000])
    return JSONResponse({"text": heard})


@app.post("/voice")
async def set_voice(request: Request) -> JSONResponse:
    if not scene.get("voices"):
        return not_found()
    scene["voices"]["voice"] = (await request.json()).get("voice")
    return JSONResponse(scene["voices"])


@app.get("/uploads/{name}")
async def upload(name: str) -> Response:
    return Response(_jpeg(), media_type="image/jpeg")


@app.post("/upload")
async def upload_new(request: Request) -> dict:
    """Keeps nothing: records the name and size, and answers a path the way the real server names one."""
    file = (await request.form())["file"]
    frames.append({"type": "_upload", "name": file.filename, "bytes": len(await file.read())})
    return {"path": f"/uploads/20261210-101010-abc{len(frames):03d}-{file.filename}"}


@app.get("/image")
async def reply_image(path: str) -> Response:
    return Response(_jpeg(), media_type="image/jpeg")


@app.get("/usage")
async def usage(provider: str = "all", chat: str = "", account: str = ""):
    """The scene's `usage` rows (vision/usage.py usage_data's shape), recorded as `_usage`."""
    frames.append({"type": "_usage", "provider": provider, "chat": chat, "account": account})
    if provider in (scene.get("usage_down") or []):
        return JSONResponse({"detail": "timed out"}, status_code=504)
    rows = scene.get("usage") or []
    if account:  # rows that name an account answer for it alone
        rows = [r for r in rows if (r.get("account") or {}).get("id", account) == account]
    return {"providers": rows if provider == "all" else [r for r in rows if r.get("provider") == provider], "at": time.time()}


@app.post("/usage/reset")
async def usage_reset(request: Request) -> dict:
    """Spends nothing: recorded as `_usage_reset`, it answers as a reset that worked, with the provider's row as it was."""
    body = await request.json()
    frames.append({"type": "_usage_reset", **body})
    row = next((r for r in scene.get("usage") or [] if r.get("provider") == body.get("provider")), {})
    return {"ok": True, "outcome": "reset", "message": "Reset used.", "provider": row}


def _scheduled() -> list[dict]:
    return scene.setdefault("scheduled", [])


@app.get("/scheduled")
async def scheduled_list() -> list[dict]:
    return _scheduled()


@app.post("/scheduled")
async def scheduled_save(request: Request) -> dict:
    """Add a task or change one (`id` set), roughly as vision/scheduled.py's clean() fills one out; sends `scheduled`."""
    import secrets

    body = await request.json()
    frames.append({"type": "_scheduled_save", **body})
    old = next((t for t in _scheduled() if t["id"] == body.get("id")), None)
    task = {"title": str(body.get("prompt") or "")[:60], "kind": "task", "chat": "", "repeat": "once", "time": "09:00",
            "enabled": True, "last_run": 0.0, "last_chat": "", **(old or {}), **body}
    task.setdefault("id", secrets.token_hex(4))
    task["next_run"] = time.time() + 3600 if task["enabled"] else None
    if old is None:
        _scheduled().append(task)
    else:
        _scheduled()[_scheduled().index(old)] = task
    await _send_all({"type": "scheduled"})
    return task


@app.delete("/scheduled/{tid}")
async def scheduled_delete(tid: str) -> JSONResponse:
    before = len(_scheduled())
    if refused := _refusal("cancel"):
        return refused
    scene["scheduled"] = [t for t in _scheduled() if t["id"] != tid]
    listed = _take(f"scheduled:{tid}")
    if len(scene["scheduled"]) == before and listed is None:
        return not_found()
    frames.append({"type": "_scheduled_delete", "id": tid})
    await _send_all({"type": "scheduled"})
    if listed is not None:
        _touch()
    return JSONResponse({"ok": True})


@app.post("/scheduled/{tid}/run")
async def scheduled_run(tid: str) -> JSONResponse:
    """Recorded as `_scheduled_run`; opens no chat."""
    listed = any(i["id"] == f"scheduled:{tid}" for i in (scene.get("conductor") or {}).get("background", []))
    if not listed and not any(t["id"] == tid for t in _scheduled()):
        return not_found()
    frames.append({"type": "_scheduled_run", "id": tid})
    return JSONResponse({})


@app.post("/scheduled/{tid}/{what}")
async def move_scheduled(tid: str, what: str, request: Request) -> JSONResponse:
    """Next Up's buttons (later, done); recorded as `_http`."""
    frames.append({"type": "_http", "path": f"scheduled/{tid}/{what}", **(await request.json())})
    return JSONResponse({"id": tid})


def _live() -> list[dict]:
    """The projects that aren't retired."""
    return [p for p in scene.get("projects", []) if p.get("status") != "archived"]


@app.get("/projects")
async def projects_list(all: bool = False) -> list[dict]:  # noqa: A002  (the query parameter's name)
    return [_counted(p) for p in (scene.get("projects", []) if all else _live())]


@app.post("/projects")
async def projects_save(request: Request) -> dict:
    """A new project as the real server makes one, or an edit (`id`: the keys given change, settings merged);
    the app opens a new one's chat next."""
    body = await request.json()
    frames.append({"type": "_post_projects", **body})
    if body.get("id"):
        project = _project(body["id"])
        if project is None:
            return not_found()
        project.update({k: v for k, v in body.items() if k in ("goal", "title", "instructions")})
        if body.get("scout"):
            project["scout"] = {**(project.get("scout") or {}), **body["scout"]}
        settings = dict(body.get("settings") or {})
        project["settings"] = {**(project.get("settings") or {}), **settings}
        if "leash" in settings:
            project["leash"] = settings["leash"]
        await _send_all({"type": "project", "project": _counted(project)})
        return _counted(project)
    project = {"id": f"p{len(scene.setdefault('projects', [])) + 1}", "title": body.get("title") or body.get("goal", "")[:60],
               "goal": body.get("goal", ""), "instructions": body.get("instructions", ""), "chat": "", "status": "active",
               "workdirs": [body["workdir"]] if body.get("workdir") else [], "folder": body.get("workdir", ""), "updated": 0,
               "scout": {"name": "Pip", "hue": 205, "trait": "antenna", **(body.get("scout") or {})}, "mood": "asleep",
               "leash": (body.get("settings") or {}).get("leash", "checkins")}
    scene["projects"].insert(0, project)
    return project


@app.post("/scouts/draft")
async def scouts_draft(request: Request) -> dict:
    """What one sentence would make, read as the real server reads it (projects.parse_brief)."""
    from vision.projects import brief_words, parse_brief

    brief = parse_brief((await request.json()).get("text", ""))
    taken = {(p.get("scout") or {}).get("name") for p in scene.get("projects", [])}
    name = next(n for n in ("Atlas", "Pip", "Wren", "Fern", "Moss") if n not in taken)
    return {**brief, "words": brief_words(brief), "scout": {"name": name, "hue": 340, "trait": "ears"}}


@app.post("/scouts")
async def scouts_new(request: Request) -> JSONResponse:
    """A new scout from one sentence: a project made from the draft, with a schedule (recorded as `_checkins`) only
    when the words name one. Nothing runs it in the fake; the app opens its chat next."""
    body = await request.json()
    frames.append({"type": "_post_scouts", **body})
    draft = await scouts_draft(_Body(body))
    if not draft["goal"]:
        return JSONResponse({"detail": "say what it should do"}, status_code=400)
    look = {**draft["scout"], **{k: v for k, v in (body.get("scout") or {}).items() if v not in (None, "")}}
    project = await projects_save(_Body({"goal": draft["goal"], "scout": look,
                                         **{k: body[k] for k in ("title", "workdir", "settings") if body.get(k)}}))
    if draft["reports"]["repeat"] != "off":
        await checkins_set(project["id"], _Body(draft["reports"]))
    return JSONResponse(project)


class _Body:
    """A request whose JSON is `body` (one handler calling another)."""

    def __init__(self, body: dict):
        self.body = body

    async def json(self) -> dict:
        return self.body


@app.get("/needs")
async def needs() -> list[dict]:
    """Every live scout's finished work to review, as the real server gathers it."""
    out = []
    for p in _live():
        scout = p.get("scout") or {}
        who = {"project": p["id"], "task": p.get("title", ""), "name": scout.get("name") or p.get("title", ""),
               "hue": scout.get("hue", 205), "trait": scout.get("trait", "antenna")}
        out += [{**who, "kind": "review", "id": t["id"], "title": t["title"], "text": (t.get("last_result") or {}).get("summary", ""),
                 "can_apply": bool(t.get("branch")), "at": t.get("updated", 0)}
                for t in _threads(p["id"]) if t["state"] == "ready_for_review"]
    return sorted(out, key=lambda n: -n["at"])


@app.post("/projects/{pid}/checkin")
async def checkin_now(pid: str) -> JSONResponse:
    project = _project(pid)
    if project is None:
        return not_found()
    frames.append({"type": "_checkin", "project": pid})
    return JSONResponse({"chat": project.get("chat") or ""})


@app.post("/projects/{pid}/checkins")
async def checkins_set(pid: str, request: Request) -> JSONResponse:
    body = await request.json()
    project = _project(pid)
    if project is None:
        return not_found()
    frames.append({"type": "_checkins", "project": pid, **body})
    checkin = project.setdefault("checkin", {"schedule": None, "last": None, "running": None})
    checkin["schedule"] = None if body.get("repeat") == "off" else {"id": "k1", "enabled": True, "next_run": None, **body}
    await _send_all({"type": "project", "project": _counted(project)})
    return JSONResponse(_counted(project))


@app.get("/projects/{pid}/activity")
async def activity(pid: str) -> dict:
    return {"events": (scene.get("activity") or {}).get(pid, [])}


@app.delete("/projects/{pid}")
async def projects_archive(pid: str) -> JSONResponse:
    """Retires it: gone from the list, and among `all` until it is brought back or deleted."""
    project = next((p for p in _live() if p["id"] == pid), None)
    if project is None:
        return not_found()
    project["status"] = "archived"
    frames.append({"type": "_delete_project", "project": pid})
    return JSONResponse(_counted(project))


@app.get("/projects/{pid}/threads")
async def threads_list(pid: str) -> list[dict]:
    return _threads(pid)


@app.get("/projects/{pid}/threads/{tid}")
async def threads_one(pid: str, tid: str) -> JSONResponse:
    thread = next((t for t in _threads(pid) if t["id"] == tid), None)
    return JSONResponse(thread) if thread else not_found()


@app.post("/projects/{pid}/threads")
async def threads_start(pid: str, request: Request) -> dict:
    """A new thread, working straight away (nothing runs it in the fake)."""
    body = await request.json()
    frames.append({"type": "_post_thread", "project": pid, **body})
    threads = _threads(pid)
    objective = body.get("objective", "")
    thread = _thread(pid, {"id": f"t{len(threads) + 1}", "title": body.get("title") or objective[:60], "objective": objective,
                           "state": "working", "edits": body.get("edits", True), "activity": "starting",
                           "created": 1.0, "updated": 1.0})
    threads.append(thread)
    await _changed(thread)
    return thread


@app.get("/projects/{pid}/threads/{tid}/history")
async def threads_history(pid: str, tid: str) -> dict:
    return {"messages": (scene.get("thread_history") or {}).get(tid, [])}


@app.get("/projects/{pid}/threads/{tid}/diff")
async def threads_diff(pid: str, tid: str, path: str = "") -> JSONResponse:
    """What landing a thread would bring in: the scene's `diffs` {thread: {commits, files, patches: {path: text}}}."""
    diff = (scene.get("diffs") or {}).get(tid)
    if diff is None:
        return JSONResponse({"detail": "it has no branch of its own"}, status_code=409)
    out = {"base": "main", "commits": diff.get("commits", 1), "files": diff.get("files", []), "more": 0}
    if path:
        out["patch"], out["cut"] = (diff.get("patches") or {}).get(path, ""), False
    return JSONResponse(out)


@app.post("/projects/{pid}/threads/{tid}/{action}")
async def threads_act(pid: str, tid: str, action: str, request: Request) -> JSONResponse:
    """tell (and message, the phone's own), stop, resolve and land, as the real server answers them: the thread
    as it is now, or a 409 saying why not."""
    thread = next((t for t in _threads(pid) if t["id"] == tid), None)
    if thread is None:
        return not_found()
    if action not in ("tell", "message", "stop", "resolve", "land"):
        return not_found()
    body = await request.json()
    frames.append({"type": f"_thread_{action}", "project": pid, "thread": tid, **body})
    if action in ("tell", "message") and thread["state"] == "resolved":
        # A closed thread stays closed, as on the machine: a new thread carries it on, and is what comes back.
        threads = _threads(pid)
        follow = _thread(pid, {"id": f"t{len(threads) + 1}", "title": thread["title"], "objective": body.get("text", ""),
                               "state": "working", "edits": thread["edits"], "activity": "reading your message",
                               "follows": tid, "created": 2.0, "updated": 2.0})
        threads.append(follow)
        thread["followed_by"] = follow["id"]
        await _changed(thread)
        await _changed(follow)
        return JSONResponse(follow)
    if action in ("tell", "message"):
        thread.update(state="working", queued=False, question=None, activity="reading your message")
    elif action == "stop":
        if thread["state"] != "working":
            return JSONResponse({"detail": "That thread isn't working."}, status_code=409)
        thread.update(state="idle", queued=False, activity="", note="Stopped from the phone.")
    elif action == "land":
        if not thread.get("branch") or thread["state"] not in ("ready_for_review", "idle"):
            return JSONResponse({"detail": "it has no finished branch to land"}, status_code=409)
        thread.update(state="resolved", activity="", note=f"landed {thread['branch']}")
    else:
        thread.update(state="resolved", queued=False, activity="")
    await _changed(thread)
    return JSONResponse(thread)


# Conductor (vision/conductor.py): its list, its questions, and the agents its jobs are.

def _board() -> dict | None:
    """What hello, GET /conductor and the `conductor` frame carry."""
    board = scene.get("conductor")
    if board is None:
        return None
    return {"type": "conductor", **({"home": scene["home"], "computers": scene["computers"]} if scene.get("home") else {}),
            "chat": board["chat"], **({"updates": board["updates"]} if board.get("updates") else {}), **{part: board[part] for part in PARTS},
            "counts": {"needs": sum(not i["later"] for i in board["needs"]), "working": len(board["working"])}}


posting: dict = {"at": 0.0, "last": None, "due": False}  # the `conductor` frame: when the last one went out, what it said, one is due
running: set[asyncio.Task] = set()


def _touch() -> None:
    """Something on Conductor's list changed. As vision/conductor.py's touch, the frame goes out a moment later and at most
    once a second: it comes after the answer to the request that changed it, not before."""
    if not posting["due"]:
        posting["due"] = True
        task = asyncio.ensure_future(_post())
        running.add(task)
        task.add_done_callback(running.discard)


async def _post() -> None:
    await asyncio.sleep(max(0.1, posting["at"] + 1.0 - time.monotonic()))
    posting["due"] = False
    posting["at"] = time.monotonic()
    board = _board()
    if board is not None and board != posting["last"]:
        posting["last"] = copy.deepcopy(board)
        await _send_all(board)


def _find(iid: str) -> tuple[str, dict] | tuple[None, None]:
    """The part of the list an item is in, and the item."""
    board = scene.get("conductor") or {}
    return next(((part, item) for part in PARTS for item in board.get(part) or [] if item["id"] == iid), (None, None))


def _take(iid: str, part: str = "") -> dict | None:
    """The item, out of whichever part of the list it is in (or only out of `part`)."""
    where, item = _find(iid)
    if item is None or (part and where != part):
        return None
    scene["conductor"][where].remove(item)
    return item


def _put(part: str, item: dict) -> None:
    """Into a part of the list, in the server's order: what needs the user oldest first and what waits for later last, the
    newest first of what is done."""
    rows = scene["conductor"][part]
    rows.insert(0, item) if part == "done" else rows.append(item)
    if part == "needs":
        rows.sort(key=lambda i: (i["later"], i["at"]))


def _card(card: dict) -> dict:
    """A card as the history has it when it is read (vision/conductor.py _settle_card): how the thing stands now, or how it
    ended."""
    if card["id"] in scene["ended"]:
        return {**card, "settled": scene["ended"][card["id"]]}
    part, now = _find(card["id"])
    if now is None or card.get("settled", "") not in ("", "Merging"):
        return card
    if card.get("started"):
        how = {"question": "Came back with a question", "failed": "Couldn't finish", "stopped": "Stopped"}.get(now["state"], "Finished")
        minutes = max(1, round((now["at"] - card["started"]) / 60))
        over = "" if part == "working" else f"{how} after {minutes} minute{'s' if minutes > 1 else ''}"
        return {**card, **now, "started": card["started"], "settled": over}
    if part == "working" and card["kind"] == "job":
        if now["line"] == "Merging":
            return {**card, **now, "settled": "Merging"}
        if now["line"] == PASSING_ON:
            return {**card, **now, "settled": "Answered"}
        asks = (scene["agents"].get(card["id"].partition(":")[2]) or {}).get("question")  # Conductor is looking at that first
        return {**card, "settled": "" if asks else "Went back to work"}
    return {**card, **now}


async def _crew(cid: str, agent: dict) -> None:
    """An agent's own frame, which goes out at once."""
    await _send_all({"type": "crew", "chat": cid, "agent": {k: v for k, v in agent.items() if k not in ("folder", "result")}})


def _move(key: str, part: str, **change) -> None:
    """The agent's item to a part of the list, as it stands there now."""
    if scene.get("conductor") is None:
        return
    agent = scene["agents"][key]
    old = _take(f"job:{key}") or {"title": agent["title"]}
    _put(part, _item(scene["conductor"]["chat"], {
        **old, "id": f"job:{key}", "agent": agent["id"], "text": "", "options": [], "later": False, "settled": "", **change, "at": time.time()}))
    _touch()


def _refusal(action: str) -> JSONResponse | None:
    why = (scene.get("refuse") or {}).pop(action, None)
    return JSONResponse({"detail": why}, status_code=409) if why else None


def _away() -> str:
    """Why nothing can be asked of Conductor: it lives on another computer, which can't be reached. "" while it can."""
    home = scene.get("home") or {}
    return f"{home['name']} can't be reached right now, and Conductor is there." if scene.get("conductor") and not home.get("online", True) else ""


@app.post("/_off")
async def set_off(request: Request) -> dict:
    scene["off"] = bool((await request.json()).get("off"))
    if scene["off"]:
        for websocket in list(sockets):
            await websocket.close(code=1012)
    return {"ok": True}


@app.middleware("http")
async def switched_off(request: Request, call_next):
    if scene.get("off") and not request.url.path.startswith("/_"):
        return JSONResponse({"detail": "off"}, status_code=502)  # as from the proxy in front of it
    return await call_next(request)


@app.middleware("http")
async def passed_on(request: Request, call_next):
    """A computer that only shows the Conductor of another passes on what is asked about it, and says so when it can't. It can
    still let go of that one by itself."""
    path = request.url.path
    if why := _away():
        chat = scene["conductor"]["chat"]
        about = path == "/conductor" or path.startswith(("/conductor/", f"/chats/{chat}/")) or (
            path == "/history" and request.query_params.get("chat") == chat)
        if about and (request.method, path) != ("DELETE", f"/conductor/computers/{scene['machine']}"):
            return JSONResponse({"detail": why}, status_code=503)
    return await call_next(request)


@app.get("/pairing")
async def pairing() -> dict:
    """The pairing code's addresses. The ones a test reaches it at are this computer's own, which no other could use."""
    name = scene.get("name") or "computer"
    return {"url": f"https://{name.lower().replace(' ', '-')}.example", "local": "http://192.0.2.7:8787", "name": name, "port": 8787, **(scene.get("pairing") or {})}


@app.get("/conductor/computers")
async def conductor_computers() -> JSONResponse:
    return JSONResponse({"home": scene["home"], "computers": scene["computers"]}) if scene.get("home") else not_found()


@app.post("/conductor/computers")
async def conductor_link(request: Request) -> JSONResponse:
    """Another computer, which the scene calls "joins", under the name the app gives it."""
    body = await request.json()
    frames.append({"type": "_conductor_link", **body})
    if not scene.get("home"):
        return not_found()
    await asyncio.sleep(HOLD)
    if refused := _refusal("link"):
        return refused
    added = {"machine": "m-other", "name": "", "places": 0, "decisions": 0, "jobs": 0, "questions": 0, **scene["joins"]}
    added["name"] = body.get("name") or added["name"]
    here = {k: scene["home"][k] for k in ("machine", "name")}
    scene["computers"] = [*(scene["computers"] or [{**here, "home": True, "online": True, "trouble": "", "places": len(scene["places"])}]),
                          {"machine": added["machine"], "name": added["name"], "home": False, "online": True, "trouble": "", "places": added["places"]}]
    _touch()
    return JSONResponse({"computers": scene["computers"], "added": added})


@app.delete("/conductor/computers/{machine}")
async def conductor_unlink(machine: str) -> JSONResponse:
    frames.append({"type": "_conductor_unlink", "machine": machine})
    if refused := _refusal("unlink"):
        return refused
    left = [c for c in scene["computers"] if c["machine"] != machine]
    if len(left) == len(scene["computers"]):
        return not_found()
    scene["computers"] = left if len(left) > 1 else []
    if machine == scene["machine"] and not scene["home"].get("here"):  # let go by itself: its own again
        scene["home"] = {"machine": machine, "name": scene["name"], "here": True, "online": True}
        scene["computers"] = []
    if not scene["computers"]:  # the only one again: nothing says whose it is
        for item in (item for part in PARTS for item in scene["conductor"][part]):
            item.update(machine="", computer="", away=False)
    _touch()
    return JSONResponse({"computers": scene["computers"]})


@app.get("/conductor")
async def conductor() -> JSONResponse:
    board = _board()
    return not_found() if board is None else JSONResponse(board)


@app.get("/conductor/places")
async def conductor_places() -> list[dict]:
    return scene.get("places") or []


@app.post("/conductor/questions/{qid}/{action}")
async def conductor_question(qid: str, action: str, request: Request) -> JSONResponse:
    """answer and dismiss. A job it was about goes back among those at work: Conductor has the answer to pass on to it."""
    text = str((await request.json()).get("text") or "")
    frames.append({"type": f"_conductor_{action}", "id": qid, "text": text})
    if refused := _refusal(action):
        return refused
    iid = f"question:{qid}"
    if (ended := scene["ended"].get(iid)) is not None:
        return JSONResponse({"detail": f"That question is already settled: {ended.removeprefix('Answered: ')}."}, status_code=409)
    asked = _take(iid)
    if asked is None:
        return not_found()
    scene["ended"][iid] = f"Answered: {_line(text, 80)}" if action == "answer" else "Put aside"
    key = f"{asked['chat']}/{asked['agent']}"
    if action == "answer" and key in scene["agents"]:
        _move(key, "working", state="working", place=asked["place"], line=PASSING_ON, began=time.time())
    _touch()
    return JSONResponse({"ok": True})


@app.post("/conductor/updates")
async def conductor_updates(request: Request) -> JSONResponse:
    body = await request.json()
    frames.append({"type": "_conductor_updates", **body})
    if refused := _refusal("updates"):
        return refused
    scene["conductor"]["updates"] = body["level"]
    _touch()
    return JSONResponse({"level": body["level"]})


@app.post("/conductor/later")
async def conductor_later(request: Request) -> JSONResponse:
    body = await request.json()
    frames.append({"type": "_conductor_later", **body})
    if refused := _refusal("later"):
        return refused
    item = _take(body["id"], "needs")
    if item is None:
        return not_found()
    item["later"] = bool(body.get("on", True))
    _put("needs", item)
    _touch()
    return JSONResponse({"id": item["id"], "later": item["later"]})


@app.delete("/watches/{wid}")
async def watch_delete(wid: str) -> JSONResponse:
    frames.append({"type": "_watch_delete", "id": wid})
    if refused := _refusal("cancel"):
        return refused
    if _take(f"watch:{wid}") is None:
        return not_found()
    await _send_all({"type": "watches"})
    _touch()
    return JSONResponse({"ok": True})


@app.get("/chats/{cid}/agents/{aid}")
async def agent_one(cid: str, aid: str) -> JSONResponse:
    agent = scene.get("agents", {}).get(f"{cid}/{aid}")
    return not_found() if agent is None else JSONResponse(agent)


def _worklog(log: dict) -> dict:
    """A scene's session, its rows numbered and each changed once."""
    return {"session": "s1", "older": "", **log, "rows": [_work_row(n, n + 1, row) for n, row in enumerate(log.get("rows") or [])]}


def _work_row(n: int, rev: int, row: dict) -> dict:
    calls = [{"type": "tool", "id": f"w{n}-{i}", "name": "Bash", "detail": "", "done": True, "is_error": False, "output": "", "at": 0, **call}
             for i, call in enumerate(row.get("tools") or [])]
    return {"role": "assistant", "text": "", "at": 0, **row, "n": n, "rev": rev, "tools": calls}


@app.post("/_worklog")
async def more_work(request: Request) -> dict:
    body = await request.json()
    rows = scene["worklogs"][body["agent"]]["rows"]
    rev = max((r["rev"] for r in rows), default=0) + 1
    if last := body.get("last"):
        rows[-1] = _work_row(len(rows) - 1, rev, last)
    for row in body.get("rows") or []:
        rows.append(_work_row(len(rows), rev, row))
    return {"ok": True}


@app.get("/chats/{cid}/agents/{aid}/session")
async def agent_session(cid: str, aid: str, limit: int = 30, since: int | None = None, before: int | None = None) -> JSONResponse:
    log = scene.get("worklogs", {}).get(f"{cid}/{aid}")
    if log is None:
        return JSONResponse({"detail": "Method Not Allowed"}, status_code=405)  # what a path that only takes a POST answers
    rows = log["rows"]
    picked = [r for r in rows if r["rev"] > since] if since is not None else rows if before is None else rows[:before]
    return JSONResponse({"rows": picked[-limit:], "total": len(rows), "rev": max((r["rev"] for r in rows), default=0), "session": log["session"],
                         "working": (scene["agents"].get(f"{cid}/{aid}") or {}).get("state") == "working", **({"older": log["older"]} if log["older"] else {})})


@app.get("/chats/{cid}/agents/{aid}/diff")
async def agent_diff(cid: str, aid: str, path: str = "") -> JSONResponse:
    diff = (scene.get("diffs") or {}).get(f"{cid}/{aid}")
    if diff is None:
        return JSONResponse({"detail": "it worked in the folder itself, so there's no branch to compare"}, status_code=409)
    out = {"base": "main", "commits": diff.get("commits", 1), "files": diff.get("files", []), "more": diff.get("more", 0)}
    if path:
        out["patch"], out["cut"] = (diff.get("patches") or {}).get(path, ""), False
    return JSONResponse(out)


HOLD = 1.6  # how long an agent's request takes: a test looks once a second, and has to see the button at work


@app.post("/chats/{cid}/agents/{aid}/{action}")
async def agent_act(cid: str, aid: str, action: str, request: Request) -> JSONResponse:
    """tell, stop, merge and close: the agent moves, its item with it, and both are sent. Told once its work is merged, or
    it was closed, a new agent carries it on and is what comes back."""
    key, agents = f"{cid}/{aid}", scene["agents"]
    agent = agents.get(key)
    if agent is None or action not in ("tell", "stop", "merge", "close"):
        return not_found()
    frames.append({"type": f"_agent_{action}", "chat": cid, "agent": aid, **(await request.json())})
    if agent["merging"] and action != "stop":
        busy = {"tell": "it's being landed: try again in a moment", "merge": "it's already landing",
                "close": "it's being merged: try again in a moment"}
        return JSONResponse({"detail": busy[action]}, status_code=409)
    if action == "merge":
        if not agent["to_merge"]:
            return JSONResponse({"detail": "it has no finished branch to land"}, status_code=409)
        why = scene["refuse"].pop("merge", "")
        agent.update(state="working", merging=True, activity="merging", note="")
        await _crew(cid, agent)
        _move(key, "working", state="working", line="Merging")
        await asyncio.sleep(HOLD)
        if scene["agents"] is agents and agent["merging"]:  # not another test's scene by now
            await _merge_ends(key, why)
        return JSONResponse({"detail": agent["note"]}, status_code=409) if why else JSONResponse(agent)
    if refused := _refusal(action):
        return refused
    await asyncio.sleep(HOLD)
    if scene["agents"] is not agents:
        return not_found()
    if action == "tell" and agent["state"] != "working":
        if agent["merged"] or agent.get("gone"):
            key = f"{cid}/{aid}b"
            agent = agents[key] = _agent(key, {"title": agent["title"], "task": agent["task"], "folder": agent["folder"]})
        agent.update(state="working", steps=[], error="", question="", note="", result=None, to_merge=False, began_at=time.time())
        _move(key, "working", state="working", line="Getting started", files=None, began=time.time())
    elif action == "stop" and agent["state"] == "working" and not agent["merging"]:
        agent.update(state="stopped", activity="")
        _move(key, "done", state="stopped", line="Stopped")
    elif action == "close":
        agent.update(state="stopped", activity="", gone=True, to_merge=False)
        _move(key, "done", state="stopped", line="Closed")
    await _crew(cid, agent)
    return JSONResponse(agent)


async def _merge_ends(key: str, why: str = "") -> None:
    """Merged, or back for the user to merge with why it couldn't be."""
    agent = scene["agents"][key]
    if why:
        agent.update(state="review", merging=False, activity="", note=f"not merged: {why}")
        _move(key, "needs", state="merge", line="Couldn't be merged: " + _line(why, 160))
    else:
        agent.update(state="finished", merging=False, activity="", merged=True, to_merge=False, note="")
        _move(key, "done", state="merged", line="Merged")
    await _crew(key.partition("/")[0], agent)


@app.post("/_merged")
async def merged(request: Request) -> dict:
    body = await request.json()
    await _merge_ends(body["agent"], body.get("why") or "")
    return {"ok": True}


def _project(pid: str) -> dict | None:
    return next((p for p in scene.get("projects", []) if p["id"] == pid), None)


@app.get("/projects/{pid}/memory")
async def memory_list(pid: str) -> dict:
    return {"facts": scene.setdefault("memory", {}).setdefault(pid, [])}


@app.post("/projects/{pid}/memory")
async def memory_add(pid: str, request: Request) -> dict:
    body = await request.json()
    frames.append({"type": "_remember", "project": pid, **body})
    facts = scene.setdefault("memory", {}).setdefault(pid, [])
    facts.append(f"- 2026-10-11: {body.get('fact', '')}")
    return {"added": [facts[-1]], "facts": facts}


@app.delete("/projects/{pid}/memory/{number}")
async def memory_forget(pid: str, number: int) -> JSONResponse:
    facts = scene.setdefault("memory", {}).setdefault(pid, [])
    if not 1 <= number <= len(facts):
        return not_found()
    gone = facts.pop(number - 1)
    frames.append({"type": "_forget", "project": pid, "fact": gone})
    return JSONResponse({"forgot": gone, "facts": facts})


def _fact(line: str, topic: str | None = None) -> dict:
    """A memory line as /memory lists it: {line, date, text} (and its topic, for search hits)."""
    date, _, text = line[2:].partition(": ")
    return {"line": line, "date": date, "text": text, **({} if topic is None else {"topic": topic})}


def _memory_file(topic: str) -> dict:
    return scene.setdefault("vision_memory", {}).setdefault(topic, {"about": topic.replace("-", " "), "facts": []})


@app.get("/memory")
async def vision_memory(topic: str = "", q: str = "") -> dict:
    files = scene.setdefault("vision_memory", {})
    if q.strip():
        words = q.lower().split()
        return {"facts": [_fact(ln, name) for name, f in files.items() for ln in f["facts"]
                          if all(w in ln.lower() for w in words)], "topics": []}
    topics = [] if topic else [{"name": n, "about": f["about"], "count": len(f["facts"]), "updated": 1760000000.0}
                               for n, f in sorted(files.items()) if n]
    return {"facts": [_fact(ln) for ln in _memory_file(topic)["facts"]], "topics": topics, "updated": 1760000000.0}


@app.post("/memory")
async def vision_remember(request: Request) -> dict:
    body = await request.json()
    frames.append({"type": "_vision_remember", **body})
    facts = _memory_file(body.get("topic") or "")["facts"]
    facts.append(f"- 2026-10-11: {body.get('fact', '')}")
    return _fact(facts[-1])


@app.post("/memory/{action}")  # forget {line, topic?}, edit {line, text, topic?}
async def vision_forget(action: str, request: Request) -> JSONResponse:
    body = await request.json()
    frames.append({"type": f"_vision_{action}", **body})
    facts = _memory_file(body.get("topic") or "")["facts"]
    if body.get("line") not in facts or action not in ("forget", "edit"):
        return not_found()
    at = facts.index(body["line"])
    if action == "forget":
        facts.pop(at)
        return JSONResponse({"ok": True})
    facts[at] = f"- {_fact(facts[at])['date']}: {body.get('text', '')}"
    return JSONResponse(_fact(facts[at]))


@app.post("/projects/{pid}/{action}")  # after every other POST under a project: it takes any last segment
async def projects_pause(pid: str, action: str) -> JSONResponse:
    """pause, resume (a retired one comes back by it) and delete (a retired one, for good)."""
    project = _project(pid)
    if project is not None and action == "delete":
        if project.get("status") != "archived":
            return JSONResponse({"detail": "retire it first"}, status_code=409)
        scene["projects"].remove(project)
        frames.append({"type": "_project_delete", "project": pid})
        return JSONResponse({"deleted": pid, "kept": []})
    if project is None or action not in ("pause", "resume"):
        return not_found()
    project["status"] = "paused" if action == "pause" else "active"
    frames.append({"type": f"_project_{action}", "project": pid})
    await _send_all({"type": "project", "project": _counted(project)})
    return JSONResponse(_counted(project))


@app.get("/library")
async def library(project: str = "") -> list[dict]:
    """The Library as the scene names it: a project's under its id, the phone's own under "" ."""
    return (scene.get("library") or {}).get(project, [])


@app.get("/thumb")
async def library_thumb(path: str, size: int = 360) -> Response:
    return Response(_jpeg(), media_type="image/jpeg")


@app.delete("/library")
async def library_remove(path: str, project: str = "") -> JSONResponse:
    """One item out of a project's Library, recorded as `_library_remove`."""
    items = (scene.get("library") or {}).get(project, [])
    if not any(i["path"] == path for i in items):
        return not_found()
    frames.append({"type": "_library_remove", "project": project, "path": path})
    items[:] = [i for i in items if i["path"] != path]
    return JSONResponse({"ok": True})


@app.post("/library/delete")
async def library_delete(request: Request) -> dict:
    """Takes the paths out of the phone's own Library, recorded as `_library_delete`."""
    paths = (await request.json()).get("paths") or []
    items = (scene.get("library") or {}).get("", [])
    frames.append({"type": "_library_delete", "paths": paths})
    gone = [i["path"] for i in items if i["path"] in paths]
    items[:] = [i for i in items if i["path"] not in gone]
    return {"deleted": gone}


@app.get("/library/file")
async def library_file(path: str, project: str = "") -> Response:
    """A listed Library item's file: the scene's `files` {path: text} hold what is in it."""
    listed = (scene.get("library") or {}).get(project, [])
    item = next((i for i in listed if i.get("path") == path), None)
    if item is None or path not in (scene.get("files") or {}):
        return not_found()
    name = item.get("name") or path.rsplit("/", 1)[-1]
    return Response(scene["files"][path].encode(), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
async def anything_else(path: str) -> JSONResponse:
    return not_found()


async def _rename(msg: dict) -> None:
    """As vision/server.py: the chat's new title, on every app."""
    title = " ".join(str(msg.get("title") or "").split())
    chat = next((c for c in scene["chats"] if c["chat"] == msg.get("chat")), None)
    if chat is not None and title:
        chat["title"] = title
        await _send_all({"type": "chat", **chat})


async def _branch(websocket: WebSocket, msg: dict) -> None:
    """As vision/server.py: a new chat holding the rows before `at`, which runs the edited message (a canned reply)."""
    chat = next((c for c in scene["chats"] if c["chat"] == msg.get("chat")), None)
    rows = scene["history"].get(msg.get("chat"), [])
    at = msg.get("at")
    if chat is None or not isinstance(at, int) or not 0 <= at < len(rows) or rows[at].get("role") != "user":
        await websocket.send_json({"type": "error", "text": "That message is no longer in this chat. Open the chat again and retry."})
        return
    text = str(msg.get("text") or "").strip()
    new = {"type": "chat", **chat, "chat": f"{chat['chat']}-edit{len(scene['chats'])}", "title": f"{chat.get('title') or 'Chat'} (edit)",
           "busy": False, "pinned": False}
    scene["chats"].append(new)
    scene["history"][new["chat"]] = list(rows[:at])
    await websocket.send_json({**new, "opened": True})
    await _send_all(new)
    reply = "Here is the answer to the edited message."
    await _send_all({"type": "start", "chat": new["chat"], "text": text})
    await _send_all({"type": "delta", "chat": new["chat"], "text": reply})
    scene["history"][new["chat"]] += [{"role": "user", "text": text}, {"role": "assistant", "text": reply, "duration_ms": 900}]
    await _send_all({"type": "done", "chat": new["chat"], "text": reply, "error": "", "busy": False, "duration_ms": 900})


def _hello() -> dict:
    """What an app is told when it connects."""
    crews = scene.get("agents") or {}
    chats_now = [{**c, "crew": [a for key, a in crews.items() if key.startswith(f"{c.get('chat')}/") and not a.get("gone")]} if crews else c
                 for c in scene["chats"]]
    hello = {"type": "hello", "version": scene.get("version") or "fake", "chats": chats_now, "update": scene.get("update"), "server_update": scene.get("server_update"),
             "projects": [_counted(p) for p in _live()]}
    if scene.get("shell"):
        hello["shell"] = True
    if scene.get("goal"):
        hello["goal"] = True
    if scene.get("read_aloud"):
        hello["read_aloud"] = True
    if scene.get("compact"):
        hello["compact"] = True
    if scene.get("phone_actions"):
        hello["phone_actions"] = True
    if scene.get("voice_on") is not None:
        hello["voice_on"] = scene["voice_on"]
    if scene.get("voice_warm") is not None:
        hello["voice_warm"] = scene["voice_warm"]
    if scene.get("voice_mode"):
        hello["voice_mode"] = True
    if scene.get("voice_setup"):
        hello["voice_setup"] = True
    if scene.get("transcribe") is not None:
        hello["transcribe"] = scene["transcribe"]
    if scene.get("protocol", PROTOCOL) is not None:
        hello["protocol"] = scene.get("protocol", PROTOCOL)
    if scene.get("conductor") is not None:
        hello["conductor"] = _board()
    for key in ("name", "machine", "kind", "continue"):
        if scene.get(key):
            hello[key] = scene[key]
    return hello


@app.websocket("/ws")
async def ws(websocket: WebSocket) -> None:
    if scene.get("off"):
        await websocket.close()
        return
    await websocket.accept()
    sockets.add(websocket)
    try:
        await websocket.send_json(_hello())
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") != "ping":
                frames.append(msg)
            if (why := _away()) and msg.get("chat") == scene["conductor"]["chat"]:
                await websocket.send_json({"type": "error", "chat": msg["chat"], "text": why})
                continue
            if msg.get("type") == "rename":
                await _rename(msg)
            elif msg.get("type") == "branch":
                await _branch(websocket, msg)
            elif msg.get("type") == "resume":
                saved = next((s for s in scene.get("saved_search", []) if s["id"] == msg.get("session_id")
                              and s["provider"] == msg.get("provider")), None)
                if saved:
                    cid = "resumed-" + saved["id"]
                    new = {"type": "chat", "chat": cid, "session_id": saved["id"], "provider": saved["provider"],
                           "title": saved.get("title", ""), "history_id": cid, "busy": False}
                    scene["chats"].append(new)
                    scene["history"][cid] = saved.get("rows", [])
                    await websocket.send_json({**new, "opened": True})
                    await _send_all(new)
                else:
                    await websocket.send_json({"type": "error", "text": "no such conversation"})
            elif msg.get("type") == "account":
                await _switch_account(msg)
            elif msg.get("type") == "compact" and scene.get("compact"):
                asyncio.ensure_future(_compact(str(msg.get("chat") or "")))
    except WebSocketDisconnect:
        pass
    finally:
        sockets.discard(websocket)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8799)
    args = ap.parse_args()
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="info")
