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
import threading
import time
from dataclasses import asdict, dataclass, field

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
LOCK_TRIES = 4  # a shadow snapshot waiting on another process's index.lock
EDIT_MAX_BYTES = 5 * 1024 * 1024  # a bigger file's edit is not recorded
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _store_lock(store: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(os.path.normcase(store), threading.Lock())


_IDENTITY = {"GIT_AUTHOR_NAME": "Vision", "GIT_AUTHOR_EMAIL": "vision@localhost",
             "GIT_COMMITTER_NAME": "Vision", "GIT_COMMITTER_EMAIL": "vision@localhost"}


@dataclass
class Checkpoint:
    tree: str  # the tree object
    root: str  # the repository's top-level directory
    at: float  # when it was taken
    text: str = ""  # the message the turn was for, trimmed
    store: str = ""  # the shadow store's git directory for a folder outside git; "" in a repository
    after: str = ""  # the tree when the reply ended; "" while it runs, and for checkpoints from before there was one
    # Files the reply's edit tools changed that the trees do not hold (outside the folder, ignored, or a folder too
    # big to snapshot): [{"path": absolute, "before": content id, "after": content id}], "" for no file (see put()).
    edits: list = field(default_factory=list)
    kind: str = ""  # "undo" for the record of an Undo, "rewind" for one of an Undo everything since; "" for a reply

    def label(self) -> str:
        return self.text or "(no message)"

    @property
    def key(self) -> str:
        """What the Changes sheet's by-reply rows call it (…/undo takes it): unique per reply, where the tree alone is
        not (two replies that changed nothing share one). …/rewind still takes the tree."""
        return f"{self.tree or 'edits'}-{int(self.at * 1000)}"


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
        # One index per store, shared by every chat (and terminal) in the folder: one at a time within this
        # process, and a few tries when another process holds git's index.lock.
        env = {"GIT_INDEX_FILE": os.path.join(store, "index")}
        with _store_lock(store):
            for attempt in range(LOCK_TRIES):
                try:
                    _git(root, "add", "-A", "--", ".", env=env, store=store, timeout=timeout)
                    return _git(root, "write-tree", env=env, store=store, timeout=timeout)
                except CheckpointError as e:
                    if "index.lock" not in str(e) or attempt == LOCK_TRIES - 1:
                        raise
                    time.sleep(0.3 * (attempt + 1))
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
        with _store_lock(shadow_path(folder)):  # two chats starting in a new folder at once make it once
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
    return files_between(cp, cp.tree, now)


def diff_between(cp: Checkpoint, a: str, b: str) -> tuple[str, str]:
    """(stat, patch) from tree `a` to tree `b` of the checkpoint's folder; both empty when they are the same."""
    if a == b:
        return "", ""
    stat = _git(cp.root, "diff", "--stat", "--no-renames", a, b, store=cp.store)
    patch = _git(cp.root, "diff", "--no-color", "--no-renames", a, b, store=cp.store)
    return stat, patch


def files_between(cp: Checkpoint, a: str, b: str) -> list[tuple[str, int, int]]:
    """files() from tree `a` to tree `b`."""
    out = []
    if a == b:
        return out
    raw = _git(cp.root, "diff", "--numstat", "-z", "--no-renames", a, b, store=cp.store)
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
            edits = [{"path": str(e["path"]), "before": str(e.get("before") or ""), "after": str(e.get("after") or "")}
                     for e in row.get("edits") or [] if isinstance(e, dict) and e.get("path")]
            out.append(Checkpoint(tree=str(row["tree"]), root=str(row["root"]), at=float(row["at"]), text=str(row.get("text", "")),
                                  store=str(row.get("store") or ""), after=str(row.get("after") or ""), edits=edits,
                                  kind=str(row.get("kind") or "")))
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


# -- a reply's own changes: the tree as it left it, and the files its edit tools changed ------------
#
# A checkpoint is taken before a reply (snapshot) and finished when it ends (end): `after` is the tree
# then, so what that one reply changed is cp.tree → cp.after, apart from whatever else touched the folder
# before or since. Files the trees cannot hold (outside the folder, ignored by git, or in a folder too
# big to snapshot, where a checkpoint has no tree at all) are recorded from the edit tools' own results
# instead (EditRecorder): their content before the reply and after it, kept by content in _edit_dir().
# undo() then takes one reply back file by file, merging around anything changed since.

_UNKNOWN = object()  # an edit whose earlier content cannot be worked out: not recorded


def end(cp: Checkpoint, recorder: "EditRecorder | None" = None) -> None:
    """Finish a checkpoint when its reply ends: the tree as the reply left it, and the recorded edits the
    tree does not already show. Never raises (a checkpoint is a nicety)."""
    covered: set[str] = set()
    if cp.tree:
        try:
            if os.path.isdir(cp.root) and not (cp.store and not os.path.isdir(cp.store)):
                tree = _write_tree(cp.root, cp.store, timeout=SHADOW_TIMEOUT if cp.store else GIT_TIMEOUT)
                _keep(cp.root, tree, cp.store)
                cp.after = tree
                if recorder is not None and recorder.before and tree != cp.tree:
                    names = _git(cp.root, "diff", "--name-only", "-z", "--no-renames", cp.tree, tree, store=cp.store)
                    covered = {_norm(os.path.join(cp.root, n)) for n in names.split("\0") if n}
        except CheckpointError:
            pass
    if recorder is not None:
        cp.edits = recorder.finish(covered)


def _edit_dir():
    """Where recorded edits' contents are kept, one file per content (see put())."""
    return SHADOW_DIR / "edits"


def put(data: bytes | None) -> str:
    """Keep a recorded file's content; its id ("" for no file at all). Raises OSError when it cannot be written."""
    if data is None:
        return ""
    digest = hashlib.sha256(data).hexdigest()
    edit_dir = _edit_dir()
    path = edit_dir / digest
    if path.exists():
        try:
            os.utime(path)  # in use again: pruning goes by age
        except OSError:
            pass
        return digest
    edit_dir.mkdir(parents=True, exist_ok=True)
    tmp = edit_dir / f"{digest}.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return digest


def get(content: str) -> bytes | None:
    """A recorded content by its id (None for "", no file). Raises CheckpointError once it was pruned."""
    if not content:
        return None
    try:
        return (_edit_dir() / content).read_bytes()
    except OSError:
        raise CheckpointError("its saved copy is gone (kept for 30 days)") from None


def _content_id(data: bytes | None) -> str:
    return "" if data is None else hashlib.sha256(data).hexdigest()


def prune_edits(now: float | None = None) -> None:
    """Drop recorded contents unused for SHADOW_KEEP_DAYS."""
    now = time.time() if now is None else now
    try:
        entries = list(os.scandir(_edit_dir()))
    except OSError:
        return
    for e in entries:
        try:
            if now - e.stat().st_mtime > SHADOW_KEEP_DAYS * 86400:
                os.remove(e.path)
        except OSError:
            continue


def _read(path: str) -> bytes | None:
    """A file's bytes; None when there is no such file."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def _unpatch(text: str, hunks: list) -> str | None:
    """`text` with Claude Code's structuredPatch taken back out (each hunk's new lines replaced by its
    old ones), keeping the file's line endings; None when the file no longer matches the patch."""
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    try:
        ordered = sorted((h for h in hunks if isinstance(h, dict)), key=lambda h: int(h.get("newStart") or 0), reverse=True)
        for h in ordered:
            rows = [str(r) for r in h.get("lines") or [] if not str(r).startswith("\\")]
            new_count = sum(1 for r in rows if r[:1] in (" ", "+"))
            start = int(h.get("newStart") or 0)
            start = start - 1 if new_count else start  # an empty new side names the line before it
            start = max(start, 0)
            current = lines[start:start + new_count]
            if [c.rstrip("\r\n") for c in current] != [r[1:] for r in rows if r[:1] in (" ", "+")]:
                return None
            put_back, at = [], 0
            for r in rows:
                if r[:1] == " ":
                    put_back.append(current[at])
                    at += 1
                elif r[:1] == "+":
                    at += 1
                elif r[:1] == "-":
                    put_back.append(r[1:] + eol)
            ends_file = start + new_count >= len(lines)
            if ends_file and put_back and current and not current[-1].endswith("\n") and put_back[-1].endswith(eol):
                put_back[-1] = put_back[-1][: -len(eol)]  # the file had no newline at its end: nor had it before
            lines[start:start + new_count] = put_back
    except (TypeError, ValueError, IndexError):
        return None
    return "".join(lines)


