"""Sites for the live preview's browser check (desktop/harness/preview.mjs): a dev server with every habit that breaks
a naive preview, an API on another port that only knows the site by its own address, and a folder of plain files.
Prints one line of JSON saying where each is shown, then serves until it is stopped.

    python tests/preview_fixture.py [http://localhost:1420 …]   # more sites to show (a real Vite server, say)
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import sys
import tempfile
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vision.preview import Previews  # noqa: E402

NONCE = "r4nd0m"
# Absolute addresses throughout, a script policy with a nonce, no frames allowed: what the site would be at its own address.
PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Acme — the hostile demo</title>
<link rel="stylesheet" href="/static/site.css">
<script nonce="{nonce}" src="/static/app.js" defer></script>
</head>
<body>
<header class="top"><a class="brand" href="/">Acme</a><nav><a href="/pricing">Pricing</a><a href="/account">Account</a></nav></header>
<main>
  <section class="hero">
    <h1 id="hero-title" class="hero-title text-4xl">Ship faster with Acme</h1>
    <p class="lead">The demo site that refuses to be framed.</p>
    <button class="cta btn btn-primary" type="button">Get started</button>
  </section>
  <ul class="cards"><li class="card">One</li><li class="card">Two</li><li class="card">Three</li></ul>
  <pre id="log"></pre>
</main>
</body>
</html>"""
CSS = """body { margin: 0; font: 16px/1.5 system-ui, sans-serif; color: #1c1b22; background: #faf9ff; }
.top { display: flex; justify-content: space-between; padding: 14px 28px; border-bottom: 1px solid #e6e2f5; }
.top a { margin-left: 18px; color: #4b3fd1; text-decoration: none; } .brand { margin: 0 !important; font-weight: 700; }
.hero { padding: 56px 28px 28px; } .hero-title { margin: 0 0 8px; font-size: 44px; line-height: 1.1; letter-spacing: -0.02em; }
.lead { margin: 0 0 22px; color: #5f5a78; } .cta { padding: 11px 20px; border: 0; border-radius: 10px; background: #5b4be0; color: #fff; font: inherit; font-weight: 600; }
.cards { display: flex; gap: 14px; padding: 0 28px; list-style: none; } .card { flex: 1; padding: 22px; border-radius: 14px; background: #fff; box-shadow: 0 1px 3px rgba(40, 20, 90, .12); }
#log { margin: 24px 28px; font-size: 12px; color: #5f5a78; white-space: pre-wrap; }"""
# What the page does by itself, and says in #log: each line is one habit that has to work in the preview.
APP = """const log = (name, value) => { document.getElementById('log').textContent += name + '=' + value + '\\n'; window.__checks = Object.assign(window.__checks || {}, { [name]: value }); };
log('origin-seen', location.host);
fetch('/api/whoami', { method: 'POST' }).then(r => r.json()).then(j => log('login', j.user)).then(() => fetch('/api/whoami')).then(r => r.json()).then(j => log('cookie', j.user));
fetch('http://localhost:API/hello').then(r => r.json()).then(j => log('api', j.hello + ' from ' + j.origin)).catch(e => log('api', 'failed ' + e));
fetch('http://localhost:API/private').then(r => log('private', r.status)).catch(e => log('private', 'blocked'));
const ws = new WebSocket('ws://' + location.host + '/socket');
ws.onmessage = e => { log('socket', e.data); ws.close(); };
ws.onopen = () => ws.send('hi');
ws.onerror = () => log('socket', 'failed');
const es = new EventSource('/events');
es.onmessage = e => { log('events', e.data); es.close(); };
if (navigator.serviceWorker) navigator.serviceWorker.register('/sw.js').then(() => navigator.serviceWorker.ready).then(() => log('worker', 'ready')).catch(e => log('worker', 'failed ' + e));
else log('worker', 'unavailable');
document.querySelector('.cta').addEventListener('click', () => log('clicked', 'yes'));
document.cookie = 'theme=dark; path=/';
log('script-cookie', document.cookie.includes('theme=dark') && !document.cookie.includes('session=') ? 'kept, and the login hidden from it' : 'lost: ' + document.cookie);
log('top', window.top === window ? 'top' : 'framed');"""


