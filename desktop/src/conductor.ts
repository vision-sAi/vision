// Conductor: the one chat that runs the rest. The server says how everything stands in one object (`hello.conductor`,
// then `conductor` frames), as items in four lists: what needs the user, what's at work, what waits in the background
// and what's done. This module keeps it, and draws its row over the sidebar and the cards under its replies; activity.ts
// draws the panel beside the chat. A server without it sends none, and nothing here shows.

import { Refused, isGone, mergeAgent } from "./http";
import { icon } from "./icons";
import { Json, el } from "./render";

export interface ConductorHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  /** What this window calls the computer it is connected to, "" when that is this very one. */
  connected: () => string;
  /** `i`: the item it was opened from. One Conductor may work on several computers, and the chat is then on the item's. */
  openChat: (chat: string, i?: Json) => void;
  /** Put an example into the message box, to be read over and sent. */
  write: (text: string) => void;
  /** What it stands at changed: the row, the panel and the tray follow. */
  changed: () => void;
  /** Its transcript again: a card was settled elsewhere, and the server knows how. */
  reload: () => void;
}

/** What to do with an item's page: opened by a card, drawn by the panel (activity.ts). */
interface Opener { item: (id: string, stub?: Json) => void; changes: (item: Json) => void }

let host: ConductorHost;
let opener: Opener;
let now: Json | null = null;
let offline = false;

const doing = new Map<string, string>();    // item → which of its buttons is at work ("merge", "option:Follow the phone")
const refused = new Map<string, { key: string; why: string; was: string }>(); // item → which didn't go through, and why
/** How something ended here, while the server hasn't said. It holds until the item moves on. */
const said = new Map<string, { how: string; was: string }>();
const typed = new Map<string, string>();    // item → an answer being written in words
const writing = new Set<string>();          // items whose box for that is open
const reopened = new Set<string>();         // put off, and taken up again here

export const setHost = (h: ConductorHost) => { host = h; };
export const setOpener = (o: Opener) => { opener = o; };

// ---------------------------------------------------------------- how it stands

export const on = (): boolean => !!now;
export const chat = (): string => now?.chat ?? "";
export const is = (id: string | null | undefined): boolean => !!id && id === now?.chat;

/** Where it lives (`home`), which needn't be the computer this window is connected to: linked, several computers have one
 *  Conductor between them. None: this Vision is older than that. */
export const home = (): Json | null => now?.home ?? null;
/** The computers it works on, the one it lives on first. None while that is the only one. */
export const computers = (): Json[] => now?.computers ?? [];
/** Its computer by name, "" when that is this very one. */
export const elsewhere = (): string => { const h = home(); return h && !h.here ? h.name : host.connected(); };
/** …and that name while the computer this window is connected to can't reach it. */
export const homeAway = (): string => { const h = home(); return h && !h.here && !h.online ? h.name || "Its computer" : ""; };
/** Nothing can be asked of it now: there is no connection, or none from there to where it lives. */
export const isOffline = (): boolean => offline || !!homeAway();

const cantReach = (name: string) => `${name} can't be reached right now`;
/** As the server says it, for a message or a request that won't get there. */
export const homeAwayText = (): string => `${cantReach(homeAway())}, and Conductor is there.`;

/** In place of its chat, when that can't be fetched from there. */
export function unreachable(): HTMLElement {
  const box = el("div", "cond-hello"), tile = el("span", "cond-tile big off");
  tile.append(icon("Waypoints", 30));
  box.append(tile, el("h2", "", `${homeAway()} can't be reached`),
    el("p", "", `Conductor lives on ${homeAway()}. Your chat with it shows here again once that computer is back, and nothing in it is lost.`));
  return box;
}

/** "studio", "studio and tank", "studio, tank and attic". */
export const listed = (names: string[]): string => names.length < 2 ? names[0] ?? "" : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/** An item as its kind is dealt with, those settled a moment ago left out. */
export function list(which: "needs" | "working" | "background" | "done"): Json[] {
  const all: Json[] = now?.[which] ?? [];
  if (which !== "needs") return all;
  const left = all.filter((i) => !settledAs(i));
  return [...left.filter((i) => !putOff(i)), ...left.filter(putOff)];
}

const itemIn = (all: Json | null, id: string): Json | undefined =>
  ["needs", "working", "background", "done"].flatMap((k) => (all?.[k] ?? []) as Json[]).find((i) => i.id === id);
export const live = (id: string): Json | undefined => itemIn(now, id);

/** "Not yet" was said of it. Whether that still holds is the server's to say. */
export const putOff = (i: Json): boolean => !!i.later;

