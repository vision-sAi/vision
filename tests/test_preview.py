"""The live preview's own HTTP server (vision/preview.py): a site shown through it behaves as it does at its own
address, may be framed, carries the script that lets the user point, and answers only to Vision's frame."""
from __future__ import annotations

import asyncio
import contextlib
import gzip
import json
import socket
import tempfile
import unittest
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, WebSocket  # (at the top: a route's annotations are looked up in the module)

from vision import preview
from vision.preview import Jar, Previews, PreviewError, amend_csp, inject, insert_at, navigating, read_target

PAGE = b"<!doctype html>\n<html lang=\"en\"><head><title>Site</title></head><body><h1 id=\"hero\">Hello</h1></body></html>"
NAV = {"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Mode": "navigate", "Accept": "text/html,*/*"}


async def site(scope, receive, send):
    """A dev server with the habits that break naive previews: it forbids frames, has a strict script policy,
    redirects to its own absolute address, checks who asks, and keeps a socket open."""
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept", "subprotocol": "vite-hmr" if "vite-hmr" in scope.get("subprotocols", []) else None})
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        await send({"type": "websocket.send", "text": json.dumps({"origin": headers.get("origin"), "path": scope["path"]})})
        while (m := await receive())["type"] == "websocket.receive":
            await send({"type": "websocket.send", **({"text": m["text"].upper()} if m.get("text") is not None else {"bytes": m["bytes"][::-1]})})
        return
    path = scope["path"]
    headers = {k.decode(): v.decode() for k, v in scope["headers"]}
    body = b""
    while True:
        m = await receive()
        body += m.get("body", b"")
        if not m.get("more_body"):
            break

    async def answer(status, content, kind="text/plain", extra=()):
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", kind.encode()), (b"content-length", str(len(content)).encode()), *extra]})
        await send({"type": "http.response.body", "body": content})

    port = scope["server"][1]
    if path == "/":
        await answer(200, PAGE, "text/html; charset=utf-8", [
            (b"x-frame-options", b"DENY"),
            (b"content-security-policy", b"default-src 'self'; script-src 'self' 'nonce-abc'; frame-ancestors 'none'"),
        ])
    elif path == "/echo":
        await answer(200, json.dumps({"headers": headers, "body": body.decode(), "query": scope["query_string"].decode()}).encode(), "application/json")
    elif path == "/redirect":
        await answer(302, b"", extra=[(b"location", f"http://localhost:{port}/there?x=1#top".encode())])
    elif path == "/away":
        await answer(302, b"", extra=[(b"location", b"https://example.com/login")])
    elif path == "/cookie":
        await answer(200, b"ok", extra=[(b"set-cookie", b"sid=1; Domain=localhost; Path=/; HttpOnly"), (b"set-cookie", b"theme=dark; Path=/")])
    elif path == "/style.css":
        await answer(200, gzip.compress(b"body { color: red }"), "text/css", [(b"content-encoding", b"gzip")])
    elif path == "/fragment":
        await answer(200, b"<li>one</li>", "text/html")
    elif path == "/events":
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]})
        for n in range(3):
            await send({"type": "http.response.body", "body": f"data: {n}\n\n".encode(), "more_body": True})
            await asyncio.sleep(0.01)
        await send({"type": "http.response.body", "body": b""})
    elif path == "/api/open":
        await answer(200, b"{\"ok\":true}", "application/json", [(b"access-control-allow-origin", b"*")])
    elif path == "/api/mine":
        await answer(200, headers.get("origin", "").encode(), extra=[(b"access-control-allow-origin", headers.get("origin", "null").encode())])
    elif path == "/api/closed":
        await answer(200, b"secret")
    else:
        await answer(404, b"no")


class Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        yield


