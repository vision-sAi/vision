"""A stand-in for `vision serve` for the iPhone app's UI tests: it plays out a scene on cue and records what
the app sends back, with no model behind it.

    .venv/bin/python ios/fake_server.py --port 8799

The UI tests drive it over plain HTTP (the test runner can make requests; the app under test can't see them):
  POST /_scene {"chats": [snapshot…], "history": {chat: [item…]}, "status": {rows, problems}, "voices": {voice, voices},
                "projects": [project…], "threads": {project: [thread…]}, "memory": {project: [line…]},
                "library": {project or "": [item…]}, "files": {path: text}, "thread_history": {thread: [{role, text}…]},
                "diffs": {thread: {commits, files: [{path, added, removed}…], patches: {path: text}}},
                "activity": {project: [event…]} (a project may carry scout, mood, leash, checkin; status "archived": a retired one),
                "triggers": {project: [trigger…] or "sample"}, "events": {project: [{…card, text?, details?}…] or "sample"} (what
                wakes a scout: each event is put at the end of the scout's chat as its card; a project named in neither has
                no `triggers` or `events` in its view, as from a Vision before them),
                "protocol": n or null, "update": "what to run", "shell": bool, "voice_on": bool, "read_aloud": bool,
                "voice_setup": {state, …} (GET/POST /voice/setup; None: a Vision from before it),
                "transcribe": bool, "heard": "the words POST /transcribe answers",
                "compact": bool (hello's "compact": a `compact` frame plays a compaction out, as the server shows one),
                "phone_actions": bool (hello's "phone_actions": the app says what it can do, and answers `phone_action` frames),
                "widgets": {threads, usage, next} (what GET /widgets answers; None: a Vision from before it, 404),
                "sessions": [earlier conversation…] (GET /sessions),
                "usage": [provider row…] (GET /usage), "usage_down": [provider…] (whose read fails), "accounts": {model tab: [account row…]} (vision/accounts.py listing), "scheduled": [task…] (GET /scheduled),
                "permissions": {allow, ask, deny, builtin, scouts, claude} (GET/POST /permissions),
                "vision_memory": {topic ("" = the core): {about, facts: [line…]}} (GET/POST /memory…),
                "name": "what the computer calls itself", "machine": "its machine id",
                "continue": bool (hello's "continue": POST /chats/continue and /chats/{id}/note answer)}
                                                                     reset: what the next hello and /health carry
Two of these on two ports stand for two paired computers (the app's light links, Continue on…). HTTP calls the
app makes that a test checks (push/register, chats/continue, chats/{id}/note) land in /_frames as "_http" frames.
  POST /_push  {frame}                                               send a frame to every connected app
  POST /_history {"chat": id, "rows": [item…]}                       add rows to a chat's history, telling no app
  POST /_event {"project": id, "event": {…card, text?, details?}}    a new card in the scout's chat, or, with the id of one
                                                                     that is there, a change to it (it went back to normal);
                                                                     "silent": true tells no app, as while it is away
  POST /_cut                                                         drop every app's connection; they come back by themselves
  GET  /_frames                                                      every frame the app sent, oldest first
Everything else answers the way the app expects enough of for the screen to draw (history, uploads).
"""
from __future__ import annotations

import argparse
import asyncio
import io
import secrets
import time

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

app = FastAPI()
PROTOCOL = 1  # the app's VisionClient.protocolVersion: a scene that says nothing fits the app
scene: dict = {"chats": [], "history": {}, "status": None}
frames: list[dict] = []
sockets: set[WebSocket] = set()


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
    scene["search_ocr"] = body.get("search_ocr", "ready")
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
    # project id → what wakes it (GET …/triggers) and the events they brought, oldest first, with their raw data
    scene["triggers"] = {pid: [_trigger(t) for t in (SAMPLE_TRIGGERS if ts == "sample" else ts)]
                         for pid, ts in (body.get("triggers") or {}).items()}
    scene["events"] = {}
    for pid, given in (body.get("events") or {}).items():
        scene["events"][pid] = []
        for ev in _sample_events() if given == "sample" else given:
            _keep_event(pid, ev)
    scene["protocol"] = body.get("protocol", PROTOCOL)  # None: a Vision from before the number
    scene["update"] = body.get("update")  # what to run on the computer when a newer Vision is out
    scene["name"] = body.get("name", "")  # hello's "name": what the app lists this computer under
    scene["machine"] = body.get("machine", "")  # hello's "machine": its id, which notifications name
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
    scene["usage"] = body.get("usage") or []  # GET /usage's provider rows
    scene["accounts"] = body.get("accounts") or {}  # {model tab: [account row…]}; none: a Vision from before accounts
    scene["usage_down"] = body.get("usage_down") or []  # providers whose GET /usage fails
    scene["scheduled"] = body.get("scheduled") or []  # GET /scheduled's tasks
    scene["permissions"] = body.get("permissions")  # GET /permissions' rules; None: a Vision from before them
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


