// What a worker is doing and did, read from its own session (GET …/agents/{id}/session, vision/worklog.py): one that keeps
// its rows and follows them while somebody looks (`follow`), and the two ways they are drawn, the last few things it said
// with what it did then (`lately`), and the whole conversation as a chat has it (`talkView`, `sessionPage`). Activity's job
// page and an agent's own page both draw it from here.

import { Http, Refused } from "./http";
import { icon } from "./icons";
import { forget } from "./motion";
import { Json, Msg, Tool, callText, drawMsg, el, markdown, setNodes, stepsSummary, toolOf } from "./render";

/** A thing that was said, and the calls made under it. `n` is its place, which it keeps. */
export interface Row { n: number; role: "user" | "assistant" | "note"; text: string; at: number; rev: number; tools: Json[] }

const LOOK_MS = 2000;      // how often one at work is looked at again
const AGAIN_MS = 3000;     // no answer: asked again after this, then ever more rarely
const PAGE = 30;
const LATELY = 12;         // rows enough for the last three things it said
const NEAR_TOP = 400;      // this close to the top, what came before is fetched
const CLOCKS = 120;        // what two computers' clocks may differ by, in seconds

// ---------------------------------------------------------------- following one

export interface Session {
  /** What is held of it, one after the other, the newest last. A row that changed is another object. */
  rows: Row[];
  /** Goes up with every change, so a page knows when to draw. */
  version: number;
  /** null: not known yet. false: that Vision is older than this and can't tell. */
  can: boolean | null;
  error: unknown;
  /** The computer whose Vision can only tell the words, by name. */
  older: string;
  /** There is more before the first row held; it is being fetched; it couldn't be. */
  more: boolean;
  reaching: boolean;
  missed: unknown;
  /** The page is on screen and this is how things stand: `atIt`, it is working; `key`, what another look is due for. */
  sync: (atIt: boolean, key: string) => void;
  earlier: () => Promise<void>;
}

/** A Vision from before this answers 404, or 405 where the address leads to something else. */
const cantTell = (e: unknown): boolean => e instanceof Refused && (e.status === 404 || e.status === 405);

const settled = (r: Row): Row => (r.tools.every((t) => t.done) ? r : { ...r, tools: r.tools.map((t) => ({ ...t, done: true })) });

/** Keep a worker's rows, and while it works look for more every couple of seconds. `on`: somebody is looking. Not asked while
 *  nobody is, while the window is hidden or the connection is down. */
