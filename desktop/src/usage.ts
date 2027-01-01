// The Usage sheet: each subscription's windows (session, week, a model's own week) as a bar with when it
// resets beneath, and the resets it has banked, as the phone's Usage screen has them (GET /usage). It reads
// usage again every time it opens, each provider on its own so a slow one holds up nobody; the last report
// stays on screen meanwhile. main.ts opens it.

import { IconName, icon } from "./icons";
import { say } from "./motion";
import { Json, el } from "./render";

export interface UsageHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  /** The chat on screen: its brain answers for its own provider. */
  chat: () => string | null;
  /** The provider of the chat on screen, whose session the header's ring shows. */
  provider: () => string | null;
  /** The account a provider runs on there (the chat's or new chat's own, else where new chats start); null when not known. */
  account: (provider: string) => string | null;
}

let host: UsageHost;
let rows: Map<string, Json> | null = null;       // account key (keyOf) → its last row; null until anything is read
const unnamed = new Map<string, string>();       // provider → the key that answered when no account was named
let fetchedAt = 0;                 // when it came, ms
let error = "";                    // why the last read failed
let refreshing = false;
const reads = new Map<string, Promise<void>>();  // account key → its read on its way
const readAt = new Map<string, number>();        // account key → when its windows were last heard, ms
let names: string[] | null = null;               // the providers with usage; null until /providers says (an older server never does)
let computer = 0;                                // counts the computers talked to: an answer from the last one is dropped
let ringFor: string | null = null;               // the account key the ring last followed
let later = 0;                                   // the ring's read put off until the next read is due
let tints: Record<string, string> | null = null; // GET /providers: how the computer draws each provider
let body: HTMLElement | null = null;             // the sheet's body while it's open
const outcomes = new Map<string, { ok: boolean; message: string }>(); // provider → what a Use tap said, until it closes
let confirming = "";               // "<provider>/<index>": the banked reset whose Use is asking to be sure
let spending = "";
let ticker = 0;

export function setHost(h: UsageHost) {
  host = h;
}

// The phone's fallbacks (ProviderStyle) for before /providers answers, or a computer that doesn't say.
const TINT: Record<string, string> = { claude: "#d97857", codex: "#0f997a", grok: "#5c6680", local: "#6161ed" };
const ICON: Record<string, IconName> = { claude: "Sparkles", codex: "Terminal", grok: "Zap", local: "Monitor" };
const ORDER = ["claude", "codex", "grok", "local"];
const TITLE: Record<string, string> = { claude: "Claude", codex: "Codex", grok: "Grok", local: "Local" };

const tintOf = (p: string) => tints?.[p] || TINT[p] || "#8a8799";
export const providerTint = tintOf;
export const providerTitle = (p: string) => TITLE[p] ?? (p ? p[0].toUpperCase() + p.slice(1) : "");

/** Where a row is kept: each account of a provider has limits of its own. */
const keyOf = (provider: string, account?: string | null) => (account ? `${provider}@${account}` : provider);

/** The key of the account a provider runs on for the chat on screen. */
function keyNow(provider: string): string {
  const account = host.account(provider);
  return account ? keyOf(provider, account) : unnamed.get(provider) ?? provider;
}

const rowNow = (provider: string): Json | undefined => rows?.get(keyNow(provider));

/** One row per provider: the account's that the chat on screen runs on. */
function rowsNow(): Json[] {
  const providers = new Set([...(rows?.values() ?? [])].map((r) => r.provider as string));
  return [...providers].map(rowNow).filter((r): r is Json => !!r);
}

// ---------------------------------------------------------------- the header's ring

const FOLLOW_MS = 120_000;  // a figure this new is good enough on a chat or account switch: Claude refuses frequent reads

/** The window the ring shows: the chat's own account's session (a new chat's: its picked model's), else the first provider's in the house order; a plan with no
 * session limit (only a week or a month) shows that one instead. As the phone's top bar. */
function ringWindow(): Json | null {
  const providers = rowsNow();
  if (!providers.length) return null;
  const want = host.provider();
  // Not read yet: a dash, never another account's figure.
  if (want && !rowNow(want) && (names?.includes(want) || host.account(want))) return null;
  const mine = providers.find((p) => p.provider === want)
    ?? [...providers].sort((a, b) => rankOf(a.provider) - rankOf(b.provider)).find((p) => (p.windows ?? []).length);
  const windows: Json[] = (mine?.windows ?? []).filter((w: Json) => typeof w.used_percent === "number");
  return (windows.find((w) => w.label === "Current session") ?? windows[0]) ?? null;
}

