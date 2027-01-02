"""Secrets as Vision's own files keep them: not in the file.

On Windows a key is sealed by Windows for the signed-in user (DPAPI) and the file holds that ("dpapi:…"). On a Mac
it goes into the user's login keychain and the file holds its name there ("keychain:…"). Either way a file printed
into a chat, copied into a backup or read by another user shows no key. On Linux there is no such place without
asking the user for a password, and the files are private to the user instead (config.write_private).

Sealing never loses a key: what can't be sealed (no keychain to be had, an odd character) stays in the file as it was,
and a sealed one that can't be opened just now (the keychain is locked) keeps its place in the file for when it can.
"""
from __future__ import annotations

import base64
import re
import subprocess
import sys

SERVICE = "Vision"           # what the keychain lists them under
SECURITY = "/usr/bin/security"
_PLAIN = re.compile(r"[A-Za-z0-9._~+/=:@-]{1,4096}")  # what is written into a `security` command without quoting trouble


def _dpapi(data: bytes, protect: bool) -> bytes:
    """What Windows seals, only this user on this computer opens."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    held = ctypes.create_string_buffer(data, len(data))
    given, got = Blob(len(data), ctypes.cast(held, ctypes.POINTER(ctypes.c_char))), Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    seal = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not seal(ctypes.byref(given), None, None, None, None, 0x1, ctypes.byref(got)):  # 0x1: never a prompt
        raise OSError("Windows could not " + ("seal" if protect else "open") + " the key")
    try:
        return ctypes.string_at(got.data, got.size)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree(ctypes.cast(got.data, ctypes.c_void_p))


def _keychain(*args: str, said: str | None = None) -> tuple[bool, str]:
    """One `security` command: (whether it worked, what it printed). `said`: commands given on its input (`-i`), which
    is how a secret reaches it without ever being in the list of running processes."""
    try:
        r = subprocess.run([SECURITY, *args], input=said, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    return r.returncode == 0, r.stdout.strip("\n")


def seal_key(key: str, name: str = "") -> str:
    """Where a key is kept in place of the file, as the file then says it: "dpapi:…" (Windows), "keychain:<name>" (a
    Mac; `name` is what it is kept under, one per key). "" when it can't be kept there, and so stays in the file."""
    if not key:
        return ""
    if sys.platform == "win32":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(key.encode(), True)).decode()
        except (OSError, AttributeError):
            return ""
    if sys.platform == "darwin" and name and _PLAIN.fullmatch(name) and _PLAIN.fullmatch(key):
        _keychain("-i", said=f'add-generic-password -a "{name}" -s "{SERVICE}" -l "Vision: {name}" -w "{key}" -U\n')
        # Said to be kept only once it has been read back: a locked keychain takes nothing, and says little.
        return f"keychain:{name}" if open_key(f"keychain:{name}") == key else ""
    return ""


def open_key(sealed: str) -> str:
    """The key again; "" when it can't be had just now (another computer's or user's file, a locked keychain)."""
    if sys.platform == "win32" and sealed.startswith("dpapi:"):
        try:
            return _dpapi(base64.b64decode(sealed[6:]), False).decode()
        except (OSError, ValueError, AttributeError):
            return ""
    if sys.platform == "darwin" and sealed.startswith("keychain:") and _PLAIN.fullmatch(sealed[9:]):
        ok, out = _keychain("find-generic-password", "-a", sealed[9:], "-s", SERVICE, "-w")
        return out if ok else ""
    return ""


def forget_key(sealed: str) -> None:
    """Take a key out of where it was kept (its account or device is gone). The file's own line goes with the row."""
    if sys.platform == "darwin" and sealed.startswith("keychain:") and _PLAIN.fullmatch(sealed[9:]):
        _keychain("delete-generic-password", "-a", sealed[9:], "-s", SERVICE)
