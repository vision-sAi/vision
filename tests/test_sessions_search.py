"""`vision sessions grep` / `export` and the chat's /export: searching and saving conversations."""
from __future__ import annotations

import json
import os
import platform
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from vision import sessions, turnjournal
from vision.providers import REGISTRY
from vision.turnjournal import ChatJournal


def _write(path: str, records: list[dict]) -> None:
    with open(path, "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def _claude(sid, *turns, cwd="/home/u"):
    """A Vision (sdk-cli) Claude session: (role, text) turns."""
    out = [{"type": "user", "entrypoint": "sdk-cli", "cwd": cwd, "sessionId": sid, "message": {"role": "user", "content": turns[0][1]}}]
    for role, text in turns[1:]:
        content = text if role == "user" else [{"type": "text", "text": text}]
        rec = {"type": role, "message": {"role": role, "content": content}}
        if role == "user":
            rec["entrypoint"] = "sdk-cli"  # every user record carries it; one without marks an interactive session
        out.append(rec)
    return out


class SessionStoreCase(unittest.TestCase):
    """A temp HOME-like layout for every provider, patched into the readers."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.claude = os.path.join(self.tmp.name, "claude", "-home-u")
        self.codex = os.path.join(self.tmp.name, "codex", "2026", "09", "15")
        self.grok = os.path.join(self.tmp.name, "grok", "%2Fhome%2Fu")
        self.local = Path(self.tmp.name) / "local-sessions"
        for d in (self.claude, self.codex, self.grok, self.local):
            os.makedirs(d)
        self.patches = [
            patch.object(sessions, "CLAUDE_PROJECTS", os.path.join(self.tmp.name, "claude")),
            patch("vision.codex.CODEX_SESSIONS", os.path.join(self.tmp.name, "codex")),
            patch("vision.grok.GROK_SESSIONS", os.path.join(self.tmp.name, "grok")),
            patch("vision.local.SESSIONS_DIR", self.local),
            patch("vision.turnjournal.JOURNAL_DIR", Path(self.tmp.name) / "chat-journals"),
            patch.object(sessions, "EXPORT_DIR", os.path.join(self.tmp.name, "Documents", "vision")),
        ]
        for p in self.patches:
            p.start()
        sessions._parsed.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def age(self, path: str, seconds: float) -> None:
        t = time.time() - seconds
        os.utime(path, (t, t))


class DeletedSessionTests(SessionStoreCase):
    """Claude Code deletes a session file after 30 days: the chat's own journal stands in for it."""

    def chat(self, name: str, sid: str, *turns, title="", began=None, provider_model="opus") -> ChatJournal:
        journal = ChatJournal(name)
        journal.append("chat", title=title, model=provider_model, session_id=began, workdir=self.tmp.name)
        for said, reply in turns:
            journal.append("start", text=said)
            journal.append("delta", text=reply[:3])
            journal.append("done", text=reply, session_id=sid)
        return journal

    def test_a_deleted_session_is_listed_found_read_searched_and_exported(self):
        self.chat("one", "gone-1", ("where is the funnel", "On port 8765."), ("and now?", "Still there."))
        _write(os.path.join(self.claude, "here.jsonl"), _claude("here", ("user", "a newer one"), ("assistant", "yes")))
        self.assertEqual([s.id for s in sessions.list_sessions("claude")], ["here"])  # only where it's asked for
        listed = sessions.list_sessions("claude", kept=True)
        self.assertEqual({s.id for s in listed}, {"here", "gone-1"})
        gone = next(s for s in listed if s.id == "gone-1")
        self.assertEqual((gone.title, gone.cwd, gone.provider), ("where is the funnel", self.tmp.name, "claude"))
        self.assertEqual([s.id for s in sessions.list_sessions("claude", limit=1, kept=True)], ["here"])
        self.assertEqual(sessions.find_any_session("gone").id, "gone-1")
        self.assertEqual([m["text"] for m in sessions.session_history("claude", "gone-1", limit=0)],
                         ["where is the funnel", "On port 8765.", "and now?", "Still there."])
        self.assertEqual(len(sessions.session_history("claude", "gone-1", limit=2)), 2)
        [hit] = sessions.grep_sessions(["8765"])
        self.assertEqual((hit.info.id, hit.lines), ("gone-1", [("assistant", "On port 8765.")]))
        from vision.cli import app

        self.assertIn("gone-1", CliRunner().invoke(app, ["sessions"]).output)
        out = sessions.export_session(gone, os.path.join(self.tmp.name, "out.md"))
        self.assertIn("Still there.", Path(out).read_text(encoding="utf-8"))

    def test_a_session_that_still_has_its_file_is_read_from_it_and_listed_once(self):
        self.chat("one", "aaaa", ("hi", "journal"))
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa", ("user", "hi"), ("assistant", "file")))
        self.assertEqual([s.id for s in sessions.list_sessions("claude", kept=True)], ["aaaa"])
        self.assertEqual(sessions.session_history("claude", "aaaa")[-1]["text"], "file")

    def test_a_chat_carried_on_in_a_new_session_is_listed_as_that_one(self):
        self.chat("old", "gone-1", ("hi", "hello"))
        self.chat("new", "gone-2", ("and then?", "this"), began="gone-1")
        self.assertEqual([s.id for s in sessions.list_sessions("claude", kept=True)], ["gone-2"])

    def test_another_providers_chats_and_private_workers_stay_out(self):
        self.chat("gpt", "codex-1", ("hi", "hello"), provider_model="gpt-5.5")
        self.chat("worker", "gone-1", (json.dumps({"type": "vision_task"}), "done"))
        self.assertEqual(sessions.list_sessions("claude", kept=True), [])

    def test_a_turn_under_way_or_waiting_is_no_part_of_the_kept_conversation(self):
        journal = self.chat("one", "gone-1", ("hi", "hello"))
        journal.claim()  # the chat is open
        journal.append("queued", text="later")
        journal.append("start", text="now")
        kept = sessions.session_history("claude", "gone-1")
        journal.release()
        self.assertEqual([m["text"] for m in kept], ["hi", "hello"])

    def test_a_changed_file_is_read_again(self):
        path = os.path.join(self.claude, "aaaa.jsonl")
        _write(path, _claude("aaaa", ("user", "first title")))
        self.assertEqual(sessions.list_sessions("claude")[0].title, "first title")
        sessions.list_sessions("claude")[0].title = "changed by a caller"
        self.assertEqual(sessions.list_sessions("claude")[0].title, "first title")
        _write(path, _claude("aaaa", ("user", "another title")))
        self.assertEqual(sessions.list_sessions("claude")[0].title, "another title")

    def test_a_session_several_chats_ran_is_listed_once_as_the_last_of_them(self):
        for first, second in (("aaa", "zzz"), ("zzz", "aaa")):  # whichever way their random ids sort
            with self.subTest(first=first):
                shutil.rmtree(turnjournal.JOURNAL_DIR, ignore_errors=True)
                self.chat(first, "gone-1", ("hi", "hello"), title="Old name")
                self.age(str(turnjournal.JOURNAL_DIR / f"{first}.jsonl"), 60)
                self.chat(second, "gone-1", ("again", "yes"), title="New name", began="gone-1")
                [info] = sessions.list_sessions("claude", kept=True)
                self.assertEqual(info.title, "New name")
                self.assertEqual(turnjournal.session_titles(), {})
                for name, title in ((first, "Older"), (second, "Newer")):
                    ChatJournal(name).append("title", title=title)
                self.age(str(turnjournal.JOURNAL_DIR / f"{first}.jsonl"), 60)
                self.assertEqual(turnjournal.session_titles(), {"gone-1": "Newer"})
                self.chat("mmm", "gone-2", ("more", "sure"), began="gone-1")
                self.assertEqual([s.id for s in sessions.list_sessions("claude", kept=True)], ["gone-2"])
                self.chat("nnn", "gone-1", ("back here", "ok"), began="gone-1")  # and taken up again after that
                self.assertEqual([s.id for s in sessions.list_sessions("claude", kept=True)], ["gone-1", "gone-2"])

    def test_a_failed_try_to_carry_it_on_does_not_replace_the_conversation(self):
        for sid in ("gone-1", "made-up"):  # whichever id the failure came with
            with self.subTest(sid=sid):
                shutil.rmtree(turnjournal.JOURNAL_DIR, ignore_errors=True)
                self.chat("one", "gone-1", ("hi", "hello"))
                late = ChatJournal("terminal-1")
                late.append("chat", source="terminal", model="opus", session_id="gone-1")
                late.append("base", history=[])
                late.append("start", text="still there?")
                late.append("done", text="", error="No conversation found", session_id=sid)
                [info] = sessions.list_sessions("claude", kept=True)
                self.assertEqual((info.id, info.title), ("gone-1", "hi"))
                self.assertEqual([m["text"] for m in sessions.session_history("claude", "gone-1")], ["hi", "hello"])

    def test_a_reopened_chat_keeps_the_start_its_own_journal_was_not_given(self):
        self.chat("one", "gone-1", ("question 0 seedlings", "answer 0"), *((f"question {i}", f"answer {i}") for i in range(1, 100)))
        whole = sessions.session_history("claude", "gone-1", limit=0)
        for name in ("two", "three"):  # opened again, twice
            again = ChatJournal(name)
            again.append("chat", model="opus", session_id="gone-1")
            again.append("base", history=whole[-sessions.HISTORY_LIMIT + 1:] + [{"role": "note", "text": "a picture"}])
            again.append("start", text=f"in {name}")
            again.append("done", text="ok", session_id="gone-1")
        texts = [m["text"] for m in sessions.session_history("claude", "gone-1", limit=0)]
        self.assertEqual(texts[:200], [m["text"] for m in whole])
        self.assertEqual(texts[200:], ["a picture", "in three", "ok"])
        [hit] = sessions.grep_sessions(["seedlings"])  # said before the reopened ones begin
        self.assertEqual(hit.lines, [("user", "question 0 seedlings")])

    def test_two_records_of_a_conversation_meet_though_they_differ_a_little(self):
        def rows(*said):
            return [{"role": role, "text": text} for m in said for role, text in (("user", m), ("assistant", f"re {m}"))]

        earlier = rows("a", "b", "c", "d", "e", "f")
        for later in (rows("d", "e", "f", "g"), rows("d and a file", "e", "f", "g"), rows("d", "sent meanwhile", "f", "g"),
                      rows("d", "g"), rows("c", "d", "e", "f", "g")[1:]):  # the last begins with a reply
            with self.subTest(later=later[0]["text"]):
                joined = [m["text"] for m in turnjournal._joined(earlier, later)]
                self.assertEqual((joined[:6], joined[-1], joined.count("re d")), (["a", "re a", "b", "re b", "c", "re c"], "re g", 1))
        goal = [{"role": role, "text": f"{role} {i}"} for i in range(30) for role in ("note", "assistant")]
        self.assertEqual(turnjournal._joined(rows("a", "b", "a") + goal, goal + rows("a")), rows("a", "b", "a") + goal + rows("a"))
        self.assertEqual(turnjournal._joined(earlier, rows("x")), rows("x"))
        self.assertEqual(turnjournal._joined([], rows("a")), rows("a"))

    def test_a_turn_the_computer_went_down_in_is_part_of_it(self):
        journal = self.chat("one", "gone-1", ("hi", "hello"))
        journal.append("start", text="paint the shed")
        journal.append("delta", text="Which col")
        whole = ["hi", "hello", "paint the shed", "Which col"]
        self.assertEqual([m["text"] for m in sessions.session_history("claude", "gone-1")], whole)
        self.assertEqual(len(sessions.grep_sessions(["shed"])), 1)
        journal.claim()
        journal.append("start", text="go on with that")  # the message under way, which this is read for
        kept = sessions.session_history("claude", "gone-1")
        journal.release()
        self.assertEqual([m["text"] for m in kept], whole)

    def test_only_what_claude_code_deleted_is_offered_again(self):
        self.chat("gpt", "codex-1", ("hi", "hello"), provider_model="gpt-5.5")
        self.assertEqual(sessions.list_sessions("codex", kept=True), [])  # Codex would carry it on knowing nothing of it
        # A local model no longer listed passes for Claude's: its session has its file, in another store.
        self.chat("local", "loc-1", ("hi", "hello"), provider_model="qwen-old-13b")
        with patch.dict(REGISTRY["local"].hooks, {"session_paths": f"{__name__}:_local_paths"}):
            self.assertEqual(sessions.list_sessions("claude", kept=True), [])

    def test_every_conversation_listed_can_be_opened(self):
        for i in range(230):
            path = os.path.join(self.claude, f"s{i:03}.jsonl")
            _write(path, _claude(f"s{i:03}", ("user", f"chat {i}")))
            self.age(path, i)
        self.assertEqual(sessions.list_sessions("claude", limit=1000)[-1].id, "s229")
        self.assertEqual(sessions.find_any_session("s229").title, "chat 229")

    # -- its next message

    def brain(self, sid: str, **cfg):
        from vision.brain import Brain
        from vision.config import BrainConfig

        with patch("vision.brain.find_claude", return_value="claude"):
            brain = Brain(BrainConfig(model="opus", **{"keep_alive_s": 600, **cfg}), session_id=sid)
        self.addCleanup(brain.close)
        return brain

    def ask(self, brain, prompt: str, *answers, says="No conversation found with session ID: {}", why="resume_target_not_found"):
        """One message, and what each claude started for it was sent. An answer of None: the session is refused."""
        import test_providers

        class Refused(test_providers._LiveProcess):  # it says so and exits, with code 1
            def _write(self, value):
                super()._write(value)
                if self.messages:
                    self.q.put(None)

            def __iter__(self):
                yield from super().__iter__()
                self.returncode = 1

            def _close(self):
                self.stdin.closed = True

        def process(answer):
            if answer is not None:
                return test_providers._LiveProcess([test_providers.KeepAliveTests._events(answer)])
            return Refused([[{  # Claude Code 2.1.358's answer, word for word
                "type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 0, "session_id": brain.session_id,
                "errors": [says.format(brain.session_id)], **({"startup_failure_reason": why} if why else {})}]])

        platform.node()  # Windows may start a process for it, once: not while Popen is a stand-in
        processes = [process(a) for a in answers]
        with patch("vision.brain.subprocess.Popen", side_effect=processes) as popen, patch("vision.brain.Brain._remember_session"):
            turn = brain.ask(prompt)
        self.resumed = ["--resume" in call.args[0] for call in popen.call_args_list]
        return turn, [p.messages for p in processes[:popen.call_count]]

    def test_the_next_message_starts_afresh_with_the_conversation_handed_over(self):
        self.chat("one", "gone-1", ("remember 42", "Noted."))
        brain = self.brain("gone-1")
        brain.shell = "$ ls\nnotes.txt"
        turn, sent = self.ask(brain, "which number?", None, "42", why="")  # a Claude Code that gives no reason
        self.assertEqual((turn.text, turn.is_error), ("42", False))
        self.assertEqual(self.resumed, [True, False])
        for part in ("User: remember 42", "Vision: Noted.", "notes.txt", "which number?"):
            self.assertIn(part, sent[1][0])
        self.assertNotEqual(brain.session_id, "gone-1")

    def test_a_chat_that_once_changed_account_is_handed_all_of_it_too(self):
        self.chat("one", "gone-1", ("remember 42", "Noted."), ("and 43", "Both."))
        for left in (None, "User: remember 42"):  # nothing after a restart, else what was said before the change
            with self.subTest(left=left):
                brain = self.brain("gone-1")
                brain.switched, brain._switch_transcript = True, left
                turn, sent = self.ask(brain, "which numbers?", None, "42 and 43")
                self.assertFalse(turn.is_error)
                self.assertIn("Vision: Noted.\n\nUser: and 43", sent[1][0])

    def test_with_nothing_kept_the_error_stands_however_often_it_is_tried(self):
        # ... and no model answers as if there had been no conversation. A worker's is never kept.
        self.chat("worker", "gone-1", ("the task", "done"))
        for brain in (self.brain("never-ours"), self.brain("gone-1", keep_alive_s=0)):
            brain.task_mode = brain.session_id == "gone-1"
            for _ in range(2):
                sid = brain.session_id
                turn, _ = self.ask(brain, "hello?", None)
                self.assertEqual((turn.is_error, turn.error), (True, f"No conversation found with session ID: {sid}"))
                self.assertEqual((self.resumed, brain.session_id), ([True], sid))

    def test_a_refusal_for_another_reason_is_shown_and_the_session_stays(self):
        self.chat("one", "here", ("remember 42", "Noted."))
        brain = self.brain("here", keep_alive_s=0)
        says = "Session here is running in the background"
        turn, _ = self.ask(brain, "which number?", None, "42", says=says, why="session_held_by_background")
        self.assertEqual((turn.error, self.resumed, brain.session_id), (says, [True], "here"))

    def test_words_the_session_never_saw_are_handed_over_where_there_are_more_of_them(self):
        self.chat("one", "gone-1", ("remember 42", "Noted."))
        brain = self.brain("gone-1")
        brain.switched, brain._switch_transcript = True, "User: remember 42\n\nVision: Noted.\n\nUser: said aloud\n\nVision: Heard."
        _, sent = self.ask(brain, "and?", None, "ok")
        self.assertIn("said aloud", sent[1][0])
        # A session stopped before anything was saved in it, begun with an earlier conversation.
        brain = self.brain("never-ours")
        brain.handoff = "User: the earlier talk"
        turn, sent = self.ask(brain, "and?", None, "ok")
        self.assertFalse(turn.is_error)
        self.assertIn("the earlier talk", sent[1][0])
        # ... and one begun with nothing: what was asked is known.
        stopped = ChatJournal("two")
        stopped.append("chat", model="opus", session_id=None)
        stopped.append("start", text="paint the shed")
        stopped.append("done", text="", error="cancelled", session_id="stopped-1")
        turn, sent = self.ask(self.brain("stopped-1"), "go on", None, "ok")
        self.assertIn("paint the shed", sent[1][0])

    def test_stop_and_messages_sent_during_the_first_try_are_not_lost(self):
        self.chat("one", "gone-1", ("remember 42", "Noted."))
        brain, history = self.brain("gone-1"), sessions.session_history
        first = brain._ask

        def steered(*args, **kwargs):  # sent while claude was starting
            turn = first(*args, **kwargs)
            brain._pending_steers["x"] = "and another thing"
            brain._ask = first
            return turn

        brain._ask = steered
        self.ask(brain, "which number?", None, "42")
        self.assertEqual(brain.take_untaken_steers(), ["and another thing"])

        def stopped(*args, **kwargs):
            brain.cancel()
            return history(*args, **kwargs)

        brain = self.brain("gone-1")
        with patch("vision.sessions.session_history", stopped):
            turn, _ = self.ask(brain, "which number?", None, "42")
        self.assertEqual((turn.error, self.resumed, brain.session_id), ("cancelled", [True], "gone-1"))
        brain = self.brain("gone-1")
        close = brain.close

        def slow_to_go():  # Stop, while the first claude takes its time to exit
            close()
            brain._cancelled = True

        with patch.object(brain, "close", slow_to_go):
            turn, _ = self.ask(brain, "which number?", None, "42")
        self.assertEqual((turn.error, self.resumed), ("cancelled", [True]))

    def test_a_very_long_conversation_is_handed_over_from_its_end(self):
        self.chat("one", "gone-1", ("the first", "a" * 3000), ("the last", "b" * 500))
        brain = self.brain("gone-1")
        with patch.object(brain, "context_window", return_value=1000):
            _, sent = self.ask(brain, "go on", None, "ok")
        self.assertIn("the last", sent[1][0])
        self.assertIn("[earlier turns omitted]", sent[1][0])
        self.assertNotIn("a" * 3000, sent[1][0])

    def test_what_a_failed_turn_reports_on_the_side_is_not_its_error(self):
        import test_providers

        self.chat("one", "here", ("remember 42", "Noted."))
        platform.node()
        half = [{"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Half"}}}]
        for before, errors, error in (([], ["[ede_diagnostic] sessions", "Request failed with status code 429"], "error_during_execution"),
                                      (half, ["McpToolCallError: No conversation found"], "McpToolCallError: No conversation found")):
            with self.subTest(errors=errors):
                brain = self.brain("here")
                failed = test_providers._LiveProcess([before + [{"type": "result", "subtype": "error_during_execution", "is_error": True,
                                                                 "session_id": "here", "errors": errors}]])
                with patch("vision.brain.subprocess.Popen", side_effect=[failed]), patch("vision.brain.Brain._remember_session"):
                    self.assertEqual(brain.ask("hi").error, error)  # neither a limit nor a lost session: not run again
                self.assertEqual(brain.session_id, "here")


