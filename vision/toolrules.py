"""Tool rules: the `Tool` / `Tool(specifier)` patterns of [brain].denied_tools and [brain].ask_tools,
matched against a tool call the way Claude Code matches its permission rules, so the brains Vision
runs tools for (local.py) and the forms Vision shows agree with what Claude Code enforces.

Forms (the Claude Code ones, see https://code.claude.com/docs/en/permissions):
  `Bash`, `Bash(*)`          every call of the tool
  `Bash(git push:*)`         a command whose first word(s) are the prefix (`Bash(git push *)` is the same)
  `Bash(npm run build)`      exactly that command
  `Edit(docs/**)`            a file tool on a path matching the glob (`Read`, `Write`, `NotebookEdit` too;
                             Claude Code itself only consults Edit and Read path rules)
  `WebFetch(domain:x.com)`   a fetch of that host
  `Tool(param:value)`        any other top-level input parameter, `value*` for a prefix
Bash commands are checked segment by segment (`cd x && git push` matches `Bash(git push:*)`), as
localtools.denied does for the deny list."""
from __future__ import annotations

import fnmatch
import os
import re

_RULE = re.compile(r"^([A-Za-z0-9_*?]+)(?:\((.*)\))?$")  # the tool position takes a glob (`mcp__*`)
_PATH_TOOLS = ("Read", "Edit", "Write", "NotebookEdit", "Glob", "Grep")
_DRIVE = re.compile(r"[A-Za-z]:[\\/]")  # how an absolute path starts on Windows: its colon names no parameter
_SPLIT = re.compile(r"\n|;|&&|\|\||\||\$\(|`")  # as localtools splits a pipeline or list


def parse(rule: str) -> tuple[str, str | None] | None:
    """(tool, specifier) of a rule; the specifier is None for a bare tool name (or `*`)."""
    m = _RULE.match(str(rule or "").strip())
    if not m:
        return None
    tool, spec = m.group(1), m.group(2)
    if spec is not None and spec.strip() in ("", "*"):
        spec = None
    return tool, spec


def matches(rule: str, tool: str, tool_input: dict | None, workdir: str = "") -> bool:
    """Whether one rule covers this call. `workdir` resolves relative path globs."""
    parsed = parse(rule)
    if parsed is None:
        return False
    want, spec = parsed
    if not fnmatch.fnmatchcase(tool, want):  # the tool position takes a glob too (`mcp__*`)
        return False
    if spec is None:
        return True
    args = tool_input if isinstance(tool_input, dict) else {}
    if tool == "Bash":
        from vision.localtools import denied

        command = str(args.get("command") or "")
        # Claude Code's newer `prefix *` reads as the `prefix:*` the deny list has always used.
        spec = spec[:-2] + ":*" if spec.endswith(" *") and not spec.endswith(":*") else spec
        if spec.endswith(":*"):
            return denied(command, [f"Bash({spec})"]) is not None
        return any(seg.strip().lstrip("({ ").strip() == spec for seg in _SPLIT.split(command))  # exact: that command, in any segment
    if tool in _PATH_TOOLS and (":" not in spec or _DRIVE.match(spec)):
        path = str(args.get("file_path") or args.get("notebook_path") or args.get("path") or "")
        return _path_matches(path, spec, workdir)
    if ":" in spec:
        param, _, value = spec.partition(":")
        if tool == "WebFetch" and param == "domain":
            from urllib.parse import urlparse

            host = urlparse(str(args.get("url") or "")).hostname or ""
            return host == value or host.endswith("." + value)
        given = args.get(param)
        if given is None:
            return False
        given = given if isinstance(given, str) else str(given)
        return given.startswith(value[:-1]) if value.endswith("*") else given == value
    first = next((v for v in args.values() if isinstance(v, str)), "")
    return first == spec


