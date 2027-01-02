// The live preview: the website a chat is working on, running in a frame beside the chat (vision/preview.py).
// A click in it picks an element; what was picked rides on the next message, so "make this bigger" says what
// "this" is. The page talks to this window through the script Vision puts in it (vision/preview_agent.js).

import { invoke, isDesktop, openUrl } from "./platform";
import { previewPort } from "./browser";
import { icon, IconName } from "./icons";
import { Json, el } from "./render";
import type { Http } from "./http";

/** An element the user pointed at: how the composer names it, and the line the model reads. */
export interface Pick { key: number; label: string; text: string; line: string; errors?: boolean }

interface Hooks {
  http: Http;
  /** The chat on screen and the preview its summary carries; null when no chat is. */
  current: () => { chat: string; preview: Json | null } | null;
  /** This window's Vision runs on this very computer: its ports are reached as they are. */
  local: () => boolean;
  /** The picks of the chat on screen changed: the composer draws them again. `type`: the user is about to say something. */
  changed: (type: boolean) => void;
  toast: (text: string) => void;
}

interface Frame {
  chat: string; id: string; preview: Json; node: HTMLIFrameElement;
  base: string;      // its address here, without a path
  path: string;      // where in the site it is
  ready: boolean;    // the page answered: it can be pointed at
  hot: boolean;      // it refreshes by itself when a file changes
  picking: boolean;
  errors: string[];
  problem: string;   // why it can't be shown, in words
  tunnel: boolean;   // the app carries it from another computer (lib.rs `preview_tunnel`): given back when the frame goes
  used: number;
}

const KEEP = 4;                       // frames kept alive behind the one on screen: going back to a chat finds its page as it was
const SIZES: [number, IconName, string][] = [[0, "Monitor", "Fills the pane"], [820, "Tablet", "Tablet, 820 wide"], [390, "Smartphone", "Phone, 390 wide"]];
const frames = new Map<string, Frame>();       // chat → its frame
const picks = new Map<string, Pick[]>();       // chat → what was picked for its next message
const away = new Set<string>();                // previews the user put away (by id): the header's button brings one back
const edited = new Set<string>();              // chats whose running reply has changed files
let hooks: Hooks;
let pane: HTMLElement, stage: HTMLElement, where: HTMLInputElement, hostName: HTMLElement, note: HTMLElement;
let pickBtn: HTMLButtonElement, errorBtn: HTMLButtonElement, sizeBtn: HTMLButtonElement, outBtn: HTMLButtonElement, headBtn: HTMLElement;
let shown: Frame | null = null;
let over = false;      // the window is too narrow for two panes: the preview lies over the chat while it is open
let opened = false;    // …and the user opened it
let size = 0;
let nextKey = 1;
let told = 0;

const root = document.documentElement;
const roomy = () => window.innerWidth >= 980;
const button = (name: IconName, title: string, cls = "icon-btn") => {
  const b = el("button", cls) as HTMLButtonElement;
  b.type = "button";
  b.title = title;
  b.setAttribute("aria-label", title);
  b.append(icon(name, 15));
  return b;
};

