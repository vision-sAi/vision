// The push relay: it holds the APNs key of the account the Vision app is built under, so the people
// who install that build get notifications without ever holding the key.
//
// A phone signs itself up with App Attest (attest.js), which only a genuine copy of the app can pass,
// and gets a secret. It tells the relay which push tokens are its own, hands the secret to the
// computer it is paired with, and that computer's `vision serve` sends through here with it
// (vision/push.py). A secret reaches the tokens of the phone it was given to and no others.
//
// What passes through is sealed on the computer with a key only it and the phone have: the relay
// reads none of it, and builds the words Apple shows itself. It keeps, per phone, the App Attest
// public key, hashes of the secret and of the tokens, and how many pushes it has sent today.
//
//   POST /challenge                                     → {challenge}
//   POST /register  {key_id, attestation, client_data}  → {secret}     client_data: {"challenge"}
//   POST /tokens    {key_id, assertion, client_data}    → {ok, tokens} client_data: {"challenge", "tokens": [hex]}
//   POST /push      {token, sandbox, kind, payload}     → {status, reason}, Apple's; Authorization: Bearer <secret>
import { AttestError, b64, b64url, hex, pem, sha256, utf8, verifyAssertion, verifyAttestation } from "./attest.js";

const HOSTS = { false: "api.push.apple.com", true: "api.sandbox.push.apple.com" };
const CHALLENGE_MS = 5 * 60 * 1000;
const TOKENS_MAX = 8; // a phone's own: its device token, the Live Activity start token, a few cards
const BODY_MAX = 16 * 1024; // an attestation is about 7 KB of base64
const APNS_MAX = 4096; // Apple's own limit on a payload
const PROVIDER_TOKEN_MS = 40 * 60 * 1000; // Apple wants one under an hour old, and not a new one every push
const LIFETIME_S = 60 * 60; // as push.py: late by more than an hour is not delivered at all
const PER_MINUTE = 30;
const PER_DAY = 2000;

class Refusal extends Error {
  constructor(status, why) {
    super(why);
    this.status = status;
  }
}

const refuse = (status, why) => {
  throw new Refusal(status, why);
};

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

/** What needs no storage (a challenge, a wrong address); null for the rest, which the caller takes to the store. */
export async function front(request, env, deps = {}) {
  const path = new URL(request.url).pathname;
  if (request.method === "POST" && ["/register", "/tokens", "/push"].includes(path)) {
    if (path !== "/push" || /^Bearer \S+$/.test(request.headers.get("authorization") || "")) return null;
  }
  return handle(request, env, null, deps);
}

export async function handle(request, env, store, deps = {}) {
  const now = (deps.now || Date.now)();
  try {
    const path = new URL(request.url).pathname;
    if (request.method === "GET" && path === "/") return new Response("Vision push relay\n");
    if (request.method !== "POST") refuse(405, "POST only");
    const cfg = config(env);
    if (path === "/challenge") return json({ challenge: await challenge(cfg, now) });
    if (path === "/register") return json(await register(await body(request), cfg, store, now, deps));
    if (path === "/tokens") return json(await tokens(await body(request), cfg, store, now));
    if (path === "/push") return json(await push(request, cfg, store, now, deps));
    refuse(404, "no such address");
  } catch (e) {
    if (e instanceof Refusal) return json({ error: e.message }, e.status);
    if (e instanceof AttestError) return json({ error: e.message }, 403);
    throw e;
  }
}

function config(env) {
  const apps = String(env.APP_ID || "").split(",").map((s) => s.trim()).filter((s) => /^[A-Z0-9]{10}\..+/.test(s));
  if (!apps.length || !env.APNS_KEY || !env.APNS_KEY_ID) {
    refuse(503, "the relay is not set up: it needs APP_ID, APNS_KEY_ID and APNS_KEY");
  }
  return {
    apps,
    key: String(env.APNS_KEY),
    keyId: String(env.APNS_KEY_ID).trim(),
    perMinute: Number(env.PUSH_PER_MINUTE) || PER_MINUTE,
    perDay: Number(env.PUSH_PER_DAY) || PER_DAY,
  };
}

