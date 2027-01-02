"""A key per device.

The pairing key (remote_token) is the computer's own: the pairing code carries it, and the terminal and the desktop
app on this computer read it. An app that has it asks once for a key of its own (POST /devices) and keeps only that.
So each phone has a key that is nobody else's: one that is lost is taken away (`vision devices --revoke`, DELETE
/devices/{id}) without anything else being paired again, and the pairing key can be changed (`vision serve --new-token`)
without a phone noticing.

~/.local/share/vision/devices.json, private: [{id, name, kind, key | sealed, made, seen}]. A key is "vd_" and 32
random bytes; on Windows it is kept sealed (sealed.py). An app says which key it holds by its tag (the first 8 bytes
of its SHA-256, in hex), which is how POST /prove knows what to sign with before any key is shown.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path

from vision.config import DATA_DIR, write_private
from vision.sealed import forget_key, open_key, seal_key

FILE = DATA_DIR / "devices.json"
PREFIX = "vd_"
SEEN_EVERY = 300  # a device's "last seen" is written no more often than this

_lock = threading.RLock()
_kept: tuple[float, list[dict]] | None = None  # (the file's mtime, its devices with their keys open)


def tag(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _read(path: Path | None = None) -> list[dict]:
    global _kept
    path = path or FILE
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return []
    if path is FILE and _kept is not None and _kept[0] == mtime:
        return _kept[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = []
    rows = []
    for d in data if isinstance(data, list) else []:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        d = dict(d)
        if d.get("sealed") and not d.get("key"):
            d["key"] = open_key(str(d["sealed"]))  # "" when it can't be opened just now: it keeps its place, and lets nobody in
        if d.get("key") or d.get("sealed"):
            rows.append(d)
    if path is FILE:
        _kept = (mtime, rows)
    return rows


def _write(rows: list[dict], path: Path | None = None) -> None:
    global _kept
    out = []
    for d in rows:
        # Sealed where it can be (sealed.py), once: what is sealed already stays as it is, opened or not.
        sealed = d.get("sealed") or (seal_key(d["key"], f"device-{d['id']}") if d.get("key") else "")
        out.append({**{k: v for k, v in d.items() if k != "key"}, "sealed": sealed} if sealed else d)
    write_private(path or FILE, json.dumps(out, indent=1))
    _kept = None


def add(name: str = "", kind: str = "", path: Path | None = None) -> dict:
    """A new device and its key: {id, name, kind, key, made, seen}. The key is given this once."""
    dev = {"id": secrets.token_hex(4), "name": " ".join(str(name).split())[:60] or "A device", "kind": str(kind)[:20],
           "key": PREFIX + secrets.token_urlsafe(32), "made": time.time(), "seen": time.time()}
    with _lock:
        _write([*_read(path), dev], path)
    return dev


def listing(path: Path | None = None) -> list[dict]:
    """Every device without its key, the one seen last first."""
    with _lock:
        rows = [{k: v for k, v in d.items() if k not in ("key", "sealed")} for d in _read(path)]
    return sorted(rows, key=lambda d: d.get("seen") or 0, reverse=True)


def holder(key: str | None, path: Path | None = None) -> dict | None:
    """The device that holds `key`, None when none does. Every key is compared, whole, so the time it takes says nothing."""
    if not key or not key.startswith(PREFIX):
        return None
    found = None
    with _lock:
        for d in _read(path):
            if d.get("key") and secrets.compare_digest(key.encode(), d["key"].encode()):
                found = d
    return found


def key_tagged(which: str, path: Path | None = None) -> str:
    """The key with this tag, "" when no device has one."""
    with _lock:
        return next((d["key"] for d in _read(path) if which and d.get("key") and secrets.compare_digest(tag(d["key"]), str(which))), "")


def seen(ident: str, path: Path | None = None, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _lock:
        rows = _read(path)
        for d in rows:
            if d["id"] == ident and now - float(d.get("seen") or 0) >= SEEN_EVERY:
                d["seen"] = now
                _write(rows, path)
                return


def remove(ident: str, path: Path | None = None) -> bool:
    """Take a device's key away, by its id or the start of its name. True when there was one."""
    with _lock:
        rows = _read(path)
        gone = next((d for d in rows if d["id"] == ident), None) or next(
            (d for d in rows if ident and str(d.get("name", "")).casefold().startswith(ident.casefold())), None)
        if gone is None:
            return False
        _write([d for d in rows if d is not gone], path)
    if gone.get("sealed"):
        forget_key(str(gone["sealed"]))
    return True
