// Scouts: every project is a scout, someone with a name, a buddy avatar (buddy.ts) and a
// leash, that works on its goal in the background. This module draws the sidebar's Scouts section, a scout's
// page around its project chat (the header, report cards, and a rail that shows only when there's work to review
// or happened today) and the New scout and Edit scout sheets (its leash, schedule and memory are in Edit). main.ts owns the connection and the chat itself.

import * as agents from "./agents";
import { Mood, Scout, TRAITS, buddy } from "./buddy";
import { icon } from "./icons";
import { Json, el, markdown, placeFixed } from "./render";

export interface ScoutsHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  toast: (text: string) => void;
  projects: () => Json[];
  /** The project chat's summary, when it's open. */
  chatOf: (p: Json) => Json | undefined;
  /** Show a scout's page (its chat, opened on the server if need be). */
  open: (pid: string, p?: Json) => void;
  /** The folder menu by `anchor`, starting from `path`; `pick` gets the folder chosen. */
  pickFolder: (anchor: HTMLElement, pick: (path: string, label: string) => void) => void;
  /** The All activity board. */
  showBoard: () => void;
  /** Something the page shows changed (draw the header, the rail and the sidebar again). */
  changed: () => void;
}

let host: ScoutsHost;
export let current: string | null = null; // the scout whose page is on screen
const activity = new Map<string, Json[]>(); // project → today's events, newest first
const memory = new Map<string, string[]>(); // project → its memory's lines, oldest first
const passing = new Map<string, { mood: Mood; until: number }>(); // the short moods the app plays
let notNow = new Set<string>(JSON.parse(localStorage.getItem("scouts-not-now") ?? "[]"));
const kept = new Map<string, HTMLElement>(); // where/project → its buddy, reused while it looks the same (redrawing restarts it)

/** A scout's buddy for one place on the page, the same element as last time unless its look changed. */
function keptBuddy(where: string, p: Json, mood: Mood, size: number, opts: { still?: boolean; pokeable?: boolean } = {}): HTMLElement {
  const s = scoutOf(p);
  const look = `${s.hue}/${s.trait}/${mood}/${size}/${!!opts.still}`;
  const k = `${where}/${p.id}`;
  const old = kept.get(k);
  if (old && old.dataset.look === look) return old;
  const b = buddy(s, mood, size, opts);
  b.dataset.look = look;
  kept.set(k, b);
  return b;
}

export function setHost(h: ScoutsHost) {
  host = h;
}

export function setCurrent(pid: string | null) {
  current = pid;
  if (pid) load(pid);
}

export const live = (): Json[] => host.projects().filter((p) => p.status !== "archived");
/** Retired scouts: off the home page, dimmed at the foot of the sidebar, with a Bring back. */
export const retired = (): Json[] => host.projects().filter((p) => p.status === "archived");
export const isRetired = (p: Json) => p.status === "archived";
export const project = (pid: string | null) => (pid ? host.projects().find((p) => p.id === pid) : undefined);
export const scoutOf = (p: Json): Scout => p.scout ?? {};
export const nameOf = (p: Json): string => p.scout?.name || p.title || "Scout";
/** What the scout is for, in a few words: what the lists and headings call it by, its name beside it. */
export const taskOf = (p: Json): string => p.title || nameOf(p);

/** The mood the buddy shows: a short one the app is playing, else the server's. */
export function moodOf(p: Json): Mood {
  const t = passing.get(p.id);
  if (t && t.until > Date.now()) return t.mood;
  return (p.mood as Mood) || "asleep";
}

function play(pid: string, mood: Mood, seconds: number) {
  passing.set(pid, { mood, until: Date.now() + seconds * 1000 });
  setTimeout(() => host.changed(), seconds * 1000 + 50);
  host.changed();
}

// The one choice of where a scout stops (its leash underneath): with its work ready to review, or merged.
const WAIT_LABEL = "Wait for review";
const waits = (leash: string) => leash !== "autonomous";
const leashOf = (waiting: boolean) => (waiting ? "checkins" : "autonomous");
const waitHint = (on: boolean) => on ? "It stops when the work is ready, with a pull request open. You merge."
  : "It opens the pull request and merges it to the main branch once the checks pass.";
/** A switch, `on` to start with, and a line on what it means as it's set; `change` gets each flip. */
function waitSwitch(on: boolean, change: (on: boolean) => void): HTMLElement {
  const row = el("label", "ask-row");
  const hint = el("span", "dim small ask-hint", waitHint(on));
  const t = el("button", "toggle" + (on ? " on" : "")) as HTMLButtonElement;
  t.type = "button";
  t.setAttribute("role", "switch");
  t.setAttribute("aria-checked", String(on));
  t.onclick = () => { on = !on; t.classList.toggle("on", on); t.setAttribute("aria-checked", String(on)); hint.textContent = waitHint(on); change(on); };
  const words = el("span", "ask-words");
  words.append(el("span", "", WAIT_LABEL), hint);
  row.append(words, t);
  return row;
}

