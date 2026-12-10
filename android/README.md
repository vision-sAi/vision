# Vision Remote (Android)

A native app (Kotlin, Compose) that talks to `vision serve` on the machine, as the [iPhone app](../ios/README.md)
does: chats with streamed replies, question forms, model switching, plan mode, photos and files, commands run on the
computer (start a message with `!`), a folder to work in, earlier conversations and search, and more than one
computer. Settings has the Library, what is coming up, memory, usage, permissions, and what new chats start with.
Scouts are in the drawer: what they are up to, what they need from you, and their projects with every thread.
It needs Android 9 or newer.

Not here yet: notifications and models on the phone itself.

## Voice

The computer does the listening and the speaking, so it needs its voice: **Settings › Voice** sets that up from the
phone, then has the switch, the voices and how fast they speak.

- The waveform button starts a **call** in the chat. Talk, and each thing you say is sent when you pause; the answer is
  spoken, and you can type meanwhile. Keep talking over Vision and it stops. On a phone with no echo canceller it can't
  hear you over itself, so there the Stop button does that. Other apps and a dark screen don't end a call: it has a card
  among the phone's notifications, with mute and hang up. Opening another chat does, and so does swiping Vision away.
- The microphone beside it **dictates**: each sentence lands in the message as the computer makes it out, yours to put
  right and send.
- The speaker under a reply **reads it aloud**, in the phone's own voice while the computer's is off.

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

`10.0.2.2` is the computer, seen from the emulator. The `pair` extra works in debug builds only.

## Where things are

- `core/`: the protocol and the state of the chats, with no Android in it, so plain unit tests cover it.
  `Conversation` is the counterpart of the iPhone app's `VisionClient`.
- `voice/`: the microphone, playback and the call. What counts as talking is decided in `core/Ear.kt`, with tests.
- `widget/`: the Home Screen widgets and how they are kept up to date. `cards/`: the two status cards, and the service
  that lets a call go on behind other apps.
- `net/`: the socket, requests, the paired computers (keys sealed by the Android Keystore), and uploads.
- `ui/`: the screens.
