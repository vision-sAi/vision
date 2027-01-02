"""The shared desktop interface in a browser, with a same-origin gateway to paired computers.

Mounted by `vision serve`, or run alone with `vision web`. Pairing keys are stored on the host. A browser
has a revocable, HttpOnly session; each tab chooses its own computer. No model runs in the gateway.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import secrets
import time
from collections import deque
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from vision import __version__
from vision.config import CONFIG_DIR, write_private  # noqa: F401  (write_private: also asked for from here)

COOKIE = "vision_web_session"
SESSION_SECONDS = 30 * 24 * 3600
ANSWER_S, MERGE_S = 300, 31 * 60  # a merge may wait for a big repository or its hooks (MERGE_WAIT in lib.rs)
RELAY_IDLE_S = 30 * 60  # a preview's port here that nobody looks through is given back after this
ASSETS = Path(__file__).with_name("web_assets")
TOP_FILES = ("vision.png", "icon-192.png", "icon-512.png", "icon-maskable.png", "icon-apple.png", "manifest.webmanifest")
SECURITY = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; "
    "font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize(address: str) -> str:
    address = address.strip().rstrip("/")
    if "://" not in address:
        address = "http://" + address if ":" in address or address == "localhost" else "https://" + address
    try:
        url = urlsplit(address)
        port = url.port
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError
        if url.path or url.query or url.fragment or any(c.isspace() for c in address) or "\\" in address:
            raise ValueError
        if port is not None and not 0 < port < 65536:
            raise ValueError
        # Private LAN and tailnet addresses are intentional. Cloud metadata and unspecified targets aren't.
        try:
            ip = ipaddress.ip_address(url.hostname)
        except ValueError:
            ip = None
        if ip and (ip.is_link_local or ip.is_unspecified or ip.is_multicast):
            raise ValueError
        return urlunsplit((url.scheme, url.netloc.lower(), "", "", ""))
    except ValueError:
        raise HTTPException(400, "Use a computer's http:// or https:// address, without a path or credentials.") from None


def reachable(addresses) -> list[str]:
    """Those another computer can use: none that mean "this very computer", and each once (as `reachable` in lib.rs)."""
    out: list[str] = []
    for address in addresses:
        try:
            url = normalize(str(address or ""))
        except HTTPException:
            continue
        host = urlsplit(url).hostname or ""
        try:
            itself = ipaddress.ip_address(host).is_loopback
        except ValueError:
            itself = host == "localhost" or host.endswith(".localhost")
        if not itself and url not in out:
            out.append(url)
    return out


def api_path(path: str) -> str:
    """Never let an API path change the target host or recurse into another browser gateway."""
    decoded = path
    for _ in range(4):
        decoded = unquote(decoded)
    parts = decoded.split("/")
    if not decoded or any(p in {"", ".", ".."} for p in parts) or any(c in decoded for c in "\\?#") or any(ord(c) < 32 for c in decoded):
        raise HTTPException(400, "Invalid API path.")
    if parts[0] in {"web", "assets", "ws"} or ":" in parts[0]:
        raise HTTPException(400, "That isn't a Vision API route.")
    if parts[0] == "pairing":
        # A phone's pairing code carries the computer's own key, which a browser's session must not turn into.
        raise HTTPException(403, "A browser can't show a pairing code. Run vision pair on that computer.")
    return path


def page_scheme(request: Request | WebSocket) -> str:
    """"http" or "https" when the request comes from this website's own page, else "".

    The browser writes Origin and a page can't change it, so its host is what has to match. Its scheme says how
    the page was opened, so a proxy that ends HTTPS in front of this needn't be listed as trusted first."""
    scheme, _, host = request.headers.get("origin", "").partition("://")
    return scheme if scheme in {"http", "https"} and host and host == request.headers.get("host", "").lower() else ""


async def hang_up(ws: WebSocket, code: int, reason: str = "") -> None:
    """Close a browser's socket, which may have gone by itself a moment ago."""
    try:
        await ws.close(code=code, reason=reason)
    except (WebSocketDisconnect, RuntimeError, OSError):
        pass


