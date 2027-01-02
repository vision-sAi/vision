from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vision import web
from web_fakes import peer, running

KEY = "browser-test-access-key"
ORIGIN = {"Origin": "http://testserver", "X-Vision-Web": "1"}


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "web.json"
        self.app = web.create_app(key=KEY, state=self.state)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        # The made-up computers here are who they say they are: each address is used as it is, unless a test says
        # otherwise (`self.way`). What proven.route itself decides is tests/test_proven.py's.
        from vision import proven

        self.way = lambda url: proven.Route(url)
        routed = patch.object(proven, "route", lambda url, key, **_: self.way(url))
        routed.start()
        self.addCleanup(routed.stop)

    def login(self):
        response = self.client.post("/web/login", json={"key": KEY}, headers=ORIGIN)
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def save_peer(self, url="http://computer.test:8765", token="machine-secret"):
        real_client = httpx.AsyncClient
        def factory(**kwargs):
            return real_client(**{**kwargs, "transport": httpx.MockTransport(lambda request: httpx.Response(200, json={"type": "health"}))})
        with patch.object(web.httpx, "AsyncClient", factory):
            response = self.client.post("/web/computers", headers=ORIGIN, json={"url": url, "token": token, "name": "My computer"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_the_website_can_be_installed_as_an_app(self):
        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.headers["content-type"], "application/manifest+json")
        page = self.client.get("/").text
        for path in [i["src"] for i in manifest.json()["icons"]] + ["/icon-apple.png", "/vision.png"]:
            icon = self.client.get(path)
            self.assertEqual((icon.status_code, icon.headers["content-type"]), (200, "image/png"), path)
        for named in ("/manifest.webmanifest", "/icon-apple.png", "/vision.png"):
            self.assertIn(f'href="{named}"', page)
        # A file is the one the path names, whatever is asked beside it.
        self.assertEqual(self.client.get("/vision.png?file=/etc/passwd&name=/etc/passwd").content, self.client.get("/vision.png").content)

    def test_no_api_access_without_a_session(self):
        for path in ("/web/computers", "/web/api/local/health", "/web/api/nope/history"):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertFalse(self.client.get("/web/session").json()["authenticated"])
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/web/ws/nope", headers={"Origin": "http://testserver"}): pass

    def test_cookie_is_http_only_and_secure_over_https(self):
        response = self.login()
        cookie = response.headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        self.assertNotIn("Secure;", cookie)
        with TestClient(self.app, base_url="https://vision.example") as client:
            response = client.post("/web/login", json={"key": KEY}, headers={"Origin": "https://vision.example", "X-Vision-Web": "1"})
            self.assertIn("Secure", response.headers["set-cookie"])
        self.assertIn("no-store", response.headers["cache-control"])

    def test_csrf_requires_the_same_origin_and_custom_header(self):
        for headers in ({}, {"Origin": "http://evil.test", "X-Vision-Web": "1"}, {"Origin": "http://testserver"}):
            self.assertEqual(self.client.post("/web/login", json={"key": KEY}, headers=headers).status_code, 403)
        self.login()
        for path in ("/web/logout", "/web/computers", "/web/api/none/restart"):
            self.assertEqual(self.client.post(path, headers={"Origin": "http://evil.test"}, json={}).status_code, 403)
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/web/ws/nope", headers={"Origin": "http://evil.test"}): pass

    def test_a_session_from_https_is_not_taken_from_plain_http(self):
        with TestClient(self.app, base_url="https://vision.example") as client:
            secure = {"Origin": "https://vision.example", "X-Vision-Web": "1"}
            self.assertEqual(client.post("/web/login", json={"key": KEY}, headers=secure).status_code, 200)
            plain = {**secure, "Origin": "http://vision.example"}
            self.assertEqual(client.post("/web/logout", headers=plain).status_code, 403)
            with self.assertRaises(WebSocketDisconnect) as closed:
                cookie = f"{web.COOKIE}={client.cookies.get(web.COOKIE)}"  # the test client keeps Secure ones off wss
                with client.websocket_connect("/web/ws/nope", headers={"Origin": "http://vision.example", "Cookie": cookie}): pass
            self.assertEqual(closed.exception.code, 4403)
            self.assertEqual(client.post("/web/logout", headers=secure).status_code, 200)

    def test_serve_and_web_on_one_machine_keep_separate_files(self):
        self.assertNotEqual(web.Gateway(lambda: KEY, local=True).path, web.Gateway(lambda: KEY).path)

    def test_a_key_is_never_sent_to_an_address_that_didnt_prove_it_is_the_computer(self):
        self.login()
        sent = []
        real_client = httpx.AsyncClient
        def factory(**kw):
            return real_client(**{**kw, "transport": httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(200, json={"type": "health"}))})
        with patch.object(web.httpx, "AsyncClient", factory):
            ident = self.client.post("/web/computers", headers=ORIGIN, json={"url": "http://192.168.1.20:8765", "token": "machine-secret"}).json()["id"]
            self.assertEqual(len(sent), 1)
            self.way = lambda url: None  # from now on what answers there can't prove it
            again = self.client.post("/web/computers", headers=ORIGIN, json={"url": "http://192.168.1.30:8765", "token": "another-secret"})
            self.assertEqual(again.status_code, 502)
            self.assertIn("didn't prove", again.json()["detail"])
            asked = self.client.get(f"/web/api/{ident}/chats")
            self.assertEqual((asked.status_code, asked.headers.get("x-vision-unreached")), (502, "1"))
            self.assertEqual(len(sent), 1)  # neither key went anywhere
            def gone(url):
                raise ConnectionRefusedError
            self.way = gone  # nothing there at all: said as that
            self.assertIn("Couldn't reach", self.client.get(f"/web/api/{ident}/chats").json()["detail"])

    def test_a_proven_computer_is_asked_over_its_own_https(self):
        from vision import proven

        self.login()
        ident = self.save_peer("http://192.168.1.20:8765")["id"]
        asked, verified = [], []
        real_client = httpx.AsyncClient
        def factory(**kw):
            verified.append(kw.get("verify"))
            return real_client(**{**kw, "verify": True, "transport": httpx.MockTransport(lambda request: asked.append(str(request.url)) or httpx.Response(200, json=[]))})
        self.way = lambda url: proven.Route(url.replace("http://192.168.1.20:8765", "https://192.168.1.20:8764"), "its-certificate-and-no-other")
        with patch.object(web.httpx, "AsyncClient", factory):
            self.assertEqual(self.client.get(f"/web/api/{ident}/chats?x=1").status_code, 200)
        self.assertEqual((asked, verified), (["https://192.168.1.20:8764/chats?x=1"], ["its-certificate-and-no-other"]))
        self.assertEqual(self.client.get("/web/computers").json()[0]["url"], "http://192.168.1.20:8765")  # saved as it was paired

    def test_pairing_falls_back_to_the_address_on_the_local_network(self):
        self.login()
        asked = []
        def answer(request):
            asked.append(request.url.host)
            if request.url.host == "studio.tail.test":
                raise httpx.ConnectTimeout("not on the tailnet")
            return httpx.Response(200, json={"type": "health"})
        real_client = httpx.AsyncClient
        code = {"url": "https://studio.tail.test", "local": "http://192.168.1.20:8765", "token": "machine-secret", "name": "Studio"}
        with patch.object(web.httpx, "AsyncClient", lambda **kw: real_client(**{**kw, "transport": httpx.MockTransport(answer)})):
            paired = self.client.post("/web/computers", headers=ORIGIN, json=code)
            self.assertEqual(paired.json()["url"], "http://192.168.1.20:8765", paired.text)
            self.assertEqual(asked, ["studio.tail.test", "192.168.1.20"])
            failed = self.client.post("/web/computers", headers=ORIGIN, json={**code, "local": ""})
            self.assertEqual(failed.status_code, 502)

    def test_a_wrong_key_is_told_whose_it_should_be(self):
        """Each computer has its own key, and `localhost` in the address bar doesn't say which one this is."""
        def refused(**options):
            app = FastAPI()
            web.mount(app, web.Gateway(lambda: KEY, state=self.state, **options))
            with TestClient(app) as client:
                name = client.get("/web/session").json()["name"]
                answer = client.post("/web/login", json={"key": "another-computers-key"}, headers=ORIGIN)
                self.assertEqual(answer.status_code, 401)
                return name, answer.json()["detail"]
        name, said = refused(local=True, name="studio")
        self.assertEqual(name, "studio")
        self.assertIn("This is studio's Vision", said)
        self.assertIn("vision pair on studio", said)
        self.assertIn("the computer hosting this website", refused(local=True)[1])
        self.assertIn("this website's access key", refused()[1])

    def test_login_rate_limit_and_bounded_json_body(self):
        self.assertEqual(self.client.post("/web/login", content="[", headers=ORIGIN).status_code, 400)
        self.assertEqual(self.client.post("/web/login", content="x" * 8193, headers=ORIGIN).status_code, 413)
        self.assertEqual(self.client.post("/web/login", json={"key": "not-a-key-\u00e9"}, headers=ORIGIN).status_code, 401)
        self.app.state.web.failures.clear()
        for _ in range(10):
            self.assertEqual(self.client.post("/web/login", json={"key": "wrong"}, headers=ORIGIN).status_code, 401)
        self.assertEqual(self.client.post("/web/login", json={"key": "wrong"}, headers=ORIGIN).status_code, 429)

    def test_sessions_survive_restart_and_key_rotation_revokes_them(self):
        self.login()
        cookie = self.client.cookies.get(web.COOKIE)
        data = self.state.read_text()
        self.assertNotIn(cookie, data)
        self.assertNotIn(KEY, data)
        with TestClient(web.create_app(key=KEY, state=self.state)) as restarted:
            restarted.cookies.set(web.COOKIE, cookie)
            self.assertTrue(restarted.get("/web/session").json()["authenticated"])
        with TestClient(web.create_app(key="a-different-access-key", state=self.state)) as rotated:
            rotated.cookies.set(web.COOKIE, cookie)
            self.assertEqual(rotated.get("/web/computers").status_code, 401)
        if os.name != "nt": self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)

    def test_logout_and_expiry_revoke_the_session(self):
        self.login()
        cookie = self.client.cookies.get(web.COOKIE)
        self.assertEqual(self.client.post("/web/logout", headers=ORIGIN).status_code, 200)
        self.client.cookies.set(web.COOKIE, cookie)
        self.assertEqual(self.client.get("/web/computers").status_code, 401)
        self.client.cookies.clear()
        self.login()
        with patch.object(web.time, "time", return_value=10**12):
            self.assertEqual(self.client.get("/web/computers").status_code, 401)

    def test_signing_out_or_forgetting_survives_a_tab_that_just_closed(self):
        class Gone:
            path_params: dict = {}
            async def close(self, code, reason=""): raise WebSocketDisconnect(1006)
        self.login()
        ident = self.save_peer()["id"]
        gone = Gone()
        gone.path_params = {"ident": ident}
        gateway = self.app.state.web
        gateway.sockets[next(iter(gateway.data["sessions"]))] = {gone}
        self.assertEqual(self.client.delete(f"/web/computers/{ident}", headers=ORIGIN).status_code, 200)
        self.assertEqual(self.client.post("/web/logout", headers=ORIGIN).status_code, 200)

    def test_no_answer_is_told_from_the_computers_own_no(self):
        self.login()
        with running(peer("First", "first-key")) as url:
            ident = self.client.post("/web/computers", headers=ORIGIN, json={"url": url, "token": "first-key"}).json()["id"]
            self.assertNotIn("x-vision-unreached", self.client.get(f"/web/api/{ident}/health").headers)
        gone = self.client.get(f"/web/api/{ident}/health")
        self.assertEqual((gone.status_code, gone.headers.get("x-vision-unreached")), (502, "1"))

    def test_computers_are_persistent_and_never_return_saved_keys(self):
        self.login()
        computer = self.save_peer()
        self.assertNotIn("token", computer)
        self.assertNotIn("machine-secret", self.client.get("/web/computers").text)
        ident = computer["id"]
        self.assertEqual(self.client.patch(f"/web/computers/{ident}", headers=ORIGIN, json={"name": "Studio"}).status_code, 200)
        self.assertEqual(self.client.get("/web/computers").json()[0]["name"], "Studio")
        self.assertEqual(self.save_peer()["id"], ident)
        self.assertEqual(len(self.client.get("/web/computers").json()), 1)
        self.assertEqual(self.client.delete(f"/web/computers/{ident}", headers=ORIGIN).status_code, 200)
        self.assertEqual(self.client.get("/web/computers").json(), [])

    def test_addresses_and_paths_cannot_escape_the_gateway(self):
        for url in ("file:///etc/passwd", "http://user:pass@host", "http://host/path", "http://host#part", "http://host?a=b",
                    "http://169.254.169.254", "http://0.0.0.0", "http://host:65536", "http://host\\evil", "http://host\n"):
            # Whitespace at the edges is intentionally stripped.
            if url.endswith("\n"): continue
            with self.subTest(url=url), self.assertRaises(HTTPException): web.normalize(url)
        for path in ("//evil/health", "../health", "web/session", "ws", "%2e%2e/health", "%252e%252e/health", "http://evil", "image?token=bad"):
            with self.subTest(path=path), self.assertRaises(HTTPException): web.api_path(path)
        self.assertEqual(web.api_path("chats/a/agents/b/history"), "chats/a/agents/b/history")

    def test_a_browser_is_not_given_a_computers_pairing_code(self):
        """It carries the computer's own key, which outlives the session."""
        self.login()
        peer = self.save_peer()["id"]
        for path in ("pairing", "pairing/tailscale", "%70airing", "%2570airing"):
            for answer in (self.client.get(f"/web/api/{peer}/{path}"), self.client.post(f"/web/api/{peer}/{path}", headers=ORIGIN, json={})):
                self.assertEqual(answer.status_code, 403, path)
                self.assertIn("vision pair", answer.json()["detail"])

    def test_static_files_do_not_expose_credentials(self):
        root = self.client.get("/")
        self.assertIn(root.status_code, (200, 503))
        self.assertIn("frame-ancestors 'none'", root.headers["content-security-policy"])
        # The one frame the page may hold is a chat's live preview: another port of the website's own host (preview.py).
        self.assertTrue(root.headers["content-security-policy"].endswith("; frame-src http://testserver:*"))
        self.assertNotIn("frame-src", self.client.get("/web/session").headers["content-security-policy"])
        self.assertEqual(self.client.post("/web/preview/local/abc123").status_code, 401)
        self.assertEqual(self.client.get("/assets/%2e%2e/web.py").status_code, 404)
        self.assertEqual(self.client.get("/remote_token").status_code, 404)

    def test_local_api_uses_the_existing_bearer_authentication(self):
        app = FastAPI()
        @app.get("/health")
        async def health(request: web.Request):
            self.assertEqual(request.headers.get("authorization"), "Bearer " + KEY)
            return {"type": "health"}
        web.mount(app, web.Gateway(lambda: KEY, state=self.state, local=True))
        with TestClient(app) as client:
            client.post("/web/login", json={"key": KEY}, headers=ORIGIN)
            self.assertEqual(client.get("/web/computers").json()[0]["id"], "local")
            self.assertEqual(client.get("/web/api/local/health").json(), {"type": "health"})

    def test_linking_hands_one_computers_key_to_the_other_and_never_to_the_page(self):
        self.login()
        a, b = peer("First", "first-key"), peer("Second", "second-key")
        def link(home, other, headers=ORIGIN):
            return self.client.post("/web/link", headers=headers, json={"home": home, "other": other})
        with running(a) as a_url:
            with running(b) as b_url:
                first, second = (self.client.post("/web/computers", headers=ORIGIN, json={"url": url, "token": key, "name": name}).json()["id"]
                                 for url, key, name in ((a_url, "first-key", ""), (b_url, "second-key", "Studio")))
                self.assertEqual(link(first, second, {"Origin": "http://evil.test", "X-Vision-Web": "1"}).status_code, 403)
                self.assertEqual(link(first, "nope").status_code, 404)
                done = link(first, second)
                self.assertEqual((done.status_code, done.json()["added"]["places"]), (200, 12), done.text)
                self.assertNotIn("second-key", done.text)
                # Not the address this website uses: 127.0.0.1 is the first computer itself to the first computer.
                self.assertEqual(a.state.links, [{"name": "Studio", "urls": ["http://test.invalid"], "token": "second-key"}])
                a.state.refuses = "Update Vision on Studio first."
                no = link(first, second)
                self.assertEqual((no.status_code, no.json()["detail"], no.headers.get("x-vision-unreached")), (409, a.state.refuses, None))
                b.state.address = "http://127.0.0.1:8765"  # it listens to its own computer only
                self.assertEqual(link(first, second).headers["x-vision-unreached"], "address")
                b.state.address = "http://test.invalid"
            self.assertEqual(link(first, second).headers["x-vision-unreached"], "other")
            self.assertEqual(link(second, first).headers["x-vision-unreached"], "home")

    def test_the_websites_own_computer_is_linked_by_its_own_name(self):
        app, asked = FastAPI(), []
        @app.get("/pairing")
        async def pairing(request: web.Request):
            self.assertEqual(request.headers.get("authorization"), "Bearer " + KEY)
            return {"url": "http://127.0.0.1:8765", "local": "http://192.168.1.20:8765"}
        @app.post("/conductor/computers")
        async def conductor(body: dict):
            asked.append(body)
            return {"computers": [], "added": {}}
        web.mount(app, web.Gateway(lambda: KEY, state=self.state, local=True, name="Attic"))
        other = peer("Second", "second-key")
        with TestClient(app) as client, running(other) as url:
            client.post("/web/login", json={"key": KEY}, headers=ORIGIN)
            ident = client.post("/web/computers", headers=ORIGIN, json={"url": url, "token": "second-key"}).json()["id"]
            self.assertEqual(client.get("/web/computers").json()[0]["name"], "Attic")
            for home, far in (("local", ident), (ident, "local")):
                self.assertEqual(client.post("/web/link", headers=ORIGIN, json={"home": home, "other": far}).status_code, 200)
        self.assertEqual(asked, [{"urls": ["http://test.invalid"], "token": "second-key"}])
        self.assertEqual((other.state.links[0]["urls"][-1], other.state.links[0]["token"], other.state.links[0]["name"]), ("http://192.168.1.20:8765", KEY, "Attic"))

    def test_only_addresses_another_computer_can_reach_are_passed_on(self):
        given = ["http://127.0.0.1:8765", "http://localhost:8765", "http://[::1]:8765", "http://127.1.2.3", "http://0.0.0.0:8765", "http://app.localhost",
                 "", None, "http://192.168.1.20:8765/", "https://studio.example.ts.net", "http://192.168.1.20:8765"]
        self.assertEqual(web.reachable(given), ["http://192.168.1.20:8765", "https://studio.example.ts.net"])

    def test_two_real_peers_route_http_uploads_voice_and_websockets(self):
        self.login()
        a, b = peer("First", "first-key"), peer("Second", "second-key")
        with running(a) as a_url, running(b) as b_url:
            def pair(url, token):
                response = self.client.post("/web/computers", headers=ORIGIN, json={"url": url, "token": token})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()["id"]
            first, second = pair(a_url, "first-key"), pair(b_url, "second-key")
            for ident, name, key in ((first, "First", "first-key"), (second, "Second", "second-key")):
                with self.subTest(name=name):
                    echo = self.client.post(f"/web/api/{ident}/echo?q=hello", headers=ORIGIN, json={"message": name}).json()
                    self.assertIsNone(echo["cookie"])
                    self.assertEqual(echo["authorization"], "Bearer " + key)
                    self.assertEqual(echo["query"], {"q": "hello"})
                    uploaded = self.client.post(f"/web/api/{ident}/upload", headers=ORIGIN, files={"file": ("note.txt", b"hello")})
                    self.assertEqual(uploaded.json()["path"], "/tmp/note.txt")
                    voice = self.client.post(f"/web/api/{ident}/transcribe", headers=ORIGIN, files={"file": ("speech.wav", b"wav")})
                    self.assertEqual(voice.json()["text"], "A browser dictation.")
                    spoken = self.client.post(f"/web/api/{ident}/speak", headers=ORIGIN, json={"text": "Hello"})
                    self.assertEqual(spoken.content[:4], b"RIFF")
                    download = self.client.get(f"/web/api/{ident}/file?path=/tmp/report.txt")
                    self.assertIn("attachment", download.headers["content-disposition"])
                    self.assertIn(name, download.text)
                    with self.client.websocket_connect(f"/web/ws/{ident}", headers={"Origin": "http://testserver"}) as ws:
                        self.assertEqual(ws.receive_json()["name"], name)
                        ws.send_json({"type": "message", "chat": "chat-1", "text": "Hello"})
                        self.assertEqual(ws.receive_json()["type"], "start")
                        self.assertIn(name, ws.receive_json()["text"])
                        self.assertEqual(ws.receive_json()["type"], "done")
            self.assertEqual(a.state.uploads[0], ("note.txt", b"hello"))
            self.assertEqual(b.state.uploads[0], ("note.txt", b"hello"))


if __name__ == "__main__":
    unittest.main()
