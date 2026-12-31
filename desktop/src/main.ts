// Vision's desktop window: a client for `vision serve`, like the phone app. The socket and HTTP calls
// live in the Rust side (src-tauri/src/lib.rs); this page keeps the chats and draws them (render.ts).

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { isPermissionGranted, requestPermission, sendNotification } from "@tauri-apps/plugin-notification";
import { openUrl } from "@tauri-apps/plugin-opener";
import { relaunch } from "@tauri-apps/plugin-process";
import { Update, check } from "@tauri-apps/plugin-updater";
import * as agents from "./agents";
import { drawWorking, initWorking } from "./working";
import * as scouts from "./scouts";
import * as schedules from "./schedules";
import * as triggers from "./triggers";
import * as usage from "./usage";
import * as history from "./history";
import * as files from "./files";
import * as settings from "./settings";
import { selfUpdates } from "./settings/about";
import * as notifications from "./settings/notifications";
import * as voicePage from "./settings/voice";
import * as events from "./events";
import * as drafts from "./drafts";
import type { Attachment } from "./drafts";
import * as unread from "./unread";
import * as mic from "./mic";
import * as call from "./call";
import * as devices from "./devices";
import { buddy, visionFace } from "./buddy";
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
let projects: Json[] = [];
let view: "chat" | "agents" | "scout" | "scheduled" = "chat"; // "scout": scouts.current's page, around its project chat; "scheduled": Coming up
let active: string | null = null;
let draft: Draft | null = null;
let machine = "";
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
const PROTOCOL = 1;                             // vision/server.py PROTOCOL this app speaks
let system: Json = {};                          // the system's appearance (lib.rs `appearance`)
const closing = new Set<string>();             // chats closed here: closing the one on screen moves to the newest
let wantNew = false;                            // a `new` went out: switch to the chat it opens
let resuming = false;                            // a `resume` went out (History): switch to the chat it opens
let pendingSend: { text: string; images: string[]; mode: string; spoken?: boolean } | null = null; // the draft's first message
let paired: { url: string; name: string } | null = null; // the computer this window talks to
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
  invoke<any>("http", { method, path, query: query ?? null, body: body ?? null });

function row(r: Json): Msg {
  if (r.role === "shell") {
    return { ...blank("shell", r.text ?? ""), shellRunning: !!r.running, shellOutput: r.output ?? "", shellCode: r.running ? undefined : r.code ?? null };
  }
  const role = r.role === "checkin" ? "assistant" : r.role === "user" || r.role === "assistant" ? r.role : "note";  // (checkin: an older server's)
  const sent = role === "user" ? splitAttachments(r.text ?? "") : { text: r.text ?? "", images: [] };
  return {
    role, text: sent.text, images: sent.images, picture: role === "note" && typeof r.picture === "string" && r.picture ? r.picture : undefined,
    event: role === "note" ? r.event || undefined : undefined,
    durationMs: r.duration_ms, error: r.error || undefined, login: r.login || undefined,
    tools: Array.isArray(r.tools) ? r.tools.map(toolOf) : [],
    agents: Array.isArray(r.agents) ? r.agents.map(agentOf) : [],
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

/** Fetch the latest chats one after another, once the list has come in. */
async function prefetchRecent() {
  const scoutChats = new Set(projects.map((p) => p.chat));
  const recent = [...chats.values()].filter((c) => !scoutChats.has(c.chat) && !c.project)
    .sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0)).slice(0, 8);
  for (const c of recent) await prefetch(c.chat);
}

/** `rejoined`: the socket just came back, so the server's picture of the running reply is the fuller one.
 * Otherwise the reply streamed so far stays as it is: the chat summary held here is from the turn's start,
 * with none of the text or steps since. */
