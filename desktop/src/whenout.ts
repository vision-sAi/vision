// When usage runs out: the words for a chat's three choices, and the list of plans to carry on with, in the order
// to try them (vision/usageorder.py). Settings › Accounts shows the list for every chat; a chat that wants its own
// order shows it in its model menu.

import { icon } from "./icons";
import { logoOf } from "./logos";
import { Json, el } from "./render";
import { accountName } from "./secret";

export type Mode = "wait" | "default" | "custom";

export const WORDS: Record<Mode, string> = {
  wait: "Wait for the reset",
  default: "Use another account",
  custom: "Use another, in my own order…",
};
export const NO_PLAN = "Needs another login or provider";

/** What a chat does: its own say, else what Settings has for every chat. */
export const modeOf = (own: string, on: boolean): Mode => (own === "wait" || own === "default" || own === "custom" ? own : on ? "default" : "wait");

const same = (a: Json, b: Json) => a.provider === b.provider && (a.account || "") === (b.account || "");

/** The plans a chat on `provider` and `account` would go to, in order: its provider's other ones come first while the
 * order is worked out, as the computer does it (usageorder.order). `view`: what GET /usage_order answers. */
export function nextPlans(view: Json, provider: string, account: string): Json[] {
  const rows: Json[] = (view.rows ?? []).filter((r: Json) => !(r.provider === provider && (r.account || "main") === (account || "main")));
  return view.automatic ? [...rows.filter((r) => r.provider === provider), ...rows.filter((r) => r.provider !== provider)] : rows;
}

/** A plan as its maker's mark and its login: [mark, the words beside it]. Every mark is drawn the same size. */
export function marked(provider: string, label: string): [HTMLElement, string] {
  const cut = label.indexOf(" · ");
  const maker = cut >= 0 ? label.slice(0, cut) : label;
  const logo = logoOf(provider);
  const mark = el("span", "order-mark", logo ? "" : maker.slice(0, 1).toUpperCase());
  if (logo) {
    mark.classList.add("logo");
    mark.innerHTML = logo;
  }
  mark.title = maker;
  return [mark, cut >= 0 ? label.slice(cut + 3) : label];
}

/** What a plan is called on screen: its kind ("Pro", "Max"), never the login's email, which a shared or streamed
 * screen would give away. Two plans of one kind at one maker are told apart by the start of the login alone. */
export function planName(plan: Json, plans: Json[]): string {
  const who = marked(plan.provider, String(plan.label ?? plan.provider))[1];
  if (plan.bills) return who;
  const short = who.includes("@") ? who.slice(0, 2) + "…" : who;
  if (!plan.plan) return short;
  const twins = plans.filter((p) => p.provider === plan.provider && !p.bills && (p.plan || "") === plan.plan).length > 1;
  return twins ? `${plan.plan} · ${short}` : plan.plan;
}

/** A login in a drop-down, where nothing can be blurred: an email keeps its first two letters and the rest is starred out, the same length
 * for every one (a shared or streamed screen would give the address away). */
export function starred(plan: Json): string {
  const who = marked(plan.provider, String(plan.label ?? plan.provider))[1];
  return plan.bills || !who.includes("@") ? who : who.slice(0, 2) + "*********";
}

/** "next" and the plan it is, as one quiet line: mark, then login. */
export function nextLine(plan: Json, lead: string, plans: Json[]): HTMLElement {
  const line = el("span", "menu-sub out-next");
  line.append(lead, marked(plan.provider, String(plan.label ?? plan.provider))[0], planName(plan, plans));
  return line;
}

function select(options: [string, string][], value: string, pick: (v: string) => void, title: string): HTMLSelectElement {
  const s = el("select", "order-pick") as HTMLSelectElement;
  s.title = title;
  for (const [v, label] of options) {
    const o = el("option", "", label) as HTMLOptionElement;
    o.value = v;
    if (v === value) o.setAttribute("selected", "");  // as an attribute too: a copy of the row (the menu easing to its size) keeps the pick
    s.append(o);
  }
  s.value = options.some(([v]) => v === value) ? value : "";
  s.onchange = () => pick(s.value);
  return s;
}

/**
 * The list: one row a plan, tried from the top. Each row names the account, the model and the effort to work with
 * there; its grip takes it to another place (dragged, or with the arrow keys), and it can be taken out. `view` is what GET /usage_order answers (its `plans` and
 * `models`); `change` gets the rows whenever they change.
 */
