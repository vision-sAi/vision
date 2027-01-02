// Unread chats: a reply that ended where nobody was looking marks its chat until it's looked at, through a restart
// of the app too. Kept on this computer only, under the computer and chat it's for (drafts.ts `place`).

/** `replying`: a reply was being written when last heard, so one that ends while this app is away is noticed on
 *  the way back. The server's `updated` can't say that: a `!` command, a reminder or a compaction moves it too. */
interface Mark { unread: boolean; replying: boolean; at: number }

const KEY = "unread";
const KEEP_DAYS = 30; // a chat gone while this app was closed leaves its mark behind: this clears it out

const marks = new Map<string, Mark>();

export const has = (where: string) => !!marks.get(where)?.unread;

/** A reply began. An earlier one still unread stays so. */
export function began(where: string) {
  set(where, has(where), true);
}

/** A reply ended, `seen` when it was in front of the user. */
export function ended(where: string, seen: boolean) {
  set(where, !seen, false);
}

/** Its chat is being looked at. */
export function read(where: string, busy: boolean) {
  set(where, false, busy && !!marks.get(where)?.replying);
}

/** Back in touch, and this chat is there: was the reply last seen under way finished meanwhile? A chat the server
 *  doesn't list is left as it was, since it may not have them all back yet. */
export function caughtUp(where: string, busy: boolean, replying: boolean) {
  const m = marks.get(where);
  if (replying) began(where);
  else if (m?.replying && !busy) ended(where, false);
  else if (m) set(where, m.unread, m.replying); // still there: its days count from now
}

/** A chat goes by another place now: the same one, reached through another computer. */
export function move(from: string, to: string) {
  const m = marks.get(from);
  if (!m || from === to) return;
  marks.delete(from);
  marks.set(to, m);
  save();
}

export function drop(where: string) {
  if (marks.delete(where)) save();
}

/** A computer was forgotten: so is what was unread on it. */
export function dropComputer(computer: string) {
  for (const where of [...marks.keys()]) if (where.startsWith(`${computer}\n`)) marks.delete(where);
  save();
}

function set(where: string, unread: boolean, replying: boolean) {
  if (!unread && !replying) return drop(where);
  marks.set(where, { unread, replying, at: Date.now() });
  save();
}

function save() {
  try { localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(marks))); } catch { /* full: they still last until the app closes */ }
}

function load() {
  let saved: Record<string, Mark> = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}; } catch { /* start over */ }
  for (const [where, m] of Object.entries(saved)) {
    if (m && Date.now() - m.at < KEEP_DAYS * 86400000) marks.set(where, { unread: !!m.unread, replying: !!m.replying, at: m.at });
  }
}

/** In a browser, other tabs mark and read chats too: this one goes by the same marks. */
export function watch(changed: () => void) {
  window.addEventListener("storage", (e) => {
    if (e.key !== KEY) return;
    marks.clear();
    load();
    changed();
  });
}

load();
window.addEventListener("vision-web-signout", () => marks.clear());
