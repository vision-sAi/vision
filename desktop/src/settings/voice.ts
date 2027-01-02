// Voice: setting it up where it isn't yet, then Vision speaking its replies, which voice, how fast.

import * as devices from "../devices";
import { device, isDesktop } from "../platform";
import { Json, el } from "../render";
import type { Page, Place, SettingsHost } from "./index";
import { refresh } from "./index";
import { add, button, choices, choose, hintLine, note, picker, section, setRow, setToggle, slider, toggle, words } from "./ui";

/** The steps the server goes through (vision/voicesetup.py), as the page names them. */
const STEPS: [string, string][] = [
  ["packages", "Installing the voice's packages"],
  ["models", "Downloading the speech models"],
  ["voice", "Making Vision's voice"],
  ["ears", "Getting speech recognition ready"],
];
const LINE = "Hello. This is Vision. If you can hear me, the voice is working.";

let drawModel: ((s: Json) => void) | null = null;  // the open page's voice model row
let drawProgress: ((s: Json) => void) | null = null;  // the open page's, while a setup runs
let justSetUp = false;  // a setup this window watched has finished: the page leads with the sound check

/** A `voice_setup` frame: how far the setup on the computer is, whichever window started it. */
export function onSetup(s: Json) {
  if (s.state === "restarting") justSetUp = true;
  if ((s.state === "installing" || s.state === "restarting") && drawProgress) drawProgress(s);
  else refresh("voice");
}

/** A `voice_model` frame: the size of the voice model changed, or one is on its way. The row redraws itself. */
export function onModel(s: Json) { drawModel?.(s); }

export const page: Page = {
  id: "voice",
  label: "Voice",
  icon: "Volume2",
  words: "speech speak audio talk",
  lead: (host) => `Vision speaks its replies and reads them aloud. Saved on ${host.machine() || "this computer"}, for all your apps.`,
  async build(body, host, place) {
    if (!host.other) drawProgress = drawModel = null;
    // A Vision from before it could set the voice up from here has no such page: show the switch, as ever.
    const setup: Json = await host.http("GET", "voice/setup").catch(() => ({ state: "ready" }));
    if (!body.isConnected) return;  // another page was opened meanwhile
    if (setup.state === "ready") await ready(body, host, place);
    else if (setup.state === "installing" || setup.state === "restarting") progress(body, host, setup);
    else offer(body, host, setup);
    if (isDesktop && !host.other && document.documentElement.dataset.os === "windows") body.append(dictation());
  },
};

/** On Windows, what turns speech into text. */
function dictation(): HTMLElement {
  return section("Dictation", words(choices("What writes down what you say", [
    { value: "whisper", label: "Whisper", hint: "Transcribes on the connected computer. Calls always use it." },
    { value: "claude", label: "Claude Code", hint: "Sends audio from this PC's default mic to Anthropic." },
  ], localStorage.getItem("dictation-engine") ?? "whisper", (value) => {
    localStorage.setItem("dictation-engine", value);
    window.dispatchEvent(new Event("dictation-engine"));
  }), "transcription speech to text microphone"));
}

/** News of a computer this window doesn't talk to is fetched, for as long as the page shows `node`. */
function follow(node: HTMLElement, host: SettingsHost, path: string, got: (s: Json) => void) {
  if (!host.other) return;
  const clock = setInterval(async () => {
    if (!node.isConnected) { clearInterval(clock); return; }
    const s: Json | null = await host.http("GET", path).catch(() => null);
    if (s && node.isConnected) got(s);
  }, 3000);
}

const computer = (host: SettingsHost) => (host.local() ? "this computer" : host.machine() || "the computer");

