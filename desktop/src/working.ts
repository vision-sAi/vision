// What the open chat has at work besides the reply itself: its agents and its background commands. A pill in the
// header counts them, and opens a card in the chat's top right corner with a row for each. Agents stay
// after the turn ends, until the next one starts; the reply they were sent from keeps them too (render.ts).
// Two sorts of agent share it: the reply's own, and the chat's (vision/crew.py, `crew` in its summary), which go on
// without a reply and may come back with work to merge: that one's row stays, with a Merge button, until it's dealt with.

import { crewBusy, crewRefused, crewWaits, finishAgent, lasted, mergeable, openAgent } from "./agents";
import { icon, IconName } from "./icons";
import { ring, say, still } from "./motion";
import { Agent, Flow, Json, agentDetail, el, markdown } from "./render";

export interface Host {
  chat: () => Json | undefined;       // the chat on screen, or none (another page, a new chat)
  agents: (chat: string) => Agent[];  // the running turn's, or the last one's, in the order they started
  send: (frame: Json) => void;
  say: (text: string) => void;        // a message to the open chat
}

// stopped: cut off before it could finish or fail; review: done, its work waiting to be merged
type State = "working" | "review" | "failed" | "stopped" | "finished";
type Kind = "agents" | "workflows" | "commands";
interface Item {
  id: string; kind: Kind; state: State; title: string; now: string; meta: string; started: number; ms: number;
  stop: Json | null; own: boolean;    // `own`: its stop stops it alone, not everything
  flow?: Flow;
  crew?: Json;                        // one of the chat's own agents, as the server sent it
  merge?: boolean;                    // …which has stopped, finished or not, with work to bring in: its row stays till that's settled
  detail: () => HTMLElement[];
}
interface Row { box: HTMLElement; time: HTMLElement; item: Item; sig: string }

const KINDS: [Kind, string][] = [["agents", "Agents"], ["workflows", "Workflows"], ["commands", "Commands"]];
const FOLDS: State[] = ["failed", "stopped", "finished"];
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
const heads = new Map<string, HTMLElement>(); // the sections' and the workflows' own lines, kept between draws
const folded = new Set<string>(JSON.parse(localStorage.getItem("working-folded") || "[]")); // sections closed by hand
let sure = "";                        // the workflow whose stop waits for its second click
let sureTimer = 0;
const asked = new Set<string>();      // stopped workflows whose resume has been asked for
let clock = 0;
let pending = false;
const leaving = new Map<string, number>(); // one that has just ended → when its row folds away, its check having been seen
const LINGER_MS = 1100;

const roomy = () => $("main").clientWidth >= CLEAR;
const isOpen = () => (roomy() ? localStorage.getItem("working-card") !== "closed" : overText);

/** The workflow an agent belongs to. An older server only shows it in the row's id: the workflow's, then "#3". */
const flowOf = (a: Agent): Flow | undefined =>
  a.flow ?? (a.id.includes("#") ? { id: a.id.split("#")[0], name: "", run: "", canStop: false } : undefined);