def _local_paths():
    return ["/sessions/loc-1.json"]


class GrepTests(SessionStoreCase):
    def test_every_word_must_appear_and_newest_session_comes_first(self):
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa",
            ("user", "set up the Tailscale funnel"),
            ("assistant", "Funnel is on.\nIt publishes port 8765."),
            ("user", [{"type": "tool_result", "content": "tailscale funnel: tool output"}]),
        ))
        _write(os.path.join(self.claude, "bbbb.jsonl"), _claude("bbbb", ("user", "what about tailscale alone"), ("assistant", "it's a VPN")))
        _write(os.path.join(self.claude, "cccc.jsonl"), [{"type": "user", "entrypoint": "cli", "cwd": "/x", "message": {"content": "tailscale funnel interactively"}}])
        self.age(os.path.join(self.claude, "aaaa.jsonl"), 3600)
        self.age(os.path.join(self.claude, "bbbb.jsonl"), 60)
        hits = sessions.grep_sessions(["tailscale", "funnel"])
        self.assertEqual([m.info.id for m in hits], ["aaaa"])  # bbbb lacks "funnel"; cccc is not Vision's
        self.assertEqual(hits[0].lines, [("user", "set up the Tailscale funnel"), ("assistant", "Funnel is on.")])
        self.assertEqual(hits[0].total, 2)
        hits = sessions.grep_sessions(["TAILSCALE"])
        self.assertEqual([m.info.id for m in hits], ["bbbb", "aaaa"])  # newest first
        self.assertEqual(sessions.grep_sessions([]), [])
        self.assertEqual(sessions.grep_sessions(["nowhere"]), [])

    def test_best_lines_are_kept_in_conversation_order_unless_all_are_asked_for(self):
        turns = [("user", "lock one")] + [("assistant", f"lock and key {i}" if i == 2 else f"lock {i}") for i in range(5)]
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa", *turns))
        [m] = sessions.grep_sessions(["lock", "key"])
        self.assertEqual(m.total, 6)
        self.assertEqual(len(m.lines), sessions.GREP_LINES)
        self.assertIn(("assistant", "lock and key 2"), m.lines)  # the line with both words is in
        self.assertEqual(m.lines, sorted(m.lines, key=lambda l: turns.index(l)))  # conversation order
        [m] = sessions.grep_sessions(["lock", "key"], per_session=0)
        self.assertEqual(len(m.lines), 6)

    def test_every_provider_is_searched_and_one_can_be_chosen(self):
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa", ("user", "the shared word")))
        sid = "01a0b5b5-c272-75f2-93f0-6d2733f9572f"
        _write(os.path.join(self.codex, f"rollout-2026-09-18T14-09-43-{sid}.jsonl"), [
            {"type": "session_meta", "payload": {"id": sid, "cwd": "/w", "originator": "codex_exec"}},
            {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "You are Vision, a personal AI assistant"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "codex has the shared word"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "yes"}]}},
        ])
        gsid = "g-vision"
        os.makedirs(os.path.join(self.grok, gsid))
        with open(os.path.join(self.grok, gsid, "system_prompt.txt"), "w") as f:
            f.write("You are Vision, a personal AI assistant running locally.")
        with open(os.path.join(self.grok, gsid, "summary.json"), "w") as f:
            json.dump({"info": {"id": gsid, "cwd": "/w"}, "generated_title": "Grok one", "last_active_at": "2026-09-18T12:00:00Z"}, f)
        _write(os.path.join(self.grok, gsid, "chat_history.jsonl"), [
            {"type": "user", "content": [{"type": "text", "text": "<user_query>\ngrok says the shared word\n</user_query>"}]},
            {"type": "assistant", "content": "indeed"},
        ])
        with open(self.local / "loc1.json", "w") as f:
            json.dump({"at": time.time(), "messages": [{"role": "user", "content": "local shared word"}, {"role": "assistant", "content": "ok"}]}, f)
        hits = sessions.grep_sessions(["shared", "word"])
        self.assertEqual(sorted(m.info.provider for m in hits), ["claude", "codex", "grok", "local"])
        self.assertEqual([m.info.provider for m in sessions.grep_sessions(["shared"], providers=("grok",))], ["grok"])
        self.assertEqual(sessions.grep_sessions(["shared"], providers=("grok",))[0].lines, [("user", "grok says the shared word")])

    def test_raw_prefilter_skips_files_without_the_word_but_not_escaped_words(self):
        path = os.path.join(self.claude, "aaaa.jsonl")
        _write(path, _claude("aaaa", ("user", "crème brûlée \"quoted\"")))
        self.assertTrue(sessions._file_may_contain(path, ["quoted"]))
        self.assertFalse(sessions._file_may_contain(path, ["absent"]))
        self.assertTrue(sessions._file_may_contain(path, ["brûlée"]))  # json escapes it: not pre-checked
        self.assertTrue(sessions._file_may_contain(path, ['"quoted"']))
        self.assertFalse(sessions._file_may_contain(os.path.join(self.claude, "gone.jsonl"), ["x"]))
        [m] = sessions.grep_sessions(["brûlée"])
        self.assertEqual(m.info.id, "aaaa")

    def test_match_window_centres_a_long_line_on_its_first_match(self):
        line = "a" * 300 + " needle " + "b" * 300
        shown = sessions.match_window(line, ["needle"], width=60)
        self.assertEqual(len(shown), 62)
        self.assertTrue(shown.startswith("…") and shown.endswith("…"))
        self.assertIn("needle", shown)
        self.assertEqual(sessions.match_window("short needle", ["needle"], width=60), "short needle")
        self.assertTrue(sessions.match_window("needle" + "x" * 100, ["needle"], width=20).startswith("needle"))


