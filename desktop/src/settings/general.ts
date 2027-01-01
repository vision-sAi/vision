// General: how the window looks, whether closing it leaves Vision in the tray, and how much Conductor says of work under way
// (that one is the computer's: every app shows the same).

import { invoke, isDesktop, signOut } from "../platform";
import { el } from "../render";
import type { Page, SettingsHost } from "./index";
import { refresh } from "./index";
import { section, segmented, setRow, toggle } from "./ui";

const LEVELS: [string, string][] = [["all", "Everything"], ["points", "Turning points"], ["end", "Only the end"]];
const SAYS: Record<string, string> = {
  all: "Every step of a job shows in the chat.",
  points: "What a job finds out, and how its tests go.",
  end: "Nothing until it is done, stuck or asks.",
};
let shown = "", saving = false;

/** Set from another app meanwhile. */
export function conductorChanged() {
  if (!saving && shown !== now()) refresh("general");
}
let now = () => shown;

function updatesRow(host: SettingsHost): HTMLElement {
  const pick = segmented(LEVELS, shown, (level) => {
    shown = level;
    hint.textContent = SAYS[level];
    saving = true;
    host.http("POST", "conductor/updates", undefined, { level }).then(() => host.readConductor())
      .catch((err) => host.toast(String(err))).finally(() => { saving = false; conductorChanged(); });
  });
  pick.classList.add("set-updates");
  const row = setRow("Updates on jobs", SAYS[shown], pick), hint = row.querySelector<HTMLElement>(".dim")!;
  return row;
}

export const page: Page = {
  id: "general",
  label: "General",
  icon: "Palette",
  build(body, host) {
    if (!isDesktop) {
      const leave = el("button", "chip-btn bordered", "Sign out");
      leave.onclick = () => signOut().catch((err) => host.toast(String(err)));
      body.append(section("Browser session", setRow("Signed in to Vision", "Sign out when you finish on a shared computer.", leave)));
    }
    body.append(section("Appearance", setRow("Theme", `System follows your ${isDesktop ? "desktop" : "device"}'s light or dark setting.`,
      segmented([["system", "System"], ["light", "Light"], ["dark", "Dark"]], localStorage.getItem("appearance") ?? "system", (v) => {
        if (v === "system") localStorage.removeItem("appearance"); else localStorage.setItem("appearance", v);
        host.applyAppearance();
      }))));

    if (host.hasTray()) {
      body.append(section("Window", setRow("Keep running in the tray", "Closing the window leaves Vision running, so replies and agents can still notify you.",
        toggle(localStorage.getItem("keep-in-tray") !== "off", (on) => {
          localStorage.setItem("keep-in-tray", on ? "on" : "off");
          invoke("set_keep_in_tray", { on });
        }))));
    }

    now = host.jobUpdates;
    shown = now();
    if (SAYS[shown]) body.append(section("Conductor", updatesRow(host)));
  },
};
