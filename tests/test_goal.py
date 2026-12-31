from __future__ import annotations

import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import goal, server
from vision.projects import unwrap_turn
from vision.turnjournal import ChatJournal, recover

MET = '{"verdict": "met", "reason": "42 passed."}'
NOT_YET = '{"verdict": "not_met", "reason": "2 tests still fail."}'


class _Turn:
    def __init__(self, text, error=""):
        self.text, self.session_id, self.model, self.error, self.is_error = text, "s1", "stub", error, bool(error)


class _Brain:
    provider = "claude"
    workdir = "/tmp"
    context = None

    def __init__(self, cfg, errors=()):
        self.cfg, self.session_id, self.handoff = cfg, "s1", None
        self.errors, self.asked = list(errors), []
        self.on_ask = None

    def resolved_model(self):
        return self.cfg.model

    def cancel(self):
        pass

    def ask(self, text, **_):
        self.asked.append(text)
        if self.on_ask:
            self.on_ask()
        return _Turn(f"reply {len(self.asked)}", self.errors.pop(0) if self.errors else "")


class GoalTextTests(unittest.TestCase):
    def test_what_counts_as_a_goal(self):
        self.assertEqual(goal.condition("/goal the tests pass"), "the tests pass")
        self.assertEqual(goal.condition("/goal line one\nline two"), "line one\nline two")
        for text in ("/goal", "/goal clear", "/goal STOP", "/goals are good", "my /goal is x"):
            self.assertEqual(goal.condition(text), "", text)
        self.assertIsNone(goal.argument("/goals are good"))

    def test_a_reloaded_history_shows_the_users_words_and_a_note(self):
        self.assertEqual(unwrap_turn(goal.first_prompt("a\nb")), ("user", "/goal a\nb"))
        self.assertEqual(unwrap_turn(goal.next_prompt(goal.Goal("x"), "2 fail.")), ("note", "Goal not met yet: 2 fail."))
        self.assertFalse(goal.first_prompt("x").startswith("/"))  # Claude Code would run it as its own command

    def test_only_a_clear_verdict_counts(self):
        self.assertEqual(goal.verdict(f"```json\n{MET}\n```"), ("met", "42 passed."))
        for answer in (None, "", "met", '{"verdict": "yes"}', "{broken}"):
            self.assertIsNone(goal.verdict(answer))

    def test_the_check_reads_what_the_tools_printed(self):
        text = goal.evidence(goal.Goal("tests pass"), [
            {"role": "assistant", "text": "Done.", "tools": [{"name": "Bash", "detail": "pytest", "output": "1 failed", "is_error": True}]}])
        self.assertIn("Tool failed: Bash pytest\n1 failed", text)

    def test_it_gives_up_at_the_limit(self):
        g = goal.Goal("x", turns=goal.MAX_TURNS - 1)
        with patch("vision.oneshot.one_shot", return_value=NOT_YET):
            goes_on, line, _ = goal.check(g, [])
        self.assertFalse(goes_on)
        self.assertIn("30 turns", line)


