# Vision guide

The full reference: every command, the voice pipeline, the providers and the optional pieces.
For installing, start with the [README](../README.md).

## Commands

```bash
vision                # text chat (Ctrl-D or /quit to leave)
vision --speak        # text chat, replies read aloud
vision talk           # the chat with /talk on: hands-free; say "goodbye" to exit
vision talk --ptt     # push-to-talk (Enter on an empty box to start/send) for noisy rooms
vision ask "what's the tallest building in Dublin?"
vision ask -m gpt-6-astra --effort ultra "review this repository"
vision say "Good morning."
vision say --out hello.wav "Saved to a file."
vision listen         # transcribe one utterance from the mic
vision listen -f clip.wav
vision voices --preview   # list and audition the voices
vision voice design jarvis   # invent a voice from a description (built-in: jarvis, narrator, friday)
vision conductor      # the one chat that is always there and hands work on to agents in your projects
vision conductor status   # what needs you, what is at work, what is done
vision usage          # subscription rate-limit windows used
vision --version      # Vision plus the Claude Code, Codex and Grok CLI versions
vision update         # update those CLIs with their own updaters (or: vision update grok)
vision doctor         # check CLI versions, logins, usage, the background service, models, GPU, audio devices
vision doctor --fix   # ...and mend what it can (install, update or log in to a CLI, fetch models, make the voice, restart the service), asking first (-y: don't ask)
vision voice check    # can you hear it, can it hear you, does its name wake it
vision onboard        # the first-run setup again: providers, your name, auto or plan mode, voice, phone
vision pair           # the pairing code for the Vision Remote app, again
vision preview 5173   # in a chat's shell: show the site on that port beside the chat (see Live preview)
vision service install  # keep `vision serve` running in the background (status, remove)
vision sessions       # earlier conversations (list, grep <words>, export <id>)
vision sessions grep tailscale funnel   # every conversation where both words were said, with the lines
vision sessions export 7eb17c64 -o ~/notes/   # one conversation as markdown
vision default        # pick and save the default model + effort
vision --install-completion   # Tab completion for the commands and options (bash, zsh, fish); --show-completion prints the script
vision config --edit  # edit ~/.config/vision/config.toml
vision config set brain.mode plan   # change one setting in place (comments kept); vision config get brain.mode reads it
```