async def small_body(request: Request) -> dict:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 8192:
            raise HTTPException(413, "That request is too large.")
    try:
        body = json.loads(data)
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Send a JSON object.") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "Send a JSON object.")
    return body


class Gateway:
    def __init__(self, key, *, state: Path | None = None, local: bool = False, name: str = "", assets: Path | None = None):
        self.key = key  # a function: rotating the host's pairing key invalidates existing sessions
        # Each keeps what it read in memory, so `vision serve` and `vision web` on one machine need a file each.
        self.path = state or CONFIG_DIR / ("serve_web.json" if local else "web.json")
        self.local = local
        self.name = name  # what the computer calls itself: `localhost` looks the same on every one of them
        self.assets = assets or ASSETS
        self._data: dict | None = None
        self.failures: dict[str, deque] = {}
        self.sockets: dict[str, set[WebSocket]] = {}
        self.relays: dict[tuple[str, str], dict] = {}  # (computer, preview) → the port here that carries it (`relay`)

    @property
    def data(self) -> dict:
        if self._data is None:
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                self._data = {"computers": [], "sessions": {}}
        return self._data

    def save(self) -> None:
        now = time.time()
        self.data["sessions"] = {k: v for k, v in self.data["sessions"].items() if v["expires"] > now}
        write_private(self.path, json.dumps(self.data, indent=2) + "\n")

    def wrong_key(self) -> str:
        """Why a key was refused, naming the one that isn't: every computer has its own."""
        if not self.local:
            return "That isn't this website's access key. A computer's own key, from vision pair, is for adding it once you're signed in."
        if not self.name:
            return "That isn't this computer's key. Use the one from vision pair on the computer hosting this website."
        return f"This is {self.name}'s Vision, and that isn't its key. Use the one from vision pair on {self.name}."

    def session(self, request: Request | WebSocket) -> str | None:
        cookie = request.cookies.get(COOKIE, "")
        key = digest(cookie) if cookie else ""
        session = self.data["sessions"].get(key)
        if not session or session["expires"] <= time.time() or not self.key():
            return None
        return key if secrets.compare_digest(session["owner"], digest(self.key())) else None

    def require(self, request: Request | WebSocket) -> str:
        session = self.session(request)
        if not session:
            raise HTTPException(401, "Sign in to Vision again.")
        return session

    def own_page(self, request: Request | WebSocket, session: str) -> bool:
        """Asked by this website's page. One signed in to over HTTPS isn't taken from its plain HTTP namesake."""
        scheme = page_scheme(request)
        return scheme == "https" or bool(scheme) and not self.data["sessions"][session].get("https")

    def change(self, request: Request) -> str:
        session = self.require(request)
        if not self.own_page(request, session) or request.headers.get("x-vision-web") != "1":
            raise HTTPException(403, "Open this action from the Vision website.")
        return session

    def computer(self, request: Request | WebSocket, ident: str) -> dict:
        if ident == "local" and self.local:
            # The address this connection came in on, which answers even when Vision listens on only one.
            # Never a browser-supplied Host or forwarded header.
            host, port = request.scope.get("server") or ("127.0.0.1", 8765)
            host = f"[{host}]" if ":" in host else host
            return {"id": "local", "url": f"http://{host}:{port}", "name": self.name, "token": self.key()}
        for computer in self.data["computers"]:
            if computer["id"] == ident:
                return computer
        raise HTTPException(404, "That computer isn't saved here.")

    def computers(self) -> list[dict]:
        rows = [{k: row[k] for k in ("id", "url", "name")} for row in self.data["computers"]]
        if self.local:
            rows.insert(0, {"id": "local", "url": "", "name": self.name})  # at the page's own address
        return rows

    async def relay(self, computer: dict, pid: str, host: str) -> int:
        """The port on this host that a live preview on another computer answers on. A browser only reaches the website,
        so each connection to the port is carried to that computer's preview over its API (`/previews/{pid}/tunnel`,
        preview.py), byte for byte. Who may look is the preview's own business: the page comes in with a ticket it asked
        that computer for, and anyone else gets the preview's refusal."""
        now = time.monotonic()
        for key, old in list(self.relays.items()):  # ones nobody has looked through for a while
            if not old["open"] and now - old["used"] > RELAY_IDLE_S and key != (computer["id"], pid):
                old["server"].close()
                del self.relays[key]
        entry = self.relays.get((computer["id"], pid))
        if entry is not None:
            entry["used"] = now
            return entry["port"]
        url = computer["url"].replace("https://", "wss://", 1).replace("http://", "ws://", 1) + f"/previews/{pid}/tunnel"
        headers = {"Authorization": f"Bearer {computer['token']}"}
        entry = {"port": 0, "used": now, "open": 0, "server": None}

        async def carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            from websockets.asyncio.client import connect

            entry["open"] += 1
            tasks: list = []
            try:
                # The key goes only to what has proved it is that computer (proven.py), asked for each connection.
                dial, _, secure = await way(url, computer["token"])
                async with connect(dial, additional_headers=headers, ssl=secure, proxy=None, open_timeout=10, max_size=None, compression=None) as far:
                    async def up() -> None:
                        while data := await reader.read(64 * 1024):
                            await far.send(data)

                    async def down() -> None:
                        async for data in far:
                            if isinstance(data, bytes):
                                writer.write(data)
                                await writer.drain()

                    tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            except Exception:  # noqa: BLE001  (the computer is away or the preview has closed: the page sees a dropped connection)
                pass
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                entry["open"] -= 1
                entry["used"] = time.monotonic()
                writer.close()

        entry["server"] = await asyncio.start_server(carry, host, 0)
        entry["port"] = entry["server"].sockets[0].getsockname()[1]
        self.relays[(computer["id"], pid)] = entry
        return entry["port"]

    def drop_relays(self, ident: str | None = None) -> None:
        for key in [k for k in self.relays if ident is None or k[0] == ident]:
            self.relays.pop(key)["server"].close()

    async def disconnect(self, session: str | None = None) -> None:
        clients = list(self.sockets.get(session, ())) if session else [ws for clients in self.sockets.values() for ws in clients]
        for ws in clients:
            await hang_up(ws, 4401, "Signed out")


