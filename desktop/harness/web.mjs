// A real browser, gateway and two fake Vision machines. No Tauri shim or model subscription.
// Run with VISION_TEST_PYTHON pointing to a Python with the web and test dependencies.
import { spawn, execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, existsSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)), "..");
const desktop = join(root, "desktop");
const scratch = mkdtempSync(join(tmpdir(), "vision-web-browser-"));
const out = join(desktop, "harness/out");
mkdirSync(out, { recursive: true });
const python = process.env.VISION_TEST_PYTHON || "python3";
const browser = process.env.CHROME || ["helium", "chromium", "google-chrome"].find((name) => spawnSync("which", [name]).status === 0);
if (!browser) throw new Error("Set CHROME to a Chromium browser.");
execFileSync("npm", ["run", "build:web"], { cwd: desktop, stdio: "inherit" });
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const fixture = spawn(python, ["tests/web_fixture.py"], { cwd: root, env: { ...process.env, PYTHONPATH: root }, stdio: ["ignore", "pipe", "pipe"] });
let fixtureOutput = "", fixtureErrors = "";
fixture.stdout.on("data", (data) => { fixtureOutput += data; });
fixture.stderr.on("data", (data) => { fixtureErrors += data; });
let chrome;
let inspected;
const connections = [];

async function until(fn, label, seconds = 12) {
  const limit = Date.now() + seconds * 1000;
  while (Date.now() < limit) { if (await fn()) return; await pause(50); }
  throw new Error(`Timed out: ${label}`);
}

/** Start the browser and answer its debugging port. A busy machine may take long over a first start, or have it hang:
 *  it gets a second go in a profile of its own, and what it printed is shown when that fails too. */