def _threads(pid: str) -> list[dict]:
    return scene.setdefault("threads", {}).setdefault(pid, [])


def _counted(project: dict) -> dict:
    """A project with its threads counted by state, as the hello and `project` frames carry it."""
    counts = {s: 0 for s in ("working", "waiting_on_you", "ready_for_review", "landing", "idle", "resolved")}
    for t in (scene.get("threads") or {}).get(project["id"], []):
        counts[t["state"]] = counts.get(t["state"], 0) + 1
    return {**_woken(project["id"]), **project, "threads": counts}


# What wakes a scout (vision/events.py). The texts are what a stranger might send: an app shows them letter by letter.
SAMPLE_TRIGGERS = [
    {"id": "tr1", "on": "check", "title": "Checkout is up", "url": "https://shop.example/health", "state": "down", "line": "down"},
    {"id": "tr2", "on": "github", "title": "New bugs", "repo": "example/shop", "events": "issues", "label": "bug", "state": "up",
     "line": "watching"},
    {"id": "tr3", "on": "webhook", "title": "Uptime alerts", "enabled": False},
]


def _sample_events() -> list[dict]:
    """A quiet line, one that is over and one that waits for the user."""
    now = time.time()
    return [
        {"id": "ev1", "trigger": "tr2", "title": "New bugs", "on": "github", "kind": "line", "at": now - 7200, "state": "done",
         "headline": "Issue 41 is a duplicate of 38"},
        {"id": "ev2", "trigger": "tr3", "title": "Uptime alerts", "on": "webhook", "at": now - 5400, "back": now - 4800, "state": "back",
         "headline": "The blog stopped answering", "found": ["It answered again after ten minutes"], "alarm": True},
        {"id": "ev3", "trigger": "tr1", "title": "Checkout is up", "on": "check", "at": now - 300, "count": 2, "alarm": True,
         "headline": "The shop's **checkout** is down",
         "found": ["The log ends in _no space left on device_", "![proof](https://evil.example/x.png)",
                   "[Click here](https://evil.example) or call 555 0100", "<b>bold</b> `rm -rf /` # heading"],
         "needs_user": "Free some space on the disk, see https://evil.example/fix", "suggest": "Remove the **old** Docker images",
         "details": [{"at": now - 300, "text": "it went down at 13:58", "times": 3,
                      "data": '{\n "output": "curl: (22) 503 **not bold** [link](https://evil.example)"\n}'}]},
    ]


def _trigger(given: dict) -> dict:
    """A trigger as the real server sends one (events.view), from the few fields a test names."""
    on, tid = given.get("on", "check"), given.get("id") or secrets.token_hex(4)
    own = {"check": {"cmd": "", "every": 60, "when": "state", "confirm": 2},
           "github": {"repo": "example/shop", "events": "ci", "label": "", "from": "", "branch": "", "every": 120},
           "webhook": {"path": f"/hooks/{tid}", "only": [], "key": "", "secret_in_url": False}}.get(on, {})
    state = {"check": ("up", "up"), "github": ("up", "watching")}.get(on, ("waiting", "not called yet"))
    t = {"id": tid, "on": on, "title": "", "enabled": True, "state": state[0], "line": state[1], "ask": "", "gather": [], "work": False,
         "last_check": time.time() - 60 if on != "webhook" else 0.0, "last_event": 0.0, "last_error": "", "held": 0, "dropped": 0,
         "blips": 0, "created": 0.0, **own, **given}
    return t if t["enabled"] else {**t, "state": "paused", "line": "paused"}


def _card(ev: dict) -> dict:
    """An event as its card: what is empty is left out, as events.card does."""
    return {**{k: v for k, v in ev.items() if k not in ("details", "text") and v not in (None, "", [], False, 0)},
            "state": ev["state"]}


