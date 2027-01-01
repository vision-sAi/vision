// Voice mode: a call with Vision in the chat on screen, as on the phone. Press the button by the mic and just
// talk: when you stop, the computer's Whisper works out what you said (POST /transcribe, as dictation does),
// it goes into the chat as a spoken turn, and the reply comes back out loud a sentence at a time (the `audio`
// frames every client is sent; this window plays them only during a call). Talk over Vision and it stops.
// While it runs, the composer is the call: what it's doing, a big microphone that mutes you, a button that
// mutes Vision's voice (the replies then come as text only) and hang up. No typing on a call.
//
// The microphone stays open the whole call. Hearing where an utterance starts and ends is done here, on how
// loud each block is against the room's own noise. Vision's voice coming back in through the microphone is
// the web view's echo canceller's to remove; where it says it has none, the call is half duplex: nothing is
// heard while Vision talks, so there is no cutting in (Esc still stops the reply).

import { invoke } from "@tauri-apps/api/core";
import * as devices from "./devices";
import * as mic from "./mic";
import { swapIcon } from "./motion";
import type { Json } from "./render";

type Phase = "off" | "starting" | "listening" | "transcribing" | "waiting" | "speaking";

export interface Host {
  toast: (text: string) => void;
  /** The chat on screen; null while it is a new one the server hasn't opened yet. */
  chat: () => string | null;
  busy: (chat: string) => boolean;
  /** Send what was said, as a spoken turn (into the chat on screen, opening it first if it is new). */
  say: (text: string) => void;
  send: (frame: Json) => void;
  /** A call began or ended: the composer says so. */
  changed: () => void;
}

const ONSET_S = 0.08;        // this long above the bar is a voice, not a click
const END_S = 0.8;           // this long quiet and you've finished, unless the computer says otherwise (endSilence)
const MIN_SPEECH_S = 0.25;   // less voice than this in an utterance is a cough
const MAX_SPEECH_S = 120;
const PREROLL_S = 0.4;       // kept from before the onset, so the first consonant isn't lost
const BARGE_S = 0.35;        // this much voice over Vision's and you mean it
const LINGER_S = 0.6;        // quiet between two sentences of one reply is not the end of it
const ECHO_TAIL_S = 0.25;    // the room still rings with Vision's voice this long after a sentence
const SENT_WAIT_MS = 15000;  // how long what was said may go unanswered before the call stops saying Thinking

let endS = END_S;

let host: Host = { toast: () => {}, chat: () => null, busy: () => false, say: () => {}, send: () => {}, changed: () => {} };
let phase: Phase = "off";
let muted = false;
let silenced = false;               // Vision's voice muted: replies come as text only
let shownOn = false;               // what the composer last showed, so starting and ending morph it once
let bound: string | null = null;   // the chat the call is with
let caption = "";                  // a passing word in the state's place ("Didn't catch that")
let captionTimer = 0;
let loading: Json | null = null;   // the computer is loading the voice or speech recognition: its last `voice_loading` frame
let sawLoading = false;            // this call has shown a load, so it says when that is over
let ticker = 0;
let level = 0;
let sentAt = 0;                    // when the last thing said went out, until its `start` comes back
let replied = false;               // the reply under way has said something (so talking over it stops it)
let dropping = false;              // the reply was cut off: what is left of its speech is not played

let stream: MediaStream | null = null;
let ctx: AudioContext | null = null;
let source: MediaStreamAudioSourceNode | null = null;
let tap: ScriptProcessorNode | null = null;
let fullDuplex = false;            // the echo canceller is on, so the microphone can be trusted while Vision talks

// The utterance being heard.
let floor = -60;                   // the room's noise, in dB
let preroll: Float32Array[] = [];
let utterance: Float32Array[] = [];
let inSpeech = false;
let overVision = false;            // it began over Vision's voice and isn't taken as yours yet
let onset = 0, voiced = 0, quiet = 0, heardFor = 0;

