// Small movements that say what changed: words whose shared letters slide to their new places, numbers that roll,
// icons that blur into the next one, and a working ring that closes into a check.
//
// A streaming reply is drawn afresh many times a second, so an animation can't live in the element it began in.
// What a line last said is remembered by a key, with when it changed, and a fresh element takes the movement up
// where the last one had got to. Under Less motion (display.ts) everything simply changes.

import { eased } from "./display";
import { icon, IconName } from "./icons";

const WORDS_MS = 340;
const ROLL_MS = 420;
const FLIP_MS = 410;        // a switch, as long as in styles.css
const RING_MS = 1250;       // closing, its check, and the moment it is held
const EASE = "cubic-bezier(0.22, 1, 0.36, 1)";
const LONGEST = 90;         // letters moved one by one; a longer line fades across

export const still = () => eased("less-motion");

// ---------------------------------------------------------------- what changed, across redraws

interface Seen { value: string; from: string; at: number }
const seen = new Map<string, Seen>();

/** What `key` was before it became `value`, and how long ago that was; null once it's over, or the first time. */
function since(key: string, value: string, lasts: number): { from: string; ran: number } | null {
  const now = performance.now(), was = seen.get(key);
  if (!was) {
    if (seen.size > 600) seen.delete(seen.keys().next().value!);
    seen.set(key, { value, from: value, at: -Infinity });
    return null;
  }
  if (was.value !== value) { was.from = was.value; was.value = value; was.at = now; }
  const ran = now - was.at;
  return ran < lasts && was.from !== value && !still() ? { from: was.from, ran } : null;
}

/** Another page or chat came up, or the line `key` went away: what comes next hasn't changed, it is new. */
export function forget(key?: string) {
  if (key === undefined) seen.clear(); else seen.delete(key);
}

// ---------------------------------------------------------------- words and numbers

const last = new WeakMap<HTMLElement, string>();  // an element that stays → the words it was given, so they aren't started again
const timers = new WeakMap<HTMLElement, number>();

/** Put `text` in `node`; if it is a change from what was last said under `key`, it moves there. */
export function say(node: HTMLElement, key: string, text: string): HTMLElement {
  const changed = since(key, text, Math.max(WORDS_MS, ROLL_MS));
  if (last.get(node) === text) return node;
  last.set(node, text);
  settle(node, text);
  // Once it is in the page, and before that is painted.
  if (changed) queueMicrotask(() => move(node, changed.from, text, changed.ran));
  return node;
}

/** The same for an element that stays where it is and changes by a click ("Copy" → "Copied"). */
export function reword(node: HTMLElement, text: string) {
  const from = node.textContent ?? "";
  settle(node, text);
  if (from && from !== text && !still()) move(node, from, text, 0);
}

function settle(node: HTMLElement, text: string) {
  clearTimeout(timers.get(node));
  node.classList.remove("moving");
  node.textContent = text;
}

const bare = (text: string) => text.replace(/\d+/g, "#");

function move(node: HTMLElement, from: string, to: string, ran: number) {
  if (!node.isConnected || node.textContent !== to || node.querySelector("mark") || !node.getClientRects().length) return;
  if (/\d/.test(to) && bare(from) === bare(to)) roll(node, from, to, ran);
  else slide(node, from, to, ran);
}

/** Where each letter sits, from the element's left edge, in its own px (⌘+ zooms the page). */
function places(node: HTMLElement, count: number): { left: number; wide: number }[] {
  const text = node.firstChild, box = node.getBoundingClientRect();
  const k = box.width / node.offsetWidth || 1;
  const range = document.createRange();
  return Array.from({ length: count }, (_, i) => {
    range.setStart(text!, i);
    range.setEnd(text!, i + 1);
    const r = range.getBoundingClientRect();
    return { left: (r.left - box.left) / k, wide: r.width / k };
  });
}

/** The letters two lines share, in order: [place in `a`, place in `b`], the longest such run. */
export function shared(a: string, b: string): [number, number][] {
  const n = a.length, m = b.length;
  const best = Array.from({ length: n + 1 }, () => new Uint8Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    best[i][j] = a[i] === b[j] ? best[i + 1][j + 1] + 1 : Math.max(best[i + 1][j], best[i][j + 1]);
  }
  const pairs: [number, number][] = [];
  for (let i = 0, j = 0; i < n && j < m;) {
    if (a[i] === b[j] && best[i][j] === best[i + 1][j + 1] + 1) pairs.push([i++, j++]);
    else if (best[i + 1][j] >= best[i][j + 1]) i++; else j++;
  }
  return pairs;
}

const play = (node: Element, frames: Keyframe[], ms: number, ran: number, delay = 0, easing = EASE) => {
  // Filled only backwards: each ends as it looks at rest, and what leaves is invisible in the styles.
  node.animate(frames, { duration: ms, delay, easing, fill: "backwards" }).currentTime = ran;
};

