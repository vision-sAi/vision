# Vision Remote (iOS)

A SwiftUI app that talks to `vision serve` on the machine: text chat with streamed replies, dictation
through the machine's Whisper, a hands-free live voice mode, replies read aloud by the machine's
voice, AskUserQuestion forms, model switching and resuming earlier conversations.

```
iPhone ──ws/http (same Wi-Fi)──────────────────────────────────▶ machine: vision serve (0.0.0.0:8765)
iPhone ──wss/https──▶ tunnel (Tailscale Funnel / Cloudflare) ──▶ machine: vision serve
                                                                     ├─ brain   (claude -p / codex exec / grok --prompt-file)
                                                                     ├─ ears    (faster-whisper)
                                                                     └─ voice   (Qwen3-TTS → WAV per sentence)
```

## 1. Machine: publish `vision serve` over HTTPS (for use away from home)

At home nothing is needed: `vision serve` listens on the LAN and the QR carries the machine's Wi-Fi
address (plain http, which the app allows for local networking). To use the phone from anywhere, put
a tunnel in front of it once (and set `host = "127.0.0.1"` under `[remote]` if you want the LAN port closed):

**Tailscale Funnel (recommended: free, no domain, certificates handled)**

Install Tailscale on the machine ([tailscale.com/download](https://tailscale.com/download)) and log in, then:

```bash
tailscale funnel --bg 8765         # publishes https://<machine>.<tailnet>.ts.net → 127.0.0.1:8765 (sudo on Linux)
tailscale funnel status
```

The first `funnel` prints a link to enable HTTPS certificates and Funnel for your tailnet if they are
not on yet. `vision serve` detects the Tailscale hostname on its own.

**Cloudflare Tunnel (if you own a domain on Cloudflare)**

```bash
cloudflared tunnel login
cloudflared tunnel create vision
cloudflared tunnel route dns vision vision.example.com
cloudflared tunnel run --url http://127.0.0.1:8765 vision
```

then set `public_url = "https://vision.example.com"` under `[remote]` in `~/.config/vision/config.toml`
(or pass `--public-url`).

Then:

```bash
vision serve            # prints the address, the token and a QR code; Ctrl-C stops
```

`vision serve --new-token` rotates the token (the phone must re-pair). The token lives in
`~/.config/vision/remote_token` (mode 600). Everything the app can do goes through that token, so
treat it like a password.

## 2. Mac: build the app

Requirements: Xcode 15 or newer, an iPhone on iOS 18+, a free or paid Apple developer account (paid for
notifications, below).

```bash
open ios/VisionRemote/VisionRemote.xcodeproj
```

`VisionRemote.xcodeproj` is committed. `project.yml` can regenerate it with
`brew install xcodegen && xcodegen` in `ios/VisionRemote`; commit the result.

To run it on your own phone under your own Apple team (a free Personal Team works), copy
`VisionRemote/Local.xcconfig.example` to `VisionRemote/Local.xcconfig` and set your team ID and a bundle id
prefix there. It is gitignored and overrides `Signing.xcconfig`, so don't change signing in Xcode's
Signing & Capabilities tab. Then plug the phone in and Run. Without XcodeGen: File → New → Project → iOS App
(SwiftUI), delete its `ContentView.swift`, drag the `VisionRemote/` folder in, and add the three
Info.plist keys from `project.yml` (microphone, camera, background audio).

**Notifications** (reminders and scheduled replies while the app is shut) need an APNs key, which only a
paid Apple Developer account can make: Certificates, Identifiers & Profiles → Keys → a new key with Apple
Push Notifications service. Save the .p8 as `~/.config/vision/apns.p8` and fill in `team_id`, `key_id` and
`topic` (your bundle id prefix + `.VisionRemote`) under `[push]` in the config; the comments there say the
rest. Without one the app works, just without notifications.

If you give your build to other people, they can't use your key and mustn't be handed it. Run the push
relay instead ([relay/README.md](../relay/README.md)) and put its host name in `Local.xcconfig` as
`PUSH_RELAY_HOST`: the app then signs itself up there with App Attest and tells the computer it pairs with
how to reach it, so nobody who installs your build sets anything up. The app's identifier needs the App
Attest capability for that (Xcode adds it when it signs; on the developer website it is a tick under
Identifiers).

### Xcode Cloud and TestFlight

To build and distribute your own copy through TestFlight, connect your fork or repository to Xcode Cloud
from your Apple account and create a workflow for the `VisionRemote` scheme. In that workflow, set
`VISION_TEAM_ID` and `VISION_BUNDLE_PREFIX` as secret environment variables, and `VISION_PUSH_RELAY_HOST`
if you run a push relay for the people who install it. The post-clone script writes
them to the ignored `VisionRemote/Local.xcconfig`, which supplies the team and bundle IDs to all app
targets. Add your signing certificates and profiles through your own Apple developer account in Xcode
Cloud. No Apple account values or credentials belong in a commit. The same setup works for anyone
shipping their own copy; each person uses their own team and bundle ID prefix.

For a one-off TestFlight or App Store build without Xcode Cloud, archive it in Xcode under your own team.

## 3. Pair

The first time the app opens it shows a welcome screen: tap **Scan pairing code** and point it at the
QR in the `vision serve` terminal (or **Enter address manually** and type the address and token). It
checks the connection there and says "Connected to <your computer>" before the chat opens, or why it
could not reach it. `vision pair` shows the code again; `p` does the same in the `vision serve`
window. More Visions are added later under Settings → the connection row.

### Several computers

Pair the phone with each computer you run `vision serve` on (a PC and a Mac, say). One is in use at a
time, with everything (projects, usage, voice, settings) coming from it, but every paired one:

- sends its notifications here. A tap opens the chat on the computer it came from, switching to it,
  and a scout's Land button and a chat's Allow and Deny answer that computer.
- lists its open chats in the drawer, beside the one in use. Each row says which computer it is on; a
  computer that isn't answering keeps its rows, dimmed. Tapping another computer's row switches to it.
- can take a chat over: long-press a chat, then **Continue on ▸** another computer, and pick the folder
  it should work in there. The conversation goes across as text (the other computer's model starts a
  fresh session knowing what was said and that the files stayed behind), the new chat opens on that
  computer, and the old one keeps a "Continued on …" note. Both computers need a Vision new enough to
  offer it.

## Using it

- Type and send; replies stream in. Messages sent during a reply wait their turn in order. Tap ■ to interrupt.
- The folder button beside **Chat** in the drawer starts a new chat in a folder you pick on the machine:
  the recent ones are listed first (the default folder, open chats' and earlier conversations'), and
  below them the machine's folders to walk through. **Start chat here** opens the chat in the folder being
  shown. An empty chat says which folder it works in, and tapping that line opens the same picker:
  the chat you pick there takes the empty one's place. The plain **Chat** button still uses the
  machine's own folder.
- The icon beside the effort in the composer is the chat's mode: a bolt for **auto**, an orange
  clipboard for **plan**. A tap switches between them, as Shift-Tab does in the terminal, and a note
  says which it now is. In plan mode Vision only reads and proposes; its
  plan arrives as a question form, and Yes carries it out (and turns the chat to auto, as there). It
  can't be switched while a reply is running. A chat keeps its mode across `vision restart`.
- A reply says how long its turn has taken, as the terminal does: the time counts up under it while it
  streams and stays there once it is done. Opening the app mid-reply picks the count up from the machine's
  figure. Replies from before the machine's `vision serve` last started have no time to show.
- **Set up voice** (Settings, while the computer has no voice and can run one) does what `vision voice setup`
  does there: it says what the voice runs on and how much the computer downloads, shows each step with a Stop,
  and ends with a line to hear on the phone. The computer does the work, so the app can be closed meanwhile.
- Settings says when the app and the computer's Vision have drifted apart: the computer's Vision is
  older than the app needs, or the app is older than that Vision (either also said once in a toast,
  not every launch), or they fit and an update is out for the computer, with what to run there. An
  update the computer finds while the app is connected shows up straight away.
- Under a finished reply, beside its time, small buttons copy the whole reply, hand it to the share sheet
  (as the machine wrote it, markdown included) and send its question again. A reply still being written has none.
- Hold a message you sent for **Edit**: it goes back in the composer, and sending it carries on from there in a
  new chat; the one you were in stays as it was. Not in a scout's chat or one on the phone.
- Hold a chat in the drawer to rename it. The gauge beside the composer says how full the conversation is, with
  **Compact the conversation** in its menu when the computer can.
- Tap the mic to dictate: the words appear in the composer as you say them, worked out by the machine (by the
  phone in a phone chat). ✓ finishes, ✕ takes them back out, and you can type meanwhile. Without a GPU on the
  machine they come a phrase at a time. Nothing is sent until you send it, and the turn is routed as typed text.
- Tap the waveform for **live voice mode**: a call with Vision, on its own screen. The microphone stays
  open, each utterance is cut on silence and sent as it finishes, and the reply is spoken back. Talking
  over her stops her mid-sentence — capture runs through iOS's voice-processing unit, so the speaker's
  own output is cancelled out of the microphone rather than heard as an interruption. Mute holds the
  microphone; ✕ ends the call and the whole conversation is in the transcript behind it.
  Spoken turns go to the chat's conversation model (its own model when that is a Claude, Codex or Local
  one) with tools disabled, which delegates
  structured tasks to the selected CLI agent when needed and then narrates the results.
- "Speak replies" reads typed agent turns aloud too, without changing their route. Spoken replies
  continue after minimising or locking the phone. Both use Vision's own Live Activity (the
  `VisionActivity` widget extension) in the Dynamic Island and on the Lock Screen, never a Now Playing
  player: a spoken reply shows "Speaking" with a stop button; live voice mode keeps its connection and
  microphone active in the background so later turns can be spoken too, and shows Pip, a waveform
  while it hears you, a speaker while Vision talks, a call timer, and mute and hang-up.
  Force-quitting the app ends iOS background audio.
