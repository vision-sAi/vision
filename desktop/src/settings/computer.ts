// Computers: every Vision this window is paired with (how it stands, renamed, keys copied, removed), adding another, and the
// code that pairs a phone with one of them (not in a browser, which is never given a key or a code).

import * as computers from "../computers";
import { icon } from "../icons";
import { el } from "../render";
import { copyText, isDesktop } from "../platform";
import type { Page, SettingsHost } from "./index";
import * as linking from "./linking";
import { Item, add as put, button, menu, note, picker, section, setRow, words } from "./ui";

export const page: Page = {
  id: "computer",
  label: "Computers",
  icon: "Monitor",
  words: "machines pair connect",
  lead: () => `Every computer with a Vision that this ${isDesktop ? "app" : "browser"} can use.`,
  async build(body, host, place) {
    const all = await host.computers().catch(() => []);
    // Adding one happens right here: its form opens over the list, and Cancel folds it away.
    let form: HTMLElement | null = null, opening = false;
    const add = button("Add a computer", () => (form ? fold() : void unfold()), { icon: "Plus", cls: "primary set-add-open" });
    add.setAttribute("aria-expanded", "false");
    place.side.replaceChildren(add);
    const fold = () => {
      const held = form?.contains(document.activeElement);
      form?.remove();
      form = null;
      add.setAttribute("aria-expanded", "false");
      if (held) add.focus({ preventScroll: true });
    };
    const unfold = async () => {
      if (opening) return;
      opening = true;
      const fresh = await addForm(host, all, fold);
      opening = false;
      if (!body.contains(list)) return;
      add.setAttribute("aria-expanded", "true");
      body.prepend(form = fresh);
      fresh.scrollIntoView({ block: "nearest" });
      fresh.querySelector("input")?.focus({ preventScroll: true });
    };
    names = [];
    const list = section("Your computers", ...all.map((c) => computerRow(host, c)));
    if (pointNext && !place.glance) {
      const row = list.querySelector<HTMLElement>(`[data-url="${CSS.escape(pointNext)}"]`);
      pointNext = "";
      row?.classList.add("set-pointed");
      requestAnimationFrame(() => row?.scrollIntoView({ block: "nearest" }));
    }
    void computers.meet().then(named);
    if (all.length > 1) list.append(note("To change what one of them does, pick it under “Settings for” in the list."));
    body.append(linking.question(host), list);
    if (addNext && !place.glance) { addNext = false; void unfold(); }
    if (!isDesktop) return;
    body.append(phoneSection(host, all));
  },
};

let names: (() => void)[] = [];  // what each row does once its computer may have said what it is called
/** A computer said its name, or came on or went off: the rows that went by an address until then go by it, and say so. */
export function named() { names.forEach((f) => f()); }

let addNext = false;
/** Open the page with the add form already out (the sidebar's "+"). */
export function addOnOpen() { addNext = true; }

let pointNext = "";
/** …or at one of the computers (the sidebar's, when that one can't be reached). */
export function pointOnOpen(url: string) { pointNext = url; }

/** The add form: a Vision running here that isn't saved yet, in one click; else the address and key of another (or the code
 *  `vision pair` prints, pasted into the address), then Connect. */
async function addForm(host: SettingsHost, saved: { url: string }[], fold: () => void): Promise<HTMLElement> {
  const rows: HTMLElement[] = [];
  const local = await host.localVision().catch(() => null);
  if (local && !saved.some((c) => c.url === local.url)) rows.push(setRow("Vision on this computer", local.url, button("Connect", () => void go(local.url, local.token))));
  const field = (placeholder: string, secret = false) => {
    const i = el("input", "set-field") as HTMLInputElement;
    i.placeholder = placeholder; i.autocomplete = "off"; i.spellcheck = false;
    if (secret) i.type = "password";
    i.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); void go(url.value, key.value); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); fold(); }
    });
    return i;
  };
  const url = field("192.168.1.20:8765, a .ts.net name, or a pairing code");
  const key = field("from ~/.config/vision/remote_token there", true);
  rows.push(setRow("Address or code", "", url), setRow("Key", "", key));
  const said = el("div", "dim small");
  said.setAttribute("role", "status");
  said.append("Run ", el("code", "", "vision pair"), " on the other computer and paste its code here. The key comes with it.");
  const connect = button("Connect", () => void go(url.value, key.value), { cls: "primary" });
  const buttons = el("div", "set-buttons"), foot = el("div", "set-row set-add-foot");
  buttons.append(button("Cancel", fold), connect);
  foot.append(said, buttons);
  rows.push(foot);
  const box = section("Add a computer", ...rows);
  box.classList.add("set-add");

  async function go(u: string, k: string) {
    if (!u.trim()) { url.focus(); return; }
    connect.disabled = true; connect.textContent = "Connecting…";
    said.classList.remove("error");
    try {
      await host.pairComputer(u, k);  // Settings stays, and redraws on the new computer
      linking.ask();
    } catch (err) {
      said.classList.add("error");
      said.textContent = String(err);
      connect.disabled = false; connect.textContent = "Connect";
    }
  }
  return box;
}

