// Links in a reply: a web address opens in the browser, a file on the Vision computer opens here. A link
// followed in this window would replace the whole app, so every click on one ends up in `follow`.

import { invoke } from "@tauri-apps/api/core";
import { openUrl } from "@tauri-apps/plugin-opener";
import * as devices from "./devices";
import { el, loadPicture, showPicture } from "./render";

export interface Host {
  toast: (text: string) => void;
  /** The Vision computer is this one: its files are here to open. */
  here: () => boolean;
  computer: () => string;
  /** The folder the open chat works in, which a relative link is meant from. */
  folder: () => string;
}

/** What plays in the chat, as GET /audio serves it (vision/server.py AUDIO_TYPES). */
const SOUND = /\.(mp3|wav|ogg|oga|opus|m4a|aac|flac)$/i;
const PICTURE = /\.(png|jpe?g|gif|webp)$/i;

const nameOf = (path: string) => path.split(/[\\/]/).pop() || path;

/** The file a link names, without the line it may point at (`main.ts:42`, `main.ts#L42`). */
export function fileOf(link: string, folder: string): string {
  const path = link.replace(/^file:\/\/(?=\/)/i, "").replace(/^\/(?=[A-Za-z]:[\\/])/, "").replace(/(#L\d+(-L?\d+)?|(:\d+){1,2})$/i, "");
  return /^([\\/~]|[A-Za-z]:[\\/])/.test(path) ? path : `${folder.replace(/[\\/]$/, "")}/${path.replace(/^\.[\\/]/, "")}`;
}

/** A click on `a`, wherever it is drawn. */
export async function follow(a: HTMLAnchorElement, host: Host) {
  const link = a.dataset.file;
  if (link === undefined) {
    if (/^(https?|mailto):/i.test(a.getAttribute("href") ?? "")) await openUrl(a.href).catch((err) => host.toast(String(err)));
    return;
  }
  const path = fileOf(link, host.folder());
  if (SOUND.test(path) && await play(a, path)) return;
  if (PICTURE.test(path)) {
    const src = await loadPicture(path);
    if (src) return showPicture(src, a.textContent ?? "");
  }
  if (!host.here()) return host.toast(`That file is on ${host.computer() || "the other computer"}: ${path}`);
  await invoke("open_file", { path }).catch((err) => host.toast(`${nameOf(path)}: ${err}`));
}

/** Plays a sound in a player under the paragraph its link is in; the link again pauses it and goes on. False
 *  when it can't be had or played here (an older Vision, a file outside its folders, an unknown format). */
async function play(a: HTMLAnchorElement, path: string): Promise<boolean> {
  const block = a.closest("p, li, td, h1, h2, h3, h4, blockquote") ?? a;
  const open = [...block.parentElement?.querySelectorAll<HTMLAudioElement>("audio.sound") ?? []].find((p) => p.dataset.of === path);
  if (open) {
    if (open.paused) open.play().catch(() => {});
    else open.pause();
    return true;
  }
  let src = "";
  a.classList.add("loading");
  try {
    src = URL.createObjectURL(new Blob([await invoke<ArrayBuffer>("fetch_bytes", { path: "audio", query: { path } })]));
  } catch {
    return false;
  } finally {
    a.classList.remove("loading");
  }
  const player = el("audio", "sound") as HTMLAudioElement;
  player.dataset.of = path;
  player.controls = true;
  // One at a time: the last one started is the one meant.
  player.onplay = () => { for (const p of document.querySelectorAll<HTMLAudioElement>("audio.sound")) if (p !== player) p.pause(); };
  const plays = new Promise<boolean>((done) => { player.onloadedmetadata = () => done(true); player.onerror = () => done(false); });
  player.src = src;
  if (block.matches("li, td, blockquote")) block.append(player);
  else block.after(player);
  if (!await plays) {
    player.remove();
    URL.revokeObjectURL(src);
    return false;
  }
  await devices.route(player);
  player.play().catch(() => {});  // it has its own button
  return true;
}