`vision talk` is the ordinary chat opened with `/talk` on (`/talk ptt` for push-to-talk), so you can
also type a message and press Enter at any time instead of speaking.
While a voice conversation is on, typed input goes to the same conversation model as speech, so one
model answers the whole chat; enabling speech playback alone does not turn a typed message into a
voice conversation.
The chat is a full-screen view in the apps' look: the conversation's title and folder are pinned at the top
once it has a title, the conversation scrolls under them, and the composer, a rounded card edged in violet,
stays pinned to the bottom. Its bottom border carries the mode (`⏵⏵ auto` in amber, `⏸ plan` in green) and
the folder on the left and the model on the right; the status row under it leads with up to three of your
scouts, those with work to review first (`● Atlas 1 to review`, `● Moss landed something`; asked of the local
`vision serve` every 20 seconds, nothing when none runs). The composer grows as your text wraps (Enter sends, Ctrl-J adds a line,
Ctrl-V pastes a picture from the clipboard as an attachment, or its text; it needs `wl-paste`, or `xclip` on X11, so on a Mac drag the picture in or paste its path instead;
a pasted or dragged-in picture path attaches that picture too, shown as `[Image #N]` and a clickable link once sent,
Up/Down recall your messages in this conversation, Esc cancels a reply in progress). PgUp/PgDn, Shift-↑/↓ or the mouse wheel scroll
the transcript, Alt-Home/Alt-End jump to the top/bottom, and a reply that is still streaming will not
pull you back down while you are reading; scroll to the bottom, click the "↓ Jump to bottom" pill, press Ctrl-End or send a message to follow again.
Mouse support is on, so hold Shift while dragging to select text in the terminal. Your messages sit behind a violet
bar down their left edge, in bold, and replies stream indented under them, with no mark. Fenced code sits on a darker fill between two hairlines, the top one
naming the language. A run of tool calls folds, once the reply moves on, into one quiet row saying what it
did, `● Read 2 files, searched once, edited a file +12 −3 ›`, with the lines the edits added and removed;
a click on the row, or Ctrl-O for the last reply's, unfolds it into a row per call (`✓ Bash git status`) and
each edit's diff. `/clear` wipes the screen. `/copy` puts the last reply's
last fenced code block on the clipboard (`/copy 2` the one before it, `/copy reply` the whole reply as
markdown) through `wl-copy`, `xclip` or `xsel`, or an OSC 52 escape where none of those is around (over SSH or on a Mac,
if the terminal allows it: iTerm2 with clipboard access allowed, Ghostty and kitty do, Terminal.app doesn't); it says how many lines went.
While a reply is being worked out a spinner line says what Vision is doing (`thinking…`, `using Bash…`).
When it delegates to subagents (Claude Code's Agent tool: Explore, Plan, general-purpose…) each one gets
its own block above the reply — `⠋ Explore what it was asked` with the tool calls it makes listed
underneath as they happen, ending in `✓ … · 3 tools · 4.2s` — so you can watch what they are up to
instead of just seeing `using Agent…`. The block stays in the transcript afterwards.
Vision runs on Opus at medium effort out of the box; the input box's bottom-right corner shows the model
typed input actually goes to and its effort (e.g. `Opus 5.5 (high)`, where the Grok CLI puts its own),
and while `/talk` is on the status line under it names the voice model too. `/model` and `/effort` open arrow-key pickers for Claude,
Codex and Grok models and only show effort levels supported by the selected model. `/model sonnet`,
`/model gpt-6-astra`, `/model grok-4.6`, or `/effort low` set one directly, and
`/model default` puts the session back on the saved default model and effort.
Vision has no list of Claude's models of its own: the names, versions and effort levels in `/model` are
the ones Claude Code gives for your account, re-read while Vision runs, so a new model shows up without
a Vision update. When Claude Code is updated, by itself or with `vision update`, every running Vision
(the background service too) reads the new list at its next Claude turn or the next time a model picker opens. Until Claude Code has been asked once (a new install with no network) the Claude tab
has one row, **Default**, which runs whichever model Claude Code starts on; `/model claude` picks that
model at any time. The guided setup reads the list before its model question, and offers Claude Code's
update first when the installed one is behind.
Switching models on the same provider keeps the existing session and its full transcript, with no
summary-generation turn. Claude ↔ Codex ↔ Grok cannot share a session, so Vision reads all saved
user/assistant messages from the previous provider's session files and sends them with your next message
in a fresh session. Provider-specific tool traces are omitted from these cross-provider transfers.
Transfers retain context imported from earlier providers, so chatting between repeated switches keeps
the earlier conversation too.
When a reply fails because the provider's usage window is used up, Vision offers the other providers
that are set up here (`failover = "ask"` under `[brain]`, the default): pick one and the conversation
carries on there from the transcript so far, with your message sent again. `failover = ["codex", "grok"]`
switches to the first of those that is ready without asking (a note in the chat says so), and
`failover = "off"` leaves it to you. Once a turn has reported the provider's rate-limit windows, the
corner label also shows how much of the tightest one is left (`Opus 5.5 (high) · 38% left`); at or under
`quota_warn_pct` (15 by default) the figure turns amber and a note says when the window resets. The
figure comes from what turns and `/usage` already recorded, never from an extra call.

**A chat that was cut off carries on by itself.** In the apps (`vision serve`), a reply stopped by a used-up plan
isn't lost. The chat asks how to go on: wait here for the reset, move to another login of the same provider or to
another provider now, or leave it. If nobody answers, it waits and goes on at the reset, on the same login: nothing is
ever switched, or billed to a key, unless you pick it (or list providers under `failover`, or turn on the switch below). Messages you had queued and a
`/goal` wait with it, and a line over the desktop app's message box says when it goes on, with **Go now** and **Cancel**.
A message you send meanwhile goes out as usual; once one gets through, you have taken the chat on and the wait is over.
When nothing says when the limit resets, it tries again after 15 minutes, half an hour, then every hour, six times at most. A
reset more than a day away is only waited for when you say so, and with `failover = "off"` none is; what was queued then comes
back as not sent.
The same happens to a reply that Vision itself was stopped under (a crash, a power cut, the computer restarting):
a minute after Vision is back it looks at what was already done and finishes the job. It isn't picked up when that was over a day
ago, when you had just stopped it, when it was said on a call, or when picking it up has taken Vision down twice more within ten
minutes (six times more, however long it ran).
The legacy `full` suffix (`/model sonnet full`) still works but is no longer needed; old `handoff`
config settings are ignored. The incoming model's normal context limits still apply.
`/default` (or `vision default`, optionally with `--model opus --effort high`) walks through both pickers
and saves the choice to the config file; `/default reset` (or `vision default --reset`) puts it back to
Opus · medium, the factory default: quick to start and enough for everyday work, with `/effort high`
one command away for the hard ones.
`/compare` puts one prompt to several exact brains at once and shows the answers side by side:
`/compare opus:high gpt-6-astra:medium grok-4.6 is this migration safe to run twice?` names each brain
as any model `/model` takes, with an optional `:effort` (left out, the session's effort is fitted to that
model), and the rest is the prompt. `/compare opus:high sonnet:low` without a prompt arms it for the next
message (the status row says `comparing next: …`; `/compare off` drops it), and a bare `/compare` ticks
the models in a form. Each brain is a fresh, read-only driver (plan-mode permissions, so two of them
never edit the same files at once) that reads the conversation so far the way a cross-provider switch
hands it over, and is thrown away afterwards: the chat's own brain is not asked, no session is resumed
or remembered, and the next message goes to the chat's brain as before. The answers sit in a column
each when the terminal is wide enough and stack otherwise, with each brain's time and output tokens
underneath; Esc cancels the lot, and a phone joined to the chat gets the answers as one note.
Vision has two modes, and the composer's bottom-left corner always shows which one is on:
`⏵⏵ auto` runs every tool without asking (the `denied_tools` patterns still apply); `⏸ plan` is read-only —
Vision reads, searches and runs read-only commands, then presents a plan and a `Carry out this plan?`
selector. Yes switches to auto mode and carries it out in the same turn; No (or typing what should change)
keeps it planning. Shift-Tab toggles the modes, `/mode plan`, `/mode auto` (or `/plan`, `/auto`) set one,
and `mode` under `[brain]` picks the one Vision starts in (auto by default). With
`plan_approval = "turn"` a Yes carries out only that plan and the next message starts in plan mode again.
Between the two sits `ask_tools` under `[brain]`: patterns in the `denied_tools` syntax (plus a bare tool
name or a path glob, e.g. `["Bash(git push:*)", "Bash(rm -rf:*)", "Edit(.env)", "Write"]`) that auto mode
pauses on. A matching call opens a `Run this?` selector showing the command or path (here, and on the phone
as any question): Yes runs it, `Yes, for the rest of this turn` stops that rule asking again until the reply
ends, No tells the model you declined and it carries on without it. Claude Code enforces the list as its own
`ask` permission rules (they prompt in every mode, deny rules first), and Vision enforces it itself for the
servers it runs tools for (`[local]` and `[providers.*]`); Codex, Grok and ACP agents are only asked in
their prompt to check with you first, so for them it is advisory. Nothing asks in plan mode (there is
nothing to write), and a worker thread that hits a rule comes back with a question instead.
`allow_tools` under `[brain]` lists exceptions: a call an ask rule caught that one of them also covers runs
without asking (`ask_tools = ["Bash(git push:*)"]` with `allow_tools = ["Bash(git push origin dev:*)"]`);
`denied_tools` still wins, and a scout's chat and threads ignore the exceptions. The desktop app's
**Settings › Permissions** shows the three lists as rows in words (ask me first, always allow, never
allow), adds a rule (a plain command like `git push` becomes `Bash(git push:*)`), moves one between lists
and removes it, saving to config.toml (`GET/POST /permissions`); open chats take a change from their next
step. It also shows, read only, the rules in Claude Code's own `~/.claude/settings.json`, which Claude Code
applies to Claude chats itself.
Codex and Grok have no Vision-wired plan-approval
UI, so plan mode gives them a read-only sandbox and asks them to present the plan for you to approve by switching to auto.
The phone has the same switch: the mode icon in a chat's composer (a bolt for auto, a clipboard for plan) sends `mode {chat, mode}`, which
`vision serve` applies to that chat (or passes to the terminal the chat is open in), refuses while a reply is
running, and keeps in the chat's journal so a restart does not hand a plan chat back in auto.
Shell mode, as in Claude Code: `!` on an empty input box turns it into a shell prompt (a pink `!` and
border). Enter runs the line with your `$SHELL` in the chat's folder and shows what it printed (its last 200
lines, and the exit code when it failed); the box is a message box again after. Esc, or Backspace on an empty
box, leaves without running anything; Esc or Ctrl-C stops a command that is running, and one still going after
ten minutes is stopped. The commands and their output go to the brain ahead of your next message (`<bash-input>`
/ `<bash-stdout>`, as Claude Code passes them), in a chat joined to the phone too; history views show only
your message. They are not replayed when the chat is reopened.

**Or it carries on with another account.** In the desktop and browser apps, **Settings › Accounts › Use another account when
usage runs out** (off by default, and greyed out with only one account) has chats, and the agents they started, go on with the next
account in a list instead of waiting. The list starts out as your other logins: those of the chat's own provider first, then the other providers'. An API key
is never put there for you, as it bills by the token; add one yourself if you want it used. Each row names the account, the model and the
effort; drag a row by its grip, or use the arrow keys on it, to change the order. With an app open the chat asks first, says which account is
next, and moves if nobody answers within 90 seconds; with none open it moves at once. Turning the switch on also moves the
chats already waiting for a reset, except those where you picked the wait yourself. A chat's own choice is in its model menu: wait,
use another account, or use an order of its own, which counts from the next time it runs out or tries again. A chat set to wait does so even
where `failover` lists providers. The list is kept in `usage_order.json` in Vision's data folder.

The phone has it too, for chats running in `vision serve` (hello `shell: true`; an older Vision gets no `!`):
`!` typed into the empty composer turns its border and send button pink, and the line runs on the computer
in the chat's folder (`shell` frame; `vision/shellmode.py` runs it for both). It comes back as a `shell` row
(a frame when it starts, another with the last 200 lines of output and the exit code), kept in the chat's
transcript while the server is up; the pink stop button (`shell_stop`) ends it. Backspace on the empty
composer leaves shell mode. A chat open in a terminal says to use `!` there.
A chat started on the phone works in the directory `vision serve` runs in (or `[brain] workdir`), unless a
folder was picked for it: the drawer's folder button lists the recent directories and lets you walk the
machine's (`GET /folders?path=`), and the chat is opened with `new {workdir}`. Each chat's summary says
where it works.
A chat can be pinned to the top of the list: a long press and **Pin** on the phone, the pin button on a
row in the desktop app's sidebar (`pin {chat, pinned}`). The server keeps the pins in
`~/.local/state/vision/pinned.json` and says `pinned` in each chat's summary, so every app shows the
same; closing a chat drops its pin.
A chat names itself after what it is about. Until it has a subject its first message stands in; after a reply a
small quick model (Haiku, or the smallest of whichever provider is on, the chat's own asked first) writes a few
plain words saying what you came for, going by your messages more than the replies: "Free up C drive". A
chat that has only said hello is not named "Hello": it is asked about again after its next turns. A few turns
after the title is written the chat is looked at once more, in case it turned out to be about something else,
and then the title stays. An answer that is no title (too long, a question, a greeting) is asked for once more, then dropped. Chat
history shows the same title. A chat opened with a name (a scheduled task's, a project's, an edit's) keeps it,
and `[remote] titles = false` turns the naming off.
To rename a chat in the desktop app, double-click its row in the sidebar or its title above the chat; Return
keeps the name, Esc puts the old one back (`rename {chat, title}`, up to 120 characters). Every app shows the
new name, it is kept with the chat's journal over a restart, and a title worked out from the first message
or written by the model never replaces it. A chat open in a terminal keeps the name until the terminal starts another conversation.
To edit a message you sent, hover it in the desktop app and click the pencil: the text opens in place, and
Return sends it as a **new chat** branched from that point, titled like the old one with "(edit)"; the chat it
came from stays as it was. The new chat shows the earlier turns, and its model starts a fresh session with them
handed over as text (as a switch to another provider's model does), so it works the same on every brain
(`branch {chat, at, was, text, images?}`: `at` is the message's row in `GET /history?limit=200`, `was` its
text, for when the app's copy of the history is behind).
A link to a file in a reply opens in the desktop app when Vision runs on the same computer: a document in
its usual app, anything that could run (a program, a script) only shown in its folder. Sounds play under
the link and pictures open full size, from another computer as well.

The desktop app's search box looks inside the open chats too, not only their titles: under the titles
that match, **In messages** lists each chat where every word turned up in one message, with that line,
and a click opens the chat there (`GET /search?q=`; scout chats count).
Ctrl+F (⌘F; **Edit › Find in Chat**) searches the open chat instead: a bar at its top right marks every
match, says which one of how many is showing, and Return, Shift+Return or the arrows step through them;
Esc closes it. The marks follow a reply as it streams in.
The ring by the model in the desktop composer is how full the chat's context is (amber from 70%, red from
90%). Clicking it shows the token counts and **Compact**: the brain summarises the conversation, and the
chat carries on from that summary and its latest exchanges in a fresh session of the same model, so the
context empties (`compact {chat}`; hello `compact: true`). It works for every brain, runs like a reply
(Stop cancels it and the chat keeps its session), leaves a "Compacted the conversation" note in the chat,
and is refused while a reply is running. If the brain can't summarise, the latest exchanges alone carry on.
Banked limit resets and Grok's allowance on the usage page come from undocumented endpoints that Vision
calls with the logins Claude Code and Grok saved on disk; `read_cli_logins = false` under `[brain]` keeps
Vision out of those files.
Inside chat: `/speak` toggles voice, `/talk` starts a hands-free spoken conversation right there in the
chat screen (type to answer instead of speaking; Esc, `/talk` again or saying "goodbye" ends it; with the
background service running, which has the voice and the ears, the terminal borrows them: what your mic hears
goes to the service to be written down and each sentence of the reply comes back as audio to play here,
`vision/servicevoice.py`), `/wake`
turns the wake word on: whenever the chat is idle a tiny Whisper on the CPU listens for "Vision"; say it and
the real ears and voice warm up and it listens (say "Vision, what's the weather?" in one breath and that runs
straight away), then it dozes off again after a quiet follow-up window (`[wake]` in the config: `enabled`
to start that way, `names`, `follow_up_s`; `vision --wake` too), `/listen`
speaks one turn, `/voice narrator` changes the voice, `/mic` picks the microphone from a list (or `/mic snowball`,
`/mic default`; it is saved as `input_device` and a running `/talk` or `/wake` moves over to it), `/new` starts a fresh conversation, `/cd <dir>` changes the working directory for this session (`/cd ~`, `/cd ..`, `/cd -` for the previous one, `~` and relative paths as in a shell; every brain works there from the next reply on, the composer's corner shows it, bare `/cd` says where you are).
A Claude conversation stays with its directory (Claude Code keeps it under that directory and finds it only
from there), so `/cd` away from one starts a new conversation there that opens with the transcript so far,
and `/session` on a Claude conversation from another directory moves to that directory (`/cd -` comes back).
A folder can carry standing instructions: a `.vision.md` in the working directory, or in any folder above it
up to the repository root or your home folder, goes into every brain's prompt on each turn (a repo-wide one
and a subfolder's both apply, the nearest last; a worker started in that folder reads it too). It is read
fresh every turn, so an edit counts from the next reply, and `/cd` into a folder that has one says so.
`/instructions` shows the files in effect and their text; `[brain].folder_instructions` names the file
(`"AGENTS.md"` to share one with other tools, `""` to switch it off). A file longer than 8,000 characters
is cut there. The coding CLIs' own files follow the folder too, whichever brain is on: Claude Code reads a
`CLAUDE.md` and Codex an `AGENTS.md` by themselves, so Vision hands each brain the ones its CLI doesn't (a
Codex chat in a repo with a `CLAUDE.md` gets its rules, a Claude chat an `AGENTS.md`'s; Grok and the
local models get both, a file linked to the other counts once, and these are cut at 24,000 characters).
`/instructions` lists them as handed over.
In a git repository Vision takes a checkpoint of the working tree before and after every reply (tracked and
untracked files, ignored ones left out; nothing is committed and your index and HEAD stay where they are), so you
can see and undo what each reply did: `/diff` shows what the last reply changed (`/diff 3` the third-last,
`/diff list` the checkpoints with the message each was taken for). `/undo` takes back just what that reply changed,
file by file, after a `Yes`: files changed again since are merged (the reply's edit taken out, the later ones
kept), and any that don't merge are named, to skip or overwrite. `/rewind` puts the whole folder back as it was
before the reply instead (everything since undone). An undo or a rewind is itself a checkpoint, so `/undo` or
`/rewind` again takes it back. Outside git the same works through a private store of Vision's, for folders within
its size caps. Files a reply's edit tools change outside the folder (or ignored by git, or in a folder too big to
checkpoint, such as your home folder) are recorded from the tools' own results and show and undo with the rest;
a change made by a shell command outside the folder isn't seen. The checkpoints are git trees kept under
`refs/vision/checkpoints` (not in `git log`; `git update-ref -d refs/vision/checkpoints` drops them), recorded
files are kept for 30 days, and which belong to which conversation is kept in
`~/.local/state/vision/checkpoints.json`, so a resumed conversation can still `/diff`. `checkpoints = false`
under `[brain]` switches them off.
Chats run by `vision serve` (the desktop app's and the phone's) take the same checkpoints, under the same
conversation, so a resumed terminal session can `/diff`, `/undo` and `/rewind` them too.
You can cut a spoken reply short by voice (`barge_in` under `[listen]`, in `/talk`, `vision talk` and
with the wake word on): `"wake"` (the default) means say "Vision" — a tiny CPU Whisper keeps listening
over Vision's own voice, so it works on speakers, and "Vision, what about Mars?" runs straight away, while
"Vision" alone stops it and it listens; `"speech"` means just start talking (a quarter second of voice
cuts in, so it needs headphones or, on Linux, PipeWire echo cancellation: `pactl load-module module-echo-cancel`,
then `input_device = "echo-cancel"`); `"off"` leaves it to Esc / Ctrl-C.
Vision can listen to you alone: `vision voice enrol` records three short phrases (or `--from a.wav b.wav`
takes recordings) and keeps a voiceprint in `~/.local/share/vision/speakers`; with `only_me = true` under
`[listen]`, everything the mic hears in `/talk`, `vision talk`, `/listen`, the wake word and a cut-in is
scored against it by a small speaker model (WeSpeaker's ResNet34, 26 MB, fetched on first use or by
`vision setup`; about 30 ms on the CPU, nothing you can hear) before it is transcribed, and another voice is
dropped with `not your voice (0.12)` in the transcript. A stranger who says the name sends Vision back to
sleep. The score is a cosine similarity: your own voice lands around 0.6-0.8 and other people 0.0-0.3, so the
default `only_me_threshold = 0.45` sits between; `vision voice enrol --check` shows your score from one
phrase, `--forget` removes the enrolment, and `vision doctor` says whether one exists. With `only_me` on and
nothing enrolled, or the model not downloaded, every voice is heard and the chat says so once.
Typing `/` pops up the command menu above the input box and it narrows as you type (`/mo` → `/model`);
↑/↓ choose, Enter runs the highlighted command, Tab fills it in, Esc hides the menu. After a command
that takes an argument (`/model `, `/effort `, `/voice `, `/session `) the menu switches to its choices.
`/session` lists earlier Vision conversations in Claude, Codex and Grok tabs (←/→ switches provider)
and resumes the one you pick from the next message on. Same provider keeps that native thread;
another provider continues the transcript here on the current brain. `/session 7eb17c64` resumes by
id prefix (current provider first, then the others), `/session id` shows the current id.
Conversations are read from Claude Code's, Codex's and Grok's own session stores. Claude Code deletes a
session 30 days after its last use (`cleanupPeriodDays` in `~/.claude/settings.json`). Such a chat is then
read from Vision's own record of it (`~/.local/share/vision/chat-journals`): it stays in History and in
`vision sessions`, and its next message carries on in a new session that is handed the conversation.
`vision -c` / `vision talk -c` continues the last conversation, never Conductor's (`vision conductor` opens that).
`/export` saves the current conversation as markdown (a title line, then a `## You` / `## Vision`
section per turn, tool calls left out) to `~/Documents/vision/<date>-<title>.md`; `/export <file>` or
`/export <folder>` puts it elsewhere. From the shell, `vision sessions` lists every conversation,
`vision sessions grep <words>` finds the ones where all the words were said (case-insensitive, the
three best lines each, `--all-lines` for every one, `-p claude` for one provider), and
`vision sessions export <id> [-o path]` writes one out.
Vision's own memory is a folder of markdown files every brain reads (`~/.local/share/vision/memory`;
`/memory` shows it, `/remember <fact>` and `/forget <text>` edit it by hand, `/memory tidy` has the
brain clean it up). Leaving a chat with `/quit` or Ctrl-D after `[memory].review_after_turns` replies
(4) runs the **memory review**: one tool-free call on the chat's own provider (Sonnet on Claude, the
quick Codex or Grok model otherwise) reads the transcript and what memory already holds, and proposes
the durable facts it left, each with the file it belongs in. They come as a tick list, all ticked;
untick what should not be kept, Enter on Submit saves them, Esc skips the lot. Nothing is written
without a tick. `/review` runs it mid-chat and `vision memory review` over the last conversation
without opening one; `review = "off"` under `[memory]` stops the automatic one, and
`review_timeout_s` (45) caps how long the call may hold the exit. A chat mid-reply, on a voice
call, joined from the phone, or too short just leaves.
`vision memory import` brings in what another assistant already knows about you, so a switch of brain
doesn't start from nothing: it reads Claude Code's notes (`~/.claude/CLAUDE.md` and every project's
memory folder under `~/.claude/projects/`; the index files are skipped), has one call pick out the
durable facts Vision's memory doesn't hold yet, and offers them as the same tick list, a page of eight at
a time. `vision memory import FILE` (or `-` for stdin) reads anything else instead, such as a claude.ai
memory export or what ChatGPT says it knows about you.
The phone's Memory screen (Settings › the computer › Memory) and the desktop app's Settings › Memory show the same
files: the profile, then each area with what it covers. On the desktop every fact can be reworded in
place (click it; Return or clicking away saves, Escape puts it back, the date stays) or forgotten,
"Add a fact" adds one to the file open, and the page's own search box looks through every file at once.
Changing between Claude, Codex and Grok with `/model` starts a fresh conversation because their native
thread stores are separate; changing models within one provider keeps that provider's conversation.
`--continue` resumes the most recent thread for whichever provider owns the selected model.
Vision's buddy sits in the bottom-left gutter beside the input box: the same violet creature with a
sprout that the phone and desktop apps draw, in half-block pixels. Its face follows the chat: curious while idle (with a blink every few seconds and the odd glance
aside), focused while thinking (dots count up by its head) and while a tool runs (a dot runs along its
mouth), proud while the voice speaks (its mouth moves with it), worried after an error until you type
again, and asleep, dimmed with a `z`, after ten idle minutes. While listening its mouth opens with the
actual microphone level and its sides breathe gently in the quiet. It slides in from the left when a
chat opens (`slide_in = false` under `[buddy]` turns that off); `enabled = false` there hides it. In a
terminal narrower than 72 columns it becomes a tiny face on the status row with a word on what it is doing
(`› Bash`, `listening`, `zz`).
A reply that took longer than `notify_after_s` under `[chat]` (30 s by default; 0 = never) and finishes
while the terminal is not the focused window puts a line on the desktop (`notify-send` on Linux,
Notification Center on a Mac): how long it took and its first words. Spoken replies and ones from the
phone don't; a terminal that doesn't report focus notifies past the threshold regardless.
During `/talk` and `/listen` warmup, the buddy's bottom row fills as speech recognition, voice, and the
optional interruption listener finish loading. The percentage counts ready components, not elapsed
time: it holds during a slow load, excludes failed loads, and resets for the next warmup. Narrow
terminals show the same percentage beside its inline face.

## The voice

**The voice switch.** `/voice off` in the terminal, or the Voice switch on the computer's page in the phone's Settings, unloads the voice
and speech recognition so the GPU is free, and keeps them unloaded: it is saved as `[voice] enabled = false`, the
background service and every terminal on the machine follow it, and a service started while it is off loads
neither. While it is off, spoken replies, `/say`, `/talk`, `/listen`, the wake word and the phone's calls wait
(the phone's call button is dimmed and says so). `/voice on`, or the switch, lets them load again when next used.
The service keeps CUDA's own context, a few hundred MB, until it next restarts.

**Keep voice loaded.** The background service loads the voice and speech recognition when something first needs
them (a spoken reply, call, dictation or read-aloud), so the first spoken turn after a quiet spell waits a few
seconds. With Keep voice loaded on (on the computer's page in the phone's Settings, under the voice switch, and in the desktop app's Settings › Voice;
`[voice] keep_warm`), they stay in GPU memory until `[voice] idle_unload_s` (60, a minute) pass with no voice use, so the
turns of a voice session start at once. Off, they are let go the moment nothing is using them, and switching it
off frees the VRAM straight away. Either way, while voice mode is open in an app they stay loaded between its
turns, and go (at once, or a minute later) when it hangs up. Terminals load their own voice per session either way.

Spoken turns (`vision talk`, `/talk`, `/listen`, wake words, barge-in and the iPhone's live voice mode) use
a conversation model: the chat's own model when that is a Claude, Codex or Local one, and
`[conversation].model` (**Sonnet at low effort** by default) for a Grok chat. It handles ordinary
conversation itself. For work requiring files, commands or current facts, it returns a validated
task with an objective, context, constraints and success criteria. The selected CLI agent executes
that task in a separate worker session and returns status, findings, changes, checks and any question.
Only the conversation model's spoken response reaches TTS; worker prose, JSON and tool logs stay private.
Plan approvals still show the actual plan for review. Worker clarification questions return to the
conversation model so it can ask naturally.

The conversational process uses a replacement system prompt, read-only web tools (or `--tools ""` when disabled), an empty MCP configuration,
and safe mode to disable project instructions, hooks, plugins and skills while keeping subscription
authentication. It never resumes a coding session or gains tools when a task is delegated. These
options require a recent Claude CLI; see the [Claude CLI reference](https://code.claude.com/docs/en/cli-reference).
Voice therefore needs a Claude login even when `/model` selects Codex as the worker.

Optional settings in `~/.config/vision/config.toml` (existing configs receive these defaults):

```toml
[conversation]
model = "sonnet"
effort = "low"
web = true          # read-only WebSearch/WebFetch for the voice model; false = no tools at all
max_delegations = 3
timeout_s = 120
timing = false      # optional stage durations in ~/.local/state/vision/voice-timing.jsonl
```

`/model` and `/effort` control the typed agent and voice worker. Name a brain in the request and that
task's worker runs on it instead: "get Opus to fix the tests", "use Codex for this", "have Haiku do it at
low effort". The worker shows as a row above the reply, agent · model effort · description · time · tokens: a
live timer and output tokens so far while it runs, total time and tokens in and out once done. A model name
that is not in the catalogue fails the task rather than quietly running on the default. In talk mode the
chat's own model does the talking when it is a Claude, Codex or Local model; a Grok chat talks through
`[conversation].model` instead (set it in the config) and keeps its model as the worker. Its conversation history stays in memory for the current Vision process, with a bounded
recent context; `/new` or resuming a different session resets it. `--continue` continues the typed
agent's native history, which the voice model can read as context. Private worker sessions do not
replace that continue target or appear in `/session`. The remote server keeps a combined typed/voice
transcript for reconnecting phones until the server stops or the conversation is reset.

Desktop voice sessions reuse an isolated Claude process, sending context once and then only new
turns, worker results and changed context. Complete responses are validated before speech or task
dispatch, and each speech response is immediately flushed into the streaming speaker. The process
closes when desktop voice mode ends, on cancellation or failure, and on a new session. Configuration
changes restart it on the next request. Native context is recycled after twenty responses, when
sent context exceeds 64,000 characters, or when local history is pruned. A fresh connection receives
the bounded local history; failed or interrupted actions are never automatically retried.

To diagnose desktop response delays, set `[conversation].timing = true` and restart Vision.
Each spoken turn appends one JSON line containing only stage labels, relative milliseconds, and
whether the connection was cold. It includes endpoint detection, transcription, model requests,
web calls, delegated work, synthesis and estimated playback. Acknowledgement and answer readiness
are separate events. Playback time includes the output device's reported latency; it is an estimate,
not an acoustic measurement. Wake-word and push-to-talk input may lack a speech-end timestamp.
Paths follow `XDG_STATE_HOME` when set. Diagnostics are off by default and log no conversation content.

A repeatable transport benchmark is available from the repository:

```bash
.venv/bin/python scripts/bench_conversation.py --transport one-shot --count 10 --output /tmp/voice-before.json
.venv/bin/python scripts/bench_conversation.py --transport persistent --count 10 --output /tmp/voice-after.json
```

This uses your Claude subscription and performs fresh weather searches. It reports a cold request
and ten warm requests per category, with median and slowest answer times. It does not record the
microphone or play audio, and excludes transcription, synthesis and speaker latency.

The voice is [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) (Apache 2.0): it imitates a short
reference clip, so Vision's voice is whatever you give it. Two ways to make one, both saved under
`~/.local/share/vision/voices/<name>/` (`ref.wav` + `ref.txt`, plus `design.txt` for designed voices):

```bash
vision voice design narrator                  # a built-in description; generates takes, you pick one
vision voice design butler "A dry, precise English butler..." --takes 3 --use
vision voice add mine --from me.wav           # clone a recording (transcribed with Whisper); only voices you may use
vision voices --preview                       # list them, hear them
vision say -v narrator "Testing."
```

`[voice] voice` in the config picks the default (or `/voice <name>` in a chat). `clone_mode` chooses
how the clip is imitated: `embedding` (default) keeps its timbre and lets the model shape the delivery,
`context` continues the clip's own audio for its exact pacing and tone (and any roughness in it).
`rate` stretches the pace after synthesis without changing the pitch (1.13 is brisk), `language` sets
what it speaks.

The voice model comes in two sizes, and every saved voice works with both: `1.7b` (the default) is the
most natural, `0.6b` is quicker and takes about 2 GB less GPU memory, for a smaller or busier card.
Settings › Voice in the desktop app switches between them, as does `vision voice model 0.6b`
(`[voice] model` in the config); the one you don't have yet is downloaded first. A new setup asks which.

A **styled voice** is three clones of the same speaker named `<name>-conversational`,
`<name>-expressive` and `<name>-reassuring`. Set `voice = "<name>-conversational"` and every reply is
spoken in the style its text suits: reassuring for "don't worry" and apologies, expressive when it
exclaims, conversational otherwise. `~/.local/state/vision/voice.log` records which one fired and why.

In a spoken conversation the reply's first words can take a while (transcription, then the model's own
thinking: a second on a good turn, twenty on a hard one). Rather than dead air, the voice says a short
"Hmm." when nothing has started `filler_after_ms` after you stop talking, and the reply follows it. The
phrases (`filler_phrases` under `[voice]`, just `["Hmm."]` by default) are made in your voice at warm-up and
cached under `~/.local/state/vision/fillers`, so they cost nothing on the turn; `filler = false` turns it off.
A config.toml still holding an older release's default list is read as `["Hmm."]`; a list you edited is kept.

Vision streams the model rather than waiting for whole clips. `vision/talker.py` replaces the library's
`transformers.generate()` loop: the prompt is prefilled once, then every 80 ms frame is one CUDA-graph
replay of the 1.9B talker step and one of the whole 15-step residual-code sub-model (sampling included,
Gumbel-max so nothing syncs) on static KV caches. Each frame goes straight to the causal codec decoder,
which renders 4 frames for the first piece and 8 thereafter behind 72 frames of context. Performance depends
on the GPU and model settings; the voice setup checks whether the selected model can run on your hardware.

The previous engine, [Orpheus 3B](https://github.com/canopyai/Orpheus-TTS) under a private
`llama-server`, is still there behind `[voice] engine = "orpheus"` (eight built-in voices, `<chuckle>`-style
inline sounds; `vision setup --orpheus` fetches it).

## Weather (Apple WeatherKit)

Entering `/talk` starts the conversation process and prefetches configured home weather during
audio warm-up. Successful reports are cached in memory for two minutes, shared by startup and
follow-up questions. Different locations have separate cache entries; expired reports are not
served after a failed refresh. Say “refresh the weather” to bypass the cache. Simple current-weather
questions request a short answer rather than an unsolicited multi-day forecast.

"Vision, do I need an umbrella?" used to mean a web search inside the voice model, several seconds of
it. Now the answer comes straight from a weather service, with no account needed: the US National
Weather Service for US places, Open-Meteo for everywhere else. Set `location` under `[weather]` and it
works. With an Apple Developer membership WeatherKit's REST API (500,000 calls a month are included)
can answer instead, which adds measured current conditions and alerts in more countries; the setup is
below. Vision spots a weather question in what you said, fetches the
report while the rest of the turn is prepared and hands it to the voice
model as data, so the model never searches. The report only goes as far as the question: "what's it
like out?" gets now, the next twelve hours and today; "tomorrow" adds tomorrow; "the weekend", "this
week" or a day name gets the whole outlook. When the voice model needs a report it wasn't handed
(another place, another day) it asks WeatherKit itself through the `weather` field of its reply. Its
web tools never serve the weather: a Claude voice model's WebSearch or WebFetch call for the weather
(or to a weather site) is refused in code and answered with the WeatherKit report, and so is a
front-end search for it. The typed brain runs `vision weather [place]` for the
same report. Every report ends by naming its source ("Apple Weather", "US National Weather Service" or
"Open-Meteo").

WeatherKit setup (optional), once, at [developer.apple.com](https://developer.apple.com/account/resources):

1. **Keys → +**: name it, tick WeatherKit, download the `.p8` (only offered once) and save it as
   `~/.config/vision/weatherkit.p8`. Note its Key ID.
2. **Identifiers → + → Services IDs**: an identifier such as `com.yourname.vision.weatherkit`, with
   WeatherKit ticked under its capabilities.
3. In `~/.config/vision/config.toml` under `[weather]`, fill in `team_id` (top right of the account page),
   `service_id`, `key_id`, and where home is: a `location` name (geocoded once through Open-Meteo and
   cached in `~/.local/state/vision/weather-places.json`) or `latitude`/`longitude`/`timezone`.

```bash
vision weather                 # the home report
vision weather Lisbon          # anywhere; "in <Place>" in a spoken request does the same, and a place
                               # named in the last few turns carries over ("time in NYC?" … "and the weather?")
vision weather --week          # tomorrow and the days after too (--tomorrow for just tomorrow)
vision weather --raw | jq .    # the WeatherKit JSON
```

`units = "imperial"` switches to °F and mph; `enabled = false` turns the integration off and the voice
model goes back to searching. New keys can take a few minutes to start returning 200s.

## The front end (router + supervisor)

The conversation model (`[conversation]`: a Claude, or a Local model) can be Vision's front end:
it talks to you, answers genuinely basic questions itself, gets the weather from WeatherKit and
current facts from a search-only lookup, and hands everything substantive to an agent that Vision
launches and supervises. The model never runs anything: it has no shell, files or browser, and it
cannot grant a permission. `[router] mode` picks how far this goes:

- `off`: the voice model decides delegation on its own, on the `/model` brain, as it always did.
- `audit` (the default): every request is classified and the decision logged to
  `~/.local/state/vision/routing.jsonl` and shown as a dim `router (audit): …` line; nothing changes.
  Live with it for a while, read the log, then switch on.
- `on`: routes are enforced (`/router on`, `/router on save` to keep it). Typed messages go through the
  front end too unless `typed = false`.

Routing is code, not a prompt (`vision/routing.py`), in this order: your explicit choice; a weather
request; a request for current information (search only); a basic question (the front end answers);
everything else goes to `default_agent` at `default_effort` (Opus · medium), or at `high_effort`
for architecture, hard debugging, repository-wide changes, security-sensitive work, multi-stage
research, work spanning several systems and a request that already failed at medium. Say it or type it:

```
use Opus high for this: refactor the parser     /agent opus --effort high refactor the parser
have Codex handle this                          /agent codex        (applies to the next message, or the last request)
answer this locally                             /local what is JSON
only search the web for this                    /search latest python release
                                                /weather Lisbon        /cancel        /router on
```

A choice that cannot be honoured is an error you see, never a quiet substitute: an agent not in
`[router.agents]`, an effort the model does not support, a CLI that is not installed. The supervisor
(`vision/supervisor.py`) launches the agent as a task-mode worker in its own session, shows
`Launching Opus 5.5 · medium effort` and then real states (`Opus 5.5 is running tests…`), enforces the
`[router.limits]` timeout, question rounds and token budget, refuses to launch the same request twice
while a run is alive, and reports only what the worker's structured result said: a run with no valid
`completed` result is failed, whatever it wrote in prose. When the agent stops to ask, its question is
shown word for word, the run waits, and your next plain message goes back into that same session (an
explicit command still wins). `[router.permissions] approval` lists commands the agent may not run on
its own (`git push`, package installs, `rm -rf`, `ssh`, deploys…): it comes back with a question, your
`yes` lifts that one rule for that run, and only your answer can. Search results reach the model as
titles, links and snippets marked untrusted; on a search route a task is refused outright, so nothing
in a snippet can start work.

## Model providers

Claude turns run through `claude -p --output-format stream-json --resume <session>`, passing Vision's
persona via `--append-system-prompt`. Claude conversation memory stays in Claude Code's session store.
The process is kept from one typed turn to the next (`keep_alive_s` under `[brain]`, ten minutes by
default), so a reply starts without the CLI's start-up and transcript load, a second or two each
time. The process is started as the chat opens (here, or on the phone), so the first reply skips the
start-up too, and when the model, effort, mode, fast mode, working directory, memory or conversation
changes (`/model`, `/effort`, `/mode`, `/fast`, `/cd`, `/remember`, `/new`, `/session`) its replacement
starts at once, while the next message is being typed; a change made during a reply takes effect
after it, and the replacement starts then. The first reply after an idle spell starts a fresh one.
`keep_alive_s = 0` starts one per turn, as before. Voice task workers always run one task per process.
Auto mode is `--dangerously-skip-permissions` with `denied_tools` enforced by Claude Code's deny rules;
plan mode is Claude Code's own `--permission-mode plan`, and the plan arrives over the control channel as
an `ExitPlanMode` permission request that Vision turns into the approval selector.

Claude can also ask *you* things: its `AskUserQuestion` tool (always on when any tool is allowed) opens a
real selector in the terminal, like Claude Code's own — single or multi-select, several questions at
once (←/→ or Tab between them), 1-9 to pick, Space to tick, Enter to confirm, or type your own answer in
the box. Esc dismisses it and Claude carries on without the answers. The answers travel over Claude
Code's stdio control channel (`--input-format stream-json --permission-prompt-tool stdio`); Codex and
Grok have no equivalent.

GPT turns normally use Codex app-server, streaming messages, command output and tool activity while retaining
Codex's native thread IDs. `[codex].transport = "exec"` uses `codex exec --json` instead. In app-server
mode, if a saved thread cannot be resumed, Vision reports the error instead of silently starting a
conversation without its history. Codex does not have Claude's per-tool allow/deny interface, so the modes map to its sandbox: plan mode is `read-only`, auto
mode is `danger-full-access` unless `[codex].sandbox` names `workspace-write` or `read-only`.
`denied_tools` is included as firm model guidance but cannot be mechanically enforced by Codex.

Codex's progress messages stream into the conversation before and between tool calls, and a running
command's output is available on its tool page. Grok's short tool announcements are still held back and
dropped when a tool call follows; longer messages and final text are shown.

Grok turns run through `grok --prompt-file --output-format streaming-json --resume <id>`, passing
Vision's persona via `--rules`. Auto mode is `--always-approve` with Grok's kernel sandbox (`off` unless
`[grok].sandbox` names `workspace`, `read-only` or `strict`); plan mode is the read-only sandbox.
`denied_tools` are passed as `--deny` rules, which Grok does enforce. Headless Grok cannot show
AskUserQuestion or ExitPlanMode, so those tools are removed for Vision turns.

Neither brain can spend another subscription behind your back. A turn's shell gets fake `claude`,
`codex` and `grok` commands first on its PATH (`~/.local/share/vision/shims/`, they print "blocked by Vision" and
exit 1), the other providers' CLIs are pointed at an empty config dir (`CODEX_HOME` / `CLAUDE_CONFIG_DIR` /
`GROK_HOME`) so they have no credentials even if the shim is bypassed, and the default `denied_tools` also lists
`Bash(claude:*)`, `Bash(codex:*)` and `Bash(grok:*)`. The persona tells the model to point you at `/model` instead of
trying. Unless you say otherwise, cross-provider work is always an explicit `/model` switch.

### A chat's agents

For a job that takes long, or that should go on beside the chat, the model starts an agent of its own from its shell
(`vision/crew.py`; ask for it, or it does so by itself for big, separate pieces of work):

```
vision agent "what to do" --title "short name" [--read | --here | --dir folder] [--model m] [--effort e]
vision agent --continue <id> "one more thing"
vision agent --list | --merge <id> | --stop <id> | --close <id>
```

It works in `vision serve`, not in the reply, so the chat stays free: it goes on when the reply is over and when Vision
restarts, and when the plan's usage runs out it waits for the reset, on the same login. Its report comes to the chat as
a message of its own, which the model reads and answers. It gets the task it is given and nothing of the conversation, it
can't start agents itself, and it never pushes or publishes anything. One that asks to is allowed that command only by a
yes of yours, passed on by the model in a reply to you, never by one the model gives by itself. Four work side by side in
a chat; the rest wait.

In a git repository it works in a copy of the last commit, on a branch of its own (`vision/agents/<title>-<id>`), so two
agents can't get in each other's way. The model merges that branch into your folder once it has looked at it, or leaves it
to you when you want to see it first. Files it made for you that git ignores (a build, a PDF) are moved into your folder
with it. One that couldn't finish can be merged too, when it had committed something. `--read` is for one that only looks,
`--here` for one that must work in this very folder; without git, or with the disk nearly full, it works in the folder
too. Closing an agent, or the chat, takes its copy away and leaves everything it hadn't merged on its branch, what it
hadn't committed too.

In the desktop app they're in the chat's **Agents** card with Claude's own subagents (which are quicker to start, and end
with the reply): what each is doing, how long it has been at it, a **Stop**, and a **Merge** once there's work to bring in.
**See the changes** opens its report and the files it changed. There's no message box there: say it to the chat, which
passes it on. The sidebar shows a chat whose agents are at work, and **All activity** lists them all.

**On another subscription.** Take a provider's rule off the never-allowed list (**Settings › Permissions**, or
`denied_tools` in config.toml: `Bash(codex:*)` for the ChatGPT plan) and a chat may put agents on it when you ask for them
("give two of these to Codex", `--model gpt-6-astra`). The shell of such a chat has that provider's own command and login
back; the other providers stay blocked, and so does everything in a project, whose threads each have a model of their own.
Without the rule taken off, `vision agent` refuses; plan mode never offers it. A chat takes the change from its next message.

In a chat the terminal runs by itself (no `vision serve` behind it) `vision agent` works the task as a background command
and prints its report as the output.

Grok can only be opened together with Codex: a list that still blocks Codex gets Grok's rule added back, for
lists saved before Vision had Grok.

### Conductor

One chat is always there, at the top of the list: Conductor (`vision/conductor.py`). Ask it for anything in any of your
projects. It answers small things itself and hands the rest to agents (above), each in the project it is about, so it is
free for the next thing you say while they work. When one is done it checks the result against what you asked, sends it
back if something is missing, and only then tells you. In between the chat keeps you posted by itself (below).

`vision serve` makes the chat at its first start, without running a model. It is an ordinary chat otherwise: it runs on
your default model until you pick another with `/model`, with the same permissions, and its agents run on its model. It
can't be closed, renamed or unpinned, and there is only ever one.

```
vision conductor                       # open it in this terminal
vision conductor status [--all]        # what needs you, what is at work, what is done
vision conductor places [words]        # the projects it knows
vision conductor place add <folder> [--name "Website"] [--about "one line"] [--also "the shop"]
vision conductor place forget <name>
vision conductor decide "Dates are written day first" [--place Website]
vision conductor forget <id>
vision conductor updates [everything | points | end] [--job <id>]   # how much you hear while a job is at work
vision conductor chats | read <chat> | message <chat> "…"
vision conductor computers             # where it lives, and the other computers it works on
vision conductor link <address> | unlink <computer>
vision conductor run <computer> [--dir <folder>] "<command>"
vision conductor copy <computer>:<file>      # and `copy <file> <computer>` the other way
```

None of these runs a model (a message to another chat is answered there, of course). They are mostly for Conductor
itself, which uses them from its shell, but they are yours too.

**What it keeps.** Its notebook is in `~/.local/share/vision/conductor`: the projects, the work it handed on and how that
ended, what you decided, and the questions still open. Vision writes it, not the model, and a short piece of it goes with
each message, or a line when nothing in it has changed since the last one, so "where are we?" is answered right after a
restart, or once the conversation has been compacted. It finds the projects in the folders you have had chats in, takes
the line about each from its README, and looks beside those folders for a name it doesn't know. When the conversation
grows long it is compacted by itself, while nothing is going on.

**Keeping you posted.** The reply that starts a job has a card under it that shows what the job is on right now and for how
long, that Conductor is checking the result or has sent it back, and at the end how it went. At a turning point the agent
says so itself, and that appears in the chat as it happens: "Found the cause: the login expires a minute too early", "The
fix is in, now the tests", "2 tests failed". When a job has said nothing for ten minutes, Vision says what it is on and how
long it has been at it, and then less often. None of this makes your phone buzz, and none of it is a turn of Conductor's: no
model runs for it, and it stays free to talk to you (`vision/posted.py`).

How much of it you hear is **Updates on jobs** under All computers in the phone's Settings, Settings › Conductor in the desktop app and the
browser, `vision conductor updates`, or `updates` under `[conductor]` in config.toml: everything (each new step as well), turning points (as it is from the start), or only the end.
For one job, tell Conductor: "keep me posted on this one", "quiet until it's done". The card is there either way. An agent
on a provider whose words Vision can't follow while it works has no turning points to tell; its card and the word after ten
minutes are there all the same. One on a linked computer needs a Vision there that can do this too.

**Merging is yours.** What an agent of Conductor's made in a git repository waits on its branch until you press **Merge**
or tell Conductor to merge it. In a turn you didn't start (a report coming in, a scheduled prompt) Vision refuses it the
merge. An agent that finished but left changes uncommitted is sent back once to commit them before anyone looks.
Pushing, installing and deploying stay off for its agents too: one that asks to is allowed that command only by a yes of
your own, given to Conductor or to the agent in an app, never by one Conductor gives by itself.

**Questions.** What only you can decide comes as a question with buttons, which waits as long as you like and survives a
restart; answer with a button or in words. The chat stays free meanwhile.

**On a call** the one that talks to you has no shell, as in any chat, but it has the same notebook: ask it where things
are, have it start something in one of your projects, pass a word on to a job, answer an open question or put one away.
What it starts is a job like any other, on Conductor's model unless you name one, and Conductor checks it when it is back.
What a call can't do is merge, push or publish, note a decision or add a project: press **Merge**, or write it in the
chat. Typed messages work the same way while the router is on (`[router] mode = "on"`); reports still go to Conductor
itself.

**Notifications.** One when something is done, one when it is stuck and one when it asks you something, a switch of its
own among the kinds a phone can turn off. What a job says on the way never makes one. Work that ends together is told
together. If the checking itself fails (the plan's usage ran out, say), the plain line goes out instead: which agent,
and how it ended.

**What is going on.** `vision conductor status`, and Activity in the apps, show it at any time: what needs you, what is at
work and what is done, along with other chats that are replying or wait for you, their agents, and your watches,
reminders and scheduled prompts. In the desktop app Ctrl/Cmd-J opens Conductor and Ctrl/Cmd-Shift-A shows or hides
Activity beside it; on the iPhone it opens from the strip under the chat's title.

**What a job is doing.** Open a job in Activity to follow it. Its page shows the last things its agent said it was going to
do and, under each, the commands, files and searches that came of it, with what runs right now last. **See the whole
session** opens all of it as a chat reads, from what Conductor asked for to the last call: a call opens to the command and
what came back, an edit to its lines. It goes on live, and a message from there goes to the agent. This is read from the
session file Claude Code or Codex keeps anyway (`vision/worklog.py`), so nothing extra is recorded, a job that ended can
still be read, and no model runs for it. Agents on other providers show what they said and the last calls they
reported. For a job on a linked computer the file is read there, which takes a Vision that can do this on that computer
too; until then the page has only the agent's words and says which computer to update.

**Several computers, one Conductor.** With Vision on more than one computer, link them: Conductor then lives on one of them
and works on all. Pick the one that is usually on. In the iPhone app that is **Conductor** in Settings, under
All computers, in the desktop app and the browser Settings › Conductor. They ask when you add another
computer, and until it is set up a line under Conductor in the list of chats and a card in Activity lead there; put one
away and neither comes back. In a terminal it is `vision conductor link <address>` on the computer Conductor is to live
on, with the address and the token `vision pair` shows on the other one. From then on:

- It is the same chat whichever computer an app is connected to. The other computer's Vision passes it on, so nothing has
  to be switched, and there is one list of what needs you and what is at work.
- It knows the projects of all of them, and a job runs where its project is, with that computer's own logins and rules, on
  its own models where the one Conductor runs on isn't set up there. Its report, its questions and **Merge** come back to
  the one chat. A project that is on two computers is listed with both: Conductor takes the one you worked in last and says
  which, or you say "on studio".
- A computer that is off is no error. Conductor says so, and what you ask for there begins when it is back. What was already
  at work there goes on without the connection, and is reported afterwards.
- What the other Conductor had decided and was still asking joins it. That one steps back with its conversation and notebook
  as they are, and **Unlink** brings it back, on either computer and also while the other is off. Jobs on that computer are
  its own again; one that was still waiting to begin there is listed as never started.

You approve the link once, and only you can: no chat can link a computer. What it means is that Conductor can start
agents, run commands (`vision conductor run`) and fetch files on the other computer. The rules for what is asked first
or never done are those of both, for a file the ones about reading it, and merging stays yours. The computer where
Conductor lives connects to the other one with a key made for this alone, which ends with the link; your pairing token
is used once and not kept. They have to reach each other, over the same network or Tailscale, and both need a Vision
that can do this.

To do without it, set `enabled = false` under `[conductor]` in config.toml and restart Vision. The chat goes from the
list; its conversation and notebook stay on disk, and are there again when you turn it back on.

### Several accounts: more logins, and API keys

A provider's CLI knows one login. Vision can keep more beside it (`vision/accounts.py`), and each chat runs on
the one picked for it, so two chats can spend two plans at the same time:

- **Another login** of Claude gets a config folder of its own (`~/.local/share/vision/accounts/claude/<id>`),
  which Claude Code is pointed at with `CLAUDE_CONFIG_DIR` for that account's turns: the way Claude Code
  documents for staying signed in to several accounts. The folder holds only the sign-in. Sessions, settings,
  skills, plugins and `CLAUDE.md` are links back to `~/.claude`, so it is the same Claude on another plan and
  a chat's session can be resumed after a switch (`--allow-account-switch`, Claude Code 2.1.341 or later; an
  older one starts a fresh session from the transcript).
- **Another login** of Codex works the same way, in a folder of its own that `CODEX_HOME` points at. It shares
  `~/.codex`'s sessions, `config.toml`, `AGENTS.md`, skills and Windows sandbox, so a chat keeps its thread after
  a switch; if the new account can't carry the thread on, it starts a fresh one from the transcript.
  Each account offers the models its own plan has: a chat moved to one without its model carries on with that
  account's first, and says so.
- **An API key** runs Claude Code on `ANTHROPIC_API_KEY`, billed by the token, in Claude Code's own folder.
- Paste any key and its prefix says whose it is: `sk-ant-api…` becomes a Claude account once Anthropic has
  listed its models with it (nothing is billed); `sk-or-…`, `gsk_…`, `xai-…` and other `sk-…` keys become
  that hosted API's `[providers.<name>]` table, a tab of its own in `/model`.

The login Claude Code already has is the account `main`, and nothing changes for it: an install that never
adds an account behaves as before. A key in `$ANTHROPIC_API_KEY` is what `main` runs on, as it always has;
a chat on a login you picked never sees that variable, so it can't be billed to the key by accident.

`/login` in a chat picks its account, `/login add` signs in to another (the browser opens on the computer),
and `/login <key>` adds a key. In the desktop app the model menu names the chat's login under the tabs and
opens the accounts from there, and Settings › Accounts lists them, sets the one new chats start on, and has
the box a key is pasted into. The iPhone and Android apps have the same two places, in the model sheet and in
Settings; only signing in to another login is left to the computer, where the browser opens. A chat keeps the
account it started on when the default moves.

When a chat's account runs out of its plan's usage and the provider has another, Vision asks before moving
the chat to it and sends the message again; it never moves unasked, since a key bills by the token.
`accounts.json` (mode 600, beside the accounts folder) holds the keys and each provider's default.

### Choosing providers, adding your own

`[providers] enabled` in config.toml says which providers `/model` offers, in that order; `/providers`
picks them (a multi-select: Enter ticks, Enter on Submit saves), or name them outright
(`/providers claude local`). A provider that is on but not set up here (its CLI missing, its server not
answering) still shows in `/model`, as one row that says how to set it up, and a chat whose saved model
can't run here starts on the first provider that can and says so. Leave the `enabled` line out to offer
everything, including servers you add.

Any OpenAI-compatible chat server is a provider of its own: Ollama, LM Studio, vLLM, another
llama-server, OpenRouter, a hosted API. Add a table under `[providers]`:

```toml
[providers.ollama]
base_url = "http://localhost:11434/v1"
label = "Ollama"            # the /model tab (default: the name capitalised)
context = 32768             # tokens; the conversation is trimmed to fit

[providers.openrouter]
base_url = "https://openrouter.ai/api/v1"
api_key_env = "OPENROUTER_API_KEY"   # or api_key = "…"; sent as a bearer token
models = ["anthropic/claude-sonnet-4.5", "google/gemini-2.5-pro"]   # else the server's /models
```

It runs exactly as `[local]` does (`vision/local.py`): Vision talks to it directly and runs the model's
tool calls itself (Bash, Read, Write, Edit, WebSearch, WebFetch), nothing goes through a CLI, and it can
be the voice conversation model too. Its models show in `/model` as `<name>/<model>` (`ollama/qwen3`),
so two servers' names can't clash, and the model id after the slash is what the server is asked for.
Its conversations list under their own `/session` tab. A table Vision can't use (a built-in name, no
`base_url`, a `type` other than `"openai"`) is skipped with a note at start-up.

`[local]` is the same kind of provider, built in, with a shorter name: its models stay bare in `/model`,
under the names the server reports. Point `[local].base_url` at any OpenAI-compatible server on any OS:
llama.cpp (`llama-server -m model.gguf --port 8080`, then `http://localhost:8080/v1`), Ollama
(`http://localhost:11434/v1`) or LM Studio (`http://localhost:1234/v1`), and set `[local].context` to the
model's context size. Effort `high` turns thinking on for models whose chat template has the switch.

An agent that speaks ACP (the Agent Client Protocol, JSON-RPC over stdio: Gemini CLI with
`--experimental-acp`, and others adopting it) is a provider too, with `type = "acp"` and the command:

```toml
[providers.gemini]
type = "acp"
command = ["gemini", "--experimental-acp"]
models = ["default", "gemini-2.5-pro"]   # optional; "default" is the agent's own
model_flag = "--model"                    # how a named model is passed, if the agent takes one
[providers.gemini.env]                    # optional, set for its turns
GEMINI_SANDBOX = "false"
```

Vision starts the command, opens or resumes a session, and shows its text, tool rows and thinking
the way it shows Grok's agent mode (`vision/acp.py`, on the same transport). The process is kept
from one turn to the next (`keep_alive_s` under `[brain]`, as for Claude and Grok's agent mode),
rather than started again, with the whole conversation replayed, for every turn. The agent
brings its own tools; Vision answers its permission prompts, approving everything `denied_tools`
doesn't rule out and refusing writes in plan mode, and says what it refused when the agent then
ends the turn. Plain ACP has no rules channel, so the persona leads the first prompt of a fresh
session; no way into a running prompt either, so a message sent mid-reply queues for the next turn.
Vision keeps its own transcript of every agent session (in the local-sessions folder), so `/session`
lists them and a session the agent has lost carries its history into a fresh one. The command is
blocked inside every other provider's turns, like the built-in CLIs. `vision provider add gemini
--command "gemini --experimental-acp"` writes the table. Built against the protocol's standard slice
(tests/fake_acp_agent.py); not yet run against a real agent.

The first `vision` on a machine that has never held a chat goes through `vision onboard` by itself, a
chain of short steps (`vision/onboard.py`):

1. **Your providers.** The setup below. With a provider already working (Claude Code was signed in
   first) nothing is asked: it says which and moves on.
2. **You.** What to call you (`address_user_as`) and auto or plan mode (`mode`).
3. **Voice.** Offered where the machine can run it in real time (Apple Silicon, or an NVIDIA card),
   left out anywhere else; `vision voice setup` is the same offer later, and the chat's voice commands
   point at it until the voice is installed. Once it is installed, `vision voice check` runs: Vision
   says a line and asks whether you heard it, listens to one and shows what it made of it, then waits
   for its name. A check that fails offers the other speakers or microphones once and saves the pick
   (`[voice] output_device`, `[listen] input_device`); a missed wake word fails nothing.
4. **Your phone.** Optional: it installs the `serve` extra and the background service after a yes to
   each, shows the pairing code and waits for the app to connect.

Each finished step is recorded in `~/.local/state/vision/onboarding.json`, so leaving with Ctrl-C
resumes at the step you left. Without a provider that can answer, it stops at step 1 and no chat
opens. `vision onboard` runs all of it again with what is saved as the defaults, and
`VISION_NO_SETUP=1` (or no terminal) skips it.

`vision providers` (also `vision provider setup`) is the guided way in, and the way to change things
later: a tick list of every provider, ticked when it's on, plus the servers found running on their usual
local ports (Ollama 11434, LM Studio 1234, llama.cpp 8080, vLLM 8000) and rows to add a model server,
an API key or an ACP agent. Ticking one sets it up: a CLI is installed and signed in on request (each
CLI is asked whether it is signed in, so the sign-in is skipped when it is, checked again after it
has run, and offered once more when it did not take), a found server is added with no questions, an API
starts from a preset and asks only for the key (taken from its environment variable when that is set,
else pasted and kept in config.toml, which is then made readable only by you). Unticking switches one
off and keeps its settings. It ends by asking which model to start on, when something is new or the
old default went away. A provider that can't answer yet (a CLI that is signed out, a port that
answers but lists no models) is never the one it starts on. The same goes for `/model`: a server
counts as there when its `/models` gives a list or asks for a key, so some other program on
`localhost:8080` is not taken for the local model. `vision provider add` asks the same questions
for one server (name, URL, key variable), checks the server lists its models, and writes the table; `vision provider list` shows every provider with whether it is on and set
up here, `vision provider remove <name>` takes a table out. With nothing set up at all, a new chat says
so and points at the CLIs' installers and `vision provider add`.

A provider with its own protocol can come from a package: a `vision.providers` entry point that is a
`vision.providers.Provider` (or a callable returning one or a list), giving its brain class and the
hooks it supports; `pip install` it and it appears in `/model`, `/providers` and `vision provider list`
(`source = "plugin"`). The registry is documented at the top of `vision/providers.py`.

The phone draws every provider the machine's way (`GET /providers`: label, SF Symbol, tint, whether it is
on and ready), so a server added on the machine gets its own look on the phone without an app update.

All three CLI providers work in the directory where you launch Vision (or `[brain].workdir`). Install and log in
to the provider you want with `claude`, `codex login` or `grok login`; `vision doctor` checks all three
(version, login, and subscription usage; `--no-usage` skips the usage tables).

`vision --version` (or `vision version`, `/version` in chat) lists Vision's version (its last number is the
count of commits, so it goes up with every change and is never bumped by hand) and the commit it runs
(`0.1.0 · ac67334 · 2026-12-07`) next to the installed Claude Code, Codex and Grok CLI versions, with an update
column (`up to date` / `2.1.280 available`; for Vision itself, `available · vision upgrade`); name one
or more (`vision version codex`, `/version grok`) for a subset. The chat's bottom status bar shows the same for the
provider in use (`Claude Code up to date`, or `Codex 0.156.0 available · /update`); it is checked in the background
once every six hours, and again right after `/update`. Latest versions come from Claude Code's release feed, npm
for Codex, and `grok update --check` for Grok. `vision update` (or `/update`) runs each CLI's own updater — `claude update`,
`codex update`, `grok update` — and reports the before → after version; name one or more providers
(`vision update codex grok`, `/update claude`) to update only those.

`vision usage` (or `/usage` inside chat and talk) shows usage for the active model's provider; pass
`all` (`vision usage all` or `/usage all`) to show every provider together. Claude
uses Claude Code's own `/usage` report; Codex reads subscription windows from its local thread rollout;
Grok reads the grok.com weekly allowance (the shared SuperGrok pool). `--full` adds Claude's
contribution breakdown, or Grok's per-product split, when available.

## Remote (`vision serve`)

The server also hosts the [browser app](browser.md) at its root address. Sign in with the key or
pairing code from `vision pair`, then use the computer picker to connect to other Vision machines.
`vision web` hosts only the browser gateway, with no local brain; Docker packaging and NPM setup are
in the browser guide.

`vision serve` starts with no chat open. The phone can open a new chat with its first message or
the new-chat button. Use `--new` to open a fresh chat at startup, or `--continue` to reopen the
last conversation for the selected model's provider.

To pick up new code without cutting anyone off, restart it gracefully: `vision restart`, `r` in the
`vision serve` window, or `/restart` on the phone. It waits until every chat has finished its reply (one waiting for
its plan to reset doesn't hold it up),
then relaunches itself in the same window on the same port; the phone reconnects on its own and chats
come back from their journals. A message that lands in the last instant runs in the new process. `c`
clears the window.

`vision serve` puts the brain, ears and voice behind an HTTP + WebSocket server on port 8765
for a remote client (the **Vision Remote** iPhone app in `ios/`): text chat with streamed replies, dictation
through the machine's Whisper, replies read aloud sentence by sentence through the voice engine, AskUserQuestion
forms, model switching and resuming conversations. On the same Wi-Fi the phone talks to the machine
directly (the QR carries the LAN address). Away from home, Tailscale Serve (`tailscale serve --bg 8765`)
carries it to your own tailnet devices only, and Vision puts its https address in the QR; with
`[remote] host = "127.0.0.1"` nothing listens on the LAN at all. Tailscale Funnel or a Cloudflare Tunnel
publish it to the whole internet instead, so prefer Serve. Every request needs the bearer token in `~/.config/vision/remote_token`.

What keeps that token safe on a network you don't control:

- **It never crosses the Wi-Fi in the clear.** Before an app sends it to an `http://` address, whatever answers there
  has to prove it holds the key, without being told it (`POST /prove`: a random number comes back signed with the key).
  On someone else's Wi-Fi the machine at your computer's address can't, and gets nothing. With the proof comes, signed
  the same way, a second port (`[remote] tls_port`, 8764) where the same server answers over HTTPS with a certificate the
  computer made for itself, and that certificate's fingerprint: the app goes there, to exactly that certificate, so
  neither the key nor your chats can be read or changed on the way. The certificate lives beside the config
  (`tls_cert.pem`, `tls_key.pem`); nothing needs renewing. The phone apps, the desktop app, the website and
  Conductor's links between computers all dial another computer this way.
- **Each phone has a key of its own.** An app trades the pairing key for one the first time it connects
  (`POST /devices`) and keeps only that. `vision devices` lists them with when each last connected, and
  `vision devices --revoke <id or name>` takes one away: a lost phone is cut off without pairing the others again.
  `vision serve --new-token` changes the pairing key itself, which phones with their own key don't notice.
- **Keys stay out of what Vision writes down.** A key pasted into a chat, or printed from a file by the model, is
  taken out of the chat journals and tool records (`[key removed ····abcd]`). The API keys in `accounts.json` and
  the devices' keys are not in those files either: Windows seals them for your user, and a Mac keeps them in your
  login keychain (listed under "Vision"), so a file printed into a chat or copied into a backup shows no key. On
  Linux the files are private to your user.
- **The phone does only what you would.** `vision phone open` opens an app by name or a web address, never another
  app's link; `vision phone shortcut` shows a Yes / No in the chat before a Shortcut runs (`[phone] shortcuts`:
  `"ask"`, `"allow"` or `"off"`).

`vision serve` prints the address, the token and a QR code
the app scans to pair (`vision pair` shows it again, and so does the desktop app: Settings › Computers ›
Pair a phone, where **Use Tailscale for anywhere** runs that `tailscale serve` for you when the code
would only work on this Wi-Fi); the code also carries the computer's name, which is what the app lists the
connection under. A phone can be paired with several computers: each sends it notifications, their chats
share the drawer (labelled with the computer), and a chat can be handed from one to another with
**Continue on** in its long-press menu (see `ios/README.md`, "Several computers"). `p` in the `vision serve` window shows the code again, and `vision pair` shows it
for a server with no window.

The speaker under a finished reply in the app reads that reply aloud; tap it again to stop. The server cuts
the reply into speakable pieces (`POST /speak/pieces`: markdown and links reduced to their words, each code
block said as "Code skipped") and the app asks `POST /speak` for each piece's audio while the one before plays.
With `[voice] enabled = false`, or if the computer's voice fails part way through, the phone reads the rest
in its own voice: the best one installed for its language (the enhanced and premium ones are downloaded in
Settings › Accessibility › Spoken Content).

Settings › Voice in the desktop app sets the voice up where it isn't yet: it names the graphics card and the
download, shows how far it is, and Vision restarts by itself once the voice is in and every reply has finished
(`GET`/`POST /voice/setup`, `POST /voice/setup/stop`, `voice_setup` frames; `vision/voicesetup.py`). It runs what
`vision voice setup` runs, on the computer Vision is on, so it works from another computer's window too. Stopping it
keeps what it downloaded.

The desktop app's mic button, by the paperclip, dictates through the same Whisper: hold it (or Ctrl+Shift+Space,
⌘⇧Space on a Mac, or the keys picked in Settings › Shortcuts) and talk, and the words appear in the composer as
you say them, to read over before Return sends them. A click starts it and the next click stops it; Return while
talking stops it and sends; Esc takes the words back out. The app listens to the microphone itself (macOS asks
once) and keeps sending what was said since the last pause, a 16 kHz mono WAV, to `POST /transcribe?preview=1`,
then once more without `preview` when that stretch ends. Previews need Whisper on a GPU; without one (409) the
words come a phrase at a time, at each pause. The button shows only
when the computer has a voice extra installed (hello `transcribe`) and is greyed while the voice is off, when
`/transcribe` answers 503.