class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.changes: list = []
        self.previews = Previews(state=Path(self.tmp.name) / "previews.json", changed=lambda chat, view: self.changes.append((chat, view)),
                                 log=lambda *_: None, own_ports=(8765,))
        self.addAsyncCleanup(self.previews.close_all)

    async def serve(self, app=site) -> int:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        server = Quiet(uvicorn.Config(app, log_level="error", lifespan="off"))
        task = asyncio.create_task(server.serve(sockets=[sock]))

        async def stop():
            server.should_exit = server.force_exit = True
            await task

        self.addAsyncCleanup(stop)
        while not server.started:
            await asyncio.sleep(0.01)
        return sock.getsockname()[1]

    def client(self, p, host: str | None = None) -> httpx.AsyncClient:
        """A browser in Vision's frame: it asks the preview's port by its private name (as the app on Windows does,
        under the app's own site)."""
        client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{p.port}", trust_env=False,
                                   headers={"Host": host or f"{p.name}.tauri.localhost:{p.port}"})
        self.addAsyncCleanup(client.aclose)
        return client


class Targets(unittest.TestCase):
    def test_a_port_or_a_host_is_a_site_on_this_computer(self):
        self.assertEqual(read_target("5173"), ("site", "http://localhost:5173", "/"))
        self.assertEqual(read_target("localhost:3000/docs?tab=2"), ("site", "http://localhost:3000", "/docs?tab=2"))
        self.assertEqual(read_target("http://127.0.0.1:8080/"), ("site", "http://127.0.0.1:8080", "/"))
        self.assertEqual(read_target("http://0.0.0.0:4321"), ("site", "http://localhost:4321", "/"))
        self.assertEqual(read_target("http://[::1]:5173/a"), ("site", "http://[::1]:5173", "/a"))

    def test_only_this_computer(self):
        for elsewhere in ("https://example.com", "http://192.168.1.20:3000", "http://169.254.169.254/latest", "http://user:pw@localhost:3000"):
            with self.assertRaises(PreviewError, msg=elsewhere):
                read_target(elsewhere)

    def test_a_folder_or_a_page_in_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "about.html").write_text("<p>about</p>")
            self.assertEqual(read_target(str(root)), ("folder", str(root), "/"))
            self.assertEqual(read_target("about.html", workdir=str(root)), ("folder", str(root), "/about.html"))
            with self.assertRaises(PreviewError):
                read_target("missing", workdir=str(root))


