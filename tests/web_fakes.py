"""Local-only Vision peers for browser integration tests. No models, accounts, GPU or real state."""
from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response


def peer(name: str, token: str) -> FastAPI:
    app = FastAPI()
    app.state.messages = []
    app.state.clients = set()
    app.state.history = []
    app.state.uploads = []
    app.state.links = []  # what it was asked to link, as it was asked
    app.state.refuses = ""  # why it won't
    app.state.update = None  # how an update it was told to do goes; "" state once there is one to do
    app.state.job = None  # what a worker of its Conductor has said and done so far
    app.state.address = "http://test.invalid"  # where its pairing code says it is

    def conductor():
        works_on = [{"machine": each["name"], "name": each["name"], "home": False, "online": True, "trouble": "", "places": 12} for each in app.state.links]
        own = {"machine": name, "name": name, "home": True, "online": True, "trouble": "", "places": 1}
        working = [{"id": "job:conductor/w1", "kind": "job", "place": "Notes", "title": "Faster search", "state": "working", "line": "Timing it.", "chat": "conductor",
                    "agent": "w1", "mine": True, "began": time.time() - 90}] if app.state.job else []
        return {"type": "conductor", "chat": "conductor", "updates": "points", "counts": {"needs": 0, "working": len(working)}, "needs": [], "working": working, "background": [], "done": [],
                "home": {"machine": name, "name": name, "here": True, "online": True}, "computers": [own, *works_on] if works_on else []}

    def hello():
        return {"type": "hello", "name": name, "machine": name, "version": "0.2.0", "protocol": 1,
                "workdir": "/tmp/vision-web-test", "projects": [], "chats": [{"chat": "chat-1", "title": f"Chat on {name}",
                "model": "test", "provider": "test", "mode": "auto", "workdir": "/tmp/vision-web-test", "busy": False, "updated": 2},
                {"chat": "chat-2", "title": f"Older on {name}", "model": "test", "provider": "test", "mode": "auto",
                 "workdir": "/tmp/vision-web-test", "busy": False, "updated": 1}],
                "update": "vision upgrade" if app.state.update else None, "server_update": app.state.update or {"state": "", "detail": "", "error": ""},
                "voice_on": True, "transcribe": True, "read_aloud": True, "looking": True, "shell": True, "compact": True,
                "conductor": conductor()}

    async def tell(frame: dict):
        for client in list(app.state.clients):
            await client.send_json(frame)

    @app.websocket("/ws")
    async def ws(client: WebSocket):
        await client.accept()
        if client.headers.get("authorization") != "Bearer " + token:
            await client.close(code=4401)
            return
        app.state.clients.add(client)
        await client.send_json(hello())
        try:
            while True:
                message = await client.receive_json()
                app.state.messages.append(message)
                if message.get("type") == "ping":
                    await client.send_json({"type": "pong"})
                elif message.get("type") == "message":
                    text = message.get("text", "")
                    chat = message.get("chat", "chat-1")
                    app.state.history.extend([{"role": "user", "text": text}, {"role": "assistant", "text": f"{name} heard: {text}"}])
                    for event in [{"type": "start", "text": text}, {"type": "delta", "text": f"{name} heard: {text}"},
                                  {"type": "done", "text": f"{name} heard: {text}", "duration_ms": 15}]:
                        await client.send_json({**event, "chat": chat})
        except WebSocketDisconnect:
            pass
        finally:
            app.state.clients.discard(client)

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PATCH", "DELETE"])
    async def api(path: str, request: Request):
        if request.headers.get("authorization") != "Bearer " + token:
            return Response(status_code=401)
        if path == "health": return {**hello(), "type": "health", "status": {"rows": [], "problems": []}}
        if path == "__state": return {"messages": app.state.messages, "uploads": [{"name": name, "size": len(content), "wav": content.startswith(b"RIFF")} for name, content in app.state.uploads]}
        if path == "__close":
            for client in list(app.state.clients):
                await client.close(code=1012)
            return {"ok": True}
        if path == "__reply":  # a reply to something nobody at a browser sent
            for event in [{"type": "start", "text": "From elsewhere"}, {"type": "delta", "text": "Done."}, {"type": "done", "text": "Done.", "duration_ms": 15},
                          {"type": "chat", "title": f"Chat on {name}", "busy": False, "updated": 3}]:
                await tell({**event, "chat": "chat-1"})
            return {"ok": True}
        if path == "__outdate":
            app.state.update = {"state": "", "detail": "", "error": ""}
            for client in list(app.state.clients):
                await client.close(code=1012)
            return {"ok": True}
        if path == "update":
            app.state.update = {"state": "installing", "detail": "Getting it", "error": ""}
            await tell({"type": "server_update", **app.state.update})
            return app.state.update
        if path == "__updated":
            await tell({"type": "server_update", "state": "restarting", "detail": "", "error": ""})
            app.state.update = None
            return {"ok": True}
        if path == "history": return app.state.history if request.query_params.get("chat") != "chat-2" else []
        if path == "models": return {"models": [{"id": "test", "label": "Test model", "provider": "test"}], "current": "test", "effort": "high", "mode": "auto"}
        if path == "defaults": return {"model": "test", "effort": "high", "workdir": "/tmp/vision-web-test", "mode": "auto", "accounts": {}}
        if path == "folders": return {"path": "/tmp", "label": "/tmp", "folders": [], "recent": []}
        if path in {"accounts", "clis"}: return {path: []}
        if path == "voice/setup": return {"state": "ready"}
        if path in {"voice/model", "voice/rate", "voice/power"}: return {}
        if path == "voice": return {"voices": [], "current": ""}
        if path == "conductor": return conductor()
        if path == "__job":
            app.state.job = [{"role": "user", "text": "Make search answer as you type."},
                             *({"role": "assistant", "text": f"Part {n} of the work.", "tools": [{"id": f"t{n}", "name": "Bash", "detail": f"Check note {n}", "done": True}]}
                               for n in range(1, 41))]
            await tell({"type": "chat", "chat": "conductor", "title": "Conductor", "conductor": True, "pinned": True, "model": "test", "provider": "test", "mode": "auto",
                        "workdir": "/tmp/vision-web-test", "busy": False, "updated": 3, "crew": [{"id": "w1", "title": "Faster search", "state": "working", "updated": 1}]})
            await tell(conductor())
            return {"ok": True}
        if path == "__posted":
            await tell({"type": "note", "chat": "conductor", "text": "Notes, Faster search: It answers in 20 ms now.",
                        "update": {"agent": "w1", "chat": "conductor", "place": "Notes", "title": "Faster search", "text": "It answers in 20 ms now.", "at": time.time(), "kind": "point"}})
            return {"ok": True}
        if path == "chats/conductor/agents/w1": return {"id": "w1", "title": "Faster search", "state": "working", "task": "Make search answer as you type.", "updated": 1}
        if path == "chats/conductor/agents/w1/session":
            q, rows = request.query_params, [{"n": n, "rev": n + 1, "at": 0, "tools": [], **row} for n, row in enumerate(app.state.job)]
            picked = [r for r in rows if r["rev"] > int(q["since"])] if "since" in q else rows[:int(q["before"])] if "before" in q else rows
            return {"rows": picked[-int(q.get("limit", 30)):], "total": len(rows), "rev": len(rows), "session": "s1", "working": True}
        if path == "conductor/computers":
            if app.state.refuses: return JSONResponse({"detail": app.state.refuses}, status_code=409)
            body = await request.json()
            app.state.links.append({"name": "", **body})
            return {"computers": conductor()["computers"], "added": {"name": body.get("name", ""), "places": 12, "decisions": 3}}
        if path == "pairing": return {"url": app.state.address, "name": name, "qr": [], "payload": "{}"}
        if path == "upload":
            async with request.form() as form:
                file = form["file"]
                content = await file.read()
                app.state.uploads.append((file.filename, content))
                return {"path": "/tmp/" + file.filename}
        if path == "transcribe":
            async with request.form() as form:
                app.state.uploads.append(("speech.wav", await form["file"].read()))
                return {"text": "A browser dictation."}
        if path == "speak/pieces": return {"pieces": ["A browser reply."]}
        if path == "speak":
            import io
            import wave
            output = io.BytesIO()
            with wave.open(output, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(bytes(3200))
            return Response(output.getvalue(), media_type="audio/wav")
        if path == "file": return Response(b"File from " + name.encode(), media_type="application/octet-stream", headers={"Content-Disposition": 'attachment; filename="report.txt"'})
        if path == "echo": return {"method": request.method, "query": dict(request.query_params), "body": (await request.body()).decode(),
                                    "cookie": request.headers.get("cookie"), "authorization": request.headers.get("authorization")}
        return []

    return app


@contextmanager
def running(app, host="127.0.0.1", **options):
    listener = socket.socket()
    listener.bind((host, 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="off", **options))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    until = time.monotonic() + 5
    while not server.started:
        if time.monotonic() > until:
            raise RuntimeError("Test server didn't start")
        time.sleep(0.01)
    try:
        yield f"http://{host}:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
