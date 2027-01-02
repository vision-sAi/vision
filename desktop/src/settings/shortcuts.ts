// Shortcuts: every key the window answers to, drawn as key caps for the computer it runs on, and the one
// for dictation, which can be changed (mic.ts reads it from here).
//
// A combo is written "Mod+Shift+KeyK": Mod is ⌘ on a Mac and Ctrl elsewhere, then Ctrl, Meta, Alt, Shift in
// that order, and last the key's KeyboardEvent.code. One order means two combos can be compared as strings.

import { byTouch, isDesktop } from "../platform";
import { el } from "../render";
import type { Page, SettingsHost } from "./index";
import { button, section, setRow, words } from "./ui";

type Combo = string;
/** What it does, the keys for it and, for what the app's menu does, its id there (main.ts `act`): in a browser there is no
 *  menu, and tab.ts answers to the keys. */
type Row = [what: string, combos: Combo[], action?: string];

const DICTATION = "Mod+Shift+Space";
const MODIFIERS = ["Shift", "Control", "Alt", "Meta"];

// The menu's keys are set in lib.rs (`menu`) and can't be changed here: keep this table in step with it.
// The rest are keydown handlers: main.ts (composer, zoom, Escape), find.ts.
const GROUPS: [string, Row[]][] = [
  ["Window", [
    // A browser keeps Ctrl+N for its own window, whatever a page would like.
    ["New chat", [isDesktop ? "Mod+KeyN" : "Mod+Shift+KeyO"], "new_chat"],
    ["Search chats", ["Mod+KeyK"], "search"],
    ["Conductor", ["Mod+KeyJ"], "conductor"],
    ["All activity", ["Mod+Shift+KeyA"], "agents"],
    ["Coming up", ["Mod+Shift+KeyL"], "scheduled"],
    ["Usage", ["Mod+Shift+KeyU"], "usage"],
    ["Show or hide the sidebar", ["Mod+KeyB"], "toggle_sidebar"],
    ["Settings", ["Mod+Comma"], "settings"],
    ...(isDesktop ? [["Zoom in", ["Mod+Equal"]], ["Zoom out", ["Mod+Minus"]], ["Actual size", ["Mod+Digit0"]]] as Row[] : []),
    ["Close Settings, a picture or a menu", ["Escape"]],
  ]],
  ["Chat", [
    ["Send", ["Enter"]],
    ["New line", ["Shift+Enter"]],
    ["Switch between Auto and Plan", ["Shift+Tab"]],
    ["Change model", ["Mod+Shift+KeyM"], "model"],
    ["Stop the reply", ["Mod+Period", "Escape"], "stop"],
    ...(isDesktop ? [["Open in Terminal", ["Mod+Shift+KeyT"]]] as Row[] : []),
    ["Save a rename, or a message being edited", ["Enter"]],
  ]],
  ["Find in chat", [
    ["Find", ["Mod+KeyF"]],
    ["Next match", ["Enter", "Mod+KeyG"]],
    ["Previous match", ["Shift+Enter", "Mod+Shift+KeyG"]],
    ["Close", ["Escape"]],
  ]],
  ["Editing", [
    ["Undo", ["Mod+KeyZ"]],
    ["Redo", ["Mod+Shift+KeyZ"]],
    ["Cut, copy, paste", ["Mod+KeyX", "Mod+KeyC", "Mod+KeyV"]],
    ["Select all", ["Mod+KeyA"]],
  ]],
];
/** The keys as they are on this Vision: with a Conductor, All activity is the panel beside its chat. */
const rowsHere = (rows: Row[], host: SettingsHost): Row[] => host.conductor()
  ? rows.map(([what, combos]) => [what === "All activity" ? "Show or hide Activity" : what, combos])
  : rows.filter(([what]) => what !== "Conductor");
// Taken by the system's own menu items (lib.rs: quit, close, hide, minimize) though not listed above; in a browser, by what it
// gives no page.
const RESERVED = ["Mod+KeyQ", "Mod+KeyW", "Mod+KeyH", "Mod+KeyM",
  ...(isDesktop ? [] : ["Mod+KeyN", "Mod+KeyT", "Mod+KeyR", "Mod+Shift+KeyN", "Mod+Shift+KeyT", "Mod+Shift+KeyW", "Mod+Equal", "Mod+Minus", "Mod+Digit0"])];
const RESERVED_BY = isDesktop ? "a menu item" : "the browser's";

const isMac = () => document.documentElement.dataset.os === "macos" || /Mac/.test(navigator.platform);

/** The combo a key press makes. */
export function comboOf(e: KeyboardEvent): Combo {
  const mac = isMac();
  const parts: string[] = [];
  if (mac ? e.metaKey : e.ctrlKey) parts.push("Mod");
  if (mac && e.ctrlKey) parts.push("Ctrl");
  if (!mac && e.metaKey) parts.push("Meta");
  if (e.altKey) parts.push("Alt");
  if (e.shiftKey) parts.push("Shift");
  parts.push(e.code);
  return parts.join("+");
}

/** In a browser: what the app's menu would do for this key press, "" for nothing. (Escape has its own way, in main.ts.) */
export function actionOf(e: KeyboardEvent): string {
  if (e.key === "Escape" || capturing()) return "";
  const combo = comboOf(e);
  for (const [, rows] of GROUPS) for (const [, combos, action] of rows) if (action && combos.includes(combo)) return action;
  return "";
}

const NAMES: Record<string, string> = {
  Comma: ",", Period: ".", Equal: "=", Minus: "-", Slash: "/", Backslash: "\\", Semicolon: ";", Quote: "'",
  BracketLeft: "[", BracketRight: "]", Backquote: "`", ArrowUp: "↑", ArrowDown: "↓", ArrowLeft: "←", ArrowRight: "→",
  Escape: "Esc", Space: "Space", Tab: "Tab", Backspace: "Backspace", Delete: "Delete",
};

