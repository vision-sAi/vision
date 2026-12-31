// The All activity board: every project's threads (vision/runs.py) by what they need, the scheduled tasks, and
// when this computer slept; a click opens a thread in its own page. main.ts owns the connection and
// hands frames in (onThread, onScheduled, onSlept); this module keeps what it is told and draws it.

import { icon } from "./icons";
import { Json, el, markdown } from "./render";

export interface AgentsHost {
  origin: () => [string, string | null];
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  toast: (text: string) => void;
  projectName: (p: Json) => string;
  projects: () => Json[];
  chats: () => Json[];
  openChat: (chat: string) => void;
  /** The board's counts changed (the sidebar badge). */
  changed: () => void;
  /** A desktop notification. */
  notify: (title: string, body: string, kind: "review") => void;
}

let host: AgentsHost;
const threads = new Map<string, Json>(); // "<project>/<thread>" → the thread as the server last sent it
let scheduled: Json[] = [];
let asleep: { from: number; to: number }[] = [];
let root: HTMLElement | null = null; // where the board is drawn while it is on screen

export function setHost(h: AgentsHost) {
  host = h;
}

const key = (pid: string, tid: string) => `${pid}/${tid}`;
const activeProjects = (): string[] => host.projects().filter((p) => p.status !== "archived").map((p) => p.id);
let latestLoad = 0;

/** Load every project's threads and the scheduled tasks (on connecting, and when the board opens). */
export async function loadAll() {
  const load = ++latestLoad;
  const before = new Map(threads);
  const lists = new Map<string, Json[]>();
  const requests = activeProjects().map(async (pid) => {
    try { lists.set(pid, await host.http("GET", `projects/${pid}/threads`)); }
    catch { /* Keep this project's threads until its list comes through. */ }
  });
  await Promise.all([...requests, loadScheduled()]);
  if (load !== latestLoad) return;

  // onThread replaces the object on every change. Only replace untouched threads from successful
  // lists, including when a list is empty. A scout may also have been retired while we waited.
  const active = new Set(activeProjects());
  for (const [k, t] of threads) {
    if (!active.has(t.project) || (lists.has(t.project) && before.get(k) === t)) threads.delete(k);
  }
  for (const [pid, list] of lists) {
    if (!active.has(pid)) continue;
    for (const t of list) {
      const k = key(pid, t.id);
      if (!threads.has(k)) threads.set(k, { ...t, project: pid });
    }
  }
  host.changed();
  redraw();
}

let latestSchedule = 0; // also refreshed on its own by onScheduled
async function loadScheduled() {
  const load = ++latestSchedule;
  let list: Json[];
  try { list = await host.http("GET", "scheduled"); } catch { list = []; }
  if (load === latestSchedule) scheduled = list;
}

export function onThread(pid: string, thread: Json) {
  const k = key(pid, thread.id);
  const before = threads.get(k);
  if (before?.updated && thread.updated && thread.updated < before.updated) return;
  const now: Json = { ...before, ...thread, project: pid };
  threads.set(k, now);
  if (!REVIEW.includes(now.state)) { refused.delete(k); cards.delete(k); }
  // Finishing with something to look at is worth a notification.
  if (before && before.state !== now.state && now.state === "ready_for_review" && manual(now)) {
    const project = host.projects().find((p) => p.id === pid);
    const where = project ? host.projectName(project) : "Agents";
    host.notify(`${where}: ready for review`,
      `${now.title || "A thread"}${lineOf(now) ? ` · ${lineOf(now)}` : ""}`, "review");
  }
  host.changed();
  redraw();
}

export async function onScheduled() {
  await loadScheduled();
  redraw();
}

export function setAsleep(list: { from: number; to: number }[]) {
  asleep = list ?? [];
  redraw();
}

export function onSlept(gap: { from: number; to: number }) {
  asleep = [...asleep, gap];
  redraw();
}

const REVIEW = ["ready_for_review", "landing"];
const WORKING = ["working"];

/** One count everywhere (the sidebar, a scout's row, this badge, the tray): work to review, and what's running. */
export function waitsForReview(p?: Json): boolean {
  const rule = p?.rules?.find((r: Json) => r.action === "land")?.rule;
  return rule ? rule === "asks" : p?.leash !== "autonomous";
}

function manual(t: Json) {
  return waitsForReview(host.projects().find(p => p.id === t.project));
}

export function counts(): { working: number; review: number } {
  let working = 0, review = 0;
  for (const t of threads.values()) {
    if (t.state === "ready_for_review" && manual(t)) review++;
    else if (REVIEW.includes(t.state)) working++;
    else if (WORKING.includes(t.state) || t.queued) working++;
  }
  for (const c of host.chats()) for (const a of c.crew ?? []) {
    if (mergeable(a)) review++;
    else if (a.state === "working") working++;
  }
  return { working, review };
}