- When Vision asks a question, a form appears; Skip lets it carry on without answers.
- Menu: new conversation, earlier conversations (for the active provider), model + effort, settings.
- The app wears Panes, the desktop app's look: violet on a soft glow, the chat floating beside the drawer as a
  card. It follows the phone's light and dark; there is no other theme to pick.
- Scouts are a section of the drawer, with no screen of their own: each is a row by its task with its name and what
  it's up to under it, and a mark at the end when it wants a look (how much there is to review, a dot when it's
  working, asking or something failed); a tap opens its chat, a long press retires it. **+** by the title makes a new
  one, which waits for **Run now**, on its page whenever it's idle; it runs by itself only when the words say when
  ("every weekday at 9"). Beside the title, **to review** lists every scout's finished work, and **Retired**, the last
  row, is where one is brought back or deleted for good.
- Settings has **Permissions** (what Vision may do without asking, as rules in words), **Memory** (searched across
  its files, each fact edited or forgotten by holding it), **Coming up** (reminders and prompts set for later, with
  + for a new one), and the folder and mode new chats start with.
- In the Library's Files, a tap fetches the file from the computer and opens it in the iPhone's preview, whose
  share button saves it to Files or sends it on; a long press has Share… too. Only what the Library lists can be
  fetched (GET /library/file).
