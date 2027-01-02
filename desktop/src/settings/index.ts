// Settings: a sheet with its pages listed down the left, like the system's own settings. Each page is a
// file of its own in this folder: it builds its body from the pieces in ui.ts and reaches the rest of the
// window through `host`.

import type { Computer } from "../computers";
import { IconName, icon } from "../icons";
import { isDesktop, isNarrow } from "../platform";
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
import * as linking from "./linking";
import * as about from "./about";

/** What the pages need from the window (main.ts). */
export interface SettingsHost {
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
  switchComputer(url: string): Promise<void>;
  /** Forget a saved computer; the current one gives way to the next saved, else the connect screen. */
  forgetComputer(url: string): Promise<void>;
  /** Pair another computer beside the saved ones (a pasted `vision pair` code works as the url) and switch to
   *  it; rejects with what went wrong. */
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
  folderMenu(anchor: HTMLElement, current: string, pick: (path: string, label: string) => void): void;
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

export interface Page {
  id: string;
  label: string;
  icon: IconName;
  /** Fill `body`. Rows that need the server may arrive after it returns. */
  build(body: HTMLElement, host: SettingsHost): void | Promise<void>;
  /** Left out of the list when false (e.g. subscriptions on another computer). */
  shown?(host: SettingsHost): boolean;
}

const PAGES: Page[] = [
  general.page, chats.page, voice.page, notifications.page, shortcuts.page,
  memory.page, permissions.page, accounts.page, computer.page, about.page,
];

let host: SettingsHost;
let current = "general";

export function setHost(h: SettingsHost) {
  host = h;
}

/** Open Settings, on `page` if given, else where it was left. On a phone that is the list of pages, and each comes over it. */
export function open(id?: string) {
  if (id) current = id;
  const sheet = document.getElementById("settings")!;
  const card = document.getElementById("settings-card")!;
  card.classList.add("set-paged");
  card.classList.toggle("at-list", isNarrow() && !id);
  const pages = PAGES.filter((p) => p.shown?.(host) ?? true);
  if (!pages.some((p) => p.id === current)) current = pages[0].id;

  const nav = el("nav", "set-nav");
  const title = el("div", "set-nav-title", "Settings");
  nav.append(title);
  for (const p of pages) {
    const b = el("button", "set-nav-item" + (p.id === current ? " on" : ""));
    b.dataset.page = p.id;
    // As on the phone: each page's icon white on a square of its own colour.
    const ic = el("span", "set-nav-ic");
    ic.append(icon(p.icon, 15));
    b.append(ic, el("span", "", p.label));
    b.onclick = () => open(p.id);
    nav.append(b);
  }

  const page = pages.find((p) => p.id === current)!;
  const head = el("div", "set-head");
  const close = el("button", "icon-btn set-close");
  close.title = "Close";
  close.append(icon("X", 16));
  close.onclick = closeSettings;
  head.append(el("h2", "", page.label), close);
  if (!isDesktop) {  // (shown where the pages don't fit beside their list: web.css)
    const shut = close.cloneNode(true) as HTMLElement;
    shut.onclick = closeSettings;
    title.append(shut);
    const back = el("button", "icon-btn set-back");
    back.title = "All settings";
    back.setAttribute("aria-label", "All settings");
    back.append(icon("ChevronLeft", 20));
    back.onclick = toList;
    head.prepend(back);
  }
  const body = el("div", "set-body");
  body.dataset.page = page.id;
  const main = el("div", "set-main");
  main.append(head, body);

  card.replaceChildren(nav, main);
  sheet.hidden = false;
  Promise.resolve(page.build(body, host)).catch((err) => host.toast(String(err)));
}

/** Draw the open page again (something it shows changed, e.g. the voice was switched on elsewhere). With
 *  `id`, only if that is the page open. */
export function refresh(id?: string) {
  if (!isOpen() || (id && id !== current)) return;
  const old = document.querySelector<HTMLElement>("#settings-card .set-body:not([hidden])");
  const page = PAGES.find((p) => p.id === current);
  if (!old || !page || old.dataset.page !== current) { open(current); return; }
  // Drawn off to the side and swapped in whole once it has what it shows, at the same scroll: tearing the
  // page down and waiting on the computer left it blank for a frame (the flicker behind a switch).
  const fresh = el("div", "set-body");
  fresh.dataset.page = current;
  fresh.hidden = true;
  old.after(fresh);
  Promise.resolve(page.build(fresh, host)).then(() => {
    if (!fresh.isConnected) return;
    const top = old.scrollTop;
    fresh.parentElement!.querySelectorAll(".set-body").forEach((b) => { if (b !== fresh) b.remove(); });
    fresh.hidden = false;
    fresh.scrollTop = top;
  }).catch((err) => { fresh.remove(); host.toast(String(err)); });
}

/** On a phone, back from a page to the list of them. False where there is no such step. */
export function toList(): boolean {
  const card = document.getElementById("settings-card")!;
  if (!isNarrow() || !isOpen() || card.classList.contains("at-list")) return false;
  card.classList.add("at-list");
  return true;
}

export function isOpen(): boolean {
  const card = document.getElementById("settings-card")!;
  return !document.getElementById("settings")!.hidden && card.classList.contains("set-paged");
}

/** Settings › Computers with the form to add one already open. */
export function addComputer() {
  computer.addOnOpen();
  open("computer");
}

/** Settings › Computers, at letting one Conductor work on them all. */
export function openLinking() {
  linking.startOnOpen();
  open("computer");
}

/** How Conductor stands changed, and where it works with it. */
export function conductorChanged() {
  if (!isOpen()) return;
  linking.refresh();
  general.conductorChanged();
}

/** An update of the computer's Vision, started from a page, went a step further. */
export function updateChanged() {
  if (isOpen()) about.updateChanged();
}

export function closeSettings() {
  document.getElementById("settings")!.hidden = true;
  document.getElementById("settings-card")!.classList.remove("set-paged");
}
