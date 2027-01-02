// Settings: a page over the whole window, its pages listed down the left in two groups: what this app keeps, and what a
// computer does, with the computer picked over them (whose.ts). Each page is a file of its own in this folder: it builds its
// body from the pieces in ui.ts and reaches the rest of the window through `host`. Search goes through all of them at once and
// shows the settings it finds with their controls working. On a phone, or with large text in a small window, the list comes
// first and a page over it (settings.css says when).

import type { Computer } from "../computers";
import { IconName, icon } from "../icons";
import { byTouch } from "../platform";
import { Json, el } from "../render";
import * as general from "./general";
import * as chats from "./chats";
import * as voice from "./voice";
import * as notifications from "./notifications";
import * as shortcuts from "./shortcuts";
import * as memory from "./memory";
import * as permissions from "./permissions";
import * as accounts from "./accounts";
import * as computer from "./computer";
import * as conductor from "./conductor";
import * as linking from "./linking";
import * as about from "./about";
import { button, menu } from "./ui";
import * as whose from "./whose";

/** What the pages need from the window (main.ts). */
export interface SettingsHost {
  /** The settings are those of a computer this window doesn't talk to (whose.ts): it answers over `http`, sends no news by
   *  itself, and nothing of it can be played here. */
  other?: boolean;
  /** Talk to that computer until Settings is closed: what only the one in use can be told. */
  connect?(): Promise<void>;
  http(method: string, path: string, query?: Json, body?: Json): Promise<any>;
  toast(text: string): void;
  /** The computer this window talks to, and what it said in its hello. */
  paired(): { url: string; name: string } | null;
  local(): boolean;
  machine(): string;
  /** Call a saved computer something of this window's own ("" goes back to its own name). */
  renameComputer(url: string, name: string): Promise<void>;
  /** A saved computer's key, to show when asked. */
  computerKey(url: string): Promise<string | null>;
  /** Every saved computer (no keys), the one this window talks to marked. */
  computers(): Promise<Computer[]>;
  /** How one stands: "online", "connecting" (not heard from yet), "offline" or "refused" (it doesn't take the key saved here). */
  stateOf(url: string): string;
  /** What it goes by: the name given it here, else its own, else its address. */
  nameAt(url: string): string;
  /** Talk to another one while Settings is open. Closing it goes back to the one, and the chat, that was there before. */
  talkTo(url: string): Promise<void>;
  /** Settings was closed. */
  closed(): void;
  /** Forget a saved computer; the current one gives way to the next saved, else the connect screen. */
  forgetComputer(url: string): Promise<void>;
  /** Pair another computer beside the saved ones (a pasted `vision pair` code works as the url); rejects with what went wrong. */
  pairComputer(url: string, token: string): Promise<void>;
  /** A Vision running on this computer, if there is one. */
  localVision(): Promise<{ url: string; token: string } | null>;
  /** The name the current computer gives itself (its hello), under any given here. */
  ownName(): string;
  /** "This computer", or the host a computer's address names. */
  placeName(url: string): string;
  serverVersion(): string;
  voiceOn(): boolean;
  setVoiceOn(on: boolean): void;
  /** Keep voice loaded ([voice] keep_warm); null when the server predates it. */
  voiceWarm(): boolean | null;
  /** How many seconds Keep voice loaded keeps it after the last use. */
  voiceIdle(): number;
  setVoiceWarm(on: boolean): void;
  /** Say a line in Vision's voice through this computer's speakers; resolves when it has been said. */
  speak(text: string): Promise<void>;
  hasTray(): boolean;
  /** Whether this Vision has a Conductor. */
  conductor(): boolean;
  /** The computers it works on, by name; none while that is its own alone. */
  conductorOn(): string[];
  /** How much it lets the user hear of work under way: "all", "points" or "end"; "" when this Vision can't. */
  jobUpdates(): string;
  /** Ask how Conductor stands now, rather than wait to be told. */
  readConductor(): Promise<void>;
  applyAppearance(): void;
  /** The model picker the composer uses, anchored to `anchor`. */
  modelMenu(anchor: HTMLElement, data: Json, levels: (model: string) => Promise<Json>, pick: (model: string, effort: string, label: string) => void,
    logins?: { can(provider: string): boolean; pick(provider: string, account: string): void; moved(model: string, effort: string, apply: () => void): void; manage(): void; whose: string }): void;
  modelLabel(data: Json, model: string, effort: string): string;
  /** The default model or folder changed: an empty draft picks it up. */
  defaultsChanged(): void;
  /** The composer's folder menu, anchored to `anchor`. */
  folderMenu(anchor: HTMLElement, current: string, pick: (path: string, label: string) => void, ask?: SettingsHost["http"]): void;
  /** Any other menu, at the button that opens it. */
  popover(anchor: HTMLElement, content: HTMLElement, width: number, align: "left" | "right", prefer: "above" | "below"): void;
  closePopover(): void;
  /** What to run on the computer when its Vision is older than it could be (the hello's `update`), else null. */
  serverUpdate(): string | null;
  /** `vision upgrade` on this computer; each line it prints goes to `line`. Resolves with its exit code. */
  upgradeServer(line: (text: string) => void): Promise<number>;
  /** Ask the computer to look for a newer Vision now. `known` is false when it couldn't tell, and `why`
   *  is then "git" (it has no Git), "tarball" (it was installed without) or "" (its remote can't be reached). */
  checkServerUpdate(): Promise<{ update: string | null; known: boolean; why: string }>;
  /** In a browser: whether that computer updates its Vision when told to (POST /update), telling it to, and how it goes. */
  canUpdate(): boolean;
  startUpdate(): Promise<void>;
  updateProgress(): { state: string; text: string } | null;
  showPairing(): void;
  /** The desktop app's own update: look for one, and install the one found (then relaunch). */
  checkAppUpdate(): Promise<{ version: string; notes: string } | null>;
  installAppUpdate(): Promise<void>;
}

