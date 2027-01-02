// Permissions: what a brain may do without asking, on the computer that is picked. Three lists of rules in Vision's config
// (`GET/POST /permissions`, vision/permissions.py): asks first, always allowed (exceptions to what asks) and never allowed;
// and, read only, Claude Code's own rules. Each rule is said in words, with one button for all that can be done to it.

import { IconName, icon } from "../icons";
import { isDesktop } from "../platform";
import { Json, el } from "../render";
import type { Page, Place, SettingsHost } from "./index";
import { add, button, fold, menu, note, picker, section, setRow, words } from "./ui";

type Kind = "allow" | "ask" | "deny";
const KINDS: Record<Kind, { title: string; does: string; icon: IconName; hint: string; none: string }> = {
  ask: { title: "Ask me first", does: "Ask first", icon: "Hand", hint: "Waits for your yes, here or on your phone.", none: "Nothing asks first." },
  allow: { title: "Always allow", does: "Always allow", icon: "Check", hint: "Runs without asking, even when a rule above covers it.", none: "No exceptions." },
  deny: { title: "Never allow", does: "Never allow", icon: "Ban", hint: "Refused every time, in every mode.", none: "Nothing is ruled out." },
};
const ORDER: Kind[] = ["ask", "allow", "deny"];

export const page: Page = {
  id: "permissions",
  label: "Permissions",
  icon: "ShieldCheck",
  words: "rules approve",
  lead: (host) => `What Vision may do on ${host.machine() || "this computer"}. Anything without a rule just runs in Auto mode.`,
  async build(body, host, place) {
    let data: Json;
    try {
      data = await host.http("GET", "permissions");
    } catch {
      body.append(el("p", "set-wait", `${isDesktop && host.local() ? "This computer's Vision" : `Vision on ${host.machine() || "that computer"}`} is too old to change permissions from here. Update it to see them.`));
      return;
    }
    draw(body, host, place, data);
  },
};

/** `at`: the rule whose button gets the keyboard, now that it stands elsewhere. */
function draw(body: HTMLElement, host: SettingsHost, place: Place, data: Json, at = "") {
  let form: HTMLElement | null = null;
  const save = async (change: Json, rule = ""): Promise<string> => {
    try {
      draw(body, host, place, await host.http("POST", "permissions", undefined, change), rule);
      return "";
    } catch (err) { return String(err).replace(/^Error: /, ""); }
  };
  const close = () => {
    form?.remove();
    form = null;
    open.setAttribute("aria-expanded", "false");
  };
  const open = button("Add a rule", () => {
    if (form) { close(); return; }
    body.prepend(form = ruleForm(data, save, () => { close(); open.focus({ preventScroll: true }); }));
    open.setAttribute("aria-expanded", "true");
    form.querySelector("input")!.focus();
  }, { icon: "Plus", cls: "primary perm-open" });
  open.setAttribute("aria-expanded", "false");
  place.side.replaceChildren(open);

  const edit = (rule: string, kind: Kind, row: HTMLElement) => {
    const inPlace = ruleForm(data, save, () => { inPlace.replaceWith(row); row.querySelector("button")!.focus({ preventScroll: true }); }, { rule, kind });
    row.replaceWith(inPlace);
    const input = inPlace.querySelector("input")!;
    input.focus();
    input.select();
  };
  const row = (rule: string, kind: Kind) => ruleRow(host, rule, kind, async (to) => {
    const no = await save(moved(data, rule, to), rule);
    if (no) host.toast(no);
  }, edit);

  const closed = !body.querySelector(".perm-builtin[open]");
  body.replaceChildren();
  for (const kind of ORDER) {
    const k = KINDS[kind], box = section(k.title), title = box.querySelector(".set-title")!;
    title.prepend(icon(k.icon, 18));
    title.append(el("small", "", k.hint));
    box.dataset.kind = kind;
    const rules = (data[kind] ?? []) as string[], first = rules.filter((r) => data.builtin?.includes(r)), few = first.length < 2;
    add(box, ...rules.filter((r) => few || !first.includes(r)).map((r) => row(r, kind)));
    // What Vision came with is put together: what the user ruled on is what they look for.
    if (!few) {
      const rest = fold(`${first.length} rules Vision starts with`, named(first), ...first.map((r) => row(r, kind)));
      rest.classList.add("perm-builtin");
      if (!closed || (at && first.includes(at))) (rest as HTMLDetailsElement).open = true;
      add(box, rest);
    }
    if (!rules.length) add(box, el("div", "set-row perm-empty dim", k.none));
    body.append(box);
  }
  body.append(note("Open chats take a change from their next step. A chat running in a terminal takes it when it starts again."));

  const more = section("How far these reach", whoFold());
  if (data.claude) add(more, claudeFold(data.claude));
  body.append(more);
  if (at) body.querySelector<HTMLElement>(`[data-rule="${CSS.escape(at)}"] button`)?.focus({ preventScroll: true });
}

