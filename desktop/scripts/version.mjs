// The desktop app's version, written in tauri.conf.json, package.json and Cargo.toml (and Cargo.lock).
//
//   node scripts/version.mjs              print it, and fail if the files disagree
//   node scripts/version.mjs 0.3          move the first two numbers (a milestone): writes 0.3.0
//   node scripts/version.mjs --from-git   write <major>.<minor>.<commits in the checkout> and print it
//
// As with Vision itself, the last number is the commit count: every merge to master is one commit, so
// each release is higher than the one before, and the app and the core it was built with say the same
// number. The files keep <major>.<minor>.0; the release workflow runs --from-git before it builds, and
// needs the whole history checked out (a shallow clone counts 1).

import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

// fileURLToPath, not the URL's pathname: on Windows that one starts "/D:/", and join then names the drive twice.
const root = fileURLToPath(new URL("..", import.meta.url));
const files = {
  tauri: join(root, "src-tauri/tauri.conf.json"),
  npm: join(root, "package.json"),
  cargo: join(root, "src-tauri/Cargo.toml"),
  lock: join(root, "src-tauri/Cargo.lock"),
};
const read = () => ({
  tauri: JSON.parse(readFileSync(files.tauri, "utf8")).version,
  npm: JSON.parse(readFileSync(files.npm, "utf8")).version,
  cargo: readFileSync(files.cargo, "utf8").match(/^version = "([^"]+)"/m)?.[1],
});
const write = (version) => {
  for (const key of ["tauri", "npm"]) {
    const json = JSON.parse(readFileSync(files[key], "utf8"));
    json.version = version;
    writeFileSync(files[key], JSON.stringify(json, null, 2) + "\n");
  }
  writeFileSync(files.cargo, readFileSync(files.cargo, "utf8").replace(/^version = "[^"]+"/m, `version = "${version}"`));
  const lock = readFileSync(files.lock, "utf8");
  writeFileSync(files.lock, lock.replace(/(name = "vision-desktop"\r?\nversion = )"[^"]+"/, `$1"${version}"`));
};

const arg = process.argv[2];
const v = read();
if (v.tauri !== v.npm || v.tauri !== v.cargo) {
  console.error(`versions disagree: tauri.conf.json ${v.tauri}, package.json ${v.npm}, Cargo.toml ${v.cargo}`);
  process.exit(1);
}
if (!arg) {
  console.log(v.tauri);
} else if (arg === "--from-git") {
  const count = execFileSync("git", ["rev-list", "--count", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
  if (!/^\d+$/.test(count)) throw new Error(`git gave no commit count: ${count}`);
  const version = `${v.tauri.split(".").slice(0, 2).join(".")}.${count}`;
  write(version);
  console.log(version);
} else if (/^\d+\.\d+$/.test(arg)) {
  write(`${arg}.0`);
  console.log(`desktop app is now ${arg}; releases number the rest from the commit count`);
} else {
  console.error(`not <major>.<minor>: ${arg}`);
  process.exit(1);
}