/** The ring: the number inside a ring that fills to it, green under 60, yellow under 85, red past that (the
 * widgets' colours); a dash until usage has been read. */
export function drawRing() {
  const ring = document.getElementById("usage-ring");
  if (!ring) return;
  const w = ringWindow();
  const pct: number | null = w?.used_percent ?? null, want = host.provider();
  const shown = pct === null ? null : Math.max(0, Math.min(100, pct));
  ring.style.setProperty("--fill", String(shown ?? 0));
  ring.dataset.level = shown === null ? "" : shown < 60 ? "ok" : shown < 85 ? "warn" : "full";
  say(document.getElementById("usage-ring-text")!, `ring:${want ? keyNow(want) : ""}`, shown === null ? "–" : String(Math.round(shown)));
  ring.title = shown === null ? "Usage" : `Usage: ${Math.round(shown)}% of this ${title(w!.label ?? "").toLowerCase()} used`;
}

/** Another chat on screen, or another account under it: the ring shows that one's, read if it's a change. */
export function followChat() {
  drawRing();
  const want = host.provider();
  const key = want && keyNow(want);
  if (!key || key === ringFor) return;
  ringFor = key;
  if (Date.now() - (readAt.get(key) ?? 0) >= FOLLOW_MS) void refreshRing();
}

/** Read the ring's provider again: when the chat comes online, and after a reply that didn't say its limits
 * itself. Coalesce requests within 15 seconds. */
export async function refreshRing() {
  drawRing();
  const known = await withUsage();
  if (!known) { if (!refreshing && Date.now() - fetchedAt >= 15_000) void load(); return; }
  const want = host.provider();
  const p = want && known.includes(want) ? want : known[0];
  const wait = (readAt.get(keyNow(p)) ?? 0) + 15_000 - Date.now();
  if (wait > 0) {
    later ||= window.setTimeout(() => { later = 0; void refreshRing(); }, wait);
    return;
  }
  read(p).catch(() => {});  // the last figure stays
}

/** A reply ended saying how full its account's windows are: they go straight on the ring and the sheet.
 * Whether it said anything. */
export function seen(row: Json | undefined): boolean {
  const windows: Json[] = row?.windows ?? [];
  if (!windows.length) return false;
  const key = keyOf(row!.provider, row!.account);
  const old = rows?.get(key);
  const fresh = new Map(windows.map((w) => [w.label, w]));
  // The week named without a session: this plan has no session limit (any more), so the old one goes.
  const noSession = fresh.has("Current week") && !fresh.has("Current session");
  const had: Json[] = (old?.windows ?? []).filter((w: Json) => !(noSession && w.label === "Current session"));
  const kept = had.map((w: Json) => { const f = fresh.get(w.label); fresh.delete(w.label); return f ?? w; });
  put(key, { label: providerTitle(row!.provider), ...old, provider: row!.provider, windows: [...kept, ...fresh.values()], source: "live", error: null });
  return true;
}

/** One account's row, in place of the one it had. */
function put(key: string, row: Json) {
  (rows ??= new Map()).set(key, row);
  readAt.set(key, Date.now());
  draw();
  drawRing();
}

/** The providers with usage to read, and how the computer draws each; null from a server that doesn't say. */
async function withUsage(): Promise<string[] | null> {
  if (names) return names;
  try {
    const rows: Json[] = (await host.http("GET", "providers")).providers ?? [];
    tints = Object.fromEntries(rows.filter((p) => p.tint).map((p) => [p.name, p.tint]));
    const found = rows.filter((p) => p.has_usage).map((p) => p.name as string);
    if (found.length) names = found.sort((a, b) => rankOf(a) - rankOf(b));
  } catch { /* asked again next time */ }
  return names;
}

const rankOf = (p: string) => (ORDER.includes(p) ? ORDER.indexOf(p) : 99);

