"""Push notifications to the Vision iPhone app: a reminder, or a scheduled task's reply, reaches the
phone while the app is shut.

Apple only takes pushes for an app from whoever holds the APNs key of the account it is built under.
Someone who builds the app under their own Apple Developer account gives Vision that key ([push] in the
config, the .p8 beside it): Vision signs an ES256 provider token with it and posts straight to Apple.
APNs speaks HTTP/2 only, which the standard library does not, so the request goes through `curl`
(headers on stdin, never in the process list) when it is built with HTTP/2, else through httpx[http2]
(Windows' own curl.exe, and Git's, lack it). Without a key of one's own, pushes go through a relay
(relay/ in the repository), a server that holds the key of the account the app was built under. A build
of the app that comes with one signs itself up there and hands over the relay's address and a secret as
it registers here; the secret reaches that phone's tokens and no others. The way is chosen phone by
phone: one that names a relay is reached through it even here where there is a key, since its app is
somebody else's build and that key is not its account's.

What Apple carries is sealed: the app makes a random key when it registers (POST /push/register, over
the paired connection) and this module encrypts each notification with it (AES-256-GCM). The relay and
Apple carry ciphertext; the app's notification extension unseals it on the phone.

Devices live in ~/.local/share/vision/push_devices.json (0600): [{token, key, sandbox, name, seen, relay?, prefs?}].
`prefs` are the phone's own choices (Settings › Notifications), sent with its registration to every computer it is
paired with: which kinds of notification it wants, how long a waiting chat waits before it is told, quiet hours
(held until they end, or delivered silently), whether the words show on the lock screen, whether approvals are
time sensitive, and whether this computer is muted on it (see `prefs`).
A token Apple calls dead is dropped (one Apple refuses for the app it was sent under is not: that is this
side's addressing, and the phone is still there); one registered against the other environment (a development
build uses Apple's sandbox, TestFlight and the App Store the production host) is retried there and
remembered. Signing and sealing need the `cryptography` package (the `serve` extra brings it, and httpx).
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from vision.config import CONFIG_DIR, DATA_DIR, PushConfig

DEVICES = DATA_DIR / "push_devices.json"
HOSTS = {False: "api.push.apple.com", True: "api.sandbox.push.apple.com"}
TOKEN_LIFETIME_S = 45 * 60  # Apple wants one under an hour old, and no more than one new token per 20 minutes
LIFETIME_S = 60 * 60  # a notification Apple cannot deliver within the hour is dropped, not sprung days late
GONE = ("BadDeviceToken", "Unregistered")  # what Apple says of a token that will never work again
# Refusals that are not the phone's doing, and what to make of them; the phone stays registered.
WHY = {"DeviceTokenNotForTopic": "its app is not the one [push] topic names; a build from another account "
                                 "is reached through that account's relay, which a newer build of it names"}
BODY_MAX = 600  # characters of a reply that travel; the phone shows about four lines of it

_lock = threading.Lock()
_jwt: tuple[float, str, str] | None = None  # (minted, key id, token)
_curl_h2: bool | None = None  # whether the curl on PATH speaks HTTP/2, once checked
NO_HTTP2 = ("push needs HTTP/2, which is all APNs speaks: a curl built with it, or httpx[http2] "
            "(the `serve` extra brings it)")


class PushError(Exception):
    pass


# -- the phone's choices
# What each notification is about; a phone turns kinds off in its Settings. "test" always goes.
KINDS = ("reminder", "scheduled", "ask", "watch", "scout", "conductor", "reply")
# Off unless the phone turns it on: a reply finishing tells you while the app is shut (it hides it while open).
OFF_BY_DEFAULT = ("reply",)
# With the words hidden, what a notification of each kind says instead.
HIDDEN = {"reminder": "A reminder", "scheduled": "A scheduled task finished", "ask": "A chat is waiting on you",
          "watch": "Something you're watching changed or ended", "scout": "A scout has news",
          "conductor": "Conductor has something for you", "reply": "A reply is in"}


def _clock(value, fallback: str) -> str:
    """"HH:MM" if `value` is one, else `fallback`."""
    text = str(value or "").strip()
    try:
        h, m = (int(x) for x in text.split(":"))
    except ValueError:
        return fallback
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else fallback


def prefs(raw) -> dict:
    """A phone's notification choices with every default filled in: {kinds: {kind: bool}, ask_after: seconds
    (None: this computer's [push] ask_after; -1: never), preview, urgent, muted, quiet: {on, start, end,
    mode: "hold" | "silent", asks: let a waiting chat through}, tz}. Anything unknown or malformed is the default."""
    raw = raw if isinstance(raw, dict) else {}
    kinds_in = raw.get("kinds") if isinstance(raw.get("kinds"), dict) else {}
    kinds = {k: bool(kinds_in[k]) if isinstance(kinds_in.get(k), bool) else k not in OFF_BY_DEFAULT for k in KINDS}
    after = raw.get("ask_after")
    after = int(after) if isinstance(after, (int, float)) and not isinstance(after, bool) and -1 <= after <= 24 * 3600 else None
    quiet_in = raw.get("quiet") if isinstance(raw.get("quiet"), dict) else {}
    quiet = {"on": quiet_in.get("on") is True, "start": _clock(quiet_in.get("start"), "22:00"),
             "end": _clock(quiet_in.get("end"), "07:00"),
             "mode": "hold" if quiet_in.get("mode") == "hold" else "silent", "asks": quiet_in.get("asks") is not False}
    tz = str(raw.get("tz") or "")[:64]
    return {"kinds": kinds, "ask_after": after, "preview": raw.get("preview") is not False,
            "urgent": raw.get("urgent") is True, "muted": raw.get("muted") is True, "quiet": quiet, "tz": tz}


def quiet_now(p: dict, now: float | None = None) -> bool:
    """Whether the phone's quiet hours are on at `now`, in its own time zone (this computer's if it gave none).
    A window past midnight (22:00 to 07:00) wraps."""
    q = p["quiet"]
    if not q["on"] or q["start"] == q["end"]:
        return False
    from datetime import datetime

    zone = None
    if p.get("tz"):
        try:
            from zoneinfo import ZoneInfo

            zone = ZoneInfo(p["tz"])
        except Exception:  # noqa: BLE001  an unknown zone: this computer's
            zone = None
    t = datetime.fromtimestamp(time.time() if now is None else now, zone).strftime("%H:%M")
    start, end = q["start"], q["end"]
    return start <= t < end if start < end else (t >= start or t < end)


def ask_after(dev: dict, default: int) -> int:
    """Seconds a chat waits on this phone's answer before it is told (-1: never)."""
    p = prefs(dev.get("prefs"))
    if p["muted"] or not p["kinds"]["ask"]:
        return -1
    return default if p["ask_after"] is None else p["ask_after"]


