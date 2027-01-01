"""What a worker has been doing (vision/worklog.py), read from the session its provider keeps: Claude Code's and Codex's."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import worklog
from vision.brain import ToolCall

AT = "2027-01-01T02:28:40.000Z"


def said(text):
    return {"type": "assistant", "timestamp": AT, "message": {"content": [{"type": "text", "text": text}]}}


def calls(ref, name="Bash", **args):
    return {"type": "assistant", "timestamp": AT, "message": {"content": [{"type": "tool_use", "id": ref, "name": name, "input": args}]}}


def gave(ref, output, error=False, **more):
    return {"type": "user", "timestamp": AT, "message": {"content": [{"type": "tool_result", "tool_use_id": ref, "content": output, "is_error": error}]}, **more}


def task(**what):
    return {"type": "user", "timestamp": AT, "message": {"content": json.dumps(what)}}


class _Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (patch("vision.sessions.CLAUDE_PROJECTS", str(self.dir / "claude")), patch("vision.codex.CODEX_SESSIONS", str(self.dir / "codex")),
                  patch("vision.turnjournal.JOURNAL_DIR", self.dir / "journals"), patch.object(worklog, "_read", {})):
            p.start()
            self.addCleanup(p.stop)
        self.thread = {"provider": "claude", "session_id": "s1", "state": "working"}

    def write(self, *records, end="\n", provider="claude"):
        path = self.dir / ("claude/-code-shop/s1.jsonl" if provider == "claude" else "codex/2027/01/01/rollout-2027-01-01T02-28-40-s1.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write("".join((r if isinstance(r, str) else json.dumps(r, separators=(",", ":"))) + end for r in records))

    def shape(self, **which):
        return [(r["n"], r["role"], r["text"], [(t["name"], t["detail"], t["done"]) for t in r["tools"]]) for r in worklog.view(self.thread, **which)["rows"]]


class ClaudeTests(_Files):
    def test_what_it_said_has_what_it_then_did_under_it(self):
        self.write(task(type="vision_task", task={"objective": "Make the strap fit"}),
                   {"type": "api-request-blob", "body": {"role": "user"}},  # the CLI's own records
                   said("Looking at how the strap is built."), calls("t1", command="cd /code/shop && cat strap.py", description="Read the strap's code"),
                   gave("t1", "width = 4"), calls("t2", "Edit", file_path="/code/shop/strap.py", old_string="width = 4", new_string="width = 5"))
        self.assertEqual(self.shape(), [(0, "user", "Make the strap fit", []),
                                        (1, "assistant", "Looking at how the strap is built.", [("Bash", "Read the strap's code", True), ("Edit", "/code/shop/strap.py", False)])])
        row = worklog.view(self.thread)["rows"][1]
        read, edit = row["tools"]
        self.assertEqual((read["output"], read["input"][0], read["at"]), ("width = 4", ["description", "Read the strap's code"], len(row["text"])))
        self.assertEqual(edit["diff"][0]["lines"], ["-width = 4", "+width = 5"])
        self.write(gave("t2", "done", toolUseResult={"structuredPatch": [{"oldStart": 7, "newStart": 7, "lines": ["-width = 4", "+width = 5"]}]}),
                   said("It fits now."), calls("t3", "StructuredOutput", status="completed", summary="The strap fits.", changes=["Wider strap"]))
        row, *_, last = worklog.view(self.thread)["rows"][1:]
        self.assertEqual((row["tools"][1]["done"], row["tools"][1]["diff"][0]["old"]), (True, 7))
        self.assertEqual((last["text"], last["tools"]), ("The strap fits.\n\nChanged:\n- Wider strap", []))

    def test_following_it_brings_only_what_is_new(self):
        self.write(said("One."), calls("t1", command="ls"), said("Two."), calls("t2", command="make"))
        first = worklog.view(self.thread)
        self.assertEqual((first["total"], first["working"], first["session"]), (2, True, "s1"))
        self.assertEqual(worklog.view(self.thread, since=first["rev"])["rows"], [])
        self.write(gave("t1", "a.py"))  # one further up is over
        new = worklog.view(self.thread, since=first["rev"])
        self.assertEqual([(r["n"], r["tools"][0]["done"]) for r in new["rows"]], [(0, True)])
        self.write(said("Three."))
        self.assertEqual([r["text"] for r in worklog.view(self.thread, since=new["rev"])["rows"]], ["Three."])

    def test_a_record_that_is_still_being_written_is_read_once_it_is_whole(self):
        whole = json.dumps(said("Two."))
        self.write(said("One."))
        self.write(whole[:40], end="")
        self.assertEqual([r[2] for r in self.shape()], ["One."])
        self.write(whole[40:])
        self.assertEqual([r[2] for r in self.shape()], ["One.", "Two."])

    def test_a_file_that_was_written_anew_is_read_anew(self):
        self.write(said("One."), said("Two."))
        self.shape()
        (self.dir / "claude/-code-shop/s1.jsonl").unlink()
        self.write(said("Other."))
        self.assertEqual([r[2] for r in self.shape()], ["Other."])

    def test_it_comes_in_pages(self):
        self.write(*[said(f"Part {n}.") for n in range(50)])
        self.assertEqual([r[0] for r in self.shape(limit=3)], [47, 48, 49])
        self.assertEqual([r[0] for r in self.shape(before=47, limit=3)], [44, 45, 46])
        self.assertEqual(self.shape(before=0), [])
        with patch.object(worklog, "PAGE_CHARS", 20):
            self.assertEqual([r[0] for r in self.shape()], [48, 49])

    def test_a_long_row_goes_on_in_another(self):
        self.write(said("Going through them."), *[calls(f"t{n}", "Read", file_path=f"/a/{n}.py") for n in range(worklog.ROW_CALLS + 2)])
        self.assertEqual([(text, len(tools)) for _, _, text, tools in self.shape()], [("Going through them.", worklog.ROW_CALLS), ("", 2)])

    def test_the_short_form_leaves_out_what_came_back(self):
        self.write(said("One."), calls("t1", command="ls"), gave("t1", "x" * 9000))
        self.assertEqual(len(worklog.view(self.thread)["rows"][0]["tools"][0]["output"]), worklog.OUTPUT_CHARS)
        self.assertEqual(set(worklog.view(self.thread, brief=True)["rows"][0]["tools"][0]), {"type", "id", "name", "detail", "done", "is_error", "at"})

    def test_what_is_not_its_own_is_left_out(self):
        self.write({**said("A helper's words."), "isSidechain": True}, {**task(type="x"), "isMeta": True}, task(type="vision_peer_started"),
                   {"type": "user", "message": {"content": "<system-reminder>…</system-reminder>"}}, "not json", said("Mine."),
                   {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued…"}})
        self.assertEqual([r[1:3] for r in self.shape()], [("assistant", "Mine."), ("note", worklog.SUMMED_UP)])

    def test_what_it_was_told_as_it_worked(self):
        self.write(said("One."), {"type": "attachment", "attachment": {"type": "queued_command", "prompt": json.dumps({"type": "vision_task_update", "message": "Blue, please"})}},
                   {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "<task-notification>…"}}, task(type="vision_task_resume", message="…"), said("Two."))
        self.assertEqual([r[1:3] for r in self.shape()], [("assistant", "One."), ("user", "Blue, please"),
                                                          ("note", "Vision restarted here, and it picked up where it was."), ("assistant", "Two.")])

    def test_nothing_runs_in_one_that_stopped(self):
        self.write(calls("t1", command="make"))
        self.assertEqual(self.shape(), [(0, "assistant", "", [("Bash", "make", False)])])
        self.thread["state"] = "idle"
        self.assertEqual(self.shape(), [(0, "assistant", "", [("Bash", "make", True)])])

    def test_one_that_has_no_session_has_done_nothing_yet(self):
        self.assertEqual(worklog.view({"state": "working"}), {"rows": [], "total": 0, "rev": 0, "session": "", "working": True})
        self.assertEqual(worklog.view(self.thread)["rows"], [])


class CodexTests(_Files):
    def setUp(self):
        super().setUp()
        self.thread["provider"] = "codex"

    def item(self, what, ref="i1", **more):
        return {"timestamp": AT, "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": what, "id": ref, **more}}}

    def test_it_reads_the_same(self):
        self.write(self.item("UserMessage", content=[{"type": "text", "text": json.dumps({"type": "vision_task", "task": {"objective": "Fix it"}})}]),
                   self.item("AgentMessage", content=[{"type": "Text", "text": "Running the tests first."}]), self.item("Reasoning"),
                   self.item("CommandExecution", "c1", command=["/bin/bash", "-lc", "cd shop && pytest -q"], exit_code=1, status="completed", aggregated_output="1 failed"),
                   self.item("FileChange", "c2", changes={"/code/a.py": {"type": "update", "unified_diff": "@@ -3,1 +3,1 @@\n-old\n+new"},
                                                          "/code/b.py": {"type": "add", "content": "one\ntwo"}}),
                   self.item("Extension", "c3", kind="web.search", query="strap width"), self.item("ImageView", "c4", path="file:///tmp/a.png"), provider="codex")
        self.assertEqual(self.shape(), [(0, "user", "Fix it", []), (1, "assistant", "Running the tests first.", [
            ("Bash", "pytest -q", True), ("Edit", "/code/a.py, /code/b.py", True), ("WebSearch", "strap width", True), ("Read", "/tmp/a.png", True)])])
        ran, changed, *_ = worklog.view(self.thread)["rows"][1]["tools"]
        self.assertEqual((ran["is_error"], ran["output"]), (True, "1 failed"))
        self.assertEqual([h["lines"] for h in changed["diff"]], [["-old", "+new"], ["+one", "+two"]])

    def test_the_command_under_way_is_the_one_its_worker_told_of(self):
        """Codex writes a call down when it is over."""
        self.write(self.item("AgentMessage", content=[{"type": "Text", "text": "Testing."}]), self.item("CommandExecution", "c1", command="ls"), provider="codex")
        done = {"id": "c1", "name": "Bash", "detail": "ls", "done": True}
        self.thread["calls"] = [done]
        before = worklog.view(self.thread)
        self.assertEqual(len(before["rows"][0]["tools"]), 1)
        self.thread["calls"] = [done, {"id": "c2", "name": "Bash", "detail": "make", "done": False}]
        now = worklog.view(self.thread, since=before["rev"])
        self.assertEqual([(t["detail"], t["done"]) for t in now["rows"][0]["tools"]], [("ls", True), ("make", False)])
        self.write(self.item("CommandExecution", "c2", command="make", aggregated_output="built"), provider="codex")
        now = worklog.view(self.thread, since=now["rev"])
        self.assertEqual([(t["detail"], t["done"], t["output"]) for t in now["rows"][0]["tools"]], [("ls", True, ""), ("make", True, "built")])


class WordsTests(_Files):
    def test_one_whose_provider_keeps_only_words_has_its_newest_calls(self):
        self.thread.update(provider="local", calls=[{"id": "a", "name": "Read", "detail": "a.py", "done": True}, {"id": "b", "name": "Bash", "detail": "make", "done": False}])
        with patch("vision.runs.thread_history", return_value=[{"role": "user", "text": "Fix it"}, {"role": "assistant", "text": "On it."}]):
            self.assertEqual(self.shape(), [(0, "user", "Fix it", []), (1, "assistant", "On it.", [("Read", "a.py", True), ("Bash", "make", False)])])
            self.thread["state"] = "idle"
            self.assertEqual(len(self.shape()), 2)

    def test_a_command_without_a_description_says_what_it_is(self):
        for command, says in {"cd /code/shop && git status": "git status", "set -e\ncd ios; xcodebuild": "xcodebuild", "# Look at the strap\nls": "Look at the strap",
                              "python3 - <<'E'\nimport json\nE": "Run a short Python script", "cd a; python3 - <<E\n# Count the rows\nE": "Count the rows",
                              "cat > /tmp/a.py <<'E'\nx\nE": "Write /tmp/a.py", "#!/bin/sh\necho hi": "echo hi", "cd /only": "cd /only", "": "",
                              "ssh box 'bash -s' < a.sh": "ssh box 'bash -s' < a.sh", "#": "#"}.items():
            self.assertEqual(worklog.plain_command(command), says, command)
        self.assertEqual(worklog.plain_detail("Bash", {"command": "cd a && ls", "description": "List the files"}), "List the files")

    def test_a_command_that_only_looks_says_so(self):
        for command, says in {"cat a/story.py a/learn.py b.py": "Read story.py and 2 more", "sed -n 1,120p NOTES.md": "Read NOTES.md",
                              "sed -n '/a/,/b/p;30p' f.py; wc -l f.py": "Read f.py", "cat x.log 2>&1 | tail -3": "Read x.log",
                              "grep -n \"^def a\\|b\" -A3 web/parts.py 2>/dev/null | head -60": "Search parts.py",
                              "for i in $(seq 1 22); do grep -q \"DONE\\|rror\" $O && break; sleep 5; done; tail -2 $O": "Wait for it to finish",
                              "sleep 20; cat /tmp/o.log": "Wait for it to finish", "until grep -q done a.log; do sleep 2; done": "Wait for it to finish",
                              "mkdir -p out; UA=\"A b\"; curl -O x.y/z": "curl -O x.y/z"}.items():
            self.assertEqual(worklog.plain_command(command), says, command)

    def test_a_command_that_changes_something_is_shown_as_it_is(self):
        for command in ("cat a; rm -rf b", "cat a.txt > b.txt", "cat a | tee b", "cat a & rm b", "cat a && (rm b)", "cat $(rm b)", 'cat "$(rm b)"', "cat `rm b`",
                        "cat a <(rm b)", "for f in a b; do rm $f; sleep 1; done", "for i in $(seq 1 3); do rm b; sleep 1; done", "find . -name '*.py' -delete", "sort -ob a",
                        "find . -exec rm {} +", "sed -i '' s/a/b/ c.py", "sed -n '1e rm b' a", "sed -n 'w b' a", "sed -n -e 1p a", "rg --pre ./x foo a",
                        "if test -f a; then rm a; fi; cat b", "while read f; do rm $f; done < a", "sleep 5; git push", "env cat a", "cat 'a"):
            self.assertEqual(worklog.plain_command(command), command)

    def test_a_call_as_its_record_keeps_it(self):
        call = ToolCall("t1", "Bash", "cd a && ls", input=[["command", "cd a && ls"]])
        self.assertEqual(worklog.call_of(call), {"id": "t1", "name": "Bash", "detail": "ls", "done": False})
        self.assertEqual(worklog.call_of(SimpleNamespace(name="Read", detail="a.py")), {"id": "", "name": "Read", "detail": "a.py", "done": False})
        self.assertEqual((worklog.words_of(" Now\n the tests. "), worklog.words_of('{"status": "completed"}'), worklog.words_of("")), ("Now the tests.", "", ""))


if __name__ == "__main__":
    unittest.main()