/** Its work is being brought in, from here or anywhere else. */
export const merging = (i?: Json | null): boolean => i?.state === "working" && /^merging\b/i.test(i.line ?? "");

export function counts(): { needs: number; working: number } {
  if (!now) return { needs: 0, working: 0 };
  // The server's count, less what was dealt with here since it sent it.
  const since = ((now.needs ?? []) as Json[]).filter((i) => !i.later && settledAs(i)).length;
  return { needs: Math.max(0, (now.counts?.needs ?? 0) - since), working: now.counts?.working ?? 0 };
}

export const needsText = (n: number): string => (n ? `${n} need${n === 1 ? "s" : ""} you` : "");
export function summary(): string {
  const c = counts();
  return [needsText(c.needs), c.working && `${c.working} working`].filter(Boolean).join(" · ");
}

const stamp = (i?: Json) => (i ? JSON.stringify([i.state, i.at, i.text]) : "");
/** It isn't as it was then. While it is being merged that is still open: refused, it is back where it stood. */
const movedOn = (was: string, id: string): boolean => { const l = live(id); return !merging(l) && was !== stamp(l); };
/** How an item was settled here, while the server hasn't said: "Merged", "Put away". */
export function settledAs(i: Json): string {
  const s = said.get(i.id);
  if (s && live(i.id) && movedOn(s.was, i.id)) { said.delete(i.id); return ""; }
  return s?.how ?? "";
}
export const writingTo = (id: string): boolean => writing.has(id);

/** The server's word on everything; null: this Vision has no Conductor. */
export function take(next: Json | null) {
  const before = now;
  now = next?.chat ? next : null;
  if (!now || before?.chat !== now.chat) { for (const m of [doing, refused, said, typed] as Map<string, unknown>[]) m.clear(); writing.clear(); reopened.clear(); }
  if (!now) return;
  const open = new Set<string>(((now.needs ?? []) as Json[]).map((i) => i.id));
  const settled = before?.chat === now.chat ? ((before!.needs ?? []) as Json[]).filter((i) => !open.has(i.id)) : [];
  for (const m of [typed, writing, reopened]) for (const id of [...m.keys()]) if (!open.has(id) && !merging(live(id))) m.delete(id);
  // Why something didn't go through holds until it has moved on, or is tried again from somewhere else.
  for (const [id, r] of refused) if (movedOn(r.was, id) || merging(live(id)) && !merging(itemIn(before, id))) refused.delete(id);
  // Settled from another window or the phone: only the transcript's own copy of a card says how.
  if (settled.some((i) => !live(i.id) && !said.has(i.id) && document.querySelector(`.cond-card[data-id="${CSS.escape(i.id)}"]`))) host.reload();
}

/** Another computer is coming on: nothing of this one's is kept. */
export function forget() { take(null); }

export function setOffline(value: boolean) {
  if (offline === value) return;
  offline = value;
  refreshCards();
}

// ---------------------------------------------------------------- words

/** A line of the server's as a sentence. One that starts with a computer's name keeps it as it is written. */
export const sentence = (s: string) =>
  !s || [home()?.name, host.connected(), ...computers().map((c) => c.name)].some((n) => n && s.startsWith(n)) ? s : s[0].toUpperCase() + s.slice(1);

/** Its title, "" for a question that goes by its own first words: they're under it already. */
export const titleOf = (i: Json): string =>
  i.kind === "question" && String(i.text ?? "").startsWith(String(i.title ?? "").replace(/(…|\.\.\.)$/, "").trimEnd()) ? "" : i.title ?? "";

/** "Website: Login bug", and with several computers whose it is too: "Website · tank: Login bug". A question about no job
 *  goes by its place alone. */
export const nameOf = (i: Json): string => nameParts(i).map((p) => (typeof p === "string" ? p : p.textContent)).join("");

/** …to be shown: the computer's name is the quiet part of it. */
export function nameParts(i: Json): (string | HTMLElement)[] {
  const title = titleOf(i), on = i.computer ? [el("span", "cond-on", ` · ${i.computer}`)] : [];
  return i.place ? [i.place, ...on, ...(title ? [`: ${title}`] : [])] : [title || (i.kind === "question" ? "A question for you" : "Untitled"), ...on];
}

/** Its project and the computer that is on: "Website · tank". */
export const whereOf = (i: Json): string => [i.place, i.computer].filter(Boolean).join(" · ");

