// The pieces every Settings page is made of: a titled card of rows, a row (label, hint, control), and the controls: a switch,
// one of a few, one of many, more or less, and a button's menu. Each row gives its control its name, so that what is read
// aloud says what the switch is for, not just that there is one.

import { IconName, icon } from "../icons";
import { flipped } from "../motion";
import { el } from "../render";
import type { SettingsHost } from "./index";

let ids = 0;
const fresh = () => `set-${++ids}`;

const isRow = (node: HTMLElement) => node.matches(".set-row, .set-choices, .set-fold, .set-cell");

/** Put `nodes` at the end of a section: rows on its card, a note or a list under it. */
export function add(box: HTMLElement, ...nodes: HTMLElement[]) {
  for (const node of nodes) {
    if (!isRow(node)) { box.append(node); continue; }
    let card = box.lastElementChild;
    if (!card?.classList.contains("set-card")) box.append(card = el("div", "set-card"));
    card.append(node);
  }
}

/** Rows under a title ("" for none, where the page's own says it). `aside`: a few words beside it. */
export function section(title: string, ...nodes: HTMLElement[]): HTMLElement {
  const box = el("section", "set-section");
  if (title) box.append(heading(title, box));
  add(box, ...nodes);
  return box;
}

export function heading(title: string, box: HTMLElement): HTMLElement {
  const h = el("h2", "set-title", title);
  h.id = fresh();
  box.setAttribute("aria-labelledby", h.id);
  return h;
}

/** A line under a card. */
export const note = (text: string) => el("div", "set-note", text);

const NAMED = ".toggle, select, input, textarea, [role=radiogroup]";

/** One setting: what it is, a line on what it does, and its control, which goes by the label. */
export function setRow(label: string, hint: string, control: HTMLElement): HTMLElement {
  const row = el("div", "set-row"), text = el("div", "set-text"), name = el("div", "set-label", label);
  name.id = fresh();
  text.append(name);
  if (hint) text.append(hintLine(hint));
  row.append(text, control);
  const said = text.querySelector<HTMLElement>(".set-hint");
  for (const c of [control, ...control.querySelectorAll<HTMLElement>("*")]) {
    if (c.matches(NAMED)) {
      if (!c.hasAttribute("aria-label")) c.setAttribute("aria-labelledby", name.id);
      if (said) c.setAttribute("aria-describedby", said.id);
    } else if (c.tagName === "BUTTON") c.setAttribute("aria-describedby", name.id);
  }
  // The words are part of the switch: a bigger thing to hit than its knob.
  if (control.matches(".toggle")) text.onclick = () => { if (!getSelection()?.toString()) control.click(); };
  return row;
}

export function hintLine(text: string): HTMLElement {
  const line = el("div", "dim small set-hint", text);
  line.id = fresh();
  return line;
}

/** More words Settings' search should find this by, than stand in it. */
export function words(node: HTMLElement, text: string): HTMLElement {
  node.dataset.words = text;
  return node;
}

/** `key`: for a switch whose page is drawn again by the click, so the new one finishes the movement. */
export function toggle(on: boolean, flip: (on: boolean) => void, key = ""): HTMLButtonElement {
  const b = el("button", "toggle") as HTMLButtonElement, track = el("span", "toggle-track");
  b.type = "button";
  b.setAttribute("role", "switch");
  track.append(icon("Check", 12));
  b.append(el("span", "toggle-word"), track);
  setToggle(b, on);
  if (key) flipped(key, on, track);
  b.onclick = () => {
    const now = !b.classList.contains("on");
    setToggle(b, now);
    if (key) flipped(key, now);
    flip(now);
  };
  return b;
}

export function setToggle(b: HTMLElement, on: boolean) {
  b.classList.toggle("on", on);
  b.setAttribute("aria-checked", String(on));
  const word = b.querySelector(".toggle-word")!;
  word.textContent = on ? "On" : "Off";
  word.setAttribute("aria-hidden", "true");  // the switch says so itself
}

export interface Choice { value: string; label: string; hint?: string; tag?: string }

/** One of a few, all in sight with what each means. `title` names the group where its section doesn't. */
export function choices(title: string, options: Choice[], current: string, pick: (value: string) => void): HTMLElement {
  const box = el("div", "set-choices"), name = fresh();
  box.setAttribute("role", "radiogroup");
  box.setAttribute("aria-label", title);
  for (const o of options) {
    const row = el("label", "set-row set-choice"), text = el("span", "set-text"), label = el("span", "set-label", o.label);
    if (o.tag) label.append(el("span", "set-tag", o.tag));
    text.append(label);
    if (o.hint) text.append(el("span", "dim small set-hint", o.hint));
    row.append(radio(name, o.value, o.value === current, pick), text);
    box.append(row);
  }
  return box;
}

export function radio(name: string, value: string, on: boolean, pick: (value: string) => void): HTMLInputElement {
  const r = el("input", "set-radio") as HTMLInputElement;
  r.type = "radio";
  r.name = name;
  r.value = value;
  r.checked = on;
  r.onchange = () => { if (r.checked) pick(value); };
  return r;
}

