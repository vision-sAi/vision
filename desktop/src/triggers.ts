// "Wakes up when" in Edit scout: what wakes a scout besides its schedule (vision/triggers.py). A row for each trigger,
// and a page of the same sheet to add or change one: a check, something on GitHub, or another program calling in.
// A webhook's secret is shown once, on a page of its own, since the server keeps only its hash.
//
// A trigger's `line` and `last_error` can hold what a stranger's page or program answered: text, never markup.

import { shortAgo } from "./agents";
import { copyButton, el, type Json } from "./render";
import { IconName, icon } from "./icons";
import { segmented, sheetPage, toggle } from "./settings/ui";

export interface TriggersHost {
  http: (method: string, path: string, query?: Json, body?: Json) => Promise<any>;
  toast: (text: string) => void;
  project: (pid: string) => Json | undefined;
  /** The address of the computer this window talks to: a webhook's is on it. */
  address: () => string;
}

let host: TriggersHost;
let shown: { pid: string; load: () => Promise<void> } | null = null; // the section in the open sheet
let timer = 0;

export function setHost(h: TriggersHost) {
  host = h;
}

type Kind = "check" | "github" | "webhook";
const KINDS: [Kind, string, IconName][] = [
  ["check", "A check changes", "Activity"], ["github", "Something on GitHub", "GitBranch"], ["webhook", "Another app says so", "Zap"],
];
const things = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** The server sent the scout again (a check ran, an event came): the open section follows. */
export function changed(pid: string) {
  if (shown?.pid !== pid) return;
  if (document.getElementById("settings")!.hidden) { shown = null; return; }
  clearTimeout(timer);
  timer = window.setTimeout(() => void shown?.load(), 300);
}

// ---------------------------------------------------------------- the section

/** The section for scout `p`; null on a Vision that has no triggers. */
export function section(p: Json): HTMLElement | null {
  if (typeof p.triggers !== "number") return null;
  const box = el("div", "scout-field triggers"), list = el("div", "trigger-list"), looks = el("p", "trigger-looks dim small");
  const adds = el("div", "trigger-adds");
  for (const [kind, label, glyph] of KINDS) {
    const b = el("button", "chip-btn bordered") as HTMLButtonElement;
    b.type = "button";
    b.append(icon(glyph, 14), el("span", "", label));
    b.onclick = () => form(p.id, kind);
    adds.append(b);
  }
  let triggers: Json[] | null = null, asking = "", drawn = "";
  const draw = () => {
    const ev = host.project(p.id)?.events ?? {};
    looks.textContent = looksLine(ev);
    looks.hidden = !looks.textContent;
    const now = JSON.stringify([triggers, asking, !!ev.running]);
    if (!triggers || now === drawn) return;  // a row in use isn't swapped for the same one
    drawn = now;
    const ask = (id: string) => { asking = id; draw(); };
    list.replaceChildren(...triggers.map((t) => row(p.id, t, !!ev.running, asking === t.id, ask)));
  };
  const load = async () => {
    try { triggers = await host.http("GET", `projects/${p.id}/triggers`); draw(); }
    catch (e) { if (!triggers) list.replaceChildren(el("p", "error small", String(e))); }
  };
  shown = { pid: p.id, load };
  box.append(el("label", "", "Wakes up when"), list, adds, looks);
  draw();
  void load();
  return box;
}

function looksLine(ev: Json): string {
  if (typeof ev.limit !== "number") return "";
  if (ev.limit <= 0) return "Looks are switched off, so you get the plain facts.";
  if (!ev.today) return "";
  return `${ev.today} of ${ev.limit} looks today` + (ev.today >= ev.limit ? ". What comes in waits for the next one." : "");
}

/** Where a trigger stands: "Down · checked 1m ago · last event 3h ago". */
function stateLine(t: Json): string {
  const on = !["paused", "asleep"].includes(t.state);
  if (t.on === "webhook" && on) return t.last_event ? `Called ${shortAgo(t.last_event)} ago` : "Not called yet";
  return [capital(String(t.line ?? "")), on && t.last_check && `checked ${shortAgo(t.last_check)} ago`,
    t.last_event && `last event ${shortAgo(t.last_event)} ago`].filter(Boolean).join(" · ");
}