export function follow(o: { http: Http; base: string; brief?: boolean; on: () => boolean; offline: () => boolean; changed: () => void }): Session {
  const limit = o.brief ? LATELY : PAGE;
  let id = "", rev = 0, asking = false, due = true, atIt = false, as = "", timer = 0, notBefore = 0, fails = 0, start = 0;  // `start`: the first row there is to have
  // (the native side takes a query's values as text)
  const get = (which: Json): Promise<Json> => o.http("GET", `${o.base}/session`, Object.fromEntries(
    Object.entries({ limit, ...(o.brief ? { brief: 1 } : {}), ...which }).map(([k, v]) => [k, String(v)])));

  /** Put what came in its place. false: it doesn't join on to what is held, which then has to be fetched afresh. */
  function take(got: Json, part: boolean): boolean {
    const fresh: Row[] = (got.rows ?? []).map((r: Json) => ({ ...r, text: r.text ?? "", tools: r.tools ?? [] }) as Row), same = (got.session ?? "") === id;
    if (part) {
      if (!same || fresh.length >= limit) return false;
      const first = s.rows[0].n, rows = [...s.rows];
      for (const r of fresh) {
        const at = r.n - first;
        if (at > rows.length) return false;
        // One sent again as it was stays what it is, or everything drawn from it would be drawn anew each time.
        if (at >= 0 && JSON.stringify(rows[at]) !== JSON.stringify(r)) rows[at] = r;
      }
      s.rows = rows;
    } else {
      const keep = same && s.rows.length && fresh.length ? fresh[0].n - s.rows[0].n : 0;
      s.rows = keep > 0 && keep < s.rows.length ? [...s.rows.slice(0, keep), ...fresh] : fresh;
    }
    const total = got.total ?? Infinity;
    if (s.rows.length && s.rows[s.rows.length - 1].n >= total) s.rows = s.rows.filter((r) => r.n < total);  // a call under way may have had a row to itself
    if (o.brief) s.rows = s.rows.slice(-limit);
    if (!got.working) s.rows = s.rows.map(settled);
    if (!same) start = 0;
    id = got.session ?? "";
    rev = got.rev ?? 0;
    s.older = got.older ?? "";
    s.more = !!s.rows.length && s.rows[0].n > start;
    return true;
  }

  async function ask() {
    asking = true;
    due = false;
    const was = s.rows, stood = [s.can, s.error, s.older, s.more].join();
    try {
      const part = !!id && s.rows.length > 0;
      const got = await get(part ? { since: rev } : {});
      if (!take(got, part)) take(await get({}), false);
      s.can = true;
      s.error = null;
      fails = 0;
    } catch (e) {
      s.error = e;
      if (cantTell(e)) s.can = false;
      else { due = true; notBefore = Date.now() + Math.min(AGAIN_MS * 2 ** fails++, 30000); }
    }
    asking = false;
    if (was.length === s.rows.length && was.every((r, i) => r === s.rows[i]) && stood === [s.can, s.error, s.older, s.more].join()) return;  // nothing new
    s.version++;
    o.changed();
  }

  const look = () => {
    if (!o.on()) { clearInterval(timer); timer = 0; return; }  // (whoever looks again says so: `sync`)
    if (asking || document.hidden || o.offline() || s.can === false || Date.now() < notBefore) return;
    if (due || atIt) void ask();
  };

  const s: Session = {
    rows: [], version: 0, can: null, error: null, older: "", more: false, reaching: false, missed: null,
    sync: (now, key) => {
      if (now !== atIt || key !== as) due = true;
      atIt = now;
      as = key;
      // Another Vision may answer once it is back.
      if (o.offline()) { due = true; notBefore = fails = 0; if (s.can === false) s.can = null; }
      if (!timer) { if (!o.on()) return; timer = window.setInterval(look, LOOK_MS); due = true; }
      if (due) look();
    },
    earlier: async () => {
      if (s.reaching || !s.more || o.offline()) return;
      const first = s.rows[0].n, was = id;
      s.reaching = true;
      s.missed = null;
      s.version++;
      o.changed();
      let got: Json | null = null;
      try { got = await get({ before: first }); } catch (e) { s.missed = e; }
      s.reaching = false;
      if (got && id === was && s.rows[0]?.n === first) {
        const before: Row[] = got.session === id ? got.rows ?? [] : [];
        if (before.length && before[before.length - 1].n === first - 1) s.rows = [...before, ...s.rows]; else start = first;
        s.more = s.rows[0].n > start;
        if (got.session !== id) due = true;
      }
      s.version++;
      o.changed();
    },
  };
  return s;
}

/** What it said with the calls under it: a row without words goes on from the one before. */
function things(rows: Row[]): Row[][] {
  const out: Row[][] = [];
  for (const r of rows) {
    const last = out[out.length - 1];
    if (r.role === "assistant" && !r.text && last?.[0].role === "assistant") last.push(r); else out.push([r]);
  }
  return out;
}

const callsOf = (thing: Row[]): Tool[] => thing.flatMap((r) => r.tools.map((t) => ({ ...toolOf(t), at: r === thing[0] ? t.at : undefined })));

// ---------------------------------------------------------------- the last of it, in a few lines

const SAID = 3, CALLS = 3;

/** The last things it said, each with a line on what it did then; under the newest, while it is at it, its last calls by name. */
export function lately(rows: Row[], atIt: boolean): HTMLElement[] {
  let said = things(rows).filter((t) => t[0].role === "assistant");
  if (!atIt && said.length && !said[said.length - 1].some((r) => r.tools.length)) said = said.slice(0, -1);  // its report, which the page has
  if (said.length > 1 && !said[0][0].text) said = said.slice(1);  // (what this goes on from isn't held)
  said = said.slice(-SAID);
  return said.map((thing, i) => {
    const box = el("div", "act-thing"), calls = callsOf(thing), now = atIt && i === said.length - 1;
    if (now) box.classList.add("now");
    if (thing[0].text) { const words = markdown(thing[0].text); words.classList.add("act-words"); box.append(words); }
    if (calls.length) box.append(el("div", "act-did", stepsSummary(calls, [])));
    if (now) for (const t of calls.slice(-CALLS)) {
      const r = el("div", "act-call" + (t.done ? t.isError ? " failed" : "" : " now"));
      r.append(t.done ? icon(t.isError ? "CircleAlert" : "Check", 13) : el("span", "cond-ring"), el("span", "", callText(t)));
      box.append(r);
    }
    return box;
  });
}

