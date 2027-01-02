// The saved computers this window isn't talking to, kept in sight all the same: every few seconds each is asked what a list
// of its chats shows (GET /health?rows=1), so that one list holds the chats of them all. What each said last is kept on this
// computer, titles and no messages, and stands for it while it can't be reached. main.ts draws from here.

import * as computers from "./computers";
import type { Computer } from "./computers";
import { Refused } from "./http";
import { Json } from "./render";

/** "": it hasn't been heard from since this window opened. */
export type State = "" | "online" | "offline" | "refused";

/** A computer as it last was: `seen` is when (ms, 0: never). `update`: what its Vision would be updated with, when there is something newer. */
export interface There { state: State; seen: number; name: string; kind: string; chats: Json[]; conductor: Json | null; update: string | null }

export interface OthersHost {
  /** The address of the one this window talks to: it speaks for itself. */
  current(): string;
  /** …and how that one stands, to be kept with the rest. Null before it has said. */
  own(): Partial<There> | null;
  /** One was looked at: `before` and `after` are its chats then and now (`before` is null for the first look since the window opened). */
  looked(url: string, before: Json[] | null, after: Json[]): void;
  /** A reminder there just fell due: the windows that talk to that one say it themselves. */
  reminded(url: string, text: string): void;
  /** Something a list shows of them is different now. */
  changed(): void;
}

const KEY = "computers-seen";
const KEPT = 200;  // chats remembered of each
const EVERY = 5000, EVERY_HIDDEN = 20000, WHILE_OFF = 15000, WHILE_OFF_HIDDEN = 60000;

let host: OthersHost;
const known = new Map<string, There>();
const looking = new Map<string, Promise<State>>();
const next = new Map<string, number>();  // address → when it is to be looked at again
const heard = new Set<string>();         // those heard from since this window opened
const hellos = new Map<string, Json>();  // address → what it last said of itself, its chats left out

const blank = (): There => ({ state: "", seen: 0, name: "", kind: "", chats: [], conductor: null, update: null });

/** What is known of the computer at this address. */
export function at(url: string): There {
  let t = known.get(url);
  if (!t) known.set(url, (t = blank()));
  return t;
}

/** What it last said of itself (its hello, without the chats). Null before it has. */
export const hello = (url: string): Json | null => hellos.get(url) ?? null;

/** Every saved computer once, in the order they were saved: one install may be saved under two addresses, and then it goes by
 *  the one in use, else by one that answers. */
export function all(): Computer[] {
  const rank = (c: Computer) => (c.url === host.current() ? 2 : at(c.url).state === "online" ? 1 : 0), best = new Map<string, Computer>();
  for (const c of computers.saved()) {
    const same = c.machine || c.url, had = best.get(same);
    if (!had || rank(c) > rank(had)) best.set(same, c);
  }
  return [...best.values()];
}

/** …without the one this window talks to. */
export const list = (): Computer[] => all().filter((c) => c.url !== host.current());

/** What one goes by: the name given it here, its own, or its address while it hasn't said. */
export const nameOf = (c: Computer): string => computers.nameOf(c) || at(c.url).name || computers.hostName(c.url);

// ---------------------------------------------------------------- looking

export function start(h: OthersHost) {
  host = h;
  load();
  const now = () => { next.clear(); tick(); };
  window.addEventListener("focus", now);
  window.addEventListener("online", now);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) now(); });
  window.setInterval(tick, 1000);
}

/** Look at those whose turn it is. */
export function tick() {
  for (const c of list()) if ((next.get(c.url) ?? 0) <= Date.now()) void look(c.url);
}

/** Look at one now: how it stands. */
export function look(url: string): Promise<State> {
  const under = looking.get(url);
  if (under) return under;
  const it = ask(url).finally(() => {
    looking.delete(url);
    const off = at(url).state !== "online";
    next.set(url, Date.now() + (document.hidden ? (off ? WHILE_OFF_HIDDEN : EVERY_HIDDEN) : off ? WHILE_OFF : EVERY));
  });
  looking.set(url, it);
  return it;
}