/** How much finished work a scout has for the user to review. */
function reviewCount(p: Json): number {
  return p.threads?.ready_for_review ?? 0;
}

/** What a scout is up to, in a word or two, and its colour: `busy` (violet) while it works, `done` (green)
 * when it has work to review or found or landed something, `failed`, or `quiet`. */
export function stateOf(p: Json): [string, string] {
  if (isRetired(p)) return ["retired", "quiet"];
  const n = reviewCount(p);
  if (n) return [`${n} to review`, "done"];
  const mood = moodOf(p);
  const word = ({ worried: "something failed", focused: "working", curious: "reading up", proud: "landed something", found_it: "found it",
    waking: "waking up", out_cold: "paused while asleep" } as Record<string, string>)[mood];
  if (word) return [word, mood === "worried" ? "failed" : ["proud", "found_it"].includes(mood) ? "done" : mood === "out_cold" ? "quiet" : "busy"];
  return [p.status === "paused" ? "paused" : p.leash === "on_call" ? "resting"
    : p.checkin?.schedule?.next_run ? nextWords(p.checkin.schedule.next_run) : "resting", "quiet"];
}

// ---------------------------------------------------------------- events from main.ts

/** A line went into a project's activity log: the rail shows it, and a finish makes the buddy cheer. */
export function onActivity(pid: string, event: Json) {
  const list = activity.get(pid);
  if (list) activity.set(pid, [event, ...list.filter((e) => !(e.at === event.at && e.text === event.text))]);
  if (["ready", "finished", "landed"].includes(event.kind)) play(pid, "found_it", 4);
  else host.changed();
}

/** A check-in began (the buddy wakes up) or ended (the card comes with the chat's next history). */
export function onCheckin(ev: Json) {
  const p = project(ev.project);
  if (!p) return;
  p.checkin = { ...(p.checkin ?? {}), running: ev.state === "started" ? ev.started : null };
  if (ev.state === "started") play(p.id, "waking", 3.2);
  else host.changed();
}

/** The computer slept: scouts that were at work then are shown out cold for a moment as it wakes. */
export function onSlept() {
  for (const p of live()) if (["focused", "curious"].includes(p.mood)) play(p.id, "out_cold", 90);
}

async function load(pid: string) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  try {
    const r = await host.http("GET", `projects/${pid}/activity`, { since: String(today.getTime() / 1000), limit: "60" });
    activity.set(pid, r.events ?? []);
  } catch { activity.set(pid, []); }
  try { memory.set(pid, (await host.http("GET", `projects/${pid}/memory`)).facts ?? []); } catch { memory.set(pid, []); }
  host.changed();
}

// ---------------------------------------------------------------- the sidebar

export function drawSidebar(nav: HTMLElement, query: string, onPage: boolean) {
  const matches = (p: Json) => !query || `${nameOf(p)} ${p.title ?? ""} ${p.goal ?? ""}`.toLowerCase().includes(query);
  const byTask = (a: Json, b: Json) => taskOf(a).localeCompare(taskOf(b));
  const all = [...live().filter(matches).sort(byTask), ...retired().filter(matches).sort(byTask)];
  if (query && !all.length) return;  // searching, and no scout matches: no heading over nothing
  const head = el("div", "group scouts-head");
  head.append(el("span", "", "Scouts"));
  const reviews = all.reduce((n, p) => n + reviewCount(p), 0);  // things, not scouts: the same count as each row
  if (reviews) {
    const b = el("button", "needs-link", `${reviews} to review`);
    b.title = "Everything your scouts have finished";
    b.onclick = () => openInbox();
    head.append(b);
  }
  nav.append(head);
  inboxChanged();
  if (!all.length && !query) {
    const first = el("button", "first-scout");
    first.append(buddy({ hue: 205, trait: "sprout" }, "asleep", 34, { still: true }));
    const text = el("span", "first-text");
    text.append(el("b", "", "Send your first scout"), el("span", "dim small", "Give it a goal; it works on it in the background"));
    first.append(text);
    first.onclick = () => openNew();
    nav.append(first);
    return;
  }
  for (const p of all) {
    const on = onPage && p.id === current;
    const mood = isRetired(p) ? "asleep" : moodOf(p);
    const quiet = !on && !["found_it", "worried"].includes(mood);
    const item = el("div", "chat-item scout" + (on ? " active" : "") + (isRetired(p) ? " retired" : ""));
    const text = el("span", "scout-text");
    const [state, tone] = stateOf(p);
    const under = el("span", "scout-under");
    under.append(el("span", "scout-who-name", nameOf(p)), el("span", `scout-line tone-${tone}`, state));
    text.append(el("span", "chat-name", taskOf(p)), under);
    item.append(keptBuddy("side", p, mood, 26, { still: quiet }), text);
    item.title = [taskOf(p), p.goal, p.folder].filter(Boolean).join(" · ");
    item.onclick = () => host.open(p.id);
    nav.append(item);
  }
  if (!query) {
    const add = el("button", "chat-item new-scout");
    add.append(icon("Plus", 15), el("span", "chat-name", "New scout"));
    add.onclick = () => openNew();
    nav.append(add);
  }
}

