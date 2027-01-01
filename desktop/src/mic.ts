// Dictation: hold the mic button (or Ctrl+Shift+Space, ⌘⇧Space on a Mac, unless Settings › Shortcuts
// changed it) and talk: the words appear in the composer as you say them, to read over before sending. A
// click starts it and the next click stops it.
//
// The page listens itself (getUserMedia; lib.rs grants the web view's request). What was said since the last
// pause goes to the computer's Whisper over and over as a 16 kHz mono WAV (POST /transcribe?preview=1, through
// mic.rs), each answer replacing the last in the composer; at a pause that stretch is transcribed once more for
// good and the next begins, so a long dictation stays as quick as a short one. Without a GPU there (409) words
// come a phrase at a time instead. Listening natively would need ALSA headers to build on Linux and the same
// macOS permission prompt anyway.

import { Channel, invoke, isDesktop } from "./platform";
import { Mic, createElement } from "lucide";
import * as devices from "./devices";
import * as shortcuts from "./settings/shortcuts";

type State = "idle" | "starting" | "listening" | "finishing";

export const RATE = 16000;            // what Whisper wants: the server resamples anything else, but this is smaller
const HOLD_MS = 350;           // pressed longer than this, letting go stops; shorter is a click that toggles
const MIN_SECONDS = 0.3;       // anything shorter is a slip, not words
const FIRST_WORDS_S = 0.2;     // this much voice before the first look at it
const PAUSE_S = 0.6;           // quiet this long is a place to end a stretch…
const STRETCH_S = 6;           // …once it is this long (without previews, at every pause)
const BREATH_S = 0.3;          // and once it is LONG_S, where each look at it takes longer, a breath will do
const LONG_S = 9;
const LONGEST_S = 18;          // talked through without a pause: ended at its quietest moment
const FORGOTTEN_S = 120;       // nothing said for this long: left on by mistake
const SLOW_MS = 1200;          // no answer by then: Whisper is loading there, and the button says so

/** A stretch of speech: what was heard, and its words so far. `closed`: it has ended, its next words are final. */
interface Stretch { parts: Float32Array[]; loudness: number[]; seconds: number; voiced: number; seen: number; quiet: number; text: string; closed: boolean }
const stretch = (): Stretch => ({ parts: [], loudness: [], seconds: 0, voiced: 0, seen: 0, quiet: 0, text: "", closed: false });

let host: { toast: (text: string) => void } = { toast: () => {} };
let state: State = "idle";
let heard = false;                    // a hello has come in
let installed: boolean | undefined;   // hello.transcribe (undefined: a Vision from before it said)
let voiceOn = false;
let onCall = false;                   // voice mode (call.ts) has the microphone: no dictating meanwhile
let pressedAt = 0;
let holding = false;                  // the button or the shortcut is down
let stopWanted = false;               // let go while the microphone was still opening
let cancelled = false;
let level = 0;
let ticker = 0;

let run = 0;                          // this dictation; moving on drops whatever is still on its way for the last
let stretches: Stretch[] = [];        // the ones whose words aren't final yet, the one being spoken last
let floor = -55;                      // the room's noise, in dB
let heardFor = 0;
let phrases = false;                  // no previews there: words come at each pause
let askedAt = 0;                      // waiting for the first answer since then (0: it came)
let done: Promise<boolean> = Promise.resolve(true);

// Where the words are in the composer: [from, to) is what may still change, after `base`, where this dictation began.
let base = 0, from = 0, to = 0;
let replaced = "";                    // the selection the first words took the place of
let wrote = false;                    // words have gone in
let known = "";                       // the composer as this left it
let ours = false;                     // the change being made is this file's

let stream: MediaStream | null = null;
let ctx: AudioContext | null = null;
let source: MediaStreamAudioSourceNode | null = null;
let tap: ScriptProcessorNode | null = null;

const box = () => document.getElementById("input") as HTMLTextAreaElement;
const button = () => document.getElementById("mic") as HTMLButtonElement;
const isMac = () => document.documentElement.dataset.os === "macos" || /Mac/.test(navigator.platform);
const keys = () => shortcuts.label(shortcuts.dictationKeys());  // Settings › Shortcuts can change them

