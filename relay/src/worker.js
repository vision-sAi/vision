// The relay as Cloudflare runs it (relay.js is all of what it does). One Durable Object holds every
// phone's record, so a counter read and written in one request is never raced by another.
import { DurableObject } from "cloudflare:workers";

import { front, handle } from "./relay.js";

export class Relay extends DurableObject {
  fetch(request) {
    return handle(request, this.env, this.ctx.storage);
  }
}

export default {
  async fetch(request, env) {
    // Challenges and wrong addresses are answered here, so noise from strangers never reaches the store.
    return (await front(request, env)) ?? env.RELAY.get(env.RELAY.idFromName("relay")).fetch(request);
  },
};