/** A letter that is leaving: drawn by CSS from `data-was`, so the line's own text is right throughout. */
function ghost(letter: string, left: number): HTMLElement {
  const g = document.createElement("span");
  g.className = "was";
  g.dataset.was = letter;
  g.style.left = `${left}px`;
  return g;
}

function finish(node: HTMLElement, to: string, ms: number) {
  timers.set(node, window.setTimeout(() => { if (node.classList.contains("moving")) settle(node, to); }, Math.max(0, ms)));
}

function slide(node: HTMLElement, from: string, to: string, ran: number) {
  const pairs = from.length <= LONGEST && to.length <= LONGEST ? shared(from, to) : [];
  // Lines with little in common would be letters flying about: those fade across instead.
  const letters = (t: string) => t.replace(/\s/g, "").length;
  if (letters(pairs.map(([i]) => from[i]).join("")) < Math.min(letters(from), letters(to)) * 0.6) {
    play(node, [{ opacity: 0.15, filter: "blur(3px)" }, { opacity: 1, filter: "blur(0)" }], WORDS_MS, ran);
    return;
  }
  const wide = node.offsetWidth;
  node.textContent = from;
  const wasWide = node.offsetWidth, was = places(node, from.length);
  node.textContent = "";
  const spans = Array.from({ length: to.length }, (_, i) => {
    const s = document.createElement("span");
    s.textContent = to[i];
    return s;
  });
  node.classList.add("moving");
  node.append(...spans);
  const edge = node.getBoundingClientRect(), k = edge.width / node.offsetWidth || 1;
  const now = spans.map((s) => (s.getBoundingClientRect().left - edge.left) / k);
  const came = new Map(pairs.map(([i, j]) => [j, i])), kept = new Set(pairs.map(([i]) => i));
  spans.forEach((s, j) => {
    const i = came.get(j);
    if (i === undefined) play(s, [{ opacity: 0, filter: "blur(3px)" }, { opacity: 1, filter: "blur(0)" }], WORDS_MS * 0.7, ran, WORDS_MS * 0.3);
    else if (Math.abs(was[i].left - now[j]) > 0.3) play(s, [{ transform: `translateX(${was[i].left - now[j]}px)` }, { transform: "none" }], WORDS_MS, ran);
  });
  [...from].forEach((letter, i) => {
    if (kept.has(i) || !letter.trim()) return;
    const g = ghost(letter, was[i].left);
    node.append(g);
    play(g, [{ opacity: 1, filter: "blur(0)" }, { opacity: 0, filter: "blur(3px)" }], WORDS_MS * 0.45, ran);
  });
  // What follows on the line glides with it instead of jumping.
  if (Math.abs(wasWide - wide) > 0.5) play(node, [{ width: `${wasWide}px` }, { width: `${wide}px` }], WORDS_MS, ran);
  finish(node, to, WORDS_MS - ran);
}

/** Only the digits that changed turn, the last one first, up for more and down for less. */
function roll(node: HTMLElement, from: string, to: string, ran: number) {
  const value = (t: string) => Number(t.match(/\d+/)?.[0] ?? 0);
  const up = value(to) >= value(from) ? 1 : -1;
  const digits = (t: string) => [...t.matchAll(/\d+/g)].map((m) => ({ at: m.index!, text: m[0] }));
  const old = digits(from), fresh = digits(to);
  node.textContent = "";
  node.classList.add("moving");
  let at = 0, turned = 0;
  const turns: [HTMLElement, string, number][] = [];
  fresh.forEach((run, n) => {
    if (run.at > at) node.append(to.slice(at, run.at));
    const before = old[n].text.padStart(run.text.length, " ").slice(-run.text.length);
    [...run.text].forEach((digit, i) => {
      const s = document.createElement("span");
      s.textContent = digit;
      node.append(s);
      if (digit !== before[i]) turns.push([s, before[i].trim(), turned = run.text.length - 1 - i]);
    });
    at = run.at + run.text.length;
  });
  if (at < to.length) node.append(to.slice(at));
  for (const [s, before, place] of turns) {
    const delay = place * 45, ms = ROLL_MS - Math.min(turned, 3) * 45;
    play(s, [{ transform: `translateY(${0.75 * up}em)`, opacity: 0, filter: "blur(2px)" }, { transform: "none", opacity: 1, filter: "blur(0)" }], ms, ran, delay);
    if (!before) continue;
    // Beside the digit rather than in it, or it would move with it.
    const g = ghost(before, s.offsetLeft);
    node.append(g);
    play(g, [{ transform: "none", opacity: 1, filter: "blur(0)" }, { transform: `translateY(${-0.75 * up}em)`, opacity: 0, filter: "blur(2px)" }], ms, ran, delay);
  }
  finish(node, to, ROLL_MS + 90 - ran);
}

