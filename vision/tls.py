"""An encrypted way in on the home network.

`vision serve` answers plain http on the Wi-Fi: there is no name to get a certificate for, and a phone on the same
network has no other way to it without Tailscale. Over that, everything crosses in the clear, the pairing key first.
So it also answers HTTPS on a second port, with a certificate it made for itself. Nobody vouches for that certificate,
and nothing needs to: an app learns its fingerprint from the computer itself, signed with the pairing key (POST /prove),
and from then on talks only to what presents exactly that certificate. The key is never sent over plain http, and
nothing said afterwards can be read or changed on the way.

The certificate and its key live beside the config (tls_cert.pem, tls_key.pem, private). They are made once and kept:
the fingerprint is the computer's for good. Deleting them makes new ones, which the apps pick up by asking again.
Needs the `cryptography` package (the `serve` extra brings it); without it there is no second port and the apps are
told so, signed, so that "no HTTPS here" can't be said by anyone else.
"""
from __future__ import annotations

import hashlib
import hmac
import socket
from pathlib import Path

from vision.config import CONFIG_DIR, write_private

CERT = CONFIG_DIR / "tls_cert.pem"
KEY = CONFIG_DIR / "tls_key.pem"
YEARS = 20  # nothing checks its dates but its fingerprint; long, so that it is made once


def fingerprint(cert: Path | None = None) -> str:
    """SHA-256 of the certificate as it is presented (DER), in hex: what the apps pin. "" when there is none."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding

    try:
        loaded = x509.load_pem_x509_certificate((cert or CERT).read_bytes())
    except (OSError, ValueError):
        return ""
    return hashlib.sha256(loaded.public_bytes(Encoding.DER)).hexdigest()


def ensure(cert: Path | None = None, key: Path | None = None, name: str = "") -> str:
    """Make the certificate and its key if they aren't there (or don't belong together); returns the fingerprint.
    "" when it can't be done (no `cryptography`, a folder that can't be written)."""
    cert, key = cert or CERT, key or KEY
    try:
        import datetime

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    except ImportError:
        return ""
    try:
        have = x509.load_pem_x509_certificate(cert.read_bytes())
        mine = serialization.load_pem_private_key(key.read_bytes(), password=None)
        spki = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        if have.public_key().public_bytes(*spki) == mine.public_key().public_bytes(*spki):
            return fingerprint(cert)
    except (OSError, ValueError, TypeError):
        pass
    try:
        made = ec.generate_private_key(ec.SECP256R1())
        who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, (f"Vision on {name}" if name else "Vision")[:64])])
        now = datetime.datetime.now(datetime.timezone.utc)
        built = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(made.public_key())
                 .serial_number(x509.random_serial_number())
                 .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=365 * YEARS))
                 .add_extension(x509.SubjectAlternativeName([x509.DNSName("vision.local")]), critical=False)
                 .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                 .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                 .sign(made, hashes.SHA256()))
        write_private(key, made.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()).decode())
        write_private(cert, built.public_bytes(serialization.Encoding.PEM).decode())
    except (OSError, ValueError) :
        return ""
    return fingerprint(cert)


def listen(host: str, port: int) -> socket.socket | None:
    """The second port, bound now, so that one already taken is found out here and not by the server as it starts
    (which would end it). None when it can't be had."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: never share the port with whatever else wants it
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.set_inheritable(False)
        return sock
    except OSError:
        sock.close()
        return None


def signed(token: str, nonce: str, tls: dict | None) -> str:
    """What POST /prove says of HTTPS here, signed with the pairing key so that only this computer can say it, none
    included: HMAC-SHA256 of "vision tls\\n" + nonce + "\\n" + port + "\\n" + fingerprint (0 and "" when there is none)."""
    port, pin = (int(tls["port"]), str(tls["pin"])) if tls else (0, "")
    return hmac.new(token.encode(), f"vision tls\n{nonce}\n{port}\n{pin}".encode(), hashlib.sha256).hexdigest()
