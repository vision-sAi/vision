// An event's card in a scout's chat: what a trigger saw and what the look at it reported (vision/events.py), with
// the buttons that act on it. The server sends one as a note that carries `event`, and again when it changes.
//
// Every string in a card and in its details may have been written by strangers (a GitHub issue, a log line, a
// webhook's caller). They go on the page as text and nothing else: no markdown, no links, no pictures.

import { clock, shortAgo } from "./agents";
import { icon } from "./icons";
import { Json, el } from "./render";

export interface CardHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  /** The scout whose chat it is: its project's id and its name. */
  scout: string;
  name: string;
}

const opened = new Set<string>();            // cards whose Details are open; a card is drawn afresh when it changes
const raw = new Map<string, Json[]>();       // a card's details, once fetched; by its events too, as more can join it

/** When something happened: "2:32 PM", with the day in front when that wasn't today. */
function stamp(ts: number): string {
  const at = new Date(ts * 1000), today = at.toDateString() === new Date().toDateString();
  return today ? clock(ts) : `${at.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}, ${clock(ts)}`;
}

/** Whether this one waits for the user, so an unfocused window says so. */
export const needsYou = (card?: Json): boolean => card?.kind === "card" && card.state === "needs";

/** The notification for a card. Linux desktops read tags in a notification's body, so none get that far. */
export function notice(card: Json): [string, string] {
  const flat = (s: unknown) => String(s ?? "").replace(/</g, "‹").replace(/>/g, "›");
  return [flat(card.headline || card.title) + (card.needs_user ? " · needs you" : ""), flat(card.needs_user || card.found?.[0] || card.title).slice(0, 180)];
}

/** A card, or null for an event that is only a line (the note's own text says it). */
export function eventCard(card: Json, host: CardHost): HTMLElement | null {
  if (card.kind !== "card" && card.state !== "looking") return null;
  const box = el("div", `event-card is-${card.state}` + (card.alarm ? " alarm" : ""));
  box.dataset.event = card.id;

  const top = el("div", "event-top");
  top.append(icon("Zap", 13), el("span", "event-title", card.title));
  if (card.test) top.append(el("span", "event-tag", "Test"));
  if (card.count > 1) top.append(el("span", "event-times", `${card.count} events`));
  if (card.at) {
    const when = el("span", "event-when", stamp(card.at));
    when.title = `${shortAgo(card.at)} ago`;
    top.append(when);
  }
  box.append(top);
  if (card.state === "looking") {
    const line = el("div", "event-state");
    line.append(el("span", "spark"), el("span", "", "Looking into it…"));
    box.append(line);
    return box;
  }

  box.append(el("div", "event-headline", card.headline || card.title));
  if (card.found?.length) {
    const found = el("ul", "event-found");
    for (const line of card.found) found.append(el("li", "", line));
    box.append(found);
  }
  const say = (label: string, text: string, cls: string) => {
    const p = el("p", cls);
    p.append(el("b", "", label), document.createTextNode(` ${text}`));
    box.append(p);
  };
  if (card.needs_user) say("Needs you:", card.needs_user, "event-needs");
  if (card.suggest) say(`${host.name} could:`, card.suggest, "event-suggest");
  if (card.why) box.append(el("p", "event-why", `(${card.why})`));

  const state = card.state === "working" ? `${host.name} is on it` : card.state === "dismissed" ? "Dismissed" : "";
  const since = card.back ? `Back to normal at ${stamp(card.back)}` : card.again ? `It happened again at ${stamp(card.again)}` : "";
  if (state || since) {
    const line = el("div", "event-state");
    if (card.back || card.state === "working") line.append(icon(card.back ? "Check" : "Activity", 13));
    line.append(el("span", "", [state, since].filter(Boolean).join(" · ")));
    box.append(line);
  }

  const bar = el("div", "event-actions"), error = el("p", "event-error error small"), details = el("div", "event-details");
  error.hidden = details.hidden = true;
  const button = (label: string, cls: string, title: string, method: string, path: string, body?: Json, done?: string) => {
    const b = el("button", cls, label) as HTMLButtonElement;
    b.title = title;
    b.onclick = async () => {
      b.disabled = true;
      error.hidden = true;
      try {
        await host.http(method, `projects/${host.scout}/${path}`, undefined, body);
        if (done) b.textContent = done;  // the card's own changes come back as an `event` frame
      } catch (e) {
        error.textContent = String(e);
        error.hidden = b.disabled = false;
      }
    };
    bar.append(b);
  };
  if (card.state === "needs") {
    button(`Have ${host.name} work on it`, "primary", "It works on this in its chat, within its usual rules", "POST", `events/${card.id}/work`);
    button("Dismiss", "chip-btn bordered", "Nothing to do here", "POST", `events/${card.id}/dismiss`);
    button("Pause this trigger", "chip-btn bordered", "Stop watching until you switch it on again in Edit scout", "POST",
      `triggers/${card.trigger}`, { enabled: false }, "Trigger paused");
  }
  const more = el("button", "chip-btn event-more") as HTMLButtonElement;
  const key = `${card.id} ${card.count} ${card.again ?? 0}`;
  const show = async () => {
    const on = opened.has(card.id);
    more.replaceChildren(el("span", "", on ? "Hide details" : "Details"));
    more.setAttribute("aria-expanded", String(on));
    details.hidden = !on;
    if (!on) return;
    if (!raw.has(key)) {
      details.replaceChildren(el("span", "dim small", "Loading…"));
      try { raw.set(key, (await host.http("GET", `projects/${host.scout}/events/${card.id}`)).details ?? []); }
      catch (e) { details.replaceChildren(el("span", "error small", String(e))); return; }
    }
    details.replaceChildren(...drawRaw(raw.get(key)!));
  };
  more.onclick = () => { if (!opened.delete(card.id)) opened.add(card.id); void show(); };
  bar.append(more);
  box.append(bar, error, details);
  void show();
  return box;
}

/** What came in, as it came: Vision's words for each event, then the raw text in a block of its own. */
function drawRaw(events: Json[]): HTMLElement[] {
  if (!events.length) return [el("span", "dim small", "Nothing more was kept.")];
  return events.map((e) => {
    const one = el("div", "event-raw");
    const said = String(e.text ?? "");
    one.append(el("div", "dim small", [said && said[0].toUpperCase() + said.slice(1), e.at && stamp(e.at), e.times > 1 && `${e.times} times`].filter(Boolean).join(" · ")));
    if (e.data) one.append(el("pre", "", String(e.data)));
    return one;
  });
}
