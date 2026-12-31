"""One look for /usage across brains.

Claude Code's own report sets the shape: a table titled "<Provider> subscription usage", one row per
window ("Current session", "Current week", "Current week (Fable)"), a bar plus a
percentage, and the reset time as "Sep 20 3:50am". Codex and Grok render through the same helpers so
the three tables read alike.
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime

from rich.console import Group
from rich.table import Table
from rich.text import Text

from vision.providers import get as _provider
from vision.providers import names as _provider_names

from vision.theme import ACCENT, DANGER, LINE, WARN, mix, truecolor

BAR_BLUE = "#5b8cff"  # where the bar's violet runs to, the apps' gradient


def bar(pct: float) -> str:
    """A 20-cell line on a quiet track: violet into blue while there's room, amber from 60%, red from 85%.
    The gradient needs 24-bit colour; without it the fill is flat violet."""
    n = min(20, max(0, int(round(pct / 5))))
    if pct >= 60:
        fill = f"[{DANGER if pct >= 85 else WARN}]{'━' * n}[/]"
    elif truecolor():
        fill = "".join(f"[{mix(ACCENT, BAR_BLUE, i / 20)}]━[/]" for i in range(n))
    else:
        fill = f"[{ACCENT}]{'━' * n}[/]"
    return f"{fill}[{LINE}]{'━' * (20 - n)}[/]"


def used_cell(pct: float | None) -> str:
    return f"{bar(pct)} [bold]{pct:4.0f}%[/bold]" if pct is not None else "?"


def resets_cell(ts: float | None) -> str:
    """Wording for a reset time: 'Sep 20 3:50am' (or 'Sep 25 11pm' on the hour)."""
    if not ts:
        return "?"
    dt = datetime.fromtimestamp(ts)
    clock = dt.strftime("%I:%M%p").lstrip("0").lower()
    if clock.startswith(":"):
        clock = "12" + clock
    if ":00" in clock:
        clock = clock.replace(":00", "")
    return f"{dt.strftime('%b')} {dt.day} {clock}"


def usage_table(provider: str, plan: str | None = None) -> Table:
    title = f"{provider} subscription usage" + (f" ({plan})" if plan else "")
    t = Table(title=title, title_style="heading", title_justify="left", header_style="table.header", box=None, padding=(0, 3, 0, 0))
    t.add_column("window")
    t.add_column("used", justify="right")
    t.add_column("resets", style="dim")
    return t


def add_window(t: Table, label: str, pct: float | None, resets: float | str | None) -> None:
    when = resets if isinstance(resets, str) else resets_cell(resets)
    t.add_row(label, used_cell(pct), when)


def _expiry(ts: float | None) -> str | None:
    if not ts:
        return None
    dt = datetime.fromtimestamp(ts)
    return f"{dt.strftime('%b')} {dt.day}"


def banked_groups(banked: dict | None) -> list[dict]:
    """The banked resets split by kind and expiry, soonest first: [{"count", "expires_at", "kind", "label"}].
    Older payloads without "resets" become one group on the soonest expiry."""
    if not banked or not banked.get("count"):
        return []
    groups = [g for g in banked.get("resets") or [] if isinstance(g, dict) and g.get("count")]
    return groups or [{"count": banked["count"], "expires_at": banked.get("expires_at"), "kind": None, "label": banked.get("label")}]


def _resets(n: int, kind: str | None) -> str:
    """'1 Full Reset', '2 Session Resets', or plain '2 resets' when the kind is unknown."""
    kind = kind or "reset"
    return f"{n} {kind}{'s' if n != 1 else ''}"


def _expires(n: int, day: str | None) -> str:
    return f"expire{'s' if n == 1 else ''} {day}" if day else "no expiry date"


def banked_text(banked: dict | None) -> str | None:
    """'1 Full Reset banked, expires Oct 22', or with several kinds or dates '2 resets banked:
    1 Full Reset expires Oct 4, 1 Full Reset expires Oct 22'; None when there are none."""
    groups = banked_groups(banked)
    if not groups:
        return None
    if len(groups) == 1:
        g = groups[0]
        day = _expiry(g.get("expires_at"))
        return f"{_resets(g['count'], g.get('kind'))} banked" + (f", {_expires(g['count'], day)}" if day else "")
    n = banked["count"]
    return f"{n} reset{'s' if n != 1 else ''} banked: " + ", ".join(
        f"{_resets(g['count'], g.get('kind'))} {_expires(g['count'], _expiry(g.get('expires_at')))}" for g in groups)


def add_banked(t: Table, banked: dict | None) -> None:
    """Rows under the windows for saved resets (Claude's /limit-reset grants, Codex's banked resets),
    one per kind and expiry date so each reset's own type and deadline show."""
    for i, g in enumerate(banked_groups(banked)):
        n, day = g["count"], _expiry(g.get("expires_at"))
        t.add_row("Banked resets" if i == 0 else "", f"[accent]{_resets(n, g.get('kind'))}[/accent]",
                  _expires(n, day) if day else "")


def _title(words: str) -> str:
    """'Full reset' -> 'Full Reset', leaving the rest of each word alone ('5 hr' stays '5 hr')."""
    return " ".join(w[:1].upper() + w[1:] for w in words.split())


