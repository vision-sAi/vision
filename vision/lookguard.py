"""The hook in front of a look's file tools (look.py): `python -I lookguard.py <folder>` gets each Read, Grep and Glob call of
Claude Code on stdin and refuses (exit 2) any that leaves the folder, through `..`, a link or an absolute path.
Anything it can't make sense of is refused too. Standard library only: it runs isolated, away from Vision's own code.
"""
import json
import os
import sys

PATHS = {"Read": ("file_path",), "Grep": ("path",), "Glob": ("path",)}


def why_not(root: str, call: dict) -> str:
    """"" when the call stays inside `root`, else why it is refused."""
    tool, args = call.get("tool_name"), call.get("tool_input")
    if tool not in PATHS or not isinstance(args, dict):
        return "a look only reads files"
    root = os.path.realpath(root)

    def outside(path: str) -> bool:
        full = os.path.realpath(os.path.join(root, os.path.expanduser(path)))
        try:
            return os.path.commonpath([root, full]) != root
        except ValueError:  # another drive on Windows
            return True

    for name in PATHS[tool]:
        path = args.get(name)
        if path is None and tool != "Read":
            continue  # the folder itself
        if not isinstance(path, str) or not path or "\0" in path or outside(path):
            return "outside the scout's folder"
    pattern = args.get("pattern") if tool == "Glob" else args.get("glob")
    if pattern is not None:
        if not isinstance(pattern, str) or ".." in pattern or pattern.startswith(("/", "~", "\\")) or ":" in pattern[:3]:
            return "outside the scout's folder"
    return ""


def main() -> int:
    try:
        call = json.loads(sys.stdin.read())
        why = why_not(sys.argv[1], call)
    except Exception as e:  # noqa: BLE001  whatever it was, the call isn't let through
        why = f"the call couldn't be read ({type(e).__name__})"
    if why:
        print(f"Refused: {why}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