// ---------------------------------------------------------------- the scout's page

/** The page's header: the buddy, its task, its name and goal, and the chips for its leash, folder and model. */
export function drawHead(box: HTMLElement, p: Json) {
  box.replaceChildren();
  box.append(keptBuddy("head", p, moodOf(p), 40, { pokeable: true }));
  const text = el("div", "scout-titles");
  const name = el("h1");
  const gone = isRetired(p);
  const leash = el("span", "scout-leash" + (p.status === "paused" || gone ? " paused" : ""),
    gone ? "Retired" : p.status === "paused" ? "Paused" : "");
  leash.hidden = !gone && p.status !== "paused";
  leash.title = gone ? "Retired: it doesn't work until it's brought back" : "";
  name.append(el("span", "scout-name", taskOf(p)), leash);
  const goal = el("p", "scout-goal", [nameOf(p), p.goal !== taskOf(p) && p.goal].filter(Boolean).join(" · "));
  const chat = host.chatOf(p);
  goal.title = [p.goal, p.folder, chat?.model && [chat.model, chat.effort].filter(Boolean).join(" · ")].filter(Boolean).join("\n");
  text.append(name, goal);
  const more = el("button", "icon-btn");
  more.append(icon("Ellipsis", 16));
  more.title = "More";
  more.onclick = (e) => { e.stopPropagation(); menu(more, p); };
  if (gone) {
    const back = el("button", "chip-btn bordered checkin-now", "Bring back") as HTMLButtonElement;
    back.title = "Make it active again, with its chat, memory and schedule as they were";
    back.onclick = async () => {
      back.disabled = true;
      if (await post(`projects/${p.id}/resume`)) host.toast(`${nameOf(p)} is back`);
      else back.disabled = false;
    };
    const del = el("button", "chip-btn bordered danger", "Delete") as HTMLButtonElement;
    del.title = "Delete it for good";
    del.onclick = (e) => { e.stopPropagation(); menu(more, p, true); };
    box.append(text, back, del, more);
    return;
  }
  box.append(text, more);
}

/** The ⋯ menu; `deleting` opens it straight at the Delete question. */
function menu(anchor: HTMLElement, p: Json, deleting = false) {
  const pop = document.getElementById("popover")!;
  const box = el("div", "menu");
  const item = (glyph: "Pencil" | "Pause" | "Play" | "Archive" | "Activity", label: string, run: () => void) => {
    const b = el("button", "menu-item");
    b.append(icon(glyph, 15), el("span", "menu-text", label));
    b.onclick = (e) => { e.stopPropagation(); pop.hidden = true; run(); };
    box.append(b);
  };
  item("Pencil", "Edit scout", () => openEdit(p));
  item("Activity", "All activity", () => host.showBoard());
  if (isRetired(p)) item("Play", "Bring back", () => post(`projects/${p.id}/resume`));
  else if (p.status === "paused") item("Play", "Resume", () => post(`projects/${p.id}/resume`));
  else item("Pause", "Pause", () => post(`projects/${p.id}/pause`));
  // Tauri's webview has no window.confirm (it returns false unseen), so these ask in the menu itself.
  const ask = (glyph: "Archive" | "Trash2", label: string, question: string, verb: string, doing: string, run: () => Promise<unknown>) => {
    const b = el("button", "menu-item" + (glyph === "Trash2" ? " danger" : ""));
    b.append(icon(glyph, 15), el("span", "menu-text", label));
    b.onclick = (e) => {
      e.stopPropagation();
      const box2 = el("div", "menu-confirm");
      const row = el("div", "menu-confirm-row");
      const cancel = el("button", "chip-btn bordered", "Cancel");
      cancel.onclick = (ev) => { ev.stopPropagation(); pop.hidden = true; };
      const yes = el("button", "chip-btn bordered danger", verb) as HTMLButtonElement;
      yes.onclick = async (ev) => {
        ev.stopPropagation();
        yes.disabled = true;
        yes.textContent = doing;
        await run();
        pop.hidden = true;
      };
      row.append(cancel, yes);
      box2.append(el("p", "menu-confirm-text", question), row);
      box.replaceChildren(box2);
    };
    box.append(b);
    return b;
  };
  const last = isRetired(p) ? ask("Trash2", "Delete for good", deleteQuestion(p), "Delete", "Deleting…", () => remove(p))
    : ask("Archive", "Retire scout", `Retire ${nameOf(p)}? It stops working until you bring it back. Nothing is deleted.`,
    "Retire", "Retiring…", async () => { if (await post(`projects/${p.id}`, "DELETE")) host.toast(`${nameOf(p)} retired`); });
  pop.replaceChildren(box);
  placeFixed(pop, anchor, { width: 220, align: "right", prefer: "below", gap: 6 });
  if (deleting) last.click();
}