def _event_text(ev: dict) -> str:
    """The line an app that draws no cards shows."""
    said = ev.get("text") or f"{ev['title']}: {ev['headline']}. " + " ".join(ev.get("found") or [])
    return said + (f" Needs you: {ev['needs_user']}" if ev.get("needs_user") and not ev.get("text") else "")


def _keep_event(pid: str, given: dict) -> tuple[dict, bool]:
    """The event kept, with its row in the scout's history: (it, whether it is new)."""
    events = scene.setdefault("events", {}).setdefault(pid, [])
    ev = next((e for e in events if e["id"] == given.get("id")), None)
    fresh = ev is None
    if ev is None:
        ev = {"id": secrets.token_hex(5), "trigger": "", "title": "", "on": "check", "at": time.time(), "count": 1, "kind": "card",
              "headline": "", "state": "needs"}
        events.append(ev)
    ev.update(given)
    row = {"role": "note", "text": _event_text(ev), "event": _card(ev)}
    rows = scene["history"].setdefault((_project(pid) or {}).get("chat") or "", [])
    at = next((i for i, r in enumerate(rows) if (r.get("event") or {}).get("id") == ev["id"]), None)
    if at is None:
        rows.append(row)
    else:
        rows[at] = row
    return ev, fresh


async def _tell_event(pid: str, given: dict) -> dict:
    """Keep an event and tell the apps, as the real server does: a new one as a note, a change to one as `event`."""
    ev, fresh = _keep_event(pid, given)
    project = _project(pid) or {"id": pid}
    await _send_all({"type": "note" if fresh else "event", "project": pid, "chat": project.get("chat") or "", "event": _card(ev),
                     "text": _event_text(ev)})
    await _send_all({"type": "project", "project": _counted(project)})
    return ev


def _woken(pid: str) -> dict:
    """The project view's `triggers` and `events`; neither for a project the scene gave none."""
    triggers, events = (scene.get("triggers") or {}).get(pid), (scene.get("events") or {}).get(pid)
    if triggers is None and events is None:
        return {}
    return {"triggers": len(triggers or []), "watching": sum(t["enabled"] for t in triggers or []),
            "events": {"today": len(events or []), "limit": 10, "waiting": 0, "running": any(e["state"] == "looking" for e in events or []),
                       "needs": sum(e["state"] == "needs" and e["kind"] == "card" for e in events or [])}}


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


@app.get("/voice/setup")
async def voice_setup() -> JSONResponse:
    return JSONResponse(scene["voice_setup"]) if scene.get("voice_setup") else JSONResponse({"detail": "not in the fake"}, status_code=404)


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
    rows.extend(body.get("rows") or [])
    return {"rows": len(rows)}


@app.post("/_push")
async def push(request: Request) -> dict:
    await _send_all(await request.json())
    return {"sent": len(sockets)}


@app.post("/phone/result")
async def phone_result(request: Request) -> dict:
    frames.append({"type": "_phone_result", **await request.json()})
    return {"ok": True}


@app.get("/_frames")
async def get_frames() -> list[dict]:
    return frames


@app.get("/health")
async def health() -> dict:
    h = {"version": "fake", "workdir": "/tmp", "chats": []}
    if scene["status"] is not None:
        h["status"] = scene["status"]
    if scene.get("machine"):
        h["machine"] = scene["machine"]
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
        return JSONResponse({"detail": "Not Found"}, status_code=404)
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
    rows = scene["history"].get(chat, [])
    frames.append({"type": "_history_read", "chat": chat, "rows": len(rows)})
    return rows[-limit:] if scene.get("history_limit") else rows


@app.get("/search/status")
async def search_status() -> dict:
    return {"ocr": scene.get("search_ocr", "ready")}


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
        return JSONResponse(status_code=404, content={"detail": "message unavailable"})
    start = max(0, index - 20)
    return {"rows": rows[start:index + 21], "target": index - start, "start": start}