function row(pid: string, t: Json, looking: boolean, asking: boolean, ask: (id: string) => void): HTMLElement {
  const r = el("div", "trigger-row" + (t.enabled ? "" : " paused"));
  r.dataset.trigger = t.id;
  const path = `projects/${pid}/triggers/${t.id}`;
  const text = el("div", "trigger-text");
  text.append(el("div", "trigger-title", t.title), el("div", `trigger-line is-${t.state}`, stateLine(t)));
  const held = [t.held && `${things(t.held, "event", "events")} waiting for a look`, t.dropped && `${t.dropped} came while paused`].filter(Boolean).join(" · ");
  if (held) text.append(el("div", "trigger-held dim small", held));
  r.append(text);

  if (asking) {  // Tauri's webview has no window.confirm, so the row asks
    const no = el("button", "chip-btn bordered", "Keep"), yes = el("button", "chip-btn bordered danger", "Delete") as HTMLButtonElement;
    no.onclick = () => ask("");
    yes.onclick = async () => {
      yes.disabled = true;
      try { await host.http("DELETE", path); } catch (e) { host.toast(String(e)); }
      ask("");
      await shown?.load();
    };
    r.append(el("span", "small", "Delete it?"), no, yes);
    return r;
  }
  const test = el("button", "chip-btn bordered", "Test it") as HTMLButtonElement;
  test.title = "Looks into a made-up event now. It counts as one of today's looks.";
  test.disabled = looking;
  test.onclick = async () => {
    test.disabled = true;
    try { await host.http("POST", `${path}/test`); host.toast("Looking into a made-up event. The report comes in its chat."); }
    catch (e) { host.toast(String(e)); test.disabled = false; }
  };
  const small = (glyph: IconName, label: string, run: () => void) => {
    const b = el("button", "icon-btn");
    b.append(icon(glyph, 14));
    b.title = label;
    b.setAttribute("aria-label", `${label}: ${t.title}`);
    b.onclick = run;
    return b;
  };
  const onoff = toggle(!!t.enabled, async (on) => {
    try { await host.http("POST", path, undefined, { enabled: on }); } catch (e) { host.toast(String(e)); onoff.classList.toggle("on", !on); }
    await shown?.load();
  });
  onoff.title = t.enabled ? "On: switch off to pause it" : "Paused: switch on to go on watching";
  onoff.setAttribute("aria-label", t.title);
  onoff.setAttribute("aria-checked", String(!!t.enabled));
  r.append(test, small("Pencil", "Edit", () => form(pid, t.on, t)), small("Trash2", "Delete", () => ask(t.id)), onoff);
  return r;
}

// ---------------------------------------------------------------- a page of the sheet

/** A page over Edit scout, which is put back as it was left (what was typed there too) by `back`. */
function page(title: string, canLeave = true) {
  const card = document.getElementById("settings-card")!;
  const under = [...card.children], at = card.querySelector(".set-body")?.scrollTop ?? 0;
  const back = () => {
    card.replaceChildren(...under);
    card.querySelector(".set-body")!.scrollTop = at;
    void shown?.load();
  };
  const made = sheetPage(title, canLeave ? back : undefined, "back");
  made.body.classList.add("scout-form", "trigger-form");
  card.replaceChildren(made.head, made.body, made.foot);
  return { ...made, back };
}

/** A setting on a page: its name, the control and a line on what it means. */
function field(label: string, control: HTMLElement, hint = ""): HTMLElement {
  const f = el("div", "scout-field");
  f.append(el("label", "", label), control);
  if (hint) f.append(el("p", "trigger-hint dim small", hint));
  return f;
}

function input(value: string, placeholder: string, name: string, code = false): HTMLInputElement {
  const i = el("input", "scout-name-input" + (code ? " code" : "")) as HTMLInputElement;
  Object.assign(i, { value, placeholder, name, spellcheck: !code, autocomplete: "off" });
  return i;
}

function area(value: string, placeholder: string, name: string, rows: number, code = false): HTMLTextAreaElement {
  const a = el("textarea", "scout-goal-input trigger-area" + (code ? " code" : "")) as HTMLTextAreaElement;
  Object.assign(a, { value, placeholder, name, rows, spellcheck: !code });
  return a;
}

function select(options: [string, string][], value: string, name: string): HTMLSelectElement {
  const s = el("select", "model-choice") as HTMLSelectElement;
  s.name = name;
  for (const [v, label] of options) s.add(new Option(label, v));
  s.value = value;
  return s;
}

/** A switch with its name and, under it, what it means. */
function flip(label: string, hint: string, on: boolean, change: (on: boolean) => void) {
  const r = el("div", "ask-row"), words = el("span", "ask-words"), line = el("span", "dim small ask-hint", hint);
  words.append(el("span", "", label), line);
  const t = toggle(on, (v) => { t.setAttribute("aria-checked", String(v)); change(v); }) as HTMLButtonElement;
  t.setAttribute("aria-label", label);
  t.setAttribute("aria-checked", String(on));
  r.append(words, t);
  return { box: r, set: (v: boolean) => { t.classList.toggle("on", v); t.setAttribute("aria-checked", String(v)); },
    allow: (v: boolean, why = hint) => { t.disabled = !v; line.textContent = why; } };
}

