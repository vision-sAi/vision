// What the fake server holds for each screenshot (fake-tauri.js plays it). Each scene: chats, history,
// projects, http overrides, and steps run after connecting: {frame}, {click: selector}, {type: [sel, text]},
// {key: [sel, key]}, {run: fn}, {check: "what", fn: () => bool}; `wait` is the pause before a step (ms).

(() => {
  const now = Date.now() / 1000;
  const D = 86400;
  const TONIGHT = new Date().setHours(23, 59, 0, 0) / 1000;
  const clockOf = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const chat = (id, title, ago, more = {}) => ({
    type: "chat", chat: id, source: "server", title, provider: "claude", model: "Opus 5.5", model_id: "opus", effort: "high",
    folder: "~/code/vision", busy: false, waiting: false, questions: [], queued: [], updated: now - ago, mode: "auto", ...more,
  });
  const CHATS = [
    chat("c1", "Fix the flaky upload test", 600, { context: { tokens: 84_000, window: 200_000 } }),
    chat("c2", "Weekend plans in Austin", 3000, { busy: true, model: "Sonnet 5.5", folder: "~" }),
    chat("c3", "Frigate camera dropouts", D + 100, { source: "terminal", folder: "~" }),
    chat("c4", "Draft the TestFlight notes", 3 * D, { waiting: true }),
    chat("c5", "Compare NAS drives", 12 * D, { folder: "~" }),
    chat("c6", "Homelab backup plan", 50 * D, { folder: "~" }),
    chat("sc1", "Vision desktop app", 120, { project: "p1" }),
  ];
  const FIRST = "Fix the flaky upload test", TRIP = "Weekend plans in Austin", PLAN = "Homelab backup plan", BEDS = "Plan the garden beds";
  const began = (chat, more = {}) => ({ frame: { type: "start", chat, text: "go on", ...more } });
  const reply = (chat, more = {}) => ({ frame: { type: "done", chat, text: "All done.", error: "", busy: false, duration_ms: 900, ...more } });
  const LONG_TITLE = "Compare NAS drives for the rack by noise, price and power draw";
  // GET /sessions: every earlier conversation, any provider, newest first (the History sheet).
  const SESSIONS = [
    { id: "s-1", title: "Fix the flaky upload test", age: "10m", updated: now - 600, provider: "claude", model: "Opus 5.5", effort: "high", current: true, chat: "c1" },
    { id: "s-2", title: "Why is the Plex transcoder pinning a core", age: "3h", updated: now - 3 * 3600, provider: "codex", model: "GPT-5.5", effort: "medium", current: false, chat: null },
    { id: "s-3", title: "Plan the garden beds for spring", age: "1d", updated: now - D - 3600, provider: "claude", model: "Sonnet 5.5", current: false, chat: null },
    { id: "s-4", title: "Grocery list for the week", age: "4d", updated: now - 4 * D, provider: "grok", model: "Grok 5", current: false, chat: null },
    { id: "s-5", title: "Rewrite the README intro", age: "40d", updated: now - 40 * D, provider: "claude", model: "Opus 5.5", current: false, chat: null },
  ];
  // Every project is a scout (vision/projects.py): a name, colour and trait, and the mood the server works out.
  const PROJECTS = [
    { id: "p1", title: "Vision desktop app", status: "active", folder: "~/code/vision", chat: "sc1", threads: { ready_for_review: 2, working: 1 },
      goal: "Keep the Vision desktop app moving: triage new issues, fix what's small, and draft PRs for the rest.",
      brief: "Keep the Vision desktop app moving: triage new issues, fix what's small, and draft PRs for the rest. Every morning at 8 AM.",
      scout: { name: "Atlas", hue: 205, trait: "antenna" }, mood: "proud", leash: "checkins", settings: { autonomy: "balanced", leash: "checkins" }, tokens_out: 48210,
      rules: [{ action: "land", label: "Land a branch into the project folder", rule: "asks", set: false },
        { action: "publish", label: "Push or open a pull request", rule: "asks", set: false },
        { action: "send", label: "Send anything outside the computer (email, messages, comments)", rule: "never", set: true },
        { action: "destructive", label: "Delete files outside its folder, or install software", rule: "asks", set: false }],
      checkin: { schedule: { id: "k1", repeat: "daily", time: "08:00", enabled: true, next_run: now + 13 * 3600 }, last: { started: now - 3 * 3600, ended: now - 3 * 3600 + 2340, needs_you: 2 }, running: null } },
    { id: "p2", title: "Homelab cleanup", status: "active", folder: "~", threads: { working: 1, idle: 1 },
      goal: "Keep the homelab tidy: old images, full disks, stale backups.",
      scout: { name: "Juniper", hue: 32, trait: "sprout" }, mood: "focused", leash: "on_call", settings: { autonomy: "ask" } },
    { id: "p3", title: "Inbox and calendar", status: "active", folder: "~", threads: {},
      goal: "Sort the inbox every morning and flag what needs an answer.",
      scout: { name: "Wren", hue: 268, trait: "ears" }, mood: "asleep", leash: "checkins", settings: { autonomy: "balanced" },
      checkin: { schedule: { id: "k3", repeat: "weekdays", time: "07:00", enabled: true, next_run: (() => { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(7, 0, 0, 0); return d.getTime() / 1000; })() }, last: null, running: null } },
    { id: "p4", title: "Frigate cameras", status: "active", folder: "~", threads: {},
      goal: "Keep every Frigate camera recording and say when one drops out.",
      scout: { name: "Moss", hue: 140, trait: "curl" }, mood: "proud", leash: "autonomous", settings: { autonomy: "free" } },
  ];

  const t1 = "I'll look at the test and the cleanup code first.";
  const t2 = "\n\nFound it. `drop_uploads` runs on a timer, and when the test is slow the file is gone before the assertion reads it. I made it skip anything younger than a minute:";
  const t3 = "\n\nThe test passed 50 runs in a row after that.\n\n```python\nfor path in UPLOAD_DIR.iterdir():\n    if time.time() - path.stat().st_mtime < 60:\n        continue  # still being read\n    path.unlink(missing_ok=True)\n```\n\nWant me to commit it?";
  const L1 = [...t1].length, L2 = [...(t1 + t2)].length;
  const TOOLS = [
    { id: "t1", name: "Read", detail: "tests/test_upload.py", done: true, at: L1, output: "import unittest\n…" },
    { id: "t2", name: "Grep", detail: "drop_uploads", done: true, at: L1, output: "vision/server.py:412: def drop_uploads(paths):" },
    { id: "t3", name: "Edit", detail: "vision/server.py", done: true, at: L2, diff: [{ old: 410, new: 410, lines: [
      " def drop_uploads(paths):", "     for path in paths:", "+        if time.time() - path.stat().st_mtime < 60:",
      "+            continue  # still being read", "-        # remove it", "         path.unlink(missing_ok=True)"] }] },
    { id: "t4", name: "Bash", detail: "for i in $(seq 50); do pytest -q tests/test_upload.py; done", done: true, at: L2,
      input: [["description", "Run the test 50 times"], ["command", "for i in $(seq 50); do pytest -q tests/test_upload.py; done"]],
      output: "..........\n50 passed in 41.2s" },
  ];
  const AGENTS = [{ id: "a1", kind: "Explore", label: "Find every caller of drop_uploads", done: true, tools: 6, model: "Haiku 5.5", at: L1,
    prompt: "Find every caller of drop_uploads and say when each runs.",
    steps: [{ tool: "Grep", detail: "drop_uploads" }, { tool: "Read", detail: "vision/server.py" }],
    summary: "Two callers: the `unqueue` handler and the hourly sweep." }];
  const HISTORY = { c1: [
    { role: "user", text: "why does test_upload fail about one run in five?" },
    { role: "assistant", text: t1 + t2 + t3, duration_ms: 48400, tools: TOOLS, agents: AGENTS },
  ], sc1: [
    { role: "note", text: "Scheduled run" },
    { role: "assistant", duration_ms: 2340000,
      text: "Three new requests came in. One small bug is fixed; two proposals are ready for review:\n\n- The toolbar icon now follows the system theme\n- Image attachments keep their original filenames\n- A request for another platform needs a decision" },
    { role: "note", text: "3 threads stopped: “Choose a tray icon style” is ready for review · “Add notifications for finished replies” is ready for review · “Read the new requests” finished" },
    { role: "assistant", text: "Two to review: the icon choice and the update workflow are ready for review. The release draft still needs a decision.", duration_ms: 9100 },
    { role: "user", text: "nice. leave the release draft for me to review" },
    { role: "assistant", text: "Got it, I’ll leave the release draft alone. The icon choice and update workflow are still waiting for you.", duration_ms: 4200 },
  ] };
  const VIDEO_CHAT = { ...HISTORY, c1: [
    { role: "user", text: "why does it jump here?\n\n[Attached video: C:\\Users\\me\\.local\\share\\vision\\uploads\\20261024-101500-a1b2c3.mp4]\n[Video length 0:02; 1 frames in time order, open them to watch it]\n[Frame 0:00: C:\\Users\\me\\.local\\share\\vision\\uploads\\20261024-101500-a1b2c3-frames\\001.jpg]\n[Attached file: C:\\Users\\me\\.local\\share\\vision\\uploads\\20261024-101500-d4e5f6-sales.csv]" },
    { role: "assistant", text: "The list redraws while the row is still sliding, so it lands twice.", duration_ms: 8200 },
  ] };
  const base = { chats: CHATS, projects: PROJECTS, history: HISTORY };

  const thread = (id, title, state, ago, more = {}) => ({
    id, title, state, queued: false, objective: `Objective for ${title.toLowerCase()}.`, model: "Opus 5.5", effort: "high",
    folder: "~/code/vision", branch: `vision/${id}`, updated: now - ago, activity: "", tools: 0, last_result: null, question: null, error: null, ...more,
  });
  const THREADS = {
    p1: [
      thread("t-ask", "Choose a tray icon style", "ready_for_review", 400, { branch: null, last_result: { status: "completed", summary: "Went with a monochrome tray icon, so it follows the panel's colours.", changes: ["assets/tray.svg"] } }),
      thread("t-review", "Add notifications for finished replies", "ready_for_review", 1800, { tools: 23, last_result: { status: "completed",
        summary: "Notifications now fire when a reply finishes or Vision asks a question while the window isn't focused.",
        changes: ["desktop/src/main.ts: notify on done and question", "desktop/src-tauri/Cargo.toml: notification plugin"], findings: [], decisions: ["Only notify when the window isn't focused"] } }),
      thread("t-work", "Write the Agents board tests", "working", 60, { tools: 9, activity: "Running npm run shots…", worked_s: 180, began_at: now - 72, tokens_in: 1243000, tokens_out: 18400 }),
    ],
    p2: [
      thread("t-work2", "Clean old Docker images on the NAS", "working", 200, { folder: "~", branch: null, tools: 4, activity: "Listing images older than 90 days" }),
      thread("t-idle", "Check the backup schedule", "idle", 7200, { folder: "~", branch: null, last_result: { status: "completed", summary: "Backups run nightly at 03:00; the last one finished in 41 min." } }),
    ],
  };
  // The same finished work with a pull request open, as a scout leaves it.
  const PULL = { ...THREADS.p1[1], last_result: { ...THREADS.p1[1].last_result, findings: ["Draft PR https://github.com/vision-sAi/vision/pull/176 targets master."] } };
  const FACTS = ["- 2026-10-22: The user prefers to review changes before they land (from you)",
    "- 2026-10-23: The user prefers concise commit subjects (from you)"];
  const AGENT_HTTP = {
    "GET projects/p1/threads": THREADS.p1,
    "GET projects/p2/threads": THREADS.p2,
    "GET scheduled": [
      { id: "s1", title: "Morning brief", prompt: "Summarise my calendar and the weather", kind: "task", repeat: "weekdays", time: "08:30", enabled: true, next_run: now + 13 * 3600 },
      { id: "s2", title: "Call the dentist", prompt: "Call the dentist", kind: "reminder", repeat: "once", time: "18:00", enabled: true, next_run: now + 3600 },
      { id: "s3", title: "Check the build", prompt: "Check the nightly build", kind: "task", repeat: "daily", time: "07:00", enabled: false, next_run: null },
    ],
    "GET projects/p1/threads/t-review/history": { messages: [
      { role: "user", text: "Add desktop notifications: when a reply finishes or Vision asks a question and the window isn't focused." },
      { role: "assistant", text: "Done. I used the Tauri notification plugin and only fire when the window is unfocused." },
    ] },
    "GET projects/p1/threads/t-review/diff": (q) => q?.path ? { patch: "@@ -10,3 +10,6 @@\n import { listen }\n+import { sendNotification } from \"@tauri-apps/plugin-notification\";\n+\n-// old\n const x = 1;" }
      : { base: "master", commits: 2, files: [{ path: "desktop/src/main.ts", added: 48, removed: 3 }, { path: "desktop/src-tauri/Cargo.toml", added: 1, removed: 0 }], more: 0 },
  };
  // Settings › Permissions: the computer's rule lists, changed as the server would (a rule in two lists is refused).
  const PERMISSIONS_HTTP = () => {
    const ACTS = [["land", "Merge finished work into the main branch", "asks", "does"], ["publish", "Push or open a pull request", "does", "does"],
      ["send", "Send anything outside the computer (email, messages, comments)", "asks", "asks"],
      ["destructive", "Delete files outside its folder, or install software", "asks", "asks"]];
    const state = {
      allow: ["Write(docs/**)"], ask: ["Bash(git push:*)", "Edit(.env)"], deny: ["Bash(sudo:*)", "Bash(rm -rf ~:*)", "Bash(claude:*)", "WebFetch(domain:example.com)"],
      builtin: ["Bash(sudo:*)", "Bash(rm -rf ~:*)", "Bash(claude:*)"], scoutRules: {},
      claude: { path: "~/.claude/settings.json", allow: ["Bash(npm test:*)"], ask: [], deny: ["Read(.env.production)"] },
    };
    const view = () => ({ allow: state.allow, ask: state.ask, deny: state.deny, builtin: state.builtin, claude: state.claude,
      scouts: ACTS.map(([action, label, checkins, autonomous]) => ({ action, label, rule: state.scoutRules[action] ?? "", leash: { checkins, autonomous } })) });
    return {
      "GET permissions": view,
      "POST permissions": (_q, body) => {
        const next = { allow: body.allow ?? state.allow, ask: body.ask ?? state.ask, deny: body.deny ?? state.deny };
        const all = [...next.allow, ...next.ask, ...next.deny];
        const bad = all.find((r) => !/^[A-Za-z0-9_*?]+(\(.*\))?$/.test(r));
        if (bad) throw `\`${bad}\` isn't a rule: write a tool, or a tool and what it's used on, e.g. Bash(git push:*)`;
        Object.assign(state, next);
        for (const [a, v] of Object.entries(body.scouts ?? {})) { if (v === "default") delete state.scoutRules[a]; else state.scoutRules[a] = v; }
        return view();
      },
    };
  };
  let facts = [...FACTS];
  const SCOUT_HTTP = {
    ...AGENT_HTTP,
    "GET projects/p3/threads": [], "GET projects/p4/threads": [],
    "GET projects/p1/memory": () => ({ facts }),
    "POST projects/p1/memory": (q, b) => { facts = [...facts, `- 2026-10-24: ${b.fact} (from you)`]; return { added: [], facts }; },
    "DELETE projects/p1/memory/1": () => { facts = facts.slice(1); return { forgot: "", facts }; },
    "POST projects/p1/threads/t-review/land": { ...THREADS.p1[1], state: "resolved", landed: now },
    "POST projects/p1/threads/t-work/stop": THREADS.p1[2],
    "POST projects/p1/checkin": { chat: "sc1" },
    "POST projects/p1/checkins": (q, b) => ({ ...PROJECTS[0], checkin: { ...PROJECTS[0].checkin, schedule: { id: "k1", enabled: true, next_run: now + 7200, ...b } } }),
    "POST projects/p9/checkins": (q, b) => ({ checkin: { schedule: { id: "k9", enabled: true, ...b }, last: null, running: null } }),
    "POST projects": (q, b) => ({ id: b.id ?? "p9", title: b.goal, goal: b.goal, status: "active", folder: "~/code/vision", threads: {}, chat: "",
      scout: { name: b.scout?.name ?? "Pip", hue: b.scout?.hue ?? 205, trait: b.scout?.trait ?? "antenna" }, mood: "asleep", leash: "checkins" }),
  };
  SCOUT_HTTP["POST scouts/draft"] = (q, b) => /^Every weekday at 7, /.test(b.text)
    ? { goal: "Give me the three tech stories worth reading", reports: { repeat: "weekdays", time: "07:00" }, words: "Runs weekdays at 7 AM and does this each time", scout: { name: "Fern", hue: 175, trait: "curl" } }
    : /every 6 hours/.test(b.text)
    ? { goal: "Triage new issues", reports: { repeat: "every", every_minutes: 360, from: "09:00", until: "23:00" }, words: "Runs every 6 hours from 9 AM to 11 PM (up to 3 times a day) and does this each time", scout: { name: "Pip", hue: 340, trait: "ears" } }
    : /every morning/i.test(b.text)
    ? { goal: b.text.replace(/,? check every morning/, ""), reports: { repeat: "daily", time: "08:00" }, words: "Runs every morning at 8 AM and does this each time", scout: { name: "Pip", hue: 340, trait: "ears" } }
    : { goal: b.text, reports: { repeat: "off" }, words: "Runs when you start it", scout: { name: "Pip", hue: 340, trait: "ears" } };
  SCOUT_HTTP["POST scouts"] = (q, b) => ({ ...SCOUT_HTTP["POST projects"](q, { goal: SCOUT_HTTP["POST scouts/draft"](q, b).goal, scout: { name: "Pip", hue: 340, trait: "ears" } }),
    checkin: { schedule: { id: "k9", repeat: "daily", time: "08:00", enabled: true, next_run: now + 3600 }, last: null, running: null } });
  let needsDone = new Set();
  const NEEDS = [
    { project: "p1", name: "Atlas", hue: 205, trait: "antenna", kind: "review", id: "t-ask", title: "Choose a tray icon style", text: "Went with a monochrome tray icon, so it follows the panel's colours.", can_apply: false, at: now - 400 },
    { project: "p2", name: "Juniper", hue: 32, trait: "sprout", kind: "review", id: "t-disk", title: "Clear old Docker images", text: "Freed 41 GB. Images tagged latest are still there.", can_apply: true, at: now - 1500 },
    { project: "p1", name: "Atlas", hue: 205, trait: "antenna", kind: "review", id: "t-review", title: "Add notifications for finished replies", text: "Notifications fire for finished replies and questions when the window isn't focused. Tests pass.", can_apply: true, at: now - 2400 },
  ];
  SCOUT_HTTP["GET needs"] = () => NEEDS.filter((n) => !needsDone.has(n.id));
  SCOUT_HTTP["POST projects/p2/threads/t-disk/land"] = () => { needsDone.add("t-disk"); return { id: "t-disk", project: "p2", title: "Clear old Docker images", state: "resolved" }; };
  for (const pid of ["p2", "p3", "p4"]) { SCOUT_HTTP[`GET projects/${pid}/memory`] = { facts: [] }; }
  const openAtlas = { wait: 300, run: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Atlas")).click() };
  const sentOf = (type) => window.__sent.filter((f) => f.type === type);
  // A scout that wakes on events (vision/events.py): its triggers in every state, and the cards they leave in its chat.
  const WATCHED = { chats: [...CHATS, chat("sc3", "Shop and server", 200, { project: "p3" })],
    projects: [PROJECTS[0], { ...PROJECTS[2], title: "Shop and server", goal: "Keep the shop running.", brief: "Keep the shop running.", chat: "sc3", checkin: { schedule: null, last: null, running: null },
      triggers: 5, watching: 4, events: { today: 3, limit: 10, waiting: 2, running: false, needs: 0 } }] };
  const trigger = (id, on, title, state, line, more = {}) => ({ id, project: "p3", on, title, state, line, enabled: true, ask: "", gather: [], work: false,
    last_check: now - 60, last_event: 0, last_error: "", held: 0, dropped: 0, blips: 0, created: now - 9 * D, ...more });
  const TRIGGERS = () => [
    trigger("9f3a12bc", "check", "Checkout is up", "down", "down", { cmd: "curl -fsS https://shop.example/health", every: 60, when: "state", pattern: "", confirm: 2, last_event: now - 500, held: 2,
      ask: "Work out why and what I should do", gather: ["docker logs --tail 200 shop", "df -h /"] }),
    trigger("1c22d9e0", "github", "CI on main", "up", "watching", { repo: "vision-sAi/vision", events: "ci", label: "", from: "", branch: "", every: 120, last_event: now - 2 * D }),
    trigger("77aa01fe", "webhook", "Uptime alerts", "waiting", "called", { path: "/hooks/77aa01fe", only: ["heartbeat.status=0"], key: "monitor.name", secret_in_url: false, last_check: 0, last_event: now - 7200 }),
    trigger("5be0c3d1", "check", "Disk space", "paused", "paused", { url: "", cmd: "df -h /", every: 420, when: "match", pattern: "9[0-9]%", enabled: false, dropped: 4 }),
    trigger("e02b7a66", "check", "Status page", "error", "<img src=x onerror=alert(1)> **could not** resolve https://evil.example", { url: "https://status.example", every: 300, when: "change", pattern: "" }),
  ];
  const watchedHttp = (more = {}) => { let list = TRIGGERS(); return { ...SCOUT_HTTP,
    "GET projects/p3/triggers": () => list,
    "POST projects/p3/triggers": (q, b) => { if (b.title === "Bad") throw "which repository? Give it as owner/name (this scout's folder has no GitHub remote)";
      const made = trigger("ab12cd34", b.on, b.title, "waiting", b.on === "webhook" ? "not called yet" : "not checked yet", { ...b, last_check: 0, ...(b.on === "webhook" ? { path: "/hooks/ab12cd34" } : {}) });
      list = [...list, made]; return { ...made, ...(b.on === "webhook" ? { secret: SECRET } : {}) }; },
    "POST projects/p3/triggers/9f3a12bc": (q, b) => { list = list.map((t) => (t.id === "9f3a12bc" ? { ...t, ...b, ...(b.enabled === false ? { state: "paused", line: "paused" } : {}) } : t)); return list[0]; },
    "DELETE projects/p3/triggers/5be0c3d1": () => { list = list.filter((t) => t.id !== "5be0c3d1"); return { ok: true }; },
    "POST projects/p3/triggers/1c22d9e0/test": () => { throw "today's looks are used up"; },
    "POST projects/p3/triggers/9f3a12bc/test": { id: "ev-test", state: "looking", test: true },
    "POST projects/p3/triggers/77aa01fe/secret": { path: "/hooks/77aa01fe", secret: SECRET, secret_in_url: false }, ...more }; };
  const SECRET = "Zk3vX0b9QmT2sYh7Lr1cPd8wNf5uGa4jEo6iBtKqRx";
  const openWatched = { wait: 300, run: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Wren")).click() };
  const openWakes = [openWatched, { wait: 200, run: () => document.querySelector('.scout-head .icon-btn[title="More"]').click() },
    { wait: 80, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "Edit scout").click() },
    { wait: 150, run: () => document.querySelector(".triggers")?.scrollIntoView({ block: "center" }) }];
  const pressed = (label, within = "#settings-card") => ({ wait: 120, run: () => [...document.querySelectorAll(within + " button")].find((b) => b.textContent === label).click() });
  const fill = (name, value) => ({ run: () => { const i = document.querySelector(`#settings-card [name=${name}]`); i.value = value; i.dispatchEvent(new Event("input", { bubbles: true })); i.dispatchEvent(new Event("change", { bubbles: true })); } });
  const labels = () => [...document.querySelectorAll("#settings-card .scout-field")].filter((f) => f.offsetParent).map((f) => f.querySelector("label").textContent).join("|");
  const posted = (path) => window.__http.filter((r) => r.method === "POST" && r.path === path).at(-1)?.body;
  const triggerRow = (title) => [...document.querySelectorAll(".trigger-row")].find((r) => r.querySelector(".trigger-title").textContent === title);
  const card = (id, state, more = {}) => ({ id, trigger: "9f3a12bc", title: "Checkout is up", on: "check", at: now - 600, ended: now - 560, count: 1, kind: "card", headline: "Checkout is down",
    found: ["It stopped answering at 13:58", "The log you gave me to read ends in \"no space left on device\""], needs_user: "free some space on the disk, or tell me to",
    suggest: "clear the old build images, which hold 41 GB", alarm: true, looked: true, state, ...more });
  const noted = (c, text = `${c.title}: ${c.headline ?? ""}`) => ({ role: "note", text, event: c });
  const cardOf = (id) => document.querySelector(`.event-card[data-event="${id}"]`);
  const buttonsOf = (id) => [...cardOf(id).querySelectorAll(".event-actions button")].map((b) => b.textContent).join("|");
  const NASTY = '**bold** [click](https://evil.example/a) ![x](https://evil.example/p.png) <img src="https://evil.example/q.png" onerror="window.__pwned=1"> <a href="https://evil.example">here</a> https://evil.example/plain `code` <script>window.__pwned=1</script>';
  // A computer whose /models names each tab's login (vision/accounts.py): Claude with three to pick from.
  const LOGIN_MODELS = { "GET models": (query) => ({
      tabs: [
        { tab: "Claude", provider: "claude", models: [{ id: "opus", label: "Opus 5.5", description: "Most capable" }, { id: "sonnet", label: "Sonnet 5.5", description: "Fast and capable" }],
          account: { id: "main", provider: "claude", kind: "login", label: "dom@example.com", plan: "Max" }, can_add: { login: true, key: true },
          accounts: [{ id: "main", kind: "login", label: "dom@example.com", plan: "Max", default: true }, { id: "w1", kind: "login", label: "dom@work.example", plan: "Pro", default: false },
                     { id: "k1", kind: "key", label: "API key ····4f2a", plan: "Pay per use", default: false }] },
        { tab: "Codex", provider: "codex", models: [{ id: "gpt-5.5", label: "GPT-5.5", description: "" }], account: null },
        { tab: "OpenRouter", provider: "openrouter", models: [{ id: "openrouter/x", label: "x", description: "" }],
          account: { id: "main", provider: "openrouter", kind: "key", label: "API key ····9c1d", plan: "Pay per use" } }],
      efforts: ["low", "medium", "high", "max"].map((e) => ({ id: e, label: e[0].toUpperCase() + e.slice(1), description: "" })),
      current: query?.model || "opus", effort: "high" }) };
  const PROVIDERS = () => [
    { name: "claude", label: "Claude", product: "Claude Code", note: "via Claude Code · Claude Subscription", enabled: true, installed: true, signed_in: true, detail: "logged in", install_cmd: "curl …", install_url: "", login_cmd: ["claude", "auth", "login"] },
    { name: "codex", label: "Codex", product: "Codex", note: "via Codex CLI · ChatGPT Subscription", enabled: true, installed: true, signed_in: false, detail: "", install_cmd: "npm i -g @openai/codex", install_url: "", login_cmd: ["codex", "login"] },
    { name: "grok", label: "Grok", product: "Grok", note: "via Grok CLI · Grok Subscription", enabled: true, installed: false, signed_in: false, detail: "", install_cmd: "", install_url: "https://x.ai/cli", login_cmd: ["grok", "login"] },
  ];

  // GET /usage as vision/usage.py's usage_data shapes each provider.
  const win = (label, pct, inSecs) => ({ label, used_percent: pct, resets_at: now + inSecs, resets: null });
  const CLAUDE_USAGE = { provider: "claude", label: "Claude", plan: "Max", source: "live", at: null, error: null, notes: [],
    windows: [win("Current session", 34, 2.5 * 3600 + 30), win("Current week", 78, 3 * D + 4 * 3600), win("Fable", 93, 3 * D + 4 * 3600)],
      banked: { count: 2, expires_at: now + 20 * D, label: null, items: [{ id: "g1", kind: "Full Reset", expires_at: now + 2 * D }, { id: "g2", kind: "Session Reset", expires_at: now + 20 * D }] } };
  const USAGE_HTTP = {
    "GET providers": { providers: [{ name: "claude", tint: "#d97857", has_usage: true }, { name: "codex", tint: "#0f997a", has_usage: true },
      { name: "grok", tint: "#5c6680", has_usage: true }, { name: "local", tint: "#6161ed", has_usage: false }] },
    "GET usage": (q) => ({ at: now, providers: [
      { provider: "grok", label: "Grok", plan: null, windows: [], banked: null, notes: [], source: null, at: null,
        error: "Grok usage unavailable: needs a live grok.com login (run `grok login`)." },
      CLAUDE_USAGE,
      { provider: "codex", label: "Codex", plan: "Pro", source: "snapshot", at: now - 1500, error: null, banked: null,
        windows: [win("Current session", 8, 4 * 3600), win("Current week", 41, 5 * D)], notes: ["from the last reply's rate-limit snapshot"] },
    ].filter((p) => q.provider === "all" || p.provider === q.provider) }),
    "POST usage/reset": (q, b) => ({ ok: true, outcome: "reset", message: "Session cleared: your Claude session and weekly limits are back to zero.",
      provider: { ...CLAUDE_USAGE, windows: [win("Current session", 0, 5 * 3600), win("Current week", 0, 7 * D), win("Fable", 93, 3 * D)],
        banked: { count: 1, expires_at: now + 20 * D, items: [{ id: "g2", kind: "Session Reset", expires_at: now + 20 * D }] } } }),
  };
  // GET /scheduled as vision/scheduled.py keeps tasks; the scene's steps change it and send a `scheduled` frame.
  const SCHED_HTTP = () => {
    const list = window.__sched = [
      { id: "s1", title: "Morning brief", prompt: "Summarise my calendar and the weather", kind: "task", chat: "c1", repeat: "weekdays", time: "08:30", enabled: true, next_run: now + 13 * 3600 },
      { id: "s2", title: "Call the dentist", prompt: "Call the dentist", kind: "reminder", chat: "", repeat: "once", date: "2026-11-02", time: "18:00", enabled: true, next_run: new Date(2026, 10, 2, 18).getTime() / 1000 },
      { id: "s3", title: "Check the build", prompt: "Check the nightly build", kind: "task", chat: "", repeat: "daily", time: "07:00", enabled: false, next_run: null },
      { id: "s4", title: "Stretch", prompt: "Stretch", kind: "reminder", chat: "", repeat: "every", every_minutes: 120, time: "", enabled: true, next_run: now + 1800 },
      { id: "k1", title: "Vision desktop app", prompt: "", kind: "checkin", project: "p1", repeat: "daily", time: "08:00", enabled: true, next_run: now + 13 * 3600 },
    ];
    return {
      "GET scheduled": () => list.map((t) => ({ ...t })),
      "GET projects/p1/threads": [], "GET projects/p2/threads": [], "GET projects/p3/threads": [], "GET projects/p4/threads": [],
      "POST scheduled": (q, b) => {
        const old = list.find((t) => t.id === b.id);
        const task = { title: b.prompt, chat: "", ...old, ...b, id: b.id ?? `n${list.length}`, next_run: b.enabled === false ? null : now + 2 * D };
        if (old) list[list.indexOf(old)] = task; else list.push(task);
        return task;
      },
      "DELETE scheduled/s9": () => { list.splice(list.findIndex((t) => t.id === "s9"), 1); return { ok: true }; },
      "POST scheduled/s2/run": {},
    };
  };
  // Vision's own memory (vision/memory.py) behind GET/POST /memory…: the core under "", topics by name.
  // One copy for the memory scenes: only one scene runs per page. (Pairs, not keys: shots.mjs takes a
  // four-space `name: {` line for a scene.)
  const MEMORY = Object.fromEntries([
    ["", { about: "", facts: ["- 2026-03-14: The user's name is Ishaan; they live in Austin",
      "- 2026-05-02: Prefers short replies and plain sentences, no exclamation marks",
      "- 2026-09-30: Runs Fedora on spike, a desktop with an RTX 3070", "- 2025-11-08: Doesn't drink coffee after 2 pm"] }],
    ["homelab", { about: "Homelab: the servers at home and what runs where", facts: ["- 2026-06-01: tank runs Ollama and Frigate",
      "- 2026-07-12: Backups go to the NAS nightly at 03:00", "- 2026-08-20: laputa is the Proxmox host"] }],
    ["iphone-app", { about: "The iPhone app, Vision Remote", facts: ["- 2026-10-01: Videos in chats never autoplay"] }],
    ["travel", { about: "Travel: trips taken and planned", facts: [] }],
  ]);
  const memEntry = (line, topic) => {
    const m = line.match(/^- (\d{4}-\d{2}-\d{2}): (.*)$/);
    return { line, date: m?.[1] ?? "", text: m?.[2] ?? line.slice(2), ...(topic === undefined ? {} : { topic }) };
  };
  const memFile = (b) => {
    const f = MEMORY[b?.topic ?? ""];
    if (!f || !f.facts.includes(b.line)) throw new Error("no such fact");
    return f;
  };
  const MEMORY_HTTP = {
    "GET memory": (q) => {
      if (q?.q) {
        const words = q.q.toLowerCase().split(/\s+/);
        return { topics: [], facts: Object.entries(MEMORY).flatMap(([name, f]) => f.facts.filter((ln) => words.every((w) => ln.toLowerCase().includes(w))).map((ln) => memEntry(ln, name))) };
      }
      const topic = q?.topic ?? "";
      return { facts: MEMORY[topic].facts.map((ln) => memEntry(ln)), updated: now - 3600, topics: topic ? [] : Object.entries(MEMORY).filter(([n]) => n)
        .map(([name, f]) => ({ name, about: f.about, count: f.facts.length, updated: now - 2 * D })) };
    },
    "POST memory": (q, b) => { const line = `- 2026-11-01: ${b.fact}`; MEMORY[b.topic ?? ""].facts.push(line); return memEntry(line); },
    "POST memory/edit": (q, b) => { const f = memFile(b); const i = f.facts.indexOf(b.line); f.facts[i] = `- ${memEntry(b.line).date}: ${b.text}`; return memEntry(f.facts[i]); },
    "POST memory/forget": (q, b) => { const f = memFile(b); f.facts.splice(f.facts.indexOf(b.line), 1); return { ok: true }; },
  };
  const memoryPage = [
    { wait: 300, click: "[data-action=settings]" },
    { wait: 100, click: ".set-nav-item[data-page=memory]" },
  ];
  const memText = () => [...document.querySelectorAll(".mem-fact .mem-text")].map((t) => t.textContent);
  const memEditor = () => document.querySelector(".mem-edit");

  const CREW = (id, more = {}) => ({ id, title: id, state: "working", queued: false, model: "Opus 5.5", effort: "", task: "Raise the upload limit to 8 MB and check nothing else reads it.", activity: "", steps: [], tools: 3,
    tokens_in: 0, tokens_out: 0, created: Date.now() / 1000 - 300, began_at: Date.now() / 1000 - 90, worked_s: 0, updated: Date.now() / 1000, retry_at: 0, branch: `vision/agents/${id}`, merged: false, merging: false,
    summary: "", changes: [], checks: [], findings: [], error: "", note: "", ...more });
  const DONE = (more = {}) => CREW("a1", { title: "Fix the upload limit", state: "review", began_at: 0, worked_s: 252, tools: 21, summary: "The upload limit is one setting now and takes 8 MB.",
    changes: ["vision/server.py: LIMIT is 8"], checks: ["test_server: 91 passed"], ...more });
  const workRows = () => [...document.querySelectorAll(".work-running .work-item")];
  const pillText = () => document.querySelector(".work-pill-text")?.textContent;
  const sentText = () => window.__sent.map((x) => JSON.stringify(x));
  /** `n` agents at work, each on its `step`th step; with the full hundred, 17 more finished and 3 failed. */
  const crowd = (step = 1, n = 100, flow) => {
    const files = ["server.py", "usage.py", "render.ts", "main.ts", "accounts.ts", "voice.ts", "scouts.ts", "relay.ts", "styles.css", "memory.py"];
    const verbs = ["Audit", "Check types in", "Find dead code in", "Review errors in", "Check tests for", "Trace callers in", "Check docs for", "Look for races in", "Profile", "Check inputs in"];
    const send = (f) => window.__frame({ type: "agent", chat: "c1", at: 0, kind: "Explore", model: "Haiku 5.5", ...f });
    for (let i = 0; i < n; i++) send({ id: flow ? `${flow.id}#${i}` : `w${i}`, flow, label: `${verbs[Math.floor(i / 10)]} ${files[i % 10]}`, started: now - 252 + i * 2, tools: step, can_stop: true,
      steps: Array.from({ length: step }, (_, k) => ({ tool: "Read", detail: `${files[i % 10]} part ${k + 1}` })) });
    if (n < 100) return;
    for (let i = 0; i < 17; i++) send({ id: `d${i}`, label: `Read ${files[i % 10]}`, done: true, duration_ms: 31000 + i * 900, summary: "Nothing to change." });
    ["Timed out waiting for the server", "SDK licence not accepted", "Hit the usage limit"].forEach((summary, i) =>
      send({ id: `f${i}`, label: ["Run the relay tests", "Build the Android app", "Check the iPhone strings"][i], done: true, failed: true, duration_ms: 22000, summary }));
  };

  window.SCENES = {
    // The reply is done and only a dev server keeps its turn open: the composer is free, the job is in the card.
    backgroundjob: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Start the dev server" } },
      { frame: { type: "delta", chat: "c1", text: "It's up on port 5173. I'll say if it falls over." } },
      { frame: { type: "jobs", chat: "c1", jobs: [{ id: "b1", label: "Start the dev server", command: "npm run dev", started: now - 252, can_stop: true }] } },
      { wait: 300, check: "while the reply is written, Stop and the queue stay", fn: () => !document.querySelector("#stop").hidden && document.querySelector("#input").placeholder === "Queue a message" && workRows().length === 1 },
      { frame: { type: "background", chat: "c1", label: "1 background job still running…", elapsed_ms: 4200 } },
      { wait: 300, check: "once only the job is left, the composer is as at rest", fn: () => document.querySelector("#stop").hidden && document.querySelector("#input").placeholder === "Message Vision" && !document.querySelector("#composer").classList.contains("busy") },
      { check: "the reply reads as finished, with its time and no status line", fn: () => { const m = [...document.querySelectorAll(".msg.assistant")].pop(); return !m.classList.contains("streaming") && !m.querySelector(".status") && !!m.querySelector(".took"); } },
      { check: "the job is one row in the card with its time and a stop, and nothing sits over the composer", fn: () => { const r = workRows()[0]; return r.querySelector(".work-name").textContent === "Start the dev server" && /^4m/.test(r.querySelector(".work-time").textContent) && !!r.querySelector(".work-stop") && pillText() === "1 working" && !document.querySelector("#dock details"); } },
    ] },
    backgroundjobs: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Start both" } },
      { frame: { type: "delta", chat: "c1", text: "Both are running, and an agent is reading the logs." } },
      { frame: { type: "agent", chat: "c1", id: "a1", kind: "Explore", label: "Read the logs", can_stop: true, at: 10 } },
      { frame: { type: "jobs", chat: "c1", jobs: [{ id: "b1", label: "Start the dev server", command: "npm run dev", started: now - 252, can_stop: true }, { id: "b2", label: "Watch the build log", command: "tail -f build.log", started: now - 40, can_stop: true }] } },
      { frame: { type: "background", chat: "c1", label: "1 agent still working…", elapsed_ms: 4200 } },
      { wait: 300, check: "commands and agents share the card", fn: () => pillText() === "3 working" && workRows().length === 3 },
      { key: ["#input", "Escape"] },
      { wait: 100, check: "Esc leaves background work alone", fn: () => !sentText().some((s) => s.includes("cancel")) },
      { run: () => workRows().find((r) => r.textContent.includes("Watch the build log")).querySelector(".work-stop").click() },
      { wait: 100, check: "a row's stop stops that one only", fn: () => sentText().some((s) => s.includes("stop_job") && s.includes("b2")) && !sentText().some((s) => s.includes("cancel")) && workRows().find((r) => r.textContent.includes("Watch the build log")).querySelector(".work-stop").disabled },
      { frame: { type: "background", chat: "c1", label: "", elapsed_ms: 4200 } },
      { wait: 200, check: "the model at work again brings Stop back", fn: () => !document.querySelector("#stop").hidden && [...document.querySelectorAll(".msg.assistant")].pop().classList.contains("streaming") },
      { frame: { type: "jobs", chat: "c1", jobs: [] } },
      { frame: { type: "done", chat: "c1", text: "All done.", error: "", busy: false, duration_ms: 900 } },
      { wait: 200, check: "only the agent is left, cut off with the turn", fn: () => pillText() === "1 stopped" && !workRows().length },
    ] },
    // A few agents: a row each with its latest step, the ended ones folded under their count.
    working: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Audit the upload code: callers, tests and docs. Use subagents." } },
      { frame: { type: "delta", chat: "c1", text: "Splitting this up so it goes faster." } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", kind: "general-purpose", label: "Check the upload tests", model: "Sonnet 5.6", tools: 2, can_stop: true, started: now - 72, prompt: "Run the upload tests and explain any that fail.", steps: [{ tool: "Read", detail: "tests/test_upload.py" }, { tool: "Bash", detail: "pytest -q tests/test_upload.py" }] } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a2", kind: "Explore", label: "Compare the docs with the code", model: "Haiku 5.5", tools: 1, can_stop: true, started: now - 48, steps: [{ tool: "Read", detail: "README.md" }] } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a3", kind: "Explore", label: "Find every caller of drop_uploads", done: true, started: now - 60, duration_ms: 31000, summary: "Two callers: the unqueue handler and the hourly sweep." } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a4", kind: "Explore", label: "Read the CI logs", done: true, failed: true, started: now - 60, duration_ms: 9000, summary: "Hit the usage limit" } },
      { wait: 300, check: "the pill counts what's working and what failed", fn: () => pillText() === "2 working" && document.querySelector(".work-pill-failed").textContent === "1 failed" },
      { check: "the card is clear of the conversation", fn: () => document.querySelector("#working").getBoundingClientRect().left > document.querySelector("#composer").getBoundingClientRect().right },
      { check: "each agent is a line, with its time from the server's start and its own stop", fn: () => workRows().length === 2 && !document.querySelector(".work-running .work-now") && document.querySelectorAll(".work-running .work-stop").length === 2 && /^1m 1/.test(workRows()[0].querySelector(".work-time").textContent) },
      { check: "the running reply has no agents in it, and still says it's at work", fn: () => { const m = [...document.querySelectorAll(".msg.assistant")].pop(); return !m.querySelector(".cards") && !!m.querySelector(".status"); } },
      { run: () => { window.__spinner = workRows()[0].querySelector(".state"); workRows()[0].querySelector(".work-open").click(); } },
      { wait: 100, check: "a click opens its prompt and steps", fn: () => workRows()[0].querySelector(".card-prompt").textContent.startsWith("Run the upload") && workRows()[0].querySelectorAll(".step").length === 2 },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", kind: "general-purpose", label: "Check the upload tests", model: "Sonnet 5.6", tools: 3, can_stop: true, started: now - 72, prompt: "Run the upload tests and explain any that fail.", steps: [{ tool: "Read", detail: "tests/test_upload.py" }, { tool: "Bash", detail: "pytest -q tests/test_upload.py" }, { tool: "Grep", detail: "st_mtime" }] } },
      { wait: 100, check: "a new step shows in the open row, with the same spinner", fn: () => workRows()[0].querySelectorAll(".step").length === 3 && workRows()[0].querySelector(".state") === window.__spinner },
      { run: () => document.querySelector(".work-fold.failed .work-open").click() },
      { wait: 100, check: "the failed row opens onto the reason", fn: () => document.querySelector(".work-fold.failed .work-item .work-now").textContent === "Hit the usage limit" },
      { run: () => document.querySelector("#working").dispatchEvent(new MouseEvent("mouseenter")) },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", kind: "general-purpose", label: "Check the upload tests", done: true, started: now - 72, duration_ms: 75000, summary: "All pass." } },
      { wait: 100, check: "one that ends under the pointer keeps its place", fn: () => workRows().length === 2 && workRows()[0].classList.contains("finished") && pillText() === "1 working" },
      { run: () => document.querySelector("#working").dispatchEvent(new MouseEvent("mouseleave")) },
      { wait: 100, check: "and folds away once it leaves", fn: () => workRows().length === 1 && document.querySelector(".work-fold.finished .work-name").textContent === "2 finished" },
      { click: "#working-pill" },
      { wait: 100, check: "the pill closes the card", fn: () => document.querySelector("#working").hidden && !document.querySelector("#working-pill").hidden },
      { click: "#working-pill" },
      { frame: { type: "steered", chat: "c1", text: "and the README?" } },
      { wait: 200, check: "a message sent into the reply leaves them in the card", fn: () => workRows().length === 1 && !document.querySelector(".msg .cards") },
      { check: "the card is back", fn: () => !document.querySelector("#working").hidden },
    ] },
    workingdone: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Check it" } },
      { frame: { type: "delta", chat: "c1", text: "On it." } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", label: "Check one", done: true, duration_ms: 4000, summary: "Fine." } },
      { wait: 200, check: "with all of them in, the pill says so", fn: () => pillText() === "1 done" },
      { frame: { type: "done", chat: "c1", text: "On it.", error: "", busy: true, duration_ms: 900 } },
      { frame: { type: "chat", ...CHATS.find((c) => c.chat === "c1"), busy: false } },
      { frame: { type: "delta", chat: "c1", text: "" } },
      { wait: 300, check: "once the turn ends, the card keeps them", fn: () => !document.querySelector("#working").hidden && pillText() === "1 done" },
      { frame: { type: "start", chat: "c1", text: "Next" } },
      { wait: 300, check: "until the next turn starts", fn: () => document.querySelector("#working").hidden && document.querySelector("#working-pill").hidden },
    ] },
    // A hundred at once: a total, a line each in a list that scrolls, and nothing over the window's edge.
    workingcrowd: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Audit the whole repo, a hundred agents at a time." } },
      { frame: { type: "delta", chat: "c1", text: "They're all out. I'll pull it together as they come back." } },
      { run: () => crowd() },
      { wait: 300, check: "every one has a row, and the card stays inside the window", fn: () => workRows().length === 100 && document.querySelector("#working").getBoundingClientRect().height <= 520 && pillText() === "100 working" },
      { check: "the total and the folds count the rest", fn: () => document.querySelector(".work-tally").textContent === "100" && [...document.querySelectorAll(".work-fold:not([hidden]) .work-fold-line .work-name")].map((e) => e.textContent).join() === "3 failed,17 finished" },
      { run: () => { window.__rows = workRows(); const t = performance.now(); crowd(9); window.__took = performance.now() - t; } },
      { wait: 200, check: "a step from each redraws no row's element", fn: () => workRows().every((r, i) => r === window.__rows[i]) },
      { run: () => workRows()[3].querySelector(".work-stop").click() },
      { wait: 100, check: "a stop stops that one alone", fn: () => sentText().filter((x) => x.includes("stop_agent")).length === 1 && sentText().some((x) => x.includes('"w3"')) },
      { click: ".work-section" },
      { wait: 100, check: "the section closes to a count", fn: () => workRows().length === 0 && document.querySelector(".work-tally").textContent === "100 working" },
      { click: ".work-section" },
      { wait: 100, check: "and opens again", fn: () => workRows().length === 100 },
    ] },
    // A workflow's agents can't be stopped one by one: the workflow's own line stops them all.
    workflow: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "any way to go faster while being thorough" } },
      { frame: { type: "delta", chat: "c1", text: "Yes: the desktop now takes 8 jobs at once instead of 6." } },
      { run: () => crowd(1, 29, { id: "wf1", name: "audit-uploads", run: "wf_1", can_stop: true }) },
      { frame: { type: "background", chat: "c1", label: "29 agents still working…", elapsed_ms: 122000 } },
      { wait: 300, check: "each of its agents has a stop, and so has the workflow", fn: () => workRows().length === 29 && document.querySelectorAll(".work-stop").length === 30 && document.querySelector(".work-flow .work-name").textContent === "audit-uploads" && !document.querySelector("#dock details") },
      { run: () => workRows()[2].querySelector(".work-stop").click() },
      { wait: 100, check: "one agent stops alone, at once", fn: () => sentText().filter((x) => x.includes('"stop_agent"')).length === 1 && sentText().some((x) => x.includes('"wf1#2"')) && workRows()[2].querySelector(".work-time").textContent === "Stopping…" },
      { click: ".work-flow .work-stop" },
      { wait: 100, check: "the workflow's asks first", fn: () => document.querySelector(".work-flow .work-stop").textContent === "Stop 29?" && !sentText().some((x) => x.includes('"wf1"')) },
      { click: ".work-flow .work-stop" },
      { wait: 100, check: "then stops the workflow and not the reply", fn: () => sentText().filter((x) => x.includes('"stop_agent"') && x.includes('"wf1"')).length === 1 && !sentText().some((x) => x.includes('"cancel"')) },
    ] },
    // An older server says nothing of the workflow but the rows' ids, and can only stop it with the turn.
    workflowold: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Audit it" } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "t1#1", kind: "Read", label: "read:map", started: now - 72 } },
      { frame: { type: "background", chat: "c1", label: "1 agent still working…", elapsed_ms: 2000 } },
      { wait: 300, check: "it still reads as a workflow", fn: () => document.querySelector(".work-flow .work-name").textContent === "Workflow" && workRows().length === 1 },
      { click: ".work-flow .work-stop" }, { wait: 50, click: ".work-flow .work-stop" },
      { wait: 100, check: "whose stop ends the turn", fn: () => sentText().filter((x) => x.includes('"cancel"')).length === 1 },
    ] },
    // Agents beside a workflow; another was stopped, and a third was stopped and resumed.
    workflowstopped: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Dress the camp, and keep an eye on the weekly limit." } },
      { frame: { type: "delta", chat: "c1", text: "The camp is going up. I'll say when the judges are through." } },
      { run: () => {
        const send = (f) => window.__frame({ type: "agent", chat: "c1", at: 0, model: "Opus 5.6", ...f });
        const flow = { id: "wfB", name: "dress-the-camp", run: "wf_b", can_stop: true }, cut = { done: true, failed: true, cut_off: true, summary: "Stopped because the workflow was stopped" };
        send({ id: "a1", kind: "general-purpose", label: "Keep the agents' helpers on their own plan", started: now - 5700, can_stop: true });
        send({ id: "a2", kind: "general-purpose", label: "Weekly limit guard", started: now - 3900, can_stop: true });
        ["k-base", "build:b-lodge"].forEach((label, i) => send({ id: `wfA#${i}`, kind: "Build", label, flow: { ...flow, id: "wfA", can_stop: false }, ...cut, replaced: true, duration_ms: 157000 }));
        ["join:camp", "judge:b-yard", "fix:b-infirmary"].forEach((label, i) => send({ id: `wfB#${i}`, kind: "Build", label, flow, can_stop: true, started: now - 6600 + i * 2700 }));
        ["pictures:map", "pictures:gun"].forEach((label, i) => send({ id: `wfC#${i}`, kind: "Pictures", label, flow: { id: "wfC", name: "pictures", run: "wf_c", can_stop: false }, ...cut, duration_ms: 91000 }));
        for (let i = 0; i < 40; i++) send({ id: `d${i}`, label: `Read part ${i}`, done: true, duration_ms: 31000, summary: "Fine." });
      } },
      { wait: 300, check: "agents and workflows each have a section", fn: () => [...document.querySelectorAll(".work-section")].map((e) => e.textContent).join() === "Agents2,Workflows1" && workRows().length === 5 },
      { check: "a stopped agent isn't a failed one, and a resumed one isn't there", fn: () => [...document.querySelectorAll(".work-fold:not([hidden]) .work-fold-line .work-name")].map((e) => e.textContent).join() === "2 stopped,40 finished" && document.querySelector(".work-pill-failed").textContent === "" },
      { check: "nothing is cut off at the card's edge", fn: () => { const c = document.querySelector("#working"); return c.scrollWidth <= c.clientWidth && c.scrollHeight <= c.clientHeight + 1; } },
    ] },
    workflowresume: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Pictures" } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", label: "Weekly limit guard", started: now - 60, can_stop: true } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "wfC#1", label: "pictures:map", flow: { id: "wfC", name: "pictures", run: "wf_c", can_stop: false }, done: true, failed: true, cut_off: true, summary: "Stopped because the workflow was stopped", duration_ms: 91000 } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "wfD#1", label: "judge:gun", flow: { id: "wfD", name: "judges", run: "wf_d", can_stop: true }, done: true, failed: true, cut_off: true, summary: "Stopped", duration_ms: 9000 } },
      { wait: 300, click: ".work-resume" },
      { wait: 100, check: "Resume asks the chat, once, and not for a workflow still at work", fn: () => sentText().filter((x) => x.includes('"message"') && x.includes("run wf_c") && !x.includes("wf_d")).length === 1 && document.querySelector(".work-resume").textContent === "Asked" && document.querySelector(".work-resume").disabled },
      { click: ".work-fold.stopped .work-open" },
      { wait: 100, check: "the row says why it stopped", fn: () => document.querySelector(".work-fold.stopped .work-item .work-now").textContent.startsWith("Stopped because") },
    ] },
    // Too narrow for the card to sit beside the conversation: the pill alone, until it's asked for.
    workingnarrow: { chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Audit it" } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", label: "Check the upload tests", can_stop: true, started: now - 72, steps: [{ tool: "Bash", detail: "pytest -q" }] } },
      { wait: 300, check: "starts as the pill", fn: () => document.querySelector("#working").hidden && pillText() === "1 working" },
      { click: "#working-pill" },
      { wait: 100, check: "which opens the card", fn: () => !document.querySelector("#working").hidden },
      { run: () => document.querySelector("#transcript").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })) },
      { wait: 100, check: "and a click elsewhere puts it away", fn: () => document.querySelector("#working").hidden },
    ] },
    // The two above as they rest, for the picture.
    workingrest: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Audit the upload code: callers, tests and docs. Use subagents." } },
      { frame: { type: "delta", chat: "c1", text: "Splitting this up so it goes faster." } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a1", kind: "general-purpose", label: "Check the upload tests", model: "Sonnet 5.6", tools: 2, can_stop: true, started: now - 72, prompt: "Run the upload tests and explain any that fail.", steps: [{ tool: "Read", detail: "tests/test_upload.py" }, { tool: "Bash", detail: "pytest -q tests/test_upload.py" }] } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a2", kind: "Explore", label: "Compare the docs with the code", model: "Haiku 5.5", tools: 1, can_stop: true, started: now - 48, steps: [{ tool: "Read", detail: "README.md" }] } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a3", kind: "Explore", label: "Find every caller of drop_uploads", done: true, started: now - 60, duration_ms: 31000, summary: "Two callers: the unqueue handler and the hourly sweep." } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "a4", kind: "Explore", label: "Read the CI logs", done: true, failed: true, started: now - 60, duration_ms: 9000, summary: "Hit the usage limit" } },
      { wait: 300, check: "the pill counts what's working and what failed", fn: () => pillText() === "2 working" && document.querySelector(".work-pill-failed").textContent === "1 failed" },
      { check: "the card is clear of the conversation", fn: () => document.querySelector("#working").getBoundingClientRect().left > document.querySelector("#composer").getBoundingClientRect().right },
      { check: "each agent is a line, with its time from the server's start and its own stop", fn: () => workRows().length === 2 && !document.querySelector(".work-running .work-now") && document.querySelectorAll(".work-running .work-stop").length === 2 && /^1m 1/.test(workRows()[0].querySelector(".work-time").textContent) },
      { check: "the running reply has no agents in it, and still says it's at work", fn: () => { const m = [...document.querySelectorAll(".msg.assistant")].pop(); return !m.querySelector(".cards") && !!m.querySelector(".status"); } },
    ] },
    crowdrest: { size: "1700,900", chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Audit the whole repo, a hundred agents at a time." } },
      { frame: { type: "delta", chat: "c1", text: "They're all out. I'll pull it together as they come back." } },
      { run: () => crowd() },
      { wait: 300, check: "every one has a row, and the card stays inside the window", fn: () => workRows().length === 100 && document.querySelector("#working").getBoundingClientRect().height <= 520 && pillText() === "100 working" },
      { check: "the total and the folds count the rest", fn: () => document.querySelector(".work-tally").textContent === "100" && [...document.querySelectorAll(".work-fold:not([hidden]) .work-fold-line .work-name")].map((e) => e.textContent).join() === "3 failed,17 finished" },
    ] },
    // A message sent into a running reply splits it; the server still counts every step's place from the reply's start.
    steered: { chats: CHATS, history: { c1: [] }, steps: [
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200, frame: { type: "start", chat: "c1", text: "Build it" } },
      { frame: { type: "delta", chat: "c1", text: "Handing Android to a helper. 🤖" } },
      { frame: { type: "agent", chat: "c1", id: "a1", kind: "general-purpose", label: "Build Android", at: 30 } },
      { frame: { type: "tool", chat: "c1", id: "s1", name: "Bash", detail: "make", done: false, at: 30 } },
      { frame: { type: "steered", chat: "c1", text: "I made two PRs" } },
      { frame: { type: "delta", chat: "c1", text: "Noted, checking them." } },
      { frame: { type: "tool", chat: "c1", id: "s2", name: "Bash", detail: "git fetch", done: true, at: 51 } },
      { frame: { type: "delta", chat: "c1", text: "\n\nBoth merge cleanly, so I'll open one PR for you to merge." } },
      { wait: 300, frame: { type: "agent", chat: "c1", id: "a1", kind: "general-purpose", label: "Build Android", tools: 3, done: true, at: 30 } },
      { frame: { type: "tool", chat: "c1", id: "s1", name: "Bash", detail: "make", done: true, at: 30 } },
      { wait: 900, check: "steps begun before the message finish in the part above, and only there", fn: () => {
        const parts = [...document.querySelectorAll(".msg.assistant")];
        return parts.length === 2 && parts[0].querySelector(".card.tool .card-detail").textContent === "make" && !!parts[0].querySelector(".state.ok") && !document.querySelector(".msg .agent")
          && [...parts[1].querySelectorAll(".cards")].map((e) => e.textContent.includes("git fetch")).join() === "true"; } },
      { check: "a step after the message sits between the paragraphs it ran between", fn: () => {
        const t = [...document.querySelectorAll(".msg.assistant")].pop().textContent;
        return t.indexOf("checking them.") < t.indexOf("git fetch") && t.indexOf("git fetch") < t.indexOf("Both merge cleanly"); } },
      { check: "and no card cuts a sentence", fn: () => [...document.querySelectorAll(".msg.assistant p")].some((e) => e.textContent === "Both merge cleanly, so I'll open one PR for you to merge.") },
    ] },
    chat: { ...base, steps: [
      { wait: 300, check: "the composer shows how full the chat's context is", fn: () => !document.querySelector("#context").hidden && document.querySelector("#context-text").textContent === "42%" },
      { check: "the model pill leaves room for the tail of a g", fn: () => { const t = document.querySelector("#model-text"); return t.textContent.endsWith("High") && t.scrollHeight <= t.clientHeight; } },
      { run: () => {
        const i = document.querySelector("#input");
        i.focus(); i.value = "first line"; i.setSelectionRange(10, 10);
        i.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", shiftKey: true, bubbles: true, cancelable: true }));
        i.setRangeText("second line", i.selectionStart, i.selectionEnd, "end");
      } },
      { check: "Shift+Return breaks the line instead of sending", fn: () => document.querySelector("#input").value === "first line\nsecond line" && !sentOf("message").length },
      { run: () => { const i = document.querySelector("#input"); i.value = ""; i.dispatchEvent(new Event("input")); } },
      { run: () => window.__emit("menu", "open_terminal") },  // the app menu's Open in Terminal (Ctrl+Shift+T)
      { wait: 50, check: "which asks its computer to open it", fn: () => sentOf("open_terminal")[0]?.chat === "c1" },
      { check: "a chat's row says its computer, model and effort, as on the phone", fn: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky"))?.querySelector(".chat-sub")?.textContent === "studio· Opus 5.5 High" },
      { check: "with the time up beside the title", fn: () => /^\d+m$/.test([...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky"))?.querySelector(".chat-when")?.textContent ?? "") },
    ] },

    cards: { ...base, steps: [
      { wait: 300, check: "a run of steps reads as one line", fn: () => [...document.querySelectorAll(".steps-text")].map((e) => e.textContent).join(" | ") === "Read a file, searched once, sent an agent | Edited a file, ran a command" },
      { run: () => document.querySelectorAll(".steps-head").forEach((h) => h.click()) },
      { wait: 100, run: () => document.querySelectorAll(".card-head").forEach((h, i) => i > 1 && h.click()) },
      { check: "an edit opens as a diff", fn: () => !!document.querySelector(".card.open .diff-row.add") },
      { check: "a command shows its output", fn: () => document.querySelector(".card.open .card-out")?.textContent.includes("50 passed") },
      { run: () => document.querySelector("#transcript").scrollTop = 120 },
    ] },

    welcome: { ...base, steps: [
      { wait: 300, click: ".side-row[data-action=new_chat]" },
      { wait: 200, check: "a new chat shows the welcome page", fn: () => !document.querySelector("#welcome").hidden },
      { check: "the composer stays at the bottom, as in a chat", fn: () => document.querySelector("#dock #composer") !== null },
      { check: "Vision's face sits over the greeting", fn: () => document.querySelector("#home-face .vision-face .buddy") !== null },
      { type: ["#input", "Tidy up the README"] },
      { key: ["#input", "Enter"] },
      { wait: 50, check: "the first send opens a chat in the picked folder", fn: () => sentOf("new")[0]?.workdir === "/home/me" },
      { run: () => document.querySelector(".side-row[data-action=new_chat]").click() },
      { wait: 100, run: () => document.querySelector("#input").value = "" },
    ], onSend: (f, emit) => { if (f.type === "new") { /* stay on the welcome page for the shot */ } } },

    // A new chat starts on the saved default, whatever the latest chat runs on or an unsent new chat had picked.
    newchatmodel: { ...base, newChat: { model: "sonnet", effort: "medium" }, steps: [
      { wait: 300, click: ".side-row[data-action=new_chat]" },
      { wait: 200, check: "a new chat shows the default model, not the latest chat's", fn: () => /sonnet/i.test(document.querySelector("#model").textContent) },
      { click: "#model" },
      { wait: 200, run: () => [...document.querySelectorAll("#popover .model-item")].find((b) => /opus/i.test(b.textContent)).click() },
      { wait: 100, check: "a pick shows on the new chat", fn: () => /opus/i.test(document.querySelector("#model").textContent) },
      { run: () => document.querySelector(".side-row[data-action=new_chat]").click() },
      { wait: 200, check: "the next new chat is back on the default", fn: () => /sonnet/i.test(document.querySelector("#model").textContent) },
      { type: ["#input", "Tidy up the README"] },
      { key: ["#input", "Enter"] },
      { wait: 50, check: "and opens on it", fn: () => sentOf("new")[0]?.model === "sonnet" && sentOf("new")[0]?.effort === "medium" },
    ], onSend: () => {} },

    // Stroking Vision's face on the home page: it goes happy, hearts rise, and it leans toward the pointer.
    welcomepet: { ...base, steps: [
      { wait: 300, click: ".side-row[data-action=new_chat]" },
      { wait: 200, run: () => {
        // Keeps stroking (the shot is taken a few seconds in, after it would have settled).
        const f = document.querySelector(".vision-face"), r = f.getBoundingClientRect();
        let i = 0;
        const stroke = () => f.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, clientX: r.right - 8, clientY: r.top + (i++ % 2 ? 10 : r.height - 10) }));
        for (let k = 0; k < 12; k++) stroke();
        setInterval(stroke, 120);
      } },
      { wait: 60, check: "stroking it makes it happy", fn: () => document.querySelector(".vision-face .buddy").dataset.mood === "petted" },
      { check: "and it nuzzles toward the pointer", fn: () => parseFloat(document.querySelector(".vision-face .buddy").style.transform.slice(7)) > 2 },
    ] },

    folders: { ...base, steps: [
      { wait: 300, click: ".side-row[data-action=new_chat]" },
      { wait: 200, click: "#folder" },
      { wait: 200, check: "the folder menu lists recent folders", fn: () => document.querySelector("#popover .menu-item") !== null },
    ] },

    // An open chat's folder beside its title: icon and name, the path on hover.
    headfolder: { ...base, steps: [
      { wait: 300, check: "the header names the chat's folder", fn: () => document.querySelector("#chat-folder").textContent === "vision" && document.querySelector("#chat-folder").title === "~/code/vision" && !!document.querySelector("#chat-folder svg") },
    ] },
    // A new chat: the folder it will work in, a chip in the composer's bar ("Home" for ~).
    welcomefolder: { ...base, steps: [
      { wait: 300, click: ".side-row[data-action=new_chat]" },
      { wait: 300, check: "the folder shows in the composer's bar, ~ as Home", fn: () => !gone(document.querySelector("#folder")) && !!document.querySelector("#composer #folder") && document.querySelector("#folder-text").textContent === "Home" },
    ] },
    // The composer's "+": plan mode, blooming out of the button; attach files is the paperclip beside it.
    plusmenu: { ...base, steps: [
      { wait: 300, click: "#plus" },
      { wait: 450, check: "the + opens its menu, turning into a ✕", fn: () => !document.querySelector("#popover").hidden && document.querySelector("#plus").classList.contains("open")
        && [...document.querySelectorAll("#popover .round-item .menu-text > span:first-child")].map((s) => s.textContent).join() === "Plan mode" },
      { check: "the + turns to a ✕", fn: () => getComputedStyle(document.querySelector("#plus svg")).transform !== "none" },
      { check: "Attach files is a paperclip beside the +", fn: () => { const a = document.querySelector("#attach"), p = document.querySelector("#plus"); return !!a.querySelector("svg") && a.getBoundingClientRect().left >= p.getBoundingClientRect().right - 1 && Math.abs(a.getBoundingClientRect().top - p.getBoundingClientRect().top) < 2; } },
    ] },
    scoutplus: { ...base, http: SCOUT_HTTP, steps: [
      openAtlas,
      { wait: 300, click: "#plus" },
      { wait: 450, check: "in a scout's chat the + has Threads at once", fn: () => document.querySelector(".threads-item .stepper span")?.textContent === "3" },
      { run: () => { const more = document.querySelectorAll(".threads-item button")[1]; more.click(); more.click(); } },
      { wait: 100, check: "it stays open and counts up", fn: () => !document.querySelector("#popover").hidden && document.querySelector(".threads-item .stepper span").textContent === "5" },
      { wait: 700, check: "and saves once, when the clicking stops", fn: () => { const s = window.__http.filter((r) => r.method === "POST" && r.path === "projects"); return s.length === 1 && JSON.stringify(s[0].body) === '{"id":"p1","settings":{"max_threads":5}}'; } },
    ] },
    // Plan from the "+": a green chip by it, the composer glowing green; the chip's ✕ goes back to Auto.
    planchip: { ...base, steps: [
      { wait: 300, click: "#plus" },
      { wait: 200, run: () => document.querySelector("#popover .plan-item").click() },
      { wait: 100, check: "Plan mode from the + asks the computer", fn: () => sentOf("mode")[0]?.mode === "plan" },
      { frame: { type: "chat", ...CHATS[0], mode: "plan" } },
      { wait: 100, check: "Plan shows as a chip and the composer glows green", fn: () => !document.querySelector("#mode").hidden && document.querySelector("#composer").classList.contains("plan") },
      { type: ["#input", "yes, commit it and push the branch"] },
      { run: () => window.__emit("tauri://drag-drop", { paths: ["/home/me/Pictures/chart.png", "/home/me/test_upload.log"], position: { x: 600, y: 400 } }) },
      { wait: 400, check: "with something to send, the round button sends", fn: () => getComputedStyle(document.querySelector("#send")).display !== "none" },
    ] },

    // Settings › Computers: name a computer here, see its key, and switch to another saved one.
    computername: { ...base, computers: [{ url: "https://tank.example.ts.net", name: "" }], steps: [
      { wait: 300, check: "with two computers saved, the sidebar's computer says it switches", fn: () => document.querySelector("#computer").classList.contains("several") },
      { click: "#computer" },
      { wait: 150, check: "and opens a menu of them", fn: () => [...document.querySelectorAll("#popover .menu-item")].map((b) => b.textContent).join("|").includes("tank.example.ts.net") },
      { click: "#computer" },
      { wait: 150, check: "clicking its button again closes it", fn: () => document.querySelector("#popover").hidden },
      { wait: 100, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=computer]" },
      { wait: 200, check: "Settings lists both", fn: () => document.querySelectorAll(".set-name").length === 2 },
      { run: () => { const i = document.querySelector(".set-name"); i.value = "Desk PC"; i.dispatchEvent(new Event("change")); } },
      { wait: 100, check: "renaming a computer saves it", fn: () => window.__renamed === "Desk PC" },
      { check: "and the sidebar calls it that", fn: () => document.querySelector("#machine").textContent === "Desk PC" },
      { run: () => { window.__copied = ""; navigator.clipboard.writeText = async (t) => { window.__copied = t; }; [...document.querySelectorAll(".set-row button")].find((b) => b.textContent === "Copy key").click(); } },
      { wait: 100, check: "Copy key puts its key on the clipboard", fn: () => window.__copied === "vk_test_key_1234" },
      { run: () => [...document.querySelectorAll(".set-row button")].find((b) => b.textContent === "Use").click() },
      { wait: 200, check: "Use switches with Settings left open", fn: () => (window.__switched ?? []).includes("https://tank.example.ts.net") && !document.querySelector("#settings").hidden },
      { check: "and its list redrawn on the new one", fn: () => document.querySelectorAll(".set-current").length === 1 && document.querySelectorAll(".set-name")[1].closest(".set-row").textContent.includes("Connected") },
      { run: () => [...document.querySelectorAll(".set-row button")].find((b) => b.textContent.startsWith("Add a computer")).click() },
      { wait: 100, check: "Add opens its form right in Settings, no sheet", fn: () => document.querySelectorAll(".set-add .set-field").length === 2 && document.querySelector("#pair").hidden && !document.querySelector("#settings").hidden },
      { check: "with the address box ready to type in", fn: () => document.activeElement === document.querySelector(".set-add .set-field") },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) },
      { wait: 50, check: "and Escape folds the form, Settings still open", fn: () => !document.querySelector(".set-add") && !document.querySelector("#settings").hidden },
    ] },

    // The sidebar's "Add a computer…": Settings › Computers with the form out, as rows of its card.
    addcomputer: { ...base, computers: [{ url: "https://tank.example.ts.net", name: "Tank" }], steps: [
      { wait: 300, click: "#computer" },
      { wait: 150, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent.startsWith("Add a computer")).click() },
      { wait: 300, check: "it opens Settings › Computers with the add form, no sheet", fn: () => !document.querySelector("#settings").hidden && document.querySelector(".set-body").dataset.page === "computer" && document.querySelectorAll(".set-add .set-field").length === 2 && document.querySelector("#pair").hidden },
      { run: () => { const i = document.querySelector(".set-add .set-field"); i.value = "studio.example.ts.net"; } },
      { wait: 800, check: "settled", fn: () => true },
    ] },

    // Switching to another saved computer starts the window over on it.
    switchcomputer: { ...base, computers: [{ url: "https://tank.example.ts.net", name: "Tank" }], steps: [
      { wait: 300, click: "#computer" },
      { wait: 150, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent.includes("Tank")).click() },
      { wait: 200, check: "picking one switches to it", fn: () => (window.__switched ?? []).includes("https://tank.example.ts.net") },
      { check: "and the sidebar names it", fn: () => document.querySelector("#machine").textContent === "Tank" },
    ] },

    newchats: { ...base, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "New chats sets the model, folder and mode", fn: () => document.querySelectorAll(".set-body .set-row").length === 3
        && document.querySelector(".set-folder")?.textContent === "~" && document.querySelector("#settings .segmented button.on")?.textContent === "Auto" },
      { run: () => [...document.querySelectorAll("#settings .segmented button")].find((b) => b.textContent === "Plan").click() },
      { wait: 80, check: "picking Plan saves it on the computer", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "defaults" && r.body?.mode === "plan") },
      { click: ".set-folder" },
      { wait: 200, check: "the folder button opens the composer's folder menu", fn: () => document.querySelector("#popover .menu-item") !== null },
      { run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "~/code/vision").click() },
      { wait: 100, check: "picking a folder saves it and shows it", fn: () => window.__http.some((r) => r.method === "POST" && r.body?.workdir === "/home/me/code/vision")
        && document.querySelector(".set-folder").textContent === "~/code/vision" },
      { run: () => document.querySelector(".set-close").click() },
      { wait: 50, click: ".side-row[data-action=new_chat]" },
      { wait: 200, check: "a new chat then starts in that folder, in Plan", fn: () => document.querySelector("#folder-text").textContent === "vision" && document.querySelector("#folder").title.includes("~/code/vision")
        && !document.querySelector("#mode").hidden && document.querySelector("#composer").classList.contains("plan") },
      { type: ["#input", "Look over the docs"] },
      { key: ["#input", "Enter"] },
      { wait: 100, check: "the first message opens it there", fn: () => sentOf("new")[0]?.workdir === "/home/me/code/vision" },
      { check: "and a Vision that opened it in Auto is switched to Plan", fn: () => sentOf("mode")[0]?.mode === "plan" && sentOf("mode")[0]?.chat === "n1" },
      { wait: 100, click: "[data-action=settings]" },
    ], onSend: (f, emit) => { if (f.type === "new") emit({ type: "chat", ...CHATS[0], chat: "n1", title: "", mode: "auto", opened: true }); } },

    newchatsold: { ...base, http: { "GET defaults": () => ({ tabs: [{ tab: "Claude", models: [{ id: "opus", label: "Opus 5.5" }] }], efforts: [], current: "opus", effort: "" }) }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "an older Vision keeps only the model, so only the model shows", fn: () => document.querySelectorAll(".set-body .set-row").length === 1
        && document.querySelector(".set-body .chip-btn").textContent.includes("Opus 5.5") },
    ] },

    // Settings › Accounts: each provider's logins and keys, the one new chats start on ticked, and the box any key goes in.
    accounts: { ...base, http: {
      "GET accounts": () => (window.__accounts ??= { signing_in: [], providers: [
        { provider: "claude", label: "Claude", can_add: { login: true, key: true }, accounts: [
          { id: "main", provider: "claude", kind: "login", label: "dom@example.com", plan: "Max", default: true, usage: { used_percent: 62, resets_at: Date.now() / 1000 + 3 * 3600, at: Date.now() / 1000 } },
          { id: "w1", provider: "claude", kind: "login", label: "dom@work.example", plan: "Pro", default: false, usage: { used_percent: 8, resets_at: null, at: Date.now() / 1000 } },
          { id: "k1", provider: "claude", kind: "key", label: "API key ····4f2a", plan: "Pay per use", default: false, usage: null }] },
        { provider: "codex", label: "Codex", can_add: { login: true, key: false }, accounts: [
          { id: "main", provider: "codex", kind: "login", label: "dom@example.com", plan: "Plus", default: true, usage: { used_percent: 31, resets_at: null, at: Date.now() / 1000 } },
          { id: "c1", provider: "codex", kind: "login", label: "dom@work.example", plan: "Pro", default: false, usage: { used_percent: 4, resets_at: null, at: Date.now() / 1000 } }] },
        { provider: "openrouter", label: "OpenRouter", can_add: { login: false, key: true }, accounts: [
          { id: "main", provider: "openrouter", kind: "key", label: "API key ····9c1d", plan: "Pay per use", default: true, usage: null }] }] }),
      "POST accounts/default": (_q, body) => { for (const p of window.__accounts.providers) if (p.provider === body.provider) for (const a of p.accounts) a.default = a.id === body.account; return window.__accounts; },
      "POST accounts/remove": (_q, body) => { for (const p of window.__accounts.providers) if (p.provider === body.provider) p.accounts = p.accounts.filter((a) => a.id !== body.account); return window.__accounts; },
      "POST accounts/login": () => { window.__accounts.signing_in = ["claude"]; window.__accounts.sign_in_pages = { claude: "https://claude.ai/oauth/authorize?code=true" }; return { started: true }; },
      "POST accounts/login/cancel": () => { window.__accounts.signing_in = []; window.__accounts.sign_in_pages = {}; setTimeout(() => window.__emit("frame", { type: "accounts", ok: false, text: "" }), 20); return { cancelled: true }; },
      "POST accounts/key": (_q, body) => { if (!body.key.startsWith("gsk_")) throw new Error("Vision can't tell whose key that is."); return { provider: "groq", label: "Groq", endpoint: true }; },
    }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=accounts]" },
      { wait: 200, check: "each provider lists its accounts, the default ticked", fn: () => {
        const rows = [...document.querySelectorAll(".set-body .acct-row")];
        return rows.length === 6 && rows[0].textContent.includes("dom@example.com") && rows[0].textContent.includes("Max")
          && rows[0].textContent.includes("Session 62% used · resets") && !!rows[0].querySelector(".acct-on") && !rows[0].querySelector(".acct-remove")
          && rows[1].querySelector(".chip-btn")?.textContent === "Use" && rows[2].textContent.includes("Billed by the token")
          && rows[4].textContent.includes("dom@work.example") && rows[4].textContent.includes("Pro");
      } },
      { check: "a login can be added where the provider takes several, and only there", fn: () => document.querySelectorAll(".set-body .acct-add").length === 2 },
      { run: () => document.querySelectorAll(".set-body .acct-row")[1].querySelector(".chip-btn").click() },
      { wait: 200, check: "Use makes it the one new chats start on", fn: () => {
        const sent = window.__http.find((r) => r.method === "POST" && r.path === "accounts/default");
        return sent?.body.account === "w1" && !!document.querySelectorAll(".set-body .acct-row")[1].querySelector(".acct-on");
      } },
      { click: ".set-body .acct-add" },
      { wait: 200, check: "a sign-in under way says it waits on the browser, with its page and a way out", fn: () => {
        const row = document.querySelector(".set-body .acct-wait");
        return !!row && document.querySelectorAll(".set-body .acct-add").length === 1 && [...row.querySelectorAll("button")].map((b) => b.textContent).join() === "Open page,Cancel";
      } },
      { run: () => document.querySelector(".acct-wait button").click() },
      { wait: 50, check: "Open page opens it in the browser again", fn: () => (window.__urls ?? []).join() === "https://claude.ai/oauth/authorize?code=true" },
      { run: () => document.querySelector(".acct-wait button:last-child").click() },
      { wait: 250, check: "Cancel gives it up and the button is back", fn: () => !document.querySelector(".set-body .acct-wait") && document.querySelectorAll(".set-body .acct-add").length === 2
        && window.__http.some((r) => r.path === "accounts/login/cancel" && r.body.provider === "claude") },
      { run: () => { const i = document.querySelector(".acct-key"); i.value = "what-is-this"; i.dispatchEvent(new Event("input")); } },
      { check: "a key nobody's says nothing yet", fn: () => document.querySelector(".acct-found").textContent === "" && !document.querySelector(".acct-key-row .primary").disabled },
      { click: ".acct-key-row .primary" },
      { wait: 150, check: "and Add says why not, under the box", fn: () => document.querySelector(".set-note.bad")?.textContent === "Vision can't tell whose key that is." },
      { run: () => { const i = document.querySelector(".acct-key"); i.value = "sk-or-v1-0123456789abcdef"; i.dispatchEvent(new Event("input")); } },
      { check: "a pasted key says whose it is", fn: () => document.querySelector(".acct-found").textContent === "OpenRouter" && !document.querySelector(".set-note.bad") },
    ] },
    // The model menu names the login the chat runs on, under the tabs, and opens the provider's accounts.
    modellogin: { ...base, http: LOGIN_MODELS, steps: [
      { wait: 300, click: "#model" },
      { wait: 200, check: "the login shows under the tabs, with its plan and no usage figure", fn: () => {
        const row = document.querySelector("#popover .model-list:not([hidden]) .login-row");
        return row?.textContent === "dom@example.comMax" && !row.classList.contains("fixed") && !row.classList.contains("key");
      } },
      { click: "#popover .model-list:not([hidden]) .login-row" },
      { wait: 100, check: "it opens the provider's accounts, the chat's own ticked", fn: () => {
        const items = [...document.querySelectorAll("#popover .login-picker .login-item")];
        return items.length === 4 && items[0].classList.contains("on") && items[2].classList.contains("key") && items[3].textContent === "Add account…"
          && document.querySelector("#popover .login-back").textContent === "Claude login for this chat" && !document.querySelector("#popover .efforts");
      } },
      { run: () => document.querySelectorAll("#popover .login-picker .login-item")[2].click() },
      { wait: 100, check: "picking one moves this chat to it and the menu says so", fn: () => {
        const row = document.querySelector("#popover .model-list:not([hidden]) .login-row");
        return sentOf("account")[0]?.account === "k1" && !document.querySelector("#popover").hidden && !document.querySelector("#popover .login-picker") && row.textContent === "API key ····4f2aPay per use"
          && row.classList.contains("key") && !!document.querySelector("#popover .efforts");
      } },
      { run: () => [...document.querySelectorAll("#popover .provider-tab")].find((t) => t.textContent === "OpenRouter").click() },
      { wait: 400, check: "another provider's login is named too, with nothing to pick", fn: () => {
        const row = document.querySelector("#popover .model-list:not([hidden]) .login-row");
        return !document.querySelector("#popover").hidden && row?.textContent === "API key ····9c1dPay per use" && row.classList.contains("fixed");
      } },
      { run: () => [...document.querySelectorAll("#popover .provider-tab")].find((t) => t.textContent === "Claude").click() },
      { wait: 400, check: "and back on its own tab the menu is as it was, the new login named", fn: () => !document.querySelector("#popover").hidden
        && document.querySelector("#popover .model-list:not([hidden]) .login-row").textContent.startsWith("API key ····4f2a") },
    ] },
    // Two Codex logins whose plans have different models: the list is the picked one's, and a model it hasn't got moves on.
    loginmodels: { ...base, http: { "GET models": (query) => {
      const luna = { id: "gpt-6-luna", label: "GPT-6 Luna", description: "Fast and affordable" }, all = [{ id: "gpt-6.3-astra", label: "GPT-6.3 Astra", description: "Most capable" }, luna];
      const plus = { id: "main", provider: "codex", kind: "login", label: "dom@example.com", plan: "Plus", default: true, models: all };
      return { tabs: [{ tab: "Codex", provider: "codex", models: all, account: plus, accounts: [plus, { ...plus, id: "f1", label: "dom@work.example", plan: "Free", default: false, models: [luna] }], can_add: { login: true, key: false } }],
        efforts: ["low", "medium"].map((e) => ({ id: e, label: e, description: "" })), current: query?.model || "gpt-6.3-astra", effort: "medium" };
    } }, steps: [
      { wait: 300, click: "#model" },
      { wait: 200, check: "the Plus login lists both models", fn: () => document.querySelectorAll("#popover .model-item").length === 2 },
      { run: () => { document.querySelector("#popover .model-list:not([hidden]) .login-row").click(); } },
      { wait: 100, run: () => document.querySelectorAll("#popover .login-picker .login-item")[1].click() },
      { wait: 400, check: "the Free one lists its own, on the one it has, and only the account is sent", fn: () => {
        const items = [...document.querySelectorAll("#popover .model-item")];
        return items.length === 1 && items[0].classList.contains("on") && items[0].textContent.startsWith("GPT-6 Luna") && sentOf("account")[0]?.account === "f1" && !sentOf("model").length;
      } },
      { run: () => { document.querySelector("#popover .model-list:not([hidden]) .login-row").click(); } },
      { wait: 100, run: () => document.querySelectorAll("#popover .login-picker .login-item")[0].click() },
      { wait: 400, check: "back on Plus both are there and the pick stays", fn: () => document.querySelectorAll("#popover .model-item").length === 2
        && document.querySelector("#popover .model-item.on").textContent.startsWith("GPT-6 Luna") },
    ] },
    // The pictures of it are scenes of their own, a step or two long: on the harness's virtual clock a menu's
    // opening never plays out in a long scene, and the shot would catch it still invisible.
    loginrow: { ...base, http: LOGIN_MODELS, steps: [
      { wait: 300, click: "#model" },
      { wait: 200, check: "the menu opens with the login above the models", fn: () => document.querySelector("#popover .model-list:not([hidden])").firstElementChild.classList.contains("login-row") },
    ] },
    // …and the accounts it opens.
    loginpicker: { ...base, http: LOGIN_MODELS, steps: [
      { wait: 300, click: "#model" },
      { wait: 200, click: "#popover .model-list:not([hidden]) .login-row" },
      { wait: 100, check: "the accounts replace the models until one is picked", fn: () => document.querySelectorAll("#popover .login-picker .login-item").length === 4 && !document.querySelector("#popover .model-lists") },
    ] },
    models: { ...base, steps: [
      { wait: 300, click: "#model" },
      { wait: 200, check: "the model menu opens", fn: () => !document.querySelector("#popover").hidden },
      { check: "the effort slider shows without scrolling the models", fn: () => {
        const pop = document.querySelector("#popover").getBoundingClientRect(), slider = document.querySelector("#popover .effort-slider")?.getBoundingClientRect();
        return document.querySelector("#popover").scrollTop === 0 && slider && slider.bottom <= pop.bottom && slider.top >= pop.top;
      } },
      { run: () => document.querySelectorAll("#popover .menu-item")[1].click() },
      { wait: 100, check: "picking a model switches the chat", fn: () => sentOf("model")[0]?.model === "sonnet" },
    ] },

    // The model menu left open: a long list scrolls, the effort slider stays at its foot.
    modelmenu: { ...base, steps: [
      { wait: 300, click: "#model" },
      { wait: 300, check: "the effort slider is in view with the list scrolled to its end too", fn: () => {
        const pop = document.querySelector("#popover"), lists = pop.querySelector(".model-lists");
        lists.scrollTop = lists.scrollHeight;
        const p = pop.getBoundingClientRect(), r = pop.querySelector(".effort-slider").getBoundingClientRect();
        const ok = r.bottom <= p.bottom && r.top >= p.top;
        lists.scrollTop = 0;
        return ok;
      } },
      { wait: 3000, check: "the menu stays open by itself", fn: () => !document.querySelector("#popover").hidden },
    ] },

    // Hurried: tabs clicked faster than the menu eases, a long list scrolled, and two models picked before the first answered.
    modelhurry: { ...base, http: { "GET models": (query) => {
      const many = (p, n) => Array.from({ length: n }, (_, i) => ({ id: `${p}${i}`, label: `${p} ${i}`, description: "" }));
      const answer = { tabs: [{ tab: "Claude", provider: "claude", models: many("claude", 6) }, { tab: "Codex", provider: "codex", models: many("codex", 3) },
        { tab: "OpenRouter", provider: "openrouter", models: many("router", 30) }],
        efforts: (query?.model === "claude1" ? ["low"] : ["low", "high"]).map((e) => ({ id: e, label: e, description: "" })), current: "claude0", effort: "high" };
      return query?.model === "claude1" ? new Promise((r) => setTimeout(() => r(answer), 300)) : answer;
    } }, steps: [
      { wait: 300, click: "#model" },
      { wait: 500, run: () => document.querySelectorAll("#popover .provider-tab")[2].click() },
      { wait: 80, run: () => document.querySelectorAll("#popover .provider-tab")[1].click() },
      { check: "a tab clicked mid-ease heads for its own list's height", fn: () => {
        const box = document.querySelector("#popover .model-menu"), to = parseFloat(box.style.height);
        const wants = [...box.children].reduce((h, c) => h + (c.classList.contains("model-lists") ? c.querySelector(".model-list:not([hidden])").offsetHeight : c.offsetHeight), 0);
        return Math.abs(to - wants) < 12;
      } },
      { wait: 600, run: () => document.querySelectorAll("#popover .provider-tab")[2].click() },
      { wait: 600, check: "the tabs stay put while the models scroll", fn: () => {
        const lists = document.querySelector("#popover .model-lists"), top = () => document.querySelector("#popover .provider-tabs").getBoundingClientRect().top;
        const was = top();
        lists.scrollTop = 200;
        return lists.scrollTop === 200 && top() === was && document.querySelector("#popover").scrollTop === 0;
      } },
      { run: () => document.querySelectorAll("#popover .provider-tab")[0].click() },
      { wait: 500, run: () => { const m = document.querySelectorAll("#popover .model-item"); m[1].click(); m[2].click(); } },
      { wait: 600, check: "the last model picked wins, whichever answered first", fn: () => {
        const sent = sentOf("model");
        return sent.length === 1 && sent[0].model === "claude2" && !!document.querySelector("#popover .effort-slider");
      } },
    ] },

    streaming: { ...base, steps: [
      { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true, queued: ["also check the thumbnail cache"] } },
      { frame: { type: "start", chat: "c1", text: "ok, run the full suite and commit" } },
      { frame: { type: "tool", chat: "c1", id: "s1", name: "Bash", detail: "pytest -q", done: false, at: 0 } },
      { frame: { type: "delta", chat: "c1", text: "Running the whole suite now; " } },
      { frame: { type: "delta", chat: "c1", text: "it takes about a minute." } },
      { frame: { type: "status", chat: "c1", tool: "Bash", label: "Running pytest…" } },
      { check: "the running tool spins", fn: () => !!document.querySelector(".state.running") },
      { check: "the queued message waits at the bottom", fn: () => !!document.querySelector(".queued-wrap .bubble") },
    ] },

    // The chat summary held here is from the turn's start (no text, no steps): a reload of the history
    // mid-reply (clicking the chat again) must keep what streamed since, as the phone does.
    "streaming-reload": { ...base, steps: (() => {
      const p1 = "To keep the shrink with no jump, the card needs its own layer.";
      const p2 = "\n\nThe border needs to sit on top of the chat.";
      return [
      { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true, partial: "", tools: [] } },
      { frame: { type: "start", chat: "c1", text: "I want no edge jump" } },
      { frame: { type: "delta", chat: "c1", text: p1 } },
      { frame: { type: "tool", chat: "c1", id: "r1", name: "Bash", detail: "sed -n 108,175p SideDrawer.swift", done: true, at: [...p1].length, output: "…" } },
      { frame: { type: "delta", chat: "c1", text: p2 } },
      { frame: { type: "tool", chat: "c1", id: "r2", name: "Bash", detail: "git checkout -- SideDrawer.swift", done: false, at: [...(p1 + p2)].length } },
      { wait: 100, run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 300, check: "the reply keeps the text streamed before the reload", fn: () => document.querySelector(".msg.streaming")?.textContent.includes("The border needs to sit") },
      { check: "and the steps around it", fn: () => document.querySelectorAll(".msg.streaming .card").length === 2 },
      { frame: { type: "delta", chat: "c1", text: "\n\nStill clipped." } },
      { check: "and goes on from there", fn: () => document.querySelector(".msg.streaming")?.textContent.includes("Still clipped") },
    ]; })() },

    question: { ...base, steps: [
      { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true, waiting: true } },
      { frame: { type: "start", chat: "c1", text: "commit it" } },
      { frame: { type: "question", chat: "c1", questions: [{ question: "Commit this to master or a branch?", header: "Commit", multiSelect: false,
        options: [{ label: "New branch", description: "fix-upload-race, then a PR" }, { label: "Straight to master" }] }] } },
      { wait: 100, run: () => document.querySelector(".q-option").click() },
      { check: "a picked option is marked", fn: () => !!document.querySelector(".q-option.on") },
      { run: () => document.querySelector(".q-actions .primary").click() },
      { check: "Answer sends the picked label", fn: () => sentOf("answer")[0]?.answers?.["Commit this to master or a branch?"] === "New branch" },
    ] },

    plan: { ...base, steps: (() => {
      const plan = "## Fix the upload race\n\n1. Make `drop_uploads` skip files younger than a minute\n2. Add a test that uploads, waits on a slow assertion and checks the file is still there\n3. Run the suite 50 times to be sure it's gone\n\nNo other files change.";
      const q = { question: "Carry out this plan?\n\n" + plan, header: "Plan", multiSelect: false,
        options: [{ label: "Yes", description: "switch to auto mode and start" }, { label: "No", description: "stay in plan mode" }] };
      return [
        { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true, waiting: true, mode: "plan" } },
        { frame: { type: "start", chat: "c1", text: "plan the fix first" } },
        { frame: { type: "delta", chat: "c1", text: "Here's what I'd do." } },
        { frame: { type: "tool", chat: "c1", id: "p1", name: "ExitPlanMode", detail: "", done: false, at: 19, input: [["plan", plan]] } },
        { frame: { type: "question", chat: "c1", questions: [q] } },
        { wait: 120, check: "a plan question shows as a plan card", fn: () => !!document.querySelector(".plan-review .plan-body h2") },
        { type: [".plan-changes", "Also log what it skips"] },
        { run: () => document.querySelector(".plan-review .primary").click() },
        { check: "typed changes go back as the answer", fn: () => sentOf("answer")[0]?.answers?.[q.question] === "Also log what it skips" },
        { run: () => { document.querySelector(".plan-changes").value = ""; document.querySelector(".plan-changes").dispatchEvent(new Event("input")); } },
      ];
    })() },

    pictures: { ...base, history: { ...HISTORY, c1: [
      { role: "user", text: "what's wrong with this chart?\n\n[Attached image: /home/me/.local/share/vision/uploads/20261024-101500-a1b2c3.png]\n[Attached file: /home/me/.local/share/vision/uploads/20261024-101500-d4e5f6-sales.csv]" },
      { role: "assistant", text: "The y-axis starts at 40, so the dip looks far bigger than it is. Here it is redrawn from zero:\n\n![Sales from zero](/home/me/chart.png)\n\nThe drop is about 6%, not the cliff the original suggests.", duration_ms: 12100 },
    ] }, steps: [
      { wait: 400, check: "a sent picture shows as a thumbnail", fn: () => document.querySelector(".sent-picture")?.naturalWidth > 0 },
      { check: "a sent file shows as a chip without its stamp", fn: () => document.querySelector(".file-chip")?.textContent === "sales.csv" },
      { check: "the attachment lines leave the bubble", fn: () => document.querySelector(".msg.user .bubble")?.textContent === "what's wrong with this chart?" },
      { check: "a reply's local picture loads and draws", fn: () => { const img = document.querySelector(".md .picture"); return img?.src.startsWith("blob:") && img.complete && img.naturalWidth > 0; } },
    ] },

    // Links to files on the Vision computer: a sound plays under its line, the rest is opened by the native side.
    "file-links": { ...base, chats: CHATS.map((c) => (c.chat === "c1" ? { ...c, workdir: "/home/me/code/vision" } : c)), history: { ...HISTORY, c1: [
      { role: "user", text: "blend the exhale into the coughs" },
      { role: "assistant", text: "I also replaced the inhale and blended the exhale into all six coughs. Godot checks passed.\n\n[Listen to the new mix](C:/Users/me/OneMoreSpin/.backup/pipe%20heat/preview.mp3)\n\nThe timing is in [heat.gd](src/heat.gd:42), the notes in [notes.pdf](file:///C:/Users/me/notes.pdf), the shape in [this picture](/home/me/wave.png), and Godot's side in [their docs](https://docs.godotengine.org).", duration_ms: 327000 },
    ] }, steps: [
      { run: () => [...document.querySelectorAll("#transcript .md a")].forEach((a) => (window.__links ??= {})[a.textContent] = a) },
      { check: "a file link says where it goes", fn: () => window.__links["Listen to the new mix"].title === "C:/Users/me/OneMoreSpin/.backup/pipe heat/preview.mp3" },
      { run: () => window.__links["Listen to the new mix"].click() },
      { wait: 400, check: "a sound plays under its line", fn: () => { const a = document.querySelector("#transcript audio.sound"); return a?.controls && a.duration > 0 && a.previousElementSibling.textContent === "Listen to the new mix"; } },
      { run: () => window.__links["Listen to the new mix"].click() },
      { wait: 200, check: "the link again doesn't add a second player", fn: () => document.querySelectorAll("audio.sound").length === 1 && !window.__openedFiles },
      { run: () => { window.__links["heat.gd"].click(); window.__links["notes.pdf"].click(); } },
      { wait: 100, check: "other files are opened, from the chat's folder where the link is relative", fn: () => JSON.stringify(window.__openedFiles) === JSON.stringify(["/home/me/code/vision/src/heat.gd", "C:/Users/me/notes.pdf"]) },
      { check: "a web link keeps its address", fn: () => window.__links["their docs"].href === "https://docs.godotengine.org/" && !window.__links["their docs"].dataset.file },
      { run: () => window.__links["this picture"].click() },
      { wait: 200, check: "a picture opens full size", fn: () => !document.querySelector("#viewer").hidden && document.querySelector("#viewer img")?.src.startsWith("blob:") },
      { run: () => document.querySelector("#viewer").click() },
    ] },

    // A scout's thread shows its work so far: a note with a picture under it, from history and as it arrives.
    preview: { ...base, http: SCOUT_HTTP, history: { ...HISTORY, sc1: [
      { role: "user", text: "make the dealer look like he's been dead a week" },
      { role: "assistant", text: "On it. One thread is on the Dealer's skin and eyes; you'll see it as it takes shape.", duration_ms: 5200 },
      { role: "note", text: "The Dealer: first skin pass", picture: "C:\\Users\\me\\.local\\share\\vision\\projects\\p1\\previews\\1797800000000-98ec8f.png", thread: "98ec8f" },
      { role: "note", text: "Read the new requests finished" },
    ] }, steps: [
      openAtlas,
      { wait: 400, check: "a preview from history draws its picture under its line", fn: () => { const n = [...document.querySelectorAll("#transcript .note-text")].find((x) => x.textContent === "The Dealer: first skin pass"); const img = n?.nextElementSibling; return img?.matches("img.picture.preview") && img.src.startsWith("blob:") && img.complete && img.naturalWidth > 0; } },
      { check: "an ordinary note stays a line", fn: () => { const n = [...document.querySelectorAll("#transcript .note-text")].find((x) => x.textContent.endsWith("finished")); return !!n && !n.nextElementSibling; } },
      { check: "the picture is asked for by its path on the Vision computer", fn: () => window.__fetched.some((p) => p === "image") || window.__fetched.some((p) => String(p).includes("image")) },
      { frame: { type: "note", chat: "sc1", text: "The Dealer: eyes clouded, jaw slack", picture: "C:\\Users\\me\\.local\\share\\vision\\projects\\p1\\previews\\1797800600000-98ec8f.png", thread: "98ec8f" } },
      { wait: 400, check: "a preview that arrives while the chat is open draws too", fn: () => { const imgs = document.querySelectorAll("#transcript img.picture.preview"); return imgs.length === 2 && imgs[1].naturalWidth > 0 && imgs[1].previousElementSibling.textContent === "The Dealer: eyes clouded, jaw slack"; } },
      { check: "previews sit centred with their lines", fn: () => { const img = document.querySelector("#transcript img.picture.preview"); const box = img.parentElement.getBoundingClientRect(), r = img.getBoundingClientRect(); return Math.abs((r.left + r.right) / 2 - (box.left + box.right) / 2) < 2; } },
    ] },

    // Sent from a Windows computer, so its paths have backslashes.
    video: { ...base, history: VIDEO_CHAT, steps: [
      { wait: 400, check: "a sent video shows its first frame with a play mark", fn: () => document.querySelector(".sent-video img")?.naturalWidth > 0 && !!document.querySelector(".sent-video .play-mark svg") },
      { check: "the frame is asked for by file name", fn: () => window.__fetched.includes("uploads/20261024-101500-a1b2c3.mp4") },
      { check: "the video's lines for the model leave the bubble", fn: () => document.querySelector(".msg.user .bubble")?.textContent === "why does it jump here?" },
      { check: "a Windows path shows as the file's name alone", fn: () => document.querySelector(".file-chip")?.textContent === "sales.csv" },
      { check: "the clip itself isn't fetched until it's played", fn: () => !window.__fetched.some((p) => p.startsWith("videos/")) },
      { click: ".sent-video" },
      { real: 8000, check: "a click plays it full size, with controls", fn: () => { const v = document.querySelector("#viewer video"); return !document.querySelector("#viewer").hidden && v?.controls && v.videoWidth === 160; } },
      { run: () => document.querySelector("#viewer video").click() },
      { check: "a click on the video leaves it open", fn: () => !document.querySelector("#viewer").hidden },
      { run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })) },
      { check: "Escape closes it and lets the video go", fn: () => document.querySelector("#viewer").hidden && !document.querySelector("#viewer video") },
      { click: ".sent-video" },
      { real: 8000, check: "it opens again", fn: () => document.querySelector("#viewer video")?.readyState >= 2 },
    ] },
    "video-converted": { ...base, badVideo: true, history: VIDEO_CHAT, steps: [
      { wait: 400, click: ".sent-video" },
      { real: 8000, check: "a format this computer can't play is converted and plays", fn: () => window.__fetched.includes("videos/20261024-101500-a1b2c3.mp4?h264") && document.querySelector("#viewer video")?.videoWidth === 160 },
    ] },
    "video-unplayable": { ...base, badVideo: "always", history: VIDEO_CHAT, steps: [
      { wait: 400, click: ".sent-video" },
      { real: 8000, check: "a format this computer can't play says so", fn: () => document.querySelector("#viewer .viewer-caption")?.textContent.includes("can't play") },
    ] },

    shell: { ...base, history: { ...HISTORY, c1: [...HISTORY.c1,
      { role: "shell", text: "git status --short", output: " M vision/server.py\n?? tests/test_upload_race.py", code: 0 },
      { role: "shell", text: "make lint", output: "vision/server.py:418: E501 line too long (131 > 120)", code: 2 },
    ] }, steps: [
      { wait: 300, type: ["#input", "!pytest -q tests"] },
      { check: "a leading ! turns the composer into a command line", fn: () => document.querySelector("#composer").classList.contains("shell-mode") },
      { key: ["#input", "Enter"] },
      { check: "Return runs it as a shell command", fn: () => sentOf("shell")[0]?.text === "pytest -q tests" },
      { frame: { type: "shell", chat: "c1", text: "pytest -q tests", running: true } },
      { frame: { type: "shell_output", chat: "c1", text: "pytest -q tests", output: "........................................ [ 41%]\n..............." } },
      { wait: 150, check: "a running command shows Stop", fn: () => !!document.querySelector(".shell-card.running .shell-stop") },
    ] },

    goal: { ...base, steps: [
      { wait: 300, type: ["#input", "/goals are good"] },
      { check: "a word that only starts like it stays a message", fn: () => !document.querySelector("#composer").classList.contains("goal-mode") },
      { type: ["#input", "/goal the tests pass"] },
      { check: "typing /goal turns the composer teal, with no strip yet", fn: () => document.querySelector("#composer").classList.contains("goal-mode") && document.querySelector("#goal").hidden },
      { key: ["#input", "Enter"] },
      { check: "Return sends it as a message", fn: () => sentOf("message")[0]?.text === "/goal the tests pass" },
      { check: "the box is plain again until the computer says it's set", fn: () => !document.querySelector("#composer").classList.contains("goal-mode") },
      { frame: { ...CHATS[0], chat: "c1", busy: true, goal: { condition: "the tests pass", turn: 3, max: 30 } } },
      { wait: 400, check: "while it runs the composer stays teal and the strip says which turn it's on", fn: () => document.querySelector("#composer").classList.contains("goal-mode")
        && !document.querySelector("#goal").hidden && document.querySelector("#goal").textContent.includes("Turn 3 of 30") && document.querySelector("#goal-text").textContent === "the tests pass" },
      { click: "#goal-clear" },
      { check: "Clear sends /goal clear", fn: () => sentOf("message")[1]?.text === "/goal clear" },
    ] },
    "goal-over": { ...base, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", goal: { condition: "the tests pass", turn: 3, max: 30 } } },
      { wait: 150, frame: { ...CHATS[0], chat: "c1", goal: null } },
      { wait: 150, check: "once it's over the strip and the teal go", fn: () => document.querySelector("#goal").hidden && !document.querySelector("#composer").classList.contains("goal-mode") },
    ] },

    // A chat that was cut off and goes on by itself: the strip, the time in its row, and the way to call it off.
    // A chat's own agents (vision/crew.py): on its card with its reply's, each with a Stop, and a Merge once there's work to bring in.
    "chat-agents": { ...base, http: {
      "POST chats/c1/agents/a1/merge": () => { if (!window.__free) throw "not landed: the folder has changes of its own in vision/server.py"; return { merged: true }; },
      "POST chats/c1/agents/a1/close": () => ({ closed: true }),
      "GET chats/c1/agents/a1/diff": () => ({ base: "main", commits: 1, files: [{ path: "vision/server.py", added: 3, removed: 1, patch: "@@ -1,3 +1,5 @@\n import os\n-LIMIT = 4\n+LIMIT = 8\n+\n+# one per upload" }], totals: { files: 1, added: 3, removed: 1 } }),
    }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [
        CREW("a1", { title: "Fix the upload limit", steps: ["read vision/server.py", "ran the upload tests"], tools: 12, worked_s: 60 }),
        CREW("a2", { title: "Write the upload tests", retry_at: TONIGHT, model: "Sonnet 5.5" }),
        CREW("a3", { title: "Check the docs", queued: true, began_at: 0 })] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, check: "a chat whose reply is over still shows its agents at work", fn: () => pillText() === "3 working" && workRows().length === 3 && document.querySelectorAll(".work-running .work-stop").length === 3 },
      { check: "one out of usage says when it goes on, one waiting its turn says that", fn: () => workRows()[1].querySelector(".work-now").textContent === `Out of usage, goes on at ${clockOf(TONIGHT)}` && workRows()[2].querySelector(".work-now").textContent === "Waits for one of the others" },
      { check: "its time counts what it worked before", fn: () => /^2m/.test(workRows()[0].querySelector(".work-time").textContent) },
      { check: "and the chat's row in the sidebar says something is at work", fn: () => document.querySelectorAll(".chat-item .spinner").length === 2 },
      { run: () => workRows()[0].querySelector(".work-open").click() },
      { wait: 100, check: "a click shows its task and steps", fn: () => workRows()[0].querySelector(".card-prompt").textContent.startsWith("Raise the upload limit") && [...workRows()[0].querySelectorAll(".step")].map((x) => x.textContent).join() === "Read vision/server.py,Ran the upload tests" },
      { frame: { type: "crew", chat: "c1", agent: CREW("a1", { title: "Fix the upload limit", steps: ["read vision/server.py", "ran the upload tests", "edited vision/server.py"], tools: 13, worked_s: 60 }) } },
      { wait: 100, check: "a new step shows in the open row", fn: () => workRows()[0].querySelectorAll(".step").length === 3 },
      { run: () => workRows()[2].querySelector(".work-stop").click() },
      { wait: 100, check: "a stop stops that one alone", fn: () => sentOf("stop_agent").length === 1 && sentOf("stop_agent")[0].id === "a3" && sentOf("stop_agent")[0].chat === "c1" && !sentOf("cancel").length },
      { frame: { type: "crew", chat: "c1", agent: CREW("a3", { title: "Check the docs", state: "stopped", began_at: 0, error: "stopped by hand" }) } },
      { frame: { type: "crew", chat: "c1", agent: CREW("a2", { title: "Write the upload tests", state: "failed", began_at: 0, worked_s: 200, error: "The tests can't run here: no database" }) } },
      { frame: { type: "crew", chat: "c1", agent: DONE() } },
      { wait: 200, check: "one that's done with work to bring in keeps its row, with Merge", fn: () => workRows().length === 1 && workRows()[0].querySelector(".work-merge")?.textContent === "Merge" && pillText() === "1 to merge" && !workRows()[0].querySelector(".work-stop") },
      { check: "stopped and failed fold away under it", fn: () => !!document.querySelector(".work-fold.stopped") && !!document.querySelector(".work-fold.failed") },
      { check: "Activity counts it as something to look at", fn: () => document.querySelector("#agents-badge").textContent === "1" && document.querySelector("#agents-badge").classList.contains("ready") },
      { check: "nothing here writes to an agent", fn: () => !document.querySelector("#working textarea, #working input") },
      { run: () => workRows()[0].querySelector(".work-merge").click() },
      { wait: 200, check: "a merge that's refused says why under its row, and can be tried again", fn: () => workRows()[0].querySelector(".work-now").textContent === "Not merged: the folder has changes of its own in vision/server.py" && !!workRows()[0].querySelector(".work-merge") },
    ] },
    // One that couldn't finish but has work on its branch, a reset days off, a report coming in, a refusal that has passed.
    "chat-agents-odd": { ...base, chats: [{ ...CHATS[0], busy: true, user_text: "[Vision: agents]\ndata for the model", user_note: "Agent “Look” finished: Read it all." }, ...CHATS.slice(1)], http: { "POST chats/c1/agents/a1/merge": () => { throw "not landed: the folder isn't on a branch"; } }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: true, crew: [
        DONE({ state: "failed", to_merge: true, error: "No network." }), CREW("a2", { title: "Write_the_upload_tests_".repeat(8), retry_at: TONIGHT + 2 * 86400 })] } },
      { wait: 200, check: "a report being answered is shown as a note, not as the user's words", fn: () => document.querySelector("#transcript").textContent.includes("Agent “Look” finished: Read it all.") && !document.querySelector("#transcript").textContent.includes("data for the model") },
      { click: "#working-pill" },
      { wait: 200, check: "one that failed with work on its branch keeps its row and its Merge", fn: () => workRows().length === 2 && workRows().filter((r) => r.querySelector(".work-merge")).length === 1 },
      { check: "a reset that isn't today comes with its day", fn: () => workRows().some((r) => /goes on at [A-Z][a-z]+\.? \d/.test(r.querySelector(".work-now")?.textContent ?? "")) },
      { run: () => document.querySelector(".work-merge").click() },
      { wait: 200, check: "why it couldn't be merged is under it", fn: () => document.querySelector("#working").textContent.includes("Not merged: the folder isn't on a branch") },
      { frame: { type: "crew", chat: "c1", agent: CREW("a1", { title: "Fix the upload limit", to_merge: false }) } },
      { wait: 100, frame: { type: "crew", chat: "c1", agent: DONE({ to_merge: true }) } },
      { wait: 200, check: "and forgotten once it has gone on", fn: () => !document.querySelector("#working").textContent.includes("Not merged") && !!document.querySelector(".work-merge") },
      { click: "[data-action=agents]" },
      { wait: 200, check: "Activity says it waits for usage, and a long name stays inside its card", fn: () => { const card = [...document.querySelectorAll(".thread-card")].find((x) => x.textContent.includes("Write_the_upload")); return /Out of usage, goes on at/.test(card.textContent) && card.scrollWidth <= card.clientWidth + 1 && document.querySelector(".thread-grid").scrollWidth <= document.querySelector(".thread-grid").clientWidth + 1; } },
      { frame: { type: "crew", chat: "c1", agent: CREW("a2", { title: "Short now", activity: "running the tests" }) } },
      { wait: 200, check: "and it follows them while it is open", fn: () => [...document.querySelectorAll(".thread-card")].some((x) => x.textContent.includes("Short now") && x.textContent.includes("running the tests")) },
    ] },
    "chat-agents-put-away": { ...base, http: { "POST chats/c1/agents/a1/close": () => { window.__frame({ type: "crew", chat: "c1", agent: { ...DONE({ state: "finished", to_merge: false }), gone: true } }); return {}; } }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [DONE(), CREW("a2", { title: "Write the upload tests", queued: true, retry_at: Date.now() / 1000 - 3600 })] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, check: "usage is back: what it waits for now is a free place", fn: () => workRows().some((r) => r.querySelector(".work-now")?.textContent === "Waits for one of the others") },
      { run: () => { document.querySelector("#working").dispatchEvent(new MouseEvent("mouseenter")); document.querySelector(".work-merge").closest(".work-item").querySelector(".work-open").click(); } },
      { wait: 100, run: () => [...document.querySelectorAll(".work-more .chip-btn")].find((b) => b.textContent === "Close").click() },
      { wait: 300, check: "one put away under the pointer has nothing left to click", fn: () => workRows().length === 2 && !document.querySelector(".work-merge") && !document.querySelector("#working").textContent.includes("Closing…") && ![...document.querySelectorAll(".work-more .chip-btn")].some((b) => b.textContent === "Close") },
      { run: () => document.querySelector("#working").dispatchEvent(new MouseEvent("mouseleave")) },
      { wait: 200, check: "and goes when the pointer does", fn: () => workRows().length === 1 },
      { frame: { type: "crew", chat: "c1", agent: DONE() } },
      { wait: 100, check: "Activity counts work to merge", fn: () => document.querySelector("#agents-badge").textContent === "1" },
      { frame: { type: "chat_closed", chat: "c1" } },
      { wait: 200, check: "not that of a chat that was closed", fn: () => document.querySelector("#agents-badge").textContent !== "1" || document.querySelector("#agents-badge").hidden },
    ] },
    "chat-agents-merged": { ...base, http: { "POST chats/c1/agents/a1/merge": () => ({ merged: true }) }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [DONE()] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, run: () => workRows()[0].querySelector(".work-merge").click() },
      { wait: 200, check: "Merge asks for it once and says so", fn: () => window.__http.filter((r) => r.path === "chats/c1/agents/a1/merge").length === 1 && document.body.textContent.includes("Merged “Fix the upload limit”") },
      { frame: { type: "crew", chat: "c1", agent: DONE({ state: "finished", merged: true }) } },
      { wait: 200, check: "then it's done like any other", fn: () => pillText() === "1 done" && !document.querySelector(".work-merge") },
      { frame: { type: "crew", chat: "c1", agent: { id: "a1", gone: true } } },
      { wait: 200, check: "and one put away leaves the card", fn: () => document.querySelector("#working").hidden || !document.querySelector(".work-item") },
    ] },
    "chat-agent-page": { ...base, http: {
      "GET chats/c1/agents/a1": () => ({ ...DONE(), task: "Raise the upload limit to 8 MB and check nothing else reads it.\n\nThe end of a long request." }),
      "GET chats/c1/agents/a1/diff": () => ({ base: "main", commits: 1, files: [{ path: "vision/server.py", added: 3, removed: 1, patch: "@@ -1,3 +1,5 @@\n import os\n-LIMIT = 4\n+LIMIT = 8\n+\n+# one per upload" }], totals: { files: 1, added: 3, removed: 1 } }),
    }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [DONE()] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, run: () => workRows()[0].querySelector(".work-open").click() },
      { wait: 100, run: () => workRows()[0].querySelector(".work-more .chip-btn").click() },
      { wait: 200, check: "the agent's page: its task, its report, and no message box", fn: () => document.querySelector(".thread-request").textContent.startsWith("Raise the upload limit") && document.querySelector(".thread-result").textContent.includes("takes 8 MB") && !document.querySelector(".thread-page textarea") },
      { check: "all of what it was asked, not the start alone", fn: () => document.querySelector(".thread-request").textContent.includes("The end of a long request.") },
      { check: "with Merge and Close on top", fn: () => [...document.querySelectorAll(".thread-actions button")].map((b) => b.textContent).join() === "Close,Merge" },
      { run: () => { document.querySelector(".thread-result details").open = true; } },
      { wait: 300, check: "and the files it changed", fn: () => document.querySelector(".thread-result").textContent.includes("vision/server.py") },
    ] },
    "chat-agents-board": { ...base, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [DONE(), CREW("a2", { title: "Write the upload tests", activity: "running the tests" })] } },
      { wait: 100, click: "[data-action=agents]" },
      { wait: 200, check: "Activity lists chats' agents with the scouts' threads", fn: () => [...document.querySelectorAll(".thread-card .thread-title")].filter((x) => /upload (limit|tests)/.test(x.textContent)).length >= 2 },
      { run: () => [...document.querySelectorAll(".thread-card")].find((x) => x.textContent.includes("Fix the upload limit")).click() },
      { wait: 200, check: "a click opens its chat", fn: () => pillText() === "1 working" && document.querySelector(".chat-item.active")?.textContent.includes("Fix the flaky upload test") },
      { click: "[data-action=agents]" }, { wait: 200 },
    ] },
    "carry-on": { ...base, steps: [
      { wait: 300, check: "no strip on a chat with nothing waiting", fn: () => document.querySelector("#carry").hidden },
      began("c1", { text: "Do it" }), reply("c1", { text: "", error: "You've hit your 5-hour limit" }),
      { frame: { ...CHATS[0], chat: "c1", busy: false, waiting: true, questions: [{ question: "Out of usage. How should this chat carry on?", header: "Limit", options: [{ label: "Carry on here at 4:10 PM", description: "by itself" }, { label: "Leave it", description: "nothing more happens" }] }],
        carry_on: { at: TONIGHT, why: "limit" } } },
      { wait: 150, check: "the form says it while it is open", fn: () => document.querySelector("#carry").hidden && !document.querySelector("#question").hidden },
      { check: "and nothing looks as if it were still replying", fn: () => !/Working…|Thinking…/.test(document.querySelector("#transcript").textContent) },
      { type: ["#input", "and then run the tests"] }, { key: ["#input", "Enter"] },
      { wait: 100, check: "what is sent meanwhile isn't drawn as said: it queues", fn: () => sentOf("message").length === 1 && !document.querySelector("#transcript").textContent.includes("and then run the tests") },
      { run: () => document.querySelector("#question .q-option").click() },
      { type: ["#question .q-other", "and tell me"] },
      { frame: { ...CHATS[0], chat: "c1", busy: false, waiting: true, deciding: true, queued: ["and then run the tests"], questions: [{ question: "Out of usage. How should this chat carry on?", header: "Limit", options: [{ label: "Carry on here at 4:10 PM", description: "by itself" }, { label: "Leave it", description: "nothing more happens" }] }],
        carry_on: { at: TONIGHT, why: "limit" } } },
      { wait: 100, check: "queueing a message leaves what was picked and typed in the form", fn: () => !!document.querySelector("#question .q-option.on") && document.querySelector("#question .q-other").value === "and tell me" },
      { frame: { type: "answered", chat: "c1", answers: null } },
      { frame: { ...CHATS[0], chat: "c1", busy: false, waiting: false, deciding: true, queued: ["and then run the tests"], questions: [], carry_on: { at: TONIGHT, why: "limit" } } },
      { type: ["#input", "one more thing"] }, { key: ["#input", "Enter"] },
      { wait: 100, check: "nor is what is sent while the answer is acted on", fn: () => sentOf("message").length === 2 && !document.querySelector("#transcript").textContent.includes("one more thing") },
      { frame: { ...CHATS[0], chat: "c1", busy: false, waiting: false, questions: [], queued: ["and then run the tests"], goal: { condition: "the tests pass", turn: 3, max: 30 }, carry_on: { at: TONIGHT, why: "limit" } } },
      { frame: { ...CHATS[1], busy: false, waiting: false, carry_on: { at: TONIGHT + 86400, why: "stopped" } } },
      { wait: 200, check: "then the strip over the message box says when and why", fn: () => !document.querySelector("#carry").hidden
        && document.querySelector("#carry-when").textContent === `Carries on at ${clockOf(TONIGHT)}` && document.querySelector("#carry-why").textContent.includes("out of usage") },
      { check: "and each such chat's row says when, in place of its age", fn: () => [...document.querySelectorAll(".chat-item .chat-when")].filter((e) => e.querySelector("svg")).map((e) => e.textContent.includes(clockOf(TONIGHT))).join() === "true,true" },
      { check: "what waits behind it is still there to take back", fn: () => document.querySelector(".queued-wrap").textContent.includes("and then run the tests") },
      { click: "#carry-now" },
      { check: "Go now asks for it at once", fn: () => sentOf("carry_on")[0]?.now === true && sentOf("carry_on")[0].chat === "c1" },
      { click: "#carry-cancel" },
      { check: "Cancel calls it off", fn: () => sentOf("carry_on")[1]?.now === false },
    ] },
    "carry-on-over": { ...base, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, carry_on: { at: Date.now() / 1000 - 5, why: "stopped" } } },
      { wait: 150, check: "one that is due says so", fn: () => document.querySelector("#carry-when").textContent === "Carries on in a moment" && document.querySelector("#carry-why").textContent === "Vision stopped during this reply" },
      { frame: { ...CHATS[0], chat: "c1", busy: false, carry_on: { at: TONIGHT + 9 * 86400, why: "limit" } } },
      { wait: 150, check: "one a week off says the date, not a weekday that reads as this week's", fn: () => document.querySelector("#carry-when").textContent
        === `Carries on at ${new Date((TONIGHT + 9 * 86400) * 1000).toLocaleDateString([], { month: "short", day: "numeric" })} ${clockOf(TONIGHT)}` },
      { frame: { ...CHATS[0], chat: "c1", busy: true, carry_on: { at: TONIGHT, why: "limit" } } },
      { wait: 150, check: "with something sent meanwhile being answered, only Cancel is there to press", fn: () => document.querySelector("#carry-now").hidden && !document.querySelector("#carry-cancel").hidden },
      { frame: { ...CHATS[0], chat: "c1", busy: false, carry_on: null } },
      { wait: 150, check: "and the strip goes once nothing waits", fn: () => document.querySelector("#carry").hidden },
      reply("c6", { text: "", error: "Not sent: this chat was waiting to carry on, and that was called off. Send it again to run it.", handed_back: 2 }),
      { wait: 100, check: "messages handed back are no reply: no dot, no notification", fn: () => unreadRows() === "" && !window.__notified.length },
    ] },

    settings: { ...base, voiceOn: true, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 200, check: "Settings opens on General, its pages down the left", fn: () => !document.querySelector("#settings").hidden
        && document.querySelector(".set-nav-item.on")?.dataset.page === "general" && document.querySelectorAll(".set-nav-item").length >= 8
        && document.querySelector("#settings-card .set-head h2").textContent === "General" },
      { click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "the default model shows", fn: () => document.querySelector(".set-section .chip-btn")?.textContent.includes("Opus 5.5") },
      { click: ".set-nav-item[data-page=voice]" },
      { wait: 150, check: "the voice picker lists voices", fn: () => document.querySelectorAll("#settings select:not(#pick-voice-model) option").length === 2
        && document.querySelector(".set-nav-item.on")?.dataset.page === "voice" },
      { check: "Keep voice loaded sits under the voice switch, on", fn: () => [...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Keep voice loaded"))?.querySelector(".toggle.on") },
      { run: () => { window.__voiceBody = document.querySelector(".set-body"); [...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Keep voice loaded")).querySelector(".toggle").click(); } },
      { wait: 150, check: "switching it off asks the computer to unload the voice", fn: () => window.__http.some((c) => c.path === "voice/warm" && c.body?.on === false) },
      { check: "and the page stays as it is, the switch off, nothing redrawn (no flicker)", fn: () => document.querySelector(".set-body") === window.__voiceBody
        && ![...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Keep voice loaded")).querySelector(".toggle.on") },
      { run: () => { window.__voiceBody.scrollTop = 40; document.querySelector(".set-row .toggle").click(); } },
      { wait: 200, check: "the voice switch redraws the page in one swap, never blank", fn: () => document.querySelectorAll(".set-body").length === 1
        && document.querySelector(".set-body") !== window.__voiceBody && !document.querySelector(".set-row .toggle.on") },
      { run: () => document.querySelector(".set-row .toggle").click() },
      { wait: 200, check: "back on, the rows are back at once", fn: () => document.querySelectorAll("#settings select:not(#pick-voice-model) option").length === 2 },
      { run: () => document.querySelector(".set-close").click() },
      { wait: 50, click: "[data-action=settings]" },
      { wait: 150, check: "it opens again where it was left", fn: () => document.querySelector(".set-nav-item.on")?.dataset.page === "voice" },
    ] },

    // Settings › Voice: the other size of the voice model is downloaded, then used, without the page redrawing.
    voicemodel: { ...base, voiceOn: true, http: {
      "GET voice/model": () => window.__model("1.7b", ""),
      "POST voice/model": (_q, body) => window.__model("1.7b", body.model === "0.6b" ? "0.6b" : ""),
    }, steps: [
      { run: () => { window.__model = (model, fetching, fetched = 0, error = "") => ({ model, fetching, fetched, total: fetching ? 2.5e9 : 0, error, models: [
        { id: "1.7b", name: "1.7B", note: "most natural", here: true, bytes: 4.5e9 }, { id: "0.6b", name: "0.6B", note: "faster, less GPU memory", here: model === "0.6b", bytes: 2.5e9 }] }); } },
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "the size in use is picked", fn: () => document.querySelector("#pick-voice-model")?.value === "1.7b" },
      { run: () => { window.__voiceBody = document.querySelector(".set-body"); const s = document.querySelector("#pick-voice-model"); s.value = "0.6b"; s.dispatchEvent(new Event("change")); } },
      { wait: 150, check: "picking the other asks for it and says it is downloading", fn: () => window.__http.some((c) => c.path === "voice/model" && c.body?.model === "0.6b")
        && document.querySelector(".voice-model .chip-btn")?.textContent === "Stop" },
      { run: () => window.__emit("frame", { type: "voice_model", ...window.__model("1.7b", "0.6b", 1.2e9) }) },
      { wait: 100, check: "a frame says how far it is", fn: () => document.querySelector(".set-body").textContent.includes("1.2 of 2.5 GB") },
      { run: () => window.__emit("frame", { type: "voice_model", ...window.__model("0.6b", "") }) },
      { wait: 100, check: "then it is the one in use, on the same page", fn: () => document.querySelector("#pick-voice-model").value === "0.6b" && !document.querySelector(".voice-model .chip-btn")
        && document.querySelector(".set-body") === window.__voiceBody },
      { run: () => window.__emit("frame", { type: "voice_model", ...window.__model("1.7b", "", 0, "no space left") }) },
      { wait: 100, check: "a failed download says why", fn: () => document.querySelector(".set-body").textContent.includes("no space left") },
      { run: () => window.__emit("frame", { type: "voice_model", ...window.__model("1.7b", "0.6b", 1.2e9) }) },
    ] },

    // Settings › Voice on a computer without it: offered, set up step by step, then heard.
    voicesetup: { ...base, voiceOn: true, http: {
      "GET voice/setup": () => (window.__voiceState ??= { state: "offered", hardware: "RTX 4070 · 12 GB", download: "about 6 GB of packages and 10 GB of speech models", warnings: ["Only 15 GB of disk is free; the voice needs most of that."], model: "1.7b", models: [
        { id: "1.7b", name: "1.7B", note: "most natural", download: "about 6 GB of packages and 10 GB of speech models" },
        { id: "0.6b", name: "0.6B", note: "faster, less GPU memory", download: "about 6 GB of packages and 8 GB of speech models" }] }),
      "POST voice/setup": () => (window.__voiceState = { state: "installing", step: "packages", detail: "", elapsed_s: 0, fetched: 0, error: "" }),
    }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "it names the card, the download and the full disk, and has no switch to flip yet", fn: () => {
        const text = document.querySelector(".set-body").textContent;
        return text.includes("RTX 4070") && text.includes("about 6 GB") && text.includes("15 GB of disk") && !document.querySelector(".set-body .toggle");
      } },
      { run: () => { const s = document.querySelector("#pick-voice-model"); s.value = "0.6b"; s.dispatchEvent(new Event("change")); } },
      { check: "the smaller voice model is a smaller download", fn: () => document.querySelector(".set-body").textContent.includes("8 GB of speech models") },
      { run: () => document.querySelector(".set-body .primary").click() },
      { wait: 100, check: "and is what the setup is asked for", fn: () => window.__http.some((c) => c.path === "voice/setup" && c.body?.model === "0.6b") },
      { wait: 50, check: "the first step runs, with a way to stop", fn: () => document.querySelector(".voice-steps li.now")?.dataset.step === "packages"
        && document.querySelector(".set-row .chip-btn").textContent === "Stop" },
      { run: () => { window.__voiceState = { state: "installing", step: "models", detail: "", elapsed_s: 200, fetched: 3.2e9, error: "" }; window.__emit("frame", { type: "voice_setup", ...window.__voiceState }); } },
      { wait: 100, check: "a frame moves it on, with how much has arrived", fn: () => document.querySelector(".voice-steps li.now").textContent.includes("3.2 GB")
        && document.querySelectorAll(".voice-steps li.done").length === 1 && document.querySelector(".set-note").textContent.startsWith("3:2") },
    ] },
    voicesetupdone: { ...base, voiceOn: true, http: { "GET voice/setup": () => (window.__voiceState ??= { state: "installing", step: "ears", detail: "", elapsed_s: 700, fetched: 9e9, error: "" }) }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "a setup already running shows where it is", fn: () => document.querySelectorAll(".voice-steps li.done").length === 3 },
      { frame: { type: "voice_setup", state: "restarting", step: "ears", detail: "", elapsed_s: 720, fetched: 9e9, error: "" } },
      { wait: 100, check: "every step done, and it says Vision restarts", fn: () => document.querySelectorAll(".voice-steps li.done").length === 4
        && document.querySelector(".set-body").textContent.includes("restarts once every reply") },
      { run: () => { window.__voiceState = { state: "ready" }; } },
      { frame: { type: "hello", name: "studio", read_aloud: true, voice_on: true, voice_setup: true, transcribe: true, version: "0.9.3", protocol: 1, chats: [], projects: [] } },
      { wait: 250, check: "back from the restart, the sound check leads", fn: () => [...document.querySelectorAll(".set-body h3")].map((h) => h.textContent).filter((h) => h !== "Dictation")[0] === "Your voice is ready" && !!document.querySelector(".set-body .toggle") },
      { run: () => document.querySelector(".sound-check button").click() },
      { wait: 900, check: "it spoke, through the page", fn: () => window.__spoken?.[0].startsWith("Hello. This is Vision")
        && !document.querySelector(".set-body").textContent.includes("couldn't be played") },
    ] },
    voicesetupfailed: { ...base, voiceOn: true, http: { "GET voice/setup": { state: "failed", error: "uv is required", hardware: "Apple Silicon", download: "about 1 GB of packages and up to 10 GB of speech models", warnings: [] } }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "a failure says why and can be tried again", fn: () => document.querySelector(".set-note.bad").textContent.includes("uv is required") && document.querySelector(".set-body .primary").textContent === "Try again" },
    ] },
    voicesetupno: { ...base, voiceOn: true, http: { "GET voice/setup": { state: "unavailable", reason: "The voice needs an Apple Silicon Mac or an NVIDIA graphics card to keep up with speech, and this computer has neither." } }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "a computer that can't says why, with no button", fn: () => { const voice = [...document.querySelectorAll(".set-section")].find((s) => s.querySelector("h3").textContent === "Voice"); return voice.textContent.includes("has neither") && !voice.querySelector("button"); } },
    ] },
    voicesetupold: { ...base, voiceOn: true, http: { "GET voice/setup": () => { throw "HTTP 404"; }, "GET voice/model": () => { throw "HTTP 404"; } }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "an older Vision still gets its switch and voices, and no model to pick", fn: () => !document.querySelector("#pick-voice-model") && !!document.querySelector(".set-body .toggle") && document.querySelectorAll("#settings select:not(#pick-voice-model) option").length === 2 },
    ] },

    // Settings › Notifications: a muted kind and quiet hours hold notifications back; the board still moves.
    // Thread frames notify whether or not the window is focused, so they stand in for every kind.
    notifications: { ...base, http: AGENT_HTTP, steps: [
      { wait: 300, click: ".side-row[data-action=agents]" },
      { wait: 200, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=notifications]" },
      { wait: 200, check: "a switch for each kind, all on", fn: () => [...document.querySelectorAll(".set-row[data-kind]")].map((r) => r.dataset.kind).join() === "replies,asks,review,reports"
        && [...document.querySelectorAll(".set-row[data-kind] .toggle")].every((t) => t.classList.contains("on")) },
      { check: "the system's permission shows as allowed", fn: () => document.querySelector(".set-permission")?.textContent === "Allowed" },
      { check: "quiet hours start off, their times greyed", fn: () => document.querySelector(".quiet-from").disabled && document.querySelector(".quiet-to").value === "08:00" },
      { run: () => document.querySelector(".set-row[data-kind=review] .toggle").click() },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], state: "ready_for_review" } } },
      { wait: 300, check: "a muted kind doesn't notify", fn: () => !window.__notified.length },
      { check: "but the board still moves the card", fn: () => document.querySelectorAll(".lane")[0].querySelectorAll(".thread-card").length === 3 },
      { run: () => document.querySelector(".set-row[data-kind=review] .toggle").click() },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[0], state: "working" } } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[0], state: "ready_for_review" } } },
      { wait: 100, check: "switched back on it notifies, with the system's sound", fn: () => window.__notified.length === 1
        && window.__notified[0].title === "Vision desktop app: ready for review" && window.__notified[0].sound === "message-new-instant" },
      { run: () => {
        const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
        const set = (sel, d) => { const i = document.querySelector(sel); i.value = hhmm(d); i.dispatchEvent(new Event("change")); };
        document.querySelector(".quiet-on").click();
        set(".quiet-from", new Date(Date.now() - 3600e3));
        set(".quiet-to", new Date(Date.now() + 3600e3));
      } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[0], state: "working" } } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[0], state: "ready_for_review" } } },
      { wait: 300, check: "quiet hours hold one back", fn: () => window.__notified.length === 1 && !document.querySelector(".quiet-from").disabled },
      { check: "while the badge still counts it", fn: () => document.querySelector("#agents-badge").textContent !== "" && !document.querySelector("#agents-badge").hidden },
      { run: () => { document.querySelector(".quiet-on").click(); [...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Play a sound")).querySelector(".toggle").click(); } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[0], state: "working" } } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[0], state: "ready_for_review" } } },
      { wait: 100, check: "out of quiet hours it notifies again, silently with the sound off", fn: () => window.__notified.length === 2 && !window.__notified[1].sound },
      { click: ".set-test" },
      { wait: 100, check: "Send shows a test notification", fn: () => window.__notified.at(-1)?.body === "Notifications are working." },
      { run: () => document.querySelector(".set-row[data-kind=review] .toggle").click() },
      { check: "the choices are kept", fn: () => { const p = JSON.parse(localStorage.getItem("notifications")); return p.off.join() === "review" && p.sound === false && p.quiet.on === false; } },
      { run: () => { document.querySelector(".quiet-on").click(); document.querySelector(".set-body").scrollTop = 1e4; } },  // for the picture: quiet hours on, the bottom of the page
    ] },
    notifypermission: { ...base, notifyPermission: "default", steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=notifications]" },
      { wait: 200, check: "without the system's permission there's a button to ask", fn: () => document.querySelector(".set-permission")?.tagName === "BUTTON" },
      { click: ".set-permission" },
      { wait: 200, check: "which asks, and then it shows as allowed", fn: () => document.querySelector(".set-permission")?.textContent === "Allowed" },
    ] },

    // Settings › Shortcuts: every key as caps; the dictation keys take a new combination and mic.ts follows.
    shortcuts: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "hello", steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=shortcuts]" },
      { wait: 150, check: "shortcuts are grouped", fn: () => [...document.querySelectorAll(".set-section h3")].map((h) => h.textContent).join() === "Dictation,Window,Chat,Find in chat,Scouts,Editing" },
      { check: "drawn as Linux key caps", fn: () => capsOf("New chat") === "Ctrl N" && capsOf("Send") === "Enter" && capsOf("Stop the reply") === "Ctrl . Esc"
        && [...document.querySelectorAll(".keys-btn .keycap")].map((k) => k.textContent).join(" ") === "Ctrl Shift Space" },
      { check: "the dictation keys aren't changed yet", fn: () => document.querySelector(".keys-reset").hidden },
      { click: ".keys-btn" },
      { wait: 50, check: "a click waits for the new keys", fn: () => document.querySelector(".keys-btn").classList.contains("listening") },
      { run: () => document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true })) },
      { wait: 50, check: "Esc keeps the old ones, and leaves Settings open", fn: () => !document.querySelector(".keys-btn").classList.contains("listening") && !document.querySelector("#settings").hidden },
      { click: ".keys-btn" },
      { run: () => press({ key: "k", code: "KeyK", ctrlKey: true }) },
      { wait: 50, check: "keys already taken are refused", fn: () => document.querySelector(".keys-dictation .set-text .dim").textContent.includes("“Search chats”")
        && document.querySelector(".keys-btn").classList.contains("listening") },
      { run: () => press({ key: "d", code: "KeyD" }) },
      { wait: 50, check: "so is a key without a modifier", fn: () => document.querySelector(".keys-dictation .set-text .dim").textContent.startsWith("Hold Ctrl") },
      { run: () => { press({ key: "Control", code: "ControlLeft", ctrlKey: true }); press({ key: "Alt", code: "AltLeft", ctrlKey: true, altKey: true }); press({ key: "d", code: "KeyD", ctrlKey: true, altKey: true }); } },
      { wait: 50, check: "a free combination is taken and kept", fn: () => localStorage.getItem("dictation-keys") === "Mod+Alt+KeyD"
        && [...document.querySelectorAll(".keys-btn .keycap")].map((k) => k.textContent).join(" ") === "Ctrl Alt D" && !document.querySelector(".keys-reset").hidden },
      { run: () => document.querySelector(".set-close").click() },
      { wait: 50, check: "the mic's tooltip names the new keys", fn: () => mic().title.includes("(Ctrl+Alt+D)") },
      { run: () => press({ key: " ", code: "Space", ctrlKey: true, shiftKey: true }) },
      { wait: 300, check: "the old keys no longer dictate", fn: () => !mic().classList.contains("live") },
      { run: () => press({ key: "d", code: "KeyD", ctrlKey: true, altKey: true }) },
      { wait: 600, check: "the new ones do", fn: () => mic().classList.contains("live") },
      { run: () => window.dispatchEvent(new KeyboardEvent("keyup", { key: "d", code: "KeyD", ctrlKey: true, altKey: true, bubbles: true })) },
      { wait: 500, check: "and letting go of them transcribes", fn: () => window.__transcribed.length === 1 && !mic().classList.contains("live") },
      { click: "[data-action=settings]" },
      { wait: 150, click: ".keys-reset" },
      { wait: 50, check: "Reset puts the keys back", fn: () => localStorage.getItem("dictation-keys") === null && document.querySelector(".keys-reset").hidden
        && mic().title.includes("(Ctrl+Shift+Space)") },
    ] },
    shortcutsmac: { ...base, os: "macos", steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=shortcuts]" },
      { wait: 150, check: "on a Mac the caps say ⌘ and ⇧, and Return", fn: () => capsOf("New scout") === "⌘ ⇧ N" && capsOf("Send") === "Return"
        && [...document.querySelectorAll(".keys-btn .keycap")].map((k) => k.textContent).join(" ") === "⌘ ⇧ Space" },
    ] },

    permissions: { ...base, http: PERMISSIONS_HTTP(), steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=permissions]" },
      { wait: 200, check: "the rules show in words over the rule itself, in their lists", fn: () => {
        const row = document.querySelector("[data-kind=ask] .perm-row[data-rule='Bash(git push:*)']");
        return row?.querySelector(".perm-label").textContent === "Run commands starting with git push"
          && row.querySelector(".segmented .on")?.textContent === "Ask"
          && document.querySelectorAll("[data-kind=deny] .perm-row").length === 4;
      } },
      { check: "Vision's own defaults are marked", fn: () => !!document.querySelector("[data-kind=deny] .perm-row[data-rule='Bash(sudo:*)'] .perm-tag") },
      { check: "a file rule reads as one", fn: () => document.querySelector(".perm-row[data-rule='Write(docs/**)'] .perm-label")?.textContent === "Create or overwrite files matching docs/**" },
      { check: "Claude Code's own rules are shown read only, with where they live", fn: () => document.querySelectorAll(".perm-claude .perm-row.readonly").length === 2
        && !document.querySelector(".perm-claude .segmented") && document.querySelector(".perm-claude .perm-hint code")?.textContent === "~/.claude/settings.json" },
      { check: "it says which brains only get them as instructions", fn: () => [...document.querySelectorAll(".perm-who")].some((r) => r.textContent.startsWith("Codex")) },
      { check: "scouts' defaults follow Wait for review until set, and say what that means", fn: () => document.querySelector(".perm-scouts [data-action=land] .segmented .on")?.textContent === "Default"
        && document.querySelector(".perm-scouts [data-action=land] .dim")?.textContent === "By default it leaves this to you when it waits for review, and does this when it doesn't."
        && document.querySelector(".perm-scouts [data-action=publish] .dim")?.textContent === "By default it does this." },
    ] },

    permissionsedit: { ...base, http: PERMISSIONS_HTTP(), steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=permissions]" },
      { wait: 200, type: [".perm-input", "npm publish"] },
      { wait: 50, check: "a typed command becomes a rule, previewed", fn: () => document.querySelector(".perm-preview code")?.textContent === "Bash(npm publish:*)" },
      { run: () => document.querySelector(".perm-add .segmented button:nth-child(3)").click() },
      { run: () => document.querySelector(".perm-add-btn").click() },
      { wait: 150, check: "Add sends the whole list with it", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "permissions"
        && r.body?.deny?.at(-1) === "Bash(npm publish:*)") && !!document.querySelector("[data-kind=deny] .perm-row[data-rule='Bash(npm publish:*)']") },
      { run: () => [...document.querySelector(".perm-row[data-rule='Edit(.env)'] .segmented").children].find((b) => b.textContent === "Never").click() },
      { wait: 150, check: "the picker moves a rule to another list", fn: () => !!document.querySelector("[data-kind=deny] .perm-row[data-rule='Edit(.env)']")
        && !document.querySelector("[data-kind=ask] .perm-row[data-rule='Edit(.env)']") },
      { run: () => document.querySelector(".perm-row[data-rule='Write(docs/**)'] .perm-remove").click() },
      { wait: 150, check: "and the cross takes one away", fn: () => !document.querySelector(".perm-row[data-rule='Write(docs/**)']")
        && document.querySelector("[data-kind=allow] .perm-empty")?.textContent === "No exceptions." },
      { run: () => [...document.querySelector(".perm-scouts [data-action=publish] .segmented").children].find((b) => b.textContent === "Leaves it to me").click() },
      { wait: 150, check: "a scouts' default can be set for every scout", fn: () => window.__http.some((r) => r.body?.scouts?.publish === "asks")
        && document.querySelector(".perm-scouts [data-action=publish] .segmented .on")?.textContent === "Leaves it to me" },
      { type: [".perm-input", "Bash(git push:*)"] },
      { run: () => document.querySelector(".perm-add .segmented button:nth-child(1)").click() },
      { run: () => document.querySelector(".perm-add-btn").click() },
      { wait: 150, check: "adding a rule that's in another list moves it", fn: () => !!document.querySelector("[data-kind=allow] .perm-row[data-rule='Bash(git push:*)']")
        && !document.querySelector("[data-kind=ask] .perm-row[data-rule='Bash(git push:*)']") },
      { type: [".perm-input", "Edit(.env"] },
      { run: () => document.querySelector(".perm-add-btn").click() },
      { wait: 150, check: "a rule the computer refuses says why and nothing changes", fn: () => document.querySelector("#toast").textContent.includes("isn't a rule")
        && !document.querySelector(".perm-row[data-rule='Edit(.env']") },
      { run: () => { document.querySelector("#toast").hidden = true; document.querySelector(".perm-add").scrollIntoView({ block: "start" }); } },
    ] },

    memory: { ...base, http: MEMORY_HTTP, steps: [
      ...memoryPage,
      { wait: 200, check: "Memory lists the profile's facts with their dates", fn: () => memText().length === 4 && memText()[0].startsWith("The user's name is Ishaan")
        && document.querySelector(".mem-fact .mem-date")?.textContent.length > 0 },
      { check: "and the areas, each with what it covers and how many facts", fn: () => [...document.querySelectorAll(".mem-topic")].map((r) => r.querySelector(".mem-topic-title").textContent + "/" + r.querySelector(":scope > .dim").textContent).join()
        === "Homelab/3 facts,iPhone app/1 fact,Travel/0 facts" && document.querySelector(".mem-topic .dim")?.textContent === "The servers at home and what runs where" },
      { click: ".mem-fact:nth-child(2) .mem-text" },
      { wait: 80, check: "clicking a fact opens it for editing, holding its words", fn: () => memEditor()?.value === "Prefers short replies and plain sentences, no exclamation marks" },
      { run: () => { memEditor().value = "Prefers short replies"; } },
      { key: [".mem-edit", "Enter"] },
      { wait: 150, check: "Return rewords it in place", fn: () => window.__http.some((r) => r.path === "memory/edit" && r.body.line === "- 2026-05-02: Prefers short replies and plain sentences, no exclamation marks"
        && r.body.text === "Prefers short replies" && r.body.topic === "") && memText()[1] === "Prefers short replies" && !memEditor() },
      { click: ".mem-fact:nth-child(3) .mem-act[title=Edit]" },
      { wait: 80, run: () => { memEditor().value = "something else"; } },
      { key: [".mem-edit", "Escape"] },
      { wait: 80, check: "Escape puts it back without saving, and leaves Settings open", fn: () => !memEditor() && memText()[2] === "Runs Fedora on spike, a desktop with an RTX 3070"
        && window.__http.filter((r) => r.path === "memory/edit").length === 1 && !document.querySelector("#settings").hidden },
      { click: ".mem-fact:nth-child(4) .mem-forget" },
      { wait: 150, check: "the bin forgets a fact", fn: () => window.__http.some((r) => r.path === "memory/forget" && r.body.line === "- 2025-11-08: Doesn't drink coffee after 2 pm") && memText().length === 3 },
      { click: ".mem-add" },
      { wait: 80, run: () => { memEditor().value = "Has a cat called Miso"; } },
      { key: [".mem-edit", "Enter"] },
      { wait: 200, check: "Add a fact saves to the profile and opens a box for the next", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "memory" && r.body.fact === "Has a cat called Miso" && r.body.topic === "")
        && memText().includes("Has a cat called Miso") && memEditor()?.value === "" },
      { run: () => memEditor().blur() },
      { wait: 100, check: "an empty box closes when left", fn: () => !memEditor() && !!document.querySelector(".mem-add") },
      { click: ".mem-fact:nth-child(1) .mem-text" },
    ] },
    memorytopic: { ...base, http: MEMORY_HTTP, steps: [
      ...memoryPage,
      { wait: 200, click: ".mem-topic[data-topic=homelab]" },
      { wait: 150, check: "an area opens on its own facts, under its name and what it covers", fn: () => document.querySelector(".mem-head h3")?.textContent === "Homelab"
        && memText().join() === "tank runs Ollama and Frigate,Backups go to the NAS nightly at 03:00,laputa is the Proxmox host" },
      { click: ".mem-fact:nth-child(1) .mem-text" },
      { wait: 80, run: () => { memEditor().value = "tank runs Ollama, Frigate and Home Assistant"; memEditor().blur(); } },
      { wait: 150, check: "clicking away saves an edit, in that area's file", fn: () => window.__http.some((r) => r.path === "memory/edit" && r.body.topic === "homelab") && memText()[0] === "tank runs Ollama, Frigate and Home Assistant" },
      { click: ".mem-add" },
      { wait: 80, run: () => { memEditor().value = "kanade is a Raspberry Pi"; } },
      { key: [".mem-edit", "Enter"] },
      { wait: 200, check: "a new fact goes into the open area", fn: () => window.__http.some((r) => r.path === "memory" && r.body?.topic === "homelab") && MEMORY.homelab.facts.length === 4 },
      { key: [".mem-edit", "Escape"] },
      { wait: 100, click: ".mem-back" },
      { wait: 150, check: "Back returns to the list, its count up to date", fn: () => document.querySelector(".mem-topic[data-topic=homelab] > .dim")?.textContent === "4 facts" },
      { click: ".mem-topic[data-topic=travel]" },
      { wait: 150, check: "an empty area says so", fn: () => document.querySelector(".mem-none")?.textContent === "Nothing here yet." },
      { click: ".mem-back" },
      { wait: 150, click: ".mem-topic[data-topic=homelab]" },
    ] },
    memorysearch: { ...base, http: MEMORY_HTTP, steps: [
      ...memoryPage,
      { wait: 200, type: [".mem-search input", "the"] },
      { wait: 350, check: "the search looks through every file, saying where each fact is", fn: () => [...document.querySelectorAll(".mem-fact .mem-file")].map((b) => b.textContent).join() === "Profile,Homelab,Homelab"
        && window.__http.some((r) => r.path === "memory" && r.query?.q === "the") },
      { type: [".mem-search input", "zebra"] },
      { wait: 350, check: "and says when nothing matches", fn: () => document.querySelector(".mem-empty")?.textContent === "Nothing in memory mentions “zebra”." },
      { type: [".mem-search input", "nas"] },
      { wait: 350, click: ".mem-fact .mem-text" },
      { wait: 80, run: () => { memEditor().value = "Backups go to the NAS nightly at 02:00"; } },
      { key: [".mem-edit", "Enter"] },
      { wait: 200, check: "a hit can be edited where it is found", fn: () => MEMORY.homelab.facts[1] === "- 2026-07-12: Backups go to the NAS nightly at 02:00" && memText()[0] === "Backups go to the NAS nightly at 02:00" },
      { click: ".mem-file" },
      { wait: 200, check: "and its file opened, which clears the search", fn: () => document.querySelector(".mem-head h3")?.textContent === "Homelab" && document.querySelector(".mem-search input").value === "" },
      { type: [".mem-search input", "o"] },
    ] },

    agents: { ...base, http: AGENT_HTTP, asleep: [{ from: now - 9 * 3600, to: now - 2 * 3600 }], steps: [
      { wait: 300, click: ".side-row[data-action=agents]" },
      { wait: 200, check: "the board's columns each carry their colour", fn: () => [...document.querySelectorAll(".lane")].map((l) => [...l.classList].find((c) => c.startsWith("tone-")) ?? "wide").join() === "tone-ready,tone-busy,tone-idle,wide" },
      { wait: 200, check: "the board groups threads by where they stand", fn: () => [...document.querySelectorAll(".lane-head h3")].map((h) => h.textContent).join(",") === "Ready for review,Working,Idle,Coming up" },
      { check: "the sidebar badge counts the work to review", fn: () => document.querySelector("#agents-badge").textContent === "2" },
      { check: "a recent sleep is explained", fn: () => !!document.querySelector(".sleep-banner") },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], state: "ready_for_review", last_result: { status: "completed", summary: "Tests added." } } } },
      { wait: 100, check: "a thread frame moves its card", fn: () => document.querySelectorAll(".lane")[0].querySelectorAll(".thread-card").length === 3 },
      { check: "finishing notifies", fn: () => window.__notified.some((n) => n.title === "Vision desktop app: ready for review") },
      { check: "the tray says what the agents are up to, with the same count", fn: () => window.__tray === "3 to review · 1 working" },
    ] },

    thread: { ...base, http: AGENT_HTTP, steps: [
      { wait: 300, click: ".side-row[data-action=agents]" },
      { wait: 200, run: () => document.querySelectorAll(".thread-card")[1].click() },
      { wait: 200, check: "a card opens the thread page", fn: () => !!document.querySelector(".thread-page h2") },
      { check: "its conversation loads", fn: () => !!document.querySelector(".thread-request") },
      { check: "a finished thread offers Merge", fn: () => [...document.querySelectorAll(".thread-result button")].some((b) => b.textContent === "Merge") },
      { run: () => document.querySelector(".thread-result summary").click() },
      { wait: 150, run: () => { const f = document.querySelector(".change-file"); f.open = true; f.dispatchEvent(new Event("toggle")); } },
      { wait: 150, check: "a changed file opens as a patch", fn: () => !!document.querySelector(".patch .diff-row.add") },
      { run: () => { document.querySelector(".thread-result details").open = false; } },
    ] },

    firstrungit: { ...base, unpaired: true, offerGit: true, steps: [
      { wait: 200, check: "Git is offered, ticked", fn: () => document.querySelector(".setup-git input")?.checked === true },
    ] },
    firstrungitgo: { ...base, unpaired: true, offerGit: true, failAt: "install", steps: [
      { wait: 200, run: () => document.querySelector(".setup-card .primary").click() },
      { wait: 500, check: "Git is installed with Vision", fn: () => window.__setupRuns?.[0]?.join() === "install,git" },
    ] },
    firstrun: { ...base, unpaired: true, steps: [
      { wait: 300, check: "a computer without Vision gets the welcome page", fn: () => document.querySelector("#setup h1")?.textContent === "Welcome to Vision" },
    ] },

    install: { ...base, unpaired: true, providers: PROVIDERS(), steps: [
      { wait: 300, click: "#setup .primary.big" },
      { wait: 80, check: "installing shows its steps", fn: () => document.querySelectorAll(".setup-steps li").length === 3 },
      { run: () => { document.querySelector(".setup-log").open = true; } },
    ] },

    installfail: { ...base, unpaired: true, failAt: "install", steps: [
      { wait: 300, click: "#setup .primary.big" },
      { wait: 800, check: "a failed install says so and offers to try again", fn: () => !!document.querySelector(".setup-card .reply-error:not([hidden])") && [...document.querySelectorAll(".setup-card .primary")].some((b) => b.textContent === "Try again") },
    ] },

    subscriptions: { ...base, unpaired: true, providers: PROVIDERS(), steps: [
      { wait: 300, click: "#setup .primary.big" },
      { wait: 1500, check: "once running, it asks for a subscription", fn: () => document.querySelectorAll(".sub").length === 3 },
      { check: "and it's connected underneath", fn: () => !document.querySelector("#app").hidden },
      { run: () => [...document.querySelectorAll(".sub .chip-btn")].find((b) => b.textContent === "Sign in").click() },
      { wait: 400, check: "signing in turns the row ready", fn: () => document.querySelectorAll(".sub.ready").length === 2 },
    ] },

    update: { ...base, update: "vision upgrade", steps: [
      { wait: 300, check: "a newer Vision gets a notice with Update", fn: () => document.querySelector("#notice .chip-btn")?.textContent === "Update" },
    ] },

    appupdate: { ...base, appUpdate: "0.2.0", steps: [
      { wait: 400, check: "a newer app shows in the sidebar", fn: () => document.querySelector("#app-update:not([hidden]) .app-update-act")?.textContent === "Restart to update" },
    ] },

    appupdatepkg: { ...base, appUpdate: "0.2.0", installKind: "package", steps: [
      { wait: 400, check: "an rpm or deb install is sent to the download", fn: () => document.querySelector("#app-update .app-update-act")?.textContent === "Download" },
    ] },

    oldserver: { ...base, protocol: 0, steps: [
      { wait: 300, check: "an older Vision is called out", fn: () => document.querySelector("#notice.urgent") !== null },
    ] },

    about: { ...base, update: "vision upgrade", appUpdate: "0.2.0", steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=about]" },
      { wait: 150, check: "About shows both versions and the computer", fn: () => document.querySelector(".set-body").textContent.includes("Vision desktop 0.1.0")
        && document.querySelector(".set-body").textContent.includes("Vision 0.9.3")
        && [...document.querySelectorAll(".set-section h3")].map((h) => h.textContent).join("|") === "This app|Vision on this computer|Links" },
      { run: () => buttonIn("Vision desktop", "Check for updates").click() },
      { wait: 150, check: "Check for updates finds the new app", fn: () => rowOf("Vision desktop").textContent.includes("Vision desktop 0.2.0 is out.") && buttonIn("Vision desktop", "Restart to update") },
      { check: "a newer Vision here can be upgraded from the app", fn: () => buttonIn("Vision 0.9.3", "Upgrade Vision") !== undefined },
      { run: () => buttonIn("Vision 0.9.3", "Upgrade Vision").click() },
      { wait: 400, check: "which runs vision upgrade and says what happens next", fn: () => rowOf("Vision 0.9.3").textContent.includes("Vision restarts once every reply has finished")
        && document.querySelector("#notice").hidden },
      { check: "and the links open GitHub", fn: () => rowOf("Release notes").querySelector("button")?.textContent === "Open" && rowOf("Guide") !== undefined },
    ] },

    aboutcheckout: { ...base, update: "cd ~/code/vision && git pull", installKind: "dev", steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=about]" },
      { wait: 150, check: "a development build says updates come with releases", fn: () => rowOf("Vision desktop").textContent.includes("Updates come with releases")
        && !rowOf("Vision desktop").querySelector("button") },
      { check: "a Vision run from a checkout shows the command instead of a button", fn: () => document.querySelector(".set-command code")?.textContent === "cd ~/code/vision && git pull"
        && !buttonIn("Vision 0.9.3", "Upgrade Vision") },
    ] },

    aboutcurrent: { ...base, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=about]" },
      { wait: 150, run: () => buttonIn("Vision desktop", "Check for updates").click() },
      { wait: 150, check: "with nothing newer it says so", fn: () => rowOf("Vision desktop").textContent.includes("This is the newest version.")
        && rowOf("Vision 0.9.3").textContent.includes("Up to date.") && !document.querySelector(".set-command") },
    ] },

    // The provider CLIs under About: Claude Code updates (and is done by the second look), Codex is current,
    // Grok's last update failed.
    aboutclis: { ...base, http: {
      "GET clis": () => {
        const asked = window.__http.some((r) => r.path === "clis/update");
        window.__looks = asked ? (window.__looks ?? 0) + 1 : 0;
        const updating = window.__looks === 1, done = window.__looks > 1;
        return { clis: [
          { provider: "claude", label: "Claude Code", version: updating ? null : done ? "2.2.0" : "2.1.0", latest: updating || done ? null : "2.2.0", known: !updating, updating, failed: "" },
          { provider: "codex", label: "Codex", version: "0.155.1", latest: null, known: true, updating: false, failed: "" },
          { provider: "grok", label: "Grok CLI", version: "1.0.34", latest: "1.0.36", known: true, updating: false, failed: "no permission to replace grok" },
        ] };
      },
      "POST clis/update": { ok: true },
    }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=about]" },
      { wait: 200, check: "a newer CLI offers its update, a current one doesn't", fn: () => rowOf("Claude Code").textContent.includes("2.2.0 is out.")
        && buttonIn("Claude Code", "Update") && rowOf("Codex").textContent.includes("Up to date.") && !rowOf("Codex").querySelector("button") },
      { check: "a failed one says why and can be tried again", fn: () => rowOf("Grok CLI").textContent.includes("no permission") && buttonIn("Grok CLI", "Try again") },
      { run: () => buttonIn("Claude Code", "Update").click() },
      { wait: 100, check: "updating shows on its row", fn: () => buttonIn("Claude Code", "Updating…")?.disabled },
      { check: "which asked for that CLI alone", fn: () => JSON.stringify(window.__http.filter((r) => r.path === "clis/update").map((r) => r.body)) === '[{"provider":"claude"}]' },
      { wait: 2200, check: "and then the new version", fn: () => rowOf("Claude Code").textContent.includes("Claude Code 2.2.0") && !rowOf("Claude Code").querySelector("button") },
    ] },

    connect: { ...base, steps: [{ wait: 300, click: "#computer" }] },

    // Scouts (scouts.ts, buddy.ts)
    buddies: { ...base, steps: [
      { wait: 300, run: () => {
        const moods = ["asleep", "waking", "curious", "focused", "found_it", "proud", "worried", "out_cold"];
        const grid = document.createElement("div");
        grid.id = "buddy-grid";
        grid.style.cssText = "position:fixed;inset:0;z-index:50;background:var(--bg);display:grid;grid-template-columns:repeat(10,1fr);gap:18px 6px;padding:40px 30px;align-content:start;color:var(--text);font-size:11px;text-align:center";
        for (const [trait, hue] of [["antenna", 205], ["sprout", 32], ["ears", 268], ["curl", 140]]) for (const mood of moods) {
          const cell = document.createElement("div");
          cell.append(window.__buddy({ hue, trait }, mood, 84, { still: true }), Object.assign(document.createElement("div"), { textContent: mood.replace("_", " ") }));
          grid.append(cell);
        }
        for (const mood of moods) grid.append(window.__buddy({ hue: 340, trait: "antenna" }, mood, 26, { still: true }));
        document.body.append(grid);
      } },
      { wait: 200, check: "every mood draws for every trait", fn: () => document.querySelectorAll("#buddy-grid .buddy svg").length === 40 },
      { check: "each has a body and a face", fn: () => [...document.querySelectorAll("#buddy-grid .buddy svg")].every((s) => s.querySelector("path[fill^='url(']") && s.querySelector(".gaze")) },
      { check: "small ones leave the props off", fn: () => [...document.querySelectorAll("#buddy-grid > .buddy")].every((b) => !b.innerHTML.includes("#ffd76a") && !b.innerHTML.includes("<text")) },
    ] },

    scouts: { ...base, http: SCOUT_HTTP, steps: [
      { wait: 300, check: "a scout can work and have reviews at once", fn: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Atlas"))?.querySelector(".scout-line").textContent === "Working · 2 to review" },
      { check: "the sidebar leads with each scout's task, its name beneath", fn: () => { const x = [...document.querySelectorAll(".chat-item.scout")].find((s) => s.querySelector(".scout-who-name").textContent === "Wren"); return x?.querySelector(".chat-name").textContent === "Inbox and calendar"; } },
      { wait: 300, check: "the sidebar lists scouts with what they're doing", fn: () => [...document.querySelectorAll(".chat-item.scout .scout-line")].some((x) => x.textContent.endsWith("2 to review")) },
      { check: "a scout's own chat isn't listed with the chats", fn: () => ![...document.querySelectorAll(".chat-item:not(.scout) .chat-name")].some((n) => n.textContent === "Vision desktop app") },
      { check: "the Scouts heading adds up what each scout's row says", fn: () => document.querySelector(".scouts-head .needs-link")?.textContent === "2 to review" && [...document.querySelectorAll(".chat-item.scout .scout-line")].filter((x) => x.textContent.endsWith("2 to review")).length === 1 },
      openAtlas,
      { wait: 300, check: "a scout's page is headed by its task, with its name and goal beneath", fn: () => document.querySelector(".scout-titles .scout-name")?.textContent === "Vision desktop app" && document.querySelector(".scout-goal").textContent.startsWith("Atlas · Working · 2 to review · Keep") && document.querySelector(".scout-leash")?.hidden && !!document.querySelector(".scout-goal")?.textContent },
      { check: "the chat has the page to itself", fn: () => !document.querySelector("#main ~ aside, .thread-panel") },
      { check: "elapsed time and token tooltip", fn: () => /^4m/.test(document.querySelector(".running-spent").textContent) && document.querySelector(".running-spent").title.includes("tokens") },
      { check: "a scheduled run is a quiet line and an ordinary reply, with no report card", fn: () => [...document.querySelectorAll("#transcript .note-text")].some((n) => n.textContent === "Scheduled run") && !document.querySelector("[class*=report], [class*=checkin]") },
      { check: "its settings stay off the page", fn: () => !document.querySelector("#main .ask-row, #main .fact-add") },
      { check: "the composer speaks to the scout", fn: () => document.querySelector("#input").placeholder === "Ask about it, or say what to change…" },
      { frame: { type: "activity", project: "p1", event: { at: now, kind: "finished", text: "“Write the Agents board tests” finished: 12 scenes pass" } } },
      { wait: 100, check: "a finished thread makes the buddy cheer", fn: () => document.querySelector(".scout-head .buddy")?.dataset.mood === "found_it" },
    ] },

    pendingreview: { ...base, http: { ...SCOUT_HTTP, "GET projects/p1/threads": [PULL, THREADS.p1[0]],
      "POST projects/p1/threads/t-review/land": () => new Promise(() => {}),
      ["POST projects/p1/threads/" + THREADS.p1[0].id + "/resolve"]: () => new Promise(() => {}),
    }, steps: [
      openAtlas,
      { wait: 300, click: ".review-card .land" },
      { click: ".review-close" },
      { wait: 100, check: "both operations show progress immediately", fn: () =>
        document.querySelectorAll(".review-card .state.running").length === 2 &&
        ["Merging", "Closing"].every(word => document.querySelector(".running-list").textContent.includes(word)) &&
        !document.querySelector(".review-actions button") },
      { click: ".review-title" },
      { check: "detail shares the pending state", fn: () => !!document.querySelector(".thread-actions .state.running") && !document.querySelector(".thread-result .land") },
      { click: ".thread-back" },
    ] },

    review: { ...base, http: { ...SCOUT_HTTP, "GET projects/p1/threads": [THREADS.p1[0], PULL, THREADS.p1[2]],
      "POST projects/p1/threads/t-review/land": () => { if (!window.__tried) { window.__tried = true; throw "not landed: it conflicts with master: tell the thread to merge master into its branch and resolve them"; } return { ...PULL, state: "resolved", landed: now }; } }, steps: [
      openAtlas,
      { wait: 300, check: "finished work waits in the chat, over what's still running", fn: () => [...document.querySelectorAll("#dock .running-list .review-title")].map((x) => x.textContent).join("|") === "Add notifications for finished replies|Choose a tray icon style" && !!document.querySelector("#dock > .running-threads") },
      { check: "only work with a branch can be merged", fn: () => [...document.querySelectorAll(".review-card")].map((c) => c.querySelector(".land")?.textContent ?? "").join("|") === "Merge|" },
      { check: "it links its pull request", fn: () => document.querySelector(".review-actions a").textContent === "PR #176" && document.querySelector(".review-actions a").href.endsWith("/vision/pull/176") },
      { check: "the composer invites a question or a change", fn: () => document.querySelector("#input").placeholder === "Ask about it, or say what to change…" },
      { type: ["#input", "Does this also cover questions?"] },
      { run: () => document.querySelector(".review-title").click() },
      { wait: 100, check: "its details open in the thread, and what's being typed stays", fn: () => !!document.querySelector(".thread-page .thread-result") && document.querySelector("#input").value === "Does this also cover questions?" },
      { click: ".thread-back" },
      { run: () => document.querySelector(".review-card .land").click() },
      { wait: 150, check: "a merge that didn't go through says why, and can be tried again", fn: () => document.querySelector(".review-error")?.textContent.includes("conflicts with master") && !document.querySelector(".review-card .land").disabled },
      { run: () => document.querySelector(".review-card .land").click() },
      { wait: 150, check: "Merge sends it and the card leaves", fn: () => window.__http.filter((r) => r.path === "projects/p1/threads/t-review/land").length === 2 && document.querySelectorAll(".review-card").length === 1 },
      { frame: { type: "thread", project: "p1", thread: PULL } },
      { frame: { type: "thread", project: "p1", thread: { ...PULL, state: "working", activity: "" } } },
      { wait: 100, check: "told to change something, it goes back to running", fn: () => document.querySelectorAll(".review-card").length === 1 && document.querySelectorAll(".running-row").length === 2 },
      { frame: { type: "thread", project: "p1", thread: PULL } },
    ] },

    // Hold the reconnect's list until a card has been closed and a new thread has started.
    scoutrefresh: { ...base, http: { ...SCOUT_HTTP,
      "GET projects/p1/threads": () => new Promise((resolve) => { window.__threads = resolve; }),
      "POST projects/p1/threads/t-review/resolve": { ...PULL, state: "resolved", updated: now },
    }, steps: [
      openAtlas,
      { frame: { type: "thread", project: "p1", thread: PULL } },
      { click: ".review-card .review-close" },
      { check: "Close puts the work away", fn: () => !document.querySelector(".review-card") },
      { frame: { type: "thread", project: "p1", thread: THREADS.p1[2] } },
      { frame: { type: "project", project: { ...PROJECTS[1], status: "archived" } } },
      { run: () => window.__threads([PULL, THREADS.p1[0]]) },
      { check: "the list fills in other work without bringing Merge back", fn: () => document.querySelector(".review-title")?.textContent === THREADS.p1[0].title && !document.querySelector(".review-card .land") },
      { check: "the new thread stays and the retired scout's work is gone", fn: () => document.querySelector(".running-title")?.textContent === THREADS.p1[2].title && window.__tray === "1 to review · 1 working" },
    ] },

    agentrefresh: { ...base, http: { ...SCOUT_HTTP,
      "GET projects/p1/threads": () => window.__threads ? [PULL] : new Promise((resolve) => { window.__threads = resolve; }),
      "GET scheduled": () => window.__scheduled ? AGENT_HTTP["GET scheduled"] : new Promise((resolve) => { window.__scheduled = resolve; }),
    }, steps: [
      { click: ".side-row[data-action=agents]" },
      { check: "opening the board loads a newer list", fn: () => window.__tray === "1 to review · 1 working" },
      { run: () => { window.__threads([]); window.__scheduled([]); } },
      { check: "the earlier list arriving last cannot clear the card", fn: () => document.querySelector(".tone-ready .thread-title")?.textContent === PULL.title },
      { frame: { type: "thread", project: "p2", thread: THREADS.p2[0] } },
      { check: "the board still shows the newer schedule on redraw", fn: () => document.querySelectorAll(".sched-row").length === 3 },
      { run: () => {
        const routes = window.SCENES.agentrefresh.http;
        routes["GET projects/p1/threads"] = () => { throw new Error("offline"); };
        routes["GET projects/p2/threads"] = [];
      } },
      { click: ".side-row[data-action=agents]" },
      { check: "a failed fetch keeps its cards while a successful empty list clears its own", fn: () => window.__tray === "1 to review" && document.querySelectorAll(".thread-card").length === 1 },
    ] },

    backups: { ...base, http: { ...SCOUT_HTTP,
      "GET defaults": { tabs: [{ tab: "GPT", models: [{ id: "gpt-5.4", label: "5.4" }] }] },
      "GET scout-backups": { models: "" },
      "POST scout-backups": { models: "gpt-5.4" },
    }, steps: [
      openAtlas,
      { wait: 200, click: '.scout-head .icon-btn[title="More"]' },
      { wait: 80, run: () => [...document.querySelectorAll("#popover .menu-item")].find(b => b.textContent === "Edit scout").click() },
      { wait: 100, run: () => [...document.querySelectorAll("summary")].find(b => b.textContent === "Backup models").click() },
      { wait: 150, run: () => {
        const [shared, local] = document.querySelectorAll(".model-choice");
        shared.value = "gpt-5.4";
        shared.dispatchEvent(new Event("change"));
        local.value = "off";
        local.dispatchEvent(new Event("change"));
      } },
      { click: ".scout-foot .primary" },
      { wait: 100, check: "shared backup and per-scout opt-out are saved", fn: () =>
        window.__http.some(r => r.path === "scout-backups" && r.body?.models === "gpt-5.4") &&
        window.__http.some(r => r.path === "projects" && r.body?.settings?.scout_backups === "off") },
    ] },

    automatic: { ...base, http: SCOUT_HTTP, steps: [
      openAtlas,
      { frame: { type: "project", project: { ...PROJECTS[0], leash: "autonomous", rules: [] } } },
      { wait: 150, check: "automatic landing leaves no merge action", fn: () => !!document.querySelector(".review-card") && !document.querySelector(".review-card .land") },
      { click: ".review-title" },
      { check: "automatic thread detail has no merge action", fn: () => !!document.querySelector(".thread-page") && !document.querySelector(".thread-page .land") },
    ] },

    threadlive: { ...base, http: { ...SCOUT_HTTP,
      "POST projects/p1/threads/t-work/message": THREADS.p1[2],
    }, steps: [
      openAtlas,
      { wait: 300, click: ".running-threads summary" },
      { click: ".running-open" },
      { run: () => {
        const input = document.querySelector(".thread-compose textarea");
        input.value = "Check the light theme too.";
        input.form.requestSubmit();
      } },
      { wait: 150, check: "the message goes directly to this thread", fn: () => window.__http.some(r => r.path === "projects/p1/threads/t-work/message" && r.body.text === "Check the light theme too.") },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], steps: ["inspecting the workspace", "delegating to a subagent", "running tests"], activity: "running tests" } } },
      { wait: 100, check: "helpers stay folded inside the thread", fn: () => document.querySelector(".thread-progress details:not([open])")?.textContent.includes("subagent") },
    ] },

    running: { ...base, http: SCOUT_HTTP, steps: [
      openAtlas,
      { wait: 300, check: "a running thread stays above the composer, and finished ones don't", fn: () => [...document.querySelectorAll(".running-row")].map((r) => r.querySelector(".running-title").textContent).join() === "Write the Agents board tests" && !!document.querySelector("#dock > .running-threads") },
      { check: "it says what the thread is doing", fn: () => document.querySelector(".running-doing").textContent === "Running npm run shots…" },
      { run: () => { window.__row = document.querySelector(".running-row"); } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], activity: "reading scenes.js" } } },
      { wait: 100, check: "news changes its words in place", fn: () => document.querySelector(".running-row") === window.__row && window.__row.textContent.includes("Reading scenes.js") },
      { check: "the list opens by default", fn: () => document.querySelector(".running-threads").open },
      { click: ".running-open" },
      { run: () => { document.querySelector(".thread-compose textarea").value = "Keep this draft"; } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], activity: "running tests", last_result: { summary: "Old result" } } } },
      { wait: 100, check: "live steps preserve drafts and hide stale results", fn: () => document.querySelector(".thread-live").textContent.includes("Running tests") && !document.querySelector(".thread-result").textContent && document.querySelector(".thread-compose textarea").value === "Keep this draft" },
      { click: ".thread-back" },
      { run: () => document.querySelector(".running-stop").click() },
      { wait: 80, check: "it can be stopped from there", fn: () => window.__http.some((r) => r.path === "projects/p1/threads/t-work/stop") },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], state: "ready_for_review", activity: "" } } },
      { wait: 100, check: "a finished thread's line goes", fn: () => !document.querySelector(".running-row") },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], activity: "running npm run shots" } } },
      { frame: { type: "thread", project: "p1", thread: { ...THREADS.p1[2], id: "t-next", title: "Check the light theme", state: "working", queued: true, activity: "" } } },
      { wait: 100, check: "one that hasn't begun says it's waiting", fn: () => document.querySelectorAll(".running-row").length === 2 && document.querySelector(".running-threads").textContent.includes("Waiting to start") },
    ] },

    checkin: { ...base, http: SCOUT_HTTP, steps: [
      openAtlas,
      { check: "a scout whose thread is working has no Run now", fn: () => !document.querySelector(".scout-head .run-now") },
      { check: "a resting scout's line says when it's next", fn: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Wren")).querySelector(".scout-line").textContent.includes(":00") },
      { run: () => document.querySelector('.scout-head .icon-btn[title="More"]').click() },
      { wait: 80, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "Edit scout").click() },
      { wait: 450, check: "Edit scout says when it runs in the goal's words, and nowhere else", fn: () => document.querySelector(".scout-form .scout-goal-input").value.endsWith("Every morning at 8 AM.") && document.querySelector(".scout-form .quick-line").textContent.startsWith("Runs every morning at 8 AM") && !document.querySelector(".scout-form select") },
      { run: () => { const g = document.querySelector(".scout-form .scout-goal-input"); g.value = "Triage new issues every 6 hours from 9am to 11pm"; g.dispatchEvent(new Event("input")); } },
      { wait: 450, check: "the line follows what's typed", fn: () => document.querySelector(".scout-form .quick-line").textContent.startsWith("Runs every 6 hours from 9 AM") },
      { run: () => document.querySelector(".scout-foot .primary").click() },
      { wait: 150, check: "and the words are what's saved", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "projects" && r.body?.brief === "Triage new issues every 6 hours from 9am to 11pm" && !("goal" in r.body)) },
      { run: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Moss")).click() },
      { wait: 200, check: "an idle one has it", fn: () => !!document.querySelector(".scout-head .run-now") },
      { run: () => document.querySelector(".scout-head .run-now").click() },
      { wait: 80, check: "and it sets the scout off", fn: () => window.__http.some((r) => r.method === "POST" && /^projects\/p\d\/checkin$/.test(r.path)) },
      { run: () => document.querySelector('.scout-head .icon-btn[title="More"]').click() },
      { wait: 80, check: "there is no Status report now", fn: () => !document.querySelector("#popover").textContent.includes("report") },
      { run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "Edit scout").click() },
      { wait: 80, check: "one without a schedule opens the same way", fn: () => document.querySelector(".scout-form .scout-name-input").value === "Frigate cameras" },
      { run: () => document.querySelector(".scout-foot .link").click() },
      openAtlas,
      { frame: { type: "checkin", project: "p1", chat: "sc1", state: "started", started: now } },
      { wait: 80, check: "the buddy wakes up for it", fn: () => document.querySelector(".scout-head .buddy")?.dataset.mood === "waking" },
    ] },

    freshscout: { ...base, http: SCOUT_HTTP, onSend: (f, emit) => {
      if (f.type === "new" && f.project === "p9") emit({ type: "chat", ...CHATS[0], chat: "sc9", title: "Keep the server tests green", project: "p9", opened: true });
    }, steps: [
      { wait: 300, run: () => document.querySelector(".chat-item.new-scout").click() },
      { wait: 150, type: [".quick-input", "Keep the server tests green, check every morning"] },
      { wait: 450, check: "the line says when it works, with nothing else to set", fn: () => document.querySelector(".quick-line").textContent === "Runs every morning at 8 AM and does this each time" },
      { run: () => document.querySelector(".quick-sheet .scout-foot .link").click() },
      { wait: 80, check: "Name and look opens in place with the suggested ones", fn: () => document.querySelector(".quick-sheet .scout-name-input").value === "Pip" && document.querySelectorAll(".quick-sheet .scout-field").length === 3 },
      { run: () => document.querySelectorAll(".quick-sheet .hue")[2].click() },
      { wait: 80, run: () => document.querySelector(".quick-sheet .scout-foot .primary").click() },
      { wait: 80, check: "only what was picked is sent with the words", fn: () => JSON.stringify(window.__http.find((r) => r.method === "POST" && r.path === "scouts").body.scout) === '{"hue":268}' },
      { wait: 400, check: "with nothing to show it's just the chat", fn: () => !document.querySelector("#main ~ aside, .review-cards, .running-threads") },
    ] },

    newscout: { ...base, http: SCOUT_HTTP, steps: [
      { wait: 300, run: () => document.querySelector(".chat-item.new-scout").click() },
      { wait: 150, type: [".quick-input", "Find out why the server tests are flaky and fix them"] },
      { wait: 450, check: "with no time named it waits to be started", fn: () => document.querySelector(".quick-line").textContent === "Runs when you start it" },
      { run: () => document.querySelector(".quick-sheet .scout-foot .link").click() },
    ] },

    editscout: { ...base, http: SCOUT_HTTP, steps: [
      openAtlas,
      { wait: 200, run: () => document.querySelector('.scout-head .icon-btn[title="More"]').click() },
      { wait: 80, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "Edit scout").click() },
      { wait: 80, check: "a Vision without triggers has no Wakes up when", fn: () => !document.querySelector(".triggers") },
      { wait: 80, check: "Threads at once starts at the usual 3", fn: () => document.querySelector(".threads-row .stepper span").textContent === "3" },
      { wait: 80, run: () => { const t = document.querySelector(".scout-form .scout-name-input"); t.value = "Desktop app fixes"; document.querySelector(".scout-foot .primary").click(); } },
      { wait: 150, check: "a limit left alone isn't sent", fn: () => !("max_threads" in window.__http.find((r) => r.path === "projects" && r.method === "POST").body.settings) },
      { wait: 150, check: "a task changed here is sent, and a schedule left alone isn't", fn: () => window.__http.some((r) => r.path === "projects" && r.body?.title === "Desktop app fixes") && !window.__http.some((r) => r.path === "projects/p1/checkins") },
      { run: () => document.querySelector('.scout-head .icon-btn[title="More"]').click() },
      { wait: 80, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "Edit scout").click() },
      { wait: 80, run: () => { const more = document.querySelectorAll(".threads-row button")[1]; for (let i = 0; i < 9; i++) more.click(); } },
      { wait: 80, check: "with no upper limit", fn: () => document.querySelector(".threads-row .stepper span").textContent === "12" && !document.querySelectorAll(".threads-row button")[1].disabled },
      { run: () => document.querySelector(".scout-foot .primary").click() },
      { wait: 150, check: "one picked here is", fn: () => window.__http.some((r) => r.path === "projects" && r.body?.settings?.max_threads === 12) },
      { run: () => document.querySelector('.scout-head .icon-btn[title="More"]').click() },
      { wait: 80, run: () => [...document.querySelectorAll("#popover .menu-item")].find((b) => b.textContent === "Edit scout").click() },
    ] },

    // What wakes a scout: every trigger a row, with its state, what it holds and its buttons.
    triggers: { ...base, ...WATCHED, http: watchedHttp(), steps: [
      { wait: 300, check: "an idle scout that watches things says so", fn: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Wren")).querySelector(".scout-line").textContent === "Watching 4 things" },
      { run: () => window.__frame({ type: "project", project: { ...WATCHED.projects[1], watching: 0 } }) },
      { wait: 80, check: "one whose triggers are all paused doesn't", fn: () => [...document.querySelectorAll(".chat-item.scout")].find((x) => x.textContent.includes("Wren")).querySelector(".scout-line").textContent === "Idle" },
      { run: () => window.__frame({ type: "project", project: WATCHED.projects[1] }) },
      ...openWakes,
      { check: "the section has a row a trigger", fn: () => labels().includes("Wakes up when") && document.querySelectorAll(".trigger-row").length === 5 },
      { check: "a row says how it stands, when it was checked and what waits", fn: () => triggerRow("Checkout is up").querySelector(".trigger-line").textContent === "Down · checked 1m ago · last event 8m ago" && triggerRow("Checkout is up").querySelector(".trigger-held").textContent === "2 events waiting for a look" },
      { check: "a webhook says when it was called, a paused one what came meanwhile", fn: () => triggerRow("Uptime alerts").querySelector(".trigger-line").textContent === "Called 2h ago" && triggerRow("Disk space").querySelector(".trigger-line").textContent === "Paused" && triggerRow("Disk space").querySelector(".trigger-held").textContent === "4 came while paused" },
      { check: "an error is text, whatever is in it", fn: () => triggerRow("Status page").textContent.includes("<img src=x onerror=alert(1)> **could not** resolve") && !document.querySelector(".trigger-list :is(img, a, strong)") },
      { check: "it says how many looks went today", fn: () => document.querySelector(".trigger-looks").textContent === "3 of 10 looks today" },
      { run: () => triggerRow("CI on main").querySelector(".chip-btn").click() },
      { wait: 80, check: "a test that can't run says why", fn: () => document.querySelector("#toast").textContent === "today's looks are used up" },
      { run: () => triggerRow("Checkout is up").querySelector(".toggle").click() },
      { wait: 100, check: "the switch pauses it", fn: () => posted("projects/p3/triggers/9f3a12bc")?.enabled === false && triggerRow("Checkout is up").querySelector(".trigger-line").textContent.startsWith("Paused") },
      { run: () => triggerRow("Disk space").querySelector('[title="Delete"]').click() },
      { wait: 80, check: "Delete asks first", fn: () => triggerRow("Disk space").textContent.includes("Delete it?") && !window.__http.some((r) => r.method === "DELETE") },
      { run: () => triggerRow("Disk space").querySelector(".danger").click() },
      { wait: 150, check: "and then it's gone", fn: () => document.querySelectorAll(".trigger-row").length === 4 && !triggerRow("Disk space") },
      { run: () => { window.__frame({ type: "project", project: { ...WATCHED.projects[1], events: { today: 10, limit: 10, waiting: 2, running: true, needs: 0 } } }); } },
      { wait: 500, check: "a day's looks used up is said, as it happens", fn: () => document.querySelector(".trigger-looks").textContent.startsWith("10 of 10 looks today.") && [...document.querySelectorAll(".chat-item.scout .scout-line")].some((x) => x.textContent === "Looking into something") },
      { check: "nothing can be tested while a look runs", fn: () => triggerRow("CI on main").querySelector(".chip-btn").disabled },
    ] },

    triggerrows: { ...base, ...WATCHED, http: watchedHttp(), steps: openWakes },

    triggercheck: { ...base, ...WATCHED, http: watchedHttp(), steps: [
      ...openWakes,
      { run: () => { document.querySelector(".scout-form .scout-goal-input").value = "Half typed"; } },
      pressed("A check changes"),
      { wait: 80, check: "the check form asks what, how often and when", fn: () => labels() === "Name|Check|How often|Wake it when|What to look into|Commands whose output it may read" },
      pressed("Add trigger"),
      { wait: 50, check: "it wants a name", fn: () => document.querySelector(".scout-foot .error").textContent === "Give it a name first." },
      fill("title", "Disk is filling"), pressed("A command"), fill("target", "df -h /"), fill("when", "match"),
      { wait: 50, check: "a text to look for shows its field", fn: () => labels().includes("The text") && document.querySelector("[name=target]").placeholder.startsWith("curl") },
      fill("pattern", "9[0-9]%"), fill("ask", "Find what grew"), fill("gather", "du -xsh /var/*\n\n journalctl -n 50 "),
      pressed("Add trigger"),
      { wait: 150, check: "what's sent is what was filled in", fn: () => JSON.stringify(posted("projects/p3/triggers")) === JSON.stringify({ on: "check", title: "Disk is filling", ask: "Find what grew", gather: ["du -xsh /var/*", "journalctl -n 50"], work: false, cmd: "df -h /", every: 60, when: "match", pattern: "9[0-9]%" }) },
      { wait: 150, check: "Edit scout is back as it was left, with the new row", fn: () => document.querySelector(".set-head h2").textContent === "Edit scout" && document.querySelector(".scout-form .scout-goal-input").value === "Half typed" && !!triggerRow("Disk is filling") },
      { run: () => triggerRow("Checkout is up").querySelector('[title="Edit"]').click() },
      { wait: 80, check: "editing starts from what it is", fn: () => document.querySelector("[name=target]").value.startsWith("curl -fsS") && document.querySelector("[name=gather]").value.split("\n").length === 2 && document.querySelector("[name=when]").value === "state" },
    ] },

    triggergithub: { ...base, ...WATCHED, http: watchedHttp(), steps: [
      ...openWakes,
      pressed("Something on GitHub"),
      { wait: 80, check: "for CI it asks which branch", fn: () => labels() === "Name|Wake it when|Repository|Branch|What to look into|Commands whose output it may read" && !document.querySelector(".ask-row .toggle").disabled },
      { run: () => document.querySelector(".ask-row .toggle").click() },
      pressed("An issue is opened"),
      { wait: 50, check: "issues from anyone can't start work", fn: () => labels().includes("Label|Opened by") && document.querySelector(".ask-row .toggle").disabled && !document.querySelector(".ask-row .toggle").classList.contains("on") && document.querySelector(".ask-hint").textContent.startsWith("Only for issues from members") },
      fill("title", "Bad"), pressed("Add trigger"),
      { wait: 100, check: "the server's words are shown", fn: () => document.querySelector(".scout-foot .error").textContent.startsWith("which repository?") },
      fill("title", "New bugs"), fill("label", "bug"), pressed("Members only"),
      { run: () => document.querySelector(".ask-row .toggle").click() },
      pressed("Add trigger"),
      { wait: 150, check: "members' may", fn: () => { const b = posted("projects/p3/triggers"); return b.work === true && b.from === "members" && b.events === "issues" && b.label === "bug" && b.repo === ""; } },
      pressed("Something on GitHub"), pressed("An issue is opened"),
    ] },

    triggerwebhook: { ...base, ...WATCHED, http: watchedHttp(), steps: [
      ...openWakes,
      pressed("Another app says so"),
      { wait: 80, check: "the webhook form asks when and what it's about", fn: () => labels() === "Name|Only when|What it's about|What to look into|Commands whose output it may read" },
      fill("title", "Doorbell"), fill("only", "type=ring"), fill("key", "camera.name"),
      { run: () => document.querySelector(".ask-row .toggle").click() },
      pressed("Add trigger"),
      { wait: 150, check: "with the secret in the address there's no header", fn: () => posted("projects/p3/triggers").secret_in_url === true && document.querySelector('[data-name=curl] code').textContent === `curl -X POST -d hello http://127.0.0.1:8765/hooks/ab12cd34/${SECRET}` && !document.querySelector("[data-name=secret]") },
      pressed("Done"),
      { wait: 100, run: () => triggerRow("Uptime alerts").querySelector('[title="Edit"]').click() },
      { wait: 100, check: "its address stays, its secret doesn't", fn: () => document.querySelector("[data-name=address] code").textContent === "http://127.0.0.1:8765/hooks/77aa01fe" && !document.querySelector("#settings-card").textContent.includes(SECRET) },
      pressed("New secret"),
      { wait: 50, check: "a new secret asks first", fn: () => document.querySelector(".trigger-secret-row").textContent.startsWith("The old secret stops working at once.") },
      { run: () => { const b = document.querySelector("#settings-card .set-body"); b.scrollTop = b.scrollHeight; } },
    ] },

    triggersecret: { ...base, ...WATCHED, http: watchedHttp(), steps: [
      ...openWakes,
      { run: () => triggerRow("Uptime alerts").querySelector('[title="Edit"]').click() },
      pressed("New secret"), pressed("Make a new one"),
      { wait: 150, check: "the secret is there once, with a line to try", fn: () => document.querySelector("[data-name=secret] code").textContent === SECRET && document.querySelector("[data-name=curl] code").textContent === `curl -X POST -H 'Authorization: Bearer ${SECRET}' -d hello http://127.0.0.1:8765/hooks/77aa01fe` },
      { check: "each has a Copy button", fn: () => document.querySelectorAll(".trigger-value .copy").length === 3 },
      pressed("Done"),
      { wait: 100, check: "after Done it's nowhere", fn: () => document.querySelector(".set-head h2").textContent === "Edit trigger" && !document.body.innerHTML.includes(SECRET) },
      pressed("New secret"), pressed("Make a new one"), { wait: 150 },
    ] },

    // The card an event leaves: one that waits for the user, its buttons, and its changes as they come.
    eventcard: { ...base, ...WATCHED, http: watchedHttp({
      "POST projects/p3/events/e1/work": () => { if (!window.__free) throw "it's already working"; return { chat: "sc3" }; }, "POST projects/p3/events/e2/dismiss": {},
      "GET projects/p3/events/e1": { ...card("e1", "needs"), details: [{ at: now - 600, text: "it went down at 13:58 and was still down at 14:00", times: 3, data: "curl: (22) The requested URL returned error: 503\n" + "write /var/lib/docker/overlay2: no space left on device\n".repeat(20) }] },
    }), history: { ...HISTORY, sc3: [{ role: "user", text: "keep an eye on the shop" }, { role: "assistant", text: "Will do.", duration_ms: 2100 }, noted(card("e0", "", { kind: "line", state: "done", headline: "CI is red for a known flake" }), "CI on main: CI is red for a known flake.")] }, steps: [
      openWatched,
      { wait: 300, check: "an event with nothing to do is one quiet line", fn: () => [...document.querySelectorAll(".note-text")].some((n) => n.textContent === "CI on main: CI is red for a known flake.") && !document.querySelector(".event-card") },
      { run: () => look(false) },
      { frame: { type: "note", chat: "sc3", text: "Checkout is down", event: card("e1", "needs") } },
      { wait: 150, check: "a card says what happened, what was found and what needs you", fn: () => cardOf("e1").querySelector(".event-headline").textContent === "Checkout is down" && cardOf("e1").querySelectorAll(".event-found li").length === 2 && cardOf("e1").querySelector(".event-needs").textContent === "Needs you: free some space on the disk, or tell me to" },
      { check: "with its buttons", fn: () => buttonsOf("e1") === "Have Wren work on it|Dismiss|Pause this trigger|Details" },
      { check: "an unfocused window notifies", fn: () => window.__notified.length === 1 && window.__notified[0].title === "Checkout is down · needs you" && window.__notified[0].body.startsWith("free some space") },
      { frame: { type: "note", chat: "sc3", text: "CI is green", event: card("e5", "done", { kind: "line" }) } },
      { run: () => { localStorage.setItem("notifications", JSON.stringify({ off: ["reports"] })); } },
      { frame: { type: "note", chat: "sc3", text: "Disk", event: card("e2", "needs", { title: "Disk space", headline: "The disk is 97% full", alarm: false, needs_user: "", why: "no look: your subscription is nearly used up" }) } },
      { wait: 100, check: "a line doesn't notify, nor a card with Scout reports off", fn: () => window.__notified.length === 1 && !!cardOf("e2") },
      { frame: { type: "project", project: { ...WATCHED.projects[1], events: { today: 3, limit: 10, waiting: 0, running: false, needs: 2 } } } },
      { wait: 80, check: "its line in the sidebar and on its page says so", fn: () => [...document.querySelectorAll(".chat-item.scout .scout-line")].some((x) => x.textContent === "Needs a look") && document.querySelector(".scout-goal").textContent.includes("Needs a look") },
      { run: () => cardOf("e1").querySelector(".primary").click() },
      { wait: 80, check: "a scout that can't take it says why", fn: () => cardOf("e1").querySelector(".event-error").textContent === "it's already working" && !cardOf("e1").querySelector(".primary").disabled },
      { run: () => cardOf("e1").querySelector(".event-more").click() },
      { wait: 120, check: "Details shows what came in, scrolling in its own block", fn: () => { const p = cardOf("e1").querySelector(".event-raw pre"); return p.textContent.startsWith("curl: (22)") && p.scrollHeight > p.clientHeight && cardOf("e1").querySelector(".event-raw").textContent.includes("3 times"); } },
      { run: () => [...cardOf("e2").querySelectorAll("button")].find((b) => b.textContent === "Pause this trigger").click() },
      { wait: 80, check: "Pause this trigger does", fn: () => posted("projects/p3/triggers/9f3a12bc")?.enabled === false && buttonsOf("e2").includes("Trigger paused") },
      { run: () => [...cardOf("e2").querySelectorAll("button")].find((b) => b.textContent === "Dismiss").click() },
      { frame: { type: "event", project: "p3", chat: "sc3", text: "Disk", event: card("e2", "dismissed", { title: "Disk space", headline: "The disk is 97% full", alarm: false, needs_user: "", handled: "dismissed" }) } },
      { wait: 100, check: "a change takes the card's place", fn: () => window.__http.some((r) => r.path === "projects/p3/events/e2/dismiss") && document.querySelectorAll('.event-card[data-event="e2"]').length === 1 && buttonsOf("e2") === "Details" && cardOf("e2").querySelector(".event-state").textContent === "Dismissed" },
      { frame: { type: "event", project: "p3", chat: "sc3", text: "Checkout is down", event: card("e1", "needs", { again: now - 60 }) } },
      { wait: 100, check: "open details stay open through one", fn: () => !cardOf("e1").querySelector(".event-details").hidden && cardOf("e1").querySelector(".event-state").textContent.startsWith("It happened again at") },
      { run: () => { cardOf("e1").querySelector(".event-more").click(); window.__frame({ type: "project", project: { ...WATCHED.projects[1], scout: { ...PROJECTS[2].scout, name: "Robin" } } }); } },
      { wait: 100, check: "a renamed scout is called by its new name", fn: () => cardOf("e1").querySelector(".primary").textContent === "Have Robin work on it" },
      { run: () => window.__frame({ type: "project", project: WATCHED.projects[1] }) },
    ] },

    // The other states, from history as after a reload.
    eventstates: { ...base, size: "1280,1240", ...WATCHED, http: watchedHttp(), history: { ...HISTORY, sc3: [
      noted(card("s1", "looking", { kind: undefined, headline: undefined, found: undefined, needs_user: undefined, suggest: undefined })),
      noted(card("s2", "needs", { count: 3 })),
      noted(card("s3", "working")),
      noted(card("s4", "dismissed")),
      noted(card("s5", "back", { back: now - 120 })),
      noted(card("s6", "done", { test: true, title: "CI on main", headline: "A test of this trigger", found: ["Nothing has happened"], needs_user: "", suggest: "", alarm: false, count: 0 })),
    ] }, steps: [
      openWatched,
      { wait: 400, check: "one being looked into has only that to say", fn: () => cardOf("s1").querySelector(".event-state").textContent === "Looking into it…" && !cardOf("s1").querySelector("button") },
      { check: "one that waits has the buttons and how many events it is about", fn: () => cardOf("s2").querySelectorAll("button").length === 4 && cardOf("s2").querySelector(".event-times").textContent === "3 events" },
      { check: "one handed over says who is on it", fn: () => cardOf("s3").querySelector(".event-state").textContent === "Wren is on it" && buttonsOf("s3") === "Details" },
      { check: "a dismissed one is muted", fn: () => getComputedStyle(cardOf("s4").querySelector(".event-headline")).opacity < 1 && buttonsOf("s4") === "Details" },
      { check: "one that's over says since when", fn: () => /^Back to normal at \S/.test(cardOf("s5").querySelector(".event-state").textContent) && buttonsOf("s5") === "Details" },
      { check: "a test is marked as one, and asks for nothing", fn: () => cardOf("s6").querySelector(".event-tag").textContent === "Test" && buttonsOf("s6") === "Details" },
    ] },

    // Everything in a card can be written by strangers: it's shown letter for letter, and nothing in it loads or links.
    eventhostile: { ...base, size: "1280,1240", ...WATCHED, http: watchedHttp({ "GET projects/p3/events/x1": { details: [{ at: now, text: NASTY, times: 1, data: NASTY + "\n" + NASTY }] },
      "POST projects/p3/events/x1/work": () => { throw NASTY; } }), history: { ...HISTORY, sc3: [
      noted(card("x0", "done", { kind: "line" }), NASTY),
      noted(card("x1", "needs", { title: NASTY, headline: NASTY, found: [NASTY, NASTY], needs_user: NASTY, suggest: NASTY, why: NASTY })),
    ] }, steps: [
      openWatched,
      { wait: 400, run: () => { cardOf("x1").querySelector(".event-more").click(); cardOf("x1").querySelector(".primary").click(); } },
      { wait: 200, check: "every string shows as it was written", fn: () => [".event-title", ".event-headline", ".event-found li", ".event-error"].every((s) => cardOf("x1").querySelector(s).textContent === NASTY) && cardOf("x1").querySelector(".event-needs").textContent === "Needs you: " + NASTY && cardOf("x1").querySelector(".event-why").textContent === `(${NASTY})` && cardOf("x1").querySelector(".event-raw pre").textContent === NASTY + "\n" + NASTY },
      { check: "a quiet line too", fn: () => document.querySelector(".note-text").textContent === NASTY },
      { check: "no picture, link, script or markup comes of it", fn: () => !document.querySelector("#transcript :is(img, a, script, strong, em, code, iframe, video)") && !window.__pwned },
      { run: () => look(false) },
      { frame: { type: "note", chat: "sc3", text: NASTY, event: card("x2", "needs", { headline: NASTY, needs_user: NASTY }) } },
      { wait: 100, check: "a notification carries no tags", fn: () => window.__notified.length === 1 && !/[<>]/.test(window.__notified[0].title + window.__notified[0].body) },
      { check: "nor does one that arrives", fn: () => !!cardOf("x2") && !document.querySelector("#transcript :is(img, a, script, strong, em, code, iframe, video)") && !window.__pwned },
      { run: () => { document.querySelector("#transcript").scrollTop = 0; } }, { wait: 500 },
    ] },

    needsinbox: { ...base, http: SCOUT_HTTP, steps: [
      { wait: 300, run: () => document.querySelector(".scouts-head .needs-link").click() },
      { wait: 200, check: "To review gathers every scout's finished work, newest first", fn: () => document.querySelector(".inbox-sheet h2").textContent === "To review" && document.querySelectorAll(".inbox-row").length === 3 },
      { check: "each row says who finished what", fn: () => [...document.querySelectorAll(".inbox-lead b")].map((b) => b.textContent).join("|") === "Atlas finished “Choose a tray icon style”|Juniper finished “Clear old Docker images”|Atlas finished “Add notifications for finished replies”" },
      { check: "only work with a branch offers Merge", fn: () => [...document.querySelectorAll(".inbox-row")].map((r) => r.querySelector(".link-btn")?.textContent ?? "").join("|") === "|Merge|Merge" },
      { run: () => document.querySelectorAll(".inbox-row")[1].querySelector(".link-btn").click() },
      { wait: 500, check: "Merge lands it and the row leaves", fn: () => window.__http.some((r) => r.path === "projects/p2/threads/t-disk/land") && document.querySelectorAll(".inbox-row").length === 2 },
    ] },

    noscouts: { ...base, projects: [], steps: [
      { wait: 300, check: "with no scouts the sidebar offers the first", fn: () => document.querySelector(".first-scout b")?.textContent === "Send your first scout" },
    ] },

    // Search finds what was said, not only titles: a hit opens its chat at the message.
    search: { ...base,
      history: { ...HISTORY, c6: [
        { role: "user", text: "what should the backup plan be for the NAS?" },
        { role: "assistant", text: "Snapshots every night on the NAS itself, and a weekly copy of the important shares to the offsite box over Tailscale with restic." },
        { role: "user", text: "ok, and how long do we keep them" },
        { role: "assistant", text: "Thirty nightly snapshots and twelve weekly copies is plenty for a homelab." },
      ] },
      http: { "GET search": (q) => q.q === "restic" ? [
        { chat: "c6", title: "Homelab backup plan", project: "", role: "assistant",
          snippet: "…and a weekly copy of the important shares to the offsite box over Tailscale with restic." },
      ] : [] },
      steps: [
        { wait: 300, check: "the sidebar has no search box: History has it", fn: () => !document.querySelector(".sidebar input") },
        { click: ".side-row[data-action=history]" },
        { wait: 200, check: "History opens with its search box ready to type", fn: () => document.activeElement === document.querySelector(".history-search input") },
        { type: [".history-search input", "restic"] },
        { wait: 500, check: "search finds what was said in a chat, not just its title", fn: () => document.querySelector(".history-group h3")?.textContent === "In open chats" && document.querySelector(".history-row .history-title")?.textContent === "Homelab backup plan" },
        { check: "the matching words are picked out", fn: () => document.querySelector(".history-snippet mark")?.textContent === "restic" },
        { check: "the server was asked", fn: () => window.__http.some((h) => h.path === "search" && h.query?.q === "restic") },
        { click: ".history-row" },
        { wait: 400, check: "a hit opens its chat at that message", fn: () => document.querySelector("#settings").hidden && document.querySelector("#chat-title").textContent === "Homelab backup plan" && document.querySelector(".msg.found")?.textContent.includes("restic") },
        { click: ".side-row[data-action=history]" },
        { wait: 200, type: [".history-search input", "restic"] },
        { wait: 500 },
      ] },

    // History: every earlier conversation on the computer (GET /sessions), and picking one opens it as a chat.
    history: { ...base,
      http: { "GET sessions": () => SESSIONS },
      onSend: (f, emit) => {
        if (f.type === "resume" && f.session_id === "s-2") setTimeout(() => emit({ ...CHATS[0], chat: "c9", title: "Why is the Plex transcoder pinning a core", provider: "codex", model: "GPT-5.5", effort: "medium", updated: now, opened: true }), 30);
      },
      steps: [
        { wait: 300, click: ".side-row[data-action=history]" },
        { wait: 250, check: "History lists every earlier conversation under date headings", fn: () => [...document.querySelectorAll(".history-group h3")].map((h) => h.textContent).join().startsWith("Today,Yesterday,Previous 7 days,") },
        { check: "a chip per provider, with counts", fn: () => [...document.querySelectorAll(".history-chip")].map((c) => c.textContent).join() === "All5,Claude3,Codex1,Grok1" },
        { check: "an open one has a green dot", fn: () => document.querySelectorAll(".history-open").length === 1 },
        { run: () => [...document.querySelectorAll(".history-chip")][2].click() },
        { wait: 80, check: "a chip keeps only its provider's", fn: () => document.querySelectorAll(".history-row").length === 1 },
        { run: () => [...document.querySelectorAll(".history-chip")][0].click() },
        { wait: 80, run: () => [...document.querySelectorAll(".history-row")].find((r) => r.textContent.includes("Plex")).click() },
        { wait: 200, check: "picking one resumes it on the server", fn: () => sentOf("resume")[0]?.session_id === "s-2" && sentOf("resume")[0]?.provider === "codex" },
        { check: "and switches to the chat it opens", fn: () => document.querySelector("#settings").hidden && document.querySelector("#chat-title").textContent === "Why is the Plex transcoder pinning a core" },
      ] },
    // …and the sheet left open, for its picture.
    historysheet: { ...base, http: { "GET sessions": () => SESSIONS }, steps: [
      { wait: 300, click: ".side-row[data-action=history]" },
      { wait: 400 },
    ] },

    // The usage ring top right, as on the phone: the chat's own brain's session, and a click opens Usage.
    usagering: { ...base, http: USAGE_HTTP, steps: [
      { wait: 400, check: "the ring shows the chat's brain's session percent", fn: () => !document.querySelector("#usage-ring").hidden && document.querySelector("#usage-ring-text").textContent === "34" && document.querySelector("#usage-ring").dataset.level === "ok" },
      { check: "only the chat's own provider is read for it", fn: () => window.__http.filter((r) => r.path === "usage").map((r) => r.query.provider).join() === "claude" },
      { frame: { type: "done", chat: "c1", text: "Done.", error: "", busy: false, usage: { provider: "claude", at: now, windows: [win("Current session", 61, 2 * 3600)] } } },
      { wait: 100, check: "a reply that says its usage moves the ring at once, with nothing read", fn: () => document.querySelector("#usage-ring-text").textContent === "61" && document.querySelector("#usage-ring").dataset.level === "warn" && window.__http.filter((r) => r.path === "usage").length === 1 },
      { frame: { type: "done", chat: "c1", text: "Done.", error: "", busy: false, usage: { provider: "claude", at: now, windows: [win("Current week", 8, 6 * 86400)] } } },
      { wait: 100, check: "a reply with the week and no session drops the old session: the ring is the week's", fn: () => document.querySelector("#usage-ring-text").textContent === "8" && document.querySelector("#usage-ring").title.includes("this week") },
      { check: "it sits in the header, the context ring in the composer", fn: () => !!document.querySelector(".chat-head #usage-ring") && !!document.querySelector(".composer #context:not([hidden])") },
      { check: "the composer's text box has no scrollbar while it fits", fn: () => getComputedStyle(document.querySelector("#input")).overflowY === "hidden" },
      { click: "#usage-ring" },
      { wait: 200, check: "a click opens Usage", fn: () => !document.querySelector("#settings").hidden && document.querySelector("#settings-card h2")?.textContent === "Usage" },
      { run: () => document.querySelector("#settings-card .set-head .icon-btn:last-child").click() },
      { click: ".side-row[data-action=agents]" },
      { wait: 150, check: "it's a chat's: other pages don't show it", fn: () => document.querySelector("#usage-ring").hidden },
      { run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Fix the flaky")).click() },
      { wait: 200 },
    ] },

    // Two chats on two accounts of one provider, and a key: the ring is the open chat's own account's.
    usageaccounts: { ...base, chats: CHATS.map((c) => ({ ...c, provider: "claude", account: { id: c.chat === "c1" ? "main" : "w1", kind: "login" } })),
      http: { ...USAGE_HTTP, "GET usage": (q) => ({ at: now, providers: [{ ...CLAUDE_USAGE, provider: q.provider, account: { id: q.account },
        windows: q.account === "k1" ? [] : [win("Current session", q.account === "main" ? 34 : q.wait ? 9 : 5, 3600)], pending: q.account === "w1" && !q.wait }] }) },
      steps: (() => {
        const ring = () => document.querySelector("#usage-ring-text").textContent;
        const reads = () => window.__http.filter((r) => r.path === "usage").map((r) => r.query.account + (r.query.wait ? "+wait" : "")).join();
        const done = (chat, account, pct) => ({ type: "done", chat, text: "Done.", error: "", busy: false, usage: { provider: "claude", account, at: now, windows: [win("Current session", pct, 3600)] } });
        const c1 = CHATS.find((c) => c.chat === "c1"), other = CHATS.find((c) => c.chat !== "c1" && !c.project);
        const pick = (c) => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes(c.title)).click();
        return [
          { wait: 400, check: "the ring is the chat's account's", fn: () => ring() === "34" && reads() === "main" },
          { frame: done(other.chat, "w1", 71) },
          { wait: 100, check: "a reply on the other account leaves it alone", fn: () => ring() === "34" },
          { run: () => pick(other) },
          { wait: 300, check: "the other chat shows its own account's at once, with nothing read", fn: () => ring() === "71" && reads() === "main" },
          { run: () => pick(c1) },
          { wait: 300, check: "and back", fn: () => ring() === "34" },
          { frame: { type: "chat", ...c1, provider: "claude", account: { id: "k1", kind: "key" } } },
          { wait: 300, check: "switching the chat to an API key shows a dash", fn: () => ring() === "–" && reads() === "main,k1" },
          { frame: { type: "chat", ...c1, provider: "claude", account: { id: "main", kind: "login" } } },
          { wait: 100, check: "and back to the account its figure", fn: () => ring() === "34" },
        ];
      })() },
    // An account not read yet, whose read is slow: the kept figure stands in, then the new one takes over.
    usagepending: { ...base, chats: CHATS.map((c) => ({ ...c, provider: "claude", account: { id: "w1", kind: "login" } })),
      http: { ...USAGE_HTTP, "GET usage": (q) => ({ at: now, providers: [{ ...CLAUDE_USAGE, account: { id: q.account }, windows: [win("Current session", q.wait ? 9 : 5, 3600)], pending: !q.wait }] }) }, steps: [
        { wait: 400, check: "a stand-in figure is followed by the fresh one", fn: () => document.querySelector("#usage-ring-text").textContent === "9"
          && window.__http.filter((r) => r.path === "usage").map((r) => !!r.query.wait).join() === "false,true" },
      ] },

    // A new chat's ring is its picked model's, whichever provider was read first.
    usagenewchat: { ...base, chats: CHATS.map((c) => ({ ...c, provider: "codex" })), http: USAGE_HTTP, steps: [
      { wait: 400, check: "a Codex chat shows Codex", fn: () => document.querySelector("#usage-ring-text").textContent === "8" },
      { click: "[data-action=new_chat]" },
      { wait: 400, check: "a new chat on Opus shows Claude", fn: () => document.querySelector("#usage-ring-text").textContent === "34" },
      { click: "#model" },
      { wait: 200, run: () => [...document.querySelectorAll(".model-item")].find((b) => b.textContent.includes("GPT-5.5 Codex")).click() },
      { wait: 300, check: "picking a Codex model moves it to Codex", fn: () => document.querySelector("#usage-ring-text").textContent === "8" },
      { run: () => [...document.querySelectorAll(".model-item")].find((b) => b.textContent.includes("Opus 5.5")).click() },
      { wait: 300, check: "and back to Claude", fn: () => document.querySelector("#usage-ring-text").textContent === "34" },
    ] },

    // A scout's page has the ring too, for its own chat's brain.
    scoutusage: { ...base, http: { ...SCOUT_HTTP, ...USAGE_HTTP }, steps: [
      openAtlas,
      { wait: 400, check: "a scout's page shows the ring", fn: () => !document.querySelector("#scout-head").hidden && !document.querySelector("#usage-ring").hidden && /^\d+$/.test(document.querySelector("#usage-ring-text").textContent) },
      { click: "#usage-ring" },
      { wait: 200, check: "a click opens Usage", fn: () => document.querySelector("#settings-card h2")?.textContent === "Usage" },
      { run: () => document.querySelector("#settings-card .set-head .icon-btn:last-child").click() },
      { wait: 100 },
    ] },

    // Find in the open chat: every match marked, stepped through, and marked again when the reply redraws.
    find: { ...base, http: { "GET history": (q) => q.chat === "c1" && window.__replied ? [...HISTORY.c1,
      { role: "user", text: "run the test again" }, { role: "assistant", text: "Testing it now: the test passed.", duration_ms: 3100 }] : HISTORY[q.chat] ?? [] },
      steps: (() => {
        const bar = () => document.querySelector(".find-bar");
        const hits = () => [...document.querySelectorAll("#transcript mark.find-hit")];
        const ctrlF = () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "f", ctrlKey: true, bubbles: true, cancelable: true }));
        const press = (key, shiftKey = false) => document.querySelector(".find-input").dispatchEvent(new KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true }));
        let first;
        return [
          { wait: 300, run: ctrlF },
          { check: "Ctrl+F opens the find bar, ready to type", fn: () => !bar().hidden && document.activeElement === document.querySelector(".find-input") },
          { type: [".find-input", "test"] },
          { check: "every match in the chat is marked and counted", fn: () => hits().length === 4 && document.querySelector(".find-count").textContent === "1 of 4" },
          { check: "the tool rows and buttons are left alone", fn: () => !document.querySelector(".actions mark, .steps mark, button mark") },
          { run: () => { first = document.querySelector("mark.find-hit.current"); press("Enter"); } },
          { check: "Return steps to the next match", fn: () => document.querySelector(".find-count").textContent === "2 of 4" && hits()[1].classList.contains("current") },
          { run: () => press("Enter", true) },
          { check: "Shift+Return steps back", fn: () => document.querySelector(".find-count").textContent === "1 of 4" && document.querySelector("mark.find-hit.current") === first },
          { run: () => press("ArrowUp") },
          { check: "and past the first goes round to the last", fn: () => document.querySelector(".find-count").textContent === "4 of 4" },
          { frame: { type: "chat", ...CHATS[0], busy: true } },
          { frame: { type: "start", chat: "c1", text: "run the test again" } },
          { frame: { type: "delta", chat: "c1", text: "Testing it now: the test passed." } },
          { wait: 300, check: "a streaming reply is marked as it comes in", fn: () => hits().length === 7 && document.querySelector(".msg.streaming mark.find-hit") !== null },
          { check: "and the current match stays put", fn: () => document.querySelector(".find-count").textContent === "4 of 7" },
          { run: () => { window.__replied = true; } },
          { frame: { type: "done", chat: "c1", text: "Testing it now: the test passed.", error: "", busy: false, duration_ms: 3100 } },
          { wait: 400, check: "the marks come back after the history is fetched again", fn: () => !document.querySelector(".msg.streaming") && hits().length === 7 && /^\d of 7$/.test(document.querySelector(".find-count").textContent) },
          { type: [".find-input", "nothing like this"] },
          { check: "no match says so", fn: () => document.querySelector(".find-count").textContent === "No matches" && hits().length === 0 },
          { run: () => press("Escape") },
          { check: "Escape closes the bar and takes the marks away", fn: () => bar().hidden && !document.querySelector("mark.find-hit") },
          { check: "without stopping anything", fn: () => !sentOf("cancel").length },
          { run: ctrlF },
          { type: [".find-input", "drop"] },
          { check: "a search again finds the word inside code too", fn: () => hits().length >= 1 && document.querySelector(".md code mark.find-hit") !== null },
          { type: [".find-input", "test"] },
          { run: () => press("Enter") },
        ];
      })() },

    // The context ring opens a popover with the token counts and Compact; the server shows it under way like a turn.
    compact: { ...base, chats: [{ ...CHATS[0], context: { tokens: 152_000, window: 200_000 } }, ...CHATS.slice(1)],
      http: { "GET history": (q) => q.chat === "c1" && window.__compacted ? [...HISTORY.c1,
        { role: "note", text: "Compacted the conversation (152k tokens) into a summary; Vision carries on from it in a fresh session.", compacted: true, duration_ms: 8200 }]
        : HISTORY[q.chat] ?? [] },
      onSend: (f, emit) => {
        if (f.type !== "compact") return;
        emit({ ...CHATS[0], busy: true, context: { tokens: 152_000, window: 200_000 } });
        emit({ type: "start", chat: "c1", text: "", note: "Compacting the conversation" });
        emit({ type: "status", chat: "c1", tool: "", label: "Summarising the conversation…" });
        setTimeout(() => {
          window.__compacted = true;
          emit({ type: "done", chat: "c1", text: "", error: "", busy: false, compacted: true, duration_ms: 8200 });
          emit({ ...CHATS[0], busy: false, context: { tokens: 3_900, window: 200_000 } });
        }, 1500);
      },
      steps: [
        { wait: 300, check: "a full context shows amber", fn: () => document.querySelector("#context").classList.contains("warn") && document.querySelector("#context-text").textContent === "76%" },
        { click: "#context" },
        { wait: 150, check: "the ring opens a popover with the token counts", fn: () => !document.querySelector("#popover").hidden && document.querySelector(".context-pop-tokens")?.textContent === "152,000 of 200,000 tokens" },
        { check: "and Compact stands out from 70%", fn: () => document.querySelector(".context-compact")?.classList.contains("primary") && !document.querySelector(".context-compact").disabled },
        { click: ".context-compact" },
        { wait: 100, check: "Compact asks the server to compact this chat", fn: () => sentOf("compact").length === 1 && sentOf("compact")[0].chat === "c1" && document.querySelector("#popover").hidden },
        { check: "and it shows under way", fn: () => [...document.querySelectorAll(".note-text")].some((n) => n.textContent === "Compacting the conversation") && document.querySelector(".msg.streaming .status")?.textContent.includes("Summarising") },
        { click: "#context" },
        { wait: 150, check: "while it runs Compact waits", fn: () => document.querySelector(".context-compact")?.disabled === true },
        { click: "#context" },
        { wait: 1600, check: "afterwards a note marks the place, after the history refetch", fn: () => !document.querySelector(".msg.streaming") && [...document.querySelectorAll(".note-text")].some((n) => n.textContent.startsWith("Compacted the conversation")) },
        { check: "and the ring shows the context emptied", fn: () => document.querySelector("#context-text").textContent === "2%" && !document.querySelector("#context").classList.contains("warn") },
        { check: "nothing pinged as a reply", fn: () => !window.__notified.length },
        { click: "#context" },
        { wait: 150, check: "with room to spare Compact is a plain button", fn: () => document.querySelector(".context-compact")?.classList.contains("bordered") && !document.querySelector(".context-compact").classList.contains("primary") },
      ] },

    // An older Vision has no compact: the popover says so instead of offering it.
    compactold: { ...base, compact: false, steps: [
      { wait: 300, click: "#context" },
      { wait: 150, check: "an older Vision gets no Compact button", fn: () => !document.querySelector(".context-compact") && document.querySelector(".context-pop")?.textContent.includes("needs a newer Vision") },
    ] },

    // Files from the file manager come as a native drop (paths); a screenshot pasted comes from the native clipboard.
    drop: { ...base, clipboard: [{ name: "pasted image.png", path: "/home/me/.local/share/vision/uploads/x-pasted-image.png" }], steps: [
      { wait: 300, run: () => window.__emit("tauri://drag-enter", { paths: ["/home/me/Pictures/chart.png"], position: { x: 600, y: 400 } }) },
      { wait: 50, check: "dragging files over the window says where they'll go", fn: () => !document.querySelector("#drop").hidden },
      { run: () => window.__emit("tauri://drag-drop", { paths: ["/home/me/Pictures/chart.png", "/home/me/notes.txt"], position: { x: 600, y: 400 } }) },
      { wait: 300, check: "files dropped from the file manager are attached", fn: () => [...document.querySelectorAll(".attachment")].map((a) => a.dataset.name).join() === "chart.png,notes.txt" && document.querySelector("#drop").hidden },
      { check: "a dropped picture shows as a thumbnail, a file as a card with its kind", fn: () => document.querySelector(".attachment.thumb img")?.naturalWidth > 0
        && document.querySelector(".attachment.file .file-kind")?.textContent === "TXT" },
      { run: () => {
        const dt = new DataTransfer();
        dt.setData("image/png", "x");  // a screenshot: a picture on the clipboard, no file the page can read
        document.querySelector("#input").dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      } },
      { wait: 300, check: "a pasted screenshot is attached", fn: () => [...document.querySelectorAll(".attachment")].some((a) => a.dataset.name === "pasted image.png") },
      { run: () => {
        const dt = new DataTransfer();
        dt.setData("text/plain", "just some words");
        const ev = new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true });
        document.querySelector("#input").dispatchEvent(ev);
        window.__textPasteKept = !ev.defaultPrevented;
      } },
      { wait: 50, check: "plain text still pastes as text", fn: () => window.__textPasteKept === true && document.querySelectorAll(".attachment").length === 3 },
    ] },

    // Double-click a chat's name (in the sidebar or above the chat) to rename it; the server tells every app.
    rename: { ...base, onSend: (f, emit) => {
      const c = CHATS.find((x) => x.chat === f.chat);
      if (f.type === "rename" && c) setTimeout(() => emit({ ...c, title: f.title }), 20);
    }, steps: (() => {
      const row = (name) => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes(name));
      const dbl = (node) => node.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
      return [
        { wait: 300, run: () => dbl(row("Fix the flaky")) },
        { wait: 100, check: "double-clicking a chat in the sidebar makes its name a field", fn: () => document.activeElement?.classList.contains("rename-input")
          && document.querySelector("#chats .chat-item.renaming .rename-input")?.value === "Fix the flaky upload test" },
        { type: [".rename-input", "Upload race"] },
        { key: [".rename-input", "Enter"] },
        { wait: 100, check: "Return renames it on the server", fn: () => sentOf("rename")[0]?.chat === "c1" && sentOf("rename")[0]?.title === "Upload race" },
        { check: "and the row and title show the new name", fn: () => !document.querySelector(".rename-input") && !!row("Upload race") && document.querySelector("#chat-title").textContent === "Upload race" },
        { run: () => dbl(document.querySelector("#chat-title")) },
        { wait: 100, check: "the title above the chat renames it too", fn: () => document.querySelector("#chat-title .rename-input")?.value === "Upload race" },
        { type: ["#chat-title .rename-input", "Something else"] },
        { key: ["#chat-title .rename-input", "Escape"] },
        { wait: 100, check: "Escape puts the old name back and sends nothing", fn: () => sentOf("rename").length === 1 && document.querySelector("#chat-title").textContent === "Upload race" },
        { check: "nor stops anything", fn: () => !sentOf("cancel").length },
        { run: () => dbl(row("Homelab backup")) },
        { wait: 100, type: [".rename-input", "Backups: NAS and offsite"] },
        { frame: { type: "chat", ...CHATS[1], busy: false } },  // another chat changing redraws the list
        { wait: 100, check: "a field being typed in survives the list redrawing", fn: () => document.activeElement?.classList.contains("rename-input") && document.activeElement.value === "Backups: NAS and offsite" },
      ];
    })() },

    // Hover a sent message, Edit: the edited message goes to a new chat branched from that point.
    edit: { ...base,
      history: { ...HISTORY, "c1-edit": [
        { role: "user", text: "why does test_upload fail about one run in three on CI only?" },
        { role: "assistant", text: "On CI the runner is slower, so the hourly sweep catches the upload more often. The same fix applies: skip files younger than a minute.", duration_ms: 21300 },
      ] },
      onSend: (f, emit) => {
        if (f.type !== "branch") return;
        const reply = "On CI the runner is slower, so the hourly sweep catches the upload more often. The same fix applies: skip files younger than a minute.";
        const opened = { ...CHATS[0], chat: "c1-edit", title: "Fix the flaky upload test (edit)", updated: now, context: null };
        emit({ ...opened, opened: true });
        emit(opened);
        setTimeout(() => emit({ type: "start", chat: "c1-edit", text: f.text }), 30);
        setTimeout(() => emit({ type: "delta", chat: "c1-edit", text: reply }), 80);
        setTimeout(() => emit({ type: "done", chat: "c1-edit", text: reply, error: "", busy: false, duration_ms: 21300 }), 140);
      },
      steps: [
        { wait: 400, check: "a sent message offers Edit", fn: () => !!document.querySelector(".msg.user .act.edit") },
        { check: "a reply doesn't", fn: () => !document.querySelector(".msg.assistant .act.edit") },
        { run: () => document.querySelector(".msg.user .act.edit").click() },
        { wait: 100, check: "Edit opens the message in place", fn: () => document.querySelector(".msg.user .edit-input")?.value === "why does test_upload fail about one run in five?"
          && document.querySelector(".msg.user .bubble").hidden && document.activeElement?.classList.contains("edit-input") },
        { key: [".edit-input", "Escape"] },
        { wait: 50, check: "Escape puts it back as it was", fn: () => !document.querySelector(".edit-box") && !document.querySelector(".msg.user .bubble").hidden && !sentOf("cancel").length },
        { run: () => document.querySelector(".msg.user .act.edit").click() },
        { wait: 100, type: [".edit-input", "why does test_upload fail about one run in three on CI only?"] },
        { key: [".edit-input", "Enter"] },
        { wait: 50, check: "Return sends it as a branch of this chat from that message", fn: () => {
          const b = sentOf("branch")[0];
          return b?.chat === "c1" && b.at === 0 && b.was === "why does test_upload fail about one run in five?" && b.text === "why does test_upload fail about one run in three on CI only?";
        } },
        { check: "nothing goes to the chat itself", fn: () => !sentOf("message").length },
        { wait: 300, check: "the new chat opens with the edited message and its reply", fn: () => document.querySelector("#chat-title").textContent === "Fix the flaky upload test (edit)"
          && document.querySelector(".msg.user .bubble")?.textContent === "why does test_upload fail about one run in three on CI only?"
          && document.querySelector(".msg.assistant")?.textContent.includes("the runner is slower") },
        { check: "its reply keeps its time after the history is fetched again", fn: () => document.querySelector(".msg.assistant .took")?.textContent === "21.3s"
          && window.__http.some((h) => h.path === "history" && h.query?.chat === "c1-edit") },
        { check: "and the sidebar lists it beside the chat it came from", fn: () => [...document.querySelectorAll("#chats .chat-name")].map((n) => n.textContent).filter((t) => t.startsWith("Fix the flaky")).length === 2 },
        { run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("upload test") && !i.textContent.includes("(edit)")).click() },
        { wait: 300, check: "the chat it came from is as it was", fn: () => document.querySelector(".msg.user .bubble")?.textContent === "why does test_upload fail about one run in five?" && document.querySelectorAll(".msg").length === 2 },
        { run: () => document.querySelector(".msg.user .act.edit").click() },
        { wait: 100, type: [".edit-input", "why does test_upload fail about one run in five, and only since Tuesday?"] },
      ] },

    collapsed: { ...base, steps: [{ wait: 300, click: ".side-top [data-action=toggle_sidebar]" }, { wait: 400, check: "the sidebar folds away", fn: () => document.querySelector(".main").getBoundingClientRect().left < 20 }] },
    // Half way through hiding it (held there: headless Chrome doesn't run transitions on its virtual clock): the chat
    // card slides over a sidebar that keeps its full width, as the phone's drawer.
    sliding: { ...base, steps: [
      { wait: 300, run: () => { const a = document.querySelector(".app"); a.style.transition = "none"; a.style.gridTemplateColumns = "120px 1fr"; } },
      { wait: 100, check: "the card is part way across", fn: () => Math.round(document.querySelector(".main").getBoundingClientRect().left) === 120 },
      { check: "and the sidebar underneath keeps its width", fn: () => Math.round(document.querySelector(".sidebar").getBoundingClientRect().width) === parseInt(getComputedStyle(document.documentElement).getPropertyValue("--side-w")) },
    ] },

    usage: { ...base, http: USAGE_HTTP, steps: [
      { wait: 300, click: "#context" },
      { wait: 100, click: ".context-usage" },
      { wait: 200, check: "the context ring's popover opens Usage", fn: () => !document.querySelector("#settings").hidden && document.querySelector("#settings-card h2")?.textContent === "Usage" },
      { check: "it asks for each provider on its own, as the chat on screen", fn: () => ["claude", "codex", "grok"].every((p) => window.__http.some((r) => r.path === "usage" && r.query?.provider === p && r.query?.chat === "c1")) },
      { check: "a card per provider, in the house order", fn: () => [...document.querySelectorAll(".usage-head b")].map((b) => b.textContent).join() === "Claude,Codex,Grok" },
      { check: "a window's name is short, with its percent", fn: () => { const b = document.querySelector(".usage-bar"); return b.querySelector(".usage-bar-title").textContent === "Session" && b.querySelector(".usage-pct").textContent === "34%"; } },
      { check: "when it resets sits beneath the bar", fn: () => document.querySelector(".usage-bar .usage-resets").textContent.startsWith("Resets in 2h") },
      { check: "amber from 75%, red from 90%", fn: () => { const bars = [...document.querySelectorAll(".usage-bar")]; return bars[1].classList.contains("warn") && bars[2].classList.contains("full") && !bars[0].matches(".warn,.full"); } },
      { check: "the plan and a snapshot's time show", fn: () => document.querySelector(".usage-plan")?.textContent === "Max" && document.querySelectorAll(".usage-asof").length === 1 },
      { check: "a provider that can't say says why", fn: () => document.querySelector(".usage-error")?.textContent.includes("grok login") },
      { check: "banked resets get a row each", fn: () => document.querySelectorAll(".usage-reset").length === 2 },
      { run: () => document.querySelector("#settings-card .set-head .icon-btn:last-child").click() },
      { wait: 80, run: () => { window.__usageReads = window.__http.filter((r) => r.path === "usage").length; } },
      { click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=accounts]" },
      { wait: 150, check: "Settings has a way into Usage", fn: () => [...document.querySelectorAll(".set-section h3")].some((h) => h.textContent === "Usage") },
      { run: () => [...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Subscription usage")).querySelector("button").click() },
      { wait: 150, check: "which opens it again, refreshed", fn: () => document.querySelector("#settings-card h2")?.textContent === "Usage" && window.__http.filter((r) => r.path === "usage").length === window.__usageReads + 3 },
      { run: () => document.querySelector(".usage-use").click() },
      { wait: 80, check: "Use asks once more first", fn: () => document.querySelector(".usage-use").textContent === "Use now" && !!document.querySelector(".usage-sure") && !window.__http.some((r) => r.path === "usage/reset") },
      { run: () => document.querySelector(".usage-use").click() },
      { wait: 150, check: "then spends exactly that reset", fn: () => window.__http.some((r) => r.path === "usage/reset" && r.body?.provider === "claude" && r.body?.id === "g1") },
      { check: "and says how it went, with the fresh numbers", fn: () => document.querySelector(".usage-outcome.ok")?.textContent.includes("Session cleared") && document.querySelector(".usage-pct").textContent === "0%" },
    ] },

    scheduled: { ...base, http: SCHED_HTTP(), steps: [
      { wait: 300, click: ".side-row[data-action=scheduled]" },
      { wait: 200, check: "the sidebar opens Coming up", fn: () => !document.querySelector("#scheduled").hidden && document.querySelector("#chat-title").textContent === "Coming up" && document.querySelector(".side-row[data-action=scheduled]").classList.contains("active") },
      { check: "the header counts them", fn: () => document.querySelector("#chat-folder").textContent === "2 reminders · 2 scheduled prompts" },
      { check: "reminders and prompts are listed apart, scout check-ins left to their scouts", fn: () => [...document.querySelectorAll(".sched-group h3")].map((h) => h.textContent).join() === "Reminders,Scheduled prompts" && !document.querySelector("#scheduled").textContent.includes("Vision desktop app") },
      { check: "each says how it repeats and when it's next", fn: () => { const r = document.querySelector(".sched-item[data-id=s2]"); return r.textContent.includes("Reminder · Once, Nov 2 at 6:00 PM") && r.querySelector(".sched-next").textContent.startsWith("Next ")
        && document.querySelector(".sched-item[data-id=s4]").textContent.includes("Every 2 hours"); } },
      { check: "a prompt says which chat it goes to", fn: () => [...document.querySelectorAll(".sched-item")].some((r) => r.textContent.includes("Weekdays at") && r.textContent.includes("in “Fix the flaky upload test”")) },
      { check: "a paused one sits last, marked paused", fn: () => { const rows = [...document.querySelectorAll(".sched-group")[1].querySelectorAll(".sched-item")]; return rows.at(-1).classList.contains("off") && rows.at(-1).textContent.includes("Paused"); } },
      { run: () => { window.__sched.push({ id: "s9", title: "Water the plants", prompt: "Water the plants", kind: "reminder", repeat: "daily", time: "19:00", enabled: true, next_run: now + 5 * 3600 }); } },
      { frame: { type: "scheduled" } },
      { wait: 150, check: "a scheduled frame brings in a new one", fn: () => document.body.textContent.includes("Water the plants") && document.querySelector("#chat-folder").textContent.startsWith("3 reminders") },
      { run: () => document.querySelector(".sched-item[data-id=s2] .sched-run").click() },
      { wait: 100, check: "Run now runs it", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "scheduled/s2/run") },
      { run: () => document.querySelector(".sched-item[data-id=s9] .sched-cancel").click() },
      { wait: 150, check: "Cancel takes it off the computer and the list", fn: () => window.__http.some((r) => r.method === "DELETE" && r.path === "scheduled/s9") && !document.querySelector(".sched-item[data-id=s9]") },
      { run: () => document.querySelector(".sched-item[data-id=s3] .toggle").click() },
      { wait: 100, check: "the switch resumes a paused one", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "scheduled" && r.body?.id === "s3" && r.body?.enabled === true) },
      { check: "a reminder can't be added with no words", fn: () => document.querySelector(".sched-add").disabled },
      { type: [".sched-words", "Take the bins out"] },
      { run: () => { const r = document.querySelector(".sched-repeat"); r.value = "weekly"; r.dispatchEvent(new Event("change")); const d = document.querySelector(".sched-day"); d.value = "2"; document.querySelector(".sched-time").value = "20:30"; } },
      { run: () => document.querySelector(".sched-add").click() },
      { wait: 150, check: "the form adds a weekly reminder", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "scheduled" && r.body?.kind === "reminder" && r.body?.repeat === "weekly" && r.body?.weekday === 2 && r.body?.time === "20:30" && r.body?.prompt === "Take the bins out") },
      { check: "and it shows, with the box cleared", fn: () => document.body.textContent.includes("Wednesdays at") && document.querySelector(".sched-words").value === "" },
      { run: () => document.querySelectorAll(".sched-kinds button")[1].click() },
      { wait: 50, check: "a prompt picks its chat, the last one open first", fn: () => !document.querySelector(".sched-chat").hidden && document.querySelector(".sched-chat").value === "c1" && document.querySelector(".sched-words").placeholder === "What should Vision do?" },
      { run: () => { const r = document.querySelector(".sched-repeat"); r.value = "daily"; r.dispatchEvent(new Event("change")); } },
      { type: [".sched-words", "Check the nightly build and say if it failed"] },
      { run: () => document.querySelector(".sched-add").click() },
      { wait: 150, check: "the form sends a prompt into that chat", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "scheduled" && r.body?.kind === "task" && r.body?.chat === "c1" && r.body?.repeat === "daily" && !("date" in r.body)) },
      { run: () => document.querySelectorAll(".sched-kinds button")[0].click() },
    ] },

    noscheduled: { ...base, http: { "GET scheduled": [] }, steps: [
      { wait: 300, click: ".side-row[data-action=scheduled]" },
      { wait: 200, check: "with nothing set, it says how to set something", fn: () => document.querySelector("#scheduled .board-empty h3")?.textContent === "Nothing coming up" && document.querySelector("#chat-folder").textContent === "Nothing coming up" },
    ] },
    claudemic: { ...base, os: "windows", voiceOn: false, transcribe: false, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 150, click: ".set-nav-item[data-page=voice]" },
      { wait: 150, check: "Whisper is selected by default", fn: () => document.querySelector(".set-body .segmented .on")?.textContent === "Whisper" },
      { click: ".set-body .segmented button:last-child" },
      { check: "Claude works with local voice power off", fn: () => localStorage.getItem("dictation-engine") === "claude" && !mic().hidden },
      { click: ".set-close" },
      { type: ["#input", "Note:"] },
      { run: () => micPress() },
      { wait: 600, check: "live words in draft", fn: () => box().value === "Note: live words" },
      { run: () => micRelease() },
      { wait: 100, check: "final replaces preview once", fn: () => box().value === "Note: the final words" && !window.__sent.some((f) => f.type === "message") },
      { run: () => micPress() },
      { wait: 120, check: "second recording reuses the open session", fn: () => box().value === "Note: the final words live words" && window.__voiceOpens === 1 && !document.querySelector(".claude-setup") },
      { run: () => window.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape"})) },
      { wait: 50, check: "Escape restores original", fn: () => box().value === "Note: the final words" && !mic().classList.contains("live") },
      { run: () => micPress() },
      { wait: 120, run: () => window.__voice("waiting", "live words") },
      { check: "Claude stopping by itself shows as finishing", fn: () => mic().textContent.includes("Finishing") },
      { run: () => { window.__voice("final", "live words kept"); window.__voice("ready"); } },
      { check: "and its words go in", fn: () => box().value === "Note: the final words live words kept" && !mic().textContent.trim() },
      { run: () => micPress() },
      { wait: 120, run: () => window.__voice("final", "") },
      { check: "nothing heard takes the preview back and says so", fn: () => box().value === "Note: the final words live words kept" && document.body.textContent.includes("Didn't catch any words.") },
      { run: () => micPress() },
      { wait: 120, run: () => window.__voice("error", "Claude Code voice closed.") },
      { check: "words shown stay when Claude goes away", fn: () => box().value === "Note: the final words live words kept live words" && document.body.textContent.includes("Claude Code voice closed.") },
      { click: "[data-action=settings]" },
      { wait: 150, click: ".set-nav-item[data-page=voice]" },
      { wait: 150, check: "Claude stays selected when reopened", fn: () => document.querySelector(".set-body .segmented .on")?.textContent === "Claude Code" },
      { click: ".set-body .segmented button:first-child" },
      { check: "switching back respects Whisper availability", fn: () => mic().hidden && localStorage.getItem("dictation-engine") === "whisper" },
      { click: ".set-body .segmented button:last-child" },
    ] },

    // Dictation (mic.ts): hold, let go, the words land in the composer unsent. The scene ends idle with them there.
    mic: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "remind me to water the plants at six", steps: [
      { wait: 300, check: "the mic button sits by the model, ready", fn: () => { const b = mic(); return !b.hidden && !b.classList.contains("off") && b.title.includes("Hold to dictate") && b.previousElementSibling?.id === "model"; } },
      { type: ["#input", "Note:"] },
      { run: () => micPress() },
      { wait: 900, check: "the first words are in while still talking, with no dots after them", fn: () => /^Note: remind me( \w+)*$/.test(box().value) && mic().classList.contains("live") },
      { check: "nothing looks like a recording: no time, no dot, only the icon", fn: () => !mic().textContent.trim() && !document.querySelector(".mic-dot, .mic-level") && Number(mic().style.getPropertyValue("--level")) > 0 },
      { run: () => { window.__before = box().value.length; } },
      { wait: 900, check: "and more come as you go on", fn: () => box().value.length > window.__before && !window.__transcribed.length },
      { run: () => micRelease() },
      { wait: 30, check: "letting go leaves the words there and the button plain", fn: () => !mic().classList.contains("live") && !mic().textContent.trim() && box().value.startsWith("Note: remind me to") },
      { wait: 500, check: "the words land after what was typed, a space apart", fn: () => document.querySelector("#input").value === "Note: remind me to water the plants at six" },
      { check: "nothing was sent, and Send is ready for it", fn: () => !window.__sent.some((f) => f.type === "message") && !document.querySelector("#composer").classList.contains("blank") },
      { check: "what is sent is a 16 kHz mono 16-bit WAV", fn: () => { const w = window.__transcribed[0]; return w.riff === "RIFF" && w.rate === 16000 && w.channels === 1 && w.bits === 16 && w.bytes > 16000; } },
      { check: "back to the plain button", fn: () => !mic().classList.contains("live") && !mic().textContent.trim() },
      { run: () => window.dispatchEvent(new KeyboardEvent("keydown", { key: " ", code: "Space", ctrlKey: true, shiftKey: true, bubbles: true })) },
      { wait: 600, check: "holding Ctrl+Shift+Space dictates too", fn: () => mic().classList.contains("live") },
      { run: () => window.dispatchEvent(new KeyboardEvent("keyup", { key: " ", code: "Space", ctrlKey: true, shiftKey: true, bubbles: true })) },
      { wait: 500, check: "and letting go of it transcribes", fn: () => window.__transcribed.length === 2 && document.querySelector("#input").value.endsWith("six remind me to water the plants at six") },
      { run: () => { micPress(); micRelease(); } },
      { wait: 600, check: "a click keeps listening until the next, the words coming in", fn: () => mic().classList.contains("live") && /six remind me.* six remind/.test(box().value) },
      { run: () => document.querySelector("#input").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) },
      { wait: 100, check: "Esc takes those words back out", fn: () => !mic().classList.contains("live") && window.__transcribed.length === 2 && box().value === "Note: remind me to water the plants at six remind me to water the plants at six" },
      { check: "and doesn't stop a reply", fn: () => !window.__sent.some((f) => f.type === "cancel") },
    ] },
    // Dictation lands at the caret, or on the end when the composer isn't being typed in.
    miccaret: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "remind me to water the plants at six", steps: [
      { wait: 300, run: () => {} },
      { run: () => { const i = document.querySelector("#input"); i.value = "Please today"; i.focus(); i.setSelectionRange(6, 6); micPress(); } },
      { wait: 600, run: () => micRelease() },
      { wait: 500, check: "with the caret mid-message the words land there, spaced on both sides", fn: () => document.querySelector("#input").value === "Please remind me to water the plants at six today" },
      { run: () => { const i = document.querySelector("#input"); i.value = "Please today"; i.focus(); i.setSelectionRange(7, 7); micPress(); } },
      { wait: 600, run: () => micRelease() },
      { wait: 500, check: "after a space too, with the caret left after them", fn: () => { const i = document.querySelector("#input"); return i.value === "Please remind me to water the plants at six today" && i.selectionStart === i.value.length - 5; } },
      { run: () => { const i = document.querySelector("#input"); i.value = "Please today"; i.setSelectionRange(6, 6); i.blur(); micPress(); } },
      { wait: 600, run: () => micRelease() },
      { wait: 500, check: "with the caret elsewhere they go on the end", fn: () => document.querySelector("#input").value === "Please today remind me to water the plants at six" },
    ] },
    // Voice mode (call.ts): a call in the chat on screen. What is said goes out as a spoken turn, the reply's
    // sentences are played, talking over them stops the reply, and hanging up hushes the chat.
    call: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "what's left on the upload fix", steps: [
      { wait: 300, check: "the voice mode button sits after the mic", fn: () => { const b = document.querySelector("#talk"); return !b.hidden && !b.classList.contains("off") && b.previousElementSibling?.id === "mic" && document.querySelector("#call").hidden; } },
      { run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 400, check: "the composer becomes the call: the big mic, Vision's voice and hang up; no text box", fn: () => !document.querySelector("#call").hidden && gone(mic()) && document.querySelector("#talk").hidden
        && callState() === "" && gone(document.querySelector("#input")) && !document.querySelector("#call-voice").hidden && !document.querySelector("#call-end").hidden
        && document.querySelector("#composer").classList.contains("incall") },
      { check: "and tells the computer voice mode is open, once, so it keeps the voice loaded between turns", fn: () => JSON.stringify(window.__sent.filter((f) => f.type === "voice_mode")) === '[{"type":"voice_mode","on":true,"ears":true}]' },
      { run: () => { window.__micGain = 1; } },
      { wait: 500, check: "it hears you start, without a Listening label", fn: () => callState() === "" },
      { run: () => { window.__micGain = 0; } },
      { wait: 1300, check: "when you stop, what you said goes out as a spoken turn", fn: () => { const m = window.__sent.filter((f) => f.type === "message"); return window.__transcribed.length === 1 && m.length === 1
        && m[0].chat === "c1" && m[0].text === "what's left on the upload fix" && m[0].speak === true && m[0].voice === true && m[0].talk === true; } },
      { check: "and shows in the chat", fn: () => [...document.querySelectorAll("#transcript .msg.user")].pop()?.textContent.includes("what's left on the upload fix") },
      { check: "the orb shows it's thinking, with no word under it", fn: () => document.querySelector("#call").dataset.phase === "waiting" && callState() === "" },
      { frame: { type: "start", chat: "c1", text: "what's left on the upload fix", speak: true } },
      { frame: { type: "audio", chat: "c1", seq: 1, wav: "UklGRg==" } },
      { wait: 200, check: "the filler is played", fn: () => window.__played.length === 1 && (document.querySelector("#call").dataset.phase === "speaking" && callState() === "") },
      { frame: { type: "delta", chat: "c1", text: "Just the retry test. " } },
      { frame: { type: "audio", chat: "c1", seq: 2, wav: "UklGRg==" } },
      { wait: 200, check: "each sentence plays after the one before", fn: () => window.__played.length === 2 && window.__played[1] >= window.__played[0] + 3.9 },
      { check: "another chat's speech is not played", fn: () => { window.__emit("frame", { type: "audio", chat: "c2", seq: 1, wav: "UklGRg==" }); return window.__played.length === 2; } },
      { run: () => { window.__micGain = 1; } },
      { wait: 700, check: "talking over Vision stops its voice and the reply", fn: () => window.__stopped === 2 && window.__sent.filter((f) => f.type === "cancel" && f.chat === "c1").length === 1 },
      { frame: { type: "audio", chat: "c1", seq: 3, wav: "UklGRg==" } },
      { wait: 150, check: "what was left of the stopped reply stays unsaid", fn: () => window.__played.length === 2 },
    ] },
    // A cold start: the call says what the computer is loading, then that it's ready.
    callload: { ...base, voiceOn: true, transcribe: true, mic: {}, steps: [
      { wait: 300, run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 300, frame: { type: "voice_loading", part: "ears", name: "large-v3-turbo", stage: "loading" } },
      { wait: 100, check: "loading speech recognition says so", fn: () => callState() === "Loading speech recognition (large-v3-turbo)…" },
      { frame: { type: "voice_loading", part: "ears", name: "large-v3-turbo", stage: "ready" } },
      { frame: { type: "voice_loading", part: "voice", name: "streamer", stage: "loading" } },
      { wait: 100, check: "then the voice", fn: () => callState() === "Loading voice (streamer)…" },
      { frame: { type: "voice_loading", part: "voice", name: "streamer", stage: "warming" } },
      { wait: 100, check: "then warming it up", fn: () => callState() === "Warming up voice (streamer)…" },
      { frame: { type: "voice_loading", part: "voice", name: "streamer", stage: "ready" } },
      { frame: { type: "voice_loading", stage: "done" } },
      { wait: 100, check: "then ready", fn: () => callState() === "Ready" },
      { wait: 1600, check: "which passes", fn: () => callState() === "" },
      { frame: { type: "voice_loading", part: "voice", name: "streamer", stage: "failed", error: "out of memory" } },
      { wait: 100, check: "a failed load says why", fn: () => document.body.textContent.includes("The voice didn't load: out of memory") },
      { frame: { type: "voice_loading", part: "voice", name: "streamer", stage: "warming" } },
    ] },
    // The computer's end_silence_ms decides how long a quiet ends what you say (2 s here, not the usual 0.8).
    callpause: { ...base, voiceOn: true, transcribe: true, mic: {}, endSilence: 2000, heard: "hello", steps: [
      { wait: 300, run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 400, run: () => { window.__micGain = 1; } },
      { wait: 600, run: () => { window.__micGain = 0; } },
      { wait: 1300, check: "a pause shorter than the setting doesn't send", fn: () => !window.__sent.some((f) => f.type === "message") },
      { wait: 1300, check: "one longer than it does", fn: () => window.__sent.filter((f) => f.type === "message").length === 1 },
    ] },
    // The rest of a call: what you cut in with is sent, typing is answered out loud, mute, hanging up.
    callend: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "no, the other one", steps: [
      { wait: 300, run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 300, frame: { type: "start", chat: "c1", text: "which test", speak: true } },
      { frame: { type: "delta", chat: "c1", text: "The retry test. " } },
      { frame: { type: "audio", chat: "c1", seq: 1, wav: "UklGRg==" } },
      { wait: 200, run: () => { window.__micGain = 1; } },
      { wait: 700, frame: { type: "done", chat: "c1", text: "The retry test.", error: "", busy: false } },
      { run: () => { window.__micGain = 0; } },
      { wait: 1400, check: "what you cut in with is sent once you stop", fn: () => { const m = window.__sent.filter((f) => f.type === "message"); return window.__stopped === 1 && m.length === 1 && m[0].voice === true && m[0].text === "no, the other one"; } },
      { frame: { type: "start", chat: "c1", text: "no, the other one", speak: true } },
      { frame: { type: "done", chat: "c1", text: "Got it.", error: "", busy: false } },
      { click: "#call-voice" },
      { wait: 100, check: "muting Vision's voice says so", fn: () => document.querySelector("#call-voice").getAttribute("aria-pressed") === "true" },
      { run: () => { window.__playedBefore = window.__played.length; } },
      { frame: { type: "start", chat: "c1", text: "and the docs?", speak: true } },
      { frame: { type: "audio", chat: "c1", seq: 1, wav: "UklGRg==" } },
      { wait: 150, check: "and its speech is not played", fn: () => window.__played.length === window.__playedBefore },
      { frame: { type: "done", chat: "c1", text: "Sure.", error: "", busy: false } },
      { click: "#call-voice" },
      { click: "#call-mute" },
      { wait: 150, check: "mute says so", fn: () => callState() === "Muted" && document.querySelector("#call-mute").getAttribute("aria-pressed") === "true" },
      { run: () => { window.__micGain = 1; } },
      { wait: 600, check: "and hears nothing", fn: () => callState() === "Muted" && window.__transcribed.length === 1 },
      { click: "#call-end" },
      { wait: 600, check: "hanging up hushes the chat and gives the composer back", fn: () => window.__sent.some((f) => f.type === "hush" && f.chat === "c1") && document.querySelector("#call").hidden
        && !gone(document.querySelector("#input")) && !gone(mic()) && document.querySelector("#call-end").hidden && !document.querySelector("#composer").classList.contains("incall") },
      { check: "and that voice mode is closed", fn: () => window.__sent.filter((f) => f.type === "voice_mode").map((f) => f.on).join() === "true,false" },
    ] },
    // Settings › Voice picks this window's microphone and speakers; dictation, voice mode and read-aloud use them.
    devices: { ...base, voiceOn: true, transcribe: true, heard: "hello", mic: { devices: [
      { kind: "audioinput", deviceId: "default", label: "Default" }, { kind: "audioinput", deviceId: "m1", label: "Laptop microphone" }, { kind: "audioinput", deviceId: "m2", label: "USB headset" },
      { kind: "audiooutput", deviceId: "s1", label: "Laptop speakers" }, { kind: "audiooutput", deviceId: "s2", label: "USB headset" }, { kind: "videoinput", deviceId: "v1", label: "Camera" }] }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 300, check: "the microphones and speakers are listed under the system default", fn: () => { const names = (id) => [...document.querySelectorAll(`#${id} option`)].map((o) => o.textContent).join();
        return names("pick-mic") === "System default,Laptop microphone,USB headset" && names("pick-speaker") === "System default,Laptop speakers,USB headset" && document.querySelector("#pick-mic").value === ""; } },
      { run: () => { for (const [id, v] of [["pick-mic", "m2"], ["pick-speaker", "s2"]]) { const s = document.querySelector(`#${id}`); s.value = v; s.dispatchEvent(new Event("change")); } } },
      { run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) },
      { wait: 100, run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 300, check: "a call listens through the one picked and plays through the other", fn: () => window.__opened.join() === "m2" && window.__sinks.join() === "s2" },
      { click: "#call-end" },
      { wait: 100, run: () => micPress() },
      { wait: 300, check: "dictation listens through it too", fn: () => window.__opened.join() === "m2,m2" },
      { run: () => micRelease() },
      { wait: 500, click: "[data-action=settings]" },
      { wait: 400, check: "and the picks are still there", fn: () => document.querySelector("#pick-mic")?.value === "m2" && document.querySelector("#pick-speaker")?.value === "s2" },
    ] },
    // The call while Vision talks, for the picture.
    callspeaking: { ...base, voiceOn: true, transcribe: true, mic: {}, steps: [
      { wait: 300, run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 300, frame: { type: "audio", chat: "c1", seq: 1, wav: "UklGRg==" } },
      { wait: 300, check: "it is speaking, with no word under the orb", fn: () => (document.querySelector("#call").dataset.phase === "speaking" && callState() === "") },
    ] },
    // No echo canceller: nothing is heard while Vision talks, so its own voice can't cut it off.
    callhalfduplex: { ...base, voiceOn: true, transcribe: true, mic: { echoCancelled: false }, steps: [
      { wait: 300, run: () => { window.__micGain = 0; document.querySelector("#talk").click(); } },
      { wait: 300, frame: { type: "start", chat: "c1", text: "hello", speak: true } },
      { frame: { type: "delta", chat: "c1", text: "Hi. " } },
      { frame: { type: "audio", chat: "c1", seq: 1, wav: "UklGRg==" } },
      { wait: 200, run: () => { window.__micGain = 1; } },
      { wait: 900, check: "sound over Vision's voice changes nothing", fn: () => (document.querySelector("#call").dataset.phase === "speaking" && callState() === "") && window.__stopped === 0 && !window.__sent.some((f) => f.type === "cancel") },
    ] },
    // Unsent messages stay with their chat: through a switch, a new chat opening, and a chat going away.
    unsent: { ...base, steps: [
      { wait: 300, run: () => openRow("Fix the flaky upload test") },
      { wait: 100, type: ["#input", "Also check the CI log"] },
      { run: () => window.__emit("tauri://drag-drop", { paths: ["/home/me/trace.log"] }) },
      { wait: 200, run: () => openRow("Compare NAS drives") },
      { wait: 100, check: "another chat opens with an empty composer", fn: () => box().value === "" && document.querySelector("#attachments").hidden },
      { check: "and the one left behind says Draft", fn: () => drafted().join() === "Fix the flaky upload test" },
      { type: ["#input", "Which one is quietest?"] },
      { run: () => openRow("Fix the flaky upload test") },
      { wait: 100, check: "going back finds the words and the file", fn: () => box().value === "Also check the CI log" && document.querySelector("#attachments").textContent.includes("trace.log") },
      { check: "and Draft moves to the other chat", fn: () => drafted().join() === "Compare NAS drives" },
      { wait: 400, check: "both are kept for the next launch", fn: () => { const s = localStorage.getItem("unsent") ?? ""; return s.includes("Also check the CI log") && s.includes("x-trace.log") && s.includes("quietest"); } },
      { key: ["#input", "Enter"] },
      { wait: 400, check: "sending takes only this chat's, to this chat", fn: () => { const m = window.__sent.filter((f) => f.type === "message"); const s = localStorage.getItem("unsent");
        return m.length === 1 && m[0].chat === "c1" && m[0].text === "Also check the CI log" && m[0].images.length === 1 && !s.includes("CI log") && s.includes("quietest"); } },
      { click: ".side-row[data-action=new_chat]" },
      { wait: 100, type: ["#input", "Plan a trip"] },
      { key: ["#input", "Enter"] },
      { type: ["#input", "and somewhere warm"] },
      { frame: { ...CHATS[0], chat: "n1", title: "", opened: true } },
      { wait: 100, check: "words typed while a new chat opens go along into it", fn: () => box().value === "and somewhere warm" && window.__sent.some((f) => f.type === "message" && f.chat === "n1" && f.text === "Plan a trip") },
      { frame: { type: "chat_closed", chat: "n1" } },
      { wait: 100, check: "a chat closed elsewhere leaves them on the new-chat page", fn: () => box().value === "and somewhere warm" && box().placeholder.startsWith("What should") },
      { run: () => openRow("Fix the flaky upload test") },
      { wait: 100, check: "and its own composer is empty again", fn: () => box().value === "" },
      { frame: { ...CHATS[4], chat: "c5b" } },
      { frame: { type: "chat_closed", chat: "c5", moved_to: "c5b" } },
      { run: () => openRow("Compare NAS drives") },
      { wait: 100, check: "a chat that moves takes its unsent message along", fn: () => box().value === "Which one is quietest?" },
    ] },
    // The app was closed with words unsent: they're back, with the picture that went with them; a month-old one isn't.
    unsentkept: { ...base, stored: { unsent: JSON.stringify({
      "http://127.0.0.1:8765\nc1": { text: "Also check the CI log", files: [{ name: "shot.png", path: "/up/shot.png" }], at: Date.now() - 3600e3 },
      "http://127.0.0.1:8765\nc5": { text: "Which one is quietest?", files: [], at: Date.now() - 3600e3 },
      "http://127.0.0.1:8765\nc6": { text: "stale", files: [], at: Date.now() - 40 * 864e5 } }) }, steps: [
      { wait: 300, run: () => openRow("Fix the flaky upload test") },
      { wait: 200, check: "the words and the picture are back", fn: () => box().value === "Also check the CI log" && !!document.querySelector("#attachments img") },
      { check: "the other chat says Draft, the month-old one doesn't", fn: () => drafted().join() === "Compare NAS drives" },
    ] },
    // A reply ending where nobody is looking marks its chat until it's looked at.
    unread: { ...base, chats: [...CHATS, chat("c7", BEDS, 5000)], steps: [
      { wait: 300, run: () => { look(true); openRow(FIRST); } },
      { wait: 100, check: "nothing is unread to begin with", fn: () => unreadRows() === "" },
      { run: () => { window.__flashed = 0; new MutationObserver(() => { if (unreadRows().includes(FIRST)) window.__flashed++; }).observe(document.querySelector("#chats"), { childList: true, subtree: true }); } },
      began("c1"), reply("c1"),
      { wait: 200, check: "a reply ending in front of you never marks its chat", fn: () => unreadRows() === "" && !window.__flashed },
      began("c6"),
      { wait: 100, check: "nor does one still being written", fn: () => unreadRows() === "" },
      reply("c6"),
      { wait: 100, check: "one ending in another chat marks it, with its time still there", fn: () => unreadRows() === PLAN && !!rowNamed(PLAN).querySelector(".chat-when")?.textContent },
      { check: "and says so in words", fn: () => rowNamed(PLAN).querySelector(".unread-dot").getAttribute("aria-label") === "Unread" },
      began("c6"), { frame: { type: "chat", ...CHATS[5], busy: true } },
      { wait: 100, check: "busy again, the spinner wins", fn: () => unreadRows() === "" && !!rowNamed(PLAN).querySelector(".spinner") },
      reply("c6", { busy: true }),
      { wait: 100, check: "also between a reply and the message queued behind it", fn: () => unreadRows() === "" },
      { frame: { type: "question", chat: "c6", questions: [{ question: "Which disk?", options: [] }] } },
      { frame: { type: "chat", ...CHATS[5], busy: true, waiting: true } },
      { wait: 100, check: "a question's dot wins too", fn: () => unreadRows() === "" && !!rowNamed(PLAN).querySelector(".dot.ask") },
      { frame: { type: "answered", chat: "c6" } }, reply("c6", { error: "Out of tokens" }), { frame: { type: "chat", ...CHATS[5] } },
      { wait: 100, check: "a reply that ends in an error counts", fn: () => unreadRows() === PLAN },
      { run: () => openRow(PLAN) },
      { check: "opening the chat clears it at once", fn: () => unreadRows() === "" },
      { run: () => look(false) }, began("c6"), reply("c6"),
      { wait: 100, check: "the open chat is marked when the window isn't in use", fn: () => unreadRows() === PLAN },
      { run: () => look(true) },
      { check: "and cleared when it is again", fn: () => unreadRows() === "" },
      { click: ".side-row[data-action=agents]" }, began("c6"), reply("c6"),
      { wait: 100, check: "the chat behind another page isn't being looked at", fn: () => unreadRows() === PLAN },
      { run: () => openRow(FIRST) },
      began("c7", { text: "", note: "Compacting the conversation" }), reply("c7", { text: "", compacted: true }),
      { frame: { type: "shell", chat: "c7", text: "ls", running: true } }, { frame: { type: "shell", chat: "c7", text: "ls", output: "a", code: 0 } },
      began("c7", { text: "", note: "Compacting the conversation" }), reply("c7", { text: "", error: "Stopped", compacted: false }),
      { wait: 100, check: "compacting and ! commands aren't replies", fn: () => unreadRows() === PLAN },
      began("sc1"), reply("sc1"),
      { wait: 100, check: "a scout's chat is left to its own signals", fn: () => unreadRows() === PLAN && !(localStorage.getItem("unread") ?? "").includes("sc1") },
    ] },
    // Away and back: c2's reply was under way, c7 only moved up, and the unread c6 isn't in the list yet.
    unreadaway: { ...base, chats: [...CHATS, chat("c7", BEDS, 5000)], steps: [
      { wait: 300, run: () => { look(true); openRow(FIRST); } }, began("c6"), reply("c6"), began("c2"),
      { run: () => window.__emit("connection", { state: "offline", detail: "" }) },
      { frame: { type: "hello", name: "studio", projects: PROJECTS, protocol: 1, chats: [CHATS[0], chat("c2", TRIP, 60), chat("c7", BEDS, 30)] } },
      { wait: 100, check: "a reply that ended while disconnected is marked, a chat that merely moved isn't", fn: () => unreadRows() === TRIP },
      { frame: { type: "hello", name: "studio", projects: PROJECTS, protocol: 1, chats: [...CHATS.filter((c) => c.chat !== "c2"), chat("c2", TRIP, 60), chat("c7", BEDS, 30)] } },
      { wait: 100, check: "a list that was short a chat didn't lose its mark", fn: () => unreadRows() === [TRIP, PLAN].join() },
      began("c7"), reply("c7"),
      { frame: chat("c7b", BEDS, 20, { source: "terminal" }) }, { frame: { type: "chat_closed", chat: "c7", moved_to: "c7b" } },
      { wait: 100, check: "a chat that moved, or closed, leaves no mark behind", fn: () => unreadRows() === [TRIP, PLAN].join() && !localStorage.getItem("unread").includes("c7") },
      { check: "what's kept for the next launch", fn: () => { const m = JSON.parse(localStorage.getItem("unread"))["http://127.0.0.1:8765\nc6"]; return m.unread === true && m.replying === false; } },
    ] },
    // How it sits: beside Draft, a long title, the active row and a name being edited.
    unreadrows: { ...base, chats: CHATS.map((c) => c.chat === "c5" ? { ...c, title: LONG_TITLE } : c), steps: (() => {
      let heights = "";
      return [
        { wait: 300, run: () => { look(true); heights = rowHeights(); openRow(LONG_TITLE); } }, { type: ["#input", "Which one is quietest?"] }, { run: () => openRow(FIRST) },
        began("c5"), reply("c5"), began("c6"), reply("c6"), began("c3"), { frame: { type: "chat", ...CHATS[2], busy: true } }, { run: () => look(false) }, began("c1"), reply("c1"),
        { wait: 200, check: "every row keeps its height", fn: () => new Set([...rowHeights().split(" "), ...heights.split(" ")]).size === 1 },
        { check: "a running chat has a spinner, not a dot, and not in the unread dot's colour", fn: () => { const ring = document.querySelector("#chats .spinner"), s = getComputedStyle(ring);
          const violet = getComputedStyle(document.querySelector("#chats .unread-dot")).backgroundColor;
          return !ring.closest(".chat-item").querySelector(".dot") && s.animationName === "spin" && ![s.borderTopColor, s.borderLeftColor].includes(violet); } },
        { check: "a long title gives way to the dot and the time", fn: () => { const r = rowNamed(LONG_TITLE), name = r.querySelector(".chat-name"), dot = r.querySelector(".unread-dot").getBoundingClientRect();
          return name.scrollWidth > name.clientWidth && name.getBoundingClientRect().right <= dot.left && dot.right < r.querySelector(".chat-when").getBoundingClientRect().left && !!r.querySelector(".chat-draft"); } },
        { check: "the X a hovered row shows stays clear of the dot", fn: () => { const r = rowNamed(PLAN), x = r.querySelector(".close"); x.style.display = "inline-grid";
          const clear = r.querySelector(".unread-dot").getBoundingClientRect().right <= x.getBoundingClientRect().left; x.style.display = ""; return clear; } },
        { run: () => rowNamed(PLAN).dispatchEvent(new MouseEvent("dblclick", { bubbles: true })) },
        { wait: 100, check: "a name being edited has the row to itself", fn: () => { const r = document.querySelector("#chats .chat-item.renaming"); return !!r && !r.querySelector(".unread-dot") && r.offsetHeight === 44; } },
        { key: [".rename-input", "Escape"] },
        { wait: 100, check: "and is still unread after", fn: () => unreadRows().includes(PLAN) },
      ];
    })() },
    // The app was closed: an unread chat still is; a reply under way then has ended since; one still going isn't
    // marked; nor is a month-old mark, or one of another computer's.
    unreadkept: { ...base, chats: CHATS.map((c) => c.chat === "c2" ? { ...c, user_text: "go on" } : c), stored: { unread: JSON.stringify({
      "http://127.0.0.1:8765\nc5": { unread: true, replying: false, at: Date.now() - 3600e3 },
      "http://127.0.0.1:8765\nc3": { unread: false, replying: true, at: Date.now() - 3600e3 },
      "http://127.0.0.1:8765\nc2": { unread: false, replying: true, at: Date.now() - 3600e3 },
      "http://127.0.0.1:8765\nc6": { unread: true, replying: false, at: Date.now() - 40 * 864e5 },
      "https://tank.example.ts.net\nc1": { unread: true, replying: false, at: Date.now() - 3600e3 } }) }, steps: [
      { wait: 300, run: () => look(true) },
      { wait: 100, check: "unread ones are back, with the reply that ended meanwhile", fn: () => unreadRows() === "Frigate camera dropouts,Compare NAS drives" },
      { check: "another computer's are kept for it", fn: () => localStorage.getItem("unread").includes("tank.example") },
      { run: () => openRow("Compare NAS drives") },
      { check: "opening one clears it for good", fn: () => unreadRows() === "Frigate camera dropouts" && !localStorage.getItem("unread").includes("8765\\nc5") },
    ] },
    // The voice off: the button is greyed and says why.
    calloff: { ...base, voiceOn: false, transcribe: true, mic: {}, steps: [
      { wait: 300, click: "#talk" },
      { wait: 100, check: "with the voice off the button says so and no call starts", fn: () => document.querySelector("#talk").classList.contains("off") && document.querySelector("#call").hidden
        && document.querySelector("#toast").textContent.includes("Voice mode needs the voice on") },
    ] },
    // Typing, sending and changing chats while the words are still coming.
    miclive: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "remind me to water the plants at six", steps: [
      { wait: 300, run: () => { const i = box(); i.value = "Please today"; i.focus(); i.setSelectionRange(6, 6); micPress(); micRelease(); } },
      { wait: 900, check: "the words come in mid-message, spaced on both sides", fn: () => /^Please remind me( \w+)* today$/.test(box().value) },
      { run: () => { const i = box(); i.setSelectionRange(0, 0); document.execCommand("insertText", false, "Hi. "); } },
      { wait: 700, check: "typing before them leaves them coming, and the caret where it was", fn: () => /^Hi\. Please remind me to( \w+)* today$/.test(box().value) && box().selectionStart === 4 && mic().classList.contains("live") },
      { run: () => document.querySelector("#send").click() },
      { wait: 50, check: "Send waits for the last words", fn: () => !window.__sent.some((f) => f.type === "message") },
      { wait: 600, check: "then sends them all", fn: () => window.__sent.find((f) => f.type === "message")?.text === "Hi. Please remind me to water the plants at six today" && box().value === "" && !mic().classList.contains("live") },
      { run: () => { micPress(); micRelease(); } },
      { wait: 900, check: "a sentence starts with a capital", fn: () => box().value.startsWith("Remind me") },
      { run: () => { window.__kept = box().value; openRow([...document.querySelectorAll("#chats .chat-item:not(.active) .chat-name")][0].textContent); } },
      { wait: 600, check: "opening another chat stops it, and nothing lands there", fn: () => box().value === "" && !mic().classList.contains("live") && window.__kept.length > 0 },
    ] },
    miccpu: { ...base, voiceOn: true, transcribe: true, mic: {}, noPreview: true, heard: "a phrase.", steps: [
      { wait: 300, run: () => { micPress(); micRelease(); } },
      { wait: 1200, run: () => { window.__micGain = 0; } },
      { wait: 1400, check: "without previews the words come at a pause, still listening", fn: () => box().value === "A phrase." && mic().classList.contains("live") && window.__transcribed.length === 1 },
      { run: () => { window.__micGain = 1; } },
      { wait: 1200, run: () => { window.__micGain = 0; } },
      { wait: 1400, check: "and the next phrase goes after it", fn: () => box().value === "A phrase. A phrase." },
      { run: () => { micPress(); micRelease(); } },
      { wait: 200, check: "stopping in the quiet adds nothing", fn: () => box().value === "A phrase. A phrase." && !mic().classList.contains("live") && window.__transcribed.length === 2 },
    ] },
    micrecording: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: "look at the upload fix and tell me what is left to do before we ship it", steps: [
      { wait: 300, type: ["#input", "Draft: "] },
      { run: () => micPress() },
      { wait: 2600, check: "the words are coming in", fn: () => mic().classList.contains("live") && box().value.startsWith("Draft: look at the upload") },
    ] },
    micfinishing: { ...base, voiceOn: true, transcribe: true, mic: {}, heard: null, steps: [
      { wait: 300, run: () => micPress() },
      { wait: 800, run: () => micRelease() },
      { wait: 100, check: "while the last words are worked out the ones so far stay", fn: () => box().value === "Words so far" && !mic().classList.contains("live") && window.__transcribed.length === 1 },
      { run: () => micPress() },
      { wait: 100, check: "and a press then does nothing", fn: () => !mic().classList.contains("live") && window.__transcribed.length === 1 },
    ] },
    micoff: { ...base, voiceOn: false, transcribe: true, mic: {}, steps: [
      { wait: 300, check: "with the voice off the mic is greyed, and says why", fn: () => !mic().hidden && mic().classList.contains("off") && mic().title.includes("turn it on in Settings") },
      { run: () => micPress() },
      { wait: 100, check: "a press says why instead of listening", fn: () => !mic().classList.contains("live") && document.querySelector("#toast").textContent.includes("voice on") },
      { run: () => micRelease() },
      { frame: { type: "voice_power", on: true } },
      { wait: 100, check: "the voice coming on makes it ready", fn: () => !mic().classList.contains("off") },
      { frame: { type: "voice_power", on: false } },
      { wait: 100, check: "and going off greys it again", fn: () => mic().classList.contains("off") },
    ] },
    micmissing: { ...base, voiceOn: true, transcribe: false, mic: {}, steps: [
      { wait: 300, check: "no Whisper on the computer: no mic button", fn: () => mic().hidden && mic().getBoundingClientRect().width === 0 },
      { run: () => window.dispatchEvent(new KeyboardEvent("keydown", { key: " ", code: "Space", ctrlKey: true, shiftKey: true, bubbles: true })) },
      { wait: 300, check: "and the shortcut does nothing", fn: () => !mic().classList.contains("live") && !window.__transcribed.length },
    ] },
    micrefused: { ...base, voiceOn: true, transcribe: true, mic: {}, transcribeError: "The voice is off on the computer.", steps: [
      { wait: 300, run: () => micPress() },
      { wait: 800, run: () => micRelease() },
      { wait: 200, check: "a refusal says why and the button is ready again", fn: () => document.querySelector("#toast").textContent === "Couldn't transcribe: The voice is off on the computer."
        && !mic().classList.contains("live") && document.querySelector("#input").value === "" },
    ] },
    micdenied: { ...base, voiceOn: true, transcribe: true, mic: { denied: true }, steps: [
      { wait: 300, run: () => micPress() },
      { wait: 200, check: "no microphone permission says so", fn: () => document.querySelector("#toast").textContent.startsWith("Vision isn't allowed to use the microphone.") && !mic().classList.contains("live") },
    ] },
  };

  function rowOf(label) { return [...document.querySelectorAll(".set-row")].find((r) => r.querySelector(".set-text > div")?.textContent.startsWith(label)); }
  function buttonIn(label, text) { return [...rowOf(label)?.querySelectorAll("button") ?? []].find((b) => b.textContent === text); }
  function box() { return document.querySelector("#input"); }
  function openRow(title) { [...document.querySelectorAll("#chats .chat-item")].find((r) => r.querySelector(".chat-name")?.textContent === title).click(); }
  /** The sidebar rows marked Draft. */
  function drafted() { return [...document.querySelectorAll("#chats .chat-item:has(.chat-draft) .chat-name")].map((n) => n.textContent); }
  function rowNamed(title) { return [...document.querySelectorAll("#chats .chat-item")].find((r) => r.querySelector(".chat-name")?.textContent === title); }
  /** The names of the sidebar rows marked unread. */
  function unreadRows() { return [...document.querySelectorAll("#chats .chat-item:has(.unread-dot) .chat-name")].map((n) => n.textContent).join(); }
  function rowHeights() { return [...document.querySelectorAll("#chats .chat-item:has(.chat-sub)")].map((r) => r.offsetHeight).join(" "); }
  /** The window in use, or not: headless, it never has the focus for real. */
  function look(on) { document.hasFocus = () => on; window.dispatchEvent(new Event(on ? "focus" : "blur")); }
  function mic() { return document.querySelector("#mic"); }
  function gone(el) { return !el || el.hidden || getComputedStyle(el).display === "none"; }
  function press(init) { window.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init })); }
  /** The key caps on the Shortcuts row for `what`, space-separated (an "or" between two combos shows too). */
  function capsOf(what) {
    const row = [...document.querySelectorAll(".set-row")].find((r) => r.querySelector(".set-text div")?.textContent === what);
    return row ? [...row.querySelectorAll(".keycap")].map((k) => k.textContent).join(" ") : "";
  }
  const callState = () => document.querySelector("#call-state").textContent;
  function micPress() { mic().dispatchEvent(new PointerEvent("pointerdown", { button: 0, pointerId: 1, bubbles: true, cancelable: true })); }
  function micRelease() { mic().dispatchEvent(new PointerEvent("pointerup", { button: 0, pointerId: 1, bubbles: true })); }
})();
