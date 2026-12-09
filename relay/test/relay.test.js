import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { b64, b64url, hex, sha256, utf8, verifyAssertion, verifyAttestation } from "../src/attest.js";
import { front, handle } from "../src/relay.js";
import { makeApnsKey, makeApple, makePhone, makeStore } from "./fakes.js";

const APP = "ABCDE12345.com.example.VisionRemote";
const RELAY = "https://relay.example";

/** A relay with a fake Apple on both sides of it: `apple` signs the phones' keys, `sent` is what reached APNs. */
async function makeRelay(env = {}) {
  const apple = await makeApple();
  const apns = await makeApnsKey();
  const world = {
    apple, apns, store: makeStore(), sent: [], clock: apple.now, answer: () => new Response("", { status: 200 }),
    env: { APP_ID: APP, APNS_KEY_ID: "KEY1234567", APNS_KEY: apns.pem, ...env },
  };
  const deps = {
    root: apple.root,
    now: () => world.clock,
    fetch: async (url, init) => {
      world.sent.push({ url, ...init });
      return world.answer(url, init);
    },
  };
  world.post = async (path, body, headers = {}) => {
    const request = () => new Request(RELAY + path, { method: "POST", headers, body: typeof body === "string" ? body : JSON.stringify(body ?? {}) });
    // As worker.js: what needs no storage is answered without it, the rest goes to the store.
    const response = (await front(request(), world.env, deps)) ?? (await handle(request(), world.env, world.store, deps));
    return { status: response.status, ...(await response.json()) };
  };
  world.challenge = async () => (await world.post("/challenge")).challenge;
  /** A phone signed up and holding `tokens`; returns it with its secret. */
  world.signUp = async (tokens = ["aa11"], app = APP) => {
    const phone = await makePhone(apple, app);
    const said = JSON.stringify({ challenge: await world.challenge() });
    const answer = await world.post("/register", { key_id: phone.keyId, attestation: await phone.attest(said), client_data: said });
    assert.equal(answer.status, 200, answer.error);
    phone.secret = answer.secret;
    phone.own = async (list) => {
      const data = JSON.stringify({ challenge: await world.challenge(), tokens: list });
      return world.post("/tokens", { key_id: phone.keyId, assertion: await phone.assert(data), client_data: data });
    };
    assert.equal((await phone.own(tokens)).status, 200);
    return phone;
  };
  world.push = (phone, token, more = {}) =>
    world.post("/push", { token, sandbox: false, kind: "alert", payload: { enc: "c2VhbGVkIHdvcmRzIGhlcmU=" }, ...more }, { authorization: `Bearer ${phone.secret}` });
  return world;
}