def claude_reset_kind(clears: list | None) -> str | None:
    """What a Claude grant resets, from the limits it clears: session and week together are a
    Full Reset, one of them alone a Session or Weekly Reset, a model's own week (seven_day_fable)
    that model's reset. The extra-usage variant of a window adds nothing to the name."""
    wins = {c for c in clears or [] if isinstance(c, str) and "overage" not in c}
    if {"five_hour", "seven_day"} <= wins:
        return "Full Reset"
    if wins == {"five_hour"}:
        return "Session Reset"
    if wins == {"seven_day"}:
        return "Weekly Reset"
    models = sorted(w.removeprefix("seven_day_") for w in wins if w.startswith("seven_day_"))
    if len(models) == 1 and wins == {f"seven_day_{models[0]}"}:
        return f"{models[0].capitalize()} Reset"
    return None


def codex_reset_kind(title: str | None) -> str | None:
    """'Full reset (Weekly + 5 hr)' -> 'Full Reset': the credit's own title, minus the detail."""
    if not isinstance(title, str) or not title.strip():
        return None
    return _title(title.split(" (")[0].strip())


def group_by_expiry(items: list[tuple[int, float | None, str | None, str | None]]) -> list[dict]:
    """(count, expires_at, kind, label[, id]) tuples merged by kind and expiry, soonest first, undated last."""
    merged: dict[tuple, dict] = {}
    for n, ends, kind, label, *_ in items:
        g = merged.setdefault((ends, kind), {"count": 0, "expires_at": ends, "kind": kind, "label": label})
        g["count"] += n
        g["label"] = g["label"] or label
    return sorted(merged.values(), key=lambda g: (g["expires_at"] is None, g["expires_at"] or 0, g["kind"] or ""))


def footer(source: str, at: float | None = None) -> Text:
    """A dim note under the table, e.g. 'from the last reply's snapshot at 14:03:12'."""
    if at:
        return Text(f"{source} at {time.strftime('%H:%M:%S', time.localtime(at))}", style="dim")
    return Text(source, style="dim")


def usage_group(*parts) -> Group:
    return Group(*[p for p in parts if p is not None])


# ---------------------------------------------------------------- structured data (the phone's /usage page)
# Extra segments between the percent and the reset ("· 56m of 5h", "· day 3 of 7") are skipped.
USAGE_LINE = re.compile(r"^(?P<label>[^:]+):\s+(?P<pct>\d+)% used(?:\s+·\s+(?!resets\b)[^·]*?)*(?:\s+·\s+resets\s+(?P<reset>.+))?$")
# Providers with a subscription /usage can read, in registry order; a throwaway brain for one runs its
# default model (models.provider_default).
PROVIDERS = _provider_names(has_usage=True)


def _claude_reset_ts(text: str) -> float | None:
    """'Sep 22, 3:50am (America/New_York)' → epoch. With no year in it ('Jan 1, 2027, 10pm' has one), the
    year that puts it nearest to now: a reset minutes ago is past, not a year away."""
    raw = text.replace(" (America/New_York)", "").strip()
    for fmt in ("%b %d, %Y, %I:%M%p", "%b %d, %Y, %I%p"):
        try:
            return datetime.strptime(raw.upper(), fmt).timestamp()
        except ValueError:
            continue
    for fmt in ("%b %d, %I:%M%p", "%b %d, %I%p", "%b %d %I:%M%p", "%b %d %I%p"):
        try:
            dt = datetime.strptime(raw.upper(), fmt)
        except ValueError:
            continue
        now = datetime.now()
        return min((dt.replace(year=now.year + n) for n in (-1, 0, 1)), key=lambda d: abs(d - now)).timestamp()
    return None


def _window(label: str, pct: float | None, resets_at: float | None, resets: str | None = None) -> dict:
    return {
        "label": label,
        "used_percent": None if pct is None else round(float(pct), 1),
        "resets_at": resets_at,
        "resets": resets or (resets_cell(resets_at) if resets_at else None),
    }


CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage?cedar_ember=1"
# The reset grants only come back to a caller that looks like a recent Claude Code CLI
# (2.1.278 was refused with ineligible_reason "cli_version", 2.1.280 accepted, Sep 2026).
CLAUDE_MIN_CLI = "2.1.280"


def _claude_cli_version() -> str:
    """The newest installed Claude Code version, so the server's minimum moves with updates."""
    import os

    root = os.path.expanduser("~/.local/share/claude/versions")
    try:
        found = [v for v in os.listdir(root) if re.fullmatch(r"\d+\.\d+\.\d+", v)]
    except OSError:
        found = []
    key = lambda v: tuple(int(p) for p in v.split("."))
    return max(found + [CLAUDE_MIN_CLI], key=key)


def _iso_ts(s) -> float | None:
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def claude_banked(timeout: float = 10, account: str = "") -> dict | None:
    """Claude's redeemable usage-limit resets (the `/limit-reset` grants), read with Claude Code's
    own login: {"count", "expires_at", "label"}, or None when there are none or it can't be read."""
    return claude_banked_from({"cedar_ember": _claude_grants(timeout, account)})


