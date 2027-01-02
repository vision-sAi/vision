import hashlib
import hmac
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import agentlog, scrub, server
from vision.turnjournal import ChatJournal

KEY = "sk-ant-api03-" + "aB3_-" * 18 + "kgAA"  # the shape of one, and nobody's


class ScrubTests(unittest.TestCase):
    def test_a_key_is_taken_out_and_its_end_says_which(self):
        self.assertEqual(scrub.scrub(f'"key": "{KEY}",'), '"key": "[key removed ····kgAA]",')

    def test_other_providers_keys_and_private_keys_go_too(self):
        for key in ("sk-or-v1-" + "a1" * 32, "sk-proj-" + "Zz9" * 16, "gsk_" + "a1B2" * 12, "xai-" + "q7" * 24,
                    "ghp_" + "a1B2c3" * 6, "github_pat_" + "a1_B2" * 12, "AKIAIOSFODNN7EXAMPLE", "AIza" + "a-_1B" * 7):
            self.assertNotIn(key, scrub.scrub(f"export X={key} && run"), key)
        pem = "-----BEGIN EC PRIVATE KEY-----\nMHcCAQEEIAbc\nDEF=\n-----END EC PRIVATE KEY-----"
        self.assertEqual(scrub.scrub(f"cat key.p8\n{pem}\ndone"), "cat key.p8\n[private key removed]\ndone")
        self.assertEqual(json.loads(scrub.scrub(json.dumps({"out": pem})))["out"], "[private key removed]")  # as a journal holds it

    def test_what_only_looks_long_is_left_alone(self):
        for text in ("commit 2cc5140a9efa9e03f7dc1fc24433b79ddabe129a34f0e1d2", "risk-assessment-of-the-whole-long-hyphenated-thing-here",
                     "task-0123456789abcdef0123456789abcdef0123", "sk-short", "a4f1" * 16, "see https://example.com/a/b?c=d"):
            self.assertEqual(scrub.scrub(text), text)

    def test_this_computers_pairing_key_goes(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "remote_token"
            file.write_text("Zq3vX8_pairing-key-of-this-pc_0011\n", encoding="utf-8")
            with patch.object(scrub, "TOKEN_FILE", file), patch.object(scrub, "_pairing", None):
                self.assertEqual(scrub.scrub("Authorization: Bearer Zq3vX8_pairing-key-of-this-pc_0011"), "Authorization: Bearer [pairing key removed]")

    def test_a_journal_and_the_tool_rows_keep_no_key(self):
        with TemporaryDirectory() as tmp:
            journal = ChatJournal("leak", Path(tmp))
            journal.append("start", text=f"my key is {KEY}, use it")
            journal.append("tool", frame={"id": "t1", "output": json.dumps({"accounts": [{"key": KEY}]})})
            self.assertNotIn(KEY, journal.path.read_text(encoding="utf-8"))
            rows = journal.read()  # still records a chat is recovered from
            self.assertEqual(rows[0]["text"], "my key is [key removed ····kgAA], use it")
            self.assertEqual(json.loads(rows[1]["frame"]["output"])["accounts"][0]["key"], "[key removed ····kgAA]")
            with patch.object(agentlog, "AGENTS_DIR", Path(tmp)):
                reply = f"Here it is: {KEY}"
                agentlog.record("claude", "s1", "show accounts.json", reply, [], [{"id": "t1", "name": "Bash", "output": f'"key": "{KEY}"'}])
                self.assertNotIn(KEY, (Path(tmp) / "claude-s1.jsonl").read_text(encoding="utf-8"))
                found = agentlog.attach([{"role": "user", "text": "show accounts.json"}, {"role": "assistant", "text": reply}], "claude", "s1")
                self.assertEqual(found[1]["tools"][0]["name"], "Bash")  # the reply is still found by its start


class ProveTests(unittest.TestCase):
    def _client(self):
        from fastapi.testclient import TestClient

        hub = SimpleNamespace(authorized=lambda token: token == "tok", token="tok", log=lambda _: None, clients=set(), phones=set(), cfg=None)
        return TestClient(server.create_app(hub))

    def test_it_signs_a_nonce_with_the_pairing_key_and_asks_for_no_key(self):
        client, nonce = self._client(), "bm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ=="
        said = client.post("/prove", json={"nonce": nonce})
        self.assertEqual(said.status_code, 200)
        self.assertEqual(said.json()["proof"], hmac.new(b"tok", b"vision prove\n" + nonce.encode(), hashlib.sha256).hexdigest())
        self.assertNotIn("tls", said.json())  # no HTTPS port here, and that is signed too
        self.assertEqual(said.json()["tls_proof"], hmac.new(b"tok", f"vision tls\n{nonce}\n0\n".encode(), hashlib.sha256).hexdigest())
        self.assertNotEqual(said.json()["proof"], client.post("/prove", json={"nonce": nonce + "x"}).json()["proof"])
        self.assertNotIn("tok", said.text)
        # The same figure the Android app's ProvenTest works out: both ends sign alike.
        self.assertEqual(said.json()["proof"], "2f280f1e1e691b0575f2b0c72a0fa0667c853ea16c0144e2b36e1166575781db")

    def test_a_bad_nonce_is_refused(self):
        client = self._client()
        for nonce in ("", "short", "x" * 129, 12345678901234567890, None, "ünïcödé-nonce-that-is-long"):
            self.assertEqual(client.post("/prove", json={"nonce": nonce}).status_code, 400, nonce)


if __name__ == "__main__":
    unittest.main()
