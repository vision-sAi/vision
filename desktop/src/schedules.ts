// The Coming up page: reminders and scheduled prompts (GET /scheduled) of every computer that can be reached, each with when
// it next runs and how it repeats, Run now, a switch to pause it and Cancel; and a short form for a new one, in a chat that is
// open or in one of its own. An older server still lists its scouts' check-ins (kind `checkin`): they're left out here.
// main.ts hands in `scheduled` frames.

import type { Source } from "./http";
import { icon } from "./icons";
import { Json, el } from "./render";
import { toggle } from "./settings/ui";

export interface SchedulesHost {
  /** The computers that can be reached, the one in use first. */
  sources: () => Source[];
  toast: (text: string) => void;
  /** Chats a prompt can be sent into on the computer at this address, newest first. */
  chats: (url: string) => Json[];
  /** The chat that was on screen last, the form's first pick. */
  active: () => string | null;
  openChat: (chat: string, url: string) => void;
  /** The list changed (the header's count). */
  changed: () => void;
}

/** A reminder or a prompt, and the computer it runs on. */
interface Task { on: Source; t: Json }

let host: SchedulesHost;
let tasks: Task[] | null = null;  // null: not loaded yet
let error = "";
let loading = 0;
let root: HTMLElement | null = null;
let refreshForm = () => {};  // the form's chat list again, as the chats stand now

export function setHost(h: SchedulesHost) {
  host = h;
}

const shown = (): Task[] => (tasks ?? []).filter(({ t }) => t.kind !== "checkin");

/** "2 reminders · 1 scheduled prompt", for the page's header. */
export function summary(): string {
  const list = shown();
  if (!tasks) return "";
  const r = list.filter(({ t }) => t.kind === "reminder").length, p = list.length - r;
  if (!list.length) return "Nothing coming up";
  return [r && `${r} reminder${r === 1 ? "" : "s"}`, p && `${p} scheduled prompt${p === 1 ? "" : "s"}`].filter(Boolean).join(" · ");
}

export async function load() {
  const mine = ++loading;
  let no = "";
  const lists = await Promise.all(host.sources().map((on) => on.http("GET", "scheduled").then((l: Json[]) => l.map((t) => ({ on, t })), (e) => { no = String(e); return null; })));
  if (mine !== loading) return;
  const came = lists.filter((l) => l !== null);
  if (came.length) tasks = came.flat();  // (one that gave no answer just now has nothing in the list)
  error = came.length ? "" : no || "No computer can be reached.";
  host.changed();
  redraw();
}

/** A `scheduled` frame: something was added, changed, ran or went. */
export function onScheduled() {
  if (root?.isConnected && !root.hidden) void load();
  else tasks = null;  // read again when the page next opens
}

function redraw() {
  if (root?.isConnected && !root.hidden) draw(root);
}

export function draw(box: HTMLElement) {
  root = box;
  let page = box.querySelector<HTMLElement>(".sched-page");
  if (!page) {
    // The form is made once and kept, so a frame arriving doesn't clear what's being typed; the lists redraw.
    page = el("div", "sched-page");
    page.append(newForm(), el("div", "sched-groups"));
    box.replaceChildren(page);
  }
  refreshForm();
  const groups = page.querySelector<HTMLElement>(".sched-groups")!;
  groups.replaceChildren();
  if (!tasks) {
    groups.append(el("p", "dim small sched-loading", error ? `Couldn't load what's coming up: ${error}` : "Loading…"));
    return;
  }
  const list = shown();
  if (!list.length) {
    const empty = el("div", "board-empty");
    empty.append(icon("Clock", 28), el("h3", "", "Nothing coming up"),
      el("p", "dim", "Ask in a chat (“remind me at six”, “every morning at 7, check the build”) or add one above, and it shows here."));
    groups.append(empty);
    return;
  }
  const order = ({ t: a }: Task, { t: b }: Task) => Number(!a.enabled) - Number(!b.enabled) || (a.next_run ?? Infinity) - (b.next_run ?? Infinity);
  const group = (title: string, items: Task[]) => {
    if (!items.length) return;
    const section = el("section", "sched-group");
    const head = el("div", "lane-head");
    head.append(el("h3", "", title), el("span", "lane-count", String(items.length)));
    const rows = el("div", "sched-list");
    for (const t of [...items].sort(order)) rows.append(row(t));
    section.append(head, rows);
    groups.append(section);
  };
  group("Reminders", list.filter(({ t }) => t.kind === "reminder"));
  group("Scheduled prompts", list.filter(({ t }) => t.kind !== "reminder"));
  groups.append(el("p", "dim small sched-foot", "These run while Vision is on, by the clock of the computer it runs on. A prompt missed while that computer slept runs once when it wakes."));
}

