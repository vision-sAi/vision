"""Terminal UI pieces for Vision: the input box, the model picker, message rendering."""
from __future__ import annotations

import base64
import os
import re
import sys
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from prompt_toolkit.application import Application
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.formatted_text.utils import fragment_list_len
from prompt_toolkit.history import FileHistory, History
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import ConditionalContainer, Dimension, Float, FloatContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.processors import Processor, Transformation, TransformationInput
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.widgets import Frame, Label, TextArea
from rich.box import ROUNDED
from rich.console import Console, Group
from rich.color import Color
from rich.live import Live
from rich.markdown import CodeBlock, Heading, ImageItem, ListItem, Markdown
from rich.panel import Panel
from rich.segment import Segment
from rich.style import Style as RichStyle
from rich.syntax import Syntax
from rich.padding import Padding
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

from vision.buddy import HEIGHT as BUDDY_HEIGHT, MIN_COLUMNS as BUDDY_MIN_COLUMNS, WIDTH as BUDDY_WIDTH, Buddy, face
from vision.brain import clock
from vision.checklist import ACTIVE, DONE, TODO_TOOLS
from vision.theme import (ACCENT, ACCENT_HI, CARD, CARD_EDGE, CHIP_BG, CHIP_INK, CODE, DANGER, DIM, FAINT, LINE, OK,
                          RICH_THEME, SELECTION, SHELL, TEXT, WARN, hsl, mix, truecolor)

USER_STYLE = f"bold {TEXT}"  # the user's own words, behind the violet bar (see MarkedLines)
SEL_STYLE = f"bg:{SELECTION}"  # a mouse selection over the transcript
FIND_STYLE = f"bg:{mix(WARN, CARD, 0.65)} {TEXT}"  # /find's matches: amber sunk into the dark
FIND_HERE_STYLE = f"bg:{WARN} {CODE}"  # ...and the one it is on
PREFIX_W = BUDDY_WIDTH  # the buddy's input gutter width
# The transcript's two-cell gutter: the user's words sit behind a violet `▌` on every row, Vision's prose
# indented behind it with no mark, `◉ ` marks words still being heard and `! ` a shell command. Copying
# drops the gutter with the margin (see selected_text), so the marks are kept in GUTTER_MARKS.
USER_MARK, REPLY_MARK, HEAR_MARK, SHELL_MARK = "▌ ", "  ", "◉ ", "! "
GUTTER = 2
GUTTER_MARKS = {USER_MARK, REPLY_MARK, HEAR_MARK, SHELL_MARK}
SHELL_STYLE = SHELL  # shell mode (`!`): its prompt, border and transcript mark stay pink
SHELL_SHOWN = 200  # lines of a shell command's output kept in the transcript (the end of it)
NOTICE_MARKS = {"info": ("· ", FAINT), "warn": ("⚠ ", WARN), "error": ("✗ ", DANGER)}

MODE_BADGES = {"auto": "⏵⏵ auto", "plan": "⏸ plan"}  # the mode chip in the composer's bottom border

# rich's markdown styles as Panes draws them: `code` as a chip, links in the accent, quiet rules.
UI_THEME = Theme({
    **RICH_THEME.styles,
    "markdown.code": f"{CHIP_INK} on {CHIP_BG}",
    "markdown.code_block": f"on {CODE}",
    "markdown.link": f"underline {ACCENT_HI}",
    "markdown.link_url": DIM,
    "markdown.item.bullet": DIM,
    "markdown.item.number": DIM,
    "markdown.block_quote": f"italic {DIM}",
    "markdown.hr": LINE,
    "markdown.h1": f"bold {TEXT}",
    "markdown.h2": f"bold {TEXT}",
    "markdown.h3": f"bold {TEXT}",
    "markdown.h4": f"bold {DIM}",
    "markdown.h5": DIM,
    "markdown.h6": f"italic {DIM}",
    "markdown.table.header": f"bold {DIM}",
    "markdown.table.border": LINE,
})

# A lone Esc byte could be the start of an escape sequence, so prompt_toolkit holds it for
# `ttimeoutlen` (0.5 s by default) before treating it as the Escape key. Terminals deliver whole
# sequences in one read, so a short wait is plenty and Esc closes menus without the lag.
ESC_TIMEOUT = 0.05

# prompt_toolkit only draws 24-bit colour when told to; on 256 colours the diff's dark red and green
# (and other dark tints) snap to the same greys. Terminals that say they do truecolor get it.
if truecolor():
    os.environ.setdefault("PROMPT_TOOLKIT_COLOR_DEPTH", "DEPTH_24_BIT")


def _snappy(app):
    """Set the short Esc wait on an Application and hand it back."""
    app.ttimeoutlen = ESC_TIMEOUT
    return app


PT_STYLE = Style.from_dict({
    # the composer: an accent edge round a raised fill, its chips set into the bottom border
    "frame.border": ACCENT,
    "frame.label": ACCENT_HI,
    "frame.corner": ACCENT_HI,  # the model, bottom right
    "frame.caret": DIM,
    "frame.sep": FAINT,
    "frame.folder": DIM,
    "composer": f"bg:{CARD} {TEXT}",
    "placeholder": f"{DIM} italic",
    "shell.prompt": f"{SHELL} bold",  # shell mode (`!`): the box's prompt and border turn pink
    "shell frame.border": SHELL,
    # the pinned title over the transcript
    "title": f"bold {TEXT}",
    "title.folder": DIM,
    "title.rule": LINE,
    # the overlays (model picker, question form): rounded cards on the raised fill
    "card.fill": f"bg:{CARD}",  # not plain "card": `card.border` names its parent class too, and would take the fill
    "card.border": ACCENT,
    "card.label": f"bold {TEXT}",
    "ask card.border": WARN,
    "ask card.label": f"bold {WARN}",
    "queued": DIM,  # the strip of messages waiting behind a reply, over the input box
    "queued.hint": FAINT,
    "queued.sel": f"{ACCENT_HI} bold",
    "queued.edit": FAINT,
    "status": DIM,
    "status.faint": FAINT,
    "status.spin": ACCENT,
    "jump": f"bg:{SELECTION} {TEXT}",  # the "↓ Jump to bottom" pill over the transcript while it is scrolled up
    "status.key": TEXT,
    "mode.auto": WARN,
    "mode.plan": OK,
    "pick.title": f"bold {TEXT}",
    "pick.cursor": f"{ACCENT_HI} bold",
    "pick.selected": f"{ACCENT_HI} bold",
    "pick.hint": FAINT,
    "pick.desc": DIM,
    "pick.note": FAINT,  # the provider tab's "via …" line under the rows
    "pick.num": FAINT,
    "pick.current": OK,
    "pick.tab": DIM,
    "pick.tab.active": f"bg:{ACCENT} #ffffff bold",
})

# ---------------------------------------------------------------- header
def show_header(
    console: Console, *, model: str, directory: str, voice: str, resumed: bool = False, extra: tuple[str, ...] = (),
) -> None:
    """Sets the terminal title, then the open card (see header_renderable). Extra dim lines sit under it."""
    console.set_window_title("Vision")
    console.print(header_renderable(model=model, directory=directory, voice=voice, resumed=resumed))
    for line in extra:
        if line:
            console.print(Text(line, style=DIM))


def _pip_mark() -> Text:
    """Vision's buddy, still and curious, as four rows of half blocks (the composer gutter's face)."""
    return Text("\n").join(face("curious", props=False))


def _open_card(facts: Text):
    """The card Vision opens with: its face on the left, `facts` on the right, a quiet violet edge round both."""
    grid = Table.grid(padding=(0, 3))
    grid.add_column(no_wrap=True)
    grid.add_column()
    grid.add_row(_pip_mark(), facts)
    return Panel(grid, box=ROUNDED, border_style=CARD_EDGE, padding=(1, 2), expand=False)


# What the line under the open card names: (key, what it does), the keys the chat really has.
OPEN_TIPS = (("/", "commands"), ("!", "shell"), ("shift-tab", "auto / plan"), ("ctrl-o", "tool calls"), ("/project", "make it a scout"))


class _Tips:
    """The keys under the open card on one line, `/ commands   ! shell …`, keys in the accent: as many
    as fit the width, never wrapped."""

    def __rich_console__(self, console, options):
        tips = Text(" " * GUTTER)
        for key, what in OPEN_TIPS:
            tip = Text.assemble(("   " if tips.cell_len > GUTTER else "", ""), (key, ACCENT_HI), (" " + what, DIM))
            if tips.cell_len + tip.cell_len > options.max_width:
                break
            tips.append_text(tip)
        yield tips


def open_tips() -> _Tips:
    return _Tips()


def header_renderable(*, model: str, directory: str, voice: str, resumed: bool = False, version: str = "",
                      scouts: int | None = None, needing: int = 0):
    """The open card, first block in an empty transcript (/clear puts it back): the buddy, then `Vision
    <version>`, the model and effort in the accent beside the folder, and `voice off · 3 scouts, 1 needs
    you` (the scouts left out while unknown or none). The keys worth knowing sit on a line under it."""
    sep = ("  ·  ", FAINT)
    head = Text.assemble(("Vision", f"bold {TEXT}"))
    if version:
        head.append(f"  {version}", style=FAINT)
    if resumed:
        head.append("  ·  resumed", style=FAINT)
    third = Text.assemble((f"voice {voice}", DIM))
    if scouts:
        third.append_text(Text.assemble(sep, (f"{scouts} scout{'s' * (scouts != 1)}", DIM)))
        if needing:
            third.append_text(Text.assemble((", ", FAINT), (f"{needing} need{'s' * (needing == 1)} you", WARN)))
    facts = Text("\n").join([head, Text.assemble((model, ACCENT_HI), sep, (directory, DIM)), third])
    return Group(_indented(_open_card(facts)), Text(""), open_tips())


def welcome_renderable(message: str, hint: str = ""):
    """The first run's card (vision/onboard.py): the buddy, `Vision`, a line on what is about to happen and
    a dim one on the keys. The same card as the chat's open card, so setup and chat look like one thing."""
    words = Text.assemble(("Vision", f"bold {TEXT}"), "\n", (message, TEXT))
    if hint:
        words.append("\n")
        words.append(hint, style=DIM)
    return _open_card(words)


# ---------------------------------------------------------------- input word wrap
class Placeholder(Processor):
    """The grey text in the empty box (ChatScreen._ghost), drawn as Claude Code draws it. Display-only."""

    def __init__(self, text_fn: Callable[[], str]):
        self.text_fn = text_fn

    def apply_transformation(self, ti: TransformationInput) -> Transformation:
        text = self.text_fn() if ti.lineno == 0 and not ti.document.text else ""
        if not text:
            return Transformation(ti.fragments)
        # The box's prompt (BeforeInput) runs first, so the cursor's spot is the end of the fragments
        # so far: keep it there, and send clicks on the grey text back to it.
        end = fragment_list_len(ti.fragments)
        return Transformation(list(ti.fragments) + [("class:placeholder", text)], lambda i: i, lambda d: min(d, end))


class WordWrap(Processor):
    """Make the input box wrap between words instead of mid-word.

    prompt_toolkit wraps a line the moment the next character would cross the window's right
    edge, so it happily splits words. This walks the line the same way and, whenever a word
    would straddle the edge, pads the line with spaces up to the edge so the whole word drops
    down together. The padding is display-only: the position maps keep the cursor and mouse
    clicks on the real text, and because the padded line is exactly as wide as what gets
    drawn, the box's auto-height (see ChatScreen) still comes out right. Words wider than the
    window fall back to character wrapping, there is nothing better to do with those.
    """

    def apply_transformation(self, ti: TransformationInput) -> Transformation:
        width = ti.width
        chars = [(style, ch) for style, text, *_ in ti.fragments for ch in text]
        n = len(chars)
        if width <= 0 or n == 0:
            return Transformation(ti.fragments)

        out: list[tuple[str, str]] = []
        disp_of = [0] * (n + 1)  # display index of each source index (and of the end)
        x = pad_total = 0
        i = 0
        while i < n:
            if chars[i][1] != " ":
                # measure the word starting here; pad to the edge if it would be split
                j = i
                w = 0
                while j < n and chars[j][1] != " ":
                    w += get_cwidth(chars[j][1])
                    j += 1
                if 0 < x and x + w > width >= w:
                    out.append(("", " " * (width - x)))
                    pad_total += width - x
                    x = width
            style, ch = chars[i]
            cw = get_cwidth(ch)
            if x + cw > width:
                x = 0  # the window wraps here
            disp_of[i] = i + pad_total
            out.append((style, ch))
            x += cw
            i += 1
        disp_of[n] = n + pad_total
        if not pad_total:
            return Transformation(ti.fragments)

        from bisect import bisect_left

        def source_to_display(i: int) -> int:
            return disp_of[min(max(i, 0), n)]

        def display_to_source(d: int) -> int:
            return min(bisect_left(disp_of, d), n)

        return Transformation(out, source_to_display, display_to_source)


# ---------------------------------------------------------------- transcript rendering
class MarkedLines:
    """The user's message: a violet `▌` down its left edge, one per wrapped row, the words in bold beside
    it, no fill. `mark` (shell mode's pink `!`) takes the first row and the rows under it hang blank. Only
    the words' own styles colour anything (an `[Image #N]` chip keeps its background)."""

    def __init__(self, body: Text, mark: Text | None = None):
        self.body = body
        self.mark = mark

    def __rich_console__(self, console, options):
        width = options.max_width
        lines = list(self.body.wrap(console, max(1, width - GUTTER)))
        for n, line in enumerate(lines):
            if self.mark is not None:
                row = self.mark.copy() if n == 0 else Text(" " * GUTTER)
            else:
                row = Text(USER_MARK, style=ACCENT)
            row.append_text(line)
            yield row

    def __rich_measure__(self, console, options):
        from rich.measure import Measurement

        return Measurement(options.max_width, options.max_width)


def user_grid(text: str) -> MarkedLines:
    """The user's message behind its violet bar (MarkedLines). An attached picture's line (`[Attached image:
    path]`) shows as an `[Image #N]` chip, a file:// link to it, inline with the words around it as typed."""
    body = Text(style=USER_STYLE)
    joined = False  # the last line was a picture: it sits inline with the text around it, as typed
    for i, line in enumerate(text.split("\n")):
        m = ATTACHED_IMAGE.fullmatch(line.strip())
        if i:
            body.append(" " if m or joined else "\n")
        if m:
            path = m[1]
            body.append(f"[Image #{image_number(path)}]",
                        RichStyle(link=file_link(path), color=CHIP_INK, bgcolor=CHIP_BG))
        else:
            body.append(line)
        joined = bool(m)
    return MarkedLines(body)


class PastReply(Group):
    """A finished reply's block (reply_grid), a type of its own so that /find can tell it from a notice."""


def reply_grid(text: str, markdown: bool = True) -> PastReply:
    """A finished reply as a static transcript block (a resumed conversation's earlier turns): indented
    behind the gutter like a live reply, with its blank line above and below."""
    return PastReply(Text(""), _reply_grid(ChatMarkdown(text) if markdown else Text(text), REPLY_MARK), Text(""))


def hearing_grid(text: str) -> Table:
    """The user's words as they are still being heard: a `◉` mark, the words so far in italics and
    a trailing ellipsis while the ears are catching up; `◉ listening…` before the first word."""
    body = Text(text, style="italic") if text else Text("listening", style=f"italic {DIM}")
    body.append("…" if not text else " …", style=FAINT)
    return _reply_grid(body, HEAR_MARK)


def shell_grid(command: str) -> MarkedLines:
    """A command run in shell mode: like the user's own message, behind a pink `!` instead of the bar."""
    return MarkedLines(Text(command, style=USER_STYLE), Text(SHELL_MARK, style=f"bold {SHELL}"))


def shell_output_grid(output: str, code: int | None, running: bool = False) -> Padding:
    """What a shell-mode command printed (its last SHELL_SHOWN lines), dim under a `⎿`, and how it ended
    when that was not cleanly: `exit 2`, or `stopped` (None) when it was cut short. `running`: it is still
    going, so this is what it has printed so far and there is no ending to say."""
    lines = output.rstrip("\n").splitlines()
    body = Text()
    if len(lines) > SHELL_SHOWN:
        body.append(f"… {len(lines) - SHELL_SHOWN} earlier lines\n", style=f"italic {FAINT}")
        lines = lines[-SHELL_SHOWN:]
    body.append("\n".join(lines) if lines else "running…" if running else "(no output)", style=DIM)
    if code != 0 and not running:
        body.append(("\n" if lines else " ") + ("stopped" if code is None else f"exit {code}"), style=DANGER)
    return _indented(_reply_grid(body, "⎿ ", FAINT))


PATCH_SHOWN = 400  # lines of a /diff patch kept in the transcript (the start of it: the stat says the rest)


def diff_grid(title: str, stat: str, patch: str) -> Padding:
    """What changed since a checkpoint (/diff): a title line, the `--stat` summary, and the patch
    coloured as a diff, hanging under the info mark like any other /command answer."""
    lines = patch.rstrip("\n").splitlines()
    parts = [Text(title, style=DIM), Text(stat.rstrip("\n"), style=DIM)]
    if lines:
        shown = lines[:PATCH_SHOWN]
        parts.append(Syntax("\n".join(shown), "diff", theme="ansi_dark", word_wrap=True, padding=0, background_color="default"))
        if len(lines) > PATCH_SHOWN:
            parts.append(Text(f"… {len(lines) - PATCH_SHOWN} more lines", style=f"italic {FAINT}"))
    mark, style = NOTICE_MARKS["info"]
    return _indented(_reply_grid(Group(*parts), mark, style))


def notice_grid(text: str, kind: str = "info"):
    """A system line in the transcript (a /command's answer, a warning, an error), told from the
    conversation by its mark: a faint `·` for info, an amber `⚠`, a red `✗`. A multi-line text hangs under
    the mark. Rich markup in `text` is honoured for info lines (the callers' `[yellow]…[/yellow]`)."""
    mark, style = NOTICE_MARKS.get(kind, NOTICE_MARKS["info"])
    if kind == "info":
        body = Text.from_markup(text, style=DIM) if "[" in text else Text(text, style=DIM)
    else:
        body = Text(text, style=TEXT)
    return _indented(_reply_grid(body, mark, style))


def _indented(block) -> Padding:
    """A block moved in by the gutter, its mark in line with the prose of the replies around it."""
    return Padding(block, (0, 0, 0, GUTTER))


def _reply_grid(content, mark: str = "", mark_style: str = ACCENT) -> Table:
    """A transcript block: a two-cell gutter holding `mark` on the first row (blank under it, so
    wrapped lines hang off the mark), then the content across the rest of the width. Without a mark
    the content is flush left."""
    grid = Table.grid(expand=True)
    if mark:
        grid.add_column(width=GUTTER, no_wrap=True)
    grid.add_column(ratio=1, overflow="fold")
    grid.add_row(*([Text(mark, style=mark_style)] if mark else []), content)
    return grid


AGENT_STEPS_SHOWN = 3  # a running subagent's latest tool calls under its row, before `+N more tool uses`


def _row_mark(text: Text, done: bool, failed: bool, spin: str) -> None:
    """A tool or agent row's mark: the accent spinner while it runs, a green ✓ once done, a red ✗ when it failed."""
    if not done:
        text.append((spin or "●") + " ", style=ACCENT)
    else:
        text.append("✗ " if failed else "✓ ", style=DANGER if failed else OK)


def agent_activity(runs, spin: str = "", expanded: set | None = None, full: bool = False) -> Group:
    """The subagent rows, the shape of a tool row (see tool_activity): `⠋ general-purpose what it was
    asked`, then under a `⎿` what it is doing and how it is going. While it runs, its latest tool calls
    (`Grep def login`, `+4 more tool uses` above them when there are more) and `running · opus high ·
    12s · ↓1.2k` (the model the Agent call named, else the one it inherits; the effort is always
    inherited; the voice model's worker shows the tokens it has produced so far). Once done it is one
    row, `✓ Explore what it was asked · Haiku 5.5 · 3 tools · 17.3s` (`↑12,340 ↓1,204` for the worker,
    which has usage of its own); a failed one keeps a red `failed` line under it. A click on the row puts
    its id in `expanded`, and `full` (the reply unfolded with ctrl-o) does the same for every row: all its
    tool calls are listed, running or done. Lines are truncated, not wrapped (see _one_row)."""
    from vision.models import model_label

    text = _one_row()
    expanded = expanded or set()
    for run in list(runs):
        _row_mark(text, run.done, run.failed, spin)
        text.append(run.kind, style=f"bold {TEXT}")
        if run.label:
            text.append(f" {run.label}", style=DIM)
        quiet = run.done and not run.failed  # a clean finish says it all on the row itself
        if quiet:
            bits = [model_label(run.model)] if run.model else []
            text.append("".join(f" · {b}" for b in [*bits, run.status] if b), style=FAINT)
        text.append("\n")
        subs: list[tuple[str, str]] = []  # (line, style) under the `⎿`
        steps = list(run.steps)
        if full or run.id in expanded:
            shown = steps
        else:
            shown = [] if run.done else steps[-AGENT_STEPS_SHOWN:]
            if len(steps) > len(shown) and shown:
                subs.append((f"+{len(steps) - len(shown)} more tool uses", f"italic {FAINT}"))
        subs += [(f"{tool} {detail}" if detail else tool, DIM) for tool, detail in shown]
        if not quiet:
            bits = ["cut off" if run.cut_off else "failed"] if run.done else ["running"]
            if run.model:  # which brain is spending (`Fable 5.1`, not the id a workflow reports)
                bits.append(model_label(run.model) + (f" {run.effort}" if run.effort and not run.done else ""))
            if run.done:
                bits.append(run.status)
            elif run.started:
                bits.append(clock(time.monotonic() - run.started, live=True))
                tokens = run.tokens_fn() if run.tokens_fn else getattr(run, "tokens", 0)
                if tokens:
                    bits.append(f"↓{short_count(tokens)}")
            subs.append((" · ".join(bits), DANGER if run.failed else FAINT))
        for line in (run.details if run.done else [])[1:]:  # the first line repeats the state above
            subs.append((line, DANGER if run.failed and line is run.details[1] else DIM))
        for i, (line, style) in enumerate(subs):
            text.append("  ⎿  " if i == 0 else "     ", style=FAINT)
            text.append(line + "\n", style=style)
    text.rstrip()
    return Group(text)


def _one_row() -> Text:
    """A Text whose lines are truncated with an ellipsis rather than wrapped. Hand it to the console
    inside a Group: `console.print(text)` folds Text objects into a fresh one and loses no_wrap."""
    return Text(no_wrap=True, overflow="ellipsis")


