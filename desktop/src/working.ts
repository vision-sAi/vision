// What the open chat has at work besides the reply itself: its agents and its background commands. A pill in the
// header counts them, and opens a card in the chat's top right corner with a row for each. Agents are only here
// while the turn runs; once it ends, the reply they were sent from keeps them (render.ts).

import { lasted } from "./agents";
import { icon } from "./icons";
import { Agent, Json, agentDetail, el, stepText } from "./render";

export interface Host {
  chat: () => Json | undefined;       // the chat on screen, or none (another page, a new chat)
  agents: (chat: string) => Agent[];  // the running turn's, in the order they started
  send: (frame: Json) => void;
}

type State = "working" | "failed" | "finished";
interface Item {
  id: string; state: State; stopped: boolean; title: string; now: string; meta: string; started: number; ms: number;
  stop: Json | null; own: boolean;    // `own`: its stop stops it alone, not everything
  detail: () => HTMLElement[];
}
interface Row { box: HTMLElement; time: HTMLElement; item: Item; sig: string }

const MANY = 8;      // more than this and the working rows are a line each, under a total
const CLEAR = 1348;  // the chat's width from which the card sits beside the conversation, not over it

let host: Host;
const $ = (id: string) => document.getElementById(id)!;
const rows = new Map<string, Row>();
const stopping = new Set<string>();
let shown = "";                       // the chat the rows are of
let order: string[] = [];             // the working list as drawn
let hovering = false;                 // the pointer is on the card: rows keep their places, so a click lands where it was aimed
let openRow = "";
let openFold: State | "" = "";
let overText = false;                 // opened by hand where it covers the conversation: only until a click elsewhere
let sure = 0;                         // the timer of a "Stop all" waiting for its second click
let clock = 0;
let pending = false;

const roomy = () => $("main").clientWidth >= CLEAR;
const isOpen = () => (roomy() ? localStorage.getItem("working-card") !== "closed" : overText);

