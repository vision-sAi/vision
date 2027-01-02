"""Live preview: the website a chat is working on, shown beside the chat, where the user can point at things.

`vision preview http://localhost:5173` (or a folder of plain files), run by the chat's model in its shell, opens one
for that chat. The apps show it in a frame next to the conversation; a click in it picks an element, and what was
picked goes with the user's next message, so "make this bigger" says what "this" is.

A preview has an address of its own: a port on this computer that answers exactly as the site does. Same paths, so
a page's absolute addresses, its service worker and its hot-reload socket all work as written; nothing is rewritten
but what would stop it from being shown in a frame, and the one script that lets the user point (preview_agent.js).
The port answers only to Vision's own frame:

- a desktop app asks for it under the preview's private host name, `<name>.localhost` (a name nobody else knows;
  every browser engine takes `*.localhost` to be this computer);
- a browser, which reaches Vision at an address of its own, first trades a ticket from the API (POST
  /previews/{id}/ticket, one use, a minute) for a cookie at `/__vision_preview__/enter`.

A window on another computer reaches the port through a tunnel: the bytes of each connection go over a WebSocket
of the API (`/previews/{id}/tunnel`), so the site is one HTTP server whoever looks at it.

Only sites on this computer are shown (loopback addresses): the preview is of what the chat runs here, never a
way to reach the network through Vision.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import http.cookiejar
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

PREFIX = "/__vision_preview__"
COOKIE = "__vision_preview_"
GATEWAY_COOKIE = "vision_web_session"  # the website's own (web.py): never a previewed site's business
TICKET_S = 60
HTML_LIMIT = 24 * 1024 * 1024  # a page larger than this is passed on as it is
BODY_LIMIT = 16 * 1024 * 1024  # a request body up to this is sent whole; a larger one as it arrives
HOP = {b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization", b"proxy-connection", b"te", b"trailer",
       b"transfer-encoding", b"upgrade"}
SKIPPED = {"node_modules", "__pycache__"}  # folders a plain site's files never live in
WATCH_FILES = 4000
# Windows keeps file types in the registry, where .js is often text/plain: a module script then doesn't run.
TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
         ".map": "application/json", ".svg": "image/svg+xml", ".wasm": "application/wasm", ".webmanifest": "application/manifest+json",
         ".txt": "text/plain; charset=utf-8", ".xml": "application/xml", ".ico": "image/x-icon", ".png": "image/png",
         ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif",
         ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".mp4": "video/mp4",
         ".webm": "video/webm", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".pdf": "application/pdf"}
AGENT = Path(__file__).with_name("preview_agent.js").read_text(encoding="utf-8")


class PreviewError(ValueError):
    """Why a preview can't be opened, in words for the model to pass on."""


# ---------------------------------------------------------------- what is shown
def loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified  # 0.0.0.0: what a dev server prints when it listens everywhere


def read_target(target: str, workdir: str = "") -> tuple[str, str, str]:
    """(kind, target, first path) of what the model asked to show: a site ("http://localhost:5173"), given as an address,
    as `localhost:5173` or as a bare port, or a folder of files (an .html file opens its folder at that page)."""
    target = target.strip().strip("\"'")
    if not target:
        raise PreviewError("Say what to show: the dev server's address (http://localhost:5173), its port, or a folder of files.")
    if target.isdigit():
        target = f"http://localhost:{target}"
    elif re.match(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d+)?(/|$)", target, re.I):
        target = "http://" + target
    if re.match(r"^https?://", target, re.I):
        url = urlsplit(target)
        try:
            port = url.port
        except ValueError:
            port = -1
        if not url.hostname or port == -1 or url.username or url.password:
            raise PreviewError(f"{target} isn't an address the preview can open.")
        if not loopback(url.hostname):
            raise PreviewError("The live preview shows a site running on this computer (localhost). "
                               f"{url.hostname} is somewhere else: give the user that link instead.")
        if url.scheme.lower() == "https":
            raise PreviewError("The live preview opens a dev server over plain http. Start it without HTTPS, or give its http address.")
        host = "localhost" if url.hostname in ("0.0.0.0", "::") else url.hostname
        host = f"[{host}]" if ":" in host else host
        path = (url.path or "/") + (f"?{url.query}" if url.query else "")
        return "site", f"http://{host}:{port or 80}", path
    path = Path(os.path.expanduser(target))
    if not path.is_absolute():
        path = Path(workdir or os.getcwd()) / path
    path = path.resolve()
    if path.is_file():
        return "folder", str(path.parent), "/" + path.name
    if path.is_dir():
        return "folder", str(path), "/"
    raise PreviewError(f"There is no folder or file at {path}. For a dev server, give its address or port.")


@dataclass
class Preview:
    id: str
    chat: str
    kind: str    # "site": a server on this computer · "folder": plain files, served from here
    target: str  # http://localhost:5173 · C:\…\site
    path: str = "/"  # where in it the user last was
    name: str = field(default_factory=lambda: "p" + secrets.token_hex(13))  # its private host name's first label
    port: int = 0
    opened: float = field(default_factory=time.time)
    sessions: set = field(default_factory=set)  # cookies traded for tickets (a browser's way in)
    site: object = None
    server: object = None
    task: object = None

    @property
    def title(self) -> str:
        return urlsplit(self.target).netloc if self.kind == "site" else Path(self.target).name or self.target

    def view(self) -> dict:
        return {"id": self.id, "chat": self.chat, "kind": self.kind, "target": self.target, "title": self.title,
                "path": self.path, "name": self.name, "port": self.port}


