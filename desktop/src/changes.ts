// The Changes sheet: what the chat's replies changed, and Undo. The server records the folder before and after
// each reply (vision/checkpoints.py, as the terminal's /diff), and the files a reply's edit tools change that
// those records don't hold (outside the folder, or a folder too big to record). GET /chats/{id}/changes?by=reply
// lists each reply newest first with what that reply itself changed, and between them what changed while no
// reply ran (the user, another app). A row opens to its diffs and two Undos:
//   "Undo this reply" (POST /chats/{id}/undo {checkpoint: id}) takes back just that reply's files, merging
//   around later changes; files changed since that don't merge come back as {ok: false, conflicts}, and the
//   sheet offers to skip them or overwrite them (mode "skip" / "force").
//   "Undo everything since" (POST /chats/{id}/rewind {checkpoint: tree}) puts the whole folder back as it was.
// Either is kept as the newest row, so it can be undone the same way. A server from before ?by=reply answers
// with what has changed since each message, and only the whole-folder Undo (`legacy` below).
// main.ts opens it from the header's Changes button.

import { icon } from "./icons";
import { Hunk, Json, diffView, el } from "./render";

export interface ChangesHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  /** The chat's title, for the sheet's subtitle. */
  title: (chat: string) => string;
  toast: (text: string) => void;
}

type Ask = "" | "undo" | "rewind";

let host: ChangesHost;
let chat = "";
let data: Json | null = null;
let error = "";
let refused = "";                 // the server's answer to the last Undo it turned down
const open = new Set<string>();   // the rows (ids) shown with their diffs
let confirming = "";              // the row whose Undo is waiting for a yes…
let asking: Ask = "";             // …and which Undo
let conflicts: { id: string; paths: string[] } | null = null;  // files an Undo couldn't merge, waiting for skip / overwrite
let undoing = "";
let body: HTMLElement | null = null;

export function setHost(h: ChangesHost) {
  host = h;
}

const legacy = () => data?.by !== "reply";

/** Open the sheet for a chat and read its checkpoints. */
export function show(chatId: string) {
  if (chat !== chatId) { data = null; open.clear(); }
  chat = chatId;
  error = ""; refused = ""; confirming = ""; asking = ""; undoing = ""; conflicts = null;
  const sheet = document.getElementById("settings")!;
  const card = document.getElementById("settings-card")!;
  card.className = "settings-card changes-card";
  const head = el("div", "set-head");
  const titles = el("div", "changes-titles");
  titles.append(el("h2", "", "Changes"), el("span", "dim small changes-sub", host.title(chatId)));
  const close = el("button", "icon-btn set-close");
  close.append(icon("X", 16));
  close.title = "Close";
  close.onclick = () => { sheet.hidden = true; };
  head.append(titles, close);
  body = el("div", "set-body changes-body");
  card.replaceChildren(head, body);
  sheet.hidden = false;
  draw();
  void load();
}

async function load() {
  const asked = chat;
  try {
    const got = await host.http("GET", `chats/${encodeURIComponent(asked)}/changes`, { by: "reply" });
    if (asked !== chat) return;
    data = got;
    error = "";
  } catch (e) {
    if (asked !== chat) return;
    error = String(e);
  }
  draw();
}

/** Undo this reply (…/undo), with `mode` once the user has said what to do about files that don't merge. */
async function undo(cp: Json, mode = "") {
  undoing = cp.id;
  refused = "";
  draw();
  try {
    const got = await host.http("POST", `chats/${encodeURIComponent(chat)}/undo`, undefined, mode ? { checkpoint: cp.id, mode } : { checkpoint: cp.id });
    confirming = ""; asking = "";
    if (got?.ok === false) {
      conflicts = { id: cp.id, paths: got.conflicts ?? [] };
      undoing = "";
      draw();
      return;
    }
    conflicts = null;
    open.clear();
    const done: string[] = got?.undone ?? [];
    const left: string[] = got?.conflicts ?? [];
    host.toast(done.length
      ? `Took back what “${short(cp.text)}” changed${left.length ? `, leaving ${count(left.length)}` : ""}`
      : "Nothing needed taking back");
    undoing = "";
    await load();
    return;
  } catch (e) {
    refused = String(e);
    confirming = ""; asking = "";
  }
  undoing = "";
  draw();
}

/** Undo everything since (…/rewind): the whole folder as it was before that message. */
async function rewind(cp: Json) {
  undoing = cp.id;
  refused = "";
  draw();
  try {
    await host.http("POST", `chats/${encodeURIComponent(chat)}/rewind`, undefined, { checkpoint: legacy() ? cp.id : cp.tree });
    confirming = ""; asking = ""; conflicts = null;
    open.clear();
    host.toast(`Files put back as they were before “${short(cp.text)}”`);
    undoing = "";
    await load();
    return;
  } catch (e) {
    refused = String(e);
    confirming = ""; asking = "";
  }
  undoing = "";
  draw();
}