function row({ on, t }: Task): HTMLElement {
  const reminder = t.kind === "reminder";
  const r = el("div", "sched-row sched-item" + (t.enabled ? "" : " off"));
  r.dataset.id = t.id;
  const mark = el("span", "sched-mark");
  mark.append(icon(reminder ? "Bell" : "Clock", 15));
  const text = el("div", "sched-text");
  const chat = t.chat ? host.chats(on.url).find((c) => c.chat === t.chat) : undefined;
  const where = reminder ? "" : chat ? `in “${chat.title || "a chat"}”` : "in a chat of its own";
  const how = [reminder ? "Reminder" : "", repeatText(t), where, on.name].filter(Boolean).join(" · ");
  text.append(el("div", "sched-title", t.title || t.prompt), el("div", "dim small", how));
  if (t.enabled && t.next_run) text.append(el("div", "small sched-next", `Next ${nextText(t.next_run)}`));
  else text.append(el("div", "small sched-next dim", t.enabled || (t.repeat === "once" && t.last_run) ? "Done" : "Paused"));
  const run = el("button", "chip-btn bordered sched-run", "Run now");
  run.title = reminder ? "Send the reminder now" : "Run it now, whatever its schedule";
  run.onclick = async () => {
    try {
      const res = await on.http("POST", `scheduled/${t.id}/run`);
      if (res?.chat && !reminder) host.openChat(res.chat, on.url);
      await load();
    } catch (e) { host.toast(String(e)); }
  };
  const onoff = toggle(!!t.enabled, async (enabled) => {
    try { await on.http("POST", "scheduled", undefined, { ...t, enabled }); await load(); } catch (e) { host.toast(String(e)); redraw(); }
  }, `sched:${t.id}`);
  onoff.setAttribute("aria-label", t.title || t.prompt);
  onoff.title = t.enabled ? "On: switch off to pause it" : "Paused: switch on to resume it";
  const cancel = el("button", "chip-btn bordered danger sched-cancel", "Cancel");
  cancel.title = t.repeat === "once" ? "Cancel it" : "Cancel it, and every time after";
  cancel.onclick = async () => {
    try { await on.http("DELETE", `scheduled/${t.id}`); tasks = (tasks ?? []).filter((x) => x.t.id !== t.id); redraw(); host.changed(); await load(); }
    catch (e) { host.toast(String(e)); }
  };
  r.append(mark, text, run, onoff, cancel);
  return r;
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]; // the server's weekday: Monday = 0

