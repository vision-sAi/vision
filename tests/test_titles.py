"""A chat's title, written by a model once the chat has a subject (vision/titles.py)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones and models)
from held_journals import released_journals
from test_server_branch import _hub, _quiet

from vision import titles
from vision.turnjournal import session_titles


class CleanTests(unittest.TestCase):
    def test_a_title_is_kept_and_tidied(self):
        for answer, title in (("Betroom stats bug", "Betroom stats bug"),
                              ('"chat list names".', "Chat list names"),
                              ("Title: Paris trip in May", "Paris trip in May"),
                              ("**Dentist reminder**\n", "Dentist reminder"),
                              ("Current title: Free up C drive", "Free up C drive"),
                              ("Make driving feel good, handbrake slides and steering", "Make driving feel good"),
                              ("iPhone drawer rows", "iPhone drawer rows")):
            self.assertEqual(titles.clean(answer), title)

    def test_what_is_not_a_title_is_thrown_away(self):
        for answer in (None, "", "NONE", "none.", "Hello", "Hello Vision", "How are you?", "What should we name these",
                       "I can't name this conversation", "Sorry, there is no subject yet", "Here's a title: Chat names",
                       "Chat about names", "Two\nlines", "…", "A title that goes on for far too many words to be one",
                       "Supercalifragilisticexpialidocious pneumonoultramicroscopic names"):
            self.assertEqual(titles.clean(answer), "", answer)


class SubjectTests(unittest.TestCase):
    def test_a_greeting_is_not_a_subject(self):
        for text in ("Hello.", "Hello, Vision. How are you?", "hey vision what's up", "Testing, one two three", "can you hear me",
                     "[Attached image: C:\\x\\y.jpg]"):
            self.assertTrue(titles.small_talk(text), text)
            self.assertFalse(titles.has_subject([{"role": "user", "text": text}, {"role": "assistant", "text": "All good. What are we building?"}]))
        for text in ("Hello Vision, why does my loop only run once", "weather?", "How could we make these chat names way better"):
            self.assertTrue(titles.has_subject([{"role": "user", "text": text}]), text)

    def test_no_model_is_asked_about_a_chat_with_no_subject(self):
        with patch.object(titles, "ask") as ask:
            self.assertEqual(titles.write([{"role": "user", "text": "Hello."}, {"role": "assistant", "text": "Hi."}]), "")
        ask.assert_not_called()

    def test_the_model_reads_the_start_and_the_end_under_the_current_title(self):
        rows = [{"role": "note", "text": "Continued on Laptop"}]
        for i in range(10):
            rows += [{"role": "user", "text": f"question {i} " + "x" * 900}, {"role": "assistant", "text": f"answer {i}"}]
        text = titles.message(rows, current="Old name")
        self.assertTrue(text.startswith("Current title: Old name\n\nUser: question 0 "))
        self.assertIn("[…]", text)
        self.assertNotIn("question 3", text)
        self.assertTrue(text.endswith("Assistant: answer 9"))
        self.assertNotIn("Continued on", text)
        self.assertLess(len(text), 6000)


    def test_the_users_words_outweigh_the_assistants(self):
        text = titles.message([{"role": "user", "text": "u" * 500}, {"role": "assistant", "text": "a" * 500}])
        self.assertIn("u" * 500, text)
        self.assertNotIn("a" * (titles.REPLY_CHARS + 1), text)

    def test_an_answer_that_is_no_title_is_asked_for_once_more(self):
        rows = [{"role": "user", "text": "how do I clear the library"}]
        for answers, title, calls in ((["Sure!", "Clear the library"], "Clear the library", 2), (["Sure!", "Sure!", "Late"], "", 2),
                                      (["NONE", "Late"], "", 1), ([None, "Late"], "", 1)):
            with patch.object(titles, "ask", side_effect=answers) as ask:
                self.assertEqual((titles.write(rows), ask.call_count), (title, calls))

    def test_the_model_hears_of_a_current_title_only_when_there_is_one(self):
        rows = [{"role": "user", "text": "how do I clear the library"}]
        with patch.object(titles, "ask", return_value="Clear the library") as ask:
            titles.write(rows)
            self.assertNotIn("Current title", ask.call_args.kwargs["prompt"])
            titles.write(rows, "Clear the library")
            self.assertIn("Current title", ask.call_args.kwargs["prompt"])


async def _say(chat, text: str) -> None:
    await chat.run_turn(text, False, False)
    await asyncio.sleep(0)  # the title's task starts
    for _ in range(400):
        if not chat._titling:
            return
        await asyncio.sleep(0.01)


class ChatTitleTests(unittest.TestCase):
    def _chat(self, stack: ExitStack, tmp: str, answers: list):
        _quiet(stack, tmp)
        asked = []

        def ask(text, **kw):
            asked.append((text, kw))
            return answers.pop(0)

        stack.enter_context(patch.object(titles, "ask", ask))
        hub = _hub()
        chat = hub.open_chat()
        posted = []
        hub.post = posted.append
        return hub, chat, asked, posted

    def test_a_chat_is_named_once_it_has_a_subject_looked_at_once_more_and_then_left(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, ["NONE", "Chat list names", "Chat list names", "Never asked"])
            asyncio.run(_say(chat, "Hello, Vision."))
            self.assertEqual((chat.title, asked), ("Hello, Vision.", []), "a greeting: the first message stands in, no model asked")
            asyncio.run(_say(chat, "is this thing on, mate"))
            self.assertEqual((chat.title, len(asked)), ("Hello, Vision.", 1), "the model found no subject either")
            asyncio.run(_say(chat, "how could we make these chat names way better"))
            self.assertEqual(chat.title, "Chat list names")
            self.assertEqual(asked[-1][1]["prefer"], "claude", "the chat's own provider is asked first")
            self.assertNotIn("Current title", asked[-1][0])
            titled = [ev for ev in posted if ev.get("type") == "chat" and ev.get("title") == "Chat list names"]
            self.assertTrue(titled, "every app hears of it")
            self.assertEqual(session_titles()[chat.session_id], "Chat list names", "Chat history shows it too")

            for text in ("and how does Claude do it", "ok build it"):
                asyncio.run(_say(chat, text))
            self.assertEqual(len(asked), 2, "not before a few more turns")
            asyncio.run(_say(chat, "ship it"))
            self.assertEqual(len(asked), 3)
            self.assertTrue(asked[-1][0].startswith("Current title: Chat list names\n\n"))
            self.assertEqual(chat.title, "Chat list names")
            for text in ("one", "two", "three", "four"):
                asyncio.run(_say(chat, text))
            self.assertEqual(len(asked), 3, "it has had its second look: the title stays")
            chat.journal.release()  # the old process is gone

            again = _hub().chats[chat.id]
            self.assertEqual((again.title, again._title_by, again._title_final), ("Chat list names", "auto", True))

    def test_the_second_look_renames_a_chat_that_became_about_something_else(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, ["Weather in Austin", "Betroom stats bug"])
            for text in ("what's the weather in Austin", "now the betroom script", "the stats are off", "by one row"):
                asyncio.run(_say(chat, text))
            self.assertEqual((chat.title, len(asked)), ("Betroom stats bug", 2))

    def test_a_first_title_written_before_a_restart_still_gets_its_second_look(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, ["Weather in Austin", "Betroom stats bug"])
            asyncio.run(_say(chat, "what's the weather in Austin"))
            chat.journal.release()
            again = _hub().chats[chat.id]
            self.assertEqual((again.title, again._title_by, again._title_final), ("Weather in Austin", "auto", False))
            for text in ("now the betroom script", "the stats are off", "by one row"):
                asyncio.run(_say(again, text))
            self.assertEqual(again.title, "Betroom stats bug")

    def test_the_users_own_title_and_a_given_one_are_never_replaced(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, ["Never asked"] * 4)
            chat.rename("Mine")
            given = hub.open_chat(title="Morning brief")
            for c in (chat, given):
                asyncio.run(_say(c, "what's the weather in Austin"))
            self.assertEqual((chat.title, given.title, asked), ("Mine", "Morning brief", []))

    def test_a_rename_while_the_model_thinks_wins(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, [])

            def ask(text, **kw):
                chat.rename("Mine")
                return "Weather in Austin"

            with patch.object(titles, "ask", ask):
                asyncio.run(_say(chat, "what's the weather in Austin"))
            self.assertEqual(chat.title, "Mine")

    def test_junk_from_the_model_leaves_the_first_message_and_the_asking_stops(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, ["I can't help with that.", "Sure!", None, "What is the weather?", "Sure!", None, "Late"])
            for i in range(6):
                asyncio.run(_say(chat, f"what's the weather in Austin, take {i}"))
            self.assertEqual((chat.title, len(asked)), ("what's the weather in Austin, take 0", titles.TRIES + 2), "two of them asked twice")

    def test_titles_off_in_the_config(self):
        with tempfile.TemporaryDirectory() as tmp, released_journals(), ExitStack() as stack:
            hub, chat, asked, posted = self._chat(stack, tmp, ["Never asked"])
            hub.cfg.remote.titles = False
            asyncio.run(_say(chat, "what's the weather in Austin"))
            self.assertEqual((chat.title, asked), ("what's the weather in Austin", []))


if __name__ == "__main__":
    unittest.main()