/** What the server says it can do: hello's `transcribe` and `voice_on`, then `voice_power` frames. */
export function server(on: boolean, canTranscribe?: boolean | null) {
  voiceOn = on;
  if (canTranscribe !== undefined) { heard = true; installed = canTranscribe ?? undefined; }
  if (!usable()) stop(true);
  draw();
}

/** Listening, or getting the last words. */
export const busy = () => state !== "idle";

/** What call.ts goes by: no Whisper on that computer means no button (undefined until hello), and why it can't start. */
export const offered = () => heard && installed !== false;
export const whyNot = () => unusable();

/** A call started or ended: the button steps aside while it has the microphone. */
export function call(on: boolean) {
  onCall = on;
  if (on) stop(true);
  draw();
}

/** Why the button can't be used right now, or "" when it can. */
function unusable(): string {
  if (!navigator.mediaDevices?.getUserMedia) return !isDesktop && !window.isSecureContext
    ? "Open Vision over HTTPS to use your microphone." : "This window can't reach a microphone.";
  if (!voiceOn) return "Dictation needs the voice on: turn it on in Settings.";
  return "";
}

const claude = () => isDesktop && document.documentElement.dataset.os === "windows" && localStorage.getItem("dictation-engine") === "claude";
const usable = () => claude() || (installed !== false && !unusable());

function draw() {
  const b = button();
  if (!b) return;
  b.hidden = (!offered() && !claude()) || onCall;
  const why = claude() ? "" : unusable();
  // Greyed rather than disabled: a disabled button shows no tooltip in every web view, and a press says why.
  b.classList.toggle("off", !!why && state === "idle");
  b.setAttribute("aria-disabled", String(!!why && state === "idle"));
  const live = state === "listening" || state === "starting";
  b.classList.toggle("live", live);
  b.setAttribute("aria-pressed", String(live));
  b.title = why || (live ? `${holding ? "Let go" : "Click"} to stop (Esc takes the words back out)`
    : `Hold to dictate, or click to start and stop (${keys()})`);
  if (claude()) b.title = "Claude Code dictation - " + b.title;
  b.querySelector(".mic-label")!.textContent = claude() && state !== "idle"
    ? ({ starting: "Getting ready...", listening: "Listening", finishing: "Finishing..." })[state]
    : live && askedAt && Date.now() - askedAt > SLOW_MS ? "Getting ready…" : "";
  b.style.setProperty("--level", live ? level.toFixed(2) : "0");
}

let session = "";
let setupBox: HTMLDialogElement | null = null;

function closeClaude() {
  const id = session;
  session = "";
  setupBox?.close();
  setupBox?.remove();
  setupBox = null;
  if (id) void invoke("voice_key", { id, key: "close" }).catch(() => {});
}

function failed(id: string, error: unknown) {
  if (session !== id) return;
  closeClaude();
  if (state !== "idle") end(); // what was heard so far stays
  host.toast(String(error));
}

function sendKey(key: string) {
  const id = session;
  void invoke("voice_key", { id, key }).catch((error) => failed(id, error));
}

function setupClaude(text: string) {
  if (!setupBox) {
    setupBox = document.createElement("dialog");
    setupBox.className = "claude-setup";
    const title = document.createElement("strong");
    title.textContent = "Claude Code setup";
    setupBox.append(title, document.createElement("pre"));
    for (const [key, label] of [["close", "Cancel"], ["up", "Up"], ["down", "Down"], ["f2", "Confirm"]]) {
      const b = document.createElement("button");
      b.textContent = label;
      b.className = key === "f2" ? "primary" : "chip-btn bordered";
      b.onclick = () => key === "close" ? stop(true) : sendKey(key);
      setupBox.append(b);
    }
    setupBox.oncancel = () => stop(true);
    document.body.append(setupBox);
    setupBox.showModal();
  }
  setupBox.querySelector("pre")!.textContent = text;
}