export function summary(): string {
  const c = counts();
  return [c.review && `${c.review} to review`, c.working && `${c.working} working`].filter(Boolean).join(" · ");
}

// ---------------------------------------------------------------- drawing

export function ago(ts: number): string {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

/** The same in a corner: "15m", "2h", "3d". */
export function shortAgo(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))}m` : s < 86400 ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
}

export function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** When something goes on by itself ("4:10 PM", with the day when it isn't today, or the date when it's a week off). */
export function whenAt(ts: number): string {
  const then = new Date(ts * 1000), days = Math.round((new Date(then).setHours(12, 0, 0, 0) - new Date().setHours(12, 0, 0, 0)) / 86400000);
  return days <= 0 ? clock(ts) : `${then.toLocaleDateString([], days < 7 ? { weekday: "short" } : { month: "short", day: "numeric" })} ${clock(ts)}`;
}

function span(seconds: number): string {
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}`.trim();
}

const STATE: Record<string, [string, string]> = {
  ready_for_review: ["Ready for review", "ready"], landing: ["Merging", "ready"],
  working: ["Working", "busy"], idle: ["Idle", "idle"], resolved: ["Done", "idle"],
};

function stateOf(t: Json): [string, string] {
  if (offline) return ["Reconnecting…", "idle"];
  if (t.landed) return ["Merged", "ready"];
  if (t.state === "ready_for_review" && /conflict/i.test(t.note || "")) return ["Merge conflict", "ask"];
  if (t.retry_at) return ["Paused · usage limit", "idle"];
  if (t.state === "ready_for_review" && !manual(t)) return ["With scout", "busy"];
  if (t.paused) return ["Paused", "idle"];
  if (t.queued) return ["Queued", "busy"];
  if (t.state === "idle" && ["blocked", "failed"].includes(t.last_result?.status)) return ["Couldn't finish", "ask"];
  return STATE[t.state] ?? [t.state, "idle"];
}

/** What a thread's card says under its title: its result, or what it is doing. */
function lineOf(t: Json): string {
  if (t.state === "working") return doing(t);
  if (REVIEW.includes(t.state)) return t.last_result?.summary || "Finished; ready to look at";
  if (t.error) return t.error;
  return t.activity || t.last_result?.summary || t.objective || "";
}

let redrawn: (() => void) | null = null; // the scout page, which shows threads in its chat

/** Something else that draws threads: told whenever the board would redraw. */
export function onRedraw(fn: () => void) {
  redrawn = fn;
}

export function redraw() {
  if (root?.isConnected) draw(root);
  redrawn?.();
  page?.refresh();
}

/** A project's threads as the server last sent them, newest change first. */
export function threadsOf(pid: string): Json[] {
  return [...threads.values()].filter((t) => t.project === pid).sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
}

/** A project's threads that are running or waiting their turn, in the order they were started. */
export function runningIn(pid: string): Json[] {
  return threadsOf(pid).filter((t) => WORKING.includes(t.state) || (t.queued && !REVIEW.includes(t.state)))
    .sort((a, b) => Number(!!a.queued) - Number(!!b.queued) || (a.created ?? 0) - (b.created ?? 0) || String(a.id).localeCompare(String(b.id)));
}

/** What a running thread is doing, in a few words. */
export function doing(t: Json): string {
  if (offline) return "Reconnecting…";
  if (t.retry_at) return "Usage limit · retry at " + whenAt(t.retry_at);
  if (t.next_model) return "Switching model";
  if (t.paused) return "Paused";
  if (t.queued) return "Waiting to start";
  if (t.activity === "starting" && t.last_result?.status === "failed") return "Retrying";
  if (t.activity === "starting" && /conflict/i.test(t.note || "")) return "Checking conflict";
  const now = String(t.activity || "working");
  return now[0].toUpperCase() + now.slice(1);
}

/** How long a thread has worked, the go under way included: "45s", "4m 12s", "1h 5m". "" before it starts. */
function workedFor(t: Json): string {
  const going = t.began_at && !t.queued ? Math.max(0, Date.now() / 1000 - t.began_at) : 0;
  const s = Math.floor((t.worked_s ?? 0) + going);
  return !s && !t.began_at ? "" : lasted(s);
}

