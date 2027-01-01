// Unsent messages: what's typed (and attached) in each chat's composer stays with that chat, through a switch
// to another one and a restart of the app. Kept on this computer only, under the computer and chat it was for.

/** A file going with the next message. `path`: where the computer put it, once uploaded. */
export interface Attachment { id: number; name: string; path?: string; preview?: string; error?: string }
export interface Unsent { text: string; files: Attachment[]; at: number }

const KEY = "unsent";
const KEEP_DAYS = 30; // a chat gone while this app was closed leaves its draft behind: this clears it out

const kept = new Map<string, Unsent>();
let nextId = 1;
let timer = 0;
let written = "";

export const newId = () => nextId++;

/** Where a draft is kept: the computer, then the chat ("" for the new-chat page). */
export const place = (computer: string, chat: string) => `${computer}\n${chat}`;

const blank = (u: Unsent) => !u.text.trim() && !u.files.length;

/** The draft kept at `where`, made when there is none yet. */
export function at(where: string): Unsent {
  let u = kept.get(where);
  if (!u) kept.set(where, (u = { text: "", files: [], at: Date.now() }));
  return u;
}

export function has(where: string): boolean {
  const u = kept.get(where);
  return !!u && !blank(u);
}

/** `from`'s draft goes on at `to`, after anything already waiting there. The same object moves, so a file still
 *  uploading into it arrives. */
export function move(from: string, to: string) {
  const u = kept.get(from);
  if (!u || from === to) return;
  kept.delete(from);
  const there = kept.get(to);
  if (there && blank(u)) return save();
  if (there && !blank(there)) {
    u.text = [there.text, u.text].filter((t) => t.trim()).join("\n\n");
    u.files = [...there.files, ...u.files];
  }
  kept.set(to, u);
  save();
}

export function drop(where: string) {
  if (kept.delete(where)) save();
}

/** A computer was forgotten: so is what was typed for it. */
export function dropComputer(computer: string) {
  for (const where of [...kept.keys()]) if (where.startsWith(place(computer, ""))) kept.delete(where);
  save();
}

/** Written a moment after the last change, not on every key. */
export function save() {
  if (!timer) timer = window.setTimeout(flush, 250);
}

function flush() {
  clearTimeout(timer);
  timer = 0;
  const out: Record<string, unknown> = {};
  for (const [where, u] of kept) {
    const files = u.files.filter((f) => f.path).map(({ name, path }) => ({ name, path })); // a preview is a blob of this run's
    if (u.text.trim() || files.length) out[where] = { text: u.text, files, at: u.at };
  }
  const json = JSON.stringify(out);
  if (json === written) return;
  written = json;
  try { localStorage.setItem(KEY, json); } catch { /* full: they still last until the app closes */ }
}

function load() {
  let saved: Record<string, Unsent> = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}; } catch { /* start over */ }
  for (const [where, u] of Object.entries(saved)) {
    if (typeof u?.text !== "string" || !(Date.now() - u.at < KEEP_DAYS * 86400000)) continue;
    kept.set(where, { text: u.text, at: u.at, files: (u.files ?? []).map((f) => ({ id: newId(), name: f.name, path: f.path })) });
  }
}

/** In a browser, other tabs write drafts too: take up theirs, so this one's next save doesn't put its old ones back.
 *  The one in this tab's composer (`here`) stays as it is typed. */
export function watch(here: () => string, changed: () => void) {
  window.addEventListener("storage", (e) => {
    if (e.key !== KEY) return;
    const mine = (where: string, u?: Unsent) => where === here() || !!u?.files.some((f) => !f.path && !f.error);
    for (const [where, u] of [...kept]) if (!mine(where, u)) kept.delete(where);
    const own = new Map(kept);
    load();
    for (const [where, u] of own) kept.set(where, u);
    written = "";
    changed();
  });
}

load();
window.addEventListener("pagehide", () => { if (timer) flush(); });  // nothing new here: another tab may have written since
window.addEventListener("vision-web-signout", () => {
  clearTimeout(timer);
  timer = 0;
  kept.clear();
  written = "{}"; // pagehide must not write the previous user's drafts back after sign-out
});
