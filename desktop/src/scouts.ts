// Scouts: every project is a scout, someone with a name, a buddy avatar (buddy.ts) and a
// leash, that works on its goal in the background. This module draws the sidebar's Scouts section, a scout's
// header and the New scout and Edit scout sheets (its leash, schedule and memory are in Edit). main.ts owns the
// connection and the chat itself, with the scout's threads in it.

import * as agents from "./agents";
import { Mood, Scout, TRAITS, buddy } from "./buddy";
import { icon } from "./icons";
import { Json, el, placeFixed } from "./render";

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
  /** Show an ordinary chat (what a scout has just been turned into). */
  openChat: (chat: string) => void;
  /** Something the page shows changed (draw the header and the sidebar again). */
  changed: () => void;
}

let host: ScoutsHost;
export let current: string | null = null; // the scout whose page is on screen
const memory = new Map<string, string[]>(); // project → its memory's lines, oldest first
const passing = new Map<string, { mood: Mood; until: number }>(); // the short moods the app plays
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

/** How many threads a scout may run at once, 1 or more as on the phones: the number between a − and a +. */
function threadsStepper(n: number, change: (n: number) => void): HTMLElement {
  const step = el("div", "stepper"), count = el("span", "", `${n}`);
  count.setAttribute("aria-live", "polite");
  const button = (label: string, glyph: string, by: number) => {
    const b = el("button", "", glyph) as HTMLButtonElement;
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.onclick = (e) => { e.stopPropagation(); n += by; count.textContent = `${n}`; limits(); change(n); };
    return b;
  };
  const less = button("Fewer", "−", -1), more = button("More", "+", 1);
  const limits = () => { less.disabled = n <= 1; };
  limits();
  step.append(less, count, more);
  return step;
}

const threadsOf = (p: Json): number => p.settings?.max_threads ?? 3;

function threadsRow(n: number, change: (n: number) => void): HTMLElement {
  const row = el("div", "ask-row threads-row");
  row.append(el("span", "", "Threads at once"), threadsStepper(n, change));
  return row;
}

const unsaved = new Map<string, { n: number; timer: number }>(); // scout → a limit picked in the "+" menu, on its way

/** The same, for the "+" menu in a scout's chat: it saves itself once the clicking stops. */
export function liveThreads(pid: string): HTMLElement | null {
  const p = project(pid);
  if (!p || isRetired(p)) return null;
  return threadsStepper(unsaved.get(pid)?.n ?? threadsOf(p), (n) => {
    clearTimeout(unsaved.get(pid)?.timer);
    const mine = { n, timer: window.setTimeout(async () => {
      try { await host.http("POST", "projects", undefined, { id: pid, settings: { max_threads: n } }); }
      catch (e) { host.toast(`Couldn't change threads at once: ${e}`); }
      if (unsaved.get(pid) === mine) unsaved.delete(pid);
    }, 500) };
    unsaved.set(pid, mine);
  });
}

/** How much finished work a scout has for the user to review. */
function reviewCount(p: Json, threads = agents.threadsOf(p.id)): number {
  if (!agents.waitsForReview(p)) return 0;
  return threads.length ? threads.filter(t => t.state === "ready_for_review").length : p.threads?.ready_for_review ?? 0;
}

/** What a scout is up to, in a word or two, and its colour: `busy` (violet) while it works, `done` (green)
 * when it has work to review or found or landed something, `failed`, or `quiet`. */
