# Vision Remote (Android)

A native app (Kotlin, Compose) that talks to `vision serve` on the machine, as the [iPhone app](../ios/README.md)
does: chats with streamed replies, question forms, model switching, plan mode, photos and files, commands run on the
computer (start a message with `!`), a folder to work in, earlier conversations and search, and more than one
computer. Settings is the iPhone's, row for row: its computers, the models on the phone, memory, permissions, what is
coming up, the voice, and what new chats start on.
Scouts are in the drawer, listed by their task: what they are up to, finished work to review, and every thread. A new
one starts as soon as it is sent, and only repeats if you say when. So are the Library and usage, and earlier
conversations are the clock beside its Chats title.
What woke a scout (a check, GitHub, a webhook) shows as a card in its chat, and its page lists what wakes it, with a switch
to pause each. Adding those is for the desktop app or `vision trigger`.
It needs Android 9 or newer.

It can also do without the computer: a model on the phone itself answers there (below).

With more than one computer paired, the drawer lists every computer's chats, each row saying where it runs, the
model and its effort; a tap on another computer's chat switches to it. A chat's menu offers **Continue on** each other
computer, which carries the conversation over into a folder there, and a new chat can start on any of them. The
model button opens a sheet of every model, with the effort under it. The ring at the top shows how much of the
chat's plan is used. During a call the composer turns into the call's controls: mute, the earpiece or the speaker,
and hang up. What you type and don't send stays with its chat. The robot on an empty chat likes being stroked.

Hold one of your messages to **edit** it: what you send goes off as a new chat from there. The arrow under a reply sends
the question again. Photos and videos open full screen; swipe between them, drag down to close. Hold a chat in the
drawer to see where it left off, or to rename it. While the app is open on the screen, Vision can also use the phone
itself: set a timer or an alarm, play something, open an app.

Not here yet: notifications.

## Voice

The computer does the listening and the speaking, so it needs its voice: **Settings › Set up voice** does that from the
phone, then has the switch, the voices and how fast they speak.

- The waveform button starts a **call** in the chat. Talk, and each thing you say is sent when you pause; the answer is
  spoken, and you can type meanwhile. Keep talking over Vision and it stops. On a phone with no echo canceller it can't
  hear you over itself, so there the Stop button does that. Other apps and a dark screen don't end a call: it has a card
  among the phone's notifications, with mute and hang up. Opening another chat does, and so does swiping Vision away.
- The microphone beside it **dictates**: each sentence lands in the message as the computer makes it out, yours to put
  right and send.
- The speaker under a reply **reads it aloud**, in the phone's own voice while the computer's is off.

## Models on this phone

**Settings › Models on this phone** downloads a model that then runs on the phone, with no computer and no signal: Qwen
3.5 (0.8B, 2B, 4B) or Gemma 4 (E2B, E4B), 0.5 to 3.7 GB each, from Hugging Face. They come over Wi-Fi only and carry on
with the app shut. The page says when one may be too big for the phone; Android closes an app that takes too much memory.
**Add a model** takes any other text model there in LiteRT-LM form by its name or link, looks at it first, and says why
when it can't be used.

A new chat's model menu has them under **This phone**. Away from the computer a new chat starts on the default one, and
**Use it on this phone instead**, on the pairing screen, does without a computer for good. These chats are text only, stay
on the phone, and show a phone icon in the drawer.

- **Tools.** Models over 1 GB whose file was packed for it (Gemma 4 and Qwen 3.5 4B are) can look up the weather
  (Open-Meteo) and the web (DuckDuckGo), read and add to the calendar, set reminders, alarms and timers, play music, open
  apps, and find which town you are in. Android asks the first time one needs your calendar or location. A reminder is
  a calendar event with an alert, as Android has no reminders of its own. Small models get things wrong: the row in the
  reply shows what was really done.
