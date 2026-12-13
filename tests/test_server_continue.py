"""Carrying a chat on from another computer (POST /chats/continue), the note left on the original, and the
machine id a phone with several computers tells them apart by."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from held_journals import released_journals
from test_server_branch import ROWS, _hub, _quiet

from vision import config, push, server

AUTH = {"Authorization": "Bearer tok"}
BODY = {"title": "Counting", "rows": ROWS, "from": "DESKTOP-PC", "from_folder": "~/src/app"}


class ContinueTests(unittest.TestCase):
    def test_a_continued_chat_shows_the_rows_hands_them_over_and_comes_back_after_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            _quiet(stack, tmp)
            hub = _hub()
            chat = asyncio.run(hub.continue_chat(dict(BODY)))
            self.assertEqual(chat.title, "Counting")
            self.assertEqual([r["text"] for r in chat.history()], ["one", "echo: one", "two", "echo: two"])
            self.assertIsNone(chat.session_id, "a fresh session on any brain")
            handoff = chat.brain.handoff or ""
            self.assertIn("began on DESKTOP-PC in ~/src/app", handoff)
            self.assertIn("User: one\n\nVision: echo: one", handoff)
            chat.journal.release()

            restarted = _hub()
            again = restarted.chats[chat.id]
            self.assertEqual([r["text"] for r in again.history()], ["one", "echo: one", "two", "echo: two"])
            self.assertIn("User: one", again.brain.handoff or "", "a restart before its first reply hands it over again")

    def test_rows_are_capped_and_only_conversation_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            _quiet(stack, tmp)
            hub = _hub(journal=False)
            many = [{"role": "user", "text": f"m{i}"} for i in range(hub.CONTINUE_ROWS + 50)]
            many.append({"role": "checkin", "text": "not a turn"})
            many.append({"role": "assistant", "text": "   "})
            chat = asyncio.run(hub.continue_chat({"rows": many}))
            rows = chat.history(1000)
            self.assertLessEqual(len(rows), hub.CONTINUE_ROWS)
            self.assertEqual(rows[-1]["text"], f"m{hub.CONTINUE_ROWS + 49}", "the newest are kept")
            self.assertIn("began on another computer", chat.brain.handoff or "")
            with self.assertRaises(ValueError):
                asyncio.run(hub.continue_chat({"rows": "nope"}))

    def test_the_routes_open_the_chat_and_note_the_original(self):
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            _quiet(stack, tmp)
            stack.enter_context(patch("vision.link.LIVE_DIR", Path(tmp)))
            stack.enter_context(patch.object(server.Hub, "warm_up", lambda self: None))
            hub = _hub(journal=False)
            original = hub.open_chat()
            with TestClient(server.create_app(hub)) as tc:
                self.assertEqual(tc.post("/chats/continue", json=BODY).status_code, 401)
                made = tc.post("/chats/continue", json=BODY, headers=AUTH)
                self.assertEqual(made.status_code, 200)
                new = made.json()["chat"]
                self.assertIn(new, hub.chats)
                rows = tc.get("/history", params={"chat": new, "limit": 200}, headers=AUTH).json()
                self.assertEqual([r["text"] for r in rows], ["one", "echo: one", "two", "echo: two"])
                self.assertEqual(tc.post("/chats/continue", json={"rows": 3}, headers=AUTH).status_code, 400)

                noted = tc.post(f"/chats/{original.id}/note", json={"text": "Continued on Mac mini"}, headers=AUTH)
                self.assertEqual(noted.status_code, 200)
                last = tc.get("/history", params={"chat": original.id}, headers=AUTH).json()[-1]
                self.assertEqual(last, {"role": "note", "text": "Continued on Mac mini"})
                self.assertEqual(tc.post(f"/chats/{original.id}/note", json={"text": " "}, headers=AUTH).status_code, 400)
                self.assertEqual(tc.post("/chats/nope/note", json={"text": "x"}, headers=AUTH).status_code, 404)


class MachineIdTests(unittest.TestCase):
    def test_one_id_is_made_kept_and_reported(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(config, "MACHINE_ID_FILE", Path(tmp) / "machine_id"))
            stack.enter_context(patch.object(config, "_machine_id", ""))
            made = config.machine_id()
            self.assertEqual(len(made), 16)
            self.assertEqual((Path(tmp) / "machine_id").read_text(encoding="utf-8"), made)
            config._machine_id = ""
            self.assertEqual(config.machine_id(), made, "read back, not made again")
            self.assertEqual(push.message("t", "b", chat="c")["machine"], made)
            self.assertIn(f'"machine": "{made}"', server.pairing_payload("u", "t", machine=made))
            with tempfile.TemporaryDirectory() as t2, ExitStack() as s2:
                _quiet(s2, t2)
                hello = _hub(journal=False).hello()
                self.assertEqual(hello["machine"], made)
                self.assertTrue(hello["continue"])


if __name__ == "__main__":
    unittest.main()