/** "Every day at 8:30 AM", "Weekdays at 7:00 AM", "Sundays at 6:00 PM", "Once, Oct 26 at 9:00 AM", "Every 2 hours". */
export function repeatText(t: Json): string {
  const at = clockText(t.time ?? "");
  switch (t.repeat) {
    case "daily": return `Every day at ${at}`;
    case "weekdays": return `Weekdays at ${at}`;
    case "weekly": return `${DAYS[(t.weekday ?? 0) % 7]}s at ${at}`;
    case "every": {
      const m = t.every_minutes ?? 60;
      const often = m % 60 ? `Every ${m} minutes` : m === 60 ? "Every hour" : `Every ${m / 60} hours`;
      return !t.from ? often : t.until ? `${often}, ${clockText(t.from)} to ${clockText(t.until)}` : `${often}, from ${clockText(t.from)}`;
    }
    default: {
      const d = t.date ? new Date(`${t.date}T00:00`) : null;
      return d && !isNaN(+d) ? `Once, ${d.toLocaleDateString([], { month: "short", day: "numeric" })} at ${at}` : `Once at ${at}`;
    }
  }
}

/** "today at 6:00 PM, in 2 hours", "tomorrow at 7:00 AM", "Mon, Nov 3 at 8:30 AM". */
export function nextText(ts: number): string {
  const at = new Date(ts * 1000);
  const now = new Date();
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const clock = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const mins = Math.round((ts - now.getTime() / 1000) / 60), hours = Math.round(mins / 60);
  const soon = mins < 1 ? "now" : mins < 60 ? `in ${mins} min` : mins < 6 * 60 ? `in ${hours} hour${hours === 1 ? "" : "s"}` : "";
  if (at.toDateString() === now.toDateString()) return `today at ${clock}${soon ? `, ${soon}` : ""}`;
  if (at.toDateString() === tomorrow.toDateString()) return `tomorrow at ${clock}${soon ? `, ${soon}` : ""}`;
  return `${at.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })} at ${clock}`;
}