export function lasted(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  return s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${Math.floor(s / 3600)}h ${Math.floor(s / 60) % 60}m`;
}

const short = (n: number) => new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(n).toLowerCase().replace("m", "M");

/** A running thread's time and tokens, read (↑) and written (↓), with the words for its tooltip. */
export function spent(t: Json): { text: string; title: string } {
  const read = t.tokens_in ?? 0, wrote = t.tokens_out ?? 0, time = workedFor(t);
  return {
    text: [time, read || wrote ? `↑${short(read)} ↓${short(wrote)}` : ""].filter(Boolean).join(" · "),
    title: [time && `Worked for ${time}`, (read || wrote) && `Read ${read.toLocaleString()} tokens, cache included`,
      (read || wrote) && `Wrote ${wrote.toLocaleString()} tokens`].filter(Boolean).join("\n"),
  };
}

/** Stop a running thread; telling its scout to carry on starts it again. */
export async function stop(t: Json) {
  try { onThread(t.project, await host.http("POST", `projects/${t.project}/threads/${t.id}/stop`)); } catch (e) { host.toast(String(e)); }
}

// ---------------------------------------------------------------- finished work, in its scout's chat

/** A project's finished threads waiting for the user, the newest last (nearest the composer). */
export function reviewsIn(pid: string): Json[] {
  return threadsOf(pid).filter((t) => REVIEW.includes(t.state)).reverse();
}

const refused = new Map<string, string>();     // thread → why its merge didn't go through
const pendingReview = new Map<string, string>();

function reviewProgress(t: Json): string {
  if (t.state === "resolved") return "";
  return pendingReview.get(key(t.project, t.id)) || (t.state === "landing" ? "Merging…" : "");
}

export async function finishReview(t: Json, path: "land" | "resolve"): Promise<boolean> {
  const k = key(t.project, t.id);
  const current = threads.get(k) ?? t;
  if (pendingReview.has(k) || ["working", "landing", "resolved"].includes(current.state)) return false;
  pendingReview.set(k, path === "land" ? "Merging…" : "Closing…");
  refused.delete(k);
  redraw();
  try {
    const now = await host.http("POST", "projects/" + t.project + "/threads/" + t.id + "/" + path, undefined, {});
    pendingReview.delete(k);
    onThread(t.project, now);
    host.toast((path === "land" ? "Merged" : "Closed") + " “" + (t.title || "Thread") + "”");
    return true;
  } catch (e) {
    pendingReview.delete(k);
    refused.set(k, String(e));
    redraw();
    host.toast(String(e));
    return false;
  }
}

const cards = new Map<string, HTMLElement>();  // thread → its card, reused while nothing on it changed

/** The pull request a thread's result names. */
function pullOf(t: Json): { url: string; number: string } | null {
  const r = t.last_result ?? {};
  const said = [r.summary, ...(r.changes ?? []), ...(r.findings ?? []), ...(r.decisions ?? [])].join("\n");
  const m = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/(\d+)/.exec(said);
  return m && { url: m[0], number: m[1] };
}

/** A finished row opens the thread for its summary and file changes. */
export function reviewCard(t: Json): HTMLElement {
  const k = key(t.project, t.id);
  const busy = reviewProgress(t);
  const label = busy || stateOf(t)[0];
  const look = JSON.stringify([t.title, t.last_result, t.branch, label, manual(t), refused.get(k)]);
  const old = cards.get(k);
  if (old?.dataset.look === look) return old;
  const card = el("div", "review-card");
  card.dataset.look = look;
  const title = el("button", "running-open");
  title.onclick = () => openThread(t);
  title.append(busy ? el("span", "state running") : icon("Check", 15),
    el("span", "review-title", t.title || "Thread"), el("span", "running-doing", label));
  card.append(title);
  if (refused.has(k)) card.append(el("span", "error small review-error", refused.get(k)));

  const row = el("div", "review-actions");
  if (t.branch && manual(t) && !busy) {
    const merge = el("button", "primary land", "Merge");
    merge.onclick = () => finishReview(t, "land");
    row.append(merge);
  }
  const pull = pullOf(t);
  if (pull) {
    const a = el("a", "chip-btn bordered", `PR #${pull.number}`) as HTMLAnchorElement;
    a.href = pull.url;
    row.append(a);
  }
  const close = el("button", "chip-btn review-close", "Close") as HTMLButtonElement;
  close.title = t.branch ? "Put it away without merging. Its work stays on its branch" : "Put it away";
  close.onclick = () => finishReview(t, "resolve");
  if (manual(t) && !busy) row.append(close);
  card.append(row);
  cards.set(k, card);
  return card;
}