/** One saved computer: its name, editable where it stands (click, type, Enter; Escape puts it back), where it is, and how it
 *  stands; its key and Remove are in the menu. The name is what this window calls it, as the phone lets you name each
 *  one; kept in this window only, and clearing it goes back to the name the computer gives itself. */
function computerRow(host: SettingsHost, c: { url: string; name: string; current: boolean; id?: string }): HTMLElement {
  const own = () => (c.current ? host.ownName() : computers.ownName(c.url)) || host.placeName(c.url);
  const input = el("input", "set-name set-label") as HTMLInputElement;
  let saved = c.name || own();
  input.value = saved;
  input.title = "Click to rename";
  input.disabled = !isDesktop && c.id === "local";
  input.maxLength = 60;
  input.spellcheck = false;
  input.setAttribute("aria-label", "Computer name");
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); input.blur(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); input.value = saved; input.blur(); }
  });
  input.addEventListener("change", async () => {
    const typed = input.value.replace(/\s+/g, " ").trim();
    if (typed === saved) { input.value = saved; return; }
    try {
      await host.renameComputer(c.url, typed);
      c.name = typed;
      saved = input.value = typed || own();
      host.toast(typed ? `Renamed to ${typed}.` : "Back to its own name.");
    } catch (err) { input.value = saved; host.toast(`Couldn't rename it: ${err}`); }
  });

  const buttons = el("div", "set-buttons");
  const stands = el("span", "set-current");
  const how = () => {
    const state = host.stateOf(c.url);
    stands.replaceChildren(el("span", "set-dot" + (state === "online" ? " on" : "")), { online: "Online", offline: "Offline", refused: "Needs pairing again" }[state] ?? "Connecting…");
  };
  how();
  buttons.append(stands);
  const copyKey = async () => {
    const k = await host.computerKey(c.url).catch(() => null);
    if (!k) { host.toast("There's no key saved here."); return; }
    await copyText(k);
    host.toast("Key copied. Anyone with it can use that Vision.");
  };
  const remove = async () => {
    await host.forgetComputer(c.url);
    if (!c.current) row.remove();
  };
  const items: Item[] = input.disabled ? [] : [{ label: "Rename", icon: "Pencil", run: () => { input.focus(); input.select(); } }];
  if (isDesktop) items.push({ label: "Copy key", icon: "KeyRound", run: () => void copyKey() });
  if (isDesktop || c.id !== "local") items.push("line", { label: "Remove from this list", icon: "Trash2", bad: true, run: () => void remove() });
  if (items.length) {
    const more = el("button", "icon-btn set-more") as HTMLButtonElement;
    more.type = "button";
    more.title = "More";
    more.append(icon("Ellipsis", 18));
    more.setAttribute("aria-haspopup", "menu");
    more.onclick = (e) => { e.stopPropagation(); menu(host, more, saved, items); };
    buttons.append(more);
  }

  const place = host.placeName(c.url) === "This computer" ? "This computer" : c.url;
  const row = words(setRow("", place, buttons), saved);
  row.dataset.url = c.url;
  row.querySelector(".set-label")!.replaceWith(input);
  const label = () => buttons.querySelectorAll("button").forEach((b) => { b.removeAttribute("aria-describedby"); b.setAttribute("aria-label", `${b.title || b.textContent}: ${saved}`); });
  label();
  // One without a name here goes by what it calls itself, once it has said.
  names.push(() => {
    how();
    if (c.name || saved === own() || input.value !== saved || document.activeElement === input) return;
    saved = input.value = own();
    label();
  });
  return row;
}

const NS = "http://www.w3.org/2000/svg";

/** The code's modules (rows of "1" dark, "0" light) as one crisp SVG: dark on white whatever the theme,
 *  as a camera needs. */
