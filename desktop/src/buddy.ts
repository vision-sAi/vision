// Vision's face: a soft little violet capsule (Pip's shape from the app icon) with a sprout on top, lit from above:
// a gentle gradient, a rim of light along its top, a shadow on the ground, and eyes with a catchlight. Enough to sit
// off the page, never glossy. SVG with SMIL animation, no library. ios/VisionRemote/Shared/Buddy.swift draws the same.

export type Mood = "curious" | "petted";

const BLUSH = "#ff85ad";
const HEART = "M0 3C-3.4 0.4 -4.4 -1.2 -4.4 -2.6C-4.4 -4.6 -1.8 -5.4 0 -3.2C1.8 -5.4 4.4 -4.6 4.4 -2.6C4.4 -1.2 3.4 0.4 0 3Z";
const H = (h: number, s: number, l: number, a = 1) => `hsla(${h},${s}%,${l}%,${a})`;
const f = (n: number) => (+n).toFixed(2);
let uid = 0;

/** A step: [time 0–1, x, y] in steps of 4 units; the body eases from one to the next. */
type Step = [number, number, number];
interface MoodDef {
  dur: number; still: number; eyes: string;
  hop?: Step[]; blink?: boolean; extras?: string[];
}

export const MOODS: Record<Mood, MoodDef> = {
  curious: { dur: 3.2, still: .8, eyes: "open", blink: true },
  // Being stroked on the home page: a contented bob, cheeks pink, hearts rising.
  petted: { dur: 1.6, still: .4, eyes: "happy", hop: [[0, 0, 0], [.5, 0, -.3]], extras: ["hearts", "blush"] },
};

// ---------------------------------------------------------------- the shapes

// Paths keep to M L H V Q C Z, which Buddy.swift reads as they are. The body spans 15–85 across and 38–78 down (the phone sizes Vision's face by it); the eyes sit at 38 and 62.
const STEP = 4, EYE_Y = 57, EYE_X = 12.5, EYE_SCALE = 1.35;
export const BODY = "M30 38H70C78.28 38 85 44.72 85 53V63C85 71.28 78.28 78 70 78H30C21.72 78 15 71.28 15 63V53C15 44.72 21.72 38 30 38Z";
const RIM = "M21.5 46Q24.5 41 31 41H69Q75.5 41 78.5 46"; // the light along its top edge
const FEET = "M25 74h11v5q0 3.5-3.5 3.5h-4q-3.5 0-3.5-3.5ZM64 74h11v5q0 3.5-3.5 3.5h-4q-3.5 0-3.5-3.5Z";
// Vision's violet: the body from its top to its bottom, what lies in its shade, and the ink of its eyes.
const TOP = H(248, 58, 70), BOTTOM = H(248, 54, 55), LOW = H(248, 48, 44), INK = H(248, 35, 12);

/** One eye, drawn as the left one about its centre (+x is toward the nose); `fill` for solid, `line` for strokes. */
const EYES: Record<string, { d: string; line?: boolean; shine?: [number, number][] }> = {
  open: { d: "M-3.5 -1.5C-3.5 -6.17 3.5 -6.17 3.5 -1.5V1.5C3.5 6.17 -3.5 6.17 -3.5 1.5Z", shine: [[1.2, -2.2]] },
  closed: { d: "M-4 0.5Q0 3.5 4 0.5", line: true },
  happy: { d: "M-4 2Q0 -4 4 2", line: true },
};

function eyePair(name: string, ink: string): string {
  const e = EYES[name] ?? EYES.open;
  const one = e.line
    ? `<path d="${e.d}" fill="none" stroke="${ink}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`
    : `<path d="${e.d}" fill="${ink}"/>` + (e.shine ?? []).map(([x, y], i) =>
      `<circle cx="${x}" cy="${y}" r="${i ? .7 : 1.15}" fill="#fff" opacity="${i ? .45 : .85}"/>`).join("");
  return `<g transform="translate(${50 - EYE_X} ${EYE_Y}) scale(${EYE_SCALE})">${one}</g><g transform="translate(${50 + EYE_X} ${EYE_Y}) scale(${-EYE_SCALE} ${EYE_SCALE})">${one}</g>`;
}