def _before_of(path: str, result: dict):
    """A file's content before an edit, from the edit tool's structured result (the file is as it left it):
    None for a file the edit created, _UNKNOWN when it cannot be worked out."""
    if result.get("type") == "create":
        return None
    try:
        now = _read(path)
    except OSError:
        return _UNKNOWN
    if now is not None and len(now) > EDIT_MAX_BYTES:
        return _UNKNOWN
    patch = result.get("structuredPatch")
    if now is not None and isinstance(patch, list):
        try:
            text = now.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None:
            old = _unpatch(text, patch)
            if old is not None:
                return old.encode("utf-8")
    original = result.get("originalFile")
    if isinstance(original, str):
        return original.encode("utf-8")
    return _UNKNOWN


class EditRecorder:
    """The files one reply's edit tools change, with each one's content before the reply: from each tool's
    structured result as it comes in (the brain's on_edit), the first edit of a file deciding. finish() adds
    each file's content as the reply left it."""

    def __init__(self) -> None:
        self.before: dict[str, tuple[str, str]] = {}  # normalised path → (the path, content id before)
        self._lock = threading.Lock()

    def saw(self, result) -> None:
        """An edit tool's structured result (Claude Code's: filePath, and type, structuredPatch or originalFile)."""
        try:
            path = result.get("filePath") if isinstance(result, dict) else None
            if not isinstance(path, str) or not os.path.isabs(path):
                return
            key = _norm(path)
            with self._lock:
                if key in self.before:
                    return
            before = _before_of(path, result)
            if before is _UNKNOWN:
                return
            content = put(before)
            with self._lock:
                self.before.setdefault(key, (os.path.normpath(path), content))
        except Exception:  # noqa: BLE001  recording must never disturb the reply
            pass

    def finish(self, covered: set[str] = frozenset()) -> list[dict]:
        """[{path, before, after}] for each recorded file not in `covered` (normalised paths the trees show)
        that the reply did change."""
        out = []
        with self._lock:
            items = list(self.before.items())
        for key, (path, before) in items:
            if key in covered:
                continue
            try:
                now = _read(path)
                if now is not None and len(now) > EDIT_MAX_BYTES:
                    continue
                after = put(now)
            except OSError:
                continue
            if after != before:
                out.append({"path": path, "before": before, "after": after})
        if out:
            prune_edits()
        return out