class Pages(unittest.TestCase):
    def test_the_script_goes_first_in_the_page(self):
        self.assertEqual(inject(PAGE, "<S>"), PAGE.replace(b"<head>", b"<head><S>"))
        self.assertEqual(inject(b"<!-- note --><html><body>x", "<S>"), b"<!-- note --><html><S><body>x")
        self.assertEqual(inject(b"<h1>just this</h1>", "<S>"), b"<S><h1>just this</h1>")
        strict = b"\xef\xbb\xbf<!DOCTYPE html><HEAD profile=\"x\"><meta http-equiv=\"Content-Security-Policy\" content=\"script-src 'none'\">"
        self.assertTrue(inject(strict, "<S>").startswith(b"\xef\xbb\xbf<!DOCTYPE html><HEAD profile=\"x\"><S><meta "))  # before a <meta> policy
        self.assertEqual(insert_at(b"<header>not the head</header>"), 0)

    def test_a_page_in_utf16_keeps_its_encoding(self):
        page = b"\xff\xfe" + "<html><head><title>é</title></head></html>".encode("utf-16-le")
        self.assertEqual(inject(page, "<S>")[2:].decode("utf-16-le"), "<html><head><S><title>é</title></head></html>")

    def test_the_script_is_plain_ascii(self):
        # In a page that isn't UTF-8 anything else would read as other characters, and its hash would no longer match.
        self.assertTrue(preview.AGENT.isascii())
        self.assertIn("/*CONFIG*/{}", preview.AGENT)

    def test_only_a_page_being_shown_gets_it(self):
        self.assertTrue(navigating({"sec-fetch-dest": "iframe", "accept": "text/html"}))
        self.assertTrue(navigating({"sec-fetch-dest": "document"}))
        self.assertFalse(navigating({"sec-fetch-dest": "empty", "accept": "text/html"}))
        self.assertTrue(navigating({"accept": "text/html,application/xhtml+xml"}))  # plain http on a LAN: the browser sends no Sec-Fetch
        self.assertFalse(navigating({"accept": "text/html", "hx-request": "true"}))
        self.assertFalse(navigating({"accept": "*/*"}))

    def test_a_policy_lets_the_frame_and_the_script_in_and_nothing_else(self):
        h = "'sha256-abc='"
        self.assertEqual(amend_csp("default-src 'self'; frame-ancestors 'none'", h), f"default-src 'self'; script-src 'self' {h}")
        self.assertEqual(amend_csp("script-src 'nonce-r4nd' 'strict-dynamic'; object-src 'none'", h),
                         f"script-src 'nonce-r4nd' 'strict-dynamic' {h}; object-src 'none'")
        self.assertEqual(amend_csp("script-src 'none'", h), f"script-src {h}")
        self.assertEqual(amend_csp("script-src 'self'; script-src-elem 'self' https://cdn.example", h),
                         f"script-src 'self' {h}; script-src-elem 'self' https://cdn.example {h}")
        # A hash beside 'unsafe-inline' would switch the page's own inline scripts off.
        self.assertEqual(amend_csp("script-src 'self' 'unsafe-inline'", h), "script-src 'self' 'unsafe-inline'")
        self.assertEqual(amend_csp("img-src *", h), "img-src *")
        self.assertEqual(amend_csp("frame-ancestors 'self'", h), "")
        self.assertEqual(amend_csp("default-src 'self', script-src 'self'", h), f"default-src 'self'; script-src 'self' {h}, script-src 'self' {h}")

    def test_a_policy_lets_the_page_ask_its_own_address(self):
        # …where the script reaches another port of this computer, a folder's changes and the kept cookies.
        h = "'sha256-abc='"
        self.assertEqual(amend_csp("default-src 'none'", h), f"default-src 'none'; script-src {h}; connect-src 'self'")
        self.assertEqual(amend_csp("connect-src https://api.example; img-src *", h), "connect-src https://api.example 'self'; img-src *")
        self.assertEqual(amend_csp("connect-src 'self' wss://x.example", h), "connect-src 'self' wss://x.example")


class Jars(unittest.TestCase):
    def test_cookies_go_where_their_paths_say_until_they_run_out(self):
        jar = Jar()
        jar.put("a=1", "/shop/cart")  # no Path: the folder it was set from
        jar.put("b=2; Path=/; SameSite=Lax; Domain=localhost", "/shop/cart")
        jar.put("c=3; Path=/admin; HttpOnly; Secure", "/")
        jar.put("gone=1; Max-Age=0", "/")
        jar.put("old=1; Expires=Wed, 21 Oct 2015 07:28:00 GMT", "/")
        jar.put("later=1; Expires=Wed, 21 Oct 2099 07:28:00 GMT; Path=/", "/")
        self.assertEqual(jar.read("/shop/item?id=4"), "a=1; b=2; later=1")
        self.assertEqual(jar.read("/"), "b=2; later=1")
        self.assertEqual(jar.read("/admin/users"), "c=3; b=2; later=1")
        self.assertEqual(jar.read("/administrator"), "b=2; later=1")
        jar.put("b=; Max-Age=0; Path=/", "/anywhere")
        jar.put("later=2; Path=/", "/")
        self.assertEqual(jar.read("/"), "later=2")

    def test_a_script_sees_and_changes_only_what_is_not_hidden(self):
        jar = Jar()
        jar.put("sid=secret; Path=/; HttpOnly", "/")
        jar.put("theme=dark; Path=/", "/")
        self.assertEqual(jar.read("/", script=True), "theme=dark")
        jar.put("sid=stolen; path=/", "/", script=True)
        jar.put("lang=en; path=/; HttpOnly", "/", script=True)  # a script can't hide one either
        self.assertEqual(jar.read("/"), "sid=secret; theme=dark; lang=en")
        self.assertEqual(jar.read("/", script=True), "theme=dark; lang=en")
        jar.put("not a cookie", "/", script=True)
        self.assertEqual(len(jar.kept), 3)


