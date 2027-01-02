"""A key per device (devices.py), and the HTTPS the apps are sent to on the home network (tls.py)."""
import hashlib
import hmac
import ssl
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import devices, scrub, server, tls


class DeviceStoreTests(unittest.TestCase):
    def test_a_device_gets_a_key_that_is_found_again_and_taken_away(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "devices.json"
            phone, tablet = devices.add("  Dom's   iPhone ", "iphone", path), devices.add("", "android", path)
            self.assertTrue(phone["key"].startswith("vd_") and len(phone["key"]) > 40 and phone["key"] != tablet["key"])
            self.assertEqual((phone["name"], tablet["name"]), ("Dom's iPhone", "A device"))
            self.assertNotIn(phone["key"], path.read_text(encoding="utf-8")) if __import__("sys").platform == "win32" else None
            self.assertEqual(devices.holder(phone["key"], path)["id"], phone["id"])
            self.assertIsNone(devices.holder(phone["key"][:-1] + "x", path))
            self.assertIsNone(devices.holder("vd_", path))
            self.assertIsNone(devices.holder(None, path))
            self.assertEqual(devices.key_tagged(devices.tag(tablet["key"]), path), tablet["key"])
            self.assertEqual(devices.key_tagged("0" * 16, path), "")
            self.assertEqual([("key" in d) for d in devices.listing(path)], [False, False])
            self.assertTrue(devices.remove("dom's", path))  # by the start of its name
            self.assertIsNone(devices.holder(phone["key"], path))
            self.assertEqual(devices.holder(tablet["key"], path)["id"], tablet["id"])
            self.assertFalse(devices.remove(phone["id"], path))

    def test_a_device_key_is_scrubbed_from_what_is_kept(self):
        key = devices.PREFIX + "aB3_-" * 9
        self.assertNotIn(key, scrub.scrub(f"Authorization: Bearer {key}"))


class DeviceRouteTests(unittest.TestCase):
    def test_an_app_trades_the_pairing_key_for_its_own_and_loses_it_when_revoked(self):
        from fastapi.testclient import TestClient

        with TemporaryDirectory() as tmp, patch.object(devices, "FILE", Path(tmp) / "devices.json"), patch.object(devices, "_kept", None):
            hub = server.Hub.__new__(server.Hub)
            hub.token, hub.clients, hub.phones, hub.cfg, hub.tls, hub.log = "pairing-key-of-the-computer", set(), set(), None, None, lambda _: None
            hub.hello, hub.status = (lambda: {"type": "hello", "chats": []}), (lambda: {})
            client = TestClient(server.create_app(hub))
            pairing = {"Authorization": "Bearer pairing-key-of-the-computer"}
            self.assertEqual(client.post("/devices", json={"name": "Phone"}).status_code, 401)
            made = client.post("/devices", json={"name": "Phone", "kind": "iphone"}, headers=pairing).json()
            own = {"Authorization": f"Bearer {made['key']}"}
            self.assertEqual(client.get("/health", headers=own).status_code, 200)
            listed = client.get("/devices", headers=own).json()["devices"]
            self.assertEqual([(d["name"], d["here"], "key" in d) for d in listed], [("Phone", True, False)])
            self.assertFalse(client.get("/devices", headers=pairing).json()["devices"][0]["here"])
            # /prove signs with the key the app says it holds, by its tag; an unknown tag gets the pairing key's
            nonce = "n" * 32
            said = client.post("/prove", json={"nonce": nonce, "key": devices.tag(made["key"])}).json()
            self.assertEqual(said["proof"], hmac.new(made["key"].encode(), b"vision prove\n" + nonce.encode(), hashlib.sha256).hexdigest())
            self.assertEqual(said["tls_proof"], tls.signed(made["key"], nonce, None))
            other = client.post("/prove", json={"nonce": nonce, "key": "f" * 16}).json()
            self.assertEqual(other["proof"], server.prove_answer(hub.token, nonce))
            # taken away: that key is nothing now, the pairing key still is
            self.assertEqual(client.delete(f"/devices/{made['id']}", headers=pairing).json(), {"ok": True})
            self.assertEqual(client.get("/health", headers=own).status_code, 401)
            self.assertEqual(client.get("/health", headers=pairing).status_code, 200)
            self.assertEqual(client.delete(f"/devices/{made['id']}", headers=pairing).status_code, 404)


class TlsTests(unittest.TestCase):
    def test_the_certificate_is_made_once_and_its_fingerprint_is_what_is_presented(self):
        with TemporaryDirectory() as tmp:
            cert, key = Path(tmp) / "c.pem", Path(tmp) / "k.pem"
            pin = tls.ensure(cert, key, "Test PC")
            self.assertEqual(len(pin), 64)
            self.assertEqual(tls.ensure(cert, key), pin)  # kept, not made again
            self.assertEqual(hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest(), pin)
            ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(str(cert), str(key))  # they belong together
            key.write_text("not a key", encoding="utf-8")
            self.assertNotEqual(tls.ensure(cert, key), pin)  # a pair that doesn't fit is made anew
            self.assertEqual(tls.fingerprint(Path(tmp) / "missing.pem"), "")

    def test_what_prove_says_of_https_is_signed_none_included(self):
        here = {"port": 8764, "pin": "ab" * 32}
        self.assertEqual(tls.signed("k", "nonce", here), hmac.new(b"k", b"vision tls\nnonce\n8764\n" + b"ab" * 32, hashlib.sha256).hexdigest())
        self.assertEqual(tls.signed("k", "nonce", None), hmac.new(b"k", b"vision tls\nnonce\n0\n", hashlib.sha256).hexdigest())
        self.assertNotEqual(tls.signed("k", "nonce", here), tls.signed("k", "nonce", {**here, "port": 8763}))
        # the figure the apps' own tests work out
        self.assertEqual(tls.signed("tok", "bm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ==", {"port": 8764, "pin": "ab" * 32}),
                         hmac.new(b"tok", b"vision tls\nbm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ==\n8764\n" + b"ab" * 32, hashlib.sha256).hexdigest())

    def test_no_second_port_where_nothing_on_the_network_reaches_the_first(self):
        hub, cfg = SimpleNamespace(tls=None), SimpleNamespace(remote=SimpleNamespace(tls_port=8764))
        self.assertIsNone(server.secure_listener(hub, cfg, {"host": "127.0.0.1", "port": 8765}))
        self.assertIsNone(server.secure_listener(hub, SimpleNamespace(remote=SimpleNamespace(tls_port=0)), {"host": "0.0.0.0", "port": 8765}))
        self.assertIsNone(hub.tls)


if __name__ == "__main__":
    unittest.main()