test("the checks pass a real attestation and assertion from Apple, and only for its own app, key and day", async () => {
  const real = JSON.parse(readFileSync(new URL("./apple_sample.json", import.meta.url), "utf8"));
  const given = {
    attestation: b64(real.attestation), keyId: b64(real.keyId), clientData: b64(real.clientData), appIds: [real.appId], now: Date.parse(real.timestamp),
  };
  const { point, app, development } = await verifyAttestation(given);
  assert.deepEqual([app, development, point.length], [real.appId, true, 65]);
  const assertion = { assertion: b64(real.assertion), clientData: b64(real.clientData), point, appIds: [real.appId], counter: 0 };
  assert.equal(await verifyAssertion(assertion), real.assertionCounter);

  await assert.rejects(verifyAttestation({ ...given, now: given.now + 30 * 864e5 }), /out of date/);
  await assert.rejects(verifyAttestation({ ...given, appIds: [APP] }), /not this app/);
  await assert.rejects(verifyAttestation({ ...given, clientData: utf8("something else") }), /another challenge/);
  await assert.rejects(verifyAttestation({ ...given, keyId: new Uint8Array(32) }), /another key/);
  await assert.rejects(verifyAttestation({ ...given, root: (await makeApple()).root }), /chain/);
  const changed = given.attestation.slice();
  changed[changed.length - 20] ^= 1; // one bit of the authenticator data
  await assert.rejects(verifyAttestation({ ...given, attestation: changed }));
  await assert.rejects(verifyAssertion({ ...assertion, counter: real.assertionCounter }), /old request/);
  await assert.rejects(verifyAssertion({ ...assertion, clientData: utf8("something else") }), /not this phone's/);
});

test("a phone signs up, names its tokens, and its secret pushes to them through to Apple", async () => {
  const relay = await makeRelay();
  const phone = await relay.signUp(["aa11", "bb22"]);
  assert.match(phone.secret, /^[\w-]{43}$/);

  assert.deepEqual(await relay.push(phone, "aa11"), { status: 200, reason: "" });
  const [sent] = relay.sent;
  assert.equal(sent.url, "https://api.push.apple.com/3/device/aa11");
  assert.equal(sent.headers["apns-topic"], "com.example.VisionRemote");
  assert.equal(sent.headers["apns-push-type"], "alert");
  assert.deepEqual(JSON.parse(sent.body), {
    aps: { alert: { title: "Vision", body: "Open Vision to read this." }, sound: "default", "mutable-content": 1 }, enc: "c2VhbGVkIHdvcmRzIGhlcmU=",
  });

  // The provider token is the team's, signed by the key the relay holds.
  const [head, claims, signature] = sent.headers.authorization.replace("bearer ", "").split(".");
  assert.deepEqual(JSON.parse(new TextDecoder().decode(b64(head))), { alg: "ES256", kid: "KEY1234567" });
  assert.equal(JSON.parse(new TextDecoder().decode(b64(claims))).iss, "ABCDE12345");
  assert.ok(await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, relay.apns.publicKey, b64(signature), utf8(`${head}.${claims}`)));

  // A Live Activity change goes on its own topic, to the sandbox when asked, and Apple's answer comes back as it is.
  relay.answer = () => new Response('{"reason":"BadDeviceToken"}', { status: 400 });
  const card = { aps: { timestamp: 1, event: "update", "content-state": { rows: [], working: 1, needsYou: 0, ready: 0 } } };
  assert.deepEqual(await relay.push(phone, "bb22", { kind: "liveactivity", sandbox: true, payload: card }), { status: 400, reason: "BadDeviceToken" });
  assert.equal(relay.sent[1].url, "https://api.sandbox.push.apple.com/3/device/bb22");
  assert.equal(relay.sent[1].headers["apns-topic"], "com.example.VisionRemote.push-type.liveactivity");
  assert.deepEqual(JSON.parse(relay.sent[1].body), card);
  assert.equal(relay.sent[1].headers.authorization, sent.headers.authorization); // the same provider token, not a new one each push
});

test("a secret reaches its own phone's tokens and nobody else's", async () => {
  const relay = await makeRelay();
  const mine = await relay.signUp(["aa11"]);
  const theirs = await relay.signUp(["cc33"]);

  assert.equal((await relay.push(mine, "cc33")).status, 403);
  assert.equal((await relay.push(theirs, "aa11")).status, 403);
  assert.equal((await relay.push({ secret: "made-up" }, "aa11")).status, 401);
  assert.equal((await relay.post("/push", { token: "aa11" })).status, 401);
  assert.equal(relay.sent.length, 0);

  // Naming tokens again replaces the list: what the phone no longer holds stops working.
  assert.equal((await mine.own(["dd44"])).status, 200);
  assert.equal((await relay.push(mine, "aa11")).status, 403);
  assert.equal((await relay.push(mine, "dd44")).status, 200);
  assert.equal((await mine.own(Array.from({ length: 9 }, (_, i) => `a${i}`))).status, 400);
  assert.equal((await mine.own(["not hex"])).status, 400);
});

