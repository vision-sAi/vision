"""Keys kept out of what Vision writes down.

A chat can come to hold a key: one pasted into a message, or a file of them a model printed. Vision keeps
its own record of chats (the journals a crashed chat is recovered from, the agent and tool rows of past
replies), and a key in there outlives the chat as plain text. `scrub` takes out what is certainly a key:
the shapes providers give theirs, private key blocks, and this computer's own pairing key. It is narrow on
purpose (no guessing at long hex or base64, which would eat commit ids and hashes), so the text a chat is
recovered from is otherwise what was said.

What a provider's own CLI keeps (Claude Code's transcripts, Codex's sessions) is not Vision's to rewrite.
"""
from __future__ import annotations

import re

from vision.config import TOKEN_FILE

# Each is a shape only a key has. Letters, digits, - and _ only, so a match is the same in text and inside a
# JSON string, and what replaces it needs no escaping there.
_SHAPES = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"sk-ant-[A-Za-z0-9_-]{20,}"           # Anthropic: API keys, and a login's access and refresh tokens
    r"|sk-[A-Za-z0-9_-]{32,}"              # OpenAI, OpenRouter (sk-or-…), and the many that copied the prefix
    r"|gsk_[A-Za-z0-9]{32,}"               # Groq
    r"|xai-[A-Za-z0-9]{32,}"               # xAI
    r"|gh[pousr]_[A-Za-z0-9]{30,}"         # GitHub
    r"|github_pat_[A-Za-z0-9_]{40,}"
    r"|AKIA[0-9A-Z]{16}"                   # AWS access key id
    r"|xox[baprs]-[A-Za-z0-9-]{20,}"       # Slack
    r"|AIza[0-9A-Za-z_-]{35}"              # Google
    r"|vd_[A-Za-z0-9_-]{40,}"              # a Vision device's own key (devices.py)
    r")")
# As text and as a JSON string carries it (\n written out), which is why the middle is anything, lazily.
_PRIVATE_KEY = re.compile(r"-----BEGIN ([A-Z ]*)PRIVATE KEY-----.*?-----END \1PRIVATE KEY-----", re.DOTALL)

_pairing: tuple[float, str] | None = None  # (the file's mtime, the key)


def _pairing_key() -> str:
    """This computer's pairing key, read again only when the file changes (`vision serve --new-token`)."""
    global _pairing
    try:
        mtime = TOKEN_FILE.stat().st_mtime
    except OSError:
        return ""
    if _pairing is None or _pairing[0] != mtime:
        try:
            _pairing = (mtime, TOKEN_FILE.read_text(encoding="utf-8").strip())
        except OSError:
            return ""
    return _pairing[1]


def _gone(match: re.Match) -> str:
    return f"[key removed ····{match.group(0)[-4:]}]"


def scrub(text: str) -> str:
    """`text` with every certain key taken out; the last four characters stay, to tell which it was."""
    if not text:
        return text
    if "-----BEGIN " in text:
        text = _PRIVATE_KEY.sub("[private key removed]", text)
    text = _SHAPES.sub(_gone, text)
    own = _pairing_key()
    if len(own) >= 16 and own in text:
        text = text.replace(own, "[pairing key removed]")
    return text
