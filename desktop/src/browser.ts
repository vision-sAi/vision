// Browser transport. Requests use a session cookie; paired-machine keys are stored on the gateway.
import type { InvokeArgs, InvokeOptions } from "@tauri-apps/api/core";
import { Refused } from "./http";
import { read } from "./address";

interface Computer { id: string; url: string; name: string }
type Json = Record<string, any>;
const listeners = new Map<string, Set<(event: { payload: any }) => void>>();
let computers: Computer[] = [];
let current: Computer | null = null;
let socket: WebSocket | null = null;
let generation = 0;
let reconnect = 0;
let attempts = 0;
let connected = false;
let heardAt = 0;
let serverVersion = "";
let greeted = false;  // a computer has answered this page before
const machines = new Map<string, string>(); // a saved computer's id → which install it said it is
const CURRENT = "vision-web-computer";
const SIGNED_OUT = "vision-web-signed-out";

function clearBrowser() {
  window.dispatchEvent(new Event("vision-web-signout"));
  sessionStorage.removeItem(CURRENT);
  for (const key of ["unsent", "unread", "computers-seen"]) localStorage.removeItem(key);
}

function signedOut() {
  disconnect();
  clearBrowser();
  location.reload();
}

export const version = () => serverVersion;
/** The id the website knows this tab's computer by. "" before one is picked. */
export const currentComputer = () => current?.id ?? "";
/** …and the address of a saved one, as the rest of the page knows it. */
export const computerAt = (id: string) => computers.find((c) => c.id === id)?.url ?? "";
/** …and back: the id of the one at this address. */
export const idOf = (url: string) => computers.find((c) => c.url === url)?.id ?? "";
const emit = (name: string, payload: any) => { for (const fn of listeners.get(name) ?? []) fn({ payload }); };

export async function listen<T>(name: string, handler: (event: { payload: T }) => void): Promise<() => void> {
  if (!listeners.has(name)) listeners.set(name, new Set());
  listeners.get(name)!.add(handler);
  return () => { listeners.get(name)?.delete(handler); };
}

async function request(path: string, options: RequestInit = {}): Promise<Response> {
  const response = await fetch(path, { ...options, credentials: "same-origin", cache: "no-store",
    headers: { "X-Vision-Web": "1", ...options.headers } });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try { detail = (await response.json()).detail || detail; } catch { /* No JSON body. */ }
    if (path.includes("/transcribe") && response.status === 409) detail = "no-preview";
    if (response.status === 401 && !path.endsWith("/login")) {
      const status = await fetch("/web/session", { credentials: "same-origin", cache: "no-store" }).then((r) => r.json());
      if (!status.authenticated) signedOut();
    }
    if (typeof detail !== "string") detail = "That request wasn't accepted.";
    // The gateway's own word that the computer didn't answer isn't the computer's no. (Of two, it says which: `silent`.)
    const silent = response.headers.get("x-vision-unreached");
    throw silent ? Object.assign(new Error(detail), { silent }) : new Refused(response.status, detail);
  }
  return response;
}

const json = async (path: string, method = "GET", body?: Json) => (await request(path, {
  method, ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
})).json();

function endpoint(path: string, query?: Json, computer = current): string {
  if (!computer) throw new Error("Connect to a computer first.");
  const search = new URLSearchParams(query ?? {}).toString();
  return `/web/api/${encodeURIComponent(computer.id)}/${path.replace(/^\/+/, "")}${search ? "?" + search : ""}`;
}

/** One HTTP call to a computer. It fails as the native side has it: a no with its code (`errorOf`), or words for none having
 *  come (`unreached`). */
async function call(values: Json, computer = current): Promise<any> {
  const response = await request(endpoint(values.path, values.query, computer), { method: values.method,
    ...(values.body == null ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(values.body) }) })
    .catch((e) => { throw e instanceof Refused ? { status: e.status, detail: e.message } : `error sending request: ${e?.message ?? e}`; });
  return response.status === 204 ? null : response.json().catch(() => null);
}