/** Where a page is being drawn. */
export interface Place {
  /** Beside its title, for the one switch or button that is about the whole page. */
  side: HTMLElement;
  /** Among what a search found: nothing that asks the user or a provider for something, just to show a setting. */
  glance: boolean;
}

export interface Page {
  id: string;
  label: string;
  icon: IconName;
  /** A line under its title: what it is for, and where it is kept. */
  lead(host: SettingsHost): string;
  /** Fill `body`. Rows that need the server may arrive after it returns. */
  build(body: HTMLElement, host: SettingsHost, place: Place): void | Promise<void>;
  /** Left out of the list when false (e.g. shortcuts on a phone). */
  shown?(host: SettingsHost): boolean;
  /** What else the search should find the page by. */
  words?: string;
  /** What is on it is no setting (facts in memory): a search finds the page, and doesn't read it. */
  closed?: boolean;
}

/** What this app keeps for itself, and what the picked computer does. */
const APP: Page[] = [general.page, notifications.page, shortcuts.page, computer.page, about.page];
const COMPUTER: Page[] = [chats.page, conductor.page, voice.page, memory.page, permissions.page, accounts.page];
const PAGES = [...APP, ...COMPUTER];

let own: SettingsHost;
let current = "general";
let query = "";
let opener: HTMLElement | null = null;  // what had the focus before, and gets it back

export function setHost(h: SettingsHost) { own = h; }

const box = () => document.getElementById("settings")!;
const part = <T extends HTMLElement>(sel: string) => box().querySelector<T>(sel)!;
const hostOf = (page: Page) => (COMPUTER.includes(page) ? whose.scoped(own) : own);
const pages = () => PAGES.filter((p) => p.shown?.(hostOf(p)) ?? true);
const named = (id: string) => PAGES.find((p) => p.id === id)!;