class ExportTests(SessionStoreCase):
    def test_markdown_has_a_title_a_meta_line_and_a_section_per_turn(self):
        text = sessions.export_markdown("Fix the lock", "claude", [
            {"role": "user", "text": "fix the lock"},
            {"role": "assistant", "text": "looking\n\npatched", "agents": [{"id": 1}]},
            {"role": "user", "text": "   "},
        ], when=time.mktime((2026, 10, 21, 9, 5, 0, 0, 0, -1)), model="Opus 5")
        self.assertEqual(text, "# Fix the lock\n\nClaude · Opus 5 · 2026-10-21 09:05\n\n## You\n\nfix the lock\n\n## Vision\n\nlooking\n\npatched\n")
        self.assertTrue(sessions.export_markdown("", "codex", []).startswith("# Vision conversation\n\nCodex · "))

    def test_default_path_is_dated_slugged_and_never_overwrites(self):
        when = time.mktime((2026, 10, 21, 9, 5, 0, 0, 0, -1))
        path = sessions.export_path("Fix the lock, please!", when)
        self.assertEqual(path, os.path.join(self.tmp.name, "Documents", "vision", "2026-10-21-fix-the-lock-please.md"))
        os.makedirs(os.path.dirname(path))
        Path(path).write_text("x")
        self.assertTrue(sessions.export_path("Fix the lock, please!", when).endswith("-fix-the-lock-please-2.md"))
        self.assertTrue(sessions.export_path("???", when).endswith("-conversation.md"))
        self.assertLessEqual(len(os.path.basename(sessions.export_path("w" * 200, when))), len("2026-10-21-") + 48 + len(".md"))

    def test_export_session_writes_the_file_where_asked(self):
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa", ("user", "fix the lock"), ("assistant", "done")))
        info = sessions.find_any_session("aaaa")
        path = sessions.export_session(info)
        self.assertTrue(path.startswith(os.path.join(self.tmp.name, "Documents", "vision")))
        self.assertIn("## You\n\nfix the lock\n\n## Vision\n\ndone\n", Path(path).read_text())
        folder = os.path.join(self.tmp.name, "out") + os.sep
        self.assertTrue(sessions.export_session(info, folder).startswith(folder))
        exact = os.path.join(self.tmp.name, "deep", "notes.md")
        self.assertEqual(sessions.export_session(info, exact, model="Opus 5"), exact)
        self.assertIn("Claude · Opus 5 · ", Path(exact).read_text(encoding="utf-8"))
        empty = sessions.SessionInfo("none", "claude", "nothing", time.time())
        with self.assertRaises(ValueError):
            sessions.export_session(empty)


