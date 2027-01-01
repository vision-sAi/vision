// Voice: setting it up where it isn't yet, then Vision speaking its replies, which voice, how fast.

import * as devices from "../devices";
import { device, isDesktop } from "../platform";
import { Json, el } from "../render";
import type { Page, SettingsHost } from "./index";
import { refresh } from "./index";
import { section, setRow, toggle, segmented } from "./ui";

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
  async build(body, host) {
    drawProgress = drawModel = null;
    if (isDesktop && document.documentElement.dataset.os === "windows") {
      const engine = localStorage.getItem("dictation-engine") ?? "whisper";
      const hint = (value: string) => value === "claude"
        ? "Claude Code sends audio from this PC's default mic to Anthropic."
        : "Whisper transcribes on the connected computer. Calls always use Whisper.";
      const picker = segmented([["whisper", "Whisper"], ["claude", "Claude Code"]], engine, (value) => {
        localStorage.setItem("dictation-engine", value);
        row.querySelector(".dim")!.textContent = hint(value);
        window.dispatchEvent(new Event("dictation-engine"));
      });
      const row = setRow("Transcription", hint(engine), picker);
      body.append(section("Dictation", row));
    }
    // A Vision from before it could set the voice up from here has no such page: show the switch, as ever.
    const setup: Json = await host.http("GET", "voice/setup").catch(() => ({ state: "ready" }));
    if (!body.isConnected) return;  // another page was opened meanwhile
    if (setup.state === "ready") await ready(body, host);
    else if (setup.state === "installing" || setup.state === "restarting") progress(body, host, setup);
    else offer(body, host, setup);
  },
};

const computer = (host: SettingsHost) => (host.local() ? "this computer" : host.machine() || "the computer");

/** Not set up: what it needs and how big it is, and the button, or why it can't be. */
function offer(body: HTMLElement, host: SettingsHost, s: Json) {
  const button = el("button", "primary", s.state === "failed" ? "Try again" : "Set up voice") as HTMLButtonElement;
  const row = setRow("Talk to Vision and hear it answer", s.state === "unavailable" ? s.reason
    : `Speech runs on ${computer(host)}: ${s.hardware}. Setting it up downloads ${s.download}.`, button);
  if (s.state === "unavailable") button.remove();
  const box = section("Voice", row);
  if (s.state === "failed") box.append(el("div", "set-note bad", `The voice didn't finish installing: ${s.error}`));
  for (const warning of s.warnings ?? []) box.append(el("div", "set-note", warning));
  // Which voice model to set up with, the one that suits the card picked already (an older Vision offers no choice).
  let model = "";
  if (s.state !== "unavailable" && s.models?.length) {
    model = s.model;
    const select = modelPicker(s.models, model, (id) => {
      model = id;
      const picked = s.models.find((m: Json) => m.id === id);
      row.querySelector(".set-text .dim")!.textContent = `Speech runs on ${computer(host)}: ${s.hardware}. Setting it up downloads ${picked?.download ?? s.download}.`;
    });
    box.append(setRow("Voice model", "You can switch later.", select));
    select.onchange!(new Event("change"));
  }
  button.onclick = async () => {
    button.disabled = true;
    try {
      const now = await host.http("POST", "voice/setup", undefined, model ? { model } : undefined);
      if (body.isConnected) { body.replaceChildren(); progress(body, host, now); }
    } catch (err) {
      button.disabled = false;
      host.toast(String(err));
    }
  };
  body.append(box);
}

const modelPicker = (models: Json[], current: string, pick: (id: string) => void) => {
  const select = el("select", "select") as HTMLSelectElement;
  select.id = "pick-voice-model";
  for (const m of models) {
    const o = el("option", "", `${m.name} · ${m.note}`) as HTMLOptionElement;
    o.value = m.id;
    o.selected = m.id === current;
    select.append(o);
  }
  select.onchange = () => pick(select.value);
  return select;
};

/** The size of the voice model. One that isn't on the computer is downloaded first, while the other carries on. */
function modelRow(host: SettingsHost, first: Json): HTMLElement {
  const right = el("div", "voice-model");
  const row = setRow("Voice model", "The smaller one is faster and uses about 2 GB less GPU memory. Your voices work with both.", right);
  const hint = row.querySelector(".set-text .dim")!;
  const about = hint.textContent;
  const gb = (n: number) => (n / 1e9).toFixed(1);
  const ask = (id: string) => host.http("POST", "voice/model", undefined, { model: id }).then(draw, (err) => { host.toast(String(err)); draw(now); });
  let now = first;
  function draw(s: Json) {
    now = s;
    const coming = (s.models ?? []).find((m: Json) => m.id === s.fetching);
    const select = modelPicker(s.models ?? [], s.fetching || s.model, ask);
    select.disabled = !!coming;
    right.replaceChildren(select);
    if (coming) {
      const stop = el("button", "chip-btn bordered", "Stop");
      stop.onclick = () => ask(s.model);
      right.prepend(stop);
      hint.textContent = `Downloading ${coming.name}: ${gb(s.fetched)} ${s.total ? `of ${gb(s.total)} ` : ""}GB. Vision switches to it when it's in.`;
    } else hint.textContent = s.error ? `It didn't download: ${s.error}` : about;
  }
  draw(first);
  drawModel = draw;
  return row;
}