const deleteQuestion = (p: Json) =>
  `Delete ${nameOf(p)} for good? Its chat, threads, memory and reports go. Files in ${p.folder || "its folder"} stay.`;

/** Delete a retired scout for good, saying so (and which worktrees were kept because they hold work). */
async function remove(p: Json) {
  const r = await post(`projects/${p.id}/delete`);
  if (!r) return;
  host.toast(r.kept?.length ? `${nameOf(p)} deleted. ${r.kept.join("; ")}` : `${nameOf(p)} deleted`);
}

async function post(path: string, method = "POST", body?: Json) {
  try { return await host.http(method, path, undefined, body); } catch (e) { host.toast(String(e)); return null; }
}

/** The rail: an open thread's panel, else the work to review and today's activity. False when there is nothing
 * to show, and the page is then just the chat. */
export function drawRail(box: HTMLElement, p: Json): boolean {
  box.replaceChildren();
  const open = agents.selectedIn(p.id);
  if (open) { box.classList.add("with-thread"); box.append(agents.threadPanel(open)); return true; }
  box.classList.remove("with-thread");

  const ready = agents.threadsOf(p.id).filter((t) => t.state === "ready_for_review" && !notNow.has(notKey(t)));
  if (ready.length) {
    const s = railSection("Ready to review", String(ready.length));
    for (const t of ready) s.append(reviewCard(p, t));
    box.append(s);
  }

  const events = activity.get(p.id) ?? [];
  if (events.length) {
    const s = railSection("Today", "");
    const list = el("ol", "timeline");
    for (const e of events.slice(0, 12)) {
      const li = el("li", `ev ev-${e.kind}`);
      li.append(el("span", "ev-dot"), el("span", "ev-text", e.text), el("span", "ev-when", clock(e.at)));
      if (e.thread) li.onclick = () => agents.selectThread(p.id, e.thread);
      list.append(li);
    }
    s.append(list);
    box.append(s);
  }
  return box.childElementCount > 0;
}

/** What a scout remembers, for Edit scout: each fact with a way to forget it, and a field to add one. */
function memoryEditor(p: Json): HTMLElement {
  const box = el("div", "memory-editor");
  const list = el("div", "facts");
  const draw = () => {
    list.replaceChildren(...(memory.get(p.id) ?? []).map((line, i) => {
      const row = el("div", "fact");
      row.append(el("span", "fact-text", factText(line)));
      row.title = line.replace(/^- /, "");
      const x = el("button", "icon-btn");
      x.append(icon("X", 13));
      x.title = "Forget this";
      x.onclick = async () => {
        const r = await post(`projects/${p.id}/memory/${i + 1}`, "DELETE");
        if (r) { memory.set(p.id, r.facts ?? []); draw(); }
      };
      row.append(x);
      return row;
    }));
  };
  const add = el("input", "fact-add") as HTMLInputElement;
  add.placeholder = "Tell it something to remember…";
  add.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter" || !add.value.trim()) return;
    const r = await post(`projects/${p.id}/memory`, "POST", { fact: add.value.trim(), source: "from you" });
    if (r) { memory.set(p.id, r.facts ?? []); add.value = ""; draw(); }
  });
  draw();
  box.append(list, add);
  return box;
}

function railSection(title: string, count: string): HTMLElement {
  const s = el("section", "rail-section");
  const h = el("div", "rail-head");
  h.append(el("h3", "", title));
  if (count) h.append(el("span", "rail-count", count));
  s.append(h);
  return s;
}

const notKey = (t: Json) => `${t.project}/${t.id}/${t.updated ?? 0}`;

function reviewCard(p: Json, t: Json): HTMLElement {
  const card = el("div", "need-card ready");
  card.append(el("div", "need-title", t.title || "A thread"));
  const line = t.last_result?.summary;
  if (line) card.append(el("div", "need-line", line));
  const meta = [t.branch && `branch ${t.branch}`, t.tools ? `${t.tools} tools` : ""].filter(Boolean).join(" · ");
  if (meta) card.append(el("div", "need-meta", meta));
  const buttons = el("div", "need-buttons");
  const button = (label: string, cls: string, run: () => void) => {
    const b = el("button", cls, label);
    b.onclick = (e) => { e.stopPropagation(); run(); };
    buttons.append(b);
  };
  if (t.branch) button("Land", "primary land", async () => {
    const r = await post(`projects/${p.id}/threads/${t.id}/land`);
    if (r) agents.onThread(p.id, r);
  });
  button("Review", t.branch ? "chip-btn bordered" : "primary", () => agents.selectThread(p.id, t.id));
  button("Not now", "chip-btn bordered", () => {
    notNow.add(notKey(t));
    notNow = new Set([...notNow].slice(-200));
    localStorage.setItem("scouts-not-now", JSON.stringify([...notNow]));
    host.changed();
  });
  card.append(buttons);
  card.onclick = () => agents.selectThread(p.id, t.id);
  return card;
}

