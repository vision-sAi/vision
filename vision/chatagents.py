"""Agents of a chat on another subscription: `vision agent "the task" --model gpt-6.3-astra`.

The chat's model runs the command from its shell, in the background. It works the task on that model with the
worker the voice conversation and project threads use (vision/supervisor.py), and prints the report, which the
chat's model gets as the command's output. In a chat of `vision serve` the run also shows as an agent row like
Claude's own: a frame goes to POST /chats/<id>/agent whenever something changed, and every BEAT_S in any case,
so the server knows it is alive; the reply carries "stop" once the user has stopped it there.

It spends a subscription, so it is only for a provider whose command the user took off [brain].denied_tools
(brain.open_providers), and an agent can't start agents of its own (VISION_AGENT).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from vision.config import STATE_DIR

KEPT_DIR = STATE_DIR / "chat-agents"  # one small file per agent, for `--continue`
KEEP = 60           # the newest of those files that stay
QUIET_S = 4 * 3600  # as a thread's: no tool call for this long is taken for hung
BEAT_S = 2.0        # how often the chat hears from an agent that is at work
LOST_S = 20.0       # one the chat hasn't heard from for this long has gone (its command was killed)
NESTED = "an agent can't start agents of its own"
ID = re.compile(r"^plan-[0-9a-f]{8}$")
COMMAND = re.compile(r"(?:^|[\s;&|(\"'/\\])vision(?:\.cmd|\.exe)?[\"']?\s+agent\s")  # a background command that is one


def refusal(model: str, denied: list[str] | None) -> str:
    """Why an agent may not run on `model` here, or "" when it may."""
    return NESTED if os.environ.get("VISION_AGENT") else blocked(model, denied)


def blocked(model: str, denied: list[str] | None, own: str = "") -> str:
    """Why nothing may be spent on `model`'s subscription, or "" when it may. `own`: the provider of the chat that asks,
    which spends that one anyway."""
    from vision.brain import open_providers
    from vision.models import model_label, provider_for, provider_label
    from vision.providers import cap

    provider = provider_for(model)
    cli = cap(provider, "cli")
    if not cli or provider == own or provider in open_providers(denied):
        return ""  # a local server spends nothing
    return (f"{model_label(model) or model} would spend the user's {provider_label(provider)} subscription, and that is blocked. The user "
            f"allows it by taking Bash({cli}:*) off the never-allowed list (Settings › Permissions, or denied_tools in config.toml).")


def label_of(task: str, title: str = "") -> str:
    words = " ".join((title or task).split())
    return words if len(words) <= 60 else words[:59].rstrip() + "…"


# -- what `--continue` needs ----------------------------------------------------------
def keep(record: dict) -> None:
    try:
        KEPT_DIR.mkdir(parents=True, exist_ok=True)
        (KEPT_DIR / f"{record['id']}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        for old in sorted(KEPT_DIR.glob("plan-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
            old.unlink()
    except OSError:
        pass  # the run stands; it only can't be continued


def kept(ref: str) -> dict:
    """The agent `ref` names (its id, with or without `plan-`). ValueError when there is none to continue."""
    name = ref if ref.startswith("plan-") else f"plan-{ref}"
    try:
        if not ID.match(name):
            raise ValueError
        record = json.loads((KEPT_DIR / f"{name}.json").read_text(encoding="utf-8"))
        if not record.get("session"):
            raise ValueError
        return record
    except (OSError, ValueError):
        raise ValueError(f"no agent {ref} to continue") from None


# -- the row in the chat --------------------------------------------------------------
class Row:
    """Keeps the chat's row up to date from a thread of its own, so a slow server never holds the work up.
    `send(frame)` returns the server's answer, None when it can't be reached."""

    def __init__(self, run, send: Callable[[dict], dict | None], on_stop: Callable[[], None]):
        self.run, self.send, self.on_stop = run, send, on_stop
        self._change = threading.Event()
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._go, daemon=True, name="chat-agent-row")

    def start(self) -> None:
        self._thread.start()

    def changed(self) -> None:
        self._change.set()

    def _post(self) -> bool:
        from vision.brain import agent_frame

        reply = self.send(agent_frame(self.run))
        if reply is None:
            return True  # restarting, perhaps: the next beat tries again
        if reply.get("stop") and not self._over.is_set():
            self.on_stop()  # with every beat until it's over: the first can land before the run has got going
        return bool(reply.get("shown", True))

    def _go(self) -> None:
        while not self._over.is_set():
            self._change.clear()
            if not self._post():
                return  # the chat has nowhere to show it (it runs in a terminal, or its reply is over)
            self._change.wait(BEAT_S)
            self._over.wait(0.3)  # a burst of tool calls goes as one frame

    def finish(self) -> None:
        """The last frame, which closes the row."""
        self._over.set()
        self._change.set()
        self._thread.join(5)
        self._post()


def sender(chat: str) -> Callable[[dict], dict | None] | None:
    """Posts frames to the chat's row on this machine's server, or None with no server."""
    import urllib.request

    from vision.remote import running_server

    server = running_server() if chat else None
    if server is None:
        return None

    def send(frame: dict) -> dict | None:
        req = urllib.request.Request(f"{server['url']}/chats/{chat}/agent", data=json.dumps(frame).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {server['token']}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310  (our own loopback server)
                return json.loads(resp.read().decode() or "{}")
        except (OSError, ValueError):
            return None

    return send


# -- the run --------------------------------------------------------------------------
def report(run, ref: str) -> str:
    """What the chat's model reads once the agent has stopped."""
    r = run.result or {}
    lines = [f"agent {ref}: {run.state.replace('_', ' ')}"]
    if run.error and run.error != r.get("summary"):
        lines.append(run.error)
    if r.get("summary"):
        lines += ["", r["summary"].strip()]
    for title, key in (("Changed", "changes"), ("Checks", "checks"), ("Findings", "findings"), ("Decided", "decisions"), ("Files", "artifacts")):
        items = [str(x).strip() for x in r.get(key) or [] if str(x).strip()]
        if items:
            lines += ["", f"{title}:"] + [f"- {x}" for x in items]
    if question := (run.question or r.get("question") or "").strip():
        lines += ["", f"Asks: {question}"]
    if run.session_id:
        lines += ["", f"To go on with it: vision agent --continue {ref.removeprefix('plan-')} \"message\""]
    return "\n".join(lines)