function beginClaude() {
  if (session) { sendKey("start"); return; }
  const id = session = crypto.randomUUID();
  const events = new Channel<string>();
  let timer = 0;
  let setupText = "";
  events.onmessage = (raw) => {
    if (session !== id) return;
    const { type, text = "", note = "" } = JSON.parse(raw);
    if (type === "error" || type === "closed") {
      failed(id, text || "Claude Code dictation closed. Check that local Vision is up to date.");
    } else if (type === "starting") {
      setupText = text;
      if (!text) {
        setupBox?.close();
        setupBox?.remove();
        setupBox = null;
      } else if (setupBox) setupClaude(text);
      else if (!timer) timer = window.setTimeout(() => {
        timer = 0;
        if (session === id && state === "starting" && setupText) setupClaude(setupText);
      }, 900);
    } else if (type === "ready") {
      clearTimeout(timer);
      setupBox?.close();
      setupBox?.remove();
      setupBox = null;
      if (state === "starting") sendKey("start");
    } else if (type === "recording" && state === "starting") {
      state = "listening";
      draw();
    } else if (["recording", "waiting", "final"].includes(type) && state !== "idle") {
      if (text) {
        stretches[0].text = text;
        show();
      }
      if (type === "waiting" && state === "listening") { state = "finishing"; draw(); } // Claude stopped by itself
      if (type !== "final") return;
      if (!text) takeBack();
      end();
      if (!text) host.toast(note || "Didn't catch any words.");
    }
  };
  void invoke("voice_open", { id, events }).catch((error) => failed(id, error));
}

async function start() {
  const mine = ++run;
  state = "starting";
  stopWanted = cancelled = false;
  stretches = [stretch()];
  floor = -55;
  level = heardFor = 0;
  phrases = false;
  place();
  if (claude()) {
    draw();
    beginClaude();
    return;
  }
  // A blink of silence first: it loads Whisper if it isn't loaded, and says at once if there will be no words.
  askedAt = Date.now();
  const ready = ask(new Float32Array(RATE / 10), RATE, true).then(() => "", (e) => String(e));
  draw();
  try {
    const opened = await devices.openMic({ channelCount: 1, echoCancellation: true, noiseSuppression: true });
    if (mine !== run) { opened.getTracks().forEach((t) => t.stop()); return; } // left meanwhile
    stream = opened;
    ctx = new AudioContext();
    await ctx.resume().catch(() => {});
    if (mine !== run) return; // end() has closed everything
    source = ctx.createMediaStreamSource(stream);
    // ScriptProcessor rather than an AudioWorklet: deprecated but in every WebKit, and needs no module file.
    tap = ctx.createScriptProcessor(2048, 1, 1);
    const rate = ctx.sampleRate;
    tap.onaudioprocess = (e) => hear(new Float32Array(e.inputBuffer.getChannelData(0)), rate);
    source.connect(tap);
    tap.connect(ctx.destination); // WebKit runs a processor only while it is connected; its output stays silent
  } catch (e) {
    if (mine !== run) return;
    end();
    const name = (e as DOMException)?.name;
    host.toast(name === "NotAllowedError" ? "Vision isn't allowed to use the microphone."
      + (!isDesktop ? " Allow it in the browser's settings for this website." : isMac() ? " Allow it in System Settings › Privacy & Security › Microphone." : "")
      : name === "NotFoundError" ? "No microphone found." : `The microphone didn't open: ${e}`);
    return;
  }
  state = "listening";
  ticker = window.setInterval(draw, 100);
  done = write(mine, ready, ctx.sampleRate);
  draw();
  if (stopWanted) stop(cancelled);
}

function release() {
  clearInterval(ticker);
  tap?.disconnect();
  source?.disconnect();
  stream?.getTracks().forEach((t) => t.stop());
  ctx?.close().catch(() => {});
  tap = source = stream = ctx = null;
}

/** Over: whatever is still on its way is dropped, and the words in the composer are the user's. */
function end() {
  run++;
  release();
  stretches = [];
  askedAt = level = 0;
  state = "idle";
  draw();
}