export function stateOf(p: Json): [string, string] {
  if (isRetired(p)) return ["retired", "quiet"];
  if (agents.disconnected()) return ["Reconnecting…", "quiet"];
  if (p.status === "paused") return ["Paused", "quiet"];
  if (p.retry_at) return ["Coordinator paused · usage limit", "quiet"];
  const threads = agents.threadsOf(p.id);
  const reviews = reviewCount(p, threads);
  const running = threads.some(t => (t.state === "working" || t.state === "landing") && !t.paused && !t.queued);
  if (running || host.chatOf(p)?.busy || p.checkin?.running || (!threads.length && p.threads?.working))
    return [reviews ? 'Working · ' + reviews + ' to review' : "Working", "busy"];
  if (threads.some(t => t.state === "ready_for_review" && /conflict/i.test(t.note || "")))
    return ["Blocked · merge conflict", "failed"];
  if (reviews) return [reviews + " to review", "done"];
  if (threads.some(t => t.retry_at && t.state === "working")) return ["Paused · usage limit", "quiet"];
  if (threads.some(t => t.state === "ready_for_review")) return ["With scout", "busy"];
  const latest = threads[0];
  if (latest?.queued || latest?.paused) return [latest.paused ? "Paused" : "Queued", "quiet"];
  if (latest?.state === "idle" && /^stopped by /i.test(latest.error)) return ["Stopped", "quiet"];
  if (latest?.state === "idle" && (latest.error || ["failed", "blocked"].includes(latest.last_result?.status))) {
    const reason = [latest.error, latest.last_result?.summary, latest.question].join(" ");
    if (/usage limit|rate limit|hour limit|weekly limit|quota|out of credits/i.test(reason)) return ["Paused · usage limit", "quiet"];
    if (/merge conflict|conflict.*merg/i.test(reason)) return ["Blocked · merge conflict", "failed"];
    return ["Blocked", "failed"];
  }
  if (p.checkin?.schedule?.next_run) return [nextWords(p.checkin.schedule.next_run), "quiet"];
  if (threads.length && threads.every(t => t.state === "resolved") && threads.some(t => t.landed))
    return ["Done", "done"];
  return ["Idle", "quiet"];
}

/** Whether Run now has something to do: it's neither working (its chat or a thread), paused nor retired. */
export function canRun(p: Json): boolean {
  return !isRetired(p) && p.status !== "paused" && !host.chatOf(p)?.busy && !p.checkin?.running
    && !p.threads?.working && !p.threads?.landing;
}

// ---------------------------------------------------------------- events from main.ts

/** A line went into a project's activity log: a finish makes the buddy cheer. */
export function onActivity(pid: string, event: Json) {
  if (["ready", "finished", "landed"].includes(event.kind)) play(pid, "found_it", 4);
}

/** A check-in began (the buddy wakes up) or ended. */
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
  const goal = el("p", "scout-goal", [nameOf(p), !gone && p.status !== "paused" && stateOf(p)[0], p.goal !== taskOf(p) && p.goal].filter(Boolean).join(" · "));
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
  box.append(text);
  if (canRun(p)) {
    const run = el("button", "chip-btn bordered run-now", "Run now") as HTMLButtonElement;
    run.title = "Set it to work on its goal now";
    run.onclick = async () => {
      run.disabled = true;
      if (!(await post(`projects/${p.id}/checkin`))) run.disabled = false;
    };
    box.append(run);
  }
  box.append(more);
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
  const ask = (glyph: "Archive" | "Trash2" | "MessageSquare", label: string, question: string, verb: string, doing: string, run: () => Promise<unknown>) => {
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
  // A scout is a chat with a goal, a schedule and agents, all of which an ordinary chat has too: it can become one.
  if (!isRetired(p)) ask("MessageSquare", "Turn into a chat",
    `Turn ${nameOf(p)} into a normal chat? Its conversation, its schedule and its work come along, and the scout itself is gone. It can't be turned back.`,
    "Turn into a chat", "Moving…", async () => {
      const done = await post(`projects/${p.id}/to_chat`);
      if (done?.chat?.chat) { host.toast(`${taskOf(p)} is a chat now`); host.openChat(done.chat.chat); }
    });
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

/** A memory line as Edit scout shows it: no leading date, no "(thread …)" source. */
function factText(line: string): string {
  return line.replace(/^- (\d{4}-\d{2}-\d{2}: )?/, "").replace(/ \((?:thread|from) [^)]*\)$/, "");
}

