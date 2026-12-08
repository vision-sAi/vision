"""Set Vision's version everywhere it is written: `python scripts/version.py 0.3.0`.

Only the first two numbers are ever shown: the third is the number of commits, counted when Vision
runs (vision/selfupdate.py, version), so this is for a milestone and not for every change. With no
argument it prints the version and fails if the files disagree. Standard library only, any Python 3.
(The desktop app has its own number and script: desktop/scripts/version.mjs.)"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# file -> the pattern whose one group is the version; uv.lock's is the `vision` package's own entry
PLACES = {
    "pyproject.toml": r'(?m)\A\[project\]\r?\nname = "vision"\r?\nversion = "([^"]+)"',
    "vision/__init__.py": r'(?m)^__version__ = "([^"]+)"',
    "uv.lock": r'(?m)^name = "vision"\r?\nversion = "([^"]+)"',
}


def _text(name: str) -> str:
    with open(ROOT / name, encoding="utf-8", newline="") as f:  # newline="": line endings stay as they are
        return f.read()


def read() -> dict:
    """{file: version}; a file whose version line can't be found reads as None."""
    found = {}
    for name, pattern in PLACES.items():
        m = re.search(pattern, _text(name))
        found[name] = m.group(1) if m else None
    return found


def write(version: str) -> None:
    for name, pattern in PLACES.items():
        text = _text(name)
        m = re.search(pattern, text)
        if not m:
            raise SystemExit(f"{name}: no version line found")
        with open(ROOT / name, "w", encoding="utf-8", newline="") as f:
            f.write(text[: m.start(1)] + version + text[m.end(1):])


def main(argv: list) -> int:
    if len(argv) > 1:
        if not re.fullmatch(r"\d+\.\d+\.\d+", argv[1]):
            print(f"{argv[1]!r} is not a version like 0.2.0", file=sys.stderr)
            return 2
        write(argv[1])
    found = read()
    versions = set(found.values())
    print(next(iter(found.values())))
    if len(versions) != 1 or None in versions:
        print("versions disagree: " + ", ".join(f"{n} {v}" for n, v in found.items()), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
