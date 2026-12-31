"""Matching and transcript helpers for conversation search."""
from __future__ import annotations

import functools
import hashlib
import re
import time


def row_ref(row: dict) -> str:
    """Stable across reopening, independent of the phone's transient row IDs."""
    return hashlib.sha256((str(row.get('role') or '') + '\0' + str(row.get('text') or '')).encode()).hexdigest()


def _one_edit(a: str, b: str) -> bool:
    """At most one insertion, deletion, substitution or adjacent transposition."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if i == len(a):
        return True
    if len(a) != len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (i + 1 < len(a) and a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def match(text: str, query: str) -> tuple[int, str] | None:
    """Score a match and return a word to center the excerpt on.

    All terms must occur in one message. Exact phrases rank above unordered exact
    terms, then prefixes and single-typo words. Short terms are never fuzzed.
    """
    folded = text.casefold()
    terms = re.findall(r'\w+', query[:256].casefold())[:8]
    if not terms:
        return None
    phrase = ' '.join(terms)
    if phrase in folded:
        return 4, terms[0]
    tokens = None
    quality = 3
    anchor = ''
    for term in terms:
        if term in folded:
            anchor = anchor or term
            continue
        if len(term) < 4:
            return None
        if tokens is None:
            tokens = re.findall(r'\w+', folded)
        found = next((word for word in tokens if abs(len(term) - len(word)) <= 1 and _one_edit(term, word)), None)
        if not found:
            return None
        quality = 2
        anchor = anchor or found
    return quality, anchor


@functools.lru_cache(maxsize=512)
def _saved_rows(provider: str, session_id: str, last_active: float, epoch: int) -> tuple[dict, ...]:
    from vision.sessions import session_history
    return tuple(session_history(provider, session_id, limit=0))


def saved_rows(provider: str, session_id: str, last_active: float) -> tuple[dict, ...]:
    # Provider metadata does not always change when the journal or transcript changes.
    return _saved_rows(provider, session_id, last_active, int(time.monotonic() // 30))


saved_rows.cache_clear = _saved_rows.cache_clear