async def way(url: str, token: str, who: str = "1"):
    """Where a saved computer's key really goes (proven.py): an http address is used only once what answers there has
    proved it is that computer, and then over its own HTTPS port. (url, what httpx takes as `verify`, its ssl context)."""
    from vision import proven

    try:
        found = await asyncio.to_thread(proven.route, url, token)
    except OSError:
        raise HTTPException(502, "Couldn't reach that computer. Check its connection and try again.", headers={"X-Vision-Unreached": who}) from None
    if found is None:
        raise HTTPException(502, "What answers at that address didn't prove it is that computer, so its key wasn't sent.",
                            headers={"X-Vision-Unreached": who})
    return found.url, found.verify, found.ssl


def mount(app: FastAPI, gateway: Gateway) -> None:
    """Add routes without changing the native clients' bearer-only API authentication."""
    app.state.web = gateway

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith(("/web/", "/assets/")):
            response.headers.update(SECURITY)
            # The page may hold one kind of frame: a chat's live preview, which answers on another port of this very host
            # (preview.py). Over HTTPS there is none: a browser won't show the preview's plain HTTP inside it.
            host = (request.url.hostname or "").lower()
            if request.url.path == "/" and re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", host):
                response.headers["Content-Security-Policy"] = SECURITY["Content-Security-Policy"] + f"; frame-src http://{host}:*"
        return response

    @app.get("/web/session")
    async def session(request: Request):
        return {"authenticated": bool(gateway.session(request)), "local": gateway.local, "name": gateway.name,
                "version": __version__}

    @app.post("/web/login")
    async def login(request: Request):
        https = page_scheme(request) == "https"
        if not page_scheme(request) or request.headers.get("x-vision-web") != "1":
            raise HTTPException(403, "Open the Vision website to sign in.")
        address = request.client.host if request.client else "unknown"
        now = time.monotonic()
        gateway.failures = {ip: times for ip, times in gateway.failures.items() if times and now - times[-1] < 60}
        attempts = gateway.failures.setdefault(address, deque(maxlen=10))
        if len(attempts) == 10 and now - attempts[0] < 60:
            raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
        body = await small_body(request)
        token = str(body.get("key", "")).strip() if isinstance(body, dict) else ""
        if not gateway.key() or not secrets.compare_digest(token.encode(), gateway.key().encode()):
            attempts.append(now)
            raise HTTPException(401, gateway.wrong_key())
        attempts.clear()
        cookie = secrets.token_urlsafe(32)
        gateway.data["sessions"][digest(cookie)] = {"owner": digest(gateway.key()), "expires": time.time() + SESSION_SECONDS,
                                                     "https": https}
        gateway.save()
        response = JSONResponse({"ok": True})
        response.set_cookie(COOKIE, cookie, max_age=SESSION_SECONDS, httponly=True,
                            secure=https, samesite="strict", path="/")
        return response

    @app.post("/web/logout")
    async def logout(request: Request):
        session = gateway.change(request)
        https = page_scheme(request) == "https"
        gateway.data["sessions"].pop(session, None)
        gateway.save()
        await gateway.disconnect(session)
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/", httponly=True, secure=https, samesite="strict")
        return response

    @app.get("/web/computers")
    async def computers(request: Request):
        gateway.require(request)
        return gateway.computers()

    @app.post("/web/computers")
    async def pair(request: Request):
        gateway.change(request)
        body = await small_body(request)
        # A pairing code can also carry the computer's address on its own network, for a host without Tailscale.
        addresses = [normalize(str(body[k])) for k in ("url", "local") if body.get(k)] or [normalize("")]
        token = str(body.get("token", "")).strip()
        name = str(body.get("name", "")).strip()[:120]
        if not token or len(token) > 4096 or not token.isascii() or any(c.isspace() or ord(c) < 32 for c in token):
            raise HTTPException(400, "Give it the computer's pairing key.")
        for url in addresses:
            try:
                try:
                    dial, verify, _ = await way(url, token)  # the key is shown only to what proves it already holds it
                except HTTPException as refused:
                    problem = HTTPException(refused.status_code, refused.detail)
                    continue
                async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(10, connect=5), verify=verify) as client:
                    check = await client.get(dial + "/health", headers={"Authorization": f"Bearer {token}"})
                if check.status_code == 401:
                    raise HTTPException(400, "That computer didn't accept the key.")
                if check.is_success and isinstance(check.json(), dict) and check.json().get("type") == "health":
                    break
                problem = HTTPException(400, "That address didn't answer as a Vision server.")
            except (httpx.HTTPError, ValueError):
                problem = HTTPException(502, "Couldn't reach Vision at that address. Check it is running and reachable from this host.")
        else:
            raise problem
        found = next((c for c in gateway.data["computers"] if c["url"] == url), None)
        if found is None:
            found = {"id": secrets.token_urlsafe(12), "url": url, "name": name, "token": token}
            gateway.data["computers"].append(found)
        else:
            found["token"] = token
            if name:
                found["name"] = name
        gateway.save()
        return {k: found[k] for k in ("id", "url", "name")}

    @app.patch("/web/computers/{ident}")
    async def rename(ident: str, request: Request):
        gateway.change(request)
        if ident == "local":
            raise HTTPException(400, "This computer uses the host's name.")
        computer = gateway.computer(request, ident)
        body = await small_body(request)
        computer["name"] = str(body.get("name", "")).strip()[:120]
        gateway.save()
        return {"ok": True}

    @app.delete("/web/computers/{ident}")
    async def forget(ident: str, request: Request):
        gateway.change(request)
        if ident == "local":
            raise HTTPException(400, "To leave this Vision, sign out of the website.")
        gateway.data["computers"] = [c for c in gateway.data["computers"] if c["id"] != ident]
        gateway.save()
        gateway.drop_relays(ident)
        # An already-open connection must not keep access to a forgotten key.
        for clients in list(gateway.sockets.values()):
            for ws in list(clients):
                if ws.path_params.get("ident") == ident:
                    await hang_up(ws, 4404, "Computer forgotten")
        return {"ok": True}

    async def ask(computer: dict, who: str, method: str, path: str, body: dict | None = None) -> dict:
        """What a computer answers. Its no is passed on; where none came, the error says from whom (`who`)."""
        local = computer["id"] == "local"
        dial, verify, _ = (computer["url"], True, None) if local else await way(computer["url"], computer["token"], who)
        try:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(ANSWER_S, connect=10), verify=verify,
                                         transport=httpx.ASGITransport(app=app) if local else None) as client:
                answer = await client.request(method, f"{dial}/{path}", json=body, headers={"Authorization": f"Bearer {computer['token']}"})
                said = answer.json() if answer.content else {}
        except (httpx.HTTPError, OSError, ValueError):
            raise HTTPException(502, "Couldn't reach that computer. Check its connection and try again.", headers={"X-Vision-Unreached": who}) from None
        if not answer.is_success:
            raise HTTPException(answer.status_code, said.get("detail") if isinstance(said, dict) and said.get("detail") else f"HTTP {answer.status_code}")
        return said if isinstance(said, dict) else {}

    @app.post("/web/link")
    async def link(request: Request):
        """Let the Conductor of one saved computer (`home`) work on another (`other`) too: what the first answers. The key of the
        other goes from here to there and never to the page (as `link_computers` in lib.rs)."""
        gateway.change(request)
        body = await small_body(request)
        home, other = (gateway.computer(request, str(body.get(k) or "")) for k in ("home", "other"))
        pairing = await ask(other, "other", "GET", "pairing")
        urls = reachable([other["url"], pairing.get("url"), pairing.get("local")])
        if not urls:
            raise HTTPException(502, "That computer can't be reached from another one.", headers={"X-Vision-Unreached": "address"})
        name = other["name"]
        return await ask(home, "home", "POST", "conductor/computers", {"urls": urls, "token": other["token"], **({"name": name} if name else {})})

    @app.post("/web/preview/{ident}/{pid}")
    async def preview_relay(ident: str, pid: str, request: Request):
        """Where a chat's live preview on a saved computer is reached from this page: `port`, on this website's own host
        (Gateway.relay). The hosting computer's own previews need none: they answer on its ports as they are."""
        gateway.change(request)
        computer = gateway.computer(request, ident)
        if ident == "local" or not re.fullmatch(r"[0-9a-f]{6,32}", pid):
            raise HTTPException(400, "That isn't a preview on another computer.")
        host = (request.scope.get("server") or ("127.0.0.1", 0))[0]
        return {"port": await gateway.relay(computer, pid, host)}

    @app.api_route("/web/api/{ident}/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy(ident: str, path: str, request: Request):
        gateway.require(request)
        if request.method not in {"GET", "HEAD"}:
            gateway.change(request)
        path = api_path(path)
        computer = gateway.computer(request, ident)
        headers = {"Authorization": f"Bearer {computer['token']}"}
        for header in ("content-type", "range", "if-range"):
            if header in request.headers:
                headers[header] = request.headers[header]
        wait = MERGE_S if request.method == "POST" and path.endswith("/merge") else ANSWER_S
        dial, verify, _ = (computer["url"], True, None) if ident == "local" else await way(computer["url"], computer["token"])
        client = httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(wait, connect=10), verify=verify,
                                   transport=httpx.ASGITransport(app=app) if ident == "local" else None)
        try:
            req = client.build_request(request.method, f"{dial}/{path}", params=request.query_params.multi_items(),
                                       headers=headers, content=request.stream())
            upstream = await client.send(req, stream=True)
        except (httpx.HTTPError, OSError):
            await client.aclose()
            raise HTTPException(502, "Couldn't reach that computer. Check its connection and try again.",
                                headers={"X-Vision-Unreached": "1"}) from None
        except BaseException:
            await client.aclose()
            raise
        if upstream.is_redirect:
            await upstream.aclose()
            await client.aclose()
            raise HTTPException(502, "That computer redirected the request. Pair using its final address.")
        headers = {h: upstream.headers[h] for h in ("content-type", "content-disposition", "content-range", "accept-ranges")
                   if h in upstream.headers}
        media = upstream.headers.get("content-type", "").split(";")[0]
        if path in {"file", "library/file"} or media in {"text/html", "image/svg+xml", "application/xhtml+xml"}:
            headers["content-disposition"] = headers.get("content-disposition", "attachment")

        async def close():
            await upstream.aclose()
            await client.aclose()

        async def content():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await close()

        return StreamingResponse(content(), status_code=upstream.status_code, headers=headers,
                                 background=BackgroundTask(close))

    @app.websocket("/web/ws/{ident}")
    async def socket(ws: WebSocket, ident: str):
        session = gateway.session(ws)
        if not session:
            await ws.close(code=4401)
            return
        if not gateway.own_page(ws, session):
            await ws.close(code=4403)
            return
        try:
            computer = gateway.computer(ws, ident)
        except HTTPException:
            await ws.close(code=4404)
            return
        await ws.accept()
        gateway.sockets.setdefault(session, set()).add(ws)
        tasks = []
        try:
            from websockets.asyncio.client import connect
            from websockets.exceptions import ConnectionClosed

            url = computer["url"].replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/ws"
            secure = None
            if ident != "local":
                try:
                    url, _, secure = await way(url, computer["token"])
                except HTTPException:
                    await hang_up(ws, 1013, "Computer unavailable")
                    return
            async with connect(url, additional_headers={"Authorization": f"Bearer {computer['token']}"}, ssl=secure,
                               proxy=None, open_timeout=10, max_size=32 * 1024 * 1024) as upstream:
                async def send():
                    while True:
                        message = await ws.receive_text()
                        if not gateway.session(ws):
                            await ws.close(code=4401)
                            return
                        await upstream.send(message)

                async def receive():
                    async for message in upstream:
                        if isinstance(message, str):
                            await ws.send_text(message)

                async def expiry():
                    while gateway.session(ws):
                        await asyncio.sleep(15)
                    await ws.close(code=4401)

                tasks = [asyncio.create_task(fn()) for fn in (send, receive, expiry)]
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
                code = 4401 if upstream.close_code == 4401 else 1013
                await ws.close(code=code)
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception as error:
            code = 4401 if isinstance(error, ConnectionClosed) and error.rcvd and error.rcvd.code == 4401 else 1013
            await hang_up(ws, code, "Key refused" if code == 4401 else "Computer unavailable")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            gateway.sockets.get(session, set()).discard(ws)
            if not gateway.sockets.get(session):
                gateway.sockets.pop(session, None)

    @app.get("/")
    async def index():
        page = gateway.assets / "index.html"
        if not page.is_file():
            return HTMLResponse("<h1>Vision browser files are missing</h1><p>In a source checkout, run "
                                "<code>cd desktop &amp;&amp; npm ci &amp;&amp; npm run build:web</code>.</p>", status_code=503)
        return FileResponse(page)

    @app.get("/assets/{path:path}")
    async def asset(path: str):
        root = (gateway.assets / "assets").resolve()
        file = (root / path).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise HTTPException(404)
        return FileResponse(file)

    # What a browser asks for at the top of the site: the icons, and how to install it as an app. By name, not by whatever is asked.
    kinds = {".png": "image/png", ".webmanifest": "application/manifest+json"}

    def top(name: str) -> None:
        @app.get(f"/{name}")
        async def file():
            return FileResponse(gateway.assets / name, media_type=kinds[Path(name).suffix])

    for name in TOP_FILES:
        top(name)


def create_app(*, key: str, state: Path | None = None, assets: Path | None = None) -> FastAPI:
    if not key or len(key) < 16:
        raise ValueError("The web access key must have at least 16 characters.")
    app = FastAPI(title="Vision Web", docs_url=None, redoc_url=None, openapi_url=None)
    mount(app, Gateway(lambda: key, state=state, assets=assets))
    return app


def serve(host: str = "127.0.0.1", port: int = 8766, proxy_ips: str = "127.0.0.1") -> None:
    import uvicorn

    key = os.environ.get("VISION_WEB_TOKEN", "").strip()
    if not key:
        path = CONFIG_DIR / "web_token"
        if not path.exists():
            write_private(path, secrets.token_urlsafe(32) + "\n")
        key = path.read_text(encoding="utf-8").strip()
        print(f"Web access key: {path} (paste its contents into the sign-in page)")
    print(f"Vision browser: http://{host}:{port}")
    uvicorn.run(create_app(key=key), host=host, port=port, proxy_headers=True, forwarded_allow_ips=proxy_ips,
                log_level="warning", ws_max_size=32 * 1024 * 1024)
