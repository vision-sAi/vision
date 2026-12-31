"""Several accounts per provider (vision/accounts.py): what a pasted key is, where each account lives,
what its turns run with, and two chats on two accounts at once."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from held_journals import released_journals

from vision import accounts, server
from vision.config import BrainConfig


class _Store(unittest.TestCase):
    """Accounts kept in a folder of the test's own, with a Claude home that is not the real one."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.main = self.tmp / "claude-home"
        self.main.mkdir()
        self._stack = ExitStack()
        self._stack.enter_context(patch.object(accounts, "FILE", self.tmp / "accounts.json"))
        self._stack.enter_context(patch.object(accounts, "ROOT", self.tmp / "accounts"))
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")}
        env["CLAUDE_CONFIG_DIR"] = str(self.main)
        self._stack.enter_context(patch.dict(os.environ, env, clear=True))
        accounts._identities.clear()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._stack.close)
        self.addCleanup(accounts._identities.clear)

    def signed_in(self, home: Path, email: str, uid: str, plan: str = "Max") -> None:
        home.mkdir(parents=True, exist_ok=True)
        (home / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": email, "accountUuid": uid, "planDisplayName": plan}}), encoding="utf-8")
        accounts._identities.clear()

    def key(self, key: str = "sk-ant-api03-aaaa4f2a") -> str:
        with patch.object(accounts, "check_claude_key"):
            return accounts.add_key(key)["account"]["id"]

    def login(self, email: str = "work@example.com", uid: str = "u-work", plan: str = "Pro") -> str:
        """A second login, as `claude auth login` would leave it in the account's own folder."""
        def fake_login(cmd, env, timeout, on_line=None, key=""):
            self.signed_in(Path(env["CLAUDE_CONFIG_DIR"]), email, uid, plan)
            return ""

        with patch("vision.clis.login_cmd", return_value=["claude", "auth", "login"]), patch.object(accounts, "_run_login", side_effect=fake_login), \
                patch.object(accounts, "_signed_in", side_effect=lambda provider, home: bool(accounts.identity(provider, home))):
            return accounts.add_login("claude")["id"]


class KeyTests(_Store):
    def test_a_key_says_whose_it_is_by_its_prefix(self):
        for key, provider in (("sk-ant-api03-abc", "claude"), ("sk-or-v1-abc", "openrouter"), ("gsk_abc", "groq"), ("xai-abc", "xai"),
                              ("sk-proj-abc", "openai"), ("sk-abc", "openai"), ("  sk-or-v1-abc\n", "openrouter")):
            self.assertEqual(accounts.recognise(key), provider, key)
        for key in ("sk-ant-admin01-abc", "sk-ant-oat01-abc", "hello", ""):
            self.assertIsNone(accounts.recognise(key), key)

    def test_a_claude_key_is_checked_with_anthropic_then_listed_as_an_account(self):
        asked = []

        class _Ok:
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def urlopen(req, timeout=0):
            asked.append((req.full_url, dict(req.header_items())))
            return _Ok()

        with patch.object(accounts.urllib.request, "urlopen", urlopen):
            got = accounts.add_key(" sk-ant-api03-secret4f2a ")
        self.assertEqual(asked[0][0], "https://api.anthropic.com/v1/models?limit=1")
        self.assertEqual(asked[0][1]["X-api-key"], "sk-ant-api03-secret4f2a")
        self.assertEqual(asked[0][1]["Anthropic-version"], "2023-06-01")
        self.assertEqual((got["provider"], got["account"]["kind"], got["account"]["label"], got["account"]["plan"]), ("claude", "key", "API key ····4f2a", "Pay per use"))
        rows = accounts.listing("claude")
        self.assertEqual([r["kind"] for r in rows], ["key"])  # nobody is signed in to the CLI's own here, so it is not listed
        self.assertNotIn("secret", json.dumps(rows))  # the key itself never goes to an app

    def test_a_key_anthropic_refuses_is_not_saved(self):
        import urllib.error

        def refused(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        with patch.object(accounts.urllib.request, "urlopen", refused), self.assertRaisesRegex(accounts.AccountError, "isn't valid"):
            accounts.add_key("sk-ant-api03-nope")
        self.assertEqual(accounts.saved("claude"), [])
        with self.assertRaisesRegex(accounts.AccountError, "can't run on"):
            accounts.add_key("sk-ant-admin01-abc")
        with self.assertRaisesRegex(accounts.AccountError, "can't tell whose"):
            accounts.add_key("what-is-this")

    def test_a_hosted_api_key_becomes_that_providers_table(self):
        saved = {}
        with patch("vision.welcome.list_models", return_value=["a/b", "c/d"]) as listed, \
                patch("vision.config.save_provider_table", side_effect=lambda name, table: saved.update({name: table})), patch("os.chmod"):
            got = accounts.add_key("sk-or-v1-abc")
        listed.assert_called_once_with("https://openrouter.ai/api/v1", "sk-or-v1-abc")
        self.assertEqual((got["provider"], got["label"], got["endpoint"]), ("openrouter", "OpenRouter", True))
        self.assertEqual(saved["openrouter"], {"base_url": "https://openrouter.ai/api/v1", "label": "OpenRouter", "api_key": "sk-or-v1-abc"})
        with patch("vision.welcome.list_models", return_value=[]), self.assertRaisesRegex(accounts.AccountError, "wouldn't take"):
            accounts.add_key("gsk_bad")
        with patch("vision.welcome.list_models", return_value=None), self.assertRaisesRegex(accounts.AccountError, "didn't answer"):
            accounts.add_key("gsk_bad")


class StoreTests(_Store):
    def test_the_clis_own_login_is_the_account_until_another_is_made_default(self):
        self.signed_in(self.main, "me@example.com", "u-me")
        self.assertEqual(accounts.listing("claude"), [{"id": "main", "provider": "claude", "kind": "login", "label": "me@example.com", "plan": "Max", "default": True}])
        key = self.key()
        self.assertEqual((accounts.default_id("claude"), accounts.resolve("claude"), accounts.resolve("claude", key)), ("main", "main", key))
        accounts.set_default("claude", key)
        self.assertEqual([r["default"] for r in accounts.listing("claude")], [False, True])
        self.assertEqual(accounts.resolve("claude", ""), key)
        self.assertEqual(accounts.resolve("claude", "main"), "main")  # a chat that picked the CLI's own keeps it
        self.assertTrue(accounts.remove("claude", key))
        self.assertEqual((accounts.default_id("claude"), accounts.resolve("claude", key)), ("main", "main"))  # gone: back to the default
        self.assertFalse(accounts.remove("claude", "main"))

    def test_a_key_in_the_environment_is_what_the_clis_own_account_is(self):
        self.signed_in(self.main, "me@example.com", "u-me")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-api03-env"}):
            self.assertEqual(accounts.describe("claude", "main")["label"], "API key in $ANTHROPIC_API_KEY")

    def test_a_second_login_gets_a_folder_of_its_own_and_the_same_account_is_not_added_twice(self):
        self.signed_in(self.main, "me@example.com", "u-me")
        work = self.login()
        home = Path(accounts.home_of("claude", work))
        self.assertEqual(home.parent, self.tmp / "accounts" / "claude")
        self.assertEqual(accounts.describe("claude", work), {"id": work, "provider": "claude", "kind": "login", "label": "work@example.com", "plan": "Pro"})
        with self.assertRaisesRegex(accounts.AccountError, "already here"):
            self.login()
        with self.assertRaisesRegex(accounts.AccountError, "already signed in"):
            self.login("me@example.com", "u-me")
        self.assertEqual(sorted(os.listdir(home.parent)), [work])  # a refused login leaves no folder behind

    def test_a_sign_in_that_does_not_finish_leaves_nothing(self):
        with patch("vision.clis.login_cmd", return_value=["claude", "auth", "login"]), patch.object(accounts, "_run_login", return_value="Opening the browser\nLogin cancelled"), \
                patch.object(accounts, "_signed_in", return_value=False), self.assertRaisesRegex(accounts.AccountError, "Login cancelled"):
            accounts.add_login("claude")
        self.assertEqual(accounts.saved("claude"), [])
        self.assertEqual(os.listdir(self.tmp / "accounts" / "claude"), [])


class LoginRunTests(unittest.TestCase):
    def test_what_the_sign_in_prints_is_heard_as_it_comes_and_a_slow_one_is_ended(self):
        import subprocess

        heard = []
        code = "import sys; print('Opening browser'); print('visit https://example.com/x', flush=True)"
        said = accounts._run_login([sys.executable, "-c", code], dict(os.environ), 30, heard.append)
        self.assertEqual(heard, ["Opening browser", "visit https://example.com/x"])
        self.assertEqual(said, "Opening browser\nvisit https://example.com/x")
        began = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            accounts._run_login([sys.executable, "-c", "import time; time.sleep(30)"], dict(os.environ), 0.5)
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(accounts.sign_in_page("  https://claude.ai/oauth/authorize?code=true&x=1 "), "https://claude.ai/oauth/authorize?code=true&x=1")
        self.assertEqual(accounts.sign_in_page("If the browser didn't open, visit:"), "")

    def test_a_sign_in_waiting_on_the_browser_can_be_given_up(self):
        import threading

        self.assertFalse(accounts.cancel_login("claude"))  # nothing under way
        done = []
        t = threading.Thread(target=lambda: done.append(accounts._run_login([sys.executable, "-c", "import time; time.sleep(30)"], dict(os.environ), 30, key="claude")))
        began = time.monotonic()
        t.start()
        while "claude" not in accounts._signing_in and time.monotonic() - began < 30:
            time.sleep(0.02)
        self.assertTrue(accounts.cancel_login("claude"))
        t.join(timeout=20)
        self.assertFalse(t.is_alive())  # ended at once, not after the 30 s it would have slept
        self.assertEqual(done, [""])
        self.assertNotIn("claude", accounts._signing_in)
        accounts._cancelled.discard("claude")


class CodexTests(_Store):
    """A second ChatGPT login: a CODEX_HOME of its own that shares the threads and nothing of the sign-in."""

    def setUp(self):
        super().setUp()
        self.codex = self.tmp / "codex-home"
        (self.codex / "sessions" / "2026").mkdir(parents=True)
        (self.codex / "config.toml").write_text('model = "gpt-6-sol"\n', encoding="utf-8")
        self._stack.enter_context(patch.dict(os.environ, {"CODEX_HOME": str(self.codex)}))
        for name in ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN"):
            os.environ.pop(name, None)
        self._stack.enter_context(patch("vision.codex.LIMITS_FILE", self.tmp / "codex_limits.json"))
        self._stack.enter_context(patch("vision.codex.CODEX_SESSIONS", str(self.codex / "sessions")))
        self._stack.enter_context(patch("vision.codex.find_codex", return_value="codex"))
        self.signed(self.codex, "me@example.com", "ws-me")

    def signed(self, home: Path, email: str, workspace: str, plan: str = "plus") -> None:
        import base64

        claims = {"email": email, "sub": "s", "https://api.openai.com/auth": {"chatgpt_account_id": workspace, "chatgpt_user_id": "u", "chatgpt_plan_type": plan}}
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        (home / "auth.json").write_text(json.dumps({"tokens": {"id_token": f"h.{body}.s"}}), encoding="utf-8")
        accounts._identities.clear()

    def second(self, email: str = "work@example.com", workspace: str = "ws-work", plan: str = "pro") -> str:
        def fake_login(cmd, env, timeout, on_line=None, key=""):
            self.signed(Path(env["CODEX_HOME"]), email, workspace, plan)
            return ""

        with patch("vision.clis.login_cmd", return_value=["codex", "login"]), patch.object(accounts, "_run_login", side_effect=fake_login), \
                patch.object(accounts, "_signed_in", return_value=True):
            return accounts.add_login("codex")["id"]

    def brain(self, account: str, session: str | None = None):
        from vision.codex import CodexBrain

        return CodexBrain(BrainConfig(model="gpt-6-sol", account=account), session_id=session)

    def rollout(self, sid: str, used: float, at: float) -> None:
        from datetime import datetime, timezone

        folder = self.codex / "sessions" / "2026" / "12" / "27"
        folder.mkdir(parents=True, exist_ok=True)
        row = {"timestamp": datetime.fromtimestamp(at, timezone.utc).isoformat(), "type": "event_msg",
               "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": used, "window_minutes": 300}}}}
        with open(folder / f"rollout-x-{sid}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    def test_a_second_login_is_named_by_its_own_sign_in_and_shares_the_threads(self):
        work = self.second()
        home = Path(accounts.home_of("codex", work))
        self.assertEqual([(a["label"], a["plan"]) for a in accounts.listing("codex")], [("me@example.com", "Plus"), ("work@example.com", "Pro")])
        (home / "sessions" / "2026" / "new.jsonl").write_text("a thread", encoding="utf-8")
        self.assertTrue((self.codex / "sessions" / "2026" / "new.jsonl").exists())
        self.assertEqual((home / "config.toml").read_text(encoding="utf-8"), 'model = "gpt-6-sol"\n')
        with self.assertRaisesRegex(accounts.AccountError, "already here"):
            self.second()
        with self.assertRaisesRegex(accounts.AccountError, "already signed in"):
            self.second("me@example.com", "ws-me")
        self.assertTrue(accounts.remove("codex", work))
        self.assertFalse(home.exists())
        self.assertTrue((self.codex / "sessions" / "2026" / "new.jsonl").exists())
        self.assertTrue((self.codex / "auth.json").exists())

    def test_one_email_in_two_workspaces_is_two_accounts_told_apart(self):
        self.second("me@example.com", "ws-team", "business")
        self.assertEqual([a["label"] for a in accounts.listing("codex")], ["me@example.com (Plus)", "me@example.com (Business)"])

    def test_nobody_signed_in_is_said_unless_the_login_is_in_the_keyring(self):
        (self.codex / "auth.json").unlink()
        self.assertEqual(accounts.describe("codex", "main")["kind"], "none")
        (self.codex / "config.toml").write_text('cli_auth_credentials_store = "keyring"\n', encoding="utf-8")
        self.assertEqual(accounts.describe("codex", "main")["label"], "Codex login")

    def test_turns_and_side_calls_run_as_the_chats_account(self):
        from vision.brain import brain_env
        from vision.codex import account_env

        work = self.second()
        home = accounts.home_of("codex", work)
        with patch.dict(os.environ, {"CODEX_API_KEY": "sk-env"}):
            self.assertEqual(brain_env("codex", account=work)["CODEX_HOME"], home)
            self.assertNotIn("CODEX_API_KEY", account_env(work))  # it would run instead of the login picked
            self.assertEqual(account_env("main")["CODEX_API_KEY"], "sk-env")
        with patch("vision.codex.fetch_rate_limits", return_value={"primary": {}}) as read:
            self.brain(work).rate_limits()
        self.assertEqual(read.call_args.kwargs["env"]["CODEX_HOME"], home)
        from vision import usage

        with patch("vision.codex.consume_reset_credit", return_value="reset") as spend:
            self.assertTrue(usage.use_banked("codex", None, work)["ok"])
        self.assertEqual(spend.call_args.kwargs["env"]["CODEX_HOME"], home)

    def test_a_switch_keeps_the_thread_or_starts_afresh_from_the_transcript(self):
        from vision.brain import Turn

        work, seen = self.second(), []
        brain = self.brain("main", "sess-1")
        brain.switch_account(work, "user: hi")
        with patch.object(brain, "_ask", side_effect=lambda *a, **k: seen.append((brain.session_id, brain.handoff)) or Turn(text="ok")):
            brain.ask("next")
        self.assertEqual(seen, [("sess-1", None)])
        self.assertFalse(brain.switched)
        brain.switch_account("main", "user: hi again")
        replies = [Turn(is_error=True, error="invalid_encrypted_content: could not be verified"), Turn(text="carried on")]
        seen.clear()
        with patch.object(brain, "_ask", side_effect=lambda *a, **k: seen.append((brain.session_id, brain.handoff)) or replies.pop(0)):
            self.assertEqual(brain.ask("and then?").text, "carried on")
        self.assertEqual(seen, [("sess-1", None), (None, "user: hi again")])
        # Any other failure is the turn's own: it is not run twice.
        brain.session_id = "sess-2"
        brain.switch_account(work, "t")
        with patch.object(brain, "_ask", return_value=Turn(is_error=True, error="usage limit reached")) as once:
            brain.ask("again")
        self.assertEqual(once.call_count, 1)

    def test_a_threads_limits_are_never_shown_as_the_other_accounts(self):
        from vision import failover
        from vision.brain import Turn

        work = self.second()
        brain = self.brain("main", "sess-1")

        def turn(used):
            return lambda *a, **k: self.rollout("sess-1", used, time.time() + 0.01) or Turn(text="ok")

        with patch.object(brain, "_ask", side_effect=turn(97)):
            brain.ask("a")
        used = lambda b: ((b._rollout_rate_limits() or {}).get("rate_limits") or {}).get("primary", {}).get("used_percent")  # noqa: E731
        self.assertEqual(used(brain), 97)
        time.sleep(0.05)
        brain.switch_account(work, "t")
        self.assertIsNone(used(brain))  # the thread's last figure is the first account's
        with patch.object(brain, "_ask", side_effect=turn(5)):
            brain.ask("b")
        self.assertEqual(used(brain), 5)
        self.assertEqual(used(self.brain("main", "sess-1")), 97)  # each account's own, after a restart too
        self.assertEqual(failover.codex_limits()["primary"]["used_percent"], 97)
        accounts.set_default("codex", work)
        self.assertEqual(failover.codex_limits()["primary"]["used_percent"], 5)

    def catalogues(self, work: str) -> None:
        """Each account's own models cache, as Codex writes it: the main one has two models, the other one of them."""
        from vision import models

        def write(home, *slugs):
            rows = [{"slug": s, "display_name": s.upper(), "visibility": "list", "priority": i, "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]}
                    for i, s in enumerate(slugs)]
            (Path(home) / "models_cache.json").write_text(json.dumps({"models": rows}), encoding="utf-8")

        write(self.codex, "gpt-9-astra", "gpt-9-luna")
        write(accounts.home_of("codex", work), "gpt-9-luna", "gpt-9-nova")
        kept = list(models.CODEX_MODELS)
        self._stack.callback(models._swap, "codex", kept)
        self._stack.enter_context(patch.object(models, "CATALOGUES_ON", True))
        self._stack.enter_context(patch.object(models, "CODEX_MODELS_CACHE", str(self.codex / "models_cache.json")))
        self._stack.enter_context(patch.object(models, "LIVE", set(models.LIVE)))
        self.assertTrue(models.reload_cli_cache("codex"))

    def test_each_account_offers_the_models_its_own_plan_has(self):
        from types import SimpleNamespace

        from vision import failover, models, providers

        work = self.second()
        self.catalogues(work)
        names = lambda account="": [m.alias for m in models.listed("codex", account)]  # noqa: E731
        self.assertEqual((names("main"), names(work)), (["gpt-9-astra", "gpt-9-luna"], ["gpt-9-luna", "gpt-9-nova"]))
        self.assertTrue(models.find("gpt-9-nova"))  # one only the other account has is still known by name
        self.assertEqual(failover.auto_model("codex", "heavy"), "gpt-9-astra")

        def menu(account):
            cfg = SimpleNamespace(brain=BrainConfig(model="gpt-9-luna", account=account))
            with patch.object(providers, "enabled", return_value=[providers.REGISTRY["codex"]]), patch.object(providers, "ready", return_value=True), \
                    patch("vision.clis.follow_claude"):
                return [r[0] for r in providers.model_tabs(cfg)[0][1]]

        self.assertEqual(menu(work), ["gpt-9-luna", "gpt-9-nova"])
        self.assertEqual(menu("main"), ["gpt-9-astra", "gpt-9-luna"])
        accounts.set_default("codex", work)
        self.assertEqual(models.provider_default("codex"), "gpt-9-luna")
        self.assertEqual(failover.auto_model("codex", "heavy"), "gpt-9-luna")  # what a worker starts on, too
        os.unlink(Path(accounts.home_of("codex", work)) / "models_cache.json")
        self.assertEqual(names(work), ["gpt-9-astra", "gpt-9-luna"])  # never read: nothing is hidden

    def test_a_switch_to_a_plan_without_the_model_moves_to_one_it_has(self):
        work = self.second()
        self.catalogues(work)
        brain = self.brain("main", "sess-1")
        brain.cfg.model, brain.cfg.effort = "gpt-9-astra", "medium"
        brain.switch_account(work, "t")
        self.assertEqual((brain.cfg.model, brain.cfg.effort, brain.session_id), ("gpt-9-luna", "medium", "sess-1"))
        self.assertIn("isn't on this account's plan", brain.moved)
        brain.switch_account("main", "t")
        self.assertEqual((brain.cfg.model, brain.moved), ("gpt-9-luna", ""))  # both have it: it stays

    def test_a_worker_on_another_provider_starts_on_that_providers_default(self):
        from vision.supervisor import worker_config

        base = BrainConfig(model="opus", account="main")
        self.assertEqual(worker_config(base, "gpt-6-sol", None, None).account, "")
        self.assertEqual(worker_config(base, "sonnet", None, None).account, "main")


class HomeTests(_Store):
    """An account's folder shares the CLI's own, by links that are made and removed for real."""

    def setUp(self):
        super().setUp()
        (self.main / "projects" / "C--work").mkdir(parents=True)
        (self.main / "projects" / "C--work" / "sess.jsonl").write_text("a session", encoding="utf-8")
        (self.main / "skills").mkdir()
        (self.main / "settings.json").write_text('{"model": "opus"}', encoding="utf-8")
        (self.main / ".credentials.json").write_text("the main login", encoding="utf-8")
        (self.main / "cache").mkdir()

    def test_sessions_and_settings_are_shared_and_the_sign_in_is_not(self):
        home = self.tmp / "accounts" / "claude" / "abc"
        accounts.sync_home("claude", str(home))
        self.assertEqual((home / "projects" / "C--work" / "sess.jsonl").read_text(encoding="utf-8"), "a session")
        self.assertEqual((home / "settings.json").read_text(encoding="utf-8"), '{"model": "opus"}')
        self.assertFalse((home / ".credentials.json").exists())
        self.assertFalse((home / "cache").exists())
        # A session the account writes lands in the one sessions folder.
        (home / "projects" / "C--work" / "new.jsonl").write_text("from the account", encoding="utf-8")
        self.assertTrue((self.main / "projects" / "C--work" / "new.jsonl").exists())
        # Something shared that turns up later is linked by the next sync; settings rewritten by rename are linked again.
        (self.main / "agents").mkdir()
        fresh = self.main / "settings.json.new"
        fresh.write_text('{"model": "fable"}', encoding="utf-8")
        os.replace(fresh, self.main / "settings.json")
        accounts.sync_home("claude", str(home))
        self.assertTrue((home / "agents").is_dir())
        self.assertEqual((home / "settings.json").read_text(encoding="utf-8"), '{"model": "fable"}')

    def test_removing_an_account_deletes_its_folder_and_nothing_it_shares(self):
        work = self.login()
        home = Path(accounts.home_of("claude", work))
        accounts.turn_env({}, "claude", work)  # a turn's sync
        (home / ".credentials.json").write_text("the work login", encoding="utf-8")
        (home / "cache").mkdir()
        (home / "cache" / "x").write_text("x", encoding="utf-8")
        self.assertTrue((home / "projects").exists())
        self.assertTrue(accounts.remove("claude", work))
        self.assertFalse(home.exists())
        self.assertEqual((self.main / "projects" / "C--work" / "sess.jsonl").read_text(encoding="utf-8"), "a session")
        self.assertEqual((self.main / "settings.json").read_text(encoding="utf-8"), '{"model": "opus"}')
        self.assertEqual((self.main / ".credentials.json").read_text(encoding="utf-8"), "the main login")
        self.assertTrue((self.main / "skills").is_dir())

    def test_a_folder_that_is_not_an_accounts_is_never_removed(self):
        accounts._remove_home(str(self.main))
        accounts._remove_home(str(self.tmp / "accounts"))
        self.assertTrue((self.main / "settings.json").exists())


class TurnTests(_Store):
    def test_each_account_runs_with_its_own_sign_in(self):
        from vision.brain import brain_env

        self.signed_in(self.main, "me@example.com", "u-me")
        work, key = self.login(), self.key("sk-ant-api03-thekey")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-api03-env", "ANTHROPIC_AUTH_TOKEN": "tok"}):
            own = brain_env("claude", account="main")
            self.assertEqual((own["CLAUDE_CONFIG_DIR"], own["ANTHROPIC_API_KEY"]), (str(self.main), "sk-ant-api03-env"))  # the CLI's own: untouched
            other = brain_env("claude", account=work)
            self.assertEqual(other["CLAUDE_CONFIG_DIR"], accounts.home_of("claude", work))
            self.assertNotIn("ANTHROPIC_API_KEY", other)  # a key in the environment would run instead of the login picked
            self.assertNotIn("ANTHROPIC_AUTH_TOKEN", other)
            keyed = brain_env("claude", account=key)
            self.assertEqual((keyed["CLAUDE_CONFIG_DIR"], keyed["ANTHROPIC_API_KEY"]), (str(self.main), "sk-ant-api03-thekey"))
            self.assertNotIn("ANTHROPIC_AUTH_TOKEN", keyed)  # it outranks the key
        accounts.set_default("claude", work)
        self.assertEqual(brain_env("claude")["CLAUDE_CONFIG_DIR"], accounts.home_of("claude", work))  # no pick: the default
        self.assertNotIn("ANTHROPIC_API_KEY", brain_env("codex", account=key))  # another provider's turn never gets it

    def test_a_switch_restarts_the_kept_process_and_resumes_under_the_new_sign_in(self):
        from vision.brain import Brain

        work = self.login()
        with patch("vision.brain.find_claude", return_value="claude"):
            brain = Brain(BrainConfig(account="main"), session_id="sess-1")
        before = brain._process_key()
        with patch("vision.usage._claude_cli_version", return_value="2.1.358"):
            self.assertNotIn("--allow-account-switch", brain._command())
            brain.switch_account(work, "the transcript")
            self.assertEqual(brain.cfg.account, work)
            self.assertNotEqual(brain._process_key(), before)
            self.assertEqual(brain._command()[-3:], ["--resume", "sess-1", "--allow-account-switch"])
        with patch("vision.usage._claude_cli_version", return_value="2.1.300"):
            self.assertEqual(brain._command()[-2:], ["--resume", "sess-1"])  # too old to know the flag
        brain.new_session()
        self.assertFalse(brain.switched)

    def test_a_turn_on_an_account_leaves_one_process_not_a_spare(self):
        import test_providers
        from vision.brain import Brain

        work = self.login()
        events = test_providers.KeepAliveTests._events
        proc = test_providers._LiveProcess([events("One."), events("Two.")])
        with patch("vision.brain.find_claude", return_value="claude"):
            brain = Brain(BrainConfig(model="opus", keep_alive_s=600, account=work))
        self.addCleanup(brain.close)
        with patch("vision.brain.subprocess.Popen", return_value=proc) as popen, patch("vision.brain.Brain._remember_session"):
            self.assertEqual(brain.ask("a").text, "One.")
            time.sleep(0.2)  # a replacement would start on a thread of its own, after the turn
            self.assertEqual(brain.ask("b").text, "Two.")
            self.assertEqual(popen.call_count, 1)
            self.assertEqual(popen.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], accounts.home_of("claude", work))

    def test_a_session_that_will_not_follow_the_switch_starts_afresh_from_the_transcript(self):
        from vision.brain import Brain, Turn

        work = self.login()
        with patch("vision.brain.find_claude", return_value="claude"):
            brain = Brain(BrainConfig(account="main"), session_id="sess-1")
        brain.switch_account(work, "user: hi\nassistant: hello")
        seen = []

        def turn(prompt, *a, **kw):
            seen.append((brain.session_id, brain.handoff))
            if brain.session_id:
                brain.session_id = None  # as a failed resume leaves it: the error names the session
                return Turn(is_error=True, error="This session was started with another account. To continue on the current sign-in, add --allow-account-switch")
            return Turn(text="carried on", session_id="sess-2")

        with patch.object(brain, "_ask", side_effect=turn):
            got = brain.ask("and then?")
        self.assertEqual(got.text, "carried on")
        self.assertEqual(seen, [("sess-1", None), (None, "user: hi\nassistant: hello")])
        # Any other failure is the turn's own: it is not run twice.
        brain.session_id, brain.switched = "sess-3", True
        with patch.object(brain, "_ask", return_value=Turn(is_error=True, error="You've hit your limit")) as once:
            self.assertTrue(brain.ask("again").is_error)
        self.assertEqual(once.call_count, 1)


class JournalTests(unittest.TestCase):
    def test_a_restored_chat_is_on_the_account_it_was_left_on(self):
        from vision.turnjournal import recover

        base = {"event": "chat", "at": 1.0, "title": "t", "model": "opus", "effort": "high", "session_id": "s1", "account": "main"}
        self.assertEqual((recover([base])["account"], recover([base])["switched"]), ("main", False))
        moved = recover([base, {"event": "account", "at": 2.0, "account": "abc"}])
        self.assertEqual((moved["account"], moved["switched"], moved["session_id"]), ("abc", True, "s1"))
        same = recover([base, {"event": "account", "at": 2.0, "account": "abc"},
                        {"event": "model", "at": 3.0, "model": "sonnet", "effort": "high", "session_id": "s1", "account": "abc"}])
        self.assertEqual((same["account"], same["switched"]), ("abc", True))  # another Claude model: the same session
        away = recover([base, {"event": "account", "at": 2.0, "account": "abc"},
                        {"event": "model", "at": 3.0, "model": "gpt-5.5", "effort": "high", "session_id": None, "account": ""}])
        self.assertEqual((away["account"], away["switched"]), ("", False))
        self.assertEqual(recover([{k: v for k, v in base.items() if k != "account"}])["account"], "")  # a journal from before


# ---------------------------------------------------------------- through the server
class _Turn:
    def __init__(self, text, sid, error=""):
        self.text, self.session_id, self.model, self.error, self.is_error = text, sid, "stub", error, bool(error)


class _Brain:
    """Says which account answered. One listed in `out` has used up its plan."""

    provider = "claude"
    workdir = tempfile.gettempdir()
    out: set = set()

    def __init__(self, cfg, session_id=None):
        self.cfg, self.session_id, self.handoff, self.switched, self.last_usage = cfg, session_id, None, False, None
        self.transcripts: list = []

    def resolved_model(self):
        return self.cfg.model

    def cancel(self):
        pass

    def switch_account(self, account, transcript=None):
        self.cfg.account, self.switched = account, True
        self.transcripts.append(transcript)

    def ask(self, text, on_text=None, **kw):
        self.session_id = self.session_id or "sess"
        time.sleep(0.02)
        if self.cfg.account in self.out:
            return _Turn("", self.session_id, "You've hit your limit · resets 4pm")
        reply = f"{self.cfg.account}: {text}"
        if on_text:
            on_text(reply)
        return _Turn(reply, self.session_id)


class ServerTests(_Store):
    def setUp(self):
        super().setUp()
        s = self._stack
        s.enter_context(patch("vision.turnjournal.JOURNAL_DIR", self.tmp / "journals"))
        s.enter_context(patch.object(server, "PINNED", self.tmp / "pinned.json"))
        s.enter_context(patch("vision.brain.create_brain", side_effect=lambda c, **kw: _Brain(c, kw.get("session_id"))))
        s.enter_context(patch("vision.providers.settle", lambda cfg: ""))
        s.enter_context(patch("vision.providers.ready", lambda name, cfg=None, **kw: name == "claude"))
        s.enter_context(patch("vision.sessions.session_history", lambda provider, sid, limit=0, **kw: []))
        s.enter_context(patch.object(server, "warm_soon", lambda brain: None))
        s.enter_context(patch.object(server, "_signed_out", lambda provider, account="": ""))
        s.enter_context(released_journals())
        _Brain.out = set()
        self.signed_in(self.main, "me@example.com", "u-me")

    def hub(self):
        from vision.config import Config

        cfg = Config()
        cfg.conversation.model = "haiku"
        return server.Hub(cfg, _Brain(cfg.brain), "tok", log=lambda *_: None, open_initial=False, journal_enabled=True)

    def run_async(self, coro):
        return asyncio.run(coro)

    async def idle(self, chat, seconds: float = 60) -> None:
        """Wait for the chat's turn to end. Generous: the first turn of a run loads half of Vision, and a CI
        machine can take several seconds over it."""
        end = time.monotonic() + seconds
        while chat.busy and time.monotonic() < end:
            await asyncio.sleep(0.01)
        self.assertFalse(chat.busy, "the turn did not end")

    async def said(self, chat, text) -> str:
        chat.queue(text, False, False)
        await self.idle(chat)
        rows = [r for r in chat.history(20) if r.get("role") == "assistant"]
        return rows[-1].get("text") or rows[-1].get("error") or ""

    def test_two_chats_run_on_two_accounts_at_once_and_each_keeps_its_own(self):
        work = self.login()

        async def go():
            hub = self.hub()
            one = hub.open_chat(*hub._prepare_chat()[:2])
            two = hub.open_chat(*hub._prepare_chat(account=work)[:2])
            self.assertEqual((one.summary()["account"]["label"], two.summary()["account"]["label"]), ("me@example.com", "work@example.com"))
            a, b = await asyncio.gather(self.said(one, "hi"), self.said(two, "hi"))
            self.assertEqual((a, b), ("main: hi", f"{work}: hi"))
            # The default moving takes new chats with it, not these two.
            accounts.set_default("claude", work)
            three = hub.open_chat(*hub._prepare_chat()[:2])
            self.assertEqual((one.cfg.brain.account, two.cfg.brain.account, three.cfg.brain.account), ("main", work, work))
            # Switching a chat: the next turn is the other account's, with the conversation handed along.
            self.assertTrue(await one.switch_account(work))
            self.assertEqual(await self.said(one, "again"), f"{work}: again")
            self.assertIn("main: hi", one.brain.transcripts[0])
            self.assertEqual([r["text"] for r in one.history(20) if r.get("role") == "note"], ["Now on work@example.com (Pro)"])
            for c in (one, two, three):
                hub.close_chat(c)

        self.run_async(go())

    def test_a_message_sent_during_a_switch_waits_for_it_and_runs_on_the_new_account(self):
        work = self.login()

        async def go():
            hub = self.hub()
            chat = hub.open_chat(*hub._prepare_chat()[:2])
            await self.said(chat, "hi")
            import threading

            slow, started, go_on = chat.brain.switch_account, threading.Event(), threading.Event()

            def switch(account, transcript=None):
                started.set()
                go_on.wait(30)  # the switch is held open until the other app's message has landed inside it
                slow(account, transcript)

            chat.brain.switch_account = switch
            switching = asyncio.ensure_future(chat.switch_account(work))
            while not started.is_set():
                await asyncio.sleep(0.01)
            self.assertTrue(chat.busy)
            chat.queue("sent meanwhile", False, False)
            go_on.set()
            self.assertTrue(await switching)
            await self.idle(chat)
            replies = [r["text"] for r in chat.history(20) if r.get("role") == "assistant"]
            self.assertEqual(replies, ["main: hi", f"{work}: sent meanwhile"])  # never the old account, and not left queued
            hub.close_chat(chat)

        self.run_async(go())

    def test_a_restart_brings_a_chat_back_on_its_account(self):
        work = self.login()

        async def first():
            hub = self.hub()
            chat = hub.open_chat(*hub._prepare_chat()[:2])
            await self.said(chat, "hi")
            await chat.switch_account(work)
            chat.journal.release()
            hub.chats.clear()
            return chat.id

        cid = self.run_async(first())

        async def second():
            hub = self.hub()
            hub.restore_chats()
            chat = hub.chats[cid]
            self.assertEqual((chat.cfg.brain.account, chat.brain.switched, chat.summary()["account"]["label"]), (work, True, "work@example.com"))
            hub.close_chat(chat)

        self.run_async(second())

    def test_an_account_out_of_usage_asks_before_moving_and_never_moves_unasked(self):
        work, key = self.login(), self.key()
        _Brain.out = {"main"}

        async def answer(chat, pick):
            end = time.monotonic() + 60
            while time.monotonic() < end:
                await asyncio.sleep(0.01)
                if chat._question is not None:
                    q = chat._questions[0]
                    self.assertRegex(q["question"], r"^me@example.com is out of usage\. There is more at 4 PM( tomorrow)?\. How should this chat carry on\?$")
                    self.assertEqual([o["label"] for o in q["options"]], [q["options"][0]["label"], "work@example.com", "API key ····4f2a", "Leave it"])
                    self.assertTrue(q["options"][0]["label"].startswith("Carry on here at 4 PM"))
                    self.assertIn("billed by the token", q["options"][2]["description"])
                    chat.answer({q["question"]: pick})
                    return
            self.fail("nothing was asked")

        async def go():
            hub = self.hub()
            stay = hub.open_chat(*hub._prepare_chat()[:2])
            reply, _ = await asyncio.gather(self.said(stay, "hi"), answer(stay, "Leave it"))
            self.assertIn("hit your limit", reply)
            self.assertEqual(stay.cfg.brain.account, "main")
            move = hub.open_chat(*hub._prepare_chat()[:2])
            reply, _ = await asyncio.gather(self.said(move, "hi"), answer(move, "work@example.com"))
            self.assertEqual((reply, move.cfg.brain.account), (f"{work}: hi", work))
            for c in (stay, move):
                hub.close_chat(c)

        self.run_async(go())

    def test_the_apps_list_add_and_remove_accounts_over_http(self):
        from fastapi.testclient import TestClient

        work = self.login()

        async def chat_on(hub, account):
            return hub.open_chat(*hub._prepare_chat(account=account)[:2])

        hub = self.hub()
        client, auth = TestClient(server.create_app(hub)), {"Authorization": "Bearer tok"}
        self.assertEqual(client.get("/accounts").status_code, 401)
        with patch.object(accounts, "check_claude_key"):
            added = client.post("/accounts/key", json={"key": "sk-ant-api03-zzzz9k1x"}, headers=auth)
        self.assertEqual((added.status_code, added.json()["account"]["label"]), (200, "API key ····9k1x"))
        bad = client.post("/accounts/key", json={"key": "nonsense"}, headers=auth)
        self.assertEqual((bad.status_code, bad.json()["detail"]), (400, "Vision can't tell whose key that is."))
        listed = client.get("/accounts", headers=auth).json()
        claude = next(p for p in listed["providers"] if p["provider"] == "claude")
        self.assertEqual([(a["label"], a["plan"], a["default"]) for a in claude["accounts"]],
                         [("me@example.com", "Max", True), ("work@example.com", "Pro", False), ("API key ····9k1x", "Pay per use", False)])
        self.assertEqual(claude["can_add"], {"login": True, "key": True})
        self.assertNotIn("sk-ant", json.dumps(listed))
        key = claude["accounts"][2]["id"]
        made = client.post("/accounts/default", json={"provider": "claude", "account": key}, headers=auth).json()
        self.assertEqual([a["default"] for a in made["providers"][0]["accounts"]], [False, False, True])
        # The model menu names each tab's login, and what there is to pick from.
        with patch("vision.clis.follow_claude", lambda **kw: None):
            tabs = client.get("/models", headers=auth).json()["tabs"]
        tab = next(t for t in tabs if t["provider"] == "claude")
        self.assertEqual((tab["account"]["label"], len(tab["accounts"])), ("API key ····9k1x", 3))
        gone = client.post("/accounts/remove", json={"provider": "claude", "account": key}, headers=auth)
        self.assertEqual(gone.status_code, 200, gone.text)
        self.assertEqual([a["label"] for a in gone.json()["providers"][0]["accounts"]], ["me@example.com", "work@example.com"])
        self.assertEqual(accounts.default_id("claude"), "main")
        self.assertEqual(client.post("/accounts/remove", json={"provider": "claude", "account": "main"}, headers=auth).status_code, 404)
        self.assertEqual(client.post("/accounts/login", json={"provider": "grok"}, headers=auth).status_code, 400)
        # A reset is spent on the account the app names, not on whichever chat was last active.
        with patch("vision.usage.use_banked", return_value={"ok": True, "outcome": "reset", "message": ""}) as spend, \
                patch("vision.usage.usage_fresh", return_value={"provider": "claude"}) as fresh:
            client.post("/usage/reset", json={"provider": "claude", "id": "g1", "account": "w1"}, headers=auth)
        self.assertEqual(spend.call_args.args, ("claude", "g1", "w1"))
        self.assertEqual(fresh.call_args.args[2:], ("claude", "w1"))


if __name__ == "__main__":
    unittest.main()
