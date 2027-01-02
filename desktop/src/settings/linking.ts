// Settings › Conductor, the computers it works on: one Conductor for all the user's computers. It lives on one of them and works
// on the others too. Setting that up says first what it lets Conductor do; afterwards the computers it works on are listed here,
// each to be unlinked. Shown only where the connected Vision can do this (`home` in Conductor's overview).
//
// What is open and how far it got is kept here rather than in the page, which is drawn afresh whenever a computer is added.

import { invoke } from "../platform";
import { offerNoMore, offerSeen, offered } from "../activity";
import * as computers from "../computers";
import type { Computer } from "../computers";
import * as conductor from "../conductor";
import { Refused, errorOf } from "../http";
import { icon } from "../icons";
import { Json, el } from "../render";
import type { SettingsHost } from "./index";
import { openLinking } from "./index";
import { add, heading, note, setRow, words } from "./ui";

/** What a computer said of itself when it was asked, or why it can't be used. */
interface Look { asking: boolean; said: Json | null; why: string }
interface Step { url: string; name: string; state: "waits" | "going" | "joined" | "refused"; text: string }

let host: SettingsHost;
let box: HTMLElement | null = null;      // the section on the page that is open
let drawn = "";
let addOne: () => void = () => {};       // opens the page's form for another computer

let saved: Computer[] = [];
let setup = false;                       // its questions are open…
let opening = false;                     // …just now: they come in once, not each time they are drawn
let linkNext = false;                    // …or will be once the page is there, and another computer with it
let asking = false;                      // a computer was just added: does the user want one Conductor for them all?
let askBox: HTMLElement | null = null;   // where that is asked: on the page of the computers, right over them
let askDrawn = "";
let home = "";                           // the address picked for it to live on
const looks = new Map<string, Look>();
const left = new Set<string>();          // computers unticked
let steps: Step[] = [];                  // linking, one computer after another, and how that went
let to = { url: "", name: "" };          // …to the one it lives on
let asked = "";                          // the computer whose Unlink wants a second click
let unlinking = "";
let refusal: { machine: string; why: string } | null = null;

/** Open the questions as soon as the page is (the offer in Activity). */
export function startOnOpen() { linkNext = true; offerSeen(); }

/** They were waiting for another computer, and now there is one. */
export const due = (): boolean => linkNext && !!conductor.home() && computers.several();

/** Another computer was just added, which is when this first matters: ask, as soon as it is known to be another one and
 *  how Conductor stands there. Not over the questions themselves, which adding it may have been part of. */
export function ask() {
  if (linkNext || setup || running()) return;
  asking = true;
  refresh();
}

/** …and where it asks. */
export function question(h: SettingsHost): HTMLElement {
  host = h;
  askDrawn = "";
  askBox = el("section", "set-section link-asks");
  drawQuestion();
  return askBox;
}

/** The part for the page. `add` opens its form for another computer. */
export function build(h: SettingsHost, all: Computer[], another: () => void): HTMLElement {
  host = h;
  saved = all;
  addOne = another;
  box = el("section", "set-section link-set");
  box.tabIndex = -1;
  drawn = "";
  asked = "";
  if (linkNext && all.length > 1) { linkNext = false; start(); requestAnimationFrame(() => requestAnimationFrame(() => box?.scrollIntoView({ block: "start" }))); }
  if (!running() && steps.length && !steps.some((s) => s.state === "refused")) { steps = []; setup = false; }
  draw();
  return box;
}

/** Conductor's word on how things stand changed. */
export function refresh() {
  if (box?.isConnected) draw();
  if (askBox?.isConnected) drawQuestion();
}

const running = () => steps.some((s) => s.state === "going" || s.state === "waits");

// ---------------------------------------------------------------- the computers, and what each can be

const look = (c: Computer): Look => looks.get(c.url) ?? { asking: true, said: null, why: "" };
const machineOf = (c: Computer): string => look(c).said?.machine || c.machine;
/** A computer's name as it stands in a sentence. */
const named = (c: Computer): string => computers.nameOf(c) || host.placeName(c.url).replace(/^This/, "this");

