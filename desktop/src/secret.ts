// A login's email on screen: blurred until it is clicked, and blurred again by another click, so a shared or
// streamed screen doesn't give the address away. Shown or hidden in one place it is so everywhere, until the
// window closes.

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
 * An account's name. An email comes blurred; anything else (a key's last digits) is plain text. In a row
 * that opens or picks something, a click on the email is only ever this; the rest of the row does the other.
 */
export function accountName(text: string, cls = ""): HTMLElement {
  if (!text.includes("@")) return el("span", cls, text);
  const box = el("span", `secret ${cls}`.trim());
  const words = el("span", "secret-text");
  box.append(words);
  words.tabIndex = 0;
  words.setAttribute("role", "button");
  const draw = () => {
    const on = shown.has(text);
    box.classList.toggle("shown", on);
    words.textContent = on ? text : mask(text);
    // (Its title has all of it: a long one may be cut short where it stands.)
    words.title = on ? `${text}\nClick to hide the email` : "Click to show the email";
    // Blurred to the eye is hidden from a screen reader too.
    if (on) words.removeAttribute("aria-label");
    else words.setAttribute("aria-label", "Email hidden. Click to show it");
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
  words.onclick = flip;
  words.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") flip(e); };
  draw();
  return box;
}
