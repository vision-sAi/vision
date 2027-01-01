// Computers: every Vision this window is paired with (renamed, switched to, keys shown, removed), adding another,
// and the code that pairs a phone with the current one (not in a browser, which is never given a key or a code).

import { el } from "../render";
import { copyText, isDesktop } from "../platform";
import type { Page, SettingsHost } from "./index";
import * as linking from "./linking";
import { section, setRow } from "./ui";

export const page: Page = {
  id: "computer",
  label: "Computers",
  icon: "Monitor",
  async build(body, host) {
    const all = await host.computers().catch(() => []);
    const list = section("Computers", ...all.map((c) => computerRow(host, c)));
    const add = el("button", "chip-btn bordered", "Add a computer…");
    const addRow = setRow("Another computer", "Pair one that runs Vision; you can switch between them from the bottom of the sidebar.", add);
    list.append(addRow);
    body.append(list);
    // Adding one happens right here: its form opens as the next rows of the card, and Cancel folds it away.
    let form: HTMLElement[] = [];
    const fold = () => { form.forEach((r) => r.remove()); form = []; add.classList.remove("on"); };
    const unfold = async () => {
      add.classList.add("on");
      form = await addRows(host, all, fold);
      if (!add.classList.contains("on") || !addRow.isConnected) return;
      addRow.after(...form);
      form.find((r) => r.querySelector("input"))?.querySelector("input")?.focus();
    };
    add.onclick = () => (form.length ? fold() : unfold());
    if (addNext) { addNext = false; unfold(); }
    body.append(linking.build(host, all, () => { if (!form.length) unfold(); addRow.scrollIntoView({ block: "nearest" }); }));
    if (!isDesktop) return;
    const current = all.find((c) => c.current);
    const name = host.machine() || (current ? host.placeName(current.url) : "");
    body.append(phoneSection(host, name || "this computer"));
  },
};

let addNext = false;
/** Open the page with the add form already out (the sidebar's "Add a computer…"). */
export function addOnOpen() { addNext = true; }

/** The add form as rows of the Computers card: a Vision running here that isn't saved yet, in one click; else
 *  the address and key of another (or the code `vision pair` prints, pasted into the address), then Connect. */
async function addRows(host: SettingsHost, saved: { url: string }[], fold: () => void): Promise<HTMLElement[]> {
  const rows: HTMLElement[] = [];
  const local = await host.localVision().catch(() => null);
  if (local && !saved.some((c) => c.url === local.url)) {
    const use = el("button", "chip-btn bordered", "Connect");
    use.onclick = () => go(local.url, local.token);
    rows.push(setRow("Vision on this computer", local.url, use));
  }
  const field = (placeholder: string, secret = false) => {
    const i = el("input", "set-field") as HTMLInputElement;
    i.placeholder = placeholder; i.autocomplete = "off"; i.spellcheck = false;
    if (secret) i.type = "password";
    i.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); go(url.value, key.value); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); fold(); }
    });
    return i;
  };
  const url = field("192.168.1.20:8765, a .ts.net name, or a pairing code");
  const key = field("from ~/.config/vision/remote_token there", true);
  rows.push(setRow("Address", "", url), setRow("Key", "", key));
  const note = el("div", "dim small", "");
  note.append("Paste the code from ", el("code", "", "vision pair"), " into Address and the key comes with it.");
  const cancel = el("button", "chip-btn bordered", "Cancel");
  cancel.onclick = fold;
  const connect = el("button", "primary", "Connect") as HTMLButtonElement;
  connect.onclick = () => go(url.value, key.value);
  const buttons = el("div", "set-buttons");
  buttons.append(cancel, connect);
  const foot = el("div", "set-row set-add-foot");
  foot.append(note, buttons);
  rows.push(foot);
  rows.forEach((r) => r.classList.add("set-add"));

  async function go(u: string, k: string) {
    if (!u.trim()) { url.focus(); return; }
    connect.disabled = true; connect.textContent = "Connecting…";
    note.classList.remove("error");
    try {
      await host.pairComputer(u, k);  // Settings stays, and redraws on the new computer
      linking.ask();
    } catch (err) {
      note.classList.add("error");
      note.textContent = String(err);
      connect.disabled = false; connect.textContent = "Connect";
    }
  }
  return rows;
}

