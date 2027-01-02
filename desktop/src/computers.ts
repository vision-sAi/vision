// The computers this window is paired with, whichever one it talks to: asked by their address (the keys stay on the native
// side, lib.rs, or with the website), and told apart by the install each one says it is, for one computer may be saved under two addresses.

import { errorOf } from "./http";
import { invoke } from "./platform";
import { Json } from "./render";

/** A saved computer. `name`: what this window calls it, if it does; `machine`: the install that answers there, "" until it
 *  has; `current`: the window talks to this one now. */
export interface Computer { url: string; name: string; machine: string; current: boolean }

const GREET_MS = 8000; // the longest a computer that may be off is waited for

let known: Computer[] = [];
const says = new Map<string, string>(); // address → what the computer there calls itself

/** Every saved computer, as the native side has them now. */
export async function read(): Promise<Computer[]> {
  const all = await invoke<Computer[]>("computers");
  return (known = all.map((c) => ({ ...c, machine: c.machine ?? "" })));
}

export const several = (): boolean => known.length > 1;
/** Them, as they were last read. */
export const saved = (): Computer[] => known;

/** One HTTP call to a saved computer: what it answers, or why not, as from the one the window talks to. */
export const http = (url: string, method: string, path: string, query?: Json, body?: Json): Promise<any> =>
  invoke<any>("computer_http", { url, method, path, query: query ?? null, body: body ?? null }).catch((e) => { throw errorOf(e); });

/** How a saved computer greets a window: its name, which install it is, its Conductor. Throws when it gives no answer soon. */
export async function greet(url: string): Promise<Json> {
  let timer = 0;
  const late = new Promise<never>((_, no) => { timer = window.setTimeout(() => no(new Error("timed out")), GREET_MS); });
  try {
    const said: Json = await Promise.race([http(url, "GET", "health"), late]);
    const c = known.find((k) => k.url === url);
    if (c) c.machine = said.machine || c.machine;
    if (said.name) says.set(url, said.name);
    return said;
  } finally { clearTimeout(timer); }
}

/** What the computer at this address calls itself. "" while it hasn't said. */
export const ownName = (url: string): string => says.get(url) ?? "";
/** What a saved computer goes by: the name given it here, else its own. "" while it hasn't said that either. */
export const nameOf = (c: Computer): string => c.name || ownName(c.url);

/** Learn which install answers at the addresses that haven't said yet, and what it is called. Those that are off stay unknown. */
export async function meet(): Promise<void> {
  await Promise.all(known.filter((c) => !c.current && (!c.machine || !nameOf(c))).map((c) => greet(c.url).catch(() => {})));
}

/** The saved computer that is this install, or goes by this name while it hasn't said which it is. */
export async function find(machine: string, name: string): Promise<Computer | undefined> {
  await read();
  const its = () => known.find((c) => c.machine === machine);
  if (!its()) await meet();
  return its() ?? known.find((c) => !c.machine && !!name && nameOf(c).toLowerCase() === name.toLowerCase());
}

/** Each install once, the address in use first, and none of `but`. */
export function others(but: string[]): Computer[] {
  const seen = new Set(but);
  return [...known].sort((a, b) => +b.current - +a.current).filter((c) => c.machine && !seen.has(c.machine) && !!seen.add(c.machine));
}