The button after it starts voice mode, a call in the chat on screen as on the phone: just talk, and when you
stop your words go in as a spoken turn (`message` with `voice`, `talk` and `speak`) and the reply is played a
sentence at a time from the `audio` frames. Talk over Vision and it stops (the reply too, once it has begun);
typing is answered out loud as well. During a call the bar shows mute, where the call is and ✕ to hang up,
which sends `hush`; opening another chat hangs up too. Where the web view has no echo canceller the call is
half duplex: nothing is heard while Vision talks.

The desktop app notifies when a reply finishes or a chat asks something while its window isn't in front.
Settings › Notifications has a switch for each, the system's message sound,
and quiet hours: every day between two times nothing notifies, while the sidebar and the tray still keep
count. It also says whether the system lets Vision notify (with a button to ask) and sends a test. Reminders
are notified by the computer Vision runs on (and a paired phone), not the app. Settings › Shortcuts lists
every key the app answers to; the menu's are fixed, the dictation keys can be changed there.

The iPhone app's Settings › Notifications does the same for the phone. It says whether iOS lets Vision notify
and sends a test. It has a switch for each kind a computer sends (reminders, scheduled tasks, chats waiting on
you, watchers and goals, scouts, Conductor, and long replies: one that took 20 seconds or more, off unless turned on), how long a
waiting chat waits before the phone is told (else `[push] ask_after`), whether those break through a Focus (Time
Sensitive), whether the words show on the Lock Screen (hidden, the buttons go too), quiet hours (delivered silently,
or held and sent when they end, reminders and watches too, waiting chats let through or not; held ones are kept in `push_held.json`
beside the phones, so a restart in the night loses none, and any held over a day are dropped), the chats' Lock Screen card, and, with
several computers paired, which of them may notify. The choices travel with the phone's push registration to
every computer it is paired with (`prefs` in `POST /push/register`, kept in `push_devices.json`), which sends
accordingly; a computer on an older Vision ignores them. How loud a notification is travels sealed and the
phone's notification extension applies it, since the relay rebuilds what Apple carries.

