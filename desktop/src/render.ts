// Drawing a conversation: messages, markdown with highlighted code, and the tool and subagent cards that
// sit in a reply where they ran (each frame's `at` is how far into the reply's text it started).

import { marked } from "marked";
import DOMPurify from "dompurify";
import hljs from "highlight.js/lib/common";
import { icon, IconName } from "./icons";
import { copyText, isDesktop } from "./platform";
import { forget, reword, ring, say, swapIcon } from "./motion";

export type Json = Record<string, any>;

export interface Hunk { old: number; new: number; lines: string[] }
export interface Tool {
  id: string; name: string; detail: string; done: boolean; isError: boolean;
  output: string; input: [string, string][]; diff: Hunk[]; at?: number;
}
/** A workflow as its agents know it: `id` stops the lot, `run` is what a resume names. */
export interface Flow { id: string; name: string; run: string; canStop: boolean }
export interface Agent {
  id: string; kind: string; label: string; done: boolean; failed: boolean; tools: number; model: string;
  prompt: string; summary: string; steps: { tool: string; detail: string }[]; at?: number; canStop?: boolean;
  cutOff: boolean; started: number; durationMs: number; // stopped before it finished; when it began (epoch seconds, 0 unknown); how long it took
  flow?: Flow; replaced: boolean;   // the workflow it belongs to; its workflow was resumed since, so another row carries on
}
export interface Msg {
  role: "user" | "assistant" | "note" | "shell";
  text: string;
  streaming?: boolean;
  resting?: boolean;        // still open, but the reply is finished: only background work keeps it so. Reads as finished
  status?: string;
  error?: string;
  login?: string;           // the error is that this provider isn't signed in: offer to sign in
  durationMs?: number;
  tools: Tool[];
  agents: Agent[];
  cards?: Json[];           // Conductor's: the jobs and questions this reply was about (conductor.ts)
  updates?: Json[];         // a note that says how its jobs go: each {agent, chat, place, title, text, at, kind}
  agentsAside?: boolean;    // its turn still runs, so its agents show in the working card (working.ts) and not here
  from?: number;            // the part of a running reply after a message sent into it: how many characters came before
  images?: string[];
  picked?: string[];        // what the user pointed at in the live preview, as its chips name it (preview.ts)
  shellRunning?: boolean;   // a `!` command: still running,
  shellOutput?: string;     // what it printed (the end of it),
  shellCode?: number | null; // and how it exited (null: stopped)
}

/** What a reply's buttons do (main.ts owns the chat they act on). */
export interface MsgActions {
  retry?: (m: Msg) => void;
  signIn?: (provider: string) => void;
  readAloud?: (m: Msg) => void;
  stopShell?: () => void;
  editable?: (m: Msg) => boolean;          // a sent message that can be edited and sent again…
  resend?: (m: Msg, text: string) => void; // …as a new chat branched from it
  card?: (item: Json) => HTMLElement;      // one of Conductor's cards, under the reply it belongs to
  updates?: (list: Json[]) => HTMLElement; // how its jobs go, as they said themselves
}

export const el = (tag: string, cls = "", text = "") => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text) node.textContent = text;
  return node;
};

/** Put `nodes` in `box`, touching nothing already in its place: a node that is moved loses its hover and its focus. */
export function setNodes(box: HTMLElement, nodes: Node[]) {
  nodes.forEach((n, i) => { if (box.childNodes[i] !== n) box.insertBefore(n, box.childNodes[i] ?? null); });
  while (box.childNodes.length > nodes.length) box.lastChild!.remove();
}

/**
 * Shows a fixed menu by `anchor`, on the `prefer`red side unless the other has more room, never wider or
 * taller than the window leaves. Under the ⌘+/⌘− zoom, getBoundingClientRect and the left/top a box is
 * given can be in different px depending on the engine, so the ratio is measured off the box itself and
 * everything is worked out in the box's own px (the window's size taken from the body, which fills it).
 */
