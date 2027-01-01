"""A subscription running out mid-chat.

Two things, both without any model call of their own:

- Failover: spotting a usage-limit failure in a turn that just ended, and which other provider could
  carry the conversation on (the chat does the switch and sends the message again).
- Quota: how much of the current provider's tightest window is left, from what a turn's rate-limit
  event or the last /usage already recorded, for the input box's corner and a one-time warning.
"""
from __future__ import annotations

import re
import time
import threading

# What the three CLIs say when a plan window is used up (Claude Code's result text "You've hit your
# limit", Codex's usage_limit_reached / rate_limit_reached, Grok's 429s). "limit" alone is too broad
# (a context limit, "time limit"), so each phrase is spelt out.
_LIMIT_WORDS = re.compile(
    r"usage[ _]limit|hit your (?:(?:\d+-hour|weekly|session|opus|sonnet|fable|(?:org's )?monthly(?: spend)?) )?limit|limit reached|limit_reached|rate[ _-]?limit|out of (?:extra )?usage|"
    r"quota|too many requests|\b429\b|usage cap|exceeded your",
    re.IGNORECASE,
)

STAY = "Stay"  # the option that leaves the chat where it is

WINDOW_NAMES = {
    "five_hour": "5-hour window",
    "seven_day": "weekly window",
    "seven_day_overage_included": "weekly window (incl. extra usage)",
    "primary": "5-hour window",
    "secondary": "weekly window",
}


def limit_hit(error: str, usage: dict | None = None) -> bool:
    """Whether a failed turn's error (and, for Claude, the rate-limit info recorded with it) means the
    plan's window is used up rather than anything else going wrong. A cancelled turn never counts."""
    if not error or error == "cancelled":
        return False
    if _LIMIT_WORDS.search(error):
        return True
    return _refused(usage)


def _refused(usage: dict | None) -> bool:
    """Claude's own word that the plan takes nothing now. One whose reset has been is left over from before it."""
    info = (usage or {}).get("info") if isinstance(usage, dict) else None
    if not isinstance(info, dict) or str(info.get("status") or "").lower() != "rejected":
        return False
    back = _pct(info.get("resetsAt"))
    # With paid extra usage on, every request is reported "rejected" and goes through all the same.
    return info.get("isUsingOverage") is not True and (not back or back > time.time())


# A server having a moment, a full context or an empty prepaid balance: no reset to wait for.
_NOT_A_WINDOW = re.compile(r"not your usage limit|context(?: \w+)? limit|(?:token|time|tool|output) limit|billing details", re.IGNORECASE)
_BUSY = re.compile(r"temporary capacity|request rejected \(429\)", re.IGNORECASE)  # the server's, unless Claude says it is the plan


def plan_spent(error: str, usage: dict | None = None) -> bool:
    """Whether a failed turn is one to take up again at the plan's reset (server.Chat._spent)."""
    return limit_hit(error, usage) and not _NOT_A_WINDOW.search(error) and (_refused(usage) or not _BUSY.search(error))


def order(setting) -> str | list[str]:
    """[brain].failover as the chat reads it: "ask", "off", or a list of provider names to try in turn."""
    if isinstance(setting, (list, tuple)):
        return [str(x).strip().lower() for x in setting if str(x).strip()]
    word = str(setting or "ask").strip().lower()
    return word if word in ("ask", "off") else "ask"


def candidates(cfg, current: str, tried: set[str] | None = None) -> list[tuple[str, str]]:
    """(model alias, label) for every other provider that could take the conversation now: switched on
    in /providers and set up here, in [brain].failover's order when it is a list, else /model's."""
    from vision import providers
    from vision.models import model_label, provider_default, provider_label

    chosen = order(getattr(cfg.brain, "failover", "ask"))
    names = [p.name for p in providers.enabled(cfg)]
    if isinstance(chosen, list):
        names = [n for n in chosen if n in names]
    out = []
    for name in names:
        if name == current or name in (tried or set()):
            continue
        if not providers.ready(name, cfg):
            continue
        model = provider_default(name)
        if not model:
            continue
        out.append((model, f"{provider_label(name)} · {model_label(model)}"))
    return out