const lines = (a: HTMLTextAreaElement) => a.value.split("\n").map((l) => l.trim()).filter(Boolean);

const EVERY: [string, string][] = [["60", "Every minute"], ["300", "Every 5 minutes"], ["900", "Every 15 minutes"], ["1800", "Every 30 minutes"],
  ["3600", "Every hour"], ["21600", "Every 6 hours"], ["86400", "Every day"]];

/** How often, with a time set elsewhere (`vision trigger`) kept among the choices. */
function everyChoices(now: number): [string, string][] {
  if (EVERY.some(([v]) => Number(v) === now)) return EVERY;
  return [...EVERY, [String(now), now % 60 ? `Every ${now} seconds` : `Every ${now / 60} minutes`]];
}

// ---------------------------------------------------------------- the forms

/** Add a trigger of this kind, or change `t`. */
function form(pid: string, kind: Kind, t?: Json) {
  const { body, foot, fail, back } = page(t ? "Edit trigger" : KINDS.find(([k]) => k === kind)![1]);
  let work = !!t?.work;
  const title = input(t?.title ?? "", { check: "Checkout is up", github: "CI on main", webhook: "Uptime alerts" }[kind], "title");
  title.maxLength = 80;
  body.append(field("Name", title));
  const alone = flip("Start work without asking me", "It starts on what needs doing by itself. Merging stays yours.", work, (on) => (work = on));

  const own = kind === "check" ? checkFields(body, t) : kind === "github" ? githubFields(body, t, (may, events) => {
    title.placeholder = events === "ci" ? "CI on main" : "New bugs";
    if (!may) { work = false; alone.set(false); }
    alone.allow(may, may ? undefined : "Only for issues from members, since anyone can open one. Merging stays yours.");
  }) : webhookFields(body, t);

  const ask = area(t?.ask ?? "", "Work out why, and what I should do", "ask", 2);
  const gather = area((t?.gather ?? []).join("\n"), "docker logs --tail 200 shop", "gather", 2, true);
  body.append(field("What to look into", ask, "Left empty, it goes by the scout's goal."),
    field("Commands whose output it may read", gather, "One a line, 5 at most. Vision runs them when it wakes. While it looks, the scout can't run any itself."), alone.box);
  if (t && kind === "webhook") body.append(field("Address", valueRow(host.address() + t.path, "address"), t.secret_in_url ? "Its secret goes on the end, after a slash." : ""), newSecret(pid, t));

  const go = el("button", "primary", t ? "Save trigger" : "Add trigger") as HTMLButtonElement;
  go.onclick = async () => {
    if (!title.value.trim()) { fail("Give it a name first."); title.focus(); return; }
    go.disabled = true;
    try {
      const made = await host.http("POST", `projects/${pid}/triggers${t ? `/${t.id}` : ""}`, undefined,
        { on: kind, title: title.value.trim(), ask: ask.value.trim(), gather: lines(gather), work, ...own() });
      back();
      if (made?.secret) secretPage(made);
    } catch (e) { fail(String(e)); go.disabled = false; }
  };
  const cancel = el("button", "link", "Cancel");
  cancel.onclick = back;
  foot.append(cancel, go);
  title.focus();
}

function checkFields(body: HTMLElement, t?: Json): () => Json {
  let cmd = !!t?.cmd;
  const target = input(t?.cmd ?? t?.url ?? "", "", "target", true);
  const every = select(everyChoices(t?.every ?? 60), String(t?.every ?? 60), "every");
  const when = select([["state", "It goes down"], ["change", "Its output changes"], ["match", "A text shows up"],
    ...(t?.when === "ok" ? [["ok", "The command starts to succeed"] as [string, string]] : [])], t?.when ?? "state", "when");
  const pattern = input(t?.pattern ?? "", "no space left", "pattern", true);
  const patternField = field("The text", pattern, "Plain words work, and so does a pattern like 9[0-9]%.");
  const down = el("p", "trigger-hint dim small");
  const draw = () => {
    target.placeholder = cmd ? "curl -fsS https://shop.example/health" : "https://shop.example/health";
    patternField.hidden = when.value !== "match";
    down.hidden = when.value !== "state";
    down.textContent = cmd ? "Down is when the command fails twice in a row." : "Down is when the page answers with an error, or not at all, twice in a row.";
  };
  when.onchange = draw;
  const what = segmented([["url", "A page"], ["cmd", "A command"]], cmd ? "cmd" : "url", (v) => { cmd = v === "cmd"; draw(); target.focus(); });
  const whenField = field("Wake it when", when);
  whenField.append(down);
  const pair = el("div", "trigger-pair");
  pair.append(field("How often", every), whenField);
  const checked = field("Check", what);
  checked.append(target);
  body.append(checked, pair, patternField);
  draw();
  return () => ({ [cmd ? "cmd" : "url"]: target.value.trim(), every: Number(every.value), when: when.value, pattern: when.value === "match" ? pattern.value : "" });
}