A chat that has been at work for 20 seconds puts a **card** on the iPhone's Lock Screen and in its Dynamic Island (a
Live Activity): its name and how long it has been at it, how many agents it has at work, "Needs you" with the question
when it asks one, and the reply when it is done, cut at the end of a sentence where not all of it fits. Its buttons work
in place, after Face ID on a locked phone: a command it wants to run has Allow and Deny (one too long to show whole has
none: read it in the app), a question with a few short answers has those, and a chat at work has Stop. A finished one has
Reply and Read aloud, which open the app. A tap elsewhere opens the chat; several at once are a line each. Finished, it stays in the Dynamic Island for three minutes and on the Lock Screen
for fifteen. It follows every chat on the computer, a terminal's and Conductor's too, with the app shut as well where
notifications are set up; scheduled prompts aren't on it, as they have a notification of their own. The names and the
words travel sealed, like a notification's. With **Show what it says** off in Settings › Notifications it says only how things
stand, and **Chats on the Lock Screen** there turns it off.

The app has Home Screen and Lock Screen widgets. **Vision** shows what needs you first, with the same buttons as the card
(Allow, Deny, a question's answers), then what is at work and what was done in the last day, over every computer the phone
is paired with. The large size lists them all, with voice and a new message a tap away and what is coming up at the foot;
the Lock Screen has a strip and the line over the clock ("1 needs you · 2 working"). **Usage** is a ring for each
subscription's session with its week inside (the small one shows the one you pick; on the Lock Screen a ring for the
session). **Next Up** shows the next reminders and scheduled tasks, where a reminder can be ticked off or put an hour later.
**Computers** shows each paired computer, how many chats it has at work and its CPU; the small one shows the computer you pick
with its memory and disk too. **Message Vision** and **Talk to Vision**, on the Lock Screen, open the app with the keyboard
up or a voice call started; Message Vision is a Control Center button as well. They follow light and dark, and the
tinted and clear Home Screens. The widgets ask the computers themselves (`GET /widgets`, one small answer, usage read again
at most every five minutes) about every quarter of an hour, whenever a notification comes, a button on them is pressed or the app
has been used, through the pairing the app shares with them in its keychain group; when a computer can't be reached they
keep its last answer, marked "as of".