def tool_activity(calls, spin: str = "", expanded: set | None = None) -> Group:
    """The main conversation's tool calls, one row each: `✓ Bash git status` (the accent spinner while
    it runs, a red ✗ when it failed), the name in bold and what it was called with dimmed. A click on the
    row puts the call's id in `expanded`, which shows the whole result under a `⎿` (see
    _ReplyEntry.lines); nothing sits under it otherwise. Once the reply is done the block folds to one
    summary row (tool_fold). Lines are truncated, not wrapped, so a long command or output line stays one row."""
    text = _one_row()
    expanded = expanded or set()
    for call in list(calls):
        _row_mark(text, call.done, call.is_error, spin)
        text.append(call.name, style=f"bold {TEXT}")
        if call.detail:
            text.append(f" {call.detail}", style=DIM)
        text.append("\n")
        if call.done and call.id in expanded:
            lines = [ln for ln in call.output.splitlines() if ln.strip()]
            body_style = DANGER if call.is_error else DIM
            text.append("  ⎿  ", style=FAINT)
            if not lines:
                text.append(("(error)" if call.is_error else "(no output)") + "\n", style=body_style)
            for i, ln in enumerate(lines):
                if i:
                    text.append("     ")
                text.append(ln.rstrip() + "\n", style=body_style)
    text.rstrip()
    return Group(text)


def tool_live(calls, spin: str = "", expanded: set | None = None) -> Group:
    """A run of tool calls still in progress as one row that changes as they go: the latest call's
    row (see tool_activity), no count; the run folds to its total (tool_fold) as soon as prose follows it."""
    return tool_activity(list(calls)[-1:], spin, expanded)


def _tool_kind(name: str) -> str:
    """Which word the folded line counts a tool under, as the desktop app sorts them (render.ts stepsSummary)."""
    if name == "Read":
        return "read"
    if name in ("Grep", "Glob", "LS"):
        return "search"
    if "Edit" in name or "Write" in name:
        return "edit"
    if name == "Bash" or re.search(r"shell|exec|command", name, re.I):
        return "run"
    if name.startswith("Web"):
        return "web"
    if name in ("Agent", "Task"):
        return "agent"
    return "tool"


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def _some(n: int, one: str, many: str) -> str:
    return one if n == 1 else f"{n} {many}"


_KIND_WORDS = (  # in this order, whatever order the calls came in
    ("read", lambda n: "read " + _some(n, "a file", "files")),
    ("search", lambda n: "searched " + _times(n)),
    ("edit", lambda n: "edited " + _some(n, "a file", "files")),
    ("run", lambda n: "ran " + _some(n, "a command", "commands")),
    ("web", lambda n: "looked at " + _some(n, "a page", "pages")),
    ("agent", lambda n: "sent " + _some(n, "an agent", "agents")),
    ("tool", lambda n: "used " + _some(n, "a tool", "tools")),
)


def tool_summary(calls) -> str:
    """What a run of tool calls and subagents did, in a few words, as the desktop app says it: `Read 2
    files, searched once, edited a file, ran a command, sent an agent`. Empty without calls."""
    tally: dict[str, int] = {}
    for call in list(calls):
        kind = _tool_kind(call.name) if _is_tool(call) else "agent"
        tally[kind] = tally.get(kind, 0) + 1
    line = ", ".join(say(tally[kind]) for kind, say in _KIND_WORDS if kind in tally)
    return line[:1].upper() + line[1:]


def diff_counts(calls) -> tuple[int, int]:
    """Lines added and removed over the edits among `calls` (their diffs, as edit_summary counts them)."""
    added = removed = 0
    for call in list(calls):
        if _is_edit(call):
            lines = [ln for h in call.diff or [] for ln in h["lines"]]
            added += sum(ln[:1] == "+" for ln in lines)
            removed += sum(ln[:1] == "-" for ln in lines)
    return added, removed


def tool_fold(calls) -> Group:
    """The folded block, shown in place of a run of tool, edit and agent rows once something follows it:
    one row, `● Edited a file, ran a command +2 −1 ›`, the lines the edits added and removed after the
    words and `2 failed` in red when any did. A click on it (or ctrl-o) unfolds the run."""
    calls = list(calls)
    failed = sum(bool(c.is_error if _is_tool(c) else c.failed) for c in calls)
    text = _one_row()
    text.append("● ", style=DANGER if failed else ACCENT)
    text.append(tool_summary(calls), style=DIM)
    if failed:
        text.append(f", {failed} failed", style=DANGER)
    added, removed = diff_counts(calls)
    if added:
        text.append(f" +{added}", style=OK)
    if removed:
        text.append(f" −{removed}", style=DANGER)
    text.append("  ›", style=FAINT)
    return Group(text)


EDIT_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")  # as vision.brain.EDIT_TOOLS (ui does not import it)
DIFF_SHOWN = 16  # diff lines under an edit before `… +N lines (click to expand)`
_DIFF_STYLE = {"-": "on #3a1f2c", "+": "on #1b3328"}  # removed and added lines: dark rose and dark green on the violet dark


def _is_edit(item) -> bool:
    """A tool call that changes a file: a block of its own with its diff (tool_diff)."""
    return _is_tool(item) and item.name in EDIT_TOOLS


def edit_summary(call) -> str:
    """The line under an edit, as Claude Code words it: `Updated ~/a.py with 3 additions and 1
    removal`, or `Wrote 40 lines to ~/b.py` for a new file."""
    added, removed = diff_counts([call])
    if call.name == "Write" and added == sum(len(h["lines"]) for h in call.diff):
        return f"Wrote {added} line{'s' * (added != 1)} to {call.detail}"
    bits = [f"{added} addition{'s' * (added != 1)}"] if added else []
    bits += [f"{removed} removal{'s' * (removed != 1)}"] if removed else []
    return f"Updated {call.detail}" + (" with " + " and ".join(bits) if bits else "")


def tool_diff(call, spin: str = "", width: int = 80, full: bool = False) -> Group:
    """An edit unfolded: `✓ Update ~/a.py`, under it `⎿  Updated ~/a.py with 2 additions and 1 removal`,
    then the changed lines with their numbers, removals on dark rose and additions on dark green, the
    whole row wide. Past DIFF_SHOWN lines it stops at `… +N lines` unless `full` (a click on the block).
    Still running, failed or without a diff: the header and, for a failure, the error."""
    text = _one_row()
    _row_mark(text, call.done, call.is_error, spin)
    text.append("Update" if call.name in ("Edit", "MultiEdit") else call.name, style=f"bold {TEXT}")
    if call.detail:
        text.append(f" {call.detail}", style=DIM)
    if call.done and call.is_error:
        first = next((ln for ln in call.output.splitlines() if ln.strip()), "(error)")
        text.append("\n  ⎿  ", style=FAINT)
        text.append(first, style=DANGER)
    elif call.done and call.diff:
        text.append("\n  ⎿  ", style=FAINT)
        text.append(edit_summary(call), style=DIM)
        rows: list[tuple[str, str, str]] = []  # (number, sign, text) per line; ("", "…", "") between hunks
        for i, hunk in enumerate(call.diff):
            if i:
                rows.append(("", "…", ""))
            old, new = hunk["old"], hunk["new"]
            for ln in hunk["lines"]:
                sign, body = ln[:1], ln[1:].replace("\t", "    ")
                num = old if sign == "-" else new
                rows.append((str(num) if num else "", sign, body))
                old += sign != "+"
                new += sign != "-"
        pad = max((len(r[0]) for r in rows), default=0)
        cut = rows if full else rows[:DIFF_SHOWN]
        for num, sign, body in cut:
            text.append("\n")
            if sign == "…":
                text.append("       " + " " * pad + "…", style=FAINT)
                continue
            text.append("       ")  # the indent stays unshaded: the colour starts at the number
            line = f"{num.rjust(pad)} {sign if sign != ' ' else ' '} {body}"
            text.append(line.ljust(width - 7), style=_DIFF_STYLE.get(sign, ""))
        if len(rows) > len(cut):
            text.append(f"\n       … +{len(rows) - len(cut)} lines (click to expand)", style=f"italic {FAINT}")
    return Group(text)


def _is_tool(item) -> bool:
    """A ToolCall rather than an AgentRun (see vision.brain; ui does not import it)."""
    return hasattr(item, "output")


def split_at_marks(buf: str, marks: list) -> list[tuple]:
    """The reply in the order things happened: `("text", start, end)` for each run of prose between
    the marks (offsets into `buf`; blank runs dropped) and `("marks", [k, …])` for each run of marks
    (indexes into `marks`, whose entries are (offset, AgentRun | ToolCall)) with no prose between
    them. A mark past the end of `buf` is left out, and so is everything after it: ReplyView hands
    in the text cut to what the voice has said, and a subagent launched after that point has not
    happened yet as far as the listener knows."""
    out: list[tuple] = []
    at = 0
    for k, (off, _) in enumerate(marks):
        if off > len(buf):
            break
        if buf[at:off].strip():
            out.append(("text", at, off))
        if out and out[-1][0] == "marks":
            out[-1][1].append(k)
        else:
            out.append(("marks", [k]))
        at = off
    if buf[at:].strip():
        out.append(("text", at, len(buf)))
    return out


def word_cut(text: str, n: int) -> int:
    """Index just past the word that holds the n-th char, so a cut never splits a word."""
    if n >= len(text):
        return len(text)
    for i in range(max(n, 0), len(text)):
        if text[i].isspace():
            return i
    return len(text)


CODE_THEME = "one-dark"  # pygments' One Dark: the desktop's dark --hl-* colours


def code_rule(width: int, label: str = "") -> Text:
    """A code card's edge: `─ python ──────…` across the width (the label faint, the rule a hairline)."""
    rule = Text("─ " if label else "", style=LINE)
    if label:
        rule.append(label, style=FAINT)
        rule.append(" ")
    rule.append("─" * max(0, width - rule.cell_len), style=LINE)
    return rule


class _CodeBlock(CodeBlock):
    """A fenced block as a card, the desktop's look without its sides: a hairline rule naming the
    language, the code on the darker code fill (a cell of it either side and a row above and below),
    a closing rule. No side borders, so a copied selection holds only the code."""

    def __rich_console__(self, console, options):
        width = options.max_width
        lang = "" if self.lexer_name in ("text", "default") else self.lexer_name
        yield code_rule(width, lang)
        yield Syntax(str(self.text).rstrip(), self.lexer_name, theme=CODE_THEME, word_wrap=True, padding=(1, 1),
                     background_color=CODE)
        yield code_rule(width)


class _ListItem(ListItem):
    """`- item` and `1. item` flush with the prose, as Claude Code draws them (rich indents ` • `)."""

    def render_bullet(self, console, options):
        lines = console.render_lines(self.elements, options.update(width=options.max_width - 2), style=self.style)
        style = console.get_style("markdown.item.bullet", default="none")
        for i, line in enumerate(lines):
            yield Segment("- " if i == 0 else "  ", style)
            yield from line
            yield Segment("\n")

    def render_number(self, console, options, number, last_number):
        width = len(str(last_number)) + 2  # "1. "
        lines = console.render_lines(self.elements, options.update(width=options.max_width - width), style=self.style)
        style = console.get_style("markdown.item.number", default="none")
        for i, line in enumerate(lines):
            yield Segment(f"{number}.".rjust(width - 1) + " " if i == 0 else " " * width, style)
            yield from line
            yield Segment("\n")


class _Heading(Heading):
    """Headings left-aligned (rich centres an h1, which a copied selection would keep as spaces)."""

    def __rich_console__(self, console, options):
        text = self.text.copy()
        text.justify = "left"
        yield text


class _Image(ImageItem):
    """`![caption](/abs/path.png)`: the caption and the path, one click away (a file:// link the terminal
    opens in the image viewer). The iPhone app draws the picture itself."""

    def __rich_console__(self, console, options):
        path = self.destination
        link = RichStyle(link=file_link(path) or path or None)
        caption = self.text.plain.strip() or path.rsplit("/", 1)[-1]
        yield Text.assemble(("🖼 ", "none"), (caption, link + RichStyle(bold=True)), ("  ", "none"), (path, link + RichStyle(color=FAINT)), end="")


class ChatMarkdown(Markdown):
    """Rich markdown laid out like Claude Code's replies, so what is shown (and copied) is the
    reply's own text: code and lists flush with the prose, single blank lines between blocks."""

    elements = {**Markdown.elements, "fence": _CodeBlock, "code_block": _CodeBlock, "list_item_open": _ListItem, "heading_open": _Heading, "image": _Image}


class ReplyView:
    """Live-updating reply, flush left.

    With `gate` (a callable giving how many source chars the voice has said so far, see
    StreamingSpeaker.spoken) the text is shown only up to that point, so it keeps step with the speech.
    Text arrives on the brain's thread and is only noted there; a painter thread draws it, at most
    every PAINT_S and never sooner than twice what the last render took, so a long reply's markdown
    pass (O(reply), and once run on every delta) neither holds up the stream nor keeps a core busy."""

    PAINT_S = 0.08  # between renders: a dozen a second at most, as the Live used to refresh

    def __init__(self, console: Console, markdown: bool = True, gate: Callable[[], int] | None = None):
        self.console = console
        self.markdown = markdown
        self.gate = gate
        self._gate_at = -1  # gate value the last render used
        self._closed = False
        self._paused = False  # a question form is up: the painter leaves the screen alone
        self._dirty = False  # something arrived since the last render
        self._cost = 0.0  # seconds the last render took
        self._wake = threading.Event()  # set to end the painter
        self._painter: threading.Thread | None = None
        self.buf = ""
        self._partial_word = ""
        self.status = ""
        self.agents: dict = {}  # subagents this turn, by id (AgentRun, see vision.brain)
        self.marks: list[tuple[int, object]] = []  # (len(buf) when it started, AgentRun): where each one's rows sit in the text
        self._live = Live(_reply_grid(Text(""), REPLY_MARK), console=console, auto_refresh=False, vertical_overflow="visible")

    def __enter__(self):
        self.console.print()  # a blank line between the user's message and the reply
        self._live.__enter__()
        self._painter = threading.Thread(target=self._paint, daemon=True)
        self._painter.start()
        return self

    def _paint(self):
        """Draw what has arrived, and redraw as the voice gets through the text (the brain's deltas
        alone would stop early), pacing the renders by what the last one cost."""
        while not self._wake.wait(max(self.PAINT_S, 2 * self._cost)):
            if self._paused:
                continue
            if self._dirty or (self.gate is not None and self.gate() != self._gate_at):
                self._render()

    def _render(self):
        started = time.monotonic()
        self._dirty = False
        buf = self.buf
        if self.gate is not None:
            self._gate_at = self.gate()
            buf = buf[: word_cut(buf, self._gate_at)]
        # In the order things happened: a block per run of prose, the subagents' rows where they were
        # launched (in the gutter's indent, lined up with the prose), a blank line between.
        blocks: list = []
        for part in split_at_marks(buf, self.marks):
            if part[0] == "text":
                piece = buf[part[1]:part[2]].strip("\n")
                block = _reply_grid(ChatMarkdown(piece) if self.markdown else Text(piece), REPLY_MARK)
            else:
                block = Padding(agent_activity([self.marks[k][1] for k in part[1]]), (0, 0, 0, GUTTER))
            blocks += [Text(""), block] if blocks and part[0] == "text" else [block]
        if not blocks:
            blocks.append(_reply_grid(Text(""), REPLY_MARK))
        if self.status:
            blocks.append(Padding(Text(self.status, style=f"italic {FAINT}"), (0, 0, 0, GUTTER)))
        self._live.update(Group(*blocks), refresh=True)
        self._cost = time.monotonic() - started

    def set_status(self, text: str) -> None:
        self.status = text
        self._dirty = True

    def set_agent(self, run) -> None:
        if run.id not in self.agents:
            self.marks.append((len(self.buf), run))
        self.agents[run.id] = run  # the brain mutates the same AgentRun as it goes; redraw it
        self._dirty = True

    def ask(self, questions: list[dict]) -> dict[str, str] | None:
        """Pause the live reply, run the question form below it, print the answer under the reply
        and carry on in a fresh one (the answer is a block of its own, as in Claude Code)."""
        self.status = ""
        self._paused = True
        if self.buf.strip() or self.agents:
            self._render()
        else:
            self._live.update(Text(""), refresh=True)  # nothing said yet: nothing above the form
        self._live.stop()
        try:
            answers = ask_questions(questions)
        except BaseException:
            self._live.start()
            self._paused = False
            raise
        self.console.print(answered_grid(questions, answers))
        self.console.print()
        self.buf, self.agents, self.marks = "", {}, []
        self._render()
        self._live.start()
        self._paused = False
        return answers

    def append(self, delta: str) -> None:
        if not self.buf:
            delta = delta.lstrip()  # see ChatScreen.update_reply
        # Keep the in-flight word off-screen until its trailing boundary arrives. This makes
        # streamed replies land as readable words instead of flickering token fragments.
        text = self._partial_word + delta
        match = re.search(r"\s+$", text)
        if match:
            self.buf += text
            self._partial_word = ""
        else:
            cut = max(text.rfind(" "), text.rfind("\n"))
            if cut >= 0:
                self.buf += text[:cut + 1]
                self._partial_word = text[cut + 1:]
            else:
                self._partial_word = text
        self._dirty = True

    def __exit__(self, *exc):
        self.status = ""
        self._closed = True
        self._wake.set()
        if self._painter is not None:
            self._painter.join(timeout=2)
        self.gate = None  # whatever is left shows now
        if self._partial_word:
            self.buf += self._partial_word
            self._partial_word = ""
        if not self.buf.strip():
            self.buf = "…"
        self._render()
        self._live.__exit__(*exc)
        self.console.print()
        return False


# ---------------------------------------------------------------- input box
class ConversationHistory(History):
    """Up/Down walks this conversation's user messages.

    Nothing is written to disk: a resumed session is loaded from the provider's session files,
    and each new user turn (typed or spoken) is appended in memory.
    """

    def __init__(self, turns: list[str] | None = None):
        super().__init__()
        self._storage = list(turns or [])  # oldest first

    def load_history_strings(self):
        yield from reversed(self._storage)

    def store_string(self, string: str) -> None:
        self._storage.append(string)

    def replace(self, turns: list[str]) -> None:
        """Swap in another conversation's user turns (oldest first) and mark the cache loaded."""
        self._storage = list(turns)
        self._loaded_strings = list(reversed(self._storage))
        self._loaded = True


class InputBox:
    """A framed message box at the bottom of the terminal with a status line beneath it.

    Enter sends, Ctrl-J inserts a newline, Up/Down walk history, Ctrl-C / Ctrl-D leave.
    """

    def __init__(self, history_path: str, status: Callable[[], str]):
        self.status_fn = status
        self.area = TextArea(
            multiline=True,
            wrap_lines=True,
            history=FileHistory(history_path),
            prompt=[("class:frame.label", "› ")],
            height=Dimension(min=2, max=6),  # grows with the wrapped text, see ChatScreen
            dont_extend_height=True,
            accept_handler=None,
            input_processors=[WordWrap()],
        )
        kb = KeyBindings()

        @kb.add("enter")
        def _send(event):
            text = self.area.text
            if text.strip():
                self.area.buffer.append_to_history()
            event.app.exit(result=text)

        @kb.add("c-j")
        def _newline(event):
            self.area.buffer.insert_text("\n")

        @kb.add("c-c")
        def _cancel(event):
            event.app.exit(exception=KeyboardInterrupt())

        @kb.add("c-d")
        def _eof(event):
            if not self.area.text:
                event.app.exit(exception=EOFError())

        frame = Frame(self.area)
        status_win = Window(FormattedTextControl(lambda: FormattedText([("class:status", "  " + self.status_fn())])), height=1)
        self.app = _snappy(Application(
            layout=Layout(HSplit([frame, status_win]), focused_element=self.area),
            key_bindings=kb,
            style=PT_STYLE,
            mouse_support=False,
            erase_when_done=True,
        ))

    def read(self) -> str:
        """Blocks until Enter. Raises KeyboardInterrupt / EOFError to leave."""
        self.area.text = ""
        return self.app.run()


# ---------------------------------------------------------------- picker
def _as_tabs(options) -> list[tuple[str, list[tuple[str, str, str]], str]]:
    """Picker options are either flat rows [(value, label, desc)] or tabs [(name, rows)] /
    [(name, rows, note)]; always return (name, rows, note) tabs."""
    if options and isinstance(options[0][1], list):
        return [(t[0], list(t[1]), t[2] if len(t) > 2 else "") for t in options]
    return [("", list(options), "")]


def _locate(tabs, current: str, fallback: str = "") -> tuple[int, int]:
    """(tab, row) of `current`, or the named `fallback` tab, or (0, 0)."""
    if current:
        for t, (_, rows, _) in enumerate(tabs):
            for i, o in enumerate(rows):
                if o[0] == current:
                    return t, i
    if fallback:
        for t, (name, _, _) in enumerate(tabs):
            if name.lower() == fallback.lower():
                return t, 0
    return 0, 0


def _picker_lines(title: str, tabs, tab: int, idx: int, current: str, framed: bool = False) -> list[tuple[str, str]]:
    """The picker body. With several tabs the first line is a provider switcher (active tab
    highlighted) and the active tab's note ("via Claude Code · …") sits dim under its rows. Rows are
    padded to the tallest tab so the box keeps its size when switching provider. `framed` drops the
    title line (the frame border carries it)."""
    out = [] if framed else [("class:pick.title", f" {title}\n")]
    label_w = max((len(r[1]) for _, rows, _ in tabs for r in rows), default=8) + 2
    if len(tabs) > 1:
        out.append(("", "  "))
        for t, (name, _, _) in enumerate(tabs):
            out.append(("class:pick.tab.active" if t == tab else "class:pick.tab", f" {name} "))
            out.append(("", " "))
        out.append(("", "\n"))
    rows = tabs[tab][1]
    for i, (val, label, desc) in enumerate(rows):
        cur = i == idx
        is_current = val == current
        out.append(("class:pick.cursor" if cur else "", f" {'❯' if cur else ' '} "))
        out.append(("class:pick.num", f"{i + 1} " if i < 9 else "  "))
        out.append(("class:pick.selected" if cur else "", f"{label:<{label_w}}"))
        out.append(("class:pick.desc", desc))
        if is_current:
            out.append(("class:pick.current", "  ✓ current"))
        out.append(("", "\n"))
    out.extend([("", "\n")] * (_max_rows(tabs) - len(rows)))
    if _has_notes(tabs):
        out.append(("class:pick.note", f"     {tabs[tab][2]}\n"))
    out.append(("class:pick.hint", ("  ←/→ provider · " if len(tabs) > 1 else "  ") + "↑/↓ move · 1-9 pick · Enter select · Esc cancel"))
    return out


def _max_rows(tabs) -> int:
    return max((len(rows) for _, rows, _ in tabs), default=0)


def _has_notes(tabs) -> bool:
    return len(tabs) > 1 and any(note for _, _, note in tabs)