/** What to send for `rule` to stand in the list `to` (null: in none): every list it touches, whole. `as`: reworded on the way. */
function moved(data: Json, rule: string, to: Kind | null, as = rule): Json {
  const change: Json = {};
  for (const k of ORDER) {
    const had = (data[k] ?? []) as string[], at = had.indexOf(rule), next = had.filter((r) => r !== rule && r !== as);
    // Reworded where it was, it keeps its place in the list.
    if (k === to) next.splice(at < 0 ? next.length : at, 0, as);
    if (next.length !== had.length || next.some((r, i) => r !== had[i])) change[k] = next;
  }
  return change;
}

/** The first few of them, by what each names. */
function named(rules: string[]): (Node | string)[] {
  const names = [...new Set(rules.map((r) => (r.match(/^\w+\((.*?)(?::\*| \*)?\)$/)?.[1] ?? r)))];
  const out: (Node | string)[] = [];
  names.slice(0, 3).forEach((n, i) => out.push(...(i ? [i === Math.min(names.length, 3) - 1 && names.length <= 3 ? " and " : ", "] : []), el("code", "", n)));
  return names.length > 3 ? [...out, ` and ${names.length - 3} more`] : out;
}

/** One rule: what it means in words, and a button that says what it does and opens all that can be done to it. */
function ruleRow(host: SettingsHost, rule: string, kind: Kind, put: (to: Kind | null) => void, edit: (rule: string, kind: Kind, row: HTMLElement) => void): HTMLElement {
  const b = button(KINDS[kind].does, (e) => {
    e.stopPropagation();
    menu(host, b, "What this rule does", [
      ...(["allow", "ask", "deny"] as Kind[]).map((k) => ({ label: KINDS[k].does, icon: KINDS[k].icon, on: k === kind, run: () => { if (k !== kind) put(k); } })),
      "line",
      { label: "Edit rule", icon: "Pencil", run: () => edit(rule, kind, row) },
      { label: "Remove rule", icon: "Trash2", bad: true, run: () => put(null) },
    ]);
  });
  b.append(icon("ChevronDown", 16));
  b.setAttribute("aria-haspopup", "menu");
  const row = words(setRow("", "", b), rule), label = row.querySelector(".set-label")!;
  label.append(...describe(rule));
  row.classList.add("perm-row");
  row.dataset.rule = rule;
  row.title = rule;
  return row;
}

/** A new rule, or one being edited: a command (`git push`, made into `Bash(git push:*)`) or a rule as Claude Code writes them.
 *  Saving draws the page anew; what the computer has against it is said right here. */
function ruleForm(data: Json, save: (change: Json, rule: string) => Promise<string>, cancel: () => void, was?: { rule: string; kind: Kind }): HTMLElement {
  const form = el("form", "perm-form"), input = el("input", "set-field perm-input") as HTMLInputElement, line = el("div", "perm-line"), label = el("label", "", "Command or rule") as HTMLLabelElement;
  input.id = label.htmlFor = was ? "perm-edit" : "perm-new";
  Object.assign(input, { placeholder: "git push, or a rule like Edit(.env)", autocomplete: "off", spellcheck: false });
  let kind: Kind = was?.kind ?? "ask";
  const does = picker((["ask", "allow", "deny"] as Kind[]).map((k) => [k, KINDS[k].does]), kind, (v) => { kind = v as Kind; });
  does.setAttribute("aria-label", "What the rule does");
  line.append(input, does);
  const preview = el("div", "dim small perm-preview"), go = button(was ? "Save" : "Add rule", () => {}, { cls: "primary perm-add-btn" }), buttons = el("div", "set-buttons");
  preview.setAttribute("role", "status");
  go.type = "submit";
  buttons.append(button("Cancel", cancel), go);
  const show = () => {
    const rule = toRule(input.value);
    preview.classList.remove("error");
    preview.replaceChildren(...(rule ? [...describe(rule), " · ", el("code", "", rule)] : ["Type how a command starts. Anything that starts that way follows the rule."]));
    go.disabled = !rule;
  };
  input.value = was?.rule ?? "";
  input.oninput = show;
  form.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); } };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const rule = toRule(input.value);
    if (!rule || go.disabled) return;
    go.disabled = true;
    const change = moved(data, was?.rule ?? rule, kind, rule);
    if (!Object.keys(change).length) { cancel(); return; }  // it stands there already
    const no = await save(change, rule);
    if (!no) return;
    go.disabled = false;
    preview.classList.add("error");
    preview.textContent = no;
  };
  form.append(label, line, preview, buttons);
  show();
  return form;
}