export function draw(box: HTMLElement) {
  root = box;
  box.replaceChildren();
  const board = el("div", "board");
  const lanes = el("div", "lanes");
  board.append(lanes);
  box.append(board);

  const banner = sleepBanner();
  if (banner) lanes.append(banner);

  const all = [...threads.values()].filter((t) => t.state !== "resolved").sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
  // Four columns, always in the same places once anything runs; the dot by each title says its kind.
  const crew = host.chats().flatMap((c) => (c.crew ?? []).map((a: Json) => ({ chat: c, a })));
  const lane = (title: string, tone: string, list: Json[], empty: string, own: (a: Json) => boolean = () => false) => {
    const section = el("section", `lane tone-${tone}`);
    const head = el("div", "lane-head");
    const mine = crew.filter((x) => own(x.a));
    head.append(el("h3", "", title), el("span", "lane-count", String(list.length + mine.length)));
    section.append(head);
    const grid = el("div", "thread-grid");
    for (const x of mine) grid.append(crewCard(x.chat, x.a));
    for (const t of list) grid.append(threadCard(t));
    if (!list.length && !mine.length) grid.append(el("p", "dim small lane-empty", empty));
    section.append(grid);
    lanes.append(section);
  };
  if (all.length || crew.length) {
    lane("Ready for review", "ready", all.filter(t => t.state === "ready_for_review" && manual(t)), "Nothing to look at yet.", mergeable);
    lane("Working", "busy", all.filter((t) => t.state === "landing" || (t.state === "ready_for_review" && !manual(t)) || WORKING.includes(t.state) || (t.queued && !REVIEW.includes(t.state))), "Nothing running.", (a) => a.state === "working");
    lane("Idle", "idle", all.filter((t) => t.state === "idle" && !t.queued), "Finished, with nothing to merge.", (a) => a.state !== "working" && !mergeable(a));
  }

  const history = [...threads.values()].filter(t => t.state === "resolved").sort((a, b) => b.updated - a.updated);
  if (history.length) lane("Finished", "idle", history, "");
  if (!all.length && !history.length && !crew.length) {
    const empty = el("div", "board-empty");
    empty.append(icon("Bot", 28), el("h3", "", "No agents running"),
      el("p", "dim", "Work that runs in the background, on this computer, while you do something else shows here: agents your chats start, and your scouts'. Ask for something big in a chat to get one going."));
    lanes.append(empty);
  }

  lanes.append(scheduledSection());
}

/** A sleep that ended in the last twelve hours: say that work paused, so a stalled thread doesn't look stuck. */
function sleepBanner(): HTMLElement | null {
  const now = Date.now() / 1000;
  const last = [...asleep].reverse().find((g) => g.to > now - 12 * 3600 && g.to - g.from > 300);
  if (!last || localStorage.getItem("sleep-seen") === String(last.to)) return null;
  const b = el("div", "sleep-banner");
  const text = el("div", "sleep-text");
  text.append(el("b", "", `This computer was asleep from ${clock(last.from)} to ${clock(last.to)} (${span(last.to - last.from)}).`),
    el("span", "", " Agents and scheduled tasks paused then and carried on when it woke. To keep them going around the clock, run Vision on a computer that stays on."));
  const x = el("button", "icon-btn");
  x.append(icon("X", 14));
  x.title = "Dismiss";
  x.onclick = () => { localStorage.setItem("sleep-seen", String(last.to)); redraw(); };
  b.append(icon("Moon", 16), text, x);
  return b;
}

function threadCard(t: Json): HTMLElement {
  const [label, tone] = stateOf(t);
  const card = el("button", `thread-card tone-${tone}`);
  const top = el("div", "thread-top");  // its column says the state; the card says when
  top.append(el("span", "thread-when dim small", ago(t.updated ?? 0)));
  card.title = label;
  const project = host.projects().find((p) => p.id === t.project);
  const where = el("div", "thread-project dim small");
  where.append(icon("Layers", 12), document.createTextNode(project ? host.projectName(project) : t.project));
  card.append(top, el("div", "thread-title", t.title || t.objective || "Thread"), el("div", "thread-line", lineOf(t)), where);
  card.onclick = () => openThread(t);
  return card;
}

/** A chat's own agent on the board: it opens its chat, where its row is. */
function crewCard(c: Json, a: Json): HTMLElement {
  const tone = a.state === "failed" ? "ask" : mergeable(a) ? "ready" : a.state === "working" ? "busy" : "idle";
  const card = el("button", `thread-card tone-${tone}`);
  const top = el("div", "thread-top");
  top.append(el("span", "thread-when dim small", ago(a.updated ?? 0)));
  const where = el("div", "thread-project dim small");
  where.append(icon("MessageSquare", 12), document.createTextNode(c.title || "Chat"));
  card.append(top, el("div", "thread-title", a.title || "Agent"),
    el("div", "thread-line", a.state === "working" ? crewWaits(a) || a.activity || "Working" : a.error || a.summary || (a.merged ? "Merged" : "Finished")), where);
  card.onclick = () => host.openChat(c.chat);
  return card;
}

