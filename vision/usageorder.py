"""When usage runs out: the plans a chat, and the agents it started, may carry on with, in the order to try them.

One switch for the computer (off: a chat waits for its plan's reset, as before) and one list, kept in
<data>/usage_order.json: {"on": bool, "rows": [{provider, account, model, effort}] | null}. A row is one plan and how
to work on it: an account of a provider (accounts.py), a model of that provider and an effort, each named outright:
a row Vision fills in starts on the provider's usual model and the effort new chats have. With
no list saved the order is worked out: the other logins of the provider a chat is on first (the conversation carries
over whole), then the other providers'. An API key is never in an order Vision worked out, since it bills by the
token: the user adds one themselves.

A chat has its own say (server.Chat.when_out): "wait", "default" (this list) or "custom" (a list of its own); one
that never said follows the switch. Nothing moves anywhere when there is only one plan (`can`).
"""
from __future__ import annotations

import json
import os
import threading

from vision.config import DATA_DIR

STORE = DATA_DIR / "usage_order.json"
MODES = ("wait", "default", "custom")
_lock = threading.Lock()


def load() -> dict:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    rows = data.get("rows") if isinstance(data, dict) else None
    return {"on": bool(isinstance(data, dict) and data.get("on")), "rows": clean(rows) if isinstance(rows, list) else None}


def save(on: bool | None = None, rows: list | None = None, automatic: bool = False) -> dict:
    """Change the switch, the list, or both; `automatic`: forget the list, so the order is worked out again."""
    with _lock:
        now = load()
        if on is not None:
            now["on"] = bool(on)
        if automatic:
            now["rows"] = None
        elif rows is not None:
            now["rows"] = clean(rows)
        STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE.with_suffix(".tmp")
        tmp.write_text(json.dumps(now, indent=1), encoding="utf-8")
        os.replace(tmp, STORE)
        return now


def clean(rows) -> list[dict]:
    """Rows as they are kept: each a provider, an account, a model and an effort, none of them twice."""
    out, seen = [], set()
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("provider"):
            continue
        row = {k: str(r.get(k) or "").strip() for k in ("provider", "account", "model", "effort")}
        key = (row["provider"], row["account"])
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def plans(cfg) -> list[dict]:
    """Every plan there is to work on here: an account of a provider that is switched on and set up, with the model a
    row on it starts with. {provider, account, model, effort, label, plan, bills}."""
    from vision import accounts, providers
    from vision.models import coerce_effort, provider_default, provider_label

    usual = getattr(getattr(cfg, "brain", None), "effort", "") or ""
    out = []
    for p in providers.enabled(cfg):
        if not providers.ready(p.name, cfg):
            continue
        model = provider_default(p.name)
        if not model:
            continue
        effort = coerce_effort(model, usual)[0] or ""
        if not accounts.supported(p.name):
            out.append({"provider": p.name, "account": "", "model": model, "effort": effort, "label": provider_label(p.name), "plan": "",
                        "bills": False})
            continue
        for a in accounts.listing(p.name):
            if a["kind"] == "none":
                continue
            out.append({"provider": p.name, "account": a["id"], "model": model, "effort": effort,
                        "label": f"{provider_label(p.name)} · {a['label']}", "plan": a.get("plan") or "", "bills": a["kind"] == "key"})
    return out


def _same(row: dict, plan: dict) -> bool:
    return row["provider"] == plan["provider"] and (row.get("account") or "") == (plan.get("account") or "")


def order(cfg, rows: list[dict] | None = None, first: str = "") -> list[dict]:
    """The rows to try, each as `plans` gives it with the row's own model and effort. `rows`: a saved list (those whose
    plan has gone are left out); None: worked out, the plans of `first` (a provider) ahead of the others', no key
    among them."""
    there = plans(cfg)
    if rows is None:
        auto = [p for p in there if not p["bills"]]
        return sorted(auto, key=lambda p: p["provider"] != first) if first else auto
    out = []
    for r in rows:
        if plan := next((p for p in there if _same(r, p)), None):
            out.append({**plan, "model": r.get("model") or plan["model"], "effort": r.get("effort") or plan["effort"]})
    return out


def can(cfg) -> bool:
    """Whether there is anywhere to go: more than one plan."""
    return len(plans(cfg)) > 1


def following(mode: str, on: bool) -> str:
    """What a chat does: its own say, else the switch's ("default" when on)."""
    return mode if mode in MODES else "default" if on else "wait"


def rows_for(cfg, mode: str, custom: list[dict] | None, provider: str) -> list[dict]:
    """The order a chat on `provider` tries when its plan runs out, [] when it waits."""
    saved = load()
    how = following(mode, saved["on"])
    if how == "wait":
        return []
    return order(cfg, clean(custom) if how == "custom" else saved["rows"], first=provider)


def next_row(rows: list[dict], provider: str, account: str, tried: set | None = None) -> dict | None:
    """The first row that isn't the plan that just ran out, nor one already tried since the user last spoke."""
    from vision import accounts

    here = (provider, accounts.resolve(provider, account) if accounts.supported(provider) else "")
    for r in rows:
        key = (r["provider"], accounts.resolve(r["provider"], r["account"]) if accounts.supported(r["provider"]) else "")
        if key != here and key not in (tried or set()):
            return r
    return None


def model_of(row: dict, provider: str, model: str) -> str:
    """The model work goes on with on `row` (one from before a row named its own: the model it was on, where the
    provider is the same)."""
    from vision.models import provider_default

    return row.get("model") or (model if row["provider"] == provider else provider_default(row["provider"]))


def view(cfg) -> dict:
    """What Settings shows: the switch, the list as it stands (worked out when none is saved), every plan, and whether
    any of it can do anything."""
    saved = load()
    there = plans(cfg)
    return {"on": saved["on"], "automatic": saved["rows"] is None, "rows": order(cfg, saved["rows"]), "plans": there, "can": len(there) > 1}