The desktop app has the same two pages. **Usage** (View › Usage, Settings › Accounts › Show, or a click on the composer's
context ring) is a sheet with a bar per subscription window and when it resets beneath, amber from 75% and red
from 90%, plus any banked resets with a Use button that asks once more first; it reads `GET /usage` again each time
it opens. **Coming up** (in the sidebar, or View › Coming Up) lists the reminders and scheduled prompts, each with
how it repeats and when it next runs, a switch to pause it, Run now and Cancel, and follows `scheduled` frames as
they change. Its short form adds one: a reminder (the words come back as a notification) or a prompt sent into a
chat you pick, or into one of its own, once on a day this week, every day, on weekdays or every week. A chat that
has a prompt to run shows when that is next in its row and at the top of the chat. A scout's own schedule stays
with the scout (Edit scout).

**Several computers in the desktop app and the browser** are one window. The sidebar holds the chats of all of them, the
latest first, each with the computer it runs on, and a click opens any of them: nothing has to be switched first. What a
chat on another computer is doing shows in its row, and its finished replies, questions and reminders reach you as the
others do. **Coming up**, **All activity** and **History** cover every computer too. Computers whose Conductors aren't
linked have a Conductor row each.

A new chat's folder button says where it will run ("laptop / vision-ios"): its menu picks the computer, then a folder there.
At the foot of the sidebar is the list of computers with how each stands, and **+** adds one. A click on one opens its
settings; more than four fold. Chats on a computer that is off stay in the list, by the titles the window last saw, and
open as soon as it is back; until then the page says when it was last seen. The window holds one connection, to the
computer whose chat is open, and looks in on the others every few seconds (`GET /health?rows=1`, only what a list shows).

