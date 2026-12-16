"""/find: the matches in the transcript, stepping through them, and the view staying on one."""
import random
import re
import tempfile
import os
import unittest
from types import SimpleNamespace

from prompt_toolkit.data_structures import Size
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.keys import Keys
from prompt_toolkit.output import DummyOutput

from vision.ui import (FIND_HERE_STYLE, FIND_STYLE, ChatScreen, SlashCommand, _Entry, _mark_row, find_in_rows, notice_grid, reply_grid,
                       shell_grid, user_grid)

UP, DOWN, ESC = Keys.Up, Keys.Down, Keys.Escape


def literal(text: str) -> re.Pattern:
    return re.compile(re.escape(text), re.IGNORECASE)


class _Sized(DummyOutput):
    size = Size(rows=20, columns=60)

    def get_size(self):
        return self.size


def _screen(test: unittest.TestCase, rows: int = 10, columns: int = 60) -> ChatScreen:
    """A chat screen that is never run: `frame` draws its transcript in a window of `rows` lines."""
    from prompt_toolkit.application import create_app_session

    d = test.enterContext(tempfile.TemporaryDirectory())
    pipe = test.enterContext(create_pipe_input())
    out = _Sized()
    out.size = Size(rows=rows + 8, columns=columns)
    test.enterContext(create_app_session(input=pipe, output=out))
    return ChatScreen(os.path.join(d, "history"), lambda: "ready")


def frame(s: ChatScreen) -> list[str]:
    return "".join(f[1] for f in s._transcript_text() if "[ZeroWidthEscape]" not in f[0]).split("\n")


def marked(s: ChatScreen, style: str) -> str:
    return "".join(f[1] for f in s._transcript_text() if f[0].endswith(style))


def resize(s: ChatScreen, rows: int, columns: int) -> None:
    s.app.output.size = Size(rows=rows + 8, columns=columns)


def press(s: ChatScreen, key) -> None:
    binding = [b for b in s.app.key_bindings.get_bindings_for_keys((key,)) if b.filter()][-1]
    binding.handler(SimpleNamespace(app=s.app))


def past(s: ChatScreen, text: str):
    return s.add_past_reply(text, [])


