// About: which versions are running, and updating them: this app (from GitHub's releases), Vision on the
// computer (`vision upgrade`, run from here when that computer is this one, by the computer itself when a browser asks)
// and the provider CLIs there.

import { copyText, getVersion, invoke, isDesktop, openUrl } from "../platform";
import { icon } from "../icons";
import { Json, el } from "../render";
import type { Page, SettingsHost } from "./index";
import { button as push, section, setRow, words } from "./ui";

const RELEASES = "https://github.com/vision-sAi/vision/releases";

/** Whether a copy installed this way (lib.rs, install_kind) updates itself in place: the Mac app, an AppImage and a
 *  Windows install do; an rpm or deb is the system's to update, so it is offered the download. One answer for
 *  the sidebar's row and this page: they disagreed once, and on Windows this page only opened the browser. */
export const selfUpdates = (kind: string) => kind === "app" || kind === "appimage" || kind === "installer";
const GUIDE = "https://github.com/vision-sAi/vision/blob/master/docs/guide.md";

export const page: Page = {
  id: "about",
  label: "About and updates",
  icon: "Info",
  words: "version upgrade release",
  lead: (host) => `Which versions run here${host.local() ? "" : ` and on ${host.machine() || "the computer"}`}, and newer ones when they are out.`,
  async build(body, host) {
    const [version, kind] = await Promise.all([
      getVersion().catch(() => ""),
      invoke<string>("install_kind").catch(() => "dev"),
    ]);
    const link = (label: string, hint: string, url: string) => words(setRow(label, hint, push("Open", () => { openUrl(url).catch((err) => host.toast(String(err))); })), "help docs changelog");
    if (isDesktop) body.append(appSection(version, kind, host));  // the website is part of the Vision it comes from
    body.append(serverSection(host), cliSection(host), section("Links",
      link("Release notes", isDesktop ? "Every version of Vision and this app, and what changed." : "Every version of Vision and its apps, and what changed.", RELEASES),
      link("Guide", "How Vision works: its settings, commands and the apps.", GUIDE)));
  },
};

/** A row whose hint changes as things happen (setRow's stays as it was given). */
function liveRow(label: string, hint: string, control: HTMLElement): [HTMLElement, HTMLElement] {
  const row = setRow(label, "", control);
  const text = el("div", "dim small set-hint", hint);
  text.setAttribute("role", "status");
  row.querySelector(".set-text")!.append(text);
  return [row, text];
}

/** This app: its version, and a look for a newer one (installed in place where the app updates itself). */
function appSection(version: string, kind: string, host: SettingsHost): HTMLElement {
  const button = el("button", "chip-btn bordered", "Check for updates") as HTMLButtonElement;
  const [row, hint] = liveRow(`Vision desktop ${version}`, kind === "dev" ? "A development build. Updates come with releases." : "", button);
  if (kind === "dev") { button.remove(); return section("This app", row); }
  const updatesItself = selfUpdates(kind);
  button.onclick = async () => {
    button.disabled = true;
    button.textContent = "Checking…";
    hint.textContent = "";
    try {
      const found = await host.checkAppUpdate();
      button.disabled = false;
      if (!found) {
        hint.textContent = "This is the newest version.";
        button.textContent = "Check for updates";
        return;
      }
      hint.textContent = `Vision desktop ${found.version} is out.`;
      button.textContent = updatesItself ? "Restart to update" : "Download";
      button.onclick = async () => {
        if (!updatesItself) { host.installAppUpdate(); return; }  // the releases page: a package updates with the system
        button.disabled = true;
        button.textContent = "Downloading…";
        hint.textContent = `Getting Vision desktop ${found.version}. The app restarts when it's in.`;
        try { await host.installAppUpdate(); } catch (err) {
          hint.textContent = `The update didn't install: ${err}`;
          button.textContent = "Download";
          button.disabled = false;
          button.onclick = () => openUrl(RELEASES);
        }
      };
    } catch (err) {
      hint.textContent = `Couldn't look for updates: ${err}`;
      button.textContent = "Try again";
      button.disabled = false;
    }
  };
  return section("This app", row);
}

/** Claude Code, Codex and Grok on the computer: each one's version, and a button only when a newer one is
 *  out. The computer runs the update itself, so it carries on with Settings closed; this looks in on it. */