**Settings in the desktop app and the browser** is a page over the whole window; Esc, or Back to chats, returns to the
chat. Its list has two parts. *This app* is what the window you look at keeps for itself: how it looks, notifications,
shortcuts, the computers it knows, updates. *Settings for* is what a computer keeps, for every app that uses it: new
chats, Conductor, the voice, memory, permissions and accounts. With more than one computer paired, the menu there picks
which one those pages are about, and a computer that is off is listed as offline. What only works at the computer itself, signing in to an account or hearing its voice, isn't offered for
another one.

Search settings (Ctrl+F or ⌘F while Settings is open) looks through every page at once, and what it finds can be changed
right there. Settings › General has what makes the window easier to see and use: the size of its text, **Higher contrast**
and **Less motion**. The last two follow your system until you change them. Everything in Settings can be reached and
worked with the keyboard, and has a name for a screen reader.

A chat started from the phone or the desktop app begins on the saved default model (`/default`), in
`[remote] new_chat_folder` (empty: `[brain] workdir`, else the folder `vision serve` started in) and in
`[remote] new_chat_mode` (empty: `[brain] mode`), so the terminal's own start is left alone. The desktop
app's Settings › New chats and the computer's page in the iPhone's Settings set them (`GET`/`POST /defaults`, `{model?, effort?, workdir?, mode?}`); the
folder button by the message box still picks another folder for one chat. Its Settings › About and updates shows the
app's version and the computer's, looks for a newer app, and when the computer's Vision is out of date runs
`vision upgrade` from there (on this computer) or shows what to run (on another, or for a checkout).