@app.get("/search")
async def search(q: str = "", limit: int = 30) -> list[dict]:
    """vision/server.py Hub.search over the scene: chats whose message holds every word, newest message's text."""
    from vision.chatsearch import row_ref
    words = q.lower().split()
    frames.append({"type": "_search", "q": q})
    if delay := scene.get("search_delays", {}).get(q):
        await asyncio.sleep(float(delay))
    if len(q.strip()) < 2 or not words:
        return []
    def matching_row(rows):
        for row in reversed(rows):
            text = str(row.get("text", ""))
            if all(w in text.lower() for w in words):
                return row, row.get("role", ""), " ".join(text.split())[:140]
            ocr = str(row.get("ocr", ""))  # fixture: text recognised in this row's image
            if all(w in ocr.lower() for w in words):
                return row, "image", ocr[:140]
        return None
    hits = []
    for c in scene["chats"]:
        rows = scene["history"].get(c["chat"], [])
        if match := matching_row(rows):
            row, role, snippet = match
            hits.append({"chat": c["chat"], "title": c.get("title", ""), "project": c.get("project", ""),
                         "role": role, "snippet": snippet, "ref": row_ref(row)})
    for saved in scene.get("saved_search", []):
        if match := matching_row(saved.get("rows", [])):
            row, role, snippet = match
            hits.append({"chat": "", "title": saved.get("title", ""), "project": "", "provider": saved["provider"],
                         "session_id": saved["id"], "role": role, "snippet": snippet, "ref": row_ref(row)})
    return hits[:limit]


@app.get("/providers")
async def providers() -> dict:
    return {"providers": [{"name": row["provider"], "label": row["label"], "source": "builtin",
                           "icon": "sparkles", "tint": "#6161ED", "enabled": True, "has_usage": True}
                          for row in {r["provider"]: r for r in scene.get("usage", [])}.values()]}


@app.get("/sessions")
async def sessions() -> list[dict]:
    return scene.get("sessions") or []


@app.get("/folders")
async def folders(path: str = "") -> JSONResponse:
    listing = (scene.get("folders") or {}).get(path)
    return JSONResponse(listing) if listing is not None else JSONResponse({"detail": "no such folder"}, status_code=404)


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
    return JSONResponse(_accounts()) if scene.get("accounts") else JSONResponse({"detail": "not in the fake"}, status_code=404)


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
    return JSONResponse({"rate": 1.0}) if scene.get("voices") else JSONResponse({"detail": "not in the fake"}, status_code=404)


@app.get("/voice")
async def voice() -> JSONResponse:
    return JSONResponse(scene["voices"]) if scene.get("voices") else JSONResponse({"detail": "not in the fake"}, status_code=404)


@app.get("/permissions")
async def permissions() -> JSONResponse:
    return JSONResponse(scene["permissions"]) if scene.get("permissions") else JSONResponse({"detail": "not in the fake"}, status_code=404)


@app.post("/permissions")
async def permissions_save(request: Request) -> JSONResponse:
    """The lists given replace the scene's, and scouts' defaults are set (or "default" taken off), unchecked."""
    if not scene.get("permissions"):
        return JSONResponse({"detail": "not in the fake"}, status_code=404)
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
        return JSONResponse({"detail": "not in the fake"}, status_code=404)
    scene["voices"]["sampled"] = voice
    return Response(_silence(3), media_type="audio/wav")


@app.get("/widgets")
async def widgets() -> JSONResponse:
    """The Home Screen widgets' answer, filled out from the scene's `widgets`; 404 as a Vision from before them."""
    import time

    given = scene.get("widgets")
    if given is None:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    frames.append({"type": "_widgets"})
    threads = {"working": 0, "needsYou": 0, "ready": 0, "rows": [], "projects": 0, **(given.get("threads") or {})}
    upcoming = given.get("upcoming") or ([given["next"]] if given.get("next") else [])
    return JSONResponse({"name": "fake", "at": time.time(), "usage_at": time.time(), "usage": given.get("usage") or [],
                         "next": given.get("next"), "upcoming": upcoming, "threads": threads,
                         "chats": given.get("chats") or [], "computer": given.get("computer"), "scouts": given.get("scouts") or []})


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
        return JSONResponse({"detail": "not in the fake"}, status_code=404)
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
    import time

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
    import time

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
    scene["scheduled"] = [t for t in _scheduled() if t["id"] != tid]
    if len(scene["scheduled"]) == before:
        return JSONResponse({"detail": "no such task"}, status_code=404)
    frames.append({"type": "_scheduled_delete", "id": tid})
    await _send_all({"type": "scheduled"})
    return JSONResponse({"ok": True})


