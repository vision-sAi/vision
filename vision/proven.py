"""Where this Vision sends another computer's key.

The browser website (web.py) and Conductor (computers.py) hold the keys of other computers and dial them at the
addresses they were paired with, which on a home network are plain http. Sent there as it used to be, the key crosses
the network in the clear, and goes to whatever has that address today. This is the apps' rule (Proven in the iPhone and
Android apps), for Vision's own dialling:

- HTTPS, or this computer itself, is used as it is.
- At an http address, whatever answers first proves it holds the key without being told it: a random nonce goes to
  POST /prove and must come back signed with the key. With the proof comes, signed the same way, the port where that
  computer answers over HTTPS and its certificate's fingerprint (tls.py). The key then goes there, to exactly that
  certificate, and nowhere else.
- A Vision from before /prove can't answer (404). It is taken on trust, over plain http as before, only until it has
  proved itself once (proved.json beside the data): after that, "I can't prove it" from its address is a no.

`route` gives where to go and how to check who answers; None means nowhere, and the key stays here. Nothing
answering at all is an OSError, so that "can't be reached" is still said as that.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from vision.config import DATA_DIR, write_private

GOOD_FOR = 120.0  # seconds a proof stands before it is asked for again
ONCE = DATA_DIR / "proved.json"  # the tags of the keys whose computers have proved themselves

_lock = threading.Lock()
_good: dict[str, tuple[float, int, str]] = {}  # origin + key's tag → (until when, HTTPS port or 0, fingerprint)
_contexts: dict[str, ssl.SSLContext] = {}      # fingerprint → a context that takes that certificate and no other


@dataclass
class Route:
    url: str                             # the address to use, the same path and query as asked
    verify: ssl.SSLContext | bool = True  # for httpx's `verify`, and (a context) for websockets' and urllib's `ssl`/`context`

    @property
    def ssl(self) -> ssl.SSLContext | None:
        return self.verify if isinstance(self.verify, ssl.SSLContext) else None


def tag(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _sign(key: str, text: str) -> str:
    return hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()


def _trusted(scheme: str, host: str) -> bool:
    if scheme in ("https", "wss"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.endswith(".localhost")


def _once(path: Path | None = None) -> set[str]:
    try:
        said = json.loads((path or ONCE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(t) for t in said} if isinstance(said, list) else set()


def proves(key: str, path: Path | None = None) -> None:
    """The computer with this key has proved itself: no address of its is trusted unproved again."""
    with _lock:
        known = _once(path)
        if tag(key) not in known:
            write_private(path or ONCE, json.dumps(sorted(known | {tag(key)})))


def context(pin: str, host: str, port: int, timeout: float = 6) -> ssl.SSLContext | None:
    """A context that trusts the certificate with this fingerprint and nothing else. The certificate is asked of the
    port itself; one with another fingerprint is somebody else's, and there is then no context (None)."""
    with _lock:
        if pin in _contexts:
            return _contexts[pin]
    pem = ssl.get_server_certificate((host, port), timeout=timeout)  # OSError when nothing answers
    if not hmac.compare_digest(hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest(), pin):
        return None
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    made.check_hostname = False  # it has no name to check: it is who it is by its fingerprint
    made.verify_mode = ssl.CERT_REQUIRED
    made.load_verify_locations(cadata=pem)
    with _lock:
        _contexts[pin] = made
    return made


def _ask(url: str, body: dict, timeout: float) -> tuple[int, str]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310  (no key goes with it)
            return resp.status, resp.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def route(url: str, key: str, timeout: float = 6, ask=_ask, once: Path | None = None, now: float | None = None) -> Route | None:
    """Where a request for `url` that carries `key` goes (see the module). Blocks: call it off the event loop."""
    parts = urlsplit(url)
    scheme, host = parts.scheme.lower(), (parts.hostname or "").lower()
    if not host or scheme not in ("http", "https", "ws", "wss"):
        return None
    if _trusted(scheme, host):
        return Route(url)
    port = parts.port or 80
    bare = f"[{host}]" if ":" in host else host
    slot = f"{bare}:{port} {tag(key)}"
    now = time.time() if now is None else now

    def moved(tls_port: int, pin: str) -> Route | None:
        if not tls_port:
            return Route(url)
        trusts = context(pin, host, tls_port, timeout)
        if trusts is None:
            return None
        secure = "wss" if scheme == "ws" else "https"
        return Route(urlunsplit((secure, f"{bare}:{tls_port}", parts.path, parts.query, parts.fragment)), trusts)

    with _lock:
        kept = _good.get(slot)
    if kept and kept[0] > now:
        return moved(kept[1], kept[2])
    if not key:
        return None
    nonce = secrets.token_urlsafe(24)
    code, text = ask(f"http://{bare}:{port}/prove", {"nonce": nonce, "key": tag(key)}, timeout)
    if code in (404, 405):
        if tag(key) in _once(once):
            return None
        with _lock:
            _good[slot] = (now + GOOD_FOR, 0, "")  # on trust for as long as a proof is, not asked with every request
        return Route(url)
    try:
        said = json.loads(text)
        proof = str(said["proof"])
    except (ValueError, KeyError, TypeError):
        return None
    if code != 200 or not hmac.compare_digest(proof, _sign(key, f"vision prove\n{nonce}")):
        return None
    tls = said.get("tls") if isinstance(said.get("tls"), dict) else {}
    try:
        tls_port, pin = int(tls.get("port") or 0), str(tls.get("pin") or "").lower()
    except (ValueError, TypeError):
        return None
    word = said.get("tls_proof")
    if word is None and tls_port:
        return None  # an HTTPS port nobody signed for
    if word is not None and not hmac.compare_digest(str(word), _sign(key, f"vision tls\n{nonce}\n{tls_port}\n{pin}")):
        return None
    proves(key, once)
    with _lock:
        _good[slot] = (now + GOOD_FOR, tls_port, pin)
    return moved(tls_port, pin)
