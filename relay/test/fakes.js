// A stand-in for Apple and for a phone, for the tests: a certificate authority of our own in place of
// Apple's, and a "phone" that attests and asserts the way DCAppAttestService does. The relay is given
// this authority's root in place of Apple's; everything else it checks is the real thing.
import { b64url, concat, rawSignature, sha256, utf8 } from "../src/attest.js";

const fromHex = (text) => Uint8Array.from(text.match(/../g), (pair) => parseInt(pair, 16));

// -- DER
function tlv(tag, ...parts) {
  const body = concat(...parts);
  const len = body.length < 128 ? [body.length] : body.length < 256 ? [0x81, body.length] : [0x82, body.length >> 8, body.length & 255];
  return concat(Uint8Array.of(tag, ...len), body);
}
const seq = (...parts) => tlv(0x30, ...parts);
const oid = (text) => tlv(0x06, fromHex(text));
const octets = (bytes) => tlv(0x04, bytes);
function int(bytes) {
  let n = bytes;
  while (n.length > 1 && n[0] === 0) n = n.subarray(1);
  return tlv(0x02, n[0] & 0x80 ? concat(Uint8Array.of(0), n) : n);
}
const name = (cn) => seq(tlv(0x31, seq(oid("550403"), tlv(0x0c, utf8(cn)))));
const time = (ms) => tlv(0x17, utf8(new Date(ms).toISOString().replace(/[-:T]/g, "").slice(2, 14) + "Z"));
const extension = (id, value) => seq(oid(id), octets(value));

const ALG = { "SHA-256": "2a8648ce3d040302", "SHA-384": "2a8648ce3d040303" };

async function keys(curve) {
  return crypto.subtle.generateKey({ name: "ECDSA", namedCurve: curve }, true, ["sign", "verify"]);
}

async function certificate({ subject, issuer, subjectKeys, issuerKeys, hash, size, extensions = [], from, until }) {
  const spki = new Uint8Array(await crypto.subtle.exportKey("spki", subjectKeys.publicKey));
  const tbs = seq(
    tlv(0xa0, int(Uint8Array.of(2))), int(crypto.getRandomValues(new Uint8Array(8))), seq(oid(ALG[hash])), name(issuer),
    seq(time(from), time(until)), name(subject), spki, tlv(0xa3, seq(...extensions)));
  const raw = new Uint8Array(await crypto.subtle.sign({ name: "ECDSA", hash }, issuerKeys.privateKey, tbs));
  const signature = seq(int(raw.subarray(0, size)), int(raw.subarray(size)));
  return seq(tbs, seq(oid(ALG[hash])), tlv(0x03, Uint8Array.of(0), signature));
}

// -- CBOR
function cbor(value) {
  const head = (major, n) => (n < 24 ? Uint8Array.of((major << 5) | n) : n < 256 ? Uint8Array.of((major << 5) | 24, n) : Uint8Array.of((major << 5) | 25, n >> 8, n & 255));
  if (typeof value === "string") return concat(head(3, utf8(value).length), utf8(value));
  if (value instanceof Uint8Array) return concat(head(2, value.length), value);
  if (Array.isArray(value)) return concat(head(4, value.length), ...value.map(cbor));
  const entries = Object.entries(value);
  return concat(head(5, entries.length), ...entries.flatMap(([k, v]) => [cbor(k), cbor(v)]));
}

const DAY = 864e5;

/** "Apple": a root and the authority under it that signs each key's certificate. */
export async function makeApple(now = Date.now()) {
  const authority = [seq(tlv(0x01, Uint8Array.of(0xff)))].map((v) => extension("551d13", v));
  const root = await keys("P-384");
  const middle = await keys("P-384");
  const span = { from: now - DAY, until: now + 30 * DAY };
  const rootCert = await certificate({ subject: "Test Root", issuer: "Test Root", subjectKeys: root, issuerKeys: root, hash: "SHA-384", size: 48, extensions: authority, ...span });
  const middleCert = await certificate({ subject: "Test CA 1", issuer: "Test Root", subjectKeys: middle, issuerKeys: root, hash: "SHA-384", size: 48, extensions: authority, ...span });
  let pemBody = "";
  for (const byte of rootCert) pemBody += String.fromCharCode(byte);
  return { root: `-----BEGIN CERTIFICATE-----\n${btoa(pemBody)}\n-----END CERTIFICATE-----`, middle, middleCert, now };
}

/** A copy of the app `appId` on one phone: an App Attest key, and what the service does with it. */
export async function makePhone(apple, appId, { aaguid = "appattest\0\0\0\0\0\0\0", by = apple } = {}) {
  const pair = await keys("P-256");
  const point = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
  const keyId = await sha256(point);
  const rpIdHash = await sha256(utf8(appId));
  let counter = 0;
  const authData = (extra = []) => concat(rpIdHash, Uint8Array.of(0x40), Uint8Array.of(counter >>> 24, counter >>> 16, counter >>> 8, counter), ...extra);
  return {
    keyId: b64url(keyId),
    async attest(clientData) {
      const data = authData([utf8(aaguid), Uint8Array.of(0, keyId.length), keyId, cbor({ kty: "EC2" })]);
      const nonce = await sha256(concat(data, await sha256(utf8(clientData))));
      const leaf = await certificate({
        subject: "key", issuer: "Test CA 1", subjectKeys: pair, issuerKeys: by.middle, hash: "SHA-256", size: 48,
        extensions: [extension("2a864886f763640802", seq(tlv(0xa1, octets(nonce))))], from: apple.now - DAY, until: apple.now + 3 * DAY,
      });
      return b64url(cbor({ fmt: "apple-appattest", attStmt: { x5c: [leaf, by.middleCert], receipt: new Uint8Array(4) }, authData: data }));
    },
    async assert(clientData) {
      counter += 1;
      const data = authData();
      const nonce = await sha256(concat(data, await sha256(utf8(clientData))));
      const raw = new Uint8Array(await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, pair.privateKey, nonce));
      const signature = seq(int(raw.subarray(0, 32)), int(raw.subarray(32)));
      rawSignature(signature, 32); // what we hand over is what a phone would: DER
      return b64url(cbor({ signature, authenticatorData: data }));
    },
  };
}

/** Durable Object storage, as much as the relay uses. */
export function makeStore() {
  const map = new Map();
  return {
    map,
    get: async (key) => (map.has(key) ? structuredClone(map.get(key)) : undefined),
    put: async (key, value) => void map.set(key, structuredClone(value)),
    delete: async (key) => map.delete(key),
  };
}

/** An APNs key as developer.apple.com gives it: a PKCS#8 P-256 key in PEM; with its public half, to check what it signs. */
export async function makeApnsKey() {
  const pair = await keys("P-256");
  let body = "";
  for (const byte of new Uint8Array(await crypto.subtle.exportKey("pkcs8", pair.privateKey))) body += String.fromCharCode(byte);
  return { pem: `-----BEGIN PRIVATE KEY-----\n${btoa(body).match(/.{1,64}/g).join("\n")}\n-----END PRIVATE KEY-----\n`, publicKey: pair.publicKey };
}