async function body(request) {
  if (Number(request.headers.get("content-length")) > BODY_MAX) refuse(413, "too large");
  const text = await request.text();
  if (text.length > BODY_MAX) refuse(413, "too large");
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    refuse(400, "the body must be JSON");
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) refuse(400, "the body must be a JSON object");
  return data;
}

// -- challenges: signed and dated, so none are stored and asking for one costs nothing
async function hmacKey(cfg) {
  const raw = await sha256(utf8("vision relay challenge\n" + cfg.key));
  return crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
}

async function challenge(cfg, now) {
  const said = `${(now + CHALLENGE_MS).toString(36)}.${b64url(crypto.getRandomValues(new Uint8Array(16)))}`;
  const mac = await crypto.subtle.sign("HMAC", await hmacKey(cfg), utf8(said));
  return `${said}.${b64url(new Uint8Array(mac))}`;
}

async function answered(cfg, text, now) {
  const [until, random, mac] = String(text || "").split(".");
  if (!until || !random || !mac) refuse(400, "no challenge");
  let ours = false;
  try {
    ours = await crypto.subtle.verify("HMAC", await hmacKey(cfg), b64(mac), utf8(`${until}.${random}`));
  } catch {
    // not base64: not ours
  }
  if (!ours) refuse(403, "not a challenge from this relay");
  if (parseInt(until, 36) < now) refuse(403, "the challenge is too old; ask for another");
}

/** What the app signed: JSON holding the challenge it was given. */
async function signed(data, cfg, now) {
  if (typeof data.client_data !== "string") refuse(400, "client_data must be the JSON text the app signed");
  let said;
  try {
    said = JSON.parse(data.client_data);
  } catch {
    refuse(400, "client_data must be the JSON text the app signed");
  }
  await answered(cfg, said?.challenge, now);
  return said;
}

function bytes(data, name) {
  if (typeof data[name] !== "string" || !data[name]) refuse(400, `${name} must be base64`);
  try {
    return b64(data[name]);
  } catch {
    refuse(400, `${name} must be base64`);
  }
}

// -- a phone signs up
async function register(data, cfg, store, now, deps) {
  const keyId = bytes(data, "key_id");
  const attestation = bytes(data, "attestation");
  await signed(data, cfg, now);
  const { point, app } = await verifyAttestation({
    attestation, keyId, clientData: utf8(data.client_data), appIds: cfg.apps, now, ...(deps.root ? { root: deps.root } : {}),
  });
  const id = b64url(keyId);
  if (await store.get(`key:${id}`)) refuse(409, "this key is already signed up; make a new one");
  const secret = b64url(crypto.getRandomValues(new Uint8Array(32)));
  const hash = hex(await sha256(utf8(secret)));
  await store.put(`key:${id}`, { point: b64url(point), app, counter: 0, secret: hash, tokens: [], made: now });
  await store.put(`secret:${hash}`, id);
  return { secret };
}

// -- it says which push tokens are its own
async function tokens(data, cfg, store, now) {
  const id = b64url(bytes(data, "key_id"));
  const assertion = bytes(data, "assertion");
  const phone = (await store.get(`key:${id}`)) ?? refuse(401, "this phone is not signed up");
  const said = await signed(data, cfg, now);
  const list = said.tokens;
  if (!Array.isArray(list) || list.length > TOKENS_MAX || !list.every((t) => typeof t === "string" && /^[0-9a-f]{1,400}$/.test(t))) {
    refuse(400, `tokens must be up to ${TOKENS_MAX} push tokens in hex`);
  }
  phone.counter = await verifyAssertion({
    assertion, clientData: utf8(data.client_data), point: b64(phone.point), appIds: [phone.app], counter: phone.counter,
  });
  phone.tokens = await Promise.all(list.map(tokenHash));
  await store.put(`key:${id}`, phone);
  return { ok: true, tokens: list.length };
}

const tokenHash = async (token) => hex(await sha256(utf8(token)));