/** Not set up: what it needs and how big it is, and the button, or why it can't be. */
function offer(body: HTMLElement, host: SettingsHost, s: Json) {
  const go = button(s.state === "failed" ? "Try again" : "Set up voice", () => void start(), { cls: "primary" });
  const row = setRow("Talk to Vision and hear it answer", s.state === "unavailable" ? s.reason
    : `Speech runs on ${computer(host)}: ${s.hardware}. Setting it up downloads ${s.download}.`, go);
  if (s.state === "unavailable") go.remove();
  const box = section("", row);
  if (s.state === "failed") box.append(el("div", "set-note bad", `The voice didn't finish installing: ${s.error}`));
  for (const warning of s.warnings ?? []) box.append(el("div", "set-note", warning));
  body.append(box);
  // Which voice model to set up with, the one that suits the card picked already (an older Vision offers no choice).
  let model = "";
  const pick = (id: string) => {
    model = id;
    const picked = s.models.find((m: Json) => m.id === id);
    row.querySelector(".set-hint")!.textContent = `Speech runs on ${computer(host)}: ${s.hardware}. Setting it up downloads ${picked?.download ?? s.download}.`;
  };
  if (s.state !== "unavailable" && s.models?.length) {
    body.append(section("Quality", choices("Voice model", sizes(s.models), s.model, pick)), note("You can switch later."));
    pick(s.model);
  }
  async function start() {
    go.disabled = true;
    try {
      const now = await host.http("POST", "voice/setup", undefined, model ? { model } : undefined);
      if (body.isConnected) { body.replaceChildren(); progress(body, host, now); }
    } catch (err) {
      go.disabled = false;
      host.toast(String(err));
    }
  }
}

/** The voice models as the page names them: by what they are like, with their size behind it. */
const sizes = (models: Json[], now = "") => models.map((m) => ({
  value: String(m.id), label: m.id === "0.6b" ? "Lighter" : m.id === "1.7b" ? "Most natural" : String(m.name),
  hint: m.id === "0.6b" ? `Replies faster and uses about 2 GB less graphics memory (${m.name}).` : m.id === "1.7b" ? `The full voice model (${m.name}).` : String(m.note ?? ""),
  tag: m.id === now ? "In use" : "",
}));

/** The size of the voice model. One that isn't on the computer is downloaded first, while the other carries on. */
function quality(host: SettingsHost, first: Json): HTMLElement {
  const box = section("Quality");
  const gb = (n: number) => (n / 1e9).toFixed(1);
  const ask = (id: string) => host.http("POST", "voice/model", undefined, { model: id }).then(draw, (err) => { host.toast(String(err)); draw(now); });
  let now = first, drawn = "";
  let pick: HTMLElement;
  function draw(s: Json) {
    now = s;
    const coming = (s.models ?? []).find((m: Json) => m.id === s.fetching);
    // The rows stay while only the count under them moves: one may have the keyboard.
    if (drawn !== `${s.model}`) {
      drawn = `${s.model}`;
      const held = pick?.contains(document.activeElement);
      const next = words(choices("Quality", sizes(s.models ?? [], s.model), s.fetching || s.model, ask), "voice model sound size faster memory");
      if (pick) pick.replaceWith(next); else add(box, next);
      pick = next;
      if (held) pick.querySelector<HTMLElement>("input:checked")?.focus({ preventScroll: true });
    } else choose(pick, s.fetching || s.model);
    const line = coming ? `Downloading ${label(coming)}: ${gb(s.fetched)} ${s.total ? `of ${gb(s.total)} ` : ""}GB. Vision switches to it when it's in.` : s.error ? `It didn't download: ${s.error}` : "";
    let under = box.querySelector<HTMLElement>(".set-note");
    if (!line) { under?.remove(); return; }
    if (!under) {
      under = note("");
      under.append(el("span"), " ");
      under.setAttribute("role", "status");
      box.append(under);
    }
    under.classList.toggle("bad", !coming);
    under.firstElementChild!.textContent = line;
    under.querySelector("button")?.remove();
    if (coming) under.append(button("Stop", () => void ask(s.model), { cls: "link-btn" }));
  }
  const label = (m: Json) => sizes([m])[0].label;
  draw(first);
  if (!host.other) drawModel = draw;
  follow(box, host, "voice/model", (s) => { if (now.fetching) draw(s); });
  return box;
}

