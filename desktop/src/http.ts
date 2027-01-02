// What comes back from the computer when a request doesn't go through (`refused` in lib.rs), and a merge, which may take
// longer than any answer is waited for.

import { Json } from "./render";

export type Http = (method: string, path: string, query?: Json, body?: Json) => Promise<any>;

/** One of the computers a page shows together, and how it is asked. `name`: what it goes by there, "" when there is only the one. */
export interface Source { url: string; name: string; http: Http }

/** The computer's own word on why not. Shown anywhere, it reads as just that; an error that isn't one never got an answer. */
export class Refused extends Error {
  readonly status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.name = "";
    this.status = status;
  }
}

/** The native side's error as the page has it. */
export const errorOf = (e: any): unknown => (typeof e?.status === "number" ? new Refused(e.status, String(e.detail ?? `HTTP ${e.status}`)) : e);

/** It answered, and that is that: asking again changes nothing. (A 5xx may be a proxy's, that didn't get through to it.) */
export const isFinal = (e: unknown): boolean => e instanceof Refused && e.status < 500;

/** What was asked about isn't there (any more). */
export const isGone = (e: unknown): boolean => e instanceof Refused && e.status === 404;

const LOOK_AGAIN_MS = 2000;

/** Merge an agent's work: the agent as it is then, or an error with why not. A pull request or a repository's hooks can take
 *  minutes, and a proxy or the network may give up on the answer first. That isn't a refusal: how the agent stands says how
 *  the merge goes, and it is looked at until that is known. */
export async function mergeAgent(http: Http, base: string): Promise<any> {
  try {
    return await http("POST", `${base}/merge`, undefined, {});
  } catch (e) {
    if (isFinal(e)) throw e;
    for (let seen = false; ; await new Promise((r) => setTimeout(r, LOOK_AGAIN_MS))) {
      let a: any;
      try { a = await http("GET", base); } catch (no) {
        if (seen && !isFinal(no)) continue;  // it was at it: a connection that is down says nothing about that
        throw e;
      }
      if (a?.merged) return a;
      if (!a?.merging) throw /^not merged/i.test(a?.note ?? "") ? new Refused(409, a.note) : seen ? new Refused(409, "It wasn't merged.") : e;
      seen = true;
    }
  }
}
