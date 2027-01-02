// The History sheet: every earlier conversation on every computer that can be reached, with any provider, newest first under Today /
// Yesterday / … headings, as the phone's Conversations sheet has them (GET /sessions). Picking one opens it as
// its own chat (a `resume`), or switches to the chat that already has it. Its search box filters the titles and,
// a moment later, asks the server what was said in the open chats (GET /search). main.ts opens it.

import type { Source } from "./http";
import { icon } from "./icons";
import { Json, el } from "./render";
import { providerTint, providerTitle } from "./usage";

export interface HistoryHost {
  /** The computers that can be reached, and how each is asked. */
  sources: () => Source[];
  /** Open an earlier conversation as a chat of its own, on the computer it was had on. */
  resume: (url: string, id: string, provider: string) => void;
  /** Show an open chat, with the newest message holding `query` in view ("" for none). */
  openHit: (url: string, chat: string, query: string) => void;
  /** An open chat's title (null: it isn't open). */
  title: (url: string, chat: string) => string | null;
}

/** One of them or a search hit, and the computer it is on. */
interface Found { on: Source; r: Json }

let host: HistoryHost;
let rows: Found[] | null = null;  // the last GET /sessions; kept between openings so the sheet fills at once
let error = "";
let filter = "";                  // "" = every provider
let query = "";
let hits: { query: string; list: Found[] } = { query: "", list: [] }; // the server's answer for `query`
let searchTimer = 0;
let body: HTMLElement | null = null;

export function setHost(h: HistoryHost) {
  host = h;
}

/** Open the sheet, its search box focused, and read the list again. */
export function open() {
  const sheet = document.getElementById("sheet")!;
  const card = document.getElementById("sheet-card")!;
  card.className = "settings-card history-card";
  query = "";
  hits = { query: "", list: [] };
  const head = el("div", "set-head");
  const close = el("button", "icon-btn set-close");
  close.append(icon("X", 16));
  close.title = "Close";
  close.onclick = () => { sheet.hidden = true; };
  head.append(el("h2", "", "History"), close);
  const search = el("label", "history-search");
  const input = el("input") as HTMLInputElement;
  input.placeholder = "Search conversations";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.oninput = () => onSearch(input.value);
  input.onkeydown = (e) => {
    if (e.key === "Escape" && input.value) { e.preventDefault(); e.stopPropagation(); input.value = ""; onSearch(""); }
    if (e.key === "Enter") body?.querySelector<HTMLElement>(".history-row")?.click();
  };
  search.append(icon("Search", 15), input);
  body = el("div", "set-body history-body");
  card.replaceChildren(head, search, body);
  sheet.hidden = false;
  draw();
  input.focus();
  void load();
}

/** Ask each computer, and merge what comes: a slow one's are added when it answers. */
async function load() {
  const all = host.sources(), got = new Map<string, Found[]>(), had = rows;
  let no = "";
  await Promise.all(all.map(async (on) => {
    try { got.set(on.url, ((await on.http("GET", "sessions")) as Json[]).map((r) => ({ on, r }))); } catch (e) { no = String(e); return; }
    // (until one has answered, what it said the last time the sheet was open stands)
    rows = all.flatMap((s) => got.get(s.url) ?? (had ?? []).filter((f) => f.on.url === s.url)).sort((a, b) => (b.r.updated ?? 0) - (a.r.updated ?? 0));
    draw();
  }));
  error = got.size ? "" : no || "No computer can be reached.";  // the last list, if any, stays on screen
  if (!got.size) draw();
}

function onSearch(value: string) {
  query = value.trim().toLowerCase();
  draw();
  clearTimeout(searchTimer);
  if (query.length < 2) { hits = { query: "", list: [] }; return; }
  const asked = query;
  searchTimer = window.setTimeout(async () => {
    // (an older Vision has no /search: titles still filter)
    const lists = await Promise.all(host.sources().map((on) => on.http("GET", "search", { q: asked }).then((l: Json[]) => l.map((r) => ({ on, r })), () => [])));
    if (query === asked) { hits = { query: asked, list: lists.flat() }; draw(); }
  }, 220);
}

const close = () => { document.getElementById("sheet")!.hidden = true; };