/** What opens all of it. */
export function wholeSession(open: () => void): HTMLElement {
  const b = el("button", "cond-btn act-whole");
  b.dataset.key = "session";
  b.append(icon("MessageSquare", 14), el("span", "", "See the whole session"), icon("ChevronRight", 14));
  b.onclick = open;
  return b;
}

/** That computer's Vision can only tell what was said. */
export const olderNote = (name: string) => el("p", "act-dim act-older", `Update Vision on ${name} to see each step.`);

// ---------------------------------------------------------------- all of it, as a conversation

/** `taken`: it is in its session by now. */
export interface Told { text: string; state: "sending" | "told"; at: number; taken?: boolean }

/** Mark what it has taken in: a page that holds only the last rows won't see that again. */
export function takeIn(words: Told[], rows: Row[]) {
  const said = rows.filter((r) => r.role === "user");
  for (const t of words) t.taken ||= said.some((r) => r.text.includes(t.text) && (r.at ? r.at > t.at - CLOCKS : r.n > 0));
}

interface ViewOptions {
  /** What opens the conversation, folded away under this; "" where the page shows what was asked itself. */
  asked: string;
  /** What was said to it from here, which shows until it has taken it in. */
  told?: () => Told[];
  /** Why there is nothing to show yet, in words. */
  say: (e: unknown) => string;
}

/** A session's conversation in `scroller`, which goes along with what is new only while it stands at its end. */
export function talkView(s: Session, scroller: HTMLElement, o: ViewOptions) {
  const box = el("div", "session"), before = el("button", "link-btn session-before") as HTMLButtonElement, list = el("div", "session-rows"), tail = el("div", "session-tail");
  let drawn = new Map<number, { rows: Row[]; node: HTMLElement }>(), first = -1, began = false, tailSig = "";
  box.append(before, list, tail);
  scroller.classList.add("session-scroll");
  before.onclick = () => void s.earlier();
  const reach = () => { if (s.more && !s.reaching && !s.missed && box.isConnected && scroller.scrollTop < NEAR_TOP) void s.earlier(); };
  scroller.addEventListener("scroll", reach, { passive: true });

  function nodeOf(thing: Row[]): HTMLElement | null {
    const r = thing[0];
    if (r.role === "user" && r.n === 0) {
      if (!o.asked) return null;
      const fold = el("details", "session-asked"), sum = el("summary", "");
      sum.append(icon("ChevronRight", 13), o.asked);
      fold.append(sum, markdown(r.text));
      return fold;
    }
    const m: Msg = { role: r.role, text: r.text, tools: callsOf(thing), agents: [] };
    return drawMsg(m);
  }

  /** What was told it and isn't in its session yet. One from before the first row held has long been taken in. */
  function waiting(): Told[] {
    const said = s.rows.filter((r) => r.role === "user");
    return (o.told?.() ?? []).filter((t) => {
      const i = said.findIndex((r) => r.text.includes(t.text) && (r.at ? r.at > t.at - CLOCKS : r.n > 0));
      if (i >= 0) { said.splice(i, 1); return false; }
      return !s.more || s.rows[0].at <= t.at;
    });
  }

  /** `status`: the quiet line at its end, "" for none. `atIt`: that line says it works. */
  function draw(status: string, atIt: boolean) {
    const below = scroller.scrollHeight - scroller.scrollTop, stays = began && below - scroller.clientHeight > 60;
    const held = document.activeElement as HTMLElement | null, was = drawn;
    if (!began && s.rows.length) forget();  // it is new here, whatever the same steps said when they were last seen
    drawn = new Map();
    const nodes: HTMLElement[] = [];
    for (const thing of things(s.rows)) {
      const key = thing[0].n, old = was.get(key);
      if (old && old.rows.length === thing.length && old.rows.every((r, i) => r === thing[i])) { drawn.set(key, old); nodes.push(old.node); continue; }
      const node = nodeOf(thing);
      if (!node) continue;
      // What was pressed in it goes on being where the keyboard is.
      const at = old?.node.contains(held) ? [...old.node.querySelectorAll("button")].indexOf(held as HTMLButtonElement) : -1;
      drawn.set(key, { rows: thing, node });
      nodes.push(node);
      if (at >= 0) queueMicrotask(() => node.querySelectorAll("button")[at]?.focus({ preventScroll: true }));
    }
    setNodes(list, nodes);

    before.hidden = !s.more;
    before.disabled = s.reaching;
    before.textContent = s.reaching ? "Loading…" : s.missed ? "Couldn't load what came before. Try again" : "Show what came before";

    const words = waiting(), bare = !nodes.length && !words.length;
    const empty = !bare || s.rows.length ? "" : s.can && atIt ? "Nothing yet. It is just starting." : s.error && !s.can ? o.say(s.error) : status ? ""
      : s.can === null ? "Loading…" : "Its session isn't kept any more.";
    const running = !!s.rows[s.rows.length - 1]?.tools.some((t) => !t.done), line = empty && atIt ? "" : status;
    const sig = JSON.stringify([words, empty, line, atIt, running, s.older]);
    if (sig !== tailSig) {
      tailSig = sig;
      tail.replaceChildren(...words.map((t) => {
        const m = drawMsg({ role: "user", text: t.text, tools: [], agents: [] });
        m.classList.add("queued");
        m.append(el("small", "session-told", t.state === "sending" ? "Sending…" : atIt ? "Told. It takes this in at its next step" : "Told"));
        return m;
      }));
      if (s.older) tail.append(olderNote(s.older));
      if (empty) tail.append(el("p", "act-dim session-empty", empty));
      if (line) {
        const at = el("div", "status");
        if (atIt && !running) at.append(el("span", "spark"));  // (a call under way turns already)
        at.append(el("span", "", line));
        tail.append(at);
      }
    }
    box.classList.toggle("working", atIt);

    const top = s.rows[0]?.n ?? -1;
    // What came before is put in above without moving what is being read.
    if (began && top >= 0 && first > top) scroller.scrollTop = scroller.scrollHeight - below;
    else if (!stays) scroller.scrollTop = scroller.scrollHeight;
    first = top;
    if (s.rows.length) began = true;
    reach();
  }
  return { box, draw, end: () => scroller.removeEventListener("scroll", reach) };
}

