// The words of a desktop release, for people deciding whether to update: what's new since the last one, then which file
// is whose. `node scripts/notes.mjs` prints them for the commit that is checked out; the release workflow puts them in
// the draft, where they can be edited before it is published.
//
// What's new is the subjects of the commits since the last published release (every merge to master is one commit whose
// subject says what changed, in a plain sentence), less those that only concern the iPhone app, the docs or the tests.
// It needs the whole history and the tags checked out.

import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../..", import.meta.url));
const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
const MOST = 12; // the newest ones, when a release was long in coming

/** The release before this commit ("" for the first): a draft has no tag, so this one was published. */
function before() {
  try { return git("describe", "--tags", "--abbrev=0", "--match", "desktop-v*", "HEAD"); } catch { return ""; }
}

const last = before();
const said = last ? git("log", "--format=%s", `${last}..HEAD`, "--", ".", ":(exclude)ios", ":(exclude)docs", ":(exclude)tests", ":(exclude).github", ":(exclude)*.md") : "";
const news = said.split("\n").filter((s) => s && !/^iphone( app)?:/i.test(s));

const parts = [];
if (news.length) parts.push(["## What's new", "", ...news.slice(0, MOST).map((s) => `- ${s}`), ...(news.length > MOST ? [`- and ${news.length - MOST} more`] : [])].join("\n"));
parts.push(`${news.length ? "## Which file\n\n" : ""}**macOS** (Apple Silicon and Intel): the .dmg.
**Linux**: the .AppImage (updates itself), or the .rpm (Fedora) / .deb (Ubuntu, Debian).
**Windows**: the -setup.exe. It isn't code signed yet, so SmartScreen asks before the first run.
Vision runs on a computer with \`vision serve\`; the app sets it up if this computer doesn't have it.`);
console.log(parts.join("\n\n"));
