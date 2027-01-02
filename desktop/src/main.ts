// The desktop and browser interface: platform.ts supplies the connection to `vision serve`;
// this page keeps the chats and draws them (render.ts).

import {
  invoke, isDesktop, preparePlatform, listen, isPermissionGranted, onAction, requestPermission,
  sendNotification, openUrl, relaunch, check, byTouch, isNarrow, type Update,
} from "./platform";
import { computerAt, idOf } from "./browser";
import * as tab from "./tab";
import * as activity from "./activity";
import * as others from "./others";
import * as preview from "./preview";
import * as agents from "./agents";
import * as computers from "./computers";
import type { Source } from "./http";
import * as conductor from "./conductor";
import { setZoom, zoom } from "./display";
import { forget, say, still } from "./motion";
import { drawWorking, initWorking } from "./working";
import * as schedules from "./schedules";
import { accountName } from "./secret";
import * as usage from "./usage";
import * as whenout from "./whenout";
import * as history from "./history";
import * as files from "./files";
import * as settings from "./settings";
import { selfUpdates } from "./settings/about";
import * as notifications from "./settings/notifications";
import * as voicePage from "./settings/voice";
import * as drafts from "./drafts";
import type { Attachment } from "./drafts";
import * as unread from "./unread";
import * as mic from "./mic";
import * as call from "./call";
import * as devices from "./devices";
import { visionFace } from "./buddy";
import { Refused, errorOf } from "./http";
import { IconName, icon, placeIcons } from "./icons";
import { closeSetup, firstRun, setupInit, step } from "./setup";
import { initFind, openFind, refreshFind } from "./find";
import { initCompact, setCompactAvailable } from "./compact";
import {
  Json, Msg, agentOf, drawMsg, el, markdown, planOf, playMark, setPictureLoader, setPictureViewer, setVideoPlayer, splitAttachments, toolOf, VIDEO_TYPES,
  placeFixed, updateAgent, updateTool,
  type Agent,
} from "./render";

interface Question { question: string; header?: string; multiSelect?: boolean; options: { label: string; description?: string }[] }
/** A new chat not yet on the server: it is opened there when its first message goes. */
interface Draft {
  workdir: string; folder: string; model?: string; effort?: string; provider?: string; modelLabel: string; mode: string;
  /** The account picked for it per provider (the model menu's login row); a provider not here starts on its default. */
  accounts?: Record<string, string>;
}

const chats = new Map<string, Json>();          // chat id → its latest summary (`chat` frame)
const transcripts = new Map<string, Msg[]>();   // chat id → what the window shows
const questions = new Map<string, Question[]>(); // chat id → the form waiting for an answer
let view: "chat" | "agents" | "scheduled" = "chat"; // "scheduled": Coming up
let active: string | null = null;
let draft: Draft | null = null;
let machine = "";
let install = "";                               // hello.machine: which install it is, the same under every address
let readAloudOn = false;                        // hello.read_aloud: POST /speak/pieces is there
let shellOn = false;                            // hello.shell: the computer runs `!` commands
let goalOn = false;                             // hello.goal: a message `/goal …` keeps a chat working
let lookingOn = false;                          // hello.looking: the server takes `looking` frames
let voiceIdle = 60;                             // hello.voice_idle_s: how long Keep voice loaded keeps it after use
let voiceModeFrames = false;                    // hello.voice_mode: the server takes `voice_mode` frames
let voiceModeSent = false;                      // what this connection last told it: voice mode is open
let voiceOn = false;                            // hello.voice_on, then `voice_power` frames
let voiceWarm: boolean | null = null;           // hello.voice_warm (null: a Vision without Keep voice loaded), then `voice_warm` frames
let serverVersion = "";
let updateHow: string | null = null;            // hello.update: what to run, when a newer Vision is out
let serverProtocol: number | null = null;
let updating: Json | null = null;               // hello.server_update, then its frames: how an update started from a page goes; null: can't be
let updateBegun = false;                        // …by this page: it loads again once the new Vision is up
let newerPage = false;                          // the website was updated since this page was loaded
const PROTOCOL = 1;                             // vision/server.py PROTOCOL this app speaks
let system: Json = {};                          // the system's appearance (lib.rs `appearance`)
const closing = new Set<string>();             // chats closed here: closing the one on screen moves to the newest
let wantNew = false;                            // a `new` went out: switch to the chat it opens
let resuming = false;                            // a `resume` went out (History): switch to the chat it opens
let pendingSend: { text: string; images: string[]; mode: string; spoken?: boolean } | null = null; // the draft's first message
let paired: { url: string; name: string } | null = null; // the computer this window talks to: the one the open chat is on
let link = "";                                  // how the connection to it stands: "connecting", "online", "offline", "refused", "error"
let away: { url: string; chat: string } | null = null; // a chat opened on a computer that can't be reached: what is on screen says so
let opening = "";                               // the chat to be on screen once the computer just gone to has said hello
const onArrival: (() => void)[] = [];           // what else waits for that
let landing: [Json, (ev: Json) => void][] | null = null; // what was heard of a computer being paired, before its address is known here
let repairedLocal = false;                      // the local key was refreshed once after a refusal
const EARLY = "early";                           // where typing goes until the first chat is on screen
let unsentAt = EARLY;                           // whose unsent message the composer holds (drafts.ts `place`)
let unsent = drafts.at(EARLY);                  // that message
let renaming: { chat: string; where: "side" | "head"; input: HTMLInputElement } | null = null; // a chat's name being edited
let branching: { text: string; images: string[]; earlier: Msg[] } | null = null; // an edited message went out: switch to the chat it opens
let redrawingSidebar = false;

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

// ---------------------------------------------------------------- talking to Vision

const send = (frame: Json) => invoke("send", { frame }).catch((e) => toast(String(e)));
const http = (method: string, path: string, query?: Json, body?: Json) =>
  invoke<any>("http", { method, path, query: query ?? null, body: body ?? null }).catch((e) => { throw errorOf(e); });
/** …to the saved computer at this address, the one in use or not. */
const httpOf = (url: string): Source["http"] => (method, path, query, body) =>
  url === paired?.url ? http(method, path, query, body) : computers.http(url, method, path, query, body);

/** Take in something heard of a computer, unless the window has gone on to another meanwhile. */
function hear(ev: Json, take: (ev: Json) => void) {
  if (landing) landing.push([ev, take]);
  else if (!ev.computer_url || ev.computer_url === paired?.url) take(ev);
}

function row(r: Json): Msg {
  if (r.role === "shell") {
    return { ...blank("shell", r.text ?? ""), shellRunning: !!r.running, shellOutput: r.output ?? "", shellCode: r.running ? undefined : r.code ?? null };
  }
  const role = r.role === "checkin" ? "assistant" : r.role === "user" || r.role === "assistant" ? r.role : "note";  // (checkin: an older server's)
  const sent = role === "user" ? splitAttachments(r.text ?? "") : { text: r.text ?? "", images: [], picked: [] };
  return {
    role, text: sent.text, images: sent.images, picked: sent.picked, durationMs: r.duration_ms, error: r.error || undefined, login: r.login || undefined,
    tools: Array.isArray(r.tools) ? r.tools.map(toolOf) : [],
    agents: Array.isArray(r.agents) ? r.agents.map(agentOf) : [],
    cards: Array.isArray(r.cards) && r.cards.length ? r.cards : undefined,
    updates: role === "note" && Array.isArray(r.updates) && r.updates.length ? r.updates : undefined,
  };
}

const liveStart = new Map<string, number>(); // where the running turn begins in a chat's transcript
const ranAgents = new Map<string, Agent[]>(); // the last turn's agents: the card keeps them until the next one starts
const fetched = new Map<string, Map<string, Msg[]>>(); // chat → its last /history rows, as messages, by row
const rowAt = new WeakMap<Msg, { chat: string; at: number; text: string }>(); // a message from /history: its chat, its row there, its text as sent

/** Load a chat's transcript ahead of its opening (hovered in the list, or one of the latest), so it opens at once. */
const prefetching = new Set<string>();
async function prefetch(chat: string) {
  if (transcripts.has(chat) || prefetching.has(chat) || !chats.has(chat)) return;
  prefetching.add(chat);
  try { await loadHistory(chat); } finally { prefetching.delete(chat); }
}

/** …and one on another computer: opened, it shows at once while the window goes over to that one. */
async function prefetchThere(url: string, c: Json) {
  if (transcripts.has(c.chat) || prefetching.has(c.chat) || c.busy || others.at(url).state !== "online") return;
  prefetching.add(c.chat);
  try {
    const list = messagesOf(c.chat, await computers.http(url, "GET", "history", { chat: c.chat, limit: "200" }));
    if (!transcripts.has(c.chat)) transcripts.set(c.chat, list);
  } catch { /* it is fetched when it is opened */ } finally { prefetching.delete(c.chat); }
}

/** Rows of /history as messages. A row the last fetch already turned into one keeps it, so its drawn bubble is reused
 *  rather than its markdown rebuilt; when nothing changed the transcript isn't redrawn at all. */
function messagesOf(chat: string, rows: Json[]): Msg[] {
  const before = fetched.get(chat);
  const next = new Map<string, Msg[]>();
  const list = rows.map((r, at) => {
    const sig = JSON.stringify(r);
    const m = before?.get(sig)?.shift() ?? row(r);
    next.has(sig) ? next.get(sig)!.push(m) : next.set(sig, [m]);
    if (r.role === "user") rowAt.set(m, { chat, at, text: r.text ?? "" });  // what an edit names it by
    return m;
  });
  fetched.set(chat, next);
  return list;
}

/** Fetch the latest chats one after another, once the list has come in. */
async function prefetchRecent() {
  const recent = [...chats.values()].sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0)).slice(0, 8);
  for (const c of recent) await prefetch(c.chat);
}

/** `rejoined`: the socket just came back, so the server's picture of the running reply is the fuller one.
 * Otherwise the reply streamed so far stays as it is: the chat summary held here is from the turn's start,
 * with none of the text or steps since. `still`: whoever is reading further up stays there. */
async function loadHistory(chat: string, { rejoined = false, still = false } = {}) {
  const url = paired?.url;
  try {
    const rows: Json[] = await http("GET", "history", { chat, limit: "200" });
    if (url !== paired?.url) return;  // on to another computer meanwhile
    const list = messagesOf(chat, rows);
    const was = transcripts.get(chat);
    const c = chats.get(chat);
    // What Conductor's jobs said during the running reply stands after it, and that isn't among the rows yet.
    const late = c?.busy ? list.filter((_, at) => rows[at].late) : [];
    if (c?.busy) {
      if (late.length) list.splice(0, list.length, ...list.filter((m) => !late.includes(m)));
      const have = transcripts.get(chat) ?? [];
      const from = liveStart.get(chat);
      const held = from !== undefined && from < have.length && have.slice(from).some((m) => m.streaming) ? have.slice(from) : [];
      liveStart.set(chat, list.length);
      list.push(...(held.length && !rejoined ? held.filter((m) => !m.updates) : liveFrom(c)), ...late);
    } else liveStart.delete(chat);
    const same = !!was && was.length === list.length && list.every((m, i) => m === was[i]);
    if (!same) transcripts.set(chat, list);
    if (chat === active && !was) drawView();  // its computer was off, and the page said so until now
    if (chat === active) {
      const back = still && !findInChat ? holdPlace() : null;
      if (!same || findInChat) drawTranscript(!still);
      back?.();
      findInChat = "";
    }
    else if (!same) warm(chat); // a search hit stays wanted until the fresh history is drawn
  } catch (e) {
    if (url !== paired?.url || link !== "online") return;  // fetched again once it is back; until then the page says it isn't
    if (chat === active) findInChat = "";
    // Conductor lives on a computer that can't be reached from the connected one: the chat and the panel say that.
    const home = conductor.is(chat) ? conductor.home() : null;
    if (home && !home.here && (!home.online || (e instanceof Refused && e.status === 503))) {
      // (Not said yet, or back by now: a moment later that is known.)
      if (home.online) setTimeout(() => { if (active === chat && conductor.is(chat) && !transcripts.has(chat) && !conductor.homeAway()) loadHistory(chat); }, 3000);
      return;
    }
    toast(`Couldn't load that chat: ${e}`);
  }
}

/** The running turn's agents, in the order they started. */
const turnAgents = (chat: string): Agent[] =>
  liveStart.has(chat) ? (transcripts.get(chat) ?? []).slice(liveStart.get(chat)).flatMap((m) => m.agents) : [];

/** A turn already running when the window joined: its question and the reply so far. */
function liveFrom(c: Json): Msg[] {
  const out: Msg[] = [];
  if (c.user_note) out.push(blank("note", c.user_note)); // Vision's own turn (an agent's report), not the user's words
  else if (c.user_text) out.push({ role: "user", text: c.user_text, tools: [], agents: [] });
  out.push({
    role: "assistant", text: c.partial ?? "", streaming: true, status: "Working…",
    resting: !!c.background, durationMs: c.background ? c.elapsed_ms : undefined,
    tools: (c.tools ?? []).map(toolOf), agents: (c.agents ?? []).map(agentOf),
  });
  return out;
}

// ---------------------------------------------------------------- reveal
// Text arrives in chunks of whatever size the stream happens to carry, so pasting each one in whole makes the
// reply jump. Each chunk is held and let out a little every frame instead, faster the more is waiting, so the
// words flow at a steady pace yet never fall far behind the stream.

const held = new Map<Msg, { chat: string; text: string }>();
let revealing = false;

function hold(m: Msg, chat: string, text: string) {
  const h = held.get(m);
  if (h) h.text += text; else held.set(m, { chat, text });
  if (!revealing) { revealing = true; requestAnimationFrame(reveal); }
}

function reveal() {
  revealing = false;
  for (const [m, h] of held) {
    // ~8 frames to drain whatever is waiting, never fewer than two characters a frame; breaks fall on a word end
    const n = Math.min(h.text.length, Math.max(2, Math.ceil(h.text.length / 8)));
    let cut = n;
    if (cut < h.text.length) { const sp = h.text.lastIndexOf(" ", n); if (sp > n / 2) cut = sp + 1; }
    m.text += h.text.slice(0, cut);
    h.text = h.text.slice(cut);
    if (!h.text) held.delete(m);
    if (h.chat === active) scheduleDraw();
  }
  if (held.size) { revealing = true; requestAnimationFrame(reveal); }
}

/** Let out whatever a reply still holds, at once: it has ended, or something else now needs its full text. */
function settle(m: Msg) {
  const h = held.get(m);
  if (!h) return;
  m.text += h.text;
  held.delete(m);
}

/** The model is writing or working. A finished reply that only background work keeps open isn't: the server takes a
 * message straight in, so the composer is as it is at rest and the work shows in its own card (working.ts). */
const replying = (c?: Json): boolean => !!c?.busy && !c.background;

function streamingMsg(chat: string): Msg | undefined {
  const list = transcripts.get(chat);
  if (!list) return undefined;
  for (let i = list.length - 1; i >= 0; i--) if (list[i].streaming) return list[i];
  return undefined;
}

/** The live bubble a step's row is in, to be drawn afresh: one that began before a message was sent into the reply stays in the
 * part above it. Only the running turn is searched, as a helper woken in a later turn keeps its id. */
function holding(chat: string, has: (m: Msg) => boolean): Msg | undefined {
  const m = (transcripts.get(chat) ?? []).slice(liveStart.get(chat) ?? 0).reverse().find((m) => m.role === "assistant" && has(m));
  if (m) rendered.delete(m);
  return m;
}

/** A new step's row, placed in this bubble: the server counts `at` from the start of the whole reply. */
function placed<T extends { at?: number }>(step: T, m: Msg): T {
  if (step.at !== undefined) step.at = Math.max(0, step.at - (m.from ?? 0));
  return step;
}

const blank = (role: Msg["role"], text = ""): Msg => ({ role, text, tools: [], agents: [] });