def edit_files(cp: Checkpoint) -> list[dict]:
    """The recorded edits of a checkpoint as the Changes sheet lists files: {path, added, removed, patch},
    `patch` a unified diff ("" for a binary file). Raises CheckpointError when a saved copy is gone."""
    import difflib

    out = []
    for e in cp.edits:
        before, after = get(e["before"]), get(e["after"])
        try:
            a = [] if before is None else before.decode("utf-8").splitlines()
            b = [] if after is None else after.decode("utf-8").splitlines()
        except UnicodeDecodeError:
            out.append({"path": e["path"], "added": 0, "removed": 0, "patch": ""})
            continue
        rows = list(difflib.unified_diff(a, b, "a", "b", lineterm="", n=3))
        added = sum(1 for r in rows[2:] if r.startswith("+"))
        removed = sum(1 for r in rows[2:] if r.startswith("-"))
        out.append({"path": e["path"], "added": added, "removed": removed, "patch": "\n".join(rows)})
    return out


# -- undo: one reply taken back, file by file --------------------------------------------------------

class Conflicts(CheckpointError):
    """Files changed again since the reply whose changes do not merge cleanly: nothing was touched."""

    def __init__(self, paths: list[str]):
        super().__init__(f"{len(paths)} file{'s' if len(paths) != 1 else ''} changed since that reply and can't be merged: "
                         + ", ".join(paths[:5]) + ("…" if len(paths) > 5 else ""))
        self.paths = paths