/** `mayWork`: whether it may start work alone, told on every change (issues: only from members). */
function githubFields(body: HTMLElement, t: Json | undefined, mayWork: (may: boolean, events: string) => void): () => Json {
  let events: string = t?.events ?? "ci", from = t?.from === "members" ? "members" : "anyone";
  const repo = input(t?.repo ?? "", "owner/name", "repo", true);
  const branch = input(t?.branch ?? "", "The default branch", "branch"), label = input(t?.label ?? "", "Any label", "label");
  const branchField = field("Branch", branch), labelField = field("Label", label);
  const fromField = field("Opened by", segmented([["anyone", "Anyone"], ["members", "Members only"]], from, (v) => { from = v; draw(); }),
    "Members are the repository's owners, members and collaborators.");
  const draw = () => {
    branchField.hidden = events !== "ci";
    labelField.hidden = fromField.hidden = events !== "issues";
    mayWork(events === "ci" || from === "members", events);
  };
  body.append(field("Wake it when", segmented([["ci", "A CI run fails"], ["issues", "An issue is opened"]], events, (v) => { events = v; draw(); })),
    field("Repository", repo, "Left empty, it's the one in the scout's folder."), branchField, labelField, fromField);
  draw();
  return () => ({ events, repo: repo.value.trim(), ...(events === "ci" ? { branch: branch.value.trim() } : { label: label.value.trim(), from }) });
}

function webhookFields(body: HTMLElement, t?: Json): () => Json {
  let inUrl = !!t?.secret_in_url;
  const only = area((t?.only ?? []).join("\n"), "heartbeat.status=0", "only", 1, true), key = input(t?.key ?? "", "monitor.name", "key", true);
  body.append(field("Only when", only, "A field and its value, one a line. Left empty, every call wakes it."),
    field("What it's about", key, "The field that names it, so repeats count as one."),
    flip("Put the secret in the address", "For programs that can't send a header. Addresses end up in logs, so leave it off if you can.", inUrl, (on) => (inUrl = on)).box);
  return () => ({ only: lines(only), key: key.value.trim(), secret_in_url: inUrl });
}

/** A new secret for a webhook, asked about first: whatever still sends the old one is locked out. */
function newSecret(pid: string, t: Json): HTMLElement {
  const box = el("div", "trigger-secret-row");
  const rest = () => {
    const b = el("button", "chip-btn bordered", "New secret");
    b.onclick = () => {
      const no = el("button", "chip-btn bordered", "Cancel"), yes = el("button", "chip-btn bordered danger", "Make a new one") as HTMLButtonElement;
      no.onclick = rest;
      yes.onclick = async () => {
        yes.disabled = true;
        try { const made = await host.http("POST", `projects/${pid}/triggers/${t.id}/secret`); rest(); secretPage({ ...t, ...made }); }
        catch (e) { host.toast(String(e)); rest(); }
      };
      box.replaceChildren(el("span", "small", "The old secret stops working at once."), no, yes);
    };
    box.replaceChildren(b);
  };
  rest();
  return box;
}

/** A value to copy: in full, on as many lines as it takes. */
function valueRow(value: string, name: string): HTMLElement {
  const r = el("div", "trigger-value");
  r.dataset.name = name;
  r.append(el("code", "", value), copyButton(() => value, "Copy"));
  return r;
}

/** A webhook's address and secret, the one time they can be read. */
function secretPage(t: Json) {
  const { body, foot, back } = page("Copy the secret now", false);
  const url = host.address() + t.path + (t.secret_in_url ? `/${t.secret}` : "");
  body.append(el("p", "trigger-intro", "This is the only time it's shown. If it gets lost, make a new one in Edit trigger."));
  const local = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])[:/]/.test(url);
  body.append(field(t.secret_in_url ? "Address, with the secret in it" : "Address", valueRow(url, "address"),
    local ? "This one works on this computer. For a program on another, use this computer's name or IP in place of 127.0.0.1." : ""));
  if (!t.secret_in_url) body.append(field("Secret", valueRow(t.secret, "secret"), "Sent as a header: Authorization: Bearer, then the secret."));
  body.append(field("Try it", valueRow(`curl -X POST ${t.secret_in_url ? "" : `-H 'Authorization: Bearer ${t.secret}' `}-d hello ${url}`, "curl")));
  const done = el("button", "primary", "Done");
  done.onclick = back;
  foot.append(done);
}