// ---------------------------------------------------------------- icons

/** The icon in `host` becomes another: the old one blurs away as the new one comes into focus. */
export function swapIcon(host: HTMLElement, name: IconName, size: number) {
  const old = host.querySelector<SVGElement>(":scope > svg.icon:not(.leaving)");
  const fresh = icon(name, size);
  host.querySelectorAll(":scope > svg.leaving").forEach((g) => g.remove());
  if (!old) { host.prepend(fresh); return; }
  const was = old.getBoundingClientRect();
  old.replaceWith(fresh);
  if (still() || !was.width || !host.isConnected) return;
  const box = host.getBoundingClientRect(), k = box.width / host.offsetWidth || 1;
  if (getComputedStyle(host).position === "static") host.style.position = "relative";
  old.classList.add("leaving");
  old.style.left = `${(was.left - box.left) / k - host.clientLeft}px`;
  old.style.top = `${(was.top - box.top) / k - host.clientTop}px`;
  host.append(old);
  play(old, [{ opacity: 1, transform: "none", filter: "blur(0)" }, { opacity: 0, transform: "scale(0.5)", filter: "blur(4px)" }], 200, 0);
  play(fresh, [{ opacity: 0, transform: "scale(0.5)", filter: "blur(4px)" }, { opacity: 1, transform: "none", filter: "blur(0)" }], 280, 0, 50);
  setTimeout(() => old.remove(), 220);
}

// ---------------------------------------------------------------- the working ring

const TURN_MS = 800;  // one turn of the ring, as in styles.css
const SVG = "http://www.w3.org/2000/svg";

const shape = (tag: string, cls: string, attrs: Record<string, string>) => {
  const node = document.createElementNS(SVG, tag);
  node.setAttribute("class", cls);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};

/** How something at work stands: a ring that turns, then a check (or `end`, the icon for another way to stop).
 * Seen finishing, the ring closes first and the check is drawn in it; `state` goes on the element as its class.
 * With a `key` it knows the change from the state it was last drawn in. */
export function ring(state: string, key = "", end?: [IconName, number]): HTMLElement {
  const s = document.createElement("span");
  s.className = `state ${state}`;
  const ended = key ? since(key, state, RING_MS) : null;
  if (state === "running") {
    // Every ring is at the same point of its turn, so one drawn afresh goes on from where it was.
    s.style.setProperty("--spun", `-${Math.round(performance.now() % TURN_MS)}ms`);
    return s;
  }
  const closing = ended?.from === "running";
  if (end) s.append(icon(...end));
  if (!end || closing) {
    const svg = shape("svg", "ring", { viewBox: "0 0 16 16", width: "16", height: "16", "aria-hidden": "true" });
    if (closing) svg.append(shape("circle", "arc", { cx: "8", cy: "8", r: "5.5", pathLength: "100" }));
    if (!end) svg.append(shape("circle", "disc", { cx: "8", cy: "8", r: "7" }),
      shape("path", "tick", { d: "M4.9 8.3 7.1 10.4 11.1 5.9", pathLength: "100" }));
    s.append(svg);
  }
  if (closing) {
    s.classList.add("closing");
    s.style.setProperty("--ran", `-${Math.round(ended!.ran)}ms`);
    s.style.setProperty("--from", `${Math.round(((performance.now() - ended!.ran) % TURN_MS) / TURN_MS * 360)}deg`);
    setTimeout(() => s.classList.remove("closing"), RING_MS - ended!.ran);
  }
  return s;
}

// ---------------------------------------------------------------- a switch

/** The switch `key` is now `on`. One in the page moves by its own styles; `fresh`, one drawn in its place, goes on
 *  from where that one's knob was. */
export function flipped(key: string, on: boolean, fresh?: HTMLElement) {
  const changed = since(key, on ? "on" : "off", FLIP_MS);
  if (!changed || !fresh) return;
  const began = performance.now() - changed.ran, [front, back] = on ? ["right", "left"] : ["left", "right"];
  const go = () => {
    const ran = performance.now() - began;
    if (ran > FLIP_MS) return;
    // The knob is a pseudo-element: there is none to move until the switch is in the page and has its styles.
    if (!fresh.isConnected) { requestAnimationFrame(go); return; }
    getComputedStyle(fresh, "::after").left;
    for (const [end, from, to, duration, delay, easing] of [
      [front, "21px", "3px", 160, 0, "cubic-bezier(0.3, 0, 0.2, 1)"],
      [back, "3px", "21px", 380, 30, "cubic-bezier(0.34, 1.7, 0.5, 1)"],
    ] as [string, string, string, number, number, string][]) {
      fresh.animate([{ [end]: from }, { [end]: to }], { duration, delay, easing, fill: "backwards", pseudoElement: "::after" }).currentTime = ran;
    }
  };
  requestAnimationFrame(go);
}
