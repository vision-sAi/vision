// The Changes sheet: what the chat's replies changed in its folder, and Undo. Before each turn the server records
// the folder (vision/checkpoints.py, as the terminal's /diff); GET /chats/{id}/changes lists
// those checkpoints newest first, each with every file changed since and its hunks. A row opens to its diffs, and
// "Undo to here" (POST /chats/{id}/rewind {checkpoint}) puts the folder back as it was before that message. The
// folder as it was just before an Undo becomes the newest checkpoint, so an Undo can be undone the same way.
// main.ts opens it from the header's Changes button.

import { icon } from "./icons";
import { Hunk, Json, diffView, el } from "./render";

export interface ChangesHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  /** The chat's title, for the sheet's subtitle. */
  title: (chat: string) => string;
  toast: (text: string) => void;
}

let host: ChangesHost;
let chat = "";
let data: Json | null = null;
let error = "";
let refused = "";                 // the server's answer to the last Undo it turned down (a 409's detail)
const open = new Set<string>();   // the checkpoints (ids) shown with their diffs
let confirming = "";              // the checkpoint whose Undo is waiting for a yes
let undoing = "";
let body: HTMLElement | null = null;

export function setHost(h: ChangesHost) {
  host = h;
}

/** Open the sheet for a chat and read its checkpoints. */
export function show(chatId: string) {
  if (chat !== chatId) { data = null; open.clear(); }
  chat = chatId;
  error = ""; refused = ""; confirming = ""; undoing = "";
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
    const got = await host.http("GET", `chats/${encodeURIComponent(asked)}/changes`);
    if (asked !== chat) return;
    data = got;
    error = "";
  } catch (e) {
    if (asked !== chat) return;
    error = String(e);
  }
  draw();
}

async function undo(cp: Json) {
  undoing = cp.id;
  refused = "";
  draw();
  try {
    await host.http("POST", `chats/${encodeURIComponent(chat)}/rewind`, undefined, { checkpoint: cp.id });
    confirming = "";
    open.clear();
    host.toast(`Files put back as they were before “${short(cp.text)}”`);
    undoing = "";
    await load();
    return;
  } catch (e) {
    refused = String(e);
    confirming = "";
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
    // No checkpoints (any folder, git or not) or none with changes since: nothing to show or undo yet. A
    // checkpoint the server couldn't read keeps its row (its `error` shows when opened).
    const [glyph, title, why] = !data.enabled
      ? ["Info", "Checkpoints are off", "Turn them on in Vision's settings (checkpoints) to see and undo what each reply changes."] as const
      : ["FileText", "No changes yet", "Once a reply changes files in this chat's folder, each message's changes show up here, with Undo."] as const;
    const empty = el("div", "usage-empty");
    empty.append(icon(glyph, 26), el("b", "", title), el("span", "dim small", why));
    box.append(empty);
    return;
  }
  if (data.busy) box.append(banner("Clock", "Vision is replying: Undo is ready once it has finished.", "changes-busy"));
  box.append(el("p", "dim small changes-hint", "Newest first. Each message shows what has changed in the folder since it was sent; Undo puts the files back as they were then."));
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

/** A message: what was asked, when, and the files changed since (+/-); a click opens its diffs and Undo. */
function row(cp: Json): HTMLElement {
  const item = el("div", "changes-row" + (open.has(cp.id) ? " open" : ""));
  const top = el("button", "changes-top");
  const files: Json[] = cp.files ?? [];
  const added = files.reduce((n, f) => n + (f.added ?? 0), 0);
  const removed = files.reduce((n, f) => n + (f.removed ?? 0), 0);
  top.append(icon(open.has(cp.id) ? "ChevronDown" : "ChevronRight", 14), el("span", "history-title changes-text", cp.text || "(no message)"));
  const meta = el("span", "history-meta changes-meta");
  meta.append(cp.error && !files.length ? el("span", "error", "Couldn't read this one") : el("span", "", files.length === 1 ? "1 file" : `${files.length} files`));
  if (added) meta.append(el("span", "changes-add", `+${added}`));
  if (removed) meta.append(el("span", "changes-del", `−${removed}`));
  meta.append(el("span", "history-when", when(cp.at)));
  top.append(meta);
  top.title = cp.text || "";
  top.onclick = () => {
    if (open.has(cp.id)) open.delete(cp.id); else open.add(cp.id);
    if (confirming === cp.id) confirming = "";
    draw();
  };
  item.append(top);
  if (!open.has(cp.id)) return item;

  const detail = el("div", "changes-detail");
  if (cp.error) detail.append(el("p", "error small", cp.error));
  for (const f of files) {
    const file = el("div", "changes-file");
    const name = el("div", "changes-path");
    name.append(icon("FilePen", 13), el("span", "", f.path));
    if (f.added) name.append(el("span", "changes-add", `+${f.added}`));
    if (f.removed) name.append(el("span", "changes-del", `−${f.removed}`));
    file.append(name);
    const hunks: Hunk[] = f.hunks ?? [];
    if (hunks.length) file.append(diffView(hunks));
    else file.append(el("div", "card-empty", f.added || f.removed ? "Too long to show." : "Binary or renamed file."));
    detail.append(file);
  }
  if (cp.truncated) detail.append(el("p", "dim small", "Some of this diff was too long to send; the file list is whole."));
  detail.append(undoBar(cp));
  item.append(detail);
  return item;
}

/** "Undo to here", then a yes/no before anything is touched. */
function undoBar(cp: Json): HTMLElement {
  const bar = el("div", "changes-undo");
  if (confirming === cp.id) {
    bar.append(el("span", "changes-ask", `Put the files back as they were before “${short(cp.text)}”? Everything changed since is undone.`));
    const no = el("button", "chip-btn bordered", "Cancel") as HTMLButtonElement;
    no.onclick = () => { confirming = ""; draw(); };
    const yes = el("button", "primary changes-yes", undoing === cp.id ? "Undoing…" : "Undo") as HTMLButtonElement;
    yes.disabled = !!undoing;
    yes.onclick = () => void undo(cp);
    bar.append(no, yes);
    return bar;
  }
  const btn = el("button", "chip-btn bordered danger changes-undo-btn") as HTMLButtonElement;
  btn.append(icon("RotateCcw", 14), el("span", "", "Undo to here"));
  btn.disabled = !!data?.busy || !!undoing;
  btn.title = data?.busy ? "Vision is replying: undo once it has finished" : "Put the files back as they were before this message";
  btn.onclick = () => { confirming = cp.id; refused = ""; draw(); };
  bar.append(btn);
  return bar;
}

function placeholder(): HTMLElement {
  const item = el("div", "history-row loading");
  item.append(el("span", "history-title", "Make the settings page remember its tab"), el("span", "history-meta", "3 files · 2:14 PM"));
  return item;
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