test("only a genuine copy of this app signs up", async () => {
  const relay = await makeRelay();
  const said = JSON.stringify({ challenge: await relay.challenge() });
  const signUp = async (phone, data = said) => relay.post("/register", { key_id: phone.keyId, attestation: await phone.attest(data), client_data: data });

  // Someone else's build of the app (another team or bundle id), and a key no Apple device made.
  const fork = await signUp(await makePhone(relay.apple, "ZZZZZ99999.com.other.VisionRemote"));
  assert.deepEqual([fork.status, fork.error], [403, "not this app"]);
  const forged = await signUp(await makePhone(relay.apple, APP, { by: await makeApple() }));
  assert.deepEqual([forged.status, forged.error], [403, "the certificate chain is not Apple's"]);
  assert.equal((await signUp(await makePhone(relay.apple, APP, { aaguid: "somethingelse123" }))).status, 403);

  // A challenge the relay did not give, or gave too long ago.
  const phone = await makePhone(relay.apple, APP);
  const madeUp = JSON.stringify({ challenge: "zzzz.AAAA.BBBB" });
  assert.equal((await signUp(phone, madeUp)).error, "not a challenge from this relay");
  relay.clock += 6 * 60 * 1000;
  assert.match((await signUp(phone)).error, /too old/);
  relay.clock -= 6 * 60 * 1000;

  // An attestation for one challenge, sent with another.
  const other = JSON.stringify({ challenge: await relay.challenge() });
  const swapped = await relay.post("/register", { key_id: phone.keyId, attestation: await phone.attest(said), client_data: other });
  assert.deepEqual([swapped.status, swapped.error], [403, "the attestation is for another challenge"]);

  // The real thing once; the same attestation sent again gets no second secret.
  const attestation = await phone.attest(said);
  assert.equal((await relay.post("/register", { key_id: phone.keyId, attestation, client_data: said })).status, 200);
  assert.equal((await relay.post("/register", { key_id: phone.keyId, attestation, client_data: said })).status, 409);
  assert.equal([...relay.store.map.keys()].filter((k) => k.startsWith("key:")).length, 1);

  // A development build of the same app (run from Xcode) is the same app.
  assert.equal((await signUp(await makePhone(relay.apple, APP, { aaguid: "appattestdevelop" }))).status, 200);
});

test("naming tokens takes this phone's signature, fresh each time", async () => {
  const relay = await makeRelay();
  const phone = await relay.signUp(["aa11"]);
  const stranger = await makePhone(relay.apple, APP);

  const data = JSON.stringify({ challenge: await relay.challenge(), tokens: ["ee55"] });
  const assertion = await phone.assert(data);
  const unknown = await relay.post("/tokens", { key_id: stranger.keyId, assertion: await stranger.assert(data), client_data: data });
  assert.equal(unknown.status, 401);
  const borrowed = await relay.post("/tokens", { key_id: phone.keyId, assertion: await stranger.assert(data), client_data: data });
  assert.deepEqual([borrowed.status, borrowed.error], [403, "the signature is not this phone's"]);
  const edited = await relay.post("/tokens", { key_id: phone.keyId, assertion, client_data: data.replace("ee55", "ff66") });
  assert.equal(edited.status, 403);

  assert.equal((await relay.post("/tokens", { key_id: phone.keyId, assertion, client_data: data })).status, 200);
  const again = await relay.post("/tokens", { key_id: phone.keyId, assertion, client_data: data });
  assert.deepEqual([again.status, again.error], [403, "an old request, sent again"]);
});

test("pushes are counted per phone, by the minute and the day", async () => {
  const relay = await makeRelay({ PUSH_PER_MINUTE: "3", PUSH_PER_DAY: "5" });
  const phone = await relay.signUp(["aa11"]);
  const other = await relay.signUp(["bb22"]);
  const statuses = async (n) => {
    const out = [];
    for (let i = 0; i < n; i++) out.push((await relay.push(phone, "aa11")).status);
    return out;
  };

  assert.deepEqual(await statuses(4), [200, 200, 200, 429]);
  assert.equal((await relay.push(other, "bb22")).status, 200); // someone else's count is their own
  relay.clock += 60 * 1000;
  assert.deepEqual(await statuses(3), [200, 200, 429]); // the day's five are spent
  relay.clock += 60 * 1000;
  assert.match((await relay.push(phone, "aa11")).error, /today/);
  relay.clock += 24 * 60 * 60 * 1000;
  assert.equal((await relay.push(phone, "aa11")).status, 200);
  assert.equal(relay.sent.length, 7);
});

