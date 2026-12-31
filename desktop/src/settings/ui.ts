// The pieces every Settings page is made of: a titled section, a row (label, hint, control), a segmented
// picker and a switch.

import { icon } from "../icons";
import { el } from "../render";

/** A sheet's three parts: its title with a way out (`leave`; none when it has to be read first), its body, and the foot
 * its buttons go in, where `fail` says what went wrong. `way`: an X, or an arrow back to the page under it. */
export function sheetPage(title: string, leave?: () => void, way: "close" | "back" = "close") {
  const head = el("div", `set-head to-${way}`), body = el("div", "set-body"), foot = el("div", "scout-foot"), error = el("p", "error small");
  head.append(el("h2", "", title));
  if (leave) {
    const x = el("button", "icon-btn");
    x.append(icon(way === "back" ? "ChevronLeft" : "X", 16));
    x.title = way === "back" ? "Back" : "Close";
    x.onclick = leave;
    way === "back" ? head.prepend(x) : head.append(x);
  }
  error.hidden = true;
  foot.append(error);
  const fail = (text: string) => { error.hidden = false; error.textContent = text; };
  return { head, body, foot, fail };
}

export function section(title: string, ...rows: HTMLElement[]): HTMLElement {
  const box = el("section", "set-section");
  box.append(el("h3", "", title), ...rows);
  return box;
}

export function setRow(label: string, hint: string, control: HTMLElement): HTMLElement {
  const row = el("div", "set-row");
  const text = el("div", "set-text");
  text.append(el("div", "", label));
  if (hint) text.append(el("div", "dim small", hint));
  row.append(text, control);
  return row;
}

export function segmented(options: [string, string][], current: string, pick: (v: string) => void): HTMLElement {
  const box = el("div", "segmented");
  for (const [value, label] of options) {
    const b = el("button", value === current ? "on" : "", label);
    b.onclick = () => { box.querySelectorAll("button").forEach((x) => x.classList.remove("on")); b.classList.add("on"); pick(value); };
    box.append(b);
  }
  return box;
}

export function toggle(on: boolean, flip: (on: boolean) => void): HTMLElement {
  const b = el("button", "toggle" + (on ? " on" : ""));
  b.setAttribute("role", "switch");
  b.onclick = () => { b.classList.toggle("on"); flip(b.classList.contains("on")); };
  return b;
}