/** A block from the microphone: add it to the stretch being spoken, and end that at a pause. */
function hear(block: Float32Array, rate: number) {
  if (state !== "listening") return;
  const seconds = block.length / rate;
  let sum = 0;
  for (let i = 0; i < block.length; i++) sum += block[i] * block[i];
  const db = 20 * Math.log10(Math.sqrt(sum / block.length) || 1e-8);
  level = level * 0.6 + Math.min(1, Math.max(0, (db + 55) / 45)) * 0.4;
  // The room's noise is what it falls back to between words: quick to follow down, slow to rise.
  floor = Math.min(-35, Math.max(-75, db < floor ? floor + (db - floor) * 0.3 : floor + seconds));
  const loud = db > Math.max(floor + 9, -52);
  const now = stretches[stretches.length - 1];
  now.parts.push(block);
  now.loudness.push(db);
  now.seconds += seconds;
  heardFor += seconds;
  if (loud) { now.voiced += seconds; now.quiet = 0; } else now.quiet += seconds;
  if (now.quiet >= FORGOTTEN_S) { stop(); return; }
  if (!now.voiced) { // nothing said yet: only the last moment is worth keeping, for the start of a word
    while (now.seconds - seconds > 1) { now.parts.shift(); now.loudness.shift(); now.seconds -= seconds; }
    return;
  }
  if (now.quiet >= (now.seconds >= LONG_S ? BREATH_S : PAUSE_S) && (phrases || now.seconds >= STRETCH_S)) {
    now.closed = true;
    stretches.push(stretch());
  } else if (now.seconds >= LONGEST_S) {
    let cut = now.parts.length - 1;
    for (let i = cut; i > now.parts.length - 5 / seconds; i--) if (now.loudness[i] < now.loudness[cut]) cut = i;
    const next = stretch();
    next.parts = now.parts.splice(cut);
    next.loudness = now.loudness.splice(cut);
    next.seconds = next.voiced = next.parts.length * seconds;
    now.closed = true;
    stretches.push(next);
  }
}

const ask = (samples: Float32Array, rate: number, preview: boolean) =>
  invoke<string>("transcribe", wav(downsample(samples, rate), Math.min(rate, RATE)), { headers: preview ? { preview: "1" } : {} });

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Turn what is heard into words in the composer until the dictation ends, one request at a time. Whether every
 *  word made it. */
async function write(mine: number, ready: Promise<string>, rate: number): Promise<boolean> {
  const fail = (why: unknown) => { end(); host.toast(`Couldn't transcribe: ${why}`); return false; };
  const refused = await ready;
  if (mine !== run) return false;
  askedAt = 0;
  if (refused === "no-preview") phrases = true;
  else if (refused) return fail(refused);
  let missed = 0;
  while (stretches.length) {
    const s = stretches[0];
    if (!s.closed && (phrases || s.voiced < FIRST_WORDS_S || s.voiced - s.seen < 0.08)) {
      await pause(40);
      if (mine !== run) return false;
      continue;
    }
    const final = s.closed;
    s.seen = s.voiced;
    try {
      const text = s.seconds ? await ask(join(s.parts), rate, !final) : "";
      if (mine !== run) return false;
      missed = 0;
      if (!stretches.includes(s)) continue; // typed over meanwhile
      // Cut off mid-sentence, Whisper closes it with a full stop or dots that the next words take away again.
      const words = final ? text : text.replace(/[\s.…-]+$/, "");
      if (final || words) s.text = words;
    } catch (e) {
      if (mine !== run) return false;
      if (final || ++missed > 1) return fail(e);
      await pause(300);
      if (mine !== run) return false;
      continue;
    }
    show();
    if (final) settle(s);
  }
  const silent = !wrote;
  end();
  if (silent) host.toast("Didn't catch any words.");
  return true;
}

/** Stop listening; the last words are worked out, or with `discard` all of them are taken back out. */
function stop(discard = false) {
  if (session && state !== "idle") {
    if (discard || state === "starting") { closeClaude(); takeBack(); end(); }
    else if (state === "listening") { state = "finishing"; draw(); sendKey("stop"); }
    return;
  }
  if (state === "starting") { stopWanted = true; cancelled = discard; return; }
  if (state === "finishing" && discard) { takeBack(); end(); return; }
  if (state !== "listening") return;
  if (discard || heardFor < MIN_SECONDS) {
    if (discard) takeBack();
    end();
    if (!discard) host.toast("Hold the mic button while you talk.");
    return;
  }
  release();
  const last = stretches[stretches.length - 1];
  // Silence after a pause has no words in it. With no voice noticed at all, a quiet microphone gets its chance.
  if (last.voiced || (!wrote && stretches.length === 1)) last.closed = true; else stretches.pop();
  state = "finishing";
  draw();
}