export const isOpen = (): boolean => !box().hidden;
/** Only one of the list and the page fits. */
const narrow = (): boolean => getComputedStyle(part(".set-list-title")).display !== "none";

/** Open Settings, on page `id` if given, else where it was left. Where the two don't fit beside each other, without one
 *  that is the list of pages, and each comes over it. */
export function open(id?: string, of = "") {
  if (id) current = id;
  const was = isOpen();
  if (!was) {
    opener = document.activeElement as HTMLElement | null;
    whose.reset();
    if (of) void whose.aim(of, own).then((there) => aimed(there, of));
    furnish();
    box().hidden = false;
    document.getElementById("app")!.inert = true;  // covered: nothing in it is to be reached by Tab or read out
    void whose.read(own, drawList);
  }
  part(".set-shell").classList.toggle("at-list", !id);
  show();
  if (was) return;
  // The keyboard starts where the eye does: at the page's own line in the list, or the title of what came up alone.
  if (narrow()) (id ? part(".set-top h1") : box()).focus({ preventScroll: true });
  else part(".set-nav-item.on").focus({ preventScroll: true });
}

/** Settings for one computer: its own pages. One that can't be reached has none to change: then where it is saved. */
export function openFor(url: string) {
  if (["offline", "refused"].includes(own.stateOf(url))) { computer.pointOnOpen(url); open("computer"); return; }
  open(COMPUTER.includes(named(current)) ? current : COMPUTER[0].id, url);
}

/** The computer Settings was opened for has said more of itself, or didn't answer after all. */
function aimed(there: boolean, url: string) {
  if (!isOpen()) return;
  if (!there) own.toast(`${own.nameAt(url)} can't be reached right now.`);
  if (!there || ["conductor", "voice"].includes(current)) show(); else drawList();
}

/** The room itself: the way out, the search, the list and the pane. */
function furnish() {
  query = "";
  const room = el("div", "set-room"), shell = el("div", "set-shell"), nav = el("nav", "set-nav"), top = el("div", "set-nav-top");
  nav.setAttribute("aria-label", "Settings pages");
  top.dataset.tauriDragRegion = "";
  const leave = el("button", "set-leave") as HTMLButtonElement;
  leave.append(icon("ChevronLeft", 19), el("span", "", "Back to chats"));
  if (!byTouch()) leave.append(el("kbd", "keycap", "Esc"));
  leave.onclick = closeSettings;
  const title = el("h1", "set-list-title", "Settings");
  top.append(leave, title, closer());

  const find = el("label", "set-find"), input = el("input") as HTMLInputElement;
  Object.assign(input, { type: "search", placeholder: "Search settings", autocomplete: "off", spellcheck: false });
  input.setAttribute("aria-label", "Search settings");
  input.oninput = () => search(input.value);
  input.onkeydown = (e) => {
    if (e.key !== "Enter" && e.key !== "ArrowDown") return;
    e.preventDefault();
    part(".set-shell").classList.remove("at-list");  // (a phone's keyboard goes, and what was found is there)
    if (query) part<HTMLElement>(".set-results .set-card :is(button, input, select, summary):not(:disabled)")?.focus();
  };
  find.append(icon("Search", 17), input);
  if (!byTouch()) find.append(el("kbd", "keycap", /Mac/.test(navigator.platform) ? "⌘F" : "Ctrl F"));

  const list = el("div", "set-pages");
  list.onkeydown = (e) => {
    const all = [...list.querySelectorAll<HTMLElement>("button")], at = all.indexOf(document.activeElement as HTMLElement);
    const to = e.key === "ArrowDown" ? at + 1 : e.key === "ArrowUp" ? at - 1 : e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : -1;
    if (at < 0 || !all[to]) return;
    e.preventDefault();
    all[to].focus();
  };
  nav.append(top, find, list);

  const main = el("main", "set-main"), drag = el("div", "set-drag");
  drag.dataset.tauriDragRegion = "";
  main.append(drag);
  shell.append(nav, main);
  room.append(shell);
  box().replaceChildren(room);
}