/** The line under its name. A question is its own line, and what is said beside the line isn't said in it too. */
export function lineOf(i: Json): string {
  if (i.kind === "question") return i.text || i.line;
  if (i.state === "usage" && i.next || i.state === "merge" && refusal(i.id, "merge") && notMerged(i)) return stateWord(i);
  return i.line || stateWord(i);
}

/** Its last merge didn't go through, from wherever that was asked. */
export const notMerged = (i: Json): boolean => i.state === "merge" && /^couldn't be merged/i.test(i.line ?? "");

/** Its state for the dot by it: green to merge, amber when it asks or couldn't finish, violet at work, else grey. */
export const toneOf = (i: Json): string =>
  i.state === "merge" ? "ready" : ["question", "asking", "failed"].includes(i.state) ? "ask" : i.state === "working" && !i.away ? "busy" : "idle";

export const stateWord = (i: Json): string => i.away && i.state === "working" ? "Out of reach" : ({
  merge: "Ready to merge", question: "Has a question for you", failed: "Couldn't finish", asking: "Waits for your answer", working: "Working",
  queued: "Waits its turn", usage: "Out of usage", watching: "Watching", scheduled: "Coming up", done: "Done", merged: "Merged", stopped: "Stopped",
} as Record<string, string>)[i.state] ?? "";

/** It got no answer, rather than a no. */
const unreached = (e: unknown): boolean => !(e instanceof Refused) && /error sending request|timed out|connection (closed|refused|reset)|Not paired/i.test(String(e));
const outOfReach = () => `Couldn't reach ${host.connected() || "Vision"}.`;

/** Why a request didn't go through, as a sentence. */
export function why(e: unknown): string {
  const text = String(e).replace(/^Error: /, "").replace(/^not (landed|merged): /i, "Not merged: ").trim();
  if (unreached(e)) return `${outOfReach()} Try again.`;
  if (isGone(e) && !/^Conductor /.test(text)) return "It isn't there any more.";  // (that Conductor itself is off or not up yet, it says)
  return sentence(/[.!?]$/.test(text) ? text : `${text}.`);
}

/** Why a page has nothing to show yet. It is fetched again by itself. */
export const notHere = (e: unknown): string => (unreached(e) ? `${outOfReach()} The rest shows here once it answers.` : why(e));

export function files(f: Json | null | undefined): HTMLElement | null {
  if (!f?.n) return null;
  const box = el("span", "cond-files");
  box.append(`${f.n} file${f.n === 1 ? "" : "s"}`);
  if (f.added) box.append(el("span", "add", `+${f.added}`));
  if (f.removed) box.append(el("span", "del", `−${f.removed}`));
  return box;
}

/** The mark before its name: another chat's is a bubble, the rest a dot in its state's colour. */
export function dot(i: Json): Element {
  if (i.kind === "chat") return icon("MessageSquare", 13);
  const d = el("span", "cond-dot");
  d.setAttribute("aria-hidden", "true");
  return d;
}

// ---------------------------------------------------------------- acting on an item

/** Which of its buttons is at work. Merged from the phone, it is Merge here as well. */
export const busy = (id: string): string => doing.get(id) ?? (merging(live(id)) && !refused.has(id) ? "merge" : "");
/** Why the last thing asked of it didn't go through; `key`: only if that was this button. */
export const refusal = (id: string, key = ""): string => { const r = refused.get(id); return r && (!key || r.key === key) ? r.why : ""; };

/** Do something with an item: its button turns while it goes, and a refusal stays by it in words. */
export async function act(i: Json, key: string, call: () => Promise<any>, how = ""): Promise<any> {
  if (doing.has(i.id)) return undefined;
  const before = stamp(live(i.id));
  doing.set(i.id, key);
  refused.delete(i.id);
  host.changed();
  let out: any;
  try {
    out = (await call()) ?? true;
    if (how) said.set(i.id, { how, was: stamp(live(i.id)) });
  } catch (e) {
    // The connection went while the work was being brought in: that goes on over there, and the next word on it says how it went.
    const l = live(i.id), goesOn = key === "merge" && merging(l) && unreached(e);
    if (!goesOn) refused.set(i.id, { key, why: why(e), was: merging(l) ? before : stamp(l) });
  }
  doing.delete(i.id);
  host.changed();
  return out;
}