`vision service install` keeps `vision serve` running in the background, now and at every login, so
the phone finds Vision whenever the computer is on: a systemd user unit on Linux
(`~/.config/systemd/user/vision.service`, logs in `journalctl --user -u vision`), a launchd agent on
macOS (`~/Library/LaunchAgents/com.vision.serve.plist`, logs in `~/.local/state/vision/serve.log`). No
root. It runs with the PATH of the shell that installed it, so it finds the same provider CLIs.
On a Mac, `vision serve` (in a terminal or as the service) also keeps the computer from sleeping while it
runs, through `caffeinate -s`, since a sleeping Mac is one the phone cannot reach: the display still
sleeps on its own schedule, and the hold applies only on AC power, so a Mac on battery sleeps as usual.
`vision service status` and `vision service remove` do what they say. A second `vision serve` on the
same port says the first is running instead of failing on the port. A service started while a
`vision serve` in a terminal holds the port waits and takes over when that one stops; `status` says
`waiting` until then. The API lives in `vision/server.py` if you want to write your own client.

Agents, scheduled tasks and replies run inside `vision serve`, so they stop while the computer sleeps. The
server notices a suspend when it wakes (the wall clock moved on and the monotonic clock didn't:
`vision/sleepwatch.py`) and tells the apps: a `slept` frame with when it went to sleep and woke, and the last
day's sleeps in every `hello` (`asleep`). The desktop app's All activity board says so, so a thread that stalled
overnight doesn't look stuck. For agents that keep going around the clock, run `vision serve` on a computer
that stays on and connect to it from the others.

Vision says when it is out of date. It runs from a git checkout (the installer makes one), and every
hour it asks the remote whether the branch checked out there has a commit this one does not carry
(`vision/selfupdate.py`; nothing is downloaded, and a remote that wants a password or can't be reached,
a detached HEAD or a working copy's branch the remote doesn't have means no answer). An installed Vision
whose branch is gone from the remote (merged and deleted) counts as out of date, and `vision upgrade`
moves it to the remote's main branch first. A Vision installed on a computer without git has no history to
compare, so it says 0.2.0 and can't see updates (the desktop app's About says why): install git, then run
`vision upgrade` in a new terminal, and the installer turns it into a checkout. On Windows the installer and
the desktop app's first run offer to install Git for Windows themselves. The terminal then shows one note a
session, `Vision update available`, with what to run: `vision upgrade` for an installed Vision (it runs
the installer, then restarts `vision serve` once every chat has finished replying; a Vision older than
this command is updated by running its installer again and `vision restart`), or
`git -C <folder> pull && vision restart` for a checkout. `vision serve` tells the phone (hello `update`,
then an `update` event as soon as the answer changes), which shows it in Settings and says so in a
toast over the chat, once a day while it waits. The computer's page in the iPhone app's Settings has an Update button for an
installed Vision (`POST /update`, `server_update` frames, hello `server_update`): the computer runs
`vision upgrade` itself, and restarts once every reply has finished. Separately, hello
carries `protocol`, one number for what the app and the server need from each other (`PROTOCOL` in
`vision/server.py`, `VisionClient.protocolVersion` in the app); a Vision that sends none is 1. An app
ahead of the server says the computer's Vision is out of date, in Settings and once in a toast; an app
behind says to update the app. The API lives in `vision/server.py` if you want to write your own client.

A `vision` chat open in a terminal on the same machine shows up in the app's chat list too (terminal
icon): the terminal announces itself on a Unix socket under `~/.local/state/vision/live/`, `vision serve`
picks it up, and what is typed on the phone runs in that terminal while its replies stream to both.
It leaves the list when the terminal quits, and closing it on the phone quits that terminal (`vision/link.py`).

The other way round, a chat started on the phone can be joined from a terminal: while `vision serve`
runs, `/session` in a `vision` chat gets a **Phone** tab listing its chats; pick one and the terminal
follows it (`vision/remote.py`). The server keeps running the conversation, what is typed in either
place shows in both, and the terminal's own chat drops out of the phone's list while it is joined.
`/model` and `/effort` switch the chat on the server; `/new` or resuming another session leaves it
(the phone chat carries on). Resuming a phone chat's session id the old way would give you a second
copy of the conversation; joining gives you the same one. The apps can do the joining for you: the
terminal button on a chat (the phone's, or the desktop app's title bar and **Chat › Open in Terminal**,
Ctrl+Shift+T) opens it in a terminal window on the computer with `vision --join` (`open_terminal`).

### Live preview

When a chat builds or changes a website, its model shows it beside the chat, from its shell:

```bash
vision preview http://localhost:5173   # a dev server on this computer (or just its port: vision preview 5173)
vision preview ./site                  # a folder of plain files, or one .html file: served as they are
vision preview                         # what this chat shows
vision preview --close
```

The desktop app and the browser show the site in a pane next to the conversation, with an address bar, back, forward,
reload, three screen sizes and **Select**. Select, then a click on the page, picks an element (Shift-click picks
several); it waits as a chip in the composer and goes with your next message, so "make this bigger" says what "this"
is. The model gets the element's tag, text, a selector that finds it, its classes and styles, and, where the page's
framework says so in development (React, Vue, Svelte, Astro, Angular), the component and source file. What the page
reports going wrong (script errors, failed loads, `console.error`) is counted in the bar; a click hands that to the
chat too. A dev server with hot reload refreshes by itself; a folder of plain files reloads when a file changes (a
stylesheet is swapped in without a reload); a server with neither is loaded again when a reply has changed files.

A preview has an address of its own: a port on the computer running Vision that answers exactly as the site does
(`vision/preview.py`). Same paths, so a page's absolute addresses, its service worker and its hot-reload socket work as
written. Three things differ from the site at its own address, and nothing else: it may be shown in Vision's frame
(`X-Frame-Options` and `frame-ancestors` are dropped), the one script that lets you point may run under the page's
Content-Security-Policy, and a request the page makes to another port of that computer (its API on `localhost:3001`) is
sent there through the preview, under the site's own address, with the browser's same rule about what the page may
read of the answer. Only sites on that computer are shown (loopback addresses), over plain HTTP.

The port answers only to Vision's frame. The desktop app asks for it under a private host name nobody else knows
(`<name>.localhost`); a browser trades a one-use ticket from the API for a cookie. A window on another computer reaches
it through Vision's API (`/previews/{id}/tunnel`), so it works over whatever already carries Vision: a LAN, Tailscale, a
tunnel. In a browser the preview needs the website open over plain HTTP (on your network or Tailscale): a page opened
over HTTPS can't hold a plain-HTTP frame, and says so.

Where the app's window isn't a website itself (macOS and Linux), a browser engine refuses a framed site its cookies,
so the preview keeps the site's cookies and gives the page its `document.cookie` from them: a login sticks there as it
does on Windows and in a browser, where the browser keeps them itself.

### Reminders and scheduled prompts

Ask in a chat ("remind me at six", "every morning at 7, tell me what broke overnight") and its model sets it from
its shell (`vision/scheduled.py`), or add one on the apps' Coming up page (the iPhone's has every paired computer's on one
list, and asks which computer a new one is for):

```
vision remind "call the dentist" --at 18:00        # the words back as a notification: no model runs
vision schedule "check the build and say what broke" --repeat daily --at 7am
vision schedule "look at the queue" --every 2h --from 9am --until 11pm
vision scheduled [--cancel <id>]
```