function handle(ev: Json) {
  const kind = ev.type as string;
  const chat = ev.chat as string | undefined;
  switch (kind) {
    case "hello": {
      machine = ev.name ?? "";
      install = ev.machine ?? "";
      readAloudOn = !!ev.read_aloud;
      shellOn = !!ev.shell;
      goalOn = !!ev.goal;
      lookingOn = !!ev.looking;
      setCompactAvailable(!!ev.compact);
      voiceOn = !!ev.voice_on;
      voiceWarm = typeof ev.voice_warm === "boolean" ? ev.voice_warm : null;
      voiceIdle = typeof ev.voice_idle_s === "number" ? ev.voice_idle_s : 60;
      call.endSilence(ev.end_silence_ms);
      call.voiceLoading(ev.voice_loading ?? null);
      voiceModeFrames = !!ev.voice_mode;
      voiceModeSent = false;  // a new connection: a call still open says so again
      syncVoiceMode();
      mic.server(voiceOn, ev.transcribe ?? null);
      call.refresh();
      serverVersion = ev.version ?? "";
      updateHow = ev.update ?? null;
      updating = ev.server_update ?? null;
      serverProtocol = typeof ev.protocol === "number" ? ev.protocol : null;
      drawNotice();
      settings.computersChanged(true);
      settings.refresh("voice");  // back after the restart that ends a voice setup: the page says it's ready
      if (paired) others.keep(paired.url, { state: "online", seen: Date.now(), name: machine, kind: ev.kind ?? "", chats: ev.chats ?? [], conductor: ev.conductor ?? null, update: updateHow });
      const seen = new Set<string>();
      for (const c of ev.chats ?? []) { chats.set(c.chat, c); seen.add(c.chat); }
      for (const id of [...chats.keys()]) if (!seen.has(id)) { chats.delete(id); transcripts.delete(id); fetched.delete(id); }
      for (const c of ev.chats ?? []) {
        if (c.waiting && c.questions?.length) questions.set(c.chat, c.questions); else questions.delete(c.chat);
      }
      for (const c of ev.chats ?? []) unread.caughtUp(placeOf(c.chat), !!c.busy, replyingTo(c));
      agents.setAsleep(ev.asleep ?? []);
      agents.loadAll();
      takeConductor(ev.conductor ?? null);
      if (opening && !chats.has(opening)) toast("That chat is closed. It is in History.");
      opening = "";
      const asked = isDesktop ? "" : tab.takeAsked();  // the address this tab was opened with
      if (asked && !goTo(asked, false)) toast("That chat is closed. It is in History.");
      if (active && !chats.has(active)) { const was = placeOf(active); active = null; startDraft(was); } // gone while away: never another chat in its place
      if (draft && !draft.workdir) void fillDraft();  // begun before it could be asked
      if (!active && !draft && !away && !onArrival.length) { active = conductor.on() && chats.has(conductor.chat()) ? conductor.chat() : newestChat(); if (!active) startDraft(); }
      if (active) loadHistory(active, { rejoined: true });
      drawAll();
      prefetchRecent();
      for (const then of onArrival.splice(0)) then();
      usage.refreshRing();
      if (conductor.home() && computers.several()) void computers.meet().then(() => { activity.refresh(); drawConductorRow(); settings.conductorChanged(); });  // which of them it could work on too
      return;
    }
    case "chat": {
      chats.set(ev.chat, ev);
      others.save();
      if (ev.waiting && ev.questions?.length) questions.set(ev.chat, ev.questions);
      if (ev.opened && branching) { openedBranch(ev.chat); return; }
      if (ev.opened && wantNew) { wantNew = false; opened(ev.chat); return; }
      if (ev.opened && resuming) { resuming = false; select(ev.chat); return; }
      drawSidebar();
      if (ev.chat === active) { drawHeader(); drawQueued(); drawQuestion(); drawDock(); preview.place(); }
      if (!ev.busy && streamingMsg(ev.chat)) loadHistory(ev.chat); // it ended without a word here: the server's transcript has how
      crewChanged(ev.chat);
      return;
    }
    case "preview": { // the site a chat shows beside it opened, moved or closed (vision/preview.py)
      const c = chats.get(ev.chat);
      if (c) c.preview = ev.preview ?? null;
      preview.changed(ev.chat, ev.preview ?? null);
      return;
    }
    case "crew": { // one of a chat's own agents, started, a step further or stopped (vision/crew.py)
      const c = chats.get(ev.chat), a = ev.agent;
      if (!c || !a) return;
      const list: Json[] = c.crew ?? [], at = list.findIndex((x) => x.id === a.id), was = list[at];
      if (a.gone) { if (was) c.crew = list.filter((x) => x !== was); }
      else if (was) list[at] = a;
      else c.crew = [...list, a];
      crewChanged(ev.chat, was?.state !== a.state || !!was?.to_merge !== !!a.to_merge || !!a.gone);
      return;
    }
    case "conductor": {
      const had = conductor.on(), was = conductor.chat();
      takeConductor(ev);
      if (was && conductor.on() && !conductor.is(was)) { followConductor(was); return; }
      if (had !== conductor.on()) drawAll();  // turned on or off meanwhile: the list and the pages change with it
      return;
    }
    case "chat_closed":
      preview.closed(ev.chat);
      chats.delete(ev.chat); transcripts.delete(ev.chat); fetched.delete(ev.chat); liveStart.delete(ev.chat); ranAgents.delete(ev.chat); questions.delete(ev.chat);
      if (ev.moved_to && chats.has(ev.moved_to)) carryUnsent(placeOf(ev.chat), placeOf(ev.moved_to));
      // The chat on screen: closed here, the newest takes its place; moved (its conversation opened in a
      // terminal), follow it; gone any other way, a new chat rather than someone else's.
      if (active === ev.chat) {
        const next = ev.moved_to && chats.has(ev.moved_to) ? ev.moved_to : closing.has(ev.chat) ? newestChat() : null;
        if (next) { active = next; loadHistory(next); } else { active = null; startDraft(closing.has(ev.chat) ? undefined : placeOf(ev.chat)); }
      }
      drafts.drop(placeOf(ev.chat));
      unread.drop(placeOf(ev.chat)); // moved too: it was opened in a terminal, and seen there
      closing.delete(ev.chat);
      drawAll();
      drawBadge(); // its agents aren't counted any more
      return;
    case "project":
    case "project_removed":
    case "thread":
    case "activity":
    case "checkin":
      return;  // an older server's scouts: there are none here
    case "scheduled":
      agents.onScheduled();
      schedules.onScheduled();
      return;
    case "server_update":
      if (!isDesktop) updateChanged(ev);
      return;
    case "slept":
      agents.onSlept({ from: ev.from, to: ev.to });
      return;
    case "update":
      updateHow = ev.update ?? null;
      drawNotice();
      return;
    case "voice_setup":
      voicePage.onSetup(ev);
      return;
    case "voice_model":
      voicePage.onModel(ev);
      return;
    case "voice_loading":
      call.voiceLoading(ev);
      return;
    case "voice_warm":
      if (voiceWarm === !!ev.on) return;  // this window's own switch: it already shows it
      voiceWarm = !!ev.on;
      settings.refresh("voice");
      return;
    case "voice_power":
      if (voiceOn === !!ev.on) return;
      voiceOn = !!ev.on;
      mic.server(voiceOn);
      call.refresh();
      settings.refresh();
      return;
    case "error":
      branching = null; resuming = false;  // an edit or History pick that couldn't open its chat: the next chat that opens isn't it
      toast(ev.text ?? "");
      if (!active && !draft && !away) startDraft();  // (it was picked on another computer, and nothing of this one is open)
      return;
    case "toast":
      toast(ev.text ?? "");
      return;
    case "accounts":  // an account was added, removed or made the default (here or from another window)
      if (ev.text) toast(ev.text);
      settings.refresh("accounts");
      http("GET", "defaults").then((d) => { setStartAccounts(d); usage.followChat(); }).catch(() => {});  // a new chat's ring is the default's
      return;
  }
  if (!chat) return;
  call.frame(kind, ev);
  const list = transcripts.get(chat);
  switch (kind) {
    case "start": {
      const c = chats.get(chat);
      if (c) { c.busy = true; c.background = ""; c.jobs = []; }
      if (ev.text || ev.note === undefined) ranAgents.delete(chat); // compacting isn't a new turn
      if (c && (ev.text || ev.note === undefined)) unread.began(placeOf(chat)); // a note alone: compacting, not a reply
      if (chat === active) drawDock();
      if (!list) break;
      let from = list.length;
      if (ev.note) list.push(blank("note", ev.note));
      else {
        const last = [...list].reverse().find((m) => m.role !== "note");
        const sent = splitAttachments(ev.text ?? "");
        // An image-only message echoes back as empty text: match it on its pictures instead.
        const same = last?.role === "user" && (last.text || sent.text
          ? sameTurn(last.text, sent.text)
          : (last.images?.length ?? 0) === sent.images.length);
        if (same) from = list.indexOf(last!);
        else list.push({ ...blank("user", sent.text), images: sent.images, picked: sent.picked });
      }
      liveStart.set(chat, from);
      list.push({ ...blank("assistant"), streaming: true, status: "Thinking…" });
      break;
    }
    case "delta": { const m = streamingMsg(chat); if (m) { hold(m, chat, ev.text ?? ""); m.status = "Writing…"; } break; }
    case "steered": {
      const m = streamingMsg(chat);
      if (!list || !m) break;
      settle(m);
      m.streaming = m.resting = false; m.status = "";
      const taken = splitAttachments(ev.text ?? "");
      list.push({ ...blank("user", taken.text), images: taken.images, picked: taken.picked });
      list.push({ ...blank("assistant"), streaming: true, status: "Working…", from: (m.from ?? 0) + Array.from(m.text).length });
      // It sits in the reply now, so its queued bubble goes (an older server doesn't resend the queue).
      const c = chats.get(chat);
      if (c?.queued) {
        const i = c.queued.indexOf(ev.text);
        if (i >= 0) c.queued.splice(i, 1);
        c.sent = (c.sent || []).filter((t: string) => t !== ev.text);
      }
      break;
    }
    case "background": {
      const c = chats.get(chat), m = streamingMsg(chat);
      if (c) c.background = ev.label ?? "";
      if (m) {
        if (ev.label) settle(m);
        m.resting = !!ev.label;
        m.durationMs = ev.label ? ev.elapsed_ms : undefined;
        if (!ev.label) m.status = "Working…";
      }
      if (chat === active) drawDock();
      break;
    }
    case "jobs": {
      const c = chats.get(chat);
      if (c) c.jobs = ev.jobs ?? [];
      if (chat === active) drawWorking();
      return;
    }
    case "status": { const m = streamingMsg(chat); if (m) m.status = ev.label || (ev.tool ? `Using ${ev.tool}…` : "Working…"); break; }
    case "tool": {
      const m = streamingMsg(chat);
      if (!m) break;
      const t = holding(chat, (x) => x.tools.some((y) => y.id === ev.id))?.tools.find((x) => x.id === ev.id);
      if (t) updateTool(t, ev); else m.tools.push(placed(toolOf(ev), m));
      if (chat) preview.worked(chat, String(ev.name ?? ""));
      break;
    }
    case "agent": {
      const m = streamingMsg(chat);
      if (!m) break;
      const a = holding(chat, (x) => x.agents.some((y) => y.id === ev.id))?.agents.find((x) => x.id === ev.id);
      if (chat === active) drawWorking();
      if (a) { updateAgent(a, ev); return; } // a running turn's agents aren't in the conversation: nothing there to redraw
      m.agents.push(placed(agentOf(ev), m));
      m.status = "Working…"; // it has stopped writing to hand this out
      break;
    }
    case "question":
      questions.set(chat, ev.questions ?? []);
      if (!document.hasFocus()) notify(chats.get(chat)?.title || "Vision", asksWhat(ev.questions), conductor.is(chat) ? "conductor" : "asks", chat);
      if (chat === active) drawQuestion();
      return;
    case "answered":
      questions.delete(chat);
      { const m = streamingMsg(chat); if (m) m.status = "Working…"; }
      if (chat === active) drawQuestion();
      break;
    case "done": {
      const ran = turnAgents(chat);
      // One that never reported back was cut off with the turn: it isn't still working.
      if (ran.length) ranAgents.set(chat, ran.map((a) => (a.done ? a : { ...a, done: true, cutOff: true })));
      const m = streamingMsg(chat);
      if (m) {
        settle(m);
        m.streaming = m.resting = false; m.status = "";
        if (!m.text && ev.text) m.text = ev.text;
        m.error = ev.error || undefined;
        m.login = ev.login || undefined;
        m.durationMs = ev.duration_ms;
        if (ev.cards?.length) m.cards = ev.cards;
      }
      const c = chats.get(chat);
      if (c) { c.busy = !!ev.busy; c.background = ""; c.jobs = []; }
      // `handed_back`: no reply ended. A chat's wait was called off, and what was queued behind it is back, not sent.
      if (c && !ev.busy && ev.compacted === undefined && !ev.handed_back) unread.ended(placeOf(chat), inFront(chat));
      questions.delete(chat);
      if (!document.hasFocus() && !ev.busy && !ev.compacted && !ev.handed_back) {
        notify(c?.title || "Vision", ev.error ? `Stopped: ${ev.error}` : gist(ev.text), conductor.is(chat) ? "conductor" : "replies", chat);
      }
      // The server's transcript is the one to keep (it times each part). Conductor also replies to what the phone or a worker said.
      if (!ev.busy) loadHistory(chat, { still: conductor.is(chat) });
      if (chat && !ev.busy) preview.turnEnded(chat);  // a page that doesn't follow its files shows what the reply changed
      // What the reply said of its limits moves the ring at once; one that said nothing has them read again.
      if (!usage.seen(ev.usage) && !ev.busy && chat === active) usage.refreshRing();
      drawSidebar();
      if (chat === active) { drawQuestion(); drawDock(); }
      break;
    }
    case "note": {
      const last = list?.[list.length - 1], update = ev.update as Json | undefined;
      // How a job of Conductor's goes: those that come one after the other are one row, as in /history.
      if (update && last?.updates) {
        if (last.updates.some((u) => u.agent === update.agent && u.at === update.at)) return;  // (the history had it first)
        last.updates = [...last.updates, { ...update, fresh: true }].slice(-60);
        rendered.delete(last);
      } else list?.push({ ...blank("note", ev.text ?? ""), updates: update && [update] });
      break;
    }
    case "shell": {
      // A `!` command: a frame when it starts, then one with what it printed when it ends.
      if (!list) break;
      const running = [...list].reverse().find((m) => m.role === "shell" && m.shellRunning && m.text === ev.text);
      if (ev.running) list.push({ ...blank("shell", ev.text ?? ""), shellRunning: true });
      else if (running) Object.assign(running, { shellRunning: false, shellOutput: ev.output ?? "", shellCode: ev.code ?? null });
      else list.push({ ...blank("shell", ev.text ?? ""), shellOutput: ev.output ?? "", shellCode: ev.code ?? null });
      break;
    }
    case "shell_output": {
      const running = [...(list ?? [])].reverse().find((m) => m.role === "shell" && m.shellRunning && m.text === ev.text);
      if (running) running.shellOutput = ev.output ?? "";
      break;
    }
    default:
      return;
  }
  if (chat === active) scheduleDraw();
}

/** The server adds attachment paths to the text it echoes back: the same turn if the typed part matches. */
function sameTurn(sent: string, echoed: string | undefined) {
  return echoed !== undefined && (sent === echoed || echoed.startsWith(sent));
}

/** The chat that moved last. Conductor's only when there is no other: it isn't one among the rest. */
function newestChat(): string | null {
  const all = [...chats.values()].sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
  return (all.find((c) => !conductor.is(c.chat)) ?? all[0])?.chat ?? null;
}

// ---------------------------------------------------------------- unsent messages

/** Where this window's unsent message for `chat` is kept; null: the new-chat page. */
const placeOf = (chat: string | null) => drafts.place(paired?.url ?? "", chat ?? "");
/** …for a chat on any computer. */
const placeAt = (url: string, chat: string) => drafts.place(url, chat);
/** The reply being written is to words of the user's, or comes with a line of Vision's: a compaction is only busy. */
const replyingTo = (c: Json): boolean => !!c.busy && !!(c.replying ?? (c.user_text || c.user_note));

/** The composer shows the unsent message of the chat on screen: called by every redraw, it acts on a change of chat. */
function syncComposer() {
  if (!active && !draft) return; // not connected yet
  const here = placeOf(active);
  if (here === unsentAt) return;
  if (unsentAt === EARLY) drafts.move(EARLY, here);
  unsentAt = here;
  unsent = drafts.at(here);
  const input = $<HTMLTextAreaElement>("input");
  if (input.value !== unsent.text) { mic.leave(); input.value = unsent.text; }
  grow(input);
  drawShellMode();
  for (const a of unsent.files) loadPreview(a);
  drawAttachments();
}

/** One place's unsent message goes on at another (the new chat it was typed for opened, or its chat moved). */
function carryUnsent(from: string, to: string) {
  drafts.move(from, to);
  if (unsentAt === from) unsentAt = ""; // the next redraw takes it up again
}

/** The user is looking at this chat: it's on screen, in the window they're using. */
const inFront = (chat: string) => chat === active && !draft && view === "chat" && document.hasFocus();

function select(chat: string) {
  active = chat;
  draft = null;
  away = null;
  view = "chat";
  unread.read(placeOf(chat), !!chats.get(chat)?.busy);
  drawAll();
  loadHistory(chat);
  focusInput();
}

/** Ready to type. On a phone the keyboard would cover the chat just opened: it waits for a tap. */
function focusInput() {
  if (!byTouch()) $("input").focus();
}

// ---------------------------------------------------------------- what a browser tab's address names (tab.ts)

/** What is on screen, as the address has it. "" before the first chat is. */
function placeShown(): string {
  if (view === "agents") return "activity";
  if (view === "scheduled") return "coming-up";
  return draft ? "new" : active ? `chat/${active}` : "";
}

/** Show what an address names. False when it isn't there any more. `fetch`: now, rather than by whoever called. */
function goTo(place: string, fetch = true): boolean {
  const chat = place.startsWith("chat/") ? place.slice(5) : "";
  if (chat) {
    if (!chats.has(chat)) return false;
    if (fetch) select(chat); else { active = chat; draft = null; view = "chat"; }
  } else if (place === "new") startDraft();
  else if (place === "activity") act("activity");
  else if (place === "coming-up") act("scheduled");
  else return false;
  return true;
}

/** In a browser, Ctrl-click (⌘ on a Mac) and the middle button open a chat in a tab of its own. True when this click did. */
function ownTab(e: MouseEvent, url: string, chat: string): boolean {
  if (isDesktop || !(e.ctrlKey || e.metaKey || e.button === 1)) return false;
  e.preventDefault();
  window.open(tab.addressOf(chat, idOf(url)), "_blank", "noopener");
  return true;
}

/** The tab's address and title say what it shows, and how many chats have something new. */
function drawTab() {
  const gone = view === "chat" ? away : null;
  const chat = gone ? rowOf(gone.url, gone.chat) : view === "chat" && !draft && active ? chats.get(active) : undefined;
  const name = view === "agents" ? "All activity" : view === "scheduled" ? "Coming up" : draft ? "New chat"
    : chat ? (conductor.is(chat.chat) ? "Conductor" : chat.title || "New chat") : "";
  const all = [...allChats(), ...conductors().map((k) => ({ url: k.url, c: rowOf(k.url, k.chat) ?? {} }))];
  const news = all.filter(({ url, c }) => !isOff(url) && !(url === paired?.url && inFront(c.chat)) && (c.waiting || (!c.busy && unread.has(placeAt(url, c.chat)))));
  tab.shows(gone ? `chat/${gone.chat}` : placeShown(), name, news.length, gone ? idOf(gone.url) : undefined);
}

// ---------------------------------------------------------------- new chats

/** A new chat, kept here until its first message: the folder and model are picked first, as in the phone app. */
let lastDefaults: Partial<Draft> & { modelLabel: string } = { modelLabel: "" };  // the server's newest new-chat defaults
let startAccounts: Record<string, string> = {};  // provider → the account new chats start on (GET /defaults); one with a single login isn't here

function setStartAccounts(defaults: Json) {
  startAccounts = Object.fromEntries((defaults.tabs ?? []).filter((t: Json) => t.accounts && t.account?.id).map((t: Json) => [t.provider, t.account.id]));
}
async function startDraft(unsentFrom?: string) {
  view = "chat";
  away = null;
  const up = link === "offline" && !unsentFrom ? firstUp() : undefined;
  if (up) { await switchComputer(up.url, { draft: true }); return; }  // the one used last is off: on one that isn't
  bringWords();
  if (unsentFrom) carryUnsent(unsentFrom, placeOf(null)); // its chat is gone: what was typed there isn't
  const keepFolder = draft?.workdir ? draft : null;
  // The last defaults show straight away, so the model pill doesn't flash "Model" while the server answers.
  draft = { workdir: keepFolder?.workdir ?? "", folder: keepFolder?.folder ?? "", mode: "auto", ...lastDefaults };
  active = null;
  drawAll();
  focusInput();
  await fillDraft();
}

/** There is one new chat, wherever it is to run: what was typed for it while that was another computer comes along. */
function bringWords() {
  const here = placeOf(null);
  for (const c of computers.saved()) {
    const there = placeAt(c.url, "");
    if (there === here || !drafts.has(there)) continue;
    const u = drafts.at(there), left = u.files.filter((f) => f.path);
    u.files = u.files.filter((f) => !f.path);
    drafts.move(there, here);
    if (left.length) toast(`${left.length === 1 ? `“${left[0].name}” was` : "The files you attached were"} sent to ${nameAt(c.url)}. Attach ${left.length === 1 ? "it" : "them"} again for ${nameAt(paired?.url ?? "")}.`);
  }
}

/** The folder and model a new chat starts with, as its computer has them. */
async function fillDraft() {
  const url = paired?.url;
  try {
    const [folders, defaults] = await Promise.all([http("GET", "folders"), http("GET", "defaults")]);  // not "models": with no chat named that is the latest chat's
    if (url !== paired?.url) return;
    if (draft && !draft.workdir) { draft.workdir = folders.path; draft.folder = folders.label; }
    // mode: Settings > New chats (an older server: auto)
    lastDefaults = { model: defaults.current, effort: defaults.effort, provider: modelProvider(defaults, defaults.current), modelLabel: modelLabel(defaults, defaults.current, defaults.effort), ...(defaults.mode ? { mode: defaults.mode } : {}) };
    setStartAccounts(defaults);
    if (draft) Object.assign(draft, lastDefaults);
    drawDock();
    usage.followChat();
    drawWelcome();
  } catch { /* the chips stay blank until the server answers */ }
}

/** An effort level as people read it: "High", "xHigh", "Ultracode". */
function effortTitle(level: string): string {
  if (level === "xhigh") return "xHigh";
  return level ? level[0].toUpperCase() + level.slice(1) : "Off";
}

/** The provider a model runs on, from the tab it is listed under ("Codex"); a server of your own says it in the id ("ollama/qwen3"). */
function modelProvider(data: Json, model: string): string | undefined {
  const tab = (data.tabs ?? []).find((t: Json) => (t.models ?? []).some((m: Json) => m.id === model));
  if (tab?.provider) return tab.provider;  // the computer names it; the rest is for one that doesn't yet
  const name = String(tab?.tab ?? "").toLowerCase();
  return ["claude", "codex", "grok", "local"].includes(name) ? name : model?.includes("/") ? model.split("/")[0] : undefined;
}

function modelLabel(data: Json, model: string, effort: string): string {
  for (const tab of data.tabs ?? []) for (const m of tab.models ?? []) if (m.id === model) {
    const e = (data.efforts ?? []).find((x: Json) => x.id && x.id === effort);
    return [m.label, e && effortTitle(e.label)].filter(Boolean).join(" · ");
  }
  return [model, effort].filter(Boolean).join(" · ");
}

/** The server opened the draft's chat: switch to it and send what was typed. */
function opened(chat: string) {
  carryUnsent(placeOf(null), placeOf(chat)); // typed while it was opening
  tab.replaceNext();
  active = chat;
  draft = null;
  transcripts.set(chat, []);
  const first = pendingSend;
  pendingSend = null;
  if (first) {
    if (first.mode !== (chats.get(chat)?.mode ?? "auto")) send({ type: "mode", chat, mode: first.mode });
    const shown = splitAttachments(first.text);
    transcripts.get(chat)!.push({ ...blank("user", shown.text), images: first.images, picked: shown.picked });
    send({ type: "message", chat, text: first.text, images: first.images.length ? first.images : undefined, ...spokenFlags(chat, first.spoken) });
  }
  drawAll();
}

// ---------------------------------------------------------------- edit and resend

/** Edit and resend: the edited message goes to a new chat holding this one's conversation up to it (the
 * server hands the earlier turns to a fresh session); this chat stays as it was. */
function resendEdited(m: Msg, text: string) {
  const r = rowAt.get(m);
  if (!r || !chats.has(r.chat)) return;
  const list = transcripts.get(active ?? "") ?? [];
  const i = list.indexOf(m);
  branching = { text, images: m.images ?? [], earlier: i < 0 ? [] : list.slice(0, i) };
  send({ type: "branch", chat: r.chat, at: r.at, was: r.text, text, images: m.images?.length ? m.images : undefined });
}

/** The edited message's chat is open: shown at once with the earlier turns and the message, which the server
 * is about to run (its `start` takes this bubble as its own; the history fetched after `done` replaces the lot). */
function openedBranch(chat: string) {
  const b = branching!;
  branching = null;
  active = chat;
  draft = null;
  view = "chat";
  transcripts.set(chat, [...b.earlier, { ...blank("user", b.text), images: b.images }]);
  drawAll();
}

// ---------------------------------------------------------------- rename

/** A chat's name as a field, in its sidebar row or the title above it: Return keeps it, Escape puts the old one back. */
function startRename(chat: string, where: "side" | "head") {
  const c = chats.get(chat);
  if (!c || renaming?.chat === chat || conductor.is(chat)) return;
  if (renaming) endRename(true);
  const input = el("input", "rename-input") as HTMLInputElement;
  input.value = c.title || "";
  input.placeholder = "Chat name";
  input.maxLength = 120;  // vision/server.py TITLE_CHARS
  input.spellcheck = false;
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); endRename(true); }
    else if (e.key === "Escape") { e.preventDefault(); endRename(false); }  // prevented: Escape also stops a reply
  });
  input.addEventListener("blur", () => { if (!redrawingSidebar && renaming?.input === input) endRename(true); });
  input.onclick = (e) => e.stopPropagation();     // not a click on the row, which opens the chat
  input.ondblclick = (e) => e.stopPropagation();
  renaming = { chat, where, input };
  if (where === "side") drawSidebar(); else drawHeader();
  input.focus();
  input.select();
}

function endRename(save: boolean) {
  const r = renaming;
  if (!r) return;
  renaming = null;
  const title = r.input.value.replace(/\s+/g, " ").trim();
  const c = chats.get(r.chat);
  if (save && c && title && title !== c.title) {
    c.title = title;  // shown at once; the server's `chat` frame says so on every app
    send({ type: "rename", chat: r.chat, title });
  }
  drawSidebar();
  drawHeader();
}

// ---------------------------------------------------------------- drawing

let drawPending = false;
function scheduleDraw() {
  if (drawPending) return;
  drawPending = true;
  requestAnimationFrame(() => { drawPending = false; drawTranscript(false); });
}

let shownKey = ""; // what the main pane shows, so a change of chat or page can fade in

/** Fade in whichever page just came up: a chat, the home page or the board. */
function fadeIfNew() {
  const key = `${view}/${away?.chat ?? active ?? ""}/${draft ? "draft" : ""}`;
  if (key === shownKey) return;
  shownKey = key;
  forget();  // another chat's words and numbers aren't a change in this one's
  for (const id of ["transcript", "welcome", "agents", "scheduled", "away"]) {
    const box = $(id);
    box.classList.remove("opening");
    void box.offsetWidth; // so the animation starts again
    box.classList.add("opening");
  }
}

function drawAll() {
  syncComposer();
  fadeIfNew();
  drawSidebar();
  drawHeader();
  drawComputers();
  drawView();
  drawTranscript(true);
  drawWelcome();
  drawQuestion();
  drawDock();
}

/** Which date heading a chat goes under, by when it last changed. */
/** A sidebar row's corner: how long since it last moved ("now", "12m", "3h", "2d"). A chat that's working
 *  shows a spinner there instead, one asking you something a dot. */
function rowStatus(c: Json): string {
  if (!c.updated) return "";
  const s = Date.now() / 1000 - c.updated;
  return s < 60 ? "now" : s < 3600 ? `${Math.floor(s / 60)}m` : s < 86400 ? `${Math.floor(s / 3600)}h` : s < 7 * 86400 ? `${Math.floor(s / 86400)}d`
    : new Date(c.updated * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
}

function groupOf(updated: number, now = new Date()): string {
  // Three buckets, so a few chats spread over the days don't spend a heading each (History keeps the finer ones).
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(now) - day(new Date(updated * 1000))) / 86400000);
  return days <= 0 ? "Today" : days < 7 ? "This week" : "Older";
}