/** Return, or Send, while dictating: stop, and once the last words are in say whether they all made it. */
export async function finish(): Promise<boolean> {
  if (session && state !== "idle") { stop(); return false; } // review Claude's final text before submitting
  if (state === "starting") { end(); return true; }
  stop();
  return state === "idle" || done;
}

/** The composer is about to show something else: what has been said so far stays with the message it was said into. */
export function leave() {
  if (session && state !== "idle") closeClaude();
  if (state !== "idle") end();
}

export function join(parts: Float32Array[]): Float32Array {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

/** To 16 kHz by averaging each output sample's span of input: a box filter, plenty for speech. */
export function downsample(input: Float32Array, rate: number): Float32Array {
  if (rate <= RATE) return input;
  const ratio = rate / RATE;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const from = Math.floor(i * ratio), to = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = from; j < to; j++) sum += input[j];
    out[i] = sum / Math.max(1, to - from);
  }
  return out;
}

/** 16-bit PCM WAV, mono. */
export function wav(samples: Float32Array, rate: number): Uint8Array {
  const buf = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at: number, s: string) => { for (let i = 0; i < s.length; i++) buf.setUint8(at + i, s.charCodeAt(i)); };
  text(0, "RIFF"); buf.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVE");
  text(12, "fmt "); buf.setUint32(16, 16, true); buf.setUint16(20, 1, true); buf.setUint16(22, 1, true);
  buf.setUint32(24, rate, true); buf.setUint32(28, rate * 2, true); buf.setUint16(32, 2, true); buf.setUint16(34, 16, true);
  text(36, "data"); buf.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) buf.setInt16(44 + i * 2, Math.max(-1, Math.min(1, samples[i])) * 0x7fff, true);
  return new Uint8Array(buf.buffer);
}

/** The words go at the caret, or on the end when the caret isn't in the composer. */
function place() {
  const input = box();
  if (document.activeElement !== input) {
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }
  base = from = input.selectionStart;
  to = input.selectionEnd;
  known = input.value;
  replaced = known.slice(from, to);
  wrote = false;
}

/** Put the words so far in the composer, a space apart from what's around them. */
function show() {
  const words = stretches.map((s) => s.text).filter(Boolean).join(" ");
  if (!words && !wrote) return; // a selection stays until there is something to replace it
  const before = known.slice(0, from), after = known.slice(to);
  const text = (words && before && !/\s$/.test(before) ? " " : "") + (/(^|[.!?…]\s*|\n)$/.test(before)
    ? words.replace(/^[a-z](?![A-Z])/, (c) => c.toUpperCase()) : words);
  const apart = (words || from > base) && /\S$/.test(before + text) && /^[^\s.,;:!?)\]}…]/.test(after);
  put(text + (apart ? " " : ""));
  wrote = true;
}

/** `s`, the first stretch, has its final words: they're the user's now, and what follows goes after them. */
function settle(s: Stretch) {
  stretches.shift();
  if (!s.text) return;
  from += (/^\s/.test(known.slice(from, to)) ? 1 : 0) + s.text.length;
}

function takeBack() {
  if (!wrote) return;
  from = base;
  put(replaced);
}

/** [from, to) becomes `text`, changing only the part that differs: undoable like typing, and the caret and any
 *  selection stay on the words they were on. */
function put(text: string) {
  const input = box(), old = known.slice(from, to);
  let head = 0, tail = 0;
  while (head < old.length && head < text.length && old[head] === text[head]) head++;
  while (tail < old.length - head && tail < text.length - head && old[old.length - 1 - tail] === text[text.length - 1 - tail]) tail++;
  const start = from + head, stop = to - tail, piece = text.slice(head, text.length - tail);
  to = from + text.length;
  if (start === stop && !piece) return;
  const moved = (at: number) => at >= stop ? at + piece.length - (stop - start) : Math.min(at, start);
  const caret = [moved(input.selectionStart), moved(input.selectionEnd)];
  ours = true;
  let typed = false;
  if (document.activeElement === input) { // execCommand types into whatever has the focus
    input.setSelectionRange(start, stop);
    typed = piece ? document.execCommand("insertText", false, piece) : document.execCommand("delete");
  }
  if (!typed) input.setRangeText(piece, start, stop, "end");
  input.setSelectionRange(caret[0], caret[1]);
  known = input.value;
  input.dispatchEvent(new Event("input", { bubbles: true })); // the box grows, `!` turns it into a command line
  ours = false;
  if (caret[1] === known.length) input.scrollTop = input.scrollHeight;
}