def _claude_login(account: str = "") -> tuple[str, str | None] | None:
    """Claude Code's OAuth token and organisation for an account ("" = the default one), or None when
    it's missing or expired, or the account is an API key. An expired token is skipped rather than
    refreshed (refreshing rotates the login Claude Code itself uses)."""
    import json
    import os

    from vision import accounts
    from vision.config import cli_logins_allowed

    if not cli_logins_allowed():
        return None
    if accounts.describe("claude", account)["kind"] == "key":
        return None  # a key has no plan to read
    own = accounts.home_of("claude", account)  # another login's folder; None = Claude Code's own
    home = own or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(home, ".credentials.json"), encoding="utf-8") as f:
            oauth = json.load(f).get("claudeAiOauth") or {}
    except (OSError, ValueError):
        return None
    token, expires = oauth.get("accessToken"), oauth.get("expiresAt")
    if not token or (expires and expires / 1000 < time.time()):
        return None
    org = None
    state = os.path.join(home, ".claude.json") if own or os.environ.get("CLAUDE_CONFIG_DIR") else os.path.expanduser("~/.claude.json")
    try:
        with open(state, encoding="utf-8") as f:
            org = (json.load(f).get("oauthAccount") or {}).get("organizationUuid")
    except (OSError, ValueError):
        pass
    return token, org


def _claude_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": f"claude-cli/{_claude_cli_version()} (external, cli)",
        "x-app": "cli",
        "Accept": "application/json",
    }


def _claude_grants(timeout: float = 10, account: str = "", max_age: float | None = None) -> dict | None:
    """The raw `cedar_ember` block (grants with ids, usable_now, next_grant_id…). Undocumented
    endpoint. It answers about one read in two minutes and locks out a caller that asks faster, so an
    answer under `max_age` old (CLAUDE_BANKED_FRESH unless given; 0 = ask now) is used as it is, a 429
    leaves the account's endpoint alone for as long as it says (CLAUDE_BANKED_COOLDOWN at least), and a
    failed or skipped read falls back to the last good answer if it is under CLAUDE_BANKED_MAX_AGE old."""
    import json
    import urllib.error
    import urllib.request

    from vision import accounts

    login = _claude_login(account)
    if not login:
        return _claude_banked_cached(account)
    fresh = min(CLAUDE_BANKED_FRESH if max_age is None else max_age, CLAUDE_BANKED_MAX_AGE)
    if fresh > 0 and _claude_banked_at(account) > time.time() - fresh:
        return _claude_banked_cached(account)
    who = accounts.resolve("claude", account)
    if time.time() < _claude_throttled_until.get(who, 0.0):
        return _claude_banked_cached(account)
    req = urllib.request.Request(CLAUDE_USAGE_URL, headers=_claude_headers(login[0]))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            _claude_throttled_until[who] = time.time() + max(CLAUDE_BANKED_COOLDOWN, _retry_after(e))
        return _claude_banked_cached(account)
    except Exception:
        return _claude_banked_cached(account)
    _claude_banked_save(body, account)
    return (body or {}).get("cedar_ember")


def _retry_after(e) -> float:
    """The seconds a refusal asks for (its Retry-After header), an hour at most; 0 when it names none."""
    try:
        return min(3600.0, max(0.0, float((e.headers or {}).get("Retry-After") or 0)))
    except (AttributeError, TypeError, ValueError):
        return 0.0


CLAUDE_BANKED_FRESH = 120  # seconds a saved answer is the answer, with no request made
CLAUDE_BANKED_MAX_AGE = 600  # seconds a saved answer may stand in for a failed read
CLAUDE_BANKED_COOLDOWN = 60  # the least an account's endpoint is left alone after a 429
_claude_throttled_until: dict[str, float] = {}  # account → when its endpoint may be asked again


def _claude_banked_file(account: str = ""):
    """Each account's grants are its own: the default account keeps the old file name."""
    from vision import accounts
    from vision.config import STATE_DIR

    account = accounts.resolve("claude", account)
    return STATE_DIR / ("claude_banked.json" if account == accounts.default_id("claude") else f"claude_banked.{account}.json")


def _claude_banked_save(body: dict, account: str = "") -> None:
    """Keep only the grants block and when it was read; re-parsed on use so expiries still apply."""
    import json
    try:
        f = _claude_banked_file(account)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"at": time.time(), "cedar_ember": (body or {}).get("cedar_ember")}), encoding="utf-8")
    except OSError:
        pass