export function placeFixed(box: HTMLElement, anchor: HTMLElement,
  o: { width: number; align?: "left" | "right"; prefer?: "above" | "below"; gap?: number; maxHeight?: number }) {
  const { align = "left", prefer = "above", gap = 8, maxHeight = 460 } = o;
  box.style.width = `${o.width}px`;
  box.hidden = false;
  const k = box.getBoundingClientRect().width / box.offsetWidth || 1;
  const win = document.body.getBoundingClientRect(), r = anchor.getBoundingClientRect();
  const W = win.width / k, H = win.height / k;
  const a = { top: r.top / k, bottom: r.bottom / k, left: r.left / k, right: r.right / k };
  const w = Math.min(o.width, W - 16);
  const above = a.top - 16, below = H - a.bottom - 16;
  box.style.width = `${w}px`;
  box.style.maxHeight = `${Math.min(maxHeight, Math.max(above, below))}px`;
  const h = box.offsetHeight;
  const left = Math.min(Math.max(8, align === "left" ? a.left : a.right - w), W - w - 8);
  const up = prefer === "above" ? h <= above || above >= below : !(h <= below || below >= above);
  box.style.left = `${left}px`;
  // Opening upward it hangs from its bottom edge, so content that grows or shrinks later (a tab switched
  // in the model menu) keeps it sitting by the anchor instead of floating off.
  box.style.top = up ? "auto" : `${a.bottom + gap}px`;
  box.style.bottom = up ? `${H - (a.top - gap)}px` : "auto";
}

export function toolOf(t: Json): Tool {
  return {
    id: t.id ?? "", name: t.name ?? "", detail: t.detail ?? "", done: t.done ?? true, isError: !!t.is_error,
    output: t.output ?? "", input: Array.isArray(t.input) ? t.input.filter((p: unknown) => Array.isArray(p) && p.length === 2) : [],
    diff: Array.isArray(t.diff) ? t.diff : [], at: typeof t.at === "number" ? t.at : undefined,
  };
}

/** A tool frame folded into the row it updates: fields it leaves out keep their value. */
export function updateTool(t: Tool, ev: Json) {
  const n = toolOf(ev);
  t.name = n.name || t.name;
  t.detail = n.detail || t.detail;
  t.done = ev.done ?? t.done;
  t.isError = ev.is_error ?? t.isError;
  if (ev.output !== undefined) t.output = n.output;
  if (ev.input !== undefined) t.input = n.input;
  if (ev.diff !== undefined) t.diff = n.diff;
  if (t.at === undefined) t.at = n.at;
}

export function agentOf(a: Json): Agent {
  return {
    id: a.id ?? "", kind: a.kind ?? "agent", label: a.label ?? "", done: !!a.done, failed: !!a.failed,
    tools: a.tools ?? 0, model: a.model ?? "", prompt: a.prompt ?? "", summary: a.summary ?? "",
    steps: Array.isArray(a.steps) ? a.steps : [], at: typeof a.at === "number" ? a.at : undefined, canStop: !!a.can_stop,
    cutOff: !!a.cut_off, started: a.started ?? 0, durationMs: a.duration_ms ?? 0,
    flow: a.flow ? { id: a.flow.id ?? "", name: a.flow.name ?? "", run: a.flow.run ?? "", canStop: !!a.flow.can_stop } : undefined, replaced: !!a.replaced,
  };
}

export function updateAgent(a: Agent, ev: Json) {
  const n = agentOf(ev);
  Object.assign(a, { ...n, at: a.at ?? n.at, started: n.started || a.started, label: n.label || a.label, prompt: n.prompt || a.prompt });
}

// ---------------------------------------------------------------- pictures

/** Draws a picture that lives on the Vision computer: main.ts fetches it (GET /image) into a blob URL. */
export let loadPicture: (path: string) => Promise<string> = async () => "";
export function setPictureLoader(load: (path: string) => Promise<string>) {
  loadPicture = load;
}
/** Opens a picture full size (main.ts's viewer), growing out of `from`, the one clicked. */
export let showPicture: (src: string, caption: string, from?: HTMLElement) => void = () => {};
export function setPictureViewer(show: typeof showPicture) {
  showPicture = show;
}
/** A sent video's first frame as a blob URL ("" when there is none), and playing it full size. */
let loadPoster: (path: string) => Promise<string> = async () => "";
let playVideo: (path: string) => void = () => {};
export function setVideoPlayer(poster: (path: string) => Promise<string>, play: (path: string) => void) {
  loadPoster = poster;
  playVideo = play;
}

/** The play mark over a video's first frame. */
export function playMark(size: number): HTMLElement {
  const mark = el("span", "play-mark");
  mark.append(icon("Play", size));
  return mark;
}

/** A sent video: its first frame with a play mark; a click plays it. */
function sentVideo(path: string): HTMLElement {
  const tile = el("button", "sent-picture sent-video") as HTMLButtonElement;
  tile.type = "button";
  tile.title = "Play video";
  tile.append(playMark(16));
  loadPoster(path).then((src) => {
    if (!src) return;
    const img = el("img") as HTMLImageElement;
    img.src = src;
    img.alt = "";
    tile.prepend(img);
  });
  tile.onclick = () => playVideo(path);
  return tile;
}