class MatchingTests(unittest.TestCase):
    def found(self, renderable, text: str, width: int = 40) -> list[str]:
        e = _Entry(renderable)
        rows = ["".join(f[1] for f in row if "[ZeroWidthEscape]" not in f[0]) for row in e.lines(width)]
        return ["|".join(rows[r][a:b] for r, a, b in m) for m in e.find(literal(text), width)]

    def test_any_case_and_taken_literally(self):
        self.assertEqual(self.found(user_grid("Foo foo FOO f.o"), "foo"), ["Foo", "foo", "FOO"])
        self.assertEqual(self.found(user_grid("Foo foo FOO f.o"), "f.o"), ["f.o"])

    def test_every_phrase_is_found_however_it_wraps(self):
        rng = random.Random(7)
        words = [f"{''.join(rng.choices('abcdefgh', k=rng.randint(1, 11)))}{i}" for i in range(60)]
        text = " ".join(words)
        for name, make in (("message", user_grid), ("reply", reply_grid), ("quote", lambda t: reply_grid("> " + t)),
                           ("list", lambda t: reply_grid("- one\n- " + t)), ("code", lambda t: reply_grid(f"```text\n{t}\n```"))):
            for width in (24, 31, 40, 57, 80):
                e = _Entry(make(text))
                for i in range(len(words) - 2):
                    phrase = " ".join(words[i:i + 3])
                    self.assertEqual(len(e.find(literal(phrase), width)), 1, (name, width, phrase))

    def test_a_streamed_reply_matches_across_its_wraps_too(self):
        s = _screen(self)
        words = [f"word{i}" for i in range(80)]
        e = past(s, " ".join(words))
        for width in (24, 33, 60):
            for i in range(78):
                self.assertEqual(len(e.find(literal(" ".join(words[i:i + 2]) + " "), width)), 1, (width, i))

    def test_bold_links_and_inline_code_do_not_split_a_match(self):
        md = "The **cache** is in `server.py`, see [the notes](https://example.com/x) first."
        self.assertEqual(self.found(reply_grid(md), "the cache is in server.py, see the notes", 80),
                         ["The cache is in server.py, see the notes"])

    def test_a_word_longer_than_the_row_is_one_word(self):
        url = "https://example.com/" + "a" * 50 + "end"
        self.assertEqual("".join(self.found(user_grid("see " + url), url)).replace("|", ""), url)
        self.assertEqual(len(self.found(reply_grid("- " + url), "aaend")), 1)

    def test_wide_characters(self):
        text = "日本語の文章はとても長いので折り返される必要がありますそうですね"
        for make in (user_grid, reply_grid):
            for width in (21, 24, 33):
                for i in range(len(text) - 4):
                    self.assertEqual(len(self.found(make(text), text[i:i + 4], width)), 1, (width, i))

    def test_lines_that_merely_follow_each_other_are_not_joined(self):
        self.assertEqual(self.found(user_grid("foo\nbar"), "foo bar"), [])
        self.assertEqual(self.found(user_grid("foo\nbar"), "foobar"), [])
        self.assertEqual(self.found(reply_grid("one\n\ntwo"), "one two"), [])

    def test_only_the_conversation_is_searched(self):
        for block in (notice_grid("needle"), shell_grid("needle")):
            self.assertEqual(_Entry(block).find(literal("needle"), 60), [])

    def test_tool_rows_are_not_searched(self):
        from vision.brain import ToolCall

        s = _screen(self)
        e = s.add_past_reply("Looking for the needle. Got it.", [(23, ToolCall("t", "Bash", "grep needle", done=True, output="needle"))])
        self.assertEqual(len(e.find(literal("needle"), 60)), 1)
        e.toggle_fold()
        self.assertIn("grep needle", "".join(f[1] for row in e.lines(60) for f in row))
        self.assertEqual(len(e.find(literal("needle"), 60)), 1)
        (r, a, b), = e.find(literal("got it"), 60)[0]  # below the tool rows, at its real place in the lines
        self.assertEqual("".join(f[1] for f in e.lines(60)[r])[a:b], "Got it")

    def test_marking_keeps_the_text_links_and_handlers(self):
        def click(_ev):
            return None

        row = [("bold", "ab"), ("[ZeroWidthEscape]", "\x1b]8;;x\x1b\\"), ("", "cdef", click)]
        self.assertEqual(_mark_row(row, [(1, 3, "X"), (4, 5, "Y")]), [
            ("bold", "a"), ("bold X", "b"), row[1], (" X", "c", click), ("", "d", click), (" Y", "e", click), ("", "f", click)])

    def test_an_unchanged_entry_is_not_searched_again(self):
        from unittest.mock import patch

        e = _Entry(user_grid("needle"))
        pattern = literal("needle")
        with patch("vision.ui.find_in_rows", wraps=find_in_rows) as scan:
            for _ in range(5):
                e.find(pattern, 60)
            self.assertEqual(scan.call_count, 1)
            e.find(pattern, 50)
            self.assertEqual(scan.call_count, 2)