// ---------------------------------------------------------------- check-ins

/** When the next check-in is: "in 40 min", "2:00 PM", "8:00 AM tomorrow", "Mon 9:00 AM". */
function nextWords(ts: number): string {
  const at = new Date(ts * 1000), now = new Date();
  const mins = Math.round((ts * 1000 - now.getTime()) / 60000);
  if (mins < 60) return `in ${Math.max(1, mins)} min`;
  const time = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (at.toDateString() === now.toDateString()) return time;
  if (at.toDateString() === new Date(now.getTime() + 86400000).toDateString()) return `${time} tomorrow`;
  return `${at.toLocaleDateString([], { weekday: "short" })} ${time}`;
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

/** The order models are added is the order tried. An empty override inherits the shared list. */
function backupEditor(p: Json) {
  const box = document.createElement("details");
  box.append(el("summary", "", "Backup models"));
  let override = p.settings?.scout_backups ?? "";
  let shared = "", original = "";
  let loaded = false;
  box.ontoggle = async () => {
    if (!box.open || loaded) return;
    loaded = true;
    try {
      const [defaults, saved] = await Promise.all([host.http("GET", "defaults"), host.http("GET", "scout-backups")]);
      original = shared = saved.models || "";
      const models = new Map<string, string>();
      for (const tab of defaults.tabs) for (const m of tab.models) models.set(m.id, tab.tab + " / " + m.label);
      box.append(el("p", "dim small", "On a usage limit, the next available provider receives the handoff. Add backups in priority order."));
      function choices(label: string, value: string, change: (value: string) => void, local: boolean) {
        const list = el("div");
        box.append(el("strong", "small", label), list);
        function draw() {
          list.replaceChildren();
          const ids = value && value !== "off" ? value.split(",") : [];
          for (const id of ids) {
            const remove = el("button", "chip-btn bordered", (models.get(id) || id) + " ×");
            remove.title = "Remove backup";
            remove.onclick = () => {
              value = ids.filter(x => x !== id).join(",");
              change(value);
              draw();
            };
            list.append(remove);
          }
          const select = document.createElement("select");
          select.className = "model-choice";
          select.add(new Option(ids.length ? "Add backup" : local ? "Use shared backups" : "Off", ""));
          if (local) select.add(new Option("Off for this scout", "off"));
          for (const [id, name] of models) if (!ids.includes(id)) select.add(new Option(name, id));
          if (value === "off") select.value = "off";
          select.onchange = () => {
            value = select.value === "off" ? "off" : [...ids, select.value].filter(Boolean).join(",");
            change(value);
            draw();
          };
          list.append(select);
        }
        draw();
      }
      choices("All scouts", shared, value => shared = value, false);
      choices("This scout", override, value => override = value, true);
    } catch (e) { loaded = false; host.toast(String(e)); }
  };
  return { box, async save() {
    if (shared !== original) {
      await host.http("POST", "scout-backups", undefined, { models: shared });
      original = shared;
    }
    return override === (p.settings?.scout_backups ?? "") ? {} : { scout_backups: override };
  } };
}

/** Edit scout: its task, goal (with when it runs), where it stops, name and look, and what it remembers.
 * A scout stays in its folder. */
function openEdit(p: Json) {
  const { body, foot, close, fail, show } = openSheet("Edit scout");
  let leash: string = p.leash ?? "checkins";
  const limit = threadsOf(p);
  let threads = limit;
  const look: Scout = { ...scoutOf(p) };

  const task = el("input", "scout-name-input") as HTMLInputElement;
  task.value = taskOf(p);
  task.maxLength = 60;
  const goal = el("textarea", "scout-goal-input") as HTMLTextAreaElement;
  goal.rows = 3;
  goal.placeholder = "What should it work on?";
  goal.value = p.brief ?? p.goal ?? "";
  body.append(field("Task", task), field("Goal", goal));

  // When it runs is in the goal's own words, read as they're typed; an older server keeps the two apart.
  const said: string = p.brief ?? p.goal ?? "";
  if (p.brief != null) {
    const line = el("p", "quick-line");
    const refresh = readsWhen(goal, (d) => { line.textContent = d?.goal ? String(d.words ?? "") : ""; });
    goal.oninput = refresh;
    goal.after(line);
    refresh();
  }
  const backups = backupEditor(p);
  body.append(waitSwitch(waits(leash), (on) => (leash = leashOf(on))), threadsRow(limit, (n) => (threads = n)),
    backups.box, lookEditor(() => look, "proud", (part) => Object.assign(look, part)).box, field("Remembers", memoryEditor(p)));

  const go = el("button", "primary", "Save") as HTMLButtonElement;
  go.onclick = async () => {
    if (!goal.value.trim()) { fail("Give it a goal first."); goal.focus(); return; }
    go.disabled = true;
    // The task goes only when it was changed here: one left alone follows the goal.
    const title = task.value.trim() !== taskOf(p) ? { title: task.value.trim() } : {};
    const words = goal.value.trim() === said.trim() ? {} : { [p.brief != null ? "brief" : "goal"]: goal.value.trim() };
    try {
      await host.http("POST", "projects", undefined, { id: p.id, ...words, ...title,
        scout: { name: look.name?.trim() || undefined, hue: look.hue, trait: look.trait },
        settings: { leash, ...await backups.save(), ...(threads !== limit ? { max_threads: threads } : {}) } });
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

/** Asks the server what it makes of the words in `text`, a moment after each change, schedule and all (null: empty). */
function readsWhen(text: HTMLTextAreaElement, show: (draft: Json | null) => void): () => void {
  let timer = 0, asked = 0;
  return () => {
    clearTimeout(timer);
    const value = text.value.trim(), n = ++asked;
    if (!value) { show(null); return; }
    timer = window.setTimeout(async () => {
      try {
        const d = await host.http("POST", "scouts/draft", undefined, { text: value });
        if (n === asked) show(d);
      } catch { /* an older server: the button still sends it */ }
    }, 220);
  };
}

/** New scout: say what it should do. It waits for Run now; for one that repeats, when goes in the same words: the
 * server reads the schedule out and says so in the line beneath as you type. Name and look opens in place. */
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
    line.textContent = draft?.goal ? String(draft.words ?? "") : "It runs when you start it. To repeat it, say when: every morning, weekdays at 9, every 2 hours.";
    editor?.draw();
  };
  const refresh = readsWhen(text, (d) => { draft = d; drawLine(); });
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
  const go = el("button", "primary", "Create scout") as HTMLButtonElement;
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

/** The To review sheet: every scout's finished work (GET /needs), newest first, a row each with Merge when it
 * has a branch. A row opens its scout, where the same work waits in the chat. */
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
  inbox.append(el("p", "dim small", "Loading…"));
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
  };
  row.onclick = open;
  row.append(buddy({ hue: n.hue, trait: n.trait }, "proud", 24, { still: true }));
  const text = el("div", "inbox-text");
  const top = el("div", "inbox-lead");
  top.append(el("b", "", `${n.name} finished “${n.title}”`), el("span", "inbox-when", ago(n.at)));
  text.append(top, el("div", "inbox-detail", n.text));
  const actions = el("div", "inbox-actions");
  if (n.can_apply && agents.waitsForReview(project(n.project))) {
    const apply = el("button", "link-btn", "Merge") as HTMLButtonElement;
    apply.onclick = async (e) => {
      e.stopPropagation();
      apply.disabled = true;
      apply.textContent = "Merging…";
      if (await agents.finishReview(n, "land")) {
        row.classList.add("done");
        inboxChanged();
      } else {
        apply.textContent = "Merge";
        apply.disabled = false;
      }
    };
    actions.append(apply);
  }
  text.append(actions);
  row.append(text);
  return row;
}
