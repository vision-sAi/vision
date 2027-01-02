// Screenshots of the window without a window: the built page in headless Chromium, with fake-tauri.js in
// place of the native side. `npm run shots` (or `node harness/shots.mjs chat:dark plan:light …`) writes
// harness/out/<scene>-<theme>[-<os>].png and prints each scene's checks.
//
// Needs a Chromium: $CHROME, else helium, chromium or google-chrome on the PATH, else Chrome or Edge where
// Windows and macOS install them (neither puts them on the PATH). It runs in a scratch profile, so the
// browser you use day to day is never touched.

import { execFileSync, spawn, spawnSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const root = join(here, "..");
const out = join(here, "out");
const installed = process.platform === "win32"
  ? ["Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"].flatMap((exe) =>
      [process.env.PROGRAMFILES, process.env["PROGRAMFILES(X86)"], process.env.LOCALAPPDATA].filter(Boolean).map((dir) => join(dir, exe)))
  : process.platform === "darwin"
    ? ["Google Chrome", "Chromium", "Microsoft Edge"].map((app) => `/Applications/${app}.app/Contents/MacOS/${app}`)
    : [];
const browser = process.env.CHROME
  || ["helium", "chromium", "chromium-browser", "google-chrome"].find((b) => spawnSync("sh", ["-c", `command -v ${b}`]).status === 0)
  || installed.find((path) => statSync(path, { throwIfNoEntry: false }));
if (!browser) throw new Error("no Chromium found: set CHROME");

execFileSync("npx", ["vite", "build", "--logLevel", "error"], { cwd: root, stdio: "inherit", shell: process.platform === "win32" });
const site = mkdtempSync(join(tmpdir(), "vision-shots-"));
cpSync(join(root, "dist"), site, { recursive: true });
cpSync(join(here, "fake-tauri.js"), join(site, "fake-tauri.js"));
cpSync(join(here, "scenes.js"), join(site, "scenes.js"));
cpSync(join(here, "preview-demo.html"), join(site, "preview-demo.html"));  // the site the live preview's scenes show
// The window's own content security policy, as the app applies it: a picture or a script it would block
// is blocked here too (blob: pictures once showed only their captions in the app while every shot passed).
const csp = JSON.parse(readFileSync(join(root, "src-tauri/tauri.conf.json"), "utf8")).app?.security?.csp ?? "";
const page = readFileSync(join(site, "index.html"), "utf8")
  .replace("<head>", '<head>\n<script src="/scenes.js"></script>\n<script src="/fake-tauri.js"></script>'
    + (csp ? `\n<meta http-equiv="Content-Security-Policy" content="${csp.replace(/"/g, "&quot;")}">` : ""));
writeFileSync(join(site, "index.html"), page);

const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml" };
const server = createServer((req, res) => {
  // A slow answer holds the page's virtual clock still: how a step gives a video real time to decode.
  if (req.url.startsWith("/__wait")) { setTimeout(() => res.writeHead(404).end(), 50); return; }
  const path = join(site, decodeURIComponent(new URL(req.url, "http://x").pathname));
  const file = statSync(path, { throwIfNoEntry: false })?.isFile() ? path : join(site, "index.html");
  res.writeHead(200, { "content-type": types[extname(file)] ?? "application/octet-stream" });
  res.end(readFileSync(file));
}).listen(0, "127.0.0.1");
await new Promise((r) => server.on("listening", r));
const port = server.address().port;

const scenesSrc = readFileSync(join(here, "scenes.js"), "utf8");
const all = [...scenesSrc.matchAll(/^    "?([\w-]+)"?: \{/gm)].map((m) => m[1]);
const wanted = process.argv.slice(2).length ? process.argv.slice(2) : all.flatMap((s) => [`${s}:dark`, `${s}:light`]);

/** The browser, run without blocking: the page it loads comes from this process's own server. */
function run(args) {
  return new Promise((resolve) => {
    const child = spawn(browser, args, { stdio: ["ignore", "pipe", "ignore"] });
    let stdout = "";
    child.stdout.on("data", (d) => (stdout += d));
    const timer = setTimeout(() => child.kill(), 60000);
    child.on("close", () => { clearTimeout(timer); resolve(stdout); });
  });
}

mkdirSync(out, { recursive: true });
const profile = mkdtempSync(join(tmpdir(), "vision-shots-profile-"));
let failed = 0;
for (const spec of wanted) {
  const [scene, theme = "dark", os = "linux"] = spec.split(":");
  const url = `http://127.0.0.1:${port}/?scene=${scene}&theme=${theme}&os=${os}`;
  const name = `${scene}-${theme}${os === "linux" ? "" : "-" + os}`;
  // A scene made for another window says so on its first line: `size: "1700,900"`.
  const size = scenesSrc.match(new RegExp(`^    "?${scene}"?: \\{[^\\n]*size: "(\\d+,\\d+)"`, "m"))?.[1] ?? "1280,860";
  // One for somebody who asked their system for less motion: `reduced: true` there.
  const reduced = new RegExp(`^    "?${scene}"?: \\{[^\\n]*reduced: true`, "m").test(scenesSrc);
  // No extensions: one that a program on this computer adds to every profile (a VPN does) would be downloaded on each
  // launch, and left half installed in the temp folder when the browser exits.
  // No crash reporter: where it can't reach its server (a VPN that blocks it) the browser hangs a minute and a half as it exits.
  const common = [`--headless=new`, `--user-data-dir=${profile}`, "--disable-gpu", "--hide-scrollbars", "--autoplay-policy=no-user-gesture-required", "--no-first-run",
    "--disable-breakpad", "--disable-crash-reporter", "--disable-extensions",
    ...(reduced ? ["--force-prefers-reduced-motion"] : []), `--window-size=${size}`, "--force-device-scale-factor=1", "--virtual-time-budget=6000"];
  await run([...common, `--screenshot=${join(out, name + ".png")}`, url]);
  const dom = await run([...common, "--dump-dom", url]);
  const results = (dom.match(/<pre id="harness-results"[^>]*>([\s\S]*?)<\/pre>/)?.[1] ?? "").trim();
  const lines = results.split("\n").filter((l) => l && l !== "DONE");
  failed += lines.filter((l) => l.startsWith("FAIL")).length;
  console.log(`${name}: ${results.includes("DONE") ? "ran" : "DID NOT FINISH"}${lines.length ? "\n  " + lines.join("\n  ") : ""}`);
}
server.close();
rmSync(profile, { recursive: true, force: true });
rmSync(site, { recursive: true, force: true });
console.log(`screenshots in ${out}`);
process.exit(failed ? 1 : 0);