/** Every computer once, however many addresses of it are saved. */
function each(): Computer[] {
  const first = new Map<string, Computer>();
  for (const c of saved) { const m = machineOf(c) || c.url; if (c.current || !first.has(m)) first.set(m, c); }
  return [...first.values()];
}

function start() {
  setup = opening = true;
  asking = false;
  offerSeen();
  home = "";
  steps = [];
  left.clear();
  looks.clear();
  for (const c of saved) void greet(c);
}

async function greet(c: Computer) {
  looks.set(c.url, { asking: true, said: null, why: "" });
  let said: Json | null = null, why = "";
  try {
    said = await computers.greet(c.url);
    const name = named(c);
    if (!said.conductor) why = `There is no Conductor on ${name}: Vision there needs an update, or has it turned off.`;
    else if (!said.conductor.home) why = `Update Vision on ${name} first.`;
  } catch (e) { why = e instanceof Refused ? conductor.why(e) : `${named(c)} can't be reached right now.`; }
  looks.set(c.url, { asking: false, said, why });
  refresh();
}

/** Why Conductor can't live there. */
function notHome(c: Computer): string {
  const its: Json | undefined = look(c).said?.conductor?.home;
  return look(c).why || (its && !its.here ? `Uses the Conductor on ${its.name} already. Unlink it there first.` : "");
}

/** Why Conductor, living where it was picked to, can't work there too. */
function notOther(c: Computer): string {
  const its: Json | undefined = look(c).said?.conductor;
  return look(c).why || (its?.home && !its.home.here ? `Uses the Conductor on ${its.home.name} already. Unlink it there first.`
    : its?.computers?.length ? `Conductor on ${named(c)} works on other computers too. Unlink those first.` : "");
}

/** Linked already, Conductor stays where it lives, and the connected computer passes on what it is asked. */
const linked = (): boolean => conductor.computers().length > 0;
const connected = (): Computer | undefined => saved.find((c) => c.current);
const homeUrl = (): string => (linked() ? connected()?.url ?? "" : home);
const homeName = (): string => { const c = saved.find((x) => x.url === home); return linked() ? conductor.home()?.name ?? "" : c ? named(c) : ""; };

/** The computers it could work on too, wherever it lives. */
function rest(): Computer[] {
  if (!linked()) return each().filter((c) => c.url !== home);
  const has = new Set(conductor.computers().map((c) => c.machine));
  return each().filter((c) => !c.current && !has.has(machineOf(c)));
}
const picked = (): Computer[] => rest().filter((c) => !left.has(c.url) && !look(c).asking && !notOther(c));

// ---------------------------------------------------------------- doing it

const count = (n: number | undefined, one: string) => (n ? `${n} ${one}${n === 1 ? "" : "s"}` : "");

function joined(added: Json | undefined, name: string): string {
  const what = [count(added?.places, "project"), count(added?.decisions, "decision"), count(added?.jobs, "job"), count(added?.questions, "question")].filter(Boolean);
  return what.length ? `${conductor.listed(what)} from ${name} joined it.` : "";
}

/** Link what was picked, or what was refused before. */
async function link() {
  if (running()) return;
  if (steps.length) for (const s of steps) { if (s.state === "refused") { s.state = "waits"; s.text = ""; } }
  else {
    to = { url: homeUrl(), name: homeName() };
    steps = picked().map((c) => ({ url: c.url, name: named(c), state: "waits", text: "" }));
  }
  for (const s of steps) {
    if (s.state !== "waits") continue;
    s.state = "going";
    refresh();
    try {
      const done: Json = await invoke<Json>("link_computer", { home: to.url, other: s.url });
      s.state = "joined";
      s.text = joined(done?.added, s.name);
    } catch (e) {
      s.state = "refused";
      s.text = await whyNot(e, s);
      if (!s.text) s.state = "joined"; // no answer came, but it did go through
    }
    refresh();
  }
  await host.readConductor().catch(() => {});
  refresh();
}