# ---------------------------------------------------------------- the page, as it is passed on
def amend_csp(value: str, allow: str) -> str:
    """A page's Content-Security-Policy with two things changed: it may be shown in Vision's frame, and the script that
    lets the user point (`allow`: its 'sha256-…') may run. Everything else holds as the site wrote it."""
    policies = []
    for policy in value.split(","):
        rules: list[list[str]] = [r.split() for r in policy.split(";") if r.strip()]
        rules = [r for r in rules if r[0].lower() != "frame-ancestors"]
        by = {r[0].lower(): r for r in rules}

        def let(rule: list[str]) -> None:
            sources = [s.lower() for s in rule[1:]]
            listed = any(s.startswith(("'nonce-", "'sha256-", "'sha384-", "'sha512-")) for s in sources)
            if "'unsafe-inline'" in sources and not listed:
                return  # it runs already, and a hash beside it would turn the page's own inline scripts off
            rule[1:] = [s for s in rule[1:] if s.lower() != "'none'"] + [allow]

        if "script-src-elem" in by:
            let(by["script-src-elem"])
        if "script-src" in by:
            let(by["script-src"])
        elif "script-src-elem" not in by and "default-src" in by:
            rule = ["script-src", *by["default-src"][1:]]
            let(rule)
            rules.append(rule)
        # …and may ask its own address, where the script finds another port of this computer and a folder's changes.
        if "connect-src" in by:
            if "'self'" not in [s.lower() for s in by["connect-src"][1:]]:
                by["connect-src"][1:] = [s for s in by["connect-src"][1:] if s.lower() != "'none'"] + ["'self'"]
        elif "default-src" in by and "'self'" not in [s.lower() for s in by["default-src"][1:]]:
            rules.append(["connect-src", *[s for s in by["default-src"][1:] if s.lower() != "'none'"], "'self'"])
        if rules:
            policies.append("; ".join(" ".join(r) for r in rules))
    return ", ".join(policies)


def insert_at(html: bytes) -> int:
    """Where the script goes: first in the page, so that it is there before anything of the page's runs, and before a
    <meta> policy that would stop it."""
    pattern = re.compile(rb"\s*(?:<!--.*?-->|<!doctype[^>]*>|<html(?:\s[^>]*)?>|<head(?:\s[^>]*)?>)", re.I | re.S)
    at = 3 if html.startswith(b"\xef\xbb\xbf") else 0
    while (m := pattern.match(html, at)) and m.end() > at:
        at = m.end()
        if m.group(0).lstrip()[:5].lower() == b"<head":
            break
    return at


def inject(html: bytes, script: str) -> bytes:
    wide = "utf-16-le" if html.startswith(b"\xff\xfe") else "utf-16-be" if html.startswith(b"\xfe\xff") else ""
    if wide:  # the tags aren't ASCII bytes there
        text = html[2:].decode(wide, "replace")
        at = insert_at(text.encode("utf-8"))
        at = len(text.encode("utf-8")[:at].decode("utf-8"))
        return html[:2] + (text[:at] + script + text[at:]).encode(wide)
    at = insert_at(html)
    return html[:at] + script.encode() + html[at:]


def navigating(headers: dict) -> bool:
    """The request is for a page to show (and so gets the script), not one a script fetches a piece of."""
    dest, mode = headers.get("sec-fetch-dest", ""), headers.get("sec-fetch-mode", "")
    if dest:
        return dest in ("document", "iframe", "frame")
    if mode:
        return mode == "navigate"
    if headers.get("hx-request") or headers.get("x-requested-with"):
        return False
    return "text/html" in headers.get("accept", "")


def waiting_page(target: str) -> bytes:
    """Shown while nothing answers at the address: it looks again every second and loads the site once it is up."""
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>Waiting…</title><style>"
        "html,body{height:100%;margin:0}body{display:grid;place-items:center;font:14px/1.5 system-ui,sans-serif;"
        "background:#17151f;color:#b9b4c9}b{color:#f2f0f7;font-weight:600}p{margin:6px 0;text-align:center}"
        ".dot{display:inline-block;width:6px;height:6px;margin:0 3px;border-radius:50%;background:#7c6cff;animation:b 1.2s infinite}"
        ".dot:nth-child(2){animation-delay:.2s}.dot:nth-child(3){animation-delay:.4s}@keyframes b{0%,80%,100%{opacity:.25}40%{opacity:1}}"
        "</style></head><body><div><p><span class=\"dot\"></span><span class=\"dot\"></span><span class=\"dot\"></span></p>"
        f"<p>Waiting for <b>{target}</b></p><p>It shows here as soon as it answers.</p></div>"
        "<script>setInterval(function(){fetch(location.href,{method:'HEAD',cache:'no-store'}).then(function(r){"
        "if(r.status!==503)location.reload()}).catch(function(){})},1000)</script></body></html>"
    ).encode()


def refusal_page() -> bytes:
    return ("<!doctype html><meta charset=\"utf-8\"><title>Vision preview</title><body style=\"font:14px system-ui;padding:2rem\">"
            "<p>This is a Vision live preview. It opens beside its chat in Vision, not on its own.</p>").encode()


