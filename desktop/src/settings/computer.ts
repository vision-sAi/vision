// Computer: which Vision this window talks to, and the code that pairs a phone with it.

import { el } from "../render";
import type { Page, SettingsHost } from "./index";
import { closeSettings } from "./index";
import { section, setRow } from "./ui";

export const page: Page = {
  id: "computer",
  label: "Computer",
  icon: "Monitor",
  build(body, host) {
    const paired = host.paired();
    const where = host.local() ? "This computer" : paired?.url ?? "";
    const change = el("button", "chip-btn bordered", "Change…");
    change.onclick = () => { closeSettings(); host.showPairing(); };
    const disconnect = el("button", "chip-btn bordered danger", "Disconnect");
    disconnect.onclick = async () => { closeSettings(); await host.disconnect(); };
    const buttons = el("div", "set-buttons");
    buttons.append(change, disconnect);
    let name = host.machine();
    try { name ||= paired?.url ? new URL(paired.url).hostname : ""; } catch { /* not a URL */ }
    body.append(section("Computer", setRow(name || "Vision", where, buttons)));
    body.append(phoneSection(host, name || "this computer"));
  },
};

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