/** Why linking didn't go through, in a sentence. "" when it did after all. */
async function whyNot(e: any, s: Step): Promise<string> {
  const no = errorOf(e);
  if (no instanceof Refused) return no.message;
  if (e?.silent === "other") return `${s.name} can't be reached right now.`;
  if (e?.silent === "address") return `Vision on ${s.name} listens on its own computer only, so ${to.name} can't reach it. Set [remote] host in its config, then try again.`;
  const machine = machineOf(saved.find((c) => c.url === s.url) ?? { url: s.url, name: "", machine: "", current: false });
  const now = await computers.greet(to.url).catch(() => null);
  return machine && (now?.conductor?.computers ?? []).some((c: Json) => c.machine === machine) ? "" : `${to.name} didn't answer.`;
}

async function unlink(c: Json) {
  unlinking = c.machine;
  refusal = null;
  refresh();
  try {
    await host.http("DELETE", `conductor/computers/${encodeURIComponent(c.machine)}`);
    offerNoMore();
    await host.readConductor().catch(() => {});
    asked = "";
  } catch (e) { refusal = { machine: c.machine, why: conductor.why(e) }; }
  unlinking = "";
  refresh();
}

// ---------------------------------------------------------------- drawing it

function button(key: string, label: string, run: () => void, cls = "chip-btn bordered"): HTMLButtonElement {
  const b = el("button", cls, label) as HTMLButtonElement;
  b.type = "button";
  b.dataset.key = key;
  b.onclick = run;
  return b;
}

const change = (run: () => void) => () => { run(); refresh(); };

function draw() {
  if (!box) return;
  const shows = !!conductor.home() || setup;
  const sig = JSON.stringify([shows, setup, home, [...looks], [...left], steps, asked, unlinking, refusal, conductor.home(), conductor.computers(), conductor.isOffline(), saved]);
  if (sig === drawn) return;
  drawn = sig;
  const a = document.activeElement as HTMLElement | null, held = a && box.contains(a) ? a.dataset.key ?? "" : null;
  box.hidden = !shows;
  box.replaceChildren();
  if (!shows) return;
  box.append(heading("Computers it works on", box));
  if (steps.length) add(box, ...progress());
  else if (setup) { add(box, ...questions()); box.classList.toggle("opening", opening); opening = false; }
  if (linked()) { if (steps.length || setup) box.append(el("div", "set-card")); add(box, ...list()); }
  else if (!setup && !steps.length) add(box, words(saved.length > 1
    ? setRow("One Conductor for all your computers", "It lives on one of them and works on the others too. Every app shows the same one.", button("start", "Set it up…", change(start)))
    : addFirst(), "link share"));
  if (held === null) return;
  const same = held && box.querySelector<HTMLElement>(`[data-key="${CSS.escape(held)}"]:not(:disabled)`);
  (same || box).focus({ preventScroll: true });
}

/** Asked once, right after another computer was added. "Not now" leaves the line in the sidebar and the row on the page. */
function drawQuestion() {
  if (!askBox) return;
  const more = asking && !setup && !steps.length && !linked() ? offered() : [], sig = JSON.stringify(more);
  if (sig === askDrawn) return;
  askDrawn = sig;
  askBox.replaceChildren();
  if (!more.length) return;
  const here = computers.saved().find((c) => c.current), names = [(here && computers.nameOf(here)) || conductor.home()?.name || "this computer", ...more], two = names.length === 2;
  const buttons = el("div", "set-buttons");
  buttons.append(button("later", "Not now", change(() => { asking = false; })), button("start", "Set it up", () => { asking = false; openLinking(); }, "primary"));
  const row = setRow(two ? `Use one Conductor for ${conductor.listed(names)}?` : "Use one Conductor for all your computers?",
    `It lives on one of them and works on the other${two ? "" : "s"} too. Every app shows the same one.`, buttons);
  row.classList.add("link-ask");
  row.setAttribute("role", "status");
  add(askBox, row);
  requestAnimationFrame(() => requestAnimationFrame(() => askBox?.scrollIntoView({ block: "nearest" })));  // once it is laid out
}