test("the relay sends no words of the sender's choosing, and keeps nothing it could push with", async () => {
  const relay = await makeRelay();
  const phone = await relay.signUp(["aa11"]);

  // A notification is rebuilt around the sealed text: an alert of one's own is not carried.
  const own = { aps: { alert: { title: "Free money", body: "tap here" } }, enc: "c2VhbGVkIHdvcmRzIGhlcmU=" };
  await relay.push(phone, "aa11", { payload: own });
  assert.equal(JSON.parse(relay.sent[0].body).aps.alert.body, "Open Vision to read this.");
  assert.equal((await relay.push(phone, "aa11", { payload: { aps: own.aps } })).status, 400);
  assert.equal((await relay.push(phone, "aa11", { kind: "voip" })).status, 400);
  assert.equal((await relay.push(phone, "aa11", { kind: "liveactivity", payload: { aps: { event: "launch" } } })).status, 400);
  const big = { aps: { event: "update", "content-state": { enc: "x".repeat(5000) } } };
  assert.equal((await relay.push(phone, "aa11", { kind: "liveactivity", payload: big })).status, 413);

  // In storage: hashes of the secret and of the tokens, not the things themselves.
  const kept = JSON.stringify([...relay.store.map]);
  assert.ok(!kept.includes(phone.secret) && !kept.includes("aa11"));
  assert.ok(kept.includes(hex(await sha256(utf8("aa11")))));
});

test("what is not the relay's to answer is turned away plainly", async () => {
  const relay = await makeRelay();
  const get = async (path) => handle(new Request(RELAY + path), relay.env, relay.store);
  assert.equal(await (await get("/")).text(), "Vision push relay\n");
  assert.equal((await get("/push")).status, 405);
  assert.equal((await relay.post("/admin")).status, 404);
  assert.equal((await relay.post("/register", "not json")).status, 400);
  assert.equal((await relay.post("/register", { key_id: "AAAA", attestation: "AAAA", client_data: "{}" })).status, 400);
  assert.equal((await relay.post("/register", { key_id: "AAAA", attestation: "!!", client_data: "{}" })).status, 400);
  assert.equal((await relay.post("/tokens", "x".repeat(20000))).status, 413);

  // Garbage that names a real challenge still has to be an attestation.
  const said = JSON.stringify({ challenge: await relay.challenge() });
  const junk = await relay.post("/register", { key_id: b64url(new Uint8Array(32)), attestation: b64url(new Uint8Array(64)), client_data: said });
  assert.equal(junk.status, 403);

  // Not set up yet: it says what it is missing instead of failing somewhere inside.
  const bare = await handle(new Request(RELAY + "/challenge", { method: "POST" }), {}, relay.store);
  assert.deepEqual([bare.status, (await bare.json()).error], [503, "the relay is not set up: it needs APP_ID, APNS_KEY_ID and APNS_KEY"]);

  // Apple out of reach, and Apple refusing the provider token (a new one is signed for the next push).
  const phone = await relay.signUp(["aa11"]);
  relay.answer = () => {
    throw new Error("connection reset");
  };
  assert.deepEqual(await relay.push(phone, "aa11"), { status: 502, error: "could not reach Apple: connection reset" });
  relay.answer = () => new Response('{"reason":"ExpiredProviderToken"}', { status: 403 });
  assert.deepEqual(await relay.push(phone, "aa11"), { status: 403, reason: "ExpiredProviderToken" });
  relay.clock += 1000;
  relay.answer = () => new Response("", { status: 200 });
  await relay.push(phone, "aa11");
  assert.notEqual(relay.sent[2].headers.authorization, relay.sent[1].headers.authorization);
});
