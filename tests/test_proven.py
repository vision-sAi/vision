"""Where Vision itself sends another computer's key (proven.py): the website's gateway and Conductor's links."""
import hashlib
import hmac
import http.server
import json
import ssl
import threading
import unittest
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import _nopush  # noqa: F401  (keeps the suite off the real phones)

from vision import proven, tls

WIFI = "http://192.168.1.20:8765/health?x=1"
PIN = "ab" * 32


def computer(holds: str, port: int = 8764, says: int | None = None, word: bool = True):
    """What a computer holding `holds` answers to POST /prove, its HTTPS on `port` (0: none); `says`: the port as it
    arrives, when that was changed on the way; `word` False: no signature for it."""
    def ask(url, body, timeout):
        assert url == "http://192.168.1.20:8765/prove" and set(body) == {"nonce", "key"} and len(body["key"]) == 16
        sign = lambda text: hmac.new(holds.encode(), text.encode(), hashlib.sha256).hexdigest()  # noqa: E731
        said = {"proof": sign(f"vision prove\n{body['nonce']}")}
        shown = port if says is None else says
        if shown:
            said["tls"] = {"port": shown, "pin": PIN}
        if word:
            said["tls_proof"] = sign(f"vision tls\n{body['nonce']}\n{port}\n{PIN if port else ''}")
        return 200, json.dumps(said)
    return ask


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.once = Path(self.tmp.name) / "proved.json"
        for name, new in (("_good", {}), ("_contexts", {}), ("context", lambda pin, host, port, timeout=6: ("context", pin, host, port))):
            patched = patch.object(proven, name, new)
            patched.start()
            self.addCleanup(patched.stop)

    def route(self, key, ask, url=WIFI, now=1000.0):
        return proven.route(url, key, ask=ask, once=self.once, now=now)

    def test_https_and_this_computer_need_no_proof(self):
        never = lambda *a: self.fail("not asked")  # noqa: E731
        for url in ("https://pc.tail.ts.net/ws", "wss://pc.tail.ts.net/ws", "http://127.0.0.1:8765/health", "http://localhost:8765/x", "http://[::1]:8765/x"):
            self.assertEqual(self.route("k", never, url), proven.Route(url))

    def test_a_proven_computer_is_used_over_its_own_https(self):
        asked = []
        ask = lambda *a: asked.append(1) or computer("k1")(*a)  # noqa: E731
        went = self.route("k1", ask)
        self.assertEqual(went.url, "https://192.168.1.20:8764/health?x=1")
        self.assertEqual(went.verify, ("context", PIN, "192.168.1.20", 8764))
        self.assertEqual(self.route("k1", ask, now=1060.0).url, went.url)          # still good: not asked again
        self.assertEqual(self.route("k1", ask, url="ws://192.168.1.20:8765/link", now=1061.0).url, "wss://192.168.1.20:8764/link")
        self.route("k1", ask, now=1200.0)                                            # asked again once it has run out
        self.assertEqual(len(asked), 2)

    def test_one_without_https_keeps_its_address(self):
        self.assertEqual(self.route("k2", computer("k2", port=0)), proven.Route(WIFI))

    def test_the_key_stays_here_when_what_answers_is_not_the_computer(self):
        self.assertIsNone(self.route("k3", computer("someone-elses")))
        self.assertIsNone(self.route("k3", lambda *a: (200, '{"ok": true}')))
        self.assertIsNone(self.route("k3", lambda *a: (500, "")))
        self.assertIsNone(self.route("k3", computer("k3", port=8764, says=9999)))   # another port than it signed
        self.assertIsNone(self.route("k3", computer("k3", port=8764, says=0)))      # "no HTTPS" it didn't say
        self.assertIsNone(self.route("k3", computer("k3", word=False)))             # an HTTPS port with no word for it
        with self.assertRaises(ConnectionRefusedError):                             # nothing there: said as that
            self.route("k3", lambda *a: (_ for _ in ()).throw(ConnectionRefusedError()))
        self.assertIsNone(self.route("", computer("")))                             # no key, nothing to prove

    def test_a_certificate_that_is_somebody_elses_is_no_route(self):
        with patch.object(proven, "context", lambda *a, **k: None):
            self.assertIsNone(self.route("k4", computer("k4")))

    def test_an_older_vision_is_trusted_only_until_it_has_proved_itself(self):
        old = lambda *a: (404, "")  # noqa: E731
        self.assertEqual(self.route("k5", old), proven.Route(WIFI))
        self.assertEqual(self.route("k5", lambda *a: self.fail("not asked with every request"), now=1001.0), proven.Route(WIFI))
        self.assertTrue(self.route("k5", computer("k5"), now=2000.0).url.startswith("https://"))
        self.assertIsNone(self.route("k5", old, now=3000.0))
        self.assertEqual(json.loads(self.once.read_text()), [proven.tag("k5")])     # only a tag of the key is kept


class PinnedCertificateTests(unittest.TestCase):
    """A real handshake: the context takes the computer's own certificate and nobody else's."""

    def serve(self, cert: Path, key: Path):
        class Hello(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hello)
        made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        made.load_cert_chain(str(cert), str(key))
        server.socket = made.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_the_fingerprint_decides(self):
        with TemporaryDirectory() as tmp, patch.object(proven, "_contexts", {}):
            mine, other = (Path(tmp) / "c.pem", Path(tmp) / "k.pem"), (Path(tmp) / "c2.pem", Path(tmp) / "k2.pem")
            pin, elses = tls.ensure(*mine, "Mine"), tls.ensure(*other, "Someone else")
            port, theirs = self.serve(*mine), self.serve(*other)
            trusts = proven.context(pin, "127.0.0.1", port)
            with urllib.request.urlopen(f"https://127.0.0.1:{port}/", context=trusts, timeout=5) as resp:
                self.assertEqual(resp.read(), b"ok")
            with self.assertRaises(OSError):  # the same context, a port that presents another certificate
                urllib.request.urlopen(f"https://127.0.0.1:{theirs}/", context=trusts, timeout=5)
            with patch.object(proven, "_contexts", {}):
                self.assertIsNone(proven.context(pin, "127.0.0.1", theirs))  # asked there: not the fingerprint it signed
                self.assertIsNotNone(proven.context(elses, "127.0.0.1", theirs))


if __name__ == "__main__":
    unittest.main()