/** One saved computer: its name, editable where it stands (click, type, Enter; Escape puts it back), where it
 *  is, and Use (or "Connected"), its key, and Remove. The name is what this window calls it, as the phone lets you
 *  name each one; kept in this window only, and clearing it goes back to the name the computer gives itself. */
function computerRow(host: SettingsHost, c: { url: string; name: string; current: boolean; id?: string }): HTMLElement {
  const own = () => (c.current ? host.ownName() : "") || host.placeName(c.url);
  const input = el("input", "set-name") as HTMLInputElement;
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
  if (c.current) buttons.append(el("span", "pill ready set-current", "Connected"));
  else {
    const use = el("button", "chip-btn bordered", "Use");
    use.onclick = () => host.switchComputer(c.url);  // Settings stays open and redraws on it
    buttons.append(use);
  }
  const keyBtn = el("button", "chip-btn bordered", "Copy key");
  keyBtn.title = "What lets this window in. Anyone with it can use that Vision.";
  keyBtn.onclick = async () => {
    const k = await host.computerKey(c.url).catch(() => null);
    if (!k) { host.toast("There's no key saved here."); return; }
    await copyText(k);
    host.toast("Key copied.");
  };
  const remove = el("button", "chip-btn bordered danger", "Remove");
  remove.title = "Forget its address and key here";
  remove.onclick = async () => {
    await host.forgetComputer(c.url);
    if (!c.current) row.remove();
  };
  if (isDesktop) buttons.append(keyBtn);
  if (isDesktop || c.id !== "local") buttons.append(remove);

  const row = setRow("", host.placeName(c.url) === "This computer" ? "This computer" : c.url, buttons);
  row.querySelector(".set-text > div")!.replaceWith(input);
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

/** "Pair a phone": the code `vision pair` prints in a terminal, asked of the computer and drawn here. */
function phoneSection(host: SettingsHost, computer: string): HTMLElement {
  const show = el("button", "chip-btn bordered", "Show code") as HTMLButtonElement;
  const panel = el("div", "pair-phone");
  panel.hidden = true;
  // The code and what stands beside it: where it connects, how far that reaches, and, on Wi-Fi only,
  // the way to anywhere that the computer's Tailscale allows.
  const draw = (info: any) => {
    const code = el("div", "pair-qr");
    code.append(qrSvg(info.qr));
    const text = el("div", "pair-text");
    text.append(el("div", "", "Open Vision on the iPhone and scan this."));
    text.append(el("div", "dim small", `It connects to ${info.name || computer} at ${info.url}`));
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
        const anywhere = el("button", "chip-btn bordered", "Use Tailscale for anywhere") as HTMLButtonElement;
        const note = el("div", "dim small", "Publishes this Vision to your own Tailscale devices only, then makes a new code.");
        anywhere.onclick = async () => {
          anywhere.disabled = true;
          anywhere.textContent = "Turning it on…";
          try { draw(await host.http("POST", "/pairing/tailscale")); } catch (err) {
            anywhere.disabled = false;
            anywhere.textContent = "Use Tailscale for anywhere";
            note.className = "warn small";
            note.textContent = `Tailscale didn't turn on: ${err}`;
          }
        };
        const act = el("div", "pair-act");
        act.append(anywhere);
        text.append(act, note);
      }
    }
    text.append(el("div", "dim small", "The code lets a phone into this Vision: show it only to yours."));
    panel.replaceChildren(code, text);
  };
  show.onclick = async () => {
    if (!panel.hidden) { panel.hidden = true; panel.replaceChildren(); show.textContent = "Show code"; return; }
    show.disabled = true;
    try {
      draw(await host.http("GET", "/pairing"));
      panel.hidden = false;
      show.textContent = "Hide code";
    } catch (err) {
      const missing = /404|not found/i.test(String(err));
      host.toast(missing ? "That computer's Vision is too old to show the code here: update it, or run `vision pair` there." : `Couldn't get the code: ${err}`);
    } finally {
      show.disabled = false;
    }
  };
  const box = section("Phone", setRow("Pair a phone", "A code for the Vision app on an iPhone to scan.", show));
  box.append(panel);
  return box;
}
