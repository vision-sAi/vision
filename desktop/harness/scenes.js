// What the fake server holds for each screenshot (fake-tauri.js plays it). Each scene: chats, history,
// http overrides, and steps run after connecting: {frame}, {click: selector}, {type: [sel, text]},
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
  ] };
  const VIDEO_CHAT = { ...HISTORY, c1: [
    { role: "user", text: "why does it jump here?\n\n[Attached video: C:\\Users\\me\\.local\\share\\vision\\uploads\\20261024-101500-a1b2c3.mp4]\n[Video length 0:02; 1 frames in time order, open them to watch it]\n[Frame 0:00: C:\\Users\\me\\.local\\share\\vision\\uploads\\20261024-101500-a1b2c3-frames\\001.jpg]\n[Attached file: C:\\Users\\me\\.local\\share\\vision\\uploads\\20261024-101500-d4e5f6-sales.csv]" },
    { role: "assistant", text: "The list redraws while the row is still sliding, so it lands twice.", duration_ms: 8200 },
  ] };
  const base = { chats: CHATS, history: HISTORY };

  // The live preview (preview.ts): the site a chat is working on, beside the chat. shots.mjs has no Vision server, so the
  // site is harness/preview-demo.html, which plays the picker's part itself; harness/preview.mjs drives the real one
  // (it sets __PREVIEW to a preview that vision/preview.py serves).
  const SHOWN = window.__PREVIEW ?? { id: "pv1", chat: "c1", kind: "site", target: "http://localhost:5173", title: "localhost:5173", path: "/preview-demo.html", name: "demo", port: +location.port };
  const PREVIEWED = {
    chats: [chat("c1", "Landing page for Acme", 60, { folder: "~/code/acme", preview: SHOWN }), ...CHATS.slice(1)],
    history: { c1: [
      { role: "user", text: "build me a landing page for Acme, something clean" },
      { role: "assistant", duration_ms: 64200, text: "It's up: a hero, three feature cards and the nav, in React with Vite. It's running beside the chat, so click anything you want changed.",
        tools: [{ id: "p1", name: "Write", detail: "src/components/Hero.tsx", done: true, at: 0 }, { id: "p2", name: "Bash", detail: "npm run dev", done: true, at: 0 },
          { id: "p3", name: "Bash", detail: "vision preview 5173", done: true, at: 0, output: "Live preview of http://localhost:5173 is open beside the chat." }] },
    ] },
  };
  const shownFrame = () => document.querySelector("#preview iframe:not([hidden])");
  const toFrame = (what) => shownFrame().contentWindow.postMessage({ vision: "preview-host", do: what }, "*");
  const paneBeside = () => document.documentElement.classList.contains("preview-beside");
  const pickChip = () => document.querySelector("#attachments .attachment.pick");

  const AGENT_HTTP = {
    "GET scheduled": [
      { id: "s1", title: "Morning brief", prompt: "Summarise my calendar and the weather", kind: "task", repeat: "weekdays", time: "08:30", enabled: true, next_run: now + 13 * 3600 },
      { id: "s2", title: "Call the dentist", prompt: "Call the dentist", kind: "reminder", repeat: "once", time: "18:00", enabled: true, next_run: now + 3600 },
      { id: "s3", title: "Check the build", prompt: "Check the nightly build", kind: "task", repeat: "daily", time: "07:00", enabled: false, next_run: null },
    ],
  };
  const permRow = (kind, rule) => document.querySelector(`[data-kind=${kind}] .perm-row[data-rule='${rule}']`);
  const permKind = (kind) => { const s = document.querySelector(".perm-form select"); s.value = kind; s.dispatchEvent(new Event("change")); };
  // Settings › Permissions: the computer's rule lists, changed as the server would (a rule in two lists is refused).
  const PERMISSIONS_HTTP = () => {
    const state = {
      allow: ["Write(docs/**)"], ask: ["Bash(git push:*)", "Edit(.env)"], deny: ["Bash(sudo:*)", "Bash(rm -rf ~:*)", "Bash(claude:*)", "WebFetch(domain:example.com)"],
      builtin: ["Bash(sudo:*)", "Bash(rm -rf ~:*)", "Bash(claude:*)"],
      claude: { path: "~/.claude/settings.json", allow: ["Bash(npm test:*)"], ask: [], deny: ["Read(.env.production)"] },
    };
    const view = () => ({ allow: state.allow, ask: state.ask, deny: state.deny, builtin: state.builtin, claude: state.claude });
    return {
      "GET permissions": view,
      "POST permissions": (_q, body) => {
        const next = { allow: body.allow ?? state.allow, ask: body.ask ?? state.ask, deny: body.deny ?? state.deny };
        const all = [...next.allow, ...next.ask, ...next.deny];
        const bad = all.find((r) => !/^[A-Za-z0-9_*?]+(\(.*\))?$/.test(r));
        if (bad) throw `\`${bad}\` isn't a rule: write a tool, or a tool and what it's used on, e.g. Bash(git push:*)`;
        Object.assign(state, next);
        return view();
      },
    };
  };
  const sentOf = (type) => window.__sent.filter((f) => f.type === type);
  // A computer whose /models names each tab's login (vision/accounts.py): Claude with three to pick from.
  // GET /usage_order as vision/usageorder.py answers: `n` plans (the key is the last), the switch `on` or not.
  const ORDER_HTTP = (n = 4, on = false) => {
    const plans = [
      { provider: "claude", account: "main", model: "opus", effort: "high", label: "Claude · dom@example.com", plan: "Max", bills: false },
      { provider: "claude", account: "w1", model: "opus", effort: "high", label: "Claude · dom@work.example", plan: "Pro", bills: false },
      { provider: "codex", account: "main", model: "gpt-6.3-astra", effort: "medium", label: "GPT · dom@example.com", plan: "Plus", bills: false },
      { provider: "claude", account: "k1", model: "opus", effort: "high", label: "Claude · API key ····4f2a", plan: "Pay per use", bills: true }].slice(0, n);
    const efforts = ["low", "medium", "high"].map((e) => ({ id: e, label: e[0].toUpperCase() + e.slice(1) }));
    const models = { claude: [{ id: "opus", label: "Opus 5.5", efforts }, { id: "sonnet", label: "Sonnet 5.5", efforts }], codex: [{ id: "gpt-6.3-astra", label: "GPT-6.3 Astra", efforts }] };
    const state = { on, rows: null };
    const full = (r) => { const p = plans.find((x) => x.provider === r.provider && x.account === r.account); return { ...p, model: r.model || p.model, effort: r.effort || p.effort }; };
    const view = () => ({ on: state.on, automatic: state.rows === null, can: plans.length > 1, plans, models,
      rows: (state.rows ?? plans.filter((p) => !p.bills)).map(full) });
    return { "GET usage_order": view, "POST usage_order": (q, b) => { if ("on" in b) state.on = b.on; if (b.rows) state.rows = b.rows; if (b.automatic) state.rows = null; return view(); } };
  };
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
  const MANY_MODELS = () => {
    const logins = LOGIN_MODELS["GET models"]().tabs;
    const key = (provider, end) => ({ id: "main", provider, kind: "key", label: `API key ····${end}`, plan: "Pay per use" });
    const list = (provider, names) => names.map((label, i) => ({ id: `${provider}/${i}`, label, description: "" }));
    const makers = ["Llama", "Qwen", "Mistral", "DeepSeek", "Gemma", "Phi", "Command", "Nemotron"];
    const answer = (query) => {
      const current = query?.model || "opus", at = current.split("/")[0];
      const levels = at === "openrouter" || at === "ollama" ? [] : at === "opus" || at === "sonnet" ? ["low", "medium", "high", "max"] : ["low", "medium", "high"];
      return { current, effort: "high", efforts: levels.map((e) => ({ id: e, label: e[0].toUpperCase() + e.slice(1), description: "" })), tabs: [
        logins[0],
        { tab: "Codex", provider: "codex", models: list("codex", ["GPT-5.5", "GPT-5.5 mini"]), account: { id: "main", provider: "codex", kind: "login", label: "dom@example.com", plan: "Plus" } },
        { tab: "Grok", provider: "grok", models: list("grok", ["Grok 4", "Grok 4 Fast"]), account: null },
        { tab: "OpenRouter", provider: "openrouter", models: list("openrouter", makers.flatMap((m) => [7, 14, 32, 70, 120].map((n) => `${m} ${n}B`))), account: key("openrouter", "9c1d") },
        { tab: "Groq", provider: "groq", models: list("groq", ["Llama 70B Versatile", "Llama 8B Instant", "Qwen 32B"]), account: key("groq", "77ab") },
        { tab: "Gemini", provider: "gemini", models: list("gemini", ["Gemini Pro", "Gemini Flash"]), account: key("gemini", "20fe") },
        { tab: "Mistral", provider: "mistral", models: list("mistral", ["Mistral Large", "Codestral"]), account: key("mistral", "b3c8") },
        { tab: "Ollama", provider: "ollama", models: list("ollama", ["Llama 8B (local)", "Qwen Coder 14B (local)"]), account: null }] };
    };
    return { "GET models": answer, "GET defaults": (q) => ({ ...answer(q), workdir: "~", folder: "~", mode: "auto" }), "POST accounts/default": {}, "POST defaults": {} };
  };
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
      { id: "k1", title: "Vision desktop app", prompt: "", kind: "checkin", project: "p1", repeat: "daily", time: "08:00", enabled: true, next_run: now + 13 * 3600 },  // an older server's: a scout's check-in
    ];
    return {
      "GET scheduled": () => list.map((t) => ({ ...t })),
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
      "- 2026-09-30: Runs Fedora on desk, a desktop with an RTX 3070", "- 2025-11-08: Doesn't drink coffee after 2 pm"] }],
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
    const files = ["server.py", "usage.py", "render.ts", "main.ts", "accounts.ts", "voice.ts", "agents.ts", "relay.ts", "styles.css", "memory.py"];
    const verbs = ["Audit", "Check types in", "Find dead code in", "Review errors in", "Check tests for", "Trace callers in", "Check docs for", "Look for races in", "Profile", "Check inputs in"];
    const send = (f) => window.__frame({ type: "agent", chat: "c1", at: 0, kind: "Explore", model: "Haiku 5.5", ...f });
    for (let i = 0; i < n; i++) send({ id: flow ? `${flow.id}#${i}` : `w${i}`, flow, label: `${verbs[Math.floor(i / 10)]} ${files[i % 10]}`, started: now - 252 + i * 2, tools: step, can_stop: true,
      steps: Array.from({ length: step }, (_, k) => ({ tool: "Read", detail: `${files[i % 10]} part ${k + 1}` })) });
    if (n < 100) return;
    for (let i = 0; i < 17; i++) send({ id: `d${i}`, label: `Read ${files[i % 10]}`, done: true, duration_ms: 31000 + i * 900, summary: "Nothing to change." });
    ["Timed out waiting for the server", "SDK licence not accepted", "Hit the usage limit"].forEach((summary, i) =>
      send({ id: `f${i}`, label: ["Run the relay tests", "Build the Android app", "Check the iPhone strings"][i], done: true, failed: true, duration_ms: 22000, summary }));
  };

  // Conductor, as `hello.conductor` and the `conductor` frames say how everything stands, with its chat and the workers in it.
  const TODAY = new Date().setHours(0, 0, 0, 0) / 1000;
  const earlier = (hours) => Math.max(TODAY + 60 * (24 - hours), now - hours * 3600);  // today, whatever the time
  const ITEM = (id, kind, place, title, state, line, more = {}) => ({ id, kind, place, title, state, line, chat: "co", chat_title: "Conductor", agent: "", mine: true,
    began: now - 360, at: now - 360, next: 0, model: "Opus 5.5", files: null, text: "", options: [], later: false, settled: "", ...more });
  const JOB = (agent, place, title, state, line, more = {}) => ITEM(`job:co/${agent}`, "job", place, title, state, line, { agent, ...more });
  const LOGIN = (more = {}) => JOB("w1", "Website", "Login bug", "merge", "Ready to merge. All tests pass.", { at: now - 240, files: { n: 2, added: 18, removed: 4 },
    text: "People were signed out after an hour instead of 30 days. I checked the change, and all 64 tests pass.", ...more });
  const DARK = (more = {}) => ITEM("question:q1", "question", "Recipes app", "Dark mode", "question", "Has a question for you", { at: now - 120, agent: "w2",
    text: "Should it follow the phone's setting, or have its own switch?", options: [{ label: "Follow the phone", detail: "" }, { label: "Its own switch", detail: "" }], ...more });
  const IMPORT = (more = {}) => JOB("w3", "Budget", "Import bank statements", "working", "Running the tests again", more);
  const CHORES = (more = {}) => JOB("w4", "Notes", "Weekly reminders", "working", "Reading the calendar code", { began: now - 130, at: now - 20, ...more });
  const OTHERS = () => [ITEM("chat:c2", "chat", "", TRIP, "working", "Replying", { chat: "c2", chat_title: TRIP, mine: false, began: now - 45, at: now - 45 })];
  const LATER = () => [
    ITEM("watch:v1", "watch", "", "Tell me when PR 12 merges", "watching", "Every 2 minutes"),
    ITEM("scheduled:s1", "prompt", "", "Morning summary", "scheduled", "Weekdays at 8:00 AM", { next: TODAY + D + 8 * 3600 }),
    ITEM("scheduled:s2", "reminder", "", "Renew the domain", "scheduled", "Once", { next: TODAY + 3 * D + 9 * 3600 }),
  ];
  const ENDED = () => [
    JOB("d1", "Budget", "Smaller receipts", "merged", "Merged", { at: earlier(1) }),
    JOB("d2", "Notes", "Search finds titles too", "merged", "Merged", { at: earlier(3) }),
    JOB("d3", "Website", "Read the open pull requests", "done", "Two are ready, one has a failing test", { at: earlier(5) }),
  ];
  const STAND = (more = {}) => {
    const all = { needs: [LOGIN(), DARK()], working: [IMPORT(), CHORES()], background: LATER(), done: ENDED(), ...more };
    return { type: "conductor", chat: "co", counts: { needs: all.needs.filter((i) => !i.later).length, working: all.working.length }, ...all };
  };
  const QUIET = () => STAND({ needs: [], working: [], background: [], done: [] });
  const BRIEF = "Let me import bank statements from a CSV.\n\nDone when a sample file imports with the right totals and the tests pass. Leave the entries that are already there alone.";
  const WORKER = (id, more = {}) => ({ id, title: "Import bank statements", state: "working", queued: false, gone: false, provider: "claude", model: "Opus 5.5", effort: "high",
    task: BRIEF, activity: "running the tests again", steps: ["reading the import code", "reading the import code", "writing the CSV importer", "trying a sample file", "running the tests", "fixing dates with no year", "running the tests again"],
    tools: 31, created: now - 372, began_at: now - 372, worked_s: 0, updated: now - 5, retry_at: 0, branch: "vision/agents/import-w3", merged: false, merging: false, to_merge: false,
    summary: "", changes: [], checks: [], findings: [], error: "", note: "", ...more });
  const FIXED = (more = {}) => WORKER("w1", { title: "Login bug", state: "review", activity: "", steps: ["reading the session code", "fixing the expiry", "running the tests"], began_at: 0, worked_s: 1380,
    task: "Find out why people are signed out after an hour, and fix it. Done when a session lasts 30 days and the tests pass.", updated: now - 240, to_merge: true, branch: "vision/agents/login-w1",
    summary: "The session cookie was given its lifetime in minutes, but the code read it as seconds. It now lasts 30 days, as the settings page says.",
    changes: ["`auth/session.py`: the lifetime is in seconds everywhere", "A test that a session outlives its first hour"], checks: ["`pytest`: 64 passed"],
    findings: ["The password reset link has the same mistake. I left it alone."], ...more });
  /** One that was stopped with work on its branch. */
  const HALF = (more = {}) => WORKER("w7", { title: "Export to PDF", state: "stopped", activity: "", began_at: 0, worked_s: 300, updated: now - 900, to_merge: true, branch: "vision/agents/pdf-w7",
    error: "stopped by hand", summary: "", ...more });
  const HALFDONE = (more = {}) => JOB("w7", "Notes", "Export to PDF", "stopped", "Stopped. What it had done is kept on its branch.", { at: now - 900, settled: "Closed", ...more });
  const CO = (more = {}) => chat("co", "Conductor", 30, { conductor: true, pinned: true, folder: "~/.local/share/vision/conductor", crew: [FIXED(), WORKER("w3")], ...more });
  const TALK = [
    { role: "user", text: "Fix the login bug on the website, and add a dark mode to the recipes app. The budget should import bank statements from a CSV too." },
    { role: "assistant", text: "On it. One worker on each, and I'll tell you when something needs you.", duration_ms: 9200 },
    { role: "user", text: "What's a good name for a cat?" },
    { role: "assistant", text: "Miso.", duration_ms: 1400 },
    { role: "note", text: "Login bug and Dark mode reported back" },
    { role: "assistant", text: "The login bug is fixed and ready for you. The dark mode needs one answer first.", duration_ms: 21000, cards: [LOGIN(), DARK()] },
    { role: "user", text: "Where are we on the budget?" },
    { role: "assistant", text: "Nearly there. The import works, and it's running the tests one last time.", duration_ms: 3100 },
  ];
  /** A long talk with two questions in one of its replies, and how each has been settled. */
  const PHOTO = (more = {}) => DARK({ id: "question:q9", place: "Website", title: "Front page", agent: "", text: "Which photo goes on the front page?", options: [], ...more });
  const ANSWERED = (one, two = "") => [...TALK.slice(0, 5), { role: "assistant", text: "Two things for you.", duration_ms: 21000, cards: [DARK({ settled: one }), PHOTO({ settled: two })] },
    ...Array.from({ length: 24 }, (_, n) => ({ role: n % 2 ? "assistant" : "user", text: `Reading note ${n + 1}. ${"It takes a line or two of the window. ".repeat(6)}` }))];
  /** How a job of Conductor's goes, as it says so itself. */
  const POST = (agent, place, title, text, minutes, kind = "point") => ({ agent, chat: "co", place, title, text, at: now - minutes * 60, kind });
  const IMPORTS = (text, minutes, kind) => POST("w3", "Budget", "Import bank statements", text, minutes, kind);
  const POSTS = (list) => ({ role: "note", text: list.slice(-5).map((u) => `${u.place}, ${u.title}: ${u.text}`).join("\n"), updates: list });
  const NEWS = () => [
    IMPORTS("The bank writes its dates without a year, so I take that from the file's name.", 24), IMPORTS("The import itself works with the sample file.", 17),
    IMPORTS("2 tests failed: entries that were there already came in twice.", 12), POST("w4", "Notes", "Weekly reminders", "Reminders can repeat now. The page for it is next.", 9),
    IMPORTS("Entries are told apart by date, amount and name now.", 4), IMPORTS("Still at it after 30 minutes: running the tests again", 2, "still")];
  const STARTED = (i, more = {}) => ({ ...i, started: now - 1860, after: 0, ...more });
  const ONGOING = (more = {}, news = NEWS()) => [
    { role: "user", text: "Import bank statements from a CSV into the budget, and let the notes remind me every week." },
    { role: "assistant", text: "On it, one agent on each.", duration_ms: 9200, cards: [STARTED(IMPORT({ since: now - 1860, ...more })), STARTED(CHORES({ since: now - 550 }))] },
    ...(news.length ? [POSTS(news)] : []),
  ];
  const AT_WORK = (more = {}) => STAND({ needs: [], working: [IMPORT({ since: now - 1860, ...more }), CHORES({ since: now - 550 })] });
  const postedLines = () => [...document.querySelectorAll("#transcript .posted-line > span")].map((n) => n.textContent);
  const LOGIN_FILES = [
    { path: "auth/session.py", added: 6, removed: 4, patch: "@@ -18,9 +18,11 @@ class Session:\n     def __init__(self, user):\n         self.user = user\n-        self.ends = time.time() + LIFETIME\n+        self.ends = time.time() + LIFETIME_DAYS * 86400\n \n     def cookie(self):\n-        return Cookie(max_age=LIFETIME)\n+        # The browser counts in seconds, as the store does.\n+        return Cookie(max_age=LIFETIME_DAYS * 86400)" },
    { path: "tests/test_session.py", added: 12, removed: 0, patch: "@@ -40,3 +40,8 @@\n+def test_a_session_outlives_its_first_hour(clock):\n+    session = Session(\"sam\")\n+    clock.forward(hours=2)\n+    assert session.alive()" },
  ];
  const LOGIN_DIFF = (q) => (q?.path ? LOGIN_FILES.find((f) => f.path === q.path) : { base: "main", commits: 1, files: LOGIN_FILES.map(({ patch, ...f }) => f) });
  /** What the server says instead of doing it, as the native side passes it on; and an answer that never came. */
  const refused = (status, detail) => ({ status, detail });
  const noAnswer = (path) => `error sending request for url (http://127.0.0.1:8765/${path})`;
  const DIRTY = "the folder has uncommitted changes: commit or stash them first";
  /** Merging a job, as the server goes about it: frames that say it is at it, its answer after `ms`, and a moment later the
   *  frame with how everything stands then. `why`: it is refused. `job`: w1, in Needs you, or what `item` and `agent` make of one in `list`. */
  const MERGES = (why = "", ms = 300, { list = "needs", item = LOGIN, agent = FIXED } = {}) => () => new Promise((yes, no) => {
    const say = (a, stand) => { window.__frame({ type: "crew", chat: "co", agent: a }); if (stand) window.__frame(stand); };
    const others = list === "needs" ? { needs: [DARK()] } : {};
    setTimeout(() => say(agent({ state: "working", activity: "merging", merging: true, to_merge: false }),
      STAND({ ...others, working: [item({ state: "working", line: "Merging", files: null }), IMPORT(), CHORES()] })), 60);
    setTimeout(() => {
      const after = agent(why ? { note: `not merged: ${why}` } : { state: "finished", merged: true, to_merge: false, note: "merged its branch" });
      say(after);
      if (why) no(refused(409, `not merged: ${why}`)); else yes(after);
      const back = item(list === "needs" ? { line: `Couldn't be merged: ${why}` } : {}), merged = item({ state: "merged", line: "Merged", at: now, files: null });
      setTimeout(() => window.__frame(!why ? STAND({ ...others, done: [merged, ...ENDED()] })
        : list === "needs" ? STAND({ needs: [back, DARK()] }) : STAND({ done: [back, ...ENDED()] })), 200);
    }, ms);
  });
  // A worker's own session, as worklog.view gives it: rows that keep their place and have a `rev` that goes up when they change.
  const CALL = (id, name, detail, more = {}) => ({ type: "tool", id, name, detail, done: true, is_error: false, output: "", input: [], ...more });
  const SAYS = (n, role, text, tools = [], more = {}) => ({ n, role, text, at: now - 360 + n * 40, rev: n + 1, tools: tools.map((t) => ({ ...t, at: text.length })), ...more });
  /** Answers for …/session out of what `get` holds right now. A query's values are text, as the native side has them. */
  const SESSION = (get) => (q = {}) => {
    if (Object.values(q).some((v) => typeof v !== "string")) throw "invalid type: expected a string";
    const s = structuredClone(get()), rev = Math.max(0, ...s.rows.map((r) => r.rev));
    if (s.under) {  // the call under way, which the file doesn't have yet: it is put in each time, under a `rev` nobody has
      if (s.rows.at(-1).role !== "assistant") s.rows.push({ ...SAYS(s.rows.length, "assistant", ""), rev });
      const last = s.rows.at(-1);
      last.tools.push({ ...s.under, at: last.text.length });
      last.rev = rev + 1;
    }
    const total = s.rows.length;
    if (!s.working) for (const r of s.rows) for (const t of r.tools) t.done = true;
    const rows = ("since" in q ? s.rows.filter((r) => r.rev > +q.since) : "before" in q ? s.rows.slice(0, +q.before) : s.rows).slice(-(+q.limit || 30));
    if (q.brief) for (const t of rows.flatMap((r) => r.tools)) for (const k of ["output", "input", "diff"]) delete t[k];
    return { rows, total, rev, session: s.id ?? "s1", working: s.working, ...(s.older ? { older: s.older } : {}) };
  };
  const IMPORT_ROWS = () => [
    SAYS(0, "user", BRIEF),
    SAYS(1, "assistant", "I'll look at how entries get in today before adding a second way.", [
      CALL("t1", "Read", "src/entries.ts", { input: [["file_path", "src/entries.ts"]], output: "export function addEntry(e: Entry) {\n  check(e);\n  store.push(e);\n}" }),
      CALL("t2", "Read", "src/form.ts"), CALL("t3", "Grep", "addEntry", { output: "src/form.ts:41\nsrc/seed.ts:8" })]),
    SAYS(2, "assistant", "Entries are written in one place, so a CSV can go through the same check as the form. I'll add the importer there.", [
      CALL("t4", "Write", "src/import.ts"), CALL("t5", "Edit", "src/entries.ts", { diff: [{ old: 12, new: 12, lines: [" export function addEntry(e: Entry) {", "-  check(e);", "+  if (!check(e)) return false;", "   store.push(e);", "+  return true;", " }"] }] }),
      CALL("t6", "Bash", "Try the sample file", { is_error: true, input: [["command", "npm run import -- samples/march.csv"], ["description", "Try the sample file"]], output: "Error: no year in '03/14'" })]),
    SAYS(3, "assistant", "The sample file has dates with no year. The statement's own heading has it, so I take it from there.", [
      CALL("t7", "Edit", "src/import.ts"), CALL("t8", "Bash", "Try the sample file again", { input: [["command", "npm run import -- samples/march.csv"], ["description", "Try the sample file again"]], output: "31 entries, 1,204.50 in, 987.20 out" })]),
    SAYS(4, "user", "The amounts use a comma for decimals"),
    SAYS(5, "assistant", "The totals match the statement now, commas and all. I'm running everything one last time.", [
      CALL("t9", "Read", "src/import.ts"), CALL("t10", "Edit", "src/import.ts"), CALL("t11", "Bash", "Check the types", { input: [["command", "npx tsc --noEmit"], ["description", "Check the types"]] }),
      CALL("t12", "Bash", "npm test", { done: false, input: [["command", "npm test"]] })]),
  ];
  /** The session a scene's worker w3 has; its steps change it as the work goes on. */
  let importing = { rows: IMPORT_ROWS(), working: true };
  const nextRow = (role, text, tools) => { const rows = importing.rows; rows.push(SAYS(rows.length, role, text, tools, { rev: Math.max(...rows.map((r) => r.rev)) + 1, at: Date.now() / 1000 })); };
  /** The call under way is over, and another one began (or none). */
  const nextCall = (...more) => { const rows = importing.rows, last = rows[rows.length - 1]; for (const t of last.tools) t.done = true; last.tools.push(...more.map((t) => ({ ...t, at: last.text.length }))); last.rev = Math.max(...rows.map((r) => r.rev)) + 1; };
  const LONG = (n) => [SAYS(0, "user", BRIEF), ...Array.from({ length: n }, (_, k) => SAYS(k + 1, "assistant", `Looked into part ${k + 1}. ${"It takes a line or two of the window. ".repeat(4)}`, [CALL(`l${k}a`, "Read", `src/part${k + 1}.ts`), CALL(`l${k}b`, "Bash", `Check part ${k + 1}`)]))];
  const FIXED_ROWS = () => [SAYS(0, "user", FIXED().task), SAYS(1, "assistant", "The cookie is where I'd start.", [CALL("f1", "Read", "auth/session.py"), CALL("f2", "Grep", "LIFETIME")]),
    SAYS(2, "assistant", "It is given in minutes and read as seconds. I'll say it in days, in one place.", [CALL("f3", "Edit", "auth/session.py"), CALL("f4", "Edit", "tests/test_session.py"), CALL("f5", "Bash", "pytest -q")]),
    SAYS(3, "assistant", FIXED().summary)];
  const asked = (agent) => window.__http.filter((r) => r.path === `chats/co/agents/${agent}/session`);
  const thingsSaid = () => [...document.querySelectorAll("#activity .act-thing")].map((t) => t.querySelector(".act-words")?.textContent.trim() ?? "");
  const callsNamed = () => [...document.querySelectorAll("#activity .act-call")].map((c) => c.textContent + (c.classList.contains("now") ? " (now)" : c.classList.contains("failed") ? " (failed)" : "")).join("|");
  const inSession = (sel = "") => document.querySelector(`.session-page ${sel}`);
  const sessionSays = () => [...document.querySelectorAll(".session-page .session-rows > *, .session-page .session-tail > *")].map((m) => m.className.replace(/^msg /, "").split(" ")[0]).join();
  const openWhole = () => panel(".act-whole").click();

  const CO_HTTP = (more = {}) => ({
    "GET chats/co/agents/w3/session": SESSION(() => importing), "GET chats/co/agents/w1/session": SESSION(() => ({ rows: FIXED_ROWS(), working: false, id: "s-login" })),
    "GET conductor/places": [{ id: "p1", name: "Website", path: "/home/me/code/website", folder: "~/code/website", about: "The shop's website", also: [] }],
    "GET chats/co/agents/w1": () => FIXED(), "GET chats/co/agents/w1/diff": LOGIN_DIFF, "GET chats/co/agents/w3": () => WORKER("w3"),
    "GET chats/co/agents/w4": () => WORKER("w4", { title: "Weekly reminders", task: "Remind people of what comes round every week.", steps: ["reading the calendar code"], began_at: now - 130 }),
    "GET watches": [{ id: "v1", title: "Tell me when PR 12 merges", cmd: "gh pr view 12 --json state -q .state", url: "", every: 120, when: "match", pattern: "MERGED", then: "", keep: false, chat: "co", enabled: true, last_check: now - 40 }],
    "GET scheduled": [{ id: "s1", title: "Morning summary", prompt: "Say what needs me today, and what got done yesterday.", kind: "task", chat: "co", repeat: "weekdays", time: "08:00", enabled: true, next_run: TODAY + D + 8 * 3600 },
      { id: "s2", title: "Renew the domain", prompt: "Renew the domain", kind: "reminder", chat: "", repeat: "once", date: "2027-01-08", time: "09:00", enabled: true, next_run: TODAY + 3 * D + 9 * 3600 }],
    ...more });
  const withConductor = (more = {}) => ({ chats: [CO(), ...CHATS], history: { ...HISTORY, co: TALK }, conductor: STAND(), http: CO_HTTP(), ...more });
  // One Conductor for two computers: it lives on one of them and works on the other too. `TANK`: the window's other computer.
  const TANK_URL = "https://tank.example.ts.net";
  const TANK = { url: TANK_URL, name: "", machine: "m-tank", says: "tank" };
  const LIVES = (name, here, online = true) => ({ machine: `m-${name}`, name, here, online });
  const ONE = (name, more = {}) => ({ machine: `m-${name}`, name, home: false, online: true, trouble: "", places: 12, ...more });
  const AWAY = (name) => ({ online: false, trouble: `${name} can't be reached right now.` });
  /** An item as it is with several computers: whose it is, and whether that one can be reached. */
  const ON = (name, i, more = {}) => ({ ...i, machine: `m-${name}`, computer: name, away: false, ...more });
  const ALONE = (more = {}) => STAND({ home: LIVES("studio", true), computers: [], ...more });
  const BOTH = (more = {}) => STAND({ home: LIVES("studio", true), computers: [ONE("studio", { home: true, places: 9 }), ONE("tank")],
    needs: [ON("tank", LOGIN()), ON("studio", DARK())], working: [ON("studio", IMPORT()), ON("tank", CHORES())],
    background: LATER().map((i) => ON("studio", i)), done: ENDED().map((i, n) => ON(n % 2 ? "studio" : "tank", i)), ...more });
  const TWO = { machine: "m-studio", computers: [TANK] };
  /** How a computer that is off answers, and chats of tank's own. */
  const OFF = `error sending request for url (${TANK_URL}/health)`;
  const TANK_CHATS = () => [chat("t5", "Frigate camera dropouts", 120, { folder: "~/frigate" }), chat("t6", "Homelab backup plan", 30 * 86400)];
  /** The computers at the foot of the sidebar as they read: "tank Online online|…" (name, state, and its dot's). */
  const foot = () => [...document.querySelectorAll("#computers-list .pc-row")].map((r) => [r.querySelector(".pc-name").textContent, r.querySelector(".pc-state")?.textContent, r.querySelector(".pc-dot")?.classList[1]].filter(Boolean).join(" ")).join("|");
  /** Three computers, the last one off: what it had is kept from an earlier run. */
  const LAPTOP_URL = "https://laptop.example.ts.net", LAPTOP = { url: LAPTOP_URL, name: "", machine: "m-laptop", says: "laptop", kind: "laptop" };
  const LAPTOP_CHATS = () => [chat("h1", "Signing fails on the new Xcode", 300, { folder: "~/code/vision-ios", context: { tokens: 42_000, window: 200_000 } }),
    chat("h2", "Render the cup holder", 2400, { waiting: true, model: "Sonnet 5.5", folder: "~", questions: [] })];
  const SEEN = (ago = 3 * 3600) => ({ "computers-seen": JSON.stringify({ [TANK_URL]: { seen: (now - ago) * 1000, name: "tank", kind: "server", chats: TANK_CHATS(), conductor: null } }) });
  const TRIO = () => ({ says: "desk", machine: "m-desk", computers: [LAPTOP, TANK], stored: SEEN(), greets: { [TANK_URL]: OFF }, chatsOn: { [LAPTOP_URL]: LAPTOP_CHATS() },
    chats: [chat("c1", "Rework the settings page", 900, { busy: true }), chat("c2", "Weekend plans in Austin", D + 100, { model: "Sonnet 5.5", folder: "~" }), chat("c3", "Compare NAS drives", 12 * D, { folder: "~" })],
    history: { ...HISTORY, h1: [{ role: "user", text: "the archive step fails since I updated Xcode. what changed?" },
      { role: "assistant", duration_ms: 31200, text: "The new Xcode no longer picks the signing certificate by itself when two match, and laptop has two.\n\n- **The old one** expired on December 28.\n- **The new one** is valid until next December.\n\nI pointed the project at the new one and the archive went through. The expired one is still in the keychain. Want me to remove it?" }] } });
  const lookNow = () => window.dispatchEvent(new Event("focus"));  // as coming back to the window does: every computer is looked at
  const switched = () => (window.__switched ?? []).join();
  const title = () => document.querySelector("#chat-title").textContent;
  const subOf = (name) => rowNamed(name)?.querySelector(".chat-sub").textContent ?? "";
  const coRows = () => [...document.querySelectorAll(".conductor-row:not([hidden])")];
  /** What linking answers after `ms`, and how things stand from then on. */
  const LINKS = (added, stand = BOTH, ms = 300) => () => new Promise((yes) => setTimeout(() => {
    const now = stand();
    Object.assign(sceneNow().http, { "GET conductor": now });
    window.__frame(now);
    yes({ computers: now.computers, added });
  }, ms));
  const inLink = (sel) => document.querySelector(`.link-set ${sel}`);
  const linkText = () => document.querySelector(".link-set")?.textContent ?? "";
  const toPage = (id) => [{ wait: 400, click: "[data-action=settings]" }, { wait: 100, click: `.set-nav-item[data-page=${id}]` }];
  const toComputers = toPage("computer"), toLinking = toPage("conductor");
  // Settings' own pieces: what its sections are called, the one picked of a few and picking another, and a row's menu.
  const setTitles = () => [...document.querySelectorAll(".set-content .set-title")].map((h) => [...h.childNodes].find((n) => n.nodeType === 3).nodeValue).join("|");
  const picks = (sel = ".set-content") => [...document.querySelectorAll(`${sel} .set-choice`)];
  const pickNamed = (name, sel) => picks(sel).find((c) => c.querySelector(".set-label").firstChild.textContent === name).click();
  const pickedName = (sel) => picks(sel).find((c) => c.querySelector("input").checked)?.querySelector(".set-label").firstChild.textContent;
  const fromMenu = (b, name) => { b.click(); [...document.querySelectorAll("#popover .menu-item")].find((i) => i.textContent === name).click(); };
  const fillTank = () => { const [url, key] = document.querySelectorAll(".set-add .set-field"); url.value = TANK_URL; key.value = "key"; [...document.querySelectorAll(".set-add button")].find((b) => b.textContent === "Connect").click(); };
  const addTank = () => { document.querySelector(".set-add-open").click(); setTimeout(fillTank, 100); };
  const pickHome = (name) => () => [...document.querySelectorAll(".link-pick")].find((l) => l.textContent.startsWith(name)).querySelector("input").click();

  /** An answer that takes a moment, as a computer's does, or is refused. */
  const soon = (value, ms = 400, refuse = "") => () => new Promise((yes, no) => setTimeout(() => (refuse ? no(refuse) : yes(value)), ms));

  /** The first go gets no answer, the next ones do. */
  const ONCE_DOWN = (path, then) => { let went = false; return (q) => { if (!went) { went = true; throw noAnswer(path); } return then(q); }; };
  /** The connection drops and is back. */
  const blip = () => { for (const state of ["connecting", "online"]) window.__emit("connection", { state, detail: "" }); };
  // Every setting a computer keeps, for a look over all the pages at once.
  const SETTINGS_HTTP = () => ({ ...LOGIN_MODELS, ...USAGE_HTTP, ...ORDER_HTTP(4, true), ...PERMISSIONS_HTTP(), ...MEMORY_HTTP, ...CO_HTTP(),
    "GET defaults": (q) => ({ ...LOGIN_MODELS["GET models"](q), workdir: "~", folder: "~", mode: "auto" }), "GET voice/model": () => window.__model("1.7b", ""),
    "GET accounts": { providers: [{ provider: "claude", label: "Claude", accounts: LOGIN_MODELS["GET models"]().tabs[0].accounts, can_login: true, can_key: true }] } });
  const CELLAR_URL = "https://cellar.example.ts.net";
  const TANK_RULES = (allow) => ({ allow, ask: [], deny: ["Bash(sudo:*)"], builtin: ["Bash(sudo:*)"], claude: { path: "~/.claude/settings.json", allow: [], ask: [], deny: [] } });
  const picker = () => [...document.querySelectorAll("#popover .menu-item")];
  const inSight = (sel) => !!document.querySelector(sel)?.getClientRects().length;
  const pressKey = (key) => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
  const settingsPage = () => document.querySelector(".set-nav-item.on")?.dataset.page;
  const foundRows = () => [...document.querySelectorAll(".set-results .set-from-page:not(.out) .set-section:not(.out) .set-card > :not(.out)")];
  const ask = (url, method, path) => (window.__asked ?? []).filter((c) => c.url === url && c.method === method && c.path === path);
  // What a page of Settings would fail somebody on: a control without a name or too small to hit, text too faint to read, or
  // anything that runs out of its side. Said in words, as an error.
  const paint = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgba = (color) => { paint.clearRect(0, 0, 1, 1); paint.fillStyle = color; paint.fillRect(0, 0, 1, 1); const [r, g, b, a] = paint.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3]));
  const light = (c) => { const [r, g, b] = c.map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const standsOn = (node) => {
    const seen = [];
    for (let n = node; n; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3]) seen.push(c); if (c[3] >= 0.99) break; }
    return seen.reverse().reduce((under, c) => over(c, under), rgba(getComputedStyle(document.documentElement).getPropertyValue("--bg")).slice(0, 3));
  };
  const audit = (least = 4.5, hit = 36) => {
    document.getAnimations().forEach((a) => { if (a.effect?.getTiming().iterations !== Infinity) a.finish(); });  // (headless Chrome can hold them still)
    const room = document.querySelector("#settings"), edge = room.getBoundingClientRect(), bad = [];
    const seen = (n) => n.getClientRects().length && getComputedStyle(n).visibility !== "hidden" && !n.closest(".out, [inert]");
    const says = (n) => `${n.tagName.toLowerCase()}.${[...n.classList].join(".")} “${(n.getAttribute("aria-label") ?? n.textContent).trim().slice(0, 30)}”`;
    const named = (n) => n.getAttribute("aria-label") || (n.getAttribute("aria-labelledby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent ?? "").join("").trim() || [...(n.labels ?? [])].map((l) => l.textContent).join("").trim() || (!/INPUT|SELECT/.test(n.tagName) && n.textContent.trim()) || n.title;
    for (const n of room.querySelectorAll("button, input, select, textarea, summary, [tabindex='0'], [role=button]")) {
      if (!seen(n)) continue;
      if (!named(n)) bad.push(`no name: ${says(n)}`);
      if (n.matches(".toggle") && !(n.getAttribute("role") === "switch" && n.getAttribute("aria-checked"))) bad.push(`no switch: ${says(n)}`);
      const box = (n.matches("[type=radio]") ? n.closest("label") : n.matches(".set-find input") ? n.parentElement : n).getBoundingClientRect();
      if (box.height < hit - 0.5 || box.width < (n.matches(".order-grip, .order-remove") ? 24 : Math.min(hit, 38)) - 0.5) bad.push(`${Math.round(box.width)}x${Math.round(box.height)}: ${says(n)}`);
      if (box.right > edge.right + 1 || box.left < edge.left - 1) bad.push(`out of sight: ${says(n)}`);
    }
    for (const n of room.querySelectorAll("[aria-labelledby], [aria-describedby]")) for (const id of `${n.getAttribute("aria-labelledby") ?? ""} ${n.getAttribute("aria-describedby") ?? ""}`.trim().split(/\s+/)) if (document.querySelectorAll(`#${CSS.escape(id)}`).length !== 1) bad.push(`${id} isn't one thing: ${says(n)}`);
    const walk = document.createTreeWalker(room, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      const n = t.parentElement;
      if (!t.nodeValue.trim() || !seen(n) || n.closest(":disabled, option, svg, .set-look")) continue;
      let clear = 1;
      for (let a = n; a; a = a.parentElement) clear *= +getComputedStyle(a).opacity;
      const under = standsOn(n), ink = rgba(getComputedStyle(n).color), ratio = contrast(over([...ink.slice(0, 3), ink[3] * clear], under), under);
      if (ratio < least) bad.push(`${ratio.toFixed(2)}:1 ${says(n)}`);
    }
    for (const n of room.querySelectorAll(".set-body, .set-pages")) if (seen(n) && n.scrollWidth > n.clientWidth + 1) bad.push(`${n.className} is ${n.scrollWidth - n.clientWidth}px wider than it shows`);
    if (bad.length) throw new Error(`${bad.length}: ${[...new Set(bad)].slice(0, 12).join(" | ")}`);
    return true;
  };
  const everyPage = (ids, ...also) => ids.flatMap((id) => [{ wait: 20, run: () => document.querySelector(`.set-nav-item[data-page=${id}]`).click() }, { wait: 180, check: `${id}: everything has a name, a size to hit and ink to read`, fn: () => settingsPage() === id && audit(...also) }]);
  const sceneNow = () => window.SCENES[new URLSearchParams(location.search).get("scene")];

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
      { run: () => document.querySelectorAll(".work-stop")[2].click() },
      { wait: 100, check: "a row's stop stops that one only", fn: () => sentText().some((s) => s.includes("stop_job") && s.includes("b2")) && !sentText().some((s) => s.includes("cancel")) && document.querySelectorAll(".work-stop")[2].disabled },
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
    preview: { size: "1700,900", ...PREVIEWED, steps: [
      { wait: 500, check: "the site a chat shows is in a pane beside the chat", fn: () => paneBeside() && shownFrame()?.src.startsWith("http://demo.localhost:") && !document.querySelector("#preview").inert },
      { check: "its bar names the site and the page it is on", fn: () => document.querySelector(".preview-host").textContent === "localhost:5173" && document.querySelector(".preview-where input").value === "/" },
      { real: 4000, check: "once the page answers it can be pointed at", fn: () => !document.querySelector(".preview-pick").disabled },
      { check: "the chat keeps room to be read beside it", fn: () => document.querySelector("#main").getBoundingClientRect().width >= 420 },
      { click: ".preview-pick" },
      { check: "Select turns pointing on", fn: () => document.querySelector(".preview-pick").getAttribute("aria-pressed") === "true" },
      { run: () => toFrame("demo-pick") },
      { real: 4000, check: "what was clicked waits in the composer, by name and by what it says", fn: () => pickChip()?.querySelector(".file-name").textContent === "h1.hero-title" && pickChip().querySelector(".file-kind").textContent === "Ship faster with Acme" },
      { check: "pointing ends with the pick, and the box is ready to be typed in", fn: () => document.querySelector(".preview-pick").getAttribute("aria-pressed") === "false" && document.activeElement === document.querySelector("#input") },
      { type: ["#input", "make this bigger"] },
    ] },
    previewsent: { size: "1700,900", ...PREVIEWED, steps: [
      { wait: 500, real: 4000, check: "the page is there", fn: () => !document.querySelector(".preview-pick").disabled },
      { click: ".preview-pick" },
      { run: () => toFrame("demo-pick") },
      { real: 4000, check: "and its heading is picked", fn: () => !!pickChip() },
      { type: ["#input", "make this bigger"] },
      { key: ["#input", "Enter"] },
      { wait: 100, check: "the message carries what was picked, in a line the model reads", fn: () => {
        const text = sentOf("message")[0]?.text ?? "";
        return text.startsWith("make this bigger\n\n[Picked in the live preview: <h1.hero-title> \"Ship faster with Acme\" | page / | selector section.hero > h1 | component Hero < App | source src/components/Hero.tsx:12 | ")
          && text.includes(" | styles font 46px/700 system-ui;") && text.endsWith("</h1>]") && text.split("\n").length === 3;
      } },
      { check: "the sent message shows its own words, and a chip for what was picked", fn: () => {
        const sent = [...document.querySelectorAll("#transcript .msg.user")].pop();
        return sent?.querySelector(".bubble").textContent === "make this bigger" && sent.querySelector(".pick-chip")?.textContent === "<h1.hero-title> \"Ship faster with Acme\"";
      } },
      { check: "and the composer is clear for the next one", fn: () => !pickChip() && document.querySelector("#attachments").hidden && document.querySelector("#input").value === "" },
      { run: () => window.__emit("frame", { type: "chat", ...window.SCENES.previewsent.chats[0], busy: true, queued: ["and this one smaller\n\n[Picked in the live preview: <p.lead> \"Deploys in seconds\" | page /]"], sent: [] }) },
      { wait: 100, check: "a queued message shows its words only", fn: () => document.querySelector(".queued-wrap .bubble")?.textContent === "and this one smaller" },
    ] },
    previewerrors: { size: "1700,900", ...PREVIEWED, steps: [
      { wait: 500, real: 4000, check: "a page with nothing wrong shows no error count", fn: () => !document.querySelector(".preview-pick").disabled && document.querySelector(".preview-errors").hidden },
      { run: () => toFrame("demo-error") },
      { real: 4000, check: "what the page reports going wrong is counted in the bar", fn: () => !document.querySelector(".preview-errors").hidden && document.querySelector(".preview-errors span").textContent === "1" },
      { click: ".preview-errors" },
      { check: "a click hands it to the chat, with the next message", fn: () => pickChip()?.querySelector(".file-name").textContent === "1 page error" && document.querySelector(".preview-errors").hidden },
      { type: ["#input", "fix this"] },
      { key: ["#input", "Enter"] },
      { wait: 100, check: "as a line the model reads", fn: () => sentOf("message")[0]?.text === "fix this\n\n[Errors in the live preview (/): TypeError: plans.map is not a function at src/components/Pricing.tsx:31]" },
    ] },
    previewaway: { size: "1700,900", ...PREVIEWED, steps: [
      { wait: 500, check: "the chat's bar has a button for its preview, lit while it shows", fn: () => !document.querySelector("#preview-btn").hidden && document.querySelector("#preview-btn").classList.contains("on") },
      { click: "#preview [title='Put the preview away']" },
      { wait: 100, check: "putting it away gives the chat the window back", fn: () => !paneBeside() && document.querySelector("#preview").inert && !document.querySelector("#preview-btn").classList.contains("on") },
      { click: "#preview-btn" },
      { wait: 100, real: 4000, check: "the button brings it back, the page as it was", fn: () => paneBeside() && !!shownFrame() && !document.querySelector(".preview-pick").disabled },
      { run: () => window.__emit("frame", { type: "preview", chat: "c1", preview: null }) },
      { wait: 100, check: "closed by the chat, the pane and its button go", fn: () => !paneBeside() && document.querySelector("#preview-btn").hidden && !document.querySelector("#preview iframe") },
      { run: () => window.__emit("frame", { type: "preview", chat: "c1", preview: window.SCENES.previewaway.chats[0].preview }) },
      { wait: 300, check: "opened by the chat, it shows by itself", fn: () => paneBeside() && !!shownFrame() },
      { run: () => [...document.querySelectorAll("#chats .chat-item")].find((i) => i.textContent.includes("Frigate camera")).click() },
      { wait: 200, check: "a chat with no site has no pane", fn: () => !paneBeside() && document.querySelector("#preview-btn").hidden },
    ] },
    previewlive: { size: "1700,900", ...PREVIEWED, steps: [] },  // driven from outside: harness/preview.mjs, with a real site and the real picker
    previewnarrow: { size: "900,800", ...PREVIEWED, steps: [
      { wait: 500, check: "in a narrow window the preview waits behind its button", fn: () => !document.documentElement.classList.contains("preview-over") && !paneBeside() && !document.querySelector("#preview-btn").hidden },
      { click: "#preview-btn" },
      { wait: 450, check: "and lies over the chat while it is open", fn: () => document.documentElement.classList.contains("preview-over") && document.querySelector("#preview").getBoundingClientRect().width > 850 },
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
    computername: { ...base, computers: [{ url: "https://tank.example.ts.net", name: "", says: "tank", machine: "m-tank" }], steps: [
      { wait: 300, check: "every saved computer is listed at the foot of the sidebar, with how it stands", fn: () => foot() === "studio This computer online|tank Online online" },
      { wait: 100, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=computer]" },
      { wait: 200, check: "Settings lists both", fn: () => document.querySelectorAll(".set-name").length === 2 },
      { check: "and how each stands, with nothing to switch", fn: () => [...document.querySelectorAll(".set-current")].map((n) => n.textContent).join() === "Online,Online" && ![...document.querySelectorAll(".set-row button")].some((b) => b.textContent === "Use") },
      { run: () => { const i = document.querySelector(".set-name"); i.value = "Desk PC"; i.dispatchEvent(new Event("change")); } },
      { wait: 100, check: "renaming a computer saves it", fn: () => window.__renamed === "Desk PC" },
      { check: "and the sidebar calls it that", fn: () => foot().startsWith("Desk PC This computer") },
      { run: () => { window.__copied = ""; navigator.clipboard.writeText = async (t) => { window.__copied = t; }; fromMenu(document.querySelector(".set-more"), "Copy key"); } },
      { wait: 100, check: "Copy key puts its key on the clipboard", fn: () => window.__copied === "vk_test_key_1234" },
      { click: ".set-add-open" },
      { wait: 100, check: "Add opens its form right in Settings, no sheet", fn: () => document.querySelectorAll(".set-add .set-field").length === 2 && document.querySelector("#pair").hidden && !document.querySelector("#settings").hidden },
      { check: "with the address box ready to type in", fn: () => document.activeElement === document.querySelector(".set-add .set-field") },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) },
      { wait: 50, check: "and Escape folds the form, Settings still open", fn: () => !document.querySelector(".set-add") && !document.querySelector("#settings").hidden && document.activeElement === document.querySelector(".set-add-open") },
      { check: "nothing switched", fn: () => !window.__switched },
    ] },

    // The sidebar's "Add a computer…": Settings › Computers with the form out, over the list.
    addcomputer: { ...base, computers: [{ url: "https://tank.example.ts.net", name: "Tank" }], steps: [
      { wait: 300, click: "#computers-add" },
      { wait: 300, check: "it opens Settings › Computers with the add form, no sheet", fn: () => !document.querySelector("#settings").hidden && document.querySelector(".set-body").dataset.page === "computer" && document.querySelectorAll(".set-add .set-field").length === 2 && document.querySelector("#pair").hidden },
      { run: () => { const i = document.querySelector(".set-add .set-field"); i.value = "studio.example.ts.net"; } },
      { wait: 800, check: "settled", fn: () => true },
    ] },

    // Switching to another saved computer starts the window over on it.
    // Every computer's chats in one list, and a click on any of them opens it.
    together: { ...base, ...TRIO(), steps: [
      { wait: 400, check: "the chats of every computer are one list, the latest first", fn: () => [...document.querySelectorAll("#chats .chat-name")].map((n) => n.textContent).join("|") === "Frigate camera dropouts|Signing fails on the new Xcode|Rework the settings page|Render the cup holder|Weekend plans in Austin|Compare NAS drives|Homelab backup plan" },
      { check: "each says which computer it is on", fn: () => subOf("Rework the settings page") === "desk· Opus 5.5 High" && subOf("Signing fails on the new Xcode") === "laptop· Opus 5.5 High" },
      { check: "one on a computer that is off says that, and stays", fn: () => subOf("Frigate camera dropouts") === "tank is offline" && rowNamed("Frigate camera dropouts").classList.contains("off") },
      { check: "what one on another computer waits for shows too", fn: () => !!rowNamed("Render the cup holder").querySelector(".dot.ask") },
      { check: "the computers are listed with how they stand", fn: () => foot() === "desk This computer online|laptop Online online|tank Offline offline" },
      { run: () => rowNamed("Signing fails on the new Xcode").click() },
      { wait: 400, check: "a chat on another computer opens like any", fn: () => title() === "Signing fails on the new Xcode" && document.querySelector("#transcript").textContent.includes("laptop has two") && switched() === LAPTOP_URL },
      { check: "the header says where it is", fn: () => document.querySelector("#chat-on").textContent === "laptop" && visible("#chat-on") && document.querySelector("#chat-folder").textContent === "vision-ios" },
      { check: "and the list stays as it was", fn: () => document.querySelectorAll("#chats .chat-item").length === 7 && rowNamed("Signing fails on the new Xcode").classList.contains("active") && subOf("Rework the settings page").startsWith("desk") && !!rowNamed("Rework the settings page").querySelector(".chat-busy") && foot() === "desk This computer online|laptop Online online|tank Offline offline" },
      { type: ["#input", "remove the old one"] }, { wait: 50, click: "#send" },
      { wait: 100, check: "a message goes to it", fn: () => window.__sent.some((f) => f.type === "message" && f.chat === "h1" && f.text === "remove the old one") },
      { wait: 300, run: () => document.activeElement.blur() },
    ] },
    togetherback: { ...base, ...TRIO(), steps: [
      { wait: 400, run: () => { rowNamed("Rework the settings page").click(); document.querySelector("#input").value = "half a thought"; document.querySelector("#input").dispatchEvent(new Event("input")); } },
      { wait: 100, run: () => rowNamed("Signing fails on the new Xcode").click() },
      { wait: 400, check: "what was typed stays with its chat", fn: () => box().value === "" && !!rowNamed("Rework the settings page").querySelector(".chat-draft") },
      { run: () => rowNamed("Rework the settings page").click() },
      { wait: 400, check: "and is there again on the way back", fn: () => title() === "Rework the settings page" && box().value === "half a thought" && switched() === `${LAPTOP_URL},http://127.0.0.1:8765` },
      { run: () => { for (let i = 0; i < 3; i++) { rowNamed("Signing fails on the new Xcode").click(); rowNamed("Rework the settings page").click(); } rowNamed("Signing fails on the new Xcode").click(); } },
      { wait: 500, check: "clicked back and forth, the last one is what is open", fn: () => title() === "Signing fails on the new Xcode" && document.querySelector("#transcript").textContent.includes("laptop has two") && document.querySelectorAll("#chats .chat-item.active").length === 1 },
      { run: () => { sceneNow().greets["http://127.0.0.1:8765"] = { name: "desk", machine: "m-desk", kind: "desktop", chats: sceneNow().chats, reminded: [{ at: 5, text: "Reminder: told before" }] }; lookNow(); } },
      { wait: 300, check: "a reminder the window said while it was there isn't said again", fn: () => foot().startsWith("desk This computer online") && document.querySelector("#toast").textContent !== "desk: Reminder: told before" },
    ] },
    togetheroff: { ...base, ...TRIO(), steps: [
      { wait: 400, run: () => rowNamed("Frigate camera dropouts").click() },
      { wait: 200, check: "a chat on a computer that is off says so in its place", fn: () => title() === "Frigate camera dropouts" && document.querySelector("#away h2").textContent === "tank is offline" && document.querySelector("#away p").textContent.startsWith("This chat lives on tank, so it opens when tank is back. Last seen ") },
      { check: "with nothing to type into, and the window still on its own computer", fn: () => !visible("#dock") && !visible("#transcript") && !window.__switched && document.querySelector("#chat-on").textContent === "tank" },
      { check: "it offers to try again, or a new chat on one that is on", fn: () => buttonsIn(document.querySelector("#away")) === "Try again,New chat on desk" },
      { click: "#away button" },
      { wait: 200, check: "still off, it says so", fn: () => document.querySelector("#toast").textContent === "tank still gives no answer." && visible("#away") },
      { run: () => { document.querySelector("#toast").hidden = true; } },
    ] },
    togethercomes: { ...base, ...TRIO(), steps: [
      { wait: 400, run: () => rowNamed("Frigate camera dropouts").click() },
      { wait: 200, run: () => { const s = sceneNow(); s.greets = {}; s.chatsOn[TANK_URL] = TANK_CHATS(); s.history.t5 = [{ role: "assistant", text: "Camera two drops when the switch reboots.", duration_ms: 900 }]; lookNow(); } },
      { wait: 500, check: "once it is back, the chat opens by itself", fn: () => !visible("#away") && visible("#dock") && document.querySelector("#transcript").textContent.includes("Camera two drops") && switched() === TANK_URL },
      { check: "and the list says it is on", fn: () => foot().endsWith("tank Online online") && subOf("Homelab backup plan") === "tank· Opus 5.5 High" },
    ] },
    togethernew: { ...base, ...TRIO(), http: { "GET folders": () => (switched().split(",").at(-1) === LAPTOP_URL ? { path: "/Users/me", label: "~", parent: "/Users", home: "/Users/me", folders: [], recent: [{ path: "/Users/me/code/vision-ios", label: "~/code/vision-ios" }, { path: "/Users/me/code/recipes", label: "~/code/recipes" }, { path: "/Users/me/code/budget", label: "~/code/budget" }] }
        : { path: "/home/me", label: "~", parent: "/home", home: "/home/me", folders: [], recent: [{ path: "/home/me/code/vision", label: "~/code/vision" }, { path: "/home/me", label: "~" }] }) }, steps: [
      { wait: 400, click: ".side-row[data-action=new_chat]" },
      { wait: 200, type: ["#input", "why does the archive step fail?"] },
      { check: "a new chat says which computer and folder it starts in", fn: () => document.querySelector("#folder").innerText.replace(/\s+/g, " ").trim() === "desk / Home" },
      { click: "#folder" },
      { wait: 200, check: "its menu has the computers, the one that is off greyed out", fn: () => [...document.querySelectorAll(".run-chip")].map((b) => b.textContent + (b.disabled ? "!" : "") + (b.classList.contains("on") ? "*" : "")).join("|") === "desk*|laptop|tank, offline!" },
      { check: "and that one's folders", fn: () => document.querySelector(".place-menu").textContent.includes("Recent folders on desk") && [...document.querySelectorAll(".place-folders .menu-text")].map((n) => n.textContent).join() === "vision,Home" },
      { run: () => [...document.querySelectorAll(".run-chip")].find((b) => b.textContent === "laptop").click() },
      { wait: 400, check: "another one picked, its folders come up in the same menu", fn: () => visible("#popover") && document.querySelector(".place-menu").textContent.includes("Recent folders on laptop") && [...document.querySelectorAll(".place-folders .menu-text")].map((n) => n.textContent).join() === "vision-ios,recipes,budget,Home" },
      { check: "what was typed is still there", fn: () => box().value === "why does the archive step fail?" },
      { run: () => [...document.querySelectorAll(".place-folders .menu-item")][0].click() },
      { wait: 100, check: "a folder picked, the button names both", fn: () => !visible("#popover") && document.querySelector("#folder").innerText.replace(/\s+/g, " ").trim().startsWith("laptop / vision-ios") },
      { click: "#send" },
      { wait: 200, check: "and the chat starts there", fn: () => window.__sent.some((f) => f.type === "new" && f.workdir === "/Users/me/code/vision-ios") && switched() === LAPTOP_URL },
    ] },
    togetherpick: { ...base, ...TRIO(), http: { "GET folders": () => ({ path: "/Users/me", label: "~", parent: "/Users", home: "/Users/me", folders: [], recent: [{ path: "/Users/me/code/vision-ios", label: "~/code/vision-ios" }, { path: "/Users/me/code/recipes", label: "~/code/recipes" }, { path: "/Users/me/code/budget", label: "~/code/budget" }] }) }, steps: [
      { wait: 400, click: ".side-row[data-action=new_chat]" },
      { wait: 200, click: "#folder" },
      { wait: 200, run: () => [...document.querySelectorAll(".run-chip")].find((b) => b.textContent === "laptop").click() },
      { wait: 400, run: () => [...document.querySelectorAll(".place-folders .menu-item")][0].click() },
      { wait: 100, click: "#folder" },
      { wait: 300, check: "the folder picked is ticked", fn: () => document.querySelector(".place-folders .menu-item.on .menu-text").textContent === "vision-ios" },
    ] },
    // More than four fold into the first three.
    togethermany: { ...base, ...TRIO(), computers: [LAPTOP, TANK, ...["attic", "cellar", "den"].map((n) => ({ url: `https://${n}.example.ts.net`, name: "", machine: `m-${n}`, says: n, kind: "server" }))], steps: [
      { wait: 500, check: "more than four fold", fn: () => foot() === "desk This computer online|laptop Online online|tank Offline offline|3 more" },
      { click: ".pc-more" },
      { wait: 50, check: "and open", fn: () => document.querySelectorAll("#computers-list .pc-row").length === 7 && document.querySelector(".pc-more").textContent === "Show fewer" && localStorage.getItem("computers-open") === "yes" },
      { check: "Settings stays in sight under them", fn: () => document.querySelector(".pc-settings").getBoundingClientRect().bottom <= innerHeight },
    ] },
    // What happens on the others: closing a chat there, a reply nobody saw, a question, a reminder, and an update.
    togethertells: { ...base, ...TRIO(), there: { [LAPTOP_URL]: { "POST chats/h2/close": {}, "GET history": [{ role: "assistant", text: "Signed and uploaded. It is on TestFlight." }] } }, steps: [
      { wait: 400, run: () => { rowNamed("Render the cup holder").querySelector(".close").click(); } },
      { wait: 200, check: "a chat on another computer is closed there", fn: () => window.__asked.some((a) => a.url === LAPTOP_URL && a.path === "chats/h2/close") && !rowNamed("Render the cup holder") },
      { run: () => { look(false); sceneNow().chatsOn[LAPTOP_URL] = [{ ...LAPTOP_CHATS()[0], busy: true, replying: true }]; document.dispatchEvent(new Event("visibilitychange")); } },
      { wait: 300, check: "a reply under way there turns beside its name", fn: () => !!rowNamed("Signing fails on the new Xcode").querySelector(".chat-busy") },
      { run: () => { sceneNow().chatsOn[LAPTOP_URL] = [{ ...LAPTOP_CHATS()[0], updated: now }]; document.dispatchEvent(new Event("visibilitychange")); } },
      { wait: 400, check: "finished, it is a notification with what was said", fn: () => window.__notified.length === 1 && window.__notified[0].title === "Signing fails on the new Xcode" && window.__notified[0].body === "Signed and uploaded. It is on TestFlight." },
      { check: "and a dot beside it", fn: () => rowNamed("Signing fails on the new Xcode").classList.contains("unread") },
      { run: () => { look(true); window.__clickNotification(); } },
      { wait: 400, check: "a click on it opens the chat on its computer", fn: () => title() === "Signing fails on the new Xcode" && switched() === LAPTOP_URL && !rowNamed("Signing fails on the new Xcode").classList.contains("unread") },
      { run: () => { const s = sceneNow(), hello = (more) => ({ name: "tank", machine: "m-tank", kind: "server", chats: TANK_CHATS(), ...more }); s.greets = { [TANK_URL]: hello({ reminded: [{ at: 5, text: "Reminder: an old one" }] }) }; lookNow(); setTimeout(() => { s.greets[TANK_URL] = hello({ update: "vision upgrade", reminded: [{ at: 5, text: "Reminder: an old one" }, { at: 6, text: "Reminder: take the bins out" }] }); lookNow(); }, 300); } },
      { wait: 200, check: "a reminder from before isn't told again", fn: () => !visible("#toast") || !document.querySelector("#toast").textContent.includes("old one") },
      { wait: 400, check: "a new one is, with whose it is", fn: () => document.querySelector("#toast").textContent === "tank: Reminder: take the bins out" },
      { check: "and one with an update waiting says so", fn: () => foot().endsWith("tank Update available online") },
    ] },
    // The boards and History hold what is on all of them.
    togetherboards: { ...base, ...TRIO(), http: { ...SCHED_HTTP(), "GET sessions": () => [{ id: "s1", title: "Old plans", provider: "claude", updated: now - 9 * D, folder: "~" }], "GET search": () => [] },
      there: { [LAPTOP_URL]: { "GET scheduled": [{ id: "z1", title: "Back up the photos", prompt: "Back up the photos", kind: "reminder", chat: "", repeat: "daily", time: "21:00", enabled: true, next_run: now + 600 }], "POST scheduled": ({ body }) => ({ title: body.prompt, id: "z2", enabled: true, next_run: now + 999, ...body }),
        "GET sessions": [{ id: "s9", title: "An icon for the app", provider: "claude", updated: now - 2 * D, folder: "~/code/vision-ios" }], "GET search": () => [{ chat: "h1", title: "Signing fails on the new Xcode", role: "assistant", snippet: "laptop has two certificates" }] } }, steps: [
      { wait: 400, click: ".side-row[data-action=scheduled]" },
      { wait: 300, check: "Coming up has what runs on every computer, and says where", fn: () => { const r = [...document.querySelectorAll(".sched-item")].find((x) => x.textContent.includes("Back up the photos")); return r?.textContent.includes("· laptop") && document.querySelector("#chat-folder").textContent.startsWith("3 reminders"); } },
      { check: "a new reminder can be kept on any that is on", fn: () => [...document.querySelectorAll(".sched-on option")].map((o) => o.textContent).join() === "on desk,on laptop" },
      { run: () => { const w = document.querySelector(".sched-on"); w.value = LAPTOP_URL; w.dispatchEvent(new Event("change")); } }, { type: [".sched-words", "Water the plants"] }, { click: ".sched-add" },
      { wait: 300, check: "and goes to that one", fn: () => window.__asked.some((a) => a.url === LAPTOP_URL && a.method === "POST" && a.path === "scheduled" && a.body.prompt === "Water the plants") },
      { run: () => window.__emit("menu", "history") },
      { wait: 300, check: "History has what was closed on any of them", fn: () => document.querySelector("#sheet").textContent.includes("Old plans") && document.querySelector("#sheet").textContent.includes("An icon for the app") && [...document.querySelectorAll("#sheet .history-on")].map((n) => n.textContent).join() === "· laptop,· desk" },
      { type: ["#sheet input", "certificates"] },
      { wait: 500, check: "and finds words in the chats of all", fn: () => document.querySelector("#sheet").textContent.includes("laptop has two certificates") },
    ] },
    // Its settings from the list, and one that can't be reached.
    togethersettings: { ...base, ...TRIO(), there: { [LAPTOP_URL]: { "GET defaults": { workdir: "/Users/me", folder: "~", mode: "auto", tabs: [] } } }, steps: [
      { wait: 400, run: () => document.querySelectorAll("#computers-list .pc-row")[1].click() },
      { wait: 300, check: "a click on a computer opens its settings, and nothing switches", fn: () => !document.querySelector("#settings").hidden && document.querySelector(".set-whose").textContent.startsWith("laptop") && settingsPage() === "chats" && !window.__switched },
      { check: "asked of that one", fn: () => window.__asked.some((a) => a.url === LAPTOP_URL && a.path === "defaults") && !window.__http.some((a) => a.path === "defaults" && a.query) },
      { run: () => document.querySelector(".set-leave").click() },
      { wait: 100, run: () => document.querySelectorAll("#computers-list .pc-row")[2].click() },
      { wait: 300, check: "one that is off is shown where it is saved, with a way to pair again or remove it", fn: () => settingsPage() === "computer" && document.querySelector(".set-pointed .set-name").value === "tank" && document.querySelector(".set-pointed .set-current").textContent === "Offline" },
    ] },
    // The window's own computer goes off while another is on.
    togetherlost: { ...base, ...TRIO(), steps: [
      { wait: 400, run: () => { window.__emit("connection", { state: "connecting", detail: "" }); window.__emit("connection", { state: "offline", detail: "" }); } },
      { wait: 100, check: "its chats say so", fn: () => subOf("Weekend plans in Austin") === "desk is offline" && foot().startsWith("desk Offline offline") },
      { check: "the one being read stays, and says why it can't be answered", fn: () => visible("#transcript") && visible("#dock") },
      { type: ["#input", "are you there?"] }, { click: "#send" },
      { wait: 100, check: "a message waits rather than going nowhere", fn: () => box().value === "are you there?" && document.querySelector("#toast").textContent === "desk can't be reached right now. Your message stays here until it can." && !window.__sent.some((f) => f.type === "message") },
      { run: () => rowNamed("Signing fails on the new Xcode").click() },
      { wait: 400, check: "and the other computers' chats open as ever", fn: () => title() === "Signing fails on the new Xcode" && !visible("#away") && visible("#dock") },
    ] },
    // Opened while the last-used computer is off: on with one that is on.
    togetherlaunch: { ...base, ...TRIO(), down: ["http://127.0.0.1:8765"], greets: { [TANK_URL]: OFF, "http://127.0.0.1:8765": OFF }, steps: [
      { wait: 900, check: "it goes on with a computer that is on", fn: () => switched() === LAPTOP_URL && !visible("#away") && visible("#dock") },
      { check: "and the first one is listed as off", fn: () => foot().includes("Offline offline|laptop Online online") },
    ] },
    // One added beside the one in use joins the list, and what is open stays open.
    addstays: { ...base, pairs: { [TANK_URL]: TANK, "https://cellar.example.ts.net": { machine: "m-cellar", says: "cellar" } }, chatsOn: { [TANK_URL]: TANK_CHATS() },
      greets: { "https://cellar.example.ts.net": () => { throw { status: 401, detail: "wrong key" }; } }, steps: [
      { wait: 300, check: "with one computer, the chat's header doesn't say where it is", fn: () => foot() === "studio This computer online" && document.querySelector("#chat-on").hidden },
      { run: () => { window.__title = document.querySelector("#chat-title").textContent; document.querySelector("#computers-add").click(); } },
      { wait: 200, run: fillTank },
      { wait: 500, check: "added, it is in the list", fn: () => foot() === "studio This computer online|tank Online online" && document.querySelectorAll(".set-name").length === 2 },
      { check: "its chats are among the others, which say where they are now", fn: () => rowNamed("Frigate camera dropouts").textContent.includes("tank") && document.querySelectorAll(".chat-machine").length === document.querySelectorAll("#chats .chat-item").length },
      { check: "and the window stays where it was", fn: () => !window.__switched && document.querySelector("#chat-title").textContent === window.__title },
      { click: ".set-add-open" },
      { wait: 100, run: () => { const [url, key] = document.querySelectorAll(".set-add .set-field"); url.value = "https://cellar.example.ts.net"; key.value = "wrong"; [...document.querySelectorAll(".set-add button")].find((b) => b.textContent === "Connect").click(); } },
      { wait: 400, check: "a key that isn't taken is said, and it isn't kept", fn: () => document.querySelector(".set-add .error").textContent === "It didn't accept that key. Check it, or copy the pairing code again." && document.querySelectorAll("#computers-list .pc-row").length === 2 },
    ] },

    newchats: { ...base, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "New chats sets the model, folder and mode", fn: () => document.querySelectorAll(".set-body .set-row").length === 4
        && document.querySelector(".set-folder")?.textContent === "~" && pickedName() === "Auto" },
      { run: () => pickNamed("Plan") },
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

    // The one Model row, with the account on its button.
    "new-chat-start": { ...base, http: { ...LOGIN_MODELS, "GET defaults": (query) => ({ ...LOGIN_MODELS["GET models"](query), workdir: "~", folder: "~", mode: "auto" }),
      "POST accounts/default": {}, "POST defaults": {} }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "the model's button names its account", fn: () => document.querySelector(".start-plan")?.textContent === "· Max" && !document.querySelector(".start-acct").textContent.includes("dom@example.com") && !document.querySelector(".start-acct .secret.shown") },
    ] },

    // Eight providers in the model menu, one of them with a long list (`-menu` is its picture).
    "many-providers": { ...base, http: MANY_MODELS(), steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, click: ".start-btn" },
      { wait: 400, check: "every provider is in view at once, the picked model's marked", fn: () => {
        const bar = document.querySelector("#popover .provider-tabs"), tabs = [...bar.querySelectorAll(".provider-tab")];
        return tabs.length === 8 && tabs.every((t) => t.querySelector(".order-mark.logo svg path")) && bar.scrollHeight <= bar.clientHeight && bar.querySelectorAll(".has").length === 1 && tabs[0].classList.contains("has")
          && document.querySelector("#popover .provider-name").textContent === "Claude" && !document.querySelector("#popover .efforts").hidden;
      } },
      { run: () => document.querySelector("#popover .provider-tab[title=OpenRouter]").click() },
      { wait: 100, check: "looking at another provider hides the effort, which isn't its own", fn: () => document.querySelector("#popover .efforts").hidden
        && document.querySelector("#popover .provider-name").textContent === "OpenRouter" && !window.__http.some((r) => r.method === "POST") },
      { run: () => document.querySelector("#popover .provider-tab[title=Groq]").click() },
      { wait: 50, run: () => document.querySelector("#popover .model-list:not([hidden]) .model-item").click() },
      { wait: 250, check: "picking one there moves the mark to its provider, its effort back", fn: () => window.__http.find((r) => r.method === "POST" && r.path === "defaults")?.body.model === "groq/0"
        && document.querySelector("#popover .provider-tab.has").title === "Groq" && !document.querySelector("#popover .efforts").hidden && document.querySelector(".start-btn").textContent.includes("Llama") },
    ] },
    "many-providers-menu": { ...base, http: MANY_MODELS(), steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, click: ".start-btn" },
      { wait: 400, check: "the menu is open", fn: () => !document.querySelector("#popover").hidden },
    ] },

    // The same with a long address, shown.
    "new-chat-start-shown": { ...base, http: { "GET defaults": () => { const d = LOGIN_MODELS["GET models"](), long = "someone.long@example-mail.com"; d.tabs[0].account.label = d.tabs[0].accounts[0].label = long; return { ...d, workdir: "~", folder: "~", mode: "auto" }; } }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, click: ".start-btn .secret-text" },
      { wait: 50, check: "a long address fits once it is shown", fn: () => { const t = document.querySelector(".start-btn .secret.shown .secret-text"); return t?.textContent === "someone.long@example-mail.com" && t.title.includes(t.textContent) && t.scrollWidth <= t.clientWidth + 1; } },
    ] },

    newchatsold: { ...base, http: { "GET defaults": () => ({ tabs: [{ tab: "Claude", models: [{ id: "opus", label: "Opus 5.5" }] }], efforts: [], current: "opus", effort: "" }) }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "an older Vision keeps only the model, so only the model shows", fn: () => document.querySelectorAll(".set-body .set-row").length === 1
        && document.querySelector(".set-body .chip-btn").textContent.includes("Opus 5.5") },
    ] },

    // Settings › Accounts: each provider's logins and keys, the one new chats start on ticked, and the box any key goes in.
    // When usage runs out: one switch in Settings with the order of plans under it, and a chat's own choice in its model menu.
    "when-out": { ...base, http: { "GET defaults": (query) => ({ ...LOGIN_MODELS["GET models"](query), workdir: "~", folder: "~", mode: "auto" }), ...LOGIN_MODELS, "GET accounts": { signing_in: [], providers: [
      { provider: "claude", label: "Claude", can_add: { login: true, key: true }, accounts: [
        { id: "main", provider: "claude", kind: "login", label: "dom@example.com", plan: "Max", default: true, usage: null },
        { id: "w1", provider: "claude", kind: "login", label: "dom@work.example", plan: "Pro", default: false, usage: null },
        { id: "k1", provider: "claude", kind: "key", label: "API key ····4f2a", plan: "Pay per use", default: false, usage: null }] },
      { provider: "codex", label: "Codex", can_add: { login: true, key: false }, accounts: [
        { id: "main", provider: "codex", kind: "login", label: "dom@example.com", plan: "Plus", default: true, usage: null }] }] }, ...ORDER_HTTP() }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=accounts]" },
      { wait: 250, check: "off, it is one switch and nothing more", fn: () => { const box = document.querySelector(".when-out"); return !!box && box.querySelector(".when-out-switch").textContent.startsWith("Use another account when usage runs out") && !box.querySelector(".toggle").classList.contains("on") && !box.querySelector(".order-list"); } },
      { run: () => document.querySelector(".when-out .toggle").click() },
      { wait: 200, check: "on, the plans are listed in the order worked out, none of them one that bills", fn: () => { const rows = [...document.querySelectorAll(".when-out .order-row")]; return rows.length === 3 && rows[0].querySelector(".order-mark").title === "Claude" && !!rows[0].querySelector(".secret:not(.shown)") && rows[0].textContent.includes("Max") && rows[2].querySelector(".order-mark").title === "GPT" && !rows.some((r) => r.textContent.includes("Pay per use")) && window.__http.some((r) => r.method === "POST" && r.path === "usage_order" && r.body?.on === true); } },
      { run: () => { const add = document.querySelector(".when-out .order-add"); add.value = "0"; add.dispatchEvent(new Event("change")); } },
      { wait: 100, check: "a key can be added, and says that it is paid per use", fn: () => document.querySelectorAll(".when-out .order-row").length === 4 && document.querySelectorAll(".when-out .order-row")[3].textContent.includes("Pay per use") },
      { run: () => { const pick = document.querySelectorAll(".when-out .order-row")[1].querySelector(".order-pick"); pick.value = "sonnet"; pick.dispatchEvent(new Event("change")); } },
      { wait: 100, check: "a row names its model, and the list is saved as it changes", fn: () => { const last = window.__http.filter((r) => r.method === "POST" && r.path === "usage_order").at(-1).body.rows; return last.length === 4 && last[1].model === "sonnet" && last[1].account === "w1"; } },
      { run: () => { const rows = [...document.querySelectorAll(".when-out .order-row")], at = (x) => { const r = x.getBoundingClientRect(); return r.top + r.height / 2; };
        const send = (type, on, y) => on.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 7, button: 0, clientX: 5, clientY: y }));
        send("pointerdown", rows[0].querySelector(".order-grip"), at(rows[0])); send("pointermove", window, at(rows[2]) + 4); send("pointerup", window, at(rows[2]) + 4); } },
      { wait: 100, check: "a row is dragged to another place by its grip", fn: () => { const last = window.__http.filter((r) => r.method === "POST" && r.path === "usage_order").at(-1).body.rows; return last.map((r) => r.provider + "/" + r.account).join() === "claude/w1,codex/main,claude/main,claude/k1" && [...document.querySelectorAll(".when-out .order-n")].map((n) => n.textContent).join("") === "1234"; } },
      { run: () => { for (let i = 2; i > 0; i--) document.querySelectorAll(".when-out .order-grip")[i].dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true })); } },
      { wait: 100, check: "and back with the arrow keys, which stay on it", fn: () => { const last = window.__http.filter((r) => r.method === "POST" && r.path === "usage_order").at(-1).body.rows; return last.map((r) => r.provider + "/" + r.account).join() === "claude/main,claude/w1,codex/main,claude/k1" && document.activeElement === document.querySelector(".when-out .order-grip"); } },
      { run: () => document.querySelectorAll(".when-out .order-row")[0].querySelector(".order-remove").click() },
      { wait: 100, check: "and one is taken out", fn: () => document.querySelectorAll(".when-out .order-row").length === 3 && document.querySelector(".when-out .order-n").textContent === "1" },
    ] },
    "when-out-one": { ...base, http: { "GET accounts": { signing_in: [], providers: [] }, ...ORDER_HTTP(1) }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=accounts]" },
      { wait: 250, check: "with one plan the switch is greyed out, and says why", fn: () => { const row = document.querySelector(".when-out .when-out-switch"); return row.classList.contains("off") && row.querySelector(".toggle").disabled && row.textContent.includes("Needs another login or provider") && !document.querySelector(".order-list"); } },
    ] },
    "when-out-chat": { ...base, chats: [{ ...CHATS[0], provider: "claude", account: { id: "main", kind: "login" }, when_out: { mode: "", rows: [] } }, ...CHATS.slice(1)],
      http: { ...LOGIN_MODELS, ...ORDER_HTTP(3, true) }, steps: [
      { wait: 300, click: "#model" },
      { wait: 250, check: "the model menu says what this chat does, under its login", fn: () => { const row = document.querySelector("#popover .out-row"); return !!row && row.textContent.startsWith("When usage runs out") && row.textContent.includes("Use Pro") && row.querySelector(".out-next .order-mark").title === "Claude"; } },
      { run: () => document.querySelector("#popover .out-row").click() },
      { wait: 150, check: "three choices in plain words, the one in force ticked", fn: () => { const items = [...document.querySelectorAll("#popover .out-picker .login-item")]; return items.map((b) => b.querySelector(".menu-text span").textContent).join("|") === "Wait for the reset|Use another account|Use another, in my own order…" && items[1].classList.contains("on"); } },
      { run: () => document.querySelectorAll("#popover .out-picker .login-item")[0].click() },
      { wait: 150, check: "Wait is this chat's alone", fn: () => sentOf("when_out").at(-1)?.mode === "wait" && sentOf("when_out").at(-1)?.chat === "c1" && document.querySelector("#popover .out-row").textContent.includes("Wait for the reset") },
      { run: () => document.querySelector("#popover .out-row").click() },
      { wait: 150, run: () => document.querySelectorAll("#popover .out-picker .login-item")[2].click() },
      { wait: 150, check: "its own order starts from the one in Settings, to change from there", fn: () => { const rows = [...document.querySelectorAll("#popover .out-picker .order-row")]; return rows.length === 2 && !rows.some((r) => r.textContent.includes("Max")) && sentOf("when_out").at(-1)?.mode === "custom" && sentOf("when_out").at(-1)?.rows.length === 2; } },
      { check: "each row names a model and an effort: there is no leaving it open", fn: () => [...document.querySelectorAll("#popover .out-picker .order-row")].every((r) => { const [m, e] = r.querySelectorAll(".order-pick"); return m.value && e.value && ![...m.options, ...e.options].some((o) => o.value === ""); })
        && [...document.querySelectorAll("#popover .out-picker .order-row")].map((r) => [...r.querySelectorAll(".order-pick")].map((x) => x.value).join("/")).join() === "opus/high,gpt-6.3-astra/medium" },
    ] },
    // The computer lists Claude first; a Codex chat still goes to the other Codex login first while the order is worked out.
    "when-out-provider-first": { ...base, chats: [{ ...CHATS[0], provider: "codex", model_id: "gpt-5.5", account: { id: "main", kind: "login" }, when_out: { mode: "", rows: [] } }, ...CHATS.slice(1)],
      http: { "GET models": (query) => ({ ...LOGIN_MODELS["GET models"](query), current: "gpt-5.5" }), "GET usage_order": () => { const view = ORDER_HTTP(3, true)["GET usage_order"](); const w2 = { ...view.plans[2], account: "w2", label: "GPT · dom@work.example", plan: "Pro" }; return { ...view, plans: [...view.plans, w2], rows: [...view.rows, w2] }; } }, steps: [
      { wait: 300, click: "#model" },
      { wait: 250, check: "the next plan is its own provider's other login", fn: () => { const row = document.querySelector("#popover .out-row"); return row?.querySelector(".out-next .order-mark")?.title === "GPT" && row.textContent.includes("Use Pro"); } },
    ] },
    // The picture of the chat's three choices.
    "when-out-menu": { ...base, chats: [{ ...CHATS[0], provider: "claude", account: { id: "main", kind: "login" }, when_out: { mode: "", rows: [] } }, ...CHATS.slice(1)],
      http: { ...LOGIN_MODELS, ...ORDER_HTTP(3, true) }, steps: [
      { wait: 300, click: "#model" },
      { wait: 250, run: () => document.querySelector("#popover .out-row").click() },
      { wait: 300, check: "the three choices", fn: () => document.querySelectorAll("#popover .out-picker .login-item").length === 3 },
    ] },
    "when-out-row": { ...base, chats: [{ ...CHATS[0], provider: "claude", account: { id: "main", kind: "login" }, when_out: { mode: "", rows: [] } }, ...CHATS.slice(1)],
      http: { ...LOGIN_MODELS, ...ORDER_HTTP(3, true) }, steps: [
      { wait: 300, click: "#model" },
      { wait: 400, check: "the row under the login", fn: () => !!document.querySelector("#popover .out-row") },
    ] },
    "when-out-chat-one": { ...base, chats: [{ ...CHATS[0], provider: "claude", account: { id: "main", kind: "login" }, when_out: { mode: "", rows: [] } }, ...CHATS.slice(1)],
      http: { ...LOGIN_MODELS, ...ORDER_HTTP(1) }, steps: [
      { wait: 300, click: "#model" },
      { wait: 250, check: "with one plan the chat's row is greyed out too, and opens nothing", fn: () => { const row = document.querySelector("#popover .out-row"); row.click(); return row.classList.contains("off") && row.textContent.includes("Needs another login or provider") && !document.querySelector("#popover .out-picker"); } },
    ] },
    accounts: { ...base, http: {
      "GET defaults": (query) => ({ ...LOGIN_MODELS["GET models"](query), workdir: "~", folder: "~", mode: "auto" }), ...LOGIN_MODELS,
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
      { wait: 200, check: "each provider lists its accounts, with no tick and no Use: that choice is in New chats", fn: () => {
        const rows = [...document.querySelectorAll(".set-body .acct-row")];
        return rows.length === 6 && !!rows[0].querySelector(".secret:not(.shown)") && !document.querySelector(".set-body").textContent.includes("dom@") && rows[0].textContent.includes("Max")
          && rows[0].textContent.includes("Session 62% used · resets") && !document.querySelector(".set-body .acct-on") && !rows[0].querySelector(".acct-remove")
          && !rows[1].querySelector(".chip-btn") && rows[2].textContent.includes("Billed by the token")
          && !!rows[4].querySelector(".secret") && rows[4].textContent.includes("Pro");
      } },
      { check: "a login can be added where the provider takes several, and only there", fn: () => document.querySelectorAll(".set-body .acct-add").length === 2 },
      { click: ".set-nav-item[data-page=chats]" },
      { wait: 250, check: "New chats has one row for the model and its account, the email blurred", fn: () => {
        const rows = [...document.querySelectorAll(".set-body .set-row")], b = rows[0].querySelector(".start-btn");
        return rows.length === 4 && !!b.querySelector(".order-mark.logo") && b.textContent.includes("Opus 5.5") && b.querySelector(".start-plan").textContent === "· Max" && !b.textContent.includes("dom@example.com")
          && getComputedStyle(b.querySelector(".secret-text")).filter.includes("blur");
      } },
      { click: ".start-btn .secret-text" },
      { wait: 50, check: "a click on the email shows it, and opens no menu", fn: () => document.querySelector(".start-btn .secret.shown")?.textContent === "dom@example.com" && document.querySelector("#popover").hidden },
      { click: ".start-btn .secret-text" },
      { wait: 50, check: "and another blurs it again", fn: () => !document.querySelector(".start-btn .secret.shown") && document.querySelector("#popover").hidden },
      { click: ".set-body .start-btn" },
      { wait: 250, click: "#popover .model-list:not([hidden]) .login-row" },
      { wait: 150, check: "its menu's login row opens the accounts, emails blurred there too", fn: () => document.querySelectorAll("#popover .login-picker .login-item").length === 4
        && document.querySelector("#popover .login-back").textContent.includes("for new chats") && document.querySelectorAll("#popover .secret").length === 2 && !document.querySelector("#popover .secret.shown") },
      { run: () => document.querySelectorAll("#popover .secret-text")[1].click() },
      { wait: 50, check: "a click on an email there shows it and picks nothing", fn: () => document.querySelectorAll("#popover .secret.shown").length === 1 && !window.__http.some((r) => r.path === "accounts/default") },
      { run: () => document.querySelectorAll("#popover .secret-text")[1].click() },
      { run: () => document.querySelectorAll("#popover .login-picker .login-item")[1].click() },
      { wait: 200, check: "picking one makes it the one new chats start on, and the button names it", fn: () => window.__http.find((r) => r.method === "POST" && r.path === "accounts/default")?.body.account === "w1"
        && document.querySelector(".start-plan").textContent === "· Pro" },
      { run: () => [...document.querySelectorAll("#popover .model-list:not([hidden]) .model-item")].find((b) => b.textContent.includes("Sonnet")).click() },
      { wait: 200, check: "picking a model in the same menu keeps that account", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "defaults" && r.body?.model === "sonnet")
        && document.querySelector(".start-btn").textContent.includes("Sonnet 5.5") && document.querySelector(".start-plan").textContent === "· Pro" },
      { run: () => document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) },
      { click: ".set-nav-item[data-page=accounts]" },
      { wait: 250, run: () => {} },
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
        return !!row?.querySelector(".secret:not(.shown)") && !row.textContent.includes("dom@") && row.querySelector(".menu-sub").textContent === "Max" && !row.classList.contains("fixed") && !row.classList.contains("key");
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
      { run: () => [...document.querySelectorAll("#popover .provider-tab")].find((t) => t.title === "OpenRouter").click() },
      { wait: 400, check: "another provider's login is named too, with nothing to pick", fn: () => {
        const row = document.querySelector("#popover .model-list:not([hidden]) .login-row");
        return !document.querySelector("#popover").hidden && row?.textContent === "API key ····9c1dPay per use" && row.classList.contains("fixed");
      } },
      { run: () => [...document.querySelectorAll("#popover .provider-tab")].find((t) => t.title === "Claude").click() },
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
      { check: "tabs clicked in a hurry leave the menu the one height it opened with", fn: () => {
        const box = document.querySelector("#popover .model-menu"), set = parseFloat(box.style.height);
        return set >= 380 && Math.abs(box.offsetHeight - set) < 2;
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

    // What moves when something changes (motion.ts). Headless Chrome doesn't run the movements themselves on its
    // virtual clock, so these look at what is there while one is under way, and that it is all cleared up after.
    motion: { ...base, size: "1700,900", steps: [
      { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true } },
      { frame: { type: "start", chat: "c1", text: "ok, run the full suite" } },
      { frame: { type: "tool", chat: "c1", id: "m1", name: "Bash", detail: "pytest -q", done: false, at: 0 } },
      { wait: 100, check: "a step at work says so, with a ring", fn: () => document.querySelector(".msg.streaming .card-verb").textContent === "Running" && !!document.querySelector(".msg.streaming .state.running") },
      { frame: { type: "tool", chat: "c1", id: "m1", name: "Bash", detail: "pytest -q", done: true, output: "ok" } },
      { wait: 60, check: "done, its ring closes into a check", fn: () => !!document.querySelector(".msg.streaming .state.ok.closing .tick") },
      { check: "and its verb moves on, reading right on the way", fn: () => document.querySelector(".msg.streaming .card-verb").textContent === "Ran" },
      { frame: { type: "delta", chat: "c1", text: "All green." } },
      { wait: 60, check: "a redraw in the middle takes the ring up where it was", fn: () => parseInt(document.querySelector(".msg.streaming .closing")?.style.getPropertyValue("--ran")) < -40 },
      { wait: 1500, check: "then the step is a plain line again", fn: () => !document.querySelector(".msg .closing") && !document.querySelector(".msg .moving") && document.querySelector(".msg.streaming .card-verb").innerHTML === "Ran" },
      { frame: { type: "tool", chat: "c1", id: "m2", name: "Edit", detail: "server.py", done: false } },
      { frame: { type: "tool", chat: "c1", id: "m2", name: "Edit", detail: "server.py", done: true, is_error: true } },
      { wait: 100, check: "one that failed isn't said to have happened", fn: () => [...document.querySelectorAll(".msg.streaming .card-verb")].pop().textContent === "Edit" },
    ] },
    motionagents: { ...base, size: "1700,900", steps: [
      { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true } },
      { frame: { type: "start", chat: "c1", text: "ok, run the full suite" } },
      { frame: { type: "delta", chat: "c1", text: "On it." } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "n1", label: "Check the docs", done: false, started: now - 20 } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "n2", label: "Read the logs", done: false, started: now - 20 } },
      { frame: { type: "agent", chat: "c1", at: 0, id: "n3", label: "Look at CI", done: false, started: now - 20 } },
      { wait: 200, frame: { type: "agent", chat: "c1", at: 0, id: "n2", label: "Read the logs", done: true, duration_ms: 20000 } },
      { wait: 100, check: "an agent that ends keeps its place while its check is drawn", fn: () => workRows().length === 3 && !!workRows()[1].querySelector(".state.ok.closing") && pillText() === "2 working" },
      { wait: 1300, check: "and then folds away, the others where they were", fn: () => workRows().map((r) => r.querySelector(".work-name").textContent).join() === "Check the docs,Look at CI" },
      { frame: { type: "chat", ...CHATS[0], busy: true, context: { tokens: 118_000, window: 200_000 } } },
      { wait: 60, check: "the context's number is right while it rolls", fn: () => document.querySelector("#context-text").textContent === "59%" },
      { run: () => document.querySelector(".copy").click() },
      { wait: 60, check: "Copy becomes Copied, its icon a check", fn: () => document.querySelector(".copy").textContent === "Copied" && !!document.querySelector(".copy > svg:not(.leaving) > path[d=\"M20 6 9 17l-5-5\"]") },
      { wait: 1600, check: "and goes back, leaving nothing behind", fn: () => document.querySelector(".copy").textContent === "Copy" && document.querySelectorAll(".copy > svg").length === 1 },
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

    // A streaming reply is drawn again on every frame: the bubbles above it stay put rather than being taken out
    // and put back (that re-laid out the whole chat each frame), and its finished blocks keep their nodes.
    "streaming-keeps": { ...base, steps: (() => {
      let removed = 0, first = null, keptPre = null;
      return [
      { wait: 200, frame: { type: "chat", ...CHATS[0], busy: true } },
      { run: () => {
        first = document.querySelector("#transcript > .msg");
        new MutationObserver((records) => {
          for (const r of records) for (const n of r.removedNodes) {
            if (n.nodeType === 1 && !n.classList.contains("streaming") && !n.classList.contains("queued-wrap")) removed++;
          }
        }).observe(document.querySelector("#transcript"), { childList: true });
      } },
      { frame: { type: "start", chat: "c1", text: "explain the fix again" } },
      { frame: { type: "delta", chat: "c1", text: "First, the cause:\n\n```python\nif age < 60:\n" } },
      { frame: { type: "delta", chat: "c1", text: "    continue\n```\n\n" } },
      { wait: 400, check: "a finished code block in a streaming reply is coloured", fn: () => {
        keptPre = document.querySelector(".msg.streaming pre");
        return !!keptPre?.querySelector("[class^=hljs-]");
      } },
      { frame: { type: "delta", chat: "c1", text: "- one\n- two" } },
      { wait: 400, check: "and keeps its nodes while more streams in", fn: () =>
        document.querySelector(".msg.streaming")?.textContent.includes("two") && document.querySelector(".msg.streaming pre") === keptPre },
      { check: "the bubbles above a streaming reply are never taken out", fn: () =>
        removed === 0 && !!first?.isConnected && document.querySelector("#transcript > .msg") === first },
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
      { run: () => document.querySelector(".sent-picture").click() },
      { wait: 200, real: 3000, check: "a picture opens out of its thumbnail", fn: () => !document.querySelector("#viewer").hidden && document.querySelector(".sent-picture").style.visibility === "hidden" },
      { run: () => { document.querySelector("#viewer").click(); document.querySelector("#viewer").click(); } },
      { wait: 100, check: "and a second click closes it at once, the thumbnail back", fn: () => document.querySelector("#viewer").hidden && !document.querySelector(".sent-picture").style.visibility && !document.querySelector("#viewer").childElementCount },
    ] },

    // Links to files on the Vision computer: a sound plays under its line, the rest is opened by the native side.
    "file-links": { ...base, chats: CHATS.map((c) => (c.chat === "c1" ? { ...c, workdir: "/home/me/code/vision" } : c)), history: { ...HISTORY, c1: [
      { role: "user", text: "blend the exhale into the coughs" },
      { role: "assistant", text: "I also replaced the inhale and blended the exhale into all six coughs. Godot checks passed.\n\n[Listen to the new mix](C:/Users/me/OneMoreSpin/.backup/pipe%20heat/preview.mp3)\n\nThe timing is in [heat.gd](src/heat.gd:42), the notes in [notes.pdf](file:///C:/Users/me/notes.pdf), the shape in [this picture](/home/me/wave.png), and Godot's side in [their docs](https://docs.godotengine.org).", duration_ms: 327000 },
    ] }, steps: [
      { run: () => [...document.querySelectorAll("#transcript .md a")].forEach((a) => (window.__links ??= {})[a.textContent] = a) },
      { check: "a file link says where it goes", fn: () => window.__links["Listen to the new mix"].title === "C:/Users/me/OneMoreSpin/.backup/pipe heat/preview.mp3" },
      { run: () => window.__links["Listen to the new mix"].click() },
      { wait: 400, real: 8000, check: "a sound plays under its line", fn: () => { const a = document.querySelector("#transcript audio.sound"); return a?.controls && a.duration > 0 && a.previousElementSibling.textContent === "Listen to the new mix"; } },
      { run: () => window.__links["Listen to the new mix"].click() },
      { wait: 200, check: "the link again doesn't add a second player", fn: () => document.querySelectorAll("audio.sound").length === 1 && !window.__openedFiles },
      { run: () => { window.__links["heat.gd"].click(); window.__links["notes.pdf"].click(); } },
      { wait: 100, check: "other files are opened, from the chat's folder where the link is relative", fn: () => JSON.stringify(window.__openedFiles) === JSON.stringify(["/home/me/code/vision/src/heat.gd", "C:/Users/me/notes.pdf"]) },
      { check: "a web link keeps its address", fn: () => window.__links["their docs"].href === "https://docs.godotengine.org/" && !window.__links["their docs"].dataset.file },
      { run: () => window.__links["this picture"].click() },
      { wait: 200, check: "a picture opens full size", fn: () => !document.querySelector("#viewer").hidden && document.querySelector("#viewer img")?.src.startsWith("blob:") },
      { run: () => document.querySelector("#viewer").click() },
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
    // A merge that takes longer than its answer is waited for (a pull request, a repository's hooks).
    "chat-agents-long": { ...base, http: {
      "POST chats/c1/agents/a1/merge": () => { window.__frame({ type: "crew", chat: "c1", agent: DONE({ state: "working", merging: true, to_merge: false }) }); return soon({}, 100, noAnswer("chats/c1/agents/a1/merge"))(); },
      "GET chats/c1/agents/a1": () => DONE(window.__no ? { note: "not merged: it conflicts with main in vision/server.py" } : { state: "working", merging: true, to_merge: false }) }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [DONE()] } },
      { wait: 200, click: "#working-pill" },
      { wait: 100, run: () => workRows()[0].querySelector(".work-merge").click() },
      { wait: 400, check: "it is still merging, not refused", fn: () => workRows()[0].querySelector(".work-now").textContent === "Merging…" && !/Merged|error/.test(document.querySelector("#toast").textContent) },
      { run: () => { window.__no = true; window.__frame({ type: "crew", chat: "c1", agent: DONE({ note: "not merged: it conflicts with main in vision/server.py" }) }); } },
      { wait: 2200, check: "refused in the end, it says why, and can be merged again", fn: () => workRows()[0].querySelector(".work-now").textContent === "Not merged: it conflicts with main in vision/server.py" && !!workRows()[0].querySelector(".work-merge") },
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
    "chat-agent-session": { ...base, http: {
      "GET chats/c1/agents/a1": () => CREW("a1", { title: "Import bank statements", task: BRIEF }), "GET chats/c1/agents/a1/session": SESSION(() => importing),
    }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [CREW("a1", { title: "Import bank statements", task: BRIEF, steps: ["ran the tests"] })] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, run: () => workRows()[0].querySelector(".work-open").click() },
      { wait: 100, run: () => workRows()[0].querySelector(".work-more .chip-btn").click() },
      { wait: 300, check: "an agent at work shows its session as a conversation under what it was asked", fn: () => document.querySelectorAll(".thread-progress .session-rows > .msg").length === 5 && !document.querySelector(".session-asked") && document.querySelector(".thread-progress .status").textContent === "Working…" && document.querySelector(".thread-request").textContent.includes("Done when a sample file") },
      { check: "still with no message box", fn: () => !document.querySelector(".thread-page textarea") },
      { run: () => nextCall(CALL("t13", "Write", "docs/import.md", { done: false })) },
      { wait: 2100, check: "as it goes on", fn: () => [...document.querySelectorAll(".thread-progress .steps-text")].at(-1).textContent === "Writing docs/import.md" },
    ] },
    "chat-agent-session-done": { ...base, http: {
      "GET chats/c1/agents/a1": () => CREW("a1", { title: "Import bank statements", task: BRIEF }), "GET chats/c1/agents/a1/session": SESSION(() => importing),
    }, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [CREW("a1", { title: "Import bank statements", task: BRIEF, steps: ["ran the tests"] })] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, run: () => workRows()[0].querySelector(".work-open").click() },
      { wait: 100, run: () => workRows()[0].querySelector(".work-more .chip-btn").click() },
      { wait: 300, run: () => { nextRow("assistant", "Statements import from a CSV.", []); importing.working = false; window.__frame({ type: "crew", chat: "c1", agent: CREW("a1", { title: "Import bank statements", state: "finished", to_merge: false, began_at: 0, worked_s: 300, summary: "Statements import from a CSV." }) }); } },
      { wait: 300, check: "done, its report takes that place, with the session a click away", fn: () => !document.querySelector(".thread-progress .session") && document.querySelector(".thread-result").textContent.trim() === "Statements import from a CSV." && visible(".thread-page > .thread-body > .act-whole") },
      { click: ".thread-page > .thread-body > .act-whole" },
      { wait: 300, check: "all of it, over its page", fn: () => inSession("h2").textContent === "Import bank statements" && sessionSays() === "session-asked,assistant,assistant,assistant,user,assistant,assistant" && !inSession("textarea") },
      { key: [".session-page .thread-body", "Escape"] },
      { wait: 100, check: "and back to that", fn: () => !inSession() && !!document.querySelector(".thread-page .thread-result") && document.activeElement.classList.contains("act-whole") },
      { click: ".thread-page > .thread-body > .act-whole" }, { wait: 300 },
    ] },
    "chat-agent-session-old": { ...base, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [CREW("a1", { title: "Fix the upload limit", steps: ["read vision/server.py", "ran the upload tests"] })] } },
      { wait: 200, click: "#working-pill" },
      { wait: 200, run: () => workRows()[0].querySelector(".work-open").click() },
      { wait: 100, run: () => workRows()[0].querySelector(".work-more .chip-btn").click() },
      { wait: 300, check: "on a Vision that can't tell, an agent's page keeps its bare steps", fn: () => document.querySelector(".thread-progress").textContent === "Read vision/server.pyRan the upload tests" && !visible(".thread-page .act-whole") },
    ] },
    // ------------------------------------------------ Conductor (conductor.ts, activity.ts)
    conductor: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, check: "the app opens on Conductor", fn: () => document.querySelector("#chat-title").textContent === "Conductor" && document.querySelector("#conductor-row").classList.contains("active") },
      { check: "its row says how it stands", fn: () => document.querySelector(".cond-row-sub").textContent === "2 working" && document.querySelector(".cond-row-needs").textContent === "2 need you" },
      { check: "it is over the list and not in it", fn: () => !rowNamed("Conductor") && document.querySelectorAll("#chats .chat-item").length === CHATS.length
        && document.querySelector("#conductor-row").getBoundingClientRect().bottom <= document.querySelector(".side-row").getBoundingClientRect().top },
      { check: "with nothing on it to close it", fn: () => !document.querySelector("#conductor-row .close") },
      { check: "All activity and Coming up have made way for the panel", fn: () => !visible(".side-row[data-action=agents]") && !visible(".side-row[data-action=scheduled]") && visible(".side-row[data-action=history]") },
      { check: "what the reply was about stands under it as cards", fn: () => [...document.querySelectorAll(".cond-card.open .cond-name")].map((n) => n.textContent).join() === "Website: Login bug,Recipes app: Dark mode" },
      { check: "one to merge has its size and three ways on", fn: () => cardOf("job:co/w1").querySelector(".cond-files").textContent === "2 files+18−4" && buttonsIn(cardOf("job:co/w1")) === "Merge,See the changes,Not yet" },
      { check: "a question has its answers", fn: () => buttonsIn(cardOf("question:q1")) === "Follow the phone,Its own switch,Something else,Not yet" },
      { check: "the panel lists all of it", fn: () => panelSections() === "Needs you 2, Working 2, In the background 3, Done today 3" },
      { check: "…with a word on the whole", fn: () => panel(".act-sum").textContent === "2 need you · 2 working" && window.__tray === "2 need you · 2 working" },
      { check: "Conductor's workers aren't in the header a second time", fn: () => !visible("#working-pill") },
      { check: "its own menu item is on", fn: () => window.__conductorMenu === true },
      { check: "it can't be renamed", fn: () => { document.querySelector("#chat-title").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); return !document.querySelector(".rename-input"); } },
      { check: "and has no edited copies", fn: () => !document.querySelector("#transcript .act.edit") },
    ] },
    // What the cards do while their buttons work, and after.
    conductorworking: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon({}, 60000), "POST conductor/questions/q1/answer": soon({}, 60000) }), steps: [
      { wait: 500, run: () => { pressIn(cardOf("job:co/w1"), "Merge"); pressIn(cardOf("question:q1"), "Its own switch"); } },
      { wait: 150, check: "the button says it is working", fn: () => cardOf("job:co/w1").querySelector(".cond-btn.going")?.textContent === "Merging…" && !!cardOf("job:co/w1").querySelector(".going .cond-ring") },
      { check: "and the others wait", fn: () => [...cardOf("job:co/w1").querySelectorAll("button"), ...cardOf("question:q1").querySelectorAll("button")].every((b) => b.disabled) },
      { check: "the same job in the panel says it too", fn: () => panelRow("Login bug").querySelector(".cond-btn").textContent === "Merging…" },
      { check: "the answer went as it reads", fn: () => postsTo("conductor/questions/q1/answer")[0].body.text === "Its own switch" },
      { check: "one press is one request", fn: () => { cardOf("job:co/w1").querySelector(".going").click(); return postsTo("chats/co/agents/w1/merge").length === 1; } },
    ] },
    conductorrefused: { size: "1440,900", ...withConductor(), http: CO_HTTP({
      "POST chats/co/agents/w1/merge": MERGES(DIRTY),
      "POST conductor/questions/q1/answer": soon({}, 80, noAnswer("conductor/questions/q1/answer")) }), steps: [
      { wait: 500, run: () => { pressIn(cardOf("job:co/w1"), "Merge"); pressIn(cardOf("question:q1"), "Follow the phone"); } },
      { wait: 150, check: "while the server is at it, the card says so", fn: () => cardOf("job:co/w1").querySelector(".cond-how")?.textContent === "Merging" },
      { check: "…and nothing has gone wrong yet", fn: () => !cardOf("job:co/w1").querySelector(".cond-no") },
      { wait: 600, check: "a merge that didn't go through says why, by its button", fn: () => cardOf("job:co/w1").querySelector(".cond-no")?.textContent === "Not merged: the folder has uncommitted changes: commit or stash them first." },
      { check: "…and can be tried again", fn: () => buttonsIn(cardOf("job:co/w1")).startsWith("Try again,") },
      { check: "an answer that didn't arrive says so in plain words", fn: () => cardOf("question:q1").querySelector(".cond-no").textContent === "Couldn't reach Vision. Try again." },
      { check: "nothing is taken for done", fn: () => document.querySelector(".cond-row-needs").textContent === "2 need you" },
      { check: "the panel's row says it as well, once", fn: () => panelRow("Login bug").querySelector(".cond-no").textContent.startsWith("Not merged: the folder has") && panelRow("Login bug").querySelector(".act-line").textContent === "Ready to merge" },
      { frame: STAND({ needs: [LOGIN({ line: `Couldn't be merged: ${DIRTY}` }), DARK()], working: [IMPORT({ line: "Writing it up" }), CHORES()] }) },
      { wait: 150, check: "other work moving on leaves the reason where it is", fn: () => cardOf("job:co/w1").querySelector(".cond-no")?.textContent.startsWith("Not merged:") && !!panelRow("Login bug").querySelector(".cond-no") },
    ] },
    // The same from the pages Merge is on: the job's, and its changes. What went wrong stays there to be read.
    conductorrefusedjob: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": MERGES(DIRTY),
        "GET chats/co/agents/w7": () => HALF(), "POST chats/co/agents/w7/merge": MERGES(DIRTY, 300, { list: "done", item: HALFDONE, agent: HALF }) }),
      conductor: STAND({ done: [HALFDONE(), ...ENDED()] }), steps: [
      { wait: 500, run: () => openPanelRow("Login bug") },
      { wait: 200, run: () => { const b = panel(".act-acts .go"); b.focus(); b.click(); } },
      { wait: 150, check: "its page says it is being merged, with nothing on it to stop", fn: () => panel(".act-status b").textContent === "Merging" && buttonsIn(panel(".act-acts")).startsWith("Merging…,") && !buttonsIn(panel(".act-acts")).includes("Stop") },
      { check: "…and keeps the report", fn: () => panel(".act-report").textContent.startsWith("The session cookie") },
      { wait: 600, check: "refused, it says why and goes on saying it", fn: () => panel(".act-report .cond-no")?.textContent.startsWith("Not merged: the folder has uncommitted changes") && buttonsIn(panel(".act-acts")).startsWith("Try again,") && panel(".act-status b").textContent === "Ready to merge" },
      { check: "whoever pressed it by keyboard is still on the page", fn: () => !!document.activeElement.closest("#activity") },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })) },
      { wait: 100, check: "where Escape goes back, and stops nothing", fn: () => !panel(".act-page") && !sentOf("cancel").length },
      { frame: STAND({ done: [HALFDONE(), ...ENDED()] }) },
      { wait: 100, run: () => openPanelRow("Export to PDF") },
      { wait: 200, run: () => pressIn(panel(".act-acts"), "Merge") },
      { wait: 700, check: "one that was stopped half way says why as well", fn: () => panel(".act-status b").textContent === "Stopped" && panel(".act-report .cond-no")?.textContent.startsWith("Not merged: the folder has uncommitted changes") },
    ] },
    conductorrefusedchanges: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": MERGES(DIRTY) }), steps: [
      { wait: 500, run: () => pressIn(cardOf("job:co/w1"), "See the changes") },
      { wait: 200, run: () => { const b = document.querySelector(".changes-page .go"); b.focus(); b.click(); } },
      { wait: 150, check: "over its changes the button says it is merging", fn: () => buttonsIn(document.querySelector(".changes-page .thread-actions")) === "Merging…" },
      { wait: 600, check: "refused, the reason stands there and stays", fn: () => document.querySelector(".changes-no").textContent.startsWith("Not merged: the folder has uncommitted changes") && buttonsIn(document.querySelector(".changes-page .thread-actions")) === "Try again" },
      { check: "whoever pressed it by keyboard is still on the page", fn: () => !!document.activeElement.closest(".changes-page") },
      { run: () => pressIn(document.querySelector(".changes-page"), "Try again") },
      { wait: 30, check: "tried again, it goes", fn: () => !document.querySelector(".changes-no").textContent },
      { wait: 700, key: [".changes-page", "Escape"] },
      { wait: 100, check: "Escape leaves them, and stops nothing", fn: () => !document.querySelector(".changes-page") && !sentOf("cancel").length },
    ] },
    conductorrefusedelsewhere: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => pressIn(cardOf("job:co/w1"), "See the changes") },
      { wait: 200, frame: STAND({ needs: [DARK()], working: [LOGIN({ state: "working", line: "Merging", files: null }), IMPORT(), CHORES()] }) },
      { wait: 150, check: "merged from the phone, its changes say so here", fn: () => buttonsIn(document.querySelector(".changes-page .thread-actions")) === "Merging…" && document.querySelector(".changes-page .go").disabled },
      { frame: STAND({ needs: [LOGIN({ line: `Couldn't be merged: ${DIRTY}` }), DARK()] }) },
      { wait: 150, check: "refused there, the reason is here too", fn: () => document.querySelector(".changes-no").textContent.startsWith("Couldn't be merged: the folder has uncommitted changes") },
    ] },
    // An answer given on the phone while this window's reader is further up, half way through another answer.
    conductoranswered: { size: "1440,700", ...withConductor({ conductor: STAND({ needs: [DARK(), PHOTO()] }), history: { ...HISTORY, co: ANSWERED("") } }), steps: [
      { wait: 500, run: () => { const c = cardOf("question:q9"), t = document.querySelector("#transcript"); t.scrollTop += cardOf("question:q1").getBoundingClientRect().top - t.getBoundingClientRect().top - 60;
        t.dispatchEvent(new Event("scroll")); c.querySelector("textarea").focus(); document.execCommand("insertText", false, "The one with the boat"); document.activeElement.setSelectionRange(8, 12);
        window.__top = (words) => [...t.children].find((x) => x.textContent.includes(words)).offsetTop - t.scrollTop; window.__at = window.__top("Two things for you."); } },
      { run: () => { sceneNow().history.co = ANSWERED("Answered: Follow the phone"); window.__frame(STAND({ needs: [PHOTO()] })); } },
      { wait: 200, check: "the card says what was answered there", fn: () => cardOf("question:q1").textContent.endsWith("Answered: Follow the phone") },
      { check: "the transcript is where it was", fn: () => document.querySelector("#transcript").scrollTop > 200 && Math.abs(window.__top("Two things for you.") - window.__at) <= 1 },
      { check: "and so is the cursor, in the words being typed", fn: () => { const t = document.activeElement; return t === cardOf("question:q9").querySelector("textarea") && t.value === "The one with the boat" && t.selectionStart === 8 && t.selectionEnd === 12; } },
      { frame: { type: "start", chat: "co", text: "> Should it follow the phone's setting, or have its own switch?\nFollow the phone" } },
      { wait: 100, frame: { type: "delta", chat: "co", text: "Told it." } },
      { wait: 100, run: () => { sceneNow().history.co = [...ANSWERED("Answered: Follow the phone"), { role: "user", text: "> Should it follow the phone's setting, or have its own switch?\nFollow the phone" }, { role: "assistant", text: "Told it.", duration_ms: 900 }];
        window.__frame({ type: "done", chat: "co", text: "Told it.", error: "", busy: false, duration_ms: 900 }); } },
      { wait: 200, check: "nor does Conductor's reply to it move anything", fn: () => document.querySelector("#transcript").textContent.includes("Told it.") && Math.abs(window.__top("Two things for you.") - window.__at) <= 1 && document.activeElement === cardOf("question:q9").querySelector("textarea") && document.activeElement.selectionStart === 8 },
      { run: () => { document.activeElement.blur(); const t = document.querySelector("#transcript"); t.style.overflowAnchor = "none";  // (as in WebKit, which keeps no place by itself)
        t.scrollTop += window.__top("Reading note 12") - t.offsetTop - 40; t.dispatchEvent(new Event("scroll")); window.__at = window.__top("Reading note 12");
        sceneNow().history.co = [...ANSWERED("Answered: Follow the phone", "Answered: The boat"), ...sceneNow().history.co.slice(-2)]; window.__frame(STAND({ needs: [] })); } },
      { wait: 200, check: "one that folds above what is being read doesn't move that either", fn: () => cardOf("question:q9").textContent.endsWith("Answered: The boat") && Math.abs(window.__top("Reading note 12") - window.__at) <= 1 },
      { run: () => { const t = document.querySelector("#transcript"); t.scrollTop = t.scrollHeight; t.dispatchEvent(new Event("scroll")); } },
      { frame: { type: "start", chat: "co", text: "And the budget?" } }, { frame: { type: "delta", chat: "co", text: "Nearly there. ".repeat(60) } },
      { wait: 200, check: "read from the bottom, it goes on following", fn: () => { const t = document.querySelector("#transcript"); return t.scrollHeight - t.scrollTop - t.clientHeight < 2; } },
    ] },
    // ------------------------------------------------ with less motion asked for, the focus goes where it goes with it
    conductorreduced: { size: "940,700", reduced: true, ...withConductor(), steps: [
      { wait: 400, check: "less motion is asked for", fn: () => matchMedia("(prefers-reduced-motion: reduce)").matches },
      { click: "#activity-btn" },
      { check: "the panel opens with the focus on its title", fn: () => document.activeElement === panel("h2") },
      { run: () => openPanelRow("Import bank statements") },
      { check: "a job on its name", fn: () => document.activeElement === panel("h2") && panel("h2").textContent === "Import bank statements" },
      { run: () => panel(".act-back").click() },
      { check: "back on the row it came from", fn: () => document.activeElement === panelRow("Import bank statements").querySelector(".act-open") },
      { run: () => openPanelRow("Dark mode") }, { check: "a question on its name", fn: () => document.activeElement === panel("h2") && panel("h2").textContent === "Dark mode" },
      { run: () => panel(".act-back").click() }, { check: "and back", fn: () => document.activeElement === panelRow("Dark mode").querySelector(".act-open") },
      { run: () => openPanelRow("PR 12") }, { check: "a watch", fn: () => document.activeElement === panel("h2") && panel("h2").textContent.includes("PR 12") },
      { run: () => panel(".act-back").click() }, { check: "and back", fn: () => document.activeElement === panelRow("PR 12").querySelector(".act-open") },
      { run: () => openPanelRow("Morning summary") }, { check: "a scheduled prompt", fn: () => document.activeElement === panel("h2") && panel("h2").textContent === "Morning summary" },
      { run: () => { panel(".act-back").click(); openPanelRow("Login bug"); } },
      { wait: 200, run: () => { const b = [...panel(".act-acts").querySelectorAll("button")].find((x) => x.textContent === "See the changes"); b.focus(); b.click(); } },
      { check: "the changes have it over the chat", fn: () => document.activeElement === document.querySelector(".changes-page") && !panelShown() },
      { wait: 500, click: ".changes-page .thread-back" },  // (long enough for the panel to be hidden behind them)
      { check: "and give it back to the button that opened them", fn: () => panelShown() && document.activeElement.textContent === "See the changes" && !!document.activeElement.closest("#activity") },
      { run: () => { panel(".act-back").click(); document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })); } },
      { check: "Escape puts the panel away and goes on in the message box", fn: () => !panelShown() && document.activeElement.id === "input" },
    ] },
    conductorreducedwide: { size: "1440,900", reduced: true, ...withConductor(), steps: [
      { wait: 400, click: "#activity .act-hide" },
      { wait: 500, check: "put away", fn: () => !panelShown() },
      { click: "#activity-btn" },
      { check: "beside the chat it opens on its title too", fn: () => document.activeElement === panel("h2") && document.documentElement.classList.contains("activity-beside") },
      { run: () => { const b = cardOf("job:co/w1").querySelector("[data-key=changes]"); b.focus(); b.click(); } },
      { wait: 200, click: ".changes-page .thread-back" },
      { check: "from the chat's own cards the changes give it back there", fn: () => document.activeElement === cardOf("job:co/w1").querySelector("[data-key=changes]") },
    ] },
    // ------------------------------------------------ a connection that drops as a page opens
    conductorblip: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "GET chats/co/agents/w4": ONCE_DOWN("chats/co/agents/w4", () => WORKER("w4", { title: "Weekly reminders", task: "Remind people of what comes round every week.", steps: ["reading the calendar code"] })),
        "GET watches": ONCE_DOWN("watches", () => CO_HTTP()["GET watches"]), "GET scheduled": ONCE_DOWN("scheduled", () => CO_HTTP()["GET scheduled"]), "GET chats/co/agents/w1/diff": ONCE_DOWN("chats/co/agents/w1/diff", LOGIN_DIFF) }), steps: [
      { wait: 500, run: () => openPanelRow("Weekly reminders") },
      { wait: 200, check: "a job that couldn't be fetched says that, not that it is gone", fn: () => panel(".act-report").textContent === "Couldn't reach Vision. The rest shows here once it answers." && panel("h2").textContent === "Weekly reminders" },
      { check: "and can be told something all the same", fn: () => visible("#activity .act-tell") },
      { run: () => blip() },
      { wait: 200, check: "back online, the rest is there", fn: () => panel(".act-brief").textContent.includes("Remind people of what comes round") && !panel(".act-report").textContent && panel(".act-step.now").textContent === "Reading the calendar code" },
      { run: () => { panel(".act-back").click(); openPanelRow("PR 12"); } },
      { wait: 200, check: "a watch too", fn: () => panel(".act-facts").textContent.startsWith("Couldn't reach Vision.") },
      { run: () => blip() },
      { wait: 200, check: "…which comes in", fn: () => panel(".act-box").textContent.startsWith("gh pr view 12") && buttonsIn(panel(".act-acts")) === "Stop watching" },
      { run: () => { panel(".act-back").click(); openPanelRow("Morning summary"); } },
      { wait: 200, run: () => blip() },
      { wait: 200, check: "and a scheduled prompt", fn: () => panel(".act-box").textContent.startsWith("Say what needs me today") },
      { run: () => { panel(".act-back").click(); pressIn(cardOf("job:co/w1"), "See the changes"); } },
      { wait: 200, check: "changes that couldn't be fetched say so in plain words", fn: () => document.querySelector(".changes-page .thread-body").textContent === "Couldn't reach Vision. The rest shows here once it answers." },
      { run: () => blip() },
      { wait: 200, check: "…and come in as well", fn: () => document.querySelectorAll(".changes-page .change-file").length === 2 && !document.querySelector(".changes-page").textContent.includes("Couldn't reach") },
      { check: "nothing was asked for twice over", fn: () => window.__http.filter((r) => r.path === "chats/co/agents/w4").length === 2 && window.__http.filter((r) => r.path === "watches").length === 2 },
    ] },
    // …when only that one request was lost, and the connection never knew.
    conductorblipalone: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "GET chats/co/agents/w4": ONCE_DOWN("chats/co/agents/w4", () => WORKER("w4", { title: "Weekly reminders", task: "Remind people of what comes round every week." })) }), steps: [
      { wait: 300, run: () => openPanelRow("Weekly reminders") },
      { wait: 3400, check: "it is asked for again a little later", fn: () => panel(".act-brief").textContent.includes("Remind people of what comes round") },
    ] },
    // What is gone on the computer, in the words it uses for that.
    conductorgone: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon({}, 60, refused(404, "no agent w1")), "POST conductor/questions/q1/answer": soon({}, 60, refused(404, "nothing here is called q1")) }), steps: [
      { wait: 500, run: () => { pressIn(cardOf("job:co/w1"), "Merge"); pressIn(cardOf("question:q1"), "Follow the phone"); } },
      { wait: 300, check: "a job that is gone is said to be, in plain words", fn: () => cardOf("job:co/w1").querySelector(".cond-no").textContent === "It isn't there any more." },
      { check: "a question as well", fn: () => cardOf("question:q1").querySelector(".cond-no").textContent === "It isn't there any more." },
    ] },
    // ------------------------------------------------ a merge that outlasts the wait for its answer
    conductorlong: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": () => { window.__frame(STAND({ needs: [DARK()], working: [LOGIN({ state: "working", line: "Merging", files: null }), IMPORT(), CHORES()] })); return soon({}, 200, noAnswer("chats/co/agents/w1/merge"))(); },
        "GET chats/co/agents/w1": () => (window.__landed ? FIXED({ state: "finished", merged: true, to_merge: false }) : window.__pressed ? FIXED({ state: "working", merging: true, to_merge: false }) : FIXED()) }), steps: [
      { wait: 500, run: () => openPanelRow("Login bug") },
      { wait: 200, run: () => { window.__pressed = true; pressIn(panel(".act-acts"), "Merge"); } },
      { wait: 600, check: "while it goes on, nothing says it failed", fn: () => !document.querySelector(".cond-no:not(:empty)") && cardOf("job:co/w1").querySelector(".cond-how").textContent === "Merging" },
      { check: "its page still says it is merging, and offers no second go", fn: () => panel(".act-status b").textContent === "Merging" && buttonsIn(panel(".act-acts")).startsWith("Merging…,") && [...panel(".act-acts").querySelectorAll("button")].every((b) => b.disabled) },
      { run: () => { window.__landed = true; window.__frame(STAND({ needs: [DARK()], done: [LOGIN({ state: "merged", line: "Merged", at: now, files: null }), ...ENDED()] })); } },
      { wait: 200, check: "done, it is merged everywhere", fn: () => panel(".act-status b").textContent === "Merged" && cardOf("job:co/w1").textContent.endsWith("Merged") && !document.querySelector(".cond-no:not(:empty)") },
    ] },
    conductorunreached: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon({}, 60, noAnswer("chats/co/agents/w1/merge")), "GET chats/co/agents/w1": soon({}, 60, noAnswer("chats/co/agents/w1")) }), steps: [
      { wait: 500, run: () => pressIn(cardOf("job:co/w1"), "Merge") },
      { wait: 400, check: "a merge that never got there says so, and can be tried again", fn: () => cardOf("job:co/w1").querySelector(".cond-no").textContent === "Couldn't reach Vision. Try again." && buttonsIn(cardOf("job:co/w1")).startsWith("Try again,") },
    ] },
    // The connection goes in the middle of one: it isn't known to have failed, and what comes next says how it went.
    conductorcutoff: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": () => { window.__frame(STAND({ needs: [DARK()], working: [LOGIN({ state: "working", line: "Merging", files: null }), IMPORT(), CHORES()] })); return soon({}, 100, noAnswer("chats/co/agents/w1/merge"))(); },
        "GET chats/co/agents/w1": soon({}, 60, noAnswer("chats/co/agents/w1")) }), steps: [
      { wait: 500, run: () => openPanelRow("Login bug") }, { wait: 200, run: () => pressIn(panel(".act-acts"), "Merge") },
      { wait: 400, check: "it is still said to be merging", fn: () => cardOf("job:co/w1").querySelector(".cond-how")?.textContent === "Merging" && panel(".act-status b").textContent === "Merging" && !document.querySelector(".cond-no:not(:empty)") },
      { frame: STAND({ needs: [LOGIN({ line: `Couldn't be merged: ${DIRTY}` }), DARK()] }) },
      { wait: 150, check: "and why it didn't go through, once that is known", fn: () => cardOf("job:co/w1").querySelector(".cond-no")?.textContent === `Couldn't be merged: ${DIRTY}` && buttonsIn(cardOf("job:co/w1")).startsWith("Merge,") && panel(".act-report .cond-no, .act-report .act-bad")?.textContent.startsWith("Couldn't be merged: the folder") },
    ] },
    conductorsettled: { size: "1440,900", ...withConductor({
      conductor: STAND({ needs: [DARK({ id: "question:q9", text: "Which photo goes on the front page?", place: "Website", title: "Front page", options: [] })], done: [JOB("w1", "Website", "Login bug", "merged", "Merged", { at: earlier(0.1) }), ...ENDED()] }),
      history: { ...HISTORY, co: [...TALK.slice(0, 5), { ...TALK[5], cards: [LOGIN({ settled: "Merged" }), DARK({ settled: "Answered: Follow the phone" }), JOB("w9", "Notes", "Export to PDF", "stopped", "Stopped", { settled: "Closed" })] },
        { role: "user", text: "Anything else?" },
        { role: "assistant", text: "One thing for the website, whenever you like.", duration_ms: 2000, cards: [DARK({ id: "question:q9", text: "Which photo goes on the front page?", place: "Website", title: "Front page", options: [] })] }] } }), steps: [
      { wait: 500, check: "what is settled is one quiet line each", fn: () => [...document.querySelectorAll(".cond-card:not(.open) .cond-line")].map((l) => l.textContent).join("|") === "Website: Login bugMerged|Recipes app: Dark modeAnswered: Follow the phone|Notes: Export to PDFClosed" },
      { check: "with no buttons left on it", fn: () => !document.querySelector(".cond-card:not(.open) .cond-btn") },
      { check: "a question without options takes words straight away", fn: () => !!cardOf("question:q9").querySelector("textarea") && buttonsIn(cardOf("question:q9")).includes("Not yet") },
      { check: "one that needs you is said in the singular", fn: () => document.querySelector(".cond-row-needs").textContent === "1 needs you" },
      { run: () => cardOf("job:co/w1").querySelector(".cond-line").click() },
      { wait: 200, check: "a settled job still opens", fn: () => panel("h2").textContent === "Login bug" },
    ] },
    // A merge and an answer, from the click to the server's word on them.
    // ------------------------------------------------ being kept posted (vision/posted.py)
    conductorposted: { size: "1440,900", ...withConductor({ conductor: AT_WORK(), history: { ...HISTORY, co: ONGOING() } }), steps: [
      { wait: 500, check: "a job has its card where it was started, with what it is on and for how long", fn: () => cardOf("job:co/w3").classList.contains("live") && cardOf("job:co/w3").textContent === "Budget: Import bank statements31 minRunning the tests again" && !!cardOf("job:co/w3").querySelector(".cond-ring") },
      { check: "what they said stands below, each job's under its name", fn: () => [...document.querySelectorAll(".posted-name")].map((n) => n.textContent).join("|") === "Budget: Import bank statements|Notes: Weekly reminders|Budget: Import bank statements" },
      { check: "the newest few of it", fn: () => postedLines().length === 4 && postedLines()[0].startsWith("2 tests failed") && document.querySelector(".posted-more").textContent === "2 earlier" },
      { frame: { type: "note", chat: "co", text: "Budget, Import bank statements: All 31 tests pass.", update: IMPORTS("All 31 tests pass.", 0) } },
      { wait: 200, check: "one that comes joins them", fn: () => document.querySelectorAll("#transcript .posted").length === 1 && postedLines().length === 4 && postedLines()[3] === "All 31 tests pass." && document.querySelector(".posted-more").textContent === "3 earlier" },
      { frame: { type: "note", chat: "co", text: "Budget, Import bank statements: All 31 tests pass.", update: IMPORTS("All 31 tests pass.", 0) } },
      { wait: 150, check: "once, though it is told twice", fn: () => postedLines().filter((t) => t === "All 31 tests pass.").length === 1 },
      { check: "and notifies nobody", fn: () => !window.__notified.length },
      { frame: AT_WORK({ line: "Writing down how it works" }) },
      { wait: 150, check: "the card goes on with it, the other as it was", fn: () => cardOf("job:co/w3").querySelector(".cond-how").textContent === "Writing down how it works" && cardOf("job:co/w4").querySelector(".cond-how").textContent === "Reading the calendar code" },
      { wait: 400 },
    ] },
    conductorpostedall: { size: "940,900", ...withConductor({ conductor: AT_WORK(), history: { ...HISTORY, co: ONGOING() } }), steps: [
      { wait: 500, click: ".posted-more" },
      { wait: 100, check: "the earlier ones open", fn: () => postedLines().length === 6 && postedLines()[0].startsWith("The bank writes") && document.querySelector(".posted-more").textContent === "Show fewer" },
      { frame: { type: "note", chat: "co", text: "x", update: IMPORTS("All 31 tests pass.", 0) } },
      { wait: 150, check: "and stay so as more comes", fn: () => postedLines().length === 7 },
      { run: () => document.querySelectorAll(".posted-name")[1].click() },
      { wait: 400, check: "a job's name leads to what it is doing", fn: () => visible("#activity") && panel(".act-title, h3, .act-page")?.textContent.includes("Weekly reminders") },
    ] },
    conductorpostedover: { size: "1440,900", ...withConductor({ conductor: STAND({ needs: [LOGIN()], working: [], done: ENDED() }), history: { ...HISTORY, co: [
      { role: "user", text: "Fix the login bug on the website, and export my notes to PDF." },
      { role: "assistant", text: "On it.", duration_ms: 5200, cards: [STARTED(LOGIN({ settled: "Finished after 14 minutes" })), STARTED(JOB("w7", "Notes", "Export to PDF", "stopped", "Stopped", { settled: "Stopped after 3 minutes" }))] },
      POSTS([POST("w1", "Website", "Login bug", "Found the cause: a session lasts an hour where it should last 30 days.", 12), POST("w1", "Website", "Login bug", "It lasts 30 days now, and a test makes sure of it.", 6)]),
      { role: "note", text: "Login bug reported back" },
      { role: "assistant", text: "The login bug is fixed and ready for you.", duration_ms: 21000, cards: [LOGIN()] },
    ] } }), steps: [
      { wait: 500, check: "a job that is over says how it went where it was started", fn: () => [...document.querySelectorAll(".cond-card:not(.open) .cond-line")].map((l) => l.textContent).join("|") === "Website: Login bugFinished after 14 minutes|Notes: Export to PDFStopped after 3 minutes" },
      { check: "and what there is to do about it is under the report", fn: () => document.querySelectorAll(".cond-card.open").length === 1 && buttonsIn(cardOf("job:co/w1")) === "Merge,See the changes,Not yet" },
      { check: "two lines need no folding", fn: () => postedLines().length === 2 && !document.querySelector(".posted-more") },
    ] },
    conductorpostedduring: { size: "940,700", ...withConductor({ conductor: AT_WORK(), history: { ...HISTORY, co: ONGOING({}, NEWS().slice(0, 2)) } }), steps: [
      { wait: 500, frame: { type: "start", chat: "co", text: "What's the capital of Peru?" } },
      { frame: { type: "delta", chat: "co", text: "It is " } },
      { wait: 300, frame: { type: "note", chat: "co", text: "x", update: IMPORTS("2 tests failed: entries came in twice.", 1) } },
      { wait: 150, check: "one that comes during a reply stands after it", fn: () => [...document.querySelectorAll("#transcript > .msg")].slice(-3).map((n) => n.className.split(" ")[1]).join() === "user,assistant,note" && postedLines().length === 3 },
      { frame: { type: "delta", chat: "co", text: "Lima." } },
      { wait: 400, check: "and the reply goes on above", fn: () => [...document.querySelectorAll("#transcript > .msg.assistant")].at(-1).textContent.includes("It is Lima.") },
      // The connection drops and is back: the history has what came meanwhile, though not the running reply.
      { run: () => { const h = sceneNow().history; h.co = [...h.co, { ...POSTS([IMPORTS("2 tests failed: entries came in twice.", 1), IMPORTS("Entries are told apart now.", 0)]), late: true }]; } },
      { frame: { type: "hello", name: "studio", protocol: 1, conductor: AT_WORK(), chats: [CO({ busy: true, user_text: "What's the capital of Peru?", partial: "It is Lima." }), ...CHATS] } },
      { wait: 400, check: "fetched during that reply, they still stand after it", fn: () => [...document.querySelectorAll("#transcript > .msg")].slice(-3).map((n) => n.className.split(" ")[1]).join() === "user,assistant,note" && postedLines().length === 4 },
      { run: () => { const h = sceneNow().history; h.co = [...h.co.slice(0, -1), { role: "user", text: "What's the capital of Peru?" }, { role: "assistant", text: "It is Lima.", duration_ms: 2100 }, POSTS(h.co.at(-1).updates)]; } },
      { frame: { type: "done", chat: "co", text: "It is Lima.", duration_ms: 2100 } },
      { wait: 400, check: "where the history has it too, once", fn: () => [...document.querySelectorAll("#transcript > .msg")].slice(-3).map((n) => n.className.split(" ")[1]).join() === "user,assistant,note" && postedLines().join("|").endsWith("2 tests failed: entries came in twice.|Entries are told apart now.") && postedLines().length === 4 },
    ] },
    conductorupdates: { size: "1100,800", ...withConductor({ conductor: { ...AT_WORK(), updates: "points" } }), http: CO_HTTP({ "POST conductor/updates": (_, { level }) => { const c = { ...AT_WORK(), updates: level }; sceneNow().http["GET conductor"] = c; setTimeout(() => window.__frame(c), 50); return { level }; } }), steps: [
      { wait: 400, click: "[data-action=settings]" }, { wait: 100, click: ".set-nav-item[data-page=conductor]" },
      { wait: 150, check: "how much to hear of a job is a setting, as it is now", fn: () => pickedName(".set-updates") === "Turning points" },
      { run: () => pickNamed("Everything", ".set-updates") },
      { wait: 400, check: "it is the computer's to keep", fn: () => postsTo("conductor/updates")[0]?.body.level === "all" && pickedName(".set-updates") === "Everything" && document.querySelector(".set-updates").textContent.includes("Every step of a job") },
      { frame: { ...AT_WORK(), updates: "end" } },
      { wait: 200, check: "set on the phone meanwhile, it follows", fn: () => pickedName(".set-updates") === "Only the end" },
      { frame: AT_WORK() },
      { wait: 200, check: "a Vision from before it has no such setting", fn: () => !document.querySelector(".set-updates") },
      { frame: { ...AT_WORK(), updates: "points" } },
      { wait: 200 },
    ] },
    conductormerged: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon(FIXED({ state: "finished", merged: true, to_merge: false }), 100), "POST conductor/questions/q1/answer": soon({ id: "q1", state: "answered" }, 100) }), steps: [
      { wait: 500, run: () => { cardOf("job:co/w1").querySelector(".go").focus(); cardOf("job:co/w1").querySelector(".go").click(); } },
      { wait: 400, check: "merged: the card is a line at once", fn: () => !cardOf("job:co/w1").classList.contains("open") && cardOf("job:co/w1").textContent.endsWith("Merged") },
      { check: "the row counts one less, before the server has said so", fn: () => document.querySelector(".cond-row-needs").textContent === "1 needs you" && !panelRow("Login bug") },
      { check: "whoever pressed it by keyboard is still on that card", fn: () => !!document.activeElement.closest('.cond-card[data-id="job:co/w1"]') },
      { run: () => pressIn(cardOf("question:q1"), "Something else") },
      { wait: 100, check: "an answer in words opens a box, ready to type in", fn: () => document.activeElement === cardOf("question:q1").querySelector("textarea") },
      { type: ['.cond-card[data-id="question:q1"] textarea', "Follow the phone, but let me turn it off"] },
      { run: () => window.__frame(STAND({ needs: [DARK()], done: [JOB("w1", "Website", "Login bug", "merged", "Merged", { at: now }), ...ENDED()] })) },
      { wait: 100, check: "a frame meanwhile leaves the words and the caret", fn: () => document.activeElement.value === "Follow the phone, but let me turn it off" },
      { key: ['.cond-card[data-id="question:q1"] textarea', "Enter"] },
      { wait: 300, check: "answered: a line with the answer on it", fn: () => cardOf("question:q1").textContent.endsWith("Answered: Follow the phone, but let me turn it off") },
      { check: "nothing needs you", fn: () => !document.querySelector(".cond-row-needs") && panelSections().startsWith("Working 2") },
    ] },
    conductorlater: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST conductor/later": (q, body) => soon({ id: body.id, later: body.on }, 60)() }), steps: [
      { wait: 500, run: () => { pressIn(cardOf("job:co/w1"), "Not yet"); pressIn(cardOf("question:q1"), "Not yet"); } },
      { wait: 300, check: "put off, a card folds to a line", fn: () => cardOf("job:co/w1").querySelector(".cond-how").textContent === "Not yet" && postsTo("conductor/later").map((r) => `${r.body.id} ${r.body.on}`).join() === "job:co/w1 true,question:q1 true" },
      { check: "…that can still be merged or answered", fn: () => buttonsIn(cardOf("job:co/w1")).endsWith("Merge") && buttonsIn(cardOf("question:q1")).endsWith("Answer") },
      { check: "nothing counts as needing you, and both stay in the panel", fn: () => !document.querySelector(".cond-row-needs") && panelSections().startsWith("Needs you 2") && document.querySelectorAll(".act-row.off").length === 2 },
      { frame: STAND({ needs: [LOGIN({ later: true }), DARK({ later: true })] }) },
      { wait: 100, check: "the server says the same", fn: () => !document.querySelector(".cond-row-needs") && document.querySelectorAll(".act-row.off").length === 2 },
      { frame: STAND({ needs: [LOGIN(), DARK({ later: true })] }) },
      { wait: 150, check: "taken up again on the phone, it is open here too, and counted", fn: () => cardOf("job:co/w1").classList.contains("open") && document.querySelector(".cond-row-needs")?.textContent === "1 needs you" && document.querySelectorAll(".act-row.off").length === 1 },
      { run: () => pressIn(cardOf("question:q1"), "Answer") },
      { wait: 100, check: "taken up again here, the question is open once more", fn: () => cardOf("question:q1").classList.contains("open") && !buttonsIn(cardOf("question:q1")).includes("Not yet") },
    ] },
    // "Not yet" is said of one go of a job: when it has worked on and comes back, it needs the user again.
    conductorlaterback: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST conductor/later": (q, body) => soon({ id: body.id, later: body.on }, 60)() }), steps: [
      { wait: 500, run: () => pressIn(cardOf("job:co/w1"), "Not yet") },
      { wait: 200, frame: STAND({ needs: [DARK()], working: [LOGIN({ state: "working", line: "Making the changes", files: null }), IMPORT(), CHORES()] }) },
      { wait: 200, check: "told to go on, it is at work", fn: () => cardOf("job:co/w1").querySelector(".cond-how").textContent === "Making the changes" },
      { frame: STAND({ needs: [LOGIN(), DARK()] }) },
      { wait: 200, check: "back with the same time on it, it needs you again", fn: () => cardOf("job:co/w1").classList.contains("open") && document.querySelector(".cond-row-needs").textContent === "2 need you" && !document.querySelector(".act-row.off") },
    ] },
    conductorfailed: { size: "1440,900", ...withConductor({
      conductor: STAND({ needs: [JOB("w5", "Photos", "Sort by the date taken", "failed", "Couldn't finish: the test photos are missing", { at: now - 300, text: "It couldn't finish: the test photos it needs aren't in the project. If you tell it where they are it can go on." }),
        DARK({ options: [{ label: "Follow the phone", detail: "Nothing to set. It is dark when the phone is." }, { label: "Its own switch", detail: "A switch in the app's settings, off to begin with." }] })] }),
      history: { ...HISTORY, co: [...TALK.slice(0, 5), { ...TALK[5], text: "Sorting the photos got stuck, and the dark mode needs one answer.", cards: [
        JOB("w5", "Photos", "Sort by the date taken", "failed", "Couldn't finish", { text: "It couldn't finish: the test photos it needs aren't in the project. If you tell it where they are it can go on." }),
        DARK({ options: [{ label: "Follow the phone", detail: "Nothing to set. It is dark when the phone is." }, { label: "Its own switch", detail: "A switch in the app's settings, off to begin with." }] })] }] } }),
      http: CO_HTTP({ "GET chats/co/agents/w5": () => WORKER("w5", { title: "Sort by the date taken", state: "failed", activity: "", began_at: 0, worked_s: 540, task: "Sort the photos by when they were taken, not by when they were added.",
        error: "The test photos aren't in the project: tests/photos is empty.", steps: ["reading the photo list", "running the tests"], branch: "vision/agents/photos-w5" }) }), steps: [
      { wait: 500, check: "one that got stuck says so and what can be done", fn: () => buttonsIn(cardOf("job:co/w5")) === "Try again,See what happened,Put it away" && cardOf("job:co/w5").classList.contains("tone-ask") },
      { check: "options that explain themselves have a line each", fn: () => cardOf("question:q1").querySelectorAll(".cond-btn.option .cond-detail").length === 2 },
      { run: () => pressIn(cardOf("job:co/w5"), "See what happened") },
      { wait: 300, check: "its page says why it stopped", fn: () => panel(".act-bad").textContent.startsWith("The test photos aren't in the project") && panel(".act-status b").textContent === "Couldn't finish" },
      { check: "…and can be told what it was missing", fn: () => panel(".act-tell textarea").placeholder === "Give this worker more to do" },
    ] },
    // ------------------------------------------------ the panel
    conductorquiet: { size: "1440,900", ...withConductor({ conductor: QUIET(), chats: [CO({ crew: [] }), ...CHATS], history: { ...HISTORY, co: TALK.slice(2, 4) } }), steps: [
      { wait: 500, check: "nothing going on: the row is calm", fn: () => document.querySelector(".cond-row-sub").textContent === "All quiet" && !document.querySelector(".cond-row-needs") },
      { frame: STAND({ needs: [DARK()], working: [], background: [], done: [] }) },
      { wait: 100, check: "something that waits for the user isn't quiet", fn: () => document.querySelector(".cond-row-sub").textContent === "Nothing running" && document.querySelector(".cond-row-needs").textContent === "1 needs you" },
      { frame: QUIET() },
      { wait: 100, check: "and the panel says what will show there", fn: () => panel(".act-empty b").textContent === "Nothing going on" && panel(".act-sum").textContent === "" },
      { run: () => pressIn(panel(".act-empty"), "Add a reminder") },
      { wait: 200, check: "reminders by hand are a click away, and so is the way back", fn: () => document.querySelector("#chat-title").textContent === "Coming up" && visible("#head-back") && !panelShown() },
      { click: "#head-back" },
      { wait: 200, check: "back on Conductor, with its panel", fn: () => document.querySelector("#chat-title").textContent === "Conductor" && panelShown() },
    ] },
    conductorfolded: { size: "940,700", ...withConductor(), steps: [
      { wait: 500, check: "too narrow for both, the panel folds away", fn: () => !panelShown() && visible("#activity-btn") },
      { check: "its button still says what needs you", fn: () => document.querySelector("#activity-btn").textContent === "2 need you" && document.querySelector("#activity-btn").classList.contains("ask") },
      { check: "the folded panel can't be tabbed into", fn: () => document.querySelector("#activity").inert },
      { click: "#activity-btn" },
      { wait: 500, check: "it opens over the chat, with the focus in it", fn: () => panelShown() && document.activeElement === panel("h2") && document.documentElement.classList.contains("activity-over") },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })) },
      { wait: 500, check: "Escape puts it away and goes on in the message box", fn: () => !panelShown() && document.activeElement.id === "input" },
      { check: "without stopping anything", fn: () => !sentOf("cancel").length },
      { click: "#activity-btn" },
      { wait: 500, run: () => document.querySelector("#transcript").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })) },
      { wait: 500, check: "so does a click beside it", fn: () => !panelShown() },
    ] },
    conductorover: { size: "940,700", ...withConductor(), steps: [
      { wait: 500, run: () => { panel().style.transition = "none"; } },  // no frames here to slide it in with
      { click: "#activity-btn" },
      { wait: 100, check: "over the chat it is whole", fn: () => { const r = panel().getBoundingClientRect(); return r.right <= innerWidth && r.width > 320 && panelSections().startsWith("Needs you 2, Working 2"); } },
    ] },
    conductorhidden: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, click: "#activity .act-hide" },
      { wait: 500, check: "put away, the chat has the room", fn: () => !panelShown() && !document.documentElement.classList.contains("activity-beside") },
      { check: "and it stays so", fn: () => localStorage.getItem("activity-panel") === "closed" },
      { run: () => window.__emit("menu", "agents") },
      { wait: 500, check: "the shortcut brings it back", fn: () => panelShown() },
      { run: () => window.__emit("menu", "agents") },
      { wait: 500, check: "and puts it away", fn: () => !panelShown() },
      { run: () => window.__emit("menu", "activity") },
      { wait: 500, check: "the tray's Activity brings it too", fn: () => panelShown() && localStorage.getItem("activity-panel") === "open" },
      { run: () => window.__emit("menu", "activity") },
      { wait: 300, check: "…and never puts it away", fn: () => panelShown() && localStorage.getItem("activity-panel") === "open" },
      { run: () => openRow(FIRST) },
      { wait: 200, check: "another chat has no panel and no button for it", fn: () => !panelShown() && !visible("#activity-btn") },
      { run: () => window.__emit("menu", "agents") },
      { wait: 500, check: "asked for from there, Conductor opens with it", fn: () => document.querySelector("#chat-title").textContent === "Conductor" && panelShown() },
      { run: () => openRow(FIRST) }, { wait: 100, run: () => window.__emit("menu", "conductor") },
      { wait: 200, check: "Conductor has a shortcut of its own", fn: () => document.querySelector("#chat-title").textContent === "Conductor" && document.activeElement.id === "input" },
    ] },
    conductorcrowd: { size: "1100,760", ...withConductor({ conductor: STAND({
      needs: [LOGIN({ title: "People are signed out after an hour instead of the thirty days the settings page promises them" }), ...Array.from({ length: 4 }, (_, n) => JOB(`m${n}`, ["Website", "Notes", "Photos", "A project with quite a long name"][n], ["Faster front page", "Export to PDF", "Sort by date", "Tidy the settings"][n], "merge", "Ready to merge. Everything it was asked to check passes, and nothing else in the project uses what it changed.", { at: now - 600 * n - 700 }))],
      working: [...Array.from({ length: 14 }, (_, n) => JOB(`b${n}`, ["Website", "Notes", "Photos", "Budget"][n % 4], `Job number ${n + 1} of a long day`, n > 10 ? "queued" : "working", n > 10 ? "Waits its turn" : "Reading the code", { began: now - 200 * n })), ...OTHERS()],
      done: Array.from({ length: 20 }, (_, n) => JOB(`e${n}`, "Notes", `Something finished, number ${n + 1}`, "merged", "Merged", { at: n < 8 ? earlier(0.2 + n / 10) : TODAY - 3600 * (n - 7) })) }) }), steps: [
      { wait: 500, check: "twenty jobs are all there", fn: () => panelSections() === "Needs you 5, Working 15, In the background 3, Done today 6" },
      { check: "nothing is wider than the panel", fn: () => [...document.querySelectorAll("#activity .act-row, #activity .act-slim")].every((r) => r.getBoundingClientRect().right <= panel().getBoundingClientRect().right - 8) && panel(".act-body").scrollWidth <= panel(".act-body").clientWidth },
      { check: "a long name gives way to its Merge", fn: () => { const r = panelRow("People are"); return r.querySelector(".act-name").getBoundingClientRect().right <= r.querySelector(".cond-btn").getBoundingClientRect().left; } },
      { run: () => panel(".act-more").click() },
      { wait: 100, check: "and the rest of what's done on asking", fn: () => panelSections().endsWith("Done today 8, Done yesterday 12") && panel(".act-more").textContent === "Show fewer" },
      { run: () => { panel(".act-more").click(); openPanelRow(TRIP); } },
      { wait: 200, check: "another chat's row opens that chat", fn: () => document.querySelector("#chat-title").textContent === TRIP && !panelShown() },
      { click: "#conductor-row" }, { wait: 200 },
    ] },
    // ------------------------------------------------ a job's page
    conductorjob: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w3/tell": () => WORKER("w3") }), steps: [
      { wait: 500, run: () => { document.querySelector("#activity .act-body").scrollTop = 0; panelRow("Import bank statements").querySelector(".act-open").focus(); openPanelRow("Import bank statements"); } },
      { wait: 300, check: "a job opens in the panel: where, what, and how long it has been at it", fn: () => panel(".act-place").textContent === "Budget" && panel("h2").textContent === "Import bank statements" && panel(".act-status").textContent === "Working6 min · Opus 5.5" },
      { check: "the focus is on its name", fn: () => document.activeElement === panel("h2") },
      { check: "what Conductor asked for, in full", fn: () => panel(".act-brief").textContent.includes("Leave the entries that are already there alone.") },
      { check: "what it is doing: the last three things it said", fn: () => panel(".act-steps .act-sub").textContent === "What it's doing" && thingsSaid().map((t) => t.split(" ").slice(0, 3).join(" ")).join("|") === "Entries are written|The sample file|The totals match" },
      { check: "each with a line on what it did then", fn: () => [...document.querySelectorAll("#activity .act-did")].map((d) => d.textContent).join("|") === "Edited 2 files, ran a command|Edited a file, ran a command|Read a file, edited a file, ran 2 commands" },
      { check: "and the last calls of the newest by name, the one under way turning", fn: () => callsNamed() === "Edited src/import.ts|Check the types|npm test (now)" && !!panel(".act-call.now .cond-ring") && !panel(".act-step") },
      { check: "all of it is a click away", fn: () => panel(".act-whole").textContent === "See the whole session" },
      { check: "nothing in it is wider than the panel", fn: () => panel(".act-body").scrollWidth <= panel(".act-body").clientWidth },
      { check: "it can be looked at, stopped and told something", fn: () => buttonsIn(panel(".act-acts")) === "See the changes,Stop" && panel(".act-tell textarea").placeholder === "Tell this worker something" },
      { type: [".act-tell textarea", "Skip the rows with no amount"] },
      { run: () => nextCall(CALL("t13", "Write", "docs/import.md", { done: false })) },
      { frame: { type: "crew", chat: "co", agent: WORKER("w3", { activity: "running the tests", steps: [...WORKER("w3").steps, "writing it up", "running the tests"], updated: now + 3 }) } },
      { wait: 2100, check: "a call more shows as it happens", fn: () => callsNamed() === "Check the types|npm test|Writing docs/import.md (now)" },
      { check: "only what is new was asked for", fn: () => asked("w3").length === 2 && asked("w3")[0].query.brief === "1" && asked("w3")[1].query.since === "6" },
      { check: "words being typed stay through that", fn: () => panel(".act-tell textarea").value === "Skip the rows with no amount" },
      { key: [".act-tell textarea", "Enter"] },
      { wait: 150, check: "told: it says so, and when it is taken in", fn: () => postsTo("chats/co/agents/w3/tell")[0].body.text === "Skip the rows with no amount" && panel(".act-said").textContent === "Skip the rows with no amountTold. It takes this in at its next step" && panel(".act-tell textarea").value === "" },
    ] },
    // ------------------------------------------------ what it is doing, and its whole session
    conductorjobold: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "GET chats/co/agents/w3/session": () => { throw refused(405, "Method Not Allowed"); } }), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 300, check: "a Vision that can't tell shows the steps in plain words, the last one under way", fn: () => [...document.querySelectorAll(".act-step")].map((s) => s.textContent).join("|") === "Reading the import code2 times|Writing the CSV importer|Trying a sample file|Running the tests|Fixing dates with no year|Running the tests again" && !!panel(".act-step.now .cond-ring") },
      { check: "and offers no session", fn: () => !panel(".act-whole") },
      { frame: { type: "crew", chat: "co", agent: WORKER("w3", { activity: "writing it up", steps: [...WORKER("w3").steps, "writing it up"], updated: now + 2 }) } },
      { wait: 2200, check: "a step more shows as it happens", fn: () => panel(".act-step.now").textContent === "Writing it up" },
      { check: "it isn't asked time and again", fn: () => asked("w3").length === 1 },
    ] },
    conductorsession: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w3/tell": () => WORKER("w3") }), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 200, type: ["#activity .act-tell textarea", "Skip the rows"] },
      { run: () => { panel(".act-whole").focus(); openWhole(); } },
      { wait: 300, check: "the whole session opens over the chat", fn: () => inSession("h2").textContent === "Budget: Import bank statements" && inSession(".thread-titles .dim").textContent === "Working · Opus 5.5" && !visible("#transcript") && panelShown() },
      { check: "as a conversation: what was asked, what it said and did, what it was told, and that it works", fn: () => sessionSays() === "session-asked,assistant,assistant,assistant,user,assistant,status" && inSession(".session-tail .status").textContent === "Working…" },
      { check: "what was asked is folded away", fn: () => inSession(".session-asked summary").textContent === "What Conductor asked for" && !inSession(".session-asked").open },
      { check: "its steps read as they do in a chat", fn: () => [...document.querySelectorAll(".session-page .steps-text")].map((t) => t.textContent).join("|") === "Read 2 files, searched once|Edited 2 files, ran a command|Edited a file, ran a command|Running npm test" },
      { check: "nothing that would answer for a chat's reply", fn: () => [...document.querySelectorAll(".session-page .act")].every((b) => b.title === "Copy") },
      { check: "one box to tell it something, with what was typed beside it", fn: () => !visible("#activity .act-tell") && inSession("textarea").value === "Skip the rows" && inSession("textarea").placeholder === "Tell this worker something" },
      { check: "the keyboard is in the page", fn: () => inSession().contains(document.activeElement) },
      { run: () => document.querySelectorAll(".session-page .steps-head")[1].click() },
      { run: () => { for (const c of document.querySelectorAll(".session-page .steps.open .card-head")) if (!c.textContent.startsWith("Wrote")) c.click(); } },
      { wait: 100, check: "a step opens to what changed, and to what came back", fn: () => inSession(".diff-row.add .diff-text").textContent.includes("return false") && inSession(".card-out.failed").textContent.includes("no year") && inSession(".card-cmd").textContent === "$ npm run import -- samples/march.csv" },
      { run: () => { inSession(".thread-body").scrollTop = 0; window.__kept = inSession(".diff"); nextCall(); nextRow("assistant", "All 48 pass. I'll write down how it is used.", [CALL("t13", "Write", "docs/import.md", { done: false })]); } },
      { wait: 2100, check: "what is new comes in by itself", fn: () => sessionSays().endsWith("user,assistant,assistant,status") && [...document.querySelectorAll(".session-page .card-verb")].at(-1).textContent === "Writing" },
      { check: "what was opened stays open, and nothing moved", fn: () => inSession(".diff") === window.__kept && inSession(".thread-body").scrollTop === 0 },
    ] },
    conductorsessiontell: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w3/tell": () => WORKER("w3") }), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 200, run: openWhole },
      { wait: 300, type: [".session-page textarea", "Skip the rows with no amount"] }, { key: [".session-page textarea", "Enter"] },
      { wait: 150, check: "told something, it shows until it is taken in", fn: () => postsTo("chats/co/agents/w3/tell")[0].body.text === "Skip the rows with no amount" && inSession(".session-tail .queued").textContent === "Skip the rows with no amountTold. It takes this in at its next step" },
      { run: () => { nextCall(); nextRow("user", "Skip the rows with no amount"); nextRow("assistant", "I'll skip those and say how many.", [CALL("t14", "Edit", "src/import.ts", { done: false })]); } },
      { wait: 2100, check: "then it stands where it was heard", fn: () => !inSession(".session-tail .queued") && sessionSays().endsWith("user,assistant,status") },
      { check: "and the job's page says it has it", fn: () => panel(".act-said").textContent === "Skip the rows with no amountIt has this" },
    ] },
    conductorsessionclose: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 200, run: () => { panel(".act-whole").focus(); openWhole(); } },
      { wait: 200, type: [".session-page textarea", "And then"] },
      { key: [".session-page textarea", "Escape"] },
      { wait: 100, check: "Escape goes back to the chat, and to what opened it", fn: () => !inSession() && visible("#transcript") && document.activeElement === panel(".act-whole") && panel("h2").textContent === "Import bank statements" },
      { check: "what was being typed is there", fn: () => visible("#activity .act-tell") && panel(".act-tell textarea").value === "And then" },
      { run: () => { window.__asked = asked("w3").length; window.__node = panel(".act-call.now"); } },
      { wait: 2200, check: "the job's own page looks on from there, and with nothing new its ring turns on", fn: () => window.__node === panel(".act-call.now") && asked("w3").length === window.__asked + 1 && asked("w3").at(-1).query.brief === "1" },
      { run: () => { panel(".act-back").click(); window.__asked = asked("w3").length; } },
      { wait: 2300, check: "with nobody looking nothing is asked", fn: () => asked("w3").length === window.__asked },
    ] },
    conductorsessionlong: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => { importing.rows = LONG(70); importing.rows.at(-1).tools.at(-1).done = false; openPanelRow("Import bank statements"); } },
      { wait: 200, run: () => openWhole() },
      { wait: 300, check: "a long one opens at its end, with the newest of it", fn: () => { const b = inSession(".thread-body"); return b.scrollHeight - b.scrollTop - b.clientHeight < 2 && document.querySelectorAll(".session-page .session-rows > *").length === 30; } },
      { run: () => { nextCall(); nextRow("assistant", "One more thing. ".repeat(12), [CALL("m1", "Bash", "npm test", { done: false })]); } },
      { wait: 2100, check: "and goes along with what is new", fn: () => { const b = inSession(".thread-body"); return inSession(".session-rows").lastElementChild.textContent.startsWith("One more thing") && b.scrollHeight - b.scrollTop - b.clientHeight < 2; } },
      { run: () => { const b = inSession(".thread-body"); window.__row = inSession(".session-rows").children[2]; b.scrollTop = window.__row.offsetTop - b.offsetTop; b.dispatchEvent(new Event("scroll")); window.__at = window.__row.getBoundingClientRect().top; } },
      { wait: 200, check: "scrolled up, what came before is put in without moving the page", fn: () => document.querySelectorAll(".session-page .session-rows > *").length === 61 && Math.abs(window.__row.getBoundingClientRect().top - window.__at) < 1 },
      { check: "asked for by where it ends", fn: () => asked("w3").at(-1).query.before === "41" },
      { run: () => { nextCall(); nextRow("assistant", "And another.", []); window.__at = window.__row.getBoundingClientRect().top; } },
      { wait: 2100, check: "what comes in below leaves it where it is too", fn: () => inSession(".session-rows").lastElementChild.textContent.startsWith("And another") && Math.abs(window.__row.getBoundingClientRect().top - window.__at) < 1 },
      { run: () => { const b = inSession(".thread-body"); b.scrollTop = 0; b.dispatchEvent(new Event("scroll")); } },
      { wait: 200, check: "up to where it began, and no further", fn: () => !!inSession(".session-asked") && !visible(".session-page .session-before") && document.querySelectorAll(".session-page .session-rows > *").length === 73 },
    ] },
    conductorsessiondone: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/tell": () => WORKER("w9", { title: "Login bug", steps: [], activity: "", task: "Carry on with the sign-in fix." }), "GET chats/co/agents/w9/session": SESSION(() => ({ rows: [], working: true, id: "" })), "GET chats/co/agents/w9": WORKER("w9", { title: "Login bug", steps: [], activity: "", task: "Carry on with the sign-in fix." }) }), steps: [
      { wait: 500, run: () => openPanelRow("Login bug") },
      { wait: 300, run: () => openWhole() },
      { wait: 300, check: "one that is done has all of it, its report at the end", fn: () => sessionSays() === "session-asked,assistant,assistant,assistant" && inSession(".session-rows").lastElementChild.textContent.startsWith("The session cookie was given") && inSession(".thread-titles .dim").textContent === "Ready to merge · Opus 5.5" },
      { run: () => { window.__asked = asked("w1").length; } },
      { wait: 2200, check: "and isn't asked about again", fn: () => asked("w1").length === window.__asked },
      { type: [".session-page textarea", "The reset link too, please"] }, { key: [".session-page textarea", "Enter"] },
      { wait: 300, check: "more to do goes to a new worker, whose session opens in its place", fn: () => asked("w9").length > 0 && inSession(".session-tail").textContent.startsWith("The reset link too, please") && inSession(".thread-titles .dim").textContent.startsWith("Working") && !inSession(".session-asked") },
    ] },
    conductorsessionover: { size: "900,760", ...withConductor(), steps: [
      { wait: 400, run: () => { panel().style.transition = "none"; } },  // (as above: no frames to slide it in with)
      { click: "#activity-btn" },
      { wait: 100, run: () => openPanelRow("Import bank statements") },
      { wait: 300, run: () => { panel(".act-whole").focus({ preventScroll: true }); openWhole(); } },
      { wait: 400, check: "where Activity lies over the chat, it makes way for the session", fn: () => !!inSession() && !panelShown() && sessionSays().endsWith("status") },
      { click: ".session-page .thread-back" },
      { wait: 400, check: "and back is the job's page again", fn: () => panelShown() && panel("h2").textContent === "Import bank statements" && document.activeElement === panel(".act-whole") && callsNamed().endsWith("(now)") },
      { run: openWhole },
      { wait: 400 },
    ] },
    conductorsessionstart: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => { importing = { rows: [], working: true, id: "" }; openPanelRow("Import bank statements"); } },
      { wait: 300, check: "one that has only begun says so", fn: () => panel(".act-steps").textContent === "What it's doingNothing yet. It is just starting." && !panel(".act-whole") },
      { run: () => { importing = { rows: IMPORT_ROWS().slice(0, 2), working: true }; importing.rows[1].tools[2].done = false; } },
      { wait: 2100, check: "until there is something", fn: () => callsNamed() === "Read src/entries.ts|Read src/form.ts|Searching addEntry (now)" && !!panel(".act-whole") },
      { run: openWhole },
      { wait: 200, run: () => { importing = { rows: [SAYS(0, "user", "Another go at it"), SAYS(1, "assistant", "From the top, then.")], working: true, id: "s2" }; } },
      { wait: 2100, check: "a session begun afresh takes the place of the last one", fn: () => sessionSays() === "session-asked,assistant,status" && inSession(".session-rows").textContent.includes("From the top, then.") && asked("w3").at(-1).query.since === undefined },
    ] },
    conductorsessionunder: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => { importing = { rows: IMPORT_ROWS().slice(0, 5), working: true, under: CALL("u1", "Bash", "Try the sample file", { done: false }) }; openPanelRow("Import bank statements"); } },
      { wait: 200, run: openWhole },
      { wait: 300, check: "a call its file doesn't have yet shows under way, in a row to itself after what it was told", fn: () => sessionSays() === "session-asked,assistant,assistant,assistant,user,assistant,status" && inSession(".session-rows").lastElementChild.textContent === "RunningTry the sample file" },
      { run: () => { window.__node = inSession(".session-rows").lastElementChild; } },
      { wait: 2100, check: "sent again as it was, it isn't drawn again", fn: () => asked("w3").at(-1).query.since === "5" && inSession(".session-rows").lastElementChild === window.__node },
      { run: () => { importing = { rows: [...importing.rows, SAYS(5, "assistant", "It works.")], working: false }; window.__frame(STAND({ needs: [IMPORT({ state: "merge", line: "Ready to merge" })], working: [] })); } },
      { wait: 200, check: "over, what was said stands in its place and nothing turns", fn: () => inSession(".session-rows").lastElementChild.textContent.trim() === "It works." && !document.querySelector(".session-page .state.running, .session-page .status, #activity .cond-ring") },
    ] },
    conductorsessionlost: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "GET chats/co/agents/w1": () => FIXED({ steps: [] }), "GET chats/co/agents/w1/session": SESSION(() => ({ rows: [], working: false, id: "" })) }), chats: [CO({ crew: [FIXED({ steps: [] }), WORKER("w3")] }), ...CHATS], steps: [
      { wait: 500, run: () => openPanelRow("Login bug") },
      { wait: 300, check: "one whose session is gone says that", fn: () => panel(".act-steps").textContent === "Its session isn't kept any more." && !panel(".act-whole") && panel(".act-report").textContent.startsWith("The session cookie") },
    ] },
    conductorsessionolder: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "GET chats/co/agents/w3/session": SESSION(() => ({ rows: IMPORT_ROWS().map((r) => ({ ...r, tools: [] })), working: true, older: "tank" })) }), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 300, check: "a computer with an older Vision tells its words, and how to see the steps", fn: () => thingsSaid().length === 3 && !panel(".act-did, .act-call") && panel(".act-older").textContent === "Update Vision on tank to see each step." },
      { run: openWhole },
      { wait: 300, check: "on its page too", fn: () => inSession(".act-older").textContent === "Update Vision on tank to see each step." && sessionSays() === "session-asked,assistant,assistant,assistant,user,assistant,act-dim,status" },
    ] },
    conductorsessioncut: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 200, run: openWhole },
      { wait: 300, run: () => { window.__emit("connection", { state: "connecting", detail: "" }); window.__asked = asked("w3").length; nextCall(CALL("t13", "Write", "docs/import.md", { done: false })); } },
      { wait: 2200, check: "with the connection gone it isn't asked, and says why it stands still", fn: () => asked("w3").length === window.__asked && inSession(".status").textContent === "Not connected. What is new shows here once it is back." && sessionSays().startsWith("session-asked,assistant") },
      { run: () => window.__emit("connection", { state: "online", detail: "" }) },
      { wait: 300, check: "back, it goes on at once", fn: () => [...document.querySelectorAll(".session-page .steps-text")].at(-1).textContent === "Writing docs/import.md" && inSession(".status").textContent === "Working…" },
    ] },
    conductorjobends: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w3/stop": soon(WORKER("w3"), 80) }), steps: [
      { wait: 500, run: () => openPanelRow("Import bank statements") },
      { wait: 200, type: [".act-tell textarea", "And then"] },
      { run: () => pressIn(panel(".act-acts"), "Stop") },
      { wait: 30, check: "stopping says so", fn: () => buttonsIn(panel(".act-acts")).endsWith("Stopping…") },
      { wait: 200, run: () => {
        const done = WORKER("w3", { state: "review", activity: "", began_at: 0, worked_s: 540, updated: now + 5, to_merge: true, summary: "Statements import from a CSV, with the totals checked against the file.", changes: ["An import page under Settings"], checks: ["`npm test`: 48 passed"] });
        sceneNow().http["GET chats/co/agents/w3"] = () => done;
        nextRow("assistant", done.summary, []);
        importing.working = false;
        window.__frame({ type: "crew", chat: "co", agent: done });
        window.__frame(STAND({ needs: [JOB("w3", "Budget", "Import bank statements", "merge", "Ready to merge", { at: now, files: { n: 5, added: 142, removed: 8 }, text: "Statements import from a CSV." }), DARK()], working: [CHORES()] }));
      } },
      { wait: 300, check: "a job that ends while its page is open turns into its report there", fn: () => panel(".act-status b").textContent === "Ready to merge" && panel(".act-report").textContent.includes("48 passed") && panel(".act-report .cond-files").textContent.startsWith("5 files") },
      { check: "what it was doing is what it did, its report left out and no call turning any more", fn: () => panel(".act-steps summary").textContent === "What it did" && thingsSaid().at(-1).startsWith("The totals match") && !panel(".act-steps .cond-ring") },
      { check: "with Merge where Stop was", fn: () => buttonsIn(panel(".act-acts")) === "Merge,See the changes,Not yet" },
      { check: "and what was being typed still there", fn: () => panel(".act-tell textarea").value === "And then" },
      { check: "a screen reader hears of it", fn: () => document.querySelector("#activity-says").textContent === "Budget: Import bank statements: Ready to merge." },
    ] },
    conductorreport: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon(FIXED({ state: "finished", merged: true, to_merge: false }), 60) }), steps: [
      { wait: 500, run: () => openPanelRow("Login bug") },
      { wait: 300, check: "a finished one leads with its report", fn: () => panel(".act-report").textContent.startsWith("The session cookie was given its lifetime in minutes") && ["Changed", "Checked", "Found"].every((t) => panel(".act-report").textContent.includes(t)) },
      { check: "what it was asked comes after", fn: () => panel(".act-report").getBoundingClientRect().bottom <= panel(".act-brief").getBoundingClientRect().top },
      { check: "what it did is folded away, without the report it ends with", fn: () => panel(".act-steps details").open === false && panel(".act-steps summary").textContent === "What it did" && thingsSaid().join("|") === "The cookie is where I'd start.|It is given in minutes and read as seconds. I'll say it in days, in one place." && !callsNamed() },
      { check: "with what can be done at its foot", fn: () => buttonsIn(panel(".act-acts")) === "Merge,See the changes,Not yet" && panel(".act-tell textarea").placeholder === "Give this worker more to do" },
    ] },
    conductorreportmerged: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": MERGES() }), steps: [
      { wait: 500, run: () => openPanelRow("Login bug") },
      { wait: 300, run: () => pressIn(panel(".act-acts"), "Merge") },
      { wait: 700, check: "merged from its page, the page says so and stays", fn: () => panel(".act-status b").textContent === "Merged" && !panel(".act-acts button") && panel("h2").textContent === "Login bug" },
      { check: "its card in the chat is settled too", fn: () => cardOf("job:co/w1").textContent.endsWith("Merged") },
      { run: () => panel(".act-back").click() },
      { wait: 100, check: "back is the list", fn: () => panelSections().startsWith("Needs you 1, Working 2") },
    ] },
    conductorback: { size: "1440,900", ...withConductor(), steps: [
      { wait: 500, run: () => openPanelRow("Search finds titles too") },
      { wait: 300, check: "a worker nothing more is known of still opens", fn: () => panel("h2").textContent === "Search finds titles too" && panel(".act-report").textContent.includes("aren't kept any more") && !visible("#activity .act-tell") },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })) },
      { wait: 100, check: "Escape goes back to the row it was opened from", fn: () => document.activeElement === panelRow("Search finds titles too").querySelector(".act-open") },
      { run: () => openPanelRow("Dark mode") },
      { wait: 200, check: "a question opens with its answers", fn: () => panel(".act-question").textContent.startsWith("Should it follow") && buttonsIn(panel(".act-asks")) === "Follow the phone,Its own switch,Something else,Not yet,Never mind" },
      { run: () => window.__frame(STAND({ needs: [LOGIN()] })) },
      { wait: 200, check: "answered from the phone meanwhile, the panel is back at the list", fn: () => panelSections().startsWith("Needs you 1,") },
    ] },
    conductorrepeat: { size: "1440,900", ...withConductor(), history: { ...HISTORY, co: [...TALK, { role: "user", text: "Anything still open?" },
        { role: "assistant", text: "The login bug still waits for you.", duration_ms: 2600, cards: [LOGIN()] }] }, http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon(FIXED({ state: "finished", merged: true, to_merge: false }), 60) }), steps: [
      { wait: 500, check: "a job that came up twice is dealt with where it came up last", fn: () => { const [a, b] = document.querySelectorAll('.cond-card[data-id="job:co/w1"]'); return a.textContent === "Website: Login bugMore on this below" && buttonsIn(b) === "Merge,See the changes,Not yet"; } },
      { run: () => pressIn([...document.querySelectorAll('.cond-card[data-id="job:co/w1"]')][1], "Merge") },
      { wait: 200, check: "merged, both say so", fn: () => { const [a, b] = document.querySelectorAll('.cond-card[data-id="job:co/w1"]'); return a.textContent.endsWith("Merged") && b.textContent.endsWith("Merged"); } },
    ] },
    conductorhandover: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "GET chats/co/agents/d1": WORKER("d1", { title: "Smaller receipts", state: "finished", merged: true, gone: true, began_at: 0, worked_s: 840, summary: "Receipts are a third of their size." }),
        "POST chats/co/agents/d1/tell": () => WORKER("w9", { title: "Smaller receipts", steps: [], activity: "" }), "GET chats/co/agents/w9": WORKER("w9", { title: "Smaller receipts", steps: [], activity: "" }) }), steps: [
      { wait: 500, run: () => openPanelRow("Smaller receipts") },
      { wait: 200, check: "one that is done keeps its report, and takes more to do", fn: () => panel(".act-status b").textContent === "Merged" && panel(".act-report").textContent.startsWith("Receipts are a third") && !panel(".act-acts button") },
      { type: [".act-tell textarea", "Make the thumbnails smaller too"] }, { key: [".act-tell textarea", "Enter"] },
      { wait: 200, check: "its work goes to a new worker, and the page goes with it", fn: () => panel(".act-status b").textContent === "Working" && panel("h2").textContent === "Smaller receipts" && panel(".act-said").textContent.startsWith("Make the thumbnails smaller too") && buttonsIn(panel(".act-acts")).endsWith("Stop") },
    ] },
    // A worker's own question, a merge refused somewhere else, and a question about no job, as the server words them.
    conductorasks: { size: "1440,900", ...withConductor({ chats: [CO({ crew: [FIXED(), WORKER("w3", { state: "stopped", question: "Which column holds the amount: Debit or Total?", summary: "The importer reads the file. Two columns could be the amount.", activity: "", began_at: 0, worked_s: 540 })] }), ...CHATS],
        conductor: STAND({ needs: [IMPORT({ state: "question", line: "Asks: Which column holds the amount: Debit or Total?", text: "Which column holds the amount: Debit or Total?" }),
          LOGIN({ text: "", line: "Couldn't be merged: auth/session.py has changes in the folder that aren't committed" }),
          DARK({ id: "question:q2", agent: "", place: "Photos", title: "Which of the two albums should the front page…", text: "Which of the two albums should the front page start with, and should it change by itself?", line: "Has a question for you", options: [] })] }),
        history: { ...HISTORY, co: [...TALK.slice(0, 4), { role: "assistant", text: "Three things for you.", duration_ms: 4000, cards: [
          IMPORT({ state: "question", line: "Asks: Which column holds the amount: Debit or Total?", text: "Which column holds the amount: Debit or Total?" }), LOGIN({ text: "" }), JOB("w8", "Notes", "Export to PDF", "working", "", { settled: "Went back to work" })] }] } }),
      http: CO_HTTP({ "GET chats/co/agents/w3": WORKER("w3", { state: "stopped", question: "Which column holds the amount: Debit or Total?", summary: "The importer reads the file. Two columns could be the amount.", activity: "", began_at: 0, worked_s: 540 }), "POST chats/co/agents/w3/tell": soon(WORKER("w3"), 60), "POST chats/co/agents/w3/close": soon(WORKER("w3", { state: "stopped", gone: true }), 60) }), steps: [
      { wait: 500, check: "a question is its own line, and its first words aren't its name as well", fn: () => panelRow("A question").querySelector(".act-name").textContent === "Photos A question" && panelRow("A question").querySelector(".act-line").textContent.endsWith("change by itself?") },
      { check: "a merge refused elsewhere says why", fn: () => cardOf("job:co/w1").querySelector(".cond-no").textContent.startsWith("Couldn't be merged: auth/session.py") },
      { check: "work that went on says so", fn: () => cardOf("job:co/w8").textContent === "Notes: Export to PDFWent back to work" },
      { run: () => openPanelRow("Import bank statements") },
      { wait: 200, check: "a worker's own question is asked on its page, once", fn: () => panel(".act-question").textContent.startsWith("Which column") && buttonsIn(panel(".act-asks")).endsWith("Not yet,Put it away") && !visible("#activity .act-tell") && !panel(".act-acts button") },
      { type: ["#activity .cond-own textarea", "Total"] }, { key: ["#activity .cond-own textarea", "Enter"] },
      { wait: 250, check: "its answer goes to the worker", fn: () => postsTo("chats/co/agents/w3/tell")[0]?.body.text === "Total" && cardOf("job:co/w3").textContent.endsWith("Answered: Total") },
      { frame: STAND({ needs: [LOGIN()], working: [IMPORT({ line: "Your answer is on its way to it" }), CHORES()] }) },
      { wait: 150, check: "until it has it, its page says so, with nothing at work to stop", fn: () => panel(".act-status b").textContent === "Your answer is on its way to it" && !panel(".act-step.now") && !buttonsIn(panel(".act-acts")).includes("Stop") },
      { frame: STAND({ needs: [IMPORT({ state: "question", line: "Asks: And the dates?", text: "And the dates?", at: now }), DARK({ id: "question:q2", agent: "", place: "Photos", title: "Which of the two albums should the front page…", text: "Which of the two albums should the front page start with, and should it change by itself?", options: [] })] }) },
      { wait: 150, run: () => pressIn(panel(".act-asks"), "Put it away") },
      { wait: 200, check: "one that isn't answered is put away with its worker", fn: () => postsTo("chats/co/agents/w3/close").length === 1 && !panel(".act-page") && !window.__http.some((r) => r.path.startsWith("conductor/questions")) },
      { run: () => openPanelRow("A question") },
      { wait: 200, check: "with nothing at its foot there is no foot", fn: () => !visible("#activity .act-foot") },
    ] },
    conductorchanges: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "POST chats/co/agents/w1/merge": soon(FIXED({ state: "finished", merged: true, to_merge: false }), 60) }), steps: [
      { wait: 500, run: () => { const b = [...cardOf("job:co/w1").querySelectorAll("button")][1]; b.focus(); b.click(); } },
      { wait: 300, check: "the changes open where there is room to read them", fn: () => document.querySelector(".changes-page h2").textContent === "Website: Login bug" && document.querySelectorAll(".changes-page .change-file[open]").length === 2 && document.querySelectorAll(".changes-page .diff-row").length > 8 },
      { check: "the panel stays beside them", fn: () => panelShown() },
      { check: "Merge is there too", fn: () => buttonsIn(document.querySelector(".changes-page .thread-actions")) === "Merge" },
      { key: [".changes-page", "Escape"] },
      { wait: 100, check: "Escape goes back to the button that opened them", fn: () => !document.querySelector(".changes-page") && document.activeElement.textContent === "See the changes" },
      { run: () => pressIn(cardOf("job:co/w1"), "See the changes") }, { wait: 200 },
    ] },
    conductorwaits: { size: "1440,900", ...withConductor(), http: CO_HTTP({ "DELETE scheduled/s2": { ok: true }, "POST scheduled": (q, b) => b }), steps: [
      { wait: 500, run: () => openPanelRow("PR 12") },
      { wait: 200, check: "a watch says what it looks at, how often, and what for", fn: () => panel(".act-box").textContent.startsWith("gh pr view 12") && panel(".act-facts").textContent.includes("Looks every 2 minutes") && buttonsIn(panel(".act-acts")) === "Stop watching" },
      { run: () => panel(".act-back").click() }, { run: () => openPanelRow("Renew the domain") },
      { wait: 200, run: () => pressIn(panel(".act-acts"), "Cancel it") },
      { wait: 200, check: "a reminder can be cancelled from its page", fn: () => window.__http.some((r) => r.method === "DELETE" && r.path === "scheduled/s2") && !panel(".act-page") },
      { run: () => openPanelRow("Morning summary") },
      { wait: 200, check: "a scheduled prompt has its words, its times and what to do with it", fn: () => panel(".act-box").textContent.startsWith("Say what needs me today") && panel(".act-facts").textContent.includes("Weekdays at") && buttonsIn(panel(".act-acts")) === "Run now,Pause,Cancel it" },
    ] },
    // ------------------------------------------------ when things aren't as they should be
    conductorfirst: { size: "1100,760", ...withConductor({ conductor: QUIET(), chats: [CO({ crew: [] }), ...CHATS], history: { ...HISTORY, co: [] } }), steps: [
      { wait: 500, check: "the first open says what it is for", fn: () => document.querySelector(".cond-hello h2").textContent === "Ask for anything" && document.querySelectorAll(".cond-try").length === 3 },
      { check: "with examples from a project of the user's own", fn: () => document.querySelector(".cond-try").textContent === "Where did we leave off in Website?" },
      { check: "there is nothing to show beside it yet", fn: () => !panelShown() },
      { click: ".cond-try" },
      { wait: 100, check: "an example goes into the message box, not off", fn: () => box().value === "Where did we leave off in Website?" && document.activeElement === box() && !sentOf("message").length },
      { type: ["#input", "Add a contact page to the website"] }, { key: ["#input", "Enter"] },
      { wait: 100, frame: { type: "start", chat: "co", text: "Add a contact page to the website" } },
      { wait: 300, check: "with the first message the panel comes in", fn: () => !document.querySelector(".cond-hello") && panelShown() },
    ] },
    conductorhello: { size: "1100,760", ...withConductor({ conductor: QUIET(), chats: [CO({ crew: [] }), ...CHATS], history: { ...HISTORY, co: [] } }), steps: [{ wait: 600 }] },
    conductorsmall: { size: "640,420", ...withConductor({ conductor: QUIET(), chats: [CO({ crew: [] }), ...CHATS], history: { ...HISTORY, co: [] } }), steps: [
      { wait: 600, check: "in the smallest window the welcome starts at its top", fn: () => document.querySelector("#transcript").scrollTop === 0 && document.querySelector(".cond-hello h2").getBoundingClientRect().top > 50 },
      { check: "its name is whole, and what doesn't fit beside it is left out", fn: () => { const h = document.querySelector("#chat-title"); return h.scrollWidth <= h.clientWidth && document.querySelector("#chat-folder").getBoundingClientRect().top >= document.querySelector(".title-wrap").getBoundingClientRect().bottom - 1; } },
    ] },
    conductorless: { size: "1440,900", ...base, http: SCHED_HTTP(), steps: [
      { wait: 500, check: "a Vision without Conductor shows none of it", fn: () => !visible("#conductor-row") && !panelShown() && !visible("#activity-btn") && !visible("#conductor-mark") && window.__conductorMenu === false },
      { check: "All activity and Coming up are where they were", fn: () => [...document.querySelectorAll(".side-row")].filter((r) => !r.hidden).map((r) => r.dataset.action).join() === "new_chat,agents,scheduled,history" },
      { check: "and the newest chat is open", fn: () => document.querySelector("#chat-title").textContent === FIRST },
      { run: () => window.__emit("menu", "conductor") },
      { wait: 100, check: "its key does nothing here", fn: () => document.querySelector("#chat-title").textContent === FIRST },
      { run: () => window.__emit("menu", "agents") },
      { wait: 200, check: "All activity is the board", fn: () => document.querySelector("#chat-title").textContent === "All activity" && !document.querySelector("#agents").hidden },
      { run: () => openRow(FIRST) }, { run: () => window.__emit("menu", "activity") },
      { wait: 200, check: "from the tray as well", fn: () => document.querySelector("#chat-title").textContent === "All activity" },
      { run: () => window.__emit("menu", "scheduled") },
      { wait: 200, check: "and Coming up has no way back to a Conductor there isn't", fn: () => !visible("#head-back") },
    ] },
    conductorswitched: { ...base, size: "1440,900", chats: [CO({ crew: [] }), ...CHATS], history: { ...HISTORY, co: TALK }, http: CO_HTTP(), steps: [
      { wait: 400, run: () => window.__emit("menu", "agents") },
      { wait: 100, frame: STAND() },
      { wait: 200, check: "turned on while All activity is open, that gives way to a chat", fn: () => document.querySelector("#agents").hidden && visible("#conductor-row") && !rowNamed("Conductor") },
      { frame: { type: "conductor", chat: "" } },
      { wait: 200, check: "turned off again, everything is as it was", fn: () => !visible("#conductor-row") && visible(".side-row[data-action=agents]") && !!rowNamed("Conductor") },
    ] },
    conductoroffline: { size: "1440,900", ...withConductor(), asleep: [{ from: now - 9 * 3600, to: now - 2 * 3600 }], steps: [
      { wait: 500, check: "a computer that slept says so, briefly", fn: () => panel(".sleep-banner").textContent.startsWith("This computer was asleep from") && panel(".sleep-banner").textContent.endsWith("Work paused then, and carried on when it woke.") },
      { run: () => window.__emit("connection", { state: "connecting", detail: "" }) },
      { wait: 100, check: "without a connection the buttons rest", fn: () => [...document.querySelectorAll(".cond-card.open .cond-btn")].every((b) => b.disabled) && !panel(".act-note") },
      { run: () => window.__emit("connection", { state: "offline", detail: "" }) },
      { wait: 1700, check: "one that stays away is said, once", fn: () => panel(".act-note.off").textContent.startsWith("Vision isn't answering.") },
      { run: () => { panel(".sleep-banner .icon-btn").click(); window.__emit("connection", { state: "online", detail: "" }); } },
      { wait: 100, check: "back again, all is as before", fn: () => !panel(".act-note") && !panel(".sleep-banner") && !cardOf("job:co/w1").querySelector(".go").disabled },
    ] },
    conductorusage: { size: "1440,900", ...withConductor(), http: CO_HTTP(USAGE_HTTP), asleep: [{ from: now - 9 * 3600, to: now - 2 * 3600 }], conductor: STAND({ working: [
        IMPORT({ state: "usage", line: "Out of usage", next: TONIGHT }), CHORES({ state: "usage", line: "Out of usage", next: TONIGHT }), JOB("w6", "Photos", "Faster thumbnails", "queued", "Waits its turn")] }), steps: [
      { wait: 500, check: "a plan that is used up says when work goes on", fn: () => panel(".act-note.usage").textContent.startsWith(`Out of usage until ${clockOf(TONIGHT)}. 2 jobs wait and go on by themselves.`) },
      { check: "and so does each job that waits for it", fn: () => panelRow("Import").querySelector(".act-when").textContent === clockOf(TONIGHT) && !panelRow("thumbnails").querySelector(".act-when").textContent },
      { run: () => pressIn(panel(".act-note.usage"), "See usage") },
      { wait: 300, check: "the plan is a click away", fn: () => document.querySelector("#sheet-card h2").textContent === "Usage" && !document.querySelector("#sheet").hidden },
      { run: () => { document.querySelector("#sheet").hidden = true; } }, { wait: 50 },
    ] },
    conductorelse: { size: "1440,900", ...withConductor(), computers: [{ url: TANK_URL, name: "Tank", machine: "m-tank" }], chatsOn: { [TANK_URL]: [CO({ chat: "co2", title: "Conductor" }), ...TANK_CHATS()] },
      conductors: { [TANK_URL]: STAND({ chat: "co2", home: LIVES("tank", true), needs: [], working: [CHORES({ chat: "co2" })], background: [], done: [] }) }, history: { ...HISTORY, co: TALK, co2: [{ role: "assistant", text: "Two chores are under way on this one.", duration_ms: 900 }] }, steps: [
      { wait: 500, check: "two that aren't linked have a Conductor each, and say whose they are", fn: () => coRows().map((r) => r.querySelector(".cond-row-on").textContent).join() === "studio,Tank" && coRows()[1].querySelector(".cond-row-sub").textContent === "1 working" },
      { check: "both rows as wide as the sidebar lets them", fn: () => { const [a, b] = coRows().map((r) => r.getBoundingClientRect()); return a.width > 200 && a.width === b.width && a.left === b.left; } },
      { check: "neither is among the chats", fn: () => !rowNamed("Conductor") },
      { run: () => openPanelRow("Login bug") }, { type: ["#input", "for the first computer"] },
      { wait: 100, run: () => coRows()[1].click() },
      { wait: 400, check: "the other's opens, and says whose it is", fn: () => document.querySelector("#chat-folder").textContent === "Everything Vision is doing on Tank" && panelSections() === "Working 1, In the background 0" && document.querySelector("#transcript").textContent.includes("Two chores are under way") },
      { check: "with nothing of the first one's left open or typed", fn: () => !panel(".act-page") && box().value === "" },
      { check: "the rows stay where they were", fn: () => coRows().map((r) => r.querySelector(".cond-row-on").textContent).join() === "studio,Tank" && coRows()[1].classList.contains("active") && !coRows()[0].classList.contains("active") },
      { run: () => coRows()[0].click() },
      { wait: 400, check: "and the first one's words wait where they were typed", fn: () => box().value === "for the first computer" && coRows()[0].classList.contains("active") },
    ] },
    // One Conductor for several computers: every row, card and page says whose it is.
    conductorcomputers: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ working: [ON("studio", IMPORT()), ON("tank", CHORES()), ON("tank", ITEM("chat:t1", "chat", "", "Tidy up the photos", "working", "Replying", { chat: "t1", mine: false, chat_title: "Tidy up the photos", at: now - 45, began: now - 45 }))] }),
      history: { ...HISTORY, co: [...TALK.slice(0, 5), { role: "assistant", text: "The login bug is fixed and ready for you. The dark mode needs one answer first.", duration_ms: 21000, cards: [ON("tank", LOGIN()), ON("studio", DARK())] }, ...TALK.slice(6)] }, steps: [
      { wait: 500, check: "a row names its project and the computer that is on", fn: () => panelRow("Login bug").querySelector(".act-name").textContent === "Website · tank Login bug" && panelRow("Import").textContent.includes("Budget · studio") },
      { check: "one without a project says it after its name", fn: () => panelRow("Tidy up").querySelector(".act-name").textContent === "Tidy up the photos · tank" },
      { check: "what is done and what waits say it too", fn: () => panelRow("Smaller receipts").textContent.includes("Budget · tank: Smaller receipts") && panelRow("Renew the domain").textContent.includes("· studio") },
      { check: "and so do the cards", fn: () => cardOf("job:co/w1").querySelector(".cond-name").textContent === "Website · tank: Login bug" && !cardOf("job:co/w1").querySelector(".go").disabled },
      { check: "the chat names the computers it works on", fn: () => document.querySelector("#chat-folder").textContent === "Everything Vision is doing on studio and tank" },
      { check: "nothing is offered: they are linked", fn: () => !panel(".act-offer") },
      { run: () => openPanelRow("Login bug") },
      { wait: 200, check: "a job's page says where it is", fn: () => panel(".act-place").textContent === "Website · tank" },
      { run: () => pressIn(panel(".act-foot"), "See the changes") },
      { wait: 200, check: "and its changes", fn: () => document.querySelector(".changes-page h2").textContent === "Website · tank: Login bug" && window.__http.some((r) => r.path === "chats/co/agents/w1/diff") },
      { click: ".changes-page .thread-back" }, { wait: 50, click: ".act-back" }, { wait: 50, run: () => document.activeElement.blur() },
    ] },
    // A row for a chat of another computer: the window talks to that one first, if it knows it.
    conductorgoes: { ...base, size: "1440,900", ...withConductor(), ...TWO, computers: [{ ...TANK, met: false }], conductor: BOTH({ needs: [ON("tank", ITEM("chat:t1", "chat", "", "Tidy up the photos", "asking", "Waits for your answer", { chat: "t1", mine: false }))], working: [ON("attic", ITEM("chat:a1", "chat", "", "Back up the disks", "working", "Replying", { chat: "a1", mine: false }))] }),
      conductors: { [TANK_URL]: BOTH({ home: LIVES("studio", false), needs: [], working: [] }) }, chatsOn: { [TANK_URL]: [CO(), chat("t1", "Tidy up the photos", 60), chat("t2", "Another one", 10)] },
      history: { ...HISTORY, co: TALK, t1: [{ role: "user", text: "Tidy up the photos" }, { role: "assistant", text: "Which ones can go?", duration_ms: 900 }] }, steps: [
      { wait: 500, run: () => openPanelRow("Back up the disks") },
      { wait: 200, check: "a chat on a computer this window doesn't know says where it is and what to do", fn: () => document.querySelector("#toast").textContent === "That chat is on attic. Add attic in Settings to open it here." && !window.__switched },
      { run: () => openPanelRow("Tidy up") },
      { wait: 400, check: "one on a computer it does know opens there", fn: () => window.__switched?.[0] === TANK_URL && document.querySelector("#chat-title").textContent === "Tidy up the photos" && document.querySelector("#transcript").textContent.includes("Which ones can go?") },
      { click: "#conductor-row" },
      { wait: 200, check: "and there it is the same Conductor", fn: () => document.querySelector("#chat-title").textContent === "Conductor" && document.querySelector("#chat-folder").textContent === "Everything Vision is doing on studio and tank" },
    ] },
    // A computer that is off: what needs it rests and says why, the rest goes on.
    conductoraway: { size: "1440,900", ...withConductor(), ...TWO, greets: { [TANK_URL]: OFF }, conductor: BOTH({ computers: [ONE("studio", { home: true }), ONE("tank", AWAY("tank"))],
        needs: [ON("tank", LOGIN({ line: "tank can't be reached right now" }), { away: true }), ON("studio", DARK())],
        working: [ON("studio", IMPORT()), ON("tank", JOB("w8", "Photos", "Faster thumbnails", "queued", "Waits for tank to be back"), { away: true }), ON("tank", ITEM("chat:t1", "chat", "", "Tidy up the photos", "working", "tank can't be reached right now", { chat: "t1", mine: false }), { away: true })] }),
      http: CO_HTTP({ "GET chats/co/agents/w8": () => WORKER("w8", { title: "Faster thumbnails", state: "working", queued: true, steps: [], began_at: 0, task: "Make the thumbnails load faster." }), "POST chats/co/agents/w8/close": {} }), steps: [
      { wait: 500, check: "its work can't be merged or looked at, and the card says why", fn: () => { const c = cardOf("job:co/w1"), b = (t) => [...c.querySelectorAll("button")].find((x) => x.textContent === t);
        return b("Merge").disabled && b("See the changes").disabled && !b("Not yet").disabled && c.querySelector(".cond-away").textContent === "tank can't be reached right now" && b("Merge").title === "tank can't be reached right now"; } },
      { check: "its row says so too", fn: () => panelRow("Login bug").querySelector(".cond-btn").disabled && panelRow("Login bug").querySelector(".act-line").textContent === "tank can't be reached right now" },
      { check: "another computer's work isn't held up by it", fn: () => [...cardOf("question:q1").querySelectorAll("button")].every((b) => !b.disabled) },
      { run: () => openPanelRow("Tidy up") },
      { wait: 200, check: "a chat there says that it can't be opened now, and why", fn: () => visible("#away") && document.querySelector("#away h2").textContent === "tank is offline" && !window.__switched },
      { click: "#conductor-row" },
      { wait: 200, run: () => openPanelRow("thumbnails") },
      { wait: 200, check: "a job that waits for it says so, with nothing to stop", fn: () => panel(".cond-away").textContent === "Waits for tank to be back" && !panel(".act-foot").textContent.includes("Stop") && !visible(".act-tell") },
      { run: () => pressIn(panel(".act-foot"), "Put it away") },
      { wait: 200, check: "and can be put away", fn: () => window.__http.some((r) => r.path === "chats/co/agents/w8/close") && !panel(".act-page") },
      { run: () => { document.querySelector("#toast").hidden = true; document.activeElement.blur(); } },
    ] },
    // Connected to one computer, and Conductor lives on the other, which that one can't reach.
    conductorhome: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ home: LIVES("tank", false), computers: [ONE("tank", { home: true }), ONE("studio")] }), steps: [
      { wait: 500, check: "on another computer, it is the same Conductor", fn: () => document.querySelector("#chat-folder").textContent === "Everything Vision is doing on tank and studio" && !document.querySelector(".cond-card.open .go").disabled },
      { run: () => { window.__emit("connection", { state: "offline", detail: "" }); } },
      { wait: 1700, check: "with the connection gone, it says which computer that is to, and where Conductor goes on", fn: () => panel(".act-note.off").textContent === "Vision isn't answering. This is how things stood. Conductor is on tank and goes on there." },
      { run: () => { window.__emit("connection", { state: "online", detail: "" }); window.__frame(BOTH({ home: LIVES("tank", false, false), computers: [ONE("tank", { home: true, ...AWAY("tank") }), ONE("studio")] })); } },
      { wait: 200, check: "that one out of reach, its row says so and counts nothing", fn: () => document.querySelector("#conductor-row").textContent === "Conductortank can't be reached" },
      { check: "the chat and the panel say it", fn: () => document.querySelector("#chat-folder").textContent === "tank can't be reached right now, and Conductor is there" && panel(".act-note.off").textContent === "tank can't be reached right now, and Conductor is there. This is how things stood." },
      { check: "and every button rests", fn: () => [...document.querySelectorAll(".cond-card.open .cond-btn, .act-row > .cond-btn")].every((b) => b.disabled) },
      { type: ["#input", "Where are we on the budget?"] },
      { run: () => document.querySelector("#composer").requestSubmit() },
      { wait: 100, check: "a message isn't sent in vain: it stays in the box", fn: () => !window.__sent.some((f) => f.type === "message") && box().value === "Where are we on the budget?" && document.querySelector("#toast").textContent === "tank can't be reached right now, and Conductor is there." },
      { run: () => { document.querySelector("#toast").hidden = true; document.activeElement.blur(); } },
    ] },
    // …and with the window only just open, there is nothing of the chat to show.
    conductorreturns: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ home: LIVES("tank", false, false), computers: [ONE("tank", { home: true, ...AWAY("tank") }), ONE("studio")] }), history: { ...HISTORY }, http: CO_HTTP({
        "GET history": (q) => { const s = sceneNow(); if (q.chat !== "co") return s.history[q.chat] ?? []; if (!s.back) throw refused(503, "tank can't be reached right now, and Conductor is there."); return TALK; } }), steps: [
      { wait: 500, check: "the chat says why there is nothing in it, and nothing pops up", fn: () => document.querySelector("#transcript h2").textContent === "tank can't be reached" && document.querySelector("#toast").hidden },
      { run: () => { sceneNow().back = true; window.__frame(BOTH({ home: LIVES("tank", false) })); } },
      { wait: 300, check: "once it is back, so is the chat", fn: () => document.querySelector("#transcript").textContent.includes("On it. One worker on each") && !document.querySelector("#transcript .cond-tile.off") },
      { run: () => { sceneNow().back = false; window.__emit("menu", "new_chat"); } },
    ] },
    conductorunseen: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ home: LIVES("tank", false, false), computers: [ONE("tank", { home: true, ...AWAY("tank") }), ONE("studio")] }), history: { ...HISTORY }, http: CO_HTTP({
        "GET history": (q) => { if (q.chat !== "co") return sceneNow().history[q.chat] ?? []; throw refused(503, "tank can't be reached right now, and Conductor is there."); } }), steps: [
      { wait: 500, check: "the message box says it too", fn: () => box().placeholder === "tank can't be reached right now" },
    ] },
    // A reminder lives on one computer: what the connected one doesn't list is asked of the one it is on.
    conductorthere: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ home: LIVES("tank", false), computers: [ONE("tank", { home: true }), ONE("studio")], background: [ON("tank", LATER()[1]), ON("attic", LATER()[2])] }), http: CO_HTTP({ "GET scheduled": [] }),
      there: { [TANK_URL]: { "GET scheduled": CO_HTTP()["GET scheduled"], "POST scheduled": {} } }, steps: [
      { wait: 500, run: () => openPanelRow("Renew the domain") },
      { wait: 200, check: "one on a computer this window doesn't know says where it is", fn: () => panel(".act-facts").textContent === "This is on attic. Add attic in Settings to see more of it here." },
      { click: ".act-back" },
      { wait: 50, run: () => openPanelRow("Morning summary") },
      { wait: 200, check: "one on another computer shows its times", fn: () => panel(".act-facts").textContent.includes("Say what needs me today") && panel(".act-place").textContent === "tank" },
      { run: () => pressIn(panel(".act-foot"), "Pause") },
      { wait: 200, check: "and is paused there", fn: () => window.__asked.some((r) => r.method === "POST" && r.path === "scheduled" && r.body.enabled === false) && !window.__http.some((r) => r.method === "POST") },
    ] },
    // Two computers that each have a Conductor of their own: an offer to make it one.
    conductoroffer: { size: "1440,900", ...withConductor(), ...TWO, computers: [{ ...TANK, met: false }, { url: "http://192.168.1.20:8765", name: "", machine: "m-studio", met: false }], conductor: ALONE(), steps: [
      { wait: 500, check: "Activity offers to work on the other computer too", fn: () => panel(".act-offer b").textContent === "Let Conductor work on tank too" },
      { check: "a second address of this one isn't another computer", fn: () => !panel(".act-offer").textContent.includes("other computers") },
      { check: "with one of its own, nothing says whose it is", fn: () => !document.querySelector(".cond-on") },
    ] },
    conductorofferno: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), steps: [
      { wait: 500, click: ".act-offer .icon-btn" },
      { wait: 100, check: "put away, the offer is gone for good", fn: () => !panel(".act-offer") && localStorage.getItem("conductor-offer") === "no" },
      { frame: ALONE({ needs: [] }) },
      { wait: 100, check: "and doesn't come back", fn: () => !panel(".act-offer") },
    ] },
    // The same in a line under Conductor's row, for those who never open Activity.
    conductorline: { size: "1440,900", ...withConductor(), ...TWO, computers: [{ ...TANK, met: false }], conductor: ALONE(), steps: [
      { wait: 500, check: "the sidebar says it in a line under Conductor", fn: () => visible("#conductor-offer") && document.querySelector("#conductor-offer").textContent.trim() === "Use one Conductor for all your computers" && document.querySelector("#conductor-offer").getBoundingClientRect().top >= document.querySelector("#conductor-row").getBoundingClientRect().bottom },
      { check: "on one line, with room for its button", fn: () => document.querySelector("#conductor-offer-go").getBoundingClientRect().height < 30 && document.querySelector("#conductor-offer").scrollWidth <= document.querySelector("#conductor-offer").clientWidth },
    ] },
    conductorlineseen: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), steps: [
      { wait: 500, click: "#conductor-offer-go" },
      { wait: 400, check: "a click leads to where it is set up", fn: () => linkText().includes("Where should Conductor live?") },
      { run: () => inLink("[data-key=cancel]").click() },
      { click: ".set-close" },
      { frame: ALONE({ needs: [] }) },
      { wait: 100, check: "looked into once, the line is gone, and Activity still has it", fn: () => !visible("#conductor-offer") && localStorage.getItem("conductor-offer") === "seen" && !!panel(".act-offer") },
    ] },
    conductorlineno: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), steps: [
      { wait: 500, click: "#conductor-offer-no" },
      { wait: 100, check: "put away, it is gone from Activity too, for good", fn: () => !visible("#conductor-offer") && !panel(".act-offer") && localStorage.getItem("conductor-offer") === "no" },
      { check: "and the keyboard is on Conductor's row", fn: () => document.activeElement === document.querySelector("#conductor-row") },
      { frame: ALONE({ needs: [] }) },
      { wait: 100, check: "also after the next word from the server", fn: () => !visible("#conductor-offer") },
    ] },
    conductorlinelinked: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH(), steps: [
      { wait: 500, check: "linked, there is nothing to say", fn: () => !visible("#conductor-offer") && visible("#conductor-row") },
    ] },
    // An older Vision knows nothing of this: everything is as it was.
    conductorolder: { size: "1440,900", ...withConductor(), ...TWO, steps: [
      { wait: 500, check: "an older Vision offers nothing", fn: () => !visible("#conductor-offer") && !panel(".act-offer") && !document.querySelector(".cond-on") && document.querySelector("#chat-folder").textContent === "Everything Vision is doing for you" && window.__asked.every((a) => ["health", "scheduled"].includes(a.path)) },
      { click: "[data-action=settings]" }, { wait: 100, click: ".set-nav-item[data-page=computer]" },
      { wait: 200, check: "in Settings neither", fn: () => !visible(".link-set") && document.querySelectorAll(".set-name").length === 2 },
    ] },
    // Settings › Computers: linking them, from the offer. What it lets Conductor do is said before anything is asked.
    linkpick: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), steps: [
      { wait: 500, run: () => pressIn(panel(".act-offer"), "Set it up") },
      { wait: 400, check: "the offer leads to where it is set up", fn: () => linkText().includes("Where should Conductor live?") && linkText().includes("Pick the one that is usually on.") },
      { check: "nothing is picked for the user", fn: () => ![...document.querySelectorAll(".link-pick input")].some((i) => i.checked) && inLink("[data-key=link]").disabled },
      { run: pickHome("tank") },
      { wait: 100, check: "picking one says what that lets Conductor do", fn: () => inLink(".link-agree").textContent === "Conductor on tank can then start work, run commands and read files on studio, and ask you before it merges, pushes or deletes, as it does now. Apps connected to studio show the same Conductor." },
      { run: pickHome("studio") },
      { wait: 100, check: "and the other way round", fn: () => inLink(".link-agree").textContent.startsWith("Conductor on studio can then start work, run commands and read files on tank,") && inLink("[data-key=link]").textContent === "Link tank" },
      { check: "nothing was sent yet", fn: () => !window.__links },
    ] },
    linkdone: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), http: CO_HTTP(), link: LINKS({ machine: "m-tank", name: "tank", places: 12, decisions: 3, jobs: 0, questions: 0 }), steps: [
      ...toLinking,
      { wait: 200, check: "Settings has it with the Conductor", fn: () => linkText().includes("One Conductor for all your computers") },
      { run: () => inLink("[data-key=start]").click() },
      { wait: 200, run: pickHome("studio") },
      { wait: 50, run: () => inLink("[data-key=link]").click() },
      { wait: 100, check: "it says it is at it", fn: () => !!inLink(".cond-ring") && linkText().includes("Linking tank…") },
      { check: "asking the one Conductor lives on, with the other's address", fn: () => JSON.stringify(window.__links) === JSON.stringify([["http://127.0.0.1:8765", TANK_URL]]) },
      { wait: 500, check: "and then what joined", fn: () => inLink(".link-step").textContent === "Conductor on studio works on tank now12 projects and 3 decisions from tank joined it." },
      { check: "with the computers listed under it", fn: () => [...document.querySelectorAll(".link-one")].map((r) => r.textContent).join("|") === "studioConductor lives here · 9 projects|tank12 projectsUnlink" },
      { check: "and the chat behind it names both", fn: () => document.querySelector("#chat-folder").textContent === "Everything Vision is doing on studio and tank" },
    ] },
    linkrefused: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), http: CO_HTTP(), link: () => { const s = sceneNow(); if (!s.went) { s.went = true; return soon(null, 200, refused(409, "tank couldn't reach studio at http://192.168.1.20:8765."))(); }
        return s.twice ? soon(null, 100, { silent: "address" })() : (s.twice = true, soon(null, 100, { silent: "other", detail: "timed out" })()); }, steps: [
      ...toLinking,
      { wait: 200, run: () => inLink("[data-key=start]").click() },
      { wait: 200, run: pickHome("tank") },
      { wait: 50, run: () => inLink("[data-key=link]").click() },
      { wait: 400, check: "refused, it says why in the server's words", fn: () => inLink(".link-step").textContent === "studio isn't linkedtank couldn't reach studio at http://192.168.1.20:8765." },
      { run: () => inLink("[data-key=again]").click() },
      { wait: 300, check: "without an answer, which computer gave none", fn: () => inLink(".link-step").textContent === "studio isn't linkedstudio can't be reached right now." },
      { run: () => inLink("[data-key=again]").click() },
      { wait: 300, check: "and one nobody else can reach, what to do about it", fn: () => inLink(".link-step").textContent.includes("Vision on studio listens on its own computer only, so tank can't reach it.") },
    ] },
    // The answer got lost on the way, and the computers are linked all the same.
    linklost: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), http: CO_HTTP(), link: () => { sceneNow().greets = { "http://127.0.0.1:8765": { name: "studio", machine: "m-studio", conductor: BOTH() } }; return soon(null, 200, { silent: "home", detail: "timed out" })(); }, steps: [
      ...toLinking,
      { wait: 200, run: () => inLink("[data-key=start]").click() },
      { wait: 200, run: pickHome("studio") },
      { wait: 50, run: () => inLink("[data-key=link]").click() },
      { wait: 500, check: "an answer that got lost isn't a failure when it went through", fn: () => inLink(".link-step").textContent === "Conductor on studio works on tank now" },
    ] },
    // Three computers, one of them older and one off.
    linkolder: { size: "1440,900", ...withConductor(), ...TWO, conductor: ALONE(), computers: [TANK, { url: "https://attic.example.ts.net", name: "", machine: "m-attic", says: "attic" }, { url: "https://cellar.example.ts.net", name: "Cellar", machine: "m-cellar" }],
      greets: { "https://attic.example.ts.net": { name: "attic", machine: "m-attic", conductor: STAND() }, "https://cellar.example.ts.net": "error sending request for url" }, steps: [
      ...toLinking,
      { wait: 200, run: () => inLink("[data-key=start]").click() },
      { wait: 200, check: "an older Vision is to be updated first, and one that is off says so", fn: () => linkText().includes("atticUpdate Vision on attic first.") && linkText().includes("CellarCellar can't be reached right now.") },
      { run: pickHome("studio") },
      { wait: 100, check: "neither can be picked to work on", fn: () => [...document.querySelectorAll(".link-pick input[type=checkbox]")].map((i) => `${i.checked}${i.disabled}`).join() === "truefalse,falsetrue,falsetrue" && inLink("[data-key=link]").textContent === "Link tank" },
    ] },
    // This window knows one computer only, whatever the phone knows: adding the other comes first, and leads on.
    linkfirst: { ...base, size: "1440,900", ...withConductor(), machine: "m-studio", conductor: ALONE(), pairs: { [TANK_URL]: TANK }, steps: [
      ...toLinking,
      { wait: 200, check: "with one computer, it says to add the other first", fn: () => inLink(".set-row").textContent.includes("Add the other computer here first. Its code comes from vision pair, run there.") },
      { run: () => inLink("[data-key=add]").click() },
      { wait: 200, run: fillTank },
      { wait: 500, check: "added, it goes on to linking them", fn: () => linkText().includes("Where should Conductor live?") && document.querySelectorAll(".link-pick").length === 2 },
    ] },
    // Another computer was just added, which is when it first matters: Settings asks there and then.
    linkask: { ...base, size: "1440,900", ...withConductor(), machine: "m-studio", conductor: ALONE(), pairs: { [TANK_URL]: TANK }, conductors: { [TANK_URL]: ALONE({ home: LIVES("tank", true) }) }, steps: [
      ...toComputers,
      { wait: 200, run: addTank },
      { wait: 500, check: "a computer was added: it asks whether they should share one", fn: () => document.querySelector(".link-ask .set-label").textContent === "Use one Conductor for studio and tank?" && document.querySelector(".set-nav-item.on").dataset.page === "computer" },
      { check: "over the computers, in sight", fn: () => { const ask = document.querySelector(".link-ask").getBoundingClientRect(); return ask.top > 0 && ask.bottom < document.querySelector(".set-name").getBoundingClientRect().top; } },
      { wait: 600, check: "settled", fn: () => true },
    ] },
    linkaskyes: { ...base, size: "1440,900", ...withConductor(), machine: "m-studio", conductor: ALONE(), pairs: { [TANK_URL]: TANK }, conductors: { [TANK_URL]: ALONE({ home: LIVES("tank", true) }) }, steps: [
      ...toComputers,
      { wait: 200, run: addTank },
      { wait: 500, click: ".link-ask [data-key=start]" },
      { wait: 200, check: "yes goes on to the questions, with the Conductor", fn: () => linkText().includes("Where should Conductor live?") && document.querySelector(".set-nav-item.on").dataset.page === "conductor" },
    ] },
    linkasklater: { ...base, size: "1440,900", ...withConductor(), machine: "m-studio", conductor: ALONE(), pairs: { [TANK_URL]: TANK }, conductors: { [TANK_URL]: ALONE({ home: LIVES("tank", true) }) }, steps: [
      ...toComputers,
      { wait: 200, run: addTank },
      { wait: 500, click: ".link-ask [data-key=later]" },
      { wait: 100, check: "not now: the question is gone, and the sidebar keeps its line", fn: () => !document.querySelector(".link-ask") && !document.querySelector("#conductor-offer").hidden },
      { click: ".set-nav-item[data-page=conductor]" },
      { wait: 200, check: "and the Conductor's page has the row for it", fn: () => inLink("[data-key=start]").textContent === "Set it up…" },
    ] },
    linkasknot: { ...base, size: "1440,900", ...withConductor(), machine: "m-studio", conductor: ALONE(), pairs: { [TANK_URL]: { ...TANK, machine: "m-studio", says: "studio" } }, steps: [
      ...toComputers,
      { wait: 200, run: addTank },
      { wait: 500, check: "another address of the same computer is nothing to ask about", fn: () => document.querySelectorAll(".set-name").length === 2 && !document.querySelector(".link-ask") && !visible("#conductor-offer") },
    ] },
    linkfirstone: { ...base, size: "1440,900", ...withConductor(), machine: "m-studio", conductor: ALONE(), steps: [
      ...toComputers,
      { wait: 300, check: "and nothing is offered in Activity", fn: () => !panel(".act-offer") },
    ] },
    // Linked: the computers, one of them off, and Unlink, which asks once.
    linkedlist: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ computers: [ONE("studio", { home: true, places: 9 }), ONE("attic", { places: 1 }), ONE("tank", AWAY("tank"))] }), http: CO_HTTP({
        "DELETE conductor/computers/m-attic": () => { const s = sceneNow(); if (!s.went) { s.went = true; throw noAnswer("conductor/computers/m-attic"); } const now = BOTH({ computers: [ONE("studio", { home: true, places: 9 }), ONE("tank", AWAY("tank"))] }); s.http["GET conductor"] = now; return { computers: now.computers }; } }), steps: [
      ...toLinking,
      { wait: 200, check: "each computer says how it stands", fn: () => [...document.querySelectorAll(".link-one")].map((r) => r.textContent).join("|") === "studioConductor lives here · 9 projects|attic1 projectUnlink|tanktank can't be reached right now.Unlink" },
      { run: () => inLink('[data-key="unlink:m-attic"]').click() },
      { wait: 100, check: "Unlink asks once, and says what it does", fn: () => linkText().includes("Unlink attic?Conductor on studio can't work there any more, and attic has its own Conductor again, as it was before.") && !window.__http.some((r) => r.method === "DELETE") },
      { run: () => inLink('[data-key="unlink:m-attic"]').click() },
      { wait: 200, check: "one that got no answer says so", fn: () => linkText().includes("Couldn't reach Vision. Try again.") },
      { run: () => inLink('[data-key="unlink:m-attic"]').click() },
      { wait: 300, check: "unlinked, it is gone from the list", fn: () => document.querySelectorAll(".link-one").length === 2 && !linkText().includes("attic") },
      { run: () => inLink('[data-key="unlink:m-tank"]').click() }, { wait: 100, run: () => document.activeElement.blur() },
    ] },
    // The one it lives on is out of reach: this computer can still be taken out, and its own Conductor is back.
    linkedaway: { size: "1440,900", ...withConductor(), ...TWO, conductor: BOTH({ home: LIVES("tank", false, false), computers: [ONE("tank", { home: true, ...AWAY("tank") }), ONE("attic"), ONE("studio")] }), http: CO_HTTP({
        "DELETE conductor/computers/m-studio": () => { const s = sceneNow(); s.chats = [chat("mine", "Conductor", 30, { conductor: true }), ...CHATS]; s.history.mine = [{ role: "assistant", text: "Back to this computer.", duration_ms: 10 }]; s.conductor = ALONE({ chat: "mine", needs: [], working: [] }); s.http["GET conductor"] = s.conductor; return { computers: [] }; } }), steps: [
      ...toLinking,
      { wait: 200, check: "only this computer can be unlinked", fn: () => inLink('[data-key="unlink:m-attic"]').disabled && !inLink('[data-key="unlink:m-studio"]').disabled },
      { run: () => inLink('[data-key="unlink:m-studio"]').click() }, { wait: 50, run: () => inLink('[data-key="unlink:m-studio"]').click() },
      { wait: 500, check: "and the window goes on in its own Conductor", fn: () => document.querySelector("#transcript").textContent.includes("Back to this computer.") && document.querySelector("#chat-title").textContent === "Conductor" && !rowNamed("Conductor") },
      { check: "linking is there to do again, and Activity doesn't press it", fn: () => linkText().includes("One Conductor for all your computers") && !panel(".act-offer") },
    ] },
    linknarrow: { size: "640,720", ...withConductor(), ...TWO, conductor: ALONE(), steps: [
      ...toLinking,
      { wait: 200, run: () => inLink("[data-key=start]").click() },
      { wait: 200, run: pickHome("studio") },
      { wait: 200, run: () => inLink(".link-agree").scrollIntoView({ block: "center" }) },
      { wait: 100, check: "in a narrow window nothing runs out of its card", fn: () => { const c = document.querySelector(".settings-page .set-body"); return c.scrollWidth <= c.clientWidth; } },
    ] },
    conductortells: { size: "1440,900", ...withConductor(), steps: [
      { wait: 400, run: () => { Object.defineProperty(window.Notification, "permission", { value: "granted", configurable: true }); openRow(FIRST); look(false); } },
      { wait: 200, frame: { type: "done", chat: "co", text: "The import is done. All 48 tests pass.", error: "", busy: false, duration_ms: 900, cards: [IMPORT({ state: "merge" })] } },
      { wait: 200, check: "what it reports is a notification", fn: () => window.__notified.length === 1 && window.__notified[0].title === "Conductor" && window.__notified[0].body === "The import is done. All 48 tests pass." },
      { check: "and a dot on its row", fn: () => visible("#conductor-row .unread-dot") },
      { run: () => { look(true); window.__clickNotification(); } },
      { wait: 200, check: "a click on it opens Conductor", fn: () => document.querySelector("#chat-title").textContent === "Conductor" && !visible("#conductor-row .unread-dot") },
      { run: () => window.__emit("menu", "settings") },
      { wait: 100, click: ".set-nav-item[data-page=notifications]" },
      { wait: 200, check: "Settings has a switch for it", fn: () => !!document.querySelector(".set-row[data-kind=conductor]") },
      { run: () => { document.querySelector('.set-row[data-kind="conductor"] input, .set-row[data-kind="conductor"] button').click(); look(false); } },
      { frame: { type: "done", chat: "co", text: "Another.", error: "", busy: false, duration_ms: 900 } },
      { wait: 200, check: "switched off, it is quiet", fn: () => window.__notified.length === 1 },
      { click: ".set-nav-item[data-page=shortcuts]" },
      { wait: 200, check: "its keys are listed", fn: () => capsOf("Conductor") === "Ctrl J" && capsOf("Show or hide Activity") === "Ctrl Shift A" && !capsOf("All activity") },
    ] },
    "chat-agents-board": { ...base, steps: [
      { wait: 300, frame: { ...CHATS[0], chat: "c1", busy: false, crew: [DONE(), CREW("a2", { title: "Write the upload tests", activity: "running the tests" })] } },
      { wait: 100, click: "[data-action=agents]" },
      { wait: 200, check: "Activity lists chats' agents", fn: () => [...document.querySelectorAll(".thread-card .thread-title")].filter((x) => /upload (limit|tests)/.test(x.textContent)).length >= 2 },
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
        && document.querySelector(".set-top h1").textContent === "General" },
      { click: ".set-nav-item[data-page=chats]" },
      { wait: 150, check: "the default model shows", fn: () => document.querySelector(".set-section .chip-btn")?.textContent.includes("Opus 5.5") },
      { click: ".set-nav-item[data-page=voice]" },
      { wait: 150, check: "the voice picker lists voices", fn: () => document.querySelectorAll("#settings select option").length === 2
        && document.querySelector(".set-nav-item.on")?.dataset.page === "voice" },
      { check: "Keep voice loaded is on, and says for how long it holds the memory", fn: () => document.querySelector(".voice-warm").classList.contains("on") && rowOf("Keep voice loaded").textContent.includes("for a minute after each use") },
      { run: () => { window.__voiceBody = document.querySelector(".set-body"); document.querySelector(".voice-warm").click(); } },
      { wait: 150, check: "switching it off asks the computer to unload the voice", fn: () => window.__http.some((c) => c.path === "voice/warm" && c.body?.on === false) },
      { check: "and the page stays as it is, the switch off, nothing redrawn (no flicker)", fn: () => document.querySelector(".set-body") === window.__voiceBody
        && document.querySelector(".voice-warm").getAttribute("aria-checked") === "false" },
      { run: () => { window.__voiceBody.scrollTop = 40; document.querySelector(".voice-power").click(); } },
      { wait: 200, check: "the voice switch redraws the page in one swap, never blank", fn: () => document.querySelectorAll(".set-body").length === 1
        && document.querySelector(".set-body") !== window.__voiceBody && !document.querySelector(".voice-power").classList.contains("on") && !document.querySelector(".set-row") },
      { run: () => document.querySelector(".voice-power").click() },
      { wait: 200, check: "back on, the rows are back at once", fn: () => document.querySelectorAll("#settings select option").length === 2 },
      { run: () => document.querySelector(".set-close").click() },
      { wait: 50, click: "[data-action=settings]" },
      { wait: 150, check: "it opens again where it was left", fn: () => document.querySelector(".set-nav-item.on")?.dataset.page === "voice" },
    ] },

    // Settings for another computer: picked over the pages about one, which then ask that one by its address. The chats stay
    // where they are, and one that gives no answer can't be picked.
    settingsfor: { ...base, ...TWO, computers: [TANK, { url: CELLAR_URL, name: "cellar", machine: "m-cellar" }], voiceOn: true, http: { ...MEMORY_HTTP, ...PERMISSIONS_HTTP() },
      greets: { [TANK_URL]: { name: "tank", machine: "m-tank", voice_on: true, voice_warm: false }, [CELLAR_URL]: `error sending request for url (${CELLAR_URL}/health)` },
      there: { [TANK_URL]: { "GET defaults": { ...LOGIN_MODELS["GET models"](), workdir: "/srv", folder: "/srv", mode: "plan" }, "POST defaults": {}, "GET permissions": TANK_RULES(["Bash(docker compose:*)"]),
        "POST permissions": ({ body }) => TANK_RULES(body.allow), "GET voice": { voice: "nova", voices: ["nova"] }, "GET voice/rate": { rate: 1 }, "GET voice/model": { models: [] }, "GET voice/setup": { state: "ready" } } }, steps: [
      { wait: 400, click: "[data-action=settings]" },
      { wait: 200, check: "with more than one computer the list says whose settings its pages are", fn: () => document.querySelector(".set-whose").textContent.startsWith("studio") && document.querySelector(".set-whose").textContent.includes("This computer") },
      { click: ".set-whose" },
      { wait: 150, check: "every computer is there to pick, with how it stands", fn: () => picker().map((i) => i.textContent).join("|") === "studioThis computer|tankOnline|cellarOffline, can't be changed" },
      { check: "the one it is about is ticked, and one that is off can't be picked", fn: () => picker()[0].getAttribute("aria-checked") === "true" && picker()[1].getAttribute("aria-checked") === "false" && picker()[2].disabled },
      { run: () => picker()[1].click() },
      { wait: 250, check: "picked, its pages are about that one", fn: () => settingsPage() === "chats" && document.querySelector(".set-whose").textContent.startsWith("tank") && document.querySelector(".set-lead").textContent.includes("tank") },
      { check: "what they show is that computer's own", fn: () => ask(TANK_URL, "GET", "defaults").length === 1 && document.querySelector(".set-folder").textContent === "/srv" && pickedName() === "Plan" },
      { check: "the keyboard is still on the picker", fn: () => document.activeElement === document.querySelector(".set-whose") },
      { run: () => pickNamed("Auto") },
      { wait: 100, check: "and a change goes to it, not to the one this window talks to", fn: () => ask(TANK_URL, "POST", "defaults")[0]?.body.mode === "auto" && !window.__http.some((c) => c.method === "POST") },
      { click: ".set-nav-item[data-page=permissions]" },
      { wait: 200, check: "its rules are there", fn: () => !!permRow("allow", "Bash(docker compose:*)") && !permRow("ask", "Bash(git push:*)") },
      { click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "its voice is set there, and only heard at that computer", fn: () => document.querySelector(".voice-power").getAttribute("aria-checked") === "true" && !document.querySelector(".voice-hear") },
      { check: "no chat went anywhere", fn: () => !window.__switched },
      { click: ".set-nav-item[data-page=general]" },
      { wait: 100, check: "this app's own pages are nobody's in particular", fn: () => settingsPage() === "general" && document.querySelector(".set-whose").textContent.startsWith("tank") },
      { run: () => document.querySelector(".set-leave").click() },
      { wait: 60, click: "[data-action=settings]" },
      { wait: 200, check: "opened again, it is about the computer this window talks to", fn: () => document.querySelector(".set-whose").textContent.startsWith("studio") },
      { click: ".set-whose" },
      { wait: 100, run: () => picker()[1].click() },
      { wait: 250, click: ".set-whose" },
      { wait: 150, check: "(for the picture, the picker open)", fn: () => picker().length === 3 },
    ] },
    // It went off since it was asked: said so, and the pages stay about the one they were.
    settingsforgone: { ...base, ...TWO, greets: { [TANK_URL]: () => (window.__gone ? OFF : { name: "tank", machine: "m-tank" }) }, steps: [
      { wait: 400, run: () => { window.__gone = true; document.querySelector("[data-action=settings]").click(); } },
      { wait: 200, click: ".set-whose" },
      { wait: 100, run: () => picker()[1].click() },
      { wait: 350, check: "the computer went off: it says so", fn: () => document.querySelector("#toast, .toast")?.textContent.includes("tank can't be reached right now") },
      { check: "and nothing else changed", fn: () => document.querySelector(".set-whose").textContent.startsWith("studio") && settingsPage() === "general" },
    ] },
    // The search reads every page, and what it finds works right there.
    settingssearch: { ...base, machine: "m-studio", voiceOn: true, http: SETTINGS_HTTP(), steps: [
      { wait: 400, click: "[data-action=settings]" },
      { wait: 100, run: () => window.dispatchEvent(new KeyboardEvent("keydown", { code: "KeyF", key: "f", ctrlKey: true, bubbles: true, cancelable: true })) },
      { check: "Ctrl+F is the search of Settings while it is open", fn: () => document.activeElement === document.querySelector(".set-find input") },
      { type: [".set-find input", "sound"] },
      { wait: 400, check: "a word finds the settings with it, from several pages", fn: () => foundRows().some((r) => r.textContent.includes("Play a sound")) && document.querySelector(".set-results h1").textContent === `${foundRows().length} settings for “sound”` },
      { check: "the rest is out of sight", fn: () => !foundRows().some((r) => r.textContent.includes("Keep running when closed")) },
      { check: "the list says on which pages, and how many", fn: () => document.querySelector(".set-nav-item[data-page=notifications] .set-found")?.textContent === "1 found" && !document.querySelector(".set-nav-item.on") },
      { check: "the word is marked where it stands", fn: () => CSS.highlights.get("set-found")?.size > 0 },
      { run: () => foundRows().find((r) => r.textContent.includes("Play a sound")).querySelector(".toggle").click() },
      { wait: 100, check: "the switch found is the real one", fn: () => JSON.parse(localStorage.getItem("notifications")).sound === false && foundRows().find((r) => r.textContent.includes("Play a sound")).querySelector(".toggle").getAttribute("aria-checked") === "false" },
      { type: [".set-find input", "facts"] },
      { wait: 300, check: "a page is found by what it is about, without its contents", fn: () => document.querySelector(".set-results .set-from-page:not(.out) h2")?.textContent === "Memory" && !foundRows().length },
      { type: [".set-find input", "zebra"] },
      { wait: 300, check: "nothing found says so, to a screen reader too", fn: () => document.querySelector(".set-results h1").textContent === "Nothing for “zebra”" && document.querySelector(".set-results h1").getAttribute("role") === "status" },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })) },
      { wait: 100, check: "Escape ends the search first, and Settings stays", fn: () => !document.querySelector("#settings").hidden && document.querySelector(".set-find input").value === "" && settingsPage() === "general" && !CSS.highlights.has("set-found") },
      { type: [".set-find input", "ask first"] },
      { wait: 400, check: "the words can stand apart", fn: () => document.querySelector(".set-nav-item[data-page=permissions] .set-found") !== null },
      { type: [".set-find input", "contrast"] },
      { wait: 300, run: () => document.querySelector(".set-results .set-from-page:not(.out) .set-open").click() },
      { wait: 150, check: "Open page goes to it, the search over", fn: () => settingsPage() === "general" && !document.querySelector(".set-results") },
      { type: [".set-find input", "sound"] },
      { wait: 400, check: "everything found has a name, a size to hit and ink to read", fn: () => audit() },
    ] },
    // For a keyboard and a screen reader: where it goes, what it says, and that nothing behind is in the way.
    settingskeys: { ...base, steps: [
      { wait: 400, run: () => { const b = document.querySelector("[data-action=settings]"); b.focus(); b.click(); } },
      { wait: 150, check: "it opens with the keyboard on its list, the chats out of reach", fn: () => document.activeElement === document.querySelector(".set-nav-item.on") && document.querySelector("#app").inert && document.querySelector(".set-nav-item.on").getAttribute("aria-current") === "page" },
      { run: () => pressKey("ArrowDown") },
      { check: "the arrows go down the list", fn: () => document.activeElement.dataset.page === "notifications" },
      { run: () => pressKey("End") },
      { check: "and to its end", fn: () => document.activeElement.dataset.page === "accounts" },
      { run: () => pressKey("Home") },
      { run: () => document.querySelector(".set-theme input[value=light]").click() },
      { wait: 100, check: "a theme is picked at once", fn: () => document.documentElement.dataset.theme === "light" && localStorage.getItem("appearance") === "light" },
      { run: () => { localStorage.removeItem("appearance"); document.querySelector(".set-theme input[value=system]").click(); rowOf("Higher contrast").querySelector(".toggle").focus(); rowOf("Higher contrast").querySelector(".toggle").click(); } },
      { wait: 100, check: "a row's switch is named and described by its words", fn: () => { const t = rowOf("Higher contrast").querySelector(".toggle"), of = (a) => document.getElementById(t.getAttribute(a)).textContent; return t.getAttribute("role") === "switch" && t.getAttribute("aria-checked") === "true" && of("aria-labelledby") === "Higher contrast" && of("aria-describedby").startsWith("Stronger text"); } },
      { check: "higher contrast is 7:1 for everything here", fn: () => audit(7) },
      { run: () => rowOf("Higher contrast").querySelector(".toggle").click() },
      { run: () => rowOf("Less motion").querySelector(".toggle").click() },
      { wait: 50, check: "less motion holds the switches still", fn: () => document.documentElement.dataset.motion === "less" && parseFloat(getComputedStyle(document.querySelector(".toggle-track")).transitionDuration) < 0.01 },
      { run: () => rowOf("Less motion").querySelector(".toggle").click() },
      { run: () => pressKey("Escape") },
      { wait: 100, check: "Escape leaves, the keyboard back where it was", fn: () => document.querySelector("#settings").hidden && !document.querySelector("#app").inert && document.activeElement === document.querySelector("[data-action=settings]") },
      { click: "[data-action=settings]" },
      { wait: 100 },
    ] },
    settingsaudit: { ...base, ...withConductor({ http: SETTINGS_HTTP() }), ...TWO, voiceOn: true, steps: [
      { wait: 400, click: "[data-action=settings]" }, ...everyPage(["general", "notifications", "shortcuts", "computer", "about", "chats"]),
    ] },
    settingsaudit2: { ...base, ...withConductor({ http: SETTINGS_HTTP() }), ...TWO, voiceOn: true, steps: [
      { wait: 400, click: "[data-action=settings]" }, ...everyPage(["conductor", "voice", "memory", "permissions", "accounts"]),
    ] },
    // A narrow window: one thing at a time, the list of pages first.
    settingsnarrow: { ...base, size: "600,860", ...withConductor({ http: SETTINGS_HTTP() }), ...TWO, voiceOn: true, steps: [
      { wait: 400, run: () => { document.querySelector("#settings").style.cssText = "width: 390px; right: auto"; document.querySelector("[data-action=settings]").click(); } },
      { wait: 200, check: "the pages come first, alone", fn: () => inSight(".set-nav") && !inSight(".set-main") && audit(4.5, 44) },
      { click: ".set-nav-item[data-page=permissions]" },
      { wait: 250, check: "a page comes over them, with the way back", fn: () => !inSight(".set-nav") && inSight(".set-back") && document.activeElement === document.querySelector(".set-top h1") },
      { click: ".set-back" },
      { wait: 100, check: "back to the list, on the page's line", fn: () => inSight(".set-nav") && document.activeElement.dataset.page === "permissions" },
      { click: ".set-nav-item[data-page=general]" },
      { wait: 100, run: () => pressKey("Escape") },
      { wait: 100, check: "Escape goes the same way, and then out", fn: () => inSight(".set-nav") && !document.querySelector("#settings").hidden },
      { run: () => pressKey("Escape") },
      { wait: 100, check: "out", fn: () => document.querySelector("#settings").hidden },
      { click: "[data-action=settings]" },
      { wait: 200, check: "(for the picture, the list)", fn: () => inSight(".set-nav") },
    ] },
    settingsnarrow1: { ...base, size: "600,860", ...withConductor({ http: SETTINGS_HTTP() }), ...TWO, voiceOn: true, steps: [
      { wait: 400, run: () => { document.querySelector("#settings").style.cssText = "width: 390px; right: auto"; document.querySelector("[data-action=settings]").click(); } },
      ...everyPage(["chats", "notifications", "shortcuts", "computer", "about", "general"], 4.5, 38),
    ] },
    settingsnarrow2: { ...base, size: "600,860", ...withConductor({ http: SETTINGS_HTTP() }), ...TWO, voiceOn: true, steps: [
      { wait: 400, run: () => { document.querySelector("#settings").style.cssText = "width: 390px; right: auto"; document.querySelector("[data-action=settings]").click(); } },
      ...everyPage(["conductor", "voice", "memory", "permissions", "accounts"], 4.5, 38),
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
      { wait: 200, check: "the size in use is picked, and says so", fn: () => pickedName() === "Most natural" && document.querySelector(".set-choice:has(:checked) .set-tag")?.textContent === "In use" },
      { run: () => { window.__voiceBody = document.querySelector(".set-body"); pickNamed("Lighter"); } },
      { wait: 150, check: "picking the other asks for it and says it is downloading", fn: () => window.__http.some((c) => c.path === "voice/model" && c.body?.model === "0.6b")
        && document.querySelector(".set-note .link-btn")?.textContent === "Stop" && pickedName() === "Lighter" },
      { run: () => window.__emit("frame", { type: "voice_model", ...window.__model("1.7b", "0.6b", 1.2e9) }) },
      { wait: 100, check: "a frame says how far it is", fn: () => document.querySelector(".set-body").textContent.includes("1.2 of 2.5 GB") },
      { run: () => window.__emit("frame", { type: "voice_model", ...window.__model("0.6b", "") }) },
      { wait: 100, check: "then it is the one in use, on the same page", fn: () => pickedName() === "Lighter" && document.querySelector(".set-choice:has(:checked) .set-tag")?.textContent === "In use" && !document.querySelector(".set-note .link-btn")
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
      { run: () => pickNamed("Lighter") },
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
      { wait: 250, check: "back from the restart, the sound check leads", fn: () => setTitles().startsWith("Your voice is ready|") && !!document.querySelector(".voice-power") },
      { click: ".voice-hear" },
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
      { wait: 200, check: "a computer that can't says why, with no button", fn: () => { const voice = document.querySelector(".set-content .set-section"); return voice.textContent.includes("has neither") && !voice.querySelector("button"); } },
    ] },
    voicesetupold: { ...base, voiceOn: true, http: { "GET voice/setup": () => { throw "HTTP 404"; }, "GET voice/model": () => { throw "HTTP 404"; } }, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=voice]" },
      { wait: 200, check: "an older Vision still gets its switch and voices, and no model to pick", fn: () => !picks().length && !!document.querySelector(".voice-power") && document.querySelectorAll("#settings select option").length === 2 },
    ] },

    // Settings › Notifications: a muted kind and quiet hours hold notifications back; the sidebar still marks the chat.
    // With the window not in use every reply that ends notifies, so replies stand in for every kind.
    notifications: { ...base, steps: [
      { wait: 300, run: () => look(false) },
      { click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=notifications]" },
      { wait: 200, check: "a switch for each kind, all on", fn: () => [...document.querySelectorAll(".set-row[data-kind]")].map((r) => r.dataset.kind).join() === "replies,asks"
        && [...document.querySelectorAll(".set-row[data-kind] .toggle")].every((t) => t.classList.contains("on")) },
      { check: "the system's permission shows as allowed", fn: () => document.querySelector(".set-permission")?.textContent === "Allowed" },
      { check: "quiet hours start off, their times greyed", fn: () => document.querySelector(".quiet-from").disabled && document.querySelector(".quiet-to").value === "08:00" },
      { run: () => document.querySelector(".set-row[data-kind=replies] .toggle").click() },
      began("c6"), reply("c6"),
      { wait: 300, check: "a muted kind doesn't notify", fn: () => !window.__notified.length },
      { check: "but the sidebar still marks its chat", fn: () => unreadRows() === PLAN },
      { run: () => document.querySelector(".set-row[data-kind=replies] .toggle").click() },
      began("c6"), reply("c6"),
      { wait: 100, check: "switched back on it notifies, with the system's sound", fn: () => window.__notified.length === 1
        && window.__notified[0].title === PLAN && window.__notified[0].sound === "message-new-instant" },
      { run: () => {
        const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
        const set = (sel, d) => { const i = document.querySelector(sel); i.value = hhmm(d); i.dispatchEvent(new Event("change")); };
        document.querySelector(".quiet-on").click();
        set(".quiet-from", new Date(Date.now() - 3600e3));
        set(".quiet-to", new Date(Date.now() + 3600e3));
      } },
      began("c5"), reply("c5"),
      { wait: 300, check: "quiet hours hold one back", fn: () => window.__notified.length === 1 && !document.querySelector(".quiet-from").disabled },
      { check: "while the sidebar still marks its chat", fn: () => unreadRows() === ["Compare NAS drives", PLAN].join() },
      { run: () => { document.querySelector(".quiet-on").click(); [...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Play a sound")).querySelector(".toggle").click(); } },
      began("c6"), reply("c6"),
      { wait: 100, check: "out of quiet hours it notifies again, silently with the sound off", fn: () => window.__notified.length === 2 && !window.__notified[1].sound },
      { click: ".set-test" },
      { wait: 100, check: "Send shows a test notification", fn: () => window.__notified.at(-1)?.body === "Notifications are working." },
      { run: () => document.querySelector(".set-row[data-kind=replies] .toggle").click() },
      { check: "the choices are kept", fn: () => { const p = JSON.parse(localStorage.getItem("notifications")); return p.off.join() === "replies" && p.sound === false && p.quiet.on === false; } },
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
      { wait: 150, check: "shortcuts are grouped", fn: () => setTitles() === "Dictation|Window|Chat|Find in chat|Editing" },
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
      { wait: 150, check: "on a Mac the caps say ⌘ and ⇧, and Return", fn: () => capsOf("All activity") === "⌘ ⇧ A" && capsOf("Send") === "Return"
        && [...document.querySelectorAll(".keys-btn .keycap")].map((k) => k.textContent).join(" ") === "⌘ ⇧ Space" },
    ] },

    permissions: { ...base, http: PERMISSIONS_HTTP(), steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=permissions]" },
      { wait: 200, check: "the rules show in words, in their lists, each with what it does on its button", fn: () => {
        const row = permRow("ask", "Bash(git push:*)");
        return row?.querySelector(".set-label").textContent === "Run commands starting with git push" && row.querySelector("button").textContent === "Ask first"
          && setTitles().startsWith("Ask me first|Always allow|Never allow|") && document.querySelectorAll("[data-kind=deny] .perm-row").length === 4;
      } },
      { check: "what Vision starts with is put together, and named", fn: () => { const box = document.querySelector("[data-kind=deny] .perm-builtin"); return !box.open && box.querySelectorAll(".perm-row").length === 3
        && box.querySelector("summary .set-text").textContent === "3 rules Vision starts withsudo, rm -rf ~ and claude"; } },
      { check: "a file rule reads as one", fn: () => permRow("allow", "Write(docs/**)")?.querySelector(".set-label").textContent === "Create or overwrite files matching docs/**" },
      { check: "Claude Code's own rules are shown read only, with where they live", fn: () => document.querySelectorAll(".perm-claude .perm-row.readonly").length === 2
        && !document.querySelector(".perm-claude button") && document.querySelector(".perm-claude .set-hint code")?.textContent === "~/.claude/settings.json" },
      { check: "it says which brains only get them as instructions", fn: () => [...document.querySelectorAll(".perm-who")].some((r) => r.textContent.startsWith("Codex")) },
      { run: () => permRow("ask", "Bash(git push:*)").querySelector("button").click() },
      { wait: 150, check: "a rule's button opens all that can be done to it, standing on what it does", fn: () => [...document.querySelectorAll("#popover .menu-item")].map((b) => b.textContent).join() === "Always allow,Ask first,Never allow,Edit rule,Remove rule"
        && document.activeElement.textContent === "Ask first" && document.activeElement.getAttribute("aria-checked") === "true" },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })) },
      { check: "the arrow keys go through it", fn: () => document.activeElement.textContent === "Never allow" },
      { run: () => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) },
      { wait: 50, check: "and Escape goes back to the button, Settings still open", fn: () => document.querySelector("#popover").hidden && document.activeElement === permRow("ask", "Bash(git push:*)").querySelector("button") && !document.querySelector("#settings").hidden },
      { run: () => document.activeElement.click() },
      { wait: 200 },
    ] },

    permissionsedit: { ...base, http: PERMISSIONS_HTTP(), steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=permissions]" },
      { wait: 200, click: ".perm-open" },
      { check: "Add a rule opens its form, ready to type in", fn: () => document.activeElement === document.querySelector(".perm-input") && document.querySelector(".perm-add-btn").disabled },
      { type: [".perm-input", "npm publish"] },
      { wait: 50, check: "a typed command becomes a rule, previewed", fn: () => document.querySelector(".perm-preview > code:last-child")?.textContent === "Bash(npm publish:*)" },
      { run: () => { permKind("deny"); document.querySelector(".perm-add-btn").click(); } },
      { wait: 150, check: "Add sends the whole list with it, and the form goes", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "permissions"
        && r.body?.deny?.at(-1) === "Bash(npm publish:*)") && !!permRow("deny", "Bash(npm publish:*)") && !document.querySelector(".perm-form") },
      { run: () => fromMenu(permRow("ask", "Edit(.env)").querySelector("button"), "Never allow") },
      { wait: 150, check: "the menu moves a rule to another list, the keyboard with it", fn: () => !permRow("ask", "Edit(.env)") && document.activeElement === permRow("deny", "Edit(.env)").querySelector("button") },
      { run: () => fromMenu(permRow("allow", "Write(docs/**)").querySelector("button"), "Remove rule") },
      { wait: 150, check: "and takes one away", fn: () => !permRow("allow", "Write(docs/**)") && document.querySelector("[data-kind=allow] .perm-empty")?.textContent === "No exceptions." },
      { click: ".perm-open" },
      { type: [".perm-input", "Bash(git push:*)"] },
      { run: () => { permKind("allow"); document.querySelector(".perm-add-btn").click(); } },
      { wait: 150, check: "adding a rule that's in another list moves it", fn: () => !!permRow("allow", "Bash(git push:*)") && !permRow("ask", "Bash(git push:*)") },
      { run: () => fromMenu(permRow("deny", "Edit(.env)").querySelector("button"), "Edit rule") },
      { wait: 50, check: "a rule is edited where it stands", fn: () => document.querySelector("[data-kind=deny] .perm-form .perm-input")?.value === "Edit(.env)" && document.activeElement.classList.contains("perm-input") },
      { type: [".perm-input", "Edit(.env.*)"] },
      { click: ".perm-add-btn" },
      { wait: 150, check: "and keeps its place", fn: () => window.__http.at(-1).body.deny.join() === "Bash(sudo:*),Bash(rm -rf ~:*),Bash(claude:*),WebFetch(domain:example.com),Bash(npm publish:*),Edit(.env.*)" && !!permRow("deny", "Edit(.env.*)") },
      { click: ".perm-open" },
      { type: [".perm-input", "Edit(.env"] },
      { click: ".perm-add-btn" },
      { wait: 150, check: "a rule the computer refuses says why in the form, and nothing changes", fn: () => document.querySelector(".perm-preview.error").textContent.includes("isn't a rule")
        && document.querySelector(".perm-input").value === "Edit(.env" && !document.querySelector(".perm-row[data-rule='Edit(.env']") },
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
      { wait: 80, check: "Escape puts it back without saving, and leaves Settings open", fn: () => !memEditor() && memText()[2] === "Runs Fedora on desk, a desktop with an RTX 3070"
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
      { wait: 150, check: "an area opens on its own facts, under its name and what it covers", fn: () => setTitles() === "Homelab" && document.querySelector(".mem .set-hint").textContent === "The servers at home and what runs where" && document.activeElement === document.querySelector(".mem-back")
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
      { wait: 200, check: "and its file opened, which clears the search", fn: () => setTitles() === "Homelab" && document.querySelector(".mem-search input").value === "" },
      { type: [".mem-search input", "o"] },
    ] },

    agents: { ...base, http: AGENT_HTTP, asleep: [{ from: now - 9 * 3600, to: now - 2 * 3600 }], chats: [
      { ...CHATS[0], crew: [DONE(), CREW("a2", { title: "Write the upload tests", activity: "running the tests" })] }, ...CHATS.slice(1, 5),
      { ...CHATS[5], crew: [CREW("a3", { title: "Clean old Docker images on the NAS", activity: "listing images older than 90 days" }),
        CREW("a4", { title: "Check the backup schedule", state: "finished", began_at: 0, worked_s: 2460, summary: "Backups run nightly at 03:00; the last one finished in 41 min." })] }], steps: [
      { wait: 300, click: ".side-row[data-action=agents]" },
      { wait: 200, check: "the board's columns each carry their colour", fn: () => [...document.querySelectorAll(".lane")].map((l) => [...l.classList].find((c) => c.startsWith("tone-")) ?? "wide").join() === "tone-ready,tone-busy,tone-idle,wide" },
      { wait: 200, check: "the board groups agents by where they stand", fn: () => [...document.querySelectorAll(".lane-head h3")].map((h) => h.textContent).join(",") === "Ready for review,Working,Idle,Coming up"
        && [...document.querySelectorAll(".lane .lane-count")].map((n) => n.textContent).join() === "1,2,1,3" },
      { check: "the sidebar badge counts the work to review", fn: () => document.querySelector("#agents-badge").textContent === "1" },
      { check: "a recent sleep is explained", fn: () => !!document.querySelector(".sleep-banner") },
      { frame: { type: "crew", chat: "c1", agent: CREW("a2", { title: "Write the upload tests", state: "review", began_at: 0, worked_s: 300, summary: "Tests added." }) } },
      { wait: 100, check: "a crew frame moves its card", fn: () => document.querySelectorAll(".lane")[0].querySelectorAll(".thread-card").length === 2 },
      { check: "the tray says what the agents are up to, with the same count", fn: () => window.__tray === "2 to review · 1 working" && document.querySelector("#agents-badge").textContent === "2" },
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
    // An older Vision still has scouts: its hello lists one, a chat's summary names it, and frames about it come in.
    // None of it shows: there is no Scouts section, and that chat is a chat like any other.
    "old-server-scouts": { ...base, chats: [...CHATS, chat("sc1", "Vision desktop app", 3600, { project: "p1" })],
      projects: [{ id: "p1", title: "Vision desktop app", status: "active", folder: "~/code/vision", chat: "sc1", threads: { ready_for_review: 1 },
        goal: "Keep the Vision desktop app moving.", scout: { name: "Atlas", hue: 205, trait: "antenna" }, mood: "proud", leash: "checkins" }],
      history: { ...HISTORY, sc1: [{ role: "user", text: "anything new?" }, { role: "assistant", text: "Nothing since this morning.", duration_ms: 4200 }] },
      steps: [
        { wait: 300, check: "there is no Scouts section", fn: () => !document.querySelector(".scouts-head, .chat-item.scout, .new-scout, .first-scout, #scout-head") && !/scout|Atlas/i.test(document.querySelector(".sidebar").textContent) },
        { check: "its chat is listed as an ordinary chat", fn: () => rowNamed("Vision desktop app")?.querySelector(".chat-sub")?.textContent === "studio· Opus 5.5 High" },
        { frame: { type: "project", project: { id: "p1", title: "Vision desktop app", status: "active", chat: "sc1", scout: { name: "Atlas" }, mood: "focused" } } },
        { frame: { type: "thread", project: "p1", thread: { id: "t1", title: "Write the tests", state: "ready_for_review", branch: "vision/t1", updated: now } } },
        { frame: { type: "activity", project: "p1", event: { at: now, kind: "finished", text: "“Write the tests” finished" } } },
        { frame: { type: "checkin", project: "p1", chat: "sc1", state: "done", summary: "One thing to review.", needs_you: 1 } },
        { frame: { type: "project_removed", project: "p1" } },
        { wait: 200, check: "frames about it change nothing: no count, no notification, nothing asked of the server", fn: () => document.querySelector("#agents-badge").hidden && !window.__tray && !window.__notified.length
          && !window.__http.some((r) => /^\/?projects/.test(r.path)) && !document.querySelector(".scouts-head, .chat-item.scout") },
        { run: () => openRow("Vision desktop app") },
        { wait: 300, check: "and it opens like any other chat", fn: () => document.querySelector("#chat-title").textContent === "Vision desktop app" && document.querySelector(".chat-item.active .chat-name").textContent === "Vision desktop app"
          && document.querySelector("#transcript").textContent.includes("Nothing since this morning.") && document.querySelector("#input").placeholder === "Message Vision" && !!document.querySelector(".msg.user .act.edit") },
      ] },

    about: { ...base, update: "vision upgrade", appUpdate: "0.2.0", steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=about]" },
      { wait: 150, check: "About shows both versions and the computer", fn: () => document.querySelector(".set-body").textContent.includes("Vision desktop 0.1.0")
        && document.querySelector(".set-body").textContent.includes("Vision 0.9.3")
        && setTitles() === "This app|Vision on this computer|Links" },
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


    // The reconnect's list of what's coming up is held until the board has asked again and been answered.
    agentrefresh: { ...base, http: {
      "GET scheduled": () => window.__scheduled ? AGENT_HTTP["GET scheduled"] : new Promise((resolve) => { window.__scheduled = resolve; }),
    }, steps: [
      { click: ".side-row[data-action=agents]" },
      { check: "opening the board loads a newer list", fn: () => document.querySelectorAll(".sched-row").length === 3 },
      { run: () => window.__scheduled([]) },
      { check: "the earlier list arriving last cannot clear it", fn: () => document.querySelectorAll(".sched-row").length === 3 },
      { frame: { ...CHATS[0], chat: "c1", crew: [DONE()] } },
      { check: "the board still shows the newer schedule on redraw", fn: () => document.querySelectorAll(".sched-row").length === 3 && document.querySelectorAll(".thread-card").length === 1 },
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
        { wait: 400, check: "a hit opens its chat at that message", fn: () => document.querySelector("#sheet").hidden && document.querySelector("#chat-title").textContent === "Homelab backup plan" && document.querySelector(".msg.found")?.textContent.includes("restic") },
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
        { check: "and switches to the chat it opens", fn: () => document.querySelector("#sheet").hidden && document.querySelector("#chat-title").textContent === "Why is the Plex transcoder pinning a core" },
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
      { wait: 200, check: "a click opens Usage", fn: () => !document.querySelector("#sheet").hidden && document.querySelector("#sheet-card h2")?.textContent === "Usage" },
      { run: () => document.querySelector("#sheet-card .set-head .icon-btn:last-child").click() },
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
        const c1 = CHATS.find((c) => c.chat === "c1"), other = CHATS.find((c) => c.chat !== "c1");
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
      { wait: 200, check: "the context ring's popover opens Usage", fn: () => !document.querySelector("#sheet").hidden && document.querySelector("#sheet-card h2")?.textContent === "Usage" },
      { check: "it asks for each provider on its own, as the chat on screen", fn: () => ["claude", "codex", "grok"].every((p) => window.__http.some((r) => r.path === "usage" && r.query?.provider === p && r.query?.chat === "c1")) },
      { check: "a card per provider, in the house order", fn: () => [...document.querySelectorAll(".usage-head b")].map((b) => b.textContent).join() === "Claude,Codex,Grok" },
      { check: "a window's name is short, with its percent", fn: () => { const b = document.querySelector(".usage-bar"); return b.querySelector(".usage-bar-title").textContent === "Session" && b.querySelector(".usage-pct").textContent === "34%"; } },
      { check: "when it resets sits beneath the bar", fn: () => document.querySelector(".usage-bar .usage-resets").textContent.startsWith("Resets in 2h") },
      { check: "amber from 75%, red from 90%", fn: () => { const bars = [...document.querySelectorAll(".usage-bar")]; return bars[1].classList.contains("warn") && bars[2].classList.contains("full") && !bars[0].matches(".warn,.full"); } },
      { check: "the plan and a snapshot's time show", fn: () => document.querySelector(".usage-plan")?.textContent === "Max" && document.querySelectorAll(".usage-asof").length === 1 },
      { check: "a provider that can't say says why", fn: () => document.querySelector(".usage-error")?.textContent.includes("grok login") },
      { check: "banked resets get a row each", fn: () => document.querySelectorAll(".usage-reset").length === 2 },
      { run: () => document.querySelector("#sheet-card .set-head .icon-btn:last-child").click() },
      { wait: 80, run: () => { window.__usageReads = window.__http.filter((r) => r.path === "usage").length; } },
      { click: "[data-action=settings]" },
      { wait: 100, click: ".set-nav-item[data-page=accounts]" },
      { wait: 150, check: "Settings has a way into Usage", fn: () => setTitles().split("|").includes("Usage") },
      { run: () => [...document.querySelectorAll(".set-row")].find((r) => r.textContent.includes("Subscription usage")).querySelector("button").click() },
      { wait: 150, check: "which opens it again, refreshed", fn: () => document.querySelector("#sheet-card h2")?.textContent === "Usage" && window.__http.filter((r) => r.path === "usage").length === window.__usageReads + 3 },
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
      { check: "reminders and prompts are listed apart, an older server's check-ins left out", fn: () => [...document.querySelectorAll(".sched-group h3")].map((h) => h.textContent).join() === "Reminders,Scheduled prompts" && !document.querySelector("#scheduled").textContent.includes("Vision desktop app") },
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
      { check: "its row is drawn again, and the new switch's knob goes on moving", fn: () => document.querySelector(".sched-item[data-id=s3] .toggle.on").getAnimations({ subtree: true }).some((m) => m.effect.pseudoElement === "::after") },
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

    // A chat that does something by the clock: its row and its header say when, its run is a note, and Coming up can
    // make a prompt with a chat of its own.
    "chat-scheduled": { ...base, chats: [{ ...CHATS[0], scheduled: [{ id: "s1", title: "Morning brief", words: "every day at 7 AM", next: TONIGHT + 7 * 3600 + 60 },
      { id: "s5", title: "Check the build", words: "every 2 hours from 9 AM to 11 PM", next: TONIGHT + 9 * 3600 }] }, ...CHATS.slice(1)], http: {
      "GET scheduled": [{ id: "s3", title: "Check the build", prompt: "Check the nightly build", kind: "task", chat: "", repeat: "every", every_minutes: 120, from: "09:00", until: "23:00", enabled: true, next_run: now + 3600 }],
      "POST scheduled": (q, b) => ({ title: b.prompt, chat: "", ...b, id: "n1", next_run: now + 2 * D }),
    }, steps: [
      { wait: 300, check: "its row says when it next runs", fn: () => { const mark = document.querySelector(".chat-item.active .chat-sched"); return !!mark && /7:00 AM$/.test(mark.textContent) && mark.title.startsWith("Runs “Morning brief” every day at 7 AM · next ") && mark.title.endsWith(", and 1 more"); } },
      { check: "and so does its header", fn: () => { const b = document.querySelector("#chat-sched"); return !b.hidden && b.textContent === "Every day at 7 AM, and 1 more"; } },
      { check: "a chat with nothing by the clock shows neither", fn: () => document.querySelectorAll(".chat-item .chat-sched").length === 1 },
      { check: "the mark stays inside its row", fn: () => { const row = document.querySelector(".chat-item.active"), mark = row.querySelector(".chat-sched").getBoundingClientRect(), box = row.getBoundingClientRect(); return mark.right <= box.right && mark.left >= box.left; } },
      { frame: { type: "start", chat: "c1", text: "[Scheduled] Morning brief\n<vision-scheduled>{}</vision-scheduled>\nwords for the model", note: "Scheduled: Morning brief" } },
      { wait: 150, check: "its run is a note in the chat, not the user's words", fn: () => document.querySelector("#transcript").textContent.includes("Scheduled: Morning brief") && !document.querySelector("#transcript").textContent.includes("words for the model") },
      { frame: { type: "done", chat: "c1", text: "Here is the news.", busy: false } },
      { frame: { ...CHATS[0], chat: "c1", busy: false, scheduled: [{ id: "s1", title: "Morning brief", words: "every day at 7 AM", next: TONIGHT + 31 * 3600 + 60 }] } },
      { wait: 150, check: "the header follows what is left", fn: () => document.querySelector("#chat-sched").textContent === "Every day at 7 AM" },
      { click: "#chat-sched" },
      { wait: 200, check: "a click on it opens Coming up", fn: () => !document.querySelector("#scheduled").hidden && document.querySelector("#chat-sched").hidden && document.querySelector("#chat-title").textContent === "Coming up" },
      { check: "one with no chat is said to have its own, and its hours are named", fn: () => { const t = document.querySelector(".sched-item[data-id=s3]").textContent; return t.includes("in a chat of its own") && t.includes("Every 2 hours, 9:00 AM to 11:00 PM"); } },
      { run: () => document.querySelectorAll(".sched-kinds button")[1].click() },
      { wait: 50, run: () => { const c = document.querySelector(".sched-chat"); c.value = ""; c.dispatchEvent(new Event("change")); } },
      { type: [".sched-words", "Tell me the news"] },
      { check: "a prompt can have a chat of its own", fn: () => document.querySelector(".sched-hint").textContent.startsWith("Vision opens a chat for it") && !document.querySelector(".sched-add").disabled },
      { run: () => document.querySelector(".sched-add").click() },
      { wait: 150, check: "which is sent with no chat named", fn: () => window.__http.some((r) => r.method === "POST" && r.path === "scheduled" && r.body?.kind === "task" && !("chat" in r.body) && r.body?.prompt === "Tell me the news") },
    ] },
    // The picture of it: the row's mark, the header's, and a run that came in as a note with its reply.
    "chat-scheduled-look": { ...base, chats: [{ ...CHATS[0], title: "Morning brief", scheduled: [{ id: "s1", title: "Morning brief", words: "every day at 7 AM", next: TONIGHT + 7 * 3600 + 60 }] }, ...CHATS.slice(1)],
      history: { c1: [{ role: "note", text: "Scheduled: Morning brief" },
        { role: "assistant", duration_ms: 41200, text: "Two things since yesterday:\n\n- The nightly build failed in the upload test, the same one as on Tuesday\n- The backup finished at 3:10 AM, 41 GB" },
        { role: "note", text: "Scheduled: Morning brief (was due at 7:00 AM on Wed 30 Dec)" },
        { role: "assistant", duration_ms: 38700, text: "Nothing new overnight: the build is green again and the backup ran." }] }, steps: [
      { wait: 400, check: "each run is a quiet line with its reply under it", fn: () => { const t = document.querySelector("#transcript").textContent; return t.includes("Scheduled: Morning brief (was due at 7:00 AM") && t.includes("the build is green again"); } },
      { check: "the header's line is read whole", fn: () => { const b = document.querySelector("#chat-sched span"); return b.textContent === "Every day at 7 AM" && b.scrollWidth <= b.clientWidth; } },
    ] },
    noscheduled: { ...base, http: { "GET scheduled": [] }, steps: [
      { wait: 300, click: ".side-row[data-action=scheduled]" },
      { wait: 200, check: "with nothing set, it says how to set something", fn: () => document.querySelector("#scheduled .board-empty h3")?.textContent === "Nothing coming up" && document.querySelector("#chat-folder").textContent === "Nothing coming up" },
    ] },
    claudemic: { ...base, os: "windows", voiceOn: false, transcribe: false, steps: [
      { wait: 300, click: "[data-action=settings]" },
      { wait: 150, click: ".set-nav-item[data-page=voice]" },
      { wait: 150, check: "Whisper is selected by default", fn: () => pickedName() === "Whisper" },
      { run: () => pickNamed("Claude Code") },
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
      { wait: 150, check: "Claude stays selected when reopened", fn: () => pickedName() === "Claude Code" },
      { run: () => pickNamed("Whisper") },
      { check: "switching back respects Whisper availability", fn: () => mic().hidden && localStorage.getItem("dictation-engine") === "whisper" },
      { run: () => pickNamed("Claude Code") },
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
    ] },
    // Away and back: c2's reply was under way, c7 only moved up, and the unread c6 isn't in the list yet.
    unreadaway: { ...base, chats: [...CHATS, chat("c7", BEDS, 5000)], steps: [
      { wait: 300, run: () => { look(true); openRow(FIRST); } }, began("c6"), reply("c6"), began("c2"),
      { run: () => window.__emit("connection", { state: "offline", detail: "" }) },
      { frame: { type: "hello", name: "studio", protocol: 1, chats: [CHATS[0], chat("c2", TRIP, 60), chat("c7", BEDS, 30)] } },
      { wait: 100, check: "a reply that ended while disconnected is marked, a chat that merely moved isn't", fn: () => unreadRows() === TRIP },
      { frame: { type: "hello", name: "studio", protocol: 1, chats: [...CHATS.filter((c) => c.chat !== "c2"), chat("c2", TRIP, 60), chat("c7", BEDS, 30)] } },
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

  const panel = (sel = "") => document.querySelector(`#activity${sel && " "}${sel}`);
  /** On screen or on its way there: headless, a transition may never get its frames. */
  const panelShown = () => !panel().inert && /activity-(beside|over)/.test(document.documentElement.className);
  const panelRow = (title) => [...document.querySelectorAll("#activity .act-row, #activity .act-slim")].find((r) => r.querySelector(".act-name").textContent.includes(title));
  const openPanelRow = (title) => panelRow(title).querySelector(".act-open").click();
  /** The panel's sections with how many rows each has: "Needs you 2, Working 2". */
  const panelSections = () => [...document.querySelectorAll("#activity .act-section")].map((s) => `${s.querySelector("h3").textContent} ${s.querySelectorAll(".act-open").length}`).join(", ");
  /** The last card about an item, and one of its buttons (or the panel's) by its words. */
  const cardOf = (id) => [...document.querySelectorAll(`#transcript .cond-card[data-id="${id}"]`)].at(-1);
  const pressIn = (box, text) => [...box.querySelectorAll("button")].find((b) => b.textContent === text).click();
  const buttonsIn = (box) => [...box.querySelectorAll("button")].map((b) => b.textContent).join();
  const visible = (sel) => { const e = document.querySelector(sel); return !!e && !e.closest("[hidden]") && getComputedStyle(e).visibility !== "hidden" && e.getBoundingClientRect().width > 0; };
  const postsTo = (path) => window.__http.filter((r) => r.method === "POST" && r.path === path);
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