export function orderList(view: Json, rows: Json[], change: (rows: Json[]) => void, skip?: Json): HTMLElement {
  const box = el("div", "order-list");
  // (`skip`: the plan a chat is on. It can't go to that one, so its own order doesn't list it.)
  if (skip) view = { ...view, plans: (view.plans ?? []).filter((p: Json) => !same(p, skip)) };
  let list = rows.filter((r) => !skip || !same(r, skip)).map((r) => ({ ...r }));
  const out = () => change(list.map((r) => ({ provider: r.provider, account: r.account || "", model: r.model || "", effort: r.effort || "" })));
  const move = (from: number, to: number) => {
    const [moved] = list.splice(from, 1);
    list.splice(to, 0, moved);
    out(); draw();
  };
  // By pointer events, not the browser's own drag and drop: the Windows app's window takes that one for dropped files,
  // and a finger has none. The rows it passes step around it, so the grip stays in the page under the pointer.
  const drag = (e: PointerEvent, row: HTMLElement, from: number) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const id = e.pointerId;
    let to = from;
    row.classList.add("dragging");
    const beside = (x: Element | null) => (x instanceof HTMLElement && x.classList.contains("order-row") ? x : null);
    const middle = (x: HTMLElement) => { const r = x.getBoundingClientRect(); return r.top + r.height / 2; };
    const moving = (ev: PointerEvent) => {
      if (ev.pointerId !== id) return;
      for (let next = beside(row.nextElementSibling); next && ev.clientY > middle(next); next = beside(row.nextElementSibling)) { row.before(next); to++; }
      for (let prev = beside(row.previousElementSibling); prev && ev.clientY < middle(prev); prev = beside(row.previousElementSibling)) { row.after(prev); to--; }
      box.querySelectorAll(".order-n").forEach((n, i) => { n.textContent = String(i + 1); });
    };
    const end = (ev: PointerEvent) => {
      if (ev.pointerId !== id) return;
      removeEventListener("pointermove", moving);
      removeEventListener("pointerup", end);
      removeEventListener("pointercancel", end);
      row.classList.remove("dragging");
      if (ev.type === "pointercancel") draw(); else if (to !== from) move(from, to);
    };
    addEventListener("pointermove", moving);
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
  };
  const draw = () => {
    box.replaceChildren();
    list.forEach((r, i) => {
      const plan: Json = (view.plans ?? []).find((p: Json) => same(p, r)) ?? r;
      const row = el("div", "order-row");
      const grip = el("button", "order-grip", "⋮⋮");
      grip.title = "Drag to change the order, or use the arrow keys";
      grip.setAttribute("aria-label", `Place ${i + 1} of ${list.length}. Arrow keys change the order`);
      grip.onpointerdown = (e) => drag(e, row, i);
      grip.onclick = (e) => e.stopPropagation();
      grip.onkeydown = (e) => {
        const to = e.key === "ArrowUp" ? i - 1 : e.key === "ArrowDown" ? i + 1 : -1;
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault();
        e.stopPropagation();
        if (to < 0 || to >= list.length) return;
        move(i, to);
        box.querySelectorAll<HTMLElement>(".order-grip")[to].focus();
      };
      const name = el("div", "order-name");
      // The provider is its maker's own mark; the words beside it are the login.
      const full = String(plan.label ?? r.provider);
      const mark = marked(r.provider, full)[0];
      const label = accountName(marked(r.provider, full)[1], "order-label");
      name.append(el("span", "order-n", String(i + 1)), mark, label);
      if (plan.plan) name.append(el("span", "acct-tag", plan.plan));
      const models: Json[] = view.models?.[r.provider] ?? [];
      // Each row names its model and its effort outright: nothing is left to be guessed.
      if (!models.some((m) => m.id === r.model) && models.length) r.model = models.some((m) => m.id === plan.model) ? plan.model : models[0].id;
      const model = select(models.length ? models.map((m): [string, string] => [m.id, m.label]) : [[r.model || "", r.model || "Its usual model"]], r.model || "",
        (v) => { r.model = v; r.effort = ""; out(); draw(); }, "The model to work with on this plan");
      const efforts: Json[] = models.find((m) => m.id === r.model)?.efforts ?? [];
      if (efforts.length && !efforts.some((e) => e.id === r.effort)) r.effort = (efforts.find((e) => e.id === plan.effort) ?? efforts[Math.min(2, efforts.length - 1)]).id;
      const effort = select(efforts.map((e): [string, string] => [e.id, e.label]), r.effort || "", (v) => { r.effort = v; out(); }, "How hard it thinks there");
      effort.hidden = !efforts.length;
      const remove = el("button", "icon-btn order-remove");
      remove.title = "Take it out of the order";
      remove.append(icon("X", 14));
      remove.onclick = () => { list.splice(i, 1); out(); draw(); };
      const picks = el("div", "order-picks");
      picks.append(model, effort);
      row.append(grip, name, picks, remove);
      box.append(row);
    });
    const rest: Json[] = (view.plans ?? []).filter((p: Json) => !list.some((r) => same(p, r)));
    if (rest.length) {
      const add = select([["", "+ Add an account"], ...rest.map((p, i): [string, string] => [String(i), [marked(p.provider, String(p.label ?? p.provider))[0].title, starred(p), p.plan].filter(Boolean).join(" · ")])], "", (v) => {
        if (v === "") return;
        const p = rest[+v];
        list.push({ provider: p.provider, account: p.account, model: p.model ?? "", effort: p.effort ?? "" });
        out(); draw();
      }, "Add an account to the order");
      add.classList.add("order-add");
      box.append(add);
    }
    if (!list.length) box.prepend(el("div", "dim small order-empty", "Nothing to switch to: it waits for the reset."));
  };
  draw();
  return box;
}