`--in 20m` is a delay and `--on tomorrow` (or a date) names the day; `--repeat daily|weekdays|weekly` repeats at
`--at` (a weekly one on today's weekday, or `--on monday`); `--every 30m|2h|1d` runs that far apart, between
`--from` and `--until` when they are given.

A scheduled prompt is a turn of the chat it was set in: one line there ("Scheduled: Morning brief") with the reply
under it, and the phone is notified with the reply. The model is told that it is the prompt you scheduled, that one
which repeats is done afresh each time, and when it runs late. One that falls due while the computer sleeps or
Vision is off runs once when it is back, however late (a reminder more than half an hour late is dropped instead).
A run is skipped while the last run of the same prompt is still under way in its chat, or waits there. A prompt with
no chat (set in a plain terminal, or "in a chat of its own" on the Coming up page) gets one at its first run and
keeps it; close that chat and the next run opens another, which the app says as you close it.

### Projects

**Scouts are on their way out.** An ordinary chat now does what a scout did: it starts agents that outlive its
reply ([A chat's agents](#a-chats-agents)) and runs a prompt by the clock (Reminders and scheduled prompts, above).
So no new scout is made: an app or a command that asks for one is told to ask in a chat instead. Each scout that
is left becomes a chat when `vision serve` starts, the way **Turn into a chat** does it (below): one that was at
work goes on as that chat's agents, and the schedule of one that was paused, retired or on call comes along
switched off. A scout retired before it ever ran stays in its folder. The desktop app has no Scouts section any
more; the phones still show an empty one until they follow. What this section says further down describes the
scouts that are left on a computer that hasn't been updated, and goes with them.

A project is a goal, a folder and standing instructions around one chat of `vision serve`'s. The
project's chat works in that folder and is told the goal and instructions on every turn, whichever
provider runs it. (Instructions that belong to a folder rather than a piece of work go in a
`.vision.md` there instead, see `/instructions` above; a project chat reads both.) On the phone, projects sit above the chats in the drawer: **New project** starts
one, a tap opens its chat (on the machine too, if it isn't open), and a long press archives it. From
a terminal:

```bash
vision project new "fix the flaky server tests" --dir ~/code/vision --instructions "never push"
vision project run <id>        # Run now, without changing the schedule
vision project list            # --all includes archived ones
vision project show <id>       # ids can be shortened to their first letters
vision project edit <id> --instructions "…"   # the chat takes it from its next turn
vision project open <id>       # joins the project's chat in this terminal
vision project archive <id>    # keeps the chat and schedule for when you resume it
vision project to-chat <id>    # turns the scout into an ordinary chat
```

**Turning a scout into a chat.** An ordinary chat can do what a scout does: it starts agents that outlive its
reply (`vision agent`) and runs a prompt by the clock (`vision schedule`). `vision project to-chat <id>`, or
**Turn into a chat** in the scout's ⋯ menu in the desktop app, makes one of the other. The scout's chat keeps its
conversation and is an ordinary chat from then on; its schedule becomes that chat's scheduled prompt, on the same
times, with the goal (and the standing instructions) as its words; its threads become the chat's agents under the
same ids, each with its branch and its copy of the repository, so work that waited for review now waits for Merge
on the chat's Agents card; and the model is told the goal, the instructions, the scout's rules and where its
memory is. Where the scout left merging to you (**Wait for review**), the chat's model doesn't merge that work
either. The schedule of a scout that was paused or retired comes along switched off: Coming up turns it on. A
scout that is working, or waiting for usage, is turned once it has stopped. It can't be turned back: the project
is retired for good and listed nowhere, though nothing in its folder is deleted (`threads.json` is kept as
`threads.moved.json`). Its rules were hard limits on a scout; in a chat they are instructions to the model.

Creating a scout leaves it idle. As on desktop, include the schedule in the goal, for example
`vision project new "Triage new issues every weekday at 9 AM"`. Use `vision project show <id>` to see
the full goal. For a single run, use "Check the build tomorrow at 8 AM". Vision shows the date
when you edit it so it stays on that day. Replacing the goal with `vision project edit <id> --goal "Triage new issues"` removes the schedule.
Editing only the title, instructions or folder keeps the schedule.

**`/goal <what must be true>`** keeps one chat working until it is: `/goal every test in tests/ passes`. It
works in the terminal and as a message from the phone or the desktop app, with any brain. After each reply a small quick
model (Claude's Haiku, else Codex's or Grok's) reads the latest replies and what their tools printed. If the goal isn't
met, the chat gets a "Goal not met yet" note saying what's missing and carries on. It stops when the goal is
met, when only you can unblock it, when a reply fails, or after 30 replies. Stop (Esc) ends it, `/goal clear` ends it after
the reply under way, and a bare `/goal` says where it stands. A message you send meanwhile goes in as usual. In `vision serve` a goal
carries on after a restart, planned or not, and after a used-up plan resets. Every check is a model call on your subscription, as are the
replies it sets off. A scout has its own goal, so its chat takes no `/goal`. The message box turns teal as you type
`/goal` and stays teal while one is under way, with a line over it saying which turn it's on (and a Clear button in the apps).

The quicker way in is from the chat you're already in. `/project` in a `vision` chat makes that chat a
project's, as it is: the conversation carries on, in the same folder, and from its next turn it's the
project's coordinator (below). The goal is what you first asked for in the chat, or `/project <goal>`
names it; the title is the chat's. A chat of this terminal's own is opened in `vision serve` first and
joined, so its threads can report to it after the window is gone (`/new` leaves it, as with any joined
chat). In a fresh chat with nothing said, `/project` joins the project this folder already has, and
`vision` says at start when the folder has one.

Projects live in `~/.local/share/vision/projects/<id>/`. Archiving deletes nothing.

**Threads** are background workers in a project. Each one runs outside any chat turn and keeps going
while you're away. A thread that edits gets its own git worktree on its own branch (under
`~/.local/share/vision/worktrees/`), so threads don't trip over each other. It commits there, and
pushes the branch and opens its pull request where the project has a GitHub remote. Up to `max_threads` (3, and as many as you like) run at once and the rest queue.

The project's chat is the **coordinator**. Brief it the way you'd brief a lead: it does quick things
itself, hands longer or parallel work to threads, sends follow-ups to the thread that owns the work,
and reviews what comes back. Every turn it gets a hidden view of the threads as they are now and the
project memory. When threads stop, it gets a turn of its own with their results (the chat shows a
one-line note, not your words), and decides what's next: carry a thread on, start the next piece, or
tell you. How freely it starts threads is the project's `autonomy` (ask, balanced, free), and how
much it says after a report is `updates` (all, milestones, or needs_you for work to review and failures only). After 10 reports in a row
without a word from you, an on-call project stops and asks; any other carries the goal through and ends
with its report. Every scout does what its goal says and then
stops, uses as few threads as the work needs, has work built and tried before it's pushed, and gets a
stalled thread going again itself. A thread you stop yourself says "stopped by hand" and stays stopped. On a call, the voice model starts and messages threads by
name ("tell the tests thread to skip the flaky one"), answers "how's it going?" from the thread table,
and says each report in a line.

Send a question or a change of direction in the project chat while work runs. Vision passes it
to the running coordinator when its model supports live input. With Claude Code, Vision also asks
to move foreground shell commands and subagents into the background so the same chat can answer
while they finish. If the model can't take a message yet, it stays queued.

A thread whose work is judged by eye (a model, an animation, a screen) shows it as it goes: a
**preview**, one picture and a few words, put straight into the project's chat. Nothing waits on it
and no model runs to post it. Say what you think in the chat and the coordinator passes it to that
thread while it is still working. Previews are kept with the project (the newest 60) and listed in
its Library; a thread shows at most one a minute. When that thread stops, the iPhone's notification
of it carries the picture it showed last.

Threads add what they decide to the **project memory** (`memory.md`), which the coordinator and every
later thread see. A thread can build on earlier ones (`--after`). It gets their results, never their
transcripts. Files threads make for you, and what you send in the project's chat, go to the project's
**Library**. **Merging** (`vision thread land`) finishes a thread's work and closes it. With a pull request open
for its branch, that is merged on GitHub, a draft too, and the project's folder is left as it is; a conflict, a
failed check or commits it hasn't pushed stop it. With none, the branch is merged into the project folder's
current branch (a merge commit). It refuses when either side has uncommitted changes, and a
conflict is aborted and reported, so nothing is left half-merged. The coordinator lands only when you
say so, unless Wait for review is off and the thread's checks passed.

Every project is also a **scout** in the apps: it gets a name (Atlas, Juniper, Wren…), a colour and a
trait for its avatar, a small creature whose mood shows what the project is doing: asleep, curious
(a thread is reading), focused (one is editing or running things), proud (work is ready to review, or it landed something in the last hour) or worried (a thread failed).
Its page is its chat; what its threads did is kept in `activity.jsonl` in the project's folder (the last 200 events).
**Wait for review** says where a scout stops.
On (the default), it builds and checks the work, opens the pull request and stops at ready for review; you
merge. Off, it does the same and then merges the work itself once the checks pass (its pull request, or its
branch where there's no GitHub remote). In settings these are `leash=checkins` and `leash=autonomous`
(`autonomy`, the older name, has balanced and free). A scout from before this switch starts with it on.

A scout never stops to ask you; all it ever has for you is work to review. Where something is open the scout makes the sensible choice and says so in
its report. A thread that asks anyway is told nobody's there; if it still asks, it stops with what it made
ready to review, or as "Couldn't finish" with why.

**Rules** say, per action, whether the scout does it, leaves it to you or never does: merging work into the main
branch, pushing or opening a PR, sending anything outside the computer (comments, mail, messages), and
deleting files outside its own folder or installing software. By default it pushes, merges only with Wait
for review off, and leaves the other two to you: it skips them and lists them in its report. Set an action
to `asks` (Leaves it to me, in Settings) and it's skipped the same way, as is a command your own `ask_tools`
catches. To have one done, say so in the scout's chat: while you're there, it asks and runs it. Never is
refused outright. A scout's rules also stand in for the ask-first list delegated runs
get (`[router.permissions]`) wherever both cover a command; what only that list covers (deploys, posting with
curl other than opening a pull request on GitHub) is skipped. A scout may reach your other machines (ssh, scp,
rsync) to build and try work there. Rules are enforced for Claude and local models by how a command starts, so
they catch the usual commands and not every way to write one: protect the main branch on GitHub if nothing may
merge without you. Codex, Grok and ACP agents get them in their prompt only. An `rm -r` inside the thread's own
worktree is fine. `scout_rules` under `[brain]` sets an action for every scout that hasn't set its own:
`scout_rules = { publish = "asks" }`.

```bash
vision project set <id> leash=autonomous rule.publish=never rule.send=default
```

**New scout** in the apps asks one thing: what should it do? Making it starts nothing: **Run now** on its page
sets it off whenever it isn't already working. For one
that repeats, say when in the same words ("keep the tests green, check every morning", "every weekday at 7, give
me three tech stories"): the schedule is read out of them, with what's left as the goal, and a line beneath says
so before you send it ("Runs every morning at 8 AM and does this each time"). An interval can start at a time or keep to part of the
day ("every 6 hours starting at 8pm", "every hour from 9am to 11pm"). With no time named there's no schedule and it
waits for you (`POST /scouts/draft`, then `POST /scouts {text, title?, workdir?, scout?}`).
To change when a scout runs, edit its goal: Edit scout shows the schedule in the goal's words, and one that names
no time has none. Name and look holds its name, colour and look. The apps list a scout by its task ("Fix the tray icon"), with its name beneath: a
small quick model writes that from a long goal, as it does a chat's title (`[remote] titles`), and Edit scout changes it.

**To review** gathers every scout's finished work into one list, newest first (`GET /needs`). Merge merges it;
a row opens its scout.

On the phone, the drawer's **Scouts** page lists them by their buddies, with those that have work to review first. A
scout's chat shows a scheduled run and a stopped thread as one quiet line each, with its reply under it; the pill at its top opens its sheet: its threads, Library and memory. Its settings
hold its task, goal, name, colour and look, and Wait for review. A
finished thread's notification has Land on it, which works from the Lock Screen without opening the app. The
Scouts widget shows each scout's buddy and how much it has to review.

A scout with a schedule (every morning at 8, weekdays at 9, every two hours) **checks in** on it. The goal is for
each run: "add a feature" every evening means a new one each evening.
A check-in is a turn of the project's chat on its own: it's told what
changed since the last one (what its threads did, new commits in the folder, how long the computer
slept), works on the goal as its autonomy allows, and ends with a short reply in its
chat. One push follows if there's work to review (every time with `notify all`, never with `none`). A
check-in is skipped while the project is paused or on call (ask) or its chat or threads are working, has no time limit,
and one missed while the computer slept runs once when it wakes. Check-ins are kept in
`checkins.jsonl` beside the project; their schedules are tasks of kind `checkin` in the scheduled list.

Pushes follow `notify`: a thread asking always pushes, a failure pushes once (not on every retry), a
finished thread only with `notify all`. A tap opens that thread. **Pausing** a project stops its
threads where they are; resuming carries each on in its own session.

```bash
vision thread new "add the events endpoint"   # --read-only: no worktree · --after <id>,<id>: builds on them
vision thread list                            # --project <id> outside a project chat
vision thread show <id>                       # its result, branch and recent runs · --history: its conversation
vision thread tell <id> "use SQLite"          # answers it, steers it or gives it more to do (a closed one: a new thread after it)
vision thread preview <id> shot.png "what to look at"   # a thread shows its work so far in the project's chat
vision thread land <id>                       # merge its pull request, or its branch here, and close it
vision thread open <id>                       # its own session in its provider's CLI (when it isn't working)
vision thread stop <id>
vision thread close <id>                      # its worktree goes unless it holds unmerged work
vision project threads <id>                   # the same as `vision thread list`
vision project remember "dates are UTC"       # into the project memory · `vision project memory [--forget N]`
vision project pause <id> / resume <id>
vision project set <id> autonomy=free notify=all max_threads=4 thread_model=sonnet
```

In a joined project chat, `/threads` lists them and `/tell <id> <text>` messages one. On the phone the
pill at the top of a project's chat opens the project: threads grouped by state, its Library and its
memory, with settings and Pause in the menu. A thread's page lands it, shows its conversation, and
its field answers it or steers it. Threads are kept short so they don't burn your plan: a follow-up to
one whose session has grown long (past 120k tokens of context or 6 goes) or sat 12 hours gets a fresh
session with a short handover, a closed thread isn't reopened (a message to it starts a new thread
after it), and threads that finished without changes are closed after a day idle. The project's chat
does the same for itself: past 100k tokens or 12 hours idle its next turn starts a fresh session with
a short recap (the chat on screen keeps everything), and threads that finish within a minute and a half
of each other report in one turn; one with a question or a failure reports at once. `vision restart` doesn't wait for threads: they pick
their sessions back up when Vision is back, and reports owed to the coordinator are made then.

## Layout

```
vision/brain.py    Claude Code headless driver (streaming, sessions)
vision/codex.py    OpenAI Codex headless driver (JSONL, threads, usage)
vision/grok.py     Grok CLI headless driver (streaming-json, sessions, usage)
vision/conversation.py  tool-free Claude voice conversation and delegation loop
vision/delegation.py    structured task/result contracts and the silent worker prompt
vision/crew.py     a chat's agents: work that outlives the reply it was started from, on a branch of its own, and comes back as a report
vision/worklog.py      what an agent said and did, read from the session file its provider keeps, for the apps to show
vision/computers.py    One Conductor for several computers: the link between two Visions, the jobs on another one, its chat in the apps connected there
vision/posted.py       Keeping you posted: what Conductor's jobs say on the way, in its chat
vision/conductor.py    Conductor, the one chat that runs the rest: its notebook, the overview of everything going on, what its model is told
vision/chatagents.py    `vision agent` where there is no `vision serve` behind the chat: the run, its row in the chat and its report
vision/weather.py  Apple WeatherKit client: signed tokens, geocoding, the spoken report the voice loop prefetches
vision/models.py   shared model catalogue, provider routing, effort capabilities
vision/link.py     terminal chats announce themselves so `vision serve` lists and drives them from the phone
vision/remote.py   a terminal joins a chat `vision serve` runs (the phone's): one conversation, read from both
vision/preview.py  `vision preview`: the site a chat works on, on a port of its own that answers as the site does; preview_agent.js is the script that lets the user point at it
vision/tts.py      Speaker: Qwen3-TTS engine (streamed frames, cloned/designed voices, WSOLA rate) and the
                   Orpheus engine (llama-server + SNAC); markdown→speech cleanup, streaming sentence player
vision/talker.py   CUDA-graph decode loop for the Qwen3-TTS talker (static caches, Gumbel-max sampling)
vision/stt.py      faster-whisper (CUDA with CPU fallback), hallucination filtering
vision/audio.py    mic capture with Silero/WebRTC VAD end-pointing / push-to-talk
vision/wake.py     wake word: a tiny CPU Whisper spots "Vision" at the start of an utterance, hands it to the voice loop
vision/cli.py      Typer CLI
vision/onboard.py  the first run: a chain of steps (providers, you, voice, phone), resumable, `vision onboard`
vision/welcome.py  the provider tick list and the voice offer (`vision providers`, `vision voice setup`)
vision/service.py  `vision serve` as a background service: systemd user unit or launchd agent
vision/voicecheck.py  `vision voice check`: the speakers, the microphone and the wake word, after an install
vision/ui.py       input box, model picker, message rendering (prompt_toolkit + rich)
vision/buddy.py    the buddy in half-block pixels: face()/mini() for any scout, Buddy for the chat's gutter
vision/persona.py  Vision's system prompt (text vs voice output rules)
vision/config.py   config + paths
vision/server.py   `vision serve`: HTTP + WebSocket API for the iOS app (token, pairing QR, history)
```

Data: models in `~/.local/share/vision/models`, Whisper weights in `~/.cache/huggingface`,
config in `~/.config/vision/config.toml`, chat history and last session in `~/.local/state/vision`.

## Notes

- `vision setup` fetches Qwen3-TTS Base (4.3 GB) into the Hugging Face cache and, if the configured
  voice is one of the built-in designs and does not exist yet, fetches VoiceDesign (4.3 GB) and makes it.
  With the `voice-nvidia` build, PyTorch brings its own CUDA 13 runtime (`nvidia-*-cu13`); Whisper
  (CTranslate2, int8_float16) and the Silero VAD stay on the pip `nvidia-*-cu12` libraries with
  `onnxruntime-gpu` 1.22, and the two coexist. The `voice-cpu` build has none of those: CPU torch from
  PyTorch's index, Whisper on int8 with `small.en` in place of the large models. `onnxruntime-gpu` only
  ships x86_64 Linux wheels, so on macOS, Windows and ARM Linux both builds take the plain `onnxruntime` instead.
  On Windows the `voice-nvidia` torch comes from PyTorch's CUDA 13.0 index (PyPI's is CPU only there), which
  needs a current NVIDIA driver, and `quant = "int8"` is ignored: its kernel needs Triton, which has no official
  Windows wheels, so the voice runs full size (about 4.5 GB of VRAM, with another 1 GB for Whisper).
  `vision setup --orpheus` adds the Orpheus GGUF (2.4 GB), the SNAC decoder and a prebuilt CUDA 13
  llama.cpp. CPU fallback is automatic but several times slower than real time, so only fit for `vision say`.
- Hands-free mode listens only after Vision has finished speaking, so machine speakers work, but a headset
  gives cleaner end-pointing.