function draw() {
  if (!body?.isConnected) return;
  const box = body;
  const scroll = box.scrollTop;
  box.replaceChildren();
  const providers = [...new Set((rows ?? []).map(({ r }) => r.provider as string).filter(Boolean))];
  if (providers.length > 1) box.append(chips(providers));

  // The words said in open chats, above the titles: what a search is usually after.
  const said = query && hits.query === query ? hits.list.filter(({ on, r }) => r.role !== "title" && host.title(on.url, r.chat) !== null) : [];
  if (said.length) box.append(group("In open chats", said.map(hitRow)));

  if (!rows) {
    if (error && !said.length) {
      const empty = el("div", "usage-empty");
      const again = el("button", "chip-btn bordered", "Try again");
      again.onclick = () => { error = ""; draw(); void load(); };
      empty.append(icon("CircleAlert", 26), el("b", "", "Couldn't load conversations"), el("span", "dim small", error), again);
      box.append(empty);
    } else if (!error) {
      box.append(group("Today", Array.from({ length: 6 }, () => placeholder())));
    }
    return;
  }
  if (!rows.length && !said.length) {
    const empty = el("div", "usage-empty");
    empty.append(icon("MessageSquare", 26), el("b", "", "No earlier conversations"),
      el("span", "dim small", "Chats you have with Vision, here, on the phone or in a terminal, show up here."));
    box.append(empty);
    return;
  }

  const shown = rows.filter(({ r }) => (!filter || r.provider === filter)
    && (!query || String(r.title ?? "").toLowerCase().includes(query)));
  let current = "";
  let list: HTMLElement[] = [];
  const flush = () => { if (list.length) box.append(group(current, list)); list = []; };
  for (const f of shown) {
    const r = f.r, title = r.updated ? groupOf(r.updated) : "";
    if (title !== current) { flush(); current = title; }
    list.push(row(f));
  }
  flush();
  if (!shown.length && !said.length) {
    box.append(el("p", "dim history-none", query ? (query.length >= 2 && hits.query !== query ? "Searching…" : "Nothing matches.") : "Nothing here yet."));
  }
  box.scrollTop = scroll;
}

/** All, then a chip per provider with its count. */
function chips(providers: string[]): HTMLElement {
  const bar = el("div", "history-chips");
  const chip = (id: string, label: string, count: number) => {
    const b = el("button", "history-chip" + (filter === id ? " on" : ""));
    if (id) { const dot = el("span", "history-dot"); dot.style.background = providerTint(id); b.append(dot); }
    b.append(el("span", "", label), el("span", "history-count", String(count)));
    b.onclick = () => { filter = id; draw(); };
    return b;
  };
  bar.append(chip("", "All", rows!.length));
  for (const p of providers) bar.append(chip(p, providerTitle(p), rows!.filter(({ r }) => r.provider === p).length));
  return bar;
}

/** A date's heading, then its rows on one rounded card. */
function group(title: string, items: HTMLElement[]): HTMLElement {
  const box = el("section", "history-group");
  if (title) box.append(el("h3", "", title));
  const card = el("div", "history-list");
  card.append(...items);
  box.append(card);
  return box;
}

/** A conversation: its title, then its provider's dot, the model, the computer where there are several, a green dot if it is
 *  open, and when. */
function row({ on, r }: Found): HTMLElement {
  const item = el("button", "history-row");
  const title = String(r.title || "Untitled");
  item.append(el("span", "history-title", title));
  const meta = el("span", "history-meta");
  const dot = el("span", "history-dot");
  dot.style.background = providerTint(r.provider);
  meta.append(dot, el("span", "history-model", r.model || providerTitle(r.provider)));
  if (on.name) meta.append(el("span", "history-on", `· ${on.name}`));
  if (r.current) { const open = el("span", "history-open"); open.title = "Open"; meta.append(open); }
  meta.append(el("span", "history-when", stamp(r)));
  item.append(meta);
  item.title = r.current ? `${title} (open: switches to it)` : title;
  item.onclick = () => {
    close();
    if (r.current && r.chat) host.openHit(on.url, r.chat, "");
    else host.resume(on.url, r.id, r.provider);
  };
  return item;
}

/** A search hit in an open chat: its title, and the line that matched with the words picked out. */
function hitRow({ on, r: h }: Found): HTMLElement {
  const item = el("button", "history-row");
  const title = el("span", "history-title", host.title(on.url, h.chat) ?? h.title ?? "Chat");
  if (on.name) title.append(el("span", "history-on", ` · ${on.name}`));
  item.append(title);
  const line = el("span", "history-meta history-snippet");
  const words = query.split(/\s+/).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = String(h.snippet ?? "").split(new RegExp(`(${words.join("|")})`, "ig"));
  parts.forEach((part, i) => line.append(i % 2 ? el("mark", "", part) : document.createTextNode(part)));
  item.append(line);
  item.title = h.snippet ?? "";
  const q = query;
  item.onclick = () => { close(); host.openHit(on.url, h.chat, q); };
  return item;
}

function placeholder(): HTMLElement {
  const item = el("div", "history-row loading");
  item.append(el("span", "history-title", "A conversation title that runs"), el("span", "history-meta", "Claude · 2:14 PM"));
  return item;
}

/** Today, Yesterday, Previous 7 days, Previous 30 days, then one per month. */
function groupOf(updated: number): string {
  const now = new Date();
  const date = new Date(updated * 1000);
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(now) - day(date)) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  if (days < 30) return "Previous 30 days";
  return date.toLocaleDateString(undefined, date.getFullYear() === now.getFullYear() ? { month: "long" } : { month: "long", year: "numeric" });
}

/** Time of day for today and yesterday, weekday within the week, the date beyond. */
function stamp(r: Json): string {
  if (!r.updated) return r.age ?? "";
  const date = new Date(r.updated * 1000);
  const days = (Date.now() - date.getTime()) / 86400000;
  if (days < 2 && ["Today", "Yesterday"].includes(groupOf(r.updated))) return date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  if (days < 7) return date.toLocaleDateString(undefined, { weekday: "long" });
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