/** …and on one that goes on by itself: when. */
function carryMark(carry: Json) {
  const mark = el("span", "chat-when");
  mark.append(icon("Clock", 11), agents.whenAt(carry.at));
  mark.title = `Carries on at ${agents.whenAt(carry.at)}`;
  return mark;
}

/** What a chat does by the clock (its `scheduled`, the soonest first), in a line: "Runs “Morning brief” every day at 7 AM · next
 *  tomorrow at 7:00 AM, and 1 more". */
function schedLine(list: Json[]): string {
  const first = list[0];
  return `Runs “${first.title}” ${first.words} · next ${agents.whenAt(first.next)}` + (list.length > 1 ? `, and ${list.length - 1} more` : "");
}

/** The ring on a busy chat's row. Rows are drawn afresh on every change, so it starts where the last one had got to. */
function spinner() {
  const ring = el("span", "spinner chat-busy");
  ring.style.animationDelay = `-${Math.round(performance.now() % 800)}ms`; // one turn, as in styles.css
  return ring;
}

function drawSidebar() {
  if (active && inFront(active)) unread.read(placeOf(active), !!chats.get(active)?.busy); // however it came on screen
  drawConductorRow();
  const nav = $("chats");
  const naming = renaming?.where === "side" ? renaming : null; // a row's name being edited keeps its field, and the caret in it
  const refocus = !!naming && document.activeElement === naming.input;
  redrawingSidebar = true;  // taking the field out mustn't count as leaving it
  nav.replaceChildren();
  redrawingSidebar = false;

  const all = allChats();
  let heading = "";
  for (const { url, c } of all) {
    const group = groupOf(c.updated ?? 0);
    if (group !== heading) { nav.append(el("div", "group", group)); heading = group; }
    nav.append(chatRow(url, c, naming && naming.chat === c.chat ? naming.input : null));
  }
  if (refocus && naming?.input.isConnected) naming.input.focus();
  if (!all.length) nav.append(el("div", "empty-list", "No chats yet."));
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=new_chat]")) b.classList.toggle("active", !!draft && view === "chat");
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=agents]")) b.classList.toggle("active", view === "agents");
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=scheduled]")) b.classList.toggle("active", view === "scheduled");
  if (!isDesktop) drawTab();
}

/** A chat's row. `editing`: its name as a field, while that is being changed. */
function chatRow(url: string, c: Json, editing: HTMLInputElement | null): HTMLElement {
  const here = url === paired?.url, place = placeAt(url, c.chat), off = isOff(url);
  const shown = view === "chat" && (away ? away.url === url && away.chat === c.chat : here && c.chat === active);
  const fresh = !c.waiting && !c.busy && unread.has(place); // a reply nobody has looked at yet
  const item = el("div", "chat-item" + (shown ? " active" : "") + (editing ? " renaming" : "") + (fresh ? " unread" : "") + (off ? " off" : ""));
  item.title = [c.title, computers.several() ? nameAt(url) : "", c.folder].filter(Boolean).join(" · ");
  // As on the phone: the title with the time (or what it's doing) up beside it, and under it the computer
  // it's on and its model and effort.
  const text = el("span", "chat-text");
  const top = el("span", "chat-top");
  top.append(editing ?? el("span", "chat-name", c.title || "New chat"));
  if (fresh && !editing) {
    const dot = el("span", "dot unread-dot");
    dot.title = "Unread";
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", "Unread");
    top.append(dot);
  }
  // What one that can't be reached was doing isn't known: only when it last moved.
  if (!editing) top.append(off ? el("span", "chat-when", rowStatus(c)) : c.waiting ? el("span", "dot ask chat-busy") : c.busy || (crewAtWork(c) && !c.carry_on) ? spinner() : c.carry_on ? carryMark(c.carry_on) : el("span", "chat-when", rowStatus(c)));
  text.append(top);
  const sub = el("span", "chat-sub");
  if (!shown && drafts.has(place)) sub.append(el("span", "chat-draft", "Draft"));
  if (c.source === "terminal") sub.append(icon("Terminal", 11));
  const name = nameAt(url) || (isDesktop ? "This computer" : "Vision");
  const model = c.model ? c.model + (c.effort ? " " + effortTitle(c.effort) : "") : "";
  sub.append(el("span", "chat-machine", off ? offWords(url, name) : name));
  if (model && !off) sub.append(el("span", "chat-model", "· " + model));
  if (c.scheduled?.length && !off) {  // it has something to do by the clock: when that is next
    const next = el("span", "chat-sched");
    next.append(icon("Clock", 11), agents.whenAt(c.scheduled[0].next));
    next.title = schedLine(c.scheduled);
    sub.append(next);
  }
  text.append(sub);
  item.append(text);
  if (!off) {
    const close = el("button", "icon-btn close");
    close.append(icon("X", 14));
    close.title = c.source === "terminal" ? "Quit this chat in its terminal" : "Close this chat";
    close.onclick = (e) => { e.stopPropagation(); closeChat(url, c); };
    item.append(close);
  }
  item.onclick = (e) => { if (!ownTab(e, url, c.chat)) openOn(url, c.chat); };
  item.onauxclick = (e) => ownTab(e, url, c.chat);
  item.ondblclick = () => { if (url === paired?.url) startRename(c.chat, "side"); };
  item.onmouseenter = () => void (url === paired?.url ? prefetch(c.chat) : prefetchThere(url, c));
  return item;
}

function closeChat(url: string, c: Json) {
  if (url === paired?.url) { closing.add(c.chat); send({ type: "close", chat: c.chat }); return; }
  computers.http(url, "POST", `chats/${c.chat}/close`).then(() => {
    others.drop(url, c.chat);
    drafts.drop(placeAt(url, c.chat));
    unread.drop(placeAt(url, c.chat));
    transcripts.delete(c.chat); fetched.delete(c.chat);
    drawSidebar();
  }, (e) => toast(`Couldn't close it: ${said(e)}`));
}

/** Conductor's row over the list. What All activity and Coming up show is in the panel beside its chat, so with a
 *  Conductor those two aren't in the sidebar as well. */
function drawConductorRow() {
  const all = conductors(), lone = !boards();
  const first = $("conductor-row"), rest = $("conductor-more");
  while (rest.children.length > Math.max(0, all.length - 1)) rest.lastElementChild!.remove();
  while (rest.children.length < all.length - 1) rest.append(el("button", "conductor-row"));
  [first, ...rest.children].forEach((node, n) => {
    const row = node as HTMLElement, k = all[n];
    row.hidden = !k;
    if (!k) return;
    const place = placeAt(k.url, k.chat), c = rowOf(k.url, k.chat), off = isOff(k.url);
    conductor.drawRow(row, {
      active: view === "chat" && (away ? away.chat === k.chat : active === k.chat && !draft), summary: off ? undefined : c,
      unread: !c?.busy && unread.has(place), draft: drafts.has(place),
      of: k.of ?? undefined, on: all.length > 1 ? nameAt(k.url) : "", off: off ? nameAt(k.url) : "",
    });
    row.onclick = (e) => { if (!ownTab(e, k.url, k.chat)) toConductor(k); };
    row.onauxclick = (e) => ownTab(e, k.url, k.chat);
  });
  $("conductor-offer").hidden = !activity.offersAnew();
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=agents], .side-row[data-action=scheduled]")) b.hidden = lone;
}

/** The chat of one of the Conductors. The one of the computer in use is there already, wherever it lives. */
function toConductor(k: Conducted) {
  if (k.of) openOn(k.url, k.chat); else openConductor();
}

let hadConductor: boolean | null = null; // what the menu and the tray were last told

/** Conductor's word on how everything stands, or that there is none here. */
function takeConductor(next: Json | null) {
  const away = conductor.homeAway(), where = () => JSON.stringify([conductor.home(), conductor.computers().map((c) => c.name)]), was = where();
  conductor.take(next);
  if (was !== where()) homeMoved(!!away && !conductor.homeAway());
  if (!boards() && view === "agents") view = "chat";  // the panel shows that now
  if (hadConductor !== conductor.on()) {
    hadConductor = conductor.on();
    invoke("set_conductor", { on: hadConductor }).catch(() => {});
  }
  conductorChanged();
}

/** Where it lives or works changed, or whether that can be reached. `back`: it can again, so its chat is fetched. */
function homeMoved(back: boolean) {
  const id = conductor.chat();
  if (back && (active === id || !transcripts.has(id))) loadHistory(id, { rejoined: true });
  else if (active === id && !transcripts.has(id)) drawTranscript(true);
  drawHeader();
  drawDock();
}

/** This computer was linked to another, or unlinked: its Conductor is another chat now. Whoever had the old one open goes on
 *  in the new, which comes with a fresh greeting when it isn't in the list yet. */
function followConductor(was: string) {
  const id = conductor.chat();
  carryUnsent(placeOf(was), placeOf(id));
  chats.delete(was); transcripts.delete(was); fetched.delete(was);
  if (active === was) active = id;
  if (chats.has(id)) { if (active === id) loadHistory(id); } else invoke("resume").catch((e) => toast(String(e)));
  drawAll();
}

/** …and everything that shows it. */
function conductorChanged() {
  drawConductorRow();
  const back = holdPlace();
  conductor.refreshCards();
  back();
  activity.changed();
  settings.conductorChanged();
  drawBadge();
}

/** A chat a row of Conductor's stands for. On another computer, the window talks to that one first. */
async function openChat(chat: string, i?: Json) {
  if (!i || !elsewhere(i)) { if (chats.has(chat)) select(chat); else toast("That chat is closed. It is in History."); return; }
  const name = i.computer || "another computer";
  const there = await computers.find(i.machine, name).catch(() => undefined);
  if (there) openOn(there.url, chat);
  else toast(i.away ? `That chat is on ${name}, and ${name} can't be reached right now.` : `That chat is on ${name}. Add ${name} in Settings to open it here.`);
}

/** An item of Conductor's is another computer's than the one this window talks to. */
const elsewhere = (i: Json): boolean => !!i.machine && !!install && i.machine !== install;

/** A request about such an item, asked of its computer. */
async function httpAt(i: Json, method: string, path: string, query?: Json, body?: Json) {
  const name = i.computer || "another computer", there = await computers.find(i.machine, name);
  if (!there) throw new Refused(409, `This is on ${name}. Add ${name} in Settings to see more of it here.`);
  try { return await computers.http(there.url, method, path, query, body); } catch (e) {
    throw e instanceof Refused ? e : new Refused(503, `${name} can't be reached right now.`);
  }
}

/** Its chat, with the panel when that was asked for. */
function openConductor(panel = false) {
  const id = conductor.chat();
  if (!chats.has(id)) return;
  if (active !== id || draft || view !== "chat") select(id);
  if (panel) activity.show();
}

// ---------------------------------------------------------------- the computers together

/** How a saved computer stands: "online", "connecting" while it hasn't been heard from, "offline" or "refused" (it doesn't take the key). */
function stateOf(url: string): string {
  if (url !== paired?.url) return others.at(url).state || "connecting";
  return link === "error" ? "offline" : link || "connecting";
}
const isOff = (url: string): boolean => ["offline", "refused"].includes(stateOf(url));
const offWords = (url: string, name: string): string => (stateOf(url) === "refused" ? `${name} needs pairing again` : `${name} is offline`);

/** What a saved computer goes by: the name given it here, else its own. */
function nameAt(url: string): string {
  if (url === paired?.url) return computerName();
  const c = computers.saved().find((k) => k.url === url);
  return c ? others.nameOf(c) : computers.hostName(url);
}

const kindIcon = (url: string): IconName => (({ laptop: "Laptop", server: "Server" }) as Record<string, IconName>)[others.at(url).kind] ?? "Monitor";

/** A chat of any computer's as its list has it. */
const rowOf = (url: string, chat: string): Json | undefined => (url === paired?.url ? chats.get(chat) : others.at(url).chats.find((c) => c.chat === chat));

/** Every open chat, on every computer, the one that moved last first. A Conductor's isn't one among the rest. */
function allChats(): { url: string; c: Json }[] {
  const url = paired?.url ?? "", conducted = new Set(conductors().map((k) => k.chat));
  const all = [...chats.values()].filter((c) => !c.conductor || !conductor.on()).map((c) => ({ url, c }));  // (turned off, it is a chat like any)
  for (const k of others.list()) { const t = others.at(k.url); for (const c of t.chats) if (!c.conductor || !t.conductor) all.push({ url: k.url, c }); }
  return all.filter(({ c }) => !conducted.has(c.chat)).sort((a, b) => (b.c.updated ?? 0) - (a.c.updated ?? 0));
}

/** One Conductor, and the computer it is reached through. `of`: what it last told that one; null for the computer in use,
 *  whose Conductor conductor.ts keeps. */
interface Conducted { url: string; chat: string; of: Json | null }

/** Every Conductor there is, in the order their computers were saved: linked ones have one between them, and so one row. */
function conductors(): Conducted[] {
  const out: Conducted[] = [];
  for (const c of others.all()) {
    const own = c.url === paired?.url, of = own ? null : others.at(c.url).conductor, chat = own ? conductor.chat() : of?.chat;
    if (!chat) continue;
    const had = out.find((k) => k.chat === chat);
    if (!had) out.push({ url: c.url, chat, of });
    else if (own || (had.of && isOff(had.url) && !isOff(c.url))) Object.assign(had, { url: c.url, of });
  }
  if (conductor.on() && !out.some((k) => !k.of)) out.unshift({ url: paired?.url ?? "", chat: conductor.chat(), of: null });
  return out;
}

/** All activity and Coming up have pages of their own: there is a computer no Conductor tells of in the panel beside its chat. */
const boards = (): boolean => !conductor.on() || others.list().some((c) => others.at(c.url).seen > 0 && !others.at(c.url).conductor);

/** Open a chat on any of them. `find`: words to bring into view there. */
function openOn(url: string, chat: string, find = "") {
  if (url === paired?.url) {
    if (!chats.has(chat)) { toast("That chat is closed. It is in History."); return; }
    findInChat = find;
    select(chat);
  } else if (isOff(url)) {
    away = { url, chat };
    active = null; draft = null; view = "chat";
    drawAll();
    void others.look(url);  // it may be back by now
  } else void switchComputer(url, { chat, find });
}

/** What is to be on screen is on a computer that gives no answer, and nothing of it is here: which, and the chat ("": none). */
function lost(): { url: string; chat: string } | null {
  if (view !== "chat") return null;
  if (away) return away;
  if (!paired || !isOff(paired.url) || draft?.workdir || (active && transcripts.has(active))) return null;
  return { url: paired.url, chat: active ?? "" };
}

/** …then this is there instead: that it is off, and what can be done. */
function drawAway() {
  const gone = lost(), box = $("away");
  $("main").classList.toggle("is-away", !!gone);
  box.hidden = !gone;
  if (!gone) { box.replaceChildren(); return; }
  const { url, chat } = gone, name = nameAt(url) || "Vision", refusedKey = stateOf(url) === "refused", seen = others.at(url).seen;
  const sig = JSON.stringify([url, chat, name, refusedKey, seen, kindIcon(url), firstUp()?.url, link]);
  if (box.dataset.sig === sig && box.childElementCount) return;
  box.dataset.sig = sig;
  const tile = el("span", "away-tile"), acts = el("div", "away-acts");
  tile.append(icon(kindIcon(url), 27));
  const what = chat ? "This chat lives" : "New chats start";
  const words = refusedKey ? `It no longer accepts the key this ${isDesktop ? "app" : "website"} has. Pair it again, and ${chat ? "this chat opens" : "its chats open"}.`
    : `${what} on ${name}, so ${chat ? "it opens" : "they can begin"} when ${name} is back.${seen ? ` Last seen ${seenAt(seen)}.` : ""}`;
  const again = el("button", "chip-btn bordered", refusedKey ? "Open its settings" : "Try again") as HTMLButtonElement;
  again.onclick = async () => {
    if (refusedKey) { settings.openFor(url); return; }
    again.disabled = true;
    again.textContent = "Trying…";
    if (url === paired?.url) { await invoke("resume").catch(() => {}); await new Promise((r) => setTimeout(r, 1500)); } else await others.look(url);
    again.disabled = false;
    again.textContent = "Try again";
    if (again.isConnected && isOff(url)) toast(`${name} still gives no answer.`);
  };
  acts.append(again);
  const up = url !== paired?.url && paired && !isOff(paired.url) ? paired.url : firstUp()?.url;
  if (up) {
    const fresh = el("button", "primary", `New chat on ${nameAt(up)}`);
    fresh.onclick = () => void (up === paired?.url ? startDraft() : switchComputer(up, { draft: true }));
    acts.append(fresh);
  }
  box.replaceChildren(tile, el("h2", "", refusedKey ? `${name} needs pairing again` : `${name} is offline`), el("p", "", words), acts);
}