function draw() {
  if (!body?.isConnected) return;
  const box = body;
  const scroll = box.scrollTop;
  box.replaceChildren();
  if (data?.folder) {
    const where = el("div", "changes-folder dim small");
    where.append(icon("Folder", 13), el("span", "", data.folder));
    where.title = data.folder;
    box.append(where);
  }
  if (refused) box.append(banner("CircleAlert", refused, "changes-refused"));

  if (!data) {
    if (error) {
      const empty = el("div", "usage-empty");
      const again = el("button", "chip-btn bordered", "Try again");
      again.onclick = () => { error = ""; draw(); void load(); };
      empty.append(icon("CircleAlert", 26), el("b", "", "Couldn't load the changes"), el("span", "dim small", error), again);
      box.append(empty);
    } else {
      box.append(list(Array.from({ length: 3 }, placeholder)));
    }
    return;
  }

  const cps: Json[] = data.checkpoints ?? [];
  const changed = cps.filter((c) => (c.files ?? []).length || c.error);
  if (!data.enabled || !changed.length) {
    // No checkpoints (any folder, git or not) or none with changes: nothing to show or undo yet. A checkpoint
    // the server couldn't read keeps its row (its `error` shows when opened).
    const [glyph, title, why] = !data.enabled
      ? ["Info", "Checkpoints are off", "Turn them on in Vision's settings (checkpoints) to see and undo what each reply changes."] as const
      : ["FileText", "No changes yet", "Once a reply changes files, what each one changed shows up here, with Undo."] as const;
    const empty = el("div", "usage-empty");
    empty.append(icon(glyph, 26), el("b", "", title), el("span", "dim small", why));
    box.append(empty);
    return;
  }
  if (data.busy) box.append(banner("Clock", "Vision is replying: Undo is ready once it has finished.", "changes-busy"));
  box.append(el("p", "dim small changes-hint", legacy()
    ? "Newest first. Each message shows what has changed in the folder since it was sent; Undo puts the files back as they were then."
    : "Newest first. Each reply shows what it changed; Undo takes back just that and keeps later changes."));
  box.append(list(changed.map(row)));
  box.scrollTop = scroll;
}

function list(items: HTMLElement[]): HTMLElement {
  const card = el("div", "history-list changes-list");
  card.append(...items);
  return card;
}

function banner(glyph: "CircleAlert" | "Clock", text: string, cls: string): HTMLElement {
  const b = el("div", "changes-banner " + cls);
  b.append(icon(glyph, 15), el("span", "", text));
  return b;
}

/** A reply (or what changed between replies): what was asked, when, and its files (+/-); a click opens its
 * diffs and Undo. */
function row(cp: Json): HTMLElement {
  const between = cp.kind === "between";
  const item = el("div", "changes-row" + (open.has(cp.id) ? " open" : "") + (between ? " between" : ""));
  const top = el("button", "changes-top");
  const files: Json[] = cp.files ?? [];
  const added = files.reduce((n, f) => n + (f.added ?? 0), 0);
  const removed = files.reduce((n, f) => n + (f.removed ?? 0), 0);
  top.append(icon(open.has(cp.id) ? "ChevronDown" : "ChevronRight", 14), el("span", "history-title changes-text", cp.text || "(no message)"));
  const meta = el("span", "history-meta changes-meta");
  meta.append(cp.error && !files.length ? el("span", "error", "Couldn't read this one") : el("span", "", files.length === 1 ? "1 file" : `${files.length} files`));
  if (added) meta.append(el("span", "changes-add", `+${added}`));
  if (removed) meta.append(el("span", "changes-del", `−${removed}`));
  if (between) meta.append(el("span", "changes-tag", "not from a reply"));
  else if (cp.since) meta.append(el("span", "changes-tag", "everything since"));
  meta.append(el("span", "history-when", when(cp.at)));
  top.append(meta);
  top.title = cp.text || "";
  top.onclick = () => {
    if (open.has(cp.id)) open.delete(cp.id); else open.add(cp.id);
    if (confirming === cp.id) { confirming = ""; asking = ""; }
    draw();
  };
  item.append(top);
  if (!open.has(cp.id)) return item;

  const detail = el("div", "changes-detail");
  if (cp.error) detail.append(el("p", "error small", cp.error));
  if (between) detail.append(el("p", "dim small", "Changed while no reply was running: by you, another app, or something a reply left running."));
  else if (cp.since) detail.append(el("p", "dim small", "From before Vision recorded where each reply ended: this is everything changed since that message."));
  for (const f of files) {
    const file = el("div", "changes-file");
    const name = el("div", "changes-path");
    name.append(icon("FilePen", 13), el("span", "", f.path));
    name.title = f.path;
    if (f.outside) name.append(el("span", "changes-tag", "outside the folder"));
    if (f.added) name.append(el("span", "changes-add", `+${f.added}`));
    if (f.removed) name.append(el("span", "changes-del", `−${f.removed}`));
    file.append(name);
    const hunks: Hunk[] = f.hunks ?? [];
    if (hunks.length) file.append(diffView(hunks));
    else file.append(el("div", "card-empty", f.added || f.removed ? "Too long to show." : "Binary or renamed file."));
    detail.append(file);
  }
  if (cp.truncated) detail.append(el("p", "dim small", "Some of this diff was too long to send; the file list is whole."));
  if (!between) detail.append(undoBar(cp));
  item.append(detail);
  return item;
}

