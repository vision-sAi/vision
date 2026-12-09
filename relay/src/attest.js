// Apple's App Attest, checked the way Apple's "Validating apps that connect to your server" lays out:
// an attestation proves a key was made inside a genuine copy of the app (signed by this team, with
// this bundle id) on a real Apple device, and an assertion proves a later request was signed by that
// key. Nothing here is Cloudflare's: it is WebCrypto and bytes, so Node runs it in the tests.

export const APPLE_ROOT = `-----BEGIN CERTIFICATE-----
MIICITCCAaegAwIBAgIQC/O+DvHN0uD7jG5yH2IXmDAKBggqhkjOPQQDAzBSMSYw
JAYDVQQDDB1BcHBsZSBBcHAgQXR0ZXN0YXRpb24gUm9vdCBDQTETMBEGA1UECgwK
QXBwbGUgSW5jLjETMBEGA1UECAwKQ2FsaWZvcm5pYTAeFw0yMDAzMTgxODMyNTNa
Fw00NTAzMTUwMDAwMDBaMFIxJjAkBgNVBAMMHUFwcGxlIEFwcCBBdHRlc3RhdGlv
biBSb290IENBMRMwEQYDVQQKDApBcHBsZSBJbmMuMRMwEQYDVQQIDApDYWxpZm9y
bmlhMHYwEAYHKoZIzj0CAQYFK4EEACIDYgAERTHhmLW07ATaFQIEVwTtT4dyctdh
NbJhFs/Ii2FdCgAHGbpphY3+d8qjuDngIN3WVhQUBHAoMeQ/cLiP1sOUtgjqK9au
Yen1mMEvRq9Sk3Jm5X8U62H+xTD3FE9TgS41o0IwQDAPBgNVHRMBAf8EBTADAQH/
MB0GA1UdDgQWBBSskRBTM72+aEH/pwyp5frq5eWKoTAOBgNVHQ8BAf8EBAMCAQYw
CgYIKoZIzj0EAwMDaAAwZQIwQgFGnByvsiVbpTKwSga0kP0e8EeDS4+sQmTvb7vn
53O5+FRXgeLhpJ06ysC5PrOyAjEAp5U4xDgEgllF7En3VcE3iexZZtKeYnpqtijV
oyFraWVIyd/dganmrduC1bmTBGwD
-----END CERTIFICATE-----`;

// A development build attests under the first, TestFlight and the App Store under the second. Both
// are signed by the team, so both are this app.
const AAGUIDS = ["appattestdevelop", "appattest\0\0\0\0\0\0\0"];
const OID = {
  "2a8648ce3d040302": "SHA-256", // ecdsa-with-SHA256
  "2a8648ce3d040303": "SHA-384", // ecdsa-with-SHA384
  "2a8648ce3d030107": "P-256",
  "2b81040022": "P-384",
};
const OID_NONCE = "2a864886f763640802"; // 1.2.840.113635.100.8.2, where Apple puts the nonce
const OID_BASIC_CONSTRAINTS = "551d13";

export class AttestError extends Error {}

const fail = (why) => {
  throw new AttestError(why);
};