def direct(cfg: PushConfig) -> bool:
    """A key of one's own is set up (an app built under one's own account): push straight to Apple."""
    return bool(cfg.team_id.strip() and cfg.key_id.strip() and cfg.topic.strip() and key_path(cfg).is_file())


def route(cfg: PushConfig, relay: dict | None = None) -> str:
    """How one phone is reached: "relay" when it named one as it registered (`relay`, {url, secret}), "key"
    with a key of one's own, "relay" again when [push] relay stands in for a key, "" when there is no way.
    A phone that names a relay runs an app built under that relay's account, which a key from here cannot
    push to (Apple answers DeviceTokenNotForTopic), so what it named goes before the key."""
    if (relay or {}).get("url"):
        return "relay"
    if direct(cfg):
        return "key"
    return "relay" if cfg.relay.strip() else ""


def ready(cfg: PushConfig, path: Path | None = None) -> bool:
    """Push is on, there is a way to Apple (one's own key or a relay) and the crypto library is here."""
    if not (cfg.enabled and (direct(cfg) or cfg.relay.strip() or _named(path))):
        return False
    try:
        import cryptography  # noqa: F401
    except ImportError:
        return False
    return True


def _named(path: Path | None = None) -> bool:
    """A phone here runs a build of the app that comes with a relay, and has named it."""
    from vision import liveactivity

    live = liveactivity.tokens()
    return any(d.get("relay") for d in devices(path) + live["start"] + live["cards"])


def relay_named(body: dict) -> dict | None:
    """The relay a phone says to reach it through, from what it registers with: {"url", "secret"}, or None
    when it names none (an app built without one, or before relays). Raises ValueError."""
    relay = body.get("relay")
    if not relay:
        return None
    url, secret = (str(relay.get(k) or "").strip() if isinstance(relay, dict) else "" for k in ("url", "secret"))
    if not url.startswith("https://") or len(url) > 200 or any(c.isspace() for c in url):
        raise ValueError("relay.url must be an https:// address")
    if not 20 <= len(secret) <= 200 or not secret.replace("-", "").replace("_", "").isalnum() or not secret.isascii():
        raise ValueError("relay.secret must be the secret the relay gave the phone")
    return {"url": url.rstrip("/"), "secret": secret}


