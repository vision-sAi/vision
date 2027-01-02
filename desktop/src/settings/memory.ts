// Memory: what Vision keeps between conversations (memory.py on the computer), like the phone's Memory
// screen. The profile (MEMORY.md) is part of every conversation; each area is a topic file read when a
// conversation touches it. Every fact can be reworded in place or forgotten, and the search box looks
// through all of them at once.

import { ago } from "../agents";
import { icon } from "../icons";
import { Json, el } from "../render";
import type { Page, SettingsHost } from "./index";
import { add, button, section } from "./ui";

let host: SettingsHost;
let content: HTMLElement;
let topics: Json[] = [];         // the area files, from the last full listing
let opened: string | null = null; // the area being read, null for the overview
let query = "";
let drawn = 0;                    // the newest draw; an older one that answers late is dropped

export const page: Page = {
  id: "memory",
  label: "Memory",
  icon: "Brain",
  words: "remember facts about you profile",
  closed: true,
  lead: (h) => `What Vision knows about you and your work, kept on ${h.machine() || "this computer"}. Change or forget any of it.`,
  build(body, h) {
    if (host && (host.http !== h.http || host.machine() !== h.machine())) { opened = null; query = ""; topics = []; }  // another computer's
    host = h;
    const search = el("label", "set-find mem-search");
    const input = el("input") as HTMLInputElement;
    input.type = "search";
    input.placeholder = "Search memory";
    input.setAttribute("aria-label", "Search memory");
    input.value = query;
    search.append(icon("Search", 17), input);
    let wait = 0;
    input.oninput = () => {
      clearTimeout(wait);
      wait = window.setTimeout(() => { query = input.value.trim(); draw(); }, 200);
    };
    input.onkeydown = (e) => { if (e.key === "Escape" && input.value) { e.stopPropagation(); input.value = ""; query = ""; draw(); } };
    content = el("div", "mem");
    body.append(search, content);
    return draw();
  },
};

/** Draw what is asked for now: search hits, one area, or the overview. */
async function draw() {
  const n = ++drawn;
  try {
    if (query) {
      const r = await host.http("GET", "memory", { q: query });
      if (n === drawn) drawHits(r.facts ?? []);
    } else if (opened !== null) {
      const r = await host.http("GET", "memory", { topic: opened });
      if (n === drawn) drawTopic(opened, r.facts ?? []);
    } else {
      const r = await host.http("GET", "memory");
      topics = r.topics ?? [];
      if (n === drawn) drawOverview(r);
    }
  } catch (err) {
    if (n !== drawn) return;
    const again = button("Try again", () => void draw());
    const box = el("div", "mem-empty");
    box.append(el("b", "", "Couldn't load memory"), el("span", "", String(err)), again);
    content.replaceChildren(box);
  }
}

function drawOverview(r: Json) {
  const parts = [titled("You", "Part of every conversation.", facts(r.facts ?? [], "", "Nothing here yet. Vision adds what it learns about you, or add a fact yourself."))];
  if (topics.length) {
    parts.push(titled("Areas", "Read when a conversation touches them.", ...topics.map((t) => {
      const row = el("button", "set-cell mem-topic");
      row.dataset.topic = t.name;
      const text = el("div", "mem-topic-text");
      text.append(el("div", "mem-topic-title", title(t.name, t.about)));
      if (t.about) text.append(el("div", "dim small", blurb(t.name, t.about)));
      const meta = el("span", "dim small", `${t.count} ${t.count === 1 ? "fact" : "facts"}`);
      if (t.updated) meta.title = `Updated ${ago(t.updated)}`;
      row.append(text, meta, icon("ChevronRight", 18));
      row.onclick = () => { opened = t.name; void draw().then(() => content.querySelector<HTMLElement>(".mem-back")?.focus({ preventScroll: true })); };
      return row;
    })));
  }
  content.replaceChildren(...parts);
}

function drawTopic(name: string, all: Json[]) {
  const about = topics.find((t) => t.name === name)?.about ?? "";
  const back = button("All memory", () => {
    opened = null;
    void draw().then(() => content.querySelector<HTMLElement>(`[data-topic="${CSS.escape(name)}"]`)?.focus({ preventScroll: true }));
  }, { icon: "ChevronLeft", cls: "chip-btn mem-back" });
  content.replaceChildren(back, titled(title(name, about), about ? blurb(name, about) : "", facts(all, name, "Nothing here yet.")));
}

function drawHits(hits: Json[]) {
  if (!hits.length) {
    const box = el("div", "mem-empty");
    box.setAttribute("role", "status");
    box.append(el("span", "", `Nothing in memory mentions “${query}”.`));
    content.replaceChildren(box);
    return;
  }
  content.replaceChildren(titled(`${hits.length} ${hits.length === 1 ? "fact" : "facts"} found`, "", facts(hits, null, "")));
}

/** A section with a line under its title that says when what is in it is read. */
function titled(name: string, hint: string, ...rows: HTMLElement[]): HTMLElement {
  const box = section(name);
  if (hint) box.append(el("div", "dim small set-hint", hint));
  add(box, ...rows);
  return box;
}

/** The facts of one file (or those found, `topic` null), and a way to add another where there is a file for it. */
function facts(all: Json[], topic: string | null, empty: string): HTMLElement {
  const cell = el("div", "set-cell");
  cell.append(factList(all, topic, empty));
  if (topic !== null) cell.append(adder(topic));
  return cell;
}

/** Facts in a list: click one to reword it, the bin forgets it. `topic` null: search hits, each saying
 *  which file it is in. */