const at = (i: Json) => `chats/${i.chat}/agents/${i.agent}`;
export const merge = (i: Json) => act(i, "merge", () => mergeAgent(host.http, at(i)), "Merged");
export const stop = (i: Json) => act(i, "stop", () => host.http("POST", `${at(i)}/stop`, undefined, {}));
export const close = (i: Json) => act(i, "close", () => host.http("POST", `${at(i)}/close`, undefined, {}), "Put away");
export const later = (i: Json) => {
  reopened.delete(i.id);
  return act(i, "later", async () => {
    await host.http("POST", "conductor/later", undefined, { id: i.id, on: true });
    // It has taken that in, and its next word on everything says so too. Until that comes, this is how things stand.
    const l = live(i.id);
    if (l && !l.later) { l.later = true; if (now?.counts) now.counts.needs = Math.max(0, (now.counts.needs ?? 0) - 1); }
    return true;
  });
};
export const again = (i: Json) => act(i, "again", () => host.http("POST", `${at(i)}/tell`, undefined, { text: "Try again: pick up where you left off and finish what you were asked to do." }), "Trying again");
const questionId = (i: Json) => encodeURIComponent(String(i.id).replace(/^question:/, ""));
export const dismiss = (i: Json) => act(i, "dismiss", () => host.http("POST", `conductor/questions/${questionId(i)}/dismiss`), "Closed");
/** A worker that stopped with a question of its own is told the answer; any other goes to Conductor. */
export async function answer(i: Json, text: string, key: string) {
  const to = i.kind === "job" ? `${at(i)}/tell` : `conductor/questions/${questionId(i)}/answer`;
  const ok = await act(i, key, () => host.http("POST", to, undefined, { text }), `Answered: ${text}`);
  if (ok) { typed.delete(i.id); writing.delete(i.id); }
  return ok;
}

/** What takes the computer an item is on. That can be away while Conductor isn't: the rest of its buttons still work, and so
 *  does putting away a job that hasn't begun there. */
const needsIt = (i: Json, key: string): boolean => !!i.away && (["merge", "changes", "stop", "again", "run", "pause", "drop", "chat"].includes(key)
  || (key === "close" && i.state !== "queued") || (i.kind === "job" && /^(option:|own$|words$)/.test(key)));

/** Why a button of its can't be used now, "" when it can. */
const offBecause = (i: Json, key: string): string =>
  offline ? "Not connected" : homeAway() ? cantReach(homeAway()) : needsIt(i, key) ? cantReach(i.computer || "Its computer") : "";

/** Said by an item whose computer is away, as the server words it. "" for a question, which Conductor itself takes the answer to. */
export const awayText = (i: Json): string =>
  !i.away || i.kind === "question" ? "" : i.line && i.line !== i.text && i.state !== "question" ? sentence(i.line) : `${cantReach(i.computer || "Its computer")}.`;

export function awayNote(i: Json): HTMLElement {
  const note = el("div", "cond-away");
  note.append(icon("Clock", 13), el("span", "", awayText(i)));
  return note;
}

/** A button that says what it is doing while it does it. */
export function button(i: Json, key: string, label: string, run: () => void, o: { cls?: string; going?: string; title?: string } = {}): HTMLButtonElement {
  const at = busy(i.id), mine = at === key;
  const b = el("button", "cond-btn" + (o.cls ? ` ${o.cls}` : "") + (mine ? " going" : ""), mine ? o.going ?? label : label) as HTMLButtonElement;
  b.type = "button";
  b.dataset.key = key;
  if (mine) { b.prepend(el("span", "cond-ring")); b.setAttribute("aria-busy", "true"); }
  const off = offBecause(i, key);
  b.disabled = !!at || !!off;
  b.title = off || (o.title ?? "");
  b.onclick = (e) => { e.stopPropagation(); run(); };
  return b;
}