def _git_bytes(root: str, *args: str, store: str = "", timeout: float = GIT_TIMEOUT) -> bytes:
    full = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}
    full["GIT_LITERAL_PATHSPECS"] = "1"
    pre = ["--git-dir", store, "--work-tree", root] if store else []
    try:
        r = subprocess.run(["git", *pre, *args], cwd=root, capture_output=True, timeout=timeout, env=full, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CheckpointError(f"git {args[0]}: {e}") from e
    if r.returncode != 0:
        raise CheckpointError(f"git {args[0]}: {r.stderr.decode('utf-8', 'replace').strip() or f'exit {r.returncode}'}")
    return r.stdout


def _entries(cp: Checkpoint, tree: str, names: list[str]) -> dict[str, tuple[str, str]]:
    """{path: (mode, blob id)} of `names` in `tree` (a path the tree lacks is left out)."""
    out: dict[str, tuple[str, str]] = {}
    for i in range(0, len(names), 200):
        raw = _git_bytes(cp.root, "ls-tree", "-r", "-z", tree, "--", *names[i:i + 200], store=cp.store).decode("utf-8", "replace")
        for row in raw.split("\0"):
            meta, _, path = row.partition("\t")
            parts = meta.split()
            if path and len(parts) == 3:
                out[path] = (parts[0], parts[2])
    return out


def _blob(cp: Checkpoint, oid: str, rel: str) -> bytes:
    """A file of a checkpoint as it is written into the folder (the repository's own line-ending filters applied)."""
    return _git_bytes(cp.root, "cat-file", "--filters", f"--path={rel}", oid, store=cp.store)


def _merge(current: bytes, base: bytes, other: bytes) -> bytes | None:
    """`current` with base → other applied on top (git merge-file); None when it conflicts, or for binary files."""
    if any(b"\0" in x[:8000] for x in (current, base, other)):
        return None
    with tempfile.TemporaryDirectory(prefix="vision-undo-") as tmp:
        paths = []
        for name, data in (("current", current), ("base", base), ("other", other)):
            p = os.path.join(tmp, name)
            with open(p, "wb") as fh:
                fh.write(data)
            paths.append(p)
        try:
            r = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True, timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return None
    return r.stdout if r.returncode == 0 else None


REGULAR = ("100644", "100755")


def _like(data: bytes | None, current: bytes | None) -> bytes | None:
    """`data` with the line endings `current` (the file on disk) uses: a repository's filters (core.autocrlf)
    can turn a file's LF into CRLF on the way out, and an undo shouldn't change a file's line endings."""
    if data is None or not current or b"\0" in data[:8000] or b"\0" in current[:8000]:
        return data
    crlf, lf = b"\r\n" in current, b"\n" in current.replace(b"\r\n", b"")
    if crlf and not lf:
        return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if lf and not crlf:
        return data.replace(b"\r\n", b"\n")
    return data


def undo(cp: Checkpoint, mode: str = "") -> tuple[Checkpoint | None, list[str], list[str]]:
    """Take back what one reply changed: each file it changed goes back as it was before the reply, and
    nothing else is touched. A file changed again since is merged (the reply's change taken out, the later
    ones kept); one that does not merge cleanly is a conflict. With mode "" a conflict stops the undo before
    anything is touched (Conflicts); "skip" leaves those files as they are; "force" puts them back anyway.

    Returns (the record of this undo, a checkpoint from before it to after it, so it can be undone the same
    way, or None when nothing needed changing; the files put back; the files left as they are)."""
    if cp.tree and not cp.after:
        raise CheckpointError("this reply's end wasn't recorded: Undo everything since instead")
    plan: list[tuple[str, str, bytes | None, bool]] = []  # (shown, path, content to write or None to delete, a recorded edit)
    conflicts: list[str] = []
    start = None

    def decide(shown: str, path: str, current: bytes | None, after: bytes | None, before: bytes | None, edit: bool,
               mergeable: bool = True) -> None:
        if current == before:
            return  # already as it was
        if current == after:
            plan.append((shown, path, before, edit))
            return
        if mergeable and None not in (current, after, before):
            merged = _merge(current, _like(after, current), _like(before, current))
            if merged is not None:
                plan.append((shown, path, merged, edit))
                return
        if mode == "force" and mergeable:
            plan.append((shown, path, before if edit else _like(before, current), edit))
        else:
            conflicts.append(shown)

    if cp.tree and cp.after != cp.tree:
        if not os.path.isdir(cp.root):
            raise CheckpointError(f"{cp.root} is gone")
        if cp.store and not os.path.isdir(cp.store):
            raise CheckpointError("its checkpoints were pruned")
        start = _snap(cp.root, cp.store) if cp.store else snapshot(cp.root)
        if start is None:
            raise CheckpointError("could not record the folder before undoing")
        names = [n for n in _git(cp.root, "diff", "--name-only", "-z", "--no-renames", cp.tree, cp.after, store=cp.store).split("\0") if n]
        was, left, now = _entries(cp, cp.tree, names), _entries(cp, cp.after, names), _entries(cp, start.tree, names)
        for rel in names:
            b, a, c = was.get(rel), left.get(rel), now.get(rel)
            if (c and c[1]) == (b and b[1]):
                continue
            path = os.path.join(cp.root, rel)
            regular = all(e is None or e[0] in REGULAR for e in (b, a, c))
            if not regular:
                conflicts.append(rel)  # a link or a submodule: left to Undo everything since
                continue
            before = None if b is None else _blob(cp, b[1], rel)
            if (c and c[1]) == (a and a[1]):
                plan.append((rel, path, _like(before, _read(path)), False))
                continue
            after = None if a is None else _blob(cp, a[1], rel)
            decide(rel, path, _read(path), after, before, False)
    for e in cp.edits:
        path = e["path"]
        try:
            current = _read(path)
        except OSError as err:
            conflicts.append(f"{path} ({err.strerror or err})")
            continue
        cid = _content_id(current)
        if cid == e["before"]:
            continue
        before = get(e["before"])
        if cid == e["after"]:
            plan.append((path, path, before, True))
            continue
        decide(path, path, current, get(e["after"]), before, True)
    if conflicts and not mode:
        raise Conflicts(conflicts)

    done: list[str] = []
    edits: list[dict] = []
    for shown, path, data, edit in plan:
        try:
            was = _read(path) if edit else None
            if data is None:
                if os.path.lexists(path):
                    os.remove(path)
                if not edit:
                    _prune_dirs(cp.root, os.path.dirname(path))
            else:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "wb") as fh:
                    fh.write(data)
            if edit:
                edits.append({"path": path, "before": put(was), "after": put(data)})
        except OSError as err:
            conflicts.append(f"{shown} ({err.strerror or err})")
            continue
        done.append(shown)
    if not done:
        return None, done, conflicts
    record = Checkpoint(tree=start.tree if start else "", root=cp.root, at=time.time(), text=_trim(f"Undo of “{cp.label()}”"),
                        store=cp.store, edits=edits, kind="undo")
    end(record)
    return record, done, conflicts