/** This window knows no other computer yet: the phone may, and that doesn't help here. */
function addFirst(): HTMLElement {
  const row = setRow("One Conductor for all your computers", "Add", button("add", "Add a computer…", () => { linkNext = true; addOne(); }));
  row.querySelector(".set-hint")!.replaceChildren("Add the other computer here first. Its code comes from ", el("code", "", "vision pair"), ", run there.");
  return row;
}

/** One of the computers to pick from: its name, and why not when it can't be. */
function choice(c: Computer, kind: "radio" | "checkbox", on: boolean, why: string, pick: (on: boolean) => void): HTMLElement {
  const row = el("label", "link-pick"), input = el("input") as HTMLInputElement, text = el("span", "link-pick-text"), asking = look(c).asking;
  const name = named(c), place = host.placeName(c.url);
  input.type = kind;
  input.name = `link-${kind}`;
  input.checked = on;
  input.disabled = asking || !!why;
  input.dataset.key = `${kind}:${c.url}`;
  input.onchange = () => { pick(input.checked); refresh(); };
  text.append(el("span", "", name.replace(/^this computer$/, "This computer")));
  const under = asking ? "Asking it…" : why || (place.toLowerCase() === name.toLowerCase() ? "" : place);
  if (under) text.append(el("span", "small" + (why ? " warn" : " dim"), under));
  row.classList.toggle("off", input.disabled);
  row.append(input, text);
  return row;
}

function block(title: string, hint: string, ...parts: HTMLElement[]): HTMLElement {
  const row = el("div", "set-row link-block"), head = el("div", "set-text");
  head.append(el("div", "set-label", title));
  if (hint) head.append(el("div", "dim small set-hint", hint));
  row.append(head, ...parts);
  return row;
}

/** Where it should live, where it should work too, and what that lets it do. */
function questions(): HTMLElement[] {
  const out: HTMLElement[] = [], others = rest(), on = picked(), where = homeName();
  const group = (kind: "radio" | "checkbox", title: string, rows: HTMLElement[]) => {
    const g = el("div", "link-picks");
    g.setAttribute("role", kind === "radio" ? "radiogroup" : "group");
    g.setAttribute("aria-label", title);
    g.append(...rows);
    return g;
  };
  if (!linked()) {
    const title = "Where should Conductor live?";
    out.push(block(title, "Pick the one that is usually on.", group("radio", title, each().map((c) => choice(c, "radio", c.url === home, notHome(c), () => { home = c.url; })))));
  }
  if (where && (others.length > 1 || linked())) {
    const title = "Where should it work too?";
    out.push(block(title, "", group("checkbox", title, others.map((c) =>
      choice(c, "checkbox", on.includes(c), notOther(c), (v) => { if (v) left.delete(c.url); else left.add(c.url); })))));
  }
  const foot = el("div", "set-row link-block"), names = on.map(named), one = names.length === 1;
  if (names.length && where) {
    foot.append(el("p", "link-agree", `Conductor on ${where} can then start work, run commands and read files on ${conductor.listed(names)}, and ask you before it merges, pushes or deletes, as it does now. Apps connected to ${one ? names[0] : "those"} show the same Conductor.`),
      el("p", "link-agree dim", `${one ? "Its" : "Their"} projects, decisions and open questions join in. You can unlink ${one ? "it" : "them"} again at any time.`));
  } else if (where && others.length === 1 && !linked() && !look(others[0]).asking) foot.append(el("p", "link-agree warn", notOther(others[0])));
  const buttons = el("div", "set-buttons");
  if ([...looks.values()].some((l) => !l.asking && l.why)) buttons.append(button("look", "Look again", change(() => { for (const c of saved) if (look(c).why) void greet(c); })));
  const go = button("link", names.length > 1 ? `Link ${names.length} computers` : one ? `Link ${names[0]}` : "Link", () => void link(), "primary");
  go.disabled = !names.length || !where;
  buttons.append(button("cancel", "Cancel", change(() => { setup = false; })), go);
  foot.append(buttons);
  out.push(foot);
  return out;
}