export interface SessionPage { close: () => void; refresh: () => void; talk: Session }

/** The whole session as a page over the chat. Its owner calls `refresh` whenever something changed, which `changed` tells it. */
export function sessionPage(o: ViewOptions & {
  http: Http; base: string; title: (string | Node)[]; label: string;
  offline: () => boolean;
  /** How it stands: at work or not, what another look is due for, the line under its name, and the one at its end. */
  stand: () => { atIt: boolean; key: string; sub: string; status: string };
  /** What stands at its foot. */
  foot?: HTMLElement;
  changed: () => void;
  closed: () => void;
}): SessionPage {
  const box = el("section", "thread-page session-page"), top = el("header", "thread-heading"), titles = el("div", "thread-titles"), title = el("h2"), sub = el("div", "dim small");
  const back = el("button", "icon-btn thread-back"), body = el("div", "thread-body");
  box.setAttribute("aria-label", o.label);
  back.append(icon("ChevronRight", 20));
  back.title = "Back (Esc)";
  back.setAttribute("aria-label", "Back");
  title.append(...o.title);
  titles.append(title, sub);
  top.append(back, titles);
  const talk = follow({ http: o.http, base: o.base, on: () => box.isConnected, offline: o.offline, changed: o.changed }), view = talkView(talk, body, o);
  body.append(view.box);
  box.append(top, body);
  if (o.foot) { const foot = el("div", "session-foot"); foot.append(o.foot); box.append(foot); }
  document.getElementById("main")!.append(box);
  const close = () => { view.end(); box.remove(); o.closed(); };
  back.onclick = close;
  box.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } };
  body.tabIndex = -1;  // so that the arrows and Page Up go through it from the start
  body.focus({ preventScroll: true });
  return { close, talk, refresh: () => {
    const now = o.stand();
    if (sub.textContent !== now.sub) sub.textContent = now.sub;
    talk.sync(now.atIt, now.key);
    view.draw(now.status, now.atIt);
  } };
}