/** Read one provider, for the account it runs on now; a second ask while it is on its way shares the answer. */
function read(provider: string): Promise<void> {
  const account = host.account(provider);
  const asking = keyNow(provider);
  let going = reads.get(asking);
  if (!going) {
    const chat = host.chat();
    const asked = computer;
    const ask = async (wait: boolean): Promise<void> => {
      const before = new Map(readAt);
      const r: Json = await host.http("GET", "usage", { provider, ...(chat ? { chat } : {}), ...(account ? { account } : {}), ...(wait ? { wait: true } : {}) });
      if (asked !== computer) return;
      let pending = false;
      for (const row of r.providers ?? []) {
        const key = keyOf(row.provider, row.account?.id ?? account);
        if (!account) unnamed.set(row.provider, key);
        // A reply that arrived during this read keeps its windows alongside the plan and other limits.
        const live = readAt.get(key) === before.get(key) ? undefined : rows?.get(key);
        put(key, row);
        if (live) seen({ provider: row.provider, account: row.account?.id ?? account, windows: live.windows });
        pending ||= !!row.pending;
      }
      // An older figure stood in for a slow read: that shows meanwhile, and the new one is waited for.
      if (pending && !wait) await ask(true);
    };
    going = ask(false).finally(() => { if (asked === computer) reads.delete(asking); });
    reads.set(asking, going);
  }
  return going;
}

/** Another computer's usage is its own: nothing of this one's stays. */
export function forget() {
  computer++;
  rows = null;
  unnamed.clear();
  ringFor = null;
  names = tints = null;
  fetchedAt = 0;
  reads.clear();
  readAt.clear();
  window.clearTimeout(later);
  later = 0;
  drawRing();
}

/** Open the sheet and read usage again. */
export function open() {
  const sheet = document.getElementById("settings")!;
  const card = document.getElementById("settings-card")!;
  card.className = "settings-card";
  outcomes.clear();
  confirming = "";
  const head = el("div", "set-head");
  const actions = el("div", "set-buttons");
  const refresh = el("button", "icon-btn usage-refresh");
  refresh.append(icon("RotateCcw", 15));
  refresh.title = "Refresh";
  refresh.onclick = () => void load();
  const close = el("button", "icon-btn");
  close.append(icon("X", 16));
  close.title = "Close";
  close.onclick = () => { sheet.hidden = true; };
  actions.append(refresh, close);
  head.append(el("h2", "", "Usage"), actions);
  body = el("div", "set-body usage-body");
  card.replaceChildren(head, body);
  sheet.hidden = false;
  window.clearInterval(ticker);
  // "Updated 3 min ago" ticks over while the sheet is open; it stops once something else takes the sheet.
  ticker = window.setInterval(() => {
    if (!body?.isConnected || sheet.hidden) { window.clearInterval(ticker); body = null; return; }
    drawUpdated();
    if (!document.hidden && Date.now() - fetchedAt >= 30_000) void load();
  }, 15000);
  draw();
  void load();
}

async function load() {
  if (refreshing) return;
  refreshing = true;
  draw();
  error = "";
  const known = await withUsage();
  if (known) {
    const failed = (await Promise.allSettled(known.map(read))).filter((r) => r.status === "rejected");
    if (failed.length) error = String(failed[0].reason);  // its last row, if any, stays on screen
    if (failed.length < known.length) fetchedAt = Date.now();
  } else {
    try {
      const chat = host.chat();
      for (const row of (await host.http("GET", "usage", { provider: "all", ...(chat ? { chat } : {}) })).providers ?? []) put(keyNow(row.provider), row);
      rows ??= new Map();
      fetchedAt = Date.now();
    } catch (e) {
      error = String(e);
    }
  }
  refreshing = false;
  draw();
  drawRing();
}

function draw() {
  if (!body?.isConnected) return;
  const box = body;
  box.parentElement?.querySelector(".usage-refresh")?.classList.toggle("spinning", refreshing);
  if (!rows && !refreshing && error) {
    const empty = el("div", "usage-empty");
    const again = el("button", "chip-btn bordered", "Try again");
    again.onclick = () => void load();
    empty.append(icon("CircleAlert", 26), el("b", "", "Couldn't read usage"), el("span", "dim small", error), again);
    box.replaceChildren(empty);
    return;
  }
  box.replaceChildren(el("p", "usage-updated dim small"));
  drawUpdated();
  const shown = new Map<string, Json>(rowsNow().map((p) => [p.provider, p]));
  // One still on its way has its place held, so the cards don't jump as they come.
  const due = refreshing ? names ?? (rows ? [] : ["claude", "codex", "grok"]) : [];
  for (const p of [...new Set([...shown.keys(), ...due])].sort((a, b) => rankOf(a) - rankOf(b))) {
    const row = shown.get(p);
    box.append(row ? card(row, false) : card({ provider: p, label: providerTitle(p), windows: [
      { label: "Current session" }, { label: "Current week" }] }, true));
  }
  if (!shown.size && !due.length) box.append(el("p", "dim small", "No subscriptions to show."));
}