function scheduledSection(): HTMLElement {
  const section = el("section", "lane wide");
  const head = el("div", "lane-head");
  head.append(el("h3", "", "Coming up"), el("span", "lane-count", String(scheduled.length)));
  section.append(head);
  if (!scheduled.length) {
    section.append(el("p", "dim small lane-empty", "Nothing coming up. Ask Vision to remind you of something, or send a scout for a job that runs every morning."));
    return section;
  }
  const list = el("div", "sched-list");
  for (const task of [...scheduled].sort((a, b) => (a.next_run ?? Infinity) - (b.next_run ?? Infinity))) {
    const row = el("div", "sched-row" + (task.enabled ? "" : " off"));
    const text = el("div", "sched-text");
    const title = el("div", "sched-title");
    // A scout's run is its own: named by the scout, and it opens the scout's chat.
    const scout = task.kind === "checkin" ? host.projects().find((p) => p.id === task.project) : undefined;
    title.append(el("span", "", scout ? host.projectName(scout) : task.title || task.prompt));
    if (task.kind === "reminder") title.append(el("span", "badge", "reminder"));
    if (task.kind === "checkin") title.append(el("span", "badge", "scout"));
    if (scout?.chat) { title.classList.add("link"); title.onclick = () => host.openChat(scout.chat); }
    text.append(title, el("div", "dim small", whenOf(task)));
    const run = el("button", "chip-btn bordered", "Run now");
    run.onclick = async () => {
      try {
        const r = await host.http("POST", `scheduled/${task.id}/run`);
        if (r.chat) host.openChat(r.chat);
      } catch (e) { host.toast(String(e)); }
    };
    const onoff = el("button", "toggle" + (task.enabled ? " on" : ""));
    onoff.title = task.enabled ? "On" : "Off";
    onoff.onclick = async () => {
      try { await host.http("POST", "scheduled", undefined, { ...task, enabled: !task.enabled }); await onScheduled(); } catch (e) { host.toast(String(e)); }
    };
    const del = el("button", "icon-btn");
    del.append(icon("Trash2", 14));
    del.title = "Delete";
    del.onclick = async () => {
      try { await host.http("DELETE", `scheduled/${task.id}`); await onScheduled(); } catch (e) { host.toast(String(e)); }
    };
    row.append(icon(task.kind === "reminder" ? "Bell" : "Clock", 15), text, ...(task.kind === "reminder" ? [] : [run]), onoff, del);
    list.append(row);
  }
  section.append(list);
  return section;
}

function whenOf(task: Json): string {
  const repeat = { once: "", daily: "every day", weekdays: "weekdays", weekly: "every week" }[task.repeat as string] ?? task.repeat ?? "";
  if (!task.enabled) return ["Off", repeat].filter(Boolean).join(" · ");
  if (!task.next_run) return repeat || "Done";
  const at = new Date(task.next_run * 1000);
  const today = new Date();
  const tomorrow = new Date(Date.now() + 86400000);
  const day = at.toDateString() === today.toDateString() ? "Today" : at.toDateString() === tomorrow.toDateString() ? "Tomorrow"
    : at.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  return [`${day} ${at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`, repeat].filter(Boolean).join(" · ");
}

// A thread keeps its own composer and scroll position as activity arrives.
let offline = false;
export const disconnected = () => offline;
export function setOffline(value: boolean) {
  if (value === offline) return;
  offline = value;
  redraw();
}

let page: { close: () => void; refresh: () => void; origin: [string, string | null] } | undefined;

export function checkThreadOrigin(view: string, active: string | null) {
  if (page && (page.origin[0] !== view || page.origin[1] !== active)) page.close();
}

