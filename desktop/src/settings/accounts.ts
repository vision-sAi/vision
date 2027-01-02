// Accounts: the logins and API keys each provider runs on (several where it can have them; which one a new chat
// starts on is in New chats), and adding another: a sign-in in the browser, or a pasted key. Then the plans' usage and the
// subscriptions' own install and sign-in.

import { openUrl } from "../platform";
import { icon } from "../icons";
import { Json, el } from "../render";
import { accountName } from "../secret";
import { subscriptions } from "../setup";
import * as usage from "../usage";
import type { Page, SettingsHost } from "./index";
import { closeSettings, refresh } from "./index";
import { NO_PLAN, orderList } from "../whenout";
import { add, button, heading, note, section, setRow, toggle, words } from "./ui";

/** Whose key a pasted one is, by its prefix, as the computer will file it (vision/accounts.py KEY_SHAPES). */
const KEY_SHAPES: [string, string][] = [
  ["sk-ant-api", "Claude"], ["sk-ant-", ""], ["sk-or-", "OpenRouter"], ["gsk_", "Groq"], ["xai-", "xAI"], ["sk-", "OpenAI"],
];
export function keyOwner(key: string): string {
  const k = key.trim();
  return KEY_SHAPES.find(([prefix]) => k.startsWith(prefix))?.[1] ?? "";
}