function picture(path: string, caption = "", cls = "picture"): HTMLElement {
  const img = el("img", cls) as HTMLImageElement;
  img.alt = caption;
  img.title = caption || (path.split("/").pop() ?? "");
  loadPicture(path).then((src) => { if (src) img.src = src; else img.classList.add("missing"); });
  img.onclick = () => img.src && showPicture(img.src, caption, img);
  return img;
}

/** A local path rather than a web address: a picture on the Vision computer (`/x`, `~/x`, `C:\x`, `C:/x`). */
const isLocal = (src: string) => /^(\/|~[\\/]|[A-Za-z]:[\\/])/.test(src);

// DOMPurify reads `C:/x` as a URL with an unknown `c:` scheme and drops it: keep it on pictures, and on links,
// which `markdown` turns into file links before anything can follow them. The same for a link's `file:///C:/x`.
DOMPurify.addHook("uponSanitizeAttribute", (node, data) => {
  const drive = /^[A-Za-z]:(\\|\/|%5C)/i.test(data.attrValue);
  if (drive && node.nodeName === "IMG" && data.attrName === "src") data.forceKeepAttr = true;
  if (node.nodeName === "A" && data.attrName === "href" && (drive || /^file:\/\/\//i.test(data.attrValue))) data.forceKeepAttr = true;
});

/** A link's address as written, its %20s read (a stray % is left as it is). */
function unescaped(href: string): string {
  try { return decodeURI(href).replace(/%23/g, "#"); } catch { return href; }
}

// ---------------------------------------------------------------- markdown

/** `live`: text still streaming in, drawn again every frame. Its finished blocks are kept (see `settled`). */
export function markdown(text: string, live = false): HTMLElement {
  const body = el("div", "md");
  if (live) {
    const cut = settledEnd(text);
    if (cut > 0) {
      body.append(...settled(text.slice(0, cut)));
      body.append(...render(text.slice(cut)).childNodes);
      return body;
    }
  }
  return render(text, body);
}

function render(text: string, body = el("div", "md")): HTMLElement {
  body.innerHTML = DOMPurify.sanitize(marked.parse(text, { async: false, gfm: true, breaks: false }) as string);
  for (const pre of body.querySelectorAll("pre")) decorateCode(pre);
  for (const img of body.querySelectorAll("img")) {
    const src = img.getAttribute("src") ?? "";
    if (isLocal(decodeURI(src))) img.replaceWith(picture(decodeURI(src), img.alt));
    else img.onclick = () => showPicture(img.src, img.alt, img);
  }
  // A link to a file: files.ts opens it. One without a scheme is a path too, from the folder the chat works in.
  for (const a of body.querySelectorAll<HTMLAnchorElement>("a[href]")) {
    const href = unescaped(a.getAttribute("href")!);
    if (/^(#|\/\/|\\\\)/.test(href) || (/^[a-z][a-z\d+.-]+:/i.test(href) && !/^file:\/\/\//i.test(href))) continue;
    a.dataset.file = href;
    a.setAttribute("href", "#");
    a.title = href;
  }
  return body;
}

/** Where a streaming reply's finished blocks end: after its last blank line outside a code fence (0: none yet). */
function settledEnd(text: string): number {
  let fence = "", end = 0, at = 0;
  for (const line of text.split("\n")) {
    const next = at + line.length + 1;
    const f = line.match(/^ {0,3}(`{3,}|~{3,})/)?.[1];
    if (f && !fence) fence = f[0].repeat(f.length);
    else if (f && fence && f[0] === fence[0] && f.length >= fence.length && !line.trim().slice(f.length)) fence = "";
    else if (!fence && !line.trim() && next <= text.length) end = next;
    at = next;
  }
  return end;
}

/** A streaming reply's finished blocks, parsed once and kept while it streams: parsing (and colouring the code
 * of) the whole reply again on every frame cost more the longer it grew. The nodes move into each new drawing
 * of the bubble; the finished reply is drawn afresh from its whole text. */
const kept = new Map<string, Node[]>();
function settled(text: string): Node[] {
  let nodes = kept.get(text);
  if (!nodes) {
    nodes = [...render(text).childNodes];
    kept.set(text, nodes);
    if (kept.size > 8) kept.delete(kept.keys().next().value!);
  }
  return nodes;
}

/** What the server appends to a sent message for its attachments (vision/server.py with_attachments). */
const ATTACHED = /^\[Attached (image|file|video): (.+)\]$/;
const ATTACH_NOISE = /^(\[(Video length|Frame |Video audio)[^\]]*\]|(Look at|Watch|Read) the attached .+\.)$/;

/** What the window appends for what the user pointed at in the live preview, or for what the page reported (preview.ts). */
const PICKED = /^\[(Picked|Errors) in the live preview[^:]*: (.+)\]$/;

/** A sent message's own words, the files it carried and what was picked in the live preview for it. */
export function splitAttachments(text: string): { text: string; images: string[]; picked: string[] } {
  const images: string[] = [], picked: string[] = [];
  const kept = text.split("\n").filter((line) => {
    const m = line.trim().match(ATTACHED);
    if (m) { images.push(m[2]); return false; }
    const p = line.trim().match(PICKED);
    if (p) { picked.push(p[1] === "Errors" ? "Page errors" : p[2].split(" | ")[0]); return false; }
    return !ATTACH_NOISE.test(line.trim());
  });
  return { text: kept.join("\n").trim(), images, picked };
}

const PICTURE_TYPES = /\.(png|jpe?g|gif|webp|heic|bmp)$/i;
/** The clips the server takes as videos (vision/server.py VIDEO_TYPES). */
export const VIDEO_TYPES = /\.(mp4|mov|m4v)$/i;

/** A code block: its language and a copy button above it, and its syntax coloured. */
function decorateCode(pre: HTMLElement) {
  const code = pre.querySelector("code");
  const lang = [...(code?.classList ?? [])].find((c) => c.startsWith("language-"))?.slice(9) ?? "";
  if (code && lang && hljs.getLanguage(lang)) {
    try { code.innerHTML = hljs.highlight(code.textContent ?? "", { language: lang, ignoreIllegals: true }).value; } catch { /* leave it plain */ }
  }
  const bar = el("div", "code-bar");
  bar.append(el("span", "", lang));
  bar.append(copyButton(() => code?.textContent ?? "", "Copy"));
  pre.prepend(bar);
}

export function copyButton(text: () => string, label = ""): HTMLElement {
  const b = el("button", label ? "copy" : "act");
  b.title = "Copy";
  const words = el("span", "", label);
  const show = (done: boolean) => {
    swapIcon(b, done ? "Check" : "Copy", 14);
    if (label) reword(words, done ? "Copied" : label);
  };
  b.append(icon("Copy", 14));
  if (label) b.append(words);
  let back = 0;
  b.onclick = () => {
    copyText(text()).catch(() => { if (!isDesktop) { clearTimeout(back); show(false); } });  // a browser may refuse
    clearTimeout(back);
    show(true);
    back = window.setTimeout(() => show(false), 1200);
  };
  return b;
}

// ---------------------------------------------------------------- tool and agent cards

const expanded = new Set<string>(); // card ids opened by a click; kept across redraws of a streaming reply

/** Each tool's icon, and its verb: as it is named, while it runs, and once it's done. */
const TOOL_LOOK: Record<string, [IconName, string, string?, string?]> = {
  Read: ["FileText", "Read", "Reading", "Read"], Edit: ["FilePen", "Edit", "Editing", "Edited"],
  MultiEdit: ["FilePen", "Edit", "Editing", "Edited"], Write: ["FilePen", "Write", "Writing", "Wrote"],
  NotebookEdit: ["FilePen", "Edit notebook", "Editing notebook", "Edited notebook"], Bash: ["Terminal", "Run", "Running", "Ran"],
  BashOutput: ["Terminal", "Output"], Grep: ["Search", "Search", "Searching", "Searched"],
  Glob: ["FolderSearch", "Find files", "Finding files", "Found files"], LS: ["Folder", "List", "Listing", "Listed"],
  WebFetch: ["Globe", "Fetch", "Fetching", "Fetched"], WebSearch: ["Globe", "Web search", "Searching the web", "Searched the web"],
  TodoWrite: ["ListTodo", "Update tasks", "Updating tasks", "Updated tasks"],
  Task: ["Bot", "Agent"], Agent: ["Bot", "Agent"], ExitPlanMode: ["Lightbulb", "Plan"],
};

function lookOf(name: string): [IconName, string, string?, string?] {
  return TOOL_LOOK[name] ?? (/shell|exec|command/i.test(name) ? ["Terminal", name] : ["Wrench", name.replace(/^mcp__\w+?__/, "")]);
}

/** "Editing" while it runs, "Edited" once it has; one that failed did neither, so it keeps the plain "Edit". */
function verbOf(t: Tool): string {
  const [, plain, doing, did] = lookOf(t.name);
  return (t.isError ? plain : t.done ? did : doing) ?? plain;
}

/** A call in a line of its own: a command by what it is for (its description, or else itself), the rest by what they do. */
export const callText = (t: Tool): string => (t.name === "Bash" && t.detail ? t.detail : `${verbOf(t)} ${t.detail}`.trim());

/** `key`: what it is the mark of, so the ring that was turning there is seen to close. */
function stateMark(done: boolean, failed: boolean, key = ""): HTMLElement {
  return ring(failed ? "failed" : done ? "ok" : "running", key, failed ? ["CircleAlert", 14] : undefined);
}

/** `+12 −3` for an edit. */
function diffCount(diff: Hunk[]): HTMLElement | null {
  let add = 0, del = 0;
  for (const h of diff) for (const l of h.lines ?? []) { if (l.startsWith("+")) add++; else if (l.startsWith("-")) del++; }
  if (!add && !del) return null;
  const c = el("span", "count");
  if (add) c.append(el("span", "add", `+${add}`));
  if (del) c.append(el("span", "del", `−${del}`));
  return c;
}

function card(id: string, head: Element[], body: () => HTMLElement[], cls = ""): HTMLElement {
  const box = el("div", "card " + cls + (expanded.has(id) ? " open" : ""));
  const row = el("button", "card-head");
  row.append(...head, icon("ChevronRight", 14));
  const inner = el("div", "card-body");
  const fill = () => { if (!inner.childElementCount) inner.append(...body()); };
  if (expanded.has(id)) fill();
  row.onclick = () => {
    if (expanded.delete(id)) box.classList.remove("open");
    else { expanded.add(id); fill(); box.classList.add("open"); }
  };
  box.append(row, inner);
  return box;
}

/** The plan a plan-mode reply proposed (its ExitPlanMode call's `plan`), or "". */
export function planOf(t: Tool): string {
  return t.name === "ExitPlanMode" ? t.input.find(([k]) => k === "plan")?.[1] ?? "" : "";
}

function toolCard(t: Tool): HTMLElement {
  const [glyph] = lookOf(t.name);
  const plan = planOf(t);
  if (plan) {
    return card(t.id, [icon("Lightbulb", 15), el("span", "card-verb", "Plan"), el("span", "card-detail", firstLine(plan)), stateMark(t.done, t.isError, `mark:${t.id}`)],
      () => [markdown(plan)], "plan");
  }
  const head: Element[] = [icon(glyph, 15), say(el("span", "card-verb"), `verb:${t.id}`, verbOf(t)), el("span", "card-detail", t.detail)];
  const count = diffCount(t.diff);
  if (count) head.push(count);
  head.push(stateMark(t.done, t.isError, `mark:${t.id}`));
  return card(t.id, head, () => {
    const parts: HTMLElement[] = [];
    const inputs = t.input.filter(([k]) => k !== "description" || t.name !== "Bash");
    if (t.name === "Bash" && t.input.length) {
      const cmd = t.input.find(([k]) => k === "command")?.[1] ?? t.detail;
      parts.push(el("pre", "card-cmd", `$ ${cmd}`));
    } else if (inputs.length && !t.diff.length) {
      const dl = el("dl", "card-input");
      for (const [k, v] of inputs) dl.append(el("dt", "", k), el("dd", "", v));
      parts.push(dl);
    }
    if (t.diff.length) parts.push(diffView(t.diff));
    if (t.output && !(t.diff.length && !t.isError)) parts.push(el("pre", "card-out" + (t.isError ? " failed" : ""), t.output));
    if (!parts.length) parts.push(el("div", "card-empty", t.done ? "No output." : "Running…"));
    return parts;
  }, "tool" + (t.isError ? " failed" : ""));
}

/** A plan's first real line, for its card's heading. */
export function firstLine(text: string): string {
  const line = text.split("\n").map((l) => l.replace(/^[#>*\-\s\d.)]+/, "").replace(/[*`]/g, "").trim()).find(Boolean) ?? "";
  return line.length > 90 ? line.slice(0, 89) + "…" : line;
}

function diffView(diff: Hunk[]): HTMLElement {
  const table = el("div", "diff");
  diff.forEach((h, i) => {
    if (i) table.append(el("div", "diff-gap", "⋯"));
    let oldN = h.old || 0, newN = h.new || 0;
    for (const line of h.lines ?? []) {
      const sign = line[0] ?? " ";
      const row = el("div", "diff-row" + (sign === "+" ? " add" : sign === "-" ? " del" : ""));
      const num = sign === "+" ? newN++ : sign === "-" ? oldN++ : (oldN++, newN++);
      row.append(el("span", "diff-num", String(num)), el("span", "diff-sign", sign === " " ? "" : sign), el("span", "diff-text", line.slice(1)));
      table.append(row);
    }
  });
  return table;
}

/** What an agent was asked, its latest steps, and what it reported. */
export function agentDetail(a: Agent): HTMLElement[] {
  const parts: HTMLElement[] = [];
  if (a.prompt) parts.push(el("div", "card-prompt", a.prompt));
  if (a.steps.length) {
    const list = el("div", "card-steps");
    for (const s of a.steps.slice(-30)) {
      const [glyph, verb] = lookOf(s.tool);
      const row = el("div", "step");
      row.append(icon(glyph, 13), el("span", "card-verb", verb), el("span", "card-detail", s.detail));
      list.append(row);
    }
    parts.push(list);
  }
  if (a.summary) parts.push(markdown(a.summary));
  if (!parts.length) parts.push(el("div", "card-empty", "Starting…"));
  return parts;
}

/** An agent's step in a line: "Run pytest -q". */
export const stepText = (s: { tool: string; detail: string }) => `${lookOf(s.tool)[1]} ${s.detail}`.trim();

function agentCard(a: Agent): HTMLElement {
  const head: Element[] = [icon("Bot", 15), el("span", "card-verb", a.label || "Agent"),
    el("span", "card-detail", [a.kind !== "agent" ? a.kind : "", a.model, a.tools ? `${a.tools} tool${a.tools === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · ")),
    stateMark(a.done, a.failed, `mark:${a.id}`)];
  return card(a.id, head, () => agentDetail(a), "agent" + (a.failed ? " failed" : ""));
}

/** A `!` command run on the computer: what was typed, what it printed, how it ended. */
function shellCard(m: Msg, actions: MsgActions): HTMLElement {
  const card = el("div", "shell-card" + (m.shellRunning ? " running" : ""));
  const head = el("div", "shell-head");
  head.append(icon("Terminal", 14), el("span", "shell-cmd", m.text));
  if (m.shellRunning) {
    head.append(stateMark(false, false, `shell:${m.text}`));
    if (actions.stopShell) {
      const stop = el("button", "shell-stop", "Stop");
      stop.onclick = actions.stopShell;
      head.append(stop);
    }
  } else if (m.shellCode === 0) head.append(stateMark(true, false, `shell:${m.text}`));
  else head.append(el("span", "shell-code", m.shellCode == null ? "stopped" : `exit ${m.shellCode}`));
  card.append(head);
  if (m.shellOutput) card.append(el("pre", "shell-out", m.shellOutput));
  else if (!m.shellRunning) card.append(el("div", "shell-none", "No output."));
  return card;
}

// ---------------------------------------------------------------- messages

function seconds(ms?: number) {
  if (!ms) return "";
  return ms < 60000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.floor(ms / 60000)}m ${Math.round((ms % 60000) / 1000)}s`;
}

/** What a run of steps did, in a few words: "Read 2 files, searched once, ran a command". */
export function stepsSummary(tools: Tool[], agents: Agent[]): string {
  const kinds: [string, (n: number) => string][] = [];
  const tally = new Map<string, number>();
  const add = (k: string) => tally.set(k, (tally.get(k) ?? 0) + 1);
  for (const t of tools) {
    add(/^(Read)$/.test(t.name) ? "read" : /^(Grep|Glob|LS)$/.test(t.name) ? "search"
      : /Edit|Write/.test(t.name) ? "edit" : t.name === "Bash" || /shell|exec|command/i.test(t.name) ? "run"
      : /^Web/.test(t.name) ? "web" : "tool");
  }
  for (let i = 0; i < agents.length; i++) add("agent");
  const times = (n: number) => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`);
  const plural = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`);
  kinds.push(["read", (n) => `read ${plural(n, "a file", "files")}`], ["search", (n) => `searched ${times(n)}`],
    ["edit", (n) => `edited ${plural(n, "a file", "files")}`], ["run", (n) => `ran ${plural(n, "a command", "commands")}`],
    ["web", (n) => `looked at ${plural(n, "a page", "pages")}`], ["agent", (n) => `sent ${plural(n, "an agent", "agents")}`],
    ["tool", (n) => `used ${plural(n, "a tool", "tools")}`]);
  const words = kinds.filter(([k]) => tally.has(k)).map(([k, say]) => say(tally.get(k)!)).join(", ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Two or more steps in a row: one quiet line saying what they did, opening onto the steps themselves. */
function stepsGroup(items: { tool?: Tool; agent?: Agent }[]): HTMLElement {
  const tools = items.flatMap((i) => (i.tool ? [i.tool] : []));
  const agents = items.flatMap((i) => (i.agent ? [i.agent] : []));
  const id = "group:" + (items[0].tool?.id ?? items[0].agent?.id);
  const running = tools.some((t) => !t.done) || agents.some((a) => !a.done);
  const failed = tools.some((t) => t.isError) || agents.some((a) => a.failed);
  const box = el("div", "steps" + (expanded.has(id) ? " open" : ""));
  const head = el("button", "steps-head");
  const last = items[items.length - 1];
  const now = running && last.tool ? `${verbOf(last.tool)} ${last.tool.detail}` : "";
  head.append(say(el("span", "steps-text"), `text:${id}`, now || stepsSummary(tools, agents)));
  const diff = diffCount(tools.flatMap((t) => t.diff));
  if (diff) head.append(diff);
  head.append(stateMark(!running, failed, `mark:${id}`), icon("ChevronRight", 14));
  const list = el("div", "steps-list");
  const fill = () => { if (!list.childElementCount) list.append(...items.map((i) => (i.tool ? toolCard(i.tool) : agentCard(i.agent!)))); };
  if (expanded.has(id)) fill();
  head.onclick = () => {
    if (expanded.delete(id)) box.classList.remove("open");
    else { expanded.add(id); fill(); box.classList.add("open"); }
  };
  box.append(head, list);
  return box;
}

/** The reply's text cut at each card's `at`, with the steps between the pieces: a run of two or more as one
 * group, a plan always on its own. */
function replyBody(m: Msg): HTMLElement[] {
  const chars = Array.from(m.text);
  const cards = [
    ...m.tools.map((t) => ({ at: t.at ?? chars.length, tool: t as Tool | undefined, agent: undefined as Agent | undefined })),
    ...(m.agentsAside ? [] : m.agents).map((a) => ({ at: a.at ?? chars.length, tool: undefined as Tool | undefined, agent: a as Agent | undefined })),
  ].sort((x, y) => x.at - y.at);
  const out: HTMLElement[] = [];
  let from = 0;
  let run: typeof cards = [];
  const flush = () => {
    if (!run.length) return;
    const box = el("div", "cards");
    box.append(run.length > 1 ? stepsGroup(run) : run[0].tool ? toolCard(run[0].tool) : agentCard(run[0].agent!));
    out.push(box);
    run = [];
  };
  for (const c of cards) {
    const at = Math.min(Math.max(c.at, from), chars.length);
    const piece = chars.slice(from, at).join("");
    if (piece.trim()) { flush(); out.push(markdown(piece, m.streaming)); }
    from = at;
    if (c.tool && planOf(c.tool)) {
      flush();
      const box = el("div", "cards");
      box.append(toolCard(c.tool));
      out.push(box);
      // The brain echoes the plan into the reply for the terminal; here the card already holds it.
      const plan = Array.from(planOf(c.tool).trim());
      let skip = from;
      while (skip < chars.length && /\s/.test(chars[skip])) skip++;
      if (plan.length && chars.slice(skip, skip + plan.length).join("") === plan.join("")) from = skip + plan.length;
    } else run.push(c);
  }
  flush();
  const rest = chars.slice(from).join("");
  if (rest.trim()) out.push(markdown(rest, m.streaming));
  return out;
}

/** A sent message opened for editing where it stands: Return sends it (as a new chat: main.ts), Escape puts it back. */
function editInPlace(box: HTMLElement, m: Msg, resend: (m: Msg, text: string) => void) {
  if (box.querySelector(".edit-box")) return;
  const shown = [...box.children] as HTMLElement[];
  for (const n of shown) n.hidden = true;
  const form = el("div", "edit-box");
  const input = el("textarea", "edit-input") as HTMLTextAreaElement;
  input.value = m.text;
  input.rows = 1;
  const fit = () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 280)}px`; };
  const close = () => { form.remove(); for (const n of shown) n.hidden = false; };
  const go = () => {
    const text = input.value.trim();
    if (!text) return;
    close();
    resend(m, text);
  };
  input.addEventListener("input", fit);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); go(); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }  // prevented: Escape also stops a reply
  });
  const foot = el("div", "edit-foot");
  const cancel = el("button", "link", "Cancel");
  cancel.onclick = close;
  const send = el("button", "primary", "Send");
  send.onclick = go;
  foot.append(el("span", "dim small", "Sends as a new chat. This one stays as it is."), cancel, send);
  form.append(input, foot);
  box.append(form);
  requestAnimationFrame(() => { fit(); input.focus(); input.setSelectionRange(input.value.length, input.value.length); });
}

export function drawMsg(m: Msg, actions: MsgActions = {}): HTMLElement {
  const live = m.streaming && !m.resting;
  const box = el("div", `msg ${m.role}` + (live ? " streaming" : ""));
  if (m.role === "user") {
    if (m.images?.length) {
      const files = el("div", "sent-files");
      for (const p of m.images) {
        if (PICTURE_TYPES.test(p)) files.append(picture(p, "", "sent-picture"));
        else if (VIDEO_TYPES.test(p)) files.append(sentVideo(p));
        else {
          const chip = el("span", "file-chip");
          chip.append(icon("Paperclip", 13), document.createTextNode(p.split(/[\\/]/).pop()?.replace(/^\d{8}-\d{6}-[0-9a-f]{6}-/, "") ?? p));
          files.append(chip);
        }
      }
      box.append(files);
    }
    if (m.picked?.length) {
      const files = el("div", "sent-files");
      for (const label of m.picked) {
        const chip = el("span", "file-chip pick-chip");
        chip.title = label;
        chip.append(icon(label === "Page errors" ? "CircleAlert" : "MousePointerClick", 13), document.createTextNode(label.length > 64 ? label.slice(0, 63) + "…" : label));
        files.append(chip);
      }
      box.append(files);
    }
    if (m.text) box.append(el("div", "bubble", m.text));
    if (m.text && actions.resend && actions.editable?.(m)) {
      const bar = el("div", "actions");
      bar.append(copyButton(() => m.text));
      const b = el("button", "act edit");
      b.title = "Edit and send as a new chat";
      b.append(icon("Pencil", 14));
      b.onclick = () => editInPlace(box, m, actions.resend!);
      bar.append(b);
      box.append(bar);
    }
    return box;
  }
  if (m.role === "shell") {
    box.append(shellCard(m, actions));
    return box;
  }
  if (m.role === "note") {
    box.append(m.updates && actions.updates ? actions.updates(m.updates) : el("div", "note-text", m.text));
    return box;
  }
  // A turn that failed before saying anything (a usage limit) arrives with its error as its text too:
  // the error box below says it once.
  const echo = !!m.error && m.text.trim() === m.error.trim();
  box.append(...replyBody(echo ? { ...m, text: "" } : m));
  // While a tool runs, its own row carries the spinner and says what it is doing: a second
  // line under it ("using Bash…") only repeated that.
  const toolRunning = m.tools.some((t) => !t.done);
  if (live && !toolRunning) {
    const s = el("div", "status");
    s.append(el("span", "spark"), say(el("span"), "status", m.status || "Thinking…"));
    box.append(s);
  } else if (live) forget("status");
  if (m.error) {
    const e = el("div", "reply-error");
    e.append(icon("CircleAlert", 15), el("span", "", m.error));
    if (m.login && actions.signIn) {
      const b = el("button", "chip-btn bordered sign-in", "Sign in");
      b.onclick = () => actions.signIn!(m.login!);
      e.append(b);
    }
    box.append(e);
  }
  if (!live && m.cards?.length && actions.card) {
    const cards = el("div", "cond-cards");
    cards.append(...m.cards.map(actions.card));
    box.append(cards);
  }
  if (!live && (m.text || m.error)) {
    const bar = el("div", "actions");
    bar.append(copyButton(() => m.text));
    if (actions.readAloud && m.text) {
      const b = el("button", "act");
      b.title = "Read aloud";
      b.append(icon("Volume2", 14));
      b.onclick = () => actions.readAloud!(m);
      bar.append(b);
    }
    if (actions.retry) {
      const b = el("button", "act");
      b.title = "Send the message again";
      b.append(icon("RotateCcw", 14));
      b.onclick = () => actions.retry!(m);
      bar.append(b);
    }
    if (m.durationMs) bar.append(el("span", "took", seconds(m.durationMs)));
    box.append(bar);
  }
  return box;
}