/** "Undo this reply" and "Undo everything since", each with a yes/no first, and the choice about files that
 * changed since and don't merge. */
function undoBar(cp: Json): HTMLElement {
  const bar = el("div", "changes-undo");
  const canUndo = !legacy() && !!cp.undo;
  const canRewind = legacy() || !!cp.rewind;
  if (conflicts && conflicts.id === cp.id) {
    const names = conflicts.paths;
    bar.append(el("span", "changes-ask", `${names.length === 1 ? "This file has" : "These files have"} changed since and can't be merged: ${names.join(", ")}.`));
    const no = button("Cancel", "chip-btn bordered", () => { conflicts = null; draw(); });
    const skip = button("Skip them", "chip-btn bordered", () => void undo(cp, "skip"));
    const force = button(undoing === cp.id ? "Undoing…" : "Overwrite them", "primary changes-yes", () => void undo(cp, "force"));
    skip.disabled = force.disabled = !!undoing;
    bar.append(no, skip, force);
    return bar;
  }
  if (confirming === cp.id && asking) {
    const text = asking === "undo"
      ? `Take back what “${short(cp.text)}” changed? Later changes stay.`
      : `Put the whole folder back as it was before “${short(cp.text)}”? Everything changed since is undone.`;
    bar.append(el("span", "changes-ask", text));
    const no = button("Cancel", "chip-btn bordered", () => { confirming = ""; asking = ""; draw(); });
    const yes = button(undoing === cp.id ? "Undoing…" : "Undo", "primary changes-yes", () => void (asking === "undo" ? undo(cp) : rewind(cp)));
    yes.disabled = !!undoing;
    bar.append(no, yes);
    return bar;
  }
  const busy = !!data?.busy || !!undoing;
  const why = data?.busy ? "Vision is replying: undo once it has finished" : "";
  if (canRewind) {
    const all = button("", legacy() ? "chip-btn bordered danger changes-undo-btn" : "chip-btn bordered changes-rewind-btn",
      () => { confirming = cp.id; asking = "rewind"; refused = ""; draw(); });
    all.append(icon("RotateCcw", 14), el("span", "", legacy() ? "Undo to here" : "Undo everything since"));
    all.disabled = busy;
    all.title = why || "Put the whole folder back as it was before this message";
    bar.append(all);
  }
  if (canUndo) {
    const one = button("", "chip-btn bordered danger changes-undo-btn", () => { confirming = cp.id; asking = "undo"; refused = ""; draw(); });
    one.append(icon("Undo2", 14), el("span", "", "Undo this reply"));
    one.disabled = busy;
    one.title = why || "Take back just what this reply changed";
    bar.append(one);
  }
  return bar;
}

function button(text: string, cls: string, onclick: () => void): HTMLButtonElement {
  const b = el("button", cls, text) as HTMLButtonElement;
  b.onclick = onclick;
  return b;
}

function placeholder(): HTMLElement {
  const item = el("div", "history-row loading");
  item.append(el("span", "history-title", "Make the settings page remember its tab"), el("span", "history-meta", "3 files · 2:14 PM"));
  return item;
}

function count(n: number): string {
  return n === 1 ? "1 file" : `${n} files`;
}

function short(text: string): string {
  const t = String(text || "").replace(/\s+/g, " ").trim();
  return t.length > 60 ? t.slice(0, 59) + "…" : t;
}

/** Time of day today, else the weekday and time within the week, else the date. */
function when(at: number): string {
  if (!at) return "";
  const date = new Date(at * 1000);
  const time = date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return time;
  if (Date.now() - date.getTime() < 6 * 86400000) return `${date.toLocaleDateString(undefined, { weekday: "short" })} ${time}`;
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