// Vision's voice.
// It plays through a context of its own at the rate it is made at. In the microphone's context (the sound card's
// rate) each piece was resampled by itself, and the ends of neighbours didn't meet: a tick at every join. Here the
// pieces are laid end to end sample for sample, and the one stream is resampled on its way out.
const VOICE_RATE = 24000;
const CUSHION_S = 0.15;            // kept in hand when starting from silence, so a late frame isn't heard
let out: AudioContext | null = null;
let meter: AnalyserNode | null = null;  // what is playing goes through it, for how loud it is right now
let playUntil = 0;                 // on out's clock
let played = false;
let generation = 0;                // stopping bumps it: a sentence still being decoded is dropped
let decoding = Promise.resolve();
const playing = new Set<AudioBufferSourceNode>();

const $ = (id: string) => document.getElementById(id) as HTMLElement;

export const on = () => phase !== "off";
/** Vision's voice is muted on this call: what is sent asks for no speech. */
export const silent = () => on() && silenced;
/** The chat a typed message is answered out loud in. */
export const chat = () => (on() ? bound : null);

const speakingFor = (tail: number) => !!out && played && out.currentTime < playUntil + tail;

/** How loud Vision's voice is at this moment, 0 to 1. */
function spoken(): number {
  if (!meter) return 0;
  const block = new Float32Array(meter.fftSize);
  meter.getFloatTimeDomainData(block);
  let sum = 0;
  for (const v of block) sum += v * v;
  return Math.min(1, Math.sqrt(sum / block.length) * 5);
}

function label(): string {
  if (caption) return caption;
  if (loading && phase !== "starting" && !muted) return loadingLabel(loading);
  switch (phase) {
    case "starting": return "Starting…";
    case "transcribing": return "";
    case "speaking": return "";  // the orb says it
    case "waiting": return "";  // the orb says it
    // Quiet until there is something to say; the line keeps its height so the mic doesn't jump.
    default: return muted ? "Muted" : "";
  }
}

function loadingLabel(ev: Json): string {
  const what = ev.part === "ears" ? "speech recognition" : "voice";
  return `${ev.stage === "warming" ? "Warming up" : "Loading"} ${what}${ev.name ? ` (${ev.name})` : ""}…`;
}

/** The computer's [listen] end_silence_ms; an older Vision doesn't send it. */
export function endSilence(ms: unknown) {
  endS = typeof ms === "number" && ms > 0 ? Math.max(0.2, ms / 1000) : END_S;
}

/** A `voice_loading` frame: the computer is getting the voice ready, has it, or couldn't. */
export function voiceLoading(ev: Json | null) {
  loading = ev && (ev.stage === "loading" || ev.stage === "warming") ? ev : null;
  if (!on()) return;
  if (loading) sawLoading = true;
  else if (ev?.stage === "failed") {
    sawLoading = false;
    host.toast(`${ev.part === "ears" ? "Speech recognition" : "The voice"} didn't load: ${ev.error ?? "unknown error"}`);
  } else if (ev?.stage === "done" && sawLoading) {
    sawLoading = false;
    say("Ready");
    return;
  }
  draw();
}