# ---------------------------------------------------------------- a site's cookies, kept for a frame that can't
class Jar:
    """A site's cookies, kept here instead of in the browser.

    The desktop app's window on macOS and Linux isn't a website (`tauri://`), so the frame beside the chat is another
    site's frame in it, and a browser engine refuses such a frame the cookies a site sets by default: a login would
    never stick. There the preview takes the site's Set-Cookie itself and sends the cookies back with each request,
    and `document.cookie` in the page reads and writes the same jar (preview_agent.js)."""

    def __init__(self):
        self.kept: dict[tuple[str, str], dict] = {}  # (name, path) -> {value, until, hidden}

    @staticmethod
    def _under(path: str) -> str:
        """The folder of a request's path: where a cookie with no Path of its own belongs."""
        path = path.split("?")[0]
        return path[: path.rfind("/")] or "/" if path.startswith("/") and path.count("/") > 1 else "/"

    def put(self, line: str, path: str, script: bool = False) -> None:
        """One Set-Cookie line, or what a page assigned to document.cookie (`script`: it can't touch an HttpOnly one)."""
        first, *rest = line.split(";")
        name, eq, value = first.strip().partition("=")
        if not eq or not name.strip():
            return
        name, at, until, hidden = name.strip(), self._under(path), None, False
        for part in rest:
            key, _, arg = part.strip().partition("=")
            key, arg = key.strip().lower(), arg.strip()
            if key == "path" and arg.startswith("/"):
                at = arg
            elif key == "max-age":
                with contextlib.suppress(ValueError):
                    until = time.time() + int(arg)
            elif key == "expires" and until is None:
                with contextlib.suppress(TypeError, ValueError, IndexError):
                    from email.utils import parsedate_to_datetime

                    until = parsedate_to_datetime(arg).timestamp()
            elif key == "httponly":
                hidden = not script
        old = self.kept.get((name, at))
        if script and old is not None and old["hidden"]:
            return
        if until is not None and until <= time.time():
            self.kept.pop((name, at), None)
        else:
            self.kept[(name, at)] = {"value": value.strip(), "until": until, "hidden": hidden}

    def read(self, path: str, script: bool = False) -> str:
        """The Cookie header for a request to `path`, or what document.cookie reads there (`script`)."""
        path, now, found = path.split("?")[0] or "/", time.time(), []
        for (name, at), c in list(self.kept.items()):
            if c["until"] is not None and c["until"] <= now:
                del self.kept[(name, at)]
            elif (path == at or path.startswith(at if at.endswith("/") else at + "/")) and not (script and c["hidden"]):
                found.append((len(at), f"{name}={c['value']}"))
        return "; ".join(pair for _, pair in sorted(found, key=lambda f: -f[0]))


class _Forgetful(http.cookiejar.CookiePolicy):
    """No cookie is taken from an answer or added to a request."""

    netscape, rfc2965, hide_cookie2 = True, False, False

    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False

    def domain_return_ok(self, domain, request):
        return False

    def path_return_ok(self, path, request):
        return False