export function openThread(thread: Json) {
  page?.close();
  const k = key(thread.project, thread.id);
  const base = `projects/${thread.project}/threads/${thread.id}`;
  const main = document.getElementById("main")!;
  const box = el("section", "thread-page");
  const head = el("header", "thread-heading");
  const back = el("button", "icon-btn thread-back");
  back.title = "Back";
  back.append(icon("ChevronRight", 20));
  const titles = el("div", "thread-titles");
  const status = el("div", "dim small");
  titles.append(el("h2", "", thread.title || "Thread"), status);
  const actions = el("div", "thread-actions");
  const more = el("details", "thread-more") as HTMLDetailsElement;
  const dots = el("summary", "icon-btn");
  dots.title = "Thread details";
  dots.append(icon("Ellipsis", 18));
  const meta = el("div", "thread-meta");
  const picker = document.createElement("select");
  picker.className = "model-choice";
  picker.title = "Switch thread model";
  picker.onchange = async () => {
    picker.disabled = true;
    try {
      onThread(thread.project, await host.http("POST", base + "/model", undefined, { model: picker.value }));
      more.open = false;
    } catch (e) { host.toast(String(e)); picker.value = current().model; }
    finally { picker.disabled = false; }
  };
  more.ontoggle = async () => {
    if (!more.open || picker.options.length || current().state === "resolved") return;
    try {
      const data = await host.http("GET", "defaults");
      for (const tab of data.tabs) for (const m of tab.models) picker.add(new Option(tab.tab + " / " + m.label, m.id));
      picker.value = current().model;
    } catch (e) { host.toast(String(e)); }
  };
  more.append(dots, meta);
  head.append(back, titles, actions, more);

  const body = el("div", "thread-body");
  const history = el("div", "thread-history");
  const progress = el("div", "thread-progress");
  const result = el("div", "thread-result");
  body.append(history, progress, result);
  const foot = el("div", "dock");
  const composer = el("form", "composer thread-compose") as HTMLFormElement;
  const msg = document.createElement("textarea");
  msg.rows = 1;
  msg.placeholder = "Message this thread…";
  const send = el("button", "primary") as HTMLButtonElement;
  send.title = "Send";
  send.append(icon("ArrowUp", 17));
  composer.append(msg, send);
  foot.append(composer);
  box.append(head, body, foot);
  main.append(box);

  const current = () => threads.get(k) ?? thread;
  const showTime = () => {
    const t = current();
    status.textContent = [reviewProgress(t) || stateOf(t)[0], !offline && workedFor(t)].filter(Boolean).join(" · ");
  };
  const timer = window.setInterval(showTime, 1000);
  const close = () => {
    clearInterval(timer);
    box.remove();
    page = undefined;
  };
  back.onclick = close;
  box.onkeydown = e => {
    if (e.key === "Escape") {
      e.stopPropagation();
      if (more.open) more.open = false;
      else close();
    }
  };
  let request = 0;
  const follow = () => body.scrollHeight - body.scrollTop - body.clientHeight < 48;
  async function loadHistory() {
    const token = ++request;
    const data = await host.http("GET", base + "/history").catch(() => null);
    if (!box.isConnected || token !== request || !data?.messages?.length) return;
    const pinned = follow();
    history.replaceChildren();
    for (const m of data.messages) {
      if (!m.text || m.text === current().last_result?.summary) continue;
      const row = el("div", m.role === "user" ? "thread-request" : "thread-answer");
      row.append(markdown(m.text));
      history.append(row);
    }
    if (!history.childElementCount) history.append(objective);
    if (pinned) body.scrollTop = body.scrollHeight;
  }
  const objective = el("div", "thread-request");
  objective.append(markdown(thread.objective || thread.title || ""));
  history.append(objective);
  composer.onsubmit = async e => {
    e.preventDefault();
    const text = msg.value.trim();
    if (!text || send.disabled) return;
    send.disabled = true;
    try {
      const next = await host.http("POST", base + "/message", undefined, { text });
      onThread(thread.project, next);
      if (!box.isConnected) return;
      if (msg.value.trim() === text) msg.value = "";
      if (next.id !== thread.id) {
        openThread({ ...next, project: thread.project });
        return;
      }
      request++;
      history.append(el("div", "thread-request", text));
      body.scrollTop = body.scrollHeight;
    } catch (e) { host.toast(String(e)); }
    finally { send.disabled = false; }
  };
  msg.onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      composer.requestSubmit();
    }
  };

  let previous = "";
  let phase = "";
  function refresh() {
    if (!threads.has(k)) { close(); return; }
    const t = current();
    showTime();
    const live = t.state === "working" || t.queued;
    const pinned = follow();
    const busy = reviewProgress(t);
    const signature = JSON.stringify([busy, t.state, t.updated, t.next_model, t.model, t.activity, t.error, t.last_result, t.note, t.queued, t.paused, t.landed, manual(t), offline]);
    if (previous === signature) return;
    previous = signature;
    if (phase !== t.state) {
      phase = t.state;
      loadHistory();
    }
    meta.replaceChildren(...[t.folder, t.branch, t.model, spent(t).title].filter(Boolean).map(x => el("div", "", x)));
    if (!busy && t.state !== "resolved") {
      picker.value = t.next_model || t.model;
      meta.append(picker);
    }
    actions.replaceChildren();
    if (busy) {
      more.open = false;
      const indicator = el("span", "state running");
      indicator.setAttribute("role", "status");
      indicator.setAttribute("aria-label", busy);
      actions.append(indicator);
    } else if (live) {
      const stopButton = el("button", "chip-btn bordered", "Stop") as HTMLButtonElement;
      stopButton.onclick = async () => {
        stopButton.disabled = true;
        await stop(t);
        stopButton.disabled = false;
      };
      actions.append(stopButton);
    } else if (t.state !== "resolved") {
      const closeThread = el("button", "chip-btn bordered", "Close thread");
      closeThread.onclick = () => finishReview(t, "resolve");
      meta.append(closeThread);
    }
    const expanded = progress.querySelector("details")?.open;
    progress.replaceChildren();
    const earlier = (t.steps ?? []).slice(0, live ? -1 : undefined);
    if (t.handoff) progress.append(el("div", "dim small", t.handoff));
    if (earlier.length) {
      const steps = document.createElement("details");
      steps.open = !!expanded;
      steps.append(el("summary", "dim small", "Recent steps"));
      for (const step of earlier) steps.append(el("div", "dim", step));
      progress.append(steps);
    }
    result.replaceChildren();
    if (live) {
      const line = el("div", "thread-live");
      line.append(el("span", "state " + (t.paused || t.queued || offline ? "waiting" : "running")), el("span", "", doing(t)));
      progress.append(line);
    } else {
      if (t.state === "ready_for_review" && t.note) result.append(el("div", "dim small", t.note));
      if (t.error) result.append(el("div", "reply-error", t.error));
      if (t.last_result?.summary) result.append(markdown(t.last_result.summary));
      if (t.question) result.append(el("p", "", t.question));
      if (t.branch && !t.landed) {
        const files = document.createElement("details");
        files.append(el("summary", "dim", "File changes"));
        files.ontoggle = () => {
          if (files.open && files.childElementCount === 1) drawChanges(files, base);
        };
        result.append(files);
      }
      if (t.state === "ready_for_review" && t.branch && manual(t) && !busy) {
        const merge = el("button", "primary land", "Merge");
        merge.onclick = () => finishReview(t, "land");
        result.append(merge);
      }
      if (t.landed) result.append(el("div", "dim small", "Merged"));
    }
    if (pinned) body.scrollTop = body.scrollHeight;
  }
  page = { close, refresh, origin: host.origin() };
  refresh();
  box.tabIndex = -1;
  box.focus();
}