function savedAt(url: string): Computer {
  const found = computers.find((c) => c.url === url);
  if (!found) throw new Error("That computer isn't saved here.");
  return found;
}

async function refresh(): Promise<void> {
  computers = await json("/web/computers");
  for (const c of computers) if (c.id === "local") c.url = location.origin;
  // One removed in another tab stays this tab's until it picks again: moving on by itself would send what is
  // on screen to a different computer.
  const wanted = current?.id ?? sessionStorage.getItem(CURRENT);
  current = computers.find((c) => c.id === wanted) ?? current ?? computers[0] ?? null;
  if (current) sessionStorage.setItem(CURRENT, current.id);
}

function disconnect() {
  generation++;
  connected = false;
  clearTimeout(reconnect);
  reconnect = 0;
  const old = socket;
  socket = null;
  old?.close();
}

function connect() {
  disconnect();
  if (!current) return;
  const mine = generation;
  const id = current.id;
  const computer_url = current.url;  // whose each frame is: the page may have gone on to another by the time it hears
  emit("connection", { computer_url, state: "connecting", detail: "" });
  const url = new URL(`/web/ws/${encodeURIComponent(id)}`, location.href);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = socket = new WebSocket(url);
  heardAt = Date.now();
  ws.onmessage = (event) => {
    if (mine !== generation) return;
    let frame: Json;
    try { frame = JSON.parse(event.data); } catch { return; }
    heardAt = Date.now();
    if (frame.type === "hello") {
      if (frame.machine) machines.set(id, frame.machine);
      connected = true;
      attempts = 0;
      emit("connection", { computer_url, state: "online", detail: "" });
      if (greeted) void lookForNewer();  // it was away: for an update, maybe
      greeted = true;
    }
    emit("frame", { ...frame, computer_url });
  };
  ws.onclose = async (event) => {
    if (mine !== generation) return;
    connected = false;
    if (event.code === 4401 || event.code === 1006) {
      try {
        const session = await json("/web/session");
        if (mine !== generation) return;
        if (!session.authenticated) { signedOut(); return; }
      } catch { /* The gateway itself may be restarting. */ }
    }
    if (mine !== generation) return;
    if (event.code === 4401 || event.code === 4404) {
      emit("connection", { computer_url, state: "refused", detail: event.code === 4404 ? "That computer was removed. Choose another." : "That computer didn't accept the saved key. Pair it again." });
      return;
    }
    emit("connection", { computer_url, state: "offline", detail: "Reconnecting…" });
    reconnect = window.setTimeout(() => { if (mine === generation) connect(); }, Math.min(1000 * 2 ** attempts++, 15000));
  };
}

/** The website may have been updated while it was away: then this page is the old one until it is loaded again. */
async function lookForNewer() {
  const script = (page: Document) => page.querySelector<HTMLScriptElement>('script[type="module"][src]')?.getAttribute("src");
  const now = await request("/").then((r) => r.text()).catch(() => "");
  const there = now && script(new DOMParser().parseFromString(now, "text/html"));
  if (there && there !== script(document)) emit("newer-page", null);
}