/** A memory line as the rail shows it: no leading date, no "(thread …)" source. */
function factText(line: string): string {
  return line.replace(/^- (\d{4}-\d{2}-\d{2}: )?/, "").replace(/ \((?:thread|from) [^)]*\)$/, "");
}

function clock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

// ---------------------------------------------------------------- check-ins

const DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** "every morning at 8:00", "weekdays at 9:00", "every 2 hours". */
export function scheduleWords(s: Json): string {
  if (!s) return "Off";
  if (s.enabled === false) return "Off";
  const at = s.time ? s.time.replace(/^0/, "") : "";
  if (s.repeat === "every") {
    const m = Number(s.every_minutes) || 60;
    return m % 60 ? `every ${m} minutes` : m === 60 ? "every hour" : `every ${m / 60} hours`;
  }
  if (s.repeat === "weekdays") return `weekdays at ${at}`;
  if (s.repeat === "weekly") return `${DAY[s.weekday ?? 0]}s at ${at}`;
  if (s.repeat === "daily") {
    const h = Number((s.time ?? "0").split(":")[0]);
    return `every ${h < 12 ? "morning" : h < 17 ? "afternoon" : "evening"} at ${at}`;
  }
  return "once";
}

/** When the next check-in is: "in 40 min", "14:00", "8:00 tomorrow", "Mon 9:00". */
function nextWords(ts: number): string {
  const at = new Date(ts * 1000), now = new Date();
  const mins = Math.round((ts * 1000 - now.getTime()) / 60000);
  if (mins < 60) return `in ${Math.max(1, mins)} min`;
  const time = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (at.toDateString() === now.toDateString()) return time;
  if (at.toDateString() === new Date(now.getTime() + 86400000).toDateString()) return `${time} tomorrow`;
  return `${at.toLocaleDateString([], { weekday: "short" })} ${time}`;
}

/** Off, every morning at a time, weekdays, one day a week, or every few hours; `save` gets what POST …/checkins takes, at each change. */
function scheduleEditor(current: Json, save: (body: Json) => void): HTMLElement {
  const box = el("div", "sched-editor");
  const kind = el("select", "sched-kind") as HTMLSelectElement;
  for (const [v, label] of [["off", "Off"], ["daily", "Every day at"], ["weekdays", "Weekdays at"], ["weekly", "Every week on"], ["every", "Every"]]) {
    const o = el("option", "", label) as HTMLOptionElement;
    o.value = v;
    kind.append(o);
  }
  kind.value = current.enabled !== false ? (current.repeat === "once" ? "daily" : current.repeat) : "off";
  const day = el("select", "sched-day") as HTMLSelectElement;
  DAY.forEach((d, i) => {
    const o = el("option", "", d) as HTMLOptionElement;
    o.value = String(i);
    day.append(o);
  });
  day.value = String(current.weekday ?? 0);
  const time = el("input", "sched-time") as HTMLInputElement;
  time.type = "time";
  time.value = current.time ?? "08:00";
  const hours = el("select", "sched-hours") as HTMLSelectElement;
  for (const h of [1, 2, 3, 4, 6, 8, 12]) {
    const o = el("option", "", h === 1 ? "hour" : `${h} hours`) as HTMLOptionElement;
    o.value = String(h * 60);
    hours.append(o);
  }
  hours.value = String(current.every_minutes && [60, 120, 180, 240, 360, 480, 720].includes(current.every_minutes) ? current.every_minutes : 120);
  const body = (): Json => kind.value === "off" ? { repeat: "off" }
    : kind.value === "every" ? { repeat: "every", every_minutes: Number(hours.value) }
    : { repeat: kind.value, time: time.value || "08:00", ...(kind.value === "weekly" ? { weekday: Number(day.value) } : {}) };
  const shown = () => {
    time.hidden = !["daily", "weekdays", "weekly"].includes(kind.value);
    day.hidden = kind.value !== "weekly";
    hours.hidden = kind.value !== "every";
  };
  shown();
  box.append(kind, day, time, hours);
  for (const c of [kind, day, time, hours]) c.addEventListener("change", () => { shown(); save(body()); });
  return box;
}

