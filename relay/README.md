# The push relay

Apple only delivers a notification to an app when it is signed with the APNs key of the account that
app was built under. If you ship a build of the Vision iPhone app to other people (TestFlight, the App
Store), they would each need your key to get notifications, and that key must never leave your hands.

This is the way round it: a small server you run, holding your key, that their computers send
through. It is a Cloudflare Worker and fits the free plan.

Someone who builds the app under their own Apple account doesn't need it: they put their own key
under `[push]` in Vision's config and push straight to Apple.

## Who can use it

Only your build of the app, and each phone only for itself:

- **Signing up takes App Attest.** A phone proves to the relay, through Apple, that it is running a
  genuine copy of the app signed by your team with your bundle id. A copy built by anyone else fails,
  and so does anything that is not an iPhone running the app. There are no accounts and nothing to
  hand out.
- **A phone can only be pushed to by its own computers.** Signing up gives the phone a secret, which
  it passes to the computers it is paired with (each of them, when it is paired with several). The phone tells the relay which push tokens are its
  own (signed with its App Attest key), and the secret reaches those tokens and no others.
- **It reads nothing.** Each notification is sealed on the sender's computer with a key only it and
  the phone hold. The relay puts fixed words around the sealed text ("Open Vision to read this.",
  which the phone replaces once it has unsealed it) and passes it to Apple. A Live Activity's counts
  travel readable, as Apple needs them; its thread names are sealed too.
- **It counts.** 30 pushes a minute and 2000 a day per phone, then it answers 429 until the minute
  or the day is over. `PUSH_PER_MINUTE` and `PUSH_PER_DAY` change them.

It keeps, per phone: the App Attest public key, a hash of the secret, hashes of the push tokens and
today's count. No names, no addresses, no notification text, and nothing it could push with on its
own. Cloudflare's request logging is off in `wrangler.toml`, so no record of who called is kept there
either.

## Set it up

You need a Cloudflare account (free) and Node.

```bash
cd relay
npx wrangler login
npx wrangler deploy
```

That prints the relay's address, `vision-push-relay.<your-subdomain>.workers.dev`. Then give it the
three things it needs, as secrets (they are stored by Cloudflare, not in this repository):

```bash
npx wrangler secret put APP_ID        # <team id>.<bundle id>, e.g. ABCDE12345.com.yourname.VisionRemote
npx wrangler secret put APNS_KEY_ID   # the Key ID of your APNs key
npx wrangler secret put APNS_KEY < AuthKey_XXXXXXXXXX.p8
```

In PowerShell the last one is `Get-Content AuthKey_XXXXXXXXXX.p8 -Raw | npx wrangler secret put APNS_KEY`.
`APP_ID` takes several, comma-separated, if you ship the app under more than one bundle id.

Last, tell the app where its relay is, by host name alone: `PUSH_RELAY_HOST` in
`ios/VisionRemote/Local.xcconfig`, or `VISION_PUSH_RELAY_HOST` in the Xcode Cloud workflow's
environment. A build with a relay signs itself up and hands the relay's address and its secret to
the computer it pairs with, so nobody using your build sets anything.

On your developer account the app's identifier needs the **App Attest** capability, next to Push
Notifications.

## If the key leaks, or you want everyone off

Revoke the APNs key at developer.apple.com, make a new one, and `wrangler secret put` the new
`APNS_KEY_ID` and `APNS_KEY`. Nobody else has to do anything.

## Working on it

`src/relay.js` is everything it does and `src/attest.js` the App Attest checks; neither uses
anything of Cloudflare's, so the tests run under plain Node with a certificate authority of their own
standing in for Apple, plus one real attestation from an iPhone:

```bash
node --test test/relay.test.js
```

`npx wrangler dev` runs it locally (put the three values in a `.dev.vars` file, which is ignored).
