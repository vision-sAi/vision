// Conductor: how much it says of work under way, and the computers it works on (linking.ts). Both are kept with the Conductor
// itself: every app shows the same.

import { el } from "../render";
import type { Page, SettingsHost } from "./index";
import { addComputer, refresh } from "./index";
import * as linking from "./linking";
import { button, choices, choose, section, setRow, words } from "./ui";

const LEVELS = [
  { value: "all", label: "Everything", hint: "Every step of a job shows in the chat." },
  { value: "points", label: "Turning points", hint: "What a job finds out, and how its tests go." },
  { value: "end", label: "Only the end", hint: "Nothing until it is done, stuck or has a question." },
];
let now = () => shown;
let shown = "", saving = false;

/** Set from another app meanwhile. */
export function changed() {
  if (!saving && shown !== now()) refresh("conductor");
}

function updates(host: SettingsHost): HTMLElement {
  const title = "How much it tells you while a job runs";
  const pick = choices(title, LEVELS, shown, (level) => {
    shown = level;
    saving = true;
    host.http("POST", "conductor/updates", undefined, { level }).then(() => host.readConductor())
      .catch((err) => { host.toast(String(err)); choose(pick, shown = now()); }).finally(() => { saving = false; changed(); });
  });
  pick.classList.add("set-updates");
  words(pick, "updates jobs progress quiet");
  return section(title, pick);
}

export const page: Page = {
  id: "conductor",
  label: "Conductor",
  icon: "Waypoints",
  words: "link computers updates on jobs",
  lead: (host) => `The chat that is always there and runs the rest. Saved on ${host.machine() || "this computer"}.`,
  shown: (host) => host.conductor(),
  async build(body, host) {
    now = host.jobUpdates;
    shown = now();
    if (LEVELS.some((l) => l.value === shown)) body.append(updates(host));
    if (host.other) {
      // Linking is done from the computer this window talks to: it is that one's Conductor the window hears from. So it goes
      // over to this one, until Settings is closed.
      const on = host.conductorOn(), name = host.machine();
      body.append(section("Computers it works on", setRow(on.length ? on.join(", ") : `Only ${name}`, "", button("Change…", () => void host.connect?.()))));
      return;
    }
    const all = await host.computers().catch(() => []);
    body.append(linking.build(host, all, addComputer));
    if (!body.children.length) body.append(el("p", "set-wait", "Update Vision on this computer to change how its Conductor works."));
  },
};