/** What an item that waits for the user can be answered with: the same buttons on its card and on its page. */
export function choices(i: Json, o: { page?: boolean } = {}): HTMLElement[] {
  const row = el("div", "cond-acts"), out: HTMLElement[] = [row];
  const wait = () => { if (!putOff(i)) row.append(button(i, "later", "Not yet", () => later(i), { cls: "quiet", going: "Not yet", title: "Leave it for now. It stays in Activity" })); };
  if (i.state === "merge") {
    row.append(button(i, "merge", refusal(i.id, "merge") ? "Try again" : "Merge", () => merge(i), { cls: "go", going: "Merging…", title: "Bring its work into the folder" }),
      button(i, "changes", "See the changes", () => opener.changes(i)));
    wait();
  } else if (i.state === "failed") {
    if (i.agent) row.append(button(i, "again", "Try again", () => again(i), { cls: "lead", going: "Trying again…", title: "The worker picks up where it left off" }));
    if (!o.page && i.agent) row.append(button(i, "open", "See what happened", () => opener.item(i.id, i)));
    if (i.agent) row.append(button(i, "close", "Put it away", () => close(i), { cls: "quiet", going: "Putting it away…", title: "Done with it. Its work so far stays on its branch" }));
  } else if (i.state === "question") {
    const options: Json[] = i.options ?? [];
    const own = writing.has(i.id) || !options.length;
    // One that explains itself needs a line of its own; bare words sit side by side.
    const rows = options.some((x) => x.detail);
    row.classList.toggle("stacked", rows);
    options.forEach((x, n) => {
      const b = button(i, `option:${x.label}`, x.label, () => void answer(i, x.label, `option:${x.label}`), { cls: rows ? "option" : n ? "" : "lead" });
      if (rows && x.detail) b.append(el("span", "cond-detail", x.detail));
      row.append(b);
    });
    const tail = rows ? el("div", "cond-acts") : row;
    if (rows) out.push(tail);
    if (options.length) {
      const b = button(i, "own", "Something else", () => { own ? writing.delete(i.id) : writing.add(i.id); host.changed(); focusIn(i.id, own ? '[data-key="own"]' : ".cond-own textarea"); });
      b.setAttribute("aria-expanded", String(own));
      tail.append(b);
    }
    if (!putOff(i)) tail.append(button(i, "later", "Not yet", () => later(i), { cls: "quiet", going: "Not yet", title: "Leave it for now. It stays in Activity" }));
    if (i.kind === "job") tail.append(button(i, "close", "Put it away", () => close(i), { cls: "quiet", going: "Putting it away…", title: "Done with it. Its work so far stays on its branch" }));
    else if (o.page) tail.append(button(i, "dismiss", "Never mind", () => dismiss(i), { cls: "quiet", going: "Closing…", title: "Close the question without an answer" }));
    // With nothing to pick from, the box comes first and the rest under it.
    if (own) options.length ? out.push(ownWords(i)) : out.unshift(ownWords(i));
  } else if (i.state === "asking") {
    row.append(button(i, "chat", "Open the chat", () => host.openChat(i.chat, i), { cls: "lead" }));
    wait();
  }
  return out;
}

/** An answer in the user's own words. */
function ownWords(i: Json): HTMLElement {
  const form = el("form", "cond-own") as HTMLFormElement;
  const box = el("textarea") as HTMLTextAreaElement;
  box.rows = 1;
  box.placeholder = "Your answer";
  box.setAttribute("aria-label", `Your answer: ${i.text || nameOf(i)}`);
  box.value = typed.get(i.id) ?? "";
  const send = button(i, "words", "", () => form.requestSubmit(), { cls: "lead send" });
  if (busy(i.id) !== "words") send.append(icon("ArrowUp", 15));
  send.setAttribute("aria-label", "Send your answer");
  const sync = () => {
    typed.set(i.id, box.value);
    send.disabled = !box.value.trim() || !!busy(i.id) || !!offBecause(i, "words");
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 140)}px`;
  };
  box.disabled = !!busy(i.id);
  box.addEventListener("input", sync);
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
    else if (e.key === "Escape" && i.options?.length) { e.preventDefault(); e.stopPropagation(); writing.delete(i.id); host.changed(); focusIn(i.id, '[data-key="own"]'); }
  });
  form.onsubmit = (e) => { e.preventDefault(); const text = box.value.trim(); if (text && !offBecause(i, "words")) void answer(i, text, "words"); };
  form.append(box, send);
  requestAnimationFrame(sync);
  return form;
}

// ---------------------------------------------------------------- keeping the focus
// Cards and rows are drawn afresh as they change. Whoever was on one of their buttons stays there; when it has gone (the
// work was merged), they stay on what stands in its place, not at the top of the window.

export interface Held { id: string; key: string; from: number; to: number; inside: string }

export function holdFocus(): Held | null {
  const a = document.activeElement as HTMLElement | null, card = a?.closest<HTMLElement>("[data-id]");
  if (!a || !card || !(card.classList.contains("cond-card") || card.closest(".activity"))) return null;
  const t = a instanceof HTMLTextAreaElement ? a : null;
  return { id: card.dataset.id!, key: t ? "textarea" : a.dataset.key ?? "", from: t?.selectionStart ?? 0, to: t?.selectionEnd ?? 0, inside: card.closest(".activity") ? ".activity" : ".transcript" };
}

export function restoreFocus(h: Held | null) {
  if (!h || (document.activeElement && document.activeElement !== document.body && document.activeElement.isConnected)) return;
  const seen = (n?: Element | null) => !!n?.getClientRects().length;
  const cards = [...document.querySelectorAll<HTMLElement>(`${h.inside} [data-id="${CSS.escape(h.id)}"]`)].filter(seen).reverse();
  const what = h.key === "textarea" ? "textarea" : h.key && `[data-key="${CSS.escape(h.key)}"]`;
  const holds = what ? cards.find((c) => seen(c.querySelector(what))) : undefined, card = holds ?? cards[0];
  if (!card) return;
  const same = holds?.querySelector<HTMLElement>(what);
  const to = same && !(same as HTMLButtonElement).disabled ? same : card.querySelector<HTMLElement>(".cond-line") ?? card;
  if (to === card) card.tabIndex = -1;
  to.focus({ preventScroll: true });
  if (to instanceof HTMLTextAreaElement) to.setSelectionRange(h.from, h.to);
}

function focusIn(id: string, what: string) {
  const inPanel = !!document.activeElement?.closest(".activity");
  const all = [...document.querySelectorAll<HTMLElement>(`${inPanel ? ".activity" : ".transcript"} [data-id="${CSS.escape(id)}"] ${what}`)];
  (all[all.length - 1] ?? document.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"] ${what}`))?.focus();
}