def question(provider_label: str, options: list[tuple[str, str]]) -> dict:
    """The form the chat shows when a window is used up: the other providers, or stay."""
    return {
        "question": f"{provider_label}'s usage limit is hit. Carry on with another provider?",
        "header": "Limit",
        "multiSelect": False,
        "options": [{"label": label, "description": f"continue on {label.split(' · ')[0]} from the transcript so far"}
                    for _, label in options]
        + [{"label": STAY, "description": "leave it; try again once the window resets"}],
    }


# ---------------------------------------------------------------- another account of the same provider
# The cheaper way on when a plan's window is used up: the same models on another login or a key
# (vision/accounts.py), with the session itself carried over. Always asked, never taken unasked: a key
# bills by the token, and whose plan a chat spends is the user's call.
WAIT = "Wait"


def other_accounts(provider: str, current: str) -> list[dict]:
    """The provider's accounts a chat on `current` could move to (accounts.describe rows), in list order."""
    from vision import accounts

    if not accounts.supported(provider):
        return []
    current = accounts.resolve(provider, current)
    return [a for a in accounts.listing(provider) if a["id"] != current and a["kind"] != "none"]


def _clock(ts: float) -> str:
    """A reset time as people say it: "4 PM", "4:30 PM" (and the day when it is not today)."""
    t = time.localtime(ts)
    hour = time.strftime("%I", t).lstrip("0") + (time.strftime(":%M", t) if t.tm_min else "") + time.strftime(" %p", t)
    return hour if time.localtime().tm_yday == t.tm_yday else time.strftime("%a ", t) + hour


def account_question(provider: str, current: str, others: list[dict], resets_at: float = 0) -> dict:
    """The form a chat shows when its account's window is used up and the provider has others."""
    from vision import accounts

    who = accounts.describe(provider, current)["label"]
    until = f" until {_clock(resets_at)}" if resets_at and resets_at > time.time() else ""
    def about(a: dict) -> str:
        return "an API key: billed by the token, no plan limits" if a["kind"] == "key" else f"your {a['plan']} plan" if a["plan"] else "another login"
    return {
        "question": f"{who} is out of usage{until}. Carry on with another account?",
        "header": "Limit",
        "multiSelect": False,
        "options": [{"label": a["label"], "description": f"continue this chat on {about(a)}"} for a in others]
        + [{"label": WAIT, "description": "leave it; try again once the limit resets"}],
    }


def chosen_account(answers: dict | None, q: dict, others: list[dict]) -> str | None:
    """The account picked in the form (its id), or None for Wait / a dismissed form."""
    pick = (answers or {}).get(q["question"], "")
    return next((a["id"] for a in others if a["label"] == pick), None)


def chosen(answers: dict | None, q: dict, options: list[tuple[str, str]]) -> str | None:
    """The model picked in the form, or None for Stay / a dismissed form."""
    pick = (answers or {}).get(q["question"], "")
    for model, label in options:
        if pick == label:
            return model
    return None


# ---------------------------------------------------------------- quota


def _pct(value) -> float | None:
    try:
        pct = float(value)
    except (TypeError, ValueError):
        return None
    return pct


def _windows(provider: str, data: dict) -> list[tuple[float, str, float | None]]:
    """Each window of a provider as (percent used, its name, when it resets), from the data it records on its own:
    Claude's rate-limit event (brain.last_usage), Codex's rate_limits dict, Grok's subscription dict."""
    windows: list[tuple[float, str, float | None]] = []
    if provider == "claude":
        for key, w in ((data.get("info") or {}).get("unifiedWindows") or {}).items():
            used = _pct((w or {}).get("utilization"))
            if used is not None:
                windows.append((used * 100, WINDOW_NAMES.get(key, key.replace("_", " ")), (w or {}).get("resetsAt")))
    elif provider == "codex":
        for key in ("primary", "secondary"):
            w = data.get(key) or {}
            used = _pct(w.get("used_percent"))
            if used is not None:
                mins = int(w.get("window_minutes") or 0)
                name = WINDOW_NAMES[key] if not mins else ("5-hour window" if mins < 1440 else ("weekly window" if mins == 10080 else "window"))
                windows.append((used, name, w.get("resets_at")))
    elif provider == "grok":
        used = _pct(data.get("used_percent"))
        if used is not None:
            period = data.get("period") or "weekly"
            windows.append((used, f"{period} allowance", data.get("resets_at")))
    return windows


