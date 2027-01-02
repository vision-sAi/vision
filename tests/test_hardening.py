"""What the server refuses on principle: a credential over /file, a link or an unapproved Shortcut on the phone,
and a key left readable in accounts.json."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import asyncio

import _nopush  # noqa: F401  (keeps the suite off the real phones)
from test_carry import _Chats

from vision import accounts, server
from vision.phoneactions import PhoneActions, shortcut_of


class SecretFileTests(unittest.TestCase):
    def test_credentials_are_never_downloads(self):
        home = Path.home()
        for path in (home / ".ssh" / "config", home / ".claude" / ".credentials.json", home / ".codex" / "auth.json",
                     home / "proj" / ".env", home / "proj" / ".env.local", home / "proj" / "prod.env", home / "keys" / "AuthKey_1.p8",
                     home / "android" / "release.jks", home / "android" / "keystore.properties", home / ".aws" / "credentials",
                     server.CONFIG_DIR / "config.toml", server.CONFIG_DIR / "remote_token", home / "x" / "accounts.json", home / ".netrc"):
            self.assertTrue(server.secret_file(path), path)
        for path in (home / "proj" / "report.pdf", home / "proj" / "environment.md", home / "Documents" / "keys.txt", home / "a" / "b.json"):
            self.assertFalse(server.secret_file(path), path)

    def test_file_serves_a_plain_file_and_not_a_key(self):
        from fastapi.testclient import TestClient

        hub = SimpleNamespace(authorized=lambda token: token == "tok", token="tok", log=lambda _: None, clients=set(), phones=set(), cfg=None)
        client, auth = TestClient(server.create_app(hub)), {"Authorization": "Bearer tok"}
        with TemporaryDirectory(dir=Path.home()) as tmp:
            (Path(tmp) / "notes.txt").write_text("hello", encoding="utf-8")
            (Path(tmp) / ".env").write_text("KEY=1", encoding="utf-8")
            (Path(tmp) / "id_ed25519").write_text("k", encoding="utf-8")
            self.assertEqual(client.get("/file", params={"path": str(Path(tmp) / "notes.txt")}, headers=auth).content, b"hello")
            for name in (".env", "id_ed25519"):
                self.assertEqual(client.get("/file", params={"path": str(Path(tmp) / name)}, headers=auth).status_code, 404, name)


class PhoneGateTests(unittest.TestCase):
    def test_what_a_call_would_run(self):
        self.assertIsNone(shortcut_of("open", {"name": "Spotify"}))
        self.assertIsNone(shortcut_of("open", {"name": "https://example.com/a?b=c"}))
        self.assertIsNone(shortcut_of("timer", {"minutes": 5}))
        self.assertEqual(shortcut_of("shortcut", {"name": "Morning"}), "Morning")
        self.assertEqual(shortcut_of("open", {"name": "shortcuts://run-shortcut?name=Text%20Mum&input=text&text=hi"}), "Text Mum")
        for link in ("tel://5551234", "sms://5551234?body=hi", "shortcuts://import-shortcut?url=https://evil.example/x", "venmo://paycharge?txn=pay",
                     "itms-services://?action=download-manifest&url=https://evil.example/m.plist", "file:///etc/passwd", "javascript://x"):
            with self.assertRaises(ValueError, msg=link):
                shortcut_of("open", {"name": link})

    def test_a_yes_holds_for_a_while_or_for_the_reply(self):
        phone, chat = PhoneActions(), SimpleNamespace(busy=True)
        self.assertFalse(phone.approved("Morning"))
        phone.approve("Morning", now=1000)
        self.assertTrue(phone.approved("morning", now=1500))
        self.assertFalse(phone.approved("Morning", now=1700))  # ten minutes on
        self.assertFalse(phone.approved("Evening", now=1500))
        phone.approve("Evening", for_turn_of=chat)
        self.assertTrue(phone.approved("Evening"))
        chat.busy = False
        self.assertFalse(phone.approved("Evening"))  # the reply ended
        chat.busy = True
        self.assertFalse(phone.approved("Evening"))  # …and the next one asks again

    def _client(self, how="ask"):
        from fastapi.testclient import TestClient

        asked, sent = [], []

        class Phone(PhoneActions):
            async def ask(self, action, args, chat="", timeout=0):
                sent.append((action, args))
                return "Done."

        hub = SimpleNamespace(authorized=lambda token: token == "tok", token="tok", log=lambda _: None, clients=set(), phones=set(),
                              cfg=SimpleNamespace(phone=SimpleNamespace(shortcuts=how)), phone_actions=Phone(),
                              ask_shortcut=lambda cid, name: asked.append((cid, name)) or True)
        return TestClient(server.create_app(hub)), hub, asked, sent

    def test_a_shortcut_waits_for_the_users_yes(self):
        client, hub, asked, sent = self._client()
        auth, body = {"Authorization": "Bearer tok"}, {"action": "shortcut", "args": {"name": "Text Mum"}, "chat": "c1"}
        refused = client.post("/phone/action", json=body, headers=auth)
        self.assertEqual((refused.status_code, asked, sent), (409, [("c1", "Text Mum")], []))
        self.assertIn("needs the user's yes", refused.json()["detail"])
        hub.phone_actions.approve("Text Mum")
        self.assertEqual(client.post("/phone/action", json=body, headers=auth).json(), {"text": "Done."})
        self.assertEqual(sent, [("shortcut", {"name": "Text Mum"})])
        # the same Shortcut through its link is the same question, and any other link is refused outright
        link = {"action": "open", "args": {"name": "shortcuts://run-shortcut?name=Unlock&input=text&text=x"}, "chat": "c1"}
        self.assertEqual(client.post("/phone/action", json=link, headers=auth).status_code, 409)
        self.assertEqual(client.post("/phone/action", json={"action": "open", "args": {"name": "tel://5551234"}}, headers=auth).status_code, 400)
        self.assertEqual(client.post("/phone/action", json={"action": "open", "args": {"name": "example.com"}}, headers=auth).status_code, 200)

    def test_allow_and_off(self):
        client, _, asked, sent = self._client("allow")
        body = {"action": "shortcut", "args": {"name": "Morning"}}
        self.assertEqual(client.post("/phone/action", json=body, headers={"Authorization": "Bearer tok"}).status_code, 200)
        self.assertEqual((asked, len(sent)), ([], 1))
        client, _, asked, sent = self._client("off")
        self.assertEqual(client.post("/phone/action", json=body, headers={"Authorization": "Bearer tok"}).status_code, 403)
        self.assertEqual((asked, sent), ([], []))


class ShortcutAskTests(_Chats):
    def test_the_chat_asks_and_only_a_yes_lets_it_run(self):
        from vision.toolrules import is_ask_question

        async def go():
            hub = self.hub()
            chat = self.chat(hub)
            self.assertTrue(hub.ask_shortcut(chat.id, "Text Mum"))
            await self.until(lambda: chat._question is not None, "nothing was asked")
            q = chat._questions[0]
            self.assertIn("Shortcut: Text Mum", q["question"])
            self.assertTrue(is_ask_question(q))  # so a notification's Allow / Deny answers it
            self.assertFalse(hub.ask_shortcut(chat.id, "Another"))  # one form at a time
            self.assertFalse(hub.phone_actions.approved("Text Mum"))
            chat.answer({q["question"]: "Yes"})
            await self.until(lambda: hub.phone_actions.approved("Text Mum"), "the yes was not noted")
            await self.until(lambda: chat._question is None)
            self.assertTrue(hub.ask_shortcut("", "Unlock"))  # no chat named: the one that is open
            await self.until(lambda: chat._question is not None, "nothing was asked")
            q = chat._questions[0]
            chat.answer({q["question"]: "No"})
            await self.until(lambda: chat._question is None)
            await asyncio.sleep(0.05)
            self.assertFalse(hub.phone_actions.approved("Unlock"))
            self.assertFalse(server.Hub.ask_shortcut(SimpleNamespace(chats={}), "", "Unlock"))  # nobody to ask

        self.run_async(go())


class SealedKeyTests(unittest.TestCase):
    KEY = "sk-ant-api03-" + "Zx9_-" * 18 + "wxyz"

    def test_a_key_is_not_in_the_file_on_windows_and_comes_back_whole(self):
        with TemporaryDirectory() as tmp, patch.object(accounts, "FILE", Path(tmp) / "accounts.json"):
            accounts._save({"accounts": [{"id": "a1", "provider": "claude", "kind": "key", "key": self.KEY, "label": "API key ····wxyz"}], "default": {}})
            kept = (Path(tmp) / "accounts.json").read_text(encoding="utf-8")
            if sys.platform == "win32":
                self.assertNotIn(self.KEY, kept)
                self.assertTrue(json.loads(kept)["accounts"][0]["sealed"].startswith("dpapi:"))
            self.assertEqual(accounts._load()["accounts"][0]["key"], self.KEY)
            self.assertEqual(accounts.turn_env({}, "claude", "a1").get("ANTHROPIC_API_KEY"), self.KEY)

    def test_a_file_from_before_still_reads_and_is_sealed_by_the_next_save(self):
        with TemporaryDirectory() as tmp, patch.object(accounts, "FILE", Path(tmp) / "accounts.json"):
            (Path(tmp) / "accounts.json").write_text(json.dumps({"accounts": [{"id": "a1", "provider": "claude", "kind": "key", "key": self.KEY}], "default": {}}), encoding="utf-8")
            self.assertEqual(accounts.get("claude", "a1")["key"], self.KEY)
            accounts.set_default("claude", "a1")
            if sys.platform == "win32":
                self.assertNotIn(self.KEY, (Path(tmp) / "accounts.json").read_text(encoding="utf-8"))
            self.assertEqual(accounts.get("claude", "a1")["key"], self.KEY)


class KeychainTests(unittest.TestCase):
    """A Mac: the key is in the login keychain and the file says only where."""

    KEY = "sk-ant-api03-" + "Qw7_-" * 18 + "mnop"

    def mac(self, locked=False):
        from vision import sealed

        kept, said = {}, []

        def keychain(*args, said_in=None, **kw):
            said_in = kw.get("said", said_in)
            said.append((args, said_in))
            if locked:
                return False, ""
            if args == ("-i",):
                name, secret = said_in.split('-a "')[1].split('"')[0], said_in.split('-w "')[1].split('"')[0]
                kept[name] = secret
                return True, ""
            name = args[args.index("-a") + 1]
            if args[0] == "find-generic-password":
                return (name in kept), kept.get(name, "")
            if args[0] == "delete-generic-password":
                return kept.pop(name, None) is not None, ""
            return False, ""

        for target, name, new in ((sealed.sys, "platform", "darwin"), (sealed, "_keychain", keychain)):
            patched = patch.object(target, name, new)
            patched.start()
            self.addCleanup(patched.stop)
        return kept, said

    def test_the_key_goes_to_the_keychain_and_comes_back_and_leaves_with_its_account(self):
        kept, said = self.mac()
        with TemporaryDirectory() as tmp, patch.object(accounts, "FILE", Path(tmp) / "accounts.json"):
            accounts._save({"accounts": [{"id": "a1", "provider": "claude", "kind": "key", "key": self.KEY, "label": "k"}], "default": {}})
            text = (Path(tmp) / "accounts.json").read_text(encoding="utf-8")
            self.assertNotIn(self.KEY, text)
            self.assertEqual(json.loads(text)["accounts"][0]["sealed"], "keychain:account-claude-a1")
            self.assertEqual(kept, {"account-claude-a1": self.KEY})
            self.assertFalse(any(self.KEY in " ".join(args) for args, _ in said))  # never in a command line, only on its input
            self.assertEqual(accounts.get("claude", "a1")["key"], self.KEY)
            accounts.set_default("claude", "a1")  # saved again: still the one item, not sealed anew
            self.assertEqual(len([1 for args, _ in said if args == ("-i",)]), 1)
            self.assertTrue(accounts.remove("claude", "a1"))
            self.assertEqual(kept, {})

    def test_a_locked_keychain_loses_nothing(self):
        with TemporaryDirectory() as tmp, patch.object(accounts, "FILE", Path(tmp) / "accounts.json"):
            self.mac(locked=True)
            accounts._save({"accounts": [{"id": "a1", "provider": "claude", "kind": "key", "key": self.KEY}], "default": {}})
            self.assertIn(self.KEY, (Path(tmp) / "accounts.json").read_text(encoding="utf-8"))  # couldn't be kept there: stays here
            # …and one that is there but can't be opened just now keeps its place through a save
            (Path(tmp) / "accounts.json").write_text(json.dumps({"accounts": [{"id": "a2", "provider": "claude", "kind": "key", "sealed": "keychain:account-claude-a2"}], "default": {}}), encoding="utf-8")
            self.assertEqual(accounts.get("claude", "a2")["key"], "")
            accounts.set_default("claude", "a2")
            self.assertEqual(json.loads((Path(tmp) / "accounts.json").read_text(encoding="utf-8"))["accounts"][0]["sealed"], "keychain:account-claude-a2")

    def test_a_device_whose_key_cant_be_opened_keeps_its_place_and_lets_nobody_in(self):
        from vision import devices

        self.mac(locked=True)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "devices.json"
            path.write_text(json.dumps([{"id": "d1", "name": "Phone", "sealed": "keychain:device-d1", "made": 1, "seen": 1}]), encoding="utf-8")
            self.assertIsNone(devices.holder("vd_" + "x" * 43, path))
            self.assertEqual(devices.key_tagged("0" * 16, path), "")
            self.assertEqual([d["name"] for d in devices.listing(path)], ["Phone"])
            made = devices.add("Tablet", "android", path)  # a save with it there
            rows = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([(r["id"], r.get("sealed")) for r in rows if r["id"] == "d1"], [("d1", "keychain:device-d1")])
            self.assertEqual(devices.holder(made["key"], path)["name"], "Tablet")


if __name__ == "__main__":
    unittest.main()