/** A check-in as a card: when it ran, what it says, how much work there is to review. */
export function checkinCard(c: Json, p: Json): HTMLElement {
  const card = el("div", "report-card checkin-card");
  const head = el("div", "report-head");
  const reviews = Number(c.needs_you) || 0; // the server's older name for it
  head.append(buddy(scoutOf(p), c.text ? "proud" : "waking", 22, { still: true }), el("b", "", c.label || "Report"));
  if (reviews) head.append(el("span", "pill ready", `${reviews} to review`));
  if (c.started) {
    const mins = c.ended ? Math.max(1, Math.round((c.ended - c.started) / 60)) : 0;
    head.append(el("span", "report-when", c.ended ? `${clock(c.started)} – ${clock(c.ended)} · ${mins} min` : clock(c.started)));
  }
  card.append(head);
  if (c.text) {
    const body = markdown(c.text);
    body.classList.add("checkin-body");
    card.append(body);
    const show = el("button", "chip-btn bordered", "Show what I did");
    show.onclick = () => host.showBoard();
    card.append(show);
  } else {
    const going = el("div", "checkin-going dim");
    going.append(el("span", "state running"), el("span", "", "Working…"));
    card.append(going);
  }
  return card;
}

// ---------------------------------------------------------------- report cards

const REPORT = /^(?:Thread (“.+)|(\d+) threads stopped: (.+))$/s;

/** A thread report (the note a report turn shows in the chat) drawn as a card, or null for any other note. */
export function reportCard(text: string, p: Json): HTMLElement | null {
  const m = REPORT.exec(text.trim());
  if (!m) return null;
  const lines = m[1] ? [m[1]] : m[3].split(" · ");
  const reviews = lines.filter((l) => / is ready for review: /.test(l)).length;
  const failed = lines.some((l) => / stopped: /.test(l));
  const card = el("div", "report-card");
  const head = el("div", "report-head");
  head.append(buddy(scoutOf(p), failed ? "worried" : "proud", 22, { still: true }),
    el("b", "", lines.length === 1 ? "Report" : `${lines.length} threads reported`));
  if (reviews) head.append(el("span", "pill ready", `${reviews} to review`));
  card.append(head);
  const list = el("ul", "report-list");
  for (const line of lines) {
    const q = /^“(.+?)” (.*)$/s.exec(line);
    const li = el("li", "");
    if (q) {
      li.append(el("b", "", q[1]), document.createTextNode(" " + q[2]));
      const t = agents.threadsOf(p.id).find((x) => x.title === q[1]);
      if (t) { li.classList.add("linked"); li.onclick = () => agents.selectThread(p.id, t.id); }
    } else li.textContent = line;
    list.append(li);
  }
  card.append(list);
  const show = el("button", "chip-btn bordered", "Show what I did");
  show.onclick = () => host.showBoard();
  card.append(show);
  return card;
}

// ---------------------------------------------------------------- Edit scout, and a scout's name and look

const HUES = [205, 32, 268, 140, 340, 175, 52, 300];

const field = (label: string, ...controls: HTMLElement[]) => {
  const f = el("div", "scout-field");
  f.append(el("label", "", label), ...controls);
  return f;
};

/** A scout's name, colour and look beside its buddy. `look` is what it has now; `change` gets each edit. `draw`
 * shows it again, for a look that came from elsewhere. */
function lookEditor(look: () => Scout, mood: Mood, change: (part: Partial<Scout>) => void) {
  const box = el("div", "scout-who");
  const preview = el("div", "scout-preview");
  const name = el("input", "scout-name-input") as HTMLInputElement;
  name.maxLength = 24;
  name.oninput = () => { change({ name: name.value }); preview.querySelector(".preview-name")!.textContent = name.value || "Scout"; };
  const hueRow = el("div", "hue-row"), traitRow = el("div", "trait-row");
  const draw = () => {
    const s = look();
    if (document.activeElement !== name) name.value = s.name ?? "";
    preview.replaceChildren(buddy({ hue: s.hue, trait: s.trait }, mood, 96, { pokeable: true }), el("div", "preview-name", s.name || "Scout"));
    hueRow.replaceChildren(...HUES.map((h) => {
      const b = el("button", "hue" + (h === s.hue ? " on" : ""));
      b.style.background = `hsl(${h} 85% 60%)`;
      b.title = "Colour";
      b.onclick = () => { change({ hue: h }); draw(); };
      return b;
    }));
    traitRow.replaceChildren(...TRAITS.map((t) => {
      const b = el("button", "trait" + (t === s.trait ? " on" : ""));
      b.append(buddy({ hue: s.hue, trait: t }, "asleep", 34, { still: true }), el("span", "", t));
      b.onclick = () => { change({ trait: t }); draw(); };
      return b;
    }));
  };
  const fields = el("div", "scout-who-fields");
  fields.append(field("Name", name), field("Colour", hueRow), field("Look", traitRow));
  box.append(preview, fields);
  draw();
  return { box, draw };
}

