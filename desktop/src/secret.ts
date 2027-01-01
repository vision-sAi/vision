// A login's email on screen: blurred until it is clicked, and blurred again by another click, so a shared or
// streamed screen doesn't give the address away. Shown or hidden in one place it is so everywhere, until the
// window closes.

import { icon } from "./icons";
import { el } from "./render";

const LETTERS = "abcdefghkmnopqrstuvwxyz";
const masks = new Map<string, string>();
/** What is drawn under the blur: other letters in the email's shape, so it can't be sharpened back or copied. */
function mask(text: string): string {
  let m = masks.get(text);
  if (!m) masks.set(text, m = text.replace(/[a-z0-9]/gi, () => LETTERS[Math.floor(Math.random() * LETTERS.length)]));
  return m;
}

const shown = new Set<string>();
let drawn: WeakRef<HTMLElement>[] = [];  // also the ones out of the page for now, such as a menu behind its accounts

/**
 * An account's name. An email comes blurred; anything else (a key's last digits) is plain text. Where a click on
 * the name already does something, as in a list to pick from, `eye` puts the showing on a small eye beside it.
 */
export function accountName(text: string, cls = "", eye = false): HTMLElement {
  if (!text.includes("@")) return el("span", cls, text);
  const box = el("span", `secret ${cls}`.trim());
  const words = el("span", "secret-text");
  const hit = eye ? el("span", "secret-eye") : words;
  box.append(words);
  if (eye) box.append(hit);
  hit.tabIndex = 0;
  hit.setAttribute("role", "button");
  const draw = () => {
    const on = shown.has(text);
    box.classList.toggle("shown", on);
    words.textContent = on ? text : mask(text);
    words.title = on ? text : "";  // a long one may be cut short where it stands
    hit.title = on ? (eye ? "" : `${text}\n`) + "Click to hide the email" : "Click to show the email";
    // Blurred to the eye is hidden from a screen reader too.
    if (eye) { words.setAttribute("aria-hidden", String(!on)); hit.setAttribute("aria-label", hit.title); hit.replaceChildren(icon(on ? "EyeOff" : "Eye", 13)); }
    else if (on) hit.removeAttribute("aria-label");
    else hit.setAttribute("aria-label", "Email hidden. Click to show it");
  };
  box.addEventListener("secret", draw);
  drawn.push(new WeakRef(box));
  const flip = (e: Event) => {
    e.preventDefault();
    e.stopPropagation();  // it sits inside buttons that open or pick something
    if (!shown.delete(text)) shown.add(text);
    drawn = drawn.filter((ref) => ref.deref());
    for (const ref of drawn) ref.deref()?.dispatchEvent(new Event("secret"));
  };
  hit.onclick = flip;
  hit.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") flip(e); };
  draw();
  return box;
}