def _path_matches(path: str, spec: str, workdir: str) -> bool:
    if not path:
        return False
    full = os.path.abspath(os.path.join(workdir or os.getcwd(), os.path.expanduser(path)))
    candidates = {path, full, os.path.basename(full)}
    try:
        rel = os.path.relpath(full, workdir or os.getcwd())
    except ValueError:  # another drive, on Windows
        rel = ".."
    if not rel.startswith(".."):
        candidates.update({rel, "./" + rel})
    spec = spec[2:] if spec.startswith("./") else spec
    specs = {spec, os.path.expanduser(spec)}
    if "**" in spec:  # `docs/**` also means the directory's direct files, as Claude Code reads it
        specs.add(spec.replace("/**", "/*"))
    if os.sep != "/":  # rules are written with `/`, as Claude Code's are; Windows paths come with `\`
        candidates = {c.replace(os.sep, "/") for c in candidates}
        specs = {s.replace(os.sep, "/") for s in specs}
    return any(fnmatch.fnmatchcase(c, s) for c in candidates for s in specs)


def first_match(rules: list[str] | None, tool: str, tool_input: dict | None, workdir: str = "") -> str | None:
    """The first rule the call falls under, or None."""
    for rule in rules or []:
        if matches(rule, tool, tool_input, workdir):
            return rule
    return None


def summary(tool: str, tool_input: dict | None) -> str:
    """One line for the approval form: the command for Bash, the path for a file tool, and so on."""
    from vision.brain import tool_detail

    args = tool_input if isinstance(tool_input, dict) else {}
    if tool == "Bash":
        detail = str(args.get("command") or "").strip()  # the command itself, not the model's description of it
        if detail:
            return detail if len(detail) <= 400 else detail[:399] + "…"
    detail = tool_detail(tool, args)
    return f"{tool}: {detail}" if detail else tool


# The form Vision shows before a call an ask rule caught (and the local brain's equivalent).
ASK_QUESTION = {
    "header": "Approve",
    "multiSelect": False,
    "options": [
        {"label": "Yes", "description": "run it"},
        {"label": "Yes, for the rest of this turn", "description": "and anything else this rule matches until the reply ends"},
        {"label": "No", "description": "the model is told you declined and carries on without it"},
    ],
}
YES_FOR_TURN = "Yes, for the rest of this turn"


def ask_question(tool: str, tool_input: dict | None, rule: str | None) -> dict:
    """The approval form for one call: the rule that caught it (if one did) and what it would do."""
    why = f"`{rule}` asks first" if rule else "this needs your say-so"
    return {**ASK_QUESTION, "question": f"Run this? ({why})\n\n{summary(tool, tool_input)}"}


def is_ask_question(question) -> bool:
    """Whether a form is ask_question's Yes / No about running one call (so it can be answered by a button)."""
    if not isinstance(question, dict) or question.get("header") != ASK_QUESTION["header"]:
        return False
    labels = [o.get("label") for o in question.get("options") or [] if isinstance(o, dict)]
    return labels == [o["label"] for o in ASK_QUESTION["options"]]


ASK_DECISIONS = {"allow": "Yes", "turn": YES_FOR_TURN, "deny": "No"}  # a button's word → the form's answer


def ask_call(question: dict) -> str:
    """The call an ask_question form is about, as it shows it (the text after its first line)."""
    return str(question.get("question") or "").partition("\n\n")[2].strip()


def declined_message(tool: str, tool_input: dict | None) -> str:
    return (f"The user declined to run this: {summary(tool, tool_input)}. Do not retry it or work around it; "
            "carry on without it, or ask what they would prefer.")


def gate(brain, tool: str, tool_input: dict | None, rule: str | None) -> tuple[bool, str] | None:
    """What a scout's rules (projects.py) settle about a call that asks first, before anyone is asked:
    (True, "") to run it, because it's an `rm -r` that stays inside the brain's own folder, or a curl that only
    opens a pull request for a scout that may publish; (False, message) to skip it, when the user isn't there
    (`brain.unattended`, set for threads, check-ins and report turns). None: ask as usual."""
    from vision.projects import CURL_RULES, RM_RULES, inside_rm, opens_pr

    args = tool_input if isinstance(tool_input, dict) else {}
    if rule in RM_RULES and inside_rm(str(args.get("command") or ""), getattr(brain, "workdir", "") or ""):
        return True, ""
    if rule in CURL_RULES and opens_pr(str(args.get("command") or "")):
        return True, ""
    if not getattr(brain, "unattended", False):
        return None
    return False, (f"{tool} is the user's to run ({rule or 'it asks first'}) and nobody is there to ask: skip "
                   "this, don't work around it, finish everything else, and list in your report what you would have run.")
