// General: how the window looks and whether closing it leaves Vision in the tray.

import { invoke, isDesktop, signOut } from "../platform";
import { el } from "../render";
import type { Page } from "./index";
import { section, segmented, setRow, toggle } from "./ui";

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
  },
};