/** Typing while dictating. Before or after the words still changing, they carry on where they are; in among them
 *  (or right at their end), those are left as typed and the next ones go at the caret. */
function typed() {
  if (ours || state === "idle") return;
  const now = box().value, old = known;
  known = now;
  let a = 0, b = old.length;
  while (a < b && a < now.length && old[a] === now[a]) a++;
  const by = now.length - old.length;
  while (b > a && b + by > a && old[b - 1] === now[b + by - 1]) b--;
  if (b <= base && a < from) base += by;
  else if (a < from) base = Math.min(from, b) + by; // dictated words changed by hand are the user's
  if (b <= from && a < from) { from += by; to += by; return; }
  if (a > to) return;
  // Claude returns the entire transcript. Editing inside it accepts the preview as-is.
  if (session && wrote) { closeClaude(); end(); return; }
  const shown = stretches.some((s) => s.text);
  base = from = to = box().selectionEnd;
  wrote = wrote || shown;
  replaced = "";
  if (shown) stretches = state === "finishing" ? [] : [stretch()];
}

/** Pressed: start, or (listening after a click) stop. */
function press() {
  if (state === "finishing") return;
  if (state === "listening" || state === "starting") { holding = false; stop(); return; }
  if (!usable()) { const why = unusable(); if (why) host.toast(why); return; }
  holding = true;
  pressedAt = Date.now();
  start();
}

/** Let go: after a hold that's the end of it; after a click it listens on until the next. */
function letGo() {
  if (!holding) return;
  holding = false;
  if (Date.now() - pressedAt >= HOLD_MS) stop();
}

export function setup(h: typeof host) {
  host = h;
  const b = button();
  if (!b) return;
  const svg = createElement(Mic) as unknown as SVGElement;
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.classList.add("icon");
  b.querySelector(".mic-icon")!.append(svg);
  b.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault(); // the caret stays in the composer
    try { b.setPointerCapture(e.pointerId); } catch { /* a synthetic press */ }
    press();
  });
  b.addEventListener("pointerup", letGo);
  b.addEventListener("pointercancel", letGo);
  // Return or Space on the focused button: no hold to go by, so it toggles.
  b.addEventListener("click", (e) => { if (e.detail === 0) { press(); holding = false; } });

  window.addEventListener("keydown", (e) => {
    if (shortcuts.capturing()) return; // Settings is taking these keys down as a new shortcut
    if (e.key === "Escape" && state !== "idle") {
      e.preventDefault(); // main.ts's Escape (stop the reply) leaves a handled one alone
      holding = false;
      stop(true);
      return;
    }
    if (shortcuts.comboOf(e) !== shortcuts.dictationKeys()) return;
    if (b.hidden || b.offsetParent === null) return; // no composer on screen
    e.preventDefault();
    if (!e.repeat) press();
  }, true);
  window.addEventListener("keyup", (e) => {
    const key = shortcuts.dictationKeys().split("+").pop();
    if (holding && (e.code === key || e.key === "Shift" || e.key === "Control" || e.key === "Alt" || e.key === "Meta")) letGo();
  }, true);
  box().addEventListener("input", typed);
  window.addEventListener("dictation-engine", () => {
    if (state !== "idle") { takeBack(); end(); }
    closeClaude();
    draw();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && session && state !== "idle") stop(); // the microphone goes, the words stay
  });
  window.addEventListener("pagehide", closeClaude);
  window.addEventListener("dictation-keys", draw);  // the tooltip names the keys
  window.addEventListener("blur", () => { if (holding) letGo(); });
  draw();
}