/** The sprout on its head. */
function sprout(id: string): string {
  return `<defs><linearGradient id="${id}l" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7ee394"/><stop offset="1" stop-color="#3fae5a"/></linearGradient></defs>
        <path d="M50 39V30" stroke="#3a8d4e" stroke-width="2.2" stroke-linecap="round"/><path d="M50 31Q43 21 36 25Q41 32 50 31ZM50 30Q57 18 66 21Q61 30 50 30Z" fill="url(#${id}l)"/>`;
}

/** The hearts that rise from it while it is stroked. */
function hearts(): string {
  return ([[80, 0], [22, .7], [68, 1.25]] as const).map(([x, d]) => `<g opacity="0">
        <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.15;.6;1" dur="1.8s" begin="${d}s" repeatCount="indefinite"/>
        <animateTransform attributeName="transform" type="translate" values="${x} 38;${x + 2} 33;${x} 28;${x - 2} 23;${x} 18" dur="1.8s" begin="${d}s" repeatCount="indefinite"/>
        <g><animateTransform attributeName="transform" type="scale" values=".7;1.1" dur="1.8s" begin="${d}s" repeatCount="indefinite"/><path d="${HEART}" fill="${BLUSH}"/></g></g>`).join("");
}

/** Steps as an eased SMIL translation, back to the first at the end of the cycle. */
function move(steps: Step[] | undefined, dur: number): string {
  if (!steps) return "";
  const all = steps[steps.length - 1][0] < 1 ? [...steps, [1, steps[0][1], steps[0][2]] as Step] : steps;
  return `<animateTransform attributeName="transform" type="translate" values="${all.map(([, x, y]) => `${f(x * STEP)} ${f(y * STEP)}`).join(";")}" keyTimes="${all.map(([t]) => t).join(";")}" calcMode="spline" keySplines="${all.slice(1).map(() => ".45 0 .55 1").join(";")}" dur="${dur}s" repeatCount="indefinite"/>`;
}

/** The face as SVG markup. */
export function buddySvg(mood: Mood): string {
  const m = MOODS[mood], id = `bd${++uid}`;
  const blink = (on: boolean) => `<animate attributeName="opacity" values="${on ? "1;0;1" : "0;1;0"}" keyTimes="0;.94;.97" dur="3.7s" calcMode="discrete" repeatCount="indefinite"/>`;
  const eyes = m.blink
    ? `<g>${blink(true)}${eyePair(m.eyes, INK)}</g><g opacity="0">${blink(false)}${eyePair("closed", INK)}</g>`
    : eyePair(m.eyes, INK);
  const list = m.extras ?? [];
  return `<svg viewBox="0 0 100 100" aria-hidden="true">
  <defs>
    <linearGradient id="${id}" x1="0" y1="38" x2="0" y2="78" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="${TOP}"/><stop offset="1" stop-color="${BOTTOM}"/></linearGradient>
    <radialGradient id="${id}s"><stop offset="0" stop-color="#000" stop-opacity=".3"/><stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>
  </defs>
  <ellipse cx="50" cy="83" rx="31" ry="4" fill="url(#${id}s)"/>
  <g>${move(m.hop, m.dur)}
    ${sprout(id)}
    <path d="${FEET}" fill="${LOW}"/>
    <path d="${BODY}" fill="url(#${id})"/>
    <path d="${RIM}" fill="none" stroke="#fff" stroke-opacity=".32" stroke-width="1.6" stroke-linecap="round"/>
    <path d="M24 74.5Q50 79 76 74.5" fill="none" stroke="${LOW}" stroke-opacity=".55" stroke-width="1.6" stroke-linecap="round"/>
    <g class="gaze">${eyes}</g>${list.includes("blush")
      ? [29, 71].map((x) => `<ellipse cx="${x}" cy="63" rx="4.2" ry="2.3" fill="${BLUSH}" opacity=".5"/>`).join("") : ""}
  </g>${list.includes("hearts") ? hearts() : ""}</svg>`;
}

// ---------------------------------------------------------------- on the page

const reduced = matchMedia("(prefers-reduced-motion: reduce)");

/** The face as an element `size` pixels square. */
export function buddy(mood: Mood, size: number): HTMLElement {
  const box = document.createElement("span");
  box.className = "buddy";
  box.style.width = box.style.height = `${size}px`;
  box.dataset.mood = mood;
  box.innerHTML = buddySvg(mood);
  if (reduced.matches || document.hidden) {
    const svg = box.firstElementChild as SVGSVGElement;
    hold(svg, MOODS[mood].still);
    setTimeout(() => hold(svg, MOODS[mood].still), 0); // an SVG's clock starts when it's on the page
  }
  return box;
}