/** "Updated just now" / "Updated 3 min ago" / "Updated 2:41 PM"; "Refreshing…" while it reads. */
function drawUpdated() {
  const line = body?.querySelector(".usage-updated");
  if (!line) return;
  const secs = (Date.now() - fetchedAt) / 1000;
  line.textContent = refreshing ? "Refreshing…" : !fetchedAt ? "" : secs < 60 ? "Updated just now"
    : secs < 3600 ? `Updated ${Math.floor(secs / 60)} min ago` : `Updated ${clock(fetchedAt / 1000)}`;
}

/** One provider: its name and plan, a bar per window, its banked resets and any notes. */
function card(p: Json, loading: boolean): HTMLElement {
  const box = el("section", "usage-card" + (loading ? " loading" : ""));
  box.style.setProperty("--tint", tintOf(p.provider));
  const head = el("div", "usage-head");
  const badge = el("span", "usage-badge");
  badge.append(icon(ICON[p.provider] ?? "Sparkles", 15));
  head.append(badge, el("b", "", p.label || TITLE[p.provider] || p.provider));
  if (p.plan) head.append(el("span", "usage-plan", p.plan));
  if (p.source === "snapshot" || p.source === "rollout") {
    const asOf = el("span", "usage-asof dim small");
    asOf.append(icon("Clock", 12), document.createTextNode(p.at ? `as of ${clock(p.at)}` : "snapshot"));
    head.append(asOf);
  }
  box.append(head);
  const windows: Json[] = p.windows ?? [];
  if (p.error) {
    const err = el("div", "usage-error");
    err.append(icon("CircleAlert", 14), el("span", "", p.error));
    box.append(err);
  } else if (!windows.length) {
    box.append(el("p", "dim small usage-none", "Nothing to show yet."));
  } else {
    const bars = el("div", "usage-bars");
    for (const w of windows) bars.append(bar(w, loading, keyOf(p.provider, p.account)));
    box.append(bars);
  }
  const banked = bankedItems(p.banked);
  if (banked.length && !loading) box.append(bankedRows(p, banked));
  const said = outcomes.get(p.provider);  // outside the banked rows: spending the last reset takes them away
  if (said) {
    const line = el("div", "usage-outcome" + (said.ok ? " ok" : ""));
    line.append(icon(said.ok ? "Check" : "CircleAlert", 13), el("span", "", said.message));
    box.append(line);
  }
  if (p.notes?.length) box.append(el("p", "usage-notes", p.notes.join(" · ")));
  return box;
}

/** "Current session" reads as "Session", and so on; anything else keeps its own name. */
function title(label: string): string {
  return ({ "Current session": "Session", "Current week": "Week", "Current window": "Window" } as Record<string, string>)[label] ?? label;
}

/** A window as one line of words over a bar, then when it resets. Status colours only when a limit is close:
 * amber from 75%, red from 90%; below that the bar wears its provider's colour. */
function bar(w: Json, loading: boolean, whose: string): HTMLElement {
  const pct = typeof w.used_percent === "number" ? Math.max(0, Math.min(100, w.used_percent)) : null;
  const level = pct === null ? "" : pct >= 90 ? " full" : pct >= 75 ? " warn" : "";
  const box = el("div", "usage-bar" + level);
  const top = el("div", "usage-bar-top");
  top.append(el("span", "usage-bar-title", title(w.label ?? "")), say(el("span", "usage-pct" + (pct === null ? " dim" : "")), `pct:${whose}:${w.label}`, pct === null ? "—" : `${Math.round(pct)}%`));
  const track = el("div", "usage-track");
  if (pct !== null || loading) {
    const fill = el("div", "usage-fill");
    // A sliver stays visible at 0% so the bar still reads as live.
    fill.style.width = loading ? "35%" : pct! > 0 ? `max(8px, ${pct}%)` : "0";
    track.append(fill);
  }
  box.append(top, track, el("div", "usage-resets dim small", loading ? "Resets soon" : resets(w, pct)));
  box.title = pct === null ? "Not reported" : `${Math.round(pct)}% used`;
  return box;
}