export function init(h: Hooks) {
  hooks = h;
  pane = document.getElementById("preview")!;
  headBtn = document.getElementById("preview-btn")!;
  const grip = el("div", "preview-grip");
  const bar = el("div", "preview-bar");
  bar.dataset.tauriDragRegion = "";  // the window is moved by it, as by the chat's own bar
  const back = button("ArrowLeft", "Back"), forward = button("ArrowRight", "Forward"), reload = button("RotateCw", "Reload");
  const address = el("form", "preview-where") as HTMLFormElement;
  hostName = el("span", "preview-host");
  where = el("input") as HTMLInputElement;
  where.spellcheck = false;
  where.autocomplete = "off";
  where.setAttribute("aria-label", "Page");
  address.append(hostName, where);
  pickBtn = button("MousePointerClick", "Pick an element to talk about: click it in the page (Shift-click for several)", "preview-pick");
  pickBtn.append(el("span", "", "Select"));
  pickBtn.setAttribute("aria-pressed", "false");
  errorBtn = button("CircleAlert", "", "preview-errors");
  errorBtn.append(el("span"));
  errorBtn.hidden = true;
  sizeBtn = button("Monitor", "Screen size");
  outBtn = button("ExternalLink", "Open in your browser");
  const close = button("X", "Put the preview away");
  bar.append(back, forward, reload, address, pickBtn, errorBtn, sizeBtn, outBtn, close);
  stage = el("div", "preview-stage");
  note = el("div", "preview-note");
  note.hidden = true;
  stage.append(note);
  pane.append(grip, bar, stage);

  back.onclick = () => tell("back");
  forward.onclick = () => tell("forward");
  reload.onclick = () => reloadShown();
  address.onsubmit = (e) => {
    e.preventDefault();
    let path = where.value.trim() || "/";
    if (!path.startsWith("/")) path = "/" + path;
    if (shown) go(shown, path);
    where.blur();
  };
  pickBtn.onclick = () => { if (shown) setPicking(shown, !shown.picking); };
  errorBtn.onclick = () => { if (shown) attachErrors(shown); };
  sizeBtn.onclick = () => { size = (size + 1) % SIZES.length; drawSize(); };
  outBtn.onclick = () => { if (shown) openUrl(shown.preview.target + (shown.preview.kind === "site" ? shown.path : "")).catch((e) => hooks.toast(String(e))); };
  close.onclick = () => { if (shown) away.add(shown.id); opened = false; place(); };
  headBtn.onclick = () => {
    const now = hooks.current();
    if (!now?.preview) return;
    if (over) opened = !opened;
    else if (away.has(now.preview.id)) away.delete(now.preview.id);
    else away.add(now.preview.id);
    place();
  };

  const saved = Number(localStorage.getItem("preview-width"));
  setWidth(saved > 0 ? saved : Math.round(window.innerWidth * 0.44));
  grip.onpointerdown = (e) => {
    e.preventDefault();
    grip.setPointerCapture(e.pointerId);
    root.classList.add("preview-sizing");
    const move = (m: PointerEvent) => setWidth(window.innerWidth - m.clientX - 8);
    const done = () => {
      root.classList.remove("preview-sizing");
      grip.removeEventListener("pointermove", move);
      localStorage.setItem("preview-width", String(Math.round(pane.getBoundingClientRect().width)));
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", done, { once: true });
    grip.addEventListener("pointercancel", done, { once: true });
  };
  grip.ondblclick = () => { setWidth(Math.round(window.innerWidth * 0.44)); localStorage.removeItem("preview-width"); };
  window.addEventListener("resize", () => { setWidth(Number(root.style.getPropertyValue("--prev-w").replace("px", "")) || 0); place(); });
  window.addEventListener("message", heard);
}

/** As wide as asked, leaving the chat room to be read and typed in. */
function setWidth(px: number) {
  const most = Math.max(320, window.innerWidth - 420 - (root.classList.contains("collapsed") ? 0 : 260));
  root.style.setProperty("--prev-w", `${Math.round(Math.min(Math.max(px, 320), most))}px`);
}

// ---------------------------------------------------------------- which one is on screen

/** Show the preview of the chat on screen, or none. Called whenever the chat, its summary or the window changes. */
export function place() {
  if (!hooks) return;
  const now = hooks.current();
  const p = now?.preview ?? null;
  over = !roomy();
  headBtn.hidden = !p;
  const open = !!p && (over ? opened : !away.has(p.id));
  if (!p) opened = false;
  headBtn.classList.toggle("on", open);
  headBtn.title = open ? "Put the live preview away" : "Show the live preview";
  root.classList.toggle("preview-beside", open && !over);
  root.classList.toggle("preview-over", open && over);
  pane.inert = !open;
  if (!open || !now || !p) { show(null); return; }
  let f = frames.get(now.chat);
  if (f && f.id !== p.id) { drop(now.chat); f = undefined; }  // the chat shows another site now
  if (!f) f = make(now.chat, p);
  f.preview = p;
  show(f);
}

function show(f: Frame | null) {
  if (shown && shown !== f && shown.picking) setPicking(shown, false);
  shown = f;
  for (const other of frames.values()) other.node.hidden = other !== f;
  if (!f) return;
  f.used = Date.now();
  drawBar();
}

function make(chat: string, p: Json): Frame {
  const node = el("iframe", "preview-frame") as HTMLIFrameElement;
  // Its own origin, so scripts and storage work as at its own address; never this window's to steer.
  node.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads allow-pointer-lock");
  node.setAttribute("allow", "clipboard-write; fullscreen");
  node.referrerPolicy = "no-referrer";
  node.title = "Live preview";
  const f: Frame = { chat, id: p.id, preview: p, node, base: "", path: p.path || "/", ready: false, hot: false, picking: false, errors: [], problem: "", tunnel: false, used: Date.now() };
  frames.set(chat, f);
  stage.append(node);
  for (const [c, old] of [...frames].sort((a, b) => a[1].used - b[1].used).slice(0, Math.max(0, frames.size - KEEP))) if (old !== f) drop(c);
  open(f);
  return f;
}

/** Where the frame finds the site: the preview's own port, under a name or a ticket that says it is Vision's frame asking. */
async function open(f: Frame) {
  const p = f.preview;
  try {
    if (isDesktop) {
      // A Vision on another computer is reached through the app (lib.rs `preview_tunnel`), which answers on this one.
      f.tunnel = !hooks.local();
      const port = f.tunnel ? await invoke<number>("preview_tunnel", { id: p.id }) : p.port;
      // Under the app's own site where it has one (Windows), so the page's cookies count as its own.
      const tail = location.hostname === "tauri.localhost" ? ".tauri.localhost" : ".localhost";
      f.base = `http://${p.name}${tail}:${port}`;
      f.node.src = f.base + f.path;
    } else {
      if (location.protocol === "https:") {
        throw new Error("This page is open over HTTPS, and a browser won't show a plain-HTTP preview inside it. Open Vision at its http:// address on your network, or use the desktop app.");
      }
      const port = await previewPort(p.id, p.port);
      const { ticket } = await hooks.http("POST", `previews/${p.id}/ticket`);
      f.base = `${location.protocol}//${location.hostname}:${port}`;
      f.node.src = `${f.base}/__vision_preview__/enter?t=${encodeURIComponent(ticket)}&to=${encodeURIComponent(f.path)}`;
    }
    f.problem = "";
  } catch (e: any) {
    f.problem = String(e?.message ?? e).replace(/^Error: /, "") || "The preview couldn't be opened.";
  }
  if (f === shown) drawBar();
}

function drop(chat: string) {
  const f = frames.get(chat);
  if (!f) return;
  f.node.remove();
  frames.delete(chat);
  if (f.tunnel) invoke("preview_tunnel_close", { id: f.id }).catch(() => {});
  if (shown === f) shown = null;
}

/** The window talks to another computer now, or to none: nothing of the last one's stays. */
export function reset() {
  for (const chat of [...frames.keys()]) drop(chat);
  picks.clear();
  away.clear();
  edited.clear();
  if (hooks) place();
}

/** A chat's preview opened, moved or closed (a `preview` frame). */
export function changed(chat: string, p: Json | null) {
  if (!p) { drop(chat); picks.delete(chat); }
  else {
    away.delete(p.id);  // opened anew: it is shown
    const f = frames.get(chat);
    if (f && f.id === p.id && p.go && p.path && p.path !== f.path) go(f, p.path);
  }
  place();
  if (p && over && !opened && hooks.current()?.chat === chat) hooks.toast("The live preview is ready: the button at the top right opens it.");
}

export function closed(chat: string) {
  drop(chat);
  picks.delete(chat);
  edited.delete(chat);
}

// ---------------------------------------------------------------- the bar

function drawBar() {
  const f = shown;
  if (!f) return;
  hostName.textContent = f.preview.title;
  if (document.activeElement !== where) where.value = f.path;
  pickBtn.disabled = !f.ready;
  pickBtn.setAttribute("aria-pressed", String(f.picking));
  pickBtn.classList.toggle("on", f.picking);
  root.classList.toggle("preview-picking", f.picking);
  errorBtn.hidden = !f.errors.length;
  errorBtn.lastElementChild!.textContent = String(f.errors.length);
  errorBtn.title = f.errors.length ? `${f.errors.length === 1 ? "The page reported an error" : `The page reported ${f.errors.length} errors`}: click to hand ${f.errors.length === 1 ? "it" : "them"} to the chat\n\n${f.errors.slice(0, 6).join("\n")}` : "";
  outBtn.hidden = !(f.preview.kind === "site" && (isDesktop ? hooks.local() : ["localhost", "127.0.0.1"].includes(location.hostname)));
  note.hidden = !f.problem;
  note.textContent = f.problem;
  f.node.classList.toggle("unseen", !!f.problem);
  drawSize();
}

function drawSize() {
  const [width, name, title] = SIZES[size];
  sizeBtn.replaceChildren(icon(name, 15));
  sizeBtn.title = `Screen size: ${title.toLowerCase()}`;
  stage.classList.toggle("sized", width > 0);
  stage.style.setProperty("--frame-w", width ? `${width}px` : "100%");
}

// ---------------------------------------------------------------- talking with the page

function tell(what: string, more: Json = {}) {
  shown?.node.contentWindow?.postMessage({ vision: "preview-host", do: what, ...more }, "*");
}

function go(f: Frame, path: string) {
  f.path = path;
  if (f.ready) f.node.contentWindow?.postMessage({ vision: "preview-host", do: "go", path }, "*");
  else if (f.base) f.node.src = f.base + path;
  if (f === shown) drawBar();
}

function reloadShown() {
  const f = shown;
  if (!f) return;
  f.errors = [];
  if (f.problem || !f.base) { open(f); return; }
  if (f.ready) tell("reload"); else f.node.src = f.base + f.path;  // a page that never answered is asked for again
  drawBar();
}

function setPicking(f: Frame, on: boolean) {
  f.picking = on && f.ready;
  f.node.contentWindow?.postMessage({ vision: "preview-host", do: "pick", on: f.picking }, "*");
  if (f === shown) drawBar();
}

/** Escape, in this window: stop pointing. */
export function escape(): boolean {
  if (!shown?.picking) return false;
  setPicking(shown, false);
  return true;
}

function heard(e: MessageEvent) {
  const m = e.data;
  if (!m || m.vision !== "preview") return;
  const f = [...frames.values()].find((x) => x.node.contentWindow === e.source);
  if (!f || m.id !== f.id) return;
  switch (m.type) {
    case "ready":
    case "page": {
      if (m.type === "ready") { f.picking = false; f.errors = []; }  // a new page: nothing is being pointed at in it
      f.ready = true;
      f.hot = !!m.hot;
      const path = String(m.path || "/");
      if (path !== f.path && !path.startsWith("/__vision_preview__")) {
        f.path = path;
        clearTimeout(told);
        told = window.setTimeout(() => hooks.http("POST", `previews/${f.id}/path`, undefined, { path }).catch(() => {}), 800);
      }
      break;
    }
    case "picking": f.picking = !!m.on; break;
    case "picked": {
      const e = m.element as Json;
      const list = m.more ? picks.get(f.chat)?.filter((p) => !p.errors) ?? [] : [];
      list.push({ key: nextKey++, label: String(e.label || e.tag || "element"), text: String(e.text || ""), line: lineOf(e) });
      picks.set(f.chat, [...(picks.get(f.chat)?.filter((p) => p.errors) ?? []), ...list]);
      if (f === shown) hooks.changed(!m.more);
      break;
    }
    case "error":
      if (f.errors.length < 20 && !f.errors.includes(m.text)) f.errors.push(String(m.text));
      break;
  }
  if (f === shown) drawBar();
}

/** The line a picked element is to the model: what it is, where it is, and where it is written. */
function lineOf(e: Json): string {
  const parts = [`<${e.label}>${e.text ? ` "${e.text}"` : ""}`];
  if (e.page) parts.push(`page ${e.page}`);
  if (e.selector) parts.push(`selector ${e.selector}`);
  if (e.component) parts.push(`component ${e.component}`);
  if (e.source) parts.push(`source ${e.source}`);
  if (e.classes) parts.push(`class "${e.classes}"`);
  if (e.attrs) parts.push(e.attrs);
  if (e.size) parts.push(`size ${e.size} in a ${e.window} window`);
  if (e.styles) parts.push(`styles ${e.styles}`);
  if (e.html) parts.push(`html ${e.html}`);
  return `[Picked in the live preview: ${parts.join(" | ").replace(/\s+/g, " ")}]`;
}

function attachErrors(f: Frame) {
  const list = picks.get(f.chat)?.filter((p) => !p.errors) ?? [];
  const n = f.errors.length;
  list.push({ key: nextKey++, label: n === 1 ? "1 page error" : `${n} page errors`, text: f.errors[0], errors: true,
    line: `[Errors in the live preview (${f.path}): ${f.errors.join(" | ").replace(/\s+/g, " ")}]` });
  picks.set(f.chat, list);
  f.errors = [];
  drawBar();
  hooks.changed(true);
}

// ---------------------------------------------------------------- what goes with the next message

export const picked = (chat: string | null): Pick[] => (chat && picks.get(chat)) || [];

export function unpick(chat: string, key: number) {
  const left = picked(chat).filter((p) => p.key !== key);
  picks.set(chat, left);
  const f = frames.get(chat);
  if (!left.some((p) => !p.errors)) f?.node.contentWindow?.postMessage({ vision: "preview-host", do: "clear" }, "*");
  hooks.changed(false);
}

/** The lines to send after the user's words, and the picks are spent. */
export function take(chat: string | null): string {
  const list = picked(chat);
  if (!chat || !list.length) return "";
  picks.delete(chat);
  frames.get(chat)?.node.contentWindow?.postMessage({ vision: "preview-host", do: "clear" }, "*");
  return "\n\n" + list.map((p) => p.line).join("\n");
}

// ---------------------------------------------------------------- following the work

/** A tool of the chat's running reply: one that may have written a file. */
export function worked(chat: string, tool: string) {
  if (/^(edit|multiedit|write|notebookedit|bash|shell|exec|apply_patch|str_replace)/i.test(tool)) edited.add(chat);
}

/** The reply ended. A page that doesn't follow its files by itself is loaded again, when the reply changed any. */
export function turnEnded(chat: string) {
  const f = frames.get(chat);
  if (edited.delete(chat) && f?.ready && !f.hot && f.preview.kind === "site") {
    f.node.contentWindow?.postMessage({ vision: "preview-host", do: "reload" }, "*");
  }
}