def _picker_height(tabs, framed: bool = False) -> int:
    return _max_rows(tabs) + 1 + (0 if framed else 1) + (1 if len(tabs) > 1 else 0) + _has_notes(tabs)


def pick(title: str, options, current: str = "", prefer_tab: str = "") -> str | None:
    """Inline arrow-key selector. options = [(value, label, description)] or [(tab_name, rows)];
    with tabs, ←/→ switches between them. Returns value or None."""
    tabs = _as_tabs(options)
    tab, idx = _locate(tabs, current, prefer_tab)
    state = {"tab": tab, "i": idx}

    def rows():
        return tabs[state["tab"]][1]

    def render():
        return FormattedText(_picker_lines(title, tabs, state["tab"], state["i"], current))

    kb = KeyBindings()

    @kb.add("up")
    @kb.add("k")
    def _up(e):
        n = len(rows())
        if n:
            state["i"] = (state["i"] - 1) % n

    @kb.add("down")
    @kb.add("j")
    def _down(e):
        n = len(rows())
        if n:
            state["i"] = (state["i"] + 1) % n

    def _switch(step: int):
        if len(tabs) < 2:
            return
        state["tab"] = (state["tab"] + step) % len(tabs)
        t, i = _locate(tabs, current)
        state["i"] = i if t == state["tab"] else 0

    @kb.add("left")
    @kb.add("h")
    @kb.add("s-tab")
    def _left(e):
        _switch(-1)

    @kb.add("right")
    @kb.add("l")
    @kb.add("tab")
    def _right(e):
        _switch(1)

    @kb.add("enter")
    def _ok(e):
        r = rows()
        if r:
            e.app.exit(result=r[state["i"]][0])

    @kb.add("escape", eager=True)
    @kb.add("q")
    @kb.add("c-c")
    def _cancel(e):
        e.app.exit(result=None)

    for n in range(1, 10):
        def _num(e, n=n):
            if n <= len(rows()):
                e.app.exit(result=rows()[n - 1][0])
        kb.add(str(n))(_num)

    app = _snappy(Application(
        layout=Layout(Window(FormattedTextControl(render), height=_picker_height(tabs), always_hide_cursor=True)),
        key_bindings=kb, style=PT_STYLE, erase_when_done=True,
    ))
    return app.run()


def _tick_lines(title: str, rows, idx: int, ticked: set, hint: str) -> list[tuple[str, str]]:
    out = [("class:pick.title", f" {title}\n")]
    label_w = max((len(r[1]) for r in rows), default=8) + 2
    for i, (val, label, desc) in enumerate(rows):
        cur, on = i == idx, val in ticked
        out.append(("class:pick.cursor" if cur else "", f" {'❯' if cur else ' '} "))
        out.append(("class:pick.current" if on else "class:pick.num", "[✓] " if on else "[ ] "))
        out.append(("class:pick.selected" if cur else "", f"{label:<{label_w}}"))
        out.append(("class:pick.desc", desc))
        out.append(("", "\n"))
    out.append(("class:pick.hint", f"  {hint}"))
    return out


def pick_many(title: str, options, ticked=(), hint: str = "↑/↓ move · Space tick · Enter continue · Esc cancel") -> list[str] | None:
    """Inline tick list. options = [(value, label, description)]; `ticked` starts ticked. Space (or a
    row's number) ticks and unticks, Enter returns the ticked values in row order, Esc returns None."""
    rows = list(options)
    state = {"i": 0, "on": {v for v in ticked if any(r[0] == v for r in rows)}}
    kb = KeyBindings()

    @kb.add("up")
    @kb.add("k")
    def _up(e):
        state["i"] = (state["i"] - 1) % len(rows)

    @kb.add("down")
    @kb.add("j")
    def _down(e):
        state["i"] = (state["i"] + 1) % len(rows)

    def toggle(i: int) -> None:
        state["on"] ^= {rows[i][0]}

    @kb.add("space")
    def _tick(e):
        toggle(state["i"])

    for n in range(1, min(len(rows), 9) + 1):
        def _num(e, n=n):
            state["i"] = n - 1
            toggle(n - 1)
        kb.add(str(n))(_num)

    @kb.add("enter")
    def _ok(e):
        e.app.exit(result=[r[0] for r in rows if r[0] in state["on"]])

    @kb.add("escape", eager=True)
    @kb.add("q")
    @kb.add("c-c")
    def _cancel(e):
        e.app.exit(result=None)

    app = _snappy(Application(
        layout=Layout(Window(FormattedTextControl(lambda: FormattedText(_tick_lines(title, rows, state["i"], state["on"], hint))),
                             height=len(rows) + 2, always_hide_cursor=True)),
        key_bindings=kb, style=PT_STYLE, erase_when_done=True,
    ))
    return app.run()


# ---------------------------------------------------------------- question form (AskUserQuestion)
class QuestionForm:
    """State for Claude's AskUserQuestion: one or more questions, each single- or multi-select,
    with a free-text "type your own" escape hatch. The chat screen overlays it above the input box
    (typed text comes from the box); `ask_questions()` wraps it in its own small application.
    Answers come out as {question: "Label"} or "Label A, Label B", the format Claude Code uses."""

    def __init__(self, questions: list[dict]):
        self.qs = [q for q in questions if q.get("options")] or [{"question": "?", "header": "", "options": [], "multiSelect": False}]
        self.q = 0
        self.idx = 0
        # "preselected": option indices ticked when the form opens (Vision's own forms, e.g. /providers)
        self.picks: list[set[int]] = [{i for i in q.get("preselected") or () if isinstance(i, int)} for q in self.qs]
        self.typed: list[str] = ["" for _ in self.qs]
        self.done: list[bool] = [False for _ in self.qs]

    # -- state
    @property
    def cur(self) -> dict:
        return self.qs[self.q]

    @property
    def multi(self) -> bool:
        return bool(self.cur.get("multiSelect"))

    @property
    def options(self) -> list[dict]:
        return self.cur["options"]

    @property
    def has_own(self) -> bool:
        """Whether the question takes a typed answer ("other": false on Vision's own forms turns it off)."""
        return self.cur.get("other", True) is not False

    @property
    def own(self) -> int:
        """Index of the "type your own" row, which sits after the last option (-1 when there is none)."""
        return len(self.options) if self.has_own else -1

    @property
    def submit(self) -> int:
        """Index of a multi-select's Submit row, the last one (-1 for single-select)."""
        return len(self.options) + self.has_own if self.multi else -1

    @property
    def rows(self) -> int:
        return len(self.options) + self.has_own + self.multi

    def up(self) -> None:
        self.idx = (self.idx - 1) % self.rows

    def down(self) -> None:
        self.idx = (self.idx + 1) % self.rows

    def goto(self, step: int) -> None:
        self.q = (self.q + step) % len(self.qs)
        if self.typed[self.q] and not self.picks[self.q] and self.has_own:
            self.idx = self.own
        else:
            self.idx = min(self.picks[self.q] or {0}) if not self.multi else 0

    def typing(self, text: str) -> None:
        """Input box changed: any text drags the cursor onto the ✎ row (like Claude Code's "Other")."""
        if text.strip() and self.has_own:
            self.idx = self.own

    def toggle(self, i: int | None = None) -> None:
        i = self.idx if i is None else i
        if i >= len(self.options):
            return  # the ✎ row is answered by typing, not ticking
        if self.multi:
            self.picks[self.q] ^= {i}
        else:
            self.picks[self.q] = {i}
            self.idx = i

    def answer_text(self, q: int) -> str:
        labels = [self.qs[q]["options"][i]["label"] for i in sorted(self.picks[q])]
        if self.typed[q]:
            labels.append(self.typed[q])
        return ", ".join(labels)

    def confirm(self, typed: str = "") -> bool:
        """Enter: settle the current question (cursor row for single-select, ticked rows for multi,
        plus any typed text). Advances to the next open question; True when every question is answered."""
        typed = typed.strip()
        if typed:
            self.typed[self.q] = typed
        if not self.multi and not typed and self.idx < len(self.options):
            self.picks[self.q] = {self.idx}
        if not self.picks[self.q] and not self.typed[self.q]:
            return False  # nothing chosen yet (Enter on an empty ✎ row is a no-op)
        self.done[self.q] = True
        if all(self.done):
            return True
        self.goto(next((k for k in range(1, len(self.qs) + 1) if not self.done[(self.q + k) % len(self.qs)]), 1))
        return False

    def enter(self, typed: str = "") -> bool:
        """The Enter key. Single-select: confirm the row. Multi-select: Enter on an option ticks or unticks
        it, typed text is kept as an extra answer, and Enter on Submit confirms. True when all answered."""
        if not self.multi:
            return self.confirm(typed)
        typed = typed.strip()
        if typed and self.has_own:
            self.typed[self.q] = typed
            self.idx = self.submit
            return False
        if self.idx == self.submit:
            return self.confirm()
        if self.idx < len(self.options):
            self.toggle()
        return False

    def answers(self) -> dict[str, str]:
        return {q["question"]: self.answer_text(i) for i, q in enumerate(self.qs)}

    # -- rendering
    def lines(self, framed: bool = False, typed: str = "") -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if len(self.qs) > 1:
            out.append(("", "  "))
            for i, q in enumerate(self.qs):
                name = q.get("header") or f"Q{i + 1}"
                out.append(("class:pick.tab.active" if i == self.q else "class:pick.tab", f" {'✓ ' if self.done[i] else ''}{name} "))
                out.append(("", " "))
            out.append(("class:pick.desc", f"  {self.q + 1}/{len(self.qs)}"))
            out.append(("", "\n"))
        out.append(("class:pick.title", f" {self.cur.get('question', '')}\n"))
        label_w = max((len(o.get("label", "")) for o in self.options), default=8) + 2
        picks = self.picks[self.q]
        for i, o in enumerate(self.options):
            cur = i == self.idx
            on = i in picks
            out.append(("class:pick.cursor" if cur else "", f" {'❯' if cur else ' '} "))
            out.append(("class:pick.num", f"{i + 1} " if i < 9 else "  "))
            if self.multi:
                out.append(("class:pick.current" if on else "class:pick.num", "◉ " if on else "○ "))
            out.append(("class:pick.selected" if cur else "class:pick.current" if on else "", f"{o.get('label', ''):<{label_w}}"))
            out.append(("class:pick.desc", o.get("description", "")))
            out.append(("", "\n"))
        if self.has_own:
            own = typed.strip() or self.typed[self.q]
            cur = self.idx == self.own
            out.append(("class:pick.cursor" if cur else "", f" {'❯' if cur else ' '} "))
            out.append(("class:pick.num", "✎ "))
            if own:
                out.append(("class:pick.selected" if cur else "class:pick.current", own + ("▏" if cur and typed.strip() else "")))
            else:
                out.append(("class:pick.selected" if cur else "class:pick.desc", "Type your own answer…" if cur else "Other (type your own)"))
            out.append(("", "\n"))
        if self.multi:
            cur = self.idx == self.submit
            out.append(("class:pick.cursor" if cur else "", f" {'❯' if cur else ' '} "))
            out.append(("class:pick.selected" if cur else "class:pick.title", "Submit" if len(self.qs) == 1 else "Next"))
            out.append(("", "\n"))
        if self.multi:
            keys = "↑/↓ move · Enter tick · Enter on " + ("Submit" if len(self.qs) == 1 else "Next") + " to finish · "
        else:
            keys = "↑/↓ move · 1-9 pick · " + ("type for ✎ · " if self.has_own else "") + "Enter " + ("next · " if len(self.qs) > 1 else "confirm · ")
        keys += ("←/→ question · " if len(self.qs) > 1 else "") + "Esc cancel"
        out.append(("class:pick.hint", "  " + keys))
        return out

    def height(self, framed: bool = False) -> int:
        return len(self.options) + 2 + self.has_own + self.multi + (1 if len(self.qs) > 1 else 0)


def ask_questions(questions: list[dict]) -> dict[str, str] | None:
    """Standalone AskUserQuestion form (for `vision ask` / talk mode). Returns answers or None."""
    form = QuestionForm(questions)
    box = TextArea(multiline=False, prompt=[("class:frame.label", "› ")], height=1)
    box.buffer.on_text_changed += lambda _buf: form.typing(box.text)
    kb = KeyBindings()
    empty = Condition(lambda: not box.text)

    @kb.add("up")
    def _up(e):
        form.up()

    @kb.add("down")
    def _down(e):
        form.down()

    @kb.add("left")
    @kb.add("s-tab")
    def _prev(e):
        form.goto(-1)

    @kb.add("right")
    @kb.add("tab")
    def _next(e):
        form.goto(1)

    @kb.add(" ", filter=empty)
    def _space(e):
        if form.multi:
            form.toggle()
        else:
            e.app.current_buffer.insert_text(" ")

    @kb.add("enter")
    def _ok(e):
        if form.enter(box.text):
            e.app.exit(result=form.answers())
        box.text = ""

    @kb.add("escape", eager=True)
    @kb.add("c-c")
    def _cancel(e):
        e.app.exit(result=None)

    for n in range(1, 10):
        def _num(e, n=n):
            if n <= len(form.options):
                form.toggle(n - 1)
                if not form.multi and form.confirm():
                    e.app.exit(result=form.answers())
        kb.add(str(n), filter=empty)(_num)

    body = HSplit([
        Window(FormattedTextControl(lambda: FormattedText(form.lines(typed=box.text))), height=lambda: form.height(), always_hide_cursor=True),
        box,
    ], style="class:card.fill")
    app = _snappy(Application(
        layout=Layout(_card(body, "Vision asks", "ask"), focused_element=box),
        key_bindings=kb, style=PT_STYLE, erase_when_done=True,
    ))
    return app.run()


def answered_grid(questions: list[dict], answers: dict[str, str] | None):
    """What a settled question form leaves in the transcript, the way Claude Code records an answered
    AskUserQuestion, in the gutter's indent like the tool rows around it: an accent `●` and a headline,
    then one dim `· question → answer` line per question hanging off a ⎿ hook. A dismissed form lists the
    questions with their options instead, so the transcript still shows what was asked."""
    if answers:
        head = f"You answered Vision's question{'s' if len(answers) > 1 else ''}:"
        rows = [f"· {q} → {a}" for q, a in answers.items()]
    else:
        head = f"You declined to answer Vision's question{'s' if len(questions) > 1 else ''}"
        rows = [f"· {q.get('question', '')} ({' / '.join(o.get('label', '') for o in q.get('options', []))})" for q in questions]
    grid = Table.grid(padding=0, expand=True)
    grid.add_column(width=5, no_wrap=True)  # "  ⎿  " on the first row, blank under it so wrapped lines keep the indent
    grid.add_column(ratio=1, overflow="fold")
    for i, row in enumerate(rows):
        grid.add_row(Text("  ⎿  " if i == 0 else "", style=FAINT), Text(row, style=DIM))
    return Padding(Group(Text.assemble(("● ", ACCENT if answers else FAINT), (head, TEXT)), grid), (0, 0, 0, GUTTER))


def short_path(p: str) -> str:
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p.startswith(home) else p


# ---------------------------------------------------------------- slash-command menu
from dataclasses import dataclass

MENU_ROWS = 8  # visible rows in the slash menu before it scrolls


@dataclass
class SlashCommand:
    """One /command for the menu that pops up as you type. `args` (optional) returns
    (value, description) choices for the first argument, shown after '/name '. `typed_args`
    does the same but is handed what has been typed so far (spaces and all), for choices
    that depend on it, like /cd's path completion."""

    name: str
    desc: str
    args: Callable[[], list[tuple[str, str]]] | None = None
    aliases: tuple[str, ...] = ()
    typed_args: Callable[[str], list[tuple[str, str]]] | None = None


@dataclass
class MenuRow:
    text: str  # what the input becomes when this row is chosen ("/model" or "/model sonnet")
    label: str
    desc: str
    is_arg: bool = False


def slash_menu_rows(commands: list[SlashCommand], text: str, choices_cache: dict | None = None) -> list[MenuRow]:
    """Rows for the input `text`: commands matching '/na…' (prefix matches first, then substring),
    or the argument choices of a fully typed command after '/name '. Empty when no menu applies.
    `choices_cache` keeps one command's argument list while the menu stays on that command:
    `/session` lists and parses every session file and `/model` probes the providers, which was
    done again on every keystroke of the argument, on the UI thread."""
    if not text.startswith("/") or "\n" in text:
        return []
    name, sp, arg = text[1:].partition(" ")
    if not sp:
        needle = name.lower()
        prefix = [c for c in commands if c.name.startswith(needle) or any(a.startswith(needle) for a in c.aliases)]
        inner = [c for c in commands if c not in prefix and needle and needle in c.name]
        return [MenuRow("/" + c.name, "/" + c.name, c.desc) for c in prefix + inner]
    cmd = next((c for c in commands if c.name == name.lower() or name.lower() in c.aliases), None)
    if not cmd or not (cmd.args or cmd.typed_args) or (" " in arg and not cmd.typed_args):
        return []
    needle = arg.lower()
    if cmd.typed_args:
        choices = cmd.typed_args(arg)
    elif choices_cache is None:
        choices = cmd.args()
    else:
        if choices_cache.get("command") != cmd.name:
            choices_cache.clear()
            choices_cache.update(command=cmd.name, choices=cmd.args())
        choices = choices_cache["choices"]
    prefix = [(v, d) for v, d in choices if v.lower().startswith(needle)]
    inner = [(v, d) for v, d in choices if needle and needle in v.lower() and (v, d) not in prefix]
    return [MenuRow(f"/{cmd.name} {v}", v, d, is_arg=True) for v, d in prefix + inner]


