// Activity, the panel beside Conductor's chat: what needs the user, what's at work, what waits in the background and what's
// done, and behind each row its page: a job's brief, what it is doing, its report and a box to tell it something; a question's answers;
// a reminder's or a watch's times. It folds away where the chat would get too narrow, and opens over it then. How things
// stand comes from conductor.ts; an agent's steps and report from its chat's `crew` (vision/crew.py), as everywhere.

import { clock, fillChanges, noChanges, sleepBanner, span, whenAt } from "./agents";
import * as conductor from "./conductor";
import { isFinal, isGone } from "./http";
import { icon } from "./icons";
import { Json, el, markdown, setNodes as set } from "./render";
import { nextText, repeatText } from "./schedules";
import { Session, Told, follow, lately, olderNote, sessionPage, takeIn, wholeSession } from "./session";

export interface ActivityHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  toast: (text: string) => void;
  /** Conductor's chat is the page on screen. */
  onScreen: () => boolean;
  /** Its chat has nothing said in it yet, as far as is known. */
  blank: () => boolean;
  /** An agent as its chat's summary has it, step by step. */
  crew: (chat: string, agent: string) => Json | undefined;
  chatTitle: (chat: string) => string;
  /** `i`: the item it was opened from, whose computer the chat is on. */
  openChat: (chat: string, i?: Json) => void;
  openComing: () => void;
  openUsage: () => void;
  /** What this window calls the computer it is connected to, "" when that is this very one. */
  connected: () => string;
  /** `i` is another computer's than the one the window is connected to. */
  onOther: (i: Json) => boolean;
  /** `http` to the computer `i` is on, if this window knows that one. */
  httpAt: (i: Json, method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  /** The computers this window knows that Conductor could work on too, by name. */
  more: () => string[];
  /** To where that is set up. */
  openLinking: () => void;
}

interface Page {
  id: string;
  box: HTMLElement;
  foot: HTMLElement;
  /** Draw what changed; false: what it was about is gone. */
  refresh: () => boolean;
}

const ROOM = 780;        // what the chat and the panel need between them; with less, the panel folds away
const DONE_SHOWN = 6;

let host: ActivityHost;
let wanted = localStorage.getItem("activity-panel") !== "closed";  // beside the chat, where there's room
let visit = false;       // opened by hand, over the chat or though it is kept closed: until it is closed or the chat is left
let shown = false;
let here = false;
let bare = false;        // …and is empty
let page: Page | null = null;
let from: { id: string; at: number } | null = null; // the row a page was opened from, and how far down the list was
let moreDone = false;
let unreachable = false; // offline for more than a moment
let offlineTimer = 0;
let overPage: { close: () => void; refresh: () => void; job?: string; talk?: Session } | null = null; // over the chat: a job's changes, or the whole session of `job`
const rows = new Map<string, { box: HTMLElement; sig: string }>();
const told = new Map<string, Told[]>();                                        // job → what was said to it in this window
const tells = new Map<string, string>();                                       // job → what is being typed to it

const $ = (id: string) => document.getElementById(id)!;
let head: HTMLElement, body: HTMLElement, foot: HTMLElement, listBox: HTMLElement;

// ---------------------------------------------------------------- the panel itself

const roomy = () => $("app").clientWidth - (document.documentElement.classList.contains("collapsed") ? 0 : 300) >= ROOM;
const nothing = () => (["needs", "working", "background", "done"] as const).every((k) => !conductor.list(k).length);
export const isShown = (): boolean => shown;

export function init(h: ActivityHost) {
  host = h;
  const panel = $("activity");
  head = el("header", "act-head");
  body = el("div", "act-body");
  foot = el("footer", "act-foot");
  listBox = el("div", "act-list");
  panel.append(head, body, foot);
  panel.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    e.preventDefault(); // or it would stop the reply too
    if (page) back(); else if (!roomy()) hide(); else $("input").focus();
  });
  panel.addEventListener("pointermove", () => { aimed = Date.now(); });
  panel.addEventListener("pointerleave", () => { aimed = 0; });
  $("activity-btn").onclick = () => { show(); focusTitle(); };
  // Over the chat it is a menu of sorts: a click anywhere else puts it away.
  document.addEventListener("pointerdown", (e) => {
    if (shown && !roomy() && !(e.target as HTMLElement).closest("#activity, #activity-btn, .cond-card, .popover, .sheet")) hide(false);
  });
  new ResizeObserver(() => place()).observe($("app"));
  window.setInterval(() => { if (shown) refresh(); }, 15000); // the times move on
  conductor.setOpener({ item: open, changes: openChanges });
}

/** Whether the panel is on screen, and where: beside the chat, or over it. */
export function place() {
  const was = shown, before = here, room = roomy();
  here = conductor.on() && host.onScreen();
  if (!here) { visit = false; page = null; overPage?.close(); }
  // A Conductor nobody has said anything to has nothing to show beside it yet: it comes with the first message.
  const empty = here && host.blank() && nothing(), still = before !== here || (empty && !bare);
  bare = empty;
  const beside = here && room && (visit || (wanted && !empty));
  shown = beside || (here && !room && visit);
  const root = document.documentElement;
  // It slides when it is opened or put away, not each time a chat is picked.
  if (still) { root.classList.add("activity-still"); setTimeout(() => root.classList.remove("activity-still"), 60); }
  root.classList.toggle("activity-beside", beside);
  root.classList.toggle("activity-over", shown && !beside);
  $("activity").inert = !shown;
  drawButton();
  if (shown && (!was || !before)) draw();
}

function drawButton() {
  const b = $("activity-btn");
  b.hidden = !here || shown;
  if (b.hidden) return;
  const c = conductor.counts(), text = conductor.needsText(c.needs) || (c.working ? `${c.working} working` : "Activity");
  b.classList.toggle("ask", !!c.needs);
  const sig = text;
  if (b.dataset.sig === sig) return;
  b.dataset.sig = sig;
  b.replaceChildren(el("span", "", text), icon("PanelRight", 16));
  b.setAttribute("aria-label", text === "Activity" ? "Show Activity" : `Show Activity: ${conductor.summary()}`);
  b.title = "Show Activity";
}

export function show() {
  visit = true;
  if (roomy()) { wanted = true; localStorage.setItem("activity-panel", "open"); }
  place();
}

/** Put it away. `refocus`: whoever was in it goes on in the message box. */
export function hide(refocus = true) {
  const inside = $("activity").contains(document.activeElement);
  if (roomy()) { wanted = false; localStorage.setItem("activity-panel", "closed"); }
  visit = false;
  page = null;
  place();
  if (refocus && inside) $("input").focus();
}

/** Escape, pressed outside it: over the chat it goes first. */
export function escape(): boolean {
  if (!shown || roomy()) return false;
  hide();
  return true;
}

function focusTitle() { $("activity").querySelector<HTMLElement>("h2")?.focus({ preventScroll: true }); }