async function loadHistory(chat: string, rejoined = false) {
  try {
    const rows: Json[] = await http("GET", "history", { chat, limit: "200" });
    // A row the last fetch already turned into a message keeps that message, so its drawn bubble is reused
    // rather than its markdown rebuilt; when nothing changed the transcript isn't redrawn at all.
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
    const was = transcripts.get(chat);
    const c = chats.get(chat);
    if (c?.busy) {
      const have = transcripts.get(chat) ?? [];
      const from = liveStart.get(chat);
      const held = from !== undefined && from < have.length && have.slice(from).some((m) => m.streaming) ? have.slice(from) : [];
      liveStart.set(chat, list.length);
      list.push(...(held.length && !rejoined ? held : liveFrom(c)));
    } else liveStart.delete(chat);
    const same = !!was && was.length === list.length && list.every((m, i) => m === was[i]);
    if (!same) transcripts.set(chat, list);
    if (chat === active) { if (!same || findInChat) drawTranscript(true); findInChat = ""; }
    else if (!same) warm(chat); // a search hit stays wanted until the fresh history is drawn
  } catch (e) {
    if (chat === active) findInChat = "";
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
      serverProtocol = typeof ev.protocol === "number" ? ev.protocol : null;
      drawNotice();
      projects = ev.projects ?? [];
      loadRetired();
      settings.refresh("voice");  // back after the restart that ends a voice setup: the page says it's ready
      const seen = new Set<string>();
      for (const c of ev.chats ?? []) { chats.set(c.chat, c); seen.add(c.chat); }
      for (const id of [...chats.keys()]) if (!seen.has(id)) { chats.delete(id); transcripts.delete(id); fetched.delete(id); }
      for (const c of ev.chats ?? []) {
        if (c.waiting && c.questions?.length) questions.set(c.chat, c.questions); else questions.delete(c.chat);
      }
      for (const c of ev.chats ?? []) if (!ofScout(c)) unread.caughtUp(placeOf(c.chat), !!c.busy, !!c.busy && !!c.user_text); // (a compaction is busy with no words of yours)
      agents.setAsleep(ev.asleep ?? []);
      agents.loadAll();
      if (view === "scout" && !scouts.project(scouts.current)) view = "chat";
      if (active && !chats.has(active)) { const was = placeOf(active); active = null; if (view === "scout") carryUnsent(was, placeOf(null)); else startDraft(was); } // gone while away: never another chat in its place
      if (view === "scout" && scouts.current && !active) { openScout(scouts.current); return; }
      if (!active && !draft) { active = newestChat(); if (!active) startDraft(); }
      if (active) loadHistory(active, true);
      drawAll();
      prefetchRecent();
      usage.refreshRing();
      return;
    }
    case "chat": {
      chats.set(ev.chat, ev);
      if (ev.waiting && ev.questions?.length) questions.set(ev.chat, ev.questions);
      if (ev.opened && branching) { openedBranch(ev.chat); return; }
      if (ev.opened && wantNew) { wantNew = false; opened(ev.chat); return; }
      if (ev.opened && resuming) { resuming = false; select(ev.chat); return; }
      drawSidebar();
      if (ev.chat === active) { drawHeader(); drawQueued(); drawQuestion(); drawDock(); drawScout(); }
      if (!ev.busy && streamingMsg(ev.chat)) loadHistory(ev.chat); // it ended without a word here: the server's transcript has how
      crewChanged(ev.chat);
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
    case "chat_closed":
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
      keepProject(ev.project);
      return;
    case "activity":
      scouts.onActivity(ev.project, ev.event ?? {});
      return;
    case "checkin":
      scouts.onCheckin(ev);
      if (ev.state === "done" && !document.hasFocus()) {
        const p = scouts.project(ev.project);
        if (p) notify(scouts.taskOf(p), ev.needs_you ? `${ev.needs_you} to review` : String(ev.summary ?? "").split("\n")[0].slice(0, 160), "reports");
      }
      return;
    case "thread":
      agents.onThread(ev.project, ev.thread);
      return;
    case "scheduled":
      agents.onScheduled();
      schedules.onScheduled();
      return;
    case "slept":
      agents.onSlept({ from: ev.from, to: ev.to });
      scouts.onSlept();
      return;
    case "project_removed":
      // Retired: it stays, dimmed, with a Bring back (it's gone for good only if the server no longer has it).
      http("GET", `projects/${ev.project}`).then((p) => keepProject(p), () => {
        projects = projects.filter((x) => x.id !== ev.project);
        if (view === "scout" && scouts.current === ev.project) { view = "chat"; scouts.setCurrent(null); drawAll(); }
        else drawSidebar();
      });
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
      if (c && !ofScout(c) && (ev.text || ev.note === undefined)) unread.began(placeOf(chat)); // a note alone: compacting, not a reply
      if (chat === active) { drawDock(); drawScout(); }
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
        else list.push({ ...blank("user", sent.text), images: sent.images });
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
      list.push({ ...blank("user", taken.text), images: taken.images });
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
      if (!document.hasFocus()) notify(chats.get(chat)?.title || "Vision", `Asks: ${(ev.questions?.[0]?.question ?? "").split("\n")[0]}`, "asks");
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
      }
      const c = chats.get(chat);
      if (c) { c.busy = !!ev.busy; c.background = ""; c.jobs = []; }
      // `handed_back`: no reply ended. A chat's wait was called off, and what was queued behind it is back, not sent.
      if (c && !ofScout(c) && !ev.busy && ev.compacted === undefined && !ev.handed_back) unread.ended(placeOf(chat), inFront(chat));
      questions.delete(chat);
      if (!document.hasFocus() && !ev.busy && !ev.compacted && !ev.handed_back) {
        const said = String(ev.text ?? "").replace(/[#*`>_\[\]]/g, "").split("\n").find((l) => l.trim()) ?? "";
        notify(c?.title || "Vision", ev.error ? `Stopped: ${ev.error}` : said.slice(0, 160) || "Replied", "replies");
      }
      if (!ev.busy) loadHistory(chat);  // the server's transcript is the one to keep (it times each part)
      // What the reply said of its limits moves the ring at once; one that said nothing has them read again.
      if (!usage.seen(ev.usage) && !ev.busy && chat === active) usage.refreshRing();
      drawSidebar();
      if (chat === active) { drawQuestion(); drawDock(); drawScout(); }
      break;
    }
    case "note": {
      if (ev.event) {
        if (events.needsYou(ev.event) && !document.hasFocus()) {
          const p = projects.find((x) => x.chat === chat);
          if (p?.settings?.notify !== "none") notify(...events.notice(ev.event), "reports");
        }
        if (list && !showEvent(list, ev)) list.push({ ...blank("note", ev.text ?? ""), event: ev.event });
        break;
      }
      // A scout thread's preview is a note with a picture under it.
      list?.push({ ...blank("note", ev.text ?? ""), picture: typeof ev.picture === "string" && ev.picture ? ev.picture : undefined });
      break;
    }
    case "event": // a card already in the chat changed: it's over, or somebody acted on it
      if (list) showEvent(list, ev);
      break;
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

/** Put an event's card as it is now in place of the one the chat shows. False: the chat has none for it yet. */
function showEvent(list: Msg[], ev: Json): boolean {
  const at = list.findIndex((m) => m.event && m.event.id === ev.event?.id);
  if (at < 0) return false;
  list[at] = { ...blank("note", ev.text ?? ""), event: ev.event };
  return true;
}

/** The server adds attachment paths to the text it echoes back: the same turn if the typed part matches. */
function sameTurn(sent: string, echoed: string | undefined) {
  return echoed !== undefined && (sent === echoed || echoed.startsWith(sent));
}

/** A project as the server has it now (a retired one too): in the list, and drawn wherever it shows. */
function keepProject(p: Json) {
  const was = projects.find((x) => x.id === p.id);
  projects = [...projects.filter((x) => x.id !== p.id), p];
  if (was && scouts.nameOf(was) !== scouts.nameOf(p)) { // its event cards call it by name
    for (const m of transcripts.get(p.chat) ?? []) if (m.event) rendered.delete(m);
    if (p.chat === active) scheduleDraw();
  }
  triggers.changed(p.id);
  drawSidebar();
  if (p.id === scouts.current || view === "agents") agents.redraw();
  drawBadge();
}

/** The hello frame has the live scouts only; the retired ones come from the full list. */
async function loadRetired() {
  try {
    const all: Json[] = await http("GET", "projects", { all: "true" });
    const known = new Set(projects.map((p) => p.id));
    const gone = all.filter((p) => p.status === "archived" && !known.has(p.id));
    if (gone.length) { projects = [...projects, ...gone]; drawSidebar(); }
  } catch { /* an older server: retired scouts just don't show */ }
}

function newestChat(): string | null {
  const scoutChats = new Set(projects.map((p) => p.chat));
  const all = [...chats.values()].filter((c) => !scoutChats.has(c.chat)).sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
  return all[0]?.chat ?? null;
}

// ---------------------------------------------------------------- unsent messages

/** Where this window's unsent message for `chat` is kept; null: the new-chat page, or a scout's chat not open yet. */
const placeOf = (chat: string | null) =>
  drafts.place(paired?.url ?? "", chat ?? (view === "scout" ? `scout:${scouts.current}` : ""));

/** The composer shows the unsent message of the chat on screen: called by every redraw, it acts on a change of chat. */
function syncComposer() {
  if (!active && !draft && view !== "scout") return; // not connected yet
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

/** A scout's own chat, or one of its threads': those say what needs you their own way (scouts.ts). */
const ofScout = (c: Json) => !!c.project || projects.some((p) => p.chat === c.chat);

/** The user is looking at this chat: it's on screen, in the window they're using. */
const inFront = (chat: string) => chat === active && !draft && (view === "chat" || view === "scout") && document.hasFocus();

function select(chat: string) {
  active = chat;
  draft = null;
  view = "chat";
  unread.read(placeOf(chat), !!chats.get(chat)?.busy);
  scouts.setCurrent(null);
  drawAll();
  loadHistory(chat);
  $("input").focus();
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
  if (unsentFrom) carryUnsent(unsentFrom, placeOf(null)); // its chat is gone: what was typed there isn't
  const keepFolder = draft?.workdir ? draft : null;
  // The last defaults show straight away, so the model pill doesn't flash "Model" while the server answers.
  draft = { workdir: keepFolder?.workdir ?? "", folder: keepFolder?.folder ?? "", mode: "auto", ...lastDefaults };
  active = null;
  drawAll();
  $("input").focus();
  try {
    const [folders, defaults] = await Promise.all([http("GET", "folders"), http("GET", "defaults")]);  // not "models": with no chat named that is the latest chat's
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

/** A scout's page: its project's chat (opened on the server first if it isn't), with its header. */
function openScout(pid: string) {
  const p = scouts.project(pid);
  if (!p) return;
  view = "scout";
  draft = null;
  scouts.setCurrent(pid);
  const chat = p.chat && chats.has(p.chat) ? p.chat : null;
  active = chat;
  if (chat) loadHistory(chat);
  else { wantNew = true; send({ type: "new", project: pid }); }
  drawAll();
}

/** The server opened the draft's chat (or a scout's): switch to it and send what was typed. */
function opened(chat: string) {
  carryUnsent(placeOf(null), placeOf(chat)); // typed while it was opening
  active = chat;
  draft = null;
  if (view === "scout") { drawAll(); loadHistory(chat); return; }
  transcripts.set(chat, []);
  const first = pendingSend;
  pendingSend = null;
  if (first) {
    if (first.mode !== (chats.get(chat)?.mode ?? "auto")) send({ type: "mode", chat, mode: first.mode });
    transcripts.get(chat)!.push({ ...blank("user", first.text), images: first.images });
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
  scouts.setCurrent(null);
  transcripts.set(chat, [...b.earlier, { ...blank("user", b.text), images: b.images }]);
  drawAll();
}

// ---------------------------------------------------------------- rename

/** A chat's name as a field, in its sidebar row or the title above it: Return keeps it, Escape puts the old one back. */
function startRename(chat: string, where: "side" | "head") {
  const c = chats.get(chat);
  if (!c || renaming?.chat === chat) return;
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
  const key = `${view}/${active ?? ""}/${draft ? "draft" : ""}`;
  if (key === shownKey) return;
  shownKey = key;
  for (const id of ["transcript", "welcome", "agents", "scheduled"]) {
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
  drawView();
  drawScout();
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

/** The ring on a busy chat's row. Rows are drawn afresh on every change, so it starts where the last one had got to. */
function spinner() {
  const ring = el("span", "spinner chat-busy");
  ring.style.animationDelay = `-${Math.round(performance.now() % 800)}ms`; // one turn, as in styles.css
  return ring;
}

function drawSidebar() {
  if (active && inFront(active)) unread.read(placeOf(active), !!chats.get(active)?.busy); // however it came on screen
  $("machine").textContent = computerName() || "Vision";
  const nav = $("chats");
  const naming = renaming?.where === "side" ? renaming : null; // a row's name being edited keeps its field, and the caret in it
  const refocus = !!naming && document.activeElement === naming.input;
  redrawingSidebar = true;  // taking the field out mustn't count as leaving it
  nav.replaceChildren();
  redrawingSidebar = false;
  scouts.drawSidebar(nav, "", view === "scout");
  const scoutChats = new Set(projects.map((p) => p.chat).filter(Boolean));

  const all = [...chats.values()]
    .filter((c) => !scoutChats.has(c.chat) && !(c.project && projects.some((p) => p.id === c.project)))
    .sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
  let heading = "";
  for (const c of all) {
    const group = groupOf(c.updated ?? 0);
    if (group !== heading) { nav.append(el("div", "group", group)); heading = group; }
    const editing = naming && naming.chat === c.chat ? naming.input : null;
    const fresh = !c.waiting && !c.busy && unread.has(placeOf(c.chat)); // a reply nobody has looked at yet
    const item = el("div", "chat-item" + (c.chat === active && view === "chat" ? " active" : "") + (editing ? " renaming" : "") + (fresh ? " unread" : ""));
    item.title = [c.title, c.folder].filter(Boolean).join(" · ");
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
    if (!editing) top.append(c.waiting ? el("span", "dot ask chat-busy") : c.busy || (crewAtWork(c) && !c.carry_on) ? spinner() : c.carry_on ? carryMark(c.carry_on) : el("span", "chat-when", rowStatus(c)));
    text.append(top);
    const sub = el("span", "chat-sub");
    if (!(c.chat === active && view === "chat") && drafts.has(placeOf(c.chat))) sub.append(el("span", "chat-draft", "Draft"));
    if (c.source === "terminal") sub.append(icon("Terminal", 11));
    const model = c.model ? c.model + (c.effort ? " " + effortTitle(c.effort) : "") : "";
    sub.append(el("span", "chat-machine", c.machine || computerName() || "This computer"));
    if (model) sub.append(el("span", "chat-model", "· " + model));
    text.append(sub);
    item.append(text);
    const close = el("button", "icon-btn close");
    close.append(icon("X", 14));
    close.title = c.source === "terminal" ? "Quit this chat in its terminal" : "Close this chat";
    close.onclick = (e) => { e.stopPropagation(); closing.add(c.chat); send({ type: "close", chat: c.chat }); };
    item.append(close);
    item.onclick = () => select(c.chat);
    item.ondblclick = () => startRename(c.chat, "side");
    item.onmouseenter = () => prefetch(c.chat);
    nav.append(item);
  }
  if (refocus && naming?.input.isConnected) naming.input.focus();
  if (!all.length) nav.append(el("div", "empty-list", "No chats yet."));
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=new_chat]")) b.classList.toggle("active", !!draft && view === "chat");
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=agents]")) b.classList.toggle("active", view === "agents");
  for (const b of document.querySelectorAll<HTMLElement>(".side-row[data-action=scheduled]")) b.classList.toggle("active", view === "scheduled");
}

// ---------------------------------------------------------------- History's search hits

let findInChat = "";  // a hit was opened: the words to bring into view once its transcript is drawn

/** A History search hit in an open chat: its transcript, with the newest message holding the words in view. */
function openHit(chat: string, query: string) {
  findInChat = query;
  const p = projects.find((x) => x.chat === chat);
  if (p) openScout(p.id); else select(chat);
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
  return paired?.name?.trim() || machine || hostOf(paired?.url);
}

function projectName(p: Json): string {
  return p.title || p.name || p.goal || "Project";
}

function hostOf(url?: string): string {
  try { return url ? new URL(url).hostname : ""; } catch { return ""; }
}

function isLocal(url?: string): boolean {
  return ["127.0.0.1", "localhost", "::1", "[::1]"].includes(hostOf(url));
}

/** A line over the chat when Vision and this app don't match, or a newer Vision is out. */
function drawNotice() {
  const box = $("notice");
  const local = isLocal(paired?.url);
  let text = "";
  let urgent = false;
  if (serverProtocol === null || serverProtocol < PROTOCOL) { text = `Vision on ${computerName() || "that computer"} is older than this app, so some things won't work.`; urgent = true; }
  else if (serverProtocol > PROTOCOL) { text = "This app is older than Vision: get the newest app so everything works."; urgent = true; }
  else if (updateHow) text = "A new version of Vision is out.";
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
  $("main").classList.toggle("is-scout", view === "scout");
  if (board) agents.draw($("agents"));
  const coming = view === "scheduled";
  $("scheduled").hidden = !coming;
  $("main").classList.toggle("is-scheduled", coming);
  if (coming) schedules.draw($("scheduled"));
}

/** A scout's header, when its page is on screen. */
function drawScout() {
  const p = view === "scout" ? scouts.project(scouts.current) : undefined;
  $("scout-head").hidden = !p;
  document.querySelector(".title-wrap")!.classList.toggle("hidden-for-scout", !!p);
  if (p) scouts.drawHead($("scout-head"), p);
}

let asked = false; // the system was asked for permission once (Settings › Notifications can ask again)

/** A notification, unless Settings › Notifications mutes its kind or it's quiet hours. */
async function notify(title: string, body: string, kind: notifications.Kind) {
  if (!notifications.allowed(kind)) return;
  let granted = false;
  try {
    granted = await isPermissionGranted();
    if (!granted && !asked) { asked = true; granted = (await requestPermission()) === "granted"; }
  } catch { granted = false; }
  if (granted) sendNotification({ title, body, ...notifications.sound() });
}

/** A chat's agents changed: its card, an agent's page and, when what stands on a row or the board may have (`all`), those. */
function crewChanged(chat: string, all = true) {
  agents.onCrew();
  if (chat === active) drawWorking();
  if (view === "agents") agents.redraw();
  if (!all) return;
  drawSidebar();
  drawBadge();
}

const crewAtWork = (c: Json): number => (c.crew ?? []).filter((a: Json) => a.state === "working").length;

function drawBadge() {
  invoke("set_tray_status", { text: agents.summary() }).catch(() => {});
  const c = agents.counts();
  const badge = $("agents-badge");
  const n = c.review || c.working;
  badge.hidden = !n;
  badge.textContent = String(n);
  badge.className = "pill " + (c.review ? "ready" : "busy");
  if (view === "agents") drawHeader();
}

function drawHeader() {
  $("usage-ring").hidden = view !== "chat" && view !== "scout";  // top right in a chat, a scout's too, as on the phone
  usage.followChat();  // another chat may run on another brain
  $("chat-title").title = "";
  $("chat-folder").classList.remove("head-folder");
  $("chat-folder").title = "";
  if (view === "scout") {
    const p = scouts.project(scouts.current);
    $("chat-title").textContent = p ? scouts.taskOf(p) : "";
    $("chat-folder").textContent = "";
    return;
  }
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
  const c = active ? chats.get(active) : undefined;
  const naming = renaming?.where === "head" && renaming.chat === c?.chat ? renaming.input : null;
  if (!naming) $("chat-title").textContent = c ? c.title || "New chat" : "";
  else if (naming.parentElement !== $("chat-title")) $("chat-title").replaceChildren(naming);
  $("chat-title").title = c && !draft && !naming ? "Double-click to rename" : "";
  // Its folder, as the new chat's chip named it: a folder icon and "Home" or the folder's name, the path on hover.
  const head = $("chat-folder");
  head.replaceChildren();
  if (c?.folder) {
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

function msgActions() {
  return {
    retry: retryFrom, readAloud: readAloudOn ? readAloud : undefined,
    // Runs the provider's login on the computer Vision is on (its browser opens there); a toast says how it went.
    signIn: (provider: string) => active && send({ type: "provider_login", chat: active, provider }),
    stopShell: () => active && send({ type: "shell_stop", chat: active }),
    event: (card: Json) => {
      const p = projects.find((x) => x.chat === active) ?? scouts.project(scouts.current);
      return p ? events.eventCard(card, { http, scout: p.id, name: scouts.nameOf(p) }) : null;
    },
    // Not in a scout's chat: its check-ins and reports don't make a plain chat.
    editable: (m: Msg) => { const r = rowAt.get(m); return !!r && !chats.get(r.chat)?.project && !projects.some((p) => p.chat === r.chat); },
    resend: resendEdited,
  };
}

/** Draw a chat's finished bubbles while the window is idle, so opening it later only has to place them.
 * Not a scout's: its notes and check-ins draw as cards of their own. */
function warm(chat: string) {
  if (projects.some((p) => p.chat === chat) || chats.get(chat)?.project) return;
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

function drawTranscript(jump: boolean) {
  agents.checkThreadOrigin(view, active);
  const box = $("transcript");
  const pinned = jump || stuck;
  const typing = box.contains(document.activeElement) ? document.activeElement as HTMLElement : null; // a message being edited
  box.replaceChildren();
  const list = active ? transcripts.get(active) ?? [] : [];
  const scout = view === "scout" ? scouts.project(scouts.current) : undefined;
  if (scout && active && transcripts.has(active) && !list.length) {
    const empty = el("div", "scout-empty");
    empty.append(el("h3", "", `${scouts.nameOf(scout)} is ready`),
      el("p", "dim", "It works on its goal in the background and reports back here."));
    box.append(empty);
  }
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
    box.append(node);
  });
  drawQueued();
  drawThreads();
  drawWorking();
  stuck = pinned;
  if (pinned) box.scrollTop = box.scrollHeight;
  follow.disconnect();
  follow.observe(box);
  for (const n of box.children) follow.observe(n);
  if (typing?.isConnected) typing.focus({ preventScroll: true });  // its drawn bubble was put back: so is the caret
  bringFoundIntoView();
  refreshFind();
}

let runningClock = 0; // ticks the running threads' times while any show

/** The time and tokens at the end of a running thread's row. */
function drawSpent(row: HTMLElement, t: Json) {
  const { text, title } = agents.spent(t), at = row.querySelector<HTMLElement>(".running-spent")!;
  const elapsed = t.queued ? "" : text.split(" · ")[0];
  if (at.textContent !== elapsed) at.textContent = elapsed;
  at.title = title;
}

const runningRows = new Map<string, HTMLElement>(); // "<scout>/<thread>" → its row, kept so an update only changes its words

/** Keep all active work in the dock, independently of transcript scroll. */
function drawThreads() {
  const p = view === "scout" ? scouts.project(scouts.current) : undefined;
  const box = $("dock");
  const list = p ? agents.runningIn(p.id) : [];
  const reviews = p ? agents.reviewsIn(p.id) : [];
  const recent = p ? agents.threadsOf(p.id).filter(t => t.landed && Date.now() / 1000 - t.landed < 5) : [];
  const total = list.length + reviews.length + recent.length;
  let wrap = box.querySelector<HTMLDetailsElement>(":scope > .running-threads:not(.jobs)");
  const keys = new Set(list.map((t) => `${p!.id}/${t.id}`));
  for (const k of runningRows.keys()) if (!keys.has(k)) runningRows.delete(k);
  clearInterval(runningClock);
  if (!total) { wrap?.remove(); return; }
  runningClock = window.setInterval(() => {
    if (recent.some(t => Date.now() / 1000 - t.landed >= 5)) { drawThreads(); return; }
    for (const t of list) {
      const row = runningRows.get(p!.id + "/" + t.id);
      if (row) drawSpent(row, t);
    }
  }, 1000);
  if (!wrap) {
    wrap = document.createElement("details");
    wrap.className = "running-threads";
    wrap.open = localStorage.getItem("threads-folded") !== "yes";
    wrap.ontoggle = () => localStorage.setItem("threads-folded", wrap!.open ? "no" : "yes");
    wrap.append(el("summary"), el("div", "running-list"));
    box.prepend(wrap);
  }
  const summary = wrap.querySelector("summary")!;
  summary.textContent = agents.disconnected() ? "Reconnecting…" : total + (total === 1 ? " thread" : " threads");
  const container = wrap.lastElementChild!;
  const rows = list.map((t) => {
    const k = `${p!.id}/${t.id}`;
    let row = runningRows.get(k);
    if (!row) {
      row = el("div", "running-row");
      const stop = el("button", "icon-btn running-stop");
      stop.append(icon("Square", 12));
      stop.title = "Stop it";
      stop.onclick = () => agents.stop(t);
      const open = el("button", "running-open");
      open.onclick = () => agents.openThread(t);
      open.append(el("span", "state"), el("span", "running-title"), el("span", "running-doing"), el("span", "running-spent"));
      row.append(open, stop);
      runningRows.set(k, row);
    }
    row.querySelector(".state")!.className = "state " + (t.queued ? "waiting" : "running");
    row.querySelector(".running-title")!.textContent = t.title || "Thread";
    row.querySelector(".running-doing")!.textContent = agents.doing(t);
    drawSpent(row, t);
    return row;
  });
  rows.push(...reviews.map(agents.reviewCard));
  for (const t of recent) {
    const merged = el("button", "running-open merged");
    merged.append(icon("Check", 15), el("span", "running-title", t.title), el("span", "", "Merged"));
    merged.onclick = () => agents.openThread(t);
    rows.push(merged);
  }
  if (rows.length !== container.children.length || rows.some((r, i) => container.children[i] !== r)) container.replaceChildren(...rows);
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
    m.append(el("div", "bubble", text));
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
  $("context-text").textContent = `${percent}%`;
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
  const scout = view === "scout" ? scouts.project(scouts.current) : undefined;
  $<HTMLTextAreaElement>("input").placeholder = draft ? "What should Vision work on?" : working ? "Queue a message"
    : scout ? agents.waitsForReview(scout) && agents.reviewsIn(scout.id).length ? "Ask about it, or say what to change…" : `Tell ${scouts.nameOf(scout)} what to do next…` : "Message Vision";
  // A new chat's folder is a chip in the composer's bar ("Home" for ~, else the folder's own name; the full path
  // on hover); an open chat's shows in the header and the + menu.
  $("folder-text").textContent = draft ? folderChip(draft.folder) : "";
  $("folder").title = draft?.folder ? `Works in ${draft.folder}. Click to choose another folder` : "Choose the folder this chat works in";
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

/** The "+" menu's Threads at once, in a scout's chat: a row that isn't a button, as its − and + are. */
function threadsItem(stepper: HTMLElement): HTMLElement {
  const row = el("div", "menu-item round-item fixed threads-item"), ic = el("span", "round-ic");
  ic.append(icon("Layers", 17));
  row.append(ic, el("span", "menu-text", "Threads at once"), stepper);
  return row;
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
  const threads = !draft && c?.project ? scouts.liveThreads(c.project) : null;
  if (threads) box.append(threadsItem(threads));
  popover(plus, box, 300, "left");
}

/** What goes with the next message, above the text as on the phone: pictures as thumbnails, other files as a
 * card with their name and kind, each with a round ✕ on its corner. */
function drawAttachments() {
  const box = $("attachments");
  box.hidden = !unsent.files.length;
  box.replaceChildren();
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
  if (!pop.hidden && !reducedMotion()) {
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

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A menu above (or below) the button that opened it, blooming out of that button. */
function popover(anchor: HTMLElement, content: HTMLElement, width = 320, align: "left" | "right" = "left") {
  const pop = $("popover");
  if (popAnchor !== anchor) popAnchor?.classList.remove("open");
  popAnchor = anchor;
  anchor.classList.add("open");
  pop.replaceChildren(content);
  pop.scrollTop = 0;
  pop.classList.remove("bloom");
  // From the composer's buttons it opens above the composer, not over its top edge.
  const box = anchor.closest("#composer");
  const gap = box ? anchor.getBoundingClientRect().top - box.getBoundingClientRect().top + 8 : 8;
  placeFixed(pop, anchor, { width, align, gap });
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
}

/**
 * A model and effort menu by `anchor`: `data` is what /models or /defaults answers, `levels` the efforts a
 * model offers, and `pick` gets each choice (with its label) as it is made. Under the tabs each provider names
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
  // Every change of height goes through here: the menu eases from the height it has on screen (mid-ease too,
  // when tabs are clicked quickly) to the one its new content wants, and only the last change ends the ease.
  let eased = 0;
  const ease = (change: () => void) => {
    const from = box.offsetHeight;
    clearTimeout(eased);
    box.classList.remove("easing");
    box.style.height = "";
    change();
    const to = box.offsetHeight;
    if (reducedMotion() || Math.abs(to - from) <= 1) return;
    box.style.height = `${from}px`;
    void box.offsetHeight;
    box.classList.add("easing");
    box.style.height = `${to}px`;
    eased = window.setTimeout(() => { box.classList.remove("easing"); box.style.height = ""; }, 340);
  };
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
    text.append(el("span", "", a.label));
    if (a.plan) text.append(el("span", "menu-sub", a.plan));
    row.append(ic, text);
    if (open) {
      row.append(icon("ChevronRight", 14));
      row.onclick = (ev) => { ev.stopPropagation(); showLogins(tab, row); };
    }
    return row;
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
      text.append(el("span", "", a.label));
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
  // One provider at a time, as on the phone: tabs on top with a marker that slides between them, the shown
  // provider's models under them, and the popup easing to each list's height. Picking a tab picks no model.
  // Only the models scroll: the tabs and the effort slider stay put above and below them.
  const tabs: Json[] = (data.tabs ?? []).filter((t: Json) => t.models?.length);
  const lists = el("div", "model-lists");
  const listOf: HTMLElement[] = [];
  const tabBtns: HTMLElement[] = [];
  const bar = el("div", "provider-tabs");
  const marker = el("span", "tab-marker");
  bar.append(marker);
  let shown = Math.max(0, tabs.findIndex((t) => t.models.some((m: Json) => m.id === model)));
  const placeMarker = () => {
    const b = tabBtns[shown];
    if (!b) return;
    marker.style.left = `${b.offsetLeft}px`;
    marker.style.width = `${b.offsetWidth}px`;
    b.scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  const show = (i: number) => {
    if (i === shown) return;
    const dir = i > shown ? "from-right" : "from-left";
    const list = listOf[i];
    ease(() => {
      listOf[shown].hidden = true;
      tabBtns[shown].classList.remove("on");
      shown = i;
      tabBtns[i].classList.add("on");
      list.hidden = false;
      lists.scrollTop = 0;
    });
    list.classList.remove("from-right", "from-left");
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
    for (const m of tab.models ?? []) {
      const b = el("button", "menu-item model-item" + (m.id === model ? " on" : ""));
      const text = el("span", "menu-text");
      text.append(el("span", "", m.label));
      if (m.description) text.append(el("span", "menu-sub", m.description));
      b.append(text, icon("Check", 16));
      b.onclick = async (ev) => {
        ev.stopPropagation();
        if (m.id === model) return;
        model = m.id;
        box.querySelectorAll(".model-item").forEach((x) => x.classList.remove("on"));
        b.classList.add("on");
        try {
          const next = await levels(m.id);
          if (model !== m.id) return;  // another was picked meanwhile: its own answer counts
          lastEfforts = next.efforts ?? [];
          if (!lastEfforts.some((e) => e.id === effort)) effort = next.effort ?? lastEfforts[0]?.id ?? effort;
          ease(() => drawEfforts(lastEfforts));
        } catch { if (model !== m.id) return; /* keep the old levels */ }
        apply();
      };
      list.append(b);
    }
  };
  tabs.forEach((tab, i) => {
    const t = el("button", "provider-tab" + (i === shown ? " on" : ""), tab.tab);
    t.onclick = (ev) => { ev.stopPropagation(); show(i); };
    bar.append(t);
    tabBtns.push(t);
    const list = el("div", "model-list");
    list.hidden = i !== shown;
    // Left on, the slide would play again whenever the list is put back (from the logins) or copied (closing).
    list.onanimationend = (ev) => { if (ev.target === list) list.classList.remove("from-right", "from-left"); };
    fill(tab, list);
    lists.append(list);
    listOf.push(list);
  });
  if (tabs.length > 1) box.append(bar);
  box.append(lists);
  box.append(efforts);
  drawEfforts(lastEfforts);
  box.classList.add("model-menu");
  popover(anchor, box, 360, anchor.id === "model" ? "right" : "left");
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
  });
}

async function openFolders(path = "", anchor = $("folder")) {
  if (!draft) return;
  folderMenu(anchor, draft.workdir, (p, label) => {
    if (draft) { draft.workdir = p; draft.folder = label; }
    drawDock();
    drawWelcome();
  }, path);
}

/** A folder menu by `anchor`: recent folders, then this one's subfolders; `pick` gets the one chosen. */
async function folderMenu(anchor: HTMLElement, current: string, pick: (path: string, label: string) => void, path = "") {
  let data: Json;
  try { data = await http("GET", "folders", path ? { path } : undefined); } catch (e) { toast(String(e)); return; }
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
  if (data.parent) item("Folder", "..", () => folderMenu(anchor, current, pick, data.parent));
  for (const f of (data.folders ?? []).slice(0, 200)) item("Folder", f.name, () => folderMenu(anchor, current, pick, f.path), "", "ChevronRight");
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
      audio.onerror = () => fail(new Error("This computer couldn't play it."));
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

const pictures = new Map<string, Promise<string>>(); // path on the Vision computer → blob URL

setPictureLoader((path) => {
  if (!pictures.has(path)) {
    pictures.set(path, invoke<ArrayBuffer>("fetch_bytes", { path: "image", query: { path } })
      .then((bytes) => URL.createObjectURL(new Blob([bytes])))
      .catch(() => { pictures.delete(path); return ""; }));
  }
  return pictures.get(path)!;
});

const fileName = (path: string) => path.split(/[\\/]/).pop() ?? path;

/** A sent video's first frame, which the server cut when it was uploaded. */
function poster(path: string): Promise<string> {
  const key = `poster:${path}`;
  if (!pictures.has(key)) {
    pictures.set(key, invoke<ArrayBuffer>("fetch_bytes", { path: `uploads/${encodeURIComponent(fileName(path))}` })
      .then((bytes) => URL.createObjectURL(new Blob([bytes])))
      .catch(() => { pictures.delete(key); return ""; }));
  }
  return pictures.get(key)!;
}

let playing = ""; // the open video's blob URL: let go when the viewer closes, as a clip can be 100 MB
let viewing = 0; // which opening of the viewer this is, for a video that arrives after it was closed

function closeViewer() {
  const view = $("viewer");
  viewing++;
  view.hidden = true;
  view.querySelector("video")?.pause();
  view.replaceChildren();
  if (playing) URL.revokeObjectURL(playing);
  playing = "";
}

setVideoPlayer(poster, async (path) => {
  closeViewer();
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
      if (converted) return failed("This computer can't play this video's format.");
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

setPictureViewer((src, caption) => {
  closeViewer();
  const view = $("viewer");
  const img = el("img") as HTMLImageElement;
  img.src = src;
  view.append(img);
  if (caption) view.append(el("div", "viewer-caption", caption));
  view.hidden = false;
});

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
  $("pair-close").hidden = !sheet && !!paired;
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
  if (!paired) firstRun(); // the first run's "connect elsewhere", backed out of
}

async function connect(url: string, token: string, name: string) {
  try {
    await pairWith(url, token, name);
  } catch (e) {
    showPairing(String(e));
  }
}

/** Pair and start over on it; a pasted `vision pair` code in `url` brings its own key and name. Throws. */
async function pairWith(url: string, token: string, name = "") {
  const pasted = url.trim().startsWith("{") ? safeJson(url) : null;
  if (pasted) { url = pasted.url ?? ""; token = pasted.token ?? ""; name = pasted.name ?? ""; }
  await invoke("pair", { url, token, name });
  await cameOnline();
}

/** Saved computers, without keys; `current` is the one this window talks to. */
interface Computer { url: string; name: string; current: boolean }

/** Talk to another saved computer: its chats, scouts and settings take the window's place. */
async function switchComputer(url: string) {
  if (url === paired?.url) return;
  try {
    await invoke("switch_computer", { url });
    await cameOnline();
  } catch (e) {
    toast(`Couldn't switch: ${e}`);
  }
}

/** Forget a saved computer (the current one when no `url`). Losing the current one moves to the next saved,
 *  else asks for one. */
async function forgetComputer(url?: string) {
  const wasCurrent = !url || url === paired?.url;
  const gone = url ?? paired?.url;
  await invoke("forget", { url: url ?? null });
  if (gone) { drafts.dropComputer(gone); unread.dropComputer(gone); }
  if (wasCurrent) unsentAt = ""; // what the composer holds went with it
  if (!wasCurrent) { drawComputers(); return; }
  const next = (await invoke<Computer[]>("computers"))[0];
  if (next) { await invoke("switch_computer", { url: next.url }); await cameOnline(); return; }
  forgetAll();
  paired = null;
  settings.closeSettings();  // nothing left to set
  $("app").hidden = true;
  showPairing();
}

/** What one computer showed goes, before another's comes in. */
function forgetAll() {
  usage.forget();
  chats.clear(); transcripts.clear(); questions.clear(); projects = []; active = null; draft = null; machine = ""; lastDefaults = { modelLabel: "" }; startAccounts = {};
}

/** Just connected (paired, switched or forgotten into another): start the window over on it. */
async function cameOnline() {
  forgetAll();
  paired = await invoke<{ url: string; name: string } | null>("saved");
  syncComposer(); // its chats may have come in before its address did
  $("pair").hidden = true;
  showApp();
  drawComputers();
  settings.refresh("computer");  // Settings stays open over a switch, an add or a removal: show the list as it is now
}

/** The sidebar's footer names the computer; with several saved, a little chevron says it switches. */
async function drawComputers() {
  const all = await invoke<Computer[]>("computers").catch(() => [] as Computer[]);
  $("computer").classList.toggle("several", all.length > 1);
}

/** The footer's menu: every saved computer to switch to, then add another or manage them. */
async function computerMenu(anchor: HTMLElement) {
  const all = await invoke<Computer[]>("computers").catch(() => [] as Computer[]);
  const box = el("div", "menu");
  box.append(el("div", "menu-label", "Computers"));
  for (const c of all) {
    const b = el("button", "menu-item" + (c.current ? " on" : ""));
    const text = el("span", "menu-text");
    text.append(el("span", "", (c.current ? computerName() : c.name) || placeName(c.url)), el("span", "dim small menu-sub", placeName(c.url)));
    b.append(icon("Monitor", 15), text);
    if (c.current) b.append(icon("Check", 14));
    b.onclick = (e) => { e.stopPropagation(); closePopover(); switchComputer(c.url); };
    box.append(b);
  }
  const add = el("button", "menu-item");
  add.append(icon("Plus", 15), el("span", "menu-text", "Add a computer…"));
  add.onclick = (e) => { e.stopPropagation(); closePopover(); settings.addComputer(); };
  const manage = el("button", "menu-item");
  manage.append(icon("Settings", 15), el("span", "menu-text", "Manage computers…"));
  manage.onclick = (e) => { e.stopPropagation(); closePopover(); settings.open("computer"); };
  box.append(add, manage);
  popover(anchor, box, 280);
}

/** Where a computer is, in words: "This computer" for one on this machine, else its host name. */
function placeName(url: string): string {
  return isLocal(url) ? "This computer" : hostOf(url) || url;
}

/** On launch: the computer this window was last connected to, else a Vision running right here. */
async function start() {
  paired = await invoke<{ url: string; name: string } | null>("saved");
  if (paired && (await invoke<boolean>("resume"))) { showApp(); drawComputers(); return; }
  const local = await invoke<Json | null>("local_vision");
  if (local) { await connect(local.url, local.token, ""); return; }
  firstRun();
}

/** The key was refused. A Vision on this computer may have a new one: take it once, quietly. */
async function refused(detail: string) {
  const local = await invoke<Json | null>("local_vision");
  if (local && isLocal(paired?.url) && !repairedLocal) {
    repairedLocal = true;
    await connect(local.url, local.token, "");
    return;
  }
  showPairing(detail);
}

function safeJson(text: string): Json | null {
  try { return JSON.parse(text); } catch { return null; }
}

function showApp() {
  $("app").hidden = false;
  drawAll();
}

const CONN_TEXT: Record<string, string> = {
  online: "Connected", connecting: "Connecting…", offline: "Can't reach it", refused: "Key refused", error: "Bad address",
};

function setConnection(state: string, detail: string) {
  $("conn").className = `conn ${state}`;
  const where = isLocal(paired?.url) ? "This computer" : hostOf(paired?.url);
  $("conn-text").textContent = state === "online" ? where : CONN_TEXT[state] ?? state;
  $("computer").title = detail || `${where} · switch computer`;
  if (state === "online") repairedLocal = false;
  agents.setOffline(state !== "online");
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
  const collapsed = document.documentElement.classList.toggle("collapsed");
  localStorage.setItem("sidebar", collapsed ? "hidden" : "shown");
}

/** What a menu item or toolbar button does, by its id. */
function act(action: string) {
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
      const c = active && !draft && view !== "agents" ? chats.get(active) : undefined;  // on a scout's page, its chat
      if (!c) toast("Open a chat first.");
      else if (c.source === "terminal") toast("That chat is already open in a terminal.");
      else send({ type: "open_terminal", chat: c.chat });  // the server says how it went, as a toast
      break;
    }
    case "settings": settings.open(); break;
    case "agents": view = "agents"; scouts.setCurrent(null); drawAll(); agents.loadAll(); break;
    case "new_scout": scouts.openNew(); break;
    case "scheduled": view = "scheduled"; scouts.setCurrent(null); drawAll(); schedules.load(); break;
    case "usage": usage.open(); break;
  }
}

// ---------------------------------------------------------------- settings

/** Tell the computer whether voice mode is open here, so it keeps the voice loaded between the call's turns. */
function syncVoiceMode() {
  const open = call.on();
  if (!voiceModeFrames || open === voiceModeSent) return;
  voiceModeSent = open;
  send(open ? { type: "voice_mode", on: true, ears: true } : { type: "voice_mode", on: false });
}

settings.setHost({
  http, toast, modelMenu, speak: playLine, modelLabel, showPairing, applyAppearance: () => applyAppearance(),
  paired: () => paired,
  local: () => isLocal(paired?.url),
  machine: () => computerName(),
  renameComputer: async (url, name) => {
    await invoke("rename_computer", { url, name });
    if (paired && paired.url === url) paired = { ...paired, name: name.trim() };
    drawSidebar();
    drawHeader();
  },
  computerKey: (url) => invoke<string | null>("saved_key", { url }),
  computers: () => invoke<Computer[]>("computers"),
  switchComputer,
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
  defaultsChanged: () => { if (draft && !$<HTMLTextAreaElement>("input").value.trim()) { draft.workdir = ""; startDraft(); } },
  folderMenu: (anchor, current, pick) => folderMenu(anchor, current, pick),
  serverUpdate: () => updateHow ?? (serverProtocol === null || serverProtocol < PROTOCOL ? "vision upgrade" : null),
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
    transcripts.get(active)?.push({ ...blank("user", text), images });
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
  sendText(text, images);
  input.value = "";
  unsent.files = [];
  grow(input);
  drawAttachments();
}

/** A /goal: the composer turns teal while one is typed or under way, and a strip over it says which turn it's on. */
function drawGoal() {
  const c = active && !draft ? chats.get(active) : undefined;
  const goal = c?.goal;
  const typed = goalOn && !c?.project && /^\s*\/goal(\s|$)/i.test($<HTMLTextAreaElement>("input").value);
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

scouts.setHost({
  http, toast, projects: () => projects,
  chatOf: (p) => (p.chat ? chats.get(p.chat) : undefined),
  open: (pid, p) => {
    if (p && !projects.some((x) => x.id === p.id)) projects = [...projects, p]; // before its `project` frame
    openScout(pid);
  },
  pickFolder: (anchor, pick) => folderMenu(anchor, "", pick),
  showBoard: () => act("agents"),
  address: () => (paired?.url ?? "").replace(/\/+$/, ""),
  changed: () => { drawSidebar(); drawScout(); },
});
agents.onRedraw(() => { drawSidebar(); if (view === "scout") { drawScout(); drawThreads(); drawDock(); } });

agents.setHost({
  origin: () => [view, active],
  http, toast, projectName, projects: () => projects, chats: () => [...chats.values()],
  openChat: (chat) => { if (chats.has(chat)) select(chat); else { active = chat; view = "chat"; } },
  changed: () => { drawBadge(); drawWorking(); },
  notify,
});

schedules.setHost({
  http, toast, active: () => active,
  chats: () => {
    const scoutChats = new Set(projects.map((p) => p.chat));
    return [...chats.values()].filter((c) => !scoutChats.has(c.chat) && !c.project).sort((a, b) => (b.updated ?? 0) - (a.updated ?? 0));
  },
  openChat: (chat) => { if (chats.has(chat)) select(chat); else { active = chat; view = "chat"; } },
  changed: () => { if (view === "scheduled") drawHeader(); },
});

usage.setHost({
  http, chat: () => (view === "chat" || view === "scout" ? active : null),
  provider: () => (draft ? draft.provider ?? null : active ? chats.get(active)?.provider ?? null : null),
  account: (provider) => {
    const c = !draft && active ? chats.get(active) : null;
    return (c?.provider === provider ? c.account?.id : draft?.accounts?.[provider]) ?? startAccounts[provider] ?? null;
  },
});
history.setHost({
  http, openHit, scoutName: (chat) => { const p = projects.find((x) => x.chat === chat); return p ? scouts.taskOf(p) : null; },
  title: (chat) => (chats.has(chat) ? chats.get(chat)!.title || "New chat" : null),
  resume: (id, provider) => { resuming = true; send({ type: "resume", session_id: id, ...(provider ? { provider } : {}) }); },
});

let hasTray = false;
if ((window as any).SCENES) (window as any).__buddy = buddy; // the screenshot harness draws every mood with it

window.addEventListener("DOMContentLoaded", async () => {
  placeIcons();
  applyAppearance(await invoke<Json>("appearance"));
  hasTray = await invoke<boolean>("set_keep_in_tray", { on: localStorage.getItem("keep-in-tray") !== "off" }).catch(() => false);
  await setupInit({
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
  await listen<string>("menu", (e) => act(e.payload));
  await listen<Json>("frame", (e) => handle(e.payload));
  await listen<Json>("connection", (e) => {
    const { state, detail } = e.payload;
    setConnection(state, detail);
    if (state === "refused") refused(detail);
  });

  for (const b of document.querySelectorAll<HTMLElement>("[data-action]")) b.onclick = () => act(b.dataset.action!);
  initFind({ chat: () => active, scrolled: () => { stuck = nearBottom($("transcript")); } });
  initWorking({
    chat: () => (active && !draft && (view === "chat" || view === "scout") ? chats.get(active) : undefined),
    agents: (chat) => ranAgents.get(chat) ?? (chats.get(chat)?.busy ? turnAgents(chat) : []),
    send, say: (text) => sendText(text, []),
  });
  initCompact({ chat: () => (active && !draft ? chats.get(active) : undefined), send, popover, closePopover });
  $("computer").onclick = () => computerMenu($("computer"));
  $("viewer").onclick = closeViewer;
  $("settings").onclick = (e) => { if (e.target === $("settings")) $("settings").hidden = true; };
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
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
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
  $("folder").onclick = (e) => { e.stopPropagation(); if (draft) openFolders(); };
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

  // ⌘+ / ⌘− / ⌘0 zoom the whole window, and the level is kept between launches.
  let zoom = Number(localStorage.getItem("zoom")) || 1;
  // CSS zoom re-lays the page out at the new size, so text stays crisp; the webview's own setZoom scales
  // the rendered bitmap and leaves every glyph soft at anything but 1.
  const applyZoom = () => {
    const root = document.documentElement.style;
    root.zoom = zoom === 1 ? "" : String(zoom);
    if (zoom === 1) root.removeProperty("--zoom"); else root.setProperty("--zoom", String(zoom));
    localStorage.setItem("zoom", String(zoom));
  };
  if (zoom !== 1) applyZoom();
  window.addEventListener("keydown", (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
    const step = e.key === "=" || e.key === "+" ? 1 : e.key === "-" || e.key === "_" ? -1 : e.key === "0" ? 0 : null;
    if (step === null) return;
    e.preventDefault();
    zoom = step === 0 ? 1 : Math.min(2, Math.max(0.6, Math.round((zoom + step * 0.1) * 10) / 10));
    applyZoom();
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
  let dragDepth = 0;
  const main = $("main");
  main.addEventListener("dragenter", (e) => { if (e.dataTransfer?.types.includes("Files")) { dragDepth++; $("drop").hidden = false; } });
  main.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("drop").hidden = true; } });
  main.addEventListener("dragover", (e) => e.preventDefault());
  main.addEventListener("drop", (e) => {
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
    files.follow(a, { toast, here: () => isLocal(paired?.url), computer: computerName, folder: () => chats.get(active ?? "")?.workdir ?? draft?.workdir ?? "" });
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
  window.addEventListener("resize", closePopover);
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    if (!$("viewer").hidden) closeViewer();
    else if (!$("pair").hidden && paired) hidePairing();  // over Settings when adding a computer: it goes first
    else if (!$("settings").hidden && $("popover").hidden) $("settings").hidden = true;
    else if (!$("popover").hidden) closePopover();
    else act("stop");
  });

  await start();
  installKind = await invoke<string>("install_kind").catch(() => "dev");
  checkAppUpdate();
  setInterval(checkAppUpdate, 6 * 3600 * 1000);
});