def start(cfg, task: str, *, title: str = "", workdir: str = "", before: dict | None = None, chat: str = "",
          send: Callable[[dict], dict | None] | None = None, started: Callable[[str], None] | None = None, factory: Callable | None = None):
    """Run one agent to its stop: (its id, the supervisor's Run). `before`: a kept agent to go on with, `task` then being
    the message to it. `send` and `factory` stand in for the server and the worker in tests."""
    from vision.brain import AgentRun
    from vision.models import model_label
    from vision.runs import make_worker
    from vision.supervisor import Supervisor

    ref = f"plan-{uuid.uuid4().hex[:8]}"
    workdir = str(Path(workdir or (before or {}).get("workdir") or os.getcwd()).expanduser().resolve())
    label = label_of(task, title or (before or {}).get("label") or "")
    row = AgentRun(ref, model_label(cfg.brain.model) or cfg.brain.model, label, model=cfg.brain.model, effort=cfg.brain.effort or "",
                   started=time.monotonic(), prompt=task)

    def worker(model, effort, denied):
        w = make_worker(cfg.brain, workdir, model, effort, denied)
        w.unattended = True  # nobody is there to approve a call that asks first: it's skipped, as in a thread
        return w

    supervisor = Supervisor(cfg, factory or worker)
    supervisor.quiet_s = QUIET_S
    send = send or sender(chat)
    shown = Row(row, send, lambda: supervisor.cancel(ref)) if send else None

    def on_tool(call) -> None:
        step = (call.name, call.detail)
        if call.detail and row.steps[-1:] != [step]:
            row.steps.append(step)
            if shown:
                shown.changed()

    os.environ["VISION_AGENT"] = ref  # its own shell inherits it: see refusal
    if started:
        started(ref)
    if shown:
        shown.start()
    try:
        opening = {"type": "vision_task_continue", "message": task} if before else None
        body = {"objective": (before or {}).get("task") or task, "context": "", "constraints": [], "success_criteria": []}
        run = supervisor.launch(body, model=cfg.brain.model, effort=cfg.brain.effort or "", allowlist=False, row=row, channel="chat",
                                on_tool=on_tool, session_id=(before or {}).get("session") or None, opening=opening, run_id=ref)
        keep({"id": ref, "session": run.session_id or "", "model": run.model, "effort": run.effort, "workdir": workdir, "label": label,
              "task": body["objective"], "at": time.time()})
        row.summary = (run.result or {}).get("summary") or run.error
        return ref, run
    except BaseException as e:
        row.done = row.failed = True
        row.cut_off = isinstance(e, KeyboardInterrupt)
        row.summary = row.summary or str(e) or "stopped"
        supervisor.cancel(ref)
        raise
    finally:
        row.duration_ms = row.duration_ms or int((time.monotonic() - row.started) * 1000)
        if shown:
            shown.finish()