// -- the computer it is paired with pushes to it
async function push(request, cfg, store, now, deps) {
  const secret = /^Bearer (\S+)$/.exec(request.headers.get("authorization") || "")?.[1] ?? refuse(401, "no secret");
  const id = (await store.get(`secret:${hex(await sha256(utf8(secret)))}`)) ?? refuse(401, "the relay does not know this phone; open the app to sign it up again");
  const phone = (await store.get(`key:${id}`)) ?? refuse(401, "the relay does not know this phone; open the app to sign it up again");
  const data = await body(request);
  const token = String(data.token || "").toLowerCase();
  if (!phone.tokens.includes(await tokenHash(token))) refuse(403, "not a token of the phone this secret belongs to");
  const kind = data.kind === "liveactivity" ? "liveactivity" : data.kind === "alert" || data.kind === undefined ? "alert" : refuse(400, "kind must be alert or liveactivity");
  const payload = JSON.stringify(carried(kind, data.payload));
  if (utf8(payload).length > APNS_MAX) refuse(413, "too large for Apple");

  // Counted before it is sent: one that Apple turns away was still a try.
  const minute = Math.floor(now / 60000);
  const day = Math.floor(now / 86400000);
  const rate = (await store.get(`rate:${id}`)) || {};
  const m = rate.minute === minute ? rate.m : 0;
  const d = rate.day === day ? rate.d : 0;
  if (m >= cfg.perMinute) refuse(429, "too many pushes this minute");
  if (d >= cfg.perDay) refuse(429, "too many pushes today");
  await store.put(`rate:${id}`, { minute, m: m + 1, day, d: d + 1 });

  const [team, ...bundle] = phone.app.split(".");
  let response;
  try {
    response = await (deps.fetch || fetch)(`https://${HOSTS[!!data.sandbox]}/3/device/${token}`, {
      method: "POST",
      headers: {
        authorization: `bearer ${await providerToken(cfg, team, now)}`,
        "apns-topic": bundle.join(".") + (kind === "liveactivity" ? ".push-type.liveactivity" : ""),
        "apns-push-type": kind,
        "apns-priority": "10",
        "apns-expiration": String(Math.floor(now / 1000) + LIFETIME_S),
        "content-type": "application/json",
      },
      body: payload,
    });
  } catch (e) {
    refuse(502, `could not reach Apple: ${e?.message || e}`);
  }
  const text = await response.text();
  let reason = "";
  try {
    reason = String(JSON.parse(text).reason || "");
  } catch {
    reason = text.trim().slice(0, 120);
  }
  if (response.status === 403) minted.clear(); // Apple refused the provider token: sign a new one next time
  return { status: response.status, reason };
}

/** What Apple carries. A notification is rebuilt here around the sealed text: no words of the sender's travel readable. */
function carried(kind, payload) {
  if (!payload || typeof payload !== "object") refuse(400, "no payload");
  if (kind === "alert") {
    const enc = payload.enc;
    if (typeof enc !== "string" || !/^[A-Za-z0-9+/=]{16,4096}$/.test(enc)) refuse(400, "payload.enc must be the sealed notification");
    return { aps: { alert: { title: "Vision", body: "Open Vision to read this." }, sound: "default", "mutable-content": 1 }, enc };
  }
  const aps = payload.aps;
  if (!aps || typeof aps !== "object" || !["start", "update", "end"].includes(aps.event)) refuse(400, "payload.aps must be a Live Activity change");
  return { aps };
}

// -- the provider token Apple takes: ES256, by the team's key
const minted = new Map(); // team + key id → {at, token}

async function providerToken(cfg, team, now) {
  const name = `${team}.${cfg.keyId}`;
  const kept = minted.get(name);
  if (kept && now - kept.at < PROVIDER_TOKEN_MS) return kept.token;
  let key;
  try {
    key = await crypto.subtle.importKey("pkcs8", pem(cfg.key.replace(/\\n/g, "")), { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  } catch {
    refuse(503, "the relay is not set up: APNS_KEY is not a .p8 key");
  }
  const part = (o) => b64url(utf8(JSON.stringify(o)));
  const said = `${part({ alg: "ES256", kid: cfg.keyId })}.${part({ iss: team, iat: Math.floor(now / 1000) })}`;
  const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, utf8(said));
  const token = `${said}.${b64url(new Uint8Array(signature))}`;
  minted.set(name, { at: now, token });
  return token;
}