def quota(provider: str, data: dict | None) -> dict | None:
    """The tightest window of a provider as {"left": percent, "window": name, "resets_at": ts | None}
    (see _windows). None when nothing is known yet."""
    windows = _windows(provider, data) if isinstance(data, dict) else []
    if not windows:
        return None
    used, name, resets = max(windows, key=lambda w: w[0])
    return {"left": max(0.0, min(100.0, 100.0 - used)), "window": name, "resets_at": resets}


def source(brain) -> dict | None:
    """What `quota` reads for this brain, from memory or a local file only (never a network or model call)."""
    provider = getattr(brain, "provider", "")
    if provider == "claude":
        return getattr(brain, "last_usage", None) or getattr(brain, "kept_usage", brain.cached_usage)()
    if provider == "codex":
        read = getattr(brain, "_rollout_rate_limits", None)
        found = read() if read else None
        return (found or {}).get("rate_limits")
    if provider == "grok":
        from vision.grok import last_subscription

        return last_subscription()
    return None


def in_words(ts: float | None, now: float | None = None) -> str:
    """'40m', '3h 10m', '2d': how long until a window resets ('' when unknown or past)."""
    if not ts:
        return ""
    left = float(ts) - (time.time() if now is None else now)
    if left <= 0:
        return ""
    mins = int(left // 60)
    if mins < 60:
        return f"{max(1, mins)}m"
    hours, mins = divmod(mins, 60)
    if hours < 24:
        return f"{hours}h {mins}m" if mins else f"{hours}h"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h" if hours else f"{days}d"


def corner_text(q: dict | None) -> str:
    """'38% left' for the corner label; '' when the quota is unknown."""
    if not q:
        return ""
    return f"{round(q['left'])}% left"


def low(q: dict | None, warn_pct: float) -> bool:
    return bool(q) and q["left"] <= float(warn_pct or 0)


def warning(provider_label: str, q: dict | None, warn_pct: float) -> str:
    """"Claude's 5-hour window is nearly used up (12% left, resets in 40m)" once a window crosses the
    threshold; '' above it."""
    if not low(q, warn_pct):
        return ""
    when = in_words(q.get("resets_at"))
    tail = f", resets in {when}" if when else ""
    state = "used up" if q["left"] <= 0 else "nearly used up"
    return f"{provider_label}'s {q['window']} is {state} ({round(q['left'])}% left{tail})"


def key(q: dict | None) -> tuple | None:
    """What makes a warning new again: another window, or the same one after it reset."""
    return (q["window"], q.get("resets_at")) if q else None


# Automatic choice for scout workers when the backup list is empty (or runs out). A worker keeps the tier
# of the model it was started on: heavy work goes to another provider's strongest model, routine work to
# another provider's cheap one. Sonnet is only ever that: where routine work lands when GPT is out. It is
# never picked for heavy work, and Haiku never at all; the user or the coordinator can still name them.
AUTO_PICKS = {"heavy": {"claude": ("opus",), "codex": ("astra",)}, "light": {"codex": ("sol",), "claude": ("sonnet",)}}
LIGHT_WORDS = {"sol", "terra", "luna", "sonnet", "haiku", "mini", "nano", "fast", "lite"}
LOW_PCT = 5  # a provider with this little of its tightest window left is treated as used up


def tier(model: str) -> str:
    """"light" for the cheap everyday models, "heavy" for everything else."""
    return "light" if LIGHT_WORDS & set(re.split(r"[-/. ]", (model or "").lower())) else "heavy"


def auto_model(provider: str, level: str = "heavy") -> str:
    """The model automatic selection uses for `provider` at a tier: its best listed match. Heavy falls
    back to the provider's default; light returns "" where the provider has no cheap model to trust."""
    from vision.models import listed, provider_default

    for want in AUTO_PICKS[level].get(provider, ()):
        for m in listed(provider):
            if m.alias == want or want in m.alias.split("-"):
                return m.alias
    return provider_default(provider) if level == "heavy" else ""


_codex_seen: tuple[float, dict | None] = (0.0, None)


def codex_limits() -> dict | None:
    """The newest rate_limits Codex wrote to any session (a local read, cached a minute). With several
    accounts, the default one's (what a worker starts on): a session does not say whose limits it holds."""
    from vision import accounts

    if accounts.saved("codex"):
        from vision.codex import kept_limits

        return (kept_limits() or {}).get("rate_limits")
    global _codex_seen
    import glob
    import json
    import os

    if time.time() - _codex_seen[0] < 60:
        return _codex_seen[1]
    found = None
    try:
        from vision.codex import CODEX_SESSIONS

        days = sorted(glob.glob(os.path.join(CODEX_SESSIONS, "*", "*", "*")), reverse=True)[:3]
        files = sorted((f for d in days for f in glob.glob(os.path.join(d, "rollout-*.jsonl"))),
                       key=os.path.getmtime, reverse=True)[:5]
        for path in files:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    if '"rate_limits"' in line:
                        try:
                            rl = (json.loads(line).get("payload") or {}).get("rate_limits")
                        except ValueError:
                            continue
                        if rl:
                            found = rl
            if found:
                break
    except (OSError, ImportError):
        found = None
    _codex_seen = (time.time(), found)
    return found


def provider_quota(provider: str) -> dict | None:
    """What's known of a provider's tightest window without a brain or a model call."""
    try:
        if provider == "claude":
            from vision.brain import Brain

            return quota("claude", Brain.cached_usage())
        if provider == "codex":
            return quota("codex", codex_limits())
        if provider == "grok":
            from vision.grok import last_subscription

            return quota("grok", last_subscription())
    except Exception:
        return None
    return None


def spent(q: dict | None, now: float | None = None) -> bool:
    """A known window that is (nearly) used up and hasn't reset yet."""
    if not q or q["left"] > LOW_PCT:
        return False
    try:
        resets = float(q.get("resets_at") or 0)
    except (TypeError, ValueError):
        resets = 0
    return not resets or resets > (time.time() if now is None else now)


def usage_line(cfg) -> str:
    """'Usage left: Claude 62% (5-hour window), GPT 1% (weekly window, resets in 3h)' for the coordinator."""
    from vision import providers
    from vision.models import provider_label

    parts = []
    for p in providers.enabled(cfg):
        q = provider_quota(p.name)
        if not q:
            continue
        when = in_words(q.get("resets_at"))
        parts.append(f"{provider_label(p.name)} {round(q['left'])}% ({q['window']}" + (f", resets in {when}" if when else "") + ")")
    return ("Usage left: " + ", ".join(parts) + ".") if parts else ""


class ScoutLimits:
    """One provider cooldown table shared by the server's scouts and threads."""

    def __init__(self):
        self.lock = threading.Lock()
        self.until: dict[str, float] = {}

    def order(self, cfg, project, current, level="heavy") -> list[str]:
        """Models to try: for routine work other providers' cheap models first; then the scout's own
        backup list (if any); then the other providers' strongest."""
        from vision import providers
        from vision.models import provider_for

        setting = (project.get("settings") or {}).get("scout_backups") or getattr(cfg.brain, "scout_backups", "")
        if str(setting).strip().lower() == "off":
            return []
        listed = [m.strip() for m in str(setting).split(",") if m.strip() and m.strip().lower() != "auto"]
        here = provider_for(current)
        others = [p.name for p in providers.enabled(cfg) if p.name != here]
        cheap = [auto_model(name, "light") for name in others] if level == "light" else []
        return list(dict.fromkeys(m for m in cheap + listed + [auto_model(name) for name in others] if m))

    def free(self, cfg, model) -> bool:
        """Whether `model`'s provider can take work now: set up, not cooling down, usage left."""
        from vision.models import provider_for
        from vision import providers

        name = provider_for(model)
        with self.lock:
            cooling = self.until.get(name, 0) > time.time()
        return (not cooling and name in {p.name for p in providers.enabled(cfg)} and providers.ready(name, cfg)
                and not spent(provider_quota(name)))

    def choose(self, cfg, project, current, *, failed=False, reset=0, home=""):
        """Return the next allowed model and, when exhausted, the earliest retry time. `home`: the model
        the worker was started on, which sets the tier it stays in."""
        from vision.models import provider_for
        from vision import providers

        level = tier(home or current)
        order = self.order(cfg, project, current, level)
        if not order:
            return current, 0
        now = time.time()
        provider = provider_for(current)
        with self.lock:
            if failed:
                self.until[provider] = max(self.until.get(provider, 0), reset if reset > now else now + 900)
            blocked = dict(self.until)
        if blocked.get(provider, 0) <= now:
            return current, 0
        retry = blocked[provider]
        enabled = {p.name for p in providers.enabled(cfg)}
        for model in order:
            name = provider_for(model)
            if name not in enabled or name == provider:
                continue
            if blocked.get(name, 0) > now:
                retry = min(retry, blocked[name])
            elif providers.ready(name, cfg) and not spent(provider_quota(name), now):
                return model, 0
        return current, retry


def scout_limit(error):
    if not error or re.search(r"(?:context|token|time|tool|output) limit", error, re.I):
        return False
    return limit_hit(error) or bool(re.search(r"hit your (?:\d+-hour|weekly|daily) limit", error, re.I))


def reset_time(brain):
    try:
        return float((quota(brain.provider, source(brain)) or {}).get("resets_at") or 0)
    except (AttributeError, TypeError, ValueError, OSError):
        return 0


def back_at(brain, error: str = "", now: float | None = None) -> float:
    """When a plan that has just run out has usage again: the last reset among its used-up windows (with the week
    spent too, the 5-hour window's helps nobody), else what the error itself says. 0 when nothing does."""
    from vision.carry import said_back

    now = time.time() if now is None else now
    resets = []
    try:
        data = source(brain)
        if isinstance(data, dict):
            resets = [w[2] for w in _windows(brain.provider, data) if w[0] >= 99.5]
            info = data.get("info")
            if isinstance(info, dict) and str(info.get("status") or "").lower() == "rejected":
                resets.append(info.get("resetsAt"))
    except (AttributeError, TypeError, ValueError, OSError):
        pass
    known = [t for t in (_pct(r) for r in resets) if t]
    if ahead := [t for t in known if t > now]:
        return max(ahead)
    said = said_back(error or "", now)
    if said and known:  # "resets 4pm", read just after four, is the reset that has been, not tomorrow's
        t = time.localtime(said)
        before = time.mktime((t.tm_year, t.tm_mon, t.tm_mday - 1, t.tm_hour, t.tm_min, 0, 0, 0, -1))
        if any(abs(before - t) < 120 for t in known):
            return 0
    return said


# ---------------------------------------------------------------- the form a chat in `vision serve` shows
LEAVE = "Leave it"


_NO = re.compile(r"\s*(?:no|nope|don'?t|stop|cancel|leave(?: it)?|never ?mind)\W*", re.IGNORECASE)


def limit_answer(answers: dict | None, form: dict, picks: dict[str, tuple[str, str]]) -> tuple[str, str, str]:
    """What the user made of limit_question's form: what they picked, as its picks say it ("" when they let it go by,
    "said" when they only typed something), and the words they typed, with a pick or without."""
    said = str((answers or {}).get(form["question"]) or "").strip()
    for label, pick in picks.items():  # the apps join a pick and what is typed beside it with a comma
        if said == label or said.startswith(label + ", "):
            return *pick, said[len(label) + 2:].strip()
    if not said or _NO.fullmatch(said):
        return "leave" if said else "", "", ""
    return "said", "", said


def limit_question(who: str, back: float, others: list[dict], models: list[tuple[str, str]], unanswered: str = "") -> tuple[dict, dict[str, tuple[str, str]]]:
    """What a chat asks when its plan runs out: to wait for the reset (`back`, 0 when nobody knows when), to go on now
    on another account of the provider (`others`, accounts.describe rows) or on another provider (`models`, as
    candidates gives them), or to be left alone. Returns the form and what each answer means: ("wait" | "account" |
    "model" | "leave", the account's id or the model). `unanswered`: what the chat does by itself when nobody answers."""
    from vision.carry import when

    def about(a: dict) -> str:
        return "an API key: billed by the token, no plan limits" if a["kind"] == "key" else f"your {a['plan']} plan" if a["plan"] else "another login"

    wait = f"Carry on here {when(back)}" if back else "Try again by itself"
    options = [(wait, "by itself, once there is usage again" if back else "every so often, until there is usage again", ("wait", ""))]
    options += [(a["label"], f"carry on now on {about(a)}", ("account", a["id"])) for a in others]
    options += [(label, f"carry on now on {label.split(' · ')[0]}, from the conversation so far", ("model", model)) for model, label in models]
    options.append((LEAVE, "nothing more happens until you send a message", ("leave", "")))
    return ({
        "question": f"{who} is out of usage" + (f". There is more {when(back)}" if back else "") + ". How should this chat carry on?" + (f" {unanswered}" if unanswered else ""),
        "header": "Limit",
        "multiSelect": False,
        "options": [{"label": label, "description": text} for label, text, _ in options],
    }, {label: pick for label, _, pick in options})