/** "Resets in 4h 12m" inside a day, "Resets Thu 10:59 PM" beyond; the computer's own wording otherwise. */
function resets(w: Json, pct: number | null): string {
  if (pct === null && !w.resets_at) return "Not reported";
  if (!w.resets_at) return w.resets ? `Resets ${w.resets}` : "";
  const secs = w.resets_at - Date.now() / 1000;
  if (secs < -60) return "Already reset";  // a snapshot can outlive its window; its percent is from before the reset
  if (secs <= 60) return "Resets now";
  if (secs < 3600) return `Resets in ${Math.floor(secs / 60)}m`;
  if (secs < 86400) {
    const h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60);
    return m ? `Resets in ${h}h ${m}m` : `Resets in ${h}h`;
  }
  const at = new Date(w.resets_at * 1000);
  return `Resets ${at.toLocaleDateString([], { weekday: "short" })} ${clock(w.resets_at)}`;
}

/** One row per saved reset: the computer's list, or its groups spelt out one by one. */
function bankedItems(banked: Json | null | undefined): Json[] {
  if (!banked?.count) return [];
  if (banked.items?.length) return banked.items;
  const groups: Json[] = banked.resets?.length ? banked.resets : [{ count: banked.count, expires_at: banked.expires_at }];
  return groups.flatMap((g) => Array.from({ length: g.count ?? 0 }, () => ({ kind: g.kind, expires_at: g.expires_at })));
}

/** Every saved reset on its own row: what it clears, when it lapses, and Use, which asks once more first. */
function bankedRows(p: Json, items: Json[]): HTMLElement {
  const box = el("div", "usage-banked");
  box.append(el("div", "usage-banked-head", "Banked resets"));
  items.forEach((item, i) => {
    const k = `${p.provider}/${i}`;
    const row = el("div", "usage-reset");
    const mark = el("span", "usage-reset-mark");
    mark.append(icon("RotateCcw", 14));
    const text = el("div", "usage-reset-text");
    text.append(el("div", "usage-reset-kind", item.kind || "Usage reset"), expiry(item.expires_at));
    const use = el("button", "chip-btn usage-use" + (confirming === k ? " confirm" : ""), spending === k ? "Using…" : confirming === k ? "Use now" : "Use") as HTMLButtonElement;
    use.disabled = !!spending;
    use.title = `Use ${item.kind || "a usage reset"}`;
    use.onclick = () => {
      if (confirming !== k) { confirming = k; draw(); return; }
      void spend(p.provider, item, k);
    };
    row.append(mark, text, use);
    box.append(row);
    if (confirming === k && spending !== k) {
      const sure = el("div", "usage-sure dim small", `This clears ${clears(item.kind, p.label || p.provider)} straight away. It can't be undone.`);
      const no = el("button", "link-btn", "Cancel");
      no.onclick = () => { confirming = ""; draw(); };
      sure.append(" ", no);
      box.append(sure);
    }
  });
  return box;
}

/** "Expires Oct 22 · 28 days left", amber in its last three days; "No expiry date" when unknown. */
function expiry(ts: number | null | undefined): HTMLElement {
  if (!ts) return el("div", "dim small", "No expiry date");
  const days = Math.max(0, Math.ceil((ts - Date.now() / 1000) / 86400));
  const left = days <= 1 ? "last day" : `${days} days left`;
  const day = new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
  return el("div", "small " + (days <= 3 ? "usage-soon" : "dim"), `Expires ${day} · ${left}`);
}

function clears(kind: string | undefined, label: string): string {
  if (kind === "Full Reset") return `your ${label} session and weekly limits`;
  if (kind === "Session Reset") return `your ${label} session limit`;
  if (kind === "Weekly Reset") return `your ${label} weekly limit`;
  return `your ${label} usage limits`;
}

async function spend(provider: string, item: Json, k: string) {
  spending = k;
  draw();
  try {
    const chat = host.chat();
    const account = host.account(provider);  // whose reset the card shows
    const key = keyNow(provider);
    const r = await host.http("POST", "usage/reset", undefined, { provider, ...(item.id ? { id: item.id } : {}), ...(chat ? { chat } : {}), ...(account ? { account } : {}) });
    outcomes.set(provider, { ok: !!r.ok, message: r.message ?? (r.ok ? "Done." : "That didn't work.") });
    if (r.provider) put(key, r.provider);
  } catch (e) {
    outcomes.set(provider, { ok: false, message: String(e) });
  }
  spending = "";
  confirming = "";
  draw();
}

function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}