def _menu_lines(rows: list[MenuRow], idx: int) -> list[tuple[str, str]]:
    """The menu body, windowed around the cursor when there are more rows than MENU_ROWS."""
    start = max(0, min(idx - MENU_ROWS // 2, len(rows) - MENU_ROWS))
    shown = rows[start : start + MENU_ROWS]
    label_w = max((len(r.label) for r in shown), default=8) + 2
    out: list[tuple[str, str]] = []
    for i, r in enumerate(shown, start):
        cur = i == idx
        out.append(("class:pick.cursor" if cur else "", f" {'❯' if cur else ' '} "))
        out.append(("class:pick.selected" if cur else "", f"{r.label:<{label_w}}"))
        out.append(("class:pick.desc", r.desc))
        out.append(("", "\n"))
    if out:
        out.pop()  # no trailing newline: the window is sized to the rows
    return out


# ---------------------------------------------------------------- full-screen chat
import asyncio
import bisect
import io
import math
import re
import threading
import time

from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.formatted_text.utils import split_lines
from prompt_toolkit.layout.screen import Point
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
TITLE_SPINNER = "✢✳✶✻✽✻✶✳"  # the terminal tab's "working" mark, Claude Code's glyphs; slow so Ptyxis is not redrawn all day
WORKING = "working…"  # the status while the brain is busy and has said nothing about what it is doing; the live line rotates it through WORKING_VERBS
WORKING_VERBS = ("working…", "on it…", "still on it…")  # content-free on purpose: "thinking…" is shown only while a reasoning block streams
VERB_SECONDS = 4  # how long each verb stays up


SESSION_NAME_CHARS = 72  # longest title pinned over the transcript (the folder follows it)
CHECKLIST_ROWS = 5  # most task rows under the live line; finished ones fold first (`… +2 completed`)


def took(seconds: float, live: bool = False) -> str:
    """`4.8s`, `14m 11s`, `1h 2m`: how long a turn has run. The live timer counts whole seconds
    (`10s`), as Claude Code's does."""
    if seconds < 60:
        return f"{int(seconds)}s" if live else f"{seconds:.1f}s"
    m, sec = divmod(int(seconds), 60)
    if m < 60:
        return f"{m}m {sec}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"


def checklist_rows(tasks: list, width: int) -> list[list]:
    """The model's task list under the live line, Claude Code's way: `■` bold for the one at work,
    `□` for those to come, `✔` struck through for finished ones, which fold into `… +N completed`
    once the list is longer than CHECKLIST_ROWS."""
    if not tasks:
        return []
    shown, folded = list(tasks), []
    if len(shown) > CHECKLIST_ROWS:
        folded = [t for t in shown if t.status == DONE]
        shown = [t for t in shown if t.status != DONE]
    more = shown[CHECKLIST_ROWS:]
    shown = shown[:CHECKLIST_ROWS]
    rows = []
    for n, t in enumerate(shown):
        line = Text("  ⎿  " if n == 0 else "     ", style=FAINT)
        if t.status == ACTIVE:
            line.append("■ ", style=ACCENT)
            line.append(t.text, style=f"bold {TEXT}")
        elif t.status == DONE:
            line.append("✔ ", style=OK)
            line.append(t.text, style=f"strike {FAINT}")
        else:
            line.append("□ ", style=FAINT)
            line.append(t.text, style=DIM)
        line.truncate(width, overflow="ellipsis")
        rows.append(line)
    tail = [f"+{len(folded)} completed"] if folded else []
    tail += [f"+{len(more)} pending"] if more else []
    if tail:
        rows.append(Text("     … " + ", ".join(tail), style=FAINT))
    return [row for line in rows for row in _rows(render_ansi(line, width))]


def short_count(n: int) -> str:
    """`842`, `1.2k`, `13k`, `1.1M`: a token count the width of a word."""
    if n < 1000:
        return str(n)
    if n < 10_000:
        return f"{n / 1000:.1f}k"
    if n < 1_000_000:
        return f"{n // 1000}k"
    return f"{n / 1_000_000:.1f}M"
WHEEL_LINES = 3  # transcript lines per mouse-wheel notch


def render_ansi(renderable, width: int) -> str:
    """Render a rich renderable to an ANSI string at the given width."""
    buf = io.StringIO()
    # TERM left out: rich draws a "dumb" terminal 80 wide whatever width it is given, and this is no terminal.
    env = {k: v for k, v in os.environ.items() if k != "TERM"}
    c = Console(file=buf, width=max(20, width), force_terminal=True, color_system="truecolor", highlight=False, soft_wrap=False,
                theme=UI_THEME, _environ=env, legacy_windows=False)  # a string for prompt_toolkit, not the old console
    c.print(renderable)
    return buf.getvalue()


_ROW_LEAD = re.compile(rf"(?:\s*{USER_MARK})*\s*")  # a row's margin: blanks and the bars of a message or a quote


def find_in_rows(rows: list[list], pattern: re.Pattern, edge: int) -> list[list[tuple[int, int, int]]]:
    """Where `pattern` (a literal, see ChatScreen.find) is in rendered rows, each match as the pieces it
    covers: (row, first char, end char), more than one when it wraps. The rows are read as the text they
    were wrapped from, `edge` cells wide: a break the wrap made (the next word would not have fitted) is a space again, or nothing where a long word or a run of CJK was cut; a line that just
    ended stays a break, which no search matches across."""
    flat: list[str] = []
    starts: list[int] = []  # where each piece of `flat` begins in the joined text...
    places: list[tuple[int, int]] = []  # ...and the (row, char) it came from
    at = 0
    last: tuple[str, int, int] | None = None  # the row before: its text, margin and the cell it must fit in
    for r, row in enumerate(rows):
        text = "".join(f[1] for f in row if "[ZeroWidthEscape]" not in f[0]).rstrip()
        lead = _ROW_LEAD.match(text).end()
        if lead >= len(text):
            last = None
            flat.append("\n")
            at += 1
            continue
        gap = "\n"
        if last:
            before, margin, fits = last
            end = get_cwidth(before)
            tail = before.rfind(" ") + 1  # the last word of the row before
            if end + get_cwidth(text[lead]) > fits and tail in (margin, lead):
                gap = ""  # a word as wide as the row: cut, not wrapped
            elif end + 1 + get_cwidth(text[lead:].split(" ", 1)[0]) > fits:
                gap = " "
        flat += [gap, text[lead:]]
        at += len(gap)
        starts.append(at)
        places.append((r, lead))
        at += len(text) - lead
        # A quote's text stops 2 cells short per bar, and code has its fill's one cell of padding.
        last = (text, lead, edge - 2 * text[:lead].count(USER_MARK) - any(f"bg:{CODE}" in f[0] for f in row))
    joined = "".join(flat)
    out = []
    for m in pattern.finditer(joined):
        pieces = []
        i = max(0, bisect.bisect_right(starts, m.start()) - 1)
        while i < len(starts) and starts[i] < m.end():
            r, lead = places[i]
            size = (starts[i + 1] if i + 1 < len(starts) else len(joined)) - starts[i]
            a, b = max(0, m.start() - starts[i]), min(size, m.end() - starts[i])
            if b > a:
                pieces.append((r, lead + a, lead + b))
            i += 1
        out.append(pieces)
    return out


def _mark_row(row: list, spans: list[tuple[int, int, str]]) -> list:
    """The row with each (first char, end char, style) of `spans`, in order and apart, styled on top."""
    out: list = []
    at = 0
    for frag in row:
        st, txt, *rest = frag
        if "[ZeroWidthEscape]" in st:
            out.append(frag)
            continue
        done = 0
        for a, b, style in spans:
            a, b = max(a - at, done), min(b - at, len(txt))
            if b <= a:
                continue
            if a > done:
                out.append((st, txt[done:a], *rest))
            out.append((f"{st} {style}", txt[a:b], *rest))
            done = b
        if done < len(txt):
            out.append((st, txt[done:], *rest) if done else frag)
        at += len(txt)
    return out


class _Entry:
    def __init__(self, renderable, gap_before: bool = False):
        self.renderable = renderable
        self.gap_before = gap_before
        self._cache: dict[int, str] = {}
        self._lines: dict[int, list[list]] = {}
        self._found: tuple = (None, None, [])  # (pattern, the lines it was looked for in, the matches), see find
        self._scans: list[tuple] = []  # ...and (rows, matches) per piece of prose behind it

    def prose(self, width: int) -> list[tuple[int, list[list], int, int]]:
        """What /find looks in: (first line, rows, margin the lines add to those rows, width they wrapped at)
        per run of conversation text. Only messages and replies have any: not the notices, the open card,
        a command's output."""
        r = self.renderable
        if isinstance(r, PastReply):
            return [(0, self.lines(width), 0, width)]
        if isinstance(r, MarkedLines) and r.mark is None:
            return [(0, self.lines(width), 0, width + 2)]  # its own bar is no quote's (see find_in_rows)
        return []

    def find(self, pattern: re.Pattern, width: int) -> list[list[tuple[int, int, int]]]:
        """The matches in this entry's lines at `width` (see find_in_rows), kept until the text, the
        width or the search changes: this is asked on every frame."""
        lines = self.lines(width)
        if self._found[0] is pattern and self._found[1] is lines:
            return self._found[2]
        known = self._scans if self._found[0] is pattern else []
        self._scans, out = [], []
        for first, rows, margin, edge in self.prose(width):
            # A reply's lines are rebuilt for its spinner and timer alone: the same rows are not read twice.
            hits = next((h for seen, h in known if seen is rows), None)
            if hits is None:
                hits = find_in_rows(rows, pattern, edge)
            self._scans.append((rows, hits))
            out += [[(first + r, margin + a, margin + b) for r, a, b in pieces] for pieces in hits]
        self._found = (pattern, lines, out)
        return out

    def ansi(self, width: int) -> str:
        if width not in self._cache:
            body = Group(Text(""), self.renderable) if self.gap_before else self.renderable
            self._cache[width] = render_ansi(body, width)
        return self._cache[width]

    def lines(self, width: int) -> list[list]:
        """The entry as one prompt_toolkit fragment list per line, parsed once per width so a
        long transcript is neither re-parsed nor re-laid-out on every frame."""
        if width not in self._lines:
            self._lines[width] = _rows(self.ansi(width))
        return self._lines[width]

    def invalidate(self):
        self._cache.clear()
        self._lines.clear()


_OSC8 = re.compile(r"\x1b\]8;([^;\x07\x1b]*);([^\x07\x1b]*)(?:\x1b\\|\x07)")
_CSI = re.compile(r"(\x1b\[[0-9;]*[A-Za-z])")
LINK_OFF = "\x1b]8;;\x1b\\"


def _linked(chunk: str, link: str) -> str:
    if not link:
        return chunk
    parts = _CSI.split(chunk)
    for i in range(0, len(parts), 2):  # even parts are text, odd ones the SGR codes between
        parts[i] = "".join(ch if ch == "\n" else f"\001{link}\002{ch}" for ch in parts[i])
    return "".join(parts)


def _links_to_escapes(ansi: str) -> str:
    """rich's OSC 8 hyperlinks as prompt_toolkit zero-width escapes. Its ANSI parser knows no OSC:
    it drops the ESC and prints the rest (`8;id=…;file://…`). Every linked character carries its
    own opening, so a repaint that starts mid-link still links; the run's end closes it, and
    _close_links shuts it whenever the renderer jumps, so a partial repaint can't spill it."""
    if "\x1b]8;" not in ansi:
        return ansi
    out, link, pos = [], "", 0
    for m in _OSC8.finditer(ansi):
        out.append(_linked(ansi[pos:m.start()], link))
        pos = m.end()
        was, link = link, (m.group(0) if m.group(2) else "")
        if was and not link:
            out.append(f"\001{LINK_OFF}\002")
    out.append(_linked(ansi[pos:], link))
    return "".join(out).replace("\002\001", "")  # the parser takes a \001 straight after \002 as text


def _close_links(output):
    """Close any open hyperlink before every cursor jump and attribute reset (see _links_to_escapes)."""
    for name in ("reset_attributes", "cursor_goto", "cursor_up", "cursor_down", "cursor_forward", "cursor_backward"):
        def closing(*args, _method=getattr(output, name), **kwargs):
            output.write_raw(LINK_OFF)
            return _method(*args, **kwargs)
        setattr(output, name, closing)
    return output


def _rows(ansi: str) -> list[list]:
    """Parsed ANSI as one prompt_toolkit fragment list per line (rich's trailing newline dropped).
    prompt_toolkit's ANSI parser emits one fragment per character; runs of the same style are
    merged here, which makes every later per-frame pass over the fragments ~10x cheaper."""
    rows = []
    for row in split_lines(ANSI(_links_to_escapes(ansi)).__pt_formatted_text__()):
        merged: list = []
        for frag in row:
            if merged and merged[-1][0] == frag[0] and len(frag) == 2:
                merged[-1] = (frag[0], merged[-1][1] + frag[1])
            else:
                merged.append(frag)
        rows.append(merged)
    if ansi.endswith("\n"):
        rows.pop()
    return rows


def _vis(frag) -> int:
    """Visible characters in a fragment: blanks and zero-width escapes are free, so a code block's
    background row fills as one and the count is width-independent for prose."""
    if "[ZeroWidthEscape]" in frag[0]:
        return 0
    return len(frag[1]) - frag[1].count(" ")


def _is_rule(row) -> bool:
    """A row that is only a drawn rule, maybe with a label in it: a code card's edge or a markdown `---`."""
    text = "".join(f[1] for f in row if "[ZeroWidthEscape]" not in f[0]).strip()
    return len(text) > 2 and text[0] == "─" and text[-1] == "─"


@lru_cache(maxsize=512)
def _reveal_style(style: str, level: int) -> str:
    """Ease the incoming glyph up to its normal colour over sixteen small steps, from the code fill (about
    the terminal's own background) to its colour, or the text colour where it has none of its own."""
    foreground, background = TEXT, CODE
    for token in style.split():
        if token.startswith("bg:#"):
            background = token[3:]
        elif token.startswith(("#", "fg:#")):
            foreground = token.removeprefix("fg:")
        elif token.startswith("ansi") and token != "ansidefault":
            name = token[4:]
            foreground = "bright_" + name[6:] if name.startswith("bright") else name
            if foreground == "gray":
                foreground = "white"
    fg = Color.parse(foreground).get_truecolor()
    bg = Color.parse(background).get_truecolor()
    amount = (level / 16) ** 0.7
    rgb = tuple(round(a + (b - a) * amount) for a, b in zip(bg, fg))
    return f"{style} fg:#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


class _Reveal:
    """A rendered reply, parsed into fragment lines once, that can be cut after its first n visible
    characters. Cutting is a list slice plus one truncated fragment, cheap enough for every frame."""

    def __init__(self, ansi: str, src_len: int):
        self.rows = _rows(ansi)
        self.src_len = src_len  # len(buf) this was rendered from
        self.at = time.monotonic()
        self._before: list[int] = []  # visible chars ahead of each counted fragment
        self._where: list[tuple[int, int]] = []  # (row, column) of that fragment
        # A code card's rules (`─ python ───…`) and a markdown rule are drawn, not said: each counts as a
        # single character and comes in whole rather than a dash at a time.
        self._whole = {r for r, row in enumerate(self.rows) if _is_rule(row)}
        total = 0
        for r, row in enumerate(self.rows):
            for c, frag in enumerate(row):
                v = _vis(frag)
                if v and r in self._whole:
                    v = 1 if c == next(i for i, f in enumerate(row) if _vis(f)) else 0
                if v:
                    self._before.append(total)
                    self._where.append((r, c))
                    total += v
        self.total = total

    def cut(self, n: float) -> list[list]:
        if n <= 0 or self.total == 0:
            return []
        if n >= self.total:
            return self.rows
        whole = int(n)
        fraction = n - whole
        end = math.ceil(n)
        i = bisect.bisect_left(self._before, end) - 1  # fragment holding the last visible char
        r, c = self._where[i]
        if r in self._whole:
            return self.rows[: r + 1]
        row = self.rows[r]
        style, text = row[c][0], row[c][1]
        k, j = end - self._before[i], 0
        while k:
            if text[j] != " ":
                k -= 1
            j += 1
        if fraction:
            # Only the incoming glyph changes colour; completed text keeps its original
            # styles and layout. Fractional speech progress gives us intermediate frames
            # even when the voice only advances a dozen characters per second.
            edge = _reveal_style(style, max(1, min(16, round(fraction * 16))))
            return [*self.rows[:r], [*row[:c], (style, text[:j - 1]), (edge, text[j - 1:j])]]
        if not text[j:].strip() and not any(_vis(f) for f in row[c + 1:]):
            return self.rows[: r + 1]  # rest of the line is blank: take the whole row (keeps its background)
        return [*self.rows[:r], [*row[:c], (style, text[:j])]]


class _Segments:
    """The rendered reply in the order things happened: a _Reveal per run of prose, with the
    subagent and tool rows (the entry's marks, drawn live by _ReplyEntry.lines) slotted in where
    they arrived. The typewriter's count runs through the prose pieces in order, so a mark's rows
    come into view once the text before them is out, not before."""

    def __init__(self, buf: str, marks: list, markdown: bool, width: int):
        self.src_len = len(buf)  # len(buf) this was rendered from...
        self.nmarks = len(marks)  # ...and how many marks it knew of
        self.at = time.monotonic()
        self.parts: list[tuple] = []  # ("text", start, end, _Reveal, visible chars before it) | ("marks", [k, …], chars before)
        total = 0
        for part in split_at_marks(buf, marks):
            if part[0] == "text":
                a, b = part[1], part[2]
                piece = buf[a:b].strip("\n")  # the "\n\n" the brain puts between text blocks means nothing at the top of a piece
                reveal = _Reveal(render_ansi(ChatMarkdown(piece) if markdown else Text(piece), width), b - a)
                self.parts.append(("text", a, b, reveal, total))
                total += reveal.total
            else:
                self.parts.append(("marks", part[1], total))
        self.total = total
        self.cost = time.monotonic() - self.at  # what this render took: the pacer waits at least twice that before the next

    def stale(self, buf: str, marks: list) -> bool:
        return self.src_len != len(buf) or self.nmarks != len(marks)

    def reach(self, said: float) -> float:
        """Rendered visible chars covered by the first `said` source chars: each piece's in
        proportion, which is close enough for a lag of a word or two."""
        out = 0.0
        for part in self.parts:
            if part[0] == "text":
                _, a, b, reveal, _ = part
                if said >= b:
                    out += reveal.total
                elif said > a:
                    out += reveal.total * (said - a) / (b - a)
        return out

    def cut(self, n: float) -> list[tuple]:
        """The first n visible chars: `("text", rows)` per run of prose that has begun (see
        _Reveal.cut) and `("marks", [k, …])` for each run of marks the count has reached."""
        out: list[tuple] = []
        for part in self.parts:
            if part[0] == "text":
                rows = part[3].cut(n - part[4])
                if rows:
                    out.append(("text", rows))
            elif n >= part[2]:
                out.append(("marks", part[1]))
        return out


_ROW_CACHE: dict[tuple, list[list]] = {}


def _styled_rows(text: str, style: str, width: int = 40) -> list[list]:
    key = (text, style, width)
    if key not in _ROW_CACHE:
        _ROW_CACHE[key] = _rows(render_ansi(Text(text, style=style), width))
    return _ROW_CACHE[key]


class _ReplyEntry(_Entry):
    """A streaming reply. The whole received text is rendered (markdown and all) and the typewriter
    reveals that *rendered* output, so nothing reflows as bold, lists or code fences resolve: the
    pacer lag doubles as look-ahead, and the text simply appears in its final shape."""

    def __init__(self, markdown: bool):
        super().__init__(None)
        self.markdown = markdown
        self.buf = ""
        self.shown = 0.0  # fractional progress also animates the incoming glyph between letters
        self.status = WORKING  # spinner line in the transcript: "working…" / "thinking…" / "using Bash…"; "" while text flows
        self.agents: dict = {}  # subagents this turn, by id (AgentRun), see agent_activity
        self.tools: dict = {}  # the main conversation's tool calls, by id (ToolCall), see tool_activity
        self.marks: list[tuple[int, object]] = []  # (len(buf) when it arrived, AgentRun | ToolCall): where each one's rows sit in the text, see place
        self.expanded: set[str] = set()  # tool calls whose whole result is shown (a click on the row toggles it)
        self.unfolded = False  # the done reply's tool calls are back to one row each (a click on the folded line, or ctrl-o)
        self.on_click: Callable[[], None] | None = None  # the screen's redraw, called after a toggle
        self.finished = False  # the brain has stopped sending
        self.done = False  # ...and everything is revealed
        self.started = time.monotonic()  # the timer under the reply runs from here...
        self.ended: float | None = None  # ...until the brain is done (the typewriter tail is not counted)
        self.cancelled = False  # Esc froze this reply before the brain finished
        self.gate: Callable[[], float] | None = None  # source chars said, including fractional progress
        self.tokens_fn: Callable[[], int] | None = None  # output tokens received so far (the `↓ 1.2k` on the live line); None = unknown
        self.checklist_fn: Callable[[], list] | None = None  # the model's task list (checklist.Task) drawn under the live line
        self.footer = ""  # the done line under the reply: `Worked for 4.8s · done 3:57 PM`, or `Worked for 4.8s · cancelled`
        self.done_at = ""  # the clock time the brain finished (`3:57 PM`)
        self._full: tuple[int, _Segments] | None = None  # (width, render) of the whole buffer
        self._render_lock = threading.Lock()
        self._spin: tuple = ()  # (spinner frame, timer text) the cached lines were built with
        self._line_progress = -1.0
        self._floor: dict[int, int] = {}  # per width: most rows shown so far (never shrink mid-reply)
        self._static_marks: dict[tuple, list[list]] = {}
        self._prose: dict[int, list[tuple]] = {}  # per width: where the prose sits in the lines, see prose

    def prose(self, width: int) -> list[tuple[int, list[list], int, int]]:
        """The reply's own words as shown so far, without its tool rows, live line and footer."""
        self.lines(width)
        return self._prose.get(width, [])

    def full(self, width: int, fresh: bool = True) -> _Segments:
        """The rendered whole buffer at `width`, in pieces around the marks. With fresh=False a
        render of an older buffer is handed back as is (the pacer refreshes on its own schedule,
        see _pace)."""
        with self._render_lock:
            cur = self._full[1] if self._full and self._full[0] == width else None
            if cur is None or (fresh and cur.stale(self.buf, self.marks)):
                cur = _Segments(self.buf, list(self.marks), self.markdown, max(20, width - GUTTER - 1))
                self._full = (width, cur)
            return cur

    def place(self, item) -> None:
        """A subagent (AgentRun) or a tool call (ToolCall) of this reply, slotted in at the point in
        the text where it arrived, so the transcript keeps the order things happened: a model that
        says "sending an agent off" and then launches one reads that way, not the other way round.
        The brain mutates the same object as it goes, so a later call with it is just a redraw."""
        if _is_tool(item) and item.name in TODO_TOOLS:
            return  # the checklist under the live line says what a todo call did
        table = self.tools if _is_tool(item) else self.agents
        if item.id not in table:
            self.marks.append((len(self.buf), item))
        table[item.id] = item
        self._static_marks.clear()

    def take_running(self) -> list:
        """Unmark the subagents and tool calls still at work and hand them back (see ChatScreen.split_reply)."""
        running = [r for r in self.agents.values() if not r.done] + [c for c in self.tools.values() if not c.done]
        if running:
            ids = {r.id for r in running}
            with self._render_lock:
                self.marks = [m for m in self.marks if m[1].id not in ids]
                self._full = None  # the cached render indexes the old marks: a stale cut would point past the end
            for i in ids:
                self.agents.pop(i, None)
                self.tools.pop(i, None)
            self._floor.clear()
            self.invalidate()
        return running

    def reveal_all(self) -> None:
        self.shown = 1 << 30

    def _click(self, action: Callable[[], None]) -> Callable:
        """A mouse handler for a row: `action` on a click (the button coming up), then a redraw."""

        def handler(mouse_event):
            if mouse_event.event_type != MouseEventType.MOUSE_UP:
                return NotImplemented  # presses, drags and the wheel are not clicks
            action()
            self._static_marks.clear()
            # A deliberate collapse is a new baseline, not a reflow bounce to pad over (see the floor
            # in lines): left in place, the padding would fill the bottom-anchored view with blank
            # rows until the turn ended.
            self._floor.clear()
            self.invalidate()
            if self.on_click:
                self.on_click()
            return None

        return handler

    def _toggle(self, call_id: str) -> Callable:
        return self._click(lambda: self.expanded.__ixor__({call_id}))

    def _mark_rows(self, ks: list[int], spin: str, inner: int, settled: bool = False) -> list[list]:
        """The rows of a run of marks with no prose between them. Each edit (Edit, Write…) is a block
        of its own with its diff, as Claude Code shows them, folded or not (tool_diff); the calls
        around it make groups (see _group_rows). Every fragment of a tool's row carries a mouse
        handler (the third element), so a click shows or hides the whole result."""
        ks = [k for k in ks if k < len(self.marks)]  # a render cut before the marks changed: skip what is gone
        if not ks:
            return []
        stable = all(self.marks[k][1].done for k in ks)
        versions = tuple((id(self.marks[k][1]), self.marks[k][1].done,
                          getattr(self.marks[k][1], "is_error", None),
                          getattr(self.marks[k][1], "failed", None),
                          id(getattr(self.marks[k][1], "output", None)),
                          id(getattr(self.marks[k][1], "diff", None)),
                          getattr(self.marks[k][1], "summary", None),
                          len(getattr(self.marks[k][1], "steps", ()))) for k in ks)
        key = (tuple(ks), inner, settled, self.done, self.unfolded, tuple(sorted(self.expanded)), versions)
        if stable and key in self._static_marks:
            return self._static_marks[key]
        rows: list[list] = []
        items = [self.marks[k][1] for k in ks]
        if self.folded or (settled and not self.unfolded and stable):
            # Something follows the run (or the reply is done): one summary row for all of it, edits
            # included, their diffs counted in it rather than shown (a click or ctrl-o unfolds).
            handler = self._click(self.toggle_fold)
            rows = [[(style, txt, handler) for style, txt, *_ in row] for row in _rows(render_ansi(tool_fold(items), inner))]
            return self._gutter(rows, key if stable else None)
        groups: list[list] = []
        for item in items:
            if _is_edit(item) or not groups or _is_edit(groups[-1][0]):
                groups.append([item])
            else:
                groups[-1].append(item)
        for n, group in enumerate(groups):
            if _is_edit(group[0]):
                call = group[0]
                handler = self._toggle(call.id)
                block = render_ansi(tool_diff(call, spin, inner, full=call.id in self.expanded), inner)
                rows += [[(style, txt, handler) for style, txt, *_ in row] for row in _rows(block)]
            else:
                rows += self._group_rows(group, spin, inner, settled or n < len(groups) - 1)
        if self.unfolded and ks[-1] == len(self.marks) - 1:
            handler = self._click(self.toggle_fold)
            for row in _styled_rows("  ctrl-o to fold", f"italic {FAINT}", inner):
                rows.append([(style, txt, handler) for style, txt, *_ in row])
        return self._gutter(rows, key if stable else None)

    def _gutter(self, rows: list[list], key: tuple | None) -> list[list]:
        """Mark rows moved in by the gutter, in line with the prose; the pad takes its row's click handler
        too, so the whole row stays one target. Cached under `key` once everything in them is done."""
        out = [[("", " " * GUTTER, *row[0][2:3]), *row] if row else row for row in rows]
        if key is not None:
            self._static_marks[key] = out
        return out

    def _group_rows(self, items: list, spin: str, inner: int, settled: bool) -> list[list]:
        """A group of calls and subagents with no prose or edit between them. While it is going, each
        subagent's two rows and one row for its tool calls that changes to the latest (tool_live);
        once something follows it (`settled`) and everything in it is done, or the reply is done,
        it folds into one summary row (tool_fold) that a click unfolds. Unfolded on purpose, each
        tool call gets its own block."""
        rows: list[list] = []
        if self.folded or (settled and not self.unfolded and all(i.done for i in items)):
            handler = self._click(self.toggle_fold)
            for row in _rows(render_ansi(tool_fold(items), inner)):
                rows.append([(style, txt, handler) for style, txt, *_ in row])
            return rows
        if not self.unfolded:
            calls = [i for i in items if _is_tool(i)]
            for item in items:
                if not _is_tool(item):
                    rows += self._agent_rows(item, spin, inner)
                elif item is calls[-1]:  # the group's one tool row, where its latest call arrived
                    handler = self._toggle(item.id)
                    for row in _rows(render_ansi(tool_live(calls, spin, self.expanded), inner)):
                        rows.append([(style, txt, handler) for style, txt, *_ in row])
            return rows
        for item in items:
            if not _is_tool(item):
                rows += self._agent_rows(item, spin, inner)
                continue
            handler = self._toggle(item.id)
            for row in _rows(render_ansi(tool_activity([item], spin, self.expanded), inner)):
                rows.append([(style, txt, handler) for style, txt, *_ in row])
        return rows

    def _agent_rows(self, run, spin: str, inner: int) -> list[list]:
        """A subagent's rows; a click on them lists all its tool calls or folds them back (agent_activity)."""
        handler = self._toggle(run.id)
        block = render_ansi(agent_activity([run], spin, self.expanded, full=self.unfolded), inner)
        return [[(style, txt, handler) for style, txt, *_ in row] for row in _rows(block)]

    @property
    def folded(self) -> bool:
        """Once the reply is done its tool calls and subagents fold into one summary row per run of
        them, as Claude Code's do, until a click on such a row or ctrl-o unfolds them (see tool_fold)."""
        return bool(self.marks) and self.done and not self.unfolded

    def toggle_fold(self) -> None:
        """Ctrl-o: unfold the reply's tool calls and subagents, or fold them again."""
        if not self.marks:
            return
        self.unfolded = not self.unfolded
        self._static_marks.clear()
        self._floor.clear()
        self.invalidate()
        if self.on_click:
            self.on_click()

    @property
    def elapsed(self) -> float:
        """Seconds the brain has been (or was) working on this reply."""
        return (self.ended if self.ended is not None else time.monotonic()) - self.started

    def live_label(self) -> str:
        """What the live line says: the status as given (`using Bash…`, `waiting for your answer…`),
        except that the bare `working…` rotates through Vision's own verbs every few seconds, as
        Claude Code's do, so a long wait visibly keeps moving."""
        running = sum(not r.done for r in self.agents.values())
        if running and self.status in (WORKING, "using Agent…", "using Task…"):
            # Subagents at work: their rows (and timers) may have scrolled off above the streaming
            # text, so the live line at the bottom says the wait is on them.
            return f"waiting on {running} agents…" if running > 1 else "waiting on an agent…"
        if self.status != WORKING:
            return self.status
        return WORKING_VERBS[int(self.elapsed // VERB_SECONDS) % len(WORKING_VERBS)]

    def lines(self, width: int) -> list[list]:
        animating = not self.done or any(not r.done for r in self.agents.values()) or any(not c.done for c in self.tools.values())
        spin = SPINNER[int(time.time() * 8) % len(SPINNER)] if animating else ""
        timer = took(self.elapsed, live=True) if self.ended is None else ""
        tasks = self.checklist_fn() if self.checklist_fn and self.ended is None else []
        shown = self.shown
        key = (spin, timer, tuple((t.text, t.active, t.status) for t in tasks))
        if key != self._spin or shown != self._line_progress:
            self._lines.clear()  # animate the spinner and the timer (the app repaints every refresh_interval)
            self._spin = key
            self._line_progress = shown
        if width not in self._lines:
            inner = max(20, width - 1)
            rows: list[list] = []
            prose: list[tuple] = []
            parts = self.full(width, fresh=self.done).cut(shown)
            for n, (kind, payload) in enumerate(parts):
                if kind == "text":
                    # The gutter: each row of prose moved in by it (REPLY_MARK is blank).
                    block = [[("", REPLY_MARK), *row] for row in payload]
                else:
                    # The subagents' and tool calls' rows where they happened, in line with the prose.
                    block = self._mark_rows(payload, spin, inner - GUTTER, settled=n < len(parts) - 1)
                # A blank line before each run of prose; the rows sit straight under the prose that led to them.
                rows += [[], *block] if rows and kind == "text" else block
                if kind == "text":  # + 1: the blank line put on top at the end
                    prose.append((len(rows) - len(block) + 1, payload, GUTTER, max(20, width - GUTTER - 1)))
            if self.ended is None:
                # Live line while the brain works, Claude Code's shape: `⠋ having a look… (3s · ↓ 1.2k ·
                # esc to stop)`. Not through _ROW_CACHE: it changes ten times a second. A tool call's own
                # row already spins and names the tool, so the live line keeps only the timer and hints
                # rather than a second spinner saying `using Bash…`. A task at work in the model's
                # checklist names the line instead (`Adding scheduled backups…`), the status in brackets.
                active = next((t for t in tasks if t.status == ACTIVE), None)
                tool_row = self.status.startswith("using ") and any(not c.done for c in self.tools.values())
                label = "" if tool_row else self.live_label()
                hints = [timer]
                if active:
                    if label == "thinking…":
                        hints.append("thinking")
                    label = (active.active or active.text).rstrip("…. ") + "…"
                got = self.tokens_fn() if self.tokens_fn else 0
                if got:
                    hints.append(f"↓ {short_count(got)}")
                hints.append("esc to stop")
                line = Text(" " * GUTTER)
                if label:
                    line.append(f"{spin} ", style=ACCENT)
                    line.append(label, style=ACCENT_HI)
                    line.append(f" ({' · '.join(hints)})", style=FAINT)
                else:
                    line.append(" · ".join(hints), style=FAINT)
                rows = [*rows, *_rows(render_ansi(line, inner)), *checklist_rows(tasks, inner)]
            elif self.footer and (self.done or self.cancelled):
                rows = [*rows, *_styled_rows(" " * GUTTER + self.footer, FAINT, inner)]
            elif not rows:
                rows = _styled_rows(" " * GUTTER + "…", FAINT)
            if not self.done:
                # A re-render of the longer buffer can shorten the already-revealed part by a row (a code
                # fence closing, a table gaining a row, a status line clearing). Pad instead of shrinking,
                # or the bottom-anchored transcript bounces up and down as the text streams.
                floor = self._floor.get(width, 0)
                if len(rows) < floor:
                    rows = [*rows, *([[]] * (floor - len(rows)))]
                self._floor[width] = len(rows)
            out = [[], *rows]  # a blank line between the user's message and the reply, as under it
            if self.done:
                out.append([])
            self._prose[width] = prose
            self._lines[width] = out
        return self._lines[width]


_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([\w+#.-]*)[^\n]*\n(.*?)^[ \t]*\1[ \t]*$", re.M | re.S)


def code_blocks(markdown: str) -> list[tuple[str, str]]:
    """The fenced code blocks of a reply, first to last, as (language, code). The language is the
    word after the opening fence ("" when there is none); the code keeps its own indentation but
    loses the fence's."""
    out = []
    for m in _FENCE.finditer(markdown):
        indent = len(m.group(0)) - len(m.group(0).lstrip(" \t"))
        body = m.group(3)
        if indent:  # a fence inside a list item: its lines carry the item's indent, which is not code
            body = "\n".join(ln[indent:] if ln[:indent].strip() == "" else ln for ln in body.split("\n"))
        out.append((m.group(2), body.rstrip("\n")))
    return out


FOCUS_REPORTS_ON, FOCUS_REPORTS_OFF = "\x1b[?1004h", "\x1b[?1004l"  # xterm focus reporting: the terminal sends CSI I / CSI O
_FOCUS_REPORT = re.compile(r"\x1b\[([IO])")


def strip_focus_reports(data: str, on_focus: Callable[[bool], None]) -> str:
    """Take the terminal's focus-in (`CSI I`) and focus-out (`CSI O`) reports out of raw input
    before prompt_toolkit parses it (it knows no such keys and would type `[I` into the box),
    calling `on_focus(True | False)` for each. Everything else passes through untouched."""
    if "\x1b[I" not in data and "\x1b[O" not in data:
        return data

    def seen(m):
        on_focus(m.group(1) == "I")
        return ""

    return _FOCUS_REPORT.sub(seen, data)


def copy_to_clipboard(text: str, output=None) -> str:
    """Put `text` on the system clipboard: wl-copy on Wayland, xclip or xsel on X11, otherwise the
    OSC 52 escape through the terminal (works over SSH where the terminal allows it). Returns the
    way it went, "" if none worked."""
    import shutil
    import subprocess

    cmds = []
    if os.environ.get("WAYLAND_DISPLAY"):
        cmds.append(["wl-copy"])
    if os.environ.get("DISPLAY"):
        cmds += [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
    for cmd in cmds:
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text.encode(), check=True, timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return cmd[0]
            except Exception:  # noqa: BLE001
                continue
    if output is not None:
        try:
            output.write_raw("\x1b]52;c;" + base64.b64encode(text.encode()).decode() + "\x07")
            output.flush()
            return "osc52"
        except Exception:  # noqa: BLE001
            pass
    return ""


# Where a pasted picture is kept: the phone's uploads (server.UPLOAD_DIR, not imported: the server needs
# the serve extra), so the app shows it in the message and lists it in the Library.
PASTE_DIR = Path.home() / ".local" / "share" / "vision" / "uploads"
CLIPBOARD_PICTURES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def _clipboard(*cmd: str) -> bytes | None:
    """What a clipboard tool prints; None when it isn't installed, fails or hangs."""
    import shutil
    import subprocess

    if not shutil.which(cmd[0]):
        return None
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=3, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _clipboard_tools() -> list[tuple[list[str], list[str]]]:
    """(list the clipboard's types, read one type: the type is appended) per tool that fits this session."""
    tools = []
    if os.environ.get("WAYLAND_DISPLAY"):
        tools.append((["wl-paste", "--list-types"], ["wl-paste", "--no-newline", "--type"]))
    if os.environ.get("DISPLAY"):
        tools.append((["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"], ["xclip", "-selection", "clipboard", "-o", "-t"]))
    return tools


def clipboard_picture() -> tuple[bytes, str] | None:
    """The picture on the system clipboard (a screenshot, an image copied in a browser) as its bytes and
    the suffix to save it under: wl-paste on Wayland, xclip on X11. None when it holds no picture."""
    for types, read in _clipboard_tools():
        listed = (_clipboard(*types) or b"").decode("utf-8", "replace").split()
        for kind, suffix in CLIPBOARD_PICTURES.items():
            if kind in listed and (data := _clipboard(*read, kind)):
                return data, suffix
    return None


def clipboard_text() -> str:
    """The text on the system clipboard, "" when there is none or no tool to read it."""
    for types, read in _clipboard_tools():
        listed = (_clipboard(*types) or b"").decode("utf-8", "replace").split()
        for kind in ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING"):
            if kind in listed and (data := _clipboard(*read, kind)):
                return data.decode("utf-8", "replace").replace("\r\n", "\n")
    return ""


# A picture in a message travels to the brain (and the phone) as its own `[Attached image: path]` line;
# the input box and the transcript show it as `[Image #N]`, numbered once per path for the session.
ATTACHED_IMAGE = re.compile(r"\[Attached image: (.+)\]")
IMAGE_TOKEN = re.compile(r"[ \t]*\[Image #(\d+)\][ \t]*")
PICTURE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
_image_numbers: dict[str, int] = {}


def image_number(path: str) -> int:
    """The `#N` a picture goes by: the next free number the first time its path is seen."""
    return _image_numbers.setdefault(path, len(_image_numbers) + 1)


def expand_images(text: str) -> str:
    """The box's `[Image #N]` tokens as the `[Attached image: path]` lines the brain reads, each on a
    line of its own (where the phone app looks for them). An unknown number stays as typed."""
    paths = {n: p for p, n in _image_numbers.items()}

    def line(m: re.Match) -> str:
        path = paths.get(int(m[1]))
        return f"\0[Attached image: {path}]\0" if path else m[0]

    out = IMAGE_TOKEN.sub(line, text)
    return re.sub(r"(?:\n*\0\n*)+", "\n", out).strip("\n") if "\0" in out else out


def file_link(path: str) -> str | None:
    """A file:// link to an absolute path (`/x` anywhere, `C:\\x` on Windows), None for anything else."""
    if path.startswith("/"):
        return "file://" + path
    if os.name == "nt" and os.path.isabs(path):
        return Path(path).as_uri()
    return None


def pasted_picture_paths(text: str) -> list[str]:
    """The pictures a paste names when it is nothing but paths to them (a file dragged onto the
    terminal, or a path copied from the file manager: quoted, backslash-escaped or file:// URIs);
    [] for any other text."""
    import shlex
    from urllib.parse import urlparse
    from urllib.request import url2pathname

    text = text.strip()
    if not text or len(text) > 4096:
        return []

    def path(word: str) -> str:
        if word.startswith("file://"):
            word = url2pathname(urlparse(word).path)  # file:///C:/x on Windows, file:///x elsewhere
        return os.path.expanduser(word)

    def picture(p: str) -> bool:
        return Path(p).suffix.lower() in PICTURE_SUFFIXES and os.path.isfile(p)

    whole = path(text.strip("'\""))
    if picture(whole):  # one path, spaces and all
        return [os.path.abspath(whole)]
    try:
        if os.name == "nt":  # backslashes are the separator there, not escapes; quotes still group
            words = [path(w.strip('"')) for w in shlex.split(text, posix=False)]
        else:
            words = [path(w) for w in shlex.split(text)]
    except ValueError:
        return []
    return [os.path.abspath(w) for w in words] if words and all(picture(w) for w in words) else []


def save_pasted_picture(data: bytes, suffix: str) -> str:
    """Keep a pasted picture with the phone's uploads, named as those are, and return its path."""
    import secrets

    PASTE_DIR.mkdir(parents=True, exist_ok=True)
    path = PASTE_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}{suffix}"
    path.write_bytes(data)
    return str(path)


def _cells(text: str) -> list[int]:
    """Cumulative cell width before each char of `text`, plus the total at the end."""
    out, w = [0], 0
    for ch in text:
        w += get_cwidth(ch)
        out.append(w)
    return out


def _slice_row(row: list, c0: int, c1: int, style: str | None = None) -> tuple[list, str]:
    """The row with cells [c0, c1) restyled (style appended, e.g. "reverse") and the text of those
    cells. Fragments are split at the boundaries; a fragment's mouse handler stays on its parts."""
    out: list = []
    picked: list[str] = []
    at = 0
    for frag in row:
        st, txt, *rest = frag
        if "[ZeroWidthEscape]" in st:  # a link's escape code: no cells, not part of the copied text
            out.append(frag)
            continue
        cells = _cells(txt)
        end = at + cells[-1]
        if end <= c0 or at >= c1:
            out.append(frag)
        else:
            # first char index at or after c0, and first char index at or after c1
            i0 = next((i for i, c in enumerate(cells) if at + c >= c0), len(txt))
            i1 = next((i for i, c in enumerate(cells) if at + c >= c1), len(txt))
            if i0 > 0:
                out.append((st, txt[:i0], *rest))
            if i1 > i0:
                out.append((f"{st} {style}" if style else st, txt[i0:i1], *rest))
                picked.append(txt[i0:i1])
            if i1 < len(txt):
                out.append((st, txt[i1:], *rest))
        at = end
    return out, "".join(picked)


def dedent_rows(rows: list[tuple[int, str]]) -> str:
    """Selected rows as (cell column they start at, their text) → the text without the transcript's
    margin. The leftmost column where content starts, over the non-blank rows, becomes column 0:
    a reply's paragraphs lose any margin while a code block keeps its indentation
    relative to the prose around it. Blank rows are blank lines; blank rows at the ends are dropped."""
    starts = [col + len(text) - len(text.lstrip(" ")) for col, text in rows if text.strip()]
    if not starts:
        return ""
    edge = min(starts)
    out = []
    for col, text in rows:
        lead = len(text) - len(text.lstrip(" "))
        out.append(text[min(lead, max(0, edge - col)):])
    return "\n".join(out).strip("\n")


class _GrabbedRows:
    """The renderer's mouse-handler grid (rows of cells), with every cell's handler routed through
    `grab(event, handler)` first, so the screen can hold the mouse during a drag."""

    def __init__(self, rows, grab):
        self._rows, self._grab = rows, grab

    def __getitem__(self, y):
        return _GrabbedCells(self._rows[y], self._grab)


class _GrabbedCells:
    def __init__(self, cells, grab):
        self._cells, self._grab = cells, grab

    def __getitem__(self, x):
        handler = self._cells[x]
        return lambda ev: self._grab(ev, handler)


def _grab_mouse(app, grab) -> None:
    """Route `app`'s mouse events through `grab(event, handler)`. prompt_toolkit hands a mouse event
    only to the cell under the pointer, so a drag that leaves the transcript never sees its release;
    after each render the fresh handler grid is wrapped so the screen sees them all."""
    render = app.renderer.render

    def _render(*args, **kwargs):
        render(*args, **kwargs)
        mh = app.renderer.mouse_handlers
        if not isinstance(mh.mouse_handlers, _GrabbedRows):
            mh.mouse_handlers = _GrabbedRows(mh.mouse_handlers, grab)

    app.renderer.render = _render


def _sel_cols(sel, line: int) -> tuple[int, int] | None:
    """The [c0, c1) cell span of `line` inside selection `sel` ((line, col) first and last cells,
    inclusive); None when the line is outside it. Middle lines are whole."""
    (l0, c0), (l1, c1) = sel
    if line < l0 or line > l1:
        return None
    return (c0 if line == l0 else 0, c1 + 1 if line == l1 else 1 << 30)


class _TranscriptControl(FormattedTextControl):
    """The transcript's control: the wheel scrolls, a left drag selects (the screen's on_mouse gets
    every event first; when it declines, a click goes to the fragment's own handler, if any)."""

    def __init__(self, scroll_by: Callable[[int], None], on_mouse: Callable | None = None, **kwargs):
        super().__init__(**kwargs)
        self._scroll_by = scroll_by
        self._on_mouse = on_mouse

    def mouse_handler(self, mouse_event):
        if mouse_event.event_type == MouseEventType.SCROLL_UP:
            self._scroll_by(-WHEEL_LINES)
            return None
        if mouse_event.event_type == MouseEventType.SCROLL_DOWN:
            self._scroll_by(WHEEL_LINES)
            return None
        if self._on_mouse is not None and self._on_mouse(mouse_event) is None:
            return None
        return super().mouse_handler(mouse_event)


PLACEHOLDER = "Message Vision…"
EDGE_SCROLL_S = 0.05  # a drag held past the transcript's edge scrolls a line this often
DOUBLE_CLICK_S = 0.4  # two clicks on one transcript line this close together select the line
QUIT_WINDOW = 2.0  # seconds a second idle Ctrl-C has to arrive in to quit (the first one only warns)


def _private_output():
    """The screen's own handle on the terminal: a duplicate of stdout's descriptor, so that a worker
    thread sending the process's fds 1/2 to /dev/null for a while (tts._quiet around the voice model
    load, on the first spoken reply) does not blank the screen and leave it stale when they return."""
    from prompt_toolkit.output import create_output

    if os.name == "nt":
        # Windows has no voice to borrow the fds, and its console output writes to the console's own
        # handle, not to a descriptor. Without a console (tests, CI, a pipe) prompt_toolkit's own only
        # raises, so the screen draws into nothing there.
        from prompt_toolkit.application.current import get_app_session
        from prompt_toolkit.output import DummyOutput
        from prompt_toolkit.output.win32 import NoConsoleScreenBufferError

        try:
            get_app_session().output  # made on first use, the same one the Application would take
            return None
        except NoConsoleScreenBufferError:
            return DummyOutput()
    try:
        tty = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding=sys.stdout.encoding or "utf-8", errors="replace")
        return _close_links(create_output(stdout=tty))
    except (OSError, ValueError, AttributeError):
        return None  # not a real terminal (tests, pipes): prompt_toolkit's default output


def _output_kw() -> dict:
    """`output=` for the Application only when there is a private one: left out, prompt_toolkit (or a
    test's stand-in) picks its own, where an explicit None would still mean its default."""
    out = _private_output()
    return {} if out is None else {"output": out}


class CornerFrame:
    """The composer's frame, the apps' input card in box drawing: rounded corners in the accent round a
    raised fill, and chips set into the bottom border. `left` gives the bottom-left ones (the mode and
    the folder: `╰─ ⏵⏵ auto · ~/code/vision ───`), `corner` the bottom-right one (the model, `── Opus 5
    · high ▾ ─╯`), `top` an optional label in the top border. All three are read on every repaint and
    may be a plain string or ready-made (style, text) fragments (the quota figure in amber); an empty
    one draws a plain border."""

    def __init__(self, body, corner: Callable[[], str], top: Callable[[], str] | None = None,
                 left: Callable[[], list] | None = None):
        from functools import partial

        fill = partial(Window, style="class:frame.border")
        self.body = body
        self.corner_fn = corner
        self.top_fn = top or (lambda: "")
        self.left_fn = left or (lambda: [])

        def fragments(value, style: str, after: list | None = None) -> list:
            if not value:
                return []
            frags = [(style, value)] if isinstance(value, str) else list(value)
            return [("class:frame.border", " "), *frags, *(after or []), ("class:frame.border", " ")]

        label = Label(lambda: fragments(self.corner_fn() or "", "class:frame.corner", [("class:frame.caret", " ▾")]),
                      style="class:frame.border", dont_extend_width=True)
        left_label = Label(lambda: fragments(self.left_fn() or "", "class:frame.folder"), style="class:frame.border", dont_extend_width=True)
        top_label = Label(lambda: fragments(self.top_fn() or "", "class:frame.corner"), style="class:frame.border", dont_extend_width=True)
        self.container = HSplit(
            [
                VSplit([fill(width=1, height=1, char="╭"), fill(char="─"), top_label, fill(width=1, height=1, char="─"),
                        fill(width=1, height=1, char="╮")], height=1),
                VSplit([fill(width=1, char="│"), body, fill(width=1, char="│")], padding=0),
                VSplit([fill(width=1, height=1, char="╰"), fill(width=1, height=1, char="─"), left_label, fill(char="─"), label,
                        fill(width=1, height=1, char="─"), fill(width=1, height=1, char="╯")], height=1),
            ],
            style="class:frame",
        )

    def __pt_container__(self):
        return self.container


CARD_MAX = 96  # the overlays' widest: past it a picker's rows would sit far from their descriptions


def _card(body, title, kind: str = ""):
    """A rounded card for an overlay (the model picker, a question form) on the raised fill, `title`
    (a string or a callable giving one) set into its top border as Panes labels a group. `kind` "ask"
    turns the edge and label amber: Vision is waiting on an answer. Sits two cells in, at most CARD_MAX wide."""
    from functools import partial

    edge = partial(Window, style="class:card.border")
    pad = partial(Window, width=1, style="class:card.fill")
    label = Label(lambda: [("class:card.label", f" {t} ")] if (t := title() if callable(title) else title) else [],
                  style="class:card.border", dont_extend_width=True)
    card = HSplit(
        [
            VSplit([edge(width=1, height=1, char="╭"), edge(width=1, height=1, char="─"), label, edge(char="─"),
                    edge(width=1, height=1, char="╮")], height=1),
            VSplit([edge(width=1, char="│"), pad(), body, pad(), edge(width=1, char="│")]),
            VSplit([edge(width=1, height=1, char="╰"), edge(char="─"), edge(width=1, height=1, char="╯")], height=1),
        ],
        style=f"class:{kind}" if kind else "", width=Dimension(preferred=CARD_MAX, max=CARD_MAX),
    )
    return VSplit([Window(width=GUTTER), card, Window()])


SCOUTS_SHOWN = 3  # scouts named on the status row, those waiting on you first
# What a scout is up to in a word or two and its colour, by its buddy's mood (desktop scouts.ts stateOf);
# a mood not listed (asleep, resting) keeps it off the status row.
SCOUT_WORDS = {"worried": ("something failed", DANGER), "focused": ("working", ACCENT_HI), "curious": ("reading up", ACCENT_HI),
               "proud": ("landed something", OK), "found_it": ("found it", OK), "waking": ("waking up", ACCENT_HI)}


def scout_needs(project: dict) -> int:
    """How many things wait on you from a scout: its threads' questions and work to look at, and its approval requests."""
    t = project.get("threads") or {}
    return int(t.get("waiting_on_you") or 0) + int(t.get("ready_for_review") or 0) + len(project.get("approvals") or [])


def scout_state(project: dict) -> tuple[str, str] | None:
    """(words, colour) for a scout on the status row: `needs you` / `2 need you` in amber, else its mood's
    words; None for one that is archived or has nothing to say (asleep)."""
    if project.get("status") == "archived":
        return None
    n = scout_needs(project)
    if n:
        return ("needs you" if n == 1 else f"{n} need you"), WARN
    return SCOUT_WORDS.get(project.get("mood") or "")


def scout_fragments(projects: list[dict], shown: int = SCOUTS_SHOWN) -> list[tuple[str, str]]:
    """The scouts at the head of the status row, up to `shown`, those waiting on you first: a dot in the
    scout's own colour (its buddy's body), its name in bold and what it is up to (scout_state)."""
    rows = [(p, st) for p in projects or [] if (st := scout_state(p))]
    rows.sort(key=lambda r: not scout_needs(r[0]))  # stable: otherwise the server's order, latest first
    out: list[tuple[str, str]] = []
    for p, (words, colour) in rows[:shown]:
        scout = p.get("scout") or {}
        if out:
            out.append(("", "   "))
        out += [(f"fg:{hsl(float(scout.get('hue') or 0), 54, 55)}", "● "),
                (f"bold fg:{TEXT}", scout.get("name") or p.get("title") or "scout"), (f"fg:{colour}", " " + words)]
    return out


class ChatScreen:
    """The chat, full-screen: the conversation's title pinned at the top, the scrolling transcript, the
    composer card pinned to the bottom (the mode and folder in its bottom-left border, the model in its
    bottom-right) and the status row under it (the scouts first). Runs until `exit()`; voice modes run
    on worker threads inside it, so `run()` only returns ("quit",)."""

    def __init__(self, history_path: str, status: Callable[[], str], buddy: Buddy | None = None, mode: Callable[[], str] | None = None, status_right: Callable[[], str] | None = None, corner: Callable[[], str] | None = None):
        # history_path is unused: Up/Down is this conversation (ConversationHistory), not a global file.
        self.status_fn = status
        self.corner_fn = corner  # set into the input box's bottom-right border: the model typed input goes to
        self.status_right_fn = status_right  # pinned to the bottom-right corner of the status row (the wake-word switch)
        self.mode_fn = mode  # "auto" | "plan", the chip in the composer's bottom-left border; None hides it
        self.folder_fn: Callable[[], str] = lambda: ""  # the folder the chat works in, beside the title and the mode chip
        self.scouts_fn: Callable[[], list[dict]] = lambda: []  # the scouts (GET /projects), cached by the chat; see scout_fragments
        self.buddy = buddy
        self.entries: list[_Entry] = []
        self.focused = True  # whether the terminal window has focus, from its focus reports (see _track_focus)
        self.focus_reported = False  # a report has arrived: without one, `focused` is only a guess
        self.busy = False
        self.busy_label = ""
        # The reply is over but its turn waits on background jobs (see hold_reply): busy stays set
        # (no model switch mid-turn), the job count shows on the held reply's footer (`4.1s · done
        # 12:38 PM · 1 background job still running`, as in Claude Code), and Enter goes straight in.
        self.holding = False
        self.background = ""
        self._held: tuple[_ReplyEntry, str] | None = None  # the held reply and the clock time it finished
        # Messages sent into the running turn (Ctrl-X) that the model has not taken in yet: shown over
        # the input box until it does, then in the transcript where it took them (as in Claude Code).
        self.sent: list[str] = []
        self.scroll_top: int | None = None  # first visible transcript line; None = follow the bottom
        self._view = (0, 0, 0)  # (top line, window height, line count) as of the last render
        self._visible_rows = 0
        # /find: the search on now (None = closed), the match it is on as (entry, nth in it), so that it
        # stays the same one while text arrives or the window is resized, and the window row that match is
        # held at (None once the reader scrolls away). See find and _find_top.
        self._find: re.Pattern | None = None
        self._find_text = ""  # the last search, open or not: a bare /find repeats it
        self._find_at: tuple[_Entry, int] | None = None
        self._find_row: int | None = None
        self._find_count = (0, 0)  # (which, of how many) as of the last render
        # Mouse selection over the transcript: [(line, col) pressed, (line, col) now] in transcript
        # coordinates, copied when the button comes up. While it is held the screen has the mouse
        # (see _grab), so a release over the input box or the status row still ends it there. The
        # highlight stays after release, as Claude Code's does, until Ctrl-C copies it again and
        # drops it, or the next press starts over.
        self._sel: list[tuple[int, int]] | None = None
        self._sel_dragged = False
        self._sel_held = False  # the left button went down in the transcript and has not come up
        self._sel_edge = (0, 0)  # (direction, column) while a held drag sits above (-1) or below (1) the transcript
        self._sel_copied = ""
        self._last_click: tuple[float, int] = (0.0, -1)  # (when, line) of the last plain click: a second soon after on that line selects it
        self._notice: tuple[str, float] = ("", 0.0)  # a short status-row message and when it expires
        self._quit_armed = 0.0  # when an idle Ctrl-C on an empty box last happened; a second within QUIT_WINDOW quits
        # Messages sent while a reply runs, oldest first: shown in a dim strip over the input box until
        # their turn starts (or Ctrl-X sends them into the running one). See queue / unqueue.
        self.turns = None  # vision.turnqueue.TurnQueue, set by the chat (cli.py)
        self.can_steer_fn: Callable[[], bool] = lambda: False  # can Ctrl-X send into the running reply?
        self._qsel: int | None = None  # the strip row ↑ picked (index among the shown messages)
        self._qedit: dict | None = None  # the message pulled into the box to edit: {"item", "index"}
        self.on_submit: Callable[[str], None] = lambda text: None
        # Enter on an empty box (push-to-talk in /talk: starts and stops recording); True = consumed
        self.on_empty_enter: Callable[[], bool] = lambda: False
        # Ctrl-X mid-reply: send the message into the running turn now rather than queue it behind
        # it ("" = send the queued ones now). Without a reply running it is a plain send.
        self.on_steer: Callable[..., None] = lambda text, queued_id=None: self.on_submit(text) if text else None
        self.on_cancel: Callable[[], None] = lambda: None
        self.on_toggle_mode: Callable[[], None] = lambda: None  # Shift-Tab: auto ⇄ plan
        # Esc / Ctrl-C while nothing is being replied (e.g. to leave a voice conversation); True = consumed
        self.on_interrupt: Callable[[], bool] = lambda: False
        # Ctrl-D on an empty box: True = the chat is handling the exit itself (the memory review first)
        self.on_quit: Callable[[], bool] = lambda: False
        self.placeholder = PLACEHOLDER
        # Shell mode, Claude Code's `!`: typed on an empty box it turns the box into a shell prompt; Enter
        # runs the line through on_shell (cli.py) instead of sending it. Esc, or Backspace on an empty box, leaves.
        self.shell_mode = False
        self.on_shell: Callable[[str], None] = lambda command: None
        # Keep the transcript at a human pace.  Some providers genuinely stream tokens while
        # others (notably Codex exec) send a completed message in one lump; treating both as a
        # fast dump makes the second one feel like a pasted answer rather than Vision talking.
        # 42 cps is roughly conversational speech once spaces and punctuation are included.
        self.reveal_cps = 42  # spoken replies only; typed replies reveal as they arrive (see _pace)
        self.catch_up = 2.5  # target drain time for a burst, subject to the cap below
        self.max_reveal_cps = 72  # never race ahead of the voice just because a reply arrived whole
        self._revealing: _ReplyEntry | None = None
        self._picker = None  # dict(title, options, current, idx, cb)
        self._form: QuestionForm | None = None  # AskUserQuestion overlay; answers go to _form_cb
        self._form_cb: Callable[[dict[str, str] | None], None] = lambda a: None
        self._lock = threading.Lock()
        self._last_stream_render = 0.0
        # Slash menu: pops up while the input starts with "/", filters as you type. Set `commands`.
        self.commands: list[SlashCommand] = []
        # Terminal tab: `Vision - <conversation title>` with a spinning mark in front while a reply is
        # in progress (see _sync_title). Set `title_fn` to the conversation's current title ("" = none).
        self.title_fn: Callable[[], str] | None = None
        self.session_name = ""  # the same title, cut to fit, pinned over the transcript (see _title_text)
        self._title = ""
        self._menu_idx = 0
        self._menu_moved = False  # cursor moved by hand → Enter picks the row even for arguments
        self._menu_dismissed: str | None = None  # Esc hides the menu until the text changes
        self._menu_cache: tuple[str, list[MenuRow]] = ("", [])
        self._menu_choices: dict = {}  # the argument list of the command the menu is on (see slash_menu_rows)

        # No fixed height: with min/max only, prompt_toolkit sizes the box from the *wrapped*
        # text, so long lines grow it just like Ctrl-J newlines do (dont_extend keeps it snug).
        self.area = TextArea(
            multiline=True, wrap_lines=True, history=ConversationHistory(),
            prompt=lambda: [("class:shell.prompt", " " + SHELL_MARK)] if self.shell_mode else [("", " ")],
            height=Dimension(min=2, max=8), dont_extend_height=True, style="class:composer",
            input_processors=[Placeholder(self._ghost), WordWrap()],
        )
        form_open = Condition(lambda: self._form is not None)
        picker_open = Condition(lambda: self._picker is not None)
        menu_open = Condition(lambda: self._picker is None and self._form is None and bool(self._menu_rows()))
        overlay = picker_open | form_open
        kb = KeyBindings()

        @kb.add("enter", filter=~overlay & ~menu_open)
        def _send(event):
            if self.shell_mode:
                self._run_shell(self.area.text)
                return
            self._submit(self.area.text)

        @kb.add("c-j")
        def _newline(event):
            self.area.buffer.insert_text("\n")

        @kb.add(Keys.BracketedPaste)
        def _bracketed_paste(event):
            self.paste_text(event.data)

        @kb.add("c-x", filter=~overlay & ~menu_open)
        def _send_now(event):
            self._submit(self.area.text, now=True)

        # The queued strip: ↑ on an empty box picks a waiting message (the queue holds meanwhile).
        picking = Condition(lambda: self._qsel is not None)
        editing = Condition(lambda: self._qedit is not None)
        shell = Condition(lambda: self.shell_mode)
        empty_box = Condition(lambda: not self.area.text)

        @kb.add("!", filter=~overlay & ~shell & empty_box & ~picking & ~editing)
        def _shell_on(event):
            self.shell_mode = True

        @kb.add("backspace", filter=shell & empty_box & ~overlay)
        @kb.add("escape", eager=True, filter=shell & ~overlay)
        def _shell_off(event):
            self.shell_mode = False
            self.area.text = ""
        can_pick = Condition(lambda: self._qsel is None and self._qedit is None and not self.area.text and bool(self.queued))

        @kb.add("up", filter=~overlay & ~menu_open & can_pick)
        def _pick_queued(event):
            self._queue_pick()

        @kb.add("up", filter=picking)
        def _queued_up(event):
            self._queue_move(-1)

        @kb.add("down", filter=picking)
        def _queued_down(event):
            self._queue_move(1)

        @kb.add("enter", filter=picking)
        def _queued_edit(event):
            self._queue_edit()

        @kb.add("delete", filter=picking)
        @kb.add("backspace", filter=picking)
        def _queued_remove(event):
            self._queue_remove()

        @kb.add("c-x", filter=picking)
        def _queued_now(event):
            self._queue_send_now()

        @kb.add("escape", eager=True, filter=picking)
        def _queued_leave(event):
            self._queue_done()

        @kb.add("escape", eager=True, filter=editing & ~overlay & ~menu_open)
        def _queued_keep(event):
            self._queue_edit_finish(None)

        @kb.add("escape", eager=True, filter=~overlay & ~menu_open & ~picking & ~editing & ~shell)
        def _esc(event):
            if self.busy:
                self._cancel()
            else:
                self.on_interrupt()

        @kb.add("s-tab", filter=~overlay)
        def _toggle_mode(event):
            self.on_toggle_mode()

        @kb.add("c-o", filter=~overlay & ~menu_open)
        def _fold(event):
            self.toggle_tools()

        @kb.add("c-v", filter=~overlay)
        def _paste(event):
            self.paste()

        # slash-menu keys
        @kb.add("up", filter=menu_open)
        @kb.add("c-p", filter=menu_open)
        def _menu_up(event):
            self._menu_idx = (self._menu_idx - 1) % len(self._menu_rows())
            self._menu_moved = True

        @kb.add("down", filter=menu_open)
        @kb.add("c-n", filter=menu_open)
        def _menu_down(event):
            self._menu_idx = (self._menu_idx + 1) % len(self._menu_rows())
            self._menu_moved = True

        @kb.add("tab", filter=menu_open)
        def _menu_fill(event):
            row = self._menu_rows()[self._menu_idx]
            cmd = self._command_named(row.text[1:])
            self._set_text(row.text + (" " if not row.is_arg and cmd and (cmd.args or cmd.typed_args) else ""))

        @kb.add("enter", filter=menu_open)
        def _menu_choose(event):
            rows = self._menu_rows()
            row = rows[self._menu_idx]
            text = self.area.text
            _, _, arg = text[1:].partition(" ")
            if row.is_arg and not arg and not self._menu_moved:
                self._submit(text)  # bare "/model " → the command itself (its picker), not the first choice
            else:
                self._submit(row.text)

        @kb.add("escape", filter=menu_open, eager=True)
        def _menu_close(event):
            self._menu_dismissed = self.area.text

        @kb.add("c-c", filter=~overlay)
        def _ctrl_c(event):
            if self._sel_range():
                # A highlighted selection takes the key (like Claude Code): copy it, drop the highlight,
                # and leave the busy/quit logic alone, so it neither cancels a reply nor arms the exit.
                self._sel_copied = ""  # already copied on release: copy again so the notice shows
                self._copy_selection()
                self._sel = None
                self.app.invalidate()
                return
            if self.busy:
                self._cancel()
            elif self.on_interrupt():
                pass
            elif self.area.text:
                self.area.text = ""
            elif time.monotonic() - self._quit_armed < QUIT_WINDOW:
                event.app.exit(result=("quit",))
            else:
                # Like Claude Code / Grok: one stray Ctrl-C only warns, the second one leaves.
                self._quit_armed = time.monotonic()
                self.notice("Press Ctrl-C again to exit", QUIT_WINDOW)

        @kb.add("c-d")
        def _eof(event):
            if not self.area.text and not self.on_quit():
                event.app.exit(result=("quit",))

        @kb.add("pageup")
        def _pgup(event):
            self.scroll_by(-self._page())

        @kb.add("pagedown")
        def _pgdn(event):
            self.scroll_by(self._page())

        @kb.add("s-up")
        def _line_up(event):
            self.scroll_by(-1)

        @kb.add("s-down")
        def _line_down(event):
            self.scroll_by(1)

        @kb.add("c-home")
        @kb.add("escape", "home")
        def _top(event):
            self._find_row = None
            self.scroll_top = 0

        @kb.add("c-end")
        @kb.add("escape", "end")
        def _bottom(event):
            self._follow()

        # /find's keys. Esc closes the search before it means anything else (a second one then cancels the
        # reply); ↑/↓ are its own only on an empty box, so a message being typed keeps its cursor keys.
        finding = Condition(lambda: self._find is not None) & ~overlay & ~menu_open & ~shell & ~picking

        @kb.add("up", filter=finding & empty_box)
        @kb.add("c-p", filter=finding)
        def _find_previous(event):
            self.find_step(-1)

        @kb.add("down", filter=finding & empty_box)
        @kb.add("c-n", filter=finding)
        def _find_next(event):
            self.find_step(1)

        @kb.add("escape", eager=True, filter=finding)
        def _find_esc(event):
            self.find_close()

        # picker keys
        @kb.add("up", filter=picker_open)
        @kb.add("k", filter=picker_open)
        def _pk_up(event):
            p = self._picker
            n = len(self._picker_rows())
            if n:
                p["idx"] = (p["idx"] - 1) % n

        @kb.add("down", filter=picker_open)
        @kb.add("j", filter=picker_open)
        def _pk_down(event):
            p = self._picker
            n = len(self._picker_rows())
            if n:
                p["idx"] = (p["idx"] + 1) % n

        def _pk_switch(step: int):
            p = self._picker
            if len(p["tabs"]) < 2:
                return
            p["tab"] = (p["tab"] + step) % len(p["tabs"])
            t, i = _locate(p["tabs"], p["current"])
            p["idx"] = i if t == p["tab"] else 0

        @kb.add("left", filter=picker_open)
        @kb.add("h", filter=picker_open)
        @kb.add("s-tab", filter=picker_open)
        def _pk_left(event):
            _pk_switch(-1)

        @kb.add("right", filter=picker_open)
        @kb.add("l", filter=picker_open)
        @kb.add("tab", filter=picker_open)
        def _pk_right(event):
            _pk_switch(1)

        @kb.add("enter", filter=picker_open)
        def _pk_ok(event):
            rows = self._picker_rows()
            if not rows:
                return
            p, self._picker = self._picker, None
            p["cb"](rows[p["idx"]][0])

        @kb.add("escape", filter=picker_open, eager=True)
        @kb.add("c-c", filter=picker_open)
        @kb.add("q", filter=picker_open)
        def _pk_cancel(event):
            self._picker = None

        for n in range(1, 10):
            def _num(event, n=n):
                p = self._picker
                rows = self._picker_rows()
                if p and n <= len(rows):
                    self._picker = None
                    p["cb"](rows[n - 1][0])
            kb.add(str(n), filter=picker_open)(_num)

        # question-form keys (letters still reach the input box: that is the "type your own" path)
        box_empty = Condition(lambda: not self.area.text)

        @kb.add("up", filter=form_open)
        def _fm_up(event):
            self._form.up()

        @kb.add("down", filter=form_open)
        def _fm_down(event):
            self._form.down()

        @kb.add("left", filter=form_open & box_empty)
        @kb.add("s-tab", filter=form_open)
        def _fm_prev(event):
            self._form.goto(-1)

        @kb.add("right", filter=form_open & box_empty)
        @kb.add("tab", filter=form_open)
        def _fm_next(event):
            self._form.goto(1)

        @kb.add(" ", filter=form_open & box_empty)
        def _fm_space(event):
            if self._form.multi:
                self._form.toggle()
            else:
                self.area.buffer.insert_text(" ")

        @kb.add("enter", filter=form_open)
        def _fm_ok(event):
            if self._form.enter(self.area.text):
                self._finish_form()
            self.area.text = ""

        @kb.add("escape", filter=form_open, eager=True)
        def _fm_cancel(event):
            self._finish_form(cancel=True)

        @kb.add("c-c", filter=form_open)
        def _fm_interrupt(event):
            # Esc only dismisses the question; Ctrl-C stops the reply that asked it too, so the
            # model doesn't carry on from a "dismissed" answer.
            if self.busy:
                self._cancel()
            self._finish_form(cancel=True)

        for n in range(1, 10):
            def _fnum(event, n=n):
                f = self._form
                if f and n <= len(f.options):
                    f.toggle(n - 1)
                    if not f.multi and f.confirm():
                        self._finish_form()
            kb.add(str(n), filter=form_open & box_empty)(_fnum)

        self.area.buffer.on_text_changed += self._on_text_changed
        menu_win = ConditionalContainer(
            Window(FormattedTextControl(self._menu_text, focusable=False), height=lambda: min(MENU_ROWS, len(self._menu_rows())) or 1),
            filter=menu_open,
        )
        queued_win = ConditionalContainer(
            Window(FormattedTextControl(self._queued_text, focusable=False), height=lambda: len(self._queued_lines()) or 1),
            filter=Condition(lambda: bool(self.queued) or bool(self.sent) or self._qedit is not None),
        )
        self.transcript = Window(
            _TranscriptControl(self.scroll_by, self._mouse, text=self._transcript_text, get_cursor_position=self._cursor, show_cursor=False, focusable=False),
            wrap_lines=False, always_hide_cursor=True,  # rich already wrapped at the width; one line = one row keeps the scroll maths exact
        )
        # Scrolled up: a "↓ Jump to bottom" pill floats over the transcript's last row, as in
        # Claude Code. A click (or Ctrl-End) goes back to following the bottom.
        jump_win = ConditionalContainer(
            Window(FormattedTextControl(self._jump_text, focusable=False), height=1, dont_extend_width=True),
            filter=Condition(lambda: self.scroll_top is not None
                             and (self._find_row is None or sum(self._view[:2]) < self._view[2])),  # a match held at the very bottom
        )
        transcript = FloatContainer(self.transcript, floats=[Float(jump_win, bottom=0)])
        # The conversation's title and folder pinned over the transcript, once it has a title.
        title_win = ConditionalContainer(Window(FormattedTextControl(self._title_text, focusable=False), height=2),
                                         filter=Condition(lambda: bool(self.session_name)))
        frame = CornerFrame(self.area, self.corner_fn or (lambda: ""), left=self._chips)
        frame = HSplit([frame], style=lambda: "class:shell" if self.shell_mode else "")  # shell mode: a pink border
        status_win = Window(FormattedTextControl(self._status_text), height=1)
        # content-width window at the far right (the wake switch); the main status
        # row takes whatever is left
        right_win = Window(FormattedTextControl(self._status_right_text, focusable=False), height=1, dont_extend_width=True)
        status_win = VSplit([status_win, right_win])
        picker_win = ConditionalContainer(
            _card(
                Window(FormattedTextControl(self._picker_text), height=lambda: _picker_height(self._picker["tabs"], framed=True) if self._picker else 1,
                       style="class:card.fill"),
                lambda: self._picker["title"] if self._picker else "",
            ),
            filter=picker_open,
        )
        form_win = ConditionalContainer(
            _card(Window(FormattedTextControl(self._form_text), height=lambda: self._form.height() if self._form else 1, style="class:card.fill"),
                  "Vision asks", "ask"),
            filter=form_open,
        )
        composer = frame
        if self.buddy:
            # The buddy owns a 16-column gutter on the bottom-left, beside the composer (the transcript
            # above runs the full width). It stays bottom-aligned while the input grows; narrow
            # terminals fold it into the status row instead (see _status_text).
            buddy_win = Window(
                FormattedTextControl(lambda: self.buddy.render(self.busy), focusable=False),
                width=Dimension.exact(BUDDY_WIDTH), height=Dimension.exact(BUDDY_HEIGHT), dont_extend_width=True,
            )
            filler = Window(height=Dimension(preferred=0))
            wide = Condition(lambda: self._width() >= BUDDY_MIN_COLUMNS)
            buddy_gutter = ConditionalContainer(HSplit([filler, buddy_win]), filter=wide)
            composer = VSplit([buddy_gutter, frame])
            self.area.buffer.on_text_changed += lambda _buf: self.buddy.touch()
        bottom = HSplit([composer, status_win])  # the status row runs the full width, under the buddy too
        body = HSplit([title_win, transcript, picker_win, form_win, menu_win, queued_win, bottom])
        self.app = _snappy(Application(
            layout=Layout(body, focused_element=self.area),
            # Mouse on: the wheel scrolls the transcript and a click on a tool row expands its
            # result. The terminal's own drag-to-select then needs Shift held (VTE/Ptyxis convention).
            key_bindings=kb, style=PT_STYLE, full_screen=True, mouse_support=True,
            refresh_interval=0.10, min_redraw_interval=1 / 60,
            max_render_postpone_time=0, **_output_kw(),
        ))
        _grab_mouse(self.app, self._grab)
        self.app._handle_exception = self._loop_error

    def _loop_error(self, loop, context: dict) -> None:
        """An exception escaped a key binding or redraw. prompt_toolkit's own handler drops out of the
        screen to print it and waits for Enter while the reply carries on behind it; log it instead
        and keep the screen up."""
        import traceback

        from vision.config import STATE_DIR

        exc = context.get("exception")
        text = "".join(traceback.format_exception(exc)) if exc else str(context.get("message", context))
        path = STATE_DIR / "errors.log"
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"--- {datetime.now().isoformat(timespec='seconds')}\n{text}\n")
        except OSError:
            pass
        name = type(exc).__name__ if exc else "error"
        self.notice(f"Vision hit a {name}; details in {short_path(str(path))}", 8)

    # -- geometry helpers
    def _width(self) -> int:
        try:
            return self.app.output.get_size().columns
        except Exception:
            return 100

    def _transcript_height(self) -> int:
        try:
            return max(3, self.app.output.get_size().rows - 8)
        except Exception:
            return 20

    def _page(self) -> int:
        return max(1, self._view[1] - 2)

    # -- scrolling
    def scroll_by(self, lines: int) -> None:
        """Move the transcript view by `lines` (negative = up). Reaching the bottom resumes following."""
        top, _, _ = self._view
        self._find_row = None
        self.scroll_top = max(0, top + lines)  # clamped to the bottom (→ follow) at the next render
        self.app.invalidate()

    def _jump_text(self):
        def click(mouse_event):
            if mouse_event.event_type != MouseEventType.MOUSE_UP:
                return NotImplemented
            self._follow()
            self.app.invalidate()

        top, h, n = self._view
        below = max(0, n - top - h)
        return [("class:jump", f" ↓ Jump to bottom · {below} line{'' if below == 1 else 's'} below ", click)]

    def _follow(self, asked: bool = True) -> None:
        """Back to following the bottom. Not `asked` (something was added under the conversation): a match
        /find is holding in view stays where it is."""
        if asked:
            self._find_row = None
        if self._find_row is None:
            self.scroll_top = None

    # -- /find
    def find(self, text: str = "") -> None:
        """Mark every match of `text` (as typed, whatever its case) in the messages and replies, and go to
        the most recent. Without `text`, the last search again."""
        text = re.sub(r"\s*\n\s*", " ", text) or self._find_text
        if not text:
            self.notice("/find <words> looks for them in this conversation", 5)
            return
        self._find_text = text
        self._find = re.compile(re.escape(text), re.IGNORECASE)
        matches = self._find_matches()
        if not matches:
            self.find_close()
            self.notice(f"No matches for “{self._find_label()}”", 4)
            return
        self._notice = ("", 0.0)  # an earlier "No matches" would sit on the count
        self._find_go(matches, len(matches) - 1)

    def find_step(self, step: int) -> None:
        """The next (1) or previous (-1) match, round the ends."""
        matches = self._find_matches()
        if matches:
            self._find_go(matches, (self._find_index([m[:2] for m in matches]) + step) % len(matches))

    def find_close(self) -> None:
        """Esc: the marks go, the view stays."""
        self._find = self._find_at = self._find_row = None
        self.app.invalidate()

    def _find_label(self) -> str:
        return self._find_text if len(self._find_text) <= 24 else self._find_text[:23] + "…"

    def _find_matches(self) -> list[tuple[_Entry, int, int]]:
        """Every match, oldest first: (entry, nth in it, transcript line it starts on)."""
        w = self._width()
        out, line = [], 0
        with self._lock:
            entries = list(self.entries)
        for e in entries:
            out += [(e, k, line + pieces[0][0]) for k, pieces in enumerate(e.find(self._find, w))]
            line += len(e.lines(w))
        return out

    def _find_index(self, matches: list[tuple[_Entry, int]]) -> int:
        """Where the current match is in `matches`; when a re-render took it away, the one nearest before it
        in its entry, else the last."""
        e, k = self._find_at or (None, 0)
        return max((i for i, (other, n) in enumerate(matches) if other is e and n <= k), default=len(matches) - 1)

    def _find_go(self, matches: list[tuple[_Entry, int, int]], i: int) -> None:
        e, k, line = matches[i]
        top, h, _ = self._view
        self._find_at = (e, k)
        self._find_count = (i + 1, len(matches))
        self._find_row = line - top if top <= line < top + h - 1 else h // 2  # already in view: nothing moves
        self.app.invalidate()

    def _find_top(self, entries: list[_Entry], blocks: list[list], found: list[list], h: int, max_top: int) -> None:
        """Count the matches for the status row and, while the current one is held, set scroll_top so it
        keeps its row whatever grows, folds or rewraps around it."""
        n = sum(len(f) for f in found)
        e, k = self._find_at or (None, 0)
        at = next((j for j, other in enumerate(entries) if other is e), None)
        before = sum(len(f) for f in found[:at]) if at is not None else n
        here = min(k + 1, len(found[at])) if at is not None else 0
        self._find_count = (min(n, before + here) or min(1, n), n)
        if self._find_row is None:
            return
        if at is None:  # its entry is gone (another conversation was opened): nothing to hold on to
            self._follow()
        elif k < len(found[at]):
            line = sum(len(b) for b in blocks[:at]) + found[at][k][0][0]
            # Never the last row while there is more below: the jump pill sits there.
            self.scroll_top = max(0, min(line - min(self._find_row, max(0, h - 2)), max_top))
            self._find_row = line - self.scroll_top
        elif self.scroll_top is not None:
            self.scroll_top = min(self.scroll_top, max_top)

    # -- rendering
    def _transcript_text(self):
        """Only the visible slice of the transcript: prompt_toolkit lays out every line it is
        given on every frame, so feeding it the whole history made frames slower as the chat
        grew (65 ms at ten messages). We do the scrolling arithmetic ourselves instead."""
        w = self._width()
        with self._lock:
            entries = list(self.entries)
            blocks = [e.lines(w) for e in entries]
        n = sum(len(b) for b in blocks)
        info = self.transcript.render_info
        h = info.window_height if info else self._transcript_height()
        max_top = max(0, n - h)
        pattern = self._find
        found = [e.find(pattern, w) for e in entries] if pattern else []
        if pattern:
            self._find_top(entries, blocks, found, h, max_top)
        if self.scroll_top is not None and self.scroll_top >= max_top and self._find_row is None:
            self.scroll_top = None
        top = max_top if self.scroll_top is None else min(self.scroll_top, max_top)
        frags: list = []
        rows = 0
        i = 0  # transcript line number at the start of the current block
        sel = self._sel_range()
        for j, b in enumerate(blocks):
            if i + len(b) > top and rows < h:
                marks: dict[int, list] = {}
                for k, pieces in enumerate(found[j] if found else ()):
                    style = FIND_HERE_STYLE if self._find_at == (entries[j], k) else FIND_STYLE
                    for r, a, z in pieces:
                        marks.setdefault(i + r, []).append((a, z, style))
                for row in b[max(0, top - i): max(0, top - i) + h - rows]:
                    if top + rows in marks:
                        row = _mark_row(row, marks[top + rows])
                    if rows:
                        frags.append(("", "\n"))
                    span = _sel_cols(sel, top + rows) if sel else None
                    frags.extend(_slice_row(row, *span, SEL_STYLE)[0] if span else row)
                    rows += 1
            i += len(b)
        self.transcript.vertical_scroll = 0
        self._view = (top, h, n)
        self._visible_rows = rows
        return frags

    def _cursor(self):
        return Point(x=0, y=max(0, self._visible_rows - 1))

    # -- mouse selection → clipboard
    def _sel_range(self) -> tuple[tuple[int, int], tuple[int, int]] | None:
        """The selection as (first, last) inclusive (line, col) cells, whichever way it was dragged."""
        if not self._sel or not self._sel_dragged:
            return None
        a, b = self._sel
        return (a, b) if a <= b else (b, a)

    def _mouse(self, ev):
        """Left press starts a selection (dropping any earlier one), drag extends it, release
        copies it and leaves it highlighted. A press-and-release without a drag is a click: nothing
        is selected and the row's own handler gets it (returns NotImplemented)."""
        if ev.button != MouseButton.LEFT:
            return NotImplemented
        top, _h, _n = self._view
        here = (top + ev.position.y, ev.position.x)
        if ev.event_type == MouseEventType.MOUSE_DOWN:
            self._sel, self._sel_dragged, self._sel_copied = [here, here], False, ""
            self._sel_held = True
            self.app.invalidate()
            return None
        if ev.event_type == MouseEventType.MOUSE_MOVE and self._sel:
            if here != self._sel[1]:
                self._sel[1] = here
                self._sel_dragged = True
                self.app.invalidate()
            return None
        if ev.event_type == MouseEventType.MOUSE_UP:
            self._sel_held = False
            dragged = bool(self._sel and self._sel_dragged)
            if dragged:
                self._copy_selection()
            if not dragged:
                self._sel = None
                when, line = self._last_click
                if line == here[0] and time.monotonic() - when < DOUBLE_CLICK_S:
                    self._last_click = (0.0, -1)
                    self._select_line(here[0])
                    return None  # the second click of a double-click is not a click of its own
                self._last_click = (time.monotonic(), here[0])
            self.app.invalidate()
            return None if dragged else NotImplemented
        return NotImplemented

    def _grab(self, ev, handler):
        """Every mouse event on the screen comes through here first (see _grab_mouse). While the
        button is held from a press in the transcript, the drag owns the mouse wherever it goes: the
        event is moved into transcript coordinates, clamped to its edges (a drag past the top or
        bottom scrolls a line per move, as Claude Code's does), and the release ends the selection
        there. Otherwise the cell's own handler gets it."""
        if not self._sel_held:
            return handler(ev)
        kind = ev.event_type
        if kind in (MouseEventType.SCROLL_UP, MouseEventType.SCROLL_DOWN):
            return handler(ev)
        if kind == MouseEventType.MOUSE_DOWN or (kind == MouseEventType.MOUSE_MOVE and ev.button != MouseButton.LEFT):
            kind = MouseEventType.MOUSE_UP  # the release was lost (let go outside the terminal): end the drag here
        info = self.transcript.render_info
        x0, y0 = (getattr(info, "_x_offset", 0), getattr(info, "_y_offset", 0)) if info else (0, 0)
        _top, h, _n = self._view
        x, y = max(ev.position.x - x0, 0), ev.position.y - y0
        edge = (-1 if y < 0 else 1 if y >= h else 0) if kind == MouseEventType.MOUSE_MOVE else 0
        if edge and not self._sel_edge[0]:
            self.app.create_background_task(self._edge_scroll())
        self._sel_edge = (edge, x)
        y = min(max(y, 0), max(h - 1, 0))
        out = self._mouse(MouseEvent(position=Point(x=x, y=y), event_type=kind, button=MouseButton.LEFT, modifiers=ev.modifiers))
        if ev.event_type == MouseEventType.MOUSE_DOWN:
            return handler(ev)  # that press is a press of its own, wherever it landed
        return out

    async def _edge_scroll(self) -> None:
        """While a held drag sits past the transcript's top or bottom, scroll a line at a time and
        carry the selection's end along to the edge row, until the pointer comes back or lets go."""
        while self._sel_held and self._sel_edge[0] and self._sel:
            d, x = self._sel_edge
            self.scroll_by(d)
            top, h, n = self._view
            top = min(max(0, top + d), max(0, n - h))  # where scroll_by puts the view at the next render
            self._sel[1] = (top if d < 0 else top + h - 1, x)
            self._sel_dragged = True
            self.app.invalidate()
            await asyncio.sleep(EDGE_SCROLL_S)

    def _select_line(self, line: int) -> None:
        """A double-click: the whole row under the pointer, highlighted and copied like a drag over it."""
        self._sel, self._sel_dragged, self._sel_copied = [(line, 0), (line, (1 << 30) - 2)], True, ""
        if not self.selected_text().strip():
            self._sel = None  # a blank row: nothing to copy
        else:
            self._copy_selection()
        self.app.invalidate()

    def selected_text(self) -> str:
        """What the selection covers, one line per transcript row, without the transcript's margin
        (see dedent_rows): what you get is the reply's own text, as copying from Claude Code gives."""
        sel = self._sel_range()
        if not sel:
            return ""
        w = self._width()
        with self._lock:
            lines = [row for e in self.entries for row in e.lines(w)]
        rows = []
        for ln in range(sel[0][0], min(sel[1][0], len(lines) - 1) + 1):
            c0, c1 = _sel_cols(sel, ln)
            text = _slice_row(lines[ln], c0, c1)[1].rstrip()
            if c0 == 0 and text[:GUTTER] in GUTTER_MARKS:
                text = " " * GUTTER + text[GUTTER:]  # the `›` / `●` gutter is layout, not the message: dedent_rows drops it with the margin
            rows.append((c0, text))
        return dedent_rows(rows)

    def _copy_selection(self) -> None:
        text = self.selected_text()
        if not text or text == self._sel_copied:
            return
        self._sel_copied = text
        how = copy_to_clipboard(text, self.app.output)
        n = text.count("\n") + 1
        self.notice(f"copied {n} line{'s' if n != 1 else ''}" if how else "could not reach the clipboard (no wl-copy/xclip)")

    def paste(self) -> None:
        """Ctrl-V: a picture on the clipboard is saved and attached, as the line the brain opens it from
        (the one a photo from the phone travels as); text on it is typed in. The terminal's own paste
        (Ctrl-Shift-V) only ever carries text."""
        buf = self.area.buffer
        picture = clipboard_picture()
        if picture is None:
            text = clipboard_text()
            if text:
                self.paste_text(text)
            else:
                self.notice("nothing to paste (pictures and text need wl-paste, or xclip on X11)")
            return
        try:
            path = save_pasted_picture(*picture)
        except OSError as e:
            self.notice(f"could not save the picture: {e}")
            return
        self.attach_pictures([path])

    def paste_text(self, text: str) -> None:
        """Text pasted into the box (the terminal's own paste, or Ctrl-V): a paste that only names
        pictures attaches them, as Claude Code does with a dragged-in screenshot; anything else is typed in."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        paths = pasted_picture_paths(text)
        if paths:
            self.attach_pictures(paths)
        else:
            self.area.buffer.insert_text(text, fire_event=False)  # pasted, not typed: no completion run on it

    def attach_pictures(self, paths: list[str]) -> None:
        """`[Image #N]` at the cursor for each picture; Enter sends them as `[Attached image: path]` lines."""
        buf = self.area.buffer
        before = buf.document.text_before_cursor
        lead = "" if not before or before[-1].isspace() else " "
        buf.insert_text(lead + "".join(f"[Image #{image_number(p)}] " for p in paths), fire_event=False)
        self.notice("picture attached" if len(paths) == 1 else f"{len(paths)} pictures attached")

    def notice(self, msg: str, seconds: float = 2.5) -> None:
        """A short message on the status row (the row repaints on the refresh interval, so it fades by itself)."""
        self._notice = (msg, time.time() + seconds)
        self.app.invalidate()

    def _sync_title(self) -> None:
        """Keep the terminal's title current. Called on every repaint (the app redraws every
        refresh_interval), so the spinner turns while busy and a title Claude names after the fact
        shows up on its own; the escape sequence is only written when the text changes."""
        name = ""
        if self.title_fn:
            try:
                name = self.title_fn() or ""
            except Exception:
                name = ""
        title = f"Vision - {name}" if name else "Vision"
        short = name if len(name) <= SESSION_NAME_CHARS else name[: SESSION_NAME_CHARS - 1].rstrip() + "…"
        if short != self.session_name:
            self.session_name = short
            self.app.invalidate()
        if self.busy:
            title = f"{TITLE_SPINNER[int(time.time() * 4) % len(TITLE_SPINNER)]} {title}"
        if title != self._title:
            self._title = title
            try:
                self.app.output.set_title(title)
            except Exception:
                pass

    def _notice_active(self) -> bool:
        return bool(self._notice[0]) and time.time() < self._notice[1]

    def _title_text(self):
        """The pinned header: the conversation's title in bold and its folder dimmed, a hairline under them."""
        folder = self.folder_fn() or ""
        rule = "─" * max(0, self._width() - 2 * GUTTER)
        return FormattedText([("", " " * GUTTER), ("class:title", self.session_name), ("", "  "), ("class:title.folder", folder),
                              ("", "\n" + " " * GUTTER), ("class:title.rule", rule)])

    def _chips(self) -> list:
        """The composer's bottom-left chips: the mode (`⏵⏵ auto` amber, `⏸ plan` green) and the folder."""
        out = []
        if self.mode_fn:
            mode = self.mode_fn()
            out.append((f"class:mode.{mode}", MODE_BADGES.get(mode, mode)))
        folder = self.folder_fn() or ""
        if folder:
            out += [("class:frame.sep", " · ")] if out else []
            out.append(("class:frame.folder", folder))
        return out

    def _status_text(self):
        self._sync_title()
        if self._notice_active():
            # A notice takes the whole row: the usual status line is long enough that a message
            # appended to its end can land off-screen, and the point is that it gets seen.
            return FormattedText([("class:status", "  "), ("class:status.key", self._notice[0])])
        if self._find is not None:
            which, n = self._find_count
            keys = "Ctrl-P previous · Ctrl-N next" if self.area.text else "↑ previous · ↓ next"
            return FormattedText([("class:status", "  "), ("class:status.key", f"{which}/{n}"),
                                  ("class:status", f"  “{self._find_label()}”   {keys} · Esc closes")])
        parts = [("class:status", "  ")]
        narrow = self._width() < BUDDY_MIN_COLUMNS  # the buddy shares the row there: room for one scout
        if self.buddy and narrow:  # first, where the gutter would have held him
            parts.extend(self.buddy.render_inline(self.busy))
            parts.append(("class:status", "  "))
        try:
            scouts = scout_fragments(self.scouts_fn(), 1 if narrow else SCOUTS_SHOWN)
        except Exception:  # noqa: BLE001  (a status row must never break the screen)
            scouts = []
        if scouts:
            parts += [*scouts, ("class:status", "   ")]
        parts.append(("class:status", self.status_fn()))
        if self.busy and self.busy_label:  # thinking/tool progress lives in the transcript (see _ReplyEntry)
            spin = SPINNER[int(time.time() * 8) % len(SPINNER)]
            parts += [("class:status", "   "), ("class:status.spin", spin), ("class:status.key", f" {self.busy_label}")]
        return FormattedText(parts)

    def _status_right_text(self):
        """The right end of the status row: `wake on/off` (no key hints: the keys are in /help)."""
        if self._notice_active() or not self.status_right_fn:
            return FormattedText([])  # a notice owns the row (see _status_text)
        text = self.status_right_fn()
        return FormattedText([("class:status" if text.endswith("off") else "class:status.key", text), ("class:status", "  ")])

    # -- slash menu
    def _menu_rows(self) -> list[MenuRow]:
        text = self.area.text
        if not self.commands or text == self._menu_dismissed or self.shell_mode:
            return []
        if self._menu_cache[0] != text:
            if not text.startswith("/"):
                self._menu_choices.clear()  # the menu closed: the next `/session ` lists afresh
            self._menu_cache = (text, slash_menu_rows(self.commands, text, self._menu_choices))
        return self._menu_cache[1]

    @property
    def queued(self) -> list[str]:
        """The messages waiting behind the running reply, oldest first (the strip's rows)."""
        return [it.text for it in self.turns.shown()] if self.turns else []

    QUEUED_ROWS = 4  # strip rows shown at once; the rest fold into `+ 2 more` around the picked one

    def _queued_lines(self) -> list[tuple[str, str]]:
        items = self.queued
        width = max(20, self._width() - 16)
        sent = []
        for text in list(self.sent):
            one = " ".join(text.split())
            sent.append(("class:queued", f"  ↳ sent    {one[: width - 1] + '…' if len(one) > width else one}"))
        if not items and self._qedit is None:
            return [*sent, ("class:queued.hint", "            goes in at its next step")] if sent else []
        return sent + self._queue_rows(items)

    def _queue_rows(self, items: list[str]) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = [("class:queued", t) for t in items]
        if self._qedit is not None:
            at = min(self._qedit["index"], len(rows))
            rows.insert(at, ("class:queued.edit", "✎ in the box below"))
        width = max(20, self._width() - 16)
        sel = self._qsel
        first = 0 if sel is None else max(0, min(sel - self.QUEUED_ROWS + 1, len(rows) - self.QUEUED_ROWS))
        lines = []
        if first:
            lines.append(("class:queued.hint", f"            + {first} more"))
        for i, (style, text) in enumerate(rows[first:first + self.QUEUED_ROWS], start=first):
            one = " ".join(text.split())
            one = one[: width - 1] + "…" if len(one) > width else one
            mark = "›" if i == sel else "⏸"
            lines.append(("class:queued.sel" if i == sel else style, f"  {mark} queued  {one}"))
        if len(rows) > first + self.QUEUED_ROWS:
            lines.append(("class:queued.hint", f"            + {len(rows) - first - self.QUEUED_ROWS} more"))
        if self._qedit is not None:
            hint = "Enter puts it back · empty removes it · Esc keeps the original · queue held while you edit"
        elif sel is not None:
            hint = "↑↓ pick · Enter edit · Del remove" + (" · Ctrl-X send now" if self.can_steer_fn() else "") + " · Esc done · queue held"
        else:
            now = ("Ctrl-X sends the top one into the reply now" if len(items) > 1 else "Ctrl-X sends it into the reply now") if self.can_steer_fn() else "goes when this reply ends"
            hint = f"{now} · ↑ to edit"
        lines.append(("class:queued.hint", f"            {hint}"))
        return lines

    def _queued_text(self):
        lines = self._queued_lines()
        return FormattedText([(style, line + ("\n" if i < len(lines) - 1 else "")) for i, (style, line) in enumerate(lines)])

    # -- picking and editing queued messages (the queue is held meanwhile, see vision.turnqueue)
    def _queue_pick(self) -> None:
        """↑ on an empty box: into the strip, on the newest message."""
        if self.turns and self.queued:
            self.turns.hold()
            self._qsel = len(self.queued) - 1
            self.app.invalidate()

    def _queue_move(self, step: int) -> None:
        n = len(self.queued)
        if self._qsel is None or not n:
            return self._queue_done()
        sel = self._qsel + step
        if sel >= n:
            return self._queue_done()  # ↓ past the last one: back to the box
        self._qsel = max(0, sel)
        self.app.invalidate()

    def _queue_done(self) -> None:
        """Out of the strip: the queue carries on."""
        self._qsel = None
        if self._qedit is None and self.turns:
            self.turns.release()
        self.app.invalidate()

    def _queue_selected(self):
        shown = self.turns.shown() if self.turns else []
        return shown[self._qsel] if self._qsel is not None and 0 <= self._qsel < len(shown) else None

    def _queue_remove(self) -> None:
        item = self._queue_selected()
        if item is not None and self.turns.take(item.id) is not None:
            self.notice("removed from the queue", 2)
        if not self.queued:
            return self._queue_done()
        self._qsel = min(self._qsel or 0, len(self.queued) - 1)
        self.app.invalidate()

    def _queue_edit(self) -> None:
        """Enter on a picked message: into the box to edit; the queue stays held until it goes back."""
        item = self._queue_selected()
        index = self._qsel or 0
        if item is None or self.turns.take(item.id) is None:
            self.notice("that one has already gone", 2)
            return self._queue_done()
        self._qedit = {"item": item, "index": index}
        self._qsel = None
        self.area.buffer.set_document(Document(item.text, len(item.text)), bypass_readonly=True)
        self.app.invalidate()

    def _queue_send_now(self) -> None:
        item = self._queue_selected()
        if item is None:
            return self._queue_done()
        # Keep the queue held until the chat has taken and journalled this message. Releasing
        # first lets the turn worker pop it as a new turn before Send now can steer it.
        try:
            self.on_steer(item.text, queued_id=item.id)
        finally:
            self._queue_done()

    def _queue_edit_finish(self, text: str | None) -> None:
        """Enter (the new text; empty drops it) or Esc (None: the original) while editing a queued message."""
        edit, self._qedit = self._qedit, None
        if edit is None:
            return
        item = edit["item"]
        if text is None or text.strip():
            if text is not None:
                item.text = expand_images(text.strip())
            self.turns.insert(edit["index"], item)
        else:
            self.notice("removed from the queue", 2)
        self.area.buffer.reset()
        self.turns.release()
        self.app.invalidate()

    def _menu_text(self):
        rows = self._menu_rows()
        self._menu_idx = min(self._menu_idx, max(0, len(rows) - 1))
        return FormattedText(_menu_lines(rows, self._menu_idx))

    def _command_named(self, spec: str) -> SlashCommand | None:
        name = spec.split(" ", 1)[0].lower()
        return next((c for c in self.commands if c.name == name or name in c.aliases), None)

    def _on_text_changed(self, _buf) -> None:
        if self._qsel is not None and self.area.text:
            self._queue_done()  # typing: back to the box, the queue carries on
        if self._form:
            self._form.typing(self.area.text)
        self._menu_idx = 0
        self._menu_moved = False
        if self._menu_dismissed is not None and self.area.text != self._menu_dismissed:
            self._menu_dismissed = None

    def _set_text(self, text: str) -> None:
        self.area.buffer.document = Document(text, len(text))

    def _ghost(self) -> str:
        """What sits grey in the empty box: the placeholder (not while a form or picker has the box, nor in
        shell mode)."""
        if self.shell_mode or self._form is not None or self._picker is not None or self._qsel is not None:
            return ""
        return self.placeholder

    def _run_shell(self, text: str) -> None:
        """Enter in shell mode: the line goes to on_shell to run, and the box is a message box again."""
        command = text.strip()
        if not command:
            return
        self.area.buffer.reset()
        self.shell_mode = False
        self.find_close()
        self.on_shell(command)

    def _submit(self, text: str, now: bool = False) -> None:
        """Send the input (a message, or a /command which is allowed even mid-reply).

        A live reply has its own entry in ``_revealing``.  Messages submitted while that entry is
        active are follow-ups; the chat driver serialises them behind the current turn, unless
        ``now`` (Ctrl-X) sends them into it.  ``busy`` is also used for operations which cannot
        accept a message (model switches, usage lookups and voice warm-up), so those retain the old guard.
        """
        if self._qedit is not None and not text.lstrip().startswith("/"):
            if now and text.strip():  # Ctrl-X on an edited message: into the running reply now
                edit, self._qedit = self._qedit, None
                self.area.buffer.reset()
                self.turns.release()
                self.on_steer(expand_images(text.strip()))
                return
            self._queue_edit_finish(text)  # Enter: back in its place (empty: removed)
            return
        steer = now and self._revealing is not None and not text.lstrip().startswith("/")
        if steer and not text.strip():
            self.on_steer("")  # an empty box: the oldest queued message goes in now
            return
        if not text.strip():
            if not text:
                self.on_empty_enter()
            return
        if self.busy and self._revealing is None and not text.lstrip().startswith("/"):
            self.busy_label = "still replying… (Esc cancels)"
            return
        self._set_text(text)
        # History navigation is for conversation messages.  Slash commands are UI
        # actions, and keeping them here makes Up/Down fall into the command menu
        # instead of continuing through the message history.
        if not text.lstrip().startswith("/"):
            self.area.buffer.append_to_history()
        self.area.buffer.reset()  # reload working lines so Up sees this turn, not a stale snapshot
        if not re.match(r"\s*/find\b", text, re.IGNORECASE):
            self.find_close()  # done looking: the transcript follows the message (or the command's answer)
        (self.on_steer if steer else self.on_submit)(expand_images(text))

    def _picker_rows(self):
        p = self._picker
        return p["tabs"][p["tab"]][1] if p else []

    def _picker_text(self):
        p = self._picker
        if not p:
            return ""
        return FormattedText(_picker_lines(p["title"], p["tabs"], p["tab"], p["idx"], p["current"], framed=True))

    def _form_text(self):
        f = self._form
        return FormattedText(f.lines(framed=True, typed=self.area.text)) if f else ""

    def _finish_form(self, cancel: bool = False) -> None:
        f, self._form = self._form, None
        cb, self._form_cb = self._form_cb, lambda a: None
        self._follow()  # what the answer leads to (the plan being carried out) should be in view
        if f is not None:
            cb(None if cancel else f.answers())
        self.app.invalidate()

    def set_history(self, turns: list[str]) -> None:
        """Replace Up/Down history with this conversation's user messages (oldest first)."""
        hist = self.area.buffer.history
        if isinstance(hist, ConversationHistory):
            hist.replace(turns)
        self.area.buffer.reset()
        self.app.invalidate()

    def remember_user(self, text: str) -> None:
        """Record a user turn for Up/Down (spoken messages never go through the input box)."""
        text = (text or "").strip()
        if not text or text.lstrip().startswith("/"):
            return

        def apply() -> None:
            buf = self.area.buffer
            strings = buf.history.get_strings()
            if strings and strings[-1] == text:
                return
            buf.history.append_string(text)
            if not buf.text.strip():
                buf.reset()
            self.app.invalidate()

        loop = self.app.loop
        if loop is not None:
            loop.call_soon_threadsafe(apply)
        else:
            apply()

    # -- public API (thread-safe)
    def add(self, renderable, gap_before: bool = False) -> _Entry:
        e = _Entry(renderable, gap_before)
        with self._lock:
            self.entries.append(e)
        self._follow(asked=False)
        self.app.invalidate()
        return e

    def update_entry(self, e: _Entry, renderable) -> None:
        """Redraw an entry with new content in place (the live transcript of what is being said)."""
        e.renderable = renderable
        e.invalidate()
        self._follow(asked=False)
        self.app.invalidate()

    def remove_entry(self, e: _Entry) -> None:
        with self._lock:
            if e in self.entries:
                self.entries.remove(e)
        self.app.invalidate()

    def last_reply(self) -> str:
        """The text of the latest reply that said anything (its markdown as the brain sent it), for
        /copy. "" before the first reply."""
        with self._lock:
            e = next((x for x in reversed(self.entries) if isinstance(x, _ReplyEntry) and x.buf.strip()), None)
        return e.buf if e is not None else ""

    def toggle_tools(self) -> None:
        """Ctrl-O: unfold (or fold again) the tool calls and subagents of the latest reply that had
        any, as in Claude Code."""
        with self._lock:
            e = next((x for x in reversed(self.entries) if isinstance(x, _ReplyEntry) and x.marks), None)
        if e is not None:
            e.toggle_fold()

    def start_reply(self, markdown: bool = True) -> _ReplyEntry:
        e = _ReplyEntry(markdown)
        e.on_click = self.app.invalidate
        with self._lock:
            self.entries.append(e)
        self.busy = True
        self.busy_label = ""
        self._revealing = e
        if self.buddy:
            self.buddy.touch()
        self.app.invalidate()
        threading.Thread(target=self._pace, args=(e,), daemon=True).start()
        return e

    def add_past_reply(self, text: str, marks: list[tuple[int, object]], markdown: bool = True) -> _ReplyEntry:
        """Restore a finished reply with its tool and agent rows at their original text offsets."""
        e = _ReplyEntry(markdown)
        e.on_click = self.app.invalidate
        e.buf = text
        e.marks = sorted(((min(max(0, at), len(text)), item) for at, item in marks
                          if not (_is_tool(item) and item.name in TODO_TOOLS)), key=lambda m: m[0])
        e.tools = {item.id: item for _, item in e.marks if _is_tool(item)}
        e.agents = {item.id: item for _, item in e.marks if not _is_tool(item)}
        e.finished = e.done = True
        e.ended = time.monotonic()
        e.reveal_all()
        with self._lock:
            self.entries.append(e)
        self._follow(asked=False)
        self.app.invalidate()
        return e

    def split_reply(self, e: _ReplyEntry, *renderables, same_turn: bool = False) -> _ReplyEntry:
        """Close reply `e`, put `renderables` under it and open a fresh reply for what follows: a
        question's answer is a transcript block of its own (as in Claude Code), not a line inside
        the reply. A reply that had not said anything yet is dropped rather than left behind as a
        stray empty block. Subagents and tool calls still at work (a workflow's, a background
        Agent's) go with the fresh reply: left in `e`, their rows would fold away with it the moment
        it closes. `same_turn` (a steered message): the fresh reply keeps `e`'s timer and live line
        (`1 background job still running…`), since the turn goes on rather than starting over."""
        running = e.take_running()
        with self._lock:
            dropped = not e.buf.strip() and not e.agents and not e.tools and e in self.entries
            if dropped:
                self.entries.remove(e)
        self.end_reply(e)
        for i, r in enumerate(renderables):
            self.add(r, gap_before=dropped and i == 0)  # a finished reply already ends in a blank line
        fresh = self.start_reply(markdown=e.markdown)
        if same_turn:
            fresh.started = e.started
            fresh.status = e.status or WORKING
        for run in running:
            fresh.place(run)
        return fresh

    def update_reply(self, e: _ReplyEntry, delta: str = "", status: str | None = None, agent=None, tool=None, force: bool = False) -> None:
        if delta and not e.buf:
            delta = delta.lstrip()  # the "\n\n" the brain puts between text blocks means nothing at the top of a fresh reply
        if delta:
            e.buf += delta  # revealed by the pacer thread, not here
            e.status = ""
            if self.buddy:
                self.buddy.working()
        if agent is not None or tool is not None:
            e.place(agent if agent is not None else tool)
            e.invalidate()
            self.app.invalidate()
        if status is not None:
            e.status = status
            if self.buddy:
                if status.startswith("using "):
                    self.buddy.using(status[len("using "):].rstrip("…"))
                else:
                    self.buddy.working()
            e.invalidate()
            # deliberately no scroll reset: a reader who scrolled up mid-reply keeps their place
            self.app.invalidate()

    def _pace(self, e: _ReplyEntry) -> None:
        """Reveal loop. A typed reply (no gate) shows every delta as soon as it arrives. A spoken
        reply (gate set) is a typewriter: text shows at ~reveal_cps, never past what the voice has
        said, and a backlog drains within ~catch_up seconds so it never crawls. Runs at 60 fps
        with fractional progress so each glyph fades in between letters; the markdown render of
        the growing buffer happens here, off the UI thread."""
        tick, last = 1 / 60, time.monotonic()
        deadline = last + tick
        while True:
            time.sleep(max(0.0, deadline - time.monotonic()))
            now = time.monotonic()
            dt, last = now - last, now
            deadline = max(deadline + tick, now + tick / 2)
            w = self._width()
            r = e.full(w, fresh=False)
            if r.stale(e.buf, e.marks) and (
                (e.gate is not None and r.total - e.shown < self.reveal_cps * 0.5)
                or now - r.at > max(0.05 if e.gate is None else 0.5, 2 * r.cost) or e.finished
            ):
                # Re-render only when the reveal is about to catch up with the last render, or it
                # is old: the markdown pass is O(reply) and the lag hides it. "Old" grows with the
                # pass itself (at least twice what the last one took), so a long reply costs at most
                # a third of a core rather than a whole one re-rendering back to back from 5 KB on.
                r = e.full(w)
            total = r.total
            if e.gate is not None and e.buf and not e.finished:
                # Spoken replies: never show more than the voice has got to (see _Segments.reach).
                # Capped at the chars this render came from, not the live buffer: the render goes
                # stale while the voice holds the reveal back, and the buffer runs ahead of it.
                total = min(total, r.reach(min(e.gate(), r.src_len)))
            backlog = total - e.shown
            if backlog > 0:
                if e.gate is None:
                    # Typed replies are not held back: whatever the brain has sent is shown as it lands.
                    step = backlog
                else:
                    # Spoken replies keep pace with the voice: bursts catch up gently, capped so a
                    # reply that arrived whole still reads as live speech, not a paste.
                    step = min(self.max_reveal_cps * dt, max(self.reveal_cps * dt, backlog * dt / self.catch_up))
                e.shown = min(total, e.shown + step)
                e.invalidate()
                self.app.invalidate()
            elif e.finished:
                break
        self._settle(e)

    def _settle(self, e: _ReplyEntry) -> None:
        if not e.buf.strip() and not e.status:
            e.buf = "…"
        e.reveal_all()
        e.status = ""
        e.done = True
        if self._revealing is e and not self.holding:  # a later reply may already be streaming (the plan ends, the work starts)
            self.busy = False
            self.busy_label = ""
            self._revealing = None
            if self.buddy:
                self.buddy.rest()
        e.invalidate()
        self.app.invalidate()

    def hold_reply(self, e: _ReplyEntry, label: str) -> None:
        """The model has finished and only background jobs keep its turn open: the reply closes now,
        as a finished one does (as Claude Code's does), and `label` goes on its footer, so a message
        sent meanwhile lands below the reply without changing it."""
        self.holding = True
        self.end_reply(e)
        self._held = (e, e.done_at or datetime.now().strftime("%I:%M %p").lstrip("0"))
        self.set_background(label)

    def set_background(self, label: str) -> None:
        """The held turn's job count changed (`2 background jobs still running…`)."""
        self.background = label
        if self._held:
            e, at = self._held
            e.footer = " · ".join(p for p in (f"Worked for {took(e.elapsed)}", f"done {at}", label.rstrip("…")) if p)
            e.invalidate()
        self.app.invalidate()

    def release_hold(self) -> None:
        """The model is at work again (a fresh reply is already open), or the turn has ended."""
        self.holding = False
        self.set_background("")  # the footer keeps `done 12:38 PM`, dropping the job count
        self._held = None
        if self._revealing is not None and self._revealing.done:
            self.busy = False
            self.busy_label = ""
            self._revealing = None
            if self.buddy:
                self.buddy.rest()
        self.app.invalidate()

    def end_reply(self, e: _ReplyEntry, stats: str = "", cancelled: bool = False) -> None:
        """The brain is done; the pacer finishes revealing and then clears busy. The timer stops here
        becomes the dim line under the reply (`stats`, if given, follows it; the chat screen sends none)."""
        e.cancelled = e.cancelled or cancelled
        if e.ended is None:
            e.ended = time.monotonic()
        e.done_at = e.done_at or datetime.now().strftime("%I:%M %p").lstrip("0")
        e.footer = " · ".join(p for p in (f"Worked for {took(e.elapsed)}", "cancelled" if e.cancelled else f"done {e.done_at}", stats) if p)
        e.finished = True

    def _cancel(self) -> None:
        """Esc / Ctrl-C while busy: show everything that has arrived at once, then cancel the brain."""
        e = self._revealing
        if e is not None and not self.holding:  # a held reply already finished: only its background jobs stop
            # Freeze the wall-clock figure now. The provider may take a moment to terminate and
            # report the partial usage, but the transcript should acknowledge Esc immediately.
            e.cancelled = True
            if e.ended is None:
                e.ended = time.monotonic()
            e.footer = f"Worked for {took(e.elapsed)} · cancelled"
            e.reveal_all()
            e.invalidate()
        self.on_cancel()

    def open_picker(self, title: str, options, current: str, cb: Callable[[str], None], prefer_tab: str = "") -> None:
        """options = [(value, label, desc)] or [(tab_name, rows)]; with tabs, ←/→ switches between them."""
        tabs = _as_tabs(options)
        tab, idx = _locate(tabs, current, prefer_tab)
        self._picker = {"title": title, "tabs": tabs, "tab": tab, "current": current, "idx": idx, "cb": cb}
        self.app.invalidate()

    def open_questions(self, questions: list[dict], cb: Callable[[dict[str, str] | None], None]) -> None:
        """Show an AskUserQuestion form; cb gets the answers, or None if the user dismissed it."""
        self._form = QuestionForm(questions)
        self._form_cb = cb
        self.area.text = ""
        self.scroll_top = None
        if self.buddy:
            self.buddy.touch()
        self.app.invalidate()

    @property
    def form_open(self) -> bool:
        return self._form is not None

    @property
    def pending_questions(self) -> list[dict]:
        return self._form.qs if self._form is not None else []

    def answer_questions(self, answers: dict[str, str] | None) -> bool:
        """Close the open form with answers that arrived elsewhere (the phone). False if none is open."""
        f, self._form = self._form, None
        if f is None:
            return False
        cb, self._form_cb = self._form_cb, lambda a: None
        self.scroll_top = None
        cb(answers if isinstance(answers, dict) and answers else None)
        self.app.invalidate()
        return True

    def ask_questions(self, questions: list[dict], on_open: Callable[[], None] | None = None) -> dict[str, str] | None:
        """Blocking variant for worker threads: open the form and wait for the user. `on_open` runs once
        the form is showing (so `form_open` is already true for anything it reports)."""
        done = threading.Event()
        box: dict = {}

        def cb(answers):
            box["a"] = answers
            done.set()

        self.open_questions(questions, cb)
        if on_open:
            on_open()
        done.wait()
        return box.get("a")

    def exit(self, result) -> None:
        self.app.exit(result=result)

    def run(self, pre_run=None):
        self._sync_title()
        if self.buddy and not self.buddy.slid_in():
            threading.Thread(target=self._slide_frames, daemon=True, name="buddy-slide").start()
        tracking = self._track_focus()

        def start() -> None:
            if tracking:
                self.app.output.write_raw(FOCUS_REPORTS_ON)
                self.app.output.flush()
            if pre_run:
                pre_run()

        try:
            return self.app.run(pre_run=start)
        finally:
            if tracking:  # or the shell gets `^[[I` typed at it whenever the window is clicked
                try:
                    self.app.output.write_raw(FOCUS_REPORTS_OFF)
                    self.app.output.flush()
                except Exception:  # noqa: BLE001
                    pass

    def _track_focus(self) -> bool:
        """Keep `self.focused` up to date from the terminal's focus reports (see strip_focus_reports),
        so a long reply that finishes while you are in another window can say so on the desktop.
        False where the input is not a vt100 terminal (nothing to filter, and `focused` stays True)."""
        parser = getattr(self.app.input, "vt100_parser", None)
        feed = getattr(parser, "feed", None)
        if feed is None:
            return False

        def set_focus(on: bool) -> None:
            self.focused = on
            self.focus_reported = True

        parser.feed = lambda data: feed(strip_focus_reports(data, set_focus))
        return True

    @property
    def maybe_unfocused(self) -> bool:
        """True unless the terminal has said it has focus: a terminal that never reports focus leaves
        `focused` at its starting guess, and a desktop notice it didn't need beats one it missed."""
        return not self.focused or not self.focus_reported

    def _slide_frames(self) -> None:
        """Repaint at 60 fps while Pip slides in; the usual 10 fps refresh would step him across in
        four jumps. Gives up after a few seconds: a narrow terminal never draws him, so never starts."""
        deadline = time.time() + 5
        while time.time() < deadline and not self.buddy.slid_in():
            time.sleep(1 / 60)
            self.app.invalidate()
