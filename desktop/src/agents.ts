// The All activity board: the chats' own agents (vision/crew.py) by what they need, the scheduled tasks, of every computer
// that can be reached, and when this computer slept; and an agent's own page, opened from its chat. main.ts owns the connection and
// hands frames in (onCrew, onScheduled, onSlept); this module keeps what it is told and draws it.

import { type Source, mergeAgent } from "./http";
import { icon } from "./icons";
import { isDesktop } from "./platform";
import { Json, el, markdown } from "./render";
import { toggle } from "./settings/ui";
import { SessionPage, follow, sessionPage, talkView, wholeSession } from "./session";

export interface AgentsHost {
  origin: () => [string, string | null];
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  toast: (text: string) => void;
  /** The chats of the computer this window talks to. */
  chats: () => Json[];
  /** …and of every one that can be reached: whose each is, and what that goes by ("" when there is only the one). */
  board: () => { url: string; name: string; c: Json }[];
  /** Those computers, and how each is asked. */
  sources: () => Source[];
  openChat: (chat: string, url?: string) => void;
  /** The name of the computer this window talks to, "" when that is this very one. */
  connected: () => string;
  /** The board's counts changed (the sidebar badge). */
  changed: () => void;
}

let host: AgentsHost;
let scheduled: { on: Source; task: Json }[] = [];
let asleep: { from: number; to: number }[] = [];
let root: HTMLElement | null = null; // where the board is drawn while it is on screen

export function setHost(h: AgentsHost) {
  host = h;
}

const key = (chat: string, id: string) => `${chat}/${id}`;

/** Load the scheduled tasks (on connecting, and when the board opens). */
export async function loadAll() {
  await loadScheduled();
  host.changed();
  redraw();
}