// ---------------------------------------------------------------- the cards under its replies

const drawn = new WeakMap<HTMLElement, { copy: Json; sig: string }>();

/** A card as its reply carries it. It is drawn by refreshCards, and again whenever how it stands changes. */
export function card(copy: Json): HTMLElement {
  const box = el("div", "cond-card");
  box.dataset.id = copy.id;
  drawn.set(box, { copy, sig: "" });
  drawCard(box, false);
  return box;
}

/** Every card on screen, as things stand now. The same job reported on twice is dealt with where it came up last. */
export function refreshCards() {
  const all = [...document.querySelectorAll<HTMLElement>("#transcript .cond-card")];
  if (!all.length) return;
  const last = new Map(all.map((c) => [c.dataset.id, c]));
  const held = holdFocus();
  for (const c of all) drawCard(c, last.get(c.dataset.id) !== c);
  restoreFocus(held);
}

interface Stand { open: boolean; item: Json; text: string; glyph: "Check" | "X" | "Clock" | "ChevronDown" | "CircleAlert" | "ring"; live?: boolean }

/** How a card stands: from the server's live word when it has one, else from the reply's own copy. */
function standing(copy: Json, older: boolean): Stand {
  const now = live(copy.id), item = now ? { ...copy, ...now } : copy;
  if (copy.started) return underWay(copy, item, older);
  const here = settledAs(item);
  const line = (text: string, glyph: Stand["glyph"] = "Check"): Stand => ({ open: false, item, text, glyph });
  if (here) return line(here, here === "Trying again" ? "ring" : "Check");
  const waits = ["merge", "question", "failed", "asking"].includes(item.state), how: string = now?.settled || copy.settled;
  if (older && !how) return line("More on this below", "ChevronDown");
  if (how && (older || !(now && waits))) return line(how, /^(closed|stopped|put aside|no longer)/i.test(how) ? "X" : /^(merging|went back)/i.test(how) && item.state === "working" ? "ring" : "Check");
  if (waits) return putOff(item) && !reopened.has(copy.id) ? line("Not yet", "Clock") : { open: true, item, text: "", glyph: "Check" };
  if (["working", "queued", "usage"].includes(item.state)) return line(item.line || stateWord(item), item.state === "working" && !item.away ? "ring" : "Clock");
  return line(stateWord(item) || "Done", item.state === "stopped" ? "X" : "Check");
}

/** The card of a job where it was started: what it is on, for as long as it takes, and then how that ended. What there is
 *  to do about it stands under the reply that reports on it. */