/** The sheet New scout and Edit scout fill: its card, emptied, with a title and a way out. */
function openSheet(title: string, ...classes: string[]) {
  const sheet = document.getElementById("settings")!;
  const card = document.getElementById("settings-card")!;
  card.classList.remove("set-paged");
  card.classList.add("scout-sheet", ...classes);
  const close = () => { sheet.hidden = true; card.classList.remove("scout-sheet", ...classes); };
  const head = el("div", "set-head");
  const x = el("button", "icon-btn");
  x.append(icon("X", 16));
  x.onclick = close;
  head.append(el("h2", "", title), x);
  const body = el("div", "set-body scout-form"), foot = el("div", "scout-foot");
  const error = el("p", "error small");
  error.hidden = true;
  foot.append(error);
  card.replaceChildren(head, body, foot);
  const fail = (text: string) => { error.hidden = false; error.textContent = text; };
  return { body, foot, close, fail, show: () => { sheet.hidden = false; } };
}

/** Edit scout: its task, goal, schedule (when it has one), where it stops, name and look, and what it remembers.
 * A scout stays in its folder. */
function openEdit(p: Json) {
  const { body, foot, close, fail, show } = openSheet("Edit scout");
  let leash: string = p.leash ?? "checkins";
  const look: Scout = { ...scoutOf(p) };

  const task = el("input", "scout-name-input") as HTMLInputElement;
  task.value = taskOf(p);
  task.maxLength = 60;
  const goal = el("textarea", "scout-goal-input") as HTMLTextAreaElement;
  goal.rows = 3;
  goal.placeholder = "What should it work on?";
  goal.value = p.goal ?? "";
  body.append(field("Task", task), field("Goal", goal));

  // The schedule came from the words it was sent with ("every morning"); here it's changed or turned off.
  let schedule: Json | null = null;
  if (p.checkin?.schedule) body.append(field("Schedule", scheduleEditor(p.checkin.schedule, (b) => (schedule = b))));
  body.append(waitSwitch(waits(leash), (on) => (leash = leashOf(on))),
    lookEditor(() => look, "proud", (part) => Object.assign(look, part)).box, field("Remembers", memoryEditor(p)));

  const go = el("button", "primary", "Save") as HTMLButtonElement;
  go.onclick = async () => {
    if (!goal.value.trim()) { fail("Give it a goal first."); goal.focus(); return; }
    go.disabled = true;
    // The task goes only when it was changed here: one left alone follows the goal.
    const title = task.value.trim() !== taskOf(p) ? { title: task.value.trim() } : {};
    try {
      await host.http("POST", "projects", undefined, { id: p.id, goal: goal.value.trim(), ...title,
        scout: { name: look.name?.trim() || undefined, hue: look.hue, trait: look.trait }, settings: { leash } });
      if (schedule) await host.http("POST", `projects/${p.id}/checkins`, undefined, schedule);
      close();
    } catch (e) { fail(String(e)); go.disabled = false; }
  };
  const cancel = el("button", "link", "Cancel");
  cancel.onclick = close;
  foot.append(cancel, go);
  show();
}

// ---------------------------------------------------------------- New scout in one sentence

const QUICK_EXAMPLES = [
  "Find out why the server tests are flaky and fix them",
  "Every weekday at 7, give me the three tech stories worth reading",
  "Watch my homelab and tell me when something looks off, every 2 hours",
  "Bring the dependencies up to date, one tidy PR at a time",
];

/** New scout: say what it should do, and it starts. For one that repeats, when goes in the same words; the server
 * reads the schedule out and says so in the line beneath as you type. Name and look opens in place. */
export function openNew() {
  const { body, foot, close, fail, show } = openSheet("New scout", "quick-sheet");
  let draft: Json | null = null;
  let workdir = "", folderLabel = "", leash = "checkins";
  const look: Partial<Scout> = {}; // what was picked here, over what the server suggests

  const text = el("textarea", "scout-goal-input quick-input") as HTMLTextAreaElement;
  text.rows = 3;
  const example = QUICK_EXAMPLES[Math.floor(Math.random() * QUICK_EXAMPLES.length)];
  text.placeholder = `What should it do? e.g. ${example}`;
  const line = el("p", "quick-line");
  let editor: ReturnType<typeof lookEditor> | null = null;
  const drawLine = () => {
    line.textContent = draft?.goal ? String(draft.words ?? "") : "It starts right away. To repeat it, say when: every morning, weekdays at 9, every 2 hours.";
    editor?.draw();
  };
  let timer = 0, asked = 0;
  const refresh = () => {
    clearTimeout(timer);
    const value = text.value.trim();
    if (!value) { draft = null; drawLine(); return; }
    timer = window.setTimeout(async () => {
      const n = ++asked;
      try {
        const d = await host.http("POST", "scouts/draft", undefined, { text: value });
        if (n === asked) { draft = d; drawLine(); }
      } catch { /* an older server: the button still sends it */ }
    }, 220);
  };
  text.oninput = refresh;
  text.onkeydown = (e) => {
    if (e.key === "Tab" && !e.shiftKey && !text.value) { e.preventDefault(); text.value = example; refresh(); }
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); go.click(); }
  };

  const folder = el("button", "chip-btn bordered folder-pick") as HTMLButtonElement;
  const drawFolder = () => folder.replaceChildren(icon("Folder", 14), el("span", "", folderLabel || "No folder: pick one for code or files"));
  folder.title = "Where it works (optional)";
  folder.onclick = (e) => { e.stopPropagation(); host.pickFolder(folder, (path, label) => { workdir = path; folderLabel = label; drawFolder(); }); };
  drawFolder();
  drawLine();
  body.append(text, line, folder, waitSwitch(true, (on) => (leash = leashOf(on))));

  const more = el("button", "link", "Name and look");
  more.onclick = () => {
    if (editor) { editor.box.remove(); editor = null; return; }
    editor = lookEditor(() => ({ hue: 205, trait: TRAITS[0], ...draft?.scout, ...look }), "curious", (part) => Object.assign(look, part));
    body.append(editor.box);
    editor.box.scrollIntoView({ block: "nearest" });
  };
  const go = el("button", "primary", "Send scout") as HTMLButtonElement;
  go.onclick = async () => {
    const value = text.value.trim();
    if (!value) { fail("Say what it should do first."); text.focus(); return; }
    go.disabled = true;
    try {
      const p = await host.http("POST", "scouts", undefined, { text: value, workdir: workdir || undefined, settings: { leash },
        ...(Object.keys(look).length ? { scout: look } : {}) });
      close();
      host.open(p.id, p);
    } catch (e) { fail(String(e)); go.disabled = false; }
  };
  foot.append(more, go);
  show();
  text.focus();
}

