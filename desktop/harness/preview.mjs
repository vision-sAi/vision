// The live preview in a real browser: sites shown through vision/preview.py in a frame, as the app shows them, and
// pointed at with a real mouse. The sites (tests/preview_fixture.py) have every habit that breaks a naive preview:
// no frames allowed, a strict script policy, absolute addresses, a service worker, a socket, an event stream, a
// cookie login, and an API on another port that only knows the site by its own address. Also a folder of plain
// files, and (unless --no-vite) this app's own Vite dev server, for a real hot-reload client.
//
//   CHROME=… VISION_TEST_PYTHON=… node harness/preview.mjs [--no-vite]
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, existsSync, writeFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)), "..");
const desktop = join(root, "desktop");
const scratch = mkdtempSync(join(tmpdir(), "vision-preview-browser-"));
const out = join(desktop, "harness/out");
mkdirSync(out, { recursive: true });
const python = process.env.VISION_TEST_PYTHON || "python3";
const browser = process.env.CHROME || ["helium", "chromium", "google-chrome"].find((name) => spawnSync("which", [name]).status === 0);
if (!browser) throw new Error("Set CHROME to a Chromium browser.");
const withVite = !process.argv.includes("--no-vite");
const VITE = 14207;
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const children = [];
let chrome;

async function until(fn, label, seconds = 15) {
  const limit = Date.now() + seconds * 1000;
  let last;
  while (Date.now() < limit) {
    try { if (await fn()) return; } catch (e) { last = e; }
    await pause(60);
  }
  throw new Error(`Timed out: ${label}${last ? ` (${last.message})` : ""}`);
}

/** One debugging session: the page, and every frame in it by the address it shows. */
async function session(url) {
  const socket = new WebSocket(url);
  await new Promise((ok, no) => { socket.onopen = ok; socket.onerror = no; });
  let next = 0;
  const pending = new Map(), contexts = new Map(), events = [];
  socket.onmessage = (event) => {
    const m = JSON.parse(event.data);
    if (m.method?.startsWith("Network.webSocket")) events.push(m);
    if (m.id) {
      const call = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) call?.reject(new Error(JSON.stringify(m.error))); else call?.resolve(m.result);
    } else if (m.method === "Runtime.executionContextCreated") {
      const c = m.params.context;
      if (c.auxData?.isDefault) contexts.set(c.id, c.origin);
    } else if (m.method === "Runtime.executionContextDestroyed") contexts.delete(m.params.executionContextId);
    else if (m.method === "Runtime.executionContextsCleared") contexts.clear();
  };
  const send = (method, params = {}) => new Promise((ok, no) => {
    const id = ++next;
    pending.set(id, { resolve: ok, reject: no });
    socket.send(JSON.stringify({ id, method, params }));
  });
  const evaluate = async (expression, origin) => {
    const contextId = origin ? [...contexts].reverse().find(([, o]) => o === origin)?.[0] : undefined;
    if (origin && !contextId) throw new Error(`no frame of ${origin} here`);
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true, ...(contextId ? { contextId } : {}) });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result?.value;
  };
  const mouse = async (type, x, y, more = {}) => send("Input.dispatchMouseEvent", { type, x, y, button: type === "mouseMoved" ? "none" : "left", clickCount: type === "mouseMoved" ? 0 : 1, ...more });
  const shot = async (name) => writeFileSync(join(out, name), Buffer.from((await send("Page.captureScreenshot", { format: "png" })).data, "base64"));
  await send("Runtime.enable");
  await send("Page.enable");
  return { send, evaluate, mouse, shot, events, close: () => socket.close() };
}