/** A reset time as people say it: "4 PM", "4:30 PM", and the day when it is not today. */
function clock(ts: number): string {
  const d = new Date(ts * 1000);
  const time = d.toLocaleTimeString("en-US", d.getMinutes() ? { hour: "numeric", minute: "2-digit" } : { hour: "numeric" });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString("en-US", { weekday: "short" })} ${time}`;
}

/** What a row says under the account: how much of its plan's session is used, or how a key is billed. */
function about(a: Json): string {
  if (a.kind === "key") return "Billed by the token, no plan limits";
  if (a.kind === "none") return "Sign in to use it";
  const used = a.usage?.used_percent;
  if (typeof used !== "number") return "";
  const resets = a.usage?.resets_at && a.usage.resets_at * 1000 > Date.now() ? ` · resets ${clock(a.usage.resets_at)}` : "";
  return `Session ${Math.round(used)}% used${resets}`;
}

function accountRow(host: SettingsHost, p: Json, a: Json, look: boolean): HTMLElement {
  const name = el("div", "acct-name");
  name.append(accountName(String(a.label ?? a.id)));
  name.classList.add("set-label");
  if (a.plan) name.append(el("span", "acct-tag", a.plan));
  const hint = el("div", "dim small set-hint", about(a));
  const text = el("div", "set-text");
  text.append(name, hint);
  const side = el("div", "set-buttons acct-side");
  if (a.id !== "main") {
    const remove = el("button", "icon-btn acct-remove");
    remove.title = "Remove this account";
    remove.setAttribute("aria-label", `Remove this ${p.label} ${a.kind === "key" ? "key" : "account"}`);
    remove.append(icon("X", 17));
    remove.onclick = async () => {
      try { await host.http("POST", "accounts/remove", undefined, { provider: p.provider, account: a.id }); refresh("accounts"); }
      catch (e) { host.toast(String(e)); }
    };
    side.append(remove);
  }
  const row = el("div", "set-row acct-row");
  row.append(text, side);
  // A login's figure is read when the page opens if the computer has none, or only an old one, to show.
  if (look && a.kind === "login" && (!a.usage || Date.now() / 1000 - (a.usage.at ?? 0) > 600)) {
    host.http("GET", "usage", { provider: p.provider, account: a.id, wait: true }).then((got) => {
      const w = got?.providers?.[0]?.windows?.[0];
      if (w && hint.isConnected) hint.textContent = about({ ...a, usage: { used_percent: w.used_percent, resets_at: w.resets_at } });
    }).catch(() => { /* the row stands without a figure */ });
  }
  return row;
}

/** "Sign in to another account": the provider's own sign-in, in the browser on the computer. While it waits on
 *  the browser the row says so, with the page to open again (a tab closed by mistake) and a way to give up. */
function loginRow(host: SettingsHost, p: Json, busy: boolean, page: string): HTMLElement {
  if (busy) {
    const side = el("div", "set-buttons");
    if (page) side.append(button("Open page", () => { openUrl(page).catch((e) => host.toast(String(e))); }));
    side.append(button("Cancel", async () => {
      try { await host.http("POST", "accounts/login/cancel", undefined, { provider: p.provider }); }
      catch (e) { host.toast(String(e)); }
    }));
    const row = setRow("Waiting for the browser", `Sign in there as the other account and approve ${p.provider === "claude" ? "Claude Code" : p.label}.`, side);
    row.classList.add("acct-wait");
    return row;
  }
  const row = el("button", "set-row acct-add") as HTMLButtonElement;
  row.append(icon("Plus", 16), el("span", "", "Sign in to another account"));
  row.onclick = async () => {
    row.disabled = true;
    try { await host.http("POST", "accounts/login", undefined, { provider: p.provider }); refresh("accounts"); }
    catch (e) { row.disabled = false; host.toast(String(e)); }
  };
  return row;
}

/** One box for any key: it says whose the key is as it is pasted, and Add files it there once it works. */
function keySection(host: SettingsHost): HTMLElement {
  const input = el("input", "set-field acct-key") as HTMLInputElement;
  input.type = "password"; input.placeholder = "Paste an API key"; input.autocomplete = "off"; input.spellcheck = false;
  input.setAttribute("aria-label", "API key");
  const found = el("span", "acct-found"), HINT = "Paste any key. Vision works out whose it is and checks it works.", under = note(HINT);
  found.setAttribute("role", "status");
  under.setAttribute("role", "status");
  const put = button("Add", () => void go(), { cls: "primary" });
  put.disabled = true;
  input.oninput = () => {
    const owner = keyOwner(input.value);
    found.replaceChildren(...(owner ? [icon("Check", 14), el("span", "", owner)] : []));
    put.disabled = !input.value.trim();
    under.classList.remove("bad");
    under.textContent = HINT;
  };
  async function go() {
    if (!input.value.trim() || put.disabled) return;
    put.disabled = true; put.textContent = "Checking…";
    try {
      const got = await host.http("POST", "accounts/key", undefined, { key: input.value });
      host.toast(got.endpoint ? `${got.label} added: its models are in the model menu.` : `${got.label} key added.`);
      refresh("accounts");
    } catch (e) {
      under.classList.add("bad");
      under.textContent = String(e).replace(/^Error: /, "");
      put.disabled = false; put.textContent = "Add";
    }
  }
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); void go(); } });
  const row = words(el("div", "set-row acct-key-row"), "api key paste token");
  row.append(input, found, put);
  return section("Add an API key", row, under);
}

/** Usage: how much is used, and one switch that says what happens when it runs out, in one sentence of its own,
 * with the accounts to carry on with under it, once it is on, in the order to try them. */
function whenOut(host: SettingsHost, view: Json, first: HTMLElement[]): HTMLElement {
  const box = section("Usage");
  box.classList.add("when-out");
  const set = async (body: Json, redraw = false) => {
    try { view = await host.http("POST", "usage_order", undefined, body); } catch (e) { host.toast(String(e)); }
    if (redraw) draw();
  };
  const draw = () => {
    const held = box.querySelector(".toggle")?.contains(document.activeElement);
    box.replaceChildren(heading("Usage", box));
    add(box, ...first);
    const flip = toggle(!!view.on && !!view.can, (on) => { void set({ on }, true); });
    const hint = view.can ? "Chats and their agents carry on with the next one below. They don't wait for the reset." : `${NO_PLAN}. Add one above.`;
    const row = setRow("Use another account when usage runs out", hint, flip);
    row.classList.add("when-out-switch");
    if (!view.can) { row.classList.add("off"); flip.disabled = true; }
    add(box, words(row, "limit reset fallback order switch"));
    if (held) flip.focus({ preventScroll: true });
    if (!view.on || !view.can) return;
    const order = el("div", "set-row order-box");
    order.append(orderList(view, view.rows ?? [], (rows) => { void set({ rows }); }));
    const under = note("Tried from the top. A chat's own choice is in its model menu.");
    if (!view.automatic) under.append(" ", button("Work the order out for me", () => { void set({ automatic: true }, true); }, { cls: "link-btn" }));
    add(box, order, under);
  };
  draw();
  return box;
}

export const page: Page = {
  id: "accounts",
  label: "Accounts",
  icon: "KeyRound",
  words: "subscription plan login sign in",
  lead: (host) => `The subscriptions and API keys that chats on ${host.machine() || "this computer"} run on.`,
  async build(body, host, place) {
    // A computer whose Vision predates accounts has no list to give: the page is then the two rows below.
    const data: Json | null = await host.http("GET", "accounts").catch(() => null);
    const here = host.local() && !host.other;  // what opens a browser on that computer, or runs its command line, is done at it
    for (const p of data?.providers ?? []) {
      const rows = (p.accounts ?? []).map((a: Json) => words(accountRow(host, p, a, !place.glance), p.label));
      if (p.can_add?.login && here) rows.push(loginRow(host, p, (data!.signing_in ?? []).includes(p.provider), data!.sign_in_pages?.[p.provider] ?? ""));
      body.append(section(p.label, ...rows));
    }
    if (data) {
      if ((data.providers ?? []).some((p: Json) => (p.accounts ?? []).length > 1)) body.append(note("Which one new chats start on is in New chats."));
      body.append(keySection(host));
    }

    // (Usage is of the computer this window talks to.)
    const used = host.other ? [] : [words(setRow("Subscription usage", "How much of each plan's session and week is used, and when they reset.", button("Show…", () => void usage.open())), "limit left")];
    // (A computer whose Vision is older has no order to give: the section is then the one row.)
    const order: Json | null = data ? await host.http("GET", "usage_order").catch(() => null) : null;
    if (order) body.append(whenOut(host, order, used));
    else if (used.length) body.append(section("Usage", ...used));
    if (here) {
      body.append(section("Subscriptions", setRow("Claude, ChatGPT, Grok", "Install and sign in to the subscriptions Vision works through.",
        button("Manage…", () => { closeSettings(); subscriptions(false); }))));
    }
    if (!body.children.length) body.append(el("p", "set-wait", `Vision on ${host.machine()} is too old to list its accounts here. Update it to see them.`));
  },
};