function factList(facts: Json[], topic: string | null, empty: string): HTMLElement {
  const list = el("div", "mem-facts");
  for (const f of facts) list.append(factRow(f, topic ?? f.topic ?? "", topic === null));
  if (!facts.length && empty) list.append(el("p", "dim small mem-none", empty));
  return list;
}

function factRow(f: Json, topic: string, where: boolean): HTMLElement {
  const row = el("div", "mem-fact");
  row.dataset.line = f.line;
  const text = el("div", "mem-text", f.text);
  text.title = "Click to edit";
  const side = el("div", "mem-side");
  if (where) {
    const file = el("button", "mem-file", topic ? title(topic, topics.find((t) => t.name === topic)?.about ?? "") : "Profile");
    file.title = "Open this file";
    file.onclick = () => { opened = topic || null; clearSearch(); draw(); };
    side.append(file);
  }
  if (f.date) side.append(el("span", "dim small mem-date", day(f.date)));
  const act = (name: string, glyph: "Pencil" | "Trash2", cls = "") => {
    const b = el("button", `icon-btn mem-act${cls}`) as HTMLButtonElement;
    b.title = name;
    b.setAttribute("aria-label", `${name}: ${f.text}`);
    b.append(icon(glyph, 15));
    return b;
  };
  const edit = act("Edit", "Pencil"), forget = act("Forget", "Trash2", " mem-forget");
  side.append(edit, forget);
  row.append(text, side);

  const start = () => editor(text, f.text, async (words) => {
    if (words === f.text) return true;
    return ok(host.http("POST", "memory/edit", undefined, { line: f.line, text: words, topic }));
  });
  text.onclick = start;
  edit.onclick = start;
  forget.onclick = async () => {
    forget.disabled = true;
    if (await ok(host.http("POST", "memory/forget", undefined, { line: f.line, topic }))) draw();
    else forget.disabled = false;
  };
  return row;
}

/** "Add a fact", which opens a box at the foot of the list; Return saves and leaves it open for the next. */
function adder(topic: string): HTMLElement {
  const b = button("Add a fact", () => {
    const slot = el("div", "mem-text");
    const row = el("div", "mem-fact adding");
    row.append(slot);
    b.replaceWith(row);
    editor(slot, "", async (words, more) => {
      if (!(await ok(host.http("POST", "memory", undefined, { fact: words, topic })))) return false;
      await draw();
      if (more) (content.querySelector(".mem-add") as HTMLElement | null)?.click();
      return true;
    }, () => void draw().then(() => content.querySelector<HTMLElement>(".mem-add")?.focus({ preventScroll: true })));
  }, { icon: "Plus", cls: "chip-btn mem-add" });
  return b;
}

/** Turn `slot` into a text box holding `start`. Return or clicking away saves (`save` says whether it took;
 *  `more` is true after Return), Escape or an empty box puts things back. */
function editor(slot: HTMLElement, start: string, save: (words: string, more: boolean) => Promise<boolean>, cancel?: () => void) {
  if (slot.querySelector("textarea")) return;
  const box = el("textarea", "mem-edit") as HTMLTextAreaElement;
  box.rows = 1;
  box.value = start;
  box.placeholder = "Something Vision should remember";
  box.setAttribute("aria-label", start ? "Reword this fact" : "New fact");
  const fit = () => { box.style.height = "auto"; box.style.height = `${box.scrollHeight}px`; };
  const old = slot.textContent ?? "";
  slot.replaceChildren(box);
  slot.classList.add("editing");
  let busy = false;
  const putBack = () => { if (cancel) cancel(); else { slot.classList.remove("editing"); slot.textContent = old; } };
  const commit = async (more: boolean) => {
    const words = box.value.replace(/\s+/g, " ").trim();
    if (busy) return;
    if (!words) return putBack();
    busy = true;
    if (await save(words, more)) { if (words === start) putBack(); else if (!cancel) draw(); }
    else { busy = false; box.focus(); }
  };
  box.oninput = fit;
  box.onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); commit(true); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); busy = true; putBack(); }
  };
  box.onblur = () => { if (!busy) { if (cancel && !box.value.trim()) putBack(); else commit(false); } };
  requestAnimationFrame(() => { fit(); box.focus(); box.setSelectionRange(box.value.length, box.value.length); });
}

async function ok(call: Promise<unknown>): Promise<boolean> {
  try {
    await call;
    return true;
  } catch (err) {
    host.toast(String(err));
    return false;
  }
}

function clearSearch() {
  query = "";
  const input = document.querySelector(".mem-search input") as HTMLInputElement | null;
  if (input) input.value = "";
}

/** A file's name as the phone shows it: its heading's name when it has one ("Acme: the user's…" → "Acme"),
 *  else the file name ("iphone-app" → "iPhone app"). */
function title(name: string, about: string): string {
  if (!name) return "Profile";
  const head = about.includes(":") ? about.split(":")[0].trim() : "";
  if (head && head.length <= 30) return head;
  const words = name.replace(/-/g, " ");
  return (words[0].toUpperCase() + words.slice(1)).replace(/iphone/i, "iPhone").replace(/^ios\b/i, "iOS");
}

/** What a file covers, without the name its title already shows ("Acme: the user's…" → "The user's…"). */
function blurb(name: string, about: string): string {
  const head = title(name, about);
  if (!about.startsWith(head + ":")) return about;
  const rest = about.slice(head.length + 1).trim();
  return rest ? rest[0].toUpperCase() + rest.slice(1) : "";
}

/** "27 Sep", with the year once it is not this one. */
function day(date: string): string {
  const d = new Date(`${date}T12:00:00`);
  if (isNaN(d.getTime())) return date;
  const year = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(undefined, year ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" });
}