/** "today at 2:10 PM", "yesterday at 9:00 AM", "Monday at 8:15 AM", "November 12". */
function seenAt(ms: number): string {
  const then = new Date(ms), clock = then.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const days = Math.round((new Date().setHours(12, 0, 0, 0) - new Date(ms).setHours(12, 0, 0, 0)) / 86400000);
  return days <= 0 ? `today at ${clock}` : days === 1 ? `yesterday at ${clock}` : days < 7 ? `${then.toLocaleDateString([], { weekday: "long" })} at ${clock}`
    : then.toLocaleDateString([], { month: "long", day: "numeric", ...(then.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
}

/** One that answers, of those the window isn't talking to. */
const firstUp = () => others.list().find((c) => others.at(c.url).state === "online");

/** Nothing is on screen yet, and the computer used last gives no answer: on with one that does. */
function moveOn() {
  if (!paired || link !== "offline" || active || away || draft?.workdir || view !== "chat" || $("app").hidden) return;
  const up = firstUp();
  if (up) void switchComputer(up.url, draft ? { draft: true } : {});
}

/** One of the others was looked at, and isn't as it was. */
function othersChanged() {
  if (away && others.at(away.url).state === "online") { openOn(away.url, away.chat); return; }  // it is back
  moveOn();
  drawSidebar();
  drawComputers();
  drawView();
  drawBadge();
  settings.computersStand();
  const on = sources().map((s) => s.url).join("\n");
  if (on === reachable) return;
  reachable = on;
  if (view === "scheduled") void schedules.load(); else if (view === "agents") void agents.loadAll();  // what runs there comes or goes with it
}
let reachable = "";  // the computers that could be asked, when the others last changed

/** What happened in the chats of one the window isn't talking to, going by two looks at it. */
function heardThere(url: string, before: Json[] | null, after: Json[]) {
  const was = new Map((before ?? []).map((c) => [c.chat, c]));
  for (const c of after) {
    if (conductor.is(c.chat)) continue;  // one between linked computers: the one in use tells of it
    const had = was.get(c.chat), kind = c.conductor ? "conductor" : undefined, title = c.conductor ? "Conductor" : c.title || "Vision";
    unread.caughtUp(placeAt(url, c.chat), !!c.busy, replyingTo(c));
    if (!before || document.hasFocus()) continue;
    if (c.waiting && !had?.waiting) void notify(title, asksWhat(c.questions), kind ?? "asks", c.chat, url);
    else if (had && replyingTo(had) && !c.busy && !c.waiting) {
      computers.http(url, "GET", "history", { chat: c.chat, limit: "2" }).catch(() => []).then((rows: Json[]) => {
        const last = [...rows].reverse().find((r) => r.role === "assistant");
        void notify(title, last?.error ? `Stopped: ${last.error}` : gist(last?.text), kind ?? "replies", c.chat, url);
      });
    }
  }
  for (const c of before ?? []) if (!after.some((k) => k.chat === c.chat)) unread.drop(placeAt(url, c.chat));
}

/** The first line of a reply, for a notification. */
const gist = (text: unknown): string =>
  (String(text ?? "").replace(/[#*`>_\[\]]/g, "").split("\n").find((l) => l.trim()) ?? "").slice(0, 160) || "Replied";
const asksWhat = (questions?: Json[]): string => `Asks: ${(questions?.[0]?.question ?? "").split("\n")[0]}`;
const said = (e: unknown): string => String(e).replace(/^Error: /, "");

const MANY = 4, OPEN_KEY = "computers-open";  // more than that fold into the first three and how many more

/** The computers, under the chats: what each is called and how it stands. A click opens its settings. */
function drawComputers() {
  const all = others.all(), box = $("computers-list"), folds = all.length > MANY, open = !folds || localStorage.getItem(OPEN_KEY) === "yes";
  const shown = open ? all : all.slice(0, 3), held = (document.activeElement as HTMLElement | null)?.closest<HTMLElement>("#computers-list .pc-row")?.dataset.url;
  box.replaceChildren(...shown.map((c) => {
    const name = nameAt(c.url) || placeName(c.url), state = stateOf(c.url), up = state === "online" && !!(c.url === paired?.url ? updateHow : others.at(c.url).update);
    const how = { connecting: "Connecting…", offline: "Offline", refused: "Key refused" }[state] ?? (up ? "Update available" : isLocal(c.url) ? "This computer" : "Online");
    const row = el("button", "pc-row");
    row.dataset.url = c.url;
    row.append(icon(kindIcon(c.url), 16), el("span", "pc-name", name), el("span", "pc-state", how), el("span", `pc-dot ${state}`));
    row.title = state === "offline" && others.at(c.url).seen ? `Last seen ${seenAt(others.at(c.url).seen)}. Click for its settings` : "Open its settings";
    row.setAttribute("aria-label", `${name}, ${how.replace("…", "")}. Open its settings`);
    row.onclick = () => settings.openFor(c.url);
    return row;
  }));
  if (folds) {
    const more = el("button", "pc-row pc-more");
    more.dataset.url = "more";
    more.append(icon(open ? "ChevronUp" : "ChevronDown", 16), el("span", "pc-name", open ? "Show fewer" : `${all.length - 3} more`));
    more.setAttribute("aria-expanded", String(open));
    more.onclick = () => { localStorage.setItem(OPEN_KEY, open ? "no" : "yes"); drawComputers(); };
    box.append(more);
  }
  if (held) ([...box.children].find((n) => (n as HTMLElement).dataset.url === held) as HTMLElement | undefined)?.focus();
}

// ---------------------------------------------------------------- History's search hits

let findInChat = "";  // a hit was opened: the words to bring into view once its transcript is drawn

/** A History search hit in an open chat: its transcript, with the newest message holding the words in view. */
function openHit(url: string, chat: string, query: string) {
  openOn(url, chat, query);
}

/** After a hit is opened: the newest message holding the words scrolls into view and flashes. */
function bringFoundIntoView() {
  if (!findInChat) return;
  const words = findInChat.split(/\s+/).filter(Boolean);
  const msgs = [...$("transcript").querySelectorAll<HTMLElement>(".msg")];
  const hit = msgs.reverse().find((m) => { const t = (m.textContent ?? "").toLowerCase(); return words.every((w) => t.includes(w)); });
  if (!hit) return;
  hit.scrollIntoView({ block: "center" });
  stuck = nearBottom($("transcript")); // or following the bottom would pull it straight back down
  hit.classList.remove("found");
  void hit.offsetWidth;
  hit.classList.add("found");
}

/** What this window calls the computer it talks to: the name given it here (Settings › Computer), else the one it
 *  gives itself, else its address. */
function computerName(): string {
  return paired?.name?.trim() || machine || computers.hostName(paired?.url ?? "");
}

function hostOf(url?: string): string {
  try { return url ? new URL(url).hostname : ""; } catch { return ""; }
}

function isLocal(url?: string): boolean {
  return isDesktop && ["127.0.0.1", "localhost", "::1", "[::1]"].includes(hostOf(url));
}

/** …"" when that is this very one. */
const connectedName = (): string => (isLocal(paired?.url) ? "" : computerName());

/** A line over the chat when Vision and this app don't match, or a newer Vision is out. */
function drawNotice() {
  const box = $("notice");
  const local = isLocal(paired?.url);
  if (!isDesktop && drawUpdating(box)) return;
  const on = computerName() || "that computer";
  let text = "";
  let urgent = false;
  if (serverProtocol === null || serverProtocol < PROTOCOL) { text = `Vision on ${on} is older than this ${isDesktop ? "app" : "website"}, so some things won't work.`; urgent = true; }
  else if (serverProtocol > PROTOCOL) { text = isDesktop ? "This app is older than Vision: get the newest app so everything works." : `This website is older than Vision on ${on}: update the Vision it comes from so everything works.`; urgent = true; }
  else if (updateHow) text = computers.several() ? `A new version of Vision is out for ${on}.` : "A new version of Vision is out.";
  box.hidden = !text || localStorage.getItem("notice-hidden") === text + updateHow;
  box.replaceChildren();
  if (box.hidden) return;
  box.classList.toggle("urgent", urgent);
  box.append(icon(urgent ? "CircleAlert" : "Sparkles", 15), el("span", "notice-text", text));
  if (serverProtocol !== null && serverProtocol > PROTOCOL) { /* the app itself: nothing to run here yet */ }
  else if (local && (updateHow ?? "vision upgrade") === "vision upgrade") {
    // only the installed Vision updates itself; a working checkout gets its git command shown instead
    const b = el("button", "chip-btn bordered", "Update");
    b.onclick = () => upgrade();
    box.append(b);
  } else if (canUpdate()) {
    const b = el("button", "chip-btn bordered", "Update");
    b.onclick = () => startUpdate();
    box.append(b);
  } else {
    const how = updateHow || "vision upgrade";
    box.append(el("code", "", how), el("span", "dim small", `on ${computerName() || "that computer"}`));
  }
  const x = el("button", "icon-btn");
  x.append(icon("X", 14));
  x.onclick = () => { localStorage.setItem("notice-hidden", text + updateHow); drawNotice(); };
  box.append(x);
}

/** `vision upgrade` here, its output in the notice; the server restarts once replies finish and the app reconnects. */
async function upgrade() {
  const box = $("notice");
  box.replaceChildren(el("span", "state running"), el("span", "notice-text", "Updating Vision…"));
  const lines: string[] = [];
  const code = await step("upgrade", (t) => { lines.push(t); box.querySelector(".notice-text")!.textContent = `Updating Vision… ${t.slice(0, 80)}`; })
    .catch((e) => { lines.push(String(e)); return -1; });
  box.replaceChildren(icon(code === 0 ? "Check" : "CircleAlert", 15), el("span", "notice-text", code === 0
    ? "Updated. Vision restarts once every reply has finished, and this window reconnects by itself."
    : `The update stopped: ${lines.filter(Boolean).slice(-1)[0] ?? "no output"}`));
  if (code === 0) updateHow = null;
}

// ---------------------------------------------------------------- updating the computer's Vision from a page

/** What there is to run on the computer for a newer Vision; null when it has the newest. */
const serverUpdate = (): string | null => updateHow ?? (serverProtocol === null || serverProtocol < PROTOCOL ? "vision upgrade" : null);

/** Whether the computer can be told to update itself: a page can't run anything there, and a working checkout is its owner's to pull. */
const canUpdate = (): boolean => !isDesktop && !!updating && !!serverUpdate();

/** How an update of it goes, whoever started it. Null when there is none to tell of. */
function updateProgress(): { state: string; text: string } | null {
  const state = updating?.state as string | undefined;
  if (state === "installing") return { state, text: `Updating Vision…${updating!.detail ? ` ${String(updating!.detail).slice(0, 80)}` : ""}` };
  if (state === "restarting") return { state, text: "Updated. Vision restarts once every reply has finished, and this page reconnects by itself." };
  if (state === "failed") return { state, text: `The update stopped: ${updating!.error || "no output"}` };
  return null;
}

async function startUpdate() {
  updateBegun = true;
  try { updateChanged(await http("POST", "/update")); } catch (e) { updateChanged({ state: "failed", error: e instanceof Refused ? e.message : String(e) }); }
}

function updateChanged(to: Json) {
  updating = to;
  if (to.state === "failed") updateBegun = false;
  drawNotice();
  settings.updateChanged();
}

/** …in the notice over the chat; else that this page is an old one. False when neither is so. */
function drawUpdating(box: HTMLElement): boolean {
  const going = updateProgress();
  if (!going && !newerPage) return false;
  const failed = going?.state === "failed";
  box.hidden = false;
  box.classList.toggle("urgent", failed);
  box.replaceChildren(going?.state === "installing" ? el("span", "state running") : icon(failed ? "CircleAlert" : going ? "Check" : "Sparkles", 15),
    el("span", "notice-text", going?.text ?? "Vision was updated. Reload to get the new version of this page."));
  if (going && !failed) return true;
  const b = el("button", "chip-btn bordered", failed ? "Try again" : "Reload");
  b.onclick = () => { if (failed) startUpdate(); else location.reload(); };
  const x = el("button", "icon-btn");
  x.append(icon("X", 14));
  x.onclick = () => { if (failed) updating = { state: "" }; else newerPage = false; drawNotice(); };
  box.append(b, x);
  return true;
}

/** The website was updated while it was out of reach. Loaded again by itself when that was asked for here, and nothing would be cut off. */
function pageIsOld() {
  if (updateBegun && !call.on() && !mic.busy() && !unsent.files.some((a) => !a.path && !a.error)) { location.reload(); return; }
  newerPage = true;
  drawNotice();
}

// ---------------------------------------------------------------- updating this app

const RELEASES = "https://github.com/vision-sAi/vision/releases/latest";
let appUpdate: Update | null = null;
let installKind = "dev";

/** Ask GitHub for a newer release of this app (on launch and every six hours). */
async function checkAppUpdate() {
  if (installKind === "dev") return;
  try { appUpdate = await check(); } catch { appUpdate = null; }
  drawAppUpdate();
}

/** A row over the computer at the bottom of the sidebar: restart into the new version, or download it. */
function drawAppUpdate() {
  const row = $("app-update");
  row.hidden = !appUpdate;
  if (!appUpdate) return;
  const updatesItself = selfUpdates(installKind);
  row.replaceChildren(icon("Sparkles", 15), el("span", "app-update-text", `Vision ${appUpdate.version} is out`),
    el("span", "app-update-act", updatesItself ? "Restart to update" : "Download"));
  row.onclick = async () => {
    if (!updatesItself) { openUrl(RELEASES); return; }
    row.replaceChildren(el("span", "state running"), el("span", "app-update-text", "Downloading…"));
    try {
      await appUpdate!.downloadAndInstall();
      await relaunch();
    } catch (e) {
      toast(`The update didn't install: ${e}`);
      openUrl(RELEASES);
      drawAppUpdate();
    }
  };
}

/** The board or a chat: the main pane shows one at a time. */
function drawView() {
  agents.checkThreadOrigin(view, active);
  const board = view === "agents";
  $("agents").hidden = !board;
  $("main").classList.toggle("is-agents", board);
  if (board) agents.draw($("agents"));
  drawAway();
  const coming = view === "scheduled";
  $("scheduled").hidden = !coming;
  $("main").classList.toggle("is-scheduled", coming);
  if (coming) schedules.draw($("scheduled"));
  activity.place();
  preview.place();
}

let asked = false; // the system was asked for permission once (Settings › Notifications can ask again)

/** A notification, unless Settings › Notifications mutes its kind or it's quiet hours. A click on it opens `chat`, on the
 *  computer at `url`. */
async function notify(title: string, body: string, kind: notifications.Kind, chat: string, url = paired?.url ?? "") {
  if (!notifications.allowed(kind)) return;
  let granted = false;
  if (!isDesktop && !(await tab.first(`${chat}\n${kind}\n${body}`, idOf(url)))) return;  // another tab is being looked at, or has told
  try {
    granted = await isPermissionGranted();
    if (!granted && !asked) { asked = true; granted = (await requestPermission()) === "granted"; }
    if (granted) sendNotification({ title, body, extra: { chat, computer: url }, ...notifications.sound() });
  } catch { /* not here: a phone's browser shows none for a page */ }
}

/** One was clicked: the window comes up (lib.rs), on the chat it was about. */
function notificationClicked(n: Json) {
  const { chat, computer } = n?.notification?.extra ?? n?.extra ?? {};
  if (chat && computers.saved().some((c) => c.url === computer)) { settings.closeSettings(); openOn(computer, chat); }
}

/** A chat's agents changed: its card, an agent's page and, when what stands on a row or the board may have (`all`), those. */
function crewChanged(chat: string, all = true) {
  agents.onCrew();
  if (chat === active) drawWorking();
  if (conductor.on()) activity.changed();
  if (view === "agents") agents.redraw();
  if (!all) return;
  drawSidebar();
  drawBadge();
}

const crewAtWork = (c: Json): number => (c.crew ?? []).filter((a: Json) => a.state === "working").length;

/** How everything stands, in a few words: by the Conductors where there are any, else by the chats' own agents. */
function standing(): string {
  const all = conductors().filter((k) => !isOff(k.url));
  if (!all.length) return agents.summary();
  const add = (what: "needs" | "working") => all.reduce((n, k) => n + (k.of ? k.of.counts?.[what] ?? 0 : conductor.counts()[what]), 0);
  return [conductor.needsText(add("needs")), add("working") && `${add("working")} working`].filter(Boolean).join(" · ");
}

function drawBadge() {
  invoke("set_tray_status", { text: conductor.homeAway() ? `${conductor.homeAway()} can't be reached` : standing() }).catch(() => {});
  const c = agents.counts();
  const badge = $("agents-badge");
  const n = c.review || c.working;
  badge.hidden = !n;
  badge.textContent = String(n);
  badge.className = "pill " + (c.review ? "ready" : "busy");
  if (view === "agents") drawHeader();
}

function drawHeader() {
  const c0 = view === "chat" && active && !draft ? chats.get(active) : undefined;
  const conducting = !!c0 && conductor.is(active);
  $("conductor-mark").hidden = !conducting;
  $("head-back").hidden = !(view === "scheduled" && !boards());
  const jobs: Json[] = conducting ? [] : c0?.scheduled ?? [];  // (Conductor's own are in the panel beside it)
  const sched = $("chat-sched");  // what this chat does by the clock; a click opens Coming up, where it is paused or cancelled
  sched.hidden = !jobs.length;
  if (jobs.length) {
    const words = jobs[0].words[0].toUpperCase() + jobs[0].words.slice(1);
    sched.replaceChildren(icon("Clock", 13), el("span", "", jobs.length > 1 ? `${words}, and ${jobs.length - 1} more` : words));
    sched.title = `${schedLine(jobs)}. Click to pause or cancel it.`;
  }
  const gone = lost(), at = gone?.url ?? paired?.url ?? "";
  $("usage-ring").hidden = view !== "chat" || !!gone;  // top right in a chat, as on the phone
  const on = $("chat-on");  // which computer the chat is on, where there are several
  on.hidden = view !== "chat" || !computers.several() || conducting || (gone ? !gone.chat : !c0);
  if (!on.hidden) {
    on.replaceChildren(icon(kindIcon(at), 13), el("span", "", nameAt(at)));
    on.classList.toggle("off", isOff(at));
    on.title = isOff(at) ? offWords(at, nameAt(at)) : `This chat runs on ${nameAt(at)}`;
  }
  usage.followChat();  // another chat may run on another brain
  $("chat-title").title = "";
  $("chat-folder").classList.remove("head-folder");
  $("chat-folder").title = "";
  if (view === "agents") {
    $("chat-title").textContent = "All activity";
    $("chat-folder").textContent = agents.summary() || "Nothing running";
    return;
  }
  if (view === "scheduled") {
    $("chat-title").textContent = "Coming up";
    $("chat-folder").textContent = schedules.summary();
    return;
  }
  const c = gone ? rowOf(gone.url, gone.chat) : active ? chats.get(active) : undefined;
  const naming = renaming?.where === "head" && renaming.chat === c?.chat ? renaming.input : null;
  if (!naming) $("chat-title").textContent = c ? c.title || "New chat" : "";
  else if (naming.parentElement !== $("chat-title")) $("chat-title").replaceChildren(naming);
  $("chat-title").title = c && !draft && !naming && !conducting && !gone ? "Double-click to rename" : "";
  // Its folder, as the new chat's chip named it: a folder icon and "Home" or the folder's name, the path on hover.
  const head = $("chat-folder");
  head.replaceChildren();
  if (conducting) {
    $("chat-title").textContent = "Conductor";
    const on: string[] = conductor.computers().map((c) => c.name);
    head.textContent = conductor.homeAway() ? conductor.homeAwayText().replace(/\.$/, "")
      : on.length > 3 ? `Everything Vision is doing on your ${on.length} computers`
      : on.length ? `Everything Vision is doing on ${conductor.listed(on)}`
      : isLocal(paired?.url) ? "Everything Vision is doing for you" : `Everything Vision is doing on ${computerName()}`;
  } else if (c?.folder) {
    head.classList.add("head-folder");
    head.title = c.folder;
    head.append(icon("Folder", 13), el("span", "", folderChip(c.folder)));
  }
}

/** A folder as the composer's chip names it: "Home" for the home folder, else its last part. */
function folderChip(path?: string): string {
  if (!path) return "Folder";
  if (path === "~" || path === "~/" || path === "~\\") return "Home";
  return path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || path;
}

function greeting(): string {
  const h = new Date().getHours();
  return h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

/** The new-chat page: Vision's face (pet it) and a greeting; the composer stays at the bottom, as in a chat. */
function drawWelcome() {
  const on = !!draft && view === "chat";
  $("welcome").hidden = !on;
  $("transcript").hidden = on;
  $("main").classList.toggle("is-welcome", on);
  if (!on) return;
  $("greeting").textContent = greeting();
  if (!$("home-face").firstChild) $("home-face").append(visionFace(84));
}

const rendered = new WeakMap<Msg, HTMLElement>(); // finished messages drawn once, reused while a reply streams
const drawnCount = new Map<string, number>(); // chat → how many messages it showed last time; any past that ease in

/** Whether the transcript is following the bottom: set by the reader's own scrolling, kept through anything that
 * changes heights later (images loading, the composer growing, the question form opening). */
let stuck = true;
const nearBottom = (b: HTMLElement) => b.scrollHeight - b.scrollTop - b.clientHeight < 80;
const follow = new ResizeObserver(() => { const b = $("transcript"); if (stuck) b.scrollTop = b.scrollHeight; });
$("transcript").addEventListener("scroll", (e) => { stuck = nearBottom(e.currentTarget as HTMLElement); }, { passive: true });

/** Keep what is being read where it is in the window while something is drawn again: what folds or grows above it would
 *  move it. Returns what puts it back. Someone at the bottom is following, and goes on doing so. */
function holdPlace(): () => void {
  const box = $("transcript"), top = box.getBoundingClientRect().top, was = [...box.children];
  const at = stuck ? -1 : was.findIndex((n) => n.getBoundingClientRect().bottom > top);
  if (at < 0) return () => {};
  // (offsetTop, as a message that has just come in is still on its way up, and sets out again when it is put back)
  const y = (was[at] as HTMLElement).offsetTop, from = box.scrollTop;
  return () => {
    // A message drawn afresh is found by the ones that weren't: the oldest may have gone from the front meanwhile.
    const now = [...box.children], kept = was.findIndex((n) => n.isConnected);
    const same = now[at + (kept < 0 ? 0 : now.indexOf(was[kept]) - kept)] as HTMLElement | undefined, to = from + (same?.offsetTop ?? y) - y;
    if (box.scrollTop !== to) box.scrollTop = to;
  };
}

function msgActions() {
  return {
    retry: retryFrom, readAloud: readAloudOn ? readAloud : undefined,
    // Runs the provider's login on the computer Vision is on (its browser opens there); a toast says how it went.
    signIn: (provider: string) => active && send({ type: "provider_login", chat: active, provider }),
    stopShell: () => active && send({ type: "shell_stop", chat: active }),
    editable: (m: Msg) => rowAt.has(m) && !conductor.is(rowAt.get(m)!.chat),  // (Conductor's is one conversation: it has no branches)
    resend: resendEdited,
    card: conductor.card, updates: conductor.updates,
  };
}

/** Draw a chat's finished bubbles while the window is idle, so opening it later only has to place them. */
function warm(chat: string) {
  // WebKit may lack requestIdleCallback: then a few milliseconds' work every other frame or so
  const idle = window.requestIdleCallback ?? ((f: (d: { timeRemaining(): number }) => void) => {
    setTimeout(() => { const end = performance.now() + 6; f({ timeRemaining: () => end - performance.now() }); }, 30);
  });
  const list = transcripts.get(chat) ?? [];
  let i = list.length;
  const step = (deadline: { timeRemaining(): number }) => {
    while (i > 0 && deadline.timeRemaining() > 2) {
      const m = list[--i];
      if (!m.streaming && !m.shellRunning && !rendered.has(m)) rendered.set(m, drawMsg(m, msgActions()));
    }
    if (i > 0 && transcripts.get(chat) === list) idle(step);
  };
  idle(step);
}

let hello: { of: string; box: HTMLElement } | null = null;
/** The first open of a Conductor, kept while it is on screen so that it doesn't flicker as the chat is drawn again. */
function helloFor(chat: string): HTMLElement {
  if (hello?.of !== chat) hello = { of: chat, box: conductor.welcome() };
  return hello.box;
}

function drawTranscript(jump: boolean) {
  agents.checkThreadOrigin(view, active);
  const box = $("transcript");
  const greeted = !!hello?.box.isConnected;
  const pinned = jump || stuck || greeted;
  const typing = box.contains(document.activeElement) ? document.activeElement as HTMLElement : null; // a message being edited
  const held = conductor.holdFocus();  // …or an answer on a card, whose reply may be drawn afresh
  const nodes: HTMLElement[] = [];  // what the transcript should hold, in order; put in place below
  const list = active ? transcripts.get(active) ?? [] : [];
  const actions = msgActions();
  const before = active ? drawnCount.get(active) : undefined;
  if (active) drawnCount.set(active, list.length);
  const turn = active && chats.get(active)?.busy ? liveStart.get(active) ?? 0 : Infinity;
  list.forEach((m, i) => {
    if (m.agents.length && !!m.agentsAside !== i >= turn) { m.agentsAside = i >= turn; rendered.delete(m); }
    const live = m.streaming || m.shellRunning;
    let node = live ? undefined : rendered.get(m);
    if (!node) {
      node = drawMsg(m, actions);
      if (!live) rendered.set(m, node);
    }
    if (before !== undefined && i >= before) {
      node.classList.add("enter");
      node.addEventListener("animationend", () => node!.classList.remove("enter"), { once: true });
    }
    nodes.push(node);
  });
  const greets = !!active && conductor.is(active) && transcripts.has(active) && !list.length;
  if (greets) nodes.push(helloFor(active!));
  else if (active && conductor.is(active) && conductor.homeAway() && !transcripts.has(active)) nodes.push(conductor.unreachable());
  // Only what changed is moved: while a reply streams this runs every frame, and taking every bubble out and
  // putting it back made the webview lay the whole chat out again each time (a long chat fell to a few fps).
  const kids = box.children;
  nodes.forEach((n, i) => { if (kids[i] !== n) box.insertBefore(n, kids[i] ?? null); });
  while (kids.length > nodes.length) kids[kids.length - 1].remove();
  if (conductor.on()) { conductor.refreshCards(); activity.place(); }
  drawQueued();
  drawWorking();
  stuck = pinned && !greets;  // a welcome taller than the window is read from its top
  if (stuck) box.scrollTop = box.scrollHeight;
  else if (greets && !greeted) box.scrollTop = 0;
  follow.disconnect();
  follow.observe(box);
  for (const n of box.children) follow.observe(n);
  if (typing?.isConnected) typing.focus({ preventScroll: true });  // its drawn bubble was put back: so is the caret
  conductor.restoreFocus(held);
  bringFoundIntoView();
  refreshFind();
}

/** Messages waiting for the running reply to finish, as the server lists them. */
function drawQueued() {
  const box = $("transcript");
  box.querySelector(".queued-wrap")?.remove();
  const queued: string[] = (active && chats.get(active)?.queued) || [];
  if (!queued.length) return;
  const wrap = el("div", "queued-wrap");
  const sent: string[] = [...((active && chats.get(active)?.sent) || [])];
  for (const text of queued) {
    const m = el("div", "msg user queued");
    m.append(el("div", "bubble", splitAttachments(text).text || text));  // (what was picked in the live preview rides along unseen)
    const i = sent.indexOf(text);
    if (i >= 0) {
      // Already in Claude's hands (it takes it at its next step): there is no taking it back.
      sent.splice(i, 1);
      if (replying(chats.get(active!))) m.append(el("div", "link small", "Sent, goes in at the next step"));
    } else {
      const undo = el("button", "link small", "Remove from queue");
      undo.onclick = () => send({ type: "unqueue", chat: active, text });
      m.append(undo);
    }
    wrap.append(m);
  }
  box.append(wrap);
  follow.observe(wrap);
}

let formShown = "";  // the form on screen, and whose

function drawQuestion() {
  const box = $("question");
  const qs = active ? questions.get(active) : undefined;
  const plan = qs?.length === 1 && qs[0].header === "Plan" ? qs[0] : null;
  // The same form again (another of the chat's frames came): what was picked and typed in it stays.
  const now = qs?.length ? JSON.stringify([active, qs, plan && streamingMsg(active!)?.tools?.length]) : "";
  if (now && now === formShown) return;
  formShown = now;
  // The form takes room from the transcript: one that was following the reply keeps following it.
  const t = $("transcript");
  const pinned = stuck;
  box.hidden = !qs?.length;
  box.replaceChildren();
  box.classList.toggle("plan-review", !!plan);
  if (plan) fillPlan(box, plan);
  else if (qs?.length) fillQuestion(box, qs);
  if (pinned) t.scrollTop = t.scrollHeight;
}

/** Plan mode's approval: the plan itself, then go ahead, keep planning, or say what to change. */
function fillPlan(box: HTMLElement, q: Question) {
  // The plan rides in the question (after a blank line) or in the reply's ExitPlanMode call.
  let plan = q.question.split("\n\n").slice(1).join("\n\n");
  if (!plan && active) {
    const m = streamingMsg(active);
    plan = [...(m?.tools ?? [])].reverse().map(planOf).find(Boolean) ?? "";
  }
  const head = el("div", "plan-head");
  head.append(icon("Lightbulb", 16), el("span", "", "Vision has a plan"), el("span", "dim small", "Nothing runs until you approve it"));
  box.append(head);
  if (plan) { const body = markdown(plan); body.classList.add("plan-body"); box.append(body); }
  const changes = el("textarea", "plan-changes") as HTMLTextAreaElement;
  changes.rows = 1;
  changes.placeholder = "Ask for changes…";
  const actions = el("div", "q-actions");
  const keep = el("button", "link", "Keep planning");
  keep.onclick = () => send({ type: "answer", chat: active, answers: { [q.question]: "No" } });
  const go = el("button", "primary", "Approve and start");
  const answer = () => {
    const typed = changes.value.trim();
    send({ type: "answer", chat: active, answers: { [q.question]: typed || "Yes" } });
  };
  go.onclick = answer;
  changes.addEventListener("input", () => { go.textContent = changes.value.trim() ? "Send changes" : "Approve and start"; grow(changes); });
  changes.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); answer(); } });
  actions.append(keep, go);
  box.append(changes, actions);
}

function fillQuestion(box: HTMLElement, qs: Question[]) {
  const picks = new Map<string, Set<string>>();
  const other = new Map<string, HTMLInputElement>();
  for (const q of qs) {
    const part = el("div", "q");
    if (q.header) part.append(el("div", "q-header", q.header));
    part.append(el("div", "q-text", q.question));
    const chosen = new Set<string>();
    picks.set(q.question, chosen);
    const opts = el("div", "q-options");
    for (const o of q.options ?? []) {
      const b = el("button", "q-option");
      b.append(el("span", "q-label", o.label));
      if (o.description) b.append(el("span", "q-desc", o.description));
      b.onclick = () => {
        if (!q.multiSelect) { chosen.clear(); opts.querySelectorAll(".q-option").forEach((x) => x.classList.remove("on")); }
        if (chosen.has(o.label)) { chosen.delete(o.label); b.classList.remove("on"); }
        else { chosen.add(o.label); b.classList.add("on"); }
      };
      opts.append(b);
    }
    part.append(opts);
    const free = el("input", "q-other") as HTMLInputElement;
    free.placeholder = "Something else…";
    other.set(q.question, free);
    part.append(free);
    box.append(part);
  }
  const actions = el("div", "q-actions");
  const skip = el("button", "link", "Skip");
  skip.onclick = () => send({ type: "answer", chat: active, answers: null });
  const submit = el("button", "primary", "Answer");
  submit.onclick = () => {
    const answers: Json = {};
    for (const q of qs) {
      // The machine's option order, then free text last, as the phone and terminal send it.
      const parts = (q.options ?? []).map((o) => o.label).filter((l) => picks.get(q.question)!.has(l));
      const typed = other.get(q.question)!.value.trim();
      if (typed) parts.push(typed);
      if (parts.length) answers[q.question] = parts.join(", ");
    }
    send({ type: "answer", chat: active, answers: Object.keys(answers).length ? answers : null });
  };
  actions.append(skip, submit);
  box.append(actions);
}

/** How full the chat's context is: a thin ring and the percentage, amber from 70%, red from 90%, as on the phone. */
function drawContext(ctx: { tokens: number; window: number } | null | undefined) {
  const el = $("context");
  el.hidden = !ctx?.window;
  if (!ctx?.window) return;
  const fraction = Math.min(1, ctx.tokens / ctx.window);
  const percent = Math.round(fraction * 100);
  el.style.setProperty("--fill", String(percent));
  el.classList.toggle("warn", fraction >= 0.7 && fraction < 0.9);
  el.classList.toggle("full", fraction >= 0.9);
  say($("context-text"), `context:${active}`, `${percent}%`);
  const k = (n: number) => n >= 1_000_000 ? `${+(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
  el.title = `Context: ${k(ctx.tokens)} of ${k(ctx.window)} tokens`;
}

/** The composer's buttons, as the chat (or draft) stands. */
function drawDock() {
  syncComposer();
  const c = active ? chats.get(active) : undefined;
  const busy = !!c?.busy;
  const working = replying(c);
  $("stop").hidden = !working;
  $("composer").classList.toggle("busy", working);
  $<HTMLTextAreaElement>("input").placeholder = draft ? "What should Vision work on?" : working ? "Queue a message" : conductor.is(active) ? (conductor.homeAway() ? `${conductor.homeAway()} can't be reached right now` : "Message Conductor") : "Message Vision";
  // A new chat's folder is a chip in the composer's bar ("Home" for ~, else the folder's own name; the full path
  // on hover); an open chat's shows in the header and the + menu.
  $("folder-text").textContent = draft ? folderChip(draft.folder) : "";
  const where = draft && computers.several() ? nameAt(paired?.url ?? "") : "";  // …and its computer, where there are several
  $("folder").classList.toggle("placed", !!where);
  $("folder-on").replaceChildren(...(where ? [icon(kindIcon(paired!.url), 15), el("b", "", where), el("span", "folder-sep", "/")] : []));
  $("folder").title = `${draft?.folder ? `Works in ${draft.folder}${where ? ` on ${where}` : ""}` : ""}${draft?.folder ? ". Click to choose" : "Choose"} ${where ? "another computer or folder" : draft?.folder ? "another folder" : "the folder this chat works in"}`;
  $("folder").hidden = !draft;
  $("model-text").replaceChildren();
  const [name, ...rest] = (draft ? draft.modelLabel || "Model" : [c?.model, c?.effort && effortTitle(c.effort)].filter(Boolean).join(" · ") || "Model").split(" · ");
  $("model-text").append(el("b", "", name));
  if (rest.length) $("model-text").append(el("span", "model-effort", " · " + rest.join(" · ")));
  $("model").hidden = !draft && !c;
  drawContext(draft || view !== "chat" ? undefined : c?.context);
  // Model and mode hold still while a reply runs: they grey out rather than refuse a click.
  $<HTMLButtonElement>("model").disabled = busy && !draft;
  $<HTMLButtonElement>("mode").disabled = busy && !draft;
  $("model").title = busy && !draft ? `Switch models once ${working ? "this reply" : "the background work"} has finished` : "Model and effort";
  // Auto is the norm and shows nothing; Plan, which changes what a send does, is a green chip by the + and the
  // composer glows green, as on the phone.
  const plan = (draft ? draft.mode : c?.mode ?? "auto") === "plan";
  $("mode").hidden = !plan || (!draft && !c);
  $("mode").setAttribute("aria-pressed", String(plan));
  $("composer").classList.toggle("plan", plan && !!(draft || c));
  $<HTMLButtonElement>("plus").disabled = !draft && !c;
  $<HTMLButtonElement>("attach").disabled = !draft && !c;
  drawSendReady();
  drawAttachments();
  drawWorking();
}

/** Whether Plan is on for what the composer sends to. */
function planOn(): boolean {
  const c = active ? chats.get(active) : undefined;
  return (draft ? draft.mode : c?.mode ?? "auto") === "plan";
}

/** The "+": attach, paste, the folder and plan mode, in a menu that blooms out of it. */
function openPlus() {
  const plus = $("plus");
  if (!$("popover").hidden && popAnchor === plus) { closePopover(); return; }
  const c = active ? chats.get(active) : undefined;
  if (!draft && !c) return;
  const box = el("div", "menu plus-menu");
  const row = (glyph: IconName, label: string, onclick: (() => void) | null, opts: { sub?: string; key?: string; trailing?: IconName; on?: boolean; cls?: string } = {}) => {
    const b = el("button", "menu-item round-item" + (opts.on ? " on" : "") + (opts.cls ? " " + opts.cls : ""));
    const ic = el("span", "round-ic");
    ic.append(icon(glyph, 17));
    const text = el("span", "menu-text");
    text.append(el("span", "", label));
    if (opts.sub) text.append(el("span", "menu-sub", opts.sub));
    b.append(ic, text);
    if (opts.key) b.append(el("span", "menu-key", opts.key));
    if (opts.trailing) b.append(icon(opts.trailing, 15));
    if (onclick) b.onclick = (ev) => { ev.stopPropagation(); onclick(); };
    else { (b as HTMLButtonElement).disabled = true; b.classList.add("fixed"); }
    box.append(b);
    return b;
  };
  const plan = planOn();
  const busy = !!c?.busy && !draft;
  const p = row("CirclePause", "Plan mode", busy ? null : () => { closePopover(); setMode(plan ? "auto" : "plan"); },
    { key: "Shift+Tab", trailing: "Check", on: plan, cls: "plan-item" });
  p.title = busy ? "Switch modes once this reply has finished" : plan ? "Back to Auto: Vision runs tools as it goes" : "Vision proposes a plan and waits for your yes";
  popover(plus, box, 300, "left");
}

/** What goes with the next message, above the text as on the phone: pictures as thumbnails, other files as a
 * card with their name and kind, each with a round ✕ on its corner. */
function drawAttachments() {
  const box = $("attachments");
  const picks = draft ? [] : preview.picked(active);
  box.hidden = !unsent.files.length && !picks.length;
  box.replaceChildren();
  // What was pointed at in the live preview: it goes with the message, and says what "this" is.
  for (const p of picks) {
    const tile = el("div", "attachment file pick" + (p.errors ? " failed" : ""));
    const ic = el("span", "file-ic");
    ic.append(icon(p.errors ? "CircleAlert" : "MousePointerClick", 17));
    const text = el("span", "file-text");
    text.append(el("span", "file-name", p.label), el("span", "file-kind", p.text || "In the live preview"));
    tile.append(ic, text);
    tile.title = p.line;
    const x = el("button", "x");
    (x as HTMLButtonElement).type = "button";
    x.title = "Remove";
    x.append(icon("X", 11));
    x.onclick = () => preview.unpick(active!, p.key);
    tile.append(x);
    box.append(tile);
  }
  for (const a of unsent.files) {
    const video = VIDEO_TYPES.test(a.name);
    const picture = !!a.preview || PICTURE.test(a.name) || (video && !!a.path);
    const tile = el("div", "attachment" + (picture ? " thumb" : " file") + (a.error ? " failed" : a.path ? "" : " uploading"));
    tile.dataset.name = a.name;
    if (a.preview) { const img = el("img") as HTMLImageElement; img.src = a.preview; img.alt = a.name; tile.append(img); }
    else if (picture && !video) tile.append(icon("Image", 22));
    else {
      const ic = el("span", "file-ic");
      ic.append(icon(a.error ? "CircleAlert" : "Paperclip", 17));
      const text = el("span", "file-text");
      text.append(el("span", "file-name", a.name), el("span", "file-kind", a.error ? "Failed" : a.path ? kindOf(a.name) : "Uploading…"));
      tile.append(ic, text);
    }
    if (picture && video) tile.append(playMark(12));
    tile.title = a.error ?? (a.path ? `${a.name}\n${a.path}` : "Uploading…");
    const x = el("button", "x");
    (x as HTMLButtonElement).type = "button";
    x.title = "Remove";
    x.append(icon("X", 11));
    x.onclick = () => { unsent.files = unsent.files.filter((b) => b.id !== a.id); drawAttachments(); };
    tile.append(x);
    box.append(tile);
  }
  drawSendReady();
}

/** A file's kind from its name, as the card's second line: "LOG", "PDF". */
function kindOf(name: string): string {
  const ext = name.includes(".") ? name.split(".").pop()!.toUpperCase() : "";
  return ext && ext.length <= 5 ? ext : "File";
}

/** Files picked up natively (dropped from a file manager, or pasted from the clipboard): the native side has
 * already uploaded them; a picture's preview comes back from the Vision computer. */
async function attachUploaded(pending: Promise<Json[]>, names: string[]) {
  const into = unsent; // the chat it was dropped in, if another is on screen by the time it's uploaded
  const shown: Attachment[] = names.map((name) => ({ id: drafts.newId(), name }));
  into.files.push(...shown);
  into.at = Date.now();
  drawAttachments();
  try {
    const done = await pending;
    into.files = into.files.filter((a) => !shown.includes(a));
    for (const f of done) {
      const a: Attachment = { id: drafts.newId(), name: f.name, path: f.path };
      loadPreview(a);
      into.files.push(a);
    }
  } catch (e) {
    for (const a of shown) a.error = String(e);
    toast(String(e));
  }
  drawAttachments();
}

/** A picture that came without its bytes (uploaded natively, or kept from an earlier run): fetched back to show.
 * A video shows its first frame. */
function loadPreview(a: Attachment) {
  if (!a.preview && a.path && VIDEO_TYPES.test(a.name)) {
    poster(a.path).then((src) => { if (src) { a.preview = src; drawAttachments(); } });
    return;
  }
  if (a.preview || !a.path || !PICTURE.test(a.name)) return;
  invoke<ArrayBuffer>("fetch_bytes", { path: "image", query: { path: a.path } })
    .then((bytes) => { a.preview = URL.createObjectURL(new Blob([bytes])); drawAttachments(); }).catch(() => {});
}

const PICTURE = /\.(png|jpe?g|gif|webp|heic|bmp|tiff?)$/i;

/** Dropped from outside the window: each path uploaded by the native side, one by one. */
function attachPaths(paths: string[]) {
  for (const path of paths) {
    const name = path.split(/[\\/]/).pop() || path;
    attachUploaded(invoke<Json>("upload_path", { path }).then((f) => [f]), [name]);
  }
}

let toastTimer = 0;
function toast(text: string) {
  if (!text) return;
  const t = $("toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => (t.hidden = true), 4000);
}

// ---------------------------------------------------------------- popovers: model, folder

/** The button the open popover hangs from, so pressing it again closes it. */
let popAnchor: HTMLElement | null = null;

function closePopover() {
  const pop = $("popover");
  if (!pop.hidden && !still()) {
    // It shrinks back into its button: a copy plays that out, so the real one is shut (and free) at once.
    const ghost = pop.cloneNode(true) as HTMLElement;
    ghost.removeAttribute("id");
    ghost.classList.remove("bloom");
    ghost.classList.add("ghost");
    ghost.style.transformOrigin = pop.style.transformOrigin;
    document.body.append(ghost);
    // A copy starts scrolled to its top: put it (and the model menu's list) where the real one was.
    ghost.scrollTop = pop.scrollTop;
    const list = pop.querySelector(".model-lists"), copy = ghost.querySelector(".model-lists");
    if (list && copy) copy.scrollTop = list.scrollTop;
    ghost.addEventListener("animationend", () => ghost.remove());
    setTimeout(() => ghost.remove(), 400);
  }
  pop.hidden = true;
  pop.classList.remove("bloom");
  popAnchor?.classList.remove("open");
  popAnchor = null;
}

/** A menu above (or below) the button that opened it, blooming out of that button. `goesOn`: more of the one that is open
 *  there, which doesn't bloom again. */
function popover(anchor: HTMLElement, content: HTMLElement, width = 320, align: "left" | "right" = "left", prefer: "above" | "below" = "above", goesOn = false) {
  const pop = $("popover"), was = goesOn && !pop.hidden && popAnchor === anchor;
  if (popAnchor !== anchor) popAnchor?.classList.remove("open");
  popAnchor = anchor;
  anchor.classList.add("open");
  pop.replaceChildren(content);
  pop.scrollTop = 0;
  pop.classList.remove("bloom");
  // From the composer's buttons it opens above the composer, not over its top edge.
  const box = anchor.closest("#composer");
  const gap = box ? anchor.getBoundingClientRect().top - box.getBoundingClientRect().top + 8 : 8;
  placeFixed(pop, anchor, { width, align, gap, prefer });
  if (was) return;
  const k = pop.getBoundingClientRect().width / pop.offsetWidth || 1;
  const a = anchor.getBoundingClientRect(), b = pop.getBoundingClientRect();
  pop.style.transformOrigin = `${(a.left + a.width / 2 - b.left) / k}px ${(a.top + a.height / 2 - b.top) / k}px`;
  void pop.offsetWidth;
  pop.classList.add("bloom");
}

/** What the model menu's login row can do: which providers' accounts can be picked here, the pick, and where more are added. */
interface ModelLogins {
  can(provider: string): boolean;
  pick(provider: string, account: string): void;
  /** The account picked hasn't the model: the menu is on `model` now, and `apply` picks it like a click would. */
  moved(model: string, effort: string, apply: () => void): void;
  manage(): void;
  /** Whose pick it is, as the picker's heading says it: "this chat", "the new chat". */
  whose: string;
  /** What an open chat does when its plan runs out (whenout.ts); absent for a new chat, or an older computer. */
  out?: { own: string; rows: Json[]; view: Json; provider: string; account: string; pick(mode: string, rows?: Json[]): void };
}

/**
 * A model and effort menu by `anchor`: `data` is what /models or /defaults answers, `levels` the efforts a
 * model offers, and `pick` gets each choice (with its label) as it is made. Above its models each provider names
 * the login or key it runs on (a tab's `account`), always; with `logins` it opens the accounts to pick from.
 */
function modelMenu(anchor: HTMLElement, data: Json, levels: (model: string) => Promise<Json>, pick: (model: string, effort: string, label: string) => void,
                   logins?: ModelLogins) {
  let model: string = data.current;
  let effort: string = data.effort;
  let lastEfforts: Json[] = data.efforts ?? [];
  const box = el("div", "menu");
  const efforts = el("div", "efforts");
  const apply = () => pick(model, effort, modelLabel({ ...data, efforts: lastEfforts }, model, effort));
  // The menu keeps one height from the moment it opens (set below, once it is on screen): changing tab, opening
  // the logins or what to do when usage runs out swaps what is inside, and a list too long for it scrolls.
  const ease = (change: () => void) => change();
  // A slider over the levels this model offers, weakest first as the server lists them: the selected
  // level's name shows above it as it moves, and letting go picks it.
  const drawEfforts = (all: Json[]) => {
    const list = all.filter((e) => e.id);
    const name = el("div", "effort-name");
    efforts.replaceChildren(name);
    if (!list.length) { name.textContent = "No effort levels for this model"; name.classList.add("dim"); return; }
    if (list.length === 1) {
      name.textContent = effortTitle(list[0].label);
      efforts.append(el("div", "dim small", "The only level for this model"));
      return;
    }
    // Drawn like Apple's slider: a rail filled to the thumb, a dot at each inner stop, and the input on top
    // with only its thumb showing, so the thumb covers the dot it sits on.
    const track = el("div", "effort-track");
    const notches = el("div", "effort-notches");
    list.forEach((_, j) => {
      if (j === 0 || j === list.length - 1) return;
      const n = el("span", "effort-notch");
      n.dataset.stop = String(j);
      n.style.setProperty("--p", String(j / (list.length - 1)));
      notches.append(n);
    });
    const range = document.createElement("input");
    range.type = "range"; range.className = "effort-slider";
    range.min = "0"; range.max = String(list.length - 1); range.step = "1";
    range.value = String(Math.max(0, list.findIndex((e) => e.id === effort)));
    track.append(el("div", "effort-rail"), notches, range);
    const show = () => {
      const i = +range.value, e = list[i];
      name.textContent = effortTitle(e.label);
      name.title = e.description ?? "";
      track.style.setProperty("--f", String(i / (list.length - 1)));
      for (const n of notches.querySelectorAll<HTMLElement>(".effort-notch")) n.classList.toggle("past", +n.dataset.stop! < i);
    };
    const commit = () => {
      const id = list[+range.value].id;
      if (id !== effort) { effort = id; apply(); }
    };
    range.oninput = show;
    range.onchange = commit;
    efforts.append(track);
    show();
  };
  // The login a provider runs on, under its tab: who it is and their plan (a key says it is one), and with
  // several to pick from, the way to them.
  const loginRow = (tab: Json): HTMLElement => {
    const a: Json = tab.account;
    const open = !!logins && Array.isArray(tab.accounts) && logins.can(tab.provider);
    const row = el("button", "menu-item login-row" + (a.kind === "key" ? " key" : "") + (open ? "" : " fixed"));
    const ic = el("span", "login-ic");
    ic.append(icon(a.kind === "key" ? "KeyRound" : "User", 14));
    const text = el("span", "menu-text");
    text.append(accountName(String(a.label ?? a.id)));
    if (a.plan) text.append(el("span", "menu-sub", a.plan));
    row.append(ic, text);
    if (open) {
      row.append(icon("ChevronRight", 14));
      row.onclick = (ev) => { ev.stopPropagation(); showLogins(tab, row); };
    }
    return row;
  };
  // What the chat does when its plan runs out, under its login: greyed out where there is no other plan to go to.
  const outRow = (): HTMLElement => {
    const o = logins!.out!;
    const can = !!o.view.can;
    const mode = whenout.modeOf(o.own, !!o.view.on);
    const row = el("button", "menu-item out-row" + (can ? "" : " fixed off"));
    const ic = el("span", "login-ic");
    ic.append(icon("Gauge", 14));
    const text = el("span", "menu-text");
    const next = can && mode === "default" ? whenout.nextPlans(o.view, o.provider, o.account)[0] : undefined;
    text.append(el("span", "", "When usage runs out"),
      next ? whenout.nextLine(next, "Use ", o.view.plans ?? [])
        : el("span", "menu-sub", !can ? whenout.NO_PLAN : mode === "custom" ? "Use another, in my own order" : whenout.WORDS[mode]));
    row.append(ic, text);
    if (can) {
      row.append(icon("ChevronRight", 14));
      row.onclick = (ev) => { ev.stopPropagation(); showOut(row); };
    }
    return row;
  };
  const showOut = (row: HTMLElement) => {
    const o = logins!.out!;
    const rest = [...box.children], scrolled = lists.scrollTop;
    const picker = el("div", "login-picker out-picker");
    const close = () => ease(() => { box.replaceChildren(...rest); row.replaceWith(outRow()); lists.scrollTop = scrolled; placeMarker(); });
    const draw = () => {
      const mode = whenout.modeOf(o.own, !!o.view.on);
      picker.replaceChildren();
      const back = el("button", "menu-item login-back");
      back.append(icon("ChevronLeft", 15), el("span", "menu-text", "When this chat runs out of usage"));
      back.onclick = (ev) => { ev.stopPropagation(); close(); };
      picker.append(back);
      for (const m of ["wait", "default", "custom"] as whenout.Mode[]) {
        const b = el("button", "menu-item login-item" + (m === mode ? " on" : ""));
        const text = el("span", "menu-text");
        text.append(el("span", "", whenout.WORDS[m]));
        const next = m === "default" ? whenout.nextPlans(o.view, o.provider, o.account)[0] : undefined;
        if (next) text.append(whenout.nextLine(next, "next: ", o.view.plans ?? []));
        b.append(text, icon("Check", 16));
        b.onclick = (ev) => {
          ev.stopPropagation();
          // Its own order starts from the one in Settings, to change from there.
          if (m === "custom" && !o.rows.length) {
            o.rows = whenout.nextPlans(o.view, o.provider, o.account)
              .map((r) => ({ provider: r.provider, account: r.account, model: r.model, effort: r.effort }));
          }
          o.own = m;
          o.pick(m, m === "custom" ? o.rows : undefined);
          if (m === "custom") ease(draw); else close();
        };
        picker.append(b);
      }
      if (mode === "custom") {
        picker.append(el("div", "menu-sep"), whenout.orderList(o.view, o.rows, (rows) => { o.rows = rows; o.pick("custom", rows); }, { provider: o.provider, account: o.account || "main" }));
      }
    };
    draw();
    box.classList.add("settled");
    ease(() => box.replaceChildren(picker));
  };
  // The accounts of one provider, in place of the menu: picking one is for this chat (or the new one) alone.
  const showLogins = (tab: Json, row: HTMLElement) => {
    const rest = [...box.children], scrolled = lists.scrollTop;
    const picker = el("div", "login-picker");
    const close = () => ease(() => { box.replaceChildren(...rest); lists.scrollTop = scrolled; placeMarker(); });
    const back = el("button", "menu-item login-back");
    back.append(icon("ChevronLeft", 15), el("span", "menu-text", `${tab.tab} login for ${logins!.whose}`));
    back.onclick = (ev) => { ev.stopPropagation(); close(); };
    picker.append(back);
    for (const a of tab.accounts as Json[]) {
      if (a.kind === "none") continue;
      const b = el("button", "menu-item login-item" + (a.kind === "key" ? " key" : "") + (a.id === tab.account.id ? " on" : ""));
      const ic = el("span", "login-ic");
      ic.append(icon(a.kind === "key" ? "KeyRound" : "User", 14));
      const text = el("span", "menu-text");
      text.append(accountName(String(a.label ?? a.id)));
      const sub = [a.plan, a.default ? "default" : ""].filter(Boolean).join(" · ");
      if (sub) text.append(el("span", "menu-sub", sub));
      b.append(ic, text, icon("Check", 16));
      b.onclick = (ev) => {
        ev.stopPropagation();
        if (a.id !== tab.account.id) {
          tab.account = a;
          logins!.pick(tab.provider, a.id);
          if (Array.isArray(a.models)) useModels(tab, a.models);
          else row.replaceWith(loginRow(tab));
        }
        close();
      };
      picker.append(b);
    }
    picker.append(el("div", "menu-sep"));
    const more = el("button", "menu-item login-item");
    const plus = el("span", "login-ic");
    plus.append(icon("Plus", 14));
    more.append(plus, el("span", "menu-text", "Add account…"));
    more.onclick = (ev) => { ev.stopPropagation(); closePopover(); logins!.manage(); };
    picker.append(more);
    // The rows rose once, as the menu opened: taken out and put back they would rise again, so that is over now.
    box.classList.add("settled");
    ease(() => box.replaceChildren(picker));
  };
  // One provider at a time: their marks down the left with a marker that slides between them, the shown provider's
  // models beside them, and the popup one height for all. Picking a provider picks no model. Only the models scroll.
  const tabs: Json[] = (data.tabs ?? []).filter((t: Json) => t.models?.length);
  const lists = el("div", "model-lists");
  const listOf: HTMLElement[] = [];
  const tabBtns: HTMLElement[] = [];
  const bar = el("div", "provider-tabs");
  const marker = el("span", "tab-marker");
  bar.append(marker);
  const title = el("div", "provider-name");
  const ownerOf = () => tabs.findIndex((t) => t.models.some((m: Json) => m.id === model));
  let shown = Math.max(0, ownerOf());
  // A provider's mark; one without a logo gets two letters, as several may start with the same one.
  const markOf = (tab: Json) => {
    const mark = whenout.marked(tab.provider ?? "", tab.tab)[0];
    if (!mark.classList.contains("logo")) mark.textContent = String(tab.tab).slice(0, 2);
    mark.removeAttribute("title");
    return mark;
  };
  // The effort is the picked model's, so it shows only beside that model; a dot marks its provider meanwhile.
  const sync = () => {
    const owner = ownerOf();
    efforts.hidden = owner >= 0 && owner !== shown;
    tabBtns.forEach((b, i) => b.classList.toggle("has", i === owner));
    title.textContent = tabs[shown]?.tab ?? "";
    box.querySelectorAll<HTMLElement>(".model-item").forEach((x) => x.classList.toggle("on", x.dataset.model === model));
  };
  const placeMarker = () => {
    const b = tabBtns[shown];
    if (!b) return;
    marker.style.top = `${b.offsetTop}px`;
    marker.style.height = `${b.offsetHeight}px`;
    b.scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  const show = (i: number) => {
    if (i === shown) return;
    const dir = i > shown ? "from-below" : "from-above";
    const list = listOf[i];
    ease(() => {
      listOf[shown].hidden = true;
      tabBtns[shown].classList.remove("on");
      shown = i;
      tabBtns[i].classList.add("on");
      list.hidden = false;
      lists.scrollTop = 0;
      sync();
    });
    list.classList.remove("from-below", "from-above");
    void list.offsetWidth;
    list.classList.add(dir);
    placeMarker();
  };
  // Another account's plan may have other models: the list becomes that one's. A model it hasn't got moves to its
  // first, as the computer does with an open chat's; the new chat's is picked here.
  const useModels = (tab: Json, models: Json[]) => {
    const had = (tab.models as Json[]).some((m) => m.id === model);
    tab.models = models;
    const moved = had && models.length > 0 && !models.some((m) => m.id === model);
    if (moved) model = models[0].id;
    fill(tab, listOf[tabs.indexOf(tab)]);
    sync();
    if (!moved) return;
    const now = model;
    levels(now).then((next) => {
      if (model !== now) return;
      lastEfforts = next.efforts ?? [];
      if (!lastEfforts.some((e) => e.id === effort)) effort = next.effort ?? lastEfforts[0]?.id ?? effort;
      ease(() => drawEfforts(lastEfforts));
    }).catch(() => { /* keep the old levels */ }).finally(() => { if (model === now) logins!.moved(model, effort, apply); });
  };
  const fill = (tab: Json, list: HTMLElement) => {
    list.replaceChildren();
    if (tab.account) list.append(loginRow(tab));
    if (logins?.out && tab.provider === logins.out.provider) list.append(outRow());
    for (const m of tab.models ?? []) list.append(modelRow(m));
  };
  const modelRow = (m: Json): HTMLElement => {
    const b = el("button", "menu-item model-item" + (m.id === model ? " on" : ""));
    b.dataset.model = m.id;
    const text = el("span", "menu-text");
    text.append(el("span", "", m.label));
    if (m.description) text.append(el("span", "menu-sub", m.description));
    b.append(text, icon("Check", 16));
    b.onclick = (ev) => { ev.stopPropagation(); choose(m); };
    return b;
  };
  const choose = async (m: Json) => {
    if (m.id === model) return;
    model = m.id;
    sync();
    try {
      const next = await levels(m.id);
      if (model !== m.id) return;  // another was picked meanwhile: its own answer counts
      lastEfforts = next.efforts ?? [];
      if (!lastEfforts.some((e) => e.id === effort)) effort = next.effort ?? lastEfforts[0]?.id ?? effort;
      ease(() => drawEfforts(lastEfforts));
    } catch { if (model !== m.id) return; /* keep the old levels */ }
    apply();
  };
  tabs.forEach((tab, i) => {
    const t = el("button", "provider-tab" + (i === shown ? " on" : ""));
    t.title = tab.tab;
    t.setAttribute("aria-label", tab.tab);
    t.append(markOf(tab));
    t.onclick = (ev) => { ev.stopPropagation(); show(i); };
    bar.append(t);
    tabBtns.push(t);
    const list = el("div", "model-list");
    list.hidden = i !== shown;
    // Left on, the slide would play again whenever the list is put back (from the logins) or copied (closing).
    list.onanimationend = (ev) => { if (ev.target === list) list.classList.remove("from-below", "from-above"); };
    fill(tab, list);
    lists.append(list);
    listOf.push(list);
  });
  const side = el("div", "model-side");
  const body = el("div", "model-body");
  if (tabs.length > 1) { body.append(bar); side.append(title); }
  side.append(lists, efforts);
  body.append(side);
  box.append(body);
  drawEfforts(lastEfforts);
  sync();
  box.classList.add("model-menu");
  const edge = anchor.id === "model" ? "right" : "left";
  const wide = tabs.length > 1 ? 400 : 360;
  popover(anchor, box, wide, edge);
  // The height of its tallest tab, and room enough for the lists that open in its place; then it is placed again,
  // at the size it keeps.
  let tall = 380;
  listOf.forEach((_, i) => {
    listOf.forEach((l, j) => { l.hidden = j !== i; });
    tall = Math.max(tall, box.offsetHeight);
  });
  listOf.forEach((l, j) => { l.hidden = j !== shown; });
  box.style.height = `${tall}px`;
  popover(anchor, box, wide, edge);
  placeMarker();
  void marker.offsetWidth;
  marker.classList.add("ready");
}

/** The composer's model button: the open chat's model, or the draft's. */
async function openModels() {
  if (!$("popover").hidden && popAnchor === $("model")) { closePopover(); return; }
  const forDraft = !!draft;
  if (!forDraft && !active) return;
  if (!forDraft && chats.get(active!)?.busy) return;
  let data: Json;
  try {
    data = forDraft ? await http("GET", "models", { model: draft!.model ?? "", effort: draft!.effort ?? "" })
      : await http("GET", "models", { chat: active! });
  } catch (e) { toast(String(e)); return; }
  // What happens when its plan runs out (an older computer has no such thing: the row then isn't there).
  const order: Json | null = forDraft ? null : await http("GET", "usage_order").catch(() => null);
  const chat = active;
  // A draft's own picks stand in for the defaults the computer answered with.
  if (forDraft) for (const tab of data.tabs ?? []) {
    const mine = (tab.accounts ?? []).find((a: Json) => a.id === draft!.accounts?.[tab.provider]);
    if (mine) { tab.account = mine; tab.models = mine.models ?? tab.models; }
  }
  const own = modelProvider(data, data.current);  // settled now: a pick of account can take the model off its list
  modelMenu($("model"), data, (model) => http("GET", "models", forDraft ? { model } : { chat: chat!, model }), (model, effort, label) => {
    if (forDraft) {
      if (!draft) return;
      draft.model = model; draft.effort = effort; draft.modelLabel = label; draft.provider = modelProvider(data, model);
      drawDock();
      usage.followChat();  // the ring is the picked model's
    } else if (model !== data.current || effort !== data.effort) {
      send({ type: "model", chat, model, effort });
      data.current = model; data.effort = effort;
    }
  }, {
    // A chat picks among its own provider's accounts (another provider's come with a switch to it); a new chat among any.
    can: (provider) => forDraft || provider === own,
    pick: (provider, account) => {
      if (!forDraft) { send({ type: "account", chat, account }); return; }
      if (!draft) return;
      (draft.accounts ??= {})[provider] = account;
      draft.provider ??= own;
      usage.followChat();  // …and the picked account's
    },
    // An open chat's model is moved by the computer, with the account; sending it again would switch it twice.
    moved: (model, effort, apply) => {
      if (forDraft) apply();
      else { data.current = model; data.effort = effort; }
    },
    manage: () => settings.open("accounts"),
    whose: forDraft ? "the new chat" : "this chat",
    out: forDraft || !order || !chats.get(chat!)?.when_out ? undefined : {
      own: chats.get(chat!)!.when_out.mode ?? "", rows: chats.get(chat!)!.when_out.rows ?? [], view: order, provider: own ?? "",
      account: chats.get(chat!)!.account?.id ?? "",
      pick: (mode, rows) => send({ type: "when_out", chat, mode, ...(rows ? { rows } : {}) }),
    },
  });
}

/** Where a new chat is to run: on which computer, and in which folder there. */
async function openPlace() {
  if (!draft) return;
  const anchor = $("folder"), url = paired?.url ?? "", box = el("div", "menu place-menu"), all = others.all();
  const use = (path: string, label: string) => {
    closePopover();
    if (draft && url === paired?.url) { draft.workdir = path; draft.folder = label; }
    drawDock();
    drawWelcome();
    focusInput();
  };
  const browse = (path: string) => folderMenu(anchor, draft?.workdir ?? "", use, http, path);
  if (all.length < 2) { await browse(""); return; }
  box.append(el("div", "menu-label", "Run it on"));
  const on = el("div", "run-on");
  on.setAttribute("role", "group");
  on.setAttribute("aria-label", "Run it on");
  for (const c of all) {
    const off = isOff(c.url), b = el("button", "run-chip" + (c.url === url ? " on" : "")) as HTMLButtonElement;
    b.dataset.url = c.url;
    b.append(icon(kindIcon(c.url), 15), el("span", "", nameAt(c.url) + (off ? ", offline" : "")));
    b.setAttribute("aria-pressed", String(c.url === url));
    b.disabled = off;
    b.title = off ? offWords(c.url, nameAt(c.url)) : "";
    // The menu stays: the folders of the one picked come up in it.
    b.onclick = async (e) => { e.stopPropagation(); if (c.url !== url && (await switchComputer(c.url, { draft: true })) && draft) await openPlace(); };
    on.append(b);
  }
  box.append(on);
  const list = el("div", "place-folders");
  box.append(el("div", "menu-label", `Recent folders on ${nameAt(url)}`), list, el("div", "menu-sep"));
  const item = (glyph: IconName, label: string, sub: string, onclick: () => void, chosen = false) => {
    const b = el("button", "menu-item" + (chosen ? " on" : ""));
    b.append(icon(glyph, 16), el("span", "menu-text", label));
    if (sub) b.append(el("span", "menu-sub", sub));
    if (chosen) b.append(icon("Check", 15));
    b.onclick = (e) => { e.stopPropagation(); onclick(); };
    return b;
  };
  box.append(item("FolderSearch", "Choose another folder…", "", () => void browse(draft?.workdir ?? "")));
  for (let i = 0; i < 3; i++) list.append(el("div", "menu-item place-wait"));
  popover(anchor, box, 380, "left", "above", true);
  let data: Json;
  try { data = await http("GET", "folders"); } catch (e) { list.replaceChildren(el("p", "dim small place-none", `Its folders couldn't be read: ${said(e)}`)); return; }
  if (!box.isConnected || url !== paired?.url) return;
  const recent: Json[] = (data.recent ?? []).filter((f: Json) => f.path !== data.home).slice(0, 5), home = data.home ?? (data.label === "~" ? data.path : "");
  list.replaceChildren(...recent.map((f) => item("Folder", folderChip(f.label), parentOf(f.label), () => use(f.path, f.label), f.path === draft?.workdir)),
    ...(home ? [item("House", "Home", "~", () => use(home, "~"), home === draft?.workdir)] : []));
  if (!list.childElementCount) list.append(el("p", "dim small place-none", "None yet."));
  popover(anchor, box, 380, "left", "above", true);  // it grew: in its place again
}

/** The folder one is in, as it is shown beside it: "~/code" for "~/code/vision". */
const parentOf = (path: string): string => path.replace(/[\\/]+$/, "").replace(/[\\/][^\\/]*$/, "");

/** A folder menu by `anchor`: recent folders, then this one's subfolders; `pick` gets the one chosen. */
async function folderMenu(anchor: HTMLElement, current: string, pick: (path: string, label: string) => void, ask = http, path = "") {
  let data: Json;
  try { data = await ask("GET", "folders", path ? { path } : undefined); } catch (e) { toast(String(e)); return; }
  const box = el("div", "menu");
  const use = (p: string, label: string) => {
    closePopover();
    pick(p, label);
  };
  const item = (glyph: "Folder" | "Check", label: string, onclick: () => void, extra = "", trailing?: "ChevronRight" | "Check") => {
    const b = el("button", "menu-item" + extra);
    b.append(icon(glyph, 15), el("span", "menu-text", label));
    if (trailing) b.append(icon(trailing, 14));
    b.onclick = (ev) => { ev.stopPropagation(); onclick(); };
    box.append(b);
  };
  if (!path && data.recent?.length) {
    box.append(el("div", "menu-label", "Recent"));
    for (const r of data.recent.slice(0, 6)) item("Folder", r.label, () => use(r.path, r.label), r.path === current ? " on" : "", "Check");
  }
  box.append(el("div", "menu-label", data.label || data.path));
  item("Check", "Use this folder", () => use(data.path, data.label || data.path), " strong");
  if (data.parent) item("Folder", "..", () => folderMenu(anchor, current, pick, ask, data.parent));
  for (const f of (data.folders ?? []).slice(0, 200)) item("Folder", f.name, () => folderMenu(anchor, current, pick, ask, f.path), "", "ChevronRight");
  popover(anchor, box, 320);
}

// ---------------------------------------------------------------- replies: retry, read aloud

/** Send again the message a reply answered. */
function retryFrom(m: Msg) {
  const list = active ? transcripts.get(active) ?? [] : [];
  const i = list.indexOf(m);
  const asked = list.slice(0, i < 0 ? list.length : i).reverse().find((x) => x.role === "user");
  if (asked) sendText(asked.text, []);
}

/** Say `text` in Vision's voice, here. Resolves when it has been said. */
async function playLine(text: string) {
  const wav = await invoke<ArrayBuffer>("speak", { text });
  const url = URL.createObjectURL(new Blob([wav], { type: "audio/wav" }));
  try {
    const audio = new Audio(url);
    await devices.route(audio);
    await new Promise<void>((done, fail) => {
      audio.onended = () => done();
      audio.onerror = () => fail(new Error(`This ${isDesktop ? "computer" : "browser"} couldn't play it.`));
      audio.play().catch(fail);
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}

let speaking: { stop: () => void } | null = null;

async function readAloud(m: Msg) {
  if (speaking) { speaking.stop(); speaking = null; return; }
  let stopped = false;
  let audio: HTMLAudioElement | null = null;
  speaking = { stop: () => { stopped = true; audio?.pause(); } };
  try {
    const { pieces } = await http("POST", "speak/pieces", undefined, { text: m.text });
    for (const piece of pieces as string[]) {
      if (stopped) break;
      const wav = await invoke<ArrayBuffer>("speak", { text: piece });
      if (stopped) break;
      audio = new Audio(URL.createObjectURL(new Blob([wav], { type: "audio/wav" })));
      await devices.route(audio);
      await new Promise<void>((done) => { audio!.onended = () => done(); audio!.onerror = () => done(); audio!.play().catch(() => done()); });
    }
  } catch (e) {
    toast(String(e));
  }
  speaking = null;
}

// ---------------------------------------------------------------- pictures

const pictures = new Map<string, Promise<string>>(); // the computer and the path there → blob URL

setPictureLoader((path) => {
  const key = `${paired?.url}\n${path}`;
  if (!pictures.has(key)) {
    pictures.set(key, invoke<ArrayBuffer>("fetch_bytes", { path: "image", query: { path } })
      .then((bytes) => URL.createObjectURL(new Blob([bytes])))
      .catch(() => { pictures.delete(key); return ""; }));
  }
  return pictures.get(key)!;
});

const fileName = (path: string) => path.split(/[\\/]/).pop() ?? path;

/** A sent video's first frame, which the server cut when it was uploaded. */
function poster(path: string): Promise<string> {
  const key = `${paired?.url}\nposter:${path}`;
  if (!pictures.has(key)) {
    pictures.set(key, invoke<ArrayBuffer>("fetch_bytes", { path: `uploads/${encodeURIComponent(fileName(path))}` })
      .then((bytes) => URL.createObjectURL(new Blob([bytes])))
      .catch(() => { pictures.delete(key); return ""; }));
  }
  return pictures.get(key)!;
}

let playing = ""; // the open video's blob URL: let go when the viewer closes, as a clip can be 100 MB
let viewing = 0; // which opening of the viewer this is, for a video that arrives after it was closed
let shutting: HTMLElement | null = null; // the thumbnail a closing picture is on its way back to

function closeViewer(now = false) {
  const view = $("viewer");
  const from = grownFrom;
  grownFrom = null;
  // Back into its thumbnail first; a second click or Esc on the way, or another picture, closes it there and then.
  const going = from && !now ? zoomViewer(from, false) : null;
  if (from && (!going || now)) from.style.visibility = "";
  if (going) {
    const mine = ++viewing;
    shutting = from;
    going.onfinish = () => { if (mine === viewing) closeViewer(true); };
    return;
  }
  if (shutting) shutting.style.visibility = "";
  shutting = null;
  viewing++;
  view.hidden = true;
  view.getAnimations().forEach((a) => a.cancel());
  view.querySelector("video")?.pause();
  view.replaceChildren();
  if (playing) URL.revokeObjectURL(playing);
  playing = "";
}

setVideoPlayer(poster, async (path) => {
  closeViewer(true);
  const view = $("viewer");
  const mine = viewing;
  const failed = (words: string) => { if (mine === viewing) view.replaceChildren(el("div", "viewer-caption", words)); };
  view.append(el("div", "viewer-caption", "Loading video…"));
  view.hidden = false;
  const open = async (converted: boolean) => {
    let bytes: ArrayBuffer;
    try {
      bytes = await invoke<ArrayBuffer>("fetch_bytes", { path: `videos/${encodeURIComponent(fileName(path))}`, query: converted ? { h264: "1" } : {} });
    } catch (e) {
      failed(converted ? `Couldn't convert this video: ${e}` : `Couldn't load this video: ${e}`);
      return;
    }
    if (mine !== viewing) return;
    if (playing) URL.revokeObjectURL(playing);
    // Called MP4 whatever its name: Chromium turns down "video/quicktime" unread, though it plays what is inside.
    playing = URL.createObjectURL(new Blob([bytes], { type: "video/mp4" }));
    const video = el("video") as HTMLVideoElement;
    video.controls = true;
    video.autoplay = true;
    video.onclick = (e) => e.stopPropagation(); // its own controls, not the click that closes the viewer
    // A phone camera's HEVC, on a computer without that codec: the Vision computer makes a copy that plays.
    const unplayable = () => {
      video.onerror = video.onloadedmetadata = null;
      if (mine !== viewing) return;
      if (converted) return failed(`This ${isDesktop ? "computer" : "browser"} can't play this video's format.`);
      video.pause();
      view.replaceChildren(el("div", "viewer-caption", "Converting video…"));
      open(true);
    };
    video.onerror = unplayable;
    video.onloadedmetadata = () => { if (!video.videoWidth) unplayable(); }; // only its sound would play
    video.src = playing;
    view.replaceChildren(video);
    video.focus();
  };
  open(false);
});

let grownFrom: HTMLElement | null = null; // the thumbnail the open picture came out of, out of sight while it's open

setPictureViewer((src, caption, from) => {
  closeViewer(true);
  const view = $("viewer");
  const img = el("img") as HTMLImageElement;
  img.src = src;
  view.append(img);
  if (caption) view.append(el("div", "viewer-caption", caption));
  view.hidden = false;
  const mine = viewing;
  // Its size on screen isn't known until it is decoded: the same file is already drawn in the chat, so that is at once.
  if (from && !still()) img.decode().then(() => { if (mine === viewing) { grownFrom = from; zoomViewer(from, true); } }).catch(() => {});
});

/** The open picture grows out of its thumbnail, or goes back into it, cropped as the thumbnail is on the way. */
function zoomViewer(from: HTMLElement, opening: boolean): Animation | null {
  const view = $("viewer"), img = view.querySelector("img");
  const small = from.getBoundingClientRect(), big = img?.getBoundingClientRect();
  if (!img || !big?.width || !small.width || !from.isConnected) return null;
  const k = big.width / img.offsetWidth || 1;  // ⌘+ zooms the page
  const scale = Math.max(small.width / big.width, small.height / big.height);
  const crop = [(big.height - small.height / scale) / 2 / k, (big.width - small.width / scale) / 2 / k];
  const x = (small.left + small.width / 2 - big.left - big.width / 2) / k, y = (small.top + small.height / 2 - big.top - big.height / 2) / k;
  const away = { transform: `translate(${x}px, ${y}px) scale(${scale})`, clipPath: `inset(${crop[0]}px ${crop[1]}px round ${10 / scale}px)` };
  const here = { transform: "none", clipPath: "inset(0px 0px round 8px)" };
  from.style.visibility = "hidden";
  const how: KeyframeAnimationOptions = { duration: opening ? 340 : 260, easing: "cubic-bezier(0.32, 0.72, 0, 1)", fill: opening ? "backwards" : "both" };
  const clear = { backgroundColor: "rgba(0, 0, 0, 0)" }, dark = { backgroundColor: "rgba(0, 0, 0, 0.82)" };
  view.animate(opening ? [clear, dark] : [dark, clear], how);
  view.querySelector(".viewer-caption")?.animate(opening ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 1 }, { opacity: 0 }], how);
  return img.animate(opening ? [away, here] : [here, away], how);
}

// ---------------------------------------------------------------- attachments

async function attach(files: FileList | File[]) {
  const into = unsent;
  for (const file of Array.from(files)) {
    const a: Attachment = { id: drafts.newId(), name: file.name || "pasted image.png" };
    if (file.type.startsWith("image/")) a.preview = URL.createObjectURL(file);
    into.files.push(a);
    into.at = Date.now();
    drawAttachments();
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      a.path = await invoke<string>("upload", bytes, { headers: { "x-name": encodeURIComponent(a.name) } });
      loadPreview(a);
    } catch (e) {
      a.error = String(e);
      toast(`${a.name}: ${e}`);
    }
    drawAttachments();
  }
}

// ---------------------------------------------------------------- connecting

/** The connect form: the whole window when there is nothing to show yet, else a sheet over the app. */
function showPairing(error = "") {
  const sheet = paired !== null && !$("app").hidden;
  $("pair").classList.toggle("sheet", sheet);
  $("pair-close").hidden = !sheet && (!isDesktop || !!paired);  // (with none paired yet, the app goes back to its first page)
  $("pair").hidden = false;
  $("pair-error").hidden = !error;
  $("pair-error").textContent = error;
  invoke<Json | null>("local_vision").then((local) => {
    const b = $("pair-local");
    b.hidden = !local;
    $("pair-local-url").textContent = local ? local.url : "";
    b.onclick = () => local && connect(local.url, local.token, "");
  });
}

function hidePairing() {
  $("pair").hidden = true;
  if (!paired) { if (isDesktop) firstRun(); else showPairing(); }
}

async function connect(url: string, token: string, name: string) {
  try {
    await pairWith(url, token, name);
  } catch (e) {
    showPairing(String(e));
  }
}

/** Pair with a computer; a pasted `vision pair` code in `url` brings its own key and name. The first one, or the one in use
 *  paired again, is what the window talks to from then on. Any other joins the list, and what is open stays. Throws. */
async function pairWith(url: string, token: string, name = "") {
  const pasted = url.trim().startsWith("{") ? safeJson(url) : null;
  let local = "";
  if (pasted) { url = pasted.url ?? ""; token = pasted.token ?? ""; name = pasted.name ?? ""; local = pasted.local ?? ""; }
  const had = computers.saved().map((c) => c.url), heard: [Json, (ev: Json) => void][] = landing = [];
  const replay = () => { landing = null; for (const [ev, take] of heard) hear(ev, take); };
  let at: string;
  try {
    at = await invoke<string>("pair", { url, token, name, stay: !!paired, ...(isDesktop ? {} : { local }) });
    await computers.read();
  } catch (e) { replay(); throw e; }
  if (paired && at !== paired.url) {
    replay();
    const state = await others.look(at);
    if (state === "refused") {
      if (!had.includes(at)) {  // a new one with a wrong key isn't kept
        await invoke("forget", { url: at });
        await computers.read();
        others.forget(at);
      }
      drawAll();
      throw new Refused(401, "It didn't accept that key. Check it, or copy the pairing code again.");
    }
    if (state === "offline") toast(`${nameAt(at)} is saved, but gives no answer right now.`);
    $("pair").hidden = true;
    if (state === "online" && isOff(paired.url)) { await switchComputer(at); return; }  // the one in use is off: on with this one
    drawAll();
    settings.computersChanged();
    return;
  }
  leave();
  await settleIn();
  replay();  // it may have said hello before its address was known here
}

/** What a switch leads to: a chat to have on screen (`find`: with these words in view), a new one, or whatever that computer
 *  would show first. */
interface Show { chat?: string; find?: string; draft?: boolean }
let trip = 0;                                                     // which switch is the latest
const begun = new Map<string, [typeof lastDefaults, typeof startAccounts]>();  // address → how a new chat starts there, as last heard

/** Talk to another saved computer: a chat of its is opened, or a new one is to run there. The list stays as it is. */
async function switchComputer(url: string, show: Show = {}): Promise<boolean> {
  const to = computers.saved().find((c) => c.url === url), from = paired, mine = ++trip;
  if (!to) { toast("That computer isn't saved here."); return false; }
  // A new chat's first message is on its way into the chat that opens for it: that is seen through first.
  for (let tries = 30; wantNew && tries && link === "online"; tries--) await new Promise((done) => setTimeout(done, 50));
  if (mine !== trip) return false;
  leave();
  const going = invoke("switch_computer", { url });  // before anything is asked here: from now on that is for the new one
  arrive({ url, name: to.name }, show);
  try {
    await going;
    if (!isDesktop) await invoke("resume");
    return true;
  } catch (e) {
    toast(`Couldn't open ${nameAt(url)}: ${said(e)}`);
    if (mine === trip && from) { leave(); arrive(from, {}); await invoke("resume").catch(() => {}); }
    return false;
  }
}

/** The window goes on to another computer. What is known of this one stays: its chats in the list, and what was open of them. */
function leave() {
  if (!paired) return;
  call.end();
  mic.leave();
  if (renaming) endRename(true);
  for (const chat of chats.keys()) {
    const m = streamingMsg(chat), list = transcripts.get(chat);
    if (!m || !list) continue;
    settle(m);  // (nothing more of this reply is heard here: back on it, the server says how far it got)
    transcripts.set(chat, list.slice(0, liveStart.get(chat) ?? list.indexOf(m)));
    liveStart.delete(chat);
  }
  const state = stateOf(paired.url);
  others.keep(paired.url, { ...standsNow(), state: state === "connecting" ? "" : state as others.State });
  begun.set(paired.url, [lastDefaults, startAccounts]);
  if (pendingSend) {  // its chat never opened: the words are back in the box
    const u = drafts.at(placeOf(null));
    u.text = [pendingSend.text, u.text].filter((t) => t.trim()).join("\n\n");
    drafts.save();
  }
  wantNew = resuming = false;
  branching = pendingSend = null;
  opening = findInChat = "";
  onArrival.length = 0;
}

/** How the computer in use stands, as the list goes by it once the window talks to another. */
function standsNow(): Partial<others.There> | null {
  if (!paired || !install) return null;
  const k = conductor.on() ? { chat: conductor.chat(), counts: conductor.counts(), home: conductor.home(), computers: conductor.computers() } : null;
  return { chats: [...chats.values()], conductor: k, update: updateHow, ...(link === "online" ? { seen: Date.now() } : {}) };
}

/** …and arrives at this one: what it showed last is there at once, and its hello says the rest. */
function arrive(to: { url: string; name: string }, show: Show) {
  const there = others.at(to.url), was = paired?.url, kept = conductor.chat();
  const same = !!kept && there.conductor?.chat === kept;  // linked: one Conductor between them, whichever the window talks to
  clearOut(!same);
  paired = to;
  link = "connecting";
  computers.nowAt(to.url);
  machine = there.name;
  install = computers.saved().find((c) => c.url === to.url)?.machine ?? "";
  updateHow = there.update;
  [lastDefaults, startAccounts] = begun.get(to.url) ?? [{ modelLabel: "" }, {}];
  for (const c of there.chats) chats.set(c.chat, c);
  if (same && was) { carryUnsent(placeAt(was, kept), placeAt(to.url, kept)); unread.move(placeAt(was, kept), placeAt(to.url, kept)); }
  else takeConductor(there.conductor);
  agents.setOffline(false); conductor.setOffline(false); activity.setOffline(false);
  view = "chat";
  if (show.chat) {
    active = opening = show.chat;
    findInChat = show.find ?? "";
    if (!chats.has(show.chat)) chats.set(show.chat, { chat: show.chat, title: "" });  // not in its list yet: its hello says whether it is there
    unread.read(placeOf(active), !!chats.get(active)?.busy);
  }
  if (show.draft) void startDraft();
  else {
    drawAll();
    if (show.chat) void loadHistory(show.chat);
    if (!settings.isOpen()) focusInput();
  }
  drawNotice();
  settings.computersChanged();
}

/** What one computer showed goes, before another's comes in. Its transcripts stay: a chat opened again shows at once, and is
 *  fetched anew. */
function clearOut(conductorToo = true) {
  usage.forget();
  if (conductorToo) { activity.forget(); conductor.forget(); hello = null; }
  preview.reset();
  chats.clear(); questions.clear(); active = null; draft = null; away = null; machine = ""; install = ""; lastDefaults = { modelLabel: "" }; startAccounts = {};
  if (unsentAt !== EARLY) { // what's typed before the next one's chats are here is for that one: the last one keeps its own
    mic.leave();
    unsentAt = EARLY;
    unsent = drafts.at(EARLY);
    $<HTMLTextAreaElement>("input").value = unsent.text;
    grow($<HTMLTextAreaElement>("input"));
    drawAttachments();
  }
}

/** Forget a saved computer (the current one when no `url`). Losing the current one moves to the next that answers, else asks
 *  for one. */
async function forgetComputer(url?: string) {
  const wasCurrent = !url || url === paired?.url;
  const gone = url ?? paired?.url;
  const its = wasCurrent ? [...chats.keys()] : others.at(gone ?? "").chats.map((c) => c.chat);
  await invoke("forget", { url: url ?? null });
  await computers.read().catch(() => {});
  for (const chat of its) { transcripts.delete(chat); fetched.delete(chat); }
  if (gone) { drafts.dropComputer(gone); unread.dropComputer(gone); begun.delete(gone); others.forget(gone); }
  if (away?.url === gone) away = null;
  if (!wasCurrent) {
    if (!active && !draft && !away) startDraft();
    drawAll();
    settings.computersChanged();
    return;
  }
  await goOn();
}

/** The computer in use isn't one of the saved ones any more: on with another of them, or a new one is asked for. `why`: it
 *  was removed from elsewhere, which is said, and nobody's chat takes the place of the one that was open. */
async function goOn(why = "") {
  const gone = nameAt(paired?.url ?? "");
  call.end();
  mic.leave();
  unsentAt = ""; // what the composer holds went with it
  paired = null;
  const next = firstUp() ?? computers.saved()[0];
  if (next) {
    await switchComputer(next.url, why ? { draft: true } : {});
    if (why) toast(`${gone} was removed in another tab.`);
    return;
  }
  clearOut();
  settings.closeSettings();  // nothing left to set
  $("app").hidden = true;
  showPairing(why);
}

/** The computer just paired with, or the one last used when the app starts: the window is over on it. */
async function settleIn() {
  await computers.read().catch(() => {});
  const to = await invoke<{ url: string; name: string } | null>("saved");
  if (!to) return;
  arrive(to, {});
  $("pair").hidden = true;
  $("app").hidden = false;
  if (!isDesktop) await invoke("resume");
}

/** Where a computer is, in words: "This computer" for one on this machine, else its host name. */
function placeName(url: string): string {
  return isLocal(url) ? "This computer" : hostOf(url) || url;
}

/** On launch: the computer this window was last connected to, else a Vision running right here. */
async function start() {
  others.start({ current: () => paired?.url ?? "", own: standsNow, looked: heardThere, changed: othersChanged, reminded: (url, text) => toast(`${nameAt(url)}: ${text}`) });
  paired = await invoke<{ url: string; name: string } | null>("saved");
  if (paired) {
    await computers.read().catch(() => {});
    arrive(paired, {});
    if (!isDesktop) tabAsks();
    if (await invoke<boolean>("resume")) { $("app").hidden = false; others.tick(); return; }
    paired = null;
  }
  const local = await invoke<Json | null>("local_vision");
  if (local) { await connect(local.url, local.token, ""); return; }
  if (isDesktop) firstRun(); else showPairing();
}

/** The chat this tab's address names is one the list knows from the last time: it is on its way at once, or its page says
 *  that its computer is off. */
function tabAsks() {
  const chat = tab.asks();
  if (!chat.startsWith("chat/") || !chats.has(chat.slice(5))) return;
  goTo(tab.takeAsked(), false);
  drawAll();
}

/** The key was refused. A Vision on this computer may have a new one: take it once, quietly. */
async function refused(detail: string) {
  const local = await invoke<Json | null>("local_vision");
  if (local && isLocal(paired?.url) && !repairedLocal) {
    repairedLocal = true;
    await connect(local.url, local.token, "");
    return;
  }
  const saved = await computers.read().catch(() => computers.saved());
  if (!isDesktop && paired && !saved.some((c) => c.url === paired!.url)) { await goOn(detail); return; }  // removed from another browser
  if (saved.length < 2) showPairing(detail);  // with others to go on with, what is on screen says so
}

function safeJson(text: string): Json | null {
  try { return JSON.parse(text); } catch { return null; }
}

function setConnection(state: string) {
  if (state === "connecting" && link === "offline") return;  // it tries again every few seconds: still offline until it gets through
  const was = link;
  link = state;
  if (state === "online") repairedLocal = false;
  if (state !== "online" && was === "online") others.keep(paired!.url, { seen: Date.now() });
  agents.setOffline(state !== "online");
  conductor.setOffline(state !== "online");
  activity.setOffline(state !== "online");
  if (was === state) return;
  settings.computersStand();
  moveOn();
  drawSidebar();
  drawComputers();
  drawHeader();
  drawView();
}

// ---------------------------------------------------------------- appearance and commands

/** Follow the system's light/dark choice and accent colour (see `appearance` in lib.rs), unless Settings
 *  pins light or dark. */
function applyAppearance(a: Json = system) {
  system = a;
  const root = document.documentElement;
  root.dataset.os = a.os ?? "";
  const pinned = localStorage.getItem("appearance");
  const scheme = pinned === "light" || pinned === "dark" ? pinned : a.scheme;
  if (scheme) root.dataset.theme = scheme; else delete root.dataset.theme;
  const dark = scheme ? scheme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  invoke("title_bar", { pinned: pinned === "light" || pinned === "dark" ? pinned : null, dark }).catch(() => {});
  // Violet is Vision's own colour: the system accent (a.accent) is not taken over it.
}

function toggleSidebar() {
  if (isNarrow()) { document.documentElement.classList.toggle("drawer"); return; }
  const collapsed = document.documentElement.classList.toggle("collapsed");
  localStorage.setItem("sidebar", collapsed ? "hidden" : "shown");
}

/** What shows something where the chats are, which Settings covers. */
const AMONG_CHATS = ["new_chat", "find", "toggle_sidebar", "model", "open_terminal", "conductor", "agents", "activity", "scheduled"];

/** What a menu item or toolbar button does, by its id. */
function act(action: string) {
  if (AMONG_CHATS.includes(action)) settings.closeSettings();
  switch (action) {
    case "new_chat": startDraft(); break;
    case "connect": if (paired && !$("app").hidden) settings.addComputer(); else showPairing(); break;
    case "find": openFind(); break;
    case "search": history.open(); break;
    case "history": history.open(); break;
    case "toggle_sidebar": toggleSidebar(); break;
    case "model": openModels(); break;
    case "stop": if (active && replying(chats.get(active))) send({ type: "cancel", chat: active }); break;
    case "open_terminal": {
      const c = active && !draft && view !== "agents" ? chats.get(active) : undefined;
      if (!c) toast("Open a chat first.");
      else if (c.source === "terminal") toast("That chat is already open in a terminal.");
      else send({ type: "open_terminal", chat: c.chat });  // the server says how it went, as a toast
      break;
    }
    case "settings": settings.open(); break;
    case "conductor": if (conductor.on()) openConductor(); break;
    case "agents":    // with a Conductor that is the panel beside its chat: shown, or put away when it is there
    case "activity":  // the tray's: from there nobody sees whether it is open already, so it only ever shows it
      if (!boards()) { if (action === "agents" && activity.isShown()) activity.hide(); else openConductor(true); break; }
      view = "agents"; drawAll(); agents.loadAll(); break;
    case "scheduled": view = "scheduled"; drawAll(); schedules.load(); break;
    case "usage": usage.open(); break;
  }
}

/** Close what lies over the chat, the topmost first (Escape; Back in a browser). False when nothing does. */
function closeTop(): boolean {
  if (!settings.isOpen() && preview.escape()) return true;  // pointing at something in the live preview: Escape stops that first
  if (!$("viewer").hidden) closeViewer();
  else if (!$("pair").hidden && paired) hidePairing();  // over Settings when adding a computer: it goes first
  else if (!$("popover").hidden) closePopover();
  else if (!$("sheet").hidden) $("sheet").hidden = true;
  else if (settings.isOpen()) settings.escape();
  else if (document.documentElement.classList.contains("drawer")) closeDrawer();
  else {
    const back = document.querySelector<HTMLElement>(".thread-page .thread-back");  // an agent's page, a job's changes or its session
    if (!back) return activity.escape();
    back.click();
  }
  return true;
}

/** Put the sidebar away where it is a drawer over the chat (a narrow browser window). */
function closeDrawer() {
  document.documentElement.classList.remove("drawer");
}

// ---------------------------------------------------------------- settings

/** Tell the computer whether voice mode is open here, so it keeps the voice loaded between the call's turns. */
function syncVoiceMode() {
  const open = call.on();
  if (!voiceModeFrames || open === voiceModeSent) return;
  voiceModeSent = open;
  send(open ? { type: "voice_mode", on: true, ears: true } : { type: "voice_mode", on: false });
}

let cameFrom: { url: string; chat: string } | null = null;  // what was open when Settings took the window to another computer

settings.setHost({
  http, toast, modelMenu, speak: playLine, modelLabel, showPairing, applyAppearance: () => applyAppearance(),
  paired: () => paired,
  local: () => isLocal(paired?.url),
  machine: () => computerName(),
  renameComputer: async (url, name) => {
    await invoke("rename_computer", { url, name });
    if (paired && paired.url === url) paired = { ...paired, name: name.trim() };
    await computers.read();
    drawAll();
  },
  computerKey: (url) => invoke<string | null>("saved_key", { url }),
  computers: computers.read,
  stateOf, nameAt,
  talkTo: async (url) => {
    if (paired && paired.url !== url) cameFrom ??= { url: paired.url, chat: active ?? "" };
    await switchComputer(url, { draft: true });
  },
  closed: () => {
    const back = cameFrom;
    cameFrom = null;
    if (!back || back.url === paired?.url || !computers.saved().some((c) => c.url === back.url)) return;
    if (back.chat) openOn(back.url, back.chat); else void switchComputer(back.url, { draft: true });
  },
  forgetComputer: (url) => forgetComputer(url),
  pairComputer: (url: string, token: string) => pairWith(url, token),
  localVision: () => invoke<{ url: string; token: string } | null>("local_vision"),
  ownName: () => machine,
  placeName,
  serverVersion: () => serverVersion,
  voiceOn: () => voiceOn,
  setVoiceOn: (on) => { voiceOn = on; mic.server(voiceOn); call.refresh(); },
  voiceWarm: () => voiceWarm,
  voiceIdle: () => voiceIdle,
  setVoiceWarm: (on) => { voiceWarm = on; },
  hasTray: () => hasTray,
  conductor: () => conductor.on(),
  conductorOn: () => conductor.computers().map((c) => String(c.name)),
  jobUpdates: conductor.jobUpdates,
  readConductor: async () => { const c = await http("GET", "conductor"); if (c?.chat) handle({ ...c, type: "conductor" }); },
  defaultsChanged: () => { if (draft && !$<HTMLTextAreaElement>("input").value.trim()) { draft.workdir = ""; startDraft(); } },
  folderMenu: (anchor, current, pick, ask) => folderMenu(anchor, current, pick, ask),
  popover, closePopover,
  serverUpdate,
  canUpdate, updateProgress, startUpdate,
  upgradeServer: async (line) => {
    const code = await step("upgrade", line).catch((e) => { line(String(e)); return -1; });
    if (code === 0) { updateHow = null; drawNotice(); }
    return code;
  },
  checkServerUpdate: async () => {
    const r = await http("POST", "/update/check");
    updateHow = r.update ?? null;
    drawNotice();
    return { update: updateHow, known: !!r.known, why: r.why ?? "" };
  },
  checkAppUpdate: async () => {
    if (installKind === "dev") return null;
    appUpdate = await check();
    drawAppUpdate();
    return appUpdate ? { version: appUpdate.version, notes: appUpdate.body ?? "" } : null;
  },
  installAppUpdate: async () => {
    if (!appUpdate || !selfUpdates(installKind)) { openUrl(RELEASES); return; }
    await appUpdate.downloadAndInstall();
    await relaunch();
  },
});

function setMode(mode: string) {
  if (draft) { draft.mode = mode; drawDock(); return; }
  const c = active ? chats.get(active) : undefined;
  if (!c || c.mode === mode) return;
  if (c.busy) return;
  send({ type: "mode", chat: active, mode });
}

/** What a message carries during a call (call.ts): `voice` when it was said, `talk` when typed, and either way
 * the reply is spoken. The first message of a new chat is the call's too: the call takes the chat up as it opens. */
function spokenFlags(chat: string | null, spoken?: boolean): Json {
  if (!call.on() || (call.chat() ?? chat) !== chat) return {};
  // Vision's voice muted on the call: the reply is asked for in text only.
  const speak = !call.silent();
  return spoken ? { speak, voice: true, talk: true } : { speak, talk: true };
}

/** Send a message: into the open chat, or open the draft's chat with it first. `spoken`: said on a call. */
function sendText(text: string, images: string[], spoken = false) {
  if (draft) {
    pendingSend = { text, images, mode: draft.mode, spoken };
    wantNew = true;
    send({ type: "new", workdir: draft.workdir || undefined, model: draft.model, effort: draft.effort,
           account: (draft.provider && draft.accounts?.[draft.provider]) || undefined });
    return;
  }
  if (!active) return;
  const c = chats.get(active);
  if (!c?.busy && !c?.waiting && !c?.deciding) { // (while how to go on with a used-up plan is being settled, it queues)
    const shown = splitAttachments(text);  // without the lines for what was picked in the live preview
    transcripts.get(active)?.push({ ...blank("user", shown.text), images, picked: shown.picked });
    drawTranscript(true);
  }
  send({ type: "message", chat: active, text, images: images.length ? images : undefined, ...spokenFlags(active, spoken) });
}

/** `!command` in an open chat: run on the computer, in the chat's folder (the terminal's shell mode). */
function shellCommand(text: string): string | null {
  const c = active ? chats.get(active) : undefined;
  return text.startsWith("!") && shellOn && c && c.source !== "terminal" ? text.slice(1).trim() : null;
}

function submit() {
  if (mic.busy()) { mic.finish().then((ok) => { if (ok) submit(); }); return; } // the last words are still coming
  const input = $<HTMLTextAreaElement>("input");
  const text = input.value.trim();
  const command = shellCommand(text);
  if (command !== null) {
    if (command) send({ type: "shell", chat: active, text: command });
    input.value = "";
    grow(input);
    drawShellMode();
    return;
  }
  if (unsent.files.some((a) => !a.path && !a.error)) { toast("Still uploading…"); return; }
  const images = unsent.files.filter((a) => a.path).map((a) => a.path!);
  if (!text && !images.length) return;
  if (!active && !draft) { toast("Still connecting. Your message stays here until then."); return; }
  if (link && link !== "online") { toast(isOff(paired?.url ?? "") ? `${nameAt(paired!.url)} can't be reached right now. Your message stays here until it can.` : "Still connecting. Your message stays here until then."); return; }
  if (conductor.is(active) && conductor.homeAway()) { toast(conductor.homeAwayText()); return; } // it stays in the box
  sendText(text ? text + preview.take(draft ? null : active) : text, images);
  input.value = "";
  unsent.files = [];
  grow(input);
  drawAttachments();
}

/** A /goal: the composer turns teal while one is typed or under way, and a strip over it says which turn it's on. */
function drawGoal() {
  const c = active && !draft ? chats.get(active) : undefined;
  const goal = c?.goal;
  const typed = goalOn && /^\s*\/goal(\s|$)/i.test($<HTMLTextAreaElement>("input").value);
  $("composer").classList.toggle("goal-mode", !!goal || typed);
  $("goal").hidden = !goal;
  if (!goal) return;
  $("goal-turn").textContent = `Turn ${goal.turn} of ${goal.max}`;
  $("goal-text").textContent = goal.condition;
  $("goal-text").title = goal.condition;
}

/** A chat that was cut off (out of usage, Vision stopped) and goes on by itself: when, over the composer, with the way
 *  to do it now or not at all. The form that asks about a used-up plan says the same, so not while that is open. */
function drawCarry() {
  const c = active && !draft ? chats.get(active) : undefined;
  const carry = c?.carry_on;
  $("carry").hidden = !carry || !!c?.waiting;
  if (!carry) return;
  $("carry-now").hidden = !!c?.busy; // answering something sent meanwhile: it goes on after that, or waits again
  $("carry-when").textContent = carry.at * 1000 > Date.now() ? `Carries on at ${agents.whenAt(carry.at)}` : "Carries on in a moment";
  $("carry-why").textContent = carry.why === "stopped" ? "Vision stopped during this reply" : "This plan is out of usage";
}

/** The composer turns into a command line while what's typed starts with `!`. */
function drawShellMode() {
  const on = shellCommand($<HTMLTextAreaElement>("input").value) !== null;
  $("composer").classList.toggle("shell-mode", on);
  $("send").title = on ? "Run on the computer (Return)" : "Send (Return)";
}

/** The send button greys out while there's nothing to send. Every change to the composer ends here, so it's also
 *  where the unsent message is kept. */
function drawSendReady() {
  const text = $<HTMLTextAreaElement>("input").value;
  if (text !== unsent.text) { unsent.text = text; unsent.at = Date.now(); }
  drafts.save();
  drawGoal();
  drawCarry();
  const empty = !text.trim() && !unsent.files.length;
  const composer = $("composer");
  composer.classList.toggle("blank", empty);
  // Nothing to send and nothing running: the round button is a call (the phone's), else it sends.
  const busy = !!active && !draft && replying(chats.get(active));
  composer.classList.toggle("offers-call", empty && !busy && !call.on() && mic.offered());
}

function grow(t: HTMLTextAreaElement) {
  drawSendReady();
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 240) + "px";
  // A scrollbar only once the text outgrows the box: below that a pixel of rounding drew Windows' arrows.
  t.classList.toggle("overflowing", t.scrollHeight > 240);
}

/** The computers a page shows together, the one in use first; those that are off aren't asked. */
const sources = (): Source[] => [paired?.url ?? "", ...others.list().filter((c) => others.at(c.url).state === "online").map((c) => c.url)]
  .filter(Boolean).map((url) => ({ url, name: computers.several() ? nameAt(url) : "", http: httpOf(url) }));

agents.setHost({
  origin: () => [view, active],
  http, toast, sources, chats: () => [...chats.values()],
  board: () => [...allChats(), ...conductors().flatMap((k) => { const c = rowOf(k.url, k.chat); return c ? [{ url: k.url, c }] : []; })]
    .filter(({ url }) => !isOff(url)).map(({ url, c }) => ({ url, name: computers.several() ? nameAt(url) : "", c })),
  openChat: (chat, url = paired?.url ?? "") => openOn(url, chat),
  connected: connectedName,
  changed: () => { drawBadge(); drawWorking(); },
});

schedules.setHost({
  toast, sources, active: () => active,
  chats: (url) => (url === paired?.url ? [...chats.values()] : [...others.at(url).chats]).sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0)),
  openChat: (chat, url) => openOn(url, chat),
  changed: () => { if (view === "scheduled") drawHeader(); },
});

conductor.setHost({
  http, openChat, connected: connectedName,
  write: (text) => {
    const input = $<HTMLTextAreaElement>("input");
    input.value = text;
    input.dispatchEvent(new Event("input"));
    input.focus();
  },
  changed: conductorChanged,
  reload: () => { if (conductor.is(active)) loadHistory(conductor.chat(), { still: true }); },
});

usage.setHost({
  http, chat: () => (view === "chat" ? active : null),
  provider: () => (draft ? draft.provider ?? null : active ? chats.get(active)?.provider ?? null : null),
  account: (provider) => {
    const c = !draft && active ? chats.get(active) : null;
    return (c?.provider === provider ? c.account?.id : draft?.accounts?.[provider]) ?? startAccounts[provider] ?? null;
  },
});
history.setHost({
  sources,
  openHit: (url, chat, query) => { settings.closeSettings(); openHit(url, chat, query); },
  title: (url, chat) => { const c = rowOf(url, chat); return c ? c.title || "New chat" : null; },
  resume: (url, id, provider) => {
    settings.closeSettings();
    const open = () => { resuming = true; send({ type: "resume", session_id: id, ...(provider ? { provider } : {}) }); };
    if (url === paired?.url) { open(); return; }
    void switchComputer(url);
    onArrival.push(open);  // once it has said hello
  },
});

let hasTray = false;

/** What is a browser tab's only: its address and keys, other tabs' changes, and the sidebar as a drawer where it is narrow. */
async function startTab() {
  tab.start({
    act, closeTop, toast,
    go: (place, id) => {
      const url = computerAt(id), chat = place.startsWith("chat/") ? place.slice(5) : "";
      if (!chat) return goTo(place);  // All activity, Coming up and a new chat are no one computer's
      if (!url) toast("That link is to a computer that isn't saved here.");
      if (!url || !rowOf(url, chat)) return false;
      openOn(url, chat);
      return true;
    },
    stands: (place, id) => !place.startsWith("chat/") || !!rowOf(computerAt(id), place.slice(5)),
  });
  await listen("newer-page", pageIsOld);
  unread.watch(drawSidebar);
  drafts.watch(() => unsentAt, drawSidebar);
  document.querySelector(".sidebar")!.addEventListener("click", (e) => {
    if ((e.target as HTMLElement).closest(".chat-item, .conductor-row, [data-action]:not([data-action=toggle_sidebar])") && !(e.target as HTMLElement).closest(".close")) closeDrawer();
  });
  // iOS lays its keyboard over the page instead of making room for it, and pushes the page up: give it the room that is left.
  const seen = window.visualViewport;
  if (byTouch() && seen) {
    const fit = () => {
      const covered = seen.scale === 1 && window.innerHeight - seen.height > 100;
      document.documentElement.style.setProperty("--vh", covered ? `${seen.height / 100}px` : "");
      document.documentElement.classList.toggle("typing", covered);  // nothing of the phone's below the page then
      if (covered) window.scrollTo(0, 0);
    };
    seen.addEventListener("resize", fit);
    seen.addEventListener("scroll", fit);
  }
  // The chat beside an open drawer only puts it away.
  $("main").addEventListener("click", (e) => {
    if (!document.documentElement.classList.contains("drawer")) return;
    e.preventDefault();
    e.stopPropagation();
    closeDrawer();
  }, true);
}

window.addEventListener("DOMContentLoaded", async () => {
  await preparePlatform();
  placeIcons();
  applyAppearance(await invoke<Json>("appearance"));
  hasTray = await invoke<boolean>("set_keep_in_tray", { on: localStorage.getItem("keep-in-tray") !== "off" }).catch(() => false);
  if (isDesktop) await setupInit({
    connectLocal: async () => {
      const local = await invoke<Json | null>("local_vision");
      if (!local) return false;
      await connect(local.url, local.token, "");
      return !!paired;
    },
    pairElsewhere: () => { closeSetup(); showPairing(); },
    toast,
  });
  if (localStorage.getItem("sidebar") === "hidden") document.documentElement.classList.add("collapsed");
  await listen<Json>("appearance", (e) => applyAppearance(e.payload));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyAppearance());  // repaints the title bar
  onAction((n) => notificationClicked(n as Json)).catch(() => {});  // (a system whose notifications can't be clicked)
  await listen<string>("menu", (e) => act(e.payload));
  await listen<Json>("frame", (e) => hear(e.payload, handle));
  if (!isDesktop) await startTab();
  await listen<Json>("connection", (e) => hear(e.payload, ({ state, detail }) => {
    setConnection(state);
    if (state === "refused") refused(detail);
  }));

  for (const b of document.querySelectorAll<HTMLElement>("[data-action]")) b.onclick = () => act(b.dataset.action!);
  initFind({ chat: () => active, scrolled: () => { stuck = nearBottom($("transcript")); } });
  activity.init({
    http, toast,
    onScreen: () => view === "chat" && !draft && conductor.is(active),
    blank: () => transcripts.get(conductor.chat())?.length === 0,
    crew: (chat, agent) => (chats.get(chat)?.crew ?? []).find((a: Json) => a.id === agent),
    chatTitle: (chat) => chats.get(chat)?.title ?? "",
    openChat,
    openComing: () => act("scheduled"),
    openUsage: () => usage.open(),
    connected: connectedName,
    onOther: elsewhere, httpAt,
    more: () => computers.others([install, ...conductor.computers().map((c) => c.machine)]).map((c) => computers.nameOf(c) || placeName(c.url).replace(/^This/, "this")),
    openLinking: () => settings.openLinking(),
  });
  preview.init({
    http, toast,
    current: () => (view === "chat" && !draft && active && !conductor.is(active) ? { chat: active, preview: chats.get(active)?.preview ?? null } : null),
    local: () => isLocal(paired?.url),
    changed: (type) => { drawAttachments(); if (type) focusInput(); },
  });
  $("conductor-offer-go").onclick = () => settings.openLinking();
  $("conductor-offer-no").onclick = () => { activity.offerNoMore(); drawConductorRow(); $("conductor-row").focus(); };
  $("head-back").onclick = () => openConductor();
  initWorking({
    // Conductor's agents are the panel's; the pill is left with what its own reply has going.
    chat: () => { const c = active && !draft && view === "chat" ? chats.get(active) : undefined; return c && conductor.is(active) ? { ...c, crew: [] } : c; },
    agents: (chat) => ranAgents.get(chat) ?? (chats.get(chat)?.busy ? turnAgents(chat) : []),
    send, say: (text) => sendText(text, []),
  });
  initCompact({ chat: () => (active && !draft ? chats.get(active) : undefined), send, popover, closePopover });
  $("computers-add").onclick = () => settings.addComputer();
  $("viewer").onclick = () => closeViewer();
  $("sheet").onclick = (e) => { if (e.target === $("sheet")) $("sheet").hidden = true; };
  $("pair-close").onclick = hidePairing;
  $("pair").onclick = (e) => { if (e.target === $("pair") && !$("pair-close").hidden) hidePairing(); };
  $("pair-form").onsubmit = (e) => {
    e.preventDefault();
    connect($<HTMLInputElement>("pair-url").value, $<HTMLInputElement>("pair-token").value, "");
  };
  // Coming to the front: the server looks for a newer Vision now (it does on connect too), so a merge
  // shows up as soon as the window is looked at. Quiet when it can't be sent: nothing is waiting on it.
  window.addEventListener("focus", () => { if (lookingOn) invoke("send", { frame: { type: "looking" } }).catch(() => {}); });
  window.addEventListener("focus", () => { if (active && unread.has(placeOf(active))) drawSidebar(); }); // back to the chat that replied meanwhile
  $("usage-ring").onclick = () => usage.open();
  $("chat-title").addEventListener("dblclick",() => { if (view === "chat" && active && !draft) startRename(active, "head"); });

  $("composer").onsubmit = (e) => { e.preventDefault(); submit(); };
  const input = $<HTMLTextAreaElement>("input");
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !byTouch()) { e.preventDefault(); submit(); }
    // Shift+Return breaks the line itself rather than trusting the webview to: undoable, and the box grows with it.
    if (e.key === "Enter" && e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!document.execCommand("insertText", false, "\n")) input.setRangeText("\n", input.selectionStart, input.selectionEnd, "end");
      grow(input);
    }
    if (e.key === "Tab" && e.shiftKey && (draft || (active && chats.get(active)))) {
      e.preventDefault();
      if (!$<HTMLButtonElement>("mode").disabled) setMode(planOn() ? "auto" : "plan");
    }
  });
  input.addEventListener("input", () => { grow(input); drawShellMode(); });
  $("carry-now").addEventListener("click", () => { if (active) send({ type: "carry_on", chat: active, now: true }); });
  $("carry-cancel").addEventListener("click", () => { if (active) send({ type: "carry_on", chat: active, now: false }); });
  $("goal-clear").addEventListener("click", () => { if (active) send({ type: "message", chat: active, text: "/goal clear" }); });
  input.addEventListener("paste", (e) => {
    const data = e.clipboardData;
    const files = data?.files;
    if (files?.length) { e.preventDefault(); attach(files); return; }
    // A screenshot, or files copied in a file manager: WebKitGTK gives the page neither, so the native side
    // reads the clipboard. Plain text pastes as text.
    const types = [...(data?.types ?? [])];
    const copiedFiles = (data?.getData("text/uri-list") ?? "").split("\n").some((l) => l.trim().startsWith("file://"));
    if (types.some((t) => t.startsWith("image/")) || copiedFiles || !data?.getData("text/plain")) {
      e.preventDefault();
      const pending = invoke<Json[]>("paste_files");
      pending.then((found) => { if (!found.length && !copiedFiles) toast("Nothing to paste."); });
      attachUploaded(pending, ["Pasting…"]);
    }
  });
  $("stop").onclick = () => act("stop");
  $("model").onclick = (e) => { e.stopPropagation(); openModels(); };
  $("folder").onclick = (e) => { e.stopPropagation(); void openPlace(); };
  $("plus").onclick = (e) => { e.stopPropagation(); openPlus(); };
  $("attach").onclick = () => $("file").click();
  mic.setup({ toast });
  call.setup({
    toast, send,
    chat: () => (view === "agents" || view === "scheduled" ? null : draft ? null : active),
    busy: (chat) => !!chats.get(chat)?.busy,
    // What was said takes the files attached meanwhile (the "+" works on a call too).
    say: (text) => {
      const images = unsent.files.filter((a) => a.path).map((a) => a.path!);
      unsent.files = unsent.files.filter((a) => !a.path);
      drawAttachments();
      sendText(text, images, true);
    },
    changed: () => { drawDock(); syncVoiceMode(); },
  });
  $("file").addEventListener("change", () => {
    const f = $<HTMLInputElement>("file");
    if (f.files?.length) attach(f.files);
    f.value = "";
  });
  $("mode").onclick = () => setMode("auto");

  // ⌘+ / ⌘− / ⌘0 zoom the whole window (display.ts), as the slider in Settings does.
  if (isDesktop) window.addEventListener("keydown", (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
    const step = e.key === "=" || e.key === "+" ? 1 : e.key === "-" || e.key === "_" ? -1 : e.key === "0" ? 0 : null;
    if (step === null) return;
    e.preventDefault();
    setZoom(step === 0 ? 1 : zoom() + step * 0.1);
  }, true);

  // Files dropped from outside the window come natively, as paths (dragDropEnabled): WebKitGTK hands the page
  // none from a file manager. The page's own drop below still takes what a browser-style drag carries.
  listen<Json>("tauri://drag-enter", () => { if (!$("app").hidden) $("drop").hidden = false; });
  listen<Json>("tauri://drag-leave", () => { $("drop").hidden = true; });
  listen<Json>("tauri://drag-drop", (e) => {
    $("drop").hidden = true;
    const paths: string[] = e.payload?.paths ?? [];
    if (paths.length && !$("app").hidden) attachPaths(paths);
  });
  // In a browser they are the page's, anywhere over the app (one dropped elsewhere is refused: browser.ts).
  let dragDepth = 0;
  const main = $(isDesktop ? "main" : "app");
  const carriesFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes("Files");
  main.addEventListener("dragenter", (e) => { if (carriesFiles(e)) { dragDepth++; $("drop").hidden = false; } });
  main.addEventListener("dragleave", (e) => { if ((isDesktop || carriesFiles(e)) && --dragDepth <= 0) { dragDepth = 0; $("drop").hidden = true; } });
  main.addEventListener("dragover", (e) => { if (isDesktop || carriesFiles(e)) e.preventDefault(); });
  main.addEventListener("drop", (e) => {
    if (!isDesktop && !carriesFiles(e)) return;  // words dragged into the message box
    e.preventDefault();
    dragDepth = 0;
    $("drop").hidden = true;
    if (e.dataTransfer?.files.length) attach(e.dataTransfer.files);
  });

  // No link is followed in this window, which it would replace.
  document.addEventListener("click", (e) => {
    const a = (e.target as HTMLElement).closest?.("a[href]") as HTMLAnchorElement | null;
    if (!a) return;
    e.preventDefault();
    files.follow(a, { toast, here: () => isLocal(paired?.url) && !(conductor.is(active) && conductor.home()?.here === false), computer: () => (conductor.is(active) && conductor.elsewhere()) || computerName(), folder: () => chats.get(active ?? "")?.workdir ?? draft?.workdir ?? "" });
  });
  // Clicking the button of the menu that's open closes it, rather than opening it again (caught before the
  // button's own handler runs).
  document.addEventListener("click", (e) => {
    if ($("popover").hidden || !popAnchor?.contains(e.target as Node)) return;
    e.stopPropagation();
    e.preventDefault();
    closePopover();
  }, true);
  document.addEventListener("click", (e) => {
    if (!$("popover").hidden && !$("popover").contains(e.target as Node)) closePopover();
  });
  // (a phone's keyboard coming up changes only the height, and a menu can have a box to type in)
  let width = window.innerWidth;
  window.addEventListener("resize", () => { if (isDesktop || window.innerWidth !== width) closePopover(); width = window.innerWidth; });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    if (!closeTop()) act("stop");
  });

  await start();
  if (!isDesktop) return;  // the website is updated with the Vision it comes from
  installKind = await invoke<string>("install_kind").catch(() => "dev");
  checkAppUpdate();
  setInterval(checkAppUpdate, 6 * 3600 * 1000);
});