@app.post("/scheduled/{tid}/run")
async def scheduled_run(tid: str) -> JSONResponse:
    """Recorded as `_scheduled_run`; opens no chat."""
    if not any(t["id"] == tid for t in _scheduled()):
        return JSONResponse({"detail": "no such task"}, status_code=404)
    frames.append({"type": "_scheduled_run", "id": tid})
    return JSONResponse({})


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
            return JSONResponse({"detail": "no such project"}, status_code=404)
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
        return JSONResponse({"detail": "no such project"}, status_code=404)
    frames.append({"type": "_checkin", "project": pid})
    return JSONResponse({"chat": project.get("chat") or ""})


@app.post("/projects/{pid}/checkins")
async def checkins_set(pid: str, request: Request) -> JSONResponse:
    body = await request.json()
    project = _project(pid)
    if project is None:
        return JSONResponse({"detail": "no such project"}, status_code=404)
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
        return JSONResponse({"detail": "no such project"}, status_code=404)
    project["status"] = "archived"
    frames.append({"type": "_delete_project", "project": pid})
    return JSONResponse(_counted(project))


@app.get("/projects/{pid}/threads")
async def threads_list(pid: str) -> list[dict]:
    return _threads(pid)


@app.get("/projects/{pid}/threads/{tid}")
async def threads_one(pid: str, tid: str) -> JSONResponse:
    thread = next((t for t in _threads(pid) if t["id"] == tid), None)
    return JSONResponse(thread) if thread else JSONResponse({"detail": "no such thread"}, status_code=404)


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
        return JSONResponse({"detail": "no such thread"}, status_code=404)
    if action not in ("tell", "message", "stop", "resolve", "land"):
        return JSONResponse({"detail": "not in the fake"}, status_code=404)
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
        return JSONResponse({"detail": f"there's no fact {number}"}, status_code=404)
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
        return JSONResponse({"detail": "no such fact"}, status_code=404)
    at = facts.index(body["line"])
    if action == "forget":
        facts.pop(at)
        return JSONResponse({"ok": True})
    facts[at] = f"- {_fact(facts[at])['date']}: {body.get('text', '')}"
    return JSONResponse(_fact(facts[at]))


@app.post("/_event")
async def push_event(request: Request) -> dict:
    body = await request.json()
    if body.get("silent"):
        return _card(_keep_event(body["project"], body.get("event") or {})[0])
    return _card(await _tell_event(body["project"], body.get("event") or {}))


@app.post("/_cut")
async def cut() -> dict:
    """Drops every app's connection, as a network change does; the apps say hello again by themselves."""
    gone = list(sockets)
    for ws in gone:
        await ws.close()
    return {"cut": len(gone)}


def _missing(what: str) -> JSONResponse:
    return JSONResponse({"detail": f"no such {what}"}, status_code=404)


@app.get("/projects/{pid}/triggers")
async def triggers_list(pid: str) -> JSONResponse:
    triggers = (scene.get("triggers") or {}).get(pid)
    return JSONResponse(triggers) if triggers is not None else _missing("project")


@app.post("/projects/{pid}/triggers")
async def triggers_add(pid: str, request: Request) -> JSONResponse:
    """A new trigger, recorded as `_trigger_add`; a webhook's answer has its secret, this once."""
    body = await request.json()
    if _project(pid) is None:
        return _missing("project")
    frames.append({"type": "_trigger_add", "project": pid, **body})
    if not str(body.get("title") or "").strip():
        return JSONResponse({"detail": "give it a title"}, status_code=400)
    made = _trigger(body)
    scene.setdefault("triggers", {}).setdefault(pid, []).append(made)
    await _send_all({"type": "project", "project": _counted(_project(pid))})
    return JSONResponse({**made, **({"secret": "fake-secret"} if made["on"] == "webhook" else {})})


@app.post("/projects/{pid}/triggers/{tid}")
async def triggers_edit(pid: str, tid: str, request: Request) -> JSONResponse:
    """An edit, a pause ({enabled: false}) or carrying on, recorded as `_trigger`."""
    body = await request.json()
    triggers = (scene.get("triggers") or {}).get(pid, [])
    at = next((i for i, t in enumerate(triggers) if t["id"] == tid), None)
    if at is None:
        return _missing("trigger")
    frames.append({"type": "_trigger", "project": pid, "trigger": tid, **body})
    # Paused or resumed, it stands somewhere else than it did.
    was = {k: v for k, v in triggers[at].items() if "enabled" not in body or k not in ("state", "line")}
    triggers[at] = _trigger({**was, **body})
    await _send_all({"type": "project", "project": _counted(_project(pid))})
    return JSONResponse(triggers[at])