function qrSvg(rows: string[]): SVGElement {
  const n = rows.length;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${n} ${n}`);
  svg.setAttribute("shape-rendering", "crispEdges");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Pairing code");
  let d = "";
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length; x++) if (row[x] === "1") d += `M${x} ${y}h1v1h-1z`;
  });
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", d);
  path.setAttribute("fill", "#000");
  svg.append(path);
  return svg;
}

/** "Pair a phone": the code `vision pair` prints in a terminal, asked of the computer and drawn here. With several that can be
 *  reached, which of them it is to be: this very one, until another is picked. */
function phoneSection(host: SettingsHost, all: { url: string; current: boolean }[]): HTMLElement {
  const up = all.filter((c) => host.stateOf(c.url) === "online");
  let at = (up.find((c) => host.placeName(c.url) === "This computer") ?? up.find((c) => c.current) ?? up[0] ?? all[0])?.url ?? "";
  const http = (method: string, path: string) => (at === host.paired()?.url ? host.http(method, path) : computers.http(at, method, path));
  const show = button("Show code", () => void flip());
  const says = (text: string, open: boolean) => { show.lastElementChild!.textContent = text; show.setAttribute("aria-expanded", String(open)); };
  const panel = el("div", "pair-phone");
  panel.hidden = true;
  // The code and what stands beside it: where it connects, how far that reaches, and, on Wi-Fi only,
  // the way to anywhere that the computer's Tailscale allows.
  const draw = (info: any) => {
    const code = el("div", "pair-qr");
    code.append(qrSvg(info.qr));
    const text = el("div", "pair-text");
    text.append(el("div", "", "Open Vision on the iPhone and scan this."));
    text.append(el("div", "dim small", `It connects to ${info.name || host.nameAt(at) || "this computer"} at ${info.url}`));
    if (info.reach === "anywhere") {
      text.append(el("div", "dim small", "Works anywhere" + (/\.ts\.net/.test(info.url) ? ", with Tailscale on in the phone." : ".")));
    } else if (info.reach === "computer") {
      text.append(el("div", "warn small", "This Vision listens on its own computer only, so no phone can reach it. Set [remote] host in its config, then show the code again."));
    } else {
      text.append(el("div", "warn small", "Works only while the phone is on the same Wi-Fi."));
      const how: Record<string, string> = {
        missing: "For anywhere, install Tailscale on that computer and on the phone, then show the code again.",
        off: "For anywhere, connect Tailscale on that computer, then show the code again.",
        busy: `Tailscale Serve on that computer already publishes something else. To give it to Vision instead, run \`tailscale serve --bg ${info.port}\` there.`,
      };
      if (how[info.tailscale]) text.append(el("div", "dim small", how[info.tailscale]));
      if (info.tailscale === "ready") {
        const anywhere = button("Use Tailscale for anywhere", () => void publish());
        const about = el("div", "dim small", "Publishes this Vision to your own Tailscale devices only, then makes a new code.");
        const publish = async () => {
          anywhere.disabled = true;
          anywhere.textContent = "Turning it on…";
          try { draw(await http("POST", "/pairing/tailscale")); } catch (err) {
            anywhere.disabled = false;
            anywhere.textContent = "Use Tailscale for anywhere";
            about.className = "warn small";
            about.textContent = `Tailscale didn't turn on: ${err}`;
          }
        };
        const act = el("div", "pair-act");
        act.append(anywhere);
        text.append(act, about);
      }
    }
    text.append(el("div", "dim small", "The code lets a phone into this Vision: show it only to yours."));
    panel.replaceChildren(code, text);
  };
  says("Show code", false);
  const away = () => { panel.hidden = true; panel.replaceChildren(); says("Show code", false); };
  async function flip() {
    if (!panel.hidden) { away(); return; }
    show.disabled = true;
    try {
      draw(await http("GET", "/pairing"));
      panel.hidden = false;
      says("Hide code", true);
    } catch (err) {
      const missing = /404|not found/i.test(String(err));
      host.toast(missing ? "That computer's Vision is too old to show the code here: update it, or run `vision pair` there." : `Couldn't get the code: ${err}`);
    } finally {
      show.disabled = false;
    }
  }
  const box = section("Phone");
  if (up.length > 1) put(box, setRow("Pair it with", "One code is for one computer. To use several from the phone, pair it with each.",
    picker(up.map((c) => [c.url, host.nameAt(c.url)]), at, (v) => { at = v; away(); })));
  put(box, words(setRow("Pair a phone", "A code for the Vision app on an iPhone to scan.", show), "iphone qr remote"));
  box.append(panel);
  return box;
}