def key_path(cfg: PushConfig) -> Path:
    p = Path(cfg.key_file or "apns.p8").expanduser()
    return p if p.is_absolute() else CONFIG_DIR / p


def make_token(cfg: PushConfig, now: float | None = None) -> str:
    """A signed APNs provider token (ES256), reused until TOKEN_LIFETIME_S old."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    from vision.weather import _b64url

    global _jwt
    now = int(now if now is not None else time.time())
    with _lock:
        if _jwt and _jwt[1] == cfg.key_id and now - _jwt[0] < TOKEN_LIFETIME_S:
            return _jwt[2]
        try:
            key = serialization.load_pem_private_key(key_path(cfg).read_bytes(), password=None)
        except (OSError, ValueError, TypeError) as e:
            raise PushError(f"APNs key at {key_path(cfg)} is not a readable .p8 private key: {e}") from e
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise PushError("APNs keys must be EC (P-256) keys from developer.apple.com.")
        signing_input = _b64url(json.dumps({"alg": "ES256", "kid": cfg.key_id.strip()}, separators=(",", ":")).encode()) + "." + \
            _b64url(json.dumps({"iss": cfg.team_id.strip(), "iat": now}, separators=(",", ":")).encode())
        r, s = decode_dss_signature(key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
        token = signing_input + "." + _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        _jwt = (now, cfg.key_id, token)
        return token


# -- the phones
def devices(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or DEVICES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict) and d.get("token") and d.get("key")] if isinstance(data, list) else []


def _save(items: list[dict], path: Path | None = None) -> None:
    path = path or DEVICES
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1), encoding="utf-8")
    tmp.chmod(0o600)  # it holds the keys the notifications are sealed with
    os.replace(tmp, path)


def register(body: dict, path: Path | None = None) -> dict:
    """Add a phone, or refresh the one with this token: {token (hex), key (base64, 32 bytes), sandbox?,
    name?, relay? ({url, secret}: where a build of the app that comes with a relay is reached)}. Raises ValueError."""
    token = str(body.get("token") or "").strip().lower()
    if not token or len(token) > 200 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("token must be the device token in hex")
    try:
        key = base64.b64decode(str(body.get("key") or ""), validate=True)
    except ValueError:
        key = b""
    if len(key) != 32:
        raise ValueError("key must be 32 random bytes in base64")
    dev = {"token": token, "key": base64.b64encode(key).decode(), "sandbox": bool(body.get("sandbox")),
           "name": str(body.get("name") or "")[:80], "seen": time.time()}
    relay = relay_named(body)
    if relay:
        dev["relay"] = relay
    if isinstance(body.get("prefs"), dict):
        dev["prefs"] = prefs(body["prefs"])
    with _lock:
        _save([d for d in devices(path) if d["token"] != token] + [dev], path)
    return dev


def unregister(token: str, path: Path | None = None) -> bool:
    """Forget the phone with this token. Its Lock Screen card tokens are another list (liveactivity.py),
    which empties itself as Apple calls them dead."""
    token = token.strip().lower()
    with _lock:
        before = devices(path)
        after = [d for d in before if d["token"] != token]
        if len(after) != len(before):
            _save(after, path)
        return len(after) != len(before)


# -- sealing
def message(title: str, body: str, chat: str = "", project: str = "", thread: str = "", category: str = "",
            approval: str = "", urgent: bool = False, picture: str = "", level: str = "") -> dict:
    """What the phone shows, before it is sealed: {title, body, chat, machine, project?, thread?, category?, approval?,
    urgent?, picture?, level?} (`picture`: a file here the phone fetches (GET /image) and shows on the notification: the
    last preview of a thread that stopped; `urgent`: the app shows it Time Sensitive, through Focus and summaries: a reminder, a watch that fired)
    (the app opens `chat` on a tap; with `project` and `thread`, that project thread's view; `machine`: this
    computer's machine_id, so a phone paired with several opens it on the right one). `category` puts
    buttons on it, answered without opening the app: "land" (Land `thread`, finished and ready for review) or "permission" (Allow / Allow for this turn / Deny
    on a chat's Yes / No form, `approval` saying which asking it is: POST /chats/{chat}/answer)."""
    body = " ".join(body.split())
    if len(body) > BODY_MAX:
        body = body[:BODY_MAX - 1].rstrip() + "…"
    from vision.config import machine_id

    msg = {"title": title, "body": body, "chat": chat, "machine": machine_id()}
    if project:
        msg["project"] = project
        if thread:
            msg["thread"] = thread
    if category and (project or category == "permission"):
        msg["category"] = category
        if approval:
            msg["approval"] = approval
    if level in ("passive", "timeSensitive"):
        # The relay rebuilds what Apple carries, so how loud it is travels sealed and the phone applies it:
        # "passive" arrives without a sound or lighting the screen, "timeSensitive" breaks through a Focus.
        msg["level"] = level
    if urgent:
        msg["urgent"] = True
    if picture:
        msg["picture"] = picture
    return msg


def shaped(p: dict, kind: str, title: str, body: str, category: str, quiet: bool) -> tuple[str, str, str, str]:
    """(title, body, category, level) as this phone wants them: the words hidden if it hides them (and then no
    buttons, which would answer something unseen), silent in quiet hours, time sensitive for an approval if asked."""
    level = ""
    if not p["preview"]:
        title, body, category = "Vision", HIDDEN.get(kind, "Something for you"), ""
    if quiet:
        level = "passive"
    elif p["urgent"] and kind == "ask":
        level = "timeSensitive"
    return title, body, category, level


def seal(key_b64: str, msg: dict) -> str:
    """`msg` encrypted for one phone: base64 of nonce (12 bytes) + ciphertext + tag, which is the
    layout CryptoKit's AES.GCM.SealedBox(combined:) reads."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    sealed = AESGCM(base64.b64decode(key_b64)).encrypt(nonce, json.dumps(msg, ensure_ascii=False).encode(), None)
    return base64.b64encode(nonce + sealed).decode()


def unseal(key_b64: str, enc: str) -> dict:
    """The other way (what the app does); here for the tests."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    raw = base64.b64decode(enc)
    return json.loads(AESGCM(base64.b64decode(key_b64)).decrypt(raw[:12], raw[12:], None))


# -- sending
def payload(enc: str) -> dict:
    """What Apple carries: fixed words, shown only if the app cannot unseal `enc` (a phone that has
    since re-paired, say), and the sealed notification."""
    return {"aps": {"alert": {"title": "Vision", "body": "Open Vision to read this."}, "sound": "default",
                    "mutable-content": 1}, "enc": enc}


def _curl_http2() -> bool:
    """Whether the `curl` on PATH speaks HTTP/2 (Windows' own curl.exe and Git for Windows' do not)."""
    global _curl_h2
    if _curl_h2 is None:
        exe, ok = shutil.which("curl"), False
        if exe:
            try:
                r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5)
                ok = "HTTP2" in r.stdout.split()
            except (OSError, subprocess.TimeoutExpired):
                pass
        _curl_h2 = ok
    return _curl_h2


def _httpx_http2() -> bool:
    """Whether httpx with its HTTP/2 support (the `h2` package) is installed: the way to Apple without such a curl."""
    try:
        import h2  # noqa: F401
        import httpx  # noqa: F401
    except ImportError:
        return False
    return True


def _post(cfg: PushConfig, token: str, sandbox: bool, data: str, timeout: float, kind: str = "alert",
          relay: dict | None = None) -> tuple[int, str]:
    """One APNs request; (HTTP status, Apple's reason or ""). `kind` "liveactivity" is a change to a Lock
    Screen card (liveactivity.py), which Apple takes on the app's topic with its own suffix. `relay` is the
    one the phone named ({url, secret}): it goes before a key of one's own (route), and [push] relay moves it."""
    way = route(cfg, relay)
    if not way:
        raise PushError("no way to Apple for this phone: its app came with no relay, and [push] has no key")
    if way == "relay":
        url = cfg.relay.strip() or (relay or {}).get("url", "")
        return _post_relay(url, (relay or {}).get("secret", ""), token, sandbox, data, timeout, kind)
    host = HOSTS[sandbox]
    url = f"https://{host}/3/device/{token}"
    topic = cfg.topic.strip() + (".push-type.liveactivity" if kind == "liveactivity" else "")
    headers = {
        "authorization": f"bearer {make_token(cfg)}",
        "apns-topic": topic,
        "apns-push-type": kind,
        "apns-priority": "10",
        "apns-expiration": str(int(time.time()) + LIFETIME_S),
        "content-type": "application/json",
    }
    if _curl_http2():
        code, out = _send_curl(url, headers, data, timeout, host)
    elif _httpx_http2():
        code, out = _send_httpx(url, headers, data, timeout, host)
    else:
        raise PushError(NO_HTTP2)
    try:
        reason = str(json.loads(out).get("reason") or "") if out.strip() else ""
    except ValueError:
        reason = out.strip()[:120]
    if code == 403:
        global _jwt
        _jwt = None  # an expired or refused provider token: mint afresh next time
    return code, reason


def _send_curl(url: str, headers: dict, data: str, timeout: float, host: str) -> tuple[int, str]:
    """Headers go on stdin, so the provider token never shows in the process list."""
    conf = "\n".join([f'url = "{url}"'] + [f'header = "{k}: {v}"' for k, v in headers.items()]) + "\n"
    try:
        r = subprocess.run(
            ["curl", "--silent", "--http2", "--max-time", str(int(timeout)), "--write-out", "\n%{http_code}",
             "--data-binary", data, "--config", "-"],
            input=conf, capture_output=True, text=True, encoding="utf-8", timeout=timeout + 5)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PushError(f"could not reach {host}: {e}") from e
    out, _, code = r.stdout.rpartition("\n")
    if r.returncode != 0 or not code.strip().isdigit():
        raise PushError(f"could not reach {host}: {r.stderr.strip() or f'curl exit {r.returncode}'}")
    return int(code), out


def _send_httpx(url: str, headers: dict, data: str, timeout: float, host: str) -> tuple[int, str]:
    import httpx
    try:
        with httpx.Client(http2=True, timeout=timeout) as client:
            r = client.post(url, headers=headers, content=data.encode("utf-8"))
    except httpx.HTTPError as e:
        raise PushError(f"could not reach {host}: {e}") from e
    return r.status_code, r.text


def _post_relay(relay: str, secret: str, token: str, sandbox: bool, data: str, timeout: float, kind: str) -> tuple[int, str]:
    """The same request through the relay, which signs it with the app's key; for a
    notification only the sealed `enc` is read there. `secret` is the phone's, which the relay takes
    for that phone's tokens alone."""
    body = {"token": token, "sandbox": sandbox, "kind": kind, "payload": json.loads(data)}
    headers = {"Content-Type": "application/json", "User-Agent": "Vision/0.1"}
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    req = urllib.request.Request(relay.rstrip("/") + "/push", data=json.dumps(body).encode(), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            answer = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read().decode()).get("error")
        except (ValueError, AttributeError):
            why = None
        raise PushError(f"the relay said {e.code}: {why or e.reason}") from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise PushError(f"could not reach the relay: {getattr(e, 'reason', e)}") from e
    return int(answer.get("status") or 0), str(answer.get("reason") or "")


# Notifications held for a phone in quiet hours set to hold them, sent when they end. On disk beside the phones
# (0600: they hold the words), so a restart in the night loses none: [{token, kind, what (send's arguments), at}].
HELD = DATA_DIR / "push_held.json"
HELD_MAX = 50  # per phone; older ones give way
HELD_MAX_AGE = 24 * 3600  # held longer (Vision off for days): dropped, not sprung late
HELD_SHOWN = 4  # sent one by one when quiet hours end; any more come as one summing them up


def send(cfg: PushConfig, title: str, body: str = "", chat: str = "", path: Path | None = None,
         post=_post, timeout: float = 10, project: str = "", thread: str = "", category: str = "",
         approval: str = "", urgent: bool = False, picture: str = "", kind: str = "", only: set[str] | None = None,
         now: float | None = None, force: bool = False) -> list[str]:
    """Notify every registered phone (`only`: just these tokens) that wants this `kind` (push.KINDS; "" or
    "test" goes to all, muted or not); returns one line per phone that did not get it (empty = all did, or there
    are none). A phone in quiet hours set to hold gets it when they end (flush_held). `force`: past the phone's
    filters (what was held, now let out). Raises PushError when push is not set up."""
    if not ready(cfg, path):
        raise PushError("push is off: it needs an app that comes with a relay, or your own APNs key in [push], "
                        "and the `cryptography` package")
    targets = devices(path)
    if not targets:
        # Nobody to tell yet, but say now what the key here will want. With phones it is said phone by
        # phone (_post), so one reached through its relay, which needs none of it, still gets this.
        if post is _post and direct(cfg) and not (_curl_http2() or _httpx_http2()):
            raise PushError(NO_HTTP2)
        return []
    failed, gone, moved = [], [], {}
    for dev in targets:
        if only is not None and dev["token"] not in only:
            continue
        p = prefs(dev.get("prefs"))
        quiet = False
        if kind and kind != "test" and not force:
            if p["muted"] or not p["kinds"].get(kind, True):
                continue
            quiet = quiet_now(p, now) and not (kind == "ask" and p["quiet"]["asks"])
            if quiet and p["quiet"]["mode"] == "hold":
                hold(dev["token"], kind, {"title": title, "body": body, "chat": chat, "project": project, "thread": thread,
                                          "category": category, "approval": approval, "picture": picture}, now)
                continue
        label = dev.get("name") or dev["token"][:8]
        t, b, c, level = shaped(p, kind, title, body, category, quiet)
        # Quiet hours win over `urgent`, and a phone that hides the words isn't shown the picture either.
        msg = message(t, b, chat, project, thread, c, approval if c else "", urgent and not quiet, picture if p["preview"] else "", level)
        data = json.dumps(payload(seal(dev["key"], msg)), separators=(",", ":"))
        via = {"relay": dev["relay"]} if dev.get("relay") else {}
        try:
            status, reason = post(cfg, dev["token"], dev["sandbox"], data, timeout, **via)
            if status == 400 and reason == "BadDeviceToken":  # a token from the other environment
                status, reason = post(cfg, dev["token"], not dev["sandbox"], data, timeout, **via)
                if status == 200:
                    moved[dev["token"]] = not dev["sandbox"]
        except PushError as e:
            failed.append(f"{label}: {e}")
            continue
        if status == 200:
            continue
        if status == 410 or reason in GONE:
            gone.append(dev["token"])
        failed.append(f"{label}: {status} {reason}".rstrip() + (f" ({WHY[reason]})" if reason in WHY else ""))
    if gone or moved:
        with _lock:
            _save([{**d, "sandbox": moved.get(d["token"], d["sandbox"])} for d in devices(path) if d["token"] not in gone], path)
    return failed


def _read_held(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or HELD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [h for h in data if isinstance(h, dict) and h.get("token") and isinstance(h.get("what"), dict)] \
        if isinstance(data, list) else []


def _write_held(items: list[dict], path: Path | None = None) -> None:
    path = path or HELD
    if not items:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)  # what was said, in the clear
    os.replace(tmp, path)


def hold(token: str, kind: str, what: dict, now: float | None = None, path: Path | None = None) -> None:
    """Keep a notification for a phone in quiet hours until they end; the oldest give way past HELD_MAX."""
    with _lock:
        items = _read_held(path) + [{"token": token, "kind": kind, "what": what, "at": time.time() if now is None else now}]
        mine = [h for h in items if h["token"] == token]
        drop = {id(h) for h in mine[:-HELD_MAX]}
        _write_held([h for h in items if id(h) not in drop], path)


def held(token: str | None = None, path: Path | None = None) -> list[dict]:
    with _lock:
        return [h for h in _read_held(path) if token is None or h["token"] == token]


def flush_held(cfg: PushConfig, path: Path | None = None, post=_post, now: float | None = None,
               held_path: Path | None = None) -> list[str]:
    """Send what was held for each phone whose quiet hours are over: a few one by one, the rest summed up in one.
    A phone that has gone (unregistered) loses its held ones, and so does anything held longer than a day."""
    now = time.time() if now is None else now
    with _lock:
        waiting = _read_held(held_path)
        if not waiting:
            return []
        fresh = [h for h in waiting if now - float(h.get("at") or 0) <= HELD_MAX_AGE]
        if len(fresh) != len(waiting):
            _write_held(fresh, held_path)
            waiting = fresh
    by_token = {d["token"]: d for d in devices(path)}
    failed: list[str] = []
    for token in dict.fromkeys(h["token"] for h in waiting):
        mine = [h for h in waiting if h["token"] == token]
        dev = by_token.get(token)
        if dev is not None and quiet_now(prefs(dev.get("prefs")), now):
            continue
        with _lock:   # taken off before sending: a send that fails isn't held again (Apple keeps it an hour)
            _write_held([h for h in _read_held(held_path) if h["token"] != token], held_path)
        if dev is None:
            continue
        for h in mine[:HELD_SHOWN]:
            failed += send(cfg, path=path, post=post, kind=str(h.get("kind") or ""), only={token}, now=now, force=True, **h["what"])
        rest = mine[HELD_SHOWN:]
        if rest:
            failed += send(cfg, "Vision", f"{len(rest)} more came in during quiet hours. Open Vision to see them.",
                           path=path, post=post, kind="test", only={token}, now=now)
    return failed