function draw() {
  const talk = $("talk"), dock = $("call"), composer = $("composer");
  if (!talk || !dock || !composer) return;
  talk.hidden = !mic.offered() || on();
  const why = mic.whyNot();
  talk.classList.toggle("off", !!why);
  talk.setAttribute("aria-disabled", String(!!why));
  talk.title = why ? why.replace("Dictation", "Voice mode") : "Talk with Vision: it listens and answers out loud";
  if (on() !== shownOn) {
    shownOn = on();
    morph(composer, () => {
      composer.classList.toggle("incall", shownOn);
      dock.hidden = !shownOn;
      $("call-voice").hidden = $("call-end").hidden = !shownOn;
    });
  }
  if (!on()) return;
  dock.dataset.phase = muted && phase === "listening" ? "muted" : phase;
  $("call-state").textContent = label();
  dock.style.setProperty("--level", (muted ? 0 : level).toFixed(2));
  // The whole card's edge glows with whoever is talking (mic.css): you, or Vision.
  composer.dataset.voice = phase === "speaking" ? "vision" : muted || phase === "starting" ? "" : "you";
  composer.style.setProperty("--talk", (phase === "speaking" ? spoken() : muted ? 0 : level).toFixed(2));
  const m = $("call-mute");
  if (m.dataset.muted !== String(muted)) {
    m.dataset.muted = String(muted);
    swapIcon(m, muted ? "MicOff" : "Mic", 24);
    m.title = muted ? "Unmute" : "Mute";
    m.setAttribute("aria-pressed", String(muted));
  }
  const v = $("call-voice");
  if (v.dataset.silenced !== String(silenced)) {
    v.dataset.silenced = String(silenced);
    swapIcon(v, silenced ? "VolumeX" : "Volume2", 17);
    v.title = silenced ? "Vision's voice is off: replies come as text. Turn it back on" : "Mute Vision's voice";
    v.setAttribute("aria-pressed", String(silenced));
  }
}