let latestSchedule = 0; // also refreshed on its own by onScheduled
async function loadScheduled() {
  const load = ++latestSchedule;
  const lists = await Promise.all(host.sources().map((on) => on.http("GET", "scheduled").then((l: Json[]) => l.map((task) => ({ on, task })), () => [])));
  if (load === latestSchedule) scheduled = lists.flat().filter(({ task }) => task.kind !== "checkin");  // (checkin: an older server's)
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

/** One count everywhere (the sidebar, this badge, the tray): work to review, and what's running. */
export function counts(): { working: number; review: number } {
  let working = 0, review = 0;
  for (const { c } of host.board()) for (const a of c.crew ?? []) {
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

export function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** When something goes on by itself ("4:10 PM", with the day when it isn't today, or the date when it's a week off). */
export function whenAt(ts: number): string {
  const then = new Date(ts * 1000), days = Math.round((new Date(then).setHours(12, 0, 0, 0) - new Date().setHours(12, 0, 0, 0)) / 86400000);
  return days <= 0 ? clock(ts) : `${then.toLocaleDateString([], days < 7 ? { weekday: "short" } : { month: "short", day: "numeric" })} ${clock(ts)}`;
}

export function span(seconds: number): string {
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}`.trim();
}

export function redraw() {
  if (root?.isConnected) draw(root);
  page?.refresh();
}

export function lasted(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  return s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${Math.floor(s / 3600)}h ${Math.floor(s / 60) % 60}m`;
}

export function draw(box: HTMLElement) {
  root = box;
  box.replaceChildren();
  const board = el("div", "board");
  const lanes = el("div", "lanes");
  board.append(lanes);
  box.append(board);

  const banner = sleepBanner(false, host.connected() || undefined);
  if (banner) lanes.append(banner);

  // Three lanes, always in the same places once anything runs; the dot by each title says its kind.
  const crew = host.board().flatMap((b) => ((b.c.crew ?? []) as Json[]).map((a) => ({ ...b, a })));
  const lane = (title: string, tone: string, empty: string, own: (a: Json) => boolean) => {
    const section = el("section", `lane tone-${tone}`);
    const head = el("div", "lane-head");
    const mine = crew.filter((x) => own(x.a));
    head.append(el("h3", "", title), el("span", "lane-count", String(mine.length)));
    section.append(head);
    const grid = el("div", "thread-grid");
    for (const x of mine) grid.append(crewCard(x.c, x.a, x.url, x.name));
    if (!mine.length) grid.append(el("p", "dim small lane-empty", empty));
    section.append(grid);
    lanes.append(section);
  };
  if (crew.length) {
    lane("Ready for review", "ready", "Nothing to look at yet.", mergeable);
    lane("Working", "busy", "Nothing running.", (a) => a.state === "working");
    lane("Idle", "idle", "Finished, with nothing to merge.", (a) => a.state !== "working" && !mergeable(a));
  } else {
    const empty = el("div", "board-empty");
    empty.append(icon("Bot", 28), el("h3", "", "No agents running"),
      el("p", "dim", `Work that runs in the background${isDesktop ? ", on this computer," : ""} while you do something else shows here: agents your chats start. Ask for something big in a chat to get one going.`));
    lanes.append(empty);
  }

  lanes.append(scheduledSection());
}

/** A sleep that ended in the last twelve hours: say that work paused, so a stalled agent doesn't look stuck. `brief` is
 *  the panel beside Conductor's (activity.ts), about the computer it calls `who`. */
export function sleepBanner(brief = false, who = "This computer", dismissed = redraw): HTMLElement | null {
  const now = Date.now() / 1000;
  const last = [...asleep].reverse().find((g) => g.to > now - 12 * 3600 && g.to - g.from > 300);
  if (!last || localStorage.getItem("sleep-seen") === String(last.to)) return null;
  const b = el("div", "sleep-banner");
  const text = el("div", "sleep-text");
  text.append(el("b", "", `${who} was asleep from ${clock(last.from)} to ${clock(last.to)}${brief ? "" : ` (${span(last.to - last.from)})`}.`),
    el("span", "", brief ? " Work paused then, and carried on when it woke."
      : " Agents and scheduled tasks paused then and carried on when it woke. To keep them going around the clock, run Vision on a computer that stays on."));
  const x = el("button", "icon-btn");
  x.append(icon("X", 14));
  x.title = "Dismiss";
  x.setAttribute("aria-label", "Dismiss");
  x.onclick = () => { localStorage.setItem("sleep-seen", String(last.to)); dismissed(); };
  b.append(icon("Moon", 16), text, x);
  return b;
}

/** A chat's own agent on the board: it opens its chat, where its row is. */
function crewCard(c: Json, a: Json, url: string, on: string): HTMLElement {
  const tone = a.state === "failed" ? "ask" : mergeable(a) ? "ready" : a.state === "working" ? "busy" : "idle";
  const card = el("button", `thread-card tone-${tone}`);
  const top = el("div", "thread-top");
  top.append(el("span", "thread-when dim small", ago(a.updated ?? 0)));
  const where = el("div", "thread-project dim small");
  where.append(icon("MessageSquare", 12), document.createTextNode([c.title || "Chat", on].filter(Boolean).join(" · ")));
  card.append(top, el("div", "thread-title", a.title || "Agent"),
    el("div", "thread-line", a.state === "working" ? crewWaits(a) || a.activity || "Working" : a.error || a.summary || (a.merged ? "Merged" : "Finished")), where);
  card.onclick = () => host.openChat(c.chat, url);
  return card;
}

function scheduledSection(): HTMLElement {
  const section = el("section", "lane wide");
  const head = el("div", "lane-head");
  head.append(el("h3", "", "Coming up"), el("span", "lane-count", String(scheduled.length)));
  section.append(head);
  if (!scheduled.length) {
    section.append(el("p", "dim small lane-empty", "Nothing coming up. Ask Vision to remind you of something, or to do something every morning."));
    return section;
  }
  const list = el("div", "sched-list");
  for (const { on, task } of [...scheduled].sort((a, b) => (a.task.next_run ?? Infinity) - (b.task.next_run ?? Infinity))) {
    const row = el("div", "sched-row" + (task.enabled ? "" : " off"));
    const text = el("div", "sched-text");
    const title = el("div", "sched-title");
    title.append(el("span", "", task.title || task.prompt));
    if (task.kind === "reminder") title.append(el("span", "badge", "reminder"));
    text.append(title, el("div", "dim small", [whenOf(task), on.name].filter(Boolean).join(" · ")));
    const run = el("button", "chip-btn bordered", "Run now");
    run.onclick = async () => {
      try {
        const r = await on.http("POST", `scheduled/${task.id}/run`);
        if (r.chat) host.openChat(r.chat, on.url);
      } catch (e) { host.toast(String(e)); }
    };
    const onoff = toggle(!!task.enabled, async (enabled) => {
      try { await on.http("POST", "scheduled", undefined, { ...task, enabled }); } catch (e) { host.toast(String(e)); }
      await onScheduled();
    });
    onoff.setAttribute("aria-label", task.title || task.prompt);
    const del = el("button", "icon-btn");
    del.append(icon("Trash2", 14));
    del.title = "Delete";
    del.onclick = async () => {
      try { await on.http("DELETE", `scheduled/${task.id}`); await onScheduled(); } catch (e) { host.toast(String(e)); }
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

let offline = false;
export function setOffline(value: boolean) {
  if (value === offline) return;
  offline = value;
  redraw();
}

let page: { close: () => void; refresh: () => void; origin: [string, string | null] } | undefined;

export function checkThreadOrigin(view: string, active: string | null) {
  if (page && (page.origin[0] !== view || page.origin[1] !== active)) page.close();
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
    const base = `chats/${chat}/agents/${a.id}`;
    await (what === "merge" ? mergeAgent(host.http, base) : host.http("POST", `${base}/close`, undefined, {}));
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

/** A chat's agent in full: what it was asked, its session while it works, its result and the files it changed, with all of
 *  its session a click away then. What to do next is said to the chat, so there's no message box here. */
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
  const body = el("div", "thread-body"), asked = el("div", "thread-history"), progress = el("div", "thread-progress"), result = el("div", "thread-result"), whole = wholeSession(() => openWhole());
  body.append(asked, progress, result, whole);
  box.append(head, body);
  document.getElementById("main")!.append(box);
  const task = el("div", "thread-request");
  task.append(markdown(first.task || first.title || ""));
  asked.append(task);
  // The card has the start of what it was asked; here is all of it.
  host.http("GET", `chats/${chat}/agents/${id}`).then((full) => { if (full?.task && box.isConnected) task.replaceChildren(markdown(full.task)); }).catch(() => {});

  const base = `chats/${chat}/agents/${id}`, say = () => "It can't be loaded right now. It shows here once it can.";
  const talk = follow({ http: host.http, base, on: () => box.isConnected && !deep, offline: () => offline, changed: onNews }), view = talkView(talk, body, { asked: "", say });
  let deep: SessionPage | undefined;  // all of it, over this page
  function onNews() { if (box.isConnected) refresh(); }  // (an answer may come once the page is closed)
  const atIt = (a?: Json) => a?.state === "working" && !crewWaits(a) && !offline;
  function openWhole() {
    deep = sessionPage({ http: host.http, base, title: [first!.title || "Agent"], label: `Session: ${first!.title || "Agent"}`, asked: "What it was asked for", say, offline: () => offline, changed: onNews,
      stand: () => { const a = crewOf(chat, id); return { atIt: atIt(a), key: a?.state ?? "", sub: status.textContent ?? "", status: offline ? "Reconnecting…" : atIt(a) ? "Working…" : a ? crewWaits(a) : "" }; },
      closed: () => { deep = undefined; whole.focus(); } });
    deep.refresh();
  }

  const timer = window.setInterval(() => showStatus(crewOf(chat, id)), 1000);
  const close = () => { deep?.close(); clearInterval(timer); view.end(); box.remove(); page = undefined; };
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
    deep?.refresh();
    talk.sync(atIt(a), a.state);
    const working = a.state === "working", plain = talk.can === false || (!talk.can && (!!talk.error || offline));  // a Vision that can't tell what happens in there
    whole.hidden = working || !talk.can || !talk.rows.length;
    if (working && !plain) {
      if (!view.box.isConnected) progress.replaceChildren(view.box);
      view.draw(offline ? "Reconnecting…" : atIt(a) ? "Working…" : crewWaits(a), atIt(a));
    }
    const busy = crewBusy(chat, a), no = crewRefused(chat, a);
    const sig = JSON.stringify([a.state, plain && a.steps, a.summary, a.error, a.note, a.merged, a.to_merge, busy, no]);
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
    if (!working && view.box.isConnected) body.scrollTop = 0;  // it is done: on to what it reports
    if (!working || plain) progress.replaceChildren();
    if (working && plain) for (const s of a.steps ?? []) progress.append(el("div", "dim", String(s)[0].toUpperCase() + String(s).slice(1)));
    const open = result.querySelector("details")?.open;
    result.replaceChildren();
    if (working) return;
    if (no) result.append(el("div", "reply-error", no));
    if (a.error) result.append(el("div", a.state === "stopped" ? "dim" : "reply-error", a.error));
    if (a.summary && a.summary !== a.error) result.append(markdown(a.summary));
    lines("Changed", a.changes);
    lines("Checked", a.checks);
    lines("Found", a.findings);
    if (mergeable(a)) {
      const files = document.createElement("details");
      files.append(el("summary", "dim", "File changes"));
      files.ontoggle = () => { if (files.open && files.childElementCount === 1) drawChanges(files, base); };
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

/** The files a branch changes, each opening to its lines. */
async function drawChanges(pane: HTMLElement, base: string) {
  const loading = el("div", "dim small pad", "Loading…");
  pane.append(loading);
  const d = await host.http("GET", base + "/diff").catch((e) => ({ error: noChanges(e) }));
  loading.remove();
  const sum = pane.querySelector("summary");
  if (d.files && sum) sum.textContent = d.files.length + (d.files.length === 1 ? " file changed" : " files changed");
  if (d.error) pane.append(el("div", "dim small pad", d.error)); else fillChanges(pane, base, d);
}

/** Why there are none to show. */
export const noChanges = (e: unknown, say = String as (e: unknown) => string): string =>
  (/^HTTP 409|no branch (to compare|of its own)/.test(String(e)) ? "It works in the folder itself, so there's no branch to compare." : say(e));

/** `open`: with no more files than this, they start open. */
export function fillChanges(pane: HTMLElement, base: string, d: Json, open = 0, say = String as (e: unknown) => string) {
  pane.append(el("div", "dim small pad", `${d.commits} commit${d.commits === 1 ? "" : "s"} on top of ${d.base || "the folder's branch"}`));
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
      } catch (e) { host.toast(say(e)); }
    });
    pane.append(file);
    file.open = d.files.length <= open;
  }
  if (d.more) pane.append(el("div", "dim small pad", `and ${d.more} more file${d.more === 1 ? "" : "s"}`));
}