/** Being set up: its steps, the one running with what it is on and how long it has been. */
function progress(body: HTMLElement, host: SettingsHost, first: Json) {
  const stop = el("button", "chip-btn bordered", "Stop") as HTMLButtonElement;
  const row = setRow("Setting up the voice", `This can take a while. It runs on ${computer(host)}, so you can close Settings and carry on.`, stop);
  const list = el("ol", "voice-steps");
  const note = el("div", "set-note");
  body.append(section("Voice", row), list, note);
  let now = first;
  let since = Date.now() - (first.elapsed_s ?? 0) * 1000;
  stop.onclick = () => {
    stop.disabled = true;
    stop.textContent = "Stopping…";
    host.http("POST", "voice/setup/stop").catch((err) => { stop.disabled = false; stop.textContent = "Stop"; host.toast(String(err)); });
  };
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
    note.textContent = restarting ? `It's in. Vision restarts once every reply has finished, and this ${isDesktop ? "window" : "page"} reconnects by itself.`
      : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")} so far. Stopping keeps what it has downloaded.`;
    stop.hidden = restarting;
  };
  drawProgress = (s) => { now = s; if (s.elapsed_s != null) since = Date.now() - s.elapsed_s * 1000; draw(); };
  draw();
  const clock = setInterval(() => { if (body.isConnected) draw(); else clearInterval(clock); }, 1000);
}

/** Set up: the switch, a line to hear, which voice and how fast. Everything it shows is fetched first and drawn at
 *  once, so a redraw (refresh) swaps in a whole page rather than rows popping in. */
/** Seconds in words: "a minute", "30 minutes", "45 seconds". */
function span(s: number): string {
  const [n, unit] = s >= 3600 && s % 3600 === 0 ? [s / 3600, "hour"] : s >= 60 && s % 60 === 0 ? [s / 60, "minute"] : [s, "second"];
  return n === 1 ? (unit === "hour" ? "an hour" : `a ${unit}`) : `${n} ${unit}s`;
}

async function ready(body: HTMLElement, host: SettingsHost) {
  const power = toggle(host.voiceOn(), async (on) => {
    host.setVoiceOn(on);  // first, so the voice_power frame this sends back finds nothing changed
    try { host.setVoiceOn((await host.http("POST", "voice/power", undefined, { on })).on); } catch (err) { host.toast(String(err)); }
    refresh("voice");  // the rows under it come and go with it
  }, "voice-power");
  const voice = section("Voice", setRow("Vision's voice", "Speaks replies and reads them aloud. It runs on the computer's GPU.", power));
  if (!host.voiceOn()) { body.append(voice); return; }
  const [voices, rate, model] = await Promise.all([
    host.http("GET", "voice").catch(() => null),
    host.http("GET", "voice/rate").catch(() => null),
    host.http("GET", "voice/model").catch(() => null),  // a Vision from before there was a choice has none
  ]);
  if (!body.isConnected) return;
  const warm = host.voiceWarm();
  if (warm !== null) {
    const keep = toggle(warm, async (on) => {
      host.setVoiceWarm(on);  // the switch has flipped itself: nothing to redraw unless the computer says no
      try {
        const now = (await host.http("POST", "voice/warm", undefined, { on })).on;
        host.setVoiceWarm(now);
        keep.classList.toggle("on", now);
      } catch (err) {
        host.setVoiceWarm(!on);
        keep.classList.toggle("on", !on);
        host.toast(String(err));
      }
    });
    voice.append(setRow("Keep voice loaded",
      `On: the voice and speech recognition stay in GPU memory for ${span(host.voiceIdle())} after you last use them, so the next turn starts at once. Off: they unload as soon as they're done, freeing the VRAM.`,
      keep));
  }
  if (justSetUp) body.append(section("Your voice is ready", soundCheck(host)));
  else voice.append(soundCheck(host));
  body.append(voice);
  // The devices can wait on a microphone prompt, so they never hold the page up: last time's list is drawn at
  // once and replaced when the fresh one is in.
  const slot = el("div");
  slot.style.display = "contents";
  body.append(slot);
  const draw = (found: Found) => slot.replaceChildren(...pickDevices(found));
  if (knownDevices) draw(knownDevices);
  devices.list().then((found) => {
    const changed = JSON.stringify(found) !== JSON.stringify(knownDevices);
    knownDevices = found;
    if (changed && slot.isConnected) draw(found);
  }).catch(() => {});
  if (voices) {
    const data: Json = voices;
    const select = el("select", "select") as HTMLSelectElement;
    for (const v of data.voices ?? []) {
      const o = el("option", "", v.note ? `${v.id} · ${v.note}` : v.id) as HTMLOptionElement;
      o.value = v.id;
      o.selected = v.id === data.voice;
      select.append(o);
    }
    select.onchange = () => host.http("POST", "voice", undefined, { voice: select.value }).catch((err) => host.toast(String(err)));
    voice.append(setRow("Voice", "", select));
  }
  if (model?.models?.length) voice.append(modelRow(host, model));
  if (rate) {
    const data: Json = rate;
    const wrap = el("div", "rate");
    const range = el("input") as HTMLInputElement;
    Object.assign(range, { type: "range", min: "0.5", max: "2", step: "0.05", value: String(data.rate ?? 1) });
    const shown = el("span", "dim small", `${Number(range.value).toFixed(2)}×`);
    range.oninput = () => (shown.textContent = `${Number(range.value).toFixed(2)}×`);
    range.onchange = () => host.http("POST", "voice/rate", undefined, { rate: Number(range.value) }).catch((err) => host.toast(String(err)));
    wrap.append(range, shown);
    voice.append(setRow("Speed", "", wrap));
  }
}