class GoalChatTests(unittest.TestCase):
    def _run(self, answers, text="/goal the tests pass", errors=(), before=None, on_check=None, journal=False):
        from vision.config import Config

        cfg = Config()
        cfg.remote.titles = False
        hub = server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, follow_defaults=False, open_initial=False,
                         journal_enabled=journal)
        events: list[dict] = []
        hub.post = events.append
        brain = _Brain(cfg.brain, errors)
        chat = hub.open_chat(brain, cfg)
        chat._transcript = []
        if before:
            before(hub, chat, brain)
        ws = Mock(send_json=AsyncMock())
        answers = list(answers)

        def one_shot(*_a, **_k):
            if on_check:
                on_check(chat)
            return answers.pop(0)

        async def go():
            await hub.handle(ws, {"type": "message", "chat": chat.id, "text": text})
            while chat._turn_task:
                await chat._turn_task

        with patch("vision.oneshot.one_shot", side_effect=one_shot) as asked, patch.object(chat, "take_checkpoint"):
            asyncio.run(asyncio.wait_for(go(), 20))
        return chat, brain, events, asked, [c.args[0] for c in ws.send_json.call_args_list]

    def test_it_goes_on_until_the_goal_is_met(self):
        chat, brain, events, asked, _ = self._run([NOT_YET, MET])
        self.assertEqual(len(brain.asked), 2)
        self.assertEqual(asked.call_count, 2)
        self.assertIn("2 tests still fail.", brain.asked[1])
        self.assertIsNone(chat.goal)
        self.assertFalse(chat.busy)
        self.assertEqual([(r["role"], r["text"]) for r in chat._transcript],
                         [("user", "/goal the tests pass"), ("assistant", "reply 1"),
                          ("note", "Goal not met yet: 2 tests still fail."), ("assistant", "reply 2"), ("note", "Goal met: 42 passed.")])
        shown = [e["goal"] and e["goal"]["turn"] for e in events if e["type"] == "chat"]
        self.assertEqual([t for i, t in enumerate(shown) if not i or t != shown[i - 1]][-3:], [1, 2, None])  # what the apps' strip says
        starts = [e for e in events if e["type"] == "start"]
        self.assertEqual(starts[0]["text"], "/goal the tests pass")  # the app matches it to the bubble it drew
        self.assertNotIn("note", starts[0])
        self.assertEqual(starts[1]["note"], "Goal not met yet: 2 tests still fail.")
        self.assertEqual([e["busy"] for e in events if e["type"] == "done"], [True, True, False])  # one "finished", at the end

    def test_blocked_or_uncheckable_stops(self):
        for answer, line in (('{"verdict": "blocked", "reason": "needs a login."}', "needs you: needs a login."), (None, "couldn't check it")):
            chat, brain, *_ = self._run([answer])
            self.assertEqual(len(brain.asked), 1)
            self.assertIsNone(chat.goal)
            self.assertIn(line, chat._transcript[-1]["text"])

    def test_a_failed_or_stopped_reply_ends_it_unchecked(self):
        for error, line in (("cancelled", "Goal stopped."), ("it broke", "Goal stopped: the last reply failed.")):  # out of usage: test_carry
            chat, brain, _, asked, _ = self._run([], errors=[error])
            asked.assert_not_called()
            self.assertIsNone(chat.goal)
            self.assertEqual(chat._transcript[-1]["text"], line)

    def test_stop_while_it_is_checked_ends_it_at_once(self):
        hold = threading.Event()

        def stop(chat):
            chat.cancel()
            hold.wait(2)

        chat, brain, events, *_ = self._run([NOT_YET], on_check=stop)
        hold.set()
        self.assertEqual(len(brain.asked), 1)
        self.assertEqual([r["text"] for r in chat._transcript if r["role"] == "note"], ["Goal stopped."])
        self.assertFalse([e for e in events if e["type"] == "done"][-1]["busy"])

    def test_a_message_sent_meanwhile_goes_first(self):
        said = []

        def say(chat):
            if not said:
                said.append(1)
                chat._pending.append(("use pytest", False, False, False, ""))

        _, brain, *_ = self._run([NOT_YET, MET], on_check=say)
        self.assertEqual(brain.asked[1], "use pytest")
        self.assertEqual(len(brain.asked), 2)  # its reply was checked in the goal's place

    def test_a_question_about_it_runs_no_turn(self):
        for text, line in (("/goal", "No goal set."), ("/goal clear", "No goal set.")):
            _, brain, _, _, sent = self._run([], text=text)
            self.assertEqual(brain.asked, [])
            self.assertIn(line, sent[0]["text"])

        def set_one(_hub, chat, _brain):
            chat.goal = goal.Goal("x")

        chat, brain, _, _, sent = self._run([], text="/goal clear", before=set_one)
        self.assertEqual(sent[0]["text"], "Goal cleared.")
        self.assertIsNone(chat.goal)

    def test_a_goal_is_never_steered_into_a_running_reply(self):
        def busy(_hub, chat, _brain):
            chat.busy, chat._driver = True, Mock()

        chat, brain, *_ = self._run([], before=busy)
        self.assertEqual([p[0] for p in chat._pending], ["/goal the tests pass"])
        self.assertFalse(chat.steer("/goal the tests pass"))
        chat._driver.steer.assert_not_called()

    def test_a_planned_restart_is_let_through_and_the_goal_kept(self):
        def restart(hub, _chat, _brain):
            hub.restart_wanted, hub.maybe_restart = "someone", lambda: None

        chat, brain, _, asked, _ = self._run([], before=restart)
        asked.assert_not_called()
        self.assertEqual(chat.goal.condition, "the tests pass")
        self.assertFalse(chat.busy)

    def test_the_journal_keeps_the_goal_until_it_is_over(self):
        with tempfile.TemporaryDirectory() as d:
            j = ChatJournal("abc", Path(d))
            j.append("chat", title="t")
            j.append("goal", goal=goal.Goal("x", turns=3).saved())
            self.assertEqual(goal.Goal.restored(recover(j.read())["goal"]).turns, 3)
            j.append("goal", goal=None)
            self.assertIsNone(recover(j.read())["goal"])