// ---------------------------------------------------------------- a chat's own agents (vision/crew.py)

const crewDoing = new Map<string, string>();  // "<chat>/<agent>" → what was asked of it and isn't done
const crewNo = new Map<string, string>();     // …and why its merge didn't go through
const crewOf = (chat: string, id: string): Json | undefined =>
  host.chats().find((c) => c.chat === chat)?.crew?.find((a: Json) => a.id === id);

export const crewBusy = (chat: string, a: Json): string => crewDoing.get(key(chat, a.id)) ?? (a.merging ? "Merging…" : "");
export const crewRefused = (chat: string, a: Json): string => (mergeable(a) ? crewNo.get(key(chat, a.id)) ?? "" : "");
/** It has stopped, finished or not, with work on its branch that isn't in the folder it came from. */
export const mergeable = (a: Json): boolean => a.to_merge ?? a.state === "review";
/** Why one that is to work isn't at it right now, "" when it is. */
export const crewWaits = (a: Json): string => (a.state !== "working" ? "" : a.retry_at * 1000 > Date.now() ? `Out of usage, goes on at ${whenAt(a.retry_at)}` : a.queued ? "Waits for one of the others" : "");

/** Merge a finished agent's work, or put it away. Its row changes when the server says it has (a `crew` frame). */
export async function finishAgent(chat: string, a: Json, what: "merge" | "close"): Promise<boolean> {
  const k = key(chat, a.id);
  if (crewDoing.has(k)) return false;
  crewDoing.set(k, what === "merge" ? "Merging…" : "Closing…");
  crewNo.delete(k);
  host.changed();
  let ok = true;
  try {
    await host.http("POST", `chats/${chat}/agents/${a.id}/${what}`, undefined, {});
    host.toast(`${what === "merge" ? "Merged" : "Closed"} “${a.title || "Agent"}”`);
  } catch (e) {
    ok = false;
    crewNo.set(k, String(e).replace(/^Error: /, "").replace(/^not (landed|merged): /, "Not merged: "));
  }
  crewDoing.delete(k);
  host.changed();
  page?.refresh();
  return ok;
}

/** A chat's agent in full: what it was asked, its steps, its result and the files it changed. What to do next is said
 *  to the chat, so there's no message box here. */
