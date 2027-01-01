// The shared interface talks to either Tauri or the browser's same-origin gateway.
import * as core from "@tauri-apps/api/core";
import * as events from "@tauri-apps/api/event";
import * as notifications from "@tauri-apps/plugin-notification";
import * as opener from "@tauri-apps/plugin-opener";
import * as process from "@tauri-apps/plugin-process";
import * as updater from "@tauri-apps/plugin-updater";
import * as app from "@tauri-apps/api/app";
import * as browser from "./browser";

export { Channel } from "@tauri-apps/api/core";
export type { Update } from "@tauri-apps/plugin-updater";
export const isDesktop = "__TAURI_INTERNALS__" in window;
/** What the page runs on, in words: the app is on a computer, a browser may be on a phone. */
export const device = isDesktop ? "computer" : "device";
/** A browser window too narrow for the sidebar beside the chat: it is a drawer there, and sheets fill the window (web.css). */
const slim = matchMedia("(max-width: 760px)");
export const isNarrow = () => !isDesktop && slim.matches;
/** Fingers and an on-screen keyboard: Return breaks the line, and the keyboard only comes up when the box is tapped. */
export const byTouch = () => !isDesktop && matchMedia("(hover: none) and (pointer: coarse)").matches;
export const preparePlatform = () => isDesktop ? Promise.resolve() : browser.prepare();
export const signOut = () => browser.signOut();

export function invoke<T = unknown>(command: string, args?: core.InvokeArgs, options?: core.InvokeOptions): Promise<T> {
  return isDesktop ? core.invoke<T>(command, args, options) : browser.invoke(command, args, options) as Promise<T>;
}

export function listen<T>(event: string, handler: (event: { payload: T }) => void): Promise<() => void> {
  return isDesktop ? events.listen<T>(event, handler) : browser.listen(event, handler);
}

export const getVersion = () => isDesktop ? app.getVersion() : Promise.resolve(browser.version());
export const check = () => isDesktop ? updater.check() : Promise.resolve(null);
export const relaunch = () => isDesktop ? process.relaunch() : Promise.resolve(location.reload());
export const isPermissionGranted = () => isDesktop ? notifications.isPermissionGranted()
  : Promise.resolve("Notification" in window && Notification.permission === "granted");
export const requestPermission = () => isDesktop ? notifications.requestPermission()
  : "Notification" in window ? Notification.requestPermission() : Promise.resolve("denied" as const);

/** A notification was clicked: `handler` gets it, with the `extra` it was sent with. */
let clicked: (notice: any) => void = () => {};
export function onAction(handler: typeof clicked): Promise<unknown> {
  if (isDesktop) return notifications.onAction(handler);
  clicked = handler;
  return Promise.resolve();
}

export function sendNotification(options: string | { title: string; body?: string; sound?: string; extra?: Record<string, unknown> }) {
  if (isDesktop) return notifications.sendNotification(options);
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const notice = typeof options === "string" ? new Notification(options) : new Notification(options.title, { body: options.body, icon: "/vision.png" });
  notice.onclick = () => { window.focus(); notice.close(); if (typeof options !== "string") clicked({ extra: options.extra }); };
}

/** Put text on the clipboard. A page opened over plain http is given none, but may still copy what is selected in it. */
export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  const box = document.createElement("textarea"), was = document.activeElement as HTMLElement | null;
  box.value = text;
  box.readOnly = true;  // no keyboard comes up for it
  box.style.cssText = "position: fixed; top: 0; opacity: 0;";
  document.body.append(box);
  box.select();
  const copied = document.execCommand("copy");
  box.remove();
  was?.focus({ preventScroll: true });
  if (!copied) throw new Error("The browser didn't let it be copied.");
}

export async function openUrl(url: string): Promise<void> {
  if (isDesktop) return opener.openUrl(url);
  if (!/^(https?:|mailto:)/i.test(url)) throw new Error("That link can't be opened in a browser.");
  window.open(url, "_blank", "noopener,noreferrer");
}