function hold(svg: SVGSVGElement, at: number) {
  try { svg.pauseAnimations(); svg.setCurrentTime(at); } catch { /* not attached yet: the next draw holds it */ }
}

// The eyes follow the pointer when it's near; animation stops while the window is hidden.
let gazeQueued = false;
let pointer = { x: -1e4, y: -1e4 };
document.addEventListener("mousemove", (e) => {
  pointer = { x: e.clientX, y: e.clientY };
  if (gazeQueued || reduced.matches) return;
  gazeQueued = true;
  setTimeout(() => {
    gazeQueued = false;
    for (const b of document.querySelectorAll<HTMLElement>(".buddy")) {
      const r = b.getBoundingClientRect();
      if (!r.width) continue;
      const dx = pointer.x - (r.left + r.width / 2), dy = pointer.y - (r.top + r.height / 2);
      const len = Math.hypot(dx, dy) || 1;
      const k = len > 360 ? 0 : len > 40 ? 2 : 0; // a glance toward the pointer
      for (const g of b.querySelectorAll(".gaze")) g.setAttribute("transform", `translate(${f(dx / len * k)} ${f(dy / len * k)})`);
    }
  }, 50);
});
document.addEventListener("visibilitychange", () => {
  for (const svg of document.querySelectorAll<SVGSVGElement>(".buddy > svg")) {
    if (document.hidden || reduced.matches) svg.pauseAnimations(); else svg.unpauseAnimations();
  }
});

// ---------------------------------------------------------------- stroking it

/** Vision itself, `width` pixels across its body, as on the phone's empty chat. Stroke it with the pointer (up
 * and down over it) and it squishes under the hand, nuzzles toward the side the pointer is on, blushes and sends
 * up hearts; a click is a quick pat. It settles back to curious a moment after the hand leaves. */
export function visionFace(width: number): HTMLElement {
  const size = Math.round(width / 0.7);
  const wrap = document.createElement("div");
  wrap.className = "vision-face";
  wrap.style.width = `${width}px`;
  wrap.style.height = `${Math.round(size * 0.66)}px`;
  wrap.setAttribute("role", "img");
  wrap.setAttribute("aria-label", "Vision");
  let face: HTMLElement | null = null, mood = "", lastY: number | null = null, travel = 0;
  let settle = 0, relax = 0;
  const show = (m: Mood) => {
    if (m === mood) return;
    mood = m;
    const next = buddy(m, size);
    next.style.margin = `${-size / 2}px 0 0 ${-size / 2}px`;
    if (face) next.style.transform = face.style.transform;
    face ? face.replaceWith(next) : wrap.append(next);
    face = next;
  };
  const pose = (squish: number, lean: number, snap: boolean) => {
    if (!face) return;
    face.classList.toggle("springing", !snap);
    face.style.transform = `rotate(${f(lean)}deg) scale(${f(1 + squish * .05)}, ${f(1 - squish * .08)})`;
  };
  const later = (ms: number) => {
    clearTimeout(settle);
    settle = window.setTimeout(() => { lastY = null; show("curious"); }, ms);
  };
  show("curious");
  if (reduced.matches) return wrap;
  wrap.addEventListener("pointermove", (e) => {
    const r = wrap.getBoundingClientRect();
    const lean = Math.max(-1, Math.min(1, (e.clientX - (r.left + r.width / 2)) / (r.width / 2))) * 6;
    const y = e.clientY, last = lastY;
    lastY = y;
    if (last === null) return;
    const dy = y - last;
    if (Math.abs(dy) < .5) return;
    travel += Math.abs(dy);
    const d = dy > 0 ? 1 : -1;
    if (mood !== "petted" && travel > 24) show("petted");
    if (mood === "petted") {
      pose(d * Math.min(1, Math.abs(dy) / 5), lean, true);
      clearTimeout(relax);
      relax = window.setTimeout(() => pose(0, lean * .5, false), 140);
      later(1400);
    }
  });
  wrap.addEventListener("pointerleave", () => {
    lastY = null; travel = 0;
    pose(0, 0, false);
    if (mood === "petted") later(1400);
  });
  wrap.addEventListener("click", () => {
    show("petted");
    pose(.6, 0, true);
    setTimeout(() => pose(0, 0, false), 90);
    later(2000);
  });
  return wrap;
}