export function openAgent(chat: string, id: string) {
  page?.close();
  const first = crewOf(chat, id);
  if (!first) return;
  const box = el("section", "thread-page");
  const head = el("header", "thread-heading");
  const back = el("button", "icon-btn thread-back");
  back.title = "Back";
  back.append(icon("ChevronRight", 20));
  const titles = el("div", "thread-titles"), status = el("div", "dim small"), actions = el("div", "thread-actions");
  titles.append(el("h2", "", first.title || "Agent"), status);
  head.append(back, titles, actions);
  const body = el("div", "thread-body"), asked = el("div", "thread-history"), progress = el("div", "thread-progress"), result = el("div", "thread-result");
  body.append(asked, progress, result);
  box.append(head, body);
  document.getElementById("main")!.append(box);
  const task = el("div", "thread-request");
  task.append(markdown(first.task || first.title || ""));
  asked.append(task);
  // The card has the start of what it was asked; here is all of it.
  host.http("GET", `chats/${chat}/agents/${id}`).then((full) => { if (full?.task && box.isConnected) task.replaceChildren(markdown(full.task)); }).catch(() => {});

  const timer = window.setInterval(() => showStatus(crewOf(chat, id)), 1000);
  const close = () => { clearInterval(timer); box.remove(); page = undefined; };
  back.onclick = close;
  box.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  function showStatus(a?: Json) {
    if (!a) return;
    const word = crewBusy(chat, a) || (offline ? "Reconnecting…" : a.merged ? "Merged" : crewWaits(a) ? crewWaits(a)
      : ({ working: "Working", review: "Ready to merge", finished: "Done", failed: "Couldn't finish", stopped: "Stopped" } as Record<string, string>)[a.state]);
    const time = (a.worked_s ?? 0) + (a.began_at && !a.queued ? Math.max(0, Date.now() / 1000 - a.began_at) : 0);
    status.textContent = [word, a.model, time >= 1 && lasted(time)].filter(Boolean).join(" · ");
  }
  let previous = "";
  const lines = (title: string, list: string[]) => {
    if (!list?.length) return;
    const part = el("div");
    part.append(el("b", "", title), markdown(list.map((x) => `- ${x}`).join("\n")));
    result.append(part);
  };
  function refresh() {
    const a = crewOf(chat, id);
    if (!a) { close(); return; } // put away, or the next message took it off the card
    showStatus(a);
    const busy = crewBusy(chat, a), no = crewRefused(chat, a);
    const sig = JSON.stringify([a.state, a.steps, a.summary, a.error, a.note, a.merged, a.to_merge, busy, no]);
    if (sig === previous) return;
    previous = sig;
    actions.replaceChildren();
    if (mergeable(a) && !busy) {
      const merge = el("button", "primary land", "Merge"), put = el("button", "chip-btn bordered", "Close");
      merge.onclick = () => finishAgent(chat, a, "merge");
      put.title = "Put it away without merging. Its work stays on its branch";
      put.onclick = () => finishAgent(chat, a, "close");
      actions.append(put, merge);
    }
    progress.replaceChildren();
    if (a.state === "working") for (const s of a.steps ?? []) progress.append(el("div", "dim", String(s)[0].toUpperCase() + String(s).slice(1)));
    const open = result.querySelector("details")?.open;
    result.replaceChildren();
    if (a.state === "working") return;
    if (no) result.append(el("div", "reply-error", no));
    if (a.error) result.append(el("div", a.state === "stopped" ? "dim" : "reply-error", a.error));
    if (a.summary && a.summary !== a.error) result.append(markdown(a.summary));
    lines("Changed", a.changes);
    lines("Checked", a.checks);
    lines("Found", a.findings);
    if (mergeable(a)) {
      const files = document.createElement("details");
      files.append(el("summary", "dim", "File changes"));
      files.ontoggle = () => { if (files.open && files.childElementCount === 1) drawChanges(files, `chats/${chat}/agents/${id}`); };
      files.open = !!open;
      result.append(files);
    }
  }
  page = { close, refresh, origin: host.origin() };
  refresh();
  box.tabIndex = -1;
  box.focus();
}

/** A chat's agents changed: why one couldn't be merged is forgotten once it has moved on, and an open page follows. */
export function onCrew() {
  for (const c of host.chats()) for (const a of c.crew ?? []) if (!mergeable(a) && !a.merging) crewNo.delete(key(c.chat, a.id));
  page?.refresh();
}

async function drawChanges(pane: HTMLElement, base: string) {
  const loading = el("div", "dim small pad", "Loading…");
  pane.append(loading);
  const d = await host.http("GET", base + "/diff").catch(e => ({ error: String(e) }));
  loading.remove();
  if (d.files) pane.querySelector("summary")!.textContent = d.files.length + (d.files.length === 1 ? " file changed" : " files changed");
  if (d.error) { pane.append(el("div", "dim small pad", /409|branch/.test(d.error) ? "It works in the project's folder, so there's no branch to compare." : d.error)); return; }
  pane.append(el("div", "dim small pad", `${d.commits} commit${d.commits === 1 ? "" : "s"} on top of ${d.base || "the project's branch"}`));
  for (const f of d.files ?? []) {
    const file = el("details", "change-file") as HTMLDetailsElement;
    const sum = el("summary", "");
    const counts = el("span", "count");
    if (f.added > 0) counts.append(el("span", "add", `+${f.added}`));
    if (f.removed > 0) counts.append(el("span", "del", `−${f.removed}`));
    sum.append(icon("FileText", 13), el("span", "change-path", f.path), counts);
    file.append(sum);
    file.addEventListener("toggle", async () => {
      if (!file.open || file.querySelector(".patch")) return;
      try {
        const p = await host.http("GET", `${base}/diff`, { path: f.path });
        const pre = el("div", "patch diff");
        for (const line of String(p.patch ?? "").split("\n")) {
          if (/^(diff --git|index |--- |\+\+\+ )/.test(line)) continue;
          const sign = line[0];
          const row = el("div", "diff-row" + (sign === "+" ? " add" : sign === "-" ? " del" : line.startsWith("@@") ? " hunk" : ""));
          row.append(el("span", "diff-num", ""), el("span", "diff-sign", sign === "+" || sign === "-" ? sign : ""), el("span", "diff-text", line.startsWith("@@") ? line : line.slice(1)));
          pre.append(row);
        }
        file.append(pre);
      } catch (e) { host.toast(String(e)); }
    });
    pane.append(file);
  }
  if (d.more) pane.append(el("div", "dim small pad", `and ${d.more} more file${d.more === 1 ? "" : "s"}`));
}
