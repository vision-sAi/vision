// How this window is drawn for the person looking at it: the size of everything in it, stronger contrast and less motion
// (Settings › General). Kept in this window. The last two go by the system until they are changed here, and styles.css reads
// them off <html>: data-contrast="more", data-motion="less".

import { isDesktop } from "./platform";

const root = document.documentElement;

const SYSTEM = { "less-motion": matchMedia("(prefers-reduced-motion: reduce)"), "more-contrast": matchMedia("(prefers-contrast: more)") };
export type Ease = keyof typeof SYSTEM;

/** Whether it is on: as chosen here, else as the system has it. */
export const eased = (what: Ease): boolean => {
  const own = localStorage.getItem(what);
  return own ? own === "on" : SYSTEM[what].matches;
};

/** Turn it on or off. What the system says too isn't kept, so a later change there is followed again. */
export function ease(what: Ease, on: boolean) {
  if (on === SYSTEM[what].matches) localStorage.removeItem(what); else localStorage.setItem(what, on ? "on" : "off");
  show();
}

function show() {
  root.dataset.motion = eased("less-motion") ? "less" : "full";
  if (eased("more-contrast")) root.dataset.contrast = "more"; else delete root.dataset.contrast;
}
for (const asked of Object.values(SYSTEM)) asked.addEventListener("change", show);
show();

// ---------------------------------------------------------------- text size (a browser zooms by itself, per website)

export const SMALLEST = 0.6, LARGEST = 2;
let size = isDesktop ? Number(localStorage.getItem("zoom")) || 1 : 1;

export const zoom = (): number => size;

/** Draw the whole window at this size, and keep it for the next launch. */
export function setZoom(to: number) {
  size = Math.min(LARGEST, Math.max(SMALLEST, Math.round(to * 10) / 10));
  localStorage.setItem("zoom", String(size));
  applyZoom();
  window.dispatchEvent(new Event("zoomed"));
}

// CSS zoom re-lays the page out at the new size, so text stays crisp; the webview's own setZoom scales
// the rendered bitmap and leaves every glyph soft at anything but 1.
function applyZoom() {
  root.style.zoom = size === 1 ? "" : String(size);
  if (size === 1) root.style.removeProperty("--zoom"); else root.style.setProperty("--zoom", String(size));
}
if (size !== 1) applyZoom();