/** Being set up: its steps, the one running with what it is on and how long it has been. */
function progress(body: HTMLElement, host: SettingsHost, first: Json) {
  const stop = button("Stop", () => {
    stop.disabled = true;
    stop.textContent = "Stopping…";
    host.http("POST", "voice/setup/stop").catch((err) => { stop.disabled = false; stop.textContent = "Stop"; host.toast(String(err)); });
  });
  const row = setRow("Setting up the voice", `This can take a while. It runs on ${computer(host)}, so you can close Settings and carry on.`, stop);
  const list = el("ol", "voice-steps");
  const under = note("");
  body.append(section("", row), list, under);
  let now = first;
  let since = Date.now() - (first.elapsed_s ?? 0) * 1000;
  const draw = () => {
    const restarting = now.state === "restarting";
    const at = restarting ? STEPS.length : Math.max(0, STEPS.findIndex(([id]) => id === now.step));
    list.replaceChildren(...STEPS.map(([id, label], i) => {
      const li = el("li", i < at ? "done" : i === at ? "now" : "", label);
      li.dataset.step = id;
      if (i === at) {
        const got = now.fetched > 5e7 ? `${(now.fetched / 1e9).toFixed(1)} GB of speech models so far` : "";
        li.append(el("div", "dim small", got || now.detail || "Starting…"));
      }
      return li;
    }));
    const secs = Math.max(0, Math.floor((Date.now() - since) / 1000));
    under.textContent = restarting ? `It's in. Vision restarts once every reply has finished, and this ${isDesktop ? "window" : "page"} reconnects by itself.`
      : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")} so far. Stopping keeps what it has downloaded.`;
    stop.hidden = restarting;
  };
  const further = (s: Json) => { now = s; if (s.elapsed_s != null) since = Date.now() - s.elapsed_s * 1000; draw(); };
  if (!host.other) drawProgress = further;
  follow(list, host, "voice/setup", (s) => { if (s.state === "installing" || s.state === "restarting") further(s); else refresh("voice"); });
  draw();
  const clock = setInterval(() => { if (body.isConnected) draw(); else clearInterval(clock); }, 1000);
}

/** Seconds in words: "a minute", "30 minutes", "45 seconds". */
function span(s: number): string {
  const [n, unit] = s >= 3600 && s % 3600 === 0 ? [s / 3600, "hour"] : s >= 60 && s % 60 === 0 ? [s / 60, "minute"] : [s, "second"];
  return n === 1 ? (unit === "hour" ? "an hour" : `a ${unit}`) : `${n} ${unit}s`;
}

/** Set up: the switch by the title, which voice and how fast, how big a model, and the memory it holds. Everything it shows is
 *  fetched first and drawn at once, so a redraw (refresh) swaps in a whole page rather than rows popping in. */
async function ready(body: HTMLElement, host: SettingsHost, place: Place) {
  const power = toggle(host.voiceOn(), async (on) => {
    host.setVoiceOn(on);  // first, so the voice_power frame this sends back finds nothing changed
    try { host.setVoiceOn((await host.http("POST", "voice/power", undefined, { on })).on); } catch (err) { host.setVoiceOn(!on); host.toast(String(err)); }
    refresh("voice");  // the rows under it come and go with it
  }, "voice-power");
  power.setAttribute("aria-label", "Vision's voice");
  power.classList.add("voice-power");
  place.side.replaceChildren(power);
  if (!host.voiceOn()) {
    body.append(el("p", "set-wait", "The voice is off. It uses no graphics memory, and what you chose here is kept for when it is back on."));
    return;
  }
  const [voices, rate, model] = await Promise.all([
    host.http("GET", "voice").catch(() => null),
    host.http("GET", "voice/rate").catch(() => null),
    host.http("GET", "voice/model").catch(() => null),  // a Vision from before there was a choice has none
  ]);
  if (!body.isConnected) return;
  if (justSetUp && !host.other) body.append(section("Your voice is ready", soundCheck(host)));

  const sounds = section("How it sounds");
  if (voices) {
    const data: Json = voices, side = el("div", "set-buttons");
    side.append(picker((data.voices ?? []).map((v: Json) => [v.id, v.note ? `${v.id} · ${v.note}` : v.id]), data.voice,
      (voice) => host.http("POST", "voice", undefined, { voice }).catch((err) => host.toast(String(err)))));
    const row = words(setRow("Voice", "", side), "sound speaker who test play hear volume");
    if (!host.other) side.prepend(hearIt(host, (said) => tell(row, said), () => tell(row, `Nothing? Check the volume, and which speakers this ${device} plays through.`)));
    add(sounds, row);
  }
  if (rate) {
    add(sounds, words(setRow("Speed", "", slider({
      min: 0.5, max: 2, step: 0.05, value: Number(rate.rate ?? 1), less: "Slower", more: "Faster", says: (v) => `${v.toFixed(2)}×`,
      pick: (v) => { host.http("POST", "voice/rate", undefined, { rate: v }).catch((err) => host.toast(String(err))); },
    })), "rate fast slow sound"));
  }
  if (sounds.children.length > 1) body.append(sounds);
  if (model?.models?.length) body.append(quality(host, model));

  const warm = host.voiceWarm();
  if (warm !== null) {
    const keep = toggle(warm, async (on) => {
      host.setVoiceWarm(on);  // the switch has flipped itself: nothing to redraw unless the computer says no
      try {
        const now = (await host.http("POST", "voice/warm", undefined, { on })).on;
        host.setVoiceWarm(now);
        setToggle(keep, now);
      } catch (err) {
        host.setVoiceWarm(!on);
        setToggle(keep, !on);
        host.toast(String(err));
      }
    });
    keep.classList.add("voice-warm");
    body.append(section("Graphics memory", words(setRow("Keep voice loaded", `Starts speaking at once. Holds graphics memory for ${span(host.voiceIdle())} after each use.`, keep), "loaded gpu vram warm"),
      note("Turning the voice off frees all of its graphics memory. Your choices here are kept.")));
  }

  // The devices can wait on a microphone prompt, so they never hold the page up: last time's list is drawn at
  // once and replaced when the fresh one is in.
  const slot = el("div");
  slot.style.display = "contents";
  body.append(slot);
  if (host.other) return;  // they are this window's own
  const draw = (found: Found) => slot.replaceChildren(...pickDevices(found));
  if (knownDevices) draw(knownDevices);
  if (place.glance) return;
  devices.list().then((found) => {
    const changed = JSON.stringify(found) !== JSON.stringify(knownDevices);
    knownDevices = found;
    if (changed && slot.isConnected) draw(found);
  }).catch(() => {});
}

