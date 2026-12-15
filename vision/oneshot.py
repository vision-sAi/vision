"""One quick, tool-free model call for Vision's own one-off jobs (memory import and review), on whichever
brain answers first: Claude's Haiku when Claude Code is there, else a small Codex model, else Grok. A
provider whose call fails (signed out, model gone) is passed over for a while and the next one asked.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time

# Who answers, in this order, and on which of their models: the smallest quick one each has.
# Codex's is the newest Luna it lists (codex_model), this one when its list can't be read.
PROVIDERS = ("claude", "codex", "grok")
MODELS = {"claude": "haiku", "codex": "gpt-5.6-luna", "grok": "grok-4.5"}
RETRY_S = 600       # a provider whose call failed is passed over for this long
_failed: dict[str, float] = {}


def _claude(exe: str, convo: str, cwd: str, timeout: float, prompt: str, model: str | None) -> str | None:
    """One `claude -p` started for this call."""
    from vision.brain import brain_env

    cmd = [exe, "-p", "--output-format", "json", "--model", model or MODELS["claude"],
           "--system-prompt", prompt, "--tools", "", "--max-turns", "1",
           "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
           "--setting-sources", "", "--settings", '{"disableAllHooks":true}',
           "--no-session-persistence"]
    r = subprocess.run(cmd, input=convo, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                       env=brain_env("claude"), encoding="utf-8")
    out = json.loads(r.stdout)
    if not isinstance(out, dict) or out.get("is_error"):
        return None
    return str(out.get("result") or "")


def codex_model() -> str:
    """Codex's fast, cheap model: the first Luna in its own list (newest first), else MODELS["codex"]."""
    from vision.models import _codex_models_from_cache

    return next((m.alias for m in _codex_models_from_cache() or [] if "luna" in m.alias), MODELS["codex"])


def _codex(exe: str, convo: str, cwd: str, timeout: float, prompt: str, model: str | None = None) -> str | None:
    from vision.brain import brain_env
    from vision.codex import toml_str

    last = os.path.join(cwd, "last.txt")
    cmd = [exe, "exec", "--skip-git-repo-check", "--ephemeral", "-m", model or codex_model(),
           "-c", f"model_reasoning_effort={toml_str('low')}", "-c", f"developer_instructions={toml_str(prompt)}",
           "-s", "read-only", "-C", cwd, "-o", last, "-"]
    r = subprocess.run(cmd, input=convo, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                       env=brain_env("codex"), encoding="utf-8")
    if r.returncode != 0:
        return None
    try:
        with open(last, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _grok(exe: str, convo: str, cwd: str, timeout: float, prompt: str, model: str | None = None) -> str | None:
    from vision.brain import brain_env
    from vision.grok import _HEADLESS_DISALLOWED

    path = os.path.join(cwd, "prompt.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(convo)
    cmd = [exe, "--prompt-file", path, "--verbatim", "--output-format", "streaming-json", "--cwd", cwd,
           "--no-auto-update", "--no-plan", "--always-approve", "--sandbox", "read-only", "--rules", prompt,
           "--disallowed-tools", _HEADLESS_DISALLOWED, "--model", model or MODELS["grok"], "--effort", "low"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=brain_env("grok"),
                       encoding="utf-8", stdin=subprocess.DEVNULL)
    text, ended = [], False
    for line in r.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "text" and ev.get("data"):
            text.append(ev["data"])
        elif ev.get("type") == "error":
            return None
        elif ev.get("type") == "end":
            ended = True
    return "".join(text) if ended else None


_ASK = {"claude": _claude, "codex": _codex, "grok": _grok}


def one_shot(text: str, *, prompt: str, providers=None, timeout: float = 60, models: dict | None = None,
             prefer: str | None = None) -> str | None:
    """One tool-free call with `prompt` as the system prompt and `text` as the message, on the first
    provider that answers: the quick models above, or `models` (provider → model) where given. `prefer`
    puts one provider first (a chat's own, so the call lands on the subscription already in use). None
    when no provider could answer. A failed provider is passed over for RETRY_S, for every caller."""
    from vision.clis import find_cli

    order = [p for p in PROVIDERS if p == prefer] + [p for p in PROVIDERS if p != prefer]
    for name in order:
        if providers is not None and name not in providers:
            continue
        if time.monotonic() - _failed.get(name, -RETRY_S) < RETRY_S:
            continue
        try:
            exe = find_cli(name)
        except Exception:  # noqa: BLE001  not installed
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="vision-oneshot-") as cwd:
                answer = _ASK[name](exe, text, cwd, timeout, prompt, (models or {}).get(name))
        except Exception:  # noqa: BLE001  (timed out, unreadable output: as good as failed)
            answer = None
        if answer is None:
            _failed[name] = time.monotonic()
            continue
        return answer
    return None