/** Another computer, or none: whatever was open was about the last one. */
export function forget() {
  page = null; from = null; visit = false; moreDone = false;
  rows.clear(); told.clear(); tells.clear(); heard = null;
  overPage?.close();
}

export function setOffline(value: boolean) {
  clearTimeout(offlineTimer);
  // A connection that drops for a second isn't worth a word.
  if (value) offlineTimer = window.setTimeout(() => { unreachable = true; refresh(); }, 1500);
  else unreachable = false;
  refresh();
}

let aimed = 0;           // when the pointer last moved over it: rows hold still then, so a click lands where it was aimed
let waiting = 0;
let waitingSince = 0;
/** Something changed. While the pointer is on its way to a button, the list waits a moment before it moves. */
export function changed() {
  announce();
  place();
  if (!shown) { overPage?.refresh(); return; }
  if (!page && Date.now() - aimed < 500 && Date.now() - (waitingSince || Date.now()) < 2500) {
    waitingSince ||= Date.now();
    clearTimeout(waiting);
    waiting = window.setTimeout(changed, 200);
    return;
  }
  waitingSince = 0;
  refresh();
}

/** What came to need the user since the last look, said aloud by a screen reader wherever it is. */
let heard: Set<string> | null = null;
function announce() {
  const open = conductor.list("needs").filter((i) => !conductor.putOff(i));
  const fresh = heard && conductor.on() ? open.filter((i) => !heard!.has(`${i.id}/${i.state}`)) : [];
  heard = conductor.on() ? new Set(open.map((i) => `${i.id}/${i.state}`)) : null;
  if (fresh.length) $("activity-says").textContent = fresh.map((i) => `${conductor.nameOf(i)}: ${conductor.stateWord(i)}.`).join(" ");
}

/** Something was done here: that shows at once. */
export function refresh() {
  overPage?.refresh();
  if (shown) draw();
}

function draw() {
  const held = conductor.holdFocus(), inside = $("activity").contains(document.activeElement);
  if (page && !page.refresh()) { back(false); return; }
  drawHead();
  if (page) {
    set(body, [page.box]);
    set(foot, [page.foot]);
  } else {
    drawList();
    const fresh = body.firstElementChild !== listBox;
    set(body, [listBox]);
    set(foot, []);
    if (fresh && from) body.scrollTop = from.at;
  }
  foot.hidden = !page || ![...page.foot.querySelectorAll("button, textarea")].some((n) => [null, foot].includes(n.closest("[hidden]")));
  conductor.restoreFocus(held);
  // What was pressed has gone, and nothing stands in its place: on the page still, where Escape is the panel's.
  if (inside && (!document.activeElement || document.activeElement === document.body)) focusTitle();
}

let headSig = "";
function drawHead() {
  const sig = JSON.stringify([!!page, page ? "" : conductor.summary(), roomy()]);
  if (sig === headSig && head.firstChild) return;
  const focused = head.contains(document.activeElement) ? (document.activeElement as HTMLElement).dataset.key : undefined;
  headSig = sig;
  const close = el("button", "icon-btn act-hide");
  close.append(icon("PanelRight", 16));
  close.title = "Hide Activity";
  close.setAttribute("aria-label", "Hide Activity");
  close.dataset.key = "hide";
  close.onclick = () => hide();
  if (page) {
    const b = el("button", "act-back");
    b.dataset.key = "back";
    b.append(icon("ChevronLeft", 16), el("span", "", "Activity"));
    b.title = "Back to Activity (Esc)";
    b.onclick = () => back();
    head.replaceChildren(b, close);
  } else {
    const title = el("h2", "", "Activity");
    title.tabIndex = -1;
    head.replaceChildren(title, el("span", "act-sum", conductor.summary()), close);
  }
  if (focused) head.querySelector<HTMLElement>(`[data-key="${focused}"]`)?.focus();
}

// ---------------------------------------------------------------- the list

function section(key: string, title: string, nodes: HTMLElement[], extra?: HTMLElement): HTMLElement {
  let r = rows.get(`section/${key}`);
  if (!r) {
    const box = el("section", `act-section of-${key}`), line = el("div", "act-section-head"), name = el("h3", "", title);
    name.id = `act-${key}`;
    box.setAttribute("aria-labelledby", name.id);
    line.append(name);
    if (extra) line.append(extra);
    box.append(line, el("div", "act-rows"));
    rows.set(`section/${key}`, (r = { box, sig: "" }));
  }
  set(r.box.lastElementChild as HTMLElement, nodes);
  return r.box;
}

/** A row, made once and drawn again only when what it shows did change. */
function row(key: string, i: Json, cls: string, what: unknown, fill: (box: HTMLElement) => void): HTMLElement {
  let r = rows.get(key);
  if (!r) { const box = el("div"); box.dataset.id = i.id; rows.set(key, (r = { box, sig: "" })); }
  const sig = JSON.stringify([cls, what, conductor.isOffline(), conductor.homeAway()]);
  if (r.sig !== sig) { r.sig = sig; r.box.className = cls; r.box.replaceChildren(); fill(r.box); }
  return r.box;
}

/** How long since: "now", "6m", "2h", "3d". */
function since(ts: number): string {
  const s = Date.now() / 1000 - ts;
  return !ts ? "" : s < 60 ? "now" : s < 3600 ? `${Math.floor(s / 60)}m` : s < 86400 ? `${Math.floor(s / 3600)}h` : `${Math.floor(s / 86400)}d`;
}

function name(i: Json): HTMLElement {
  const box = el("span", "act-name");
  const own = conductor.titleOf(i) || (i.kind === "question" ? "A question" : "Untitled");
  const on = i.computer ? [el("span", "cond-on", ` · ${i.computer}`)] : [];
  if (i.place) box.append(el("b", "", i.place), ...on, " ", el("span", "act-own", own));
  else box.append(el("b", "", own), ...on);
  return box;
}

/** What needs the user, or is at work: two lines, with Merge on the row when that is all it waits for. */
function bigRow(i: Json, which: string): HTMLElement {
  const off = conductor.putOff(i), no = conductor.refusal(i.id), going = conductor.busy(i.id);
  const when = i.state === "usage" && i.next ? whenAt(i.next) : i.state === "queued" ? "" : which === "working" ? since(i.began || i.at) : since(i.at);
  const line = [!i.mine && i.kind !== "chat" && i.chat_title && `In “${i.chat_title}”`, off && "Not yet", conductor.lineOf(i)].filter(Boolean).join(" · ");
  const merge = i.state === "merge" && !!i.agent;
  return row(`${which}/${i.id}`, i, `act-row tone-${conductor.toneOf(i)}` + (off ? " off" : ""), [i.place, i.computer, i.title, line, when, merge, no, going, i.kind, !!i.away], (box) => {
    const b = el("button", "act-open");
    b.dataset.key = "open";
    b.append(conductor.dot(i), name(i), el("span", "act-when", merge ? "" : when), el("span", "act-line", line));
    b.title = conductor.nameOf(i);
    b.onclick = () => openFrom(i);
    box.append(b);
    if (merge) box.append(conductor.button(i, "merge", "Merge", () => void conductor.merge(i), { cls: off ? "small" : "go small", going: "Merging…", title: "Bring its work into the folder" }));
    if (no && merge) box.append(conductor.refusalLine(i.id));  // (the rest have their button, and so their refusal, on their page)
  });
}