function closer(): HTMLElement {
  const b = el("button", "icon-btn set-close");
  b.title = "Close";
  b.setAttribute("aria-label", "Close settings");
  b.append(icon("X", 20));
  b.onclick = closeSettings;
  return b;
}

// ---------------------------------------------------------------- the list

function drawList() {
  if (!isOpen()) return;
  const list = part(".set-pages"), held = list.contains(document.activeElement) ? (document.activeElement as HTMLElement).dataset.page ?? "whose" : null;
  const shown = pages(), machines = whose.rows(own), one = machines.length < 2;
  const group = (title: string) => el("h2", "set-group", title);
  const line = (p: Page) => {
    const on = p.id === current && !query, b = el("button", "set-nav-item" + (on ? " on" : "")) as HTMLButtonElement;
    b.type = "button";
    b.dataset.page = p.id;
    if (on) b.setAttribute("aria-current", "page");
    b.append(badge(p), el("span", "", p.label));
    const n = query ? counts.get(p.id) ?? 0 : 0;
    if (n) b.append(el("span", "set-found", `${n} found`));
    b.append(icon("ChevronRight", 18));
    b.onclick = () => go(p.id);
    return b;
  };
  list.replaceChildren(group("This app"), ...APP.filter((p) => shown.includes(p)).map(line),
    group(one ? `Settings for ${own.machine() || "this computer"}` : "Settings for"), ...(one ? [] : [machinePicker(machines)]),
    ...COMPUTER.filter((p) => shown.includes(p)).map(line));
  if (held) list.querySelector<HTMLElement>(held === "whose" ? ".set-whose" : `[data-page=${held}]`)?.focus({ preventScroll: true });
}

function badge(p: Page): HTMLElement {
  const ic = el("span", "set-ic");
  ic.dataset.of = p.id;
  ic.append(icon(p.icon, 15));
  return ic;
}

/** The computer that the pages under it are about, and the others to pick from. */
function machinePicker(machines: whose.Row[]): HTMLElement {
  const now = machines.find((m) => m.on) ?? machines[0], b = el("button", "set-whose") as HTMLButtonElement;
  b.type = "button";
  b.setAttribute("aria-haspopup", "menu");
  b.setAttribute("aria-label", `Settings for ${now.name}. Pick another computer`);
  const stands = el("span", "set-stands", now.stands);
  stands.append(el("span", "set-dot" + (now.off ? "" : " on")));
  b.append(icon("Monitor", 17), el("span", "", now.name), stands, icon("ChevronsUpDown", 15));
  b.onclick = (e) => {
    e.stopPropagation();
    menu(own, b, "Settings for", whose.rows(own).map((m) => ({
      label: m.name, icon: "Monitor", on: m.on, off: m.off, note: m.on && !m.here ? "" : m.stands,
      run: async () => {
        const there = await whose.pick(m.url);
        if (!isOpen()) return;
        if (!there) {  // it went off since it was asked: the pages stay about the one they were
          own.toast(`${m.name} can't be reached right now.`);
          drawList();
          part(".set-whose")?.focus({ preventScroll: true });
          return;
        }
        if (!COMPUTER.includes(named(current))) current = COMPUTER[0].id;  // its own pages are what changed
        show();
        part(".set-whose")?.focus({ preventScroll: true });
      },
    })), 330, "left");
  };
  return b;
}

// ---------------------------------------------------------------- a page

/** To a page, from the list or from what a search found. */
function go(id: string) {
  current = id;
  part(".set-shell").classList.remove("at-list");
  show();
  if (narrow()) part(".set-top h1").focus({ preventScroll: true });
}

/** Draw the open page, and the list that says which it is. */
function show() {
  if (query) { query = ""; part<HTMLInputElement>(".set-find input").value = ""; }
  stopSearch();
  if (!pages().some((p) => p.id === current)) current = pages()[0].id;
  drawList();
  const [body, built] = draw(named(current));
  pane(body);
  void built();
}