def asgi(port_of_api):
    async def app(scope, receive, send):
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.accept"})
            m = await receive()
            if m["type"] == "websocket.receive":
                await send({"type": "websocket.send", "text": "echo " + (m.get("text") or "")})
            with contextlib.suppress(Exception):
                await receive()
            return
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        path = scope["path"]
        while (await receive()).get("more_body"):
            pass

        async def answer(status, body, kind="text/plain; charset=utf-8", extra=()):
            body = body.encode() if isinstance(body, str) else body
            await send({"type": "http.response.start", "status": status, "headers": [
                (b"content-type", kind.encode()), (b"content-length", str(len(body)).encode()),
                (b"x-frame-options", b"DENY"),
                (b"content-security-policy", f"default-src 'self'; script-src 'nonce-{NONCE}' 'strict-dynamic'; connect-src 'self' ws: http://localhost:*; frame-ancestors 'none'".encode()),
                *extra]})
            await send({"type": "http.response.body", "body": body})

        if path in ("/", "/pricing", "/account"):
            await answer(200, PAGE.format(nonce=NONCE), "text/html; charset=utf-8")
        elif path == "/static/site.css":
            await answer(200, CSS, "text/css")
        elif path == "/static/app.js":
            await answer(200, APP.replace("API", str(port_of_api())), "text/javascript")
        elif path == "/sw.js":
            await answer(200, "self.addEventListener('install', () => self.skipWaiting()); self.addEventListener('activate', e => e.waitUntil(clients.claim()));", "text/javascript")
        elif path == "/api/whoami":
            if scope["method"] == "POST":  # a session cookie as frameworks set it by default: no SameSite, a Domain
                await answer(200, json.dumps({"user": "dom"}), "application/json", [(b"set-cookie", b"session=dom; Path=/; HttpOnly; Domain=localhost")])
            else:
                await answer(200, json.dumps({"user": "dom" if "session=dom" in headers.get("cookie", "") else "nobody"}), "application/json")
        elif path == "/events":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream"), (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": b"data: tick\n\n", "more_body": True})
            with contextlib.suppress(Exception):
                while (await receive())["type"] != "http.disconnect":
                    pass
        else:
            await answer(404, "no")

    return app


def api(site_port):
    """An API that shares itself only with the site's own address."""
    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        origin = headers.get("origin", "")
        known = origin == f"http://localhost:{site_port()}"
        body = json.dumps({"hello": "hi", "origin": origin}).encode() if scope["path"] == "/hello" else b"{\"secret\": true}"
        share = [(b"access-control-allow-origin", origin.encode())] if known and scope["path"] == "/hello" else []
        await send({"type": "http.response.start", "status": 200 if known or scope["path"] != "/hello" else 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *share]})
        await send({"type": "http.response.body", "body": body})

    return app


class Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def listen(app) -> tuple[int, asyncio.Task]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = Quiet(uvicorn.Config(app, log_level="error", lifespan="off"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        await asyncio.sleep(0.01)
    return sock.getsockname()[1], task


async def main() -> None:
    ports: dict = {}
    ports["site"], site_task = await listen(asgi(lambda: ports["api"]))
    ports["api"], api_task = await listen(api(lambda: ports["site"]))
    folder = Path(tempfile.mkdtemp(prefix="vision-preview-site-"))
    (folder / "index.html").write_text("<!doctype html><html><head><meta charset=\"utf-8\"><title>Plain</title><link rel=\"stylesheet\" href=\"style.css\"></head>"
                                       "<body><h1 class=\"title\">Plain files</h1><p id=\"count\">one</p><script src=\"app.js\"></script></body></html>", encoding="utf-8")
    (folder / "style.css").write_text("body { font: 18px system-ui; padding: 40px; } .title { color: #5b4be0; }", encoding="utf-8")
    (folder / "app.js").write_text("window.__loaded = Date.now();", encoding="utf-8")
    previews = Previews(log=lambda *_: None)
    shown = {"site": await previews.open("site", f"http://localhost:{ports['site']}"), "folder": await previews.open("folder", str(folder))}
    for n, more in enumerate(sys.argv[1:]):
        shown[f"extra{n}"] = await previews.open(f"extra{n}", more)
    print(json.dumps({"ports": ports, "folder": str(folder), "previews": {k: p.view() for k, p in shown.items()},
                      "tickets": {k: previews.ticket(p) for k, p in shown.items()}}), flush=True)
    try:
        await asyncio.gather(site_task, api_task)
    finally:
        await previews.close_all()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
