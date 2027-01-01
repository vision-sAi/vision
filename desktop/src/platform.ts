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

export async function openUrl(url: string): Promise<void> {
  if (isDesktop) return opener.openUrl(url);
  if (!/^(https?:|mailto:)/i.test(url)) throw new Error("That link can't be opened in a browser.");
  window.open(url, "_blank", "noopener,noreferrer");
}