async function ask(url: string): Promise<State> {
  const was = at(url), before = heard.has(url) ? was.chats : null;
  let said: Json | null = null, state: State = "online";
  // One that answered a moment ago is asked twice before it counts as gone: an answer does get lost on the way.
  for (let tries = was.state === "online" ? 2 : 1; !said && tries; tries--) {
    try { said = await computers.greet(url, true); }
    catch (e) { state = e instanceof Refused && [401, 403].includes(e.status) ? "refused" : "offline"; }
  }
  if (url === host.current() || !computers.saved().some((c) => c.url === url)) return state;  // talked to, or forgotten, meanwhile
  const sum = (t: There) => JSON.stringify([t.state, t.name, t.kind, t.update, t.chats, t.conductor]);
  const old = sum(at(url));
  if (said) {
    const had = hellos.get(url), last = Math.max(0, ...((had?.reminded ?? []) as Json[]).map((r) => r.at));
    if (had) for (const r of (said.reminded ?? []) as Json[]) if (r.at > last) host.reminded(url, r.text);
    hellos.set(url, { ...said, chats: undefined });
    heard.add(url);
    known.set(url, { state: "online", seen: Date.now(), name: said.name ?? "", kind: said.kind ?? "", chats: said.chats ?? [], conductor: said.conductor ?? null, update: said.update ?? null });
    host.looked(url, before, at(url).chats);
  } else at(url).state = state;
  if (sum(at(url)) !== old) { save(); host.changed(); }
  return at(url).state;
}

// ---------------------------------------------------------------- the one this window talks to

/** How the computer in use stands, as its own frames have it: what the list goes by once the window talks to another. */
export function keep(url: string, now: Partial<There>) {
  Object.assign(at(url), now);
  hellos.delete(url);  // it told its reminders itself: the next look only says which there have been
  if (now.state === "online") { heard.add(url); next.set(url, Date.now() + EVERY); }
  save();
}

/** A chat of another computer's was closed from here: it goes at once, and the next look says so too. */
export function drop(url: string, chat: string) {
  const t = at(url);
  t.chats = t.chats.filter((c) => c.chat !== chat);
  save();
}

export function forget(url: string) {
  for (const m of [known, next, looking, hellos] as Map<string, unknown>[]) m.delete(url);
  heard.delete(url);
  save();
}

// ---------------------------------------------------------------- kept for when one can't be reached

const KEEP = ["chat", "title", "source", "provider", "model", "effort", "folder", "workdir", "conductor", "project", "created", "updated"];
const KEEP_CONDUCTOR = ["chat", "home", "computers"];  // (how much needs the user there is only worth showing fresh)
let timer = 0;

export function save() {
  if (!timer) timer = window.setTimeout(flush, 2000);
}

function flush() {
  clearTimeout(timer);
  timer = 0;
  const own = host?.own();
  if (own) Object.assign(at(host.current()), own);
  const slim = (c: Json, keep = KEEP) => Object.fromEntries(keep.filter((k) => c[k]).map((k) => [k, c[k]]));
  const newest = (chats: Json[]) => [...chats].sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0)).slice(0, KEPT);
  const out = Object.fromEntries([...known].filter(([, t]) => t.seen).map(([url, t]) => [url, { seen: t.seen, name: t.name, kind: t.kind, chats: newest(t.chats).map((c) => slim(c)), conductor: t.conductor && slim(t.conductor, KEEP_CONDUCTOR) }]));
  try { localStorage.setItem(KEY, JSON.stringify(out)); } catch { /* full: they still last until the app closes */ }
}

function load() {
  let saved: Json = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}; } catch { /* start over */ }
  for (const [url, t] of Object.entries(saved)) {
    if (Array.isArray(t?.chats)) known.set(url, { ...blank(), seen: Number(t.seen) || 0, name: String(t.name ?? ""), kind: String(t.kind ?? ""), chats: t.chats, conductor: t.conductor ?? null });
    computers.called(url, at(url).name);
  }
}

window.addEventListener("pagehide", () => { if (timer) flush(); });
window.addEventListener("vision-web-signout", () => { clearTimeout(timer); timer = 0; known.clear(); hellos.clear(); });  // the next to sign in sees none of it