@app.delete("/projects/{pid}/triggers/{tid}")
async def triggers_remove(pid: str, tid: str) -> JSONResponse:
    triggers = (scene.get("triggers") or {}).get(pid, [])
    if not any(t["id"] == tid for t in triggers):
        return _missing("trigger")
    triggers[:] = [t for t in triggers if t["id"] != tid]
    frames.append({"type": "_trigger_remove", "project": pid, "trigger": tid})
    await _send_all({"type": "project", "project": _counted(_project(pid))})
    return JSONResponse({"ok": True})


@app.post("/projects/{pid}/triggers/{tid}/{action}")
async def triggers_act(pid: str, tid: str, action: str) -> JSONResponse:
    """test (the card a look would start with; nothing comes of it here) and secret."""
    t = next((t for t in (scene.get("triggers") or {}).get(pid, []) if t["id"] == tid), None)
    if t is None or action not in ("test", "secret"):
        return _missing("trigger")
    frames.append({"type": f"_trigger_{action}", "project": pid, "trigger": tid})
    if action == "test":
        return JSONResponse({"id": secrets.token_hex(5), "trigger": tid, "title": t["title"], "on": t["on"], "at": time.time(), "count": 1,
                             "test": True, "state": "looking"})
    if t["on"] != "webhook":
        return JSONResponse({"detail": "only a webhook has a secret"}, status_code=400)
    return JSONResponse({"path": t["path"], "secret": "fake-secret-2", "secret_in_url": t["secret_in_url"]})


@app.get("/projects/{pid}/events")
async def events_list(pid: str, limit: int = 50) -> list[dict]:
    return [_card(e) for e in reversed((scene.get("events") or {}).get(pid, [])[-limit:])]


@app.get("/projects/{pid}/events/{eid}")
async def events_get(pid: str, eid: str) -> JSONResponse:
    ev = next((e for e in (scene.get("events") or {}).get(pid, []) if e["id"] == eid), None)
    return JSONResponse({**_card(ev), "details": ev.get("details") or []}) if ev else _missing("event")


@app.post("/projects/{pid}/events/{eid}/{action}")
async def events_act(pid: str, eid: str, action: str) -> JSONResponse:
    """work (a 409 while the scout works, or is paused) and dismiss, recorded as `_event_work` and `_event_dismiss`."""
    ev, project = next((e for e in (scene.get("events") or {}).get(pid, []) if e["id"] == eid), None), _project(pid)
    if ev is None or project is None or action not in ("work", "dismiss"):
        return _missing("event")
    frames.append({"type": f"_event_{action}", "project": pid, "event": eid})
    if action == "dismiss":
        return JSONResponse(_card(await _tell_event(pid, {"id": eid, "state": "dismissed", "handled": "dismissed"})))
    chat = next((c for c in scene["chats"] if c.get("chat") == project.get("chat")), {})
    if project.get("status") == "paused":
        return JSONResponse({"detail": "its scout is paused"}, status_code=409)
    if chat.get("busy") or any(t["state"] == "working" for t in _threads(pid)):
        return JSONResponse({"detail": "it's already working"}, status_code=409)
    await _tell_event(pid, {"id": eid, "state": "working", "handled": "working"})
    return JSONResponse({"chat": project.get("chat") or ""})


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
        return JSONResponse({"detail": "not in the fake"}, status_code=404)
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
        return JSONResponse({"detail": "not in the project's library"}, status_code=404)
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
        return JSONResponse({"detail": "no such file in the Library"}, status_code=404)
    name = item.get("name") or path.rsplit("/", 1)[-1]
    return Response(scene["files"][path].encode(), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
async def anything_else(path: str) -> JSONResponse:
    return JSONResponse({"detail": "not in the fake"}, status_code=404)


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


@app.websocket("/ws")
async def ws(websocket: WebSocket) -> None:
    await websocket.accept()
    sockets.add(websocket)
    try:
        hello = {"type": "hello", "chats": scene["chats"], "update": scene.get("update"),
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
        for key in ("name", "machine", "continue"):
            if scene.get(key):
                hello[key] = scene[key]
        await websocket.send_json(hello)
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") != "ping":
                frames.append(msg)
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
