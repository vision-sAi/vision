"""Checkpoints: the working tree as it was before each brain turn, so `/diff` shows what the model
changed since and `/rewind` puts it back.

A checkpoint is a git tree object of the whole repository (tracked and untracked files alike, ignored
ones left out), written through a temporary index so the user's own index and HEAD never move. The
trees are chained into commits under one ref, `refs/vision/checkpoints`, so `git gc` keeps them
(without the ref it would drop them as unreachable after its two-week grace period). Nothing of this
shows in `git log` or `git status`; `git update-ref -d refs/vision/checkpoints` drops the lot.

A folder that is not in a git repository gets a private shadow store instead: a git directory of
Vision's own under DATA_DIR/checkpoints/<hash of the folder's path>, driven with --git-dir and
--work-tree, so nothing is ever written into the folder itself. The same tree objects, ref and
commands then serve it as they serve a repository. Only folders it is sane to copy get one (not a
home directory, a drive root or Vision's own data; at most SHADOW_MAX_FILES files and
SHADOW_MAX_BYTES, counted without SHADOW_EXCLUDE's directories); anything else simply has no
checkpoints. Stores unused for SHADOW_KEEP_DAYS, or whose folder is gone, are pruned.

Which checkpoint belongs to which conversation is kept in STATE_DIR/checkpoints.json, keyed by
provider and session id, so a resumed conversation (`vision -c`, /session) can still /diff.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass

from vision.config import DATA_DIR, STATE_DIR

REF = "refs/vision/checkpoints"
STORE = STATE_DIR / "checkpoints.json"
PER_SESSION = 50  # checkpoints remembered per conversation
SESSIONS = 100  # conversations remembered in the store
TEXT_CHARS = 72  # of the message a checkpoint was taken for, as its label
GIT_TIMEOUT = 60
# Shadow stores, for folders outside git.
SHADOW_DIR = DATA_DIR / "checkpoints"
SHADOW_MAX_FILES = 20_000  # a bigger folder gets no checkpoints (counted without SHADOW_EXCLUDE)
SHADOW_MAX_BYTES = 500 * 1024 * 1024
SHADOW_SCAN_SECONDS = 2.0  # the size check gives up (no checkpoint) past this
SHADOW_TIMEOUT = 20  # each git command of a shadow snapshot
SHADOW_KEEP_DAYS = 30  # a store unused this long is pruned
SHADOW_STORES = 50  # at most this many stores, the least recently used pruned first
SHADOW_EXCLUDE = ("node_modules", ".venv", "venv", "__pycache__", ".git", ".hg", ".svn", ".mypy_cache",
                  ".pytest_cache", ".ruff_cache", ".tox", ".nox", ".next", ".nuxt", ".gradle", ".cache",
                  ".parcel-cache", ".turbo", ".terraform", "bower_components")
# Commits under the ref need an author; the user's git identity may not be set, and these are
# Vision's anyway.
_IDENTITY = {"GIT_AUTHOR_NAME": "Vision", "GIT_AUTHOR_EMAIL": "vision@localhost",
             "GIT_COMMITTER_NAME": "Vision", "GIT_COMMITTER_EMAIL": "vision@localhost"}


@dataclass
class Checkpoint:
    tree: str  # the tree object
    root: str  # the repository's top-level directory
    at: float  # when it was taken
    text: str = ""  # the message the turn was for, trimmed
    store: str = ""  # the shadow store's git directory for a folder outside git; "" in a repository

    def label(self) -> str:
        return self.text or "(no message)"


class CheckpointError(RuntimeError):
    pass


def _git(root: str, *args: str, env: dict | None = None, check: bool = True, timeout: float = GIT_TIMEOUT,
         store: str = "") -> str:
    """Run git in `root` (against the shadow store `store` when given); stdout stripped. Raises
    CheckpointError when it fails (and `check`)."""
    full = {**os.environ, **(env or {})}
    full.pop("GIT_DIR", None)  # the caller's environment must not point us at another repository
    full.pop("GIT_WORK_TREE", None)
    pre = ["--git-dir", store, "--work-tree", root] if store else []
    try:
        r = subprocess.run(["git", *pre, *args], cwd=root, capture_output=True, text=True, timeout=timeout, env=full,
                           stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CheckpointError(f"git {args[0]}: {e}") from e
    if check and r.returncode != 0:
        raise CheckpointError(f"git {args[0]}: {r.stderr.strip() or f'exit {r.returncode}'}")
    return r.stdout.strip()


def repo_root(workdir: str) -> str | None:
    """The top-level directory of the repository `workdir` is in, None outside one (or without git)."""
    if not shutil.which("git") or not os.path.isdir(workdir):
        return None
    try:
        return os.path.normpath(_git(workdir, "rev-parse", "--show-toplevel"))  # git on Windows writes C:/...
    except CheckpointError:
        return None


def _write_tree(root: str, store: str = "", timeout: float = GIT_TIMEOUT) -> str:
    """The working tree as a tree object, through a temporary index. The real index is copied in
    first where it exists: its stat cache means only files that changed since are hashed, so a
    large repository costs little per turn. `add -A` then records every tracked and untracked file
    that is not ignored, and drops the deleted ones.

    The copy keeps the real index's mtime. git re-reads any file modified at or after the moment
    its index was written, since the stat cache cannot tell a same-size rewrite within that second
    apart from no change at all; a copy stamped with the time of copying would be newer than every
    such file and lose that guard, and a turn's edit could be checkpointed as the old content.

    A shadow store's index is Vision's alone, so it is used as it is (and its stat cache kept warm)."""
    if store:
        env = {"GIT_INDEX_FILE": os.path.join(store, "index")}
        _git(root, "add", "-A", "--", ".", env=env, store=store, timeout=timeout)
        return _git(root, "write-tree", env=env, store=store, timeout=timeout)
    with tempfile.TemporaryDirectory(prefix="vision-checkpoint-") as tmp:
        index = os.path.join(tmp, "index")
        try:
            real = _git(root, "rev-parse", "--git-path", "index")
            real = real if os.path.isabs(real) else os.path.join(root, real)
            if os.path.isfile(real):
                shutil.copy2(real, index)  # copy2: the mtime too, see above
        except (CheckpointError, OSError):
            pass  # a repository without an index yet: start from nothing
        env = {"GIT_INDEX_FILE": index}
        _git(root, "add", "-A", "--", ".", env=env)
        return _git(root, "write-tree", env=env)


def _keep(root: str, tree: str, store: str = "") -> None:
    """Chain the tree into a commit under REF so gc keeps it. An unchanged tree adds nothing."""
    try:
        prev = _git(root, "rev-parse", "-q", "--verify", REF, check=False, store=store)
        if prev and _git(root, "rev-parse", f"{prev}^{{tree}}", check=False, store=store) == tree:
            return
        args = ["commit-tree", tree, "-m", "vision checkpoint"] + (["-p", prev] if prev else [])
        commit = _git(root, *args, env=_IDENTITY, store=store)
        _git(root, "update-ref", REF, commit, store=store)
    except CheckpointError:
        pass  # the tree still exists; it just has the grace period rather than a ref


def snapshot(workdir: str, text: str = "") -> Checkpoint | None:
    """Record the working tree `workdir` is in (its repository, or the folder itself through a shadow
    store outside git); None when it cannot or should not be, or git fails (a checkpoint is a nicety
    that must never stop a turn)."""
    root = repo_root(workdir)
    if root is not None:
        return _snap(root, text=text)
    if not shutil.which("git") or not os.path.isdir(workdir):
        return None
    folder = os.path.normpath(os.path.realpath(workdir))
    if not shadowable(folder):
        return None
    try:
        store = _shadow_store(folder)
    except (CheckpointError, OSError):
        return None
    return _snap(folder, store, text, timeout=SHADOW_TIMEOUT)


def _snap(root: str, store: str = "", text: str = "", timeout: float = GIT_TIMEOUT) -> Checkpoint | None:
    try:
        tree = _write_tree(root, store, timeout=timeout)
    except CheckpointError:
        return None
    _keep(root, tree, store)
    return Checkpoint(tree=tree, root=root, at=time.time(), text=_trim(text), store=store)


# -- shadow stores: checkpoints of folders outside git, kept in Vision's data directory --------------

def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.realpath(path)))


def _inside(path: str, parent: str) -> bool:
    """`path` is `parent` or under it (both normalised)."""
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def shadowable(folder: str) -> bool:
    """Whether a folder outside git may have a shadow store: not a drive root, a home directory (or one
    above it), nor anywhere near Vision's own data or state, and small enough to copy each turn
    (SHADOW_MAX_FILES / SHADOW_MAX_BYTES, not counting SHADOW_EXCLUDE's directories, checked within
    SHADOW_SCAN_SECONDS)."""
    f = _norm(folder)
    if os.path.dirname(f) == f:  # a drive root, /
        return False
    home = _norm(os.path.expanduser("~"))
    if _inside(home, f):  # the home directory, or a folder holding it
        return False
    for own in (DATA_DIR, STATE_DIR, SHADOW_DIR):
        o = _norm(str(own))
        if _inside(f, o) or _inside(o, f):
            return False
    return _small_enough(folder)


def _small_enough(folder: str) -> bool:
    files = size = 0
    deadline = time.monotonic() + SHADOW_SCAN_SECONDS
    skip = {name.lower() for name in SHADOW_EXCLUDE}
    stack = [folder]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() not in skip:
                            stack.append(entry.path)
                        continue
                    files += 1
                    if entry.is_file(follow_symlinks=False):
                        size += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
                if files > SHADOW_MAX_FILES or size > SHADOW_MAX_BYTES:
                    return False
        if time.monotonic() > deadline:
            return False
    return True


def shadow_path(folder: str) -> str:
    """Where the shadow store of `folder` is (or would be): one per folder, by a hash of its path."""
    key = hashlib.sha1(_norm(folder).encode("utf-8")).hexdigest()[:20]
    return str(SHADOW_DIR / key)


def _shadow_store(folder: str) -> str:
    """The shadow store of `folder`, made the first time (and old ones pruned then). Its mtime marks
    when it was last used."""
    store = shadow_path(folder)
    if not os.path.isfile(os.path.join(store, "HEAD")):
        prune_shadows()
        os.makedirs(SHADOW_DIR, exist_ok=True)
        _git(folder, "init", "-q", "--bare", store)
        for key, value in (("core.bare", "false"), ("core.autocrlf", "false"), ("core.safecrlf", "false"),
                           ("core.longpaths", "true"), ("gc.auto", "0")):
            _git(folder, "config", "--file", os.path.join(store, "config"), key, value)
        os.makedirs(os.path.join(store, "info"), exist_ok=True)
        with open(os.path.join(store, "info", "exclude"), "w", encoding="utf-8") as fh:
            fh.write("".join(f"{name}/\n" for name in SHADOW_EXCLUDE))
        with open(os.path.join(store, "vision-folder"), "w", encoding="utf-8") as fh:
            fh.write(folder)
    else:
        try:
            os.utime(store)
        except OSError:
            pass
    return store


def prune_shadows(now: float | None = None) -> None:
    """Remove shadow stores whose folder is gone or that went unused for SHADOW_KEEP_DAYS, then the
    least recently used beyond SHADOW_STORES - 1 (called just before a new one is made)."""
    now = time.time() if now is None else now
    try:
        stores = [e for e in os.scandir(SHADOW_DIR) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return
    alive = []
    for e in stores:
        try:
            with open(os.path.join(e.path, "vision-folder"), encoding="utf-8") as fh:
                folder = fh.read().strip()
            used = e.stat().st_mtime
        except OSError:
            continue  # not one of ours, or half made: leave it
        if not os.path.isdir(folder) or now - used > SHADOW_KEEP_DAYS * 86400:
            _rmtree(e.path)
        else:
            alive.append((used, e.path))
    alive.sort(reverse=True)  # most recently used first; room is left for the store about to be made
    for _used, path in alive[max(0, SHADOW_STORES - 1):]:
        _rmtree(path)


def _rmtree(path: str) -> None:
    """Remove a store; git writes its objects read-only, which Windows will not delete as they are."""
    def writable(func, p, _exc):
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=writable)


def _trim(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= TEXT_CHARS else text[: TEXT_CHARS - 1].rstrip() + "…"


def tree_now(root: str, store: str = "") -> str:
    """The working tree of the repository at `root` as a tree object, as a checkpoint would record it
    (without keeping it): handed to diff() and files() to compare several checkpoints with one now."""
    if not os.path.isdir(root):
        raise CheckpointError(f"{root} is gone")
    if store and not os.path.isdir(store):
        raise CheckpointError("its checkpoints were pruned")
    return _write_tree(root, store)


def diff(cp: Checkpoint, now: str | None = None) -> tuple[str, str]:
    """(stat, patch) of the working tree now (or the tree `now`, from tree_now) against the checkpoint;
    both empty when nothing changed. Raises CheckpointError when the repository is gone."""
    if not os.path.isdir(cp.root):
        raise CheckpointError(f"{cp.root} is gone")
    now = now or tree_now(cp.root, cp.store)
    if now == cp.tree:
        return "", ""
    stat = _git(cp.root, "diff", "--stat", cp.tree, now, store=cp.store)
    patch = _git(cp.root, "diff", "--no-color", cp.tree, now, store=cp.store)
    return stat, patch


def files(cp: Checkpoint, now: str) -> list[tuple[str, int, int]]:
    """(path, lines added, lines removed) of each file that differs between the checkpoint and the
    tree `now` (tree_now); a binary file counts 0 and 0."""
    out = []
    raw = _git(cp.root, "diff", "--numstat", "-z", "--no-renames", cp.tree, now, store=cp.store)
    for row in raw.split("\0"):
        parts = row.split("\t", 2)
        if len(parts) == 3 and parts[2]:
            out.append((parts[2], int(parts[0]) if parts[0].isdigit() else 0, int(parts[1]) if parts[1].isdigit() else 0))
    return out


def restore(cp: Checkpoint) -> Checkpoint:
    """Put the working tree back as the checkpoint recorded it: files written, changed or deleted
    since are undone, untracked files that appeared since are removed (ignored ones are left alone).
    The index and HEAD stay where they are. Returns a checkpoint of the tree as it was just before,
    so a rewind can itself be rewound.

    Only files one of the two trees holds are touched: a file neither recorded (excluded, ignored)
    is never deleted or overwritten, in a repository or a shadow-stored folder alike."""
    if not os.path.isdir(cp.root):
        raise CheckpointError(f"{cp.root} is gone")
    if cp.store and not os.path.isdir(cp.store):
        raise CheckpointError("its checkpoints were pruned")
    before = _snap(cp.root, cp.store, "before /rewind") if cp.store else snapshot(cp.root, "before /rewind")
    if before is None:
        raise CheckpointError("could not record the tree before rewinding")
    if before.tree == cp.tree:
        return before
    with tempfile.TemporaryDirectory(prefix="vision-checkpoint-") as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        _git(cp.root, "read-tree", cp.tree, env=env, store=cp.store)
        _git(cp.root, "checkout-index", "-a", "-f", env=env, store=cp.store)  # every file of the checkpoint, over what is there
    # Files that exist now but did not then (added since the checkpoint): checkout-index does not
    # touch them, so remove them, and the directories they leave empty.
    added = _git(cp.root, "diff", "--name-only", "--diff-filter=A", "-z", cp.tree, before.tree, store=cp.store)
    for rel in filter(None, added.split("\0")):
        path = os.path.join(cp.root, rel)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        _prune_dirs(cp.root, os.path.dirname(path))
    return before


def _prune_dirs(root: str, path: str) -> None:
    """Remove `path` and its parents while they are empty, stopping at the repository root."""
    root, path = os.path.realpath(root), os.path.realpath(path)
    while path != root and path.startswith(root + os.sep):
        try:
            os.rmdir(path)
        except OSError:
            return
        path = os.path.dirname(path)


# -- the store: which checkpoints belong to which conversation ------------------------------------

def _key(provider: str, session_id: str) -> str:
    return f"{provider}:{session_id}"


def _read_store() -> dict:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(provider: str, session_id: str | None) -> list[Checkpoint]:
    """The checkpoints saved for a conversation, oldest first; [] for one without any (or no id yet)."""
    if not session_id:
        return []
    rows = _read_store().get(_key(provider, session_id)) or []
    out = []
    for row in rows:
        try:
            out.append(Checkpoint(tree=str(row["tree"]), root=str(row["root"]), at=float(row["at"]), text=str(row.get("text", "")),
                                  store=str(row.get("store") or "")))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def save(provider: str, session_id: str | None, cps: list[Checkpoint]) -> None:
    """Keep a conversation's checkpoints (the last PER_SESSION) for when it is resumed. Quietly
    does nothing when the state directory cannot be written."""
    if not session_id or not cps:
        return
    data = _read_store()
    key = _key(provider, session_id)
    data.pop(key, None)  # re-added at the end: the store is in order of last use
    data[key] = [asdict(cp) for cp in cps[-PER_SESSION:]]
    for stale in list(data)[:-SESSIONS]:
        del data[stale]
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STORE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, STORE)
    except OSError:
        pass


def pick(cps: list[Checkpoint], arg: str) -> Checkpoint | None:
    """`/diff` → the latest checkpoint, `/diff 3` → the third latest; None when there is no such one."""
    arg = (arg or "").strip()
    if not cps:
        return None
    if not arg:
        return cps[-1]
    try:
        n = int(arg)
    except ValueError:
        return None
    return cps[-n] if 1 <= n <= len(cps) else None


def rows(cps: list[Checkpoint], now: float | None = None) -> list[tuple[str, str, str]]:
    """(number, age, label) for `/diff list`, latest first: the number is what /diff and /rewind take."""
    now = time.time() if now is None else now
    out = []
    for i, cp in enumerate(reversed(cps), start=1):
        age = int(max(0, now - cp.at))
        when = f"{age}s" if age < 60 else f"{age // 60}m" if age < 3600 else f"{age // 3600}h" if age < 86400 else f"{age // 86400}d"
        out.append((str(i), f"{when} ago", cp.label()))
    return out