- **Voice.** The waveform button works here too, on Android 13 or newer where the phone has speech recognition of its own:
  it hears you and answers in the phone's voice, and none of the sound leaves it.

They run on the processor, not the graphics chip: those differ too much from phone to phone, and for models this size it
gains little. It needs a 64-bit phone. Gemini Nano, which some phones have built in, isn't used.

## Widgets and cards

Hold an empty spot on the Home Screen and pick **Widgets › Vision**: your scouts, usage, what is next up, recent chats,
the computer itself, and a button that opens the app ready to type (which the Quick Settings have too). A tap leads to
what it shows. They ask the computer about every quarter of an hour and whenever you leave the app; when it can't be
reached they keep the last answer and say what time it is from.

Two silent cards sit among the notifications while something goes on: a call (or a reply being read aloud), and the
projects' threads that are working or need you. The threads' card follows along while the app is open, and with the
widgets after that. Swiped away, it stays away until those threads are done. Android asks before it shows either.

## Pair

Run `vision serve` (or `vision pair`, if it is already running) on the computer and scan the code it shows.
On the same Wi-Fi that is all. To use the phone from anywhere, put the machine behind Tailscale or a tunnel first:
[section 1 of the iPhone app's README](../ios/README.md) has the steps, and they are the same here. The app
refuses a plain `http://` address that isn't on your own network.

## Build

Android Studio opens `android/` as it is. Without it, you need JDK 21 and the Android SDK command-line tools, with
`ANDROID_HOME` pointing at the SDK and its licences accepted (`sdkmanager --licenses`). Then, in `android/`:

```bash
./gradlew installDebug                      # onto a phone with USB debugging on, or an emulator
./gradlew testDebugUnitTest lintDebug       # what CI runs, with assembleRelease
```

The debug app installs beside a release one, under its own id.

## Give it to someone

Android installs an APK from anywhere, so no store is needed, but it only takes an update signed with the
**same key** as the app already there. Make the key once and back it up; without it, the only way to update is to
uninstall and pair again.

```bash
keytool -genkeypair -keystore release.jks -alias vision -keyalg RSA -keysize 4096 -validity 10000
```

Put it in `android/` with a `keystore.properties` beside it. Git ignores both:

```properties
storeFile=release.jks
storePassword=...
keyAlias=vision
keyPassword=...
```

`./gradlew assembleRelease` then writes `app/build/outputs/apk/release/app-release.apk`. Raise `versionCode` in
`app/build.gradle.kts` for every build you send: Android won't go back to a lower one. Whoever gets it allows
installs from the app they opened it with, when Android asks.

## Work on it without a model

`ios/fake_server.py` plays scenes to either app:

```bash
.venv/bin/python ios/fake_server.py --port 8799
adb shell am start -n com.vision.remote.debug/com.vision.remote.MainActivity \
  --es pair "'{\"url\":\"http://10.0.2.2:8799\",\"token\":\"t\",\"name\":\"desk\"}'"
```

`10.0.2.2` is the computer, seen from the emulator. The `pair` extra works in debug builds only; `also`, with the same
kind of code, pairs a second computer without switching to it (two fake servers on two ports make two computers).

## Where things are

- `core/`: the protocol and the state of the chats, with no Android in it, so plain unit tests cover it.
  `Conversation` is the counterpart of the iPhone app's `VisionClient`.
- `voice/`: the microphone, playback and the call. What counts as talking is decided in `core/Ear.kt`, with tests.
- `widget/`: the Home Screen widgets and how they are kept up to date. `cards/`: the two status cards, and the service
  that lets a call go on behind other apps.
- `phone/`: the models on the phone: downloads, what runs them (LiteRT-LM), and their tools. `core/PhoneVision.kt` takes and
  sends the same frames as `vision serve`, so the chat screens can't tell the difference.
- `net/`: the socket, requests, the paired computers (keys sealed by the Android Keystore), and uploads.
- `ui/`: the screens.