function itemsOf(c: Json): Item[] {
  const all = c.background ? { type: "cancel", chat: c.chat } : null; // while it replies, the composer's Stop does that
  const items: Item[] = (c.jobs ?? []).map((j: Json): Item => ({
    id: `job:${j.id}`, state: "working", stopped: false, title: j.label || j.command || "Background command", now: j.command ?? "", meta: "",
    started: j.started ?? 0, ms: 0, stop: j.can_stop ? { type: "stop_job", chat: c.chat, id: j.id } : all, own: !!j.can_stop,
    detail: () => (j.command ? [el("pre", "card-cmd", `$ ${j.command}`)] : []),
  }));
  for (const a of host.agents(c.chat)) {
    const last = a.steps[a.steps.length - 1];
    items.push({
      id: `agent:${a.id}`, title: a.label || a.kind || "Agent", stopped: a.cutOff,
      state: !a.done ? "working" : a.failed && !a.cutOff ? "failed" : "finished",
      now: a.done ? (a.cutOff ? "Stopped" : a.summary.split("\n").find((l) => l.trim()) ?? "") : last ? stepText(last) : "Starting…",
      meta: [a.kind !== "agent" ? a.kind : "", a.model, a.tools ? `${a.tools} tool${a.tools === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · "),
      started: a.started, ms: a.durationMs, stop: a.done ? null : a.canStop ? { type: "stop_agent", chat: c.chat, id: a.id } : all, own: !!a.canStop,
      detail: () => agentDetail(a),
    });
  }
  // A chat in a terminal or an older server says only how much is left.
  if (c.background && !items.length) {
    items.push({ id: "all", state: "working", stopped: false, title: String(c.background).replace(/…$/, ""), now: "", meta: "", started: 0, ms: 0,
      stop: all, own: false, detail: () => [] });
  }
  return items;
}

const timeOf = (i: Item) => (i.state !== "working" ? (i.ms ? lasted(i.ms / 1000) : "") : i.started ? lasted(Date.now() / 1000 - i.started) : "");

function mark(i: Item): HTMLElement {
  const s = el("span", "state " + (i.state === "working" ? "running" : i.state === "failed" ? "failed" : i.stopped ? "stopped" : "ok"));
  if (i.state !== "working") s.append(icon(i.state === "failed" ? "X" : i.stopped ? "Square" : "Check", i.stopped ? 11 : 14));
  return s;
}

/** Its row, changed only where the item did: with a hundred agents at work, most of them haven't since the last draw. */
function rowOf(i: Item, many: boolean): HTMLElement {
  const open = openRow === i.id;
  const wait = stopping.has(i.id) && i.state === "working";
  const stop = i.state === "working" && (i.own || !many) ? i.stop : null; // among many, only "Stop all" stops them all
  const sig = JSON.stringify([i.state, i.stopped, i.title, i.now, i.meta, open, wait, stop]);
  let r = rows.get(i.id);
  if (!r) rows.set(i.id, (r = { box: el("div"), time: el("span", "work-time"), item: i, sig: "" }));
  const was = r.item;
  r.item = i;
  r.time.textContent = timeOf(i);
  if (r.sig === sig) return r.box;
  // A running row keeps its own spinner, or every step would start its turn again.
  const spinner = r.sig && was.state === i.state ? r.box.querySelector<HTMLElement>(".work-open > .state") : null;
  const steps = r.box.querySelector(".card-steps");
  const at = steps && steps.scrollHeight - steps.scrollTop - steps.clientHeight > 4 ? steps.scrollTop : -1;
  const focus = r.box.contains(document.activeElement) ? (document.activeElement as HTMLElement).className : "";
  r.sig = sig;
  r.box.className = `work-item ${i.state}` + (open ? " open" : "") + (stop ? " stoppable" : "");
  const head = el("button", "work-open");
  head.setAttribute("aria-expanded", String(open));
  head.title = i.title;
  head.append(spinner ?? mark(i), el("span", "work-name", i.title), r.time);
  const now = wait ? "Stopping…" : i.now;
  if (now) head.append(el("span", "work-now", now));
  head.onclick = () => { openRow = openRow === i.id ? "" : i.id; draw(); };
  r.box.replaceChildren(head);
  if (stop) {
    const b = el("button", "icon-btn work-stop") as HTMLButtonElement;
    b.append(icon("Square", 11));
    b.title = i.own ? "Stop it" : "Stop everything still running";
    b.setAttribute("aria-label", `${b.title}: ${i.title}`);
    b.disabled = wait;
    b.onclick = () => { host.send(stop); markStopping([i.id]); };
    r.box.append(b);
  }
  if (open) {
    const more = el("div", "work-detail");
    if (i.meta) more.append(el("div", "work-meta", i.meta));
    more.append(...i.detail());
    r.box.append(more);
    const list = more.querySelector(".card-steps");
    if (list) requestAnimationFrame(() => { list.scrollTop = at < 0 ? list.scrollHeight : at; });
  }
  if (focus) r.box.querySelector<HTMLElement>("." + focus.split(" ").pop())?.focus({ preventScroll: true });
  return r.box;
}

function markStopping(ids: string[]) {
  for (const id of ids) stopping.add(id);
  setTimeout(() => { for (const id of ids) stopping.delete(id); draw(); }, 8000); // it didn't go: offer it again
  draw();
}

/** Put `nodes` in `box`, touching nothing when they're already there: a moved row loses its spinner's turn. */
function place(box: Element, nodes: HTMLElement[]) {
  if (nodes.length !== box.children.length || nodes.some((n, i) => box.children[i] !== n)) box.replaceChildren(...nodes);
}

function drawTotal(box: HTMLElement, items: Item[], working: Item[], failed: number, replying: boolean) {
  const done = items.length - working.length - failed;
  box.querySelector(".work-count")!.textContent = `${working.length} of ${items.length} working`;
  const bars = box.querySelectorAll<HTMLElement>(".work-bar i");
  bars[0].style.width = `${(done / items.length) * 100}%`;
  bars[1].style.width = `${(failed / items.length) * 100}%`;
  const b = box.querySelector<HTMLButtonElement>(".work-all")!;
  const alone = working.every((i) => i.own);
  b.hidden = !working.length;
  b.disabled = working.every((i) => stopping.has(i.id));
  b.textContent = b.disabled ? "Stopping…" : !sure ? "Stop all" : alone || !replying ? `Stop ${working.length}?` : "Stop the reply too?";
  b.classList.toggle("sure", !!sure);
  b.onclick = () => {
    clearTimeout(sure);
    if (!sure) { sure = window.setTimeout(() => { sure = 0; draw(); }, 4000); draw(); return; }
    sure = 0;
    if (alone) for (const i of working) host.send(i.stop!);
    else host.send({ type: "cancel", chat: shown }); // a workflow's agents only go with their turn
    markStopping(working.map((i) => i.id));
  };
}

function drawFold(box: HTMLElement, state: State, items: Item[], count: number, many: boolean) {
  box.hidden = !count;
  if (!count && openFold === state) openFold = "";
  const open = openFold === state;
  box.classList.toggle("open", open);
  const head = box.firstElementChild as HTMLElement;
  head.setAttribute("aria-expanded", String(open));
  head.querySelector(".work-name")!.textContent = `${count} ${state}`;
  head.onclick = () => { openFold = open ? "" : state; draw(); };
  place(box.lastElementChild!, open ? items.map((i) => rowOf(i, many)) : []);
}

function build(card: HTMLElement) {
  const total = el("div", "work-total"), line = el("div", "work-line"), bar = el("div", "work-bar");
  line.append(el("span", "work-count"), el("button", "work-all"));
  bar.append(el("i"), el("i"));
  total.append(line, bar);
  const fold = (state: State) => {
    const box = el("div", `work-fold ${state}`), head = el("button", "work-open"), s = el("span", "state " + (state === "failed" ? "failed" : "ok"));
    s.append(icon(state === "failed" ? "X" : "Check", 14));
    head.append(s, el("span", "work-name"), icon("ChevronRight", 14));
    box.append(head, el("div", "work-list"));
    return box;
  };
  card.append(total, el("div", "work-list work-running"), fold("failed"), fold("finished"));
}

function draw() {
  const c = host.chat();
  const items = c?.busy ? itemsOf(c) : [];
  const chat = c?.chat ?? "";
  if (chat !== shown) {
    shown = chat; order = []; openRow = openFold = ""; overText = false; stopping.clear(); rows.clear();
    clearTimeout(sure); sure = 0;
  }
  const pill = $("working-pill"), card = $("working");
  pill.hidden = !items.length;
  const open = !!items.length && isOpen();
  card.hidden = !open;
  clearInterval(clock);
  if (!items.length) { rows.clear(); order = []; hovering = false; return; }
  const working = items.filter((i) => i.state === "working"), failed = items.filter((i) => i.state === "failed");
  drawPill(pill, items, working.length, failed.length, open);
  if (!open) { hovering = false; return; }

  if (!card.childElementCount) build(card);
  const many = items.length > MANY;
  card.classList.toggle("many", many);
  const byId = new Map(items.map((i) => [i.id, i]));
  const now = working.map((i) => i.id);
  if (hovering) {
    // One that ends under the pointer stays where it is, marked, until the pointer leaves.
    for (const id of order) if (!byId.has(id) && rows.has(id)) byId.set(id, { ...rows.get(id)!.item, state: "finished", stop: null });
    order = [...order.filter((id) => byId.has(id)), ...now.filter((id) => !order.includes(id))];
  } else order = now;
  const inPlace = new Set(order);
  const ended = (state: State) => items.filter((i) => i.state === state && !inPlace.has(i.id));
  const [total, running, bad, good] = [...card.children] as HTMLElement[];
  total.hidden = !many;
  if (many) drawTotal(total, items, working, failed.length, !c!.background);
  running.hidden = !order.length;
  place(running, order.map((id) => rowOf(byId.get(id)!, many)));
  drawFold(bad, "failed", ended("failed"), failed.length, many);
  drawFold(good, "finished", ended("finished"), items.length - working.length - failed.length, many);
  for (const id of rows.keys()) if (!byId.has(id)) rows.delete(id);
  if (working.length) clock = window.setInterval(() => { for (const r of rows.values()) if (r.item.state === "working") r.time.textContent = timeOf(r.item); }, 1000);
}

function drawPill(pill: HTMLElement, items: Item[], working: number, failed: number, open: boolean) {
  pill.classList.toggle("on", open);
  pill.setAttribute("aria-expanded", String(open));
  pill.title = open ? "Hide what's running" : "Show what's running";
  const state = working ? "running" : "ok";
  let s = pill.querySelector<HTMLElement>(".state");
  if (!s?.classList.contains(state)) {
    s = el("span", `state ${state}`);
    if (!working) s.append(icon("Check", 14));
    pill.replaceChildren(s, el("span", "work-pill-text"), el("span", "work-pill-failed"));
  }
  pill.querySelector(".work-pill-text")!.textContent = working ? `${working} working` : `${items.length - failed} done`;
  pill.querySelector(".work-pill-failed")!.textContent = failed ? `${failed} failed` : "";
}

/** Draw what's at work, at most once a frame: a hundred agents can each send a step in the same moment. */
export function drawWorking() {
  if (pending) return;
  pending = true;
  requestAnimationFrame(() => { pending = false; draw(); });
}

export function initWorking(h: Host) {
  host = h;
  const card = $("working"), pill = $("working-pill");
  pill.onclick = () => {
    if (roomy()) localStorage.setItem("working-card", isOpen() ? "closed" : "open");
    else overText = !overText;
    draw();
  };
  card.addEventListener("mouseenter", () => { hovering = true; });
  card.addEventListener("mouseleave", () => { hovering = false; draw(); });
  document.addEventListener("pointerdown", (e) => {
    const on = e.target as Node;
    if (!overText || card.contains(on) || pill.contains(on)) return;
    overText = false;
    draw();
  });
  new ResizeObserver(drawWorking).observe($("main"));
}
