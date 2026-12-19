// The All activity board: every project's threads (vision/runs.py) by what they need, the scheduled tasks, and
// when this computer slept; a click opens a thread beside the board. main.ts owns the connection and
// hands frames in (onThread, onScheduled, onSlept); this module keeps what it is told and draws it.

import { icon } from "./icons";
import { Json, el, markdown } from "./render";

export interface AgentsHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  toast: (text: string) => void;
  projectName: (p: Json) => string;
  projects: () => Json[];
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
let selected: string | null = null; // the thread open beside the board
let tab: "conversation" | "changes" = "conversation";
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
  const now: Json = { ...before, ...thread, project: pid };
  threads.set(k, now);
  if (!REVIEW.includes(now.state)) { refused.delete(k); opened.delete(k); cards.delete(k); }
  // Finishing with something to look at is worth a notification.
  if (before && before.state !== now.state && REVIEW.includes(now.state)) {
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
export function counts(): { working: number; review: number } {
  let working = 0, review = 0;
  for (const t of threads.values()) {
    if (REVIEW.includes(t.state)) review++;
    else if (WORKING.includes(t.state) || t.queued) working++;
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

function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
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
  if (t.queued && t.state !== "working") return ["Queued", "busy"];
  if (t.state === "idle" && ["blocked", "failed"].includes(t.last_result?.status)) return ["Couldn't finish", "ask"];
  return STATE[t.state] ?? [t.state, "idle"];
}

/** What a thread's card says under its title: its result, or what it is doing. */
function lineOf(t: Json): string {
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
}

/** A project's threads as the server last sent them, newest change first. */
export function threadsOf(pid: string): Json[] {
  return [...threads.values()].filter((t) => t.project === pid).sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
}

/** A project's threads that are running or waiting their turn, in the order they were started. */
export function runningIn(pid: string): Json[] {
  return threadsOf(pid).filter((t) => WORKING.includes(t.state) || (t.queued && !REVIEW.includes(t.state)))
    .sort((a, b) => (a.created ?? 0) - (b.created ?? 0) || String(a.id).localeCompare(String(b.id)));
}

/** What a running thread is doing, in a few words. */
export function doing(t: Json): string {
  if (t.paused) return "Paused";
  if (t.queued) return "Waiting to start";
  const now = String(t.activity || "working");
  return now[0].toUpperCase() + now.slice(1);
}

/** How long a thread has worked, the go under way included: "45s", "4m 12s", "1h 5m". "" before it starts. */
function workedFor(t: Json): string {
  const going = t.began_at && !t.queued ? Math.max(0, Date.now() / 1000 - t.began_at) : 0;
  const s = Math.floor((t.worked_s ?? 0) + going);
  if (!s && !t.began_at) return "";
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

const opened = new Set<string>();              // the cards whose details are showing
const refused = new Map<string, string>();     // thread → why its merge didn't go through
const merging = new Set<string>();             // asked to merge, not answered yet
const cards = new Map<string, HTMLElement>();  // thread → its card, reused while nothing on it changed

/** The pull request a thread's result names. */
function pullOf(t: Json): { url: string; number: string } | null {
  const r = t.last_result ?? {};
  const said = [r.summary, ...(r.changes ?? []), ...(r.findings ?? []), ...(r.decisions ?? [])].join("\n");
  const m = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/(\d+)/.exec(said);
  return m && { url: m[0], number: m[1] };
}

/** Finished work as the chat shows it: what was done, Merge, and the rest of its result a click away. Questions and
 * changes go in the chat's own composer. */
export function reviewCard(t: Json): HTMLElement {
  const k = key(t.project, t.id);
  const busy = merging.has(k) || t.state === "landing";
  const look = JSON.stringify([t.title, t.last_result, t.branch, busy, opened.has(k), refused.get(k)]);
  const old = cards.get(k);
  if (old?.dataset.look === look) return old;
  const r = t.last_result ?? {};
  const card = el("div", "review-card" + (opened.has(k) ? " open" : ""));
  card.dataset.look = look;
  const head = el("div", "review-head");
  head.append(icon("Check", 15), el("span", "review-title", t.title || "Thread"));
  const said = markdown(r.summary || "Finished; ready to look at.");
  said.classList.add("review-said");
  card.append(head, said);

  const more = (["changes", "findings", "decisions"] as const).filter((f) => r[f]?.length)
    .map((f) => `**${f[0].toUpperCase() + f.slice(1)}**\n${r[f].map((x: string) => `- ${x}`).join("\n")}`).join("\n\n");
  if (more && opened.has(k)) {
    const details = markdown(more);
    details.classList.add("review-more");
    card.append(details);
  }
  if (refused.has(k)) card.append(el("p", "error small review-error", refused.get(k)));

  const base = `projects/${t.project}/threads/${t.id}`;
  const row = el("div", "review-actions");
  if (t.branch) {
    const merge = el("button", "primary land", busy ? "Merging…" : "Merge") as HTMLButtonElement;
    merge.disabled = busy;
    merge.onclick = async () => {
      merging.add(k);
      refused.delete(k);
      redraw();
      try {
        const now = await host.http("POST", `${base}/land`);
        merging.delete(k);
        host.toast(`Merged “${t.title || "Thread"}”`);
        onThread(t.project, now);
      } catch (e) {
        merging.delete(k);
        refused.set(k, String(e));
        redraw();
      }
    };
    row.append(merge);
  }
  const pull = pullOf(t);
  if (pull) {
    const a = el("a", "chip-btn bordered", `PR #${pull.number}`) as HTMLAnchorElement;
    a.href = pull.url;
    row.append(a);
  }
  if (more) {
    const b = el("button", "chip-btn review-toggle", opened.has(k) ? "Less" : "Details");
    b.onclick = () => { if (!opened.delete(k)) opened.add(k); redraw(); };
    row.append(b);
  }
  const close = el("button", "chip-btn review-close", "Close") as HTMLButtonElement;
  close.title = t.branch ? "Put it away without merging. Its branch is kept" : "Put it away";
  close.disabled = busy;
  close.onclick = async () => {
    close.disabled = true;
    try { onThread(t.project, await host.http("POST", `${base}/resolve`)); } catch (e) { host.toast(String(e)); close.disabled = false; }
  };
  row.append(close);
  card.append(row);
  cards.set(k, card);
  return card;
}

export function draw(box: HTMLElement) {
  root = box;
  box.replaceChildren();
  const board = el("div", "board" + (selected ? " with-panel" : ""));
  const lanes = el("div", "lanes");
  board.append(lanes);
  box.append(board);

  const banner = sleepBanner();
  if (banner) lanes.append(banner);

  const all = [...threads.values()].filter((t) => t.state !== "resolved").sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
  // Four columns, always in the same places once anything runs; the dot by each title says its kind.
  const lane = (title: string, tone: string, list: Json[], empty: string) => {
    const section = el("section", `lane tone-${tone}`);
    const head = el("div", "lane-head");
    head.append(el("h3", "", title), el("span", "lane-count", String(list.length)));
    section.append(head);
    const grid = el("div", "thread-grid");
    for (const t of list) grid.append(threadCard(t));
    if (!list.length) grid.append(el("p", "dim small lane-empty", empty));
    section.append(grid);
    lanes.append(section);
  };
  if (all.length) {
    lane("Ready for review", "ready", all.filter((t) => REVIEW.includes(t.state)), "Nothing to look at yet.");
    lane("Working", "busy", all.filter((t) => WORKING.includes(t.state) || (t.queued && !REVIEW.includes(t.state))), "Nothing running.");
    lane("Idle", "idle", all.filter((t) => t.state === "idle" && !t.queued), "Finished, with nothing to merge.");
  }

  if (!all.length) {
    const empty = el("div", "board-empty");
    empty.append(icon("Bot", 28), el("h3", "", "No agents running"),
      el("p", "dim", "This is what your scouts' threads are doing: work that runs in the background, on this computer, while you do something else. Send a scout from the sidebar to get one going."));
    lanes.append(empty);
  }

  lanes.append(scheduledSection());
  if (selected && threads.has(selected)) board.append(panel(threads.get(selected)!));
  else selected = null;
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
  const k = key(t.project, t.id);
  const [label, tone] = stateOf(t);
  const card = el("button", `thread-card tone-${tone}` + (selected === k ? " selected" : ""));
  const top = el("div", "thread-top");  // its column says the state; the card says when
  top.append(el("span", "thread-when dim small", ago(t.updated ?? 0)));
  card.title = label;
  const project = host.projects().find((p) => p.id === t.project);
  const where = el("div", "thread-project dim small");
  where.append(icon("Layers", 12), document.createTextNode(project ? host.projectName(project) : t.project));
  card.append(top, el("div", "thread-title", t.title || t.objective || "Thread"), el("div", "thread-line", lineOf(t)), where);
  card.onclick = () => { selected = selected === k ? null : k; tab = "conversation"; redraw(); };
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

// ---------------------------------------------------------------- one thread, beside the board

const conversations = new Map<string, Json[]>(); // thread → its history, once fetched
const diffs = new Map<string, Json>();           // thread → what merging it would bring in

function panel(t: Json): HTMLElement {
  const k = key(t.project, t.id);
  const base = `projects/${t.project}/threads/${t.id}`;
  const box = el("aside", "thread-panel");
  const head = el("div", "panel-head");
  const close = el("button", "icon-btn");
  close.append(icon("X", 16));
  close.onclick = () => { selected = null; redraw(); };
  const [label, tone] = stateOf(t);
  const titles = el("div", "panel-titles");
  titles.append(el("span", `pill ${tone}`, label), el("h2", "", t.title || "Thread"));
  head.append(titles, close);
  box.append(head);

  const meta = el("div", "panel-meta dim small");
  meta.append(...[t.folder, t.branch && `branch ${t.branch}`, t.model && [t.model, t.effort].filter(Boolean).join(" · "), t.tools ? `${t.tools} tools` : ""]
    .filter(Boolean).map((x) => el("span", "", x)));
  box.append(meta);

  const body = el("div", "panel-body");
  if (t.error) { const e = el("div", "reply-error"); e.append(icon("CircleAlert", 15), el("span", "", t.error)); body.append(e); }
  if (t.activity && t.state === "working") {
    const a = el("div", "panel-activity");
    a.append(el("span", "state running"), el("span", "", t.activity));
    body.append(a);
  }
  const r = t.last_result;
  if (r?.summary) {
    const res = el("div", "panel-section");
    res.append(el("h4", "", "Result"), markdown([r.summary, ...(["changes", "findings", "decisions"] as const)
      .filter((f) => r[f]?.length).map((f) => `**${f[0].toUpperCase() + f.slice(1)}**\n${r[f].map((x: string) => `- ${x}`).join("\n")}`)].join("\n\n")));
    body.append(res);
  }
  const goal = el("details", "panel-section") as HTMLDetailsElement;
  goal.append(el("summary", "", "Objective"), markdown(t.objective || ""));
  if (!r?.summary) goal.open = true;
  body.append(goal);

  const tabs = el("div", "segmented panel-tabs");
  for (const [id, name] of [["conversation", "Conversation"], ["changes", "Changes"]] as const) {
    const b = el("button", tab === id ? "on" : "", name);
    b.onclick = () => { tab = id; redraw(); };
    tabs.append(b);
  }
  body.append(tabs);
  const pane = el("div", "panel-pane");
  body.append(pane);
  if (tab === "conversation") drawConversation(pane, k, base);
  else drawChanges(pane, k, base);
  box.append(body);

  // Talk to it, and the buttons for what can be done with it now.
  const foot = el("div", "panel-foot");
  const msg = el("textarea", "plan-changes") as HTMLTextAreaElement;
  msg.rows = 1;
  msg.placeholder = t.state === "working" ? "Steer it…" : "Tell it what to do next…";
  const sendIt = async () => {
    const text = msg.value.trim();
    if (!text) return;
    msg.value = "";
    try { onThread(t.project, await host.http("POST", `${base}/message`, undefined, { text })); conversations.delete(k); } catch (e) { host.toast(String(e)); }
  };
  msg.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendIt(); } });
  const buttons = el("div", "panel-buttons");
  const action = (label: string, path: string, cls = "chip-btn bordered") => {
    const b = el("button", cls, label);
    b.onclick = async () => {
      try { onThread(t.project, await host.http("POST", `${base}/${path}`)); } catch (e) { host.toast(String(e)); }
    };
    buttons.append(b);
  };
  if (t.state === "working") action("Stop", "stop");
  if (REVIEW.includes(t.state) && t.branch) action("Merge", "land", "primary land");
  if (t.state !== "resolved") action("Close", "resolve");
  const send = el("button", "primary", "Send");
  send.onclick = sendIt;
  buttons.append(send);
  foot.append(msg, buttons);
  box.append(foot);
  return box;
}

function drawConversation(pane: HTMLElement, k: string, base: string) {
  const list = conversations.get(k);
  if (!list) {
    pane.append(el("div", "dim small pad", "Loading…"));
    host.http("GET", `${base}/history`).then((r) => { conversations.set(k, r.messages ?? []); redraw(); })
      .catch(() => { conversations.set(k, []); redraw(); });
    return;
  }
  if (!list.length) { pane.append(el("div", "dim small pad", "Its conversation can't be read; the result above says what it did.")); return; }
  for (const m of list) {
    const row = el("div", `convo ${m.role === "user" ? "from-vision" : "from-thread"}`);
    row.append(el("div", "convo-who", m.role === "user" ? "Vision asked" : "It answered"), markdown(m.text ?? ""));
    pane.append(row);
  }
}

function drawChanges(pane: HTMLElement, k: string, base: string) {
  const d = diffs.get(k);
  if (!d) {
    pane.append(el("div", "dim small pad", "Loading…"));
    host.http("GET", `${base}/diff`).then((r) => { diffs.set(k, r); redraw(); })
      .catch((e) => { diffs.set(k, { error: String(e) }); redraw(); });
    return;
  }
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