class GoalTerminalTests(unittest.TestCase):
    """The terminal's own chat runs the same loop (cli.chat), with its screen driven by hand."""

    def _chat(self, drive, one_shot, errors=()):
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        from held_journals import released_journals
        from vision import cli
        from vision.config import Config

        cfg = Config()
        cfg.brain.checkpoints = cfg.voice.enabled = False
        cfg.chat.notify_after_s = 0
        brain = _Brain(cfg.brain, errors)
        lines, failed = [], []

        def run(screen, pre_run=None):
            try:
                drive(screen, brain, lines)
            except BaseException as e:  # noqa: BLE001  (chat() must still close down)
                failed.append(e)

        real = cli.notice_grid
        with tempfile.TemporaryDirectory() as d, released_journals(), create_pipe_input() as pipe, \
                create_app_session(input=pipe, output=DummyOutput()), \
                patch("vision.turnjournal.JOURNAL_DIR", Path(d) / "journals"), patch("vision.config.STATE_DIR", Path(d)), \
                patch("vision.link.LinkHost", side_effect=OSError("no link")), patch("vision.onboard.first_run", return_value=None), \
                patch("vision.sessions.session_history", return_value=[]), patch.object(cli, "console"), \
                patch.object(cli, "_cfg", return_value=cfg), patch.object(cli, "_brain", return_value=brain), \
                patch.object(cli, "notice_grid", side_effect=lambda m, *a: lines.append(m) or real(m, *a)), \
                patch.object(cli.ChatScreen, "run", run), patch("vision.oneshot.one_shot", side_effect=one_shot):
            cli.chat(False, None, None, None, False)
        if failed:
            raise failed[0]
        return brain, lines

    @staticmethod
    def _until(true, what):
        import time

        end = time.monotonic() + 10
        while not true():
            if time.monotonic() > end:
                raise AssertionError(f"never happened: {what}")
            time.sleep(0.02)

    def test_it_goes_on_until_met(self):
        answers, seen, looked = [NOT_YET, MET], [], threading.Event()
        self.addCleanup(looked.set)

        def one_shot(text, **_):
            looked.wait(10)
            seen.append(text)
            return answers.pop(0)

        def drive(screen, _brain, lines):
            screen.on_submit("/goal the tests pass")
            self._until(lambda: screen.goal_fn(), "the goal shown")
            self.assertEqual(screen._frame_style(), "class:goal")
            self.assertIn("the tests pass", "".join(part[1] for part in screen._goal_text()))
            looked.set()
            self._until(lambda: any(x.startswith("Goal met") for x in lines), "the goal met")
            self._until(lambda: not screen.goal_fn(), "its line gone")
            self.assertEqual(screen._frame_style(), "")
            screen.area.text = "/goal x"
            self.assertEqual(screen._frame_style(), "class:goal")
            screen.area.text = ""
            screen.on_submit("/goal")

        brain, lines = self._chat(drive, one_shot)
        self.assertEqual(len(brain.asked), 2)
        self.assertTrue(brain.asked[0].startswith("[Goal] /goal the tests pass\n"))
        self.assertIn("2 tests still fail.", brain.asked[1])
        self.assertIn("reply 2", seen[1])  # the check read the journal's transcript
        self.assertIn("Goal not met yet: 2 tests still fail.", lines)
        self.assertTrue(lines[-1].startswith("no goal set"))

    def test_esc_while_it_is_checked_ends_it_at_once(self):
        checking, hold = threading.Event(), threading.Event()
        self.addCleanup(hold.set)

        def one_shot(*_a, **_k):
            checking.set()
            hold.wait(10)
            return NOT_YET

        def drive(screen, brain, lines):
            screen.on_submit("/goal the tests pass")
            self._until(checking.is_set, "the check")
            self._until(lambda: screen.busy_label.startswith("checking"), "the label")
            screen.on_cancel()
            self._until(lambda: not screen.busy, "the chat free again")
            screen.on_submit("hello")
            self._until(lambda: len(brain.asked) == 2, "the next message")

        brain, lines = self._chat(drive, one_shot)
        self.assertEqual(brain.asked[1], "hello")
        self.assertEqual(lines.count("Goal stopped."), 1)

    def test_a_failed_reply_ends_it(self):
        def drive(_screen, _brain, lines):
            _screen.on_submit("/goal x")
            self._until(lambda: any("the last reply failed" in x for x in lines), "the goal stopped")

        brain, _ = self._chat(drive, lambda *_a, **_k: self.fail("checked"), errors=["it broke"])
        self.assertEqual(len(brain.asked), 1)


if __name__ == "__main__":
    unittest.main()