/** Change `el` and let its height glide from the old to the new instead of jumping. */
function morph(el: HTMLElement, change: () => void) {
  const from = el.offsetHeight;
  change();
  const to = el.offsetHeight;
  if (!from || Math.abs(to - from) < 2 || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  el.classList.add("morphing");
  el.style.height = `${from}px`;
  void el.offsetHeight;
  el.style.height = `${to}px`;
  const done = () => { el.classList.remove("morphing"); el.style.height = ""; el.removeEventListener("transitionend", end); clearTimeout(timer); };
  const end = (e: TransitionEvent) => { if (e.target === el && e.propertyName === "height") done(); };
  el.addEventListener("transitionend", end);
  const timer = window.setTimeout(done, 700);
}

/** Mute or unmute Vision's voice: muted, what is playing stops and the replies after come as text only. */
function setSilenced(on: boolean) {
  silenced = on;
  if (on) stopSpeaking();
  settle();
  draw();
}

function say(text: string, ms = 1400) {
  caption = text;
  clearTimeout(captionTimer);
  captionTimer = window.setTimeout(() => { caption = ""; draw(); }, ms);
  draw();
}

/** Where the call is, from what is going on: Vision's voice playing, a reply on its way, or your turn. */
function settle() {
  if (phase === "off" || phase === "starting" || phase === "transcribing") return;
  const waiting = (bound !== null && host.busy(bound)) || (sentAt > 0 && Date.now() - sentAt < SENT_WAIT_MS);
  phase = speakingFor(LINGER_S) ? "speaking" : waiting ? "waiting" : "listening";
}

export async function start() {
  if (on()) return;
  const why = mic.whyNot();
  if (why) { host.toast(why.replace("Dictation", "Voice mode")); return; }
  phase = "starting";
  muted = false;
  silenced = false;
  bound = host.chat();
  caption = "";
  sawLoading = !!loading;
  sentAt = 0;
  replied = dropping = false;
  resetUtterance();
  preroll = [];
  floor = -60;
  mic.call(true);
  host.changed();
  draw();
  try {
    stream = await devices.openMic({ channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true });
    if (phase !== "starting") { stream.getTracks().forEach((t) => t.stop()); stream = null; return; } // hung up meanwhile
    fullDuplex = stream.getAudioTracks?.()[0]?.getSettings?.().echoCancellation === true;
    ctx = new AudioContext();
    await ctx.resume().catch(() => {});
    if (phase !== "starting") return; // hung up meanwhile: end() has closed everything
    const voice = out = new AudioContext({ sampleRate: VOICE_RATE });
    meter = voice.createAnalyser();
    meter.connect(voice.destination);
    await devices.route(voice);
    await voice.resume().catch(() => {});
    if (phase !== "starting") return;
    source = ctx.createMediaStreamSource(stream);
    // ScriptProcessor rather than an AudioWorklet, as mic.ts: in every WebKit, and no module file.
    tap = ctx.createScriptProcessor(2048, 1, 1);
    const rate = ctx.sampleRate;
    tap.onaudioprocess = (e) => hear(e.inputBuffer.getChannelData(0), rate);
    source.connect(tap);
    tap.connect(ctx.destination); // WebKit runs a processor only while it is connected; its output stays silent
  } catch (e) {
    const name = (e as DOMException)?.name;
    end();
    host.toast(name === "NotAllowedError" ? "Vision isn't allowed to use the microphone."
      : name === "NotFoundError" ? "No microphone found." : `The microphone didn't open: ${e}`);
    return;
  }
  playUntil = 0;
  played = false;
  phase = "listening";
  ticker = window.setInterval(tick, 100);
  draw();
}

function tick() {
  // The call is with one chat: a new one is taken up when the server opens it, and leaving the chat hangs up.
  const now = host.chat();
  if (bound === null) bound = now;
  else if (now !== bound) { end(); return; }
  settle();
  draw();
}

/** Hang up. The chat stops being sent speech; the reply's text carries on. */
export function end() {
  if (!on()) return;
  clearInterval(ticker);
  clearTimeout(captionTimer);
  stopSpeaking();
  tap?.disconnect();
  source?.disconnect();
  stream?.getTracks().forEach((t) => t.stop());
  ctx?.close().catch(() => {});
  out?.close().catch(() => {});
  tap = source = stream = ctx = out = meter = null;
  if (bound) host.send({ type: "hush", chat: bound });
  phase = "off";
  bound = null;
  level = 0;
  resetUtterance();
  preroll = [];
  mic.call(false);
  host.changed();
  draw();
}

function resetUtterance() {
  utterance = [];
  inSpeech = overVision = false;
  onset = voiced = quiet = heardFor = 0;
}

/** A block from the microphone: is it your voice, and has what you were saying ended? */
function hear(data: Float32Array, rate: number) {
  const seconds = data.length / rate;
  let sum = 0;
  for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
  const db = 20 * Math.log10(Math.sqrt(sum / data.length) || 1e-8);
  level = level * 0.6 + Math.min(1, Math.max(0, (db + 55) / 45)) * 0.4;
  if (phase === "off" || phase === "starting" || phase === "transcribing" || muted) {
    if (inSpeech || preroll.length) { resetUtterance(); preroll = []; }
    return;
  }
  const over = speakingFor(ECHO_TAIL_S);
  if (over && !fullDuplex) { // no canceller: everything heard while Vision talks is Vision
    if (inSpeech || preroll.length) { resetUtterance(); preroll = []; }
    return;
  }
  // The bar is higher while Vision talks: what the canceller leaves of its voice mustn't pass for yours.
  const bar = over ? Math.max(floor + 24, -30) : Math.max(floor + 12, -45);
  const loud = db > (inSpeech ? bar - 4 : bar);
  const block = new Float32Array(data);
  if (!inSpeech) {
    if (!loud && !over) floor = Math.min(-35, Math.max(-75, floor + (db - floor) * (db < floor ? 0.3 : 0.02)));
    preroll.push(block);
    let kept = preroll.reduce((n, b) => n + b.length, 0) / rate;
    while (preroll.length > 1 && kept - preroll[0].length / rate >= PREROLL_S) kept -= preroll.shift()!.length / rate;
    onset = loud ? onset + seconds : 0;
    if (onset >= ONSET_S) {
      inSpeech = true;
      overVision = over;
      utterance = preroll;
      preroll = [];
      voiced = onset;
      heardFor = utterance.reduce((n, b) => n + b.length, 0) / rate;
      quiet = 0;
    }
    return;
  }
  utterance.push(block);
  heardFor += seconds;
  if (loud) { voiced += seconds; quiet = 0; } else quiet += seconds;
  if (overVision && voiced >= BARGE_S) { overVision = false; bargeIn(); }
  if (quiet < endS && heardFor < MAX_SPEECH_S) return;
  const said = utterance, enough = voiced >= MIN_SPEECH_S && !overVision; // a blip over Vision's voice was its echo
  resetUtterance();
  if (enough) heard(said, rate);
}

/** You talked over Vision and kept going: it stops, and so does the reply if it had begun. Over only the
 * filler before a reply ("one sec"), the filler stops and the turn carries on. */
function bargeIn() {
  stopSpeaking();
  if (!replied || !bound) return;
  dropping = true;
  if (host.busy(bound)) host.send({ type: "cancel", chat: bound });
}

async function heard(parts: Float32Array[], rate: number) {
  phase = "transcribing";
  draw();
  let text = "";
  let failed = "";
  try {
    text = await invoke<string>("transcribe", mic.wav(mic.downsample(mic.join(parts), rate), Math.min(rate, mic.RATE)));
  } catch (e) {
    failed = String(e);
  }
  if (phase !== "transcribing") return; // hung up meanwhile
  phase = "listening";
  if (failed) host.toast(`Couldn't transcribe: ${failed}`); // a failed transcription is not a failed call
  else if (!text) say("Didn't catch that");
  else {
    sentAt = Date.now();
    host.say(text);
  }
  settle();
  draw();
}

/** A frame about a chat: what the call needs to know of the reply. */
export function frame(kind: string, ev: Json) {
  if (!on() || !bound || ev.chat !== bound) return;
  switch (kind) {
    case "start": sentAt = 0; replied = dropping = false; break;
    case "delta": replied = true; break;
    case "done": sentAt = 0; break;
    case "audio": if (!dropping && !silenced && typeof ev.wav === "string") play(ev.wav); break;
  }
}

/** A sentence of the reply (a base64 WAV), played after the ones before it. */
function play(b64: string) {
  const mine = generation;
  const raw = atob(b64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  decoding = decoding.then(async () => {
    if (!out || mine !== generation) return;
    const buffer = await out.decodeAudioData(bytes.buffer);
    if (!out || mine !== generation) return;
    const node = out.createBufferSource();
    node.buffer = buffer;
    node.connect(meter ?? out.destination);
    // Exactly where the last piece ends; only once that has played out is there anything to start afresh.
    const at = playUntil > out.currentTime + 0.005 ? playUntil : out.currentTime + CUSHION_S;
    node.start(at);
    playUntil = at + buffer.duration;
    played = true;
    playing.add(node);
    node.onended = () => playing.delete(node);
  }).catch(() => {});
}

function stopSpeaking() {
  generation++;
  for (const node of playing) { try { node.stop(); } catch { /* not started */ } }
  playing.clear();
  playUntil = 0;
  played = false;
}

/** The voice was switched on or off, or the server said what it can do. */
export function refresh() {
  if (on() && mic.whyNot()) end();
  draw();
}

export function setup(h: Host) {
  host = h;
  const talk = $("talk");
  if (!talk) return;
  talk.onclick = () => start();
  $("call-end").onclick = () => end();
  $("call-mute").onclick = () => { muted = !muted; draw(); };
  $("call-voice").onclick = () => setSilenced(!silenced);
  // Esc while Vision is talking quietens it at once; main.ts's Escape goes on to stop the reply.
  window.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !on() || !speakingFor(0)) return;
    stopSpeaking();
    dropping = true;
  }, true);
  // Settings › Voice picked other devices mid-call: the speakers change under it, a microphone needs the call reopened.
  window.addEventListener("audio-devices", (e) => {
    if (!on()) return;
    if ((e as CustomEvent).detail === "speaker") { if (out) devices.route(out); }
    else { end(); start(); }
  });
  draw();
}