/** Which microphone and speakers this window uses (devices.ts): for dictation, voice mode and reading aloud. */
type Found = { mics: devices.Device[]; speakers: devices.Device[] };
let knownDevices: Found | null = null;

function pickDevices(found: Found): HTMLElement[] {
  if (!found.mics.length && !found.speakers.length) return [];
  const picker = (id: string, all: devices.Device[], current: string, pick: (id: string) => void) => {
    const select = el("select", "select") as HTMLSelectElement;
    select.id = id;
    const add = (value: string, label: string) => {
      const o = el("option", "", label) as HTMLOptionElement;
      o.value = value;
      o.selected = value === current;
      select.append(o);
    };
    add("", "System default");
    for (const d of all) add(d.id, d.label);
    // The one picked is unplugged: it stays picked, and says so, for when it is back.
    if (current && !all.some((d) => d.id === current)) add(current, "Not connected");
    select.onchange = () => pick(select.value);
    return select;
  };
  const box = section(`On this ${device}`);
  if (found.mics.length) box.append(setRow("Microphone", "What dictation and voice mode listen through.", picker("pick-mic", found.mics, devices.micId(), devices.setMic)));
  if (found.speakers.length && devices.canPickSpeaker()) box.append(setRow("Speakers", "Where Vision's voice plays.", picker("pick-speaker", found.speakers, devices.speakerId(), devices.setSpeaker)));
  return box.children.length > 1 ? [box] : [];
}

/** Vision says a line, then asks whether it was heard. */
function soundCheck(host: SettingsHost): HTMLElement {
  const buttons = el("div", "sound-check");
  const row = setRow("Can you hear it?", "", buttons);
  const hint = el("div", "dim small", `Vision says a line through this ${device}'s speakers.`);
  row.querySelector(".set-text")!.append(hint);
  const play = el("button", "chip-btn bordered", "Play") as HTMLButtonElement;
  const button = (label: string, click: () => void) => { const b = el("button", "chip-btn bordered", label); b.onclick = click; return b; };
  play.onclick = async () => {
    play.disabled = true;
    play.textContent = "Playing…";
    buttons.replaceChildren(play);
    hint.textContent = "The first line can take half a minute, while the voice loads.";
    try {
      await host.speak(LINE);
      hint.textContent = "Did you hear Vision?";
      buttons.replaceChildren(
        button("Yes", () => { justSetUp = false; hint.textContent = "Then you're set."; buttons.replaceChildren(play); }),
        button("No", () => { hint.textContent = `Check the volume and which speakers this ${device} plays through, then play it again.`; buttons.replaceChildren(play); }));
    } catch (err) {
      hint.textContent = `It couldn't be played: ${err instanceof Error ? err.message : err}`;
    }
    play.disabled = false;
    play.textContent = "Play again";
  };
  buttons.append(play);
  return row;
}