/** Which microphone and speakers this window uses (devices.ts): for dictation, voice mode and reading aloud. */
type Found = { mics: devices.Device[]; speakers: devices.Device[] };
let knownDevices: Found | null = null;

function pickDevices(found: Found): HTMLElement[] {
  const pick = (id: string, all: devices.Device[], current: string, picked: (id: string) => void) => {
    const options: [string, string][] = [["", "System default"], ...all.map((d): [string, string] => [d.id, d.label])];
    // The one picked is unplugged: it stays picked, and says so, for when it is back.
    if (current && !all.some((d) => d.id === current)) options.push([current, "Not connected"]);
    const select = picker(options, current, picked);
    select.id = id;
    return select;
  };
  const rows: HTMLElement[] = [];
  if (found.mics.length) rows.push(words(setRow("Microphone", "What dictation and voice mode listen through.", pick("pick-mic", found.mics, devices.micId(), devices.setMic)), "input sound"));
  if (found.speakers.length && devices.canPickSpeaker()) rows.push(words(setRow("Speakers", "Where Vision's voice plays.", pick("pick-speaker", found.speakers, devices.speakerId(), devices.setSpeaker)), "output sound headphones"));
  return rows.length ? [section(`On this ${device}`, ...rows)] : [];
}

/** What a row says under its name, now that there is something to say. */
function tell(row: HTMLElement, said: string) {
  let line = row.querySelector(".set-hint");
  if (!line) {
    row.querySelector(".set-text")!.append(line = hintLine(""));
    line.setAttribute("role", "status");
  }
  line.textContent = said;
}

/** The button that has Vision say a line here: how that goes is told, then `heard` once it has been said. */
function hearIt(host: SettingsHost, say: (text: string) => void, heard: () => void): HTMLButtonElement {
  const b = button("Hear it", async () => {
    const name = (text: string, busy: boolean) => { b.disabled = busy; b.lastElementChild!.textContent = text; };
    name("Playing…", true);
    say("The first line can take half a minute, while the voice loads.");
    try { await host.speak(LINE); heard(); } catch (err) { say(`It couldn't be played: ${err instanceof Error ? err.message : err}`); }
    name("Hear it", false);
  }, { icon: "Play" });
  b.classList.add("voice-hear");
  return b;
}

/** Right after it was set up: Vision says a line, then asks whether it was heard. */
function soundCheck(host: SettingsHost): HTMLElement {
  const buttons = el("div", "set-buttons");
  const row = setRow("Can you hear it?", `Vision says a line through this ${device}'s speakers.`, buttons), say = (text: string) => tell(row, text);
  const play = hearIt(host, say, () => {
    say("Did you hear Vision?");
    buttons.replaceChildren(
      button("Yes", () => { justSetUp = false; say("Then you're set."); buttons.replaceChildren(play); }),
      button("No", () => { say(`Check the volume and which speakers this ${device} plays through, then play it again.`); buttons.replaceChildren(play); }));
  });
  buttons.append(play);
  return row;
}