function underWay(copy: Json, item: Json, older: boolean): Stand {
  const line = (text: string, glyph: Stand["glyph"]): Stand => ({ open: false, item, text, glyph });
  if (copy.settled) return line(copy.settled, /^(stopped|closed)/i.test(copy.settled) ? "X" : /^couldn't/i.test(copy.settled) ? "CircleAlert" : "Check");
  if (older) return line("More on this below", "ChevronDown");
  if (!["working", "queued", "usage"].includes(item.state)) return line(settledAs(item) || item.settled || stateWord(item) || "Done", item.state === "stopped" ? "X" : "Check");
  return { ...line(lineOf(item), item.state === "working" && !item.away ? "ring" : "Clock"), live: true };
}

/** "under a minute", "14 min", "1 h 5 min". */
export function lasted(since: number): string {
  const m = Math.floor((Date.now() / 1000 - since) / 60);
  return m < 1 ? "under a minute" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
}
window.setInterval(() => {
  for (const n of document.querySelectorAll<HTMLElement>("#transcript .cond-for")) {
    const text = lasted(Number(n.dataset.since));
    if (n.textContent !== text) n.textContent = text;
  }
}, 10000);

function drawCard(box: HTMLElement, older: boolean) {
  const d = drawn.get(box);
  if (!d) return;
  const s = standing(d.copy, older), i = s.item;
  const sig = JSON.stringify([s, busy(i.id), refusal(i.id), offline, homeAway(), writing.has(i.id)]);
  if (d.sig === sig) return;
  const was = d.sig ? box.classList.contains("open") || box.classList.contains("live") && !s.live : s.open;
  d.sig = sig;
  box.className = `cond-card tone-${toneOf(i)}` + (s.open ? " open" : s.live ? " live" : "") + (was && !s.open ? " settling" : "");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", `${nameOf(i)}: ${s.open ? stateWord(i) : s.text}`);
  if (s.open) {
    const head = el("div", "cond-head"), count = files(i.files), name = el("span", "cond-name");
    name.append(...nameParts(i));
    head.append(dot(i), name);
    if (count) head.append(count);
    box.replaceChildren(head);
    const held = !refusal(i.id) && notMerged(i) ? i.line : "", away = held ? "" : awayText(i), text = i.text || (held || away ? "" : lineOf(i));
    if (text) box.append(el("div", "cond-text", text));
    if (away) box.append(awayNote(i));
    if (refusal(i.id) || held) box.append(refusalLine(i.id, held || undefined));
    box.append(...choices(i));
    return;
  }
  // Settled: one quiet line, which still opens the job it was about.
  const line = el(i.agent ? "button" : "div", "cond-line");
  if (i.agent) (line as HTMLButtonElement).onclick = () => opener.item(i.id.startsWith("job:") ? i.id : `job:${i.chat}/${i.agent}`, i.id.startsWith("job:") ? i : undefined);
  else line.tabIndex = -1;
  const how = el("span", "cond-how", s.text), name = el("span", "cond-name");
  name.append(...nameParts(i));
  line.append(s.glyph === "ring" ? el("span", "cond-ring") : icon(s.glyph, 13), name, how);
  line.title = `${nameOf(i)}: ${s.text}`;
  if (s.live && i.since) {
    const long = el("span", "cond-for", lasted(i.since));
    long.dataset.since = String(i.since);
    how.before(long);
  }
  box.replaceChildren(line);
  if (s.text !== "Not yet") return;
  // Put off, not gone: what it came with is a click away.
  if (i.state === "merge") box.append(button(i, "merge", "Merge", () => merge(i), { cls: "small", going: "Merging…" }));
  else box.append(button(i, "reopen", i.state === "question" ? "Answer" : "Open", () => { reopened.add(i.id); refreshCards(); }, { cls: "small" }));
  if (refusal(i.id)) box.append(refusalLine(i.id));
}

// ---------------------------------------------------------------- how its jobs go, in its chat (vision/posted.py)

/** How much of that the user hears: "all", "points" or "end"; "" on a Vision from before it. */
export const jobUpdates = (): string => now?.updates ?? "";

const SHOWN = 4;  // of a row of them, the newest; the rest is a click away
const unfolded = new Set<string>();

/** Updates that came one after the other, each job's under its name. */
export function updates(list: Json[]): HTMLElement {
  const box = el("div", "posted"), first = `${list[0]?.agent}:${list[0]?.at}`;
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "How the work is going");
  const draw = () => {
    const more = list.length - SHOWN, all = more <= 1 || unfolded.has(first);  // (one alone is shown rather than counted)
    box.replaceChildren();
    if (more > 1) {
      const b = el("button", "posted-more");
      b.append(icon(all ? "ChevronDown" : "ChevronRight", 13), all ? "Show fewer" : `${more} earlier`);
      b.setAttribute("aria-expanded", String(all));
      b.onclick = () => { if (!unfolded.delete(first)) unfolded.add(first); draw(); box.querySelector<HTMLElement>(".posted-more")?.focus({ preventScroll: true }); };
      box.append(b);
    }
    let job: HTMLElement | null = null, of = "";
    for (const u of all ? list : list.slice(-SHOWN)) {
      if (!job || of !== u.agent) {
        of = u.agent;
        job = el("div", "posted-job");
        const name = el("button", "posted-name");
        name.append(...nameParts({ kind: "job", ...u }));
        name.title = "See what it is doing";
        const i = { ...u, id: `job:${u.chat}/${u.agent}`, kind: "job", state: "", line: "", text: "" };
        name.onclick = () => opener.item(i.id, i);
        job.append(name);
        box.append(job);
      }
      const line = el("div", `posted-line ${u.kind ?? "point"}`), at = new Date(u.at * 1000), time = el("time", "", at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })) as HTMLTimeElement;
      time.dateTime = at.toISOString();
      time.title = at.toLocaleString([], { weekday: "long", day: "numeric", month: "long", hour: "numeric", minute: "2-digit" });
      line.append(el("span", "", u.text), time);
      if (u.fresh) { line.classList.add("fresh"); delete u.fresh; }
      job.append(line);
    }
  };
  draw();
  return box;
}

