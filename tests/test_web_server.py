"""Browser access embedded in the native server, with an inert hub instead of a model."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed

import _nopush  # noqa: F401
from vision import server, web
from web_fakes import running

KEY = "embedded-browser-test-key"


class EmbeddedWebTests(unittest.TestCase):
    def test_browser_uses_local_http_and_socket_without_changing_native_auth(self):
        with tempfile.TemporaryDirectory() as folder:
            async def handle(ws, message):
                await ws.send_json({"type": "pong", "echo": message})
            hub = SimpleNamespace(token=KEY, authorized=lambda key: key == KEY, log=lambda _: None,
                                  clients=set(), phones=set(), cfg=None, handle=handle,
                                  hello=lambda: {"type": "hello", "name": "Embedded", "chats": []},
                                  status=lambda: {"rows": [], "problems": []})
            app = server.create_app(hub)
            app.state.web.path = Path(folder) / "web.json"
            with patch.object(server.selfupdate, "nudge"), running(app) as url, httpx.Client(base_url=url) as browser:
                headers = {"Origin": url, "X-Vision-Web": "1"}
                self.assertEqual(browser.get("/").status_code, 200)
                self.assertEqual(browser.get("/web/session").json()["name"], server.machine_name())
                response = browser.post("/web/login", json={"key": KEY}, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(browser.get("/health").status_code, 401)
                self.assertEqual(browser.get("/web/api/local/health").json()["name"], "Embedded")
                file = Path(folder) / "report.txt"
                file.write_text("An embedded file.")
                downloaded = browser.get("/web/api/local/file", params={"path": str(file)})
                self.assertEqual(downloaded.text, "An embedded file.")
                self.assertIn("attachment", downloaded.headers["content-disposition"])
                self.assertEqual(browser.get("/web/api/local/file", params={"path": "/etc/passwd"}).status_code, 404)
                # Vision's own folder holds the key itself, and a link to it is no way around that.
                secret, link = Path(folder) / "config" / "remote_token", Path(folder) / "notes.txt"
                secret.parent.mkdir()
                secret.write_text(KEY)
                if sys.platform != "win32":  # (making one needs a privilege there)
                    link.symlink_to(secret)
                with patch.object(server, "CONFIG_DIR", secret.parent):
                    for path in (secret, link, file.parent / "config" / ".." / "config" / "remote_token"):
                        self.assertEqual(browser.get("/web/api/local/file", params={"path": str(path)}).status_code, 404, path)
                cookie = browser.cookies.get(web.COOKIE)
                with connect(url.replace("http:", "ws:") + "/web/ws/local", origin=url,
                             additional_headers={"Cookie": f"{web.COOKIE}={cookie}"}, proxy=None) as ws:
                    self.assertIn('"name":"Embedded"', ws.recv())
                    ws.send('{"type":"ping"}')
                    self.assertIn('"type":"pong"', ws.recv())
                    browser.post("/web/logout", headers=headers)
                    with self.assertRaises(ConnectionClosed): ws.recv(timeout=2)
                self.assertEqual(browser.get("/web/api/local/health").status_code, 401)

    @unittest.skipIf(sys.platform == "darwin", "a Mac answers on 127.0.0.1 alone")
    def test_the_socket_works_when_vision_listens_on_one_address(self):
        """`vision serve --host <the tailnet address>` has nothing on 127.0.0.1 to connect back to."""
        with tempfile.TemporaryDirectory() as folder:
            hub = SimpleNamespace(token=KEY, authorized=lambda key: key == KEY, log=lambda _: None,
                                  clients=set(), phones=set(), cfg=None,
                                  hello=lambda: {"type": "hello", "name": "Embedded", "chats": []})
            app = server.create_app(hub)
            app.state.web.path = Path(folder) / "web.json"
            with running(app, host="127.0.0.2") as url, httpx.Client(base_url=url) as browser:
                browser.post("/web/login", json={"key": KEY}, headers={"Origin": url, "X-Vision-Web": "1"})
                with connect(url.replace("http:", "ws:") + "/web/ws/local", origin=url, proxy=None,
                             additional_headers={"Cookie": f"{web.COOKIE}={browser.cookies.get(web.COOKIE)}"}) as ws:
                    self.assertIn('"name":"Embedded"', ws.recv(timeout=5))

    def test_an_https_proxy_works_whether_or_not_it_is_trusted(self):
        """Nginx Proxy Manager keeps the Host header; nothing else about it has to be set up here."""
        for trusted in ("127.0.0.1", "10.9.9.9"):
            with self.subTest(trusted=trusted), tempfile.TemporaryDirectory() as folder:
                app = web.create_app(key=KEY, state=Path(folder) / "web.json")
                proxied = {"Host": "vision.example.com", "X-Forwarded-Proto": "https"}
                with running(app, forwarded_allow_ips=trusted) as url, httpx.Client(base_url=url) as client:
                    response = client.post("/web/login", json={"key": KEY}, headers={
                        **proxied, "Origin": "https://vision.example.com", "X-Vision-Web": "1"})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertIn("Secure", response.headers["set-cookie"])
                    evil = client.post("/web/login", json={"key": KEY}, headers={
                        **proxied, "Origin": "https://evil.example.com", "X-Vision-Web": "1"})
                    self.assertEqual(evil.status_code, 403)


if __name__ == "__main__":
    unittest.main()