# ---------------------------------------------------------------- one preview's own HTTP server
class Site:
    """The ASGI application behind a preview's port."""

    def __init__(self, preview: Preview, previews: "Previews"):
        self.preview = preview
        self.previews = previews
        self.origin = preview.target if preview.kind == "site" else ""
        self.bases: dict[str, str] = {}  # a site's address → the one that answers: `localhost` may be ::1 or 127.0.0.1
        self.client = None
        self.live: set = set()  # sockets of pages of a folder, told when a file changes
        self.jar = Jar()  # the site's cookies, for a frame whose browser won't keep them (`kept`)
        self.watcher = None
        config = json.dumps({"id": preview.id, "port": urlsplit(preview.target).port if preview.kind == "site" else 0,
                             "live": preview.kind == "folder"})
        code = AGENT.replace("/*CONFIG*/{}", config)
        self.script = f"<script data-vision-preview>{code}</script>"
        self.allow = "'sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode() + "'"

    async def close(self) -> None:
        if self.watcher:
            self.watcher.cancel()
        for ws in list(self.live):
            with contextlib.suppress(Exception):
                await ws({"type": "websocket.close", "code": 1001})
        if self.client is not None:
            await self.client.aclose()

    # ------------------------------------------------------------ who may ask
    def _host_name(self, headers: dict) -> str:
        host = headers.get("host", "").rsplit(":", 1)[0].lower() if not headers.get("host", "").endswith("]") else ""
        for tail in (".tauri.localhost", ".localhost"):
            if host.endswith(tail):
                return host[: -len(tail)]
        return ""

    def kept(self, headers: dict) -> bool:
        """The frame is another site's in its window (the app on macOS and Linux, at `<name>.localhost`): the site's
        cookies are kept here (Jar). Under the app's own site on Windows, and in a browser at the website's own host, the
        browser keeps them as for any site."""
        host = headers.get("host", "").rsplit(":", 1)[0].lower()
        return host.endswith(".localhost") and not host.endswith(".tauri.localhost")

    def _cookies(self, headers: dict) -> dict:
        out = {}
        for part in headers.get("cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name:
                out[name] = value
        return out

    def allowed(self, headers: dict) -> bool:
        name = self._host_name(headers)
        if name and secrets.compare_digest(name.encode(), self.preview.name.encode()):
            return True
        return self._cookies(headers).get(COOKIE + self.preview.id, "") in self.preview.sessions

    # ------------------------------------------------------------ ASGI
    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        path = scope.get("path", "/")
        if scope["type"] == "websocket":
            await receive()  # websocket.connect
            if not self.allowed(headers):
                await send({"type": "websocket.close", "code": 4401})
            elif path == PREFIX + "/live":
                await self._live(receive, send)
            else:
                await self._socket(scope, headers, receive, send)
            return
        if scope["type"] != "http":
            return
        if path == PREFIX + "/enter":
            await self._enter(scope, send)
            return
        if not self.allowed(headers):
            await respond(send, 403, refusal_page(), "text/html; charset=utf-8")
            return
        try:
            if path == PREFIX + "/cookies":
                await self._script_cookies(scope, headers, receive, send)
            elif path.startswith(PREFIX + "/port/"):
                await self._forward(scope, headers, receive, send, mirrored=True)
            elif self.preview.kind == "folder":
                await self._file(scope, headers, send)
            else:
                await self._forward(scope, headers, receive, send)
        except (asyncio.CancelledError, ConnectionError):
            raise
        except Exception as e:  # noqa: BLE001  (a page that can't be had is an answer, not a crash)
            self.previews.log(f"preview {self.preview.id}: {path}: {type(e).__name__}: {e}")
            with contextlib.suppress(Exception):
                await respond(send, 502, f"The preview couldn't get this: {e}".encode(), "text/plain; charset=utf-8")

    async def _enter(self, scope, send) -> None:
        query = dict(p.partition("=")[::2] for p in scope.get("query_string", b"").decode("latin-1").split("&") if p)
        to = unquote(query.get("to", "/"))
        if not to.startswith("/") or to.startswith("//") or "\\" in to or any(ord(c) < 32 for c in to):
            to = "/"
        if not self.previews.redeem(self.preview, query.get("t", "")):
            await respond(send, 403, refusal_page(), "text/html; charset=utf-8")
            return
        session = secrets.token_urlsafe(24)
        self.preview.sessions.add(session)
        secure = "; Secure" if scope.get("scheme") == "https" else ""
        await respond(send, 302, b"", "text/plain", [
            (b"location", to.encode("latin-1", "replace")),
            (b"set-cookie", f"{COOKIE}{self.preview.id}={session}; Path=/; HttpOnly; SameSite=Lax{secure}".encode()),
        ])

    async def _script_cookies(self, scope, headers: dict, receive, send) -> None:
        """`document.cookie` of a page whose cookies are kept here: read with GET, assigned with POST (`at`: the page's path)."""
        if not self.kept(headers):
            await respond(send, 404, b"", "text/plain")
            return
        query = dict(p.partition("=")[::2] for p in scope.get("query_string", b"").decode("latin-1").split("&") if p)
        at = unquote(query.get("at", "/"))
        if scope["method"] == "POST":
            self.jar.put((await read_body(receive)).decode("utf-8", "replace")[:8192], at, script=True)
        await respond(send, 200, self.jar.read(at, script=True).encode(), "text/plain; charset=utf-8", [(b"cache-control", b"no-store")])

    # ------------------------------------------------------------ a site on this computer
    def _client(self):
        if self.client is None:
            import httpx

            self.client = httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(None, connect=4),
                                            limits=httpx.Limits(max_connections=64, max_keepalive_connections=16))
            # It passes on what each browser sends and keeps nothing of its own: a cookie remembered here would be sent
            # for every later request, whoever asked.
            self.client.cookies.jar.set_policy(_Forgetful())
        return self.client

    def _mirrored(self, path: str) -> tuple[str, str] | None:
        """(origin, path) of another port of this computer the page asked for, through `/__vision_preview__/port/3001/…`."""
        m = re.match(rf"^{re.escape(PREFIX)}/port/(\d{{1,5}})(/.*)?$", path)
        if not m or not 0 < int(m.group(1)) < 65536 or int(m.group(1)) in self.previews.own_ports():
            return None
        return f"http://localhost:{int(m.group(1))}", m.group(2) or "/"

    def _ours(self, headers: dict, scope) -> str:
        return f"{scope.get('scheme', 'http')}://{headers.get('host', '')}"

    def _outgoing(self, headers_raw, headers: dict, scope, origin: str, mirrored: bool = False, path: str = "/") -> list[tuple[str, str]]:
        """The request's headers as the site expects them: under its own address, and without what is Vision's."""
        ours, out = self._ours(headers, scope), []
        page = self.origin  # who is asking, as the site (and an API that checks) knows them; a folder of files is nobody
        for k, v in headers_raw:
            name, value = k.decode("latin-1").lower(), v.decode("latin-1")
            if k.lower() in HOP or name in ("host", "content-length", "accept-encoding"):
                continue
            if name == "cookie":
                kept = [p.strip() for p in value.split(";")
                        if p.strip() and not p.strip().startswith((COOKIE, GATEWAY_COOKIE + "="))]
                if not kept or self.kept(headers):
                    continue
                value = "; ".join(kept)
            elif name == "origin":
                value = (page or "null") if value == ours else value
            elif name == "referer" and value.startswith(ours):
                if not page:
                    continue
                value = page + value[len(ours):]
            out.append((name, value))
        out.append(("host", urlsplit(origin).netloc))
        if self.kept(headers) and (mine := self.jar.read(path)):
            out.append(("cookie", mine))
        if mirrored and not any(n == "origin" for n, _ in out):
            # The browser names the page only when it asks another address, and here it asked this one: the other port
            # still gets to know who is asking, as it would have.
            out.append(("origin", self.origin or "null"))
        # What can always be unpacked here, to put the script in: a page in brotli would be passed on unread.
        wanted = [e.strip() for e in headers.get("accept-encoding", "").split(",")]
        out.append(("accept-encoding", ", ".join(e for e in wanted if e.split(";")[0] in ("gzip", "deflate")) or "identity"))
        return out

    async def _find(self, origin: str) -> str | None:
        """Where the site answers. A dev server often listens on one of localhost's two addresses only, and a port
        nobody listens on takes Windows two seconds to say so: both are tried at once, and not for long."""
        url = urlsplit(origin)
        port = url.port or 80
        hosts = ["127.0.0.1", "::1"]
        with contextlib.suppress(ValueError):
            given = str(ipaddress.ip_address((url.hostname or "").strip("[]")))
            hosts = [given] + [h for h in hosts if h != given]

        async def knock(host: str) -> str:
            _, writer = await asyncio.open_connection(host, port)
            writer.close()
            return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"

        tasks = [asyncio.create_task(knock(h)) for h in hosts]
        try:
            for done in asyncio.as_completed(tasks, timeout=1.5):
                with contextlib.suppress(OSError):
                    self.bases[origin] = await done
                    return self.bases[origin]
        except TimeoutError:
            pass
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return None

    async def _reach(self, method: str, origin: str, path: str, headers: list, body):
        """Send it to the site, at the address that answers."""
        import httpx

        for known in (True, False):
            base = (self.bases.get(origin) if known else None) or await self._find(origin)
            if base is None:
                break
            request = self._client().build_request(method, base + path, headers=headers, content=body)
            try:
                return await self._client().send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                self.bases.pop(origin, None)  # it went away, or came back at its other address
                if not (body is None or isinstance(body, bytes)):
                    break  # what was sent can't be sent again
        raise httpx.ConnectError("nothing answers there")

    async def _forward(self, scope, headers: dict, receive, send, mirrored: bool = False) -> None:
        import httpx

        origin, path = self.origin, scope.get("raw_path", scope["path"].encode()).decode("latin-1").split("?")[0]
        if mirrored:
            found = self._mirrored(scope["path"])
            if found is None:
                await respond(send, 404, b"Not a port the preview can reach.", "text/plain; charset=utf-8")
                return
            origin, _ = found
            path = path[len(f"{PREFIX}/port/{urlsplit(origin).port}"):] or "/"
        query = scope.get("query_string", b"").decode("latin-1")
        target = path + (f"?{query}" if query else "")
        method = scope["method"]
        length = headers.get("content-length", "")
        body = None
        if length.isdigit() and 0 < int(length) <= BODY_LIMIT:
            body = await read_body(receive)
        elif (length.isdigit() and int(length) > BODY_LIMIT) or "chunked" in headers.get("transfer-encoding", ""):
            body = body_stream(receive)
        page = navigating(headers) and not mirrored and method == "GET"
        try:
            upstream = await self._reach(method, origin, target, self._outgoing(scope["headers"], headers, scope, origin, mirrored, path), body)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if page:
                await respond(send, 503, waiting_page(urlsplit(origin).netloc), "text/html; charset=utf-8",
                              [(b"cache-control", b"no-store")], self.script)
            else:
                await respond(send, 502 if mirrored else 503, b"Nothing answers there yet.", "text/plain; charset=utf-8")
            return
        try:
            kind = upstream.headers.get("content-type", "").split(";")[0].strip().lower()
            html = page and kind in ("text/html", "application/xhtml+xml") and int(upstream.headers.get("content-length") or 0) <= HTML_LIMIT
            if mirrored and not self._shared(upstream.headers):
                await respond(send, 403, b"That server doesn't share this with the page (no Access-Control-Allow-Origin for it).",
                              "text/plain; charset=utf-8")
                return
            out = self._incoming(upstream, headers, scope, origin, html, mirrored, path)
            bodiless = method == "HEAD" or upstream.status_code in (204, 304) or upstream.status_code < 200
            if html and not bodiless:
                content = inject(await upstream.aread(), self.script)
                out.append((b"content-length", str(len(content)).encode()))
                await send({"type": "http.response.start", "status": upstream.status_code, "headers": out})
                await send({"type": "http.response.body", "body": content})
                return
            await send({"type": "http.response.start", "status": upstream.status_code, "headers": out})
            if bodiless:
                await send({"type": "http.response.body", "body": b""})
                return
            gone = asyncio.create_task(left(receive))  # an event stream ends when the page goes, not when the site does
            try:
                stream = upstream.aiter_raw().__aiter__()
                while True:
                    chunk = asyncio.ensure_future(stream.__anext__())
                    await asyncio.wait({chunk, gone}, return_when=asyncio.FIRST_COMPLETED)
                    if not chunk.done():
                        chunk.cancel()
                        return
                    try:
                        data = chunk.result()
                    except StopAsyncIteration:
                        break
                    await send({"type": "http.response.body", "body": data, "more_body": True})
                await send({"type": "http.response.body", "body": b""})
            finally:
                gone.cancel()
        finally:
            await upstream.aclose()

    def _shared(self, answered) -> bool:
        """What the browser itself would have decided for a page at the site's address asking another port: only what
        that server shares with it may be read."""
        allowed = answered.get("access-control-allow-origin", "").strip()
        return allowed == "*" or (bool(self.origin) and allowed == self.origin)

    def _incoming(self, upstream, headers: dict, scope, origin: str, html: bool, mirrored: bool, path: str = "/") -> list[tuple[bytes, bytes]]:
        """The answer's headers: the site's own, but for what would keep the page out of Vision's frame."""
        out: list[tuple[bytes, bytes]] = []
        for k, v in upstream.headers.raw:
            low = k.lower()
            name, value = low.decode("latin-1"), v.decode("latin-1")
            if low in HOP or name == "x-frame-options" or (mirrored and name.startswith("access-control-")):
                continue
            if html and name in ("content-length", "content-encoding", "etag", "last-modified"):
                continue  # the page is sent unpacked, with the script in it
            if name in ("content-security-policy", "content-security-policy-report-only"):
                value = amend_csp(value, self.allow)
                if not value:
                    continue
            elif name == "location" and not mirrored:
                value = self._relocate(value, origin)
            elif name == "set-cookie":
                if self.kept(headers):
                    self.jar.put(value, path)  # kept here: the browser would refuse it in this frame
                    continue
                value = re.sub(r";\s*domain=[^;]*", "", value, flags=re.I)  # it is for this address now
            out.append((low, value.encode("latin-1", "replace")))
        return out

    def _relocate(self, location: str, origin: str) -> str:
        """A redirect to the site's own address stays in the preview."""
        to, own = urlsplit(location), urlsplit(origin)
        if to.scheme in ("http", "https") and to.hostname and loopback(to.hostname) and (to.port or 80) == (own.port or 80):
            return (to.path or "/") + (f"?{to.query}" if to.query else "") + (f"#{to.fragment}" if to.fragment else "")
        return location

    async def _socket(self, scope, headers: dict, receive, send) -> None:
        """A page's WebSocket (its hot reload, mostly), joined to the site's."""
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed, InvalidHandshake

        origin, path = self.origin, scope.get("raw_path", scope["path"].encode()).decode("latin-1").split("?")[0]
        if scope["path"].startswith(PREFIX + "/port/"):
            found = self._mirrored(scope["path"])
            if found is None:
                await send({"type": "websocket.close", "code": 1008})
                return
            origin = found[0]
            path = path[len(f"{PREFIX}/port/{urlsplit(origin).port}"):] or "/"
        elif self.preview.kind != "site":
            await send({"type": "websocket.close", "code": 1008})
            return
        query = scope.get("query_string", b"").decode("latin-1")
        extra = [(n, v) for n, v in self._outgoing(scope["headers"], headers, scope, origin, path=path)
                 if n in ("cookie", "user-agent", "accept-language", "authorization")]
        base = self.bases.get(origin) or await self._find(origin) or origin
        url = "ws://" + urlsplit(base).netloc + path + (f"?{query}" if query else "")
        try:
            upstream = await connect(url, origin=self.origin or origin, subprotocols=scope.get("subprotocols") or None,
                                     additional_headers=extra, proxy=None, open_timeout=6, max_size=64 * 1024 * 1024,
                                     compression=None)
        except (OSError, InvalidHandshake, TimeoutError):
            await send({"type": "websocket.close", "code": 1011})
            return
        await send({"type": "websocket.accept", "subprotocol": upstream.subprotocol})

        async def up() -> None:
            while True:
                m = await receive()
                if m["type"] != "websocket.receive":
                    return
                await upstream.send(m["text"] if m.get("text") is not None else m.get("bytes") or b"")

        async def down() -> None:
            async for m in upstream:
                await send({"type": "websocket.send", **({"text": m} if isinstance(m, str) else {"bytes": m})})

        tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            code = upstream.close_code if upstream.close_code and 1000 <= upstream.close_code < 5000 and upstream.close_code not in (1005, 1006) else 1000
            with contextlib.suppress(ConnectionClosed, OSError, RuntimeError):
                await upstream.close()
            with contextlib.suppress(Exception):
                await send({"type": "websocket.close", "code": code})

    # ------------------------------------------------------------ a folder of files
    def _resolve(self, path: str) -> Path | None:
        """The file at `path`. Never a credential lying in the folder (a `.env`, a key): as GET /file has it."""
        from vision.server import secret_file  # (the server imports this module)

        file = self._at(path)
        return None if file is None or secret_file(file.resolve()) else file

    def _at(self, path: str) -> Path | None:
        root = Path(self.preview.target)
        try:
            file = (root / unquote(path).lstrip("/")).resolve()
        except (OSError, ValueError):
            return None
        if not file.is_relative_to(root):
            return None
        if file.is_dir():
            file = file / "index.html"
        if file.is_file():
            return file
        if not file.suffix and (page := file.with_suffix(".html")).is_file():
            return page  # /about for about.html, as static hosts have it
        return None

    async def _file(self, scope, headers: dict, send) -> None:
        if scope["method"] not in ("GET", "HEAD"):
            await respond(send, 405, b"These are plain files.", "text/plain; charset=utf-8")
            return
        file, status = self._resolve(scope["path"]), 200
        if file is None:
            root = Path(self.preview.target)
            status = 404
            # An app with its own routes has one page for every address; a plain site may have a 404 page.
            fallback = next((p for p in (root / "404.html", root / "index.html") if p.is_file()), None)
            if fallback is None or not navigating(headers) or Path(scope["path"]).suffix:
                await respond(send, 404, b"Not found.", "text/plain; charset=utf-8")
                return
            file, status = fallback, 200 if fallback.name == "index.html" else 404
        kind = TYPES.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        extra = [(b"cache-control", b"no-store"), (b"accept-ranges", b"bytes")]
        if kind.startswith("text/html") and navigating(headers):
            data = await asyncio.to_thread(file.read_bytes)
            await respond(send, status, inject(data, self.script) if scope["method"] == "GET" else b"", kind, extra[:1])
            return
        size = file.stat().st_size
        start, end = 0, size - 1
        m = re.match(r"^bytes=(\d*)-(\d*)$", headers.get("range", ""))
        if m and (m.group(1) or m.group(2)) and size:
            start = int(m.group(1)) if m.group(1) else max(size - int(m.group(2)), 0)
            end = min(int(m.group(2)), size - 1) if m.group(1) and m.group(2) else size - 1
            if start > end or start >= size:
                await respond(send, 416, b"", kind, [(b"content-range", f"bytes */{size}".encode())])
                return
            status = 206
            extra.append((b"content-range", f"bytes {start}-{end}/{size}".encode()))
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", kind.encode()), (b"content-length", str(end - start + 1).encode()), *extra]})
        if scope["method"] == "HEAD":
            await send({"type": "http.response.body", "body": b""})
            return
        with file.open("rb") as stream:
            stream.seek(start)
            left_over = end - start + 1
            while left_over > 0:
                data = await asyncio.to_thread(stream.read, min(256 * 1024, left_over))
                if not data:
                    break
                left_over -= len(data)
                await send({"type": "http.response.body", "body": data, "more_body": True})
        await send({"type": "http.response.body", "body": b""})

    def _snapshot(self) -> dict:
        seen: dict = {}
        stack = [self.preview.target]
        while stack and len(seen) < WATCH_FILES:
            try:
                entries = list(os.scandir(stack.pop()))
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith(".") or entry.name in SKIPPED:
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    else:
                        info = entry.stat()
                        seen[entry.path] = (info.st_mtime_ns, info.st_size)
                except OSError:
                    continue
        return seen

    async def _watch(self) -> None:
        """While a page of the folder is open: what changed in it, said to the page twice a second at most."""
        before = await asyncio.to_thread(self._snapshot)
        while self.live:
            await asyncio.sleep(0.4)
            now = await asyncio.to_thread(self._snapshot)
            changed = [p for p in now.keys() | before.keys() if now.get(p) != before.get(p)]
            before = now
            if not changed:
                continue
            root = Path(self.preview.target)
            names = [Path(p).relative_to(root).as_posix() for p in changed][:50]
            for ws in list(self.live):
                with contextlib.suppress(Exception):
                    await ws({"type": "websocket.send", "text": json.dumps({"changed": names})})
        self.watcher = None

    async def _live(self, receive, send) -> None:
        await send({"type": "websocket.accept"})
        if self.preview.kind != "folder":
            await send({"type": "websocket.close", "code": 1000})
            return
        self.live.add(send)
        if self.watcher is None:
            self.watcher = asyncio.create_task(self._watch())
        try:
            while (await receive())["type"] == "websocket.receive":
                pass
        finally:
            self.live.discard(send)