function clockText(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return hhmm;
  return new Date(2000, 0, 1, h, m).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** The short form at the top: the words, a reminder or a prompt for a chat, and when. */
function newForm(): HTMLElement {
  const box = el("form", "sched-new");
  let kind: "reminder" | "task" = "reminder";
  const words = el("input", "sched-words") as HTMLInputElement;
  words.autocomplete = "off";
  const kinds = el("div", "segmented sched-kinds");
  const reminderBtn = el("button", "on", "Reminder") as HTMLButtonElement;
  const promptBtn = el("button", "", "Prompt") as HTMLButtonElement;
  reminderBtn.type = promptBtn.type = "button";
  reminderBtn.title = "The words come back to you as they are, as a notification";
  promptBtn.title = "Vision gets the words as a message in a chat, and answers";
  kinds.append(reminderBtn, promptBtn);

  const repeat = el("select", "sched-repeat") as HTMLSelectElement;
  for (const [v, label] of [["once", "Once"], ["daily", "Every day"], ["weekdays", "Weekdays"], ["weekly", "Every week"]]) {
    const o = el("option", "", label) as HTMLOptionElement;
    o.value = v;
    repeat.append(o);
  }
  // Today, tomorrow and the five days after for a one-off; the day of the week for a weekly one.
  const day = el("select", "sched-day") as HTMLSelectElement;
  const time = el("input", "sched-time") as HTMLInputElement;
  time.type = "time";
  const soon = new Date(Date.now() + 3600 * 1000);
  time.value = `${String(soon.getHours()).padStart(2, "0")}:00`;
  // Where there are several computers: the one that keeps it and, for a prompt, whose chat it is.
  const where = el("select", "sched-on") as HTMLSelectElement;
  where.setAttribute("aria-label", "Computer");
  const chat = el("select", "sched-chat") as HTMLSelectElement;
  const add = el("button", "primary sched-add", "Add") as HTMLButtonElement;
  add.type = "submit";
  const hint = el("p", "dim small sched-hint");

  const fillDays = () => {
    const was = day.value;
    day.replaceChildren();
    if (repeat.value === "weekly") {
      DAYS.forEach((d, i) => { const o = el("option", "", d) as HTMLOptionElement; o.value = String(i); day.append(o); });
      day.value = was && !was.includes("-") ? was : String((new Date().getDay() + 6) % 7);
    } else {
      for (let i = 0; i < 7; i++) {
        const d = new Date();
        d.setDate(d.getDate() + i);
        const o = el("option", "", i === 0 ? "Today" : i === 1 ? "Tomorrow" : d.toLocaleDateString([], { weekday: "long" })) as HTMLOptionElement;
        o.value = iso(d);
        day.append(o);
      }
      if (was.includes("-") && [...day.options].some((o) => o.value === was)) day.value = was;
    }
  };
  let picked: string | null = null;  // the chat chosen here ("": one of its own); until then, the one last on screen
  let on: Source;  // …as picked there; until then the one in use
  const fillWhere = () => {
    const all = host.sources(), was = where.value;
    on = all.find((s) => s.url === was) ?? all[0];
    where.replaceChildren(...all.map((s) => { const o = el("option", "", `on ${s.name}`) as HTMLOptionElement; o.value = s.url; return o; }));
    if (on) where.value = on.url;
    where.hidden = all.length < 2;
  };
  const fillChats = () => {
    const was = picked ?? host.active() ?? "";
    chat.replaceChildren();
    for (const c of host.chats(on?.url ?? "")) {
      const o = el("option", "", `in ${c.title || "New chat"}`) as HTMLOptionElement;
      o.value = c.chat;
      chat.append(o);
    }
    const own = el("option", "", "in a chat of its own") as HTMLOptionElement;  // one is opened for it the first time it runs
    own.value = "";
    chat.append(own);
    chat.value = [...chat.options].some((o) => o.value === was) ? was : chat.options[0].value;
  };
  const sync = () => {
    reminderBtn.classList.toggle("on", kind === "reminder");
    promptBtn.classList.toggle("on", kind === "task");
    words.placeholder = kind === "reminder" ? "Remind me to…" : "What should Vision do?";
    day.hidden = !["once", "weekly"].includes(repeat.value);
    fillWhere();
    if (kind === "task") fillChats();
    chat.hidden = kind !== "task";
    const back = on && !where.hidden ? `here, and on a phone that is paired with ${on.name}` : "a notification here and on your phone";
    hint.textContent = kind === "reminder"
      ? `Comes back to you as it is: ${back}.`
      : chat.value ? "Sent to Vision as a message in that chat, which answers it." : "Vision opens a chat for it the first time it runs, and it keeps to that one.";
    add.disabled = !words.value.trim();
  };
  reminderBtn.onclick = () => { kind = "reminder"; sync(); };
  promptBtn.onclick = () => { kind = "task"; sync(); };
  repeat.onchange = () => { fillDays(); sync(); };
  chat.onchange = () => { picked = chat.value; sync(); };
  where.onchange = () => { picked = null; sync(); };
  words.addEventListener("input", sync);
  fillDays();
  day.value = iso(soon);  // tomorrow, when the next hour is past midnight
  sync();
  refreshForm = sync;

  box.onsubmit = async (e) => {
    e.preventDefault();
    const text = words.value.trim();
    if (!text) return;
    if (repeat.value === "once" && day.value === iso(new Date()) && time.value && time.value <= new Date().toTimeString().slice(0, 5)) {
      host.toast("That time has already gone today.");
      return;
    }
    const body: Json = { prompt: text, kind, repeat: repeat.value, time: time.value || "09:00", enabled: true };
    if (repeat.value === "once") body.date = day.value;
    if (repeat.value === "weekly") body.weekday = Number(day.value);
    if (kind === "task" && chat.value) body.chat = chat.value;
    if (!on) { host.toast("No computer can be reached right now."); return; }
    add.disabled = true;
    try {
      await on.http("POST", "scheduled", undefined, body);
      words.value = "";
      await load();
    } catch (err) {
      host.toast(String(err));
    }
    sync();
  };

  const line = el("div", "sched-when");
  line.append(kinds, repeat, day, el("span", "dim small", "at"), time, where, chat, add);
  box.append(words, line, hint);
  return box;
}