export async function prepare(): Promise<void> {
  document.documentElement.dataset.platform = "web";
  // A file dropped where nothing takes one is refused: the browser would open it in place of Vision.
  for (const kind of ["dragover", "drop"] as const) window.addEventListener(kind, (e) => {
    if (e.defaultPrevented || !e.dataTransfer?.types.includes("Files")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "none";
  });
  // Keep failures visible, including a proxy pointing to the wrong port or a gateway still starting.
  const gate = document.createElement("div");
  gate.className = "pair";
  gate.innerHTML = `<form class="pair-card" id="web-login"><img src="/vision.png" alt="" class="pair-mark" />
    <h2>Sign in to Vision</h2><p class="dim" id="web-login-hint">Checking your connection…</p>
    <label>Access key<input id="web-key" type="password" autocomplete="current-password" required /></label>
    <button type="submit" class="primary">Sign in</button><p class="error" id="web-login-error" hidden></p></form>`;
  document.body.append(gate);
  const form = gate.querySelector("form")!;
  const key = gate.querySelector<HTMLInputElement>("#web-key")!;
  const error = gate.querySelector<HTMLElement>("#web-login-error")!;
  const button = gate.querySelector<HTMLButtonElement>("button")!;
  const hint = gate.querySelector<HTMLElement>("#web-login-hint")!;
  button.disabled = true;
  form.onsubmit = (event) => event.preventDefault();
  let authenticated = false;
  try {
    const status = await json("/web/session");
    serverVersion = status.version;
    authenticated = status.authenticated;
    hint.textContent = status.local
      ? status.name ? `This is ${status.name}'s Vision. Paste the key or pairing code from vision pair on ${status.name}.`
        : "Paste the key or pairing code from vision pair on the computer hosting this website."
      : "Use this website's access key. Once signed in, you can pair your Vision computers.";
  } catch (err) {
    hint.textContent = "Couldn't reach the Vision website. Check the connection, then try signing in.";
    error.textContent = String(err);
    error.hidden = false;
  }
  if (!authenticated) {
    clearBrowser();
    button.disabled = false;
    key.focus();
    await new Promise<void>((resolve) => {
      form.onsubmit = async (event) => {
        event.preventDefault();
        button.disabled = true;
        error.hidden = true;
        let value = key.value.trim();
        if (value.startsWith("{")) {
          try { value = JSON.parse(value).token ?? ""; } catch { /* The server rejects an invalid key. */ }
        }
        try {
          await json("/web/login", "POST", { key: value });
          key.value = "";
          resolve();
        } catch (err) {
          error.textContent = String(err).replace(/^Error: /, "");
          error.hidden = false;
        } finally { button.disabled = false; }
      };
    });
  }
  const linked = read()?.computer;  // the address says whose chat this is, over what the tab had open last
  if (linked) sessionStorage.setItem(CURRENT, linked);
  await refresh();
  gate.remove();
  const leave = document.createElement("button");
  leave.type = "button";
  leave.className = "chip-btn bordered";
  leave.textContent = "Sign out";
  leave.onclick = () => signOut().catch((err) => {
    const error = document.getElementById("pair-error")!;
    error.textContent = String(err);
    error.hidden = false;
  });
  document.querySelector("#pair-form")!.append(leave);
  (document.querySelector("#pair-form .or") as HTMLElement).hidden = true;
  window.addEventListener("storage", (event) => { if (event.key === SIGNED_OUT) signedOut(); });
  const retry = () => { if (current && (!socket || socket.readyState === WebSocket.CLOSED)) connect(); };
  window.addEventListener("online", retry);
  window.addEventListener("focus", retry);
  // Browsers may freeze a tab while its laptop sleeps. A ping makes a dead connection reconnect.
  window.setInterval(() => {
    if (socket?.readyState === WebSocket.OPEN) {
      if (Date.now() - heardAt > 45000) connect();
      else socket.send(JSON.stringify({ type: "ping" }));
    }
  }, 20000);
}

export async function signOut(): Promise<void> {
  disconnect();
  try { await json("/web/logout", "POST"); } catch (err) { connect(); throw err; }
  history.replaceState(null, "", "/");  // the next to sign in starts afresh
  localStorage.setItem(SIGNED_OUT, String(Date.now()));
  signedOut();
}

function download(path: string) {
  const link = document.createElement("a");
  link.href = endpoint("file", { path });
  link.download = path.split(/[\\/]/).pop() || "download";
  link.onclick = (event) => event.stopPropagation();
  document.body.append(link);
  link.click();
  link.remove();
}

/** The port a chat's live preview answers on at this website's own host (preview.ts). The hosting computer's is its own;
 *  another computer's is carried here by the website (vision/web.py `preview_relay`). */
export async function previewPort(id: string, port: number): Promise<number> {
  if (!current) throw new Error("Connect to a computer first.");
  if (current.id === "local") return port;
  return (await json(`/web/preview/${encodeURIComponent(current.id)}/${encodeURIComponent(id)}`, "POST", {})).port;
}

export async function invoke(command: string, args?: InvokeArgs, options?: InvokeOptions): Promise<any> {
  const values = (args ?? {}) as Json;
  switch (command) {
    case "appearance": return { os: /Mac/.test(navigator.platform) ? "macos" : /Win/.test(navigator.platform) ? "windows" : "linux", scheme: null, accent: null };
    case "install_kind": return "web";
    case "set_keep_in_tray": return false;
    case "title_bar":  // the bar over the page, on a phone and in an installed window
      document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((m) => { m.content = values.dark ? "#17151f" : "#ffffff"; });
      return null;
    case "set_tray_status": case "set_conductor": return null;
    case "local_vision": return null; // This browser's laptop and the gateway are different computers.
    case "saved": return current ? { url: current.url, name: current.name } : null;
    case "saved_key": return null;
    case "computers":
      await refresh();
      return computers.map((c) => ({ ...c, machine: machines.get(c.id) ?? "", current: c.id === current?.id }));
    case "resume": if (!current) return false; connect(); return true;
    case "pair": {
      const { stay, ...given } = values;
      const added: Computer = await json("/web/computers", "POST", given);
      if (stay && current && added.id !== current.id) { await refresh(); return added.url; }  // only saved, beside the one in use
      disconnect();
      current = added;
      sessionStorage.setItem(CURRENT, added.id);
      await refresh();
      return added.url;
    }
    case "switch_computer": {
      const next = savedAt(values.url);
      disconnect();
      current = next;
      sessionStorage.setItem(CURRENT, next.id);
      return null;
    }
    case "rename_computer": case "forget": {
      const found = values.url ? computers.find((c) => c.url === values.url) : current;
      if (!found) throw new Error("That computer isn't saved here.");
      await json(`/web/computers/${found.id}`, command === "forget" ? "DELETE" : "PATCH", command === "forget" ? undefined : { name: values.name });
      if (command === "forget" && current?.id === found.id) { disconnect(); current = null; sessionStorage.removeItem(CURRENT); }
      await refresh();
      return null;
    }
    case "send":
      if (!connected || socket?.readyState !== WebSocket.OPEN) throw new Error("Not connected. Wait for Vision to reconnect.");
      socket.send(JSON.stringify(values.frame));
      return null;
    case "http": return call(values);
    case "computer_http": {
      const computer = savedAt(values.url);
      const answer = await call(values, computer);
      if (values.path === "health" && answer?.machine) machines.set(computer.id, answer.machine);
      return answer;
    }
    // The website passes the key of the one to the other: this page never has it.
    case "link_computer": return json("/web/link", "POST", { home: savedAt(values.home).id, other: savedAt(values.other).id });
    case "fetch_bytes": return (await request(endpoint(values.path, values.query))).arrayBuffer();
    case "speak": return (await request(endpoint("speak"), { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: values.text, spoken: true }) })).arrayBuffer();
    case "upload": case "transcribe": {
      const headers = new Headers(options?.headers);
      const form = new FormData();
      const name = command === "transcribe" ? "speech.wav" : decodeURIComponent(headers.get("x-name") ?? "file");
      form.append("file", new Blob([args as ArrayBuffer], { type: command === "transcribe" ? "audio/wav" : "application/octet-stream" }), name);
      const result = await (await request(endpoint(command === "upload" ? "upload" : "transcribe", headers.has("preview") ? { preview: "1" } : undefined),
        { method: "POST", body: form })).json();
      return command === "upload" ? result.path : (result.text ?? "").trim();
    }
    case "open_file": download(values.path); return null;
    case "paste_files": return []; // Browser paste events provide files directly.
    default: throw new Error("That action needs the installed desktop app.");
  }
}