function pane(body: HTMLElement) {
  const main = part(".set-main");
  main.querySelectorAll(".set-body").forEach((b) => b.remove());
  main.append(body);
}

/** A page with its title, and what fills it once it is in the window. */
function draw(page: Page): [HTMLElement, () => Promise<void>] {
  const host = hostOf(page), body = el("div", "set-body"), top = el("header", "set-top"), text = el("div", "set-top-text"), side = el("div", "set-top-side"), content = el("div", "set-content");
  body.dataset.page = page.id;
  const back = el("button", "icon-btn set-back"), title = el("h1", "", page.label);
  back.title = "All settings";
  back.setAttribute("aria-label", "All settings");
  back.append(icon("ChevronLeft", 24));
  back.onclick = () => { toList(); };
  title.tabIndex = -1;
  text.append(title, el("p", "set-lead", page.lead(host)));
  top.append(back, text, side, closer());
  body.append(top, content);
  return [body, () => fill(page, content, { side, glance: false })];
}

const fill = (page: Page, content: HTMLElement, place: Place): Promise<void> =>
  Promise.resolve(page.build(content, hostOf(page), place)).catch((err) => own.toast(String(err)));

/** Draw the open page again (something it shows changed, e.g. the voice was switched on elsewhere). With
 *  `id`, only if that is the page open, or among what was found. */
export function refresh(id?: string) {
  if (!isOpen()) return;
  if (query) { for (const f of found.values()) if (!id || f.page.id === id) again(f); return; }
  if (id && id !== current) return;
  const old = part(".set-body:not([hidden])"), page = named(current);
  if (!pages().includes(page)) { show(); return; }
  // Drawn off to the side and swapped in whole once it has what it shows, at the same scroll: tearing the
  // page down and waiting on the computer left it blank for a frame (the flicker behind a switch).
  const [fresh, built] = draw(page);
  fresh.hidden = true;
  old.after(fresh);
  void built().then(() => {
    if (!fresh.isConnected) return;
    const top = old.scrollTop, held = spot(old);
    fresh.parentElement!.querySelectorAll(".set-body").forEach((b) => { if (b !== fresh) b.remove(); });
    fresh.hidden = false;
    fresh.scrollTop = top;
    hold(fresh, held);
  });
}

const REACHED = "button, input, select, textarea, summary, a[href], [tabindex]";
const lineOf = (node: Element) => node.closest(".set-row")?.querySelector(".set-label")?.textContent ?? "";

/** Where the keyboard is in a page, so that it is there again in the one drawn in its place. */
function spot(body: HTMLElement): { line: string; tag: string; nth: number } | null {
  const a = document.activeElement;
  if (!a || a === body || !body.contains(a)) return null;
  return { line: lineOf(a), tag: a.tagName, nth: [...body.querySelectorAll(REACHED)].indexOf(a) };
}
function hold(body: HTMLElement, at: ReturnType<typeof spot>) {
  if (!at) return;
  const all = [...body.querySelectorAll<HTMLElement>(REACHED)], next = all[Math.min(at.nth, all.length - 1)];
  // A line that is gone leaves the keyboard on the button that took its place, never in somebody else's text field.
  (all.find((n) => at.line && n.tagName === at.tag && lineOf(n) === at.line)
    ?? (next?.tagName === "BUTTON" && at.tag === "BUTTON" ? next : part(".set-body:not([hidden]) h1"))).focus({ preventScroll: true });
}

// ---------------------------------------------------------------- search

interface Found { page: Page; box: HTMLElement; content: HTMLElement }
const found = new Map<string, Found>();      // every page, as the search reads it
const counts = new Map<string, number>();    // page → how many of its settings are found
let watch: MutationObserver | null = null;
let soon = 0;

