// What a tab of the browser needs that a window of the app has from the system or does without: an address for what is on
// screen (so a refresh, the back button and a bookmark find it again), a title that says which chat it is, keys for what the
// app's menu does, and one notification out of several tabs. Nothing here runs in the desktop app.

import { type Address, read, write } from "./address";
import { currentComputer } from "./browser";
import * as shortcuts from "./settings/shortcuts";

export interface TabHost {
  /** What a menu item of the app does, by its id (main.ts `act`). */
  act(action: string): void;
  /** Put what an address names on screen. False when it isn't there (a chat closed since). */
  go(place: string): boolean;
  /** Whether what an address names can still be gone back to. */
  stands(place: string): boolean;
  /** Talk to the saved computer with this id. False when it isn't one, or it didn't work. */
  switchTo(computer: string): Promise<boolean>;
  /** Close what lies over the chat (a menu, a sheet, the drawer). False when nothing does. */
  closeTop(): boolean;
  toast(text: string): void;
}

// ---------------------------------------------------------------- the address (address.ts)

/** The address of a chat on the computer this tab talks to, for another tab. */
export const addressOf = (chat: string) => `${location.origin}/${write({ computer: currentComputer(), place: `chat/${chat}` })}`;

let host: TabHost;
let asked = "";       // what the address names, until the computer has said hello
let at: Address | null = null;  // what this tab shows
let quiet = true;     // what shows next takes the place of this entry of the history: nobody went there by hand

export function start(h: TabHost) {
  host = h;
  const a = read();
  if (a && a.computer === currentComputer()) asked = a.place;
  else if (a) host.toast("That link is to a computer that isn't saved here.");
  window.addEventListener("popstate", back);
  window.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || document.getElementById("app")!.hidden) return;
    const action = shortcuts.actionOf(e);
    if (!action) return;
    e.preventDefault();
    host.act(action);
  });
}

/** What the address asks for, once the computer's chats are in; "" when nothing. */
export function takeAsked(): string {
  const place = asked;
  asked = "";
  return place;
}

/** What shows next isn't somewhere the user went (a new chat got its first message): Back skips what it replaces. */
export function replaceNext() { quiet = true; }

/** This is on screen now, under this name. "" while there is nothing to show yet. */
export function shows(place: string, name: string, unread: number) {
  document.title = `${unread ? `(${unread}) ` : ""}${name ? `${name} · ` : ""}Vision`;
  if (!place || asked) return;
  const now = { computer: currentComputer(), place };
  const gone = at !== null && at.computer === now.computer && !host.stands(at.place);
  if (at && write(at) === write(now)) { quiet = false; return; }
  if (quiet || gone) history.replaceState(null, "", write(now)); else history.pushState(null, "", write(now));
  at = now;
  quiet = false;
}

/** Back, Forward, or another of our addresses opened in this tab. */
async function back() {
  const stay = () => { if (at) history.replaceState(null, "", write(at)); };
  // As on a phone: Back first closes what is open over the chat.
  if (at && host.closeTop()) { history.pushState(null, "", write(at)); return; }
  const a = read();
  if (!a) return stay();
  quiet = true;
  if (a.computer !== currentComputer()) {
    asked = a.place;
    if (!(await host.switchTo(a.computer))) { asked = ""; quiet = false; stay(); }
    return;
  }
  if (!host.go(a.place)) { quiet = false; stay(); }
}

// ---------------------------------------------------------------- several tabs, one notification

const ASK_MS = 150, SAME_MS = 10000;  // (a tab in the background may run a second late)
const tabs = "BroadcastChannel" in window ? new BroadcastChannel("vision-web") : null;
if (tabs) tabs.onmessage = ({ data }) => {
  if (data.looking === undefined || !document.hasFocus() || data.computer !== currentComputer()) return;
  tabs.postMessage({ here: data.looking });
};

/** Whether this tab is the one to tell of this: no other is being looked at, and none has told already. */
export async function first(what: string): Promise<boolean> {
  if (await lookedAt()) return false;
  const key = `${currentComputer()}\n${what}`;
  const claim = () => {
    let told: Record<string, number> = {};
    try { told = JSON.parse(localStorage.getItem("vision-web-told") ?? "{}") ?? {}; } catch { /* start over */ }
    const now = Date.now();
    told = Object.fromEntries(Object.entries(told).filter(([, when]) => now - when < SAME_MS));
    if (told[key]) return false;
    told[key] = now;
    try { localStorage.setItem("vision-web-told", JSON.stringify(told)); } catch { /* full: told twice is better than not */ }
    return true;
  };
  return navigator.locks ? navigator.locks.request("vision-web-told", claim) : claim();
}

function lookedAt(): Promise<boolean> {
  if (!tabs) return Promise.resolve(false);
  return new Promise((resolve) => {
    const looking = Math.random();
    const answer = ({ data }: MessageEvent) => { if (data.here === looking) end(true); };
    const end = (yes: boolean) => { tabs.removeEventListener("message", answer); resolve(yes); };
    tabs.addEventListener("message", answer);
    tabs.postMessage({ looking, computer: currentComputer() });
    setTimeout(() => end(false), ASK_MS);
  });
}
