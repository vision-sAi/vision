// General: how this window looks, what makes it easier to see and use (display.ts), and whether closing it leaves Vision in
// the tray. All of it is this window's own.

import { LARGEST, SMALLEST, ease, eased, setZoom, zoom } from "../display";
import { device, invoke, isDesktop, signOut } from "../platform";
import { el } from "../render";
import type { Page, SettingsHost } from "./index";
import { button, radio, section, setRow, slider, toggle, words } from "./ui";

const THEMES: [value: string, label: string, looks: string[]][] = [
  ["system", "Match my system", ["light", "dark"]], ["light", "Light", ["light"]], ["dark", "Dark", ["dark"]],
];

/** Each theme as a small picture of the window in it. */
function themes(host: SettingsHost): HTMLElement {
  const box = el("div", "set-themes set-cell"), now = localStorage.getItem("appearance") ?? "system";
  box.setAttribute("role", "radiogroup");
  box.setAttribute("aria-label", "Theme");
  for (const [value, label, looks] of THEMES) {
    const tile = el("label", "set-theme"), look = el("span", "set-look"), text = el("span", "set-theme-words");
    for (const l of looks) {
      const win = el("div", l), side = el("span", "side"), pane = el("span", "pane");
      for (const part of [side, pane]) part.append(el("i"), el("i"), el("i"));
      win.append(side, pane);
      look.append(win);
    }
    text.append(radio("set-theme", value, value === now, (v) => {
      if (v === "system") localStorage.removeItem("appearance"); else localStorage.setItem("appearance", v);
      host.applyAppearance();
    }), el("span", "", label));
    tile.append(look, text);
    box.append(tile);
  }
  return words(box, "theme appearance colour color mode night");
}

export const page: Page = {
  id: "general",
  label: "General",
  icon: "Palette",
  lead: () => `How Vision looks and behaves ${isDesktop ? "in this app" : "in this browser"}.`,
  build(body, host) {
    body.append(section("Theme", themes(host)));

    const ease_ = [
      words(setRow("Higher contrast", "Stronger text, borders and outlines. Follows your system until you change it.",
        toggle(eased("more-contrast"), (on) => ease("more-contrast", on))), "accessibility vision low sight readable"),
      words(setRow("Less motion", "Turns off slides and bounces. Follows your system until you change it.",
        toggle(eased("less-motion"), (on) => ease("less-motion", on))), "accessibility animation reduce movement"),
    ];
    if (isDesktop) {  // (a browser makes its pages bigger itself)
      const size = slider({
        min: SMALLEST, max: LARGEST, step: 0.1, value: zoom(), less: "A", more: "A", says: (v) => `${Math.round(v * 100)}%`,
        pick: setZoom,  // once it is let go: the slider would move from under the pointer
      });
      size.classList.add("letters");
      ease_.unshift(words(setRow("Text size", "Makes everything in the window bigger or smaller.", size), "zoom scale font large accessibility"));
      const range = size.querySelector("input")!;
      const follow = () => { if (!range.isConnected) { removeEventListener("zoomed", follow); return; } range.value = String(zoom()); range.dispatchEvent(new Event("input")); };
      addEventListener("zoomed", follow);  // by its keys
    }
    body.append(section("Easier to see and use", ...ease_));

    if (host.hasTray()) {
      body.append(section("Window", words(setRow("Keep running when closed", "Vision stays in the tray, so replies and agents can still notify you.",
        toggle(localStorage.getItem("keep-in-tray") !== "off", (on) => {
          localStorage.setItem("keep-in-tray", on ? "on" : "off");
          invoke("set_keep_in_tray", { on });
        })), "background quit exit minimize")));
    }
    if (!isDesktop) {
      body.append(section("This browser", setRow("Signed in to Vision", `Sign out when you finish on a shared ${device}.`,
        button("Sign out", () => signOut().catch((err) => host.toast(String(err)))))));
    }
  },
};