class SessionsCommandTests(SessionStoreCase):
    def setUp(self):
        super().setUp()
        from vision.cli import app

        self.app = app
        self.runner = CliRunner()
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa", ("user", "set up the Tailscale funnel"), ("assistant", "Funnel is on.")))
        _write(os.path.join(self.claude, "bbbb.jsonl"), _claude("bbbb", ("user", "hello there"), ("assistant", "hi")))

    def invoke(self, *args):
        return self.runner.invoke(self.app, ["sessions", *args], env={"COLUMNS": "200"})

    def test_bare_and_list_show_a_table(self):
        for args in ((), ("list",), ("list", "-p", "claude", "-n", "5")):
            r = self.invoke(*args)
            self.assertEqual(r.exit_code, 0, r.output)
            self.assertIn("aaaa", r.output)
            self.assertIn("set up the Tailscale funnel", r.output)
            self.assertIn("/home/u", r.output)
        self.assertEqual(self.invoke("list", "-p", "nope").exit_code, 2)

    def test_grep_prints_a_block_per_conversation(self):
        r = self.invoke("grep", "tailscale", "FUNNEL")
        self.assertEqual(r.exit_code, 0, r.output)
        self.assertIn("aaaa · set up the Tailscale funnel · Claude ·", r.output)
        self.assertIn("you › set up the Tailscale funnel", r.output)
        self.assertIn("vision › Funnel is on.", r.output)
        self.assertNotIn("bbbb", r.output)
        self.assertEqual(self.invoke("grep", "nothing-like-this").exit_code, 1)

    def test_export_writes_markdown_and_says_where(self):
        out = os.path.join(self.tmp.name, "saved.md")
        r = self.invoke("export", "aa", "-o", out)
        self.assertEqual(r.exit_code, 0, r.output)
        self.assertIn("saved to", r.output)
        self.assertIn("## Vision\n\nFunnel is on.", Path(out).read_text())
        self.assertEqual(self.invoke("export", "zzzz").exit_code, 1)


if __name__ == "__main__":
    unittest.main()