def _claude_banked_saved(account: str = "") -> dict:
    import json
    try:
        saved = json.loads(_claude_banked_file(account).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _claude_banked_at(account: str = "") -> float:
    """When the saved answer was read; 0 with none saved."""
    at = _claude_banked_saved(account).get("at")
    return float(at) if isinstance(at, (int, float)) else 0.0


def _claude_banked_cached(account: str = "") -> dict | None:
    saved = _claude_banked_saved(account)
    if not saved or time.time() - (saved.get("at") or 0) > CLAUDE_BANKED_MAX_AGE:
        return None
    return saved.get("cedar_ember")


def claude_banked_from(body: dict) -> dict | None:
    block = (body or {}).get("cedar_ember")
    if not isinstance(block, dict) or block.get("eligible") is not True:
        return None
    now = time.time()
    items = []
    for g in block.get("grants") or []:
        if not isinstance(g, dict) or g.get("paused"):
            continue
        left = g.get("resets_left")
        ends = _iso_ts(g.get("ends_at"))
        if not isinstance(left, int) or left < 1 or (ends and ends <= now):
            continue
        items.append((left, ends, claude_reset_kind(g.get("clears")), g.get("label"), g.get("id")))
    return _banked(items)


def _banked(items: list[tuple]) -> dict | None:
    """{"count", "expires_at" (soonest), "label", "resets" (per kind and expiry), "items" (one per
    reset, with the id that spends it; a grant holding two resets gives two rows)} or None when empty."""
    groups = group_by_expiry(items)
    if not groups:
        return None
    first = groups[0]
    each = [{"id": rid, "kind": kind, "expires_at": ends, "label": label}
            for n, ends, kind, label, *rest in items for rid in [rest[0] if rest else None] for _ in range(n)]
    each.sort(key=lambda r: (r["expires_at"] is None, r["expires_at"] or 0, r["kind"] or ""))
    return {"count": sum(g["count"] for g in groups), "expires_at": first["expires_at"], "label": first["label"],
            "resets": groups, "items": each}


def codex_banked(rl: dict) -> dict | None:
    """Codex's banked resets from the app-server's rateLimitResetCredits (snake-cased onto the
    rate-limit dict as reset_credits by codex.fetch_rate_limits). availableCount is the count;
    each listed credit brings its own expiry, and any the list leaves out count as undated."""
    block = (rl or {}).get("reset_credits")
    if not isinstance(block, dict):
        return None
    count = block.get("available_count")
    if not isinstance(count, int) or count < 1:
        return None
    live = [c for c in block.get("credits") or [] if isinstance(c, dict) and c.get("status") == "available"]
    items = [(1, c["expires_at"] if isinstance(c.get("expires_at"), (int, float)) else None, codex_reset_kind(c.get("title")), c.get("title"), c.get("id"))
             for c in live[:count]]
    if count > len(items):  # the list came up short: the rest have no known kind or expiry
        items.append((count - len(items), None, None, None))
    return _banked(items)


# ---------------------------------------------------------------- spending a banked reset
CLAUDE_RESET_URL = "https://api.anthropic.com/api/organizations/{org}/reset_rate_limits"


def use_banked(provider: str, reset_id: str | None = None, account: str = "") -> dict:
    """Spend one banked reset, the one `reset_id` names or else the provider's pick:
    {"ok", "outcome", "message"}, the message worded for the person. `account`: whose (a provider
    with several, accounts.py); "" = its default one."""
    p = _provider(provider)
    spend = p.hook("use_banked") if p and p.banked_resets else None
    if spend is None:
        banked = " and ".join(q.label for q in map(_provider, _provider_names(banked_resets=True)))
        return {"ok": False, "outcome": "unsupported", "message": f"Only {banked} bank resets."}
    return spend(reset_id, account=account) if p.logins else spend(reset_id)


def _pick_claude_grant(block: dict, grant_id: str | None = None) -> tuple[dict | None, str | None]:
    """The grant to spend: `grant_id` when given, else the one Claude Code would (next_grant_id when
    it is usable, else the first usable one). None and why not when it can't be used now."""
    grants = [g for g in block.get("grants") or [] if isinstance(g, dict) and (g.get("resets_left") or 0) > 0]
    if grant_id:
        grants = [g for g in grants if g.get("id") == grant_id]
        if not grants:
            return None, "That reset's already gone."
    usable = [g for g in grants if g.get("usable_now") and not g.get("paused") and isinstance(g.get("id"), str)]
    for g in usable:
        if g["id"] == block.get("next_grant_id"):
            return g, None
    if usable:
        return usable[0], None
    if any(g.get("use_requires_limit") for g in grants):
        return None, "That reset only works once you've hit a limit."
    if grants and all(g.get("paused") for g in grants):
        return None, "Claude's resets are paused right now."
    return None, "No Claude resets to use." if not grants else "Claude won't let that reset be used right now."


def use_claude_reset(grant_id: str | None = None, timeout: float = 35, account: str = "") -> dict:
    """Claude Code's `/limit-reset` claim, with Claude Code's own login. Undocumented endpoint."""
    import json
    import urllib.error
    import urllib.request
    import uuid

    from vision.config import cli_logins_allowed

    if not cli_logins_allowed():
        return {"ok": False, "outcome": "unsupported", "message": "Using a Claude reset needs read_cli_logins = true under [brain]."}
    login = _claude_login(account)
    if not login:
        return {"ok": False, "outcome": "auth_error", "message": "Claude's login has lapsed. Send Claude a message so it refreshes, then try again."}
    token, org = login
    if not org:
        return {"ok": False, "outcome": "auth_error", "message": "Couldn't find your Claude organisation; run /login in Claude Code."}
    block = _claude_grants(account=account, max_age=0)  # usable_now turns true the moment a limit is hit
    if not isinstance(block, dict) or block.get("eligible") is not True:
        return {"ok": False, "outcome": "unavailable", "message": "Couldn't read your Claude resets right now; try again in a minute."}
    grant, why = _pick_claude_grant(block, grant_id)
    if not grant:
        return {"ok": False, "outcome": "not_offered", "message": why}
    body = json.dumps({"program": "cedar_ember", "grant_id": grant["id"], "request_id": str(uuid.uuid4())}).encode()
    req = urllib.request.Request(CLAUDE_RESET_URL.format(org=org), data=body, method="POST",
                                 headers={**_claude_headers(token), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            return {"ok": False, "outcome": "rate_limited", "message": "Claude says slow down; try again in a minute."}
        if e.code in (401, 403):
            return {"ok": False, "outcome": "auth_error", "message": "Claude refused the login; run /login in Claude Code, then try again."}
        return {"ok": False, "outcome": "error", "message": f"Claude's reset failed (HTTP {e.code})."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "outcome": "error", "message": f"Couldn't reach Claude: {e}"}
    finally:
        _claude_forget(account)  # the grant count has (or may have) moved; the next read goes to the server
    result = (reply or {}).get("result")
    messages = {
        "reset": "Claude's limits are reset.",
        "not_limited": "Nothing to reset, you're not at a limit.",
        "already_used": "That reset was already used.",
        "cooldown": "Claude wants a breather between resets; try again shortly.",
        "ineligible": "Claude says this account can't use it right now.",
    }
    return {"ok": result == "reset", "outcome": result or "unavailable",
            "message": messages.get(result, "Claude couldn't do the reset right now; try again later.")}


def _claude_forget(account: str = "") -> None:
    try:
        _claude_banked_file(account).unlink()
    except OSError:
        pass


def use_codex_reset(credit_id: str | None = None, account: str = "") -> dict:
    """Codex's own reset spend, through `codex app-server`; without a credit id the backend picks."""
    import uuid

    from vision.codex import CodexError, account_env, consume_reset_credit, find_codex

    try:
        outcome = consume_reset_credit(find_codex(), str(uuid.uuid4()), credit_id, env=account_env(account))
    except CodexError as e:
        return {"ok": False, "outcome": "error", "message": str(e)}
    messages = {
        "reset": "Codex's limits are reset.",
        "nothingToReset": "Nothing to reset, you're not at a limit.",
        "noCredit": "No Codex resets left to use.",
        "alreadyRedeemed": "That reset was already used.",
    }
    return {"ok": outcome == "reset", "outcome": outcome, "message": messages.get(outcome, f"Codex said {outcome}.")}


def _claude_data(brain) -> dict:
    from concurrent.futures import ThreadPoolExecutor

    from vision import accounts

    account = getattr(brain.cfg, "account", "")
    if accounts.describe("claude", account)["kind"] == "key":
        return {"windows": [], "banked": None, "source": "live", "notes": ["An API key is billed by the token: there are no plan limits to show."]}
    with ThreadPoolExecutor(max_workers=1) as pool:  # two slow reads, side by side
        banked = pool.submit(claude_banked, 10, account)
        data = _claude_windows(brain)
        data["banked"] = banked.result()
    return data


def _claude_seen_windows(usage: dict | None) -> list[dict]:
    """The windows in the rate-limit event Claude sends with a reply (brain.last_usage)."""
    labels = {"five_hour": "Current session", "seven_day": "Current week", "seven_day_overage_included": "Current week (incl. extra usage)"}
    wins = ((usage or {}).get("info") or {}).get("unifiedWindows") or {}
    return [_window(labels.get(k, k), float(w.get("utilization") or 0) * 100, w.get("resetsAt")) for k, w in wins.items()]


def usage_seen(brain, since: float = 0) -> dict | None:
    """What the reply that just ended said of its provider's limits: {"provider", "windows", "at"}, or None
    when it said nothing since `since`. Reads memory or a local file only, so the apps' rings can move as a
    reply ends instead of waiting on a CLI. Only the windows it names: a model's own week isn't among them."""
    provider = getattr(brain, "provider", "")
    if provider == "claude":
        usage = getattr(brain, "last_usage", None) or {}
        at, windows = usage.get("at") or 0, _claude_seen_windows(usage)
    elif provider == "codex" and hasattr(brain, "_rollout_rate_limits"):
        found = brain._rollout_rate_limits() or {}
        at, windows = found.get("at") or 0, _codex_windows(found.get("rate_limits") or {})
    else:
        return None
    return {"provider": provider, "account": _account_of(brain), "windows": windows, "at": at} if windows and at >= since else None


def _account_of(brain) -> str:
    """The account a brain runs on, for a provider that can have several; "" for any other."""
    from vision import accounts

    provider = getattr(brain, "provider", "")
    return accounts.resolve(provider, getattr(getattr(brain, "cfg", None), "account", "")) if accounts.supported(provider) else ""


def _row_key(provider: str, account: str = "") -> str:
    """Where a provider's kept row lives: under its name for the default account (as before there were
    several), under name@account for another."""
    from vision import accounts

    if not account or not accounts.supported(provider) or accounts.resolve(provider, account) == accounts.default_id(provider):
        return provider
    return f"{provider}@{accounts.resolve(provider, account)}"


def _model_week(name: str) -> str:
    """A model's own week, named as the /usage text's rows are: 'Fable', else 'Current week (Opus)'."""
    return name if name == "Fable" else f"Current week ({name})"


def claude_limit_windows(limits) -> list[dict] | None:
    """The windows in Claude Code's get_usage answer (Brain.usage_limits), in the order and by the names
    of its /usage text: the session, the week, then each model's own week. None when the answer brought
    no limits (there was no answer, Claude refused the read, or the account has no plan)."""
    rl = limits.get("rate_limits") if isinstance(limits, dict) else None
    if not isinstance(rl, dict):
        return None
    windows: list[dict] = []

    def add(label: str, w) -> None:
        if isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)):
            windows.append(_window(label, w["utilization"], _iso_ts(w.get("resets_at"))))

    add("Current session", rl.get("five_hour"))
    add("Current week", rl.get("seven_day"))
    scoped = [m for m in rl.get("model_scoped") or [] if isinstance(m, dict) and isinstance(m.get("display_name"), str)]
    for m in scoped:
        add(_model_week(m["display_name"]), m)
    for name in ("Opus", "Sonnet"):  # the older per-model keys, where model_scoped doesn't already cover them
        if not any(m["display_name"].lower() == name.lower() for m in scoped):
            add(_model_week(name), rl.get(f"seven_day_{name.lower()}"))
    return windows


def _claude_windows(brain) -> dict:
    read = getattr(brain, "usage_limits", None)
    limits = read() if callable(read) else None
    windows = claude_limit_windows(limits)
    if windows is not None:
        return {"windows": windows, "source": "live"}
    # Claude Code answered, with no limits to give: its /usage text is the same read, ten times slower.
    text = None if isinstance(limits, dict) else brain.usage_report()
    if text:
        windows = []
        for line in text.splitlines():
            m = USAGE_LINE.match(line.strip())
            if not m:
                continue
            label = m.group("label")
            label = {"Current week (all models)": "Current week", "Current week (Fable)": "Fable"}.get(label, label)
            reset = (m.group("reset") or "").replace(" (America/New_York)", "")
            windows.append(_window(label, float(m.group("pct")), _claude_reset_ts(reset) if reset else None, reset or None))
        return {"windows": windows, "source": "live"}
    usage = brain.last_usage or getattr(brain, "kept_usage", brain.cached_usage)()
    if not usage:
        return {"windows": [], "error": "No usage data yet. Ask Vision something first."}
    return {
        "windows": _claude_seen_windows(usage),
        "source": "snapshot",
        "at": usage.get("at") or None,
        "notes": ["from the last reply's rate-limit event"],
    }


def _codex_window_label(mins: int) -> str:
    """A Codex limit by its length: under a day is the session; Free plans have only one, of 30 days."""
    if mins < 1440:
        return "Current session"
    if 6 * 1440 <= mins <= 8 * 1440:
        return "Current week"
    if 28 * 1440 <= mins <= 31 * 1440:
        return "Current month"
    return "Current window"


def _codex_windows(rl: dict) -> list[dict]:
    windows = []
    for key, default in (("primary", "Current session"), ("secondary", "Current week")):
        w = rl.get(key) or {}
        if not w:
            continue
        mins = w.get("window_minutes") or 0
        label = default if not mins else _codex_window_label(mins)
        windows.append(_window(label, w.get("used_percent"), w.get("resets_at")))
    return windows


def _codex_data(brain) -> dict:
    limits = brain.rate_limits()
    if not limits:
        return {"windows": [], "error": "No Codex usage yet: ask something first, or run `codex login`."}
    rl = limits["rate_limits"]
    windows = _codex_windows(rl)
    notes = []
    credits = rl.get("credits") or {}
    if credits.get("unlimited"):
        notes.append("credits: unlimited")
    elif credits.get("has_credits"):
        notes.append(f"credits: {credits.get('balance')}")
    if rl.get("rate_limit_reached_type"):
        notes.append(f"limit reached: {rl['rate_limit_reached_type']}")
    if limits.get("source") != "live":
        notes.insert(0, "from the last reply's rate-limit snapshot")
    return {
        "plan": (rl.get("plan_type") or "").capitalize() or None,
        "windows": windows,
        "banked": codex_banked(rl),
        "source": limits.get("source"),
        "at": limits.get("at"),
        "notes": notes,
    }


def grok_usage(brain) -> dict:
    """The registry's usage hook for Grok: its allowance doesn't need the brain."""
    return _grok_data()


def _grok_data() -> dict:
    from vision.grok import fetch_subscription

    from vision.config import cli_logins_allowed

    if not cli_logins_allowed():
        return {"windows": [], "error": "Grok usage is off: it needs read_cli_logins = true under [brain]."}
    sub = fetch_subscription()
    if not sub:
        return {"windows": [], "error": "Grok usage unavailable: needs a live grok.com login (run `grok login`)."}
    period = sub.get("period") or "weekly"
    window = {"weekly": "Current week", "monthly": "Current month", "daily": "Current day"}.get(period, f"Current {period}")
    windows = [_window(window, sub.get("used_percent"), sub.get("resets_at"))]
    for item in sub.get("products") or []:
        windows.append(_window(f"{window} ({item['label']})", item["percent"], sub.get("resets_at")))
    notes = []
    prepaid = sub.get("prepaid_cents") or 0
    cap = sub.get("on_demand_cap_cents") or 0
    if prepaid:
        notes.append(f"extra credits ${prepaid / 100:.2f}")
    if cap:
        notes.append(f"on-demand ${(sub.get('on_demand_used_cents') or 0) / 100:.2f} / ${cap / 100:.2f}")
    return {"plan": sub.get("plan") or None, "windows": windows, "source": "live", "notes": notes}


def usage_data(cfg, brain, provider: str, account: str = "") -> dict:
    """One provider's subscription usage as plain data, the phone's shape of `/usage`:
    {provider, plan, account, windows:[{label, used_percent, resets_at, resets}], banked:{count, expires_at, label}|None,
    notes:[…], source, at, error}.
    A brain for another provider is created on the fly (its last thread resumed, so Codex can read
    its rollout) without switching what answers the chat; so is one for another account of the
    chat's own provider (`account`; "" = the chat's, else the provider's default)."""
    from vision import accounts
    from vision.models import provider_default, provider_label

    out: dict = {"provider": provider, "label": provider_label(provider), "plan": None, "windows": [], "banked": None, "notes": [], "source": None, "at": None, "error": None}
    try:
        mine = brain is not None and brain.provider == provider
        if mine and account and accounts.supported(provider) and accounts.resolve(provider, account) != _account_of(brain):
            mine = False
        if not mine:
            from dataclasses import replace

            from vision.brain import create_brain

            base = replace(cfg.brain, model=provider_default(provider), account=account)
            if brain is not None and brain.provider == provider:
                base.model = brain.cfg.model
            brain = create_brain(base, continue_session=brain is None or brain.provider != provider)
        if accounts.supported(provider):
            who = accounts.describe(provider, getattr(brain.cfg, "account", ""))
            out["account"], out["plan"] = who, who["plan"] or None
        p = _provider(provider)
        read = p.hook("usage") if p and p.has_usage else None
        if read is None:
            out["error"] = f"no usage for {provider}"
        else:
            out.update(read(brain))
    except Exception as e:  # one unavailable CLI should not hide the other providers
        out["error"] = f"{provider_label(provider)} usage unavailable: {e}"
    return out


def usage_all(cfg, brain) -> list[dict]:
    """Every subscription provider in a stable order, fetched in parallel (each is a CLI call)."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=len(PROVIDERS)) as pool:
        return list(pool.map(lambda p: usage_data(cfg, brain, p), PROVIDERS))


# ---------------------------------------------------------------- the apps' reads: quick, and never a card gone blank
# Each read starts the provider's CLI: seconds, and far more on a machine busy with agents. So the last good
# row of each provider is kept (in memory, and on disk across a restart) and stands in for a read that is slow
# or fails, marked as the snapshot it is; the read itself carries on and the next asker gets it.
ROW_FRESH_S = 30  # a row this new is the answer as it is
ROW_PATIENCE_S = 1.5  # how long a read may keep an app waiting while there is a row to show
ROW_KEEP_S = 6 * 3600  # how old a row may be and still stand in
_rows: dict[str, dict] | None = None  # provider → {"row", "at"}
_reads: dict = {}  # provider → the Future of the read under way
_rows_lock = threading.Lock()


def _rows_file():
    from vision.config import STATE_DIR
    return STATE_DIR / "usage_rows.json"


def _kept(provider: str) -> dict | None:
    """The provider's kept {"row", "at"}, unless it is too old to show. Call with _rows_lock held."""
    global _rows
    if _rows is None:
        try:
            saved = json.loads(_rows_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        _rows = {k: v for k, v in saved.items() if isinstance(v, dict) and isinstance(v.get("row"), dict)} if isinstance(saved, dict) else {}
    kept = _rows.get(provider)
    return kept if kept and time.time() - (kept.get("at") or 0) < ROW_KEEP_S else None


def _keep(provider: str, row: dict, at: float) -> None:
    """Call with _rows_lock held."""
    _kept(provider)
    _rows[provider] = {"row": row, "at": at}
    try:
        f = _rows_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(_rows), encoding="utf-8")
    except OSError:
        pass


def _over(row: dict, windows: list[dict]) -> dict:
    """`row` with these windows in place of its own of the same name; the ones not named stay (a
    model's own week), but for the session: a report with the week and no session is of a plan without that limit."""
    new = {w["label"]: w for w in windows}
    no_session = "Current week" in new and "Current session" not in new
    kept = [new.pop(w["label"], w) for w in row.get("windows") or [] if not (no_session and w["label"] == "Current session")]
    return {**row, "windows": kept + list(new.values())}


def _stand_in(kept: dict, **more) -> dict:
    return {**kept["row"], "source": "snapshot", "at": kept["at"], **more}


def kept_session(provider: str, account: str = "") -> dict | None:
    """An account's session window as last read ({"used_percent", "resets_at", "at"}), from the kept row
    alone: nothing is fetched. None when it was never read, or too long ago to show."""
    with _rows_lock:
        kept = _kept(_row_key(provider, account))
    windows = (kept or {}).get("row", {}).get("windows") or []
    if not windows:
        return None
    return {"used_percent": windows[0].get("used_percent"), "resets_at": windows[0].get("resets_at"), "at": kept["at"]}


def usage_fresh(cfg, brain, provider: str, account: str = "") -> dict:
    """usage_data, kept for the next asker. A read that failed, or only had an older snapshot to go by, answers
    with the last good row instead: a CLI that timed out once must not blank the card. Each account of a
    provider keeps a row of its own (`account`; "" = the chat's own, else the default one)."""
    row = usage_data(cfg, brain, provider, account)
    key = _row_key(provider, (row.get("account") or {}).get("id") or account)
    now = time.time()
    with _rows_lock:
        kept = _kept(key)
        good = bool(row.get("windows")) and not row.get("error")
        if (good or row.get("notes")) and row.get("source") == "live":
            _keep(key, row, now)
            return row
        if kept is None:
            return row  # nothing better to say than what it said
        at = row.get("at") or 0
        if good and at > kept["at"]:
            _keep(key, _over(kept["row"], row["windows"]), at)
            kept = _rows[key]
        return _stand_in(kept)


def usage_quick(cfg, brain, provider: str, wait: bool = False, account: str = "") -> dict:
    """One provider's row for an app, without the wait: the kept row while it is new; else a fresh read, shared by
    everyone asking meanwhile. A read slower than ROW_PATIENCE_S answers with the kept row and `pending`, unless
    `wait` or there is none."""
    from concurrent.futures import Future, TimeoutError as Slow

    key = _row_key(provider, account or (_account_of(brain) if brain is not None and brain.provider == provider else ""))
    with _rows_lock:
        kept = _kept(key)
        if kept and time.time() - kept["at"] < ROW_FRESH_S and kept["row"].get("source") == "live":
            return {**kept["row"], "at": kept["row"].get("at") or kept["at"]}
        read = _reads.get(key)
        if read is None:
            read = _reads[key] = Future()

            def run(read=read) -> None:
                try:
                    row = usage_fresh(cfg, brain, provider, account)
                except BaseException as e:  # noqa: BLE001  the askers hear of it; the next one starts a new read
                    with _rows_lock:
                        _reads.pop(key, None)
                    read.set_exception(e)
                    return
                with _rows_lock:
                    _reads.pop(key, None)
                read.set_result(row)

            threading.Thread(target=run, daemon=True, name=f"usage-{key}").start()
    try:
        return read.result(None if wait or kept is None else ROW_PATIENCE_S)
    except Slow:
        return _stand_in(kept, pending=True)


def note_seen(seen: dict | None) -> None:
    """A reply said its provider's limits as it ended (usage_seen): the kept row moves with it, so a quick read
    just after never takes the ring back to an older figure."""
    if not seen:
        return
    key = _row_key(seen["provider"], seen.get("account") or "")
    with _rows_lock:
        kept = _kept(key)
        if kept and seen["at"] > kept["at"]:
            _keep(key, _over(kept["row"], seen["windows"]), kept["at"])


# ---------------------------------------------------------------- the conversation model's `usage` field
# Words that make a request about subscription usage. Narrow on purpose: "memory usage" or "the
# speed limit" are not about the plan, "how much Claude usage do I have left" is.
_USAGE_WORDS = re.compile(
    r"\b(?:(?:claude|codex|grok|subscription|plan|my|weekly|session|rate)[- ](?:usage|limits?|quota|allowance)|"
    r"usage (?:left|remaining|limits?|page)|how much (?:(?:claude|codex|grok) )?(?:usage|quota|allowance)|"
    r"(?:usage|quota|allowance) (?:do i have|have i got|is left)|hit (?:my|the) (?:usage )?(?:limit|cap)|"
    r"(?:limits?|usage|session|week) reset)\b",
    re.IGNORECASE,
)


def is_usage_request(text: str) -> bool:
    return bool(_USAGE_WORDS.search(text or ""))


def requested_providers(text: str) -> tuple[str, ...]:
    """The providers a usage question names, Claude when it names none ("how much usage have I got")."""
    named = tuple(p for p in PROVIDERS if re.search(rf"\b{p}\b", text or "", re.IGNORECASE))
    if re.search(r"\b(?:all|every|each)\b", text or "", re.IGNORECASE) and not named:
        return PROVIDERS
    return named or PROVIDERS[:1]


def usage_text(rows: list[dict]) -> str:
    """The phone's Usage page as a few plain lines for the conversation model: each window's percent
    used and reset, banked resets and notes, or the provider's error. Figures only, nothing secret."""
    lines = []
    for row in rows:
        head = f"{row.get('label') or row.get('provider')} subscription usage" + (f" ({row['plan']})" if row.get("plan") else "")
        if row.get("error"):
            lines.append(f"{head}: {row['error']}")
            continue
        lines.append(head + ":")
        for w in row.get("windows") or []:
            pct = w.get("used_percent")
            used = f"{pct:g}% used, {max(0.0, 100 - pct):g}% left" if pct is not None else "not reported"
            lines.append(f"- {w['label']}: {used}" + (f", resets {w['resets']}" if w.get("resets") else ""))
        banked = banked_text(row.get("banked"))
        if banked:
            lines.append(f"- {banked}")
        lines += [f"- {note}" for note in row.get("notes") or []]
        if row.get("source") != "live" and row.get("at"):
            lines.append(f"- as of {time.strftime('%H:%M', time.localtime(row['at']))}")
    return "\n".join(lines)


def prefetch(cfg, brain, prompt: str, timeout: float = 15):
    """Start fetching usage for a usage question, as the phone's /usage does (usage_data, so the same
    figures). Returns a thread whose .result holds usage_text (or .error a short reason); None when
    the request is not about usage. The caller joins it just before it needs the packet."""
    import threading

    if not is_usage_request(prompt):
        return None
    providers = requested_providers(prompt)

    def run():
        try:
            rows = usage_all(cfg, brain) if providers == PROVIDERS else [usage_data(cfg, brain, p) for p in providers]
            t.result = usage_text(rows)
        except Exception as e:  # never let a usage lookup break the conversation
            t.error = f"{type(e).__name__}: {e}"

    t = threading.Thread(target=run, daemon=True, name="usage")
    t.result = None
    t.error = None
    t.timeout = timeout
    t.start()
    return t