const slimGlyph = (i: Json) => icon(i.kind === "watch" ? "Eye" : i.kind === "reminder" ? "Bell" : i.kind === "prompt" ? "Clock" : i.state === "stopped" ? "X" : "Check", 14);

/** What waits in the background, or is done: a line. */
function slimRow(i: Json, which: string): HTMLElement {
  const when = which === "done" ? clock(i.at) : i.state === "watching" ? "watching" : i.next ? whenAt(i.next) : "";
  const own = i.title || i.line, text = which === "done" ? conductor.nameOf(i) : [own, i.computer].filter(Boolean).join(" · ");
  return row(`${which}/${i.id}`, i, "act-slim", [text, when, i.state, i.kind], (box) => {
    const b = el("button", "act-open"), name = el("span", "act-name");
    name.append(...(which === "done" ? conductor.nameParts(i) : [own, i.computer ? el("span", "cond-on", ` · ${i.computer}`) : ""]));
    b.dataset.key = "open";
    b.append(slimGlyph(i), name, el("span", "act-when", when));
    b.title = [text, i.line].filter(Boolean).join("\n");
    b.onclick = () => openFrom(i);
    box.append(b);
  });
}

function note(cls: string, glyph: "Moon" | "Gauge" | "CircleAlert", text: string, more?: HTMLElement): HTMLElement {
  const box = el("div", `act-note ${cls}`);
  box.setAttribute("role", "status");
  const words = el("span", "", text);
  if (more) words.append(" ", more);
  box.append(icon(glyph, 15), words);
  return box;
}

/** Why nothing moves: no connection (to the computer the window talks to, or from there to where Conductor lives), a plan
 *  that is used up, a computer that slept. */
function notes(): HTMLElement[] {
  const out: HTMLElement[] = [], where = host.connected(), home = conductor.home();
  if (unreachable) {
    const cut = where ? `Can't reach ${where}.` : "Vision isn't answering.";
    out.push(note("off", "CircleAlert", home && !home.here ? `${cut} This is how things stood. Conductor is on ${home.name} and goes on there.`
      : `${cut} This is how things stood.${where ? " If it is asleep, its work goes on when it wakes." : ""}`));
  } else if (conductor.homeAway()) out.push(note("off", "CircleAlert", `${conductor.homeAwayText()} This is how things stood.`));
  const stuck = conductor.list("working").filter((i) => i.state === "usage"), next = Math.min(...stuck.map((i) => i.next || Infinity));
  if (stuck.length && !unreachable) {
    const see = el("button", "link-btn", "See usage");
    see.onclick = () => host.openUsage();
    out.push(note("usage", "Gauge", `Out of usage${Number.isFinite(next) ? ` until ${whenAt(next)}` : ""}. ${stuck.length === 1 ? "One job waits and goes on by itself" : `${stuck.length} jobs wait and go on by themselves`}.`, see));
  }
  const slept = sleepBanner(true, where || "This computer", refresh);
  if (slept) out.push(slept);
  return out;
}

// ---------------------------------------------------------------- letting it work on the user's other computers

// What became of the offer: "seen", it was looked into once, and only Activity still has it; "no", it was put away.
const OFFER_KEY = "conductor-offer";

/** Nor is it offered to someone who just unlinked a computer. Settings keeps its own way to it. */
export function offerNoMore() { localStorage.setItem(OFFER_KEY, "no"); refresh(); }

/** Someone had a look at where it is set up: the line in the sidebar has done its work. */
export function offerSeen() { if (!localStorage.getItem(OFFER_KEY)) localStorage.setItem(OFFER_KEY, "seen"); }

/** The computers it could be offered for, by name: none on a Vision that can't do this, or once it was put away. */
export const offered = (): string[] => (conductor.home() && localStorage.getItem(OFFER_KEY) !== "no" ? host.more() : []);

/** …and nobody has looked into it yet. */
export const offersAnew = (): boolean => !localStorage.getItem(OFFER_KEY) && offered().length > 0;

/** The window knows a computer that Conductor doesn't: an offer to let it work there too. Put away, it doesn't come back. */
function offer(): HTMLElement | null {
  const more = conductor.isOffline() ? [] : offered();
  if (!more.length) { rows.delete("offer"); return null; }
  let r = rows.get("offer");
  if (!r) rows.set("offer", (r = { box: el("section", "act-offer"), sig: "" }));
  const sig = more.join("\n"), where = more.length > 1 ? "your other computers" : more[0];
  if (r.sig === sig) return r.box;
  r.sig = sig;
  const yes = el("button", "cond-btn small", "Set it up"), no = el("button", "icon-btn"), text = el("div");
  yes.onclick = () => host.openLinking();
  no.append(icon("X", 14));
  no.title = "Don't offer this again";
  no.setAttribute("aria-label", no.title);
  no.onclick = () => { offerNoMore(); focusTitle(); };
  text.append(el("b", "", `Let Conductor work on ${where} too`), el("p", "", "One Conductor for all of them, the same whichever one you are connected to."), yes);
  r.box.replaceChildren(icon("Monitor", 16), text, no);
  return r.box;
}

/** To Coming up, where reminders and scheduled prompts are added and changed by hand. */
function coming(text: string): HTMLElement {
  const b = el("button", "link-btn", text);
  b.title = "Coming up: reminders and scheduled prompts";
  b.onclick = () => host.openComing();
  return b;
}

const none = (text: string) => el("p", "act-none", text);

let noteSig = "";
let noteNodes: HTMLElement[] = [];