// -- bytes
export function b64(text) {
  // Standard or URL-safe, padded or not: the phone sends Apple's key id as Apple gives it.
  const clean = String(text).replace(/-/g, "+").replace(/_/g, "/").replace(/=+$/, "");
  let raw;
  try {
    raw = atob(clean);
  } catch {
    fail("not base64");
  }
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export function b64url(bytes) {
  let raw = "";
  for (const byte of bytes) raw += String.fromCharCode(byte);
  return btoa(raw).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
export const utf8 = (text) => new TextEncoder().encode(text);

export async function sha256(bytes) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
}

export function concat(...parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

export function same(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

// -- CBOR, as much of it as an attestation uses
export function cbor(bytes) {
  const [value, end] = cborAt(bytes, 0, 0);
  if (end !== bytes.length) fail("bytes after the CBOR value");
  return value;
}

function cborAt(buf, pos, depth) {
  if (depth > 8 || pos >= buf.length) fail("bad CBOR");
  const major = buf[pos] >> 5;
  const info = buf[pos] & 31;
  pos += 1;
  let n = info;
  if (info >= 24) {
    const width = { 24: 1, 25: 2, 26: 4 }[info] ?? fail("bad CBOR");
    if (pos + width > buf.length) fail("bad CBOR");
    n = 0;
    for (let i = 0; i < width; i++) n = n * 256 + buf[pos++];
  }
  if (major === 0) return [n, pos];
  if (major === 1) return [-1 - n, pos];
  if (major === 2 || major === 3) {
    if (pos + n > buf.length) fail("bad CBOR");
    const slice = buf.subarray(pos, pos + n);
    return [major === 2 ? slice : new TextDecoder().decode(slice), pos + n];
  }
  if (major === 4) {
    const items = [];
    for (let i = 0; i < n; i++) {
      let item;
      [item, pos] = cborAt(buf, pos, depth + 1);
      items.push(item);
    }
    return [items, pos];
  }
  if (major === 5) {
    const map = {};
    for (let i = 0; i < n; i++) {
      let key, value;
      [key, pos] = cborAt(buf, pos, depth + 1);
      [value, pos] = cborAt(buf, pos, depth + 1);
      map[key] = value;
    }
    return [map, pos];
  }
  if (major === 7 && info >= 20 && info <= 22) return [[false, true, null][info - 20], pos];
  fail("bad CBOR");
}

// -- DER, as much of it as a certificate uses
function der(buf, pos) {
  if (pos + 2 > buf.length || (buf[pos] & 31) === 31) fail("bad DER");
  const tag = buf[pos];
  let len = buf[pos + 1];
  let body = pos + 2;
  if (len & 0x80) {
    const width = len & 0x7f;
    if (width === 0 || width > 3 || body + width > buf.length) fail("bad DER");
    len = 0;
    for (let i = 0; i < width; i++) len = len * 256 + buf[body++];
  }
  if (body + len > buf.length) fail("bad DER");
  return { tag, head: pos, body, end: body + len };
}

function inside(buf, node) {
  const out = [];
  for (let pos = node.body; pos < node.end; ) {
    const child = der(buf, pos);
    out.push(child);
    pos = child.end;
  }
  return out;
}

const bytesOf = (buf, node) => buf.subarray(node.body, node.end);
const wholeOf = (buf, node) => buf.subarray(node.head, node.end);

function when(buf, node) {
  // UTCTime (YYMMDDHHMMSSZ) or GeneralizedTime (YYYYMMDDHHMMSSZ), in milliseconds
  const text = new TextDecoder().decode(bytesOf(buf, node));
  const m = /^(\d{2}|\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})Z$/.exec(text);
  if (!m || (node.tag !== 0x17 && node.tag !== 0x18)) fail("bad time in a certificate");
  const year = m[1].length === 4 ? +m[1] : +m[1] + (+m[1] < 50 ? 2000 : 1900);
  return Date.UTC(year, +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
}

export function pem(text) {
  return b64(text.replace(/-----[^-]+-----/g, "").replace(/\s+/g, ""));
}

/** The parts of an X.509 certificate that a chain check and App Attest read. */
export function certificate(buf) {
  const top = der(buf, 0);
  const [tbs, alg, sig] = inside(buf, top);
  if (top.tag !== 0x30 || top.end !== buf.length || !tbs || !alg || !sig || sig.tag !== 0x03) fail("not a certificate");
  const fields = inside(buf, tbs);
  const at = fields[0]?.tag === 0xa0 ? 1 : 0; // the version, when it is there
  const [, , issuer, validity, subject, spki] = fields.slice(at);
  if (!spki) fail("not a certificate");
  const [notBefore, notAfter] = inside(buf, validity);
  const [keyAlg, keyBits] = inside(buf, spki);
  const curve = OID[hex(bytesOf(buf, inside(buf, keyAlg)[1] ?? fail("not an EC key")))];
  const extensions = {};
  const ext = fields.find((f) => f.tag === 0xa3);
  if (ext) {
    for (const one of inside(buf, inside(buf, ext)[0])) {
      const parts = inside(buf, one);
      extensions[hex(bytesOf(buf, parts[0]))] = bytesOf(buf, parts[parts.length - 1]);
    }
  }
  return {
    tbs: wholeOf(buf, tbs),
    hash: OID[hex(bytesOf(buf, inside(buf, alg)[0]))],
    signature: buf.subarray(sig.body + 1, sig.end), // past the BIT STRING's count of unused bits
    issuer: wholeOf(buf, issuer),
    subject: wholeOf(buf, subject),
    notBefore: when(buf, notBefore),
    notAfter: when(buf, notAfter),
    spki: wholeOf(buf, spki),
    curve,
    point: buf.subarray(keyBits.body + 1, keyBits.end), // the public key, X9.62 uncompressed
    extensions,
  };
}

/** An ECDSA signature as DER carries it (two INTEGERs) → r||s, each `size` bytes, as WebCrypto reads it. */
export function rawSignature(sig, size) {
  const seq = der(sig, 0);
  const parts = inside(sig, seq);
  if (seq.tag !== 0x30 || parts.length !== 2) fail("bad signature");
  const out = new Uint8Array(size * 2);
  parts.forEach((part, i) => {
    let n = bytesOf(sig, part);
    while (n.length > size && n[0] === 0) n = n.subarray(1);
    if (part.tag !== 0x02 || n.length > size) fail("bad signature");
    out.set(n, size * (i + 1) - n.length);
  });
  return out;
}

async function signedBy(cert, issuer, now) {
  if (!cert.hash || !issuer.curve) fail("a certificate signed in a way App Attest does not use");
  if (!same(cert.issuer, issuer.subject)) fail("the certificate chain does not link up");
  if (now < cert.notBefore || now > cert.notAfter) fail("a certificate in the chain is out of date");
  const key = await crypto.subtle.importKey("spki", issuer.spki, { name: "ECDSA", namedCurve: issuer.curve }, false, ["verify"]);
  const size = issuer.curve === "P-384" ? 48 : 32;
  const ok = await crypto.subtle.verify({ name: "ECDSA", hash: cert.hash }, key, rawSignature(cert.signature, size), cert.tbs);
  if (!ok) fail("the certificate chain is not Apple's");
}

function isAuthority(cert) {
  // basicConstraints: SEQUENCE { BOOLEAN TRUE, … }
  const value = cert.extensions[OID_BASIC_CONSTRAINTS];
  if (!value) return false;
  const first = inside(value, der(value, 0))[0];
  return !!first && first.tag === 0x01 && value[first.body] !== 0;
}

/** What the authenticator data says: whose app, how many signatures so far, and (in an attestation) the key. */
function authenticator(data, attested) {
  if (data.length < 37) fail("bad authenticator data");
  const out = { rpIdHash: data.subarray(0, 32), counter: new DataView(data.buffer, data.byteOffset + 33, 4).getUint32(0) };
  if (attested) {
    if (data.length < 55) fail("bad authenticator data");
    const len = (data[53] << 8) | data[54];
    if (data.length < 55 + len) fail("bad authenticator data");
    out.aaguid = new TextDecoder().decode(data.subarray(37, 53));
    out.credentialId = data.subarray(55, 55 + len);
  }
  return out;
}

async function appOf(rpIdHash, appIds) {
  for (const id of appIds) {
    if (same(rpIdHash, await sha256(utf8(id)))) return id;
  }
  fail("not this app");
}

/**
 * Checks an attestation. `clientData` is the bytes the app hashed for `attestKey`, `appIds` the app
 * ids taken ("<team id>.<bundle id>"). Returns the key's public point, to check assertions with.
 */
export async function verifyAttestation({ attestation, keyId, clientData, appIds, now = Date.now(), root = APPLE_ROOT }) {
  const obj = cbor(attestation);
  const chain = obj?.attStmt?.x5c;
  if (obj?.fmt !== "apple-appattest" || !Array.isArray(chain) || chain.length < 2 || !(obj.authData instanceof Uint8Array)) {
    fail("not an App Attest attestation");
  }
  const [leaf, middle] = chain.slice(0, 2).map((c) => (c instanceof Uint8Array ? certificate(c) : fail("bad certificate")));
  const anchor = certificate(pem(root));
  if (!isAuthority(middle)) fail("the certificate chain does not link up");
  await signedBy(middle, anchor, now);
  await signedBy(leaf, middle, now);

  // The certificate carries a hash of the authenticator data and of what the app was asked to sign.
  const nonce = await sha256(concat(obj.authData, await sha256(clientData)));
  const ext = leaf.extensions[OID_NONCE] ?? fail("no nonce in the certificate");
  const wrapped = inside(ext, der(ext, 0))[0];
  const carried = wrapped && wrapped.tag === 0xa1 ? inside(ext, wrapped)[0] : null;
  if (!carried || carried.tag !== 0x04 || !same(bytesOf(ext, carried), nonce)) fail("the attestation is for another challenge");

  if (leaf.curve !== "P-256" || leaf.point.length !== 65) fail("not an App Attest key");
  if (!same(await sha256(leaf.point), keyId)) fail("the attestation is for another key");
  const auth = authenticator(obj.authData, true);
  const app = await appOf(auth.rpIdHash, appIds);
  if (auth.counter !== 0) fail("the key has been used before");
  if (!AAGUIDS.includes(auth.aaguid)) fail("not an App Attest key");
  if (!same(auth.credentialId, keyId)) fail("the attestation is for another key");
  return { point: leaf.point, app, development: auth.aaguid === AAGUIDS[0] };
}

/**
 * Checks an assertion made with an attested key (`point`). Returns its counter, which the caller
 * keeps: the next one must be higher, or it is an old request sent again.
 */
export async function verifyAssertion({ assertion, clientData, point, appIds, counter }) {
  const obj = cbor(assertion);
  if (!(obj?.signature instanceof Uint8Array) || !(obj?.authenticatorData instanceof Uint8Array)) fail("not an assertion");
  const nonce = await sha256(concat(obj.authenticatorData, await sha256(clientData)));
  let key;
  try {
    key = await crypto.subtle.importKey("raw", point, { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]);
  } catch {
    fail("bad key");
  }
  const ok = await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, key, rawSignature(obj.signature, 32), nonce);
  if (!ok) fail("the signature is not this phone's");
  const auth = authenticator(obj.authenticatorData, false);
  await appOf(auth.rpIdHash, appIds);
  if (auth.counter <= counter) fail("an old request, sent again");
  return auth.counter;
}