class Sites(Case):
    async def test_a_page_may_be_framed_and_carries_the_script(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        r = await self.client(p).get("/", headers=NAV)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("x-frame-options", r.headers)
        policy = r.headers["content-security-policy"]
        self.assertNotIn("frame-ancestors", policy)
        self.assertIn(p.site.allow, policy)
        self.assertIn("'nonce-abc'", policy)
        self.assertTrue(r.text.startswith("<!doctype html>\n<html lang=\"en\"><head><script data-vision-preview>"))
        self.assertIn(f'"port": {port}', r.text)
        self.assertTrue(r.text.endswith("<body><h1 id=\"hero\">Hello</h1></body></html>"))
        self.assertEqual(int(r.headers["content-length"]), len(r.content))

    async def test_the_site_is_asked_under_its_own_address(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        ours = f"http://{p.name}.tauri.localhost:{p.port}"
        r = await self.client(p).post("/echo?a=1&b=%2F", content=b"{\"n\":1}", headers={
            "Origin": ours, "Referer": ours + "/page?x", "Content-Type": "application/json",
            "Cookie": f"sid=1; {preview.COOKIE}{p.id}=secret; vision_web_session=key; theme=dark"})
        got = r.json()
        self.assertEqual(got["headers"]["host"], f"localhost:{port}")
        self.assertEqual(got["headers"]["origin"], f"http://localhost:{port}")
        self.assertEqual(got["headers"]["referer"], f"http://localhost:{port}/page?x")
        self.assertEqual(got["headers"]["cookie"], "sid=1; theme=dark")  # Vision's own never reach the site
        self.assertEqual(got["body"], "{\"n\":1}")
        self.assertEqual(got["query"], "a=1&b=%2F")

    async def test_redirects_and_cookies_are_for_the_preview_address(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        c = self.client(p)
        self.assertEqual((await c.get("/redirect")).headers["location"], "/there?x=1#top")
        self.assertEqual((await c.get("/away")).headers["location"], "https://example.com/login")
        self.assertEqual((await c.get("/cookie")).headers.get_list("set-cookie"), ["sid=1; Path=/; HttpOnly", "theme=dark; Path=/"])

    async def test_where_the_window_is_no_site_the_cookies_are_kept_here(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        c = self.client(p, f"{p.name}.localhost:{p.port}")  # the app on macOS and Linux
        self.assertEqual((await c.get("/cookie")).headers.get_list("set-cookie"), [])  # the browser would refuse them there
        got = (await c.get("/echo", headers={"Cookie": "stale=1"})).json()
        self.assertEqual(got["headers"]["cookie"], "sid=1; theme=dark")
        jar = f"{preview.PREFIX}/cookies?at=%2F"
        self.assertEqual((await c.get(jar)).text, "theme=dark")  # document.cookie: never the HttpOnly one
        self.assertEqual((await c.post(jar, content="lang=en; path=/")).text, "theme=dark; lang=en")
        await c.post(jar, content="sid=stolen; path=/")
        await c.post(jar, content="theme=; path=/; max-age=0")
        self.assertEqual((await c.get("/echo")).json()["headers"]["cookie"], "sid=1; lang=en")
        # Under the app's own site, and in a browser, the browser keeps them itself.
        self.assertEqual((await self.client(p).get(jar)).status_code, 404)
        self.assertNotIn("cookie", (await self.client(p).get("/echo")).json()["headers"])

    async def test_other_answers_pass_as_they_are(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        c = self.client(p)
        css = await c.get("/style.css", headers={"Accept-Encoding": "br, gzip"})
        self.assertEqual(css.headers["content-encoding"], "gzip")
        self.assertEqual(css.text, "body { color: red }")
        piece = await c.get("/fragment", headers={"Sec-Fetch-Dest": "empty", "Accept": "text/html"})
        self.assertEqual(piece.content, b"<li>one</li>")  # a piece a script fetched isn't a page
        self.assertEqual((await c.get("/events")).text, "data: 0\n\ndata: 1\n\ndata: 2\n\n")
        self.assertEqual((await c.get("/nothing")).status_code, 404)
        self.assertEqual((await c.head("/")).status_code, 200)

    async def test_a_site_that_is_not_up_yet_waits(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        p = await self.previews.open("c1", str(port))
        c = self.client(p)
        waiting = await c.get("/", headers=NAV)
        self.assertEqual(waiting.status_code, 503)
        self.assertIn("Waiting for", waiting.text)
        self.assertIn("data-vision-preview", waiting.text)
        self.assertEqual((await c.head("/")).status_code, 503)

    async def test_only_visions_frame_is_answered(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        for host in (f"127.0.0.1:{p.port}", f"localhost:{p.port}", f"evil.example:{p.port}", f"p{'0' * 26}.localhost:{p.port}", f"{p.name}.evil.example"):
            r = await self.client(p, host).get("/", headers=NAV)
            self.assertEqual(r.status_code, 403, host)
            self.assertNotIn("Hello", r.text)
        self.assertEqual((await self.client(p, f"{p.name}.localhost:{p.port}").get("/")).status_code, 200)  # the app where its window is no site

    async def test_a_browser_comes_in_with_a_ticket_once(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        c = self.client(p, f"192.168.1.20:{p.port}")
        ticket = self.previews.ticket(p)
        entered = await c.get(f"{preview.PREFIX}/enter", params={"t": ticket, "to": "/echo?x=1"})
        self.assertEqual(entered.status_code, 302)
        self.assertEqual(entered.headers["location"], "/echo?x=1")
        self.assertIn("HttpOnly", entered.headers["set-cookie"])
        self.assertEqual((await c.get("/echo")).status_code, 200)  # the cookie it was given
        again = httpx.AsyncClient(base_url=f"http://127.0.0.1:{p.port}", trust_env=False, headers={"Host": f"192.168.1.20:{p.port}"})
        self.addAsyncCleanup(again.aclose)
        self.assertEqual((await again.get(f"{preview.PREFIX}/enter", params={"t": ticket})).status_code, 403)
        self.assertEqual((await again.get(f"{preview.PREFIX}/enter", params={"t": "guess"})).status_code, 403)
        other = await self.previews.open("c2", f"http://localhost:{port}")
        self.assertEqual((await again.get(f"{preview.PREFIX}/enter", params={"t": self.previews.ticket(other)})).status_code, 403)
        # …and never to somewhere else
        bad = await c.get(f"{preview.PREFIX}/enter", params={"t": self.previews.ticket(p), "to": "//evil.example/"})
        self.assertEqual(bad.headers["location"], "/")

    async def test_the_pages_socket_is_joined_to_the_sites(self):
        from websockets.asyncio.client import connect

        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        ours = f"http://{p.name}.tauri.localhost:{p.port}"
        async with connect(f"ws://127.0.0.1:{p.port}/hmr?token=t", additional_headers={"Host": f"{p.name}.tauri.localhost:{p.port}"},
                           origin=ours, subprotocols=["vite-hmr"], proxy=None) as ws:
            self.assertEqual(ws.subprotocol, "vite-hmr")
            self.assertEqual(json.loads(await ws.recv()), {"origin": f"http://localhost:{port}", "path": "/hmr"})
            await ws.send("ping")
            self.assertEqual(await ws.recv(), "PING")
            await ws.send(b"\x01\x02")
            self.assertEqual(await ws.recv(), b"\x02\x01")
        from websockets.exceptions import InvalidStatus

        with self.assertRaises(InvalidStatus):
            async with connect(f"ws://127.0.0.1:{p.port}/hmr", proxy=None):
                pass

    async def test_another_port_of_this_computer_is_reached_as_the_site_would(self):
        port, api = await self.serve(), await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        c = self.client(p)
        base = f"{preview.PREFIX}/port/{api}"
        self.assertEqual((await c.get(f"{base}/api/open")).json(), {"ok": True})
        mine = await c.get(f"{base}/api/mine", headers={"Origin": f"http://{p.name}.tauri.localhost:{p.port}"})
        self.assertEqual(mine.text, f"http://localhost:{port}")  # the API sees the page it was written for
        self.assertNotIn("access-control-allow-origin", mine.headers)
        closed = await c.get(f"{base}/api/closed")  # what the browser wouldn't let the page read stays unread
        self.assertEqual(closed.status_code, 403)
        self.assertNotIn("secret", closed.text)
        self.assertEqual((await c.get(f"{preview.PREFIX}/port/8765/health")).status_code, 404)  # never Vision itself
        self.assertEqual((await c.get(f"{preview.PREFIX}/port/{p.port}/")).status_code, 404)

    async def test_the_port_answers_as_soon_as_the_preview_is_announced(self):
        """Whoever hears of a preview may ask for it at once: it is listening, and its server up, before `open` returns
        (a port that is only bound refuses on Linux)."""
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        self.assertTrue(p.server.started)
        reader, writer = await asyncio.open_connection("127.0.0.1", p.port)  # no turn of the loop in between
        writer.write(f"GET /echo HTTP/1.1\r\nHost: {p.name}.tauri.localhost\r\nConnection: close\r\n\r\n".encode())
        self.assertTrue((await asyncio.wait_for(reader.read(), 5)).startswith(b"HTTP/1.1 200"))
        writer.close()

    async def test_one_for_a_chat_and_it_is_told(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        self.assertEqual(self.changes[-1], ("c1", p.view()))
        same = await self.previews.open("c1", f"localhost:{port}/docs")
        self.assertIs(same, p)
        self.assertEqual(self.changes[-1][1]["path"], "/docs")
        with tempfile.TemporaryDirectory() as tmp:
            moved = await self.previews.open("c1", tmp)
            self.assertNotEqual(moved.id, p.id)
            self.assertEqual(self.previews.of("c1").kind, "folder")
            self.assertTrue(await self.previews.close("c1"))
        self.assertEqual(self.changes[-1], ("c1", None))
        self.assertFalse(await self.previews.close("c1"))
        with self.assertRaises(httpx.ConnectError):
            await self.client(p).get("/")

    async def test_previews_come_back_after_a_restart(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        await self.previews.open("gone", f"http://localhost:{port}")
        self.previews.moved(p, "/docs/intro")
        await self.previews.close_all()
        again = Previews(state=self.previews.state, log=lambda *_: None)
        self.addAsyncCleanup(again.close_all)
        await again.restore({"c1"})
        back = again.of("c1")
        self.assertEqual((back.target, back.path), (f"http://localhost:{port}", "/docs/intro"))
        self.assertIsNone(again.of("gone"))
        self.assertEqual((await self.client(back).get("/echo")).status_code, 200)

    async def test_a_window_elsewhere_reaches_it_through_a_tunnel(self):
        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        sent: asyncio.Queue = asyncio.Queue()
        got = bytearray()
        done = asyncio.Event()

        async def take(data: bytes) -> None:
            got.extend(data)
            if b"\"headers\"" in got:
                done.set()

        job = asyncio.create_task(preview.tunnel(self.previews, p, sent.get, take))
        await sent.put(f"GET /echo HTTP/1.1\r\nHost: {p.name}.tauri.localhost:9\r\nConnection: close\r\n\r\n".encode())
        await asyncio.wait_for(done.wait(), 5)
        await sent.put(None)
        await asyncio.wait_for(job, 5)
        self.assertTrue(got.startswith(b"HTTP/1.1 200"))


class Relays(Case):
    async def test_the_website_carries_a_preview_of_another_computer(self):
        """A browser only reaches the website (vision/web.py): the preview of a computer behind it answers on a port of
        the website's host, each connection carried over that computer's API."""
        from vision import web

        port = await self.serve()
        p = await self.previews.open("c1", f"http://localhost:{port}")
        api = FastAPI()

        @api.websocket("/previews/{pid}/tunnel")
        async def route(ws: WebSocket, pid: str):  # as vision/server.py has it
            await ws.accept()
            if ws.headers.get("authorization") != "Bearer far-key" or pid != p.id:
                await ws.close(code=4401)
                return

            async def heard():
                m = await ws.receive()
                return m.get("bytes") if m["type"] == "websocket.receive" else None

            with contextlib.suppress(Exception):
                await preview.tunnel(self.previews, p, heard, ws.send_bytes)
                await ws.close()

        far = await self.serve(api)
        gateway = web.Gateway(lambda: "k" * 20, state=Path(self.tmp.name) / "web.json")
        self.addCleanup(gateway.drop_relays)
        computer = {"id": "far", "url": f"http://127.0.0.1:{far}", "token": "far-key"}
        relay = await gateway.relay(computer, p.id, "127.0.0.1")
        self.assertEqual(await gateway.relay(computer, p.id, "127.0.0.1"), relay)
        async with httpx.AsyncClient(trust_env=False, base_url=f"http://127.0.0.1:{relay}") as c:
            self.assertEqual((await c.get("/")).status_code, 403)  # the preview's own refusal: the port is no way in by itself
            entered = await c.get(f"{preview.PREFIX}/enter", params={"t": self.previews.ticket(p)})
            self.assertEqual(entered.status_code, 302)
            page = await c.get("/", headers=NAV)
            self.assertIn("Hello", page.text)
            self.assertIn("data-vision-preview", page.text)
            self.assertEqual((await c.get("/style.css")).text, "body { color: red }")
        refused = await gateway.relay({**computer, "id": "stranger", "token": "wrong"}, p.id, "127.0.0.1")
        async with httpx.AsyncClient(trust_env=False) as c:
            with self.assertRaises(httpx.HTTPError):
                await c.get(f"http://127.0.0.1:{refused}/")
            gateway.drop_relays("far")  # the computer was forgotten
            with self.assertRaises(httpx.ConnectError):
                await c.get(f"http://127.0.0.1:{relay}/")
        self.assertEqual(list(gateway.relays), [("stranger", p.id)])

    async def test_the_key_goes_only_where_the_computer_proved_itself(self):
        """Each connection asks proven.py first: unproven, nothing is dialled; proven, it goes to the address given."""
        from unittest.mock import patch

        from vision import proven, web

        keys: list = []
        api = FastAPI()

        @api.websocket("/previews/{pid}/tunnel")
        async def route(ws: WebSocket, pid: str):
            keys.append(ws.headers.get("authorization"))
            await ws.accept()
            await ws.close()

        far = await self.serve(api)
        gateway = web.Gateway(lambda: "k" * 20, state=Path(self.tmp.name) / "web.json")
        self.addCleanup(gateway.drop_relays)
        computer = {"id": "far", "url": f"http://127.0.0.1:{far}", "token": "far-key"}
        relay = await gateway.relay(computer, "abcdef", "127.0.0.1")
        asked: list = []

        async def knock(way) -> None:
            with patch.object(proven, "route", lambda url, key, **_: asked.append((url, key)) or way):
                async with httpx.AsyncClient(trust_env=False) as c:
                    with self.assertRaises(httpx.HTTPError):
                        await c.get(f"http://127.0.0.1:{relay}/")

        await knock(None)
        self.assertEqual((asked, keys), ([(f"ws://127.0.0.1:{far}/previews/abcdef/tunnel", "far-key")], []))
        # Saved under an address nothing answers at, proven to be at another: only the second is dialled.
        gateway.drop_relays()
        relay = await gateway.relay({**computer, "url": "http://127.0.0.1:9"}, "abcdef", "127.0.0.1")
        await knock(proven.Route(f"ws://127.0.0.1:{far}/previews/abcdef/tunnel"))
        self.assertEqual(keys, ["Bearer far-key"])


class Folders(Case):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.root = Path(self.tmp.name).resolve() / "site"
        (self.root / "css").mkdir(parents=True)
        (self.root / "index.html").write_text("<!doctype html><html><head><link rel=\"stylesheet\" href=\"css/a.css\"></head><body>Home</body></html>")
        (self.root / "about.html").write_text("<h1>About</h1>")
        (self.root / "css" / "a.css").write_text("body{}")
        (self.root / "app.js").write_text("export const a = 1;")
        (self.root / "clip.bin").write_bytes(bytes(range(100)))
        (Path(self.tmp.name) / "secret.txt").write_text("not yours")

    async def test_plain_files_are_served_with_the_right_types(self):
        p = await self.previews.open("c1", str(self.root))
        c = self.client(p)
        home = await c.get("/", headers=NAV)
        self.assertIn("data-vision-preview", home.text)
        self.assertIn('"live": true', home.text)
        self.assertEqual(home.headers["cache-control"], "no-store")
        self.assertIn("<h1>About</h1>", (await c.get("/about", headers=NAV)).text)  # as static hosts have it
        self.assertTrue((await c.get("/app.js")).headers["content-type"].startswith("text/javascript"))
        self.assertTrue((await c.get("/css/a.css")).headers["content-type"].startswith("text/css"))
        self.assertEqual((await c.get("/missing.png")).status_code, 404)
        self.assertIn("Home", (await c.get("/some/route", headers=NAV)).text)  # an app's own routes get its one page
        self.assertEqual((await c.post("/")).status_code, 405)

    async def test_a_folders_page_asks_another_port_as_nobody(self):
        api = await self.serve()
        p = await self.previews.open("c1", str(self.root))
        c = self.client(p)
        ours = f"http://{p.name}.tauri.localhost:{p.port}"
        self.assertEqual((await c.get(f"{preview.PREFIX}/port/{api}/api/open")).json(), {"ok": True})  # shared with anyone
        # A page of plain files has no address of its own for an API to know it by.
        mine = await c.get(f"{preview.PREFIX}/port/{api}/api/mine", headers={"Origin": ours, "Referer": ours + "/"})
        self.assertEqual(mine.status_code, 403)
        seen = await c.get(f"{preview.PREFIX}/port/{api}/echo", headers={"Origin": ours, "Referer": ours + "/"})
        self.assertEqual(seen.status_code, 403)  # an API that says nothing about sharing isn't read

    async def test_nothing_outside_the_folder(self):
        p = await self.previews.open("c1", str(self.root))
        c = self.client(p)
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/css/../../secret.txt", "/..%5csecret.txt"):
            r = await c.get(path)
            self.assertNotIn("not yours", r.text, path)

    async def test_a_credential_in_the_folder_is_not_served(self):
        for name in (".env", ".env.local", "server.key"):
            (self.root / name).write_text("hush")
        p = await self.previews.open("c1", str(self.root))
        c = self.client(p)
        for name in (".env", ".env.local", "server.key", "css/../.env"):
            r = await c.get(f"/{name}")
            self.assertEqual(r.status_code, 404, name)
            self.assertNotIn("hush", (await c.get(f"/{name}", headers=NAV)).text, name)

    async def test_a_part_of_a_file(self):
        p = await self.previews.open("c1", str(self.root))
        c = self.client(p)
        part = await c.get("/clip.bin", headers={"Range": "bytes=10-19"})
        self.assertEqual((part.status_code, part.content, part.headers["content-range"]), (206, bytes(range(10, 20)), "bytes 10-19/100"))
        self.assertEqual((await c.get("/clip.bin", headers={"Range": "bytes=-5"})).content, bytes(range(95, 100)))
        self.assertEqual((await c.get("/clip.bin", headers={"Range": "bytes=200-"})).status_code, 416)

    async def test_the_page_is_told_when_a_file_changes(self):
        from websockets.asyncio.client import connect

        p = await self.previews.open("c1", str(self.root))
        async with connect(f"ws://127.0.0.1:{p.port}{preview.PREFIX}/live", additional_headers={"Host": f"{p.name}.tauri.localhost:{p.port}"}, proxy=None) as ws:
            await asyncio.sleep(0.6)
            (self.root / "css" / "a.css").write_text("body{color:red}")
            self.assertEqual(json.loads(await asyncio.wait_for(ws.recv(), 5)), {"changed": ["css/a.css"]})
            (self.root / "new.html").write_text("new")
            self.assertEqual(json.loads(await asyncio.wait_for(ws.recv(), 5)), {"changed": ["new.html"]})


if __name__ == "__main__":
    unittest.main()