/** Linking, and how it went: a line for each computer. */
function progress(): HTMLElement[] {
  const failed = steps.filter((s) => s.state === "refused");
  const out = steps.map((s) => {
    const row = el("div", `set-row link-step ${s.state}`), text = el("div", "set-text");
    text.append(el("div", "set-label", s.state === "joined" ? `Conductor on ${to.name} works on ${s.name} now` : s.state === "refused" ? `${s.name} isn't linked` : `Linking ${s.name}…`));
    const under = s.state === "going" ? "This can take half a minute." : s.text;
    if (under) text.append(el("div", "small set-hint" + (s.state === "refused" ? " warn" : " dim"), under));
    row.append(s.state === "joined" ? icon("Check", 16) : s.state === "refused" ? icon("CircleAlert", 16) : el("span", "cond-ring"), text);
    if (s.state === "refused") text.setAttribute("role", "alert"); else row.setAttribute("role", "status");
    return row;
  });
  if (running()) return out;
  const foot = el("div", "set-row link-foot"), buttons = el("div", "set-buttons");
  const end = change(() => { steps = []; setup = false; });
  if (failed.length) buttons.append(button("end", failed.length === steps.length ? "Cancel" : "Leave it", end), button("again", "Try again", () => void link(), "primary"));
  else buttons.append(button("end", "Done", end, "primary"));
  foot.append(buttons);
  return [...out, foot];
}

/** The computers it works on, the one it lives on first. */
function list(): HTMLElement[] {
  const here = connected(), mine = here ? machineOf(here) : "", lives = conductor.home()?.name ?? "", away = conductor.homeAway();
  const out = conductor.computers().map((c) => {
    const sure = asked === c.machine, going = unlinking === c.machine, no = refusal?.machine === c.machine ? refusal!.why : "";
    const buttons = el("div", "set-buttons");
    if (sure) {
      const yes = button(`unlink:${c.machine}`, going ? "Unlinking…" : no ? "Try again" : "Unlink", () => void unlink(c), "chip-btn bordered danger"), keep = button("keep", "Keep it", change(() => { asked = ""; refusal = null; }));
      if (going) yes.prepend(el("span", "cond-ring"));
      yes.disabled = keep.disabled = going;
      buttons.append(keep, yes);
    } else if (!c.home) {
      const b = button(`unlink:${c.machine}`, "Unlink", change(() => { asked = c.machine; refusal = null; }));
      // With the other one out of reach, only the connected computer itself can be taken out.
      b.disabled = !!away && c.machine !== mine;
      if (b.disabled) b.title = `${away} can't be reached right now`;
      buttons.append(b);
    }
    const about = [c.home && "Conductor lives here", count(c.places, "project")].filter(Boolean).join(" · ");
    const row = setRow(sure ? `Unlink ${c.name}?` : c.name, sure ? no || `Conductor on ${lives} can't work there any more, and ${c.name} has its own Conductor again, as it was before.` : c.trouble || about, buttons);
    const text = row.querySelector<HTMLElement>(".set-text")!, dot = el("span", `set-dot${c.online ? " on" : ""}`);
    dot.title = c.online ? "Can be reached" : "Can't be reached";
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", dot.title);
    row.classList.add("link-one");
    if (!sure) row.prepend(dot);
    if (c.trouble && !sure || no) text.lastElementChild!.className = "small set-hint warn";
    if (no) text.lastElementChild!.setAttribute("role", "alert");
    return row;
  });
  const more = setup || steps.length || away ? [] : computers.others([mine, ...conductor.computers().map((c) => c.machine)]);
  if (more.length) out.push(setRow(more.length > 1 ? "Your other computers" : named(more[0]).replace(/^this/, "This"), "Conductor doesn't work there yet.", button("start", "Link…", change(start))));
  const move = note(`To have Conductor live on another computer, unlink ${conductor.computers().length > 2 ? "them all" : "the other one"} here and set it up again.`);
  return [...out, move];
}