// The window that holds the frame: Vision's, cut down to the frame and what the page says to it.
const FRAME = { x: 24, y: 24, w: 1180, h: 820 };
const HOST = `<!doctype html><meta charset="utf-8"><title>Vision (stand-in)</title>
<body style="margin:0;background:#17151f">
<iframe id="f" style="position:fixed;left:${FRAME.x}px;top:${FRAME.y}px;width:${FRAME.w}px;height:${FRAME.h}px;border:0;border-radius:12px;background:#fff"
  sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads allow-pointer-lock"></iframe>
<script>
window.heard = [];
addEventListener("message", (e) => { if (e.source === f.contentWindow && e.data && e.data.vision === "preview") heard.push(e.data); });
window.show = (url) => { heard.length = 0; f.src = url; };
window.tell = (m) => f.contentWindow.postMessage(Object.assign({ vision: "preview-host" }, m), "*");
window.last = (type) => heard.filter((m) => m.type === type).pop() || null;
</script>`;

const failures = [];
function check(name, fn) {
  try { fn(); console.log(`PASS ${name}`); } catch (e) { failures.push(name); console.log(`FAIL ${name}\n     ${String(e.message).split("\n").slice(0, 6).join("\n     ")}`); }
}

try {
  if (withVite) {
    const vite = spawn(process.execPath, [join(desktop, "node_modules/vite/bin/vite.js"), "--port", String(VITE), "--strictPort", "--logLevel", "error"], { cwd: desktop, stdio: "ignore" });
    children.push(vite);
    await until(async () => (await fetch(`http://localhost:${VITE}/`).catch(() => null))?.ok, "the Vite dev server", 60);
  }
  const fixture = spawn(python, ["tests/preview_fixture.py", ...(withVite ? [`http://localhost:${VITE}`] : [])], { cwd: root, stdio: ["ignore", "pipe", "pipe"] });
  children.push(fixture);
  let said = "", errors = "";
  fixture.stdout.on("data", (d) => { said += d; });
  fixture.stderr.on("data", (d) => { errors += d; });
  await until(() => said.includes("\n") || fixture.exitCode !== null, "the sites");
  if (fixture.exitCode !== null) throw new Error(errors);
  const sites = JSON.parse(said.trim().split("\n")[0]);
  const host = createServer((req, res) => res.writeHead(200, { "content-type": "text/html" }).end(HOST)).listen(0, "127.0.0.1");
  await new Promise((r) => host.on("listening", r));
  const hp = host.address().port;

  const profile = join(scratch, "profile");
  chrome = spawn(browser, ["--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-port=0", "--no-first-run", "--disable-gpu", "--disable-breakpad",
    "--window-size=1228,868", "about:blank"], { stdio: "ignore" });
  await until(() => existsSync(join(profile, "DevToolsActivePort")), "browser startup");
  const port = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n")[0];
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const page = await session(targets.find((p) => p.type === "page").webSocketDebuggerUrl);

  /** A frame's own page, wherever the browser keeps it: in the window's process, or one of its own. */
  const frames = new Map();
  const inFrame = async (origin, expression) => {
    try { return await page.evaluate(expression, origin); } catch (e) { if (!/no frame of/.test(e.message)) throw e; }
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const target = list.find((t) => t.type === "iframe" && t.url.startsWith(origin));
    if (!target) throw new Error(`no frame of ${origin}`);
    if (!frames.has(target.id)) frames.set(target.id, await session(target.webSocketDebuggerUrl));
    return frames.get(target.id).evaluate(expression);
  };
  const open = async (hostName, frameUrl) => {
    await page.send("Page.navigate", { url: `http://${hostName}:${hp}/` });
    await until(() => page.evaluate("typeof window.show === 'function'"), "the window");
    await page.evaluate(`show(${JSON.stringify(frameUrl)})`);
  };
  const at = async (origin, selector) => {
    const r = await inFrame(origin, `(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
    return { x: FRAME.x + r.x, y: FRAME.y + r.y };
  };
  const checks = (origin) => inFrame(origin, "window.__checks || {}");

  // ------------------------------------------------------------ the desktop app on Windows: the frame under the app's own site
  const site = sites.previews.site;
  const origin = `http://${site.name}.tauri.localhost:${site.port}`;
  await open("tauri.localhost", origin + "/");
  await until(() => page.evaluate("!!last('ready')"), "the page saying it is there");
  check("a site that forbids frames and inline scripts shows, and carries the picker", () => {});
  await until(async () => { const c = await checks(origin); return ["login", "cookie", "api", "private", "socket", "events", "worker", "top"].every((k) => k in c); }, "the page's own habits");
  const c = await checks(origin);
  check("it runs under the preview's address, framed", () => { assert.equal(c["origin-seen"], `${site.name}.tauri.localhost:${site.port}`); assert.equal(c.top, "framed"); });
  check("its login cookie counts as its own (same site as the app)", () => { assert.equal(c.login, "dom"); assert.equal(c.cookie, "dom"); assert.equal(c["script-cookie"], "kept, and the login hidden from it"); });
  check("its API on another port knows it by its own address", () => assert.equal(c.api, `hi from http://localhost:${sites.ports.site}`));
  check("what that API doesn't share with it stays unread", () => assert.equal(c.private, 403));
  check("its WebSocket and its event stream", () => { assert.equal(c.socket, "echo hi"); assert.equal(c.events, "tick"); });
  check("its service worker", () => assert.equal(c.worker, "ready"));

  await page.evaluate("tell({ do: 'pick', on: true })");
  const title = await at(origin, "#hero-title");
  await page.mouse("mouseMoved", title.x, title.y);
  await pause(250);
  await page.shot("preview-pointing.png");
  await page.mouse("mousePressed", title.x, title.y);
  await page.mouse("mouseReleased", title.x, title.y);
  await until(() => page.evaluate("!!last('picked')"), "a pick");
  const picked = await page.evaluate("last('picked')");
  check("a click picks the element under it, in words a model can find it by", () => {
    const e = picked.element;
    assert.equal(e.label, "h1#hero-title");
    assert.equal(e.selector, "#hero-title");
    assert.equal(e.text, "Ship faster with Acme");
    assert.match(e.classes, /hero-title text-4xl/);
    assert.match(e.styles, /font 44px\/700/);
    assert.equal(e.page, "/");
    assert.match(e.html, /^<h1 id="hero-title" class="hero-title text-4xl">Ship faster with Acme<\/h1>$/);
    assert.equal(picked.more, false);
  });
  check("picking one ends the pointing", () => {});
  await until(() => page.evaluate("last('picking') && last('picking').on === false"), "pointing to end");
  await page.shot("preview-picked.png");

  await page.evaluate("heard.length = 0; tell({ do: 'pick', on: true })");
  const cta = await at(origin, ".cta");
  await page.mouse("mouseMoved", cta.x, cta.y);
  await page.mouse("mousePressed", cta.x, cta.y, { modifiers: 8 });
  await page.mouse("mouseReleased", cta.x, cta.y, { modifiers: 8 });
  await until(() => page.evaluate("!!last('picked')"), "a second pick");
  const second = await page.evaluate("last('picked')");
  const card = await at(origin, ".card:nth-of-type(2)");
  await page.mouse("mouseMoved", card.x, card.y);
  await page.mouse("mousePressed", card.x, card.y, { modifiers: 8 });
  await page.mouse("mouseReleased", card.x, card.y, { modifiers: 8 });
  await until(() => page.evaluate("heard.filter((m) => m.type === 'picked').length === 2"), "a third pick");
  const third = await page.evaluate("last('picked')");
  check("Shift-click picks several, and the page never feels the clicks", async () => {});
  check("…the button", () => { assert.equal(second.element.label, "button.cta"); assert.equal(second.more, true); assert.match(second.element.attrs, /type="button"/); });
  check("…one of three alike, told apart", () => { assert.equal(third.element.selector, "li.card:nth-of-type(2)"); assert.equal(third.element.n, 3); });  // after the heading and the button
  check("…and the page's own click handler didn't run", async () => {});
  assert.equal((await checks(origin)).clicked, undefined, "the page felt a click while pointing");
  await page.evaluate("tell({ do: 'pick', on: false }); tell({ do: 'clear' })");
  await pause(100);
  await page.mouse("mousePressed", cta.x, cta.y);
  await page.mouse("mouseReleased", cta.x, cta.y);
  await until(async () => (await checks(origin)).clicked === "yes", "the page's own click");
  check("with pointing off the page is itself again", () => {});

  await page.evaluate("heard.length = 0");
  const link = await at(origin, "nav a");
  await page.mouse("mousePressed", link.x, link.y);
  await page.mouse("mouseReleased", link.x, link.y);
  await until(() => page.evaluate("last('ready') && last('ready').path === '/pricing'"), "following a link");
  await page.evaluate("heard.length = 0; tell({ do: 'go', path: '/account' })");
  await until(() => page.evaluate("last('ready') && last('ready').path === '/account'"), "going to a page");
  check("links and the address bar move the page, and it says where it is", () => {});

  // ------------------------------------------------------------ plain files: they change, the page follows
  const folder = sites.previews.folder, forigin = `http://${folder.name}.tauri.localhost:${folder.port}`;
  await open("tauri.localhost", forigin + "/");
  await until(() => page.evaluate("!!last('ready')"), "the folder's page");
  const loaded = await inFrame(forigin, "window.__loaded");
  await pause(700);
  writeFileSync(join(sites.folder, "style.css"), "body { font: 18px system-ui; padding: 40px; } .title { color: rgb(200, 30, 60); }");
  await until(async () => (await inFrame(forigin, "getComputedStyle(document.querySelector('.title')).color")) === "rgb(200, 30, 60)", "the new style");
  check("a changed stylesheet is swapped in without loading the page again", () => {});
  assert.equal(await inFrame(forigin, "window.__loaded"), loaded, "the page was loaded again for a stylesheet");
  writeFileSync(join(sites.folder, "index.html"), readFileSync(join(sites.folder, "index.html"), "utf8").replace(">one<", ">two<"));
  await until(async () => (await inFrame(forigin, "document.querySelector('#count')?.textContent")) === "two", "the new page");
  check("a changed page is loaded again", () => {});

  // ------------------------------------------------------------ a real Vite dev server
  if (withVite) {
    const vite = sites.previews.extra0, vorigin = `http://${vite.name}.tauri.localhost:${vite.port}`;
    await page.send("Network.enable");
    await open("tauri.localhost", vorigin + "/");
    await until(() => page.evaluate("!!last('ready')"), "Vite's page");
    // Its modules, each asked for by an absolute path and compiled as it is asked for, and its pre-bundled packages.
    const fetched = () => inFrame(vorigin, "performance.getEntriesByType('resource').map((e) => new URL(e.name).pathname)");
    await until(async () => { const got = await fetched(); return ["/@vite/client", "/src/main.ts", "/src/render.ts"].every((f) => got.includes(f)) && got.some((f) => f.startsWith("/node_modules/.vite/deps/")); }, "Vite's modules", 40);
    check("a real Vite dev server's modules load through it", () => {});
    // Its hot-reload socket: opened by its own client under the preview's address, and answered by Vite itself.
    const opened = () => page.events.find((e) => e.method === "Network.webSocketCreated" && e.params.url.startsWith(`ws://${vite.name}.tauri.localhost:${vite.port}/`));
    await until(() => !!opened(), "Vite's hot-reload socket", 20);
    const id = opened().params.requestId;
    await until(() => page.events.some((e) => e.method === "Network.webSocketFrameReceived" && e.params.requestId === id && /"type":\s*"connected"/.test(e.params.response.payloadData)), "Vite answering on it", 20);
    check("…and its hot reload is connected", () => {});
    await until(() => page.evaluate("heard.some((m) => m.hot)"), "the page saying it follows its files", 10);
    check("…so the pane knows the page follows its files by itself", () => {});
    await page.shot("preview-vite.png");
  }

  // ------------------------------------------------------------ a browser: the same host as the website, in with a ticket
  const plain = `http://127.0.0.1:${site.port}`;
  await open("127.0.0.1", `${plain}/`);
  await pause(600);
  check("without Vision's say-so the port shows nothing", async () => {});
  assert.equal(await page.evaluate("heard.length"), 0, "a page answered with no ticket");
  await open("127.0.0.1", `${plain}/__vision_preview__/enter?t=${encodeURIComponent(sites.tickets.site)}&to=${encodeURIComponent("/pricing")}`);
  await until(() => page.evaluate("last('ready') && last('ready').path === '/pricing'"), "the page, in with a ticket");
  await until(async () => "cookie" in (await checks(plain)) && "worker" in (await checks(plain)), "the page's habits in a browser");
  const b = await checks(plain);
  check("a browser comes in with a ticket, and the site works there too", () => { assert.equal(b.cookie, "dom"); assert.equal(b.socket, "echo hi"); assert.equal(b.api, `hi from http://localhost:${sites.ports.site}`); });

  // ------------------------------------------------------------ the app where its window isn't a site of its own (macOS, Linux)
  const mac = `http://${site.name}.localhost:${site.port}`;
  await open("app.localhost", mac + "/");
  await until(() => page.evaluate("!!last('ready')"), "the page under a foreign window");
  await until(async () => { const c = await checks(mac); return ["cookie", "socket", "api", "worker", "script-cookie"].every((k) => k in c); }, "its habits there");
  const m = await checks(mac);
  check("under a window of another site the preview keeps the site's cookies, so its login sticks", () => { assert.equal(m.cookie, "dom"); assert.equal(m["script-cookie"], "kept, and the login hidden from it"); });
  check("…and the rest works as under the app's own site", () => { assert.equal(m.socket, "echo hi"); assert.equal(m.api, `hi from http://localhost:${sites.ports.site}`); assert.equal(m.worker, "ready"); });

  // ------------------------------------------------------------ Vision's own window, from Select to the message sent
  // The built page with the harness's stand-in for the native side (no model, no server), and a real preview in its pane.
  execFileSync(process.execPath, [join(desktop, "node_modules/vite/bin/vite.js"), "build", "--logLevel", "error"], { cwd: desktop, stdio: "inherit" });
  const dist = join(desktop, "dist");
  const csp = JSON.parse(readFileSync(join(desktop, "src-tauri/tauri.conf.json"), "utf8")).app.security.csp;
  const index = readFileSync(join(dist, "index.html"), "utf8").replace("<head>", `<head>\n<script src="/preview-config.js"></script>\n<script src="/scenes.js"></script>\n<script src="/fake-tauri.js"></script>\n<meta http-equiv="Content-Security-Policy" content="${csp.replace(/"/g, "&quot;")}">`);
  const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml" };
  const app = createServer((req, res) => {
    const path = decodeURIComponent(new URL(req.url, "http://x").pathname);
    if (path === "/preview-config.js") return res.writeHead(200, { "content-type": "text/javascript" }).end(`window.__PREVIEW = ${JSON.stringify({ ...site, path: "/" })};`);
    if (path === "/__wait") return res.writeHead(404).end();
    const file = [join(dist, path), join(desktop, "harness", path)].find((f) => /\.\w+$/.test(path) && existsSync(f));
    if (!file) return res.writeHead(200, { "content-type": "text/html" }).end(index);
    res.writeHead(200, { "content-type": types[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
  }).listen(0, "127.0.0.1");
  await new Promise((r) => app.on("listening", r));
  await page.send("Emulation.setDeviceMetricsOverride", { width: 1700, height: 900, deviceScaleFactor: 1, mobile: false });
  await page.send("Page.navigate", { url: `http://tauri.localhost:${app.address().port}/?scene=previewlive&theme=dark&os=windows` });
  const $ = (expression) => page.evaluate(expression);
  await until(() => $("!!document.querySelector('#preview iframe') && !document.querySelector('.preview-pick').disabled"), "the pane, with the page answering", 20);
  check("Vision shows the chat's site in its pane, under the app's own site", async () => {});
  assert.equal(await $("document.querySelector('#preview iframe').src"), origin + "/");
  const paneAt = async (selector) => {
    const box = await $("(() => { const r = document.querySelector('#preview iframe').getBoundingClientRect(); return { x: r.x, y: r.y }; })()");
    const r = await inFrame(origin, `(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
    return { x: box.x + r.x, y: box.y + r.y };
  };
  await until(() => $("Math.round(document.querySelector('#preview').getBoundingClientRect().right) === window.innerWidth - 8"), "the pane to slide in");
  await $("document.querySelector('.preview-pick').click()");
  const heading = await paneAt("#hero-title");
  await page.mouse("mouseMoved", heading.x, heading.y);
  await pause(300);
  await page.shot("preview-app-pointing.png");
  await page.mouse("mousePressed", heading.x, heading.y);
  await page.mouse("mouseReleased", heading.x, heading.y);
  await until(() => $("document.querySelector('#attachments .attachment.pick .file-name')?.textContent === 'h1#hero-title'"), "the pick in the composer");
  check("Select, then a click in the page: the element waits in the composer", () => {});
  check("…and the box is ready for what to do with it", async () => {});
  assert.equal(await $("document.activeElement === document.querySelector('#input') && document.querySelector('.preview-pick').getAttribute('aria-pressed')"), "false");
  await $("(() => { const i = document.querySelector('#input'); i.value = 'make this bigger'; i.dispatchEvent(new Event('input', { bubbles: true })); })()");
  await page.shot("preview-app-picked.png");
  await $("document.querySelector('#input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))");
  await until(() => $("window.__sent.some((f) => f.type === 'message')"), "the message");
  const sentText = await $("window.__sent.find((f) => f.type === 'message').text");
  check("the message says what \"this\" is", () => {
    assert.match(sentText, /^make this bigger\n\n\[Picked in the live preview: <h1#hero-title> "Ship faster with Acme" \| page \/ \| selector #hero-title \| class "hero-title text-4xl" \| size \d+×\d+ in a \d+×\d+ window \| styles font 44px\/700 [^|]+ \| html <h1 id="hero-title" class="hero-title text-4xl">Ship faster with Acme<\/h1>\]$/);
  });
  check("…the page's marker is gone with it, and the chat shows the words with a chip", async () => {});
  assert.equal(await $("[...document.querySelectorAll('#transcript .msg.user')].pop().querySelector('.bubble').textContent"), "make this bigger");
  assert.equal(await $("!!document.querySelector('#transcript .pick-chip') && !document.querySelector('#attachments .attachment.pick')"), true);
  // The bar: the address, back, and what the page reports going wrong.
  await $("(() => { const i = document.querySelector('.preview-where input'); i.value = '/pricing'; i.form.requestSubmit(); })()");
  await until(async () => (await inFrame(origin, "location.pathname")) === "/pricing", "the address bar's page");
  await $("document.querySelector('#preview [title=Back]').click()");
  await until(async () => (await inFrame(origin, "location.pathname")) === "/" && (await $("document.querySelector('.preview-where input').value")) === "/", "going back");
  check("the bar's address and Back move the page, and follow it", () => {});
  await inFrame(origin, "console.error('Hydration failed: the server rendered 3 cards and the client 4'), 1");
  await until(() => $("!document.querySelector('.preview-errors').hidden && document.querySelector('.preview-errors span').textContent === '1'"), "the error count");
  check("what the page logs as an error is counted in the bar", () => {});
  await page.shot("preview-app-error.png");
  app.close();

  page.close();
  for (const f of frames.values()) f.close();
  host.close();
} catch (e) {
  failures.push("the run itself");
  console.error(e);
} finally {
  chrome?.kill();
  for (const child of children) {
    if (process.platform === "win32" && child.pid) spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"]);
    else child.kill();
  }
  await pause(300);
  try { rmSync(scratch, { recursive: true, force: true }); } catch { /* the browser still holds its profile */ }
}
console.log(failures.length ? `\n${failures.length} failed: ${failures.join("; ")}` : "\nAll of it works.");
process.exit(failures.length ? 1 : 0);