class FindTests(unittest.TestCase):
    def chat(self, n: int = 12, **kw) -> ChatScreen:
        s = _screen(self, **kw)
        for i in range(n):
            s.add(user_grid(f"question {i} about the needle"), gap_before=True)
            past(s, f"Answer {i}.\n\nSome more lines.\n\nAnd the end of it.")
        frame(s)
        return s

    def status(self, s) -> str:
        return "".join(f[1] for f in s._status_text())

    def test_goes_to_the_most_recent_and_counts(self):
        s = self.chat()
        s.find("NEEDLE")
        shown = frame(s)
        self.assertTrue(any("question 11" in row for row in shown))
        self.assertEqual(marked(s, FIND_HERE_STYLE), "needle")
        self.assertIn("12/12", self.status(s))

    def test_steps_both_ways_and_round_the_ends(self):
        s = self.chat()
        s.find("needle")
        for key, which in ((DOWN, 1), (UP, 12), (UP, 11), (Keys.ControlP, 10), (Keys.ControlN, 11)):
            press(s, key)
            shown = frame(s)
            self.assertIn(f"{which}/12", self.status(s))
            self.assertTrue(any(f"question {which - 1} " in row for row in shown), (key, which))
            self.assertEqual(marked(s, FIND_HERE_STYLE), "needle")

    def test_arrows_belong_to_the_box_while_something_is_typed(self):
        s = self.chat()
        s.find("needle")
        s.area.buffer.set_document(Document("half a message", 4))
        self.assertFalse([b for b in s.app.key_bindings.get_bindings_for_keys((UP,)) if b.filter() and "_find" in b.handler.__name__])
        press(s, Keys.ControlP)
        self.assertEqual(s._find_count, (11, 12))
        self.assertIn("Ctrl-P", self.status(s))

    def test_esc_closes_the_search_before_it_cancels_the_reply(self):
        s = self.chat()
        cancelled = []
        s.on_cancel = lambda: cancelled.append(1)
        s.find("needle")
        press(s, UP), press(s, UP)
        frame(s)
        top = s._view[0]
        s.busy = True
        press(s, ESC)
        frame(s)
        self.assertEqual((cancelled, s._view[0]), ([], top))
        self.assertEqual(marked(s, FIND_HERE_STYLE) + marked(s, FIND_STYLE), "")
        self.assertIn("ready", self.status(s))
        press(s, ESC)
        self.assertEqual(cancelled, [1])

    def test_no_matches_leaves_the_view_alone(self):
        s = self.chat()
        s.scroll_by(-9)
        frame(s)
        top, entries = s._view[0], len(s.entries)
        s.find("haystack")
        frame(s)
        self.assertEqual((s._view[0], len(s.entries)), (top, entries))
        self.assertIn("No matches for “haystack”", self.status(s))
        self.assertIsNone(s._find)

    def test_bare_find_repeats_the_last_one_or_says_how(self):
        s = self.chat()
        s.find("")
        self.assertIn("/find <words>", self.status(s))
        s.find("needle")
        press(s, ESC)
        s.find("")
        frame(s)
        self.assertIn("12/12", self.status(s))

    def test_a_resize_keeps_the_match_and_shows_it(self):
        s = self.chat()
        s.find("the needle")
        for _ in range(5):
            press(s, UP)
        for rows, columns in ((10, 24), (5, 24), (4, 100), (25, 60)):
            resize(s, rows, columns)
            frame(s)
            frame(s)
            self.assertEqual(s._find_count, (7, 12))
            self.assertEqual(marked(s, FIND_HERE_STYLE), "the needle", (rows, columns))

    def test_a_streaming_reply_adds_matches_without_moving_the_view(self):
        s = self.chat()
        e = s.start_reply()
        self.addCleanup(s.end_reply, e)
        e.gate = None
        s.find("needle")
        before = frame(s)
        row = next(i for i, text in enumerate(before) if "question 11" in text)
        for n in range(1, 30):
            e.buf += f"line {n} has a needle\n\n"
            e.reveal_all()
            e.full(60)
            e.invalidate()
            shown = frame(s)
            now = next(i for i, text in enumerate(shown) if "question 11" in text)
            self.assertIn(now, (row, row - 1))  # one line at most: off the row the jump pill takes
            self.assertEqual(s._find_count, (12, 12 + n))
            self.assertEqual(marked(s, FIND_HERE_STYLE), "needle")
        press(s, DOWN)
        self.assertEqual(s._find_count[0], 13)

    def test_a_block_added_below_does_not_take_the_view(self):
        s = self.chat()
        s.find("needle")
        press(s, DOWN)  # round to the first
        frame(s)
        s.add(notice_grid("something happened"))
        self.assertTrue(any("question 0 " in row for row in frame(s)))

    def test_scrolling_away_or_ctrl_end_lets_go_of_the_match(self):
        s = self.chat()
        s.find("needle")
        press(s, DOWN)
        frame(s)
        press(s, Keys.ControlEnd)
        frame(s)
        self.assertIsNone(s.scroll_top)
        self.assertEqual(s._find_count, (1, 12))
        s.scroll_by(-3)
        frame(s)
        self.assertFalse(any("question 0 " in row for row in frame(s)))
        press(s, DOWN)  # and stepping goes on from it
        self.assertTrue(any("question 1 " in row for row in frame(s)))

    def test_sending_a_message_closes_the_search_and_follows(self):
        s = self.chat()
        s.on_submit = lambda text: s.add(user_grid(text), gap_before=True)
        s.find("needle")
        press(s, DOWN)
        frame(s)
        s._submit("thanks")
        self.assertTrue(any("thanks" in row for row in frame(s)))
        self.assertIsNone(s._find)

    def test_the_transcript_being_replaced_is_survived(self):
        s = self.chat()
        s.find("needle")
        with s._lock:
            s.entries.clear()
        frame(s)
        self.assertEqual(s._find_count, (0, 0))
        press(s, UP)
        past(s, "one needle")
        frame(s)
        self.assertEqual(s._find_count, (1, 1))

    def test_the_slash_menu_keeps_its_own_keys(self):
        s = self.chat()
        s.commands = [SlashCommand("find", "find text"), SlashCommand("fast", "fast")]
        s.find("needle")
        s.area.buffer.set_document(Document("/f", 2))
        press(s, Keys.ControlN)
        self.assertEqual((s._menu_idx, s._find_count[0]), (1, 12))


if __name__ == "__main__":
    unittest.main()