- **Models on this iPhone** (Settings): chats that run on the phone itself, with no computer and no
  signal. Apple Intelligence is built in (iOS 26, on phones that have it); MLX models (Llama 3.2 1B and
  3B, Qwen 3.5 2B and 4B, Gemma 4 E2B) download from Hugging Face, 0.7 to 3.6 GB each, and run on a real
  iPhone only. **Add a model** takes any other MLX text model on Hugging Face by its name or link; the app
  checks it first (MLX weights, a tokenizer, an architecture MLX Swift can run, not gated) and says why
  when it can't, e.g. a GGUF or a vision model. A new chat's model menu lists them under **iPhone**; away from the computer a new chat
  starts on the phone's default model. Apple's model has tools: the weather (Open-Meteo, for a named
  place or where the phone is) and the web (a DuckDuckGo search and reading a page), each shown as a
  row in the reply, plus Reminders and Calendar (add one, or list what's coming) and where the phone is,
  each asking iOS for permission the first time. It also plays music in the app picked under Settings ›
  Models on this iPhone › Music, or the one named in the request: Apple Music plays it and pauses and skips it
  (the catalog needs a subscription and the MusicKit service on the app's identifier; the user's own library and
  Apple's live stations, like Apple Music 1, need no subscription). What Apple Music can't play goes to YouTube
  Music, which opens on the song, album, playlist or artist itself and starts it. Spotify opens on a search for
  it, and "A shortcut" runs the user's shortcut with it as input (made with Amperfy's search-and-play, say). It
  sets timers and alarms that ring like the Clock app's (AlarmKit, iOS 26), runs a Shortcut by name, and
  opens an app or a website. The MLX models have no tools yet.
  The waveform button works in a phone chat too: a voice call that stays on the iPhone, heard by iOS's
  on-device speech recognition and answered in an iPhone voice (the best one installed for the phone's
  language; Settings › Accessibility › Spoken Content › Voices has better ones to download), a sentence at
  a time as the reply is written. Talking over it stops it, as in a call with the computer. These chats are text only (no photos, voice or shell),
  stay on the phone (they aren't on the computer or the desktop app), and show a phone icon in the
  drawer. Building needs Xcode's Metal toolchain (`xcodebuild -downloadComponent MetalToolchain`).
- **The computer's models can do things on the iPhone too**: ask Claude (or any model in a chat with the computer) to
  play something, set a timer or an alarm, open an app or a website, or run a Shortcut, and it runs `vision phone …`,
  which the app carries out with the same code Apple's model uses. Vision has to be on screen: iOS won't let it open
  another app from the background. Reminders, the calendar and where you are stay with the models on the phone.
- If the app is backgrounded during a silent text reply, the machine carries on; on return the reply is
  picked up, and the combined typed/voice transcript comes back from the server. Voice history lasts while the server runs;
  resuming an older native session restores its typed history.

## Protocol (for other clients)

All HTTP requests: `Authorization: Bearer <token>`. WebSocket: the same header. The token is never read from the URL.

| | |
|---|---|
| `GET /health` | model, effort, session id, busy |
| `GET /history?limit=60` | `[{role, text}]` for the current typed/voice conversation |
| `GET /models` · `GET /sessions` | pickers |
| `POST /transcribe` (multipart `file`, WAV/FLAC/OGG) | `{text}` |
| `POST /speak` `{text}` | `audio/wav` |
| `POST /phone/action` `{action, args, chat?}` | `{text}` once the iPhone has done it (`vision phone`); 409 with why when it couldn't |
| `GET /chats` | the open chats, as `hello` lists them (the app's look at another paired computer) |
| `POST /chats/continue` `{title, rows, from, from_folder?, workdir?, model?, effort?}` | a chat carried on from another computer: its summary |
| `POST /chats/{id}/note` `{text}` | a note line in a chat ("Continued on …") |
| `WS /ws` | see the docstring at the top of `vision/server.py` |

In a `message` frame, `voice: true` identifies transcribed speech and selects the conversation model;
`voice: false` (the default) sends text straight to the agent. `speak` controls audio playback independently.
`hello`, `/health` and the pairing code carry `machine`, the computer's own id (kept in
`~/.local/state/vision/machine_id`); every notification names it too, so a phone paired with several knows
whose it is. `hello` and `done` include `history_id`, an opaque id for the combined transcript; `session_id` remains
the typed agent's native session id and can be absent in a voice-only conversation.

Conversation search in the drawer searches the connected computer's open chats and saved provider sessions.
It searches readable message text and titles; words must occur in the same message. Saved results reopen the
conversation. The server can also search retained Vision image uploads when `tesseract` is installed and on
its PATH, using Tesseract's default language (normally English). OCR is local, cached in memory, and limited to
readable image attachments under the uploads directory (up to 25 MB each); deleted uploads, embedded provider
images, other files, remote machines, and unsupported image formats are not covered. Video frames are only
covered when the retained frame files are under that directory and supported by Tesseract. OCR runs in a
bounded background queue; the drawer reports when it is indexing, unavailable, or unable to read some images.
OCR is cached in memory for up to 4,096 images and re-created after a server restart. Saved transcript reads are
cached; the first text search may take longer. A result opens its conversation and loads a window around the
matching message, including older messages that were not already on the phone. Unavailable provider transcripts
or deleted attachments cannot be recovered by search.

On Fedora, install the `tesseract` and `tesseract-langpack-eng` packages using the system package manager, then
restart the Vision server so its service inherits a PATH containing `tesseract`. The search integration does not
currently offer a language selector. Check availability from
the server's environment with `tesseract --version` and `tesseract --list-langs`. Until the executable is
available to the server, the drawer reports that image text search is unavailable; text search still works.
