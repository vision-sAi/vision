// "Settings for": the computer that the pages kept on a computer are about. That is the one this window talks to until another
// saved one is picked; then those pages ask that one by its address, while the chats stay where they are.

import * as computers from "../computers";
import type { Computer } from "../computers";
import type { Json } from "../render";
import type { SettingsHost } from "./index";

let all: Computer[] = [];
let url = "";               // the one picked, "" for the one this window talks to
let said: Json = {};        // …and what it said of itself
const stands = new Map<string, "asking" | "online" | "offline">();

/** Settings opens on the computer this window talks to, whichever was picked the last time. */
export function reset() { url = ""; said = {}; all = computers.saved(); }

/** Every saved computer as it is now, and whether those picked from can be reached: `changed` is called as each says so. */
export async function read(host: SettingsHost, changed: () => void): Promise<void> {
  all = await host.computers().catch(() => []);
  const now = all.find((c) => c.url === url);
  if (!now || now.current) reset();
  for (const c of all) if (!c.current) void look(c.url).then(changed);
}

async function look(at: string): Promise<Json | null> {
  if (!stands.has(at)) stands.set(at, "asking");
  const hello = await computers.greet(at).catch(() => null);
  stands.set(at, hello ? "online" : "offline");
  return hello;
}

/** One line of the picker. */
export interface Row { url: string; name: string; stands: string; on: boolean; off: boolean; here: boolean }

export function rows(host: SettingsHost): Row[] {
  return all.map((c) => {
    const how = c.current ? "online" : stands.get(c.url) ?? "asking", here = host.placeName(c.url) === "This computer";
    return {
      url: c.url, name: (c.current ? host.machine() : computers.nameOf(c)) || host.placeName(c.url), here,
      stands: how === "offline" ? "Offline, can't be changed" : how === "asking" ? "Asking it…" : here ? "This computer" : "Online",
      on: url ? c.url === url : c.current, off: how !== "online",
    };
  });
}

/** Make the pages about this one. False when it doesn't answer. */
export async function pick(to: string): Promise<boolean> {
  if (all.find((c) => c.url === to)?.current) { reset(); return true; }
  const hello = await look(to);
  if (!hello) return false;
  url = to;
  said = hello;
  return true;
}

/** What the pages reach the picked computer through: the window's own host, or one like it that asks the other by its address. */
export function scoped(own: SettingsHost): SettingsHost {
  const c = all.find((x) => x.url === url);
  if (!c) return own;
  const http: SettingsHost["http"] = (method, path, query, body) => computers.http(url, method, path, query, body);
  return {
    ...own,
    other: true,
    http,
    machine: () => computers.nameOf(c) || own.placeName(url),
    local: () => own.placeName(url) === "This computer",
    voiceOn: () => !!said.voice_on,
    setVoiceOn: (on) => { said.voice_on = on; },
    voiceWarm: () => (typeof said.voice_warm === "boolean" ? said.voice_warm : null),
    setVoiceWarm: (on) => { said.voice_warm = on; },
    voiceIdle: () => (typeof said.voice_idle_s === "number" ? said.voice_idle_s : 60),
    conductor: () => !!said.conductor,
    conductorOn: () => (said.conductor?.computers ?? []).map((x: Json) => String(x.name)),
    jobUpdates: () => String(said.conductor?.updates ?? ""),
    readConductor: async () => { said = { ...said, conductor: await http("GET", "conductor") }; },
    defaultsChanged: () => {},  // no new chat here starts on it
    folderMenu: (anchor, current, picked) => own.folderMenu(anchor, current, picked, http),
    connect: () => own.switchComputer(url),
  };
}