// ---------------------------------------------------------------- To review: every scout's finished work in one place

let inbox: HTMLElement | null = null; // the sheet's list while it's open
let inboxTimer = 0;

/** Something changed that might add to or clear the inbox: fetch it again, once things settle. */
export function inboxChanged() {
  if (!inbox) return;
  clearTimeout(inboxTimer);
  inboxTimer = window.setTimeout(() => void fillInbox(), 300);
}

/** The To review sheet: every scout's finished work (GET /needs), newest first, a row each with Apply when it
 * has a branch. A row opens its scout. */
export function openInbox() {
  const sheet = document.getElementById("settings")!;
  const card = document.getElementById("settings-card")!;
  card.classList.remove("set-paged");
  card.classList.add("scout-sheet", "inbox-sheet");
  const head = el("div", "set-head");
  head.append(el("h2", "", "To review"));
  const x = el("button", "icon-btn");
  x.append(icon("X", 16));
  const close = () => { sheet.hidden = true; inbox = null; card.classList.remove("scout-sheet", "inbox-sheet"); };
  x.onclick = close;
  head.append(x);
  inbox = el("div", "set-body inbox-list");
  inbox.append(el("p", "rail-empty", "Loading…"));
  card.replaceChildren(head, inbox);
  sheet.hidden = false;
  void fillInbox();
}

async function fillInbox() {
  const box = inbox;
  if (!box) return;
  let items: Json[];
  try { items = await host.http("GET", "needs"); } catch (e) { box.replaceChildren(el("p", "error small", String(e))); return; }
  if (box !== inbox) return;
  box.replaceChildren();
  if (!items.length) {
    const empty = el("div", "inbox-empty");
    empty.append(buddy({ hue: 140, trait: "sprout" }, "proud", 64, { still: true }), el("b", "", "Nothing to review"),
      el("span", "dim small", "Your scouts are getting on with it. Finished work lands here."));
    box.append(empty);
    return;
  }
  for (const n of items) box.append(inboxRow(n));
}

/** "15m", "2h", "3d". */
function ago(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))}m` : s < 86400 ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
}

function inboxRow(n: Json): HTMLElement {
  const row = el("div", "inbox-row");
  const open = () => {
    document.getElementById("settings")!.hidden = true;
    inbox = null;
    host.open(n.project);
    setTimeout(() => agents.selectThread(n.project, n.id), 200);
  };
  row.onclick = open;
  row.append(buddy({ hue: n.hue, trait: n.trait }, "proud", 24, { still: true }));
  const text = el("div", "inbox-text");
  const top = el("div", "inbox-lead");
  top.append(el("b", "", `${n.name} finished “${n.title}”`), el("span", "inbox-when", ago(n.at)));
  text.append(top, el("div", "inbox-detail", n.text));
  const actions = el("div", "inbox-actions");
  const error = el("p", "error small");
  error.hidden = true;
  if (n.can_apply) {
    const apply = el("button", "link-btn", "Apply") as HTMLButtonElement;
    apply.onclick = async (e) => {
      e.stopPropagation();
      apply.disabled = true;
      error.hidden = true;
      try {
        agents.onThread(n.project, await host.http("POST", `projects/${n.project}/threads/${n.id}/land`, undefined, {}));
        row.classList.add("done");
        inboxChanged();
      } catch (err) {
        error.hidden = false;
        error.textContent = String(err);
        apply.disabled = false;
      }
    };
    actions.append(apply);
  }
  text.append(actions, error);
  row.append(text);
  return row;
}
