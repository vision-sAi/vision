"""More than one account per provider: several logins, and API keys, picked per chat.

A provider's CLI knows one login, the one in its own config folder. Vision keeps the others beside it:

- A login is a config folder of its own (DATA_DIR/accounts/<provider>/<id>), which the CLI is pointed at
  for that account's turns (Provider.home_env: CLAUDE_CONFIG_DIR, which Claude Code documents as the way to
  stay signed in to several accounts, and CODEX_HOME). The folder shares everything but the sign-in with the CLI's own: sessions, settings,
  skills and plugins are links back to it (sync_home), so a chat is the same Claude on another plan and
  its conversation can be resumed after a switch.
- A key is an API key the CLI reads from its environment (Provider.key_env), in the CLI's own folder.

`MAIN` is the account the CLI already has, whatever that is: Vision changes nothing for it, so an install
with no account added behaves exactly as before. accounts.json holds the rest and each provider's default
(what a new chat starts on); a chat keeps its own pick (BrainConfig.account).

A pasted key says whose it is by its prefix (recognise). One for a provider Vision drives through a CLI
becomes an account here; one for a hosted API (OpenRouter, OpenAI, Groq, xAI) becomes that provider's
`[providers.<name>]` table, as `vision provider add` writes it.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

from vision import providers as registry
from vision.config import DATA_DIR
from vision.sealed import forget_key, open_key, seal_key

MAIN = "main"
ROOT = DATA_DIR / "accounts"
FILE = DATA_DIR / "accounts.json"

# What a turn on a picked login must not find in its environment: each outranks the stored login, so the
# chat would run (and bill) as something other than the account it shows.
AUTH_ENV = {"claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"),
            "codex": ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN")}
# What outranks the key in key_env.
OVER_KEY = {"claude": ("ANTHROPIC_AUTH_TOKEN",)}
# What an account's folder shares with the CLI's own, by name. A list of what is shared rather than of
# what is not: a file a later CLI adds for the sign-in must never be shared by default. The first folder is
# the sessions'. Codex's .sandbox* and cap_sid are its Windows sandbox: the machine has one set of sandbox
# users, so a folder that set up its own would change their passwords under the other's. Its SQLite files stay
# apart: it fills them from the sessions as it needs them (0.180: a thread goes to another folder and back whole).
SHARED = {"claude": (("projects", "skills", "plugins", "agents", "commands", "rules", "output-styles", "file-history",
                      "tasks", "todos", "plans"),
                     ("settings.json", "CLAUDE.md", "keybindings.json")),
          "codex": (("sessions", "archived_sessions", "skills", "plugins", "prompts", "rules", "thread-writer-locks",
                     ".sandbox", ".sandbox-bin", ".sandbox-secrets"),
                    ("config.toml", "AGENTS.md", "AGENTS.override.md", "hooks.json", "cap_sid"))}
# The first Claude Code that continues a session on another sign-in when told to (--allow-account-switch).
CLAUDE_SWITCH_CLI = (2, 1, 341)

_lock = threading.RLock()


class AccountError(Exception):
    """Why an account could not be added, worded for the person."""


# ---------------------------------------------------------------- the saved accounts
def _load() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    rows = [dict(a) for a in data.get("accounts") or [] if isinstance(a, dict) and a.get("id") and a.get("provider")]
    for a in rows:
        if a.get("sealed") and not a.get("key"):
            a["key"] = open_key(str(a["sealed"]))  # "" when it can't be opened just now: `sealed` stays, for when it can
    default = data.get("default") if isinstance(data.get("default"), dict) else {}
    return {"accounts": rows, "default": {str(k): str(v) for k, v in default.items()}}


def _save(data: dict) -> None:
    from vision.config import write_private

    rows = []
    for a in data.get("accounts") or []:
        # A key is kept sealed where it can be (sealed.py), once: what is sealed already stays as it is, opened or not.
        sealed = a.get("sealed") or (seal_key(a["key"], f"account-{a['provider']}-{a['id']}") if a.get("key") else "")
        if sealed:
            a = {**{k: v for k, v in a.items() if k != "key"}, "sealed": sealed}  # in memory it stays as it was
        rows.append(a)
    write_private(FILE, json.dumps({**data, "accounts": rows}, indent=1))  # keys are in it: private from its first byte


def saved(provider: str) -> list[dict]:
    with _lock:
        return [a for a in _load()["accounts"] if a["provider"] == provider]


def get(provider: str, account: str) -> dict | None:
    """A saved account by id; None for MAIN, "" or one that is gone."""
    return next((a for a in saved(provider) if a["id"] == account), None) if account and account != MAIN else None


def supported(provider: str) -> bool:
    """Whether a provider can have more than its CLI's own login."""
    p = registry.get(provider)
    return bool(p and p.cli and (p.logins or p.key_env))