export function refusalLine(id: string, text = refusal(id)): HTMLElement {
  const no = el("div", "cond-no");
  no.setAttribute("role", "alert");
  no.append(icon("CircleAlert", 14), el("span", "", text));
  return no;
}

// ---------------------------------------------------------------- its row, over everything in the sidebar

/** `of`: a Conductor of computers this window isn't talking to, as they last told of it; else the one it is. `on`: with more
 *  than one Conductor, whose this is. `off`: the computer it takes, while that can't be reached. */
export function drawRow(row: HTMLElement, o: { active: boolean; summary?: Json; unread: boolean; draft: boolean; of?: Json; on?: string; off?: string }) {
  row.hidden = !now && !o.of;
  if (row.hidden) return;
  const c = o.of ? { needs: o.of.counts?.needs ?? 0, working: o.of.counts?.working ?? 0 } : counts();
  const replying = !!o.summary?.busy && !o.summary?.background, asks = !!o.summary?.waiting, away = o.off || (o.of ? "" : homeAway());
  const needs = away ? "" : asks ? "Asks you something" : needsText(c.needs);
  const sub = away ? `${away} can't be reached` : [replying && "Replying", c.working && `${c.working} working`].filter(Boolean).join(" · ") || (needs ? "Nothing running" : "All quiet");
  const sig = JSON.stringify([o.active, sub, needs, o.unread, o.draft, o.on]);
  row.classList.toggle("active", o.active);
  if (row.dataset.sig === sig) return;
  row.dataset.sig = sig;
  const tile = el("span", "cond-tile"), text = el("span", "cond-row-text"), top = el("span", "cond-row-name", "Conductor"), under = el("span", "cond-row-sub");
  tile.append(icon("Waypoints", 17));
  if (o.on) top.append(el("span", "cond-row-on", o.on));
  if (o.unread) top.append(el("span", "dot unread-dot"));
  if (o.draft && !o.active) under.append(el("span", "chat-draft", "Draft"));
  under.append(sub);
  text.append(top, under);
  row.replaceChildren(tile, text);
  row.classList.toggle("unread", o.unread);
  if (needs) row.append(el("span", "cond-row-needs", needs));
  row.setAttribute("aria-label", [o.on ? `Conductor on ${o.on}` : "Conductor", needs, sub, o.unread && "unread reply", o.draft && "draft"].filter(Boolean).join(", "));
  if (o.active) row.setAttribute("aria-current", "page"); else row.removeAttribute("aria-current");
}

// ---------------------------------------------------------------- the first open

let places: { of: string; list: Json[] } = { of: "", list: [] };

/** What it is for, and a few things to ask. With places it knows, they're about one of the user's own. */
export function welcome(): HTMLElement {
  const box = el("div", "cond-hello"), tile = el("span", "cond-tile big"), tries = el("div", "cond-tries");
  tile.append(icon("Waypoints", 30));
  box.append(tile, el("h2", "", "Ask for anything"),
    el("p", "", "Conductor hands the work out, in any of your projects, checks what comes back, and tells you when something needs you."), tries);
  const fill = () => {
    const name = places.of === chat() ? places.list.find((p) => p.name)?.name : "";
    tries.replaceChildren(...[
      name ? `Where did we leave off in ${name}?` : "What have I been working on this week?",
      name ? `Run the tests in ${name} and fix what fails` : "Find a project of mine whose tests fail, and fix them",
      "Every weekday at 8, tell me what needs me",
    ].map((text) => {
      const b = el("button", "cond-try");
      b.append(el("span", "", text), icon("ArrowUp", 14));
      b.title = "Puts it in the message box";
      b.onclick = () => host.write(text);
      return b;
    }));
  };
  fill();
  if (places.of !== chat()) {
    const of = chat();
    host.http("GET", "conductor/places").then((l) => { places = { of, list: Array.isArray(l) ? l : [] }; if (box.isConnected && of === chat()) fill(); }).catch(() => {});
  }
  return box;
}
