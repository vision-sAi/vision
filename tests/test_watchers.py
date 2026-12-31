import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import watchers
from vision.watchers import Watches, changes, clean, judge, page_text, parse_every


class CleanTest(unittest.TestCase):
    def test_intervals(self):
        self.assertEqual(parse_every("5m"), 300)
        self.assertEqual(parse_every("1h30m"), 5400)
        self.assertEqual(parse_every("90"), 90)
        with self.assertRaises(ValueError):
            parse_every("soon")

    def test_rejects_bad_watches(self):
        for body in ({}, {"cmd": "x", "url": "https://a"}, {"url": "ftp://a"}, {"cmd": "x", "every": "5s"},
                     {"cmd": "x", "when": "match"}, {"cmd": "x", "pattern": "("}, {"url": "https://a", "when": "ok"},
                     {"cmd": "x", "when": "sometime"}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                clean(body)

    def test_a_pattern_means_match_and_the_title_defaults_to_what_it_runs(self):
        w = clean({"cmd": "gh pr view 3", "pattern": "MERGED", "every": "2m"})
        self.assertEqual((w["when"], w["every"], w["title"], w["enabled"]), ("match", 120, "gh pr view 3", True))


class JudgeTest(unittest.TestCase):
    def test_change_takes_a_baseline_then_fires_on_a_difference_and_switches_off(self):
        w = clean({"cmd": "x"})
        self.assertIsNone(judge(w, True, "a\nb", ""))  # the baseline
        self.assertIsNone(judge(w, True, "a\nb", ""))
        told = judge(w, True, "a\nc", "")
        self.assertEqual(told["kind"], "fired")
        self.assertIn("+c", told["detail"])
        self.assertIn("-b", told["detail"])
        self.assertFalse(w["enabled"])
        self.assertIsNone(w["next_check"])

    def test_match_fires_on_the_edge_only_and_again_after_it_cleared_with_keep(self):
        w = clean({"cmd": "x", "pattern": "merged", "keep": True})
        self.assertIsNone(judge(w, True, "OPEN", ""))
        told = judge(w, True, "state: MERGED\nother", "")
        self.assertEqual((told["kind"], told["detail"]), ("fired", "state: MERGED"))
        self.assertIsNone(judge(w, True, "MERGED", ""))  # still matching: once is enough
        self.assertIsNone(judge(w, True, "OPEN", ""))
        self.assertIsNotNone(judge(w, True, "MERGED", ""))
        self.assertTrue(w["enabled"])
        self.assertEqual(w["fired"], 2)

    def test_ok_fires_when_the_command_starts_succeeding(self):
        w = clean({"cmd": "x", "when": "ok"})
        self.assertIsNone(judge(w, False, "down", ""))
        self.assertEqual(judge(w, True, "up", "")["text"], "succeeded")

    def test_failures_leave_the_baseline_and_are_told_once(self):
        w = clean({"cmd": "x"})
        judge(w, True, "a", "")
        told = [judge(w, False, "", "boom") for _ in range(watchers.ERRORS_TELL + 2)]
        self.assertEqual([t["kind"] for t in told if t], ["failing"])
        self.assertIsNone(judge(w, True, "a", ""))  # same as before the failures: nothing changed
        self.assertEqual(w["errors"], 0)


class CheckTest(unittest.TestCase):
    def test_a_command_in_the_users_shell(self):
        with patch("vision.procs.user_shell", lambda c: [sys.executable, "-c", c]):
            self.assertEqual(watchers.check({"cmd": "print('hi')", "when": "change"}), (True, "hi", ""))
            ok, _, error = watchers.check({"cmd": "import sys; print('no'); sys.exit(3)", "when": "change"})
            self.assertFalse(ok)
            self.assertIn("exit 3", error)
            # for `ok` a failing command is the answer, not an error
            self.assertEqual(watchers.check({"cmd": "import sys; sys.exit(1)", "when": "ok"}), (False, "", ""))

    def test_page_text_drops_scripts_and_tags(self):
        raw = "<html><head><script>var t = Date.now()</script><style>p{}</style></head><body><p>Price: &pound;5</p>\n<div>In stock</div></body></html>"
        self.assertEqual(page_text(raw, "text/html"), "Price: £5\nIn stock")

    def test_changes_are_capped(self):
        out = changes("", "\n".join(str(i) for i in range(50)), limit=5)
        self.assertTrue(out.endswith("… and 45 more lines"))


class StoreTest(unittest.TestCase):
    def test_due_hands_a_watch_out_once_until_its_result_is_in(self):
        with tempfile.TemporaryDirectory() as d:
            store = Watches(Path(d) / "w.json")
            w = store.add({"cmd": "x", "every": "1m"})
            self.assertNotIn("last_output", w)
            self.assertEqual([x["id"] for x in store.due()], [w["id"]])
            self.assertEqual(store.due(now=w["created"] + 120), [])  # still running
            store.record(w["id"], True, "a", "")
            self.assertEqual(len(store.due(now=w["created"] + 120)), 1)
            again = Watches(Path(d) / "w.json")  # kept on disk, with its baseline
            self.assertTrue(again.get(w["id"])["last_hash"])
            self.assertTrue(store.delete(w["id"]))
            self.assertIsNone(store.record(w["id"], True, "b", ""))


class FiringTest(unittest.TestCase):
    def _hub(self, d):
        from vision import server
        from vision.config import Config

        hub = server.Hub(Config(), Mock(session_id=None), "tok", log=lambda *_: None, follow_defaults=False,
                         open_initial=False, journal_enabled=False)
        hub.watches = Watches(Path(d) / "w.json")
        hub.pushed = []
        hub.push = lambda title, body, chat="", **kw: hub.pushed.append((title, body, chat))
        return hub

    def test_a_watch_without_then_notes_its_chat_and_pushes(self):
        with tempfile.TemporaryDirectory() as d:
            hub = self._hub(d)
            chat = Mock(id="c1", closed=False)
            hub.chats = {"c1": chat}
            w = hub.watches.add({"cmd": "x", "pattern": "MERGED", "title": "PR 3 merged", "chat": "c1"})
            asyncio.run(hub.watch_fired(w, {"kind": "fired", "text": "matched", "detail": "MERGED"}))
            self.assertEqual(hub.pushed, [("Watch: PR 3 merged", "MERGED", "c1")])
            self.assertIn("PR 3 merged matched", chat.remind.call_args[0][0])
            chat.queue.assert_not_called()

    def test_then_runs_its_prompt_in_the_chat_with_what_it_saw(self):
        with tempfile.TemporaryDirectory() as d:
            hub = self._hub(d)
            chat = Mock(id="c1", closed=False, busy=False, _pending=[])  # (a terminal's chat: it takes it as typed there)
            hub.chats = {"c1": chat}
            w = hub.watches.add({"cmd": "make", "title": "build", "then": "say what broke", "chat": "c1"})
            asyncio.run(hub.watch_fired(w, {"kind": "fired", "text": "changed", "detail": "+error: x"}))
            prompt = chat.queue.call_args[0][0]
            self.assertTrue(prompt.startswith("[Scheduled: Watch: build] say what broke"))
            self.assertIn("+error: x", prompt)

    def test_the_loop_checks_and_tells(self):
        with tempfile.TemporaryDirectory() as d:
            hub = self._hub(d)
            hub.chats = {}
            w = hub.watches.add({"cmd": "x", "when": "ok", "title": "site up"})
            with patch.object(watchers, "check", lambda _w: (True, "200", "")):
                async def go():
                    await hub._check_watch(asyncio.get_running_loop(), hub.watches.due()[0])
                asyncio.run(go())
            self.assertEqual(hub.pushed, [("Watch: site up", "200", "")])
            self.assertFalse(hub.watches.get(w["id"])["enabled"])


if __name__ == "__main__":
    unittest.main()