def default_id(provider: str) -> str:
    """What a new chat on this provider starts on."""
    with _lock:
        picked = _load()["default"].get(provider, MAIN)
    return picked if picked == MAIN or get(provider, picked) else MAIN


def set_default(provider: str, account: str) -> None:
    account = resolve(provider, account)
    with _lock:
        data = _load()
        data["default"][provider] = account
        _save(data)


def resolve(provider: str, account: str = "") -> str:
    """The account a turn runs on: the one named while it is still there, else the provider's default."""
    if account == MAIN or (account and get(provider, account)):
        return account
    return default_id(provider)


def carried(account: str, model: str, to_model: str) -> str:
    """The account a copy of a chat's settings runs on when its model changes (a worker, a comparison): the
    chat's own on the same provider, else "" (the other one's default). An id means nothing to another
    provider, and MAIN would mean the wrong thing."""
    from vision.models import provider_for

    return account if provider_for(model) == provider_for(to_model) else ""


# ---------------------------------------------------------------- who an account is
def main_home(provider: str) -> str:
    """The CLI's own config folder."""
    p = registry.get(provider)
    env = os.environ.get(p.home_env, "") if p and p.home_env else ""
    return env or os.path.expanduser({"claude": "~/.claude", "codex": "~/.codex", "grok": "~/.grok"}.get(provider, "~"))


def home_of(provider: str, account: str = "") -> str | None:
    """The config folder a login's turns point the CLI at; None when the CLI's own stands (MAIN, a key)."""
    a = get(provider, resolve(provider, account))
    return a.get("home") or None if a and a.get("kind") == "login" else None


IDENTITY_TTL = 5.0  # seconds a config folder's signed-in name is taken as read
_identities: dict[str, tuple[float, dict, float]] = {}


def _claude_identity(home: str | None) -> dict:
    """Who is signed in to a Claude Code config folder (None: its own), from the state file Claude Code
    keeps beside the login: {"uid", "label" (the e-mail), "plan"}; {} when nobody is."""
    if home:
        state = os.path.join(home, ".claude.json")
    elif os.environ.get("CLAUDE_CONFIG_DIR"):
        state = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".claude.json")
    else:
        state = os.path.expanduser("~/.claude.json")
    hit = _identities.get(state)
    now = time.monotonic()
    if hit and now - hit[2] < IDENTITY_TTL:
        return hit[1]  # asked for with every chat row sent: the file (large, and rewritten often) is not read each time
    try:
        mtime = os.path.getmtime(state)
    except OSError:
        return {}
    if hit and hit[0] == mtime:
        _identities[state] = (mtime, hit[1], now)
        return hit[1]
    try:
        with open(state, encoding="utf-8") as f:
            who = json.load(f).get("oauthAccount") or {}
    except (OSError, ValueError):
        who = {}
    found = {}
    if isinstance(who, dict) and (who.get("emailAddress") or who.get("accountUuid")):
        plan = str(who.get("planDisplayName") or "").strip()
        if not plan:  # older state files: "claude_max" → "Max"
            plan = str(who.get("organizationType") or "").removeprefix("claude_").replace("_", " ").title()
        found = {"uid": str(who.get("accountUuid") or who.get("emailAddress")), "label": str(who.get("emailAddress") or "Claude account"), "plan": plan}
    _identities[state] = (mtime, found, now)
    return found


CODEX_PLANS = {"prolite": "Pro Lite", "edu": "Edu"}  # the ones capitalising does not spell