/** What was typed, as a rule: a rule (or a try at one, which the computer then explains) stays as it is;
 *  anything else is the start of a shell command. */
export function toRule(typed: string): string {
  const text = typed.trim();
  if (!text) return "";
  if (/^([A-Z*?][A-Za-z0-9_*?]*|mcp__[A-Za-z0-9_*?]+)(\(.*\))?$/.test(text) || /^[A-Z][A-Za-z0-9_]*\(/.test(text)) return text;
  const command = text.replace(/\s*(:\*|\*)$/, "").trim();
  return command ? `Bash(${command}:*)` : "";
}

/** A rule in words, with what it names set as code: `Bash(git push:*)` is "Run commands starting with git push". */
export function describe(rule: string): Node[] {
  const m = rule.match(/^([A-Za-z0-9_*?]+)(?:\((.*)\))?$/);
  if (!m) return [document.createTextNode(rule)];
  const tool = m[1];
  const spec = m[2] === undefined || m[2].trim() === "" || m[2].trim() === "*" ? "" : m[2];
  const words = (...parts: (string | [string])[]) => parts.map((p) => (typeof p === "string" ? document.createTextNode(p) : el("code", "", p[0])));
  if (tool === "Bash") {
    if (!spec) return words("Run any shell command");
    const prefix = spec.match(/^(.*?)(?::\*| \*)$/);
    return prefix ? words("Run commands starting with ", [prefix[1]]) : words("Run exactly ", [spec]);
  }
  const files: Record<string, [string, string]> = {
    Edit: ["Edit any file", "Edit files matching "], Write: ["Create or overwrite any file", "Create or overwrite files matching "],
    Read: ["Read any file", "Read files matching "], NotebookEdit: ["Edit any notebook", "Edit notebooks matching "],
    Glob: ["List files anywhere", "List files matching "], Grep: ["Search inside any file", "Search inside files matching "],
  };
  if (files[tool]) return spec ? words(files[tool][1], [spec]) : words(files[tool][0]);
  if (tool === "WebFetch") {
    if (!spec) return words("Fetch any web page");
    return spec.startsWith("domain:") ? words("Fetch pages from ", [spec.slice(7)]) : words("Fetch ", [spec]);
  }
  if (tool === "WebSearch") return words("Search the web");
  if (tool.startsWith("mcp__")) {
    const [, server = "", name = ""] = tool.split("__");
    if (!name || name === "*") return words("Use any tool from the ", [server], " connector");
    return words("Use ", [name.replace(/\*/g, "…")], " from ", [server === "*" ? "any connector" : server]);
  }
  return spec ? words("Use ", [tool], " on ", [spec]) : words("Use ", [tool]);
}

/** Which brains hold to the rules and which are only told them. */
function whoFold(): HTMLElement {
  const rows: [string, string][] = [
    ["Claude", "Follows every rule: Claude Code enforces them as its own."],
    ["Local models", "Follow every rule: Vision runs their tools and checks each call."],
    ["Grok and other agents", "Never allow is enforced. Ask first is only asked of them in their instructions."],
    ["Codex", "Gets the rules in its instructions only. For a hard limit, give it the read-only sandbox."],
  ];
  return fold("Who follows these rules", "Claude and local models keep to all of them. Others are told them, and not all is enforced.", ...rows.map(([who, what]) => {
    const row = setRow(who, what, el("span"));
    row.lastElementChild!.remove();
    row.classList.add("perm-who");
    return row;
  }));
}

/** Claude Code's own rules, from its settings.json: shown, never changed here. */
function claudeFold(claude: Json): HTMLElement {
  const rows = ORDER.flatMap((kind) => ((claude[kind] ?? []) as string[]).map((rule) => {
    const row = setRow("", "", el("span", "dim small perm-kind", KINDS[kind].does));
    row.querySelector(".set-label")!.append(...describe(rule));
    row.classList.add("perm-row", "readonly");
    row.title = rule;
    return row;
  }));
  const box = fold("Claude Code's own rules", ["Claude chats follow these too. They live in ", el("code", "", claude.path), ", so change them there."], ...rows);
  box.classList.add("perm-claude");
  return box;
}