function itemsOf(c: Json): Item[] {
  const all = c.background ? { type: "cancel", chat: c.chat } : null; // while it replies, the composer's Stop does that
  const items: Item[] = (c.jobs ?? []).map((j: Json): Item => ({
    id: `job:${j.id}`, kind: "commands", state: "working", title: j.label || j.command || "Background command", now: "", meta: "",
    started: j.started ?? 0, ms: 0, stop: j.can_stop ? { type: "stop_job", chat: c.chat, id: j.id } : all, own: !!j.can_stop,
    detail: () => (j.command ? [el("pre", "card-cmd", `$ ${j.command}`)] : []),
  }));
  for (const a of c.crew ?? []) items.push(crewItem(c.chat, a));
  for (const a of host.agents(c.chat)) {
    if (a.replaced) continue; // its workflow was resumed: the new attempt has a row of its own
    const flow = flowOf(a);
    items.push({
      id: `agent:${a.id}`, kind: flow ? "workflows" : "agents", title: a.label || a.kind || "Agent", flow,
      state: !a.done ? "working" : a.cutOff ? "stopped" : a.failed ? "failed" : "finished",
      now: a.done && (a.failed || a.cutOff) ? a.summary.split("\n").find((l) => l.trim()) ?? "" : "",
      meta: [a.kind !== "agent" ? a.kind : "", a.model, a.tools ? `${a.tools} tool${a.tools === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · "),
      started: a.started, ms: a.durationMs, stop: a.done ? null : a.canStop ? { type: "stop_agent", chat: c.chat, id: a.id } : flow ? null : all, own: !!a.canStop,
      detail: () => agentDetail(a),
    });
  }
  // A chat in a terminal or an older server says only how much is left.
  if (c.background && !items.length) {
    items.push({ id: "all", kind: "commands", state: "working", title: String(c.background).replace(/…$/, ""), now: "", meta: "", started: 0, ms: 0,
      stop: all, own: false, detail: () => [] });
  }
  return items;
}

/** One of the chat's own agents. It has worked `worked_s` before the go under way, which `began_at` starts. */
function crewItem(chat: string, a: Json): Item {
  const state: State = a.state ?? "working", busy = crewBusy(chat, a), refused = crewRefused(chat, a);
  const waits = crewWaits(a);
  return {
    id: `crew:${a.id}`, kind: "agents", state, title: a.title || "Agent", crew: a, merge: mergeable(a),
    now: busy || refused || waits || (a.merged ? "Merged" : state === "failed" ? String(a.error || a.summary).split("\n")[0] : ""),
    meta: [a.model, a.tools ? `${a.tools} tool${a.tools === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · "),
    started: a.began_at && !waits ? a.began_at - (a.worked_s ?? 0) : 0, ms: (a.worked_s ?? 0) * 1000,
    stop: state === "working" && !a.merging ? { type: "stop_agent", chat, id: a.id } : null, own: true,
    detail: () => crewDetail(chat, a),
  };
}

/** What it was asked, its latest steps, what it reported, and where to see more. */
function crewDetail(chat: string, a: Json): HTMLElement[] {
  const parts: HTMLElement[] = [];
  if (a.task) parts.push(el("div", "card-prompt", a.task));
  if (a.steps?.length && a.state === "working") {
    const list = el("div", "card-steps");
    for (const s of a.steps) list.append(el("div", "step", String(s)[0].toUpperCase() + String(s).slice(1)));
    parts.push(list);
  }
  if (a.error && a.error !== a.summary) parts.push(el("div", "work-meta", a.error));
  if (a.summary && a.state !== "working") parts.push(markdown(a.summary));
  const more = el("div", "work-more");
  const open = el("button", "chip-btn", mergeable(a) ? "See the changes" : "Open");
  open.onclick = () => openAgent(chat, a.id);
  more.append(open);
  if (mergeable(a)) {
    const close = el("button", "chip-btn", "Close");
    close.title = "Put it away without merging. Its work stays on its branch";
    close.onclick = () => finishAgent(chat, a, "close");
    more.append(close);
  }
  parts.push(more);
  return parts;
}

const timeOf = (i: Item) => (stopping.has(i.id) && i.state === "working" ? "Stopping…" : i.state !== "working" ? (i.ms ? lasted(i.ms / 1000) : "") : i.started ? lasted(Date.now() / 1000 - i.started) : "");

function mark(i: Item): HTMLElement {
  const end: [IconName, number] | undefined = i.state === "failed" ? ["X", 14] : i.state === "stopped" ? ["Square", 11] : undefined;
  return ring(i.state === "working" ? "running" : end ? i.state : "ok", `row:${i.id}`, end);
}

/** In the time's place while its row is pointed at. */
function stopButton(title: string, what: string, wait: boolean, stop: () => void, text = "Stop"): HTMLElement {
  const b = el("button", "work-stop", text) as HTMLButtonElement;
  b.title = title;
  b.setAttribute("aria-label", `${title}: ${what}`);
  b.disabled = wait;
  b.onclick = stop;
  return b;
}

/** Its row, changed only where the item did: with a hundred agents at work, most of them haven't since the last draw. */
function rowOf(i: Item): HTMLElement {
  const open = openRow === i.id;
  const wait = stopping.has(i.id) && i.state === "working";
  const stop = i.state === "working" ? i.stop : null;
  const merge = i.crew && i.merge && !crewBusy(shown, i.crew) ? i.crew : null;
  const sig = JSON.stringify([i.state, i.title, i.now, i.meta, open, wait, stop, !!merge, open && i.crew ? [i.crew.steps, i.crew.summary, i.crew.error] : 0]);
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
  r.box.className = `work-item ${i.state}` + (open ? " open" : "") + (merge ? " mergeable" : "") + (i.crew && crewRefused(shown, i.crew) ? " refused" : "") + (stop && !wait ? " stoppable" : "") + (i.flow && i.state === "working" ? " of-flow" : "");
  const head = el("button", "work-open");
  head.setAttribute("aria-expanded", String(open));
  head.title = i.title;
  head.append(spinner ?? mark(i), el("span", "work-name", i.title), r.time);
  if (wait) r.time.textContent = "Stopping…";
  if (i.now) head.append(el("span", "work-now", i.now));
  head.onclick = () => { openRow = openRow === i.id ? "" : i.id; draw(); };
  r.box.replaceChildren(head);
  if (stop) {
    r.box.append(stopButton(i.own ? "Stop it" : "Stop everything still running", i.title, wait, () => { host.send(stop); markStopping([i.id]); }));
  }
  if (merge) {
    const b = el("button", "work-merge", "Merge");
    b.title = "Bring its work into the folder";
    b.setAttribute("aria-label", `Merge: ${i.title}`);
    b.onclick = () => finishAgent(shown, merge, "merge");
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

/** A line that opens and closes what is under it, made once. */
function headOf(id: string, make: (box: HTMLElement) => void): HTMLElement {
  let box = heads.get(id);
  if (!box) { box = el("div"); make(box); heads.set(id, box); }
  return box;
}

function toggle(id: string) {
  if (!folded.delete(id)) folded.add(id);
  // Only the sections are remembered: a workflow is gone once its turn is.
  localStorage.setItem("working-folded", JSON.stringify([...folded].filter((f) => KINDS.some(([k]) => k === f))));
  draw();
}

function sectionHead(kind: Kind, name: string, count: string): HTMLElement {
  const box = headOf(kind, (b) => {
    const open = el("button", "work-section");
    open.append(el("span", "", name), el("span", "work-tally"), icon("ChevronRight", 14));
    open.onclick = () => toggle(kind);
    b.append(open);
  });
  box.className = "work-head" + (folded.has(kind) ? "" : " open");
  box.firstElementChild!.setAttribute("aria-expanded", String(!folded.has(kind)));
  say(box.querySelector<HTMLElement>(".work-tally")!, `tally:${shown}:${kind}`, count);
  return box;
}

/** A workflow's line. Its stop ends all its agents, maybe hours of work, so it asks first. */
function flowHead(flow: Flow, started: number, working: number, all: Json | null): HTMLElement {
  const id = `flow:${flow.id}`, wait = stopping.has(id), title = flow.name || "Workflow";
  const stop = flow.canStop ? { type: "stop_agent", chat: shown, id: flow.id } : all;
  const box = headOf(id, (b) => {
    const open = el("button", "work-open");
    open.append(icon("Workflow", 15), el("span", "work-name"), el("span", "work-time"));
    open.onclick = () => toggle(id);
    b.append(open);
  });
  box.className = "work-flow" + (folded.has(id) ? "" : " open") + (stop && !wait ? " stoppable" : "") + (sure === id ? " sure" : "");
  box.firstElementChild!.setAttribute("aria-expanded", String(!folded.has(id)));
  box.querySelector(".work-name")!.textContent = title;
  const time = box.querySelector<HTMLElement>(".work-time")!;
  time.dataset.started = String(started || "");
  time.textContent = wait ? "Stopping…" : started ? lasted(Date.now() / 1000 - started) : "";
  const sig = JSON.stringify([stop, wait, sure === id && working]);
  if (box.dataset.stop !== sig) {
    box.dataset.stop = sig;
    box.querySelector(".work-stop")?.remove();
    if (stop) box.append(stopButton(flow.canStop ? "Stop the workflow" : "Stop everything still running", title, wait, () => {
      clearTimeout(sureTimer);
      if (sure !== id) {
        sure = id;
        sureTimer = window.setTimeout(() => { sure = ""; draw(); }, 4000);
        draw();
        return;
      }
      sure = "";
      host.send(stop);
      markStopping([id]);
    }, sure === id ? (flow.canStop ? `Stop ${working}?` : "Stop the reply too?") : "Stop"));
  }
  return box;
}

/** What's running, by section, each a list that can be closed. */
function runningNodes(items: Item[], every: Item[], all: Json | null): HTMLElement[] {
  const nodes: HTMLElement[] = [];
  for (const [kind, name] of KINDS) {
    const mine = items.filter((i) => i.kind === kind);
    if (!mine.length) continue;
    const working = mine.filter((i) => i.state === "working").length, done = mine.filter((i) => i.merge).length;
    const flows = [...new Map(mine.filter((i) => i.flow).map((i) => [i.flow!.id, i.flow!])).values()];
    nodes.push(sectionHead(kind, name, folded.has(kind) ? [working && `${working} working`, done && `${done} to merge`].filter(Boolean).join(" · ") : String(flows.length || mine.length)));
    if (folded.has(kind)) continue;
    if (kind !== "workflows") { nodes.push(...mine.map(rowOf)); continue; }
    for (const flow of flows) {
      const starts = every.filter((i) => i.flow?.id === flow.id && i.started).map((i) => i.started);
      nodes.push(flowHead(flow, starts.length ? Math.min(...starts) : 0, mine.filter((i) => i.flow!.id === flow.id && i.state === "working").length, all));
      if (!folded.has(`flow:${flow.id}`)) nodes.push(...mine.filter((i) => i.flow!.id === flow.id).map(rowOf));
    }
  }
  return nodes;
}

/** Ask the chat to resume the workflows whose agents were stopped: it alone can, and it may have moved on. */
function askResume(flows: Flow[]) {
  const names = flows.map((f) => `"${f.name || "the stopped one"}" (run ${f.run})`).join(", ");
  host.say(`Resume the stopped workflow${flows.length === 1 ? "" : "s"} ${names}. If that would run finished agents again, tell me how many and ask me first.`);
  for (const f of flows) asked.add(f.id);
  draw();
}

function drawFold(box: HTMLElement, state: State, items: Item[], count: number) {
  box.hidden = !count;
  if (!count && openFold === state) openFold = "";
  const open = openFold === state;
  box.classList.toggle("open", open);
  const head = box.querySelector<HTMLElement>(".work-open")!;
  head.setAttribute("aria-expanded", String(open));
  head.querySelector(".work-name")!.textContent = `${count} ${state}`;
  head.onclick = () => { openFold = open ? "" : state; draw(); };
  place(box.lastElementChild!, open ? items.map(rowOf) : []);
  const resume = box.querySelector<HTMLButtonElement>(".work-resume");
  if (!resume) return;
  const flows = [...new Map(items.filter((i) => i.flow?.run && !i.flow.canStop).map((i) => [i.flow!.id, i.flow!])).values()];
  // One still at work goes on without the agent that was stopped: there is nothing to resume yet.
  const left = flows.filter((f) => !asked.has(f.id));
  resume.hidden = !flows.length;
  resume.disabled = !left.length;
  resume.textContent = left.length ? "Resume" : "Asked";
  resume.onclick = () => askResume(left);
}

function build(card: HTMLElement) {
  const fold = (state: State) => {
    const box = el("div", `work-fold ${state}`), line = el("div", "work-fold-line"), head = el("button", "work-open");
    head.append(el("span", "work-name"), icon("ChevronRight", 14));
    line.append(head);
    if (state === "stopped") {
      const b = el("button", "work-resume") as HTMLButtonElement;
      b.title = "Ask the chat to resume the workflow";
      line.append(b);
    }
    box.append(line, el("div", "work-list"));
    return box;
  };
  card.append(el("div", "work-list work-running"), ...FOLDS.map(fold));
}

function draw() {
  const c = host.chat();
  const items = c ? itemsOf(c) : [];
  const chat = c?.chat ?? "";
  if (chat !== shown) {
    shown = chat; order = []; openRow = openFold = sure = ""; overText = false;
    stopping.clear(); rows.clear(); heads.clear(); asked.clear(); leaving.clear();
  }
  const pill = $("working-pill"), card = $("working");
  pill.hidden = !items.length;
  const open = !!items.length && isOpen();
  card.hidden = !open;
  clearInterval(clock);
  if (!items.length) { rows.clear(); heads.clear(); order = []; hovering = false; return; }
  const of = (state: State) => items.filter((i) => i.state === state);
  const working = of("working");
  const toMerge = items.filter((i) => i.merge);
  drawPill(pill, working.length, toMerge.length, of("failed").length, of("stopped").length, of("finished").length, open);
  if (!open) { hovering = false; return; }

  if (!card.childElementCount) build(card);
  const byId = new Map(items.map((i) => [i.id, i]));
  const now = [...working, ...toMerge].map((i) => i.id);
  if (hovering) {
    // One that ends under the pointer stays where it is, marked, until the pointer leaves.
    // (One of the chat's own agents that left the card was put away: there's nothing to do with it any more.)
    for (const id of order) if (!byId.has(id) && rows.has(id)) {
      const was = rows.get(id)!.item;
      byId.set(id, { ...was, state: "finished", stop: null, ...(was.crew ? { crew: undefined, merge: false, now: "", detail: () => [] } : {}) });
    }
    order = [...order.filter((id) => byId.has(id)), ...now.filter((id) => !order.includes(id))];
  } else {
    // One that has just ended stays a moment, for its ring to be seen closing, and then folds away.
    const at = performance.now();
    for (const id of order) {
      const i = byId.get(id);
      if (i && i.state !== "working" && !now.includes(id) && rows.get(id)?.item.state === "working" && !still()) {
        leaving.set(id, at + LINGER_MS);
        setTimeout(drawWorking, LINGER_MS + 20);
      }
    }
    for (const [id, until] of leaving) if (until <= at || !byId.has(id)) leaving.delete(id);
    const was = order;
    order = now;
    // After the row it was under, or first: the others don't change places around it.
    was.forEach((id, n) => {
      if (!leaving.has(id) || order.includes(id)) return;
      const above = was.slice(0, n).reverse().find((o) => order.includes(o));
      order.splice(above ? order.indexOf(above) + 1 : 0, 0, id);
    });
  }
  const inPlace = new Set(order);
  const [running, ...folds] = [...card.children] as HTMLElement[];
  running.hidden = !order.length;
  const all = c!.background ? { type: "cancel", chat } : null;
  place(running, runningNodes(order.map((id) => byId.get(id)!), items, all));
  FOLDS.forEach((state, n) => drawFold(folds[n], state, of(state).filter((i) => !inPlace.has(i.id)), of(state).filter((i) => !i.merge).length));
  for (const id of rows.keys()) if (!byId.has(id)) rows.delete(id);
  if (working.length) clock = window.setInterval(() => {
    for (const r of rows.values()) if (r.item.state === "working") r.time.textContent = timeOf(r.item);
    for (const t of running.querySelectorAll<HTMLElement>(".work-flow .work-time")) {
      if (t.dataset.started && t.textContent !== "Stopping…") t.textContent = lasted(Date.now() / 1000 - Number(t.dataset.started));
    }
  }, 1000);
}

function drawPill(pill: HTMLElement, working: number, review: number, failed: number, stopped: number, finished: number, open: boolean) {
  pill.classList.toggle("on", open);
  pill.setAttribute("aria-expanded", String(open));
  pill.title = (open ? "Hide" : "Show") + (working ? " what's running" : " what ran");
  const state = working ? "running" : "ok";
  if (!pill.childElementCount) pill.append(el("span", "state"), el("span", "work-pill-text"), el("span", "work-pill-failed"));
  const s = pill.querySelector<HTMLElement>(".state")!;
  if (!s.classList.contains(state)) s.replaceWith(ring(state, `pill:${shown}`));
  say(pill.querySelector<HTMLElement>(".work-pill-text")!, `pilltext:${shown}`, working ? `${working} working` : review ? `${review} to merge` : finished || !stopped ? `${finished} done` : `${stopped} stopped`);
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