def _codex_identity(home: str | None) -> dict:
    """Who is signed in to a Codex folder (None: its own), from the login it keeps there, as
    _claude_identity gives it. {} when nobody is, or when the login is in the system's keyring."""
    path = os.path.join(home or main_home("codex"), "auth.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    hit = _identities.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    found = {}
    try:
        with open(path, encoding="utf-8") as f:
            auth = json.load(f)
        token = (auth.get("tokens") or {}).get("id_token") or ""
        if token:
            body = token.split(".")[1]  # only read for the name on it: Codex is who checks the token
            who = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            chatgpt = who.get("https://api.openai.com/auth") or {}
            plan = str(chatgpt.get("chatgpt_plan_type") or "")
            # One person can be in several workspaces, each with limits of its own: both make the account.
            ids = [str(x) for x in (chatgpt.get("chatgpt_account_id"), chatgpt.get("chatgpt_user_id") or who.get("sub")) if x]
            found = {"uid": ":".join(ids) or str(who.get("email") or ""), "label": str(who.get("email") or "ChatGPT account"),
                     "plan": CODEX_PLANS.get(plan) or plan.replace("_", " ").title()}
        elif auth.get("OPENAI_API_KEY"):
            found = {"uid": "", "label": _tail(auth["OPENAI_API_KEY"]), "plan": "Pay per use"}
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        found = {}
    _identities[path] = (mtime, found, time.monotonic())
    return found


def _codex_keyring() -> bool:
    """Codex is set to keep its logins in the system's keyring, where Vision cannot see whose they are."""
    import tomllib

    try:
        with open(os.path.join(main_home("codex"), "config.toml"), "rb") as f:
            return tomllib.load(f).get("cli_auth_credentials_store") in ("keyring", "auto")
    except (OSError, ValueError):
        return False


def identity(provider: str, home: str | None) -> dict:
    read = {"claude": _claude_identity, "codex": _codex_identity}.get(provider)
    return read(home) if read else {}


def _tail(key: str) -> str:
    return "API key ····" + key[-4:]


def describe(provider: str, account: str = "") -> dict:
    """An account as the apps show it: {"id", "provider", "kind" (login, key or none), "label", "plan"}."""
    account = resolve(provider, account)
    p = registry.get(provider)
    row = {"id": account, "provider": provider, "kind": "login", "label": "", "plan": ""}
    a = get(provider, account)
    if a and a.get("kind") == "key":
        return {**row, "kind": "key", "label": a.get("label") or _tail(a.get("key") or ""), "plan": "Pay per use"}
    if a:
        who = identity(provider, a.get("home")) or {}
        return {**row, "label": who.get("label") or a.get("label") or "Account", "plan": who.get("plan") or a.get("plan") or ""}
    # The CLI's own: a key in the environment runs instead of its login, so that is what it is.
    if p and p.key_env and os.environ.get(p.key_env):
        return {**row, "kind": "key", "label": f"API key in ${p.key_env}", "plan": "Pay per use"}
    who = identity(provider, None)
    if who:
        return {**row, "label": who["label"], "plan": who["plan"]}
    if provider == "claude" or (provider == "codex" and not _codex_keyring()):
        return {**row, "kind": "none", "label": "Not signed in"}
    return {**row, "label": f"{p.label if p else provider} login"}  # a CLI whose login Vision cannot read the name of


def listing(provider: str) -> list[dict]:
    """Every account of a provider, the CLI's own first (left out when nobody is signed in to it and
    there are others), each with whether it is the default."""
    rows = [describe(provider, MAIN)] + [describe(provider, a["id"]) for a in saved(provider)]
    if rows[0]["kind"] == "none" and len(rows) > 1:
        rows = rows[1:]
    names = [r["label"] for r in rows]
    for r in rows:  # one e-mail in two workspaces: the plan tells them apart (the pickers go by the label)
        if names.count(r["label"]) > 1 and r["plan"]:
            r["label"] = f"{r['label']} ({r['plan']})"
    default = default_id(provider)
    return [{**r, "default": r["id"] == default} for r in rows]


# ---------------------------------------------------------------- an account's turn
def turn_env(env: dict, provider: str, account: str = "") -> dict:
    """Make `env` (a brain subprocess's environment) run as this account. MAIN changes nothing."""
    a = get(provider, resolve(provider, account))
    p = registry.get(provider)
    if a is None or p is None:
        return env
    if a.get("kind") == "key":
        if p.key_env and a.get("key"):
            env[p.key_env] = a["key"]
            for name in OVER_KEY.get(provider, ()):
                env.pop(name, None)
        return env
    home = a.get("home") or ""
    if home and p.home_env:
        try:
            sync_home(provider, home)
        except OSError:
            pass  # a link that could not be made: the account still runs, without what it would have shared
        env[p.home_env] = home
        for name in AUTH_ENV.get(provider, ()):
            env.pop(name, None)
    return env


def switch_args(provider: str, version: str = "") -> list[str]:
    """Flags that let a resumed session carry on under another sign-in, for a chat whose account was
    switched; [] when the installed CLI is too old to have them (the chat then starts a fresh session
    from its transcript, see Brain.switch_account)."""
    if provider != "claude":
        return []
    try:
        nums = tuple(int(x) for x in version.split(".")[:3])
    except ValueError:
        return []
    return ["--allow-account-switch"] if nums >= CLAUDE_SWITCH_CLI else []


# ---------------------------------------------------------------- an account's folder
def _is_link(path: str) -> bool:
    return os.path.islink(path) or bool(getattr(os.path, "isjunction", lambda _p: False)(path))


def _link_dir(src: str, dst: str) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(src, dst)  # a junction needs no privilege, unlike a Windows symlink
    else:
        os.symlink(src, dst, target_is_directory=True)


def _link_file(src: str, dst: str) -> None:
    if sys.platform != "win32":
        os.symlink(src, dst)
        return
    try:
        os.link(src, dst)
    except OSError:  # another volume: a copy, refreshed by the next sync
        shutil.copy2(src, dst)


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def sync_home(provider: str, home: str) -> None:
    """Share the CLI's own folder with an account's: a link for each shared entry that has none yet. The
    CLI's own is the original: a shared file the account's folder holds a different copy of (one side
    rewrote it by renaming a new file into place, which breaks a hard link) is linked again."""
    dirs, files = SHARED.get(provider, ((), ()))
    main = main_home(provider)
    os.makedirs(home, exist_ok=True)
    if _same_file(main, home):
        return
    if dirs and os.path.isdir(main):
        # The sessions folder is there before any account can make one of its own: a session written
        # anywhere else could not be resumed from another account.
        os.makedirs(os.path.join(main, dirs[0]), exist_ok=True)
    for name in dirs:
        src, dst = os.path.join(main, name), os.path.join(home, name)
        if os.path.isdir(src) and not os.path.lexists(dst):
            _link_dir(src, dst)
    for name in files:
        src, dst = os.path.join(main, name), os.path.join(home, name)
        if not os.path.isfile(src):
            continue
        if os.path.lexists(dst):
            if os.path.isdir(dst) or _same_file(src, dst):
                continue
            if sys.platform == "win32" and _unchanged_copy(src, dst):
                continue
            os.unlink(dst)
        _link_file(src, dst)


def _unchanged_copy(src: str, dst: str) -> bool:
    """A copy made across volumes that is still what the original says."""
    try:
        a, b = os.stat(src), os.stat(dst)
    except OSError:
        return False
    return a.st_dev != b.st_dev and a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime)


