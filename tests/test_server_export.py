"""GET /chats/{id}/export: a chat's whole conversation as Markdown, for the desktop app to save."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from held_journals import released_journals

from vision import server, sessions

AUTH = {"Authorization": "Bearer tok"}


class _Brain:
    provider = "claude"
    workdir = tempfile.gettempdir()

    def __init__(self, cfg, session_id=None):
        self.cfg, self.session_id, self.handoff = cfg, session_id, None

    def resolved_model(self):
        return self.cfg.model

    def cancel(self):
        pass


def _turns(n, start=0):
    return [row for i in range(start, start + n)
            for row in ({"role": "user", "text": f"question {i}."}, {"role": "assistant", "text": f"answer {i}."})]


class ExportRouteTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(released_journals())
        self.claude = tmp / "claude" / "-home-u"
        self.claude.mkdir(parents=True)
        self.stack.enter_context(patch.object(server, "PINNED", tmp / "pinned.json"))
        self.stack.enter_context(patch.object(server.Hub, "warm_up", lambda hub: None))
        self.stack.enter_context(patch.object(sessions, "CLAUDE_PROJECTS", str(tmp / "claude")))
        self.stack.enter_context(patch("vision.codex.CODEX_SESSIONS", str(tmp / "codex")))
        self.stack.enter_context(patch("vision.agentlog.AGENTS_DIR", tmp / "agents"))
        self.stack.enter_context(patch("vision.turnjournal.JOURNAL_DIR", tmp / "journals"))
        self.stack.enter_context(patch("vision.link.LIVE_DIR", tmp / "live"))
        sessions._parsed.clear()
        from vision.config import Config

        cfg = Config()
        cfg.brain.model = "opus"
        self.hub = server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, open_initial=False, journal_enabled=True)
        self.http = self.stack.enter_context(TestClient(server.create_app(self.hub)))

    def session(self, sid, rows):
        """Add `rows` to a Claude session's file."""
        with open(self.claude / f"{sid}.jsonl", "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps({"type": r["role"], "entrypoint": "sdk-cli", "message": {"content": r["text"]}}) + "\n")

    def chat(self, sid=None, title="Fix the lock, please!"):
        return self.hub.open_chat(_Brain(self.hub.cfg.brain, sid), title=title)

    def terminal(self, **state):
        chat = server.LinkedChat(self.hub, {"pid": os.getpid()})
        self.hub.chats[chat.id] = chat
        chat.state = state
        return chat

    def ran(self, chat, rows, sid="s1"):
        """`rows` as turns this chat ran: in its journal and its transcript, as _run_one_turn leaves them."""
        chat.history()
        if not chat._journal_has_base:
            chat.journal.append("base", history=chat._transcript)
            chat._journal_has_base = True
        for user, reply in zip(rows[::2], rows[1::2]):
            chat.journal.append("start", text=user["text"])
            chat.journal.append("done", text=reply["text"], error=reply.get("error", ""), session_id=sid)
            chat._transcript = [*chat._transcript, user, reply][-server.TRANSCRIPT_ROWS:]
        chat.brain.session_id = sid

    def export(self, chat):
        r = self.http.get(f"/chats/{chat.id}/export", headers=AUTH)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def assertWhole(self, text, n):
        said = [line for line in text.splitlines() if line.startswith(("question ", "answer "))]
        self.assertEqual(said, [r["text"] for r in _turns(n)], "every turn once, in order")

    def test_it_needs_the_key_a_known_chat_and_something_said(self):
        chat = self.chat()
        self.assertEqual(self.http.get(f"/chats/{chat.id}/export").status_code, 401)
        self.assertEqual(self.http.get(f"/chats/{chat.id}/export", headers={"Authorization": "Bearer no"}).status_code, 401)
        self.assertEqual(self.http.get("/chats/nope/export", headers=AUTH).status_code, 404)
        for empty in (chat, self.terminal()):
            r = self.http.get(f"/chats/{empty.id}/export", headers=AUTH)
            self.assertEqual(r.status_code, 409)
            self.assertIn("Nothing to export yet", r.json()["detail"])

    def test_the_file_is_named_and_written_as_the_terminals_export(self):
        chat = self.chat()
        self.ran(chat, _turns(1))
        chat.updated = time.mktime((2026, 10, 21, 9, 5, 0, 0, 0, -1))
        out = self.export(chat)
        self.assertEqual(out["filename"], "2026-10-21-fix-the-lock-please.md")
        self.assertTrue(out["markdown"].startswith("# Fix the lock, please!\n\nClaude · "), out["markdown"])
        self.assertTrue(out["markdown"].endswith("2026-10-21 09:05\n\n## You\n\nquestion 0.\n\n## Vision\n\nanswer 0.\n"))

    def test_every_turn_is_there_past_what_the_chat_keeps_in_memory(self):
        chat = self.chat()
        self.ran(chat, _turns(150))
        self.assertEqual(len(chat.history(200)), 200)
        self.assertWhole(self.export(chat)["markdown"], 150)

    def test_a_long_session_carried_on_here_comes_whole(self):
        self.session("s1", _turns(130))
        chat = self.chat("s1")
        self.assertWhole(self.export(chat)["markdown"], 130)  # opened, nothing said here yet
        self.ran(chat, _turns(120, 130))
        self.session("s1", _turns(120, 130))
        self.assertWhole(self.export(chat)["markdown"], 250)

    def test_a_chat_that_changed_provider_midway_comes_whole(self):
        self.session("s1", _turns(40))
        chat = self.chat("s1")
        self.ran(chat, _turns(2, 40))
        chat.brain = _Brain(self.hub.cfg.brain)
        chat.brain.provider = "codex"  # its store has no such session: only the journal and the first one do
        chat.journal.append("model", model="gpt-5.5", effort="high", session_id=None)
        self.ran(chat, _turns(110, 42), sid="codex-1")
        text = self.export(chat)["markdown"]
        self.assertWhole(text, 152)
        self.assertIn("\n\nCodex · ", text[:80])

    def test_another_providers_conversation_opened_here_comes_whole(self):
        self.session("old", _turns(50))
        chat = self.chat()
        chat._transcript = sessions.session_history("claude", "old")
        chat._opened_from = ("claude", "old")
        self.assertWhole(self.export(chat)["markdown"], 50)

    def test_the_first_words_said_again_later_dont_cut_it(self):
        again = [{"role": "user", "text": "question 0."}, {"role": "assistant", "text": "as before"}]
        self.session("s1", [*_turns(100), *again, *_turns(30, 100)])
        self.assertEqual(self.export(self.chat("s1"))["markdown"].count("## You"), 131)

    def test_notes_commands_and_failures_are_told_apart(self):
        chat = self.chat()
        self.ran(chat, [{"role": "user", "text": "go"}, {"role": "assistant", "text": "", "error": "session limit reached"}])
        chat._transcript += [{"role": "shell", "text": "cat x.md", "output": "```\nhi\n```\n", "code": 2},
                             {"role": "note", "text": "Continued on tank"}]
        text = self.export(chat)["markdown"]
        self.assertIn("## You\n\ngo\n\n## Vision\n\n> Vision could not answer: session limit reached\n", text)
        self.assertIn("## You\n\n````console\n$ cat x.md\n```\nhi\n```\n````\n\nExit code 2\n\n> Continued on tank\n", text)

    def test_a_reply_under_way_is_there_so_far_and_not_twice_once_it_has_landed(self):
        chat = self.chat()
        chat.busy, chat._landed, chat.user_text, chat.partial = True, False, "look into it", "Looking now"
        text = self.export(chat)["markdown"]
        self.assertIn("## You\n\nlook into it\n\n## Vision\n\nLooking now\n\n> Vision was still replying", text)
        self.ran(chat, [{"role": "user", "text": "look into it"}, {"role": "assistant", "text": "Looking now. Done."}])
        chat._landed = True  # in the transcript, the turn's last bookkeeping still to come
        text = self.export(chat)["markdown"]
        self.assertEqual(text.count("look into it"), 1)
        self.assertNotIn("still replying", text)

    def test_a_chat_run_in_a_terminal_comes_whole_from_its_session(self):
        self.session("t1", _turns(150))
        chat = self.terminal(provider="claude", session_id="t1", model="Opus 5.5")
        out = self.export(chat)
        self.assertWhole(out["markdown"], 150)
        self.assertIn("Claude · Opus 5.5 · ", out["markdown"])
        for i in range(150, 290):  # turns it ran since, trimmed to the latest rows as `done` frames do
            self.session("t1", _turns(1, i))
            chat._transcript = [*chat._transcript, *_turns(1, i)][-server.TRANSCRIPT_ROWS:]
        self.assertWhole(self.export(chat)["markdown"], 290)


class ExportTextTests(unittest.TestCase):
    def text(self, *rows):
        return sessions.export_markdown("T", "claude", list(rows)).split("\n\n", 2)[2]

    def test_attachments_go_by_name_without_the_paths_or_the_nudge(self):
        sent = ("[Attached image: /home/u/uploads/a.png]\n[Attached video: C:\\Users\\u\\v.mov]\n"
                "[Video length 0:04; 1 frames in time order, open them to watch it]\n[Frame 0:01: /home/u/f1.jpg]\n"
                "[Video audio, transcribed: hello there]\n\n"
                "Look at the attached image(s).\nWatch the attached video(s) through their frames.")
        self.assertEqual(self.text({"role": "user", "text": sent}),
                         "## You\n\n- Attached image: a.png\n- Attached video: v.mov\n  (said in it: hello there)\n")
        kept = "Read the attached report.\n\n[Attached file: /u/r.pdf]"
        self.assertEqual(self.text({"role": "user", "text": kept}),
                         "## You\n\nRead the attached report.\n\n- Attached file: r.pdf\n")

    def test_what_vision_wrote_for_the_brain_stays_out(self):
        from vision.brain import COMPACTED, inject_handoff

        spoken = inject_handoff(SimpleNamespace(session_id="s", catchup="User: is it on?\n\nVision: It is."), "turn it off")
        self.assertEqual(self.text({"role": "user", "text": spoken}),
                         "## You\n\nis it on?\n\n## Vision\n\nIt is.\n\n## You\n\nturn it off\n")
        fresh = inject_handoff(SimpleNamespace(session_id=None, handoff=f"{COMPACTED} A summary:\n\nthe summary"), "go on")
        self.assertEqual(self.text({"role": "user", "text": fresh}),
                         "> The conversation before this was compacted into a summary.\n\n## You\n\ngo on\n")

    def test_a_status_report_is_the_report_not_its_prompt(self):
        from vision.projects import checkin_message

        ask = checkin_message(time.time(), None, ["a thread finished"])
        text = self.text({"role": "checkin", "text": ask}, {"role": "assistant", "text": "All quiet."})
        self.assertRegex(text, r"^## Vision: \w+ status report\n\nAll quiet\.\n$")


if __name__ == "__main__":
    unittest.main()
