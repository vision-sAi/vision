# Vision in a browser

Browser access is included in `vision serve`. Open its address, sign in, and use the same interface as
the desktop app. A laptop or desktop can host it; Docker and a dedicated server are optional.

## Your existing Vision installation

Start `vision serve`, then open `http://localhost:8765` on that computer. Sign in with the key or the
pairing code from `vision pair`. The computer hosting the website is already in the list of computers.

To add another computer, press **+** beside **Computers** at the foot of the sidebar and paste the pairing
code from `vision pair` there. The chats of every computer are then in one list, and a click opens any of them.
A new chat's folder button picks the computer it runs on. Each tab can have a chat on a different computer open,
and finds it again when refreshed. Chats and agents run on their own computer and continue after the browser closes.

Every chat has its own address, so a refresh, the back button and a bookmark find it again, and Ctrl-click (⌘ on a
Mac) or the middle button opens one in another tab. The address works only for whoever is signed in, and holds no key.

Every computer has its own key, and `localhost` is always the computer the browser is on: to use another
one's Vision from there, open that computer's address. The sign-in page names the computer it belongs to.

Other laptops can open the host's LAN or Tailscale address. Use HTTPS for access outside localhost:
browsers only allow the microphone and notifications there. A reverse proxy in front works as it is. The
website expects its own hostname at the root, not a subdirectory.

## On a phone, and as an app

On a narrow screen the sidebar is a drawer, and Settings, History and Activity fill the window. Return makes a new
line there; the round button sends.

Over HTTPS a browser can install the website, with an icon and a window of its own: **Install** in the address bar of
Chrome or Edge, **Add to Home Screen** in the Share menu on an iPhone and in the menu on Android. It is the same
website, so it needs the connection: there is no offline page. A phone doesn't show its notifications; the Vision app
for iPhone does.

## Host only the website

The gateway serves the interface and connects to other Vision installations. It doesn't need a brain,
a provider subscription, audio packages or a GPU on its host:

```bash
python -m pip install '.[web]'
vision web --host 0.0.0.0 --port 8766
```

Open `http://localhost:8766`. The first run creates an access key at
`~/.config/vision/web_token` (or `$XDG_CONFIG_HOME/vision/web_token`). Paste its contents into the sign-in
page, then pair a computer. Alternatively, set `VISION_WEB_TOKEN` to a random key of at least 16
characters before starting the service. The website's access key and a paired computer's key serve
different purposes: signing in to the website does not automatically pair a remote computer.

The gateway must be able to reach the addresses you pair, over your LAN or Tailscale. The browser
only connects to the website, so the gateway handles connections to computers on private networks.

## Docker and Nginx Proxy Manager

From the repository root:

```bash
docker compose -f web/compose.yaml up -d --build
docker compose -f web/compose.yaml exec vision-web cat /data/vision/web_token
```

The second command shows the website's access key. The `vision-web` volume keeps it, saved computers
and browser sessions through container restarts. No provider login or host folders need mounting.

In NPM, add a normal Proxy Host:

| Setting | Value |
| --- | --- |
| Domain | Your chosen hostname, such as `vision.example.com` |
| Scheme | `http` |
| Forward hostname / IP | The host running the container |
| Forward port | `8766` |
| Websockets Support | On |
| SSL | Your certificate, with Force SSL on |

That's all NPM needs. If sign-in says "Open the Vision website to sign in", the proxy isn't passing the
original Host header on; NPM does by default.

Sign-in allows ten wrong keys a minute for each address, and everyone behind the proxy counts as one. To
count visitors separately, set `VISION_WEB_PROXY_IPS` in `web/.env` to the address NPM connects from (or its
Docker network), for example `VISION_WEB_PROXY_IPS=192.168.1.10`, and recreate the container with
`docker compose --env-file web/.env -f web/compose.yaml up -d`.

The container doesn't need Tailscale to reach a computer on the same network: a pairing code carries both
addresses, and the website uses the one that answers.

## What is shared, and what depends on the browser

Chat, history, model and effort selection, approvals, agents, schedules, settings, file uploads,
images, audio playback, dictation and voice mode use the same interface and protocol as the desktop
app. So does having one Conductor for all your computers: **Settings > Computers** links two saved ones, and the
website passes the key of the one to the other. File links download from the computer the chat is on; that computer needs a Vision version with the
`/file` endpoint. Voice recognition and speech synthesis require voice support on that computer.

A chat's live preview (the site it is working on, beside the chat: see the guide) shows in the browser when the website
is open over plain HTTP, as on your own network or Tailscale: the preview answers on another port of the same host, and a
page opened over HTTPS can't hold a plain-HTTP frame. The desktop app has no such limit.

Browsers ask for microphone and notification permission. Notifications work while a tab is open, and several tabs
show one between them; closing them does not stop server work. The tab's title names the chat and counts the ones with
something new.

Keyboard shortcuts are the desktop app's, except where the browser keeps a key for itself: a new chat is
Ctrl+Shift+O (⌘⇧O on a Mac), and zooming is the browser's own. **Settings > Shortcuts** lists them.

When a newer Vision is out for the computer whose chat is open, **Update** in the notice or in **Settings > About** has that
computer install it. It restarts once every reply has finished, and the page reconnects. Where Vision runs from a
source checkout, the command to run there is shown instead. The standalone website is updated where it is hosted.

Pairing a phone, showing a computer's key, signing in to a provider, tray controls, installing Vision onto the
browser's computer, opening a local desktop application and Windows Claude Code dictation remain desktop features.
Whisper dictation works in the browser on any supported OS. There is no offline agent execution.

## Sessions and saved machines

This is a single-user gateway, like the Vision server. Anyone signed in with its access key can use
its saved computers. Keys are held on the gateway in `web.json` (`serve_web.json` for `vision serve`),
written with owner-only permissions;
the browser gets an HttpOnly, SameSite session cookie, and is never given a computer's key or its pairing code.
Credentials never go in URLs. Mutating requests
and WebSocket connections check the website's origin. HTTPS sessions use Secure cookies.

Sessions last 30 days and survive a restart. **Settings > General > Sign out** revokes the current
session. Rotating the host's pairing key (normal `vision serve`) or the web access key (standalone)
invalidates all existing sessions. Browser drafts are kept on that browser and cleared on sign-out.

## Development and packaging

The frontend is shared with `desktop/`. `src/platform.ts` dispatches to Tauri or the browser adapter
(`src/browser.ts`); `src/tab.ts` holds what only a tab needs (addresses, title, keys, one notification out of several
tabs) and `src/web.css` what only the website looks like, a phone's width included.
`vision/web.py` supplies the same-origin HTTP and WebSocket gateway. Native clients continue to use
their existing bearer authentication.

```bash
cd desktop
npm ci
npm run build:web
```

This regenerates `vision/web_assets/`, which ships as Python package data so end users don't need Node
or Rust. Include regenerated assets with frontend changes. The Docker build regenerates them too.

Focused checks, from the repository root:

```bash
python -m unittest discover -s tests -p 'test_web.py'
cd desktop
VISION_TEST_PYTHON=/path/to/python npm run test:web
```

The browser check uses Chromium (`CHROME` overrides its path), two local fake Vision servers and a
disposable gateway. It exercises actual cookies, HTTP and WebSockets, including switching machines,
independent tabs, addresses, keys, notifications, updating, a phone's width, upload, microphone transcription, downloads, reconnect and logout. It never starts
a model or touches your installed Vision's credentials.