async function startBrowser(tries = 2, seconds = 30) {
  let said = "";
  for (let i = 1; i <= tries; i++) {
    const profile = join(scratch, `profile-${i}`), active = join(profile, "DevToolsActivePort");
    const port = () => existsSync(active) ? readFileSync(active, "utf8").match(/^(\d+)\n/)?.[1] : undefined;
    let failed = "";
    const child = chrome = spawn(browser, ["--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-port=0", "--no-first-run", "--disable-extensions", "--disable-gpu",
      "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required", "--window-size=1280,900", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
    child.stderr.on("data", (data) => { said = (said + data).slice(-4000); });
    child.on("error", (error) => { failed = String(error); });
    child.on("exit", (code, signal) => { failed ||= `it ended by itself (${signal ?? code})`; });
    await until(() => port() || failed, "browser startup", seconds).catch((error) => { failed = error.message; });
    if (!failed) return port();
    console.error(`The browser didn't start (try ${i} of ${tries}): ${failed}`);
    child.kill("SIGKILL");
  }
  throw new Error(`The browser didn't start. It said:\n${said || "(nothing)"}`);
}

async function page(url) {
  const socket = new WebSocket(url);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  connections.push(socket);
  let next = 0;
  const pending = new Map();
  const errors = [];
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.id) {
      const call = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) call?.reject(new Error(JSON.stringify(message.error))); else call?.resolve(message.result);
    } else if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++next;
    pending.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
  });
  const evaluate = async (expression) => {
    const result = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
    return result.result?.value;
  };
  const wait = (expression, label = expression) => until(() => evaluate(expression), label);
  const click = async (selector) => {
    const point = await evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return {x: r.x + r.width/2, y:r.y + r.height/2}; })()`);
    await send("Input.dispatchMouseEvent", { type: "mousePressed", ...point, button: "left", clickCount: 1 });
    await send("Input.dispatchMouseEvent", { type: "mouseReleased", ...point, button: "left", clickCount: 1 });
  };
  /** Press a key as a keyboard does. `mods`: 2 Ctrl, 8 Shift. */
  const key = async (key, code, mods = 0) => {
    for (const type of ["rawKeyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key, code, modifiers: mods, windowsVirtualKeyCode: key.toUpperCase().charCodeAt(0) });
  };
  const shot = async (name) => writeFileSync(join(out, name), Buffer.from((await send("Page.captureScreenshot", { format: "png" })).data, "base64"));
  await send("Runtime.enable");
  await send("Page.enable");
  return { send, evaluate, wait, click, key, shot, errors };
}

try {
  await until(() => fixtureOutput.includes("\n") || fixture.exitCode !== null, "fixture startup");
  if (fixture.exitCode !== null) throw new Error(fixtureErrors);
  const sites = JSON.parse(fixtureOutput.trim().split("\n")[0]);
  const port = await startBrowser();
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const first = await page(targets.find((p) => p.type === "page").webSocketDebuggerUrl);
  inspected = first;
  await first.send("Page.navigate", { url: sites.url });
  // Some browsers (Helium) load their open tab again by themselves a moment after their first start: let that pass.
  for (let i = 0; i < 80 && await first.evaluate('performance.getEntriesByType("navigation")[0]?.type') !== "reload"; i++) await pause(50);
  await first.wait('document.querySelector("#web-key") && !document.querySelector("#web-login button").disabled');
  await first.evaluate('document.querySelector("#web-key").value = "wrong"; document.querySelector("#web-login").requestSubmit()');
  await first.wait('document.querySelector("#web-login-error").textContent.includes("this website\'s access key")');
  await first.evaluate(`document.querySelector("#web-key").value = ${JSON.stringify(sites.key)}; document.querySelector("#web-login").requestSubmit()`);
  await first.wait('document.querySelector("#pair") && !document.querySelector("#pair").hidden');
  console.log("PASS sign-in and first pairing screen");
  await first.evaluate(`document.querySelector("#pair-url").value = ${JSON.stringify(JSON.stringify({ url: sites.first, token: "first-key", name: "First" }))}; document.querySelector("#pair-form").requestSubmit()`);
  await first.wait('document.querySelector("#machine").textContent === "First" && document.querySelector("#conn").classList.contains("online")');
  const message = (p, text) => p.evaluate(`document.querySelector("#input").value = ${JSON.stringify(text)}; document.querySelector("#input").dispatchEvent(new Event("input", {bubbles:true})); document.querySelector("#composer").requestSubmit()`);
  await first.wait('document.querySelector("#chat-title").textContent.includes("First")');
  await message(first, "Hello browser");
  await first.wait('document.querySelector("#transcript").textContent.includes("First heard: Hello browser")');
  console.log("PASS real WebSocket chat and streaming response");

  await first.click("#computer");
  await first.wait('[...document.querySelectorAll("#popover button")].some(b => b.textContent.includes("Add a computer"))');
  await first.evaluate('[...document.querySelectorAll("#popover button")].find(b => b.textContent.includes("Add a computer")).click()');
  await first.wait('document.querySelector(".set-add input")');
  await first.evaluate(`document.querySelector(".set-add input").value = ${JSON.stringify(JSON.stringify({ url: sites.second, token: "second-key", name: "Second" }))}; [...document.querySelectorAll("#settings button")].find(b => b.textContent === "Connect").click()`);
  await first.wait('document.querySelector("#machine").textContent === "Second"');
  await first.click(".set-leave");
  await first.wait('document.querySelector("#chat-title").textContent === "Chat on Second"');
  await message(first, "Hello second");
  await first.wait('document.querySelector("#transcript").textContent.includes("Second heard: Hello second")');
  assert.equal(await first.evaluate('document.querySelector("#transcript").textContent.includes("First heard:")'), false);
  console.log("PASS saved-machine switching and isolated histories");

  const open = async (url) => page((await (await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(url)}`, { method: "PUT" })).json()).webSocketDebuggerUrl);
  const second = await open(sites.url);
  // The chat as well as the computer's name: until it is here a message only stays in the box.
  await second.wait('document.querySelector("#machine")?.textContent === "First" && document.querySelector("#chat-title").textContent.includes("First")');
  await message(second, "Other tab");
  await second.wait('document.querySelector("#transcript").textContent.includes("First heard: Other tab")');
  assert.equal(await first.evaluate('document.querySelector("#machine").textContent'), "Second");
  await first.send("Page.reload");
  await first.wait('document.querySelector("#machine")?.textContent === "Second"');
  console.log("PASS independent tabs and saved selection after reload");

  // Typed after a switch, before the other computer's chats are here (held back to make sure): it waits for them.
  const box = 'document.querySelector("#input").value';
  const type = (text) => second.evaluate(`${box} = ${JSON.stringify(text)}; document.querySelector("#input").dispatchEvent(new Event("input", {bubbles:true}))`);
  const switchTo = async (name) => {
    await second.click("#computer");
    await second.wait(`[...document.querySelectorAll("#popover .menu-item")].some(b => b.textContent.startsWith(${JSON.stringify(name)}))`);
    await second.evaluate(`[...document.querySelectorAll("#popover .menu-item")].find(b => b.textContent.startsWith(${JSON.stringify(name)})).click()`);
  };
  await type("Unsent on First");
  await second.evaluate(`window.held = []; window.WebSocket = class extends WebSocket {
    set onmessage(fn) { super.onmessage = (e) => { if (window.held) window.held.push(() => fn(e)); else fn(e); }; }
  }; void 0`);
  await switchTo("Second");
  await second.wait(`document.querySelector("#machine").textContent === "Second" && window.held.length && ${box} === ""`, "the first computer's message stays with it");
  await message(second, "Typed early");
  assert.equal(await second.evaluate(box), "Typed early", "a message that can't be sent yet stays in the box");
  await second.evaluate("{ const late = window.held; window.held = null; for (const f of late) f(); }");
  await second.wait(`document.querySelector("#chat-title").textContent === "Chat on Second" && ${box} === "Typed early"`);
  await second.evaluate('document.querySelector("#composer").requestSubmit()');
  await second.wait('document.querySelector("#transcript").textContent.includes("Second heard: Typed early")');
  await switchTo("First");
  await second.wait(`document.querySelector("#chat-title").textContent === "Chat on First" && ${box} === "Unsent on First"`);
  await type("");
  console.log("PASS words typed while a computer's chats load");

  // The address says which computer and chat, so a refresh, the back button and another tab find it again.
  const row = (title) => `[...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes(${JSON.stringify(title)}))`;
  const titled = (title) => `document.title === ${JSON.stringify(title + " · Vision")}`;
  const shown = (title) => `document.querySelector("#chat-title").textContent === ${JSON.stringify(title)} && ${titled(title)}`;
  await first.wait(shown("Chat on Second"));
  assert.match(await first.evaluate("location.hash"), /^#\/[\w-]+\/chat\/chat-1$/);
  await first.evaluate(`${row("Older on Second")}.click()`);
  await first.wait(`${shown("Older on Second")} && location.hash.endsWith("/chat/chat-2")`);
  await first.send("Page.reload");
  await first.wait(`document.querySelector("#chat-title")?.textContent && ${shown("Older on Second")}`, "the chat after a refresh");
  const linked = await open(await first.evaluate("location.href"));
  await linked.wait(`document.querySelector("#chat-title")?.textContent && ${shown("Older on Second")} && document.querySelector("#machine").textContent === "Second"`, "a chat's address in another tab");
  await first.evaluate("history.back()");
  await first.wait(shown("Chat on Second"), "Back to the chat before");
  await first.evaluate('document.querySelector("[data-action=settings]").click()');
  await first.wait('!document.querySelector("#settings").hidden');
  await first.evaluate("history.back()");
  await first.wait(`document.querySelector("#settings").hidden && ${shown("Chat on Second")}`, "Back closes Settings and stays in the chat");
  await linked.send("Page.navigate", { url: `${sites.url}/#/nobody/chat/chat-1` });
  await linked.wait('document.querySelector("#toast").textContent.includes("isn\'t saved here") && !location.hash.includes("nobody")', "an address of a computer that isn't saved");
  console.log("PASS addresses, refresh, Back and the tab's title");

  // The menu's keys, where there is no menu. Ctrl+N is the browser's own: New chat has another.
  await first.key("O", "KeyO", 10);
  await first.wait(`${titled("New chat")} && location.hash.endsWith("/new")`, "Ctrl+Shift+O");
  await first.key("b", "KeyB", 2);
  await first.wait('document.documentElement.classList.contains("collapsed")', "Ctrl+B");
  await first.key("b", "KeyB", 2);
  await first.key(",", "Comma", 2);
  await first.wait('!document.querySelector("#settings").hidden', "Ctrl+,");
  await first.wait('document.querySelector(".set-nav-item[data-page=shortcuts]")');
  await first.evaluate('document.querySelector(".set-nav-item[data-page=computer]").click()');
  await first.wait('document.querySelector(".set-body[data-page=computer]")?.textContent.includes("Your computers")');
  assert.equal(await first.evaluate('/phone|Copy key/i.test(document.querySelector(".set-body").textContent)'), false, "no code for a phone, no keys");
  assert.equal(await first.evaluate(`fetch("/web/computers").then((r) => r.json()).then((all) => fetch("/web/api/" + all.find((c) => c.name === "Second").id + "/pairing", { headers: { "X-Vision-Web": "1" } })).then((r) => r.status)`), 403);
  // The settings of the other computer, through the website that has its key. The window stays where it is.
  await first.click(".set-whose");
  await first.wait('[...document.querySelectorAll("#popover .menu-item")].some((i) => /^First/.test(i.textContent) && !i.disabled)', "the other computer can be picked");
  await first.evaluate('[...document.querySelectorAll("#popover .menu-item")].find((i) => /^First/.test(i.textContent)).click()');
  await first.wait('document.querySelector(".set-body[data-page=chats] .set-lead")?.textContent.includes("First") && document.querySelector(".set-whose").textContent.startsWith("First")', "its pages are about that one");
  assert.equal(await first.evaluate('document.querySelector("#machine").textContent'), "Second");
  await first.evaluate('document.querySelector(".set-nav-item[data-page=about]").click()');
  await first.wait('document.querySelector(".set-body[data-page=about]")?.textContent.includes("Vision on Second")');
  assert.equal(await first.evaluate('/this (app|website)/i.test(document.querySelector(".set-body").textContent)'), false);
  await first.key("k", "KeyK", 2);
  await first.wait('document.querySelector(".history-card")', "Ctrl+K");
  await first.key("Escape", "Escape");
  await first.wait('document.querySelector("#sheet").hidden && !document.querySelector("#settings").hidden', "Esc puts away what came over Settings");
  await first.key("Escape", "Escape");
  await first.wait('document.querySelector("#settings").hidden && !document.querySelector("#app").inert', "and then Settings");
  console.log("PASS keys, and nothing of the app's or of a phone's pairing in Settings");

  // A file dropped off the chat is never the browser's to open. Over plain http a copy still works.
  const drop = (selector) => first.evaluate(`(() => { const data = new DataTransfer(); data.items.add(new File(["x"], "dropped.txt")); const e = new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: data }); document.querySelector(${JSON.stringify(selector)}).dispatchEvent(e); return e.defaultPrevented; })()`);
  await first.evaluate(`${row("Older on Second")}.click()`);
  assert.equal(await drop("#settings"), true);
  assert.equal(await first.evaluate('document.querySelector(".attachment") === null'), true);
  assert.equal(await drop(".sidebar"), true);
  await first.wait('document.querySelector(".attachment")?.dataset.name === "dropped.txt" && !document.querySelector(".attachment.uploading")', "a file dropped on the sidebar");
  await first.evaluate('document.querySelector(".attachment .x").click()');
  await first.evaluate(`${row("Chat on Second")}.click()`);
  await first.wait('document.querySelector("#transcript .actions button")');
  await first.evaluate('Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true }); document.addEventListener("copy", () => { window.copied = document.activeElement.value; }); [...document.querySelectorAll("#transcript .msg .actions")].at(-1).querySelector("button").click()');
  await first.wait('(window.copied ?? "").includes("Second heard")', "copying over plain http");
  console.log("PASS dropped files and copying without HTTPS");

  // Two tabs, neither looked at: one notification. One of them looked at: none.
  await linked.send("Page.navigate", { url: sites.url });
  await linked.wait('document.querySelector("#machine")?.textContent === "Second" || document.querySelector("#machine")?.textContent === "First"');
  await linked.evaluate(`document.querySelector("#computer").click()`);
  await linked.wait('[...document.querySelectorAll("#popover button")].some((b) => b.textContent.includes("Second"))');
  await linked.evaluate('[...document.querySelectorAll("#popover button")].find((b) => b.textContent.includes("Second")).click()');
  await linked.wait('document.querySelector("#machine").textContent === "Second" && document.querySelector("#conn").classList.contains("online")');
  const both = [first, linked];
  const reply = () => fetch(sites.second + "/__reply", { method: "POST", headers: { Authorization: "Bearer second-key" } });
  const told = async () => (await Promise.all(both.map((p) => p.evaluate("window.told")))).reduce((a, b) => a + b);
  for (const p of both) {
    await p.evaluate(`window.told = 0; window.Notification = class { static permission = "granted"; constructor() { window.told++; } }; document.hasFocus = () => false; void 0`);
    await p.evaluate(`${row("Older on Second")}.click()`);
  }
  await reply();
  await first.wait('document.title.startsWith("(1) ")', "the title counts what is new");
  await until(async () => (await told()) === 1, "one notification out of two tabs");
  await pause(1200);
  assert.equal(await told(), 1);
  await pause(10000);  // the same words again count as another reply by then
  await linked.evaluate("document.hasFocus = () => true; void 0");
  await reply();
  await pause(1200);
  assert.equal(await told(), 1);
  await linked.evaluate(`${row("Chat on Second")}.click()`);
  await first.wait('!document.title.startsWith("(")', "read in one tab is read in the other");
  await first.evaluate(`document.hasFocus = () => true; ${row("Chat on Second")}.click()`);
  console.log("PASS one notification, and unread chats shared between tabs");

  // Updating the computer's Vision: it does it, the page says how it goes.
  const tellSecond = (path) => fetch(sites.second + path, { method: "POST", headers: { Authorization: "Bearer second-key" } });
  const notice = (text) => `!document.querySelector("#notice").hidden && document.querySelector("#notice").textContent.includes(${JSON.stringify(text)})`;
  await tellSecond("/__outdate");
  await first.wait(notice("A new version of Vision is out."));
  await first.evaluate('[...document.querySelectorAll("#notice button")].find((b) => b.textContent === "Update").click()');
  await first.wait(notice("Updating Vision… Getting it"));
  await linked.wait(notice("Updating Vision… Getting it"), "the other tab says so too");
  await tellSecond("/__updated");
  await first.wait(notice("this page reconnects by itself"));
  await tellSecond("/__close");
  await first.wait('document.querySelector("#notice").hidden && document.querySelector("#conn").classList.contains("online")', "nothing left to say once it is back");
  console.log("PASS updating Vision from the page");

  // A phone.
  const phone = linked;
  await phone.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await phone.send("Emulation.setTouchEmulationEnabled", { enabled: true });
  await phone.send("Page.reload");
  await phone.wait('document.querySelector("#machine")?.textContent === "Second" && document.querySelector("#conn").classList.contains("online")');
  const drawer = 'getComputedStyle(document.querySelector(".sidebar")).visibility === "visible"';
  const fits = async (what) => assert.equal(await phone.evaluate('document.scrollingElement.scrollWidth <= innerWidth && document.querySelector("#composer").getBoundingClientRect().right <= innerWidth'), true, what);
  assert.equal(await phone.evaluate(drawer), false);
  assert.equal(await phone.evaluate('document.querySelector("#main").getBoundingClientRect().width'), 390);
  await fits("the chat fits a phone");
  await phone.shot("web-phone.png");
  await phone.evaluate('document.querySelector(".chat-head [data-action=toggle_sidebar]").click()');
  await phone.wait(drawer, "the drawer comes out");
  await phone.wait('document.getAnimations().every((a) => a.playState !== "running" || a.effect.getTiming().iterations === Infinity)');
  await phone.shot("web-phone-drawer.png");
  await phone.evaluate(`${row("Older on Second")}.click()`);
  await phone.wait(`!(${drawer}) && ${shown("Older on Second")}`, "a chat chosen puts the drawer away");
  assert.equal(await phone.evaluate('document.activeElement?.id === "input"'), false, "no keyboard over the chat just opened");
  assert.equal(await phone.evaluate('parseFloat(getComputedStyle(document.querySelector("#input")).fontSize) >= 16 || "zooms"'), true);
  await phone.evaluate('document.querySelector(".chat-head [data-action=toggle_sidebar]").click()');
  await phone.evaluate('document.querySelector("#main").click()');
  await phone.wait(`!(${drawer})`, "so does the chat beside it");
  // An iPhone's keyboard covers the page and only says so in visualViewport.
  const keyboard = (height) => phone.evaluate(`Object.defineProperty(visualViewport, "height", { configurable: true, get: () => ${height} }), visualViewport.dispatchEvent(new Event("resize")), void 0`);
  const composerEnds = () => phone.evaluate('Math.round(document.querySelector("#composer").getBoundingClientRect().bottom)');
  const restsAt = await composerEnds();
  await keyboard(500);
  await phone.wait('document.documentElement.classList.contains("typing") && document.querySelector("#composer").getBoundingClientRect().bottom <= 500', "the message box stays above the keyboard");
  assert.ok(await composerEnds() > 440, "and right above it");
  await keyboard(844);
  await phone.wait('!document.documentElement.classList.contains("typing")');
  assert.equal(await composerEnds(), restsAt, "and goes back down after");
  await phone.evaluate('document.querySelector(".side-foot [data-action=settings]").click()');
  await phone.wait('document.querySelector(".at-list .set-nav")');
  assert.equal(await phone.evaluate('document.querySelector(".set-nav-item[data-page=shortcuts]") === null'), true, "no keys on a phone");
  await phone.evaluate('document.querySelector(".set-nav-item[data-page=about]").click()');
  await phone.wait('!document.querySelector(".at-list") && document.querySelector(".set-body[data-page=about]")');
  await phone.evaluate("history.back()");
  await phone.wait('document.querySelector(".at-list") && !document.querySelector("#settings").hidden', "Back goes from a page to the list");
  for (const id of await phone.evaluate('[...document.querySelectorAll(".set-nav-item")].map((b) => b.dataset.page)')) {
    await phone.evaluate(`document.querySelector(".set-nav-item[data-page=${id}]").click()`);
    await pause(250);
    assert.equal(await phone.evaluate('(() => { const b = document.querySelector(".set-body"); return b.scrollWidth - b.clientWidth; })()'), 0, `${id} fits a phone`);
    await phone.evaluate('document.querySelector(".set-back").click()');
  }
  await phone.evaluate("history.back()");
  await phone.wait('document.querySelector("#settings").hidden');
  // A job's session, over everything: Back goes from it to the job, and from there to the chat.
  await tellSecond("/__job");
  await phone.evaluate('document.querySelector(".chat-head [data-action=toggle_sidebar]").click()');
  await phone.wait(drawer);
  await phone.evaluate('document.querySelector("#conductor-row").click()');
  const inPanel = (what) => `[...document.querySelectorAll("#activity button, #activity [role=button]")].find((b) => b.textContent.includes(${JSON.stringify(what)}))`;
  await phone.wait(`!(${drawer})`);
  // What a job says at a turning point comes into the chat by itself.
  await tellSecond("/__posted");
  await phone.wait('document.querySelector(".posted-line")?.textContent.startsWith("It answers in 20 ms now.")', "how a job goes, in the chat");
  assert.equal(await phone.evaluate('document.scrollingElement.scrollWidth <= innerWidth && document.querySelector(".posted").getBoundingClientRect().right <= innerWidth'), true, "and it fits a phone");
  if (!await phone.evaluate(`!!${inPanel("Faster search")}`)) await phone.evaluate('document.querySelector("#activity-btn")?.click()');
  await phone.wait(inPanel("Faster search"), "the job is on Activity");
  await phone.evaluate(`${inPanel("Faster search")}.click()`);
  await phone.wait(inPanel("See the whole session"), "what it is doing, and the way to all of it");
  await phone.shot("web-phone-job.png");
  await phone.evaluate(`${inPanel("See the whole session")}.click()`);
  await phone.wait('/Part 40 of the work/.test(document.querySelector(".session-page")?.textContent)', "its session");
  await phone.wait('document.getAnimations().every((a) => a.playState !== "running" || a.effect.getTiming().iterations === Infinity)');
  assert.deepEqual(await phone.evaluate(`(() => { const box = (q) => document.querySelector(q).getBoundingClientRect(), body = document.querySelector(".session-page .thread-body");
    return [document.scrollingElement.scrollWidth <= innerWidth, box(".session-page").width, box(".session-foot textarea").right <= innerWidth, Math.round(body.scrollHeight - body.scrollTop - body.clientHeight),
      parseFloat(getComputedStyle(document.querySelector(".session-foot textarea")).fontSize) >= 16]; })()`), [true, 390, true, 0, true], "it fits a phone, and opens at its end");
  await phone.shot("web-phone-session.png");
  await phone.evaluate("history.back()");
  await phone.wait(`!document.querySelector(".session-page") && ${inPanel("See the whole session")}`, "Back goes from the session to the job");
  await phone.evaluate("history.back()");
  await phone.wait(`document.querySelector("#activity").hidden || getComputedStyle(document.querySelector("#activity")).visibility === "hidden" || !document.querySelector("#activity").getBoundingClientRect().width`, "and from there to the chat");
  console.log("PASS a job's session on a phone");

  const install = await phone.send("Page.getInstallabilityErrors");
  assert.deepEqual((install.installabilityErrors ?? []).map((e) => e.errorId).filter((e) => e !== "in-incognito"), [], "can be installed");
  await phone.send("Emulation.clearDeviceMetricsOverride");
  await phone.send("Emulation.setTouchEmulationEnabled", { enabled: false });
  assert.deepEqual(linked.errors, []);
  await phone.send("Page.close");
  console.log("PASS a phone's width, and installing");

  await first.evaluate('(() => { const data = new DataTransfer(); data.items.add(new File(["browser upload"], "browser-note.txt", {type:"text/plain"})); const input=document.querySelector("#file"); input.files=data.files; input.dispatchEvent(new Event("change", {bubbles:true})); })()');
  await until(async () => (await (await fetch(sites.second + "/__state", { headers: { Authorization: "Bearer second-key" } })).json()).uploads.some((f) => f.name === "browser-note.txt"), "file upload");
  await first.wait('document.querySelector("#attachments .attachment") && !document.querySelector("#attachments .uploading")', "the page has heard that it arrived");  // a message waits for its files
  await message(first, "With a file");
  await first.wait('document.querySelector("#transcript").textContent.includes("Second heard: With a file")');
  const state = await (await fetch(sites.second + "/__state", { headers: { Authorization: "Bearer second-key" } })).json();
  assert(state.messages.some((m) => m.text === "With a file" && m.images?.includes("/tmp/browser-note.txt")));
  console.log("PASS browser file upload attached to a message");

  await first.click("#mic");
  await first.wait('document.querySelector("#input").value.includes("A browser dictation")');
  await first.click("#mic");
  await first.wait('!document.querySelector("#mic").classList.contains("live")');
  const voiced = await (await fetch(sites.second + "/__state", { headers: { Authorization: "Bearer second-key" } })).json();
  assert(voiced.uploads.some((f) => f.name === "speech.wav" && f.wav && f.size > 44));
  console.log("PASS browser microphone and WAV transcription");

  await fetch(sites.second + "/__close", { method: "POST", headers: { Authorization: "Bearer second-key" } });
  await first.wait('document.querySelector("#conn").classList.contains("offline")');
  await first.wait('document.querySelector("#conn").classList.contains("online")');
  await message(first, "After reconnect");
  await first.wait('document.querySelector("#transcript").textContent.includes("Second heard: After reconnect")');
  console.log("PASS reconnect and resume chat");

  await first.send("Page.setDownloadBehavior", { behavior: "allow", downloadPath: scratch });
  await message(first, "[Report](/tmp/report.txt)");
  await first.wait('document.querySelector("#transcript a[data-file]")');
  await first.evaluate('[...document.querySelectorAll("#transcript a[data-file]")].at(-1).click()');
  await until(() => existsSync(join(scratch, "report.txt")), "file download");
  assert.match(readFileSync(join(scratch, "report.txt"), "utf8"), /Second/);
  console.log("PASS linked file download");

  // One Conductor for both, set up from a page that has the key of neither.
  const settings = (find) => `[...document.querySelectorAll(".link-set ${find}")]`;
  await first.evaluate('document.querySelector("[data-action=settings]").click()');
  await first.wait('document.querySelector(".set-nav-item[data-page=conductor]")');
  await first.evaluate('document.querySelector(".set-nav-item[data-page=conductor]").click()');
  await first.wait(`${settings("button")}.some((b) => b.textContent.startsWith("Set it up"))`);
  await first.evaluate(`${settings("button")}.find((b) => b.textContent.startsWith("Set it up")).click()`);
  await first.wait(`${settings(".link-pick input:not(:disabled)")}.length === 2`, "both computers say they can take it");
  await first.evaluate(`${settings(".link-pick")}.find((l) => l.textContent.startsWith("First")).querySelector("input").click()`);
  await first.wait(`${settings("button.primary")}.some((b) => b.textContent === "Link Second" && !b.disabled)`);
  await first.shot("web-link.png");
  await first.evaluate(`${settings("button.primary")}[0].click()`);
  await first.wait('document.querySelector(".link-set").textContent.includes("Conductor on First works on Second now")');
  assert.match(await first.evaluate('document.querySelector(".link-set").textContent'), /12 projects and 3 decisions from Second joined it/);
  await first.click(".set-leave");
  console.log("PASS one Conductor for both computers");

  // Forgotten in one tab, a computer isn't quietly swapped for another in the tab still showing it.
  const gone = (await first.evaluate('fetch("/web/computers").then((r) => r.json())')).find((c) => c.name === "First");
  await first.evaluate(`fetch("/web/computers/${gone.id}", { method: "DELETE", headers: { "X-Vision-Web": "1" } })`);
  await second.wait('!document.querySelector("#pair").hidden && document.querySelector("#pair-error").textContent.includes("removed")');
  assert.equal(await second.evaluate('document.querySelector("#machine").textContent'), "First");
  console.log("PASS removing a computer another tab is using");

  await first.shot("web-chat.png");
  assert.deepEqual(first.errors, []);
  assert.deepEqual(second.errors, []);
  assert.equal(await first.evaluate('JSON.stringify(localStorage).includes("second-key") || document.cookie.includes("vision_web_session")'), false);
  await first.evaluate('document.querySelector("#input").value = "private unsent draft"; document.querySelector("#input").dispatchEvent(new Event("input", {bubbles:true})); document.querySelector("[data-action=settings]").click()');
  await first.wait('[...document.querySelectorAll("#settings button")].some(b => b.textContent === "General")');
  await first.evaluate('[...document.querySelectorAll("#settings button")].find(b => b.textContent === "General").click()');
  await first.wait('[...document.querySelectorAll("#settings button")].some(b => b.textContent === "Sign out")');
  await first.evaluate('[...document.querySelectorAll("#settings button")].find(b => b.textContent === "Sign out").click()');
  await first.wait('document.querySelector("#web-key")');
  await second.wait('document.querySelector("#web-key")');
  assert.equal(await first.evaluate('localStorage.getItem("unsent")'), null);
  console.log("PASS HttpOnly session, logout, and no unhandled browser errors");

  // The website a computer serves itself: that computer goes by its own name. (localhost: cookies don't tell ports apart)
  const own = await open(sites.own.replace("127.0.0.1", "localhost"));
  inspected = own;
  await own.wait('document.querySelector("#web-key") && !document.querySelector("#web-login button").disabled');
  await own.evaluate('document.querySelector("#web-key").value = "attic-key"; document.querySelector("#web-login").requestSubmit()');
  await own.wait('document.querySelector("#machine")?.textContent === "Attic" && document.querySelector("#conn").classList.contains("online")', "its name beside the dot");
  await own.evaluate('document.querySelector("[data-action=settings]").click()');
  await own.evaluate('document.querySelector(".set-nav-item[data-page=about]").click()');
  await own.wait('document.querySelector(".set-body[data-page=about]")?.textContent.includes("Vision on Attic")', "About says whose Vision it is");
  await own.shot("web-about.png");
  await own.evaluate('document.querySelector(".set-nav-item[data-page=computer]").click()');
  await own.wait('document.querySelector(".set-name")?.value === "Attic"', "and so does Computers");
  assert.deepEqual(own.errors, []);
  console.log("PASS the website's own computer goes by its name");
} catch (error) {
  if (inspected) {
    console.error("Browser errors:", inspected.errors);
    writeFileSync(join(out, "web-failed.html"), await inspected.evaluate("document.documentElement.outerHTML"));
    const shot = await inspected.send("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(out, "web-failed.png"), Buffer.from(shot.data, "base64"));
  }
  throw error;
} finally {
  for (const socket of connections) socket.close();
  chrome?.kill("SIGTERM");
  fixture.kill("SIGTERM");
  await pause(500);
  rmSync(scratch, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