function cliSection(host: SettingsHost): HTMLElement {
  const box = el("div");
  const load = async () => {
    const rows: Json[] = (await host.http("GET", "clis")).clis;
    box.replaceChildren(...(rows.length ? [section("Command-line tools", ...rows.map(cliRow))] : []));
    if (rows.some((r) => r.updating)) setTimeout(poll, 2000);
  };
  // A missed look (the connection dropped for a moment) mustn't leave a row on "Updating…" for good.
  const poll = () => { if (box.isConnected) load().catch(() => setTimeout(poll, 5000)); };
  const cliRow = (r: Json) => {
    const button = el("button", "chip-btn bordered", r.updating ? "Updating…" : r.failed ? "Try again" : "Update") as HTMLButtonElement;
    button.disabled = !!r.updating;
    button.onclick = async () => {
      button.disabled = true;
      button.textContent = "Updating…";
      try {
        await host.http("POST", "clis/update", undefined, { provider: r.provider });
      } catch (err) {
        host.toast(`Couldn't update ${r.label}: ${err}`);
        button.textContent = "Try again";
        button.disabled = false;
        return;
      }
      poll();
    };
    const hint = r.updating ? "Getting the newest version."
      : r.latest && r.failed ? `The update didn't finish: ${r.failed}`
      : r.latest ? `${r.latest} is out.`
      : r.known ? "Up to date." : "Couldn't check for updates.";
    const row = setRow(r.version ? `${r.label} ${r.version}` : r.label, hint, button);
    if (!r.updating && !r.latest) button.remove();
    return row;
  };
  load().catch(() => {});  // a Vision from before this has no such list: no section
  return box;
}

/** Why the computer couldn't say whether its Vision is up to date, and what to do about it. */
function cantTell(why: string): string {
  if (why === "git") return "Vision needs Git to check for updates. Install it from git-scm.com, then run `vision upgrade` in a new terminal.";
  if (why === "tarball") return "Vision was installed without Git, so it can't check for updates. Run `vision upgrade` in a terminal to fix that.";
  return "Couldn't reach where Vision updates from. Try again in a bit.";
}

let drawn: { box: HTMLElement; host: SettingsHost } | null = null;  // the part below, as the page has it

/** An update started from a page went a step further: its row says so. */
export function updateChanged() {
  if (drawn?.box.isConnected) drawn.box.replaceWith(serverSection(drawn.host));
}

/** Vision on the computer this window talks to: its version, and how to update it when a newer one is out. */
function serverSection(host: SettingsHost): HTMLElement {
  const box = serverBox(host);
  drawn = { box, host };
  return box;
}

function serverBox(host: SettingsHost): HTMLElement {
  const where = host.local() ? "this computer" : host.machine() || "the computer";
  const version = host.serverVersion();
  const how = host.serverUpdate();
  // Only the installed Vision updates itself; a working checkout gets its git command shown instead.
  const upgradable = !!how && host.local() && how === "vision upgrade";
  const button = el("button", "chip-btn bordered", "Upgrade Vision") as HTMLButtonElement;
  const [row, hint] = liveRow(version ? `Vision ${version}` : "Vision", how ? "A newer version is out." : "Up to date.", button);
  const box = section(`Vision on ${where}`, row);
  const going = host.updateProgress();
  if (going || host.canUpdate()) {  // in a browser: the computer does it, and says how it goes
    if (going) hint.textContent = going.text;
    button.textContent = !going ? "Update Vision" : going.state === "failed" ? "Try again" : going.state === "installing" ? "Updating…" : "Updated";
    button.disabled = !!going && going.state !== "failed";
    button.onclick = () => { button.disabled = true; host.startUpdate(); };
    return box;
  }
  if (!upgradable) button.remove();
  if (!how) {
    const look = el("button", "chip-btn bordered", "Check for updates") as HTMLButtonElement;
    row.append(look);
    look.onclick = async () => {
      look.disabled = true;
      look.textContent = "Checking…";
      try {
        const found = await host.checkServerUpdate();
        if (found.update) { box.replaceWith(serverSection(host)); return; }  // drawn again with its way to update
        hint.textContent = found.known ? "Up to date." : cantTell(found.why);
      } catch (err) {
        hint.textContent = `Couldn't look for updates: ${err}`;
      }
      look.textContent = "Check for updates";
      look.disabled = false;
    };
    return box;
  }
  if (upgradable) {
    button.onclick = async () => {
      button.disabled = true;
      button.textContent = "Upgrading…";
      const lines: string[] = [];
      const code = await host.upgradeServer((t) => { if (t.trim()) { lines.push(t); hint.textContent = t.slice(0, 90); } });
      hint.textContent = code === 0
        ? "Updated. Vision restarts once every reply has finished, and this window reconnects by itself."
        : `The update stopped: ${lines.slice(-1)[0] ?? "no output"}`;
      button.textContent = code === 0 ? "Upgraded" : "Try again";
      button.disabled = code === 0;
    };
    return box;
  }
  hint.textContent = `A newer version is out. To update, run this on ${where}:`;
  const command = el("div", "set-command");
  const copy = el("button", "icon-btn");
  copy.title = "Copy";
  copy.setAttribute("aria-label", "Copy the command");
  copy.append(icon("Copy", 16));
  copy.onclick = () => copyText(how).then(() => host.toast("Copied."), () => {});
  command.append(el("code", "", how), copy);
  box.append(command);
  return box;
}