function search(text: string) {
  const before = query;
  query = text.trim();
  if (!query) { if (before) show(); return; }
  if (!found.size) startSearch();
  sift();
}

/** Every page is built once, and what matches is left in sight: its switches and menus are the real ones. */
function startSearch() {
  const body = el("div", "set-body set-results"), top = el("header", "set-top"), text = el("div", "set-top-text"), title = el("h1"), lead = el("p", "set-lead"), all = el("div", "set-content");
  title.setAttribute("role", "status");
  title.tabIndex = -1;
  text.append(title, lead);
  top.append(text, closer());
  body.append(top, all);
  pane(body);
  for (const page of pages()) {
    const f: Found = { page, box: el("section", "set-from-page out"), content: el("div") };
    f.box.dataset.page = page.id;
    found.set(page.id, f);
    all.append(f.box);
    again(f);
  }
  watch = new MutationObserver(() => { window.clearTimeout(soon); soon = window.setTimeout(sift, 30); });
  watch.observe(all, { childList: true, subtree: true });
}

function again(f: Found) {
  const held = spot(f.box), head = el("div", "set-from"), side = el("div", "set-top-side"), content = el("div");
  head.append(badge(f.page), el("h2", "", f.page.label), side, button("Open page", () => go(f.page.id), { cls: "chip-btn bordered plain set-open" }));
  const put = () => { f.content = content; f.box.replaceChildren(head, content); hold(f.box, held); };
  if (f.page.closed) { put(); return; }
  if (!f.box.firstChild) put();  // the first time there is nothing to keep in sight meanwhile
  else { content.hidden = true; f.box.append(content); }
  void fill(f.page, content, { side, glance: true }).then(() => { if (content.hidden && f.box.contains(content)) { content.hidden = false; put(); } });
}

/** Leave in sight what has every word of the search, in its own words, its section's or its page's. */
function sift() {
  if (!query || !isOpen()) return;
  const terms = query.toLowerCase().split(/\s+/), marks: Range[] = [];
  let total = 0, some = false;
  counts.clear();
  for (const { page, box: place, content } of found.values()) {
    const about = `${page.label} ${page.words ?? ""}`.toLowerCase();
    let n = 0;
    for (const sect of content.querySelectorAll<HTMLElement>(".set-section")) {
      const title = sect.querySelector(".set-title")?.textContent?.toLowerCase() ?? "";
      let any = false;
      // (One of a few is one setting, and is no use without the others.)
      for (const unit of sect.querySelectorAll<HTMLElement>(".set-card > *")) {
        const text = `${unit.querySelector(".set-text, .set-theme") ? [...unit.querySelectorAll(".set-text, .set-theme, .mem-topic")].map((t) => t.textContent).join(" ") : unit.textContent} ${unit.dataset.words ?? ""} ${title}`.toLowerCase();
        const hit = terms.every((t) => text.includes(t) || about.includes(t)) && terms.some((t) => text.includes(t));
        unit.classList.toggle("out", !hit);
        if (hit) { n++; any = true; marks.push(...rangesOf(unit, terms)); if (unit instanceof HTMLDetailsElement) unit.open = matchesInside(unit, terms); }
      }
      sect.classList.toggle("out", !any);
    }
    const named = terms.every((t) => about.includes(t));
    place.classList.toggle("out", !n && !named);
    some ||= named;
    total += n;
    counts.set(page.id, n);
  }
  const title = part(".set-results h1"), lead = part(".set-results .set-lead");
  const head = total ? `${total} ${total === 1 ? "setting" : "settings"} for “${query}”` : some ? `Pages for “${query}”` : `Nothing for “${query}”`;
  if (title.textContent !== head) title.textContent = head;
  lead.textContent = total ? "Change them right here, or open their page." : some ? "Open the page to see what is on it." : "Try another word for it, or look through the pages on the left.";
  highlight(marks);
  drawList();
}