function drawList() {
  const needs = conductor.list("needs"), working = conductor.list("working"), background = conductor.list("background"), done = conductor.list("done");
  const parts: HTMLElement[] = [];
  const fresh = notes(), sig = fresh.map((n) => n.textContent).join("\n");
  if (sig !== noteSig) { noteSig = sig; noteNodes = fresh; }
  parts.push(...noteNodes);
  if (needs.length) parts.push(section("needs", "Needs you", needs.map((i) => bigRow(i, "needs"))));
  if (working.length) parts.push(section("working", "Working", working.map((i) => bigRow(i, "working"))));
  const more = offer();
  if (more) parts.push(more);
  if (!nothing()) parts.push(section("background", "In the background", background.length ? background.map((i) => slimRow(i, "background")) : [none("Reminders, scheduled prompts and watches wait here.")], coming("Add or change")));
  if (done.length) {
    const today = new Date().setHours(0, 0, 0, 0) / 1000;
    const now = done.filter((i) => i.at >= today), before = done.filter((i) => i.at < today);
    const few = moreDone ? done : [...now, ...before].slice(0, DONE_SHOWN);
    const part = (key: string, title: string, items: Json[]) => {
      const mine = items.filter((i) => few.includes(i));
      if (mine.length) parts.push(section(key, title, mine.map((i) => slimRow(i, "done"))));
    };
    part("today", "Done today", now);
    part("yesterday", "Done yesterday", before);
    if (done.length > few.length || (moreDone && done.length > DONE_SHOWN)) {
      const text = moreDone ? "Show fewer" : `Show ${done.length - few.length} more`;
      let more = rows.get("more");
      if (!more) { const b = el("button", "link-btn act-more"); b.onclick = () => { moreDone = !moreDone; refresh(); }; rows.set("more", (more = { box: b, sig: "" })); }
      if (more.sig !== text) { more.sig = text; more.box.textContent = text; }
      parts.push(more.box);
    }
  }
  if (nothing()) {
    let none = rows.get("empty");
    if (!none) {
      const box = el("div", "act-empty");
      box.append(icon("Waypoints", 26), el("b", "", "Nothing going on"),
        el("p", "", "What you hand to Conductor shows here while it runs, with anything it needs from you on top."), coming("Add a reminder"));
      rows.set("empty", (none = { box, sig: "" }));
    }
    parts.push(none.box);
  }
  set(listBox, parts);
  // Rows of what has gone aren't kept.
  const kept = new Set([...needs.map((i) => `needs/${i.id}`), ...working.map((i) => `working/${i.id}`), ...background.map((i) => `background/${i.id}`), ...done.map((i) => `done/${i.id}`)]);
  for (const k of rows.keys()) if (/^(needs|working|background|done)\//.test(k) && !kept.has(k)) rows.delete(k);
}

// ---------------------------------------------------------------- opening one

function openFrom(i: Json) {
  from = { id: i.id, at: body.scrollTop };
  open(i.id, i);
}

/** An item's page. Another chat's work is that chat's: its row opens the chat. */
export function open(id: string, stub?: Json) {
  const [, chat = "", agent = ""] = id.match(/^job:([^/]+)\/(.+)$/) ?? [];
  const i = conductor.live(id) ?? stub ?? (agent ? { id, kind: "job", chat, agent, mine: true, state: "", title: "" } : null);
  if (!i) return;
  if (i.kind === "chat" || !i.mine && i.kind === "job") { host.openChat(i.chat, i); return; }
  page = i.kind === "job" ? jobPage(id, i) : i.kind === "question" ? questionPage(id, i) : i.kind === "watch" ? watchPage(id, i) : schedulePage(id, i);
  if (!shown) { visit = true; place(); }
  draw();
  body.scrollTop = 0;
  page?.box.querySelector<HTMLElement>("h2")?.focus({ preventScroll: true });
}

function back(refocus = true) {
  const inside = $("activity").contains(document.activeElement);
  page = null;
  if (!shown) return;
  draw();
  const row = from && listBox.querySelector<HTMLElement>(`[data-id="${CSS.escape(from.id)}"] .act-open`);
  if (refocus || inside) { if (row) row.focus({ preventScroll: true }); else focusTitle(); }
  from = null;
}

/** The top of every page: the place, the name, and how it stands. */
function titles(i: Json) {
  const box = el("div", "act-title"), place = el("div", "act-place"), h = el("h2"), status = el("div", "act-status");
  h.tabIndex = -1;
  box.append(place, h, status);
  const sync = (now: Json) => {
    place.textContent = conductor.whereOf({ place: now.place || i.place, computer: now.computer ?? i.computer });
    place.hidden = !place.textContent;
    const text = now.title || i.title || "Untitled";
    if (h.textContent !== text) h.textContent = text;
  };
  sync(i);
  return { box, status, sync };
}

/** A part of a page that is drawn again only when it changed. */
function part(cls: string) {
  const box = el("div", cls);
  let was = "";
  return { box, draw: (what: unknown, fill: () => (Node | null | undefined | "")[]) => {
    const sig = JSON.stringify(what);
    if (sig === was) return;
    was = sig;
    box.replaceChildren(...fill().filter((n): n is Node => !!n));
    box.hidden = !box.childNodes.length;
  } };
}

const heading = (text: string) => el("h3", "act-sub", text);

const ASK_AGAIN_MS = 3000;

/** What a page shows, fetched. When no answer comes it is asked for again by itself: once the connection is back, else a
 *  little later. `on`: the page is still there to show it. */
function fetching<T>(get: () => Promise<T>, take: (got: T) => void, on: () => boolean) {
  let error: unknown = null, turn = 0, timer = 0, wait = ASK_AGAIN_MS, cut = false;
  const load = async () => {
    const mine = ++turn;
    let got: T | undefined, no: unknown = null;
    clearTimeout(timer);
    try { got = await get(); } catch (e) { no = e; }
    if (mine !== turn || !on()) return;
    error = no;
    if (!no) { wait = ASK_AGAIN_MS; take(got as T); }
    else if (!isFinal(no)) {
      timer = window.setTimeout(() => { if (conductor.isOffline()) cut = true; else if (on()) void load(); }, wait);
      wait = Math.min(wait * 2, 30000);
    }
    refresh();
  };
  return { load, error: () => error, sync: () => {
    if (conductor.isOffline()) { cut = true; return; }
    if (cut && error && !isFinal(error)) void load();
    cut = false;
  } };
}

// ---------------------------------------------------------------- a job

/** An agent's state as an item has it, for one that isn't in the lists (any more). */
const stateOf = (a: Json): string => a.merged ? "merged" : a.queued ? "queued" : a.retry_at * 1000 > Date.now() && a.state === "working" ? "usage"
  : (a.to_merge ?? a.state === "review") && a.state !== "failed" && a.state !== "stopped" ? "merge" : a.state === "finished" ? "done" : a.state ?? "";

function jobPage(id: string, stub: Json): Page {
  const { chat, agent } = stub, base = `chats/${chat}/agents/${agent}`;
  let full: Json | null = null, asOf = "", lastDone = "";
  const box = el("div", "act-page"), foot = el("div", "act-page-foot");
  const top = titles(stub), asks = part("act-asks"), report = part("act-report"), brief = part("act-brief"), steps = part("act-steps"), all = part("act-all"), said = part("act-told"), drop = part("act-drop"), acts = part("act-acts");
  const tell = tellBox(id, stub, async (text) => {
    const a = await tellIt(stub, text);
    if (a?.id && a.id !== agent) { if (page?.id === id) { const next = heir(stub, a); open(next.id, next); } } else if (a?.id) full = a;
    refresh();
  });
  acts.box.dataset.id = drop.box.dataset.id = all.box.dataset.id = id;
  box.append(top.box, asks.box, report.box, brief.box, steps.box, all.box, said.box, drop.box);
  foot.append(acts.box, tell.box);

  /** The agent as it is known: its chat's own word on it, or what was fetched when that is the newer. */
  const agentNow = (): Json => {
    const live = host.crew(chat, agent);
    return !live ? full ?? {} : !full ? live : (live.updated ?? 0) >= (full.updated ?? 0) ? { ...full, ...live, task: full.task } : full;
  };
  const its = fetching<Json>(() => host.http("GET", base), (a) => { full = a; }, () => page === self);

  // Its session, looked at while this page is: not where all of it is open beside this, which asks for itself.
  const own = follow({ http: host.http, base, brief: true, offline: () => cutOff(id), on: () => shown && page === self && overPage?.job !== id, changed: refresh });

  function redraw(): boolean {
    const live = conductor.live(id), a = agentNow(), here = conductor.settledAs(live ?? stub);
    // While it is being merged it is what it was, with that going on: the report stays, and there's nothing to stop.
    const state = here === "Merged" ? "merged" : conductor.merging(live) ? "merge" : live?.state || stateOf(a) || stub.state, going = state !== "merged" && conductor.busy(id) === "merge";
    const i: Json = { ...stub, ...live, state, place: live?.place || stub.place, title: live?.title || a.title || stub.title };
    const away = !!i.away, off = [conductor.isOffline(), conductor.homeAway(), away];
    if (here === "Put away") return false;
    const key = [state, live?.at ?? 0].join();
    if (key !== asOf && !conductor.isOffline()) { const first = !asOf; asOf = key; if (first || !host.crew(chat, agent)) void its.load(); }
    its.sync();
    const lost = !a.id && isGone(its.error()), trouble = !a.id && !lost && its.error() ? conductor.notHere(its.error()) : "";

    top.sync(i);
    const busy = ["working", "queued", "usage"].includes(state);
    const took = (a.worked_s ?? 0) + (a.began_at && state === "working" ? Math.max(0, Date.now() / 1000 - a.began_at) : 0);
    // At work, but not the worker: it has stopped, and Conductor goes over it or has your answer to pass on. The line says which.
    if (a.state === "working") lastDone = i.line;
    const rests = state === "working" && !!a.id && a.state !== "working" && i.line !== lastDone;
    const word = going ? "Merging" : rests && !away ? sentence(i.line) : state === "usage" && (i.next || a.retry_at) ? `Out of usage, goes on at ${whenAt(i.next || a.retry_at)}` : conductor.stateWord(i);
    top.status.className = `act-status tone-${conductor.toneOf(going ? { state: "working" } : i)}`;
    const line = JSON.stringify([word, took < 60 ? 0 : Math.round(took / 60), a.model || i.model]);
    if (top.status.dataset.sig !== line) {
      top.status.dataset.sig = line;
      top.status.replaceChildren(conductor.dot(i), el("b", "", word || "…"),
        el("span", "", [took >= 1 && (took < 60 ? "under a minute" : span(took)), a.model || i.model].filter(Boolean).join(" · ")));
    }

    const question = state === "question" ? i : conductor.list("needs").find((q) => q.kind === "question" && q.agent === agent && q.chat === chat);
    asks.box.dataset.id = question?.id ?? "";
    asks.draw([question, question && [conductor.busy(question.id), conductor.refusal(question.id), conductor.writingTo(question.id)], ...off], () => (question ? questionBody(question) : []));

    const why = conductor.refusal(id);
    const held = !why && !going && conductor.notMerged(i) ? sentence(i.line) : "";
    const awayText = state === "question" ? "" : conductor.awayText(i);  // (a question's own part says it)
    report.draw([busy, held, a.summary, a.error, a.changes, a.checks, a.findings, state, lost, trouble, i.files, why, conductor.busy(id), ...off, awayText], () => {
      if (awayText) return [conductor.awayNote(i), a.summary && markdown(a.summary), why && conductor.refusalLine(id)];
      if (lost) return [el("p", "act-dim", `The details of this one aren't kept any more. ${i.line ? sentence(i.line) : ""}`)];
      if (trouble) return [!busy && i.line && el("p", "", sentence(i.line)), el("p", "act-dim", trouble), why && conductor.refusalLine(id)];
      if (busy) return why ? [conductor.refusalLine(id)] : [];
      const list = (title: string, of?: string[]) => of?.length ? wrap(el("b", "", title), markdown(of.map((x) => `- ${x}`).join("\n"))) : null;
      const bad = a.error && a.error !== a.summary && state !== "merged";
      const files = state === "merge" ? conductor.files(i.files) : null;
      return [bad && el("p", state === "failed" ? "act-bad" : "act-dim", sentence(a.error)), a.summary && markdown(a.summary), files,
        list("Changed", a.changes), list("Checked", a.checks), list("Found", a.findings), !a.summary && !bad && !held && !going && i.line && state !== "question" && el("p", "", sentence(i.line)),
        held && el("p", "act-bad", held), why && state !== "question" && conductor.refusalLine(id)];
    });

    const task = a.task ?? "";
    brief.draw([task, i.mine], () => (task ? [heading(i.mine ? "What Conductor asked for" : "What it was asked for"), folded(task)] : []));

    const atIt = state === "working" && !rests && !away, over = overPage?.job === id ? overPage.talk : undefined;
    own.sync(atIt, [state, a.state].join());
    const s = over?.can ? over : own, did = runs(a.steps ?? []);
    // A Vision that can't tell what happens in there, or one that can't be reached, leaves the steps the worker reported.
    const plain = !s.can && (s.can === false || !!s.error || cutOff(id)), none = !!s.can && !s.rows.length;
    steps.draw([plain || none ? did : [s === own, s.version], plain, none, busy, atIt, !!trouble, lost], () => {
      if (!s.can && !plain) return [];  // it is being asked for
      if (none && atIt) return [heading("What it's doing"), el("p", "act-dim", "Nothing yet. It is just starting.")];
      if (plain || (none && did.length)) {
        if (!did.length) return atIt && !trouble ? [heading("Steps"), stepRow("Getting started", 1, true)] : [];
        const list = did.map((s, n) => stepRow(s.text, s.times, atIt && n === did.length - 1));
        return busy ? [heading("Steps"), ...list] : [fold("Its last steps", list)];
      }
      if (none) return busy || lost ? [] : [el("p", "act-dim", "Its session isn't kept any more.")];
      const list = lately(s.rows.slice(-12), atIt);
      if (s.older) list.push(olderNote(s.older));
      return !list.length ? [] : busy ? [heading(atIt ? "What it's doing" : "What it did so far"), ...list] : [fold("What it did", list)];
    });
    all.draw([!!s.can && !none], () => {
      if (!s.can || none) return [];
      return [wholeSession(() => openSession({ ...stub, ...conductor.live(id) }))];
    });

    const words = told.get(id) ?? [];
    takeIn(words, s.rows);
    said.draw([words, state], () => (words.length ? [heading("What you told it"), ...words.map((w) => {
      const m = el("div", "act-said", w.text);
      m.append(el("small", "", w.state === "sending" ? "Sending…" : w.taken ? "It has this" : busy ? "Told. It takes this in at its next step" : "Told"));
      return m;
    })] : []));

    drop.draw([state === "merge" && i, conductor.busy(id), ...off], () => (state === "merge"
      ? [conductor.button(i, "close", "Close without merging", () => void conductor.close(i), { cls: "quiet flat", going: "Closing…", title: "Put it away. Its work stays on its branch" })] : []));

    acts.draw([i, a.branch, a.to_merge, rests, conductor.busy(id), !!why, ...off, conductor.putOff(i)], () => {
      const see = () => conductor.button(i, "changes", "See the changes", () => openChanges(i));
      const line = el("div", "cond-acts");
      if (["merge", "failed"].includes(state) && agent) {
        const out = conductor.choices(i, { page: true });
        if (state === "failed" && a.to_merge) out[0].insertBefore(see(), out[0].lastElementChild);
        return out;
      }
      // Not begun, on a computer that isn't there: nothing to stop, and it can be taken back.
      if (away && state === "queued") line.append(conductor.button(i, "close", "Put it away", () => void conductor.close(i), { going: "Putting it away…", title: "It hasn't begun, and won't" }));
      else if (busy) line.append(...(a.branch ? [see()] : []), ...(rests ? [] : [conductor.button(i, "stop", "Stop", () => void conductor.stop(i), { going: "Stopping…", title: "Stop it. What it did so far is kept" })]));
      else if (state === "stopped" && a.id) {
        line.append(conductor.button(i, "again", "Carry on", () => void conductor.again(i), { cls: "lead", going: "Carrying on…", title: "It picks up where it left off" }));
        if (a.to_merge) line.append(see(), conductor.button(i, "merge", "Merge", () => void conductor.merge(i), { going: "Merging…", title: "Bring what it did so far into the folder" }));
      }
      return line.childElementCount ? [line] : [];
    });
    tell.sync(busy ? "Tell this worker something" : "Give this worker more to do", state === "question" || lost || away || (!a.id && !trouble) || !!over);  // (a question has a box of its own, above, and so has the session, beside this)
    return true;
  }
  const self: Page = { id, box, foot, refresh: redraw };
  return self;
}

const { sentence } = conductor;
const wrap = (...nodes: Node[]) => { const d = el("div"); d.append(...nodes); return d; };

/** Folded away under its name. */
function fold(name: string, list: Node[]): HTMLElement {
  const box = el("details"), sum = el("summary", "act-sub");
  sum.append(icon("ChevronRight", 13), name);
  box.append(sum, ...list);
  return box;
}

/** Nothing can be asked of a job's worker right now: no connection, or its computer can't be reached. */
const cutOff = (id: string): boolean => conductor.isOffline() || !!conductor.live(id)?.away;

/** Say something to a job's worker. Back comes the agent that has it now: another one, where that had been put away. */
async function tellIt(i: Json, text: string): Promise<Json | null> {
  const mine: Told = { text, state: "sending", at: Date.now() / 1000 };
  told.set(i.id, [...(told.get(i.id) ?? []), mine]);
  refresh();
  try {
    const a = await host.http("POST", `chats/${i.chat}/agents/${i.agent}/tell`, undefined, { text });
    mine.state = "told";
    if (a?.id && a.id !== i.agent) told.set(heir(i, a).id, [mine]);
    refresh();
    return a;
  } catch (e) {
    told.set(i.id, (told.get(i.id) ?? []).filter((m) => m !== mine));
    refresh();
    throw e;
  }
}

/** The job of the agent that takes up the work of `i`'s. */
const heir = (i: Json, a: Json): Json => ({ ...i, id: `job:${i.chat}/${a.id}`, agent: a.id, title: a.title ?? i.title, state: stateOf(a) });

/** A worker's steps in words, the same one again and again counted. */
function runs(list: string[]): { text: string; times: number }[] {
  const out: { text: string; times: number }[] = [];
  for (const s of list) {
    const text = sentence(String(s).trim()), last = out[out.length - 1];
    if (!text) continue;
    if (last?.text === text) last.times++; else out.push({ text, times: 1 });
  }
  return out;
}

function stepRow(text: string, times: number, now: boolean): HTMLElement {
  const r = el("div", "act-step" + (now ? " now" : ""));
  r.append(now ? el("span", "cond-ring") : icon("Check", 14), el("span", "", text));
  if (times > 1) r.append(el("small", "", `${times} times`));
  return r;
}

/** A long text shows its start, and the rest when asked. */
function folded(text: string): HTMLElement {
  const box = el("div", "act-box"), words = markdown(text), more = el("button", "link-btn", "Show all");
  words.classList.add("act-clip");
  more.hidden = true;
  more.onclick = () => { const all = words.classList.toggle("act-clip"); more.textContent = all ? "Show all" : "Show less"; };
  box.append(words, more);
  requestAnimationFrame(() => { more.hidden = words.scrollHeight <= words.clientHeight + 2; });
  return box;
}

/** The box at the foot of a job's page. What's typed in it stays with the job. */
function tellBox(id: string, i: Json, send: (text: string) => Promise<unknown>) {
  const form = el("form", "act-tell") as HTMLFormElement, box = el("textarea") as HTMLTextAreaElement, go = el("button", "act-send") as HTMLButtonElement;
  const wrapBox = el("div"), no = el("div", "cond-no");
  let off = false;
  box.rows = 1;
  box.value = tells.get(id) ?? "";
  go.type = "submit";
  go.title = "Send (Return)";
  go.setAttribute("aria-label", "Send");
  go.append(icon("ArrowUp", 15));
  no.hidden = true;
  no.setAttribute("role", "alert");
  form.append(box, go);
  wrapBox.append(no, form);
  const grow = () => {
    tells.set(id, box.value);
    go.disabled = !box.value.trim() || off || conductor.isOffline();
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 160)}px`;
  };
  box.addEventListener("input", grow);
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
  form.onsubmit = async (e) => {
    e.preventDefault();
    const text = box.value.trim();
    if (!text || go.disabled) return;
    box.value = "";
    no.hidden = true;
    grow();
    try { await send(text); } catch (err) {
      no.replaceChildren(icon("CircleAlert", 14), el("span", "", conductor.why(err)));
      no.hidden = false;
      if (!box.value) { box.value = text; grow(); }
    }
  };
  requestAnimationFrame(grow);
  return { box: wrapBox, sync: (hint: string, disabled: boolean) => {
    box.placeholder = hint;
    box.setAttribute("aria-label", `${hint}: ${conductor.nameOf(i)}`);
    off = disabled;
    if (form.hidden && !disabled && box.value !== (tells.get(id) ?? "")) { box.value = tells.get(id) ?? ""; requestAnimationFrame(grow); }  // typed on beside the session
    form.hidden = disabled;
    go.disabled = !box.value.trim() || off || conductor.isOffline();
  } };
}

// ---------------------------------------------------------------- a question, and what waits in the background

function questionBody(q: Json): HTMLElement[] {
  return [q.text && el("p", "act-question", q.text), conductor.awayText(q) && conductor.awayNote(q), conductor.refusal(q.id) && conductor.refusalLine(q.id), ...conductor.choices(q, { page: true })].filter(Boolean) as HTMLElement[];
}

function questionPage(id: string, stub: Json): Page {
  const box = el("div", "act-page"), top = titles(stub), ask = part("act-asks"), about = part("act-about");
  ask.box.dataset.id = id;
  box.append(top.box, ask.box, about.box);
  return { id, box, foot: el("div"), refresh: () => {
    const q = conductor.list("needs").find((i) => i.id === id);
    if (!q) return false;  // answered, here or somewhere else
    top.sync({ ...q, title: conductor.titleOf(q) || "A question for you" });
    top.status.className = "act-status tone-ask";
    top.status.replaceChildren(conductor.dot(q), el("b", "", "Waits for your answer"), el("span", "", since(q.at) === "now" ? "" : `asked ${since(q.at)} ago`));
    ask.draw([q, conductor.busy(id), conductor.refusal(id), conductor.writingTo(id), conductor.isOffline(), conductor.homeAway()], () => questionBody(q));
    about.draw([q.agent], () => {
      if (!q.agent) return [];
      const b = el("button", "link-btn", "Open the job it is about");
      b.onclick = () => open(`job:${q.chat}/${q.agent}`, { id: `job:${q.chat}/${q.agent}`, kind: "job", chat: q.chat, agent: q.agent, mine: true, state: "", title: q.title, place: q.place, machine: q.machine, computer: q.computer, away: q.away });
      return [b];
    });
    return true;
  } };
}

type Ask = (method: string, path: string, body?: Json) => Promise<any>;

/** A page of facts about something that waits, fetched as it opens, with what can be done about it. Each computer lists its
 *  own: what the one the window is connected to doesn't have is asked of the one the item names. */
function factsPage(id: string, stub: Json, list: string, fill: (t: Json, reload: () => void, ask: Ask) => { words: string; code?: boolean; facts: string[]; buttons: HTMLElement[] }): Page {
  const box = el("div", "act-page"), top = titles(stub), facts = part("act-facts"), foot = el("div", "act-page-foot"), acts = part("act-acts");
  const own = id.slice(id.indexOf(":") + 1);
  let task: Json | null = null, asOf = "", gone = false, there = false;
  const ask: Ask = (method, path, body) => (there ? host.httpAt(stub, method, path, undefined, body) : host.http(method, path, undefined, body));
  const all = async (): Promise<Json[]> => {
    there = false;
    const here: Json[] = await ask("GET", list);
    there = host.onOther(stub) && !here.some((t) => String(t.id) === own);
    return there ? ask("GET", list) : here;
  };
  box.append(top.box, facts.box);
  foot.append(acts.box);
  const its = fetching<Json[]>(all, (all) => { task = all.find((t) => String(t.id) === own) ?? null; gone = !task; }, () => page === self);
  const self: Page = { id, box, foot, refresh: () => {
    const i = conductor.live(id) ?? stub;
    if (gone) return false;
    const key = [i.at, i.next, i.state].join();
    if (key !== asOf) { asOf = key; void its.load(); }
    its.sync();
    top.sync(i);
    top.status.className = "act-status tone-idle";
    top.status.replaceChildren(slimGlyph(i), el("span", "", { watch: "Watching", reminder: "Reminder", prompt: "Scheduled prompt" }[i.kind as string] ?? ""));
    const v = task ? fill(task, () => void its.load(), ask) : null, no = conductor.refusal(id), lost = its.error() ? conductor.notHere(its.error()) : "";
    const off = [conductor.isOffline(), conductor.homeAway(), !!i.away];
    facts.draw([task, lost, no, i.line, ...off], () => !v ? [i.away ? conductor.awayNote(i) : el("p", "act-dim", lost || i.line || "Loading…")] : [
      i.away && conductor.awayNote(i), v.words && el("div", "act-box" + (v.code ? " code" : ""), v.words), ...v.facts.filter(Boolean).map((f) => el("p", "act-fact", f)), no && conductor.refusalLine(id)]);
    acts.draw([task, conductor.busy(id), ...off], () => { if (!v) return []; const line = el("div", "cond-acts"); line.append(...v.buttons); return [line]; });
    return true;
  } };
  return self;
}

function schedulePage(id: string, stub: Json): Page {
  return factsPage(id, stub, "scheduled", (t, reload, ask) => {
    const reminder = t.kind === "reminder", i = conductor.live(id) ?? stub;
    const chat = t.chat && !conductor.is(t.chat) ? host.chatTitle(t.chat) : "";
    return {
      words: t.prompt && t.prompt !== t.title ? t.prompt : "",
      facts: [repeatText(t), t.enabled && t.next_run ? `Next ${nextText(t.next_run)}` : t.enabled ? "" : "Paused", reminder ? "" : chat ? `Answered in “${chat}”` : conductor.is(t.chat) ? "Answered here, by Conductor" : t.chat && host.onOther(i) ? "" : "Answered in a chat of its own"],
      buttons: [
        conductor.button(i, "run", reminder ? "Send now" : "Run now", () => void conductor.act(i, "run", () => ask("POST", `scheduled/${t.id}/run`, {}).then((r) => { if (r?.chat && !reminder && !conductor.is(r.chat)) host.openChat(r.chat, i); })), { going: reminder ? "Sending…" : "Starting…" }),
        conductor.button(i, "pause", t.enabled ? "Pause" : "Resume", () => void conductor.act(i, "pause", () => ask("POST", "scheduled", { ...t, enabled: !t.enabled })).then(reload)),
        conductor.button(i, "drop", "Cancel it", () => void conductor.act(i, "drop", () => ask("DELETE", `scheduled/${t.id}`)).then((ok) => { if (ok && page?.id === id) back(); }), { cls: "quiet danger", going: "Cancelling…", title: t.repeat === "once" ? "" : "It, and every time after" }),
      ],
    };
  });
}

function watchPage(id: string, stub: Json): Page {
  return factsPage(id, stub, "watches", (t, _reload, ask) => {
    const i = conductor.live(id) ?? stub, every = t.every ?? 300;
    const often = every < 120 ? `${every} seconds` : every < 7200 ? `${Math.round(every / 60)} minutes` : `${Math.round(every / 3600)} hours`;
    const when = t.when === "match" ? `Tells you once it finds “${t.pattern}”` : t.when === "ok" ? "Tells you once it works" : "Tells you when it changes";
    return {
      words: t.cmd || t.url || "", code: true,
      facts: [when, `Looks every ${often}`, t.last_check ? `Last looked ${since(t.last_check) === "now" ? "just now" : `${since(t.last_check)} ago`}` : "", t.last_error ? `The last look didn't work: ${t.last_error}` : "", t.keep ? "Goes on after that" : ""],
      buttons: [conductor.button(i, "drop", "Stop watching", () => void conductor.act(i, "drop", () => ask("DELETE", `watches/${t.id}`)).then((ok) => { if (ok && page?.id === id) back(); }), { cls: "quiet danger", going: "Stopping…" })],
    };
  });
}