/** What each part of a combo is called on the caps of this computer's keyboard. */
function caps(combo: Combo): string[] {
  const mac = isMac();
  return combo.split("+").map((part) => {
    switch (part) {
      case "Mod": return mac ? "⌘" : "Ctrl";
      case "Ctrl": return mac ? "⌃" : "Ctrl";
      case "Meta": return mac ? "⌘" : "Super";
      case "Alt": return mac ? "⌥" : "Alt";
      case "Shift": return mac ? "⇧" : "Shift";
      case "Enter": return mac ? "Return" : "Enter";
    }
    return NAMES[part] ?? part.replace(/^(Key|Digit|Numpad)/, "");
  });
}

/** A combo as text, for a tooltip: ⌘⇧Space on a Mac, Ctrl+Shift+Space elsewhere. */
export function label(combo: Combo): string {
  return caps(combo).join(isMac() ? "" : "+");
}

function keycaps(combos: Combo[]): HTMLElement {
  const box = el("span", "keys");
  combos.forEach((combo, i) => {
    if (i) box.append(el("span", "dim small", "or"));
    for (const cap of caps(combo)) box.append(el("kbd", "keycap", cap));
  });
  return box;
}

/** The keys that dictate (mic.ts): hold to talk. */
export function dictationKeys(): Combo {
  return localStorage.getItem("dictation-keys") || DICTATION;
}

let listening: ((e: KeyboardEvent) => void) | null = null;
let listener: HTMLElement | null = null;  // the button waiting for the keys

/** Settings is waiting for a new combo: no other shortcut should act on the keys meanwhile. Settings
 *  closed (or on another page) is waiting no longer. */
export function capturing(): boolean {
  if (listening && !listener?.isConnected) stopListening();
  return listening !== null;
}

function stopListening() {
  if (listening) window.removeEventListener("keydown", listening, true);
  listening = null;
  listener = null;
}

/** What a combo already does, if anything. */
function taken(combo: Combo): string {
  for (const [, rows] of GROUPS) for (const [what, combos] of rows) if (combos.includes(combo)) return what;
  return RESERVED.includes(combo) ? RESERVED_BY : "";
}

function dictationRow(): HTMLElement {
  const HINT = "Hold to talk, let go to stop. Click the keys to change them.";
  const keys = el("button", "keys-btn") as HTMLButtonElement;
  keys.type = "button";
  keys.title = "Change the keys";
  const reset = button("Reset", () => {
    stopListening();
    localStorage.removeItem("dictation-keys");
    draw();
    changed();
    keys.focus({ preventScroll: true });  // this button goes with it
  }, { cls: "chip-btn bordered keys-reset" });
  const box = el("div", "set-buttons");
  box.append(keys, reset);
  const row = words(setRow("Dictate", HINT, box), "microphone voice talk push");
  row.classList.add("keys-dictation");
  const hint = row.querySelector(".set-hint")!;
  hint.setAttribute("role", "status");

  const draw = (note = HINT) => {
    keys.classList.toggle("listening", capturing());
    keys.replaceChildren(capturing() ? el("span", "small", "Press the new keys…") : keycaps([dictationKeys()]));
    reset.hidden = dictationKeys() === DICTATION;
    hint.textContent = note;
  };
  const changed = () => window.dispatchEvent(new Event("dictation-keys"));

  keys.onclick = () => {
    if (capturing()) { stopListening(); draw(); return; }
    listener = keys;
    listening = (e: KeyboardEvent) => {
      if (!capturing()) return;
      e.preventDefault();
      e.stopImmediatePropagation();  // nothing else acts on it: not the Escape that closes Settings
      if (MODIFIERS.includes(e.key)) return;  // still on the way to the key itself
      if (e.key === "Escape" && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey) { stopListening(); draw(); return; }
      // Without a modifier, a plain key would dictate instead of typing (the F keys are free).
      const combo = comboOf(e);
      if (!/^(Mod|Ctrl|Meta|Alt)\+/.test(combo) && !/^(Shift\+)?F\d+$/.test(combo)) {
        draw(isMac() ? "Hold ⌘, ⌥ or ⌃ with it." : "Hold Ctrl, Alt or Super with it.");
        return;
      }
      const used = taken(combo);
      if (used) { draw(`${label(combo)} is already ${used === RESERVED_BY ? used : `“${used}”`}. Try another.`); return; }
      stopListening();
      localStorage.setItem("dictation-keys", combo);
      draw();
      changed();
    };
    window.addEventListener("keydown", listening, true);
    draw("Press the new keys, or Esc to keep these.");
  };
  draw();
  return row;
}

export const page: Page = {
  id: "shortcuts",
  label: "Shortcuts",
  icon: "Keyboard",
  words: "keyboard keys",
  lead: () => "What the keyboard does here. The keys for dictation are yours to change.",
  shown: () => !byTouch(),  // (a phone in a browser: no keys)
  build(body, host) {
    stopListening();  // a page drawn again (or left) stops waiting for keys
    const list = (title: string, ...rows: HTMLElement[]) => {
      const box = section(title, ...rows);
      box.classList.add("shortcuts");
      body.append(box);
    };
    list("Dictation", dictationRow(), setRow("Take the dictated words back out", "", keycaps(["Escape"])));
    for (const [title, rows] of GROUPS) list(title, ...rowsHere(rows, host).map(([what, combos]) => setRow(what, "", keycaps(combos))));
  },
};
