// Notifications: which kinds the desktop shows, a sound (the app's: a browser has its own), quiet hours, and the
// system's permission. main.ts asks `allowed(kind)` before each one; the sidebar badge and the tray keep counting whatever is muted.

import { device, isDesktop, isPermissionGranted, requestPermission, sendNotification } from "../platform";
import { el } from "../render";
import type { Page, SettingsHost } from "./index";
import { refresh } from "./index";
import { button, note, section, setRow, toggle, words } from "./ui";

/** What a notification is about: each has its switch. */
export type Kind = "conductor" | "replies" | "asks";

const KINDS: [Kind, string, string][] = [
  ["conductor", "Conductor", "Something it runs for you is done, is stuck, or needs an answer."],
  ["replies", "Replies", "A reply finishes, a scheduled prompt's too, while you're in another window."],
  ["asks", "Questions", "A chat asks you something."],
];

interface Prefs { off: Kind[]; sound: boolean; quiet: { on: boolean; from: string; to: string } }

function prefs(): Prefs {
  let saved: Partial<Prefs> = {};
  try { saved = JSON.parse(localStorage.getItem("notifications") ?? "{}"); } catch { /* start over */ }
  return { off: saved.off ?? [], sound: saved.sound ?? true, quiet: { on: false, from: "22:00", to: "08:00", ...saved.quiet } };
}

function save(change: (p: Prefs) => void) {
  const p = prefs();
  change(p);
  localStorage.setItem("notifications", JSON.stringify(p));
}

const isMac = () => document.documentElement.dataset.os === "macos" || /Mac/.test(navigator.platform);
const minutes = (hhmm: string) => { const [h, m] = hhmm.split(":").map(Number); return (h || 0) * 60 + (m || 0); };

/** Inside quiet hours at `now`. The window may run past midnight (22:00 to 08:00). */
export function quiet(now = new Date()): boolean {
  const q = prefs().quiet;
  if (!q.on) return false;
  const t = now.getHours() * 60 + now.getMinutes(), from = minutes(q.from), to = minutes(q.to);
  return from <= to ? t >= from && t < to : t >= from || t < to;
}

/** Whether a notification of this kind may be shown now. */
export function allowed(kind: Kind, now = new Date()): boolean {
  return !prefs().off.includes(kind) && !quiet(now);
}

/** What to add to a notification for its sound: a system sound by name, or nothing when it's off. */
export function sound(): { sound?: string } {
  if (!prefs().sound) return {};
  return { sound: isMac() ? "Glass" : "message-new-instant" };
}

export const page: Page = {
  id: "notifications",
  label: "Notifications",
  icon: "Bell",
  words: "alerts",
  lead: () => `What ${isDesktop ? "this computer" : "this browser"} tells you while you're busy with something else.`,
  async build(body, host) {
    const cant = isDesktop ? "" : whyNot();
    if (cant) { body.append(el("p", "set-wait", cant)); return; }
    const p = prefs();
    body.append(section("Tell me about", ...KINDS.filter(([kind]) => kind !== "conductor" || host.conductor()).map(([kind, label, hint]) => {
      const row = setRow(label, hint, toggle(!p.off.includes(kind), (on) =>
        save((q) => { q.off = q.off.filter((k) => k !== kind); if (!on) q.off.push(kind); })));
      row.dataset.kind = kind;
      return row;
    }), ...(isDesktop ? [] : [note("These show while Vision is open in a tab. Work goes on without one, and is there when you come back.")]),
    // A reminder is put on the screen by the computer Vision runs on (server.py's notify-send), not here.
    note("Reminders show on the computer Vision runs on, and on a paired phone.")));

    if (isDesktop) body.append(section("Sound", words(setRow("Play a sound", "The system's message sound, with each notification.",
      toggle(p.sound, (on) => save((q) => { q.sound = on; }))), "silent mute")));

    const time = (value: string, name: string, set: (q: Prefs, v: string) => void) => {
      const input = el("input", "select") as HTMLInputElement;
      input.type = "time";
      input.value = value;
      input.disabled = !p.quiet.on;
      input.setAttribute("aria-label", name);
      input.onchange = () => { if (input.value) save((q) => set(q, input.value)); };
      return input;
    };
    const from = time(p.quiet.from, "Quiet from", (q, v) => { q.quiet.from = v; });
    const to = time(p.quiet.to, "Quiet until", (q, v) => { q.quiet.to = v; });
    from.classList.add("quiet-from");
    to.classList.add("quiet-to");
    const span = el("div", "set-buttons quiet-span");
    span.append(from, el("span", "dim small", "to"), to);
    const pause = toggle(p.quiet.on, (on) => { save((q) => { q.quiet.on = on; }); from.disabled = to.disabled = !on; });
    pause.classList.add("quiet-on");
    body.append(section("Quiet hours",
      words(setRow("Pause notifications", `Nothing notifies in these hours. The sidebar ${isDesktop ? "and the tray still keep" : "still keeps"} count.`, pause), "do not disturb night"),
      words(setRow("Every day from", `By this ${device}'s clock.`, span), "do not disturb night time")));

    const granted = await isPermissionGranted().catch(() => false), who = isDesktop ? "The system" : "Your browser";
    let control: HTMLElement;
    if (granted) control = el("span", "dim set-permission", "Allowed");
    else {
      control = button("Allow…", async () => {
        const answer = await requestPermission().catch(() => "denied");
        if (answer !== "granted") blocked(host);
        refresh("notifications");
      }, { cls: "chip-btn bordered set-permission" });
    }
    const test = button("Send", async () => {
      if (!(await isPermissionGranted().catch(() => false))) { blocked(host); return; }
      sendNotification({ title: "Vision", body: "Notifications are working.", ...sound() });
    }, { cls: "chip-btn bordered set-test" });
    body.append(section(isDesktop ? "System" : "Browser",
      setRow("Permission", granted ? `${who} lets Vision show notifications.` : `${who} isn't letting Vision show notifications yet.`, control),
      setRow("Send a test notification", "Shows one now, whatever the switches above say.", test)));
  },
};

/** Why no page can show one here; "" where one can. */
function whyNot(): string {
  if (!window.isSecureContext) return "Browsers show notifications only for a secure address. Open Vision over HTTPS to get them.";
  // A phone has them come from a page that isn't open, by a push service: Vision pushes to its own iPhone app only.
  const apple = /iPhone|iPad/.test(navigator.userAgent) || (isMac() && navigator.maxTouchPoints > 1);
  if (apple) return "A page can't show notifications here. The Vision app for iPhone does.";
  if (!("Notification" in window) || /Android.*Chrome\//.test(navigator.userAgent)) return "This browser can't show a page's notifications. The sidebar and the title of the tab still keep count.";
  return "";
}

function blocked(host: SettingsHost) {
  if (!isDesktop) { host.toast("Allow notifications for this website in your browser's site settings."); return; }
  host.toast(isMac() ? "Notifications are off for Vision: turn them on in System Settings › Notifications."
    : "Notifications are off for Vision in the system's settings.");
}