const matchesInside = (fold: HTMLElement, terms: string[]) => [...fold.querySelectorAll(".set-row ~ .set-row")].some((r) => terms.some((t) => r.textContent!.toLowerCase().includes(t)));

/** Where the words stand in a row, to be marked without touching it. */
function* rangesOf(unit: HTMLElement, terms: string[]): Generator<Range> {
  for (const text of unit.querySelectorAll(".set-text, .set-theme-words")) {
    const walk = document.createTreeWalker(text, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      const says = node.nodeValue!.toLowerCase();
      for (const t of terms) for (let at = says.indexOf(t); at >= 0; at = says.indexOf(t, at + t.length)) {
        const r = document.createRange();
        r.setStart(node, at);
        r.setEnd(node, at + t.length);
        yield r;
      }
    }
  }
}

/** (A web view from before it could mark text without changing it goes without.) */
function highlight(ranges: Range[]) {
  if (!("highlights" in CSS)) return;
  if (ranges.length) CSS.highlights.set("set-found", new Highlight(...ranges)); else CSS.highlights.delete("set-found");
}

function stopSearch() {
  watch?.disconnect();
  watch = null;
  window.clearTimeout(soon);
  found.clear();
  counts.clear();
  highlight([]);
}

// Find is this page's own while it is open: the chats under it are out of sight.
window.addEventListener("keydown", (e) => {
  if (!isOpen() || !document.getElementById("sheet")!.hidden || shortcuts.capturing() || e.code !== "KeyF" || e.altKey || e.shiftKey || !(e.metaKey || e.ctrlKey)) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const input = part<HTMLInputElement>(".set-find input");
  if (narrow()) part(".set-shell").classList.add("at-list");
  input.focus();
  input.select();
}, true);

// ---------------------------------------------------------------- ways out

/** Where only one fits, back from a page to the list of them. False where there is no such step. */
function toList(): boolean {
  const shell = part(".set-shell");
  if (!narrow() || shell.classList.contains("at-list")) return false;
  shell.classList.add("at-list");
  part(`.set-nav-item[data-page=${current}]`)?.focus({ preventScroll: true });
  return true;
}

/** Escape (Back, in a browser): the search first, then the page where it is over the list, then Settings. */
export function escape() {
  if (query) { show(); part<HTMLInputElement>(".set-find input").focus({ preventScroll: true }); }
  else if (!toList()) closeSettings();
}

export function closeSettings() {
  if (!isOpen()) return;
  stopSearch();
  query = "";
  box().hidden = true;
  box().replaceChildren();  // what a page was watching stops with it
  document.getElementById("app")!.inert = false;
  if (opener?.isConnected) opener.focus({ preventScroll: true });
  opener = null;
  own.closed();
}

// ---------------------------------------------------------------- what the window has to tell

/** Settings › Computers with the form to add one already open. */
export function addComputer() {
  computer.addOnOpen();
  open("computer");
}

/** Settings › Conductor, at letting one of them work on all the computers. */
export function openLinking() {
  linking.startOnOpen();
  open("conductor");
}

/** How Conductor stands changed, and where it works with it. */
export function conductorChanged() {
  if (!isOpen()) return;
  linking.refresh();
  conductor.changed();
  goOn();
}

/** Another computer was what Conductor's questions waited for, and now there is one. */
function goOn() {
  if (linking.due() && current === "computer" && !query) open("conductor");
}

/** One of the others came on or went off. */
export function computersStand() {
  if (!isOpen()) return;
  drawList();
  computer.named();
}

/** Another computer is the one this window talks to, or one was added, named or removed; `hello` when it only said who it is. */
export function computersChanged(hello = false) {
  if (!isOpen()) return;
  void whose.read(own, drawList).then(() => { drawList(); if (hello) computer.named(); else refresh(); goOn(); });
}

/** An update of the computer's Vision, started from a page, went a step further. */
export function updateChanged() {
  if (isOpen()) about.updateChanged();
}