// ---------------------------------------------------------------- over the chat, where there's room to read: its changes, its session

/** Make way for a page over the chat: the panel goes, where it lies over the chat itself. What comes back puts all of it as it was. */
function makeWay(): () => void {
  overPage?.close();
  const opener = document.activeElement as HTMLElement | null, over = shown && !roomy(), at = page;
  if (over) { visit = false; place(); }
  return () => {
    overPage = null;
    if (over && here) { visit = true; page = at; place(); }
    if (opener?.isConnected) opener.focus({ preventScroll: true }); else if (here) $("input").focus();
  };
}

/** The whole session of a job: what was asked, all it said and did, and the box to tell it something. */
export function openSession(i: Json) {
  if (overPage?.job === i.id) return;
  const back = makeWay(), { chat, agent } = i;
  const tell = tellBox(i.id, i, async (text) => {
    const a = await tellIt(i, text);
    if (!a?.id || a.id === agent || overPage !== self) return;
    const next = heir(i, a);  // the work goes on in a session of its own, and this goes along
    self.close();
    if (page?.id === i.id) open(next.id, next);
    openSession(next);
  });
  const stand = () => {
    const live = conductor.live(i.id), a = host.crew(chat, agent), now: Json = { ...i, ...live, state: live?.state || (a && stateOf(a)) || i.state };
    const state: string = now.state = conductor.settledAs(now) === "Merged" ? "merged" : now.state, away = !!now.away, rests = state === "working" && !!a && a.state !== "working";
    const atIt = state === "working" && !rests && !away, lost = conductor.isOffline(), word = rests ? sentence(now.line) : conductor.stateWord(now);
    tell.sync(["working", "queued", "usage"].includes(state) ? "Tell this worker something" : "Give this worker more to do", state === "question" || away);
    return { atIt: atIt && !lost, key: [state, a?.state].join(), sub: [word, a?.model || now.model].filter(Boolean).join(" · "),
      status: conductor.homeAway() ? conductor.homeAwayText() : lost ? "Not connected. What is new shows here once it is back." : away ? conductor.awayText(now) : atIt ? "Working…" : rests || ["queued", "usage"].includes(state) ? word : "" };
  };
  const view = sessionPage({ http: host.http, base: `chats/${chat}/agents/${agent}`, title: conductor.nameParts(i), label: `Session: ${conductor.nameOf(i)}`,
    asked: i.mine ? "What Conductor asked for" : "What it was asked for", told: () => told.get(i.id) ?? [], say: conductor.notHere, offline: () => cutOff(i.id), stand, foot: tell.box, changed: refresh, closed: () => { back(); refresh(); } });
  const self = (overPage = { close: view.close, refresh: view.refresh, job: i.id, talk: view.talk });
  refresh();
}

