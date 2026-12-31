"""A look: one short model run that reads what woke a scout and reports (events.py). Event text may be written by
strangers, so what a look can do is decided here, by what it is given, not by what its prompt asks:

  Claude           Read, Grep and Glob, kept to the scout's folder by three things that each hold alone: lookguard.py in front of
                   every call, `dontAsk` (a read outside the folder would have to ask) and blockReadsOutsideWorkingDirectories.
                   No other tool, no MCP server, none of the user's settings, hooks or plugins.
  Codex            no tools: its read-only mode reads the whole disk. It gets what Vision gathered.
  a chat server    no tools: one completion.
  Grok, ACP        no look: they keep tools Vision can't take away. The user gets the plain facts.

The scout's session is never touched: a look has its own, kept nowhere.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from vision import events

TIMEOUT_S = 300
MAX_TURNS = 15
TOOLS = "Read,Grep,Glob"
GUARD = Path(__file__).with_name("lookguard.py")


class NoLook(Exception):
    """Why there is no report, in words for the user."""


def guard_command(root: str) -> list[str]:
    return [sys.executable, "-I", str(GUARD), root]


def guard_works(root: str) -> bool:
    """Claude Code lets a call through when a hook breaks (only exit 2 stops it), so the guard is tried first: it must
    refuse a path outside the folder and pass one inside."""
    def ask(path: str) -> int:
        call = json.dumps({"tool_name": "Read", "tool_input": {"file_path": path}})
        return subprocess.run(guard_command(root), input=call, capture_output=True, text=True, timeout=20).returncode

    try:
        return ask(os.path.join(root, "..", "outside")) == 2 and ask(os.path.join(root, "inside")) == 0
    except (OSError, subprocess.SubprocessError):
        return False


def claude_command(exe: str, root: str, model: str, effort: str, system: str) -> list[str]:
    """`root`: the folder it may read; "" for none, and then it has no tools."""
    settings: dict = {"disableAllHooks": True}
    if root:
        settings = {"permissions": {"blockReadsOutsideWorkingDirectories": True, "denyInsteadOfPrompting": True, "additionalDirectories": []},
                    "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": _shell_line(guard_command(root)),
                                                                          "timeout": 20, "onFailure": "block"}]}]}}
    cmd = [exe, "-p", "--output-format", "json", "--system-prompt", system, "--tools", TOOLS if root else "", "--max-turns", str(MAX_TURNS if root else 1),
           "--permission-mode", "dontAsk", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "",
           "--settings", json.dumps(settings), "--no-session-persistence"]
    if model and model != "claude":
        cmd += ["--model", model]
    return cmd + (["--effort", effort] if effort else [])


def _shell_line(argv: list[str]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline(argv)
    import shlex

    return shlex.join(argv)


def codex_command(exe: str, cwd: str, model: str, effort: str, system: str, last: str) -> list[str]:
    from vision.codex import toml_str
    from vision.codex_voice import VOICE_CONFIG

    off = {**VOICE_CONFIG, "features.apps": False, "features.hooks": False, "web_search": "disabled"}
    cmd = [exe, "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules", "-s", "read-only", "-C", cwd, "-o", last]
    for key, value in off.items():
        cmd += ["-c", f"{key}={toml_str(value) if isinstance(value, str) else json.dumps(value)}"]
    cmd += ["-c", f"developer_instructions={toml_str(system)}"]
    if effort:
        cmd += ["-c", f"model_reasoning_effort={toml_str(effort)}"]
    return cmd + (["-m", model] if model else []) + ["-"]


def run(message: str, *, cfg, brain, model: str, folder: str = "", timeout: float = TIMEOUT_S) -> dict:
    """The report on `message` (events.prompt). `brain`: the scout's thread config (its account), `cfg`: Vision's, for a chat
    server's address; `folder`: the scout's. Blocks. Raises NoLook."""
    from vision.models import coerce_effort, provider_for

    provider = provider_for(model)
    effort, _ = coerce_effort(model, "medium")
    account = getattr(brain, "account", "") if provider_for(getattr(brain, "model", "")) == provider else ""
    root = os.path.realpath(folder) if folder and os.path.isdir(folder) else ""
    if provider == "claude" and root and not guard_works(root):
        root = ""
    system = events.SYSTEM.replace("{tools}", events.SEES if provider == "claude" and root else events.BLIND)
    try:
        with tempfile.TemporaryDirectory(prefix="vision-look-", ignore_cleanup_errors=True) as empty:
            answer = _ask(provider, message, system, root, empty, model, effort, account, cfg, timeout)
    except NoLook:
        raise
    except FileNotFoundError:
        raise NoLook("its model isn't installed here") from None
    except subprocess.TimeoutExpired:
        raise NoLook(f"the look took over {timeout / 60:.0f} minutes") from None
    except Exception as e:  # noqa: BLE001  whatever the provider did: the user still gets the facts
        raise NoLook(f"the look failed ({events.plain(e, 120) or type(e).__name__})") from None
    report = events.parse(answer)
    if report is None:
        raise NoLook("the look gave no report")
    return report


def _ask(provider: str, message: str, system: str, root: str, empty: str, model: str, effort: str, account: str, cfg, timeout: float) -> str:
    from vision.brain import brain_env
    from vision.clis import find_cli
    from vision.providers import get

    if provider == "claude":
        cmd = claude_command(find_cli("claude"), root, model, effort, system)
        code, out, err = _run(cmd, message, root or empty, brain_env("claude", account=account), timeout)
        try:
            got = json.loads(out)
        except ValueError:
            raise NoLook(f"the look failed ({events.plain(err or out, 120) or f'exit {code}'})") from None
        if not isinstance(got, dict) or got.get("is_error"):
            raise NoLook(f"the look failed ({events.plain((got or {}).get('result') if isinstance(got, dict) else '', 120) or 'no answer'})")
        return str(got.get("result") or "")
    if provider == "codex":
        last = os.path.join(empty, "last.txt")
        code, _, err = _run(codex_command(find_cli("codex"), empty, model, effort, system, last), message, empty, brain_env("codex", account=account), timeout)
        if code != 0:
            raise NoLook(f"the look failed ({events.plain(err[-200:], 120) or f'exit {code}'})")
        return Path(last).read_text(encoding="utf-8")
    spec = get(provider)
    if provider == "grok" or spec is None or spec.acp is not None:  # they keep their file and web tools, and approve them by themselves
        raise NoLook("its model can't be limited to a look")
    from vision.local import _endpoint, _model_name, stream_chat

    ep = _endpoint(provider, cfg)
    body = {"model": _model_name(model, provider), "messages": [{"role": "system", "content": system}, {"role": "user", "content": message}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "report", "schema": events.SCHEMA}}}
    return stream_chat(ep.base_url, body, timeout, lambda _: None, {}, ep.headers())["text"]


def _run(cmd: list[str], message: str, cwd: str, env: dict, timeout: float) -> tuple[int, str, str]:
    """A CLI in a process group of its own, so a look past its time ends with everything it started."""
    from vision.procs import group_kwargs, kill_tree

    env = {k: v for k, v in env.items() if k not in ("VISION_CHAT", "VISION_AGENT")}
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", cwd=cwd, env=env, **group_kwargs())
    try:
        out, err = proc.communicate(message, timeout=timeout)
    except BaseException:
        try:
            kill_tree(proc.pid, force=True)
        except OSError:
            proc.kill()
        proc.communicate()
        raise
    return proc.returncode, out, err