export const chosen = (box: HTMLElement): string => box.querySelector<HTMLInputElement>("input:checked")?.value ?? "";
export function choose(box: HTMLElement, value: string) {
  for (const r of box.querySelectorAll<HTMLInputElement>("input[type=radio]")) r.checked = r.value === value;
}

/** One of many. */
export function picker(options: [value: string, label: string][], current: string, pick: (value: string) => void): HTMLSelectElement {
  const select = el("select", "select") as HTMLSelectElement;
  for (const [value, label] of options) {
    const o = el("option", "", label) as HTMLOptionElement;
    o.value = value;
    o.selected = value === current;
    select.append(o);
  }
  select.onchange = () => pick(select.value);
  return select;
}

/** More or less of something. `less` and `more` stand at its ends; `says` puts the value in words; `pick` has it once it is let go. */
export function slider(o: { min: number; max: number; step: number; value: number; less: string; more: string; says: (v: number) => string; pick: (v: number) => void }): HTMLElement {
  const box = el("div", "rate"), range = el("input") as HTMLInputElement, shown = el("span", "rate-value");
  Object.assign(range, { type: "range", min: String(o.min), max: String(o.max), step: String(o.step), value: String(o.value) });
  const draw = () => {
    const v = Number(range.value);
    shown.textContent = o.says(v);
    range.setAttribute("aria-valuetext", o.says(v));
    range.style.setProperty("--fill", `${((v - o.min) / (o.max - o.min)) * 100}%`);
  };
  range.oninput = draw;
  range.onchange = () => o.pick(Number(range.value));
  draw();
  const ends = [el("span", "rate-less", o.less), el("span", "rate-more", o.more)];
  for (const e of [...ends, shown]) e.setAttribute("aria-hidden", "true");  // the slider says its value itself
  box.append(ends[0], range, ends[1], shown);
  return box;
}

/** A plain button. */
export function button(label: string, click: (e: MouseEvent) => void, o: { icon?: IconName; cls?: string } = {}): HTMLButtonElement {
  const b = el("button", o.cls ?? "chip-btn bordered") as HTMLButtonElement;
  b.type = "button";
  if (o.icon) b.append(icon(o.icon, 16));
  b.append(el("span", "", label));
  b.onclick = click;
  return b;
}

/** A row that opens into more of them, for what few come for. */
export function fold(label: string, hint: string | (Node | string)[], ...rows: HTMLElement[]): HTMLElement {
  const box = el("details", "set-fold"), head = el("summary", "set-row"), text = el("div", "set-text"), act = el("span", "set-fold-act");
  text.append(el("div", "set-label", label));
  if (hint.length) { const line = hintLine(""); line.append(...hint); text.append(line); }
  act.append(el("span", "", "Show"), el("span", "", "Hide"), icon("ChevronDown", 16));
  head.append(text, act);
  box.append(head, ...rows);
  return box;
}

export type Item = { label: string; icon?: IconName; note?: string; on?: boolean; bad?: boolean; off?: boolean; run: () => void } | "line";

/** The menu of a button: `on` says which of them it stands on. Arrows go through it, Escape goes back to the button. */
export function menu(host: SettingsHost, anchor: HTMLElement, title: string, items: Item[], width = 236, align: "left" | "right" = "right") {
  const box = el("div", "menu set-menu");
  box.setAttribute("role", "menu");
  box.setAttribute("aria-label", title);
  for (const item of items) {
    if (item === "line") { box.append(el("hr")); continue; }
    const b = el("button", "menu-item" + (item.on ? " on" : "") + (item.bad ? " bad" : "")) as HTMLButtonElement;
    b.type = "button";
    b.tabIndex = -1;
    b.disabled = !!item.off;
    b.setAttribute("role", item.on === undefined ? "menuitem" : "menuitemradio");
    if (item.on !== undefined) b.setAttribute("aria-checked", String(item.on));
    if (item.icon) b.append(icon(item.icon, 17));
    b.append(el("span", "", item.label));
    if (item.note) b.append(el("span", "menu-note", item.note));
    if (item.on !== undefined) b.append(icon("Check", 17));
    b.onclick = (e) => { e.stopPropagation(); close(); item.run(); };
    box.append(b);
  }
  const close = () => { host.closePopover(); if (anchor.isConnected) anchor.focus(); };
  const all = () => [...box.querySelectorAll<HTMLButtonElement>(".menu-item:not(:disabled)")];
  box.onkeydown = (e) => {
    const list = all(), at = list.indexOf(document.activeElement as HTMLButtonElement);
    const to = e.key === "ArrowDown" ? at + 1 : e.key === "ArrowUp" ? at - 1 : e.key === "Home" ? 0 : e.key === "End" ? list.length - 1 : null;
    if (to !== null) { e.preventDefault(); list[(to + list.length) % list.length]?.focus(); }
    else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); close(); }
  };
  host.popover(anchor, box, width, align, "below");
  (all().find((b) => b.classList.contains("on")) ?? all()[0])?.focus({ preventScroll: true });
}
