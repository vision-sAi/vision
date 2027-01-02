"""The live preview through `vision serve`: `vision preview` opens one for a chat (POST /previews), the chat's summary
and a `preview` frame carry it to the apps, its port answers Vision's frame, and it goes when the chat does."""

from __future__ import annotations

import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from held_journals import released_journals
from test_server_branch import _hub, _quiet

from vision import server

AUTH = {"Authorization": "Bearer tok"}


def frame_of(ws, kind: str) -> dict:
    for _ in range(40):
        frame = ws.receive_json()
        if frame.get("type") == kind:
            return frame
    raise AssertionError(f"no {kind} frame")


class PreviewRouteTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(released_journals())
        _quiet(stack, str(self.tmp))
        stack.enter_context(patch("vision.link.LIVE_DIR", self.tmp))
        stack.enter_context(patch.object(server.Hub, "warm_up", lambda self: None))
        self.site = self.tmp / "site"
        self.site.mkdir()
        (self.site / "index.html").write_text("<!doctype html><title>Site</title><h1>Hi</h1>", encoding="utf-8")
        self.hub = _hub(journal=False)
        self.hub.previews.state = self.tmp / "previews.json"
        self.chat = self.hub.open_chat()

    def page(self, shown: dict, path: str = "/") -> httpx.Response:
        """As the app's frame asks: the preview's port, by its private name."""
        return httpx.get(f"http://127.0.0.1:{shown['port']}{path}", trust_env=False,
                         headers={"Host": f"{shown['name']}.tauri.localhost:{shown['port']}", "Accept": "text/html"})

    def test_a_chat_opens_a_preview_and_the_apps_are_told(self):
        from fastapi.testclient import TestClient

        with TestClient(server.create_app(self.hub)) as tc, tc.websocket_connect("/ws", headers=AUTH) as ws:
            self.assertTrue(frame_of(ws, "hello")["preview"])
            body = {"chat": self.chat.id, "target": str(self.site)}
            self.assertEqual(tc.post("/previews", json=body).status_code, 401)
            self.assertEqual(tc.post("/previews", json={**body, "chat": "nope"}, headers=AUTH).status_code, 404)
            self.assertEqual(tc.post("/previews", json={"target": str(self.site)}, headers=AUTH).status_code, 404)  # never "the latest chat"
            elsewhere = tc.post("/previews", json={**body, "target": "https://example.com"}, headers=AUTH)
            self.assertEqual(elsewhere.status_code, 400)
            self.assertIn("on this computer", elsewhere.json()["detail"])

            shown = tc.post("/previews", json=body, headers=AUTH).json()
            self.assertEqual((shown["kind"], shown["target"], shown["up"]), ("folder", str(self.site.resolve()), True))
            told = frame_of(ws, "preview")
            self.assertEqual((told["chat"], told["preview"]["id"], told["preview"]["port"]), (self.chat.id, shown["id"], shown["port"]))
            self.assertEqual(self.chat.summary()["preview"]["id"], shown["id"])
            self.assertEqual(tc.get("/previews", params={"chat": self.chat.id}, headers=AUTH).json()["preview"]["name"], shown["name"])

            page = self.page(shown)
            self.assertIn("<h1>Hi</h1>", page.text)
            self.assertIn("data-vision-preview", page.text)
            self.assertEqual(httpx.get(f"http://127.0.0.1:{shown['port']}/", trust_env=False).status_code, 403)

            # A relative folder is the chat's own.
            with patch.object(type(self.chat), "workdir", property(lambda chat: str(self.tmp))):
                again = tc.post("/previews", json={**body, "target": "site/index.html"}, headers=AUTH).json()
            self.assertEqual((again["id"], again["path"]), (shown["id"], "/index.html"))
            self.assertTrue(frame_of(ws, "preview")["preview"]["go"])

            self.assertTrue(tc.delete("/previews", params={"chat": self.chat.id}, headers=AUTH).json()["closed"])
            self.assertIsNone(frame_of(ws, "preview")["preview"])
            self.assertIsNone(self.chat.summary()["preview"])
            self.assertFalse(tc.delete("/previews", params={"chat": self.chat.id}, headers=AUTH).json()["closed"])
            with self.assertRaises(httpx.ConnectError):
                self.page(shown)

    def test_a_browser_gets_a_ticket_and_the_page_it_is_on_is_kept(self):
        from fastapi.testclient import TestClient

        with TestClient(server.create_app(self.hub)) as tc:
            shown = tc.post("/previews", json={"chat": self.chat.id, "target": str(self.site)}, headers=AUTH).json()
            self.assertEqual(tc.post(f"/previews/{shown['id']}/ticket").status_code, 401)
            self.assertEqual(tc.post("/previews/nope/ticket", headers=AUTH).status_code, 404)
            ticket = tc.post(f"/previews/{shown['id']}/ticket", headers=AUTH).json()["ticket"]
            entered = httpx.get(f"http://127.0.0.1:{shown['port']}/__vision_preview__/enter", params={"t": ticket}, trust_env=False)
            self.assertEqual(entered.status_code, 302)
            self.assertIn(f"__vision_preview_{shown['id']}=", entered.headers["set-cookie"])
            tc.post(f"/previews/{shown['id']}/path", json={"path": "/about?x=1"}, headers=AUTH)
            self.assertEqual(self.hub.previews.of(self.chat.id).path, "/about?x=1")
            self.assertIn("/about?x=1", (self.tmp / "previews.json").read_text(encoding="utf-8"))

    def test_a_window_on_another_computer_reaches_it_through_the_api(self):
        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect

        with TestClient(server.create_app(self.hub)) as tc:
            shown = tc.post("/previews", json={"chat": self.chat.id, "target": str(self.site)}, headers=AUTH).json()
            with tc.websocket_connect(f"/previews/{shown['id']}/tunnel", headers=AUTH) as tunnel:
                tunnel.send_bytes(f"GET / HTTP/1.1\r\nHost: {shown['name']}.tauri.localhost:1\r\nAccept: text/html\r\nConnection: close\r\n\r\n".encode())
                got = b""
                while b"<h1>Hi</h1>" not in got:
                    got += tunnel.receive_bytes()
                self.assertTrue(got.startswith(b"HTTP/1.1 200"))
            for path, headers, code in ((f"/previews/{shown['id']}/tunnel", {}, 4401), ("/previews/nope/tunnel", AUTH, 4404)):
                with tc.websocket_connect(path, headers=headers) as refused, self.assertRaises(WebSocketDisconnect) as gone:
                    refused.receive_bytes()
                self.assertEqual(gone.exception.code, code)

    def test_a_closed_chat_takes_its_preview_with_it(self):
        from fastapi.testclient import TestClient

        with TestClient(server.create_app(self.hub)) as tc:
            shown = tc.post("/previews", json={"chat": self.chat.id, "target": str(self.site)}, headers=AUTH).json()
            self.assertEqual(self.page(shown).status_code, 200)
            self.hub.close_chat(self.chat)
            for _ in range(100):  # a moment later: the hub closes it on its own loop, and its server lets go of the port
                try:
                    self.page(shown)
                except httpx.ConnectError:
                    break
                time.sleep(0.05)
            self.assertIsNone(self.hub.previews.of(self.chat.id))
            with self.assertRaises(httpx.ConnectError):
                self.page(shown)


if __name__ == "__main__":
    unittest.main()