export function openChanges(i: Json) {
  const back = makeWay();
  const box = el("section", "thread-page changes-page"), top = el("header", "thread-heading"), titles = el("div", "thread-titles"), sub = el("div", "act-changes-sub");
  const b = el("button", "icon-btn thread-back"), acts = el("div", "thread-actions"), list = el("div", "thread-body"), no = el("div", "changes-no");
  box.setAttribute("aria-label", `Changes: ${conductor.nameOf(i)}`);
  b.append(icon("ChevronRight", 20));
  b.title = "Back (Esc)";
  b.setAttribute("aria-label", "Back");
  const title = el("h2");
  title.append(...conductor.nameParts(i));
  titles.append(title, sub);
  sub.append(conductor.files(i.files) ?? "What it changed");
  top.append(b, titles, acts);
  box.append(top, no, list);
  $("main").append(box);
  const close = () => { box.remove(); back(); };
  const base = `chats/${i.chat}/agents/${i.agent}`;
  let diff: Json | null = null, sig = "", drawn: unknown;
  const its = fetching<Json>(() => host.http("GET", `${base}/diff`), (d) => { diff = d; }, () => overPage === self);
  const drawList = () => {
    const d = diff ?? (its.error() ? noChanges(its.error(), conductor.notHere) : "Loading…");
    if (d === drawn) return;
    drawn = d;
    list.replaceChildren();
    if (!diff) { list.append(el("div", "dim small pad", d as string)); return; }
    const all: Json[] = diff.files ?? [], n = all.length + (diff.more ?? 0);
    fillChanges(list, base, diff, 4, conductor.why);
    if (!n) list.append(el("p", "act-dim", "Nothing has changed yet."));
    else if (!i.files) sub.replaceChildren(conductor.files({ n, added: all.reduce((t, f) => t + Math.max(0, f.added), 0), removed: all.reduce((t, f) => t + Math.max(0, f.removed), 0) })!);
  };
  const refresh = () => {
    its.sync();
    drawList();
    const now = conductor.live(i.id) ?? i, going = conductor.busy(i.id), open = (now.state === "merge" || conductor.merging(now)) && !conductor.settledAs(now);
    const why = conductor.refusal(i.id) || (!going && conductor.notMerged(now) ? sentence(now.line) : ""), s = JSON.stringify([open, going, why, conductor.isOffline(), conductor.homeAway(), !!now.away]);
    if (s === sig) return;
    sig = s;
    const inside = acts.contains(document.activeElement);
    acts.replaceChildren(...(open ? [conductor.button(now, "merge", conductor.refusal(i.id, "merge") ? "Try again" : "Merge", async () => {
      if (await conductor.merge(now) && overPage === self) close();
    }, { cls: "go", going: "Merging…", title: "Bring its work into the folder" })] : []));
    no.replaceChildren(...(why ? [conductor.refusalLine(i.id, why)] : []));
    // The button is another one now. Whoever was on it stays on the page, where Escape leaves it and stops no reply.
    if (inside) (acts.querySelector<HTMLElement>("button:enabled") ?? box).focus({ preventScroll: true });
  };
  b.onclick = close;
  box.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } };
  const self = (overPage = { close, refresh });
  box.tabIndex = -1;
  void its.load();
  refresh();
  box.focus();
}