async def respond(send, status: int, body: bytes, kind: str, extra: list | None = None, script: str = "") -> None:
    """A whole answer at once. `script`: it is a page of Vision's own (the wait for a site), and carries the picker too."""
    if script:
        body = inject(body, script)
    headers = [(b"content-type", kind.encode()), (b"content-length", str(len(body)).encode()), *(extra or [])]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def read_body(receive) -> bytes:
    data = bytearray()
    while True:
        m = await receive()
        if m["type"] != "http.request":
            break
        data.extend(m.get("body", b""))
        if not m.get("more_body"):
            break
    return bytes(data)


async def body_stream(receive):
    while True:
        m = await receive()
        if m["type"] != "http.request":
            return
        if m.get("body"):
            yield m["body"]
        if not m.get("more_body"):
            return


async def left(receive) -> None:
    """Returns once the browser has gone."""
    while True:
        m = await receive()
        if m["type"] == "http.disconnect":
            return


# ---------------------------------------------------------------- all of them
class Previews:
    """The previews open on this computer, one for a chat. `changed(chat, view | None)` is told when one opens,
    moves or closes, so that the apps follow."""

    def __init__(self, host: str = "127.0.0.1", state: Path | None = None, changed=None, log=print, own_ports=()):
        self.host = host
        self.state = state
        self.changed = changed or (lambda chat, view: None)
        self.log = log
        self._own_ports = tuple(own_ports)
        self.by_chat: dict[str, Preview] = {}
        self.tickets: dict[str, tuple[str, float]] = {}

    def own_ports(self) -> set[int]:
        """Vision's own: never reached through a preview."""
        return {*self._own_ports, *(p.port for p in self.by_chat.values())}

    def of(self, chat: str) -> Preview | None:
        return self.by_chat.get(chat)

    def get(self, pid: str) -> Preview | None:
        return next((p for p in self.by_chat.values() if p.id == pid), None)

    def view_of(self, chat: str) -> dict | None:
        p = self.by_chat.get(chat)
        return p.view() if p is not None else None

    # ------------------------------------------------------------ tickets
    def ticket(self, preview: Preview) -> str:
        now = time.monotonic()
        self.tickets = {t: v for t, v in self.tickets.items() if v[1] > now}
        ticket = secrets.token_urlsafe(24)
        self.tickets[ticket] = (preview.id, now + TICKET_S)
        return ticket

    def redeem(self, preview: Preview, ticket: str) -> bool:
        pid, until = self.tickets.pop(ticket, ("", 0.0))
        return pid == preview.id and until > time.monotonic()

    # ------------------------------------------------------------ opening and closing
    async def open(self, chat: str, target: str, workdir: str = "", path: str = "") -> Preview:
        """Show `target` beside `chat`. The same thing asked again keeps the preview as it is (and its address)."""
        kind, target, first = read_target(target, workdir)
        old = self.by_chat.get(chat)
        if old is not None and (old.kind, old.target) == (kind, target):
            if first != "/" and first != old.path:
                old.path = first
                self._save()
            self.changed(chat, {**old.view(), "go": first != "/"})
            return old
        if old is not None:
            await self._stop(old)
        preview = Preview(id=secrets.token_hex(6), chat=chat, kind=kind, target=target, path=path or first)
        await self._start(preview)
        self.by_chat[chat] = preview
        self._save()
        self.changed(chat, preview.view())
        return preview

    async def close(self, chat: str) -> bool:
        preview = self.by_chat.pop(chat, None)
        if preview is None:
            return False
        await self._stop(preview)
        self._save()
        self.changed(chat, None)
        return True

    async def close_all(self) -> None:
        for preview in list(self.by_chat.values()):
            await self._stop(preview)

    def moved(self, preview: Preview, path: str) -> None:
        """The user went to another page of it: where it opens next time."""
        if path.startswith("/") and not path.startswith(PREFIX) and path != preview.path and len(path) < 2000:
            preview.path = path
            self._save()

    async def restore(self, chats) -> None:
        """After a restart: the previews of the chats that are still open, at new addresses."""
        if self.state is None:
            return
        try:
            saved = json.loads(self.state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for chat, row in saved.items() if isinstance(saved, dict) else ():
            if chat in chats and chat not in self.by_chat and isinstance(row, dict):
                try:
                    await self.open(chat, str(row.get("target", "")), path=str(row.get("path", "/")))
                except (PreviewError, OSError) as e:
                    self.log(f"preview of {chat} not reopened: {e}")
        self._save()

    def _save(self) -> None:
        if self.state is None:
            return
        rows = {chat: {"target": p.target, "path": p.path} for chat, p in self.by_chat.items()}
        try:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
        except OSError as e:
            self.log(f"previews not saved: {e}")

    async def _start(self, preview: Preview) -> None:
        import uvicorn

        class Server(uvicorn.Server):
            @contextlib.contextmanager
            def capture_signals(self):  # the process has one server that owns Ctrl-C, and this isn't it
                yield

        host = self.host
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.bind((host, 0))
        except OSError:
            sock.close()
            raise PreviewError("The preview couldn't get a port on this computer.") from None
        # Listening from here on: whoever is told of the preview may ask for it at once, before its server has taken its
        # first turn on the loop. (Linux refuses a connection to a port that is only bound; Windows lets it wait.)
        sock.listen(128)
        sock.setblocking(False)
        preview.port = sock.getsockname()[1]
        preview.site = Site(preview, self)
        config = uvicorn.Config(preview.site, log_level="warning", access_log=False, lifespan="off", server_header=False,
                                date_header=False, ws_max_size=64 * 1024 * 1024, timeout_keep_alive=30)
        preview.server = Server(config)
        preview.task = asyncio.create_task(preview.server.serve(sockets=[sock]))
        for _ in range(300):  # …and answering, by the time it is announced
            if preview.server.started or preview.task.done():
                break
            await asyncio.sleep(0.01)
        if preview.task.done():
            preview.server = preview.task = preview.site = None
            raise PreviewError("The preview's own server didn't start.")
        self.log(f"preview of {preview.target} on port {preview.port}")

    async def _stop(self, preview: Preview) -> None:
        if preview.server is not None:
            preview.server.should_exit = True
            preview.server.force_exit = True  # pages hold sockets open: they don't get to keep the port
        if preview.task is not None:
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError, Exception):
                await asyncio.wait_for(asyncio.shield(preview.task), 3)
            if not preview.task.done():
                preview.task.cancel()
        if preview.site is not None:
            await preview.site.close()
        preview.server = preview.task = preview.site = None

    # ------------------------------------------------------------ a window on another computer
    def local_address(self, preview: Preview) -> tuple[str, int]:
        host = self.host
        if host in ("0.0.0.0", ""):
            host = "127.0.0.1"
        elif host == "::":
            host = "::1"
        return host, preview.port


async def tunnel(previews: Previews, preview: Preview, receive_bytes, send_bytes) -> None:
    """One connection to a preview's port, its bytes carried by whoever calls: `receive_bytes()` gives what the far
    browser sent (None once it has hung up) and `send_bytes(data)` takes what the port answers."""
    host, port = previews.local_address(preview)
    reader, writer = await asyncio.open_connection(host, port)

    async def up() -> None:
        while (data := await receive_bytes()) is not None:
            writer.write(data)
            await writer.drain()

    async def down() -> None:
        while data := await reader.read(64 * 1024):
            await send_bytes(data)

    tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