def _remove_home(home: str) -> None:
    """Delete an account's folder and nothing it links to: a link goes as a link, never followed."""
    home = os.path.abspath(home)
    if os.path.commonpath([home, os.path.abspath(ROOT)]) != os.path.abspath(ROOT) or home == os.path.abspath(ROOT):
        return  # not one of ours: left alone
    try:
        names = os.listdir(home)
    except OSError:
        return
    for name in names:
        path = os.path.join(home, name)
        try:
            if _is_link(path):
                try:
                    os.unlink(path)
                except OSError:
                    os.rmdir(path)  # a junction, on a Python whose unlink refuses one
            elif os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)  # the account's own (its cache); rmtree follows no link
            else:
                os.unlink(path)  # its own file, or one name of a shared one
        except OSError:
            pass
    try:
        os.rmdir(home)
    except OSError:
        pass


# ---------------------------------------------------------------- adding and removing
def _auth_env(provider: str, home: str) -> dict:
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)  # `claude` refuses to nest inside a Claude Code session
    env.pop("CLAUDE_CODE_ENTRYPOINT", None)
    for name in AUTH_ENV.get(provider, ()):
        env.pop(name, None)
    env[registry.get(provider).home_env] = home
    return env


def _signed_in(provider: str, home: str) -> bool:
    """Whether a login landed in an account's folder: the CLI is asked (it knows where it keeps it: a
    file here, the Keychain on a Mac), else the name it wrote beside it."""
    from vision.clis import find_cli

    if provider == "claude":
        try:
            r = subprocess.run([find_cli(provider), "auth", "status"], capture_output=True, text=True, timeout=30,
                               env=_auth_env(provider, home), encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
            status = json.loads(r.stdout)
            if isinstance(status, dict) and "loggedIn" in status:
                return bool(status["loggedIn"])
        except Exception:  # noqa: BLE001  an old CLI, or one that would not start: the file says
            pass
    elif provider == "codex":
        try:
            return subprocess.run([find_cli(provider), "login", "status"], capture_output=True, timeout=30,
                                  env=_auth_env(provider, home), stdin=subprocess.DEVNULL).returncode == 0
        except Exception:  # noqa: BLE001
            pass
    return bool(identity(provider, home))


_signing_in: dict[str, subprocess.Popen] = {}  # provider → the sign-in under way, for cancel_login
_cancelled: set[str] = set()


def cancel_login(provider: str) -> bool:
    """Give up the sign-in to one more account that is waiting on the browser. True when there was one."""
    with _lock:
        proc = _signing_in.get(provider)
        if proc is None:
            return False
        _cancelled.add(provider)
    try:
        proc.kill()
    except OSError:
        pass
    return True


def _run_login(cmd: list[str], env: dict, timeout: float, on_line=None, key: str = "") -> str:
    """Run a CLI's sign-in to its end and return what it printed. `on_line` hears each line as it comes
    (the page to open, when the browser did not open by itself). TimeoutExpired when it is not finished
    in time; the process is ended then. `key`: the name cancel_login ends it by."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                            text=True, encoding="utf-8", errors="replace")
    if key:
        with _lock:
            _signing_in[key] = proc
            _cancelled.discard(key)
    said: list[str] = []

    def read() -> None:
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                said.append(line)
                if on_line:
                    try:
                        on_line(line)
                    except Exception:  # noqa: BLE001  a listener's trouble is not the sign-in's
                        pass

    reader = threading.Thread(target=read, daemon=True, name="account-login")
    reader.start()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    finally:
        if key:
            with _lock:
                _signing_in.pop(key, None)
    reader.join(timeout=2)
    return "\n".join(said)


def sign_in_page(line: str) -> str:
    """The page a sign-in line names (the CLI prints it for when the browser did not open), else ""."""
    line = line.strip()
    return line if line.startswith("https://") and " " not in line else ""


def add_login(provider: str, timeout: float = 600, on_line=None) -> dict:
    """Sign in to one more account of a provider on this computer (its CLI opens the browser here) and
    save it. Returns it as describe does; AccountError says why not. `on_line`: see _run_login."""
    from vision.clis import login_cmd

    p = registry.get(provider)
    if p is None or not p.logins or not p.home_env:
        raise AccountError(f"{p.label if p else provider} takes one login, its own.")
    cmd = login_cmd(provider)
    if not cmd:
        raise AccountError(f"{p.label} has no sign-in.")
    account = uuid.uuid4().hex[:8]
    home = str(ROOT / provider / account)
    try:
        sync_home(provider, home)
        try:
            output = _run_login(cmd, _auth_env(provider, home), timeout, on_line, key=provider)
        except subprocess.TimeoutExpired:
            raise AccountError("The sign-in wasn't finished in time.") from None
        except OSError as e:
            raise AccountError(f"{p.label}'s sign-in could not be started: {e}") from None
        with _lock:
            if provider in _cancelled:
                _cancelled.discard(provider)
                raise AccountError("")  # the user's own doing: nothing to tell them
        if not _signed_in(provider, home):
            said = output.strip().splitlines()
            raise AccountError(said[-1][:200] if said else "The sign-in didn't finish.")
        _identities.clear()  # the name it just wrote, not one read a moment before
        who = identity(provider, home)
        with _lock:
            data = _load()
            if who.get("uid"):
                if identity(provider, None).get("uid") == who["uid"]:
                    raise AccountError(f"{who['label']} is the account {p.label} is already signed in to.")
                for a in data["accounts"]:
                    if a["provider"] == provider and a.get("uid") == who["uid"]:
                        raise AccountError(f"{who['label']} is already here.")
            data["accounts"].append({"id": account, "provider": provider, "kind": "login", "home": home, "uid": who.get("uid", ""),
                                     "label": who.get("label") or f"{p.label} account", "plan": who.get("plan", ""), "added": time.time()})
            _save(data)
    except BaseException:
        _remove_home(home)
        raise
    from vision.clis import refresh_account_models

    refresh_account_models(provider, account)  # what its plan can run, before the first menu is opened on it
    return describe(provider, account)


def sign_in(provider: str, account: str, timeout: float = 600) -> tuple[bool, str]:
    """Sign a saved login in again, in its own folder (its login lapsed). (ok, why not); never raises."""
    from vision.clis import login_cmd

    a = get(provider, account)
    if a is None or a.get("kind") != "login" or not a.get("home"):
        return False, "that account has no login"
    try:
        sync_home(provider, a["home"])
        r = subprocess.run(login_cmd(provider), capture_output=True, text=True, timeout=timeout, env=_auth_env(provider, a["home"]),
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "the sign-in wasn't finished in time"
    except Exception as e:  # noqa: BLE001
        return False, str(e) or type(e).__name__
    _identities.clear()
    if _signed_in(provider, a["home"]):
        return True, ""
    said = (r.stderr or r.stdout or "").strip().splitlines()
    return False, said[-1][:200] if said else "the sign-in didn't finish"


def remove(provider: str, account: str) -> bool:
    """Forget a saved account (MAIN is the CLI's own and stays). A login's folder goes with it."""
    with _lock:
        data = _load()
        gone = next((a for a in data["accounts"] if a["provider"] == provider and a["id"] == account), None)
        if gone is None:
            return False
        data["accounts"].remove(gone)
        if data["default"].get(provider) == account:
            data["default"].pop(provider)
        _save(data)
        if gone.get("sealed"):
            forget_key(str(gone["sealed"]))
    if gone.get("kind") == "login" and gone.get("home"):
        # A login kept outside the folder (the Mac's Keychain, Codex's keyring) is taken out by the CLI.
        logout = ["auth", "logout"] if provider == "claude" and sys.platform == "darwin" else ["logout"] if provider == "codex" and _codex_keyring() else None
        if logout:
            from vision.clis import find_cli

            try:
                subprocess.run([find_cli(provider), *logout], capture_output=True, timeout=30,
                               env=_auth_env(provider, gone["home"]), stdin=subprocess.DEVNULL)
            except Exception:  # noqa: BLE001
                pass
        _remove_home(gone["home"])
    return True


# ---------------------------------------------------------------- keys
# (prefix, provider) in the order tried: the longer prefixes first. None = a key Vision cannot run on.
KEY_SHAPES = (
    ("sk-ant-api", "claude"),
    ("sk-ant-admin", None),
    ("sk-ant-", None),
    ("sk-or-", "openrouter"),
    ("gsk_", "groq"),
    ("xai-", "xai"),
    ("sk-", "openai"),
)
ANTHROPIC_MODELS_URL = "https://api.anthropic.com/v1/models?limit=1"


def recognise(key: str) -> str | None:
    """The provider a pasted key belongs to, by its prefix; None when it says nothing Vision knows."""
    key = key.strip()
    for prefix, provider in KEY_SHAPES:
        if key.startswith(prefix):
            return provider
    return None


def key_label(provider: str) -> str:
    """What a recognised key is called: "Claude", "OpenRouter"."""
    from vision.welcome import HOSTED_APIS

    p = registry.get(provider)
    if p is not None:
        return p.label
    return next((h.label for h in HOSTED_APIS if h.name == provider), provider.capitalize())


def check_claude_key(key: str, timeout: float = 10) -> None:
    """Ask Anthropic for its model list with the key (nothing is billed). AccountError when it won't do."""
    req = urllib.request.Request(ANTHROPIC_MODELS_URL, headers={"x-api-key": key, "anthropic-version": "2023-06-01", "User-Agent": "vision"})
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise AccountError("Anthropic says that key isn't valid.") from None
        if e.code == 403:
            raise AccountError("Anthropic says that key isn't allowed to list models.") from None
        raise AccountError(f"Anthropic wouldn't check the key (HTTP {e.code}).") from None
    except Exception as e:  # noqa: BLE001
        raise AccountError(f"Couldn't reach Anthropic to check the key: {e}") from None


def add_key(key: str, provider: str = "") -> dict:
    """Save a pasted API key where it belongs, once its provider has said it works. Returns
    {"provider", "label", "account" (for a CLI provider: the new account as describe gives it) or
    "endpoint" (True: it is a `[providers.<name>]` table now, a tab of its own in /model)}."""
    key = "".join(key.split())
    if not key:
        raise AccountError("Paste a key first.")
    provider = provider or recognise(key) or ""
    if not provider:
        if key.startswith("sk-ant-"):
            raise AccountError("That's an Anthropic key of a kind chats can't run on. Use a regular API key (sk-ant-api…).")
        raise AccountError("Vision can't tell whose key that is.")
    p = registry.get(provider)
    if p is not None and p.cli:
        if not p.key_env:
            raise AccountError(f"{p.label} runs on its login here, not on a key.")
        if provider == "claude":
            check_claude_key(key)
        with _lock:
            data = _load()
            for a in data["accounts"]:
                if a["provider"] == provider and a.get("key") == key:
                    raise AccountError("That key is already here.")
            account = uuid.uuid4().hex[:8]
            data["accounts"].append({"id": account, "provider": provider, "kind": "key", "key": key, "label": _tail(key), "added": time.time()})
            _save(data)
        return {"provider": provider, "label": p.label, "account": describe(provider, account)}
    return _add_endpoint_key(provider, key)


def _add_endpoint_key(name: str, key: str) -> dict:
    """A hosted API's key: its `[providers.<name>]` table, written (or given the new key) in config.toml."""
    from vision import config
    from vision.welcome import HOSTED_APIS, list_models

    preset = next((h for h in HOSTED_APIS if h.name == name), None)
    existing = registry.get(name)
    url = existing.endpoint.base_url if existing and existing.endpoint else (preset.url if preset else "")
    if not url:
        raise AccountError("Vision can't tell whose key that is.")
    label = existing.label if existing else preset.label
    ids = list_models(url, key)
    if ids is None:
        raise AccountError(f"{label} didn't answer, so the key couldn't be checked.")
    if not ids:
        raise AccountError(f"{label} wouldn't take that key.")
    table = {"base_url": url, "label": label, "api_key": key}
    if existing and existing.endpoint:
        table["context"] = existing.endpoint.context
        table["models"] = list(existing.endpoint.models)
    config.save_provider_table(name, table)
    try:
        os.chmod(config.CONFIG_PATH, 0o600)  # the key is in it now
    except OSError:
        pass
    return {"provider": name, "label": label, "endpoint": True, "models": len(ids)}


def endpoint_account(provider: str) -> dict | None:
    """A chat server's key as an account row, for the model menu's login line; None when it has none."""
    p = registry.get(provider)
    ep = p.endpoint if p else None
    key = ep.key() if ep else ""
    if not key:
        return None
    label = f"API key in ${ep.api_key_env}" if not ep.api_key and ep.api_key_env else _tail(key)
    return {"id": MAIN, "provider": provider, "kind": "key", "label": label, "plan": "Pay per use"}
