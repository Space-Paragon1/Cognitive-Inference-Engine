/* Crash reports: when the app fails, it tells the engine where, the error's name and
   message, and the app's version (engine/api/errors.py). Never the student's data:
   email addresses and links in a message are blanked, and ids in the screen's
   address are dropped. At most a few reports leave a page, and never the same twice. */
import { Capacitor } from "@capacitor/core";
import { API_BASE } from "../api/client";

export interface ErrorReport {
  source: "web" | "android" | "ios";
  where: string;
  kind: string;
  message: string;
  version: string;
}

const MAX_PER_PAGE = 5;
let sent = 0;
const seen = new Set<string>();

/** "#/tasks/3f2a" → "tasks": the screen, without ids. */
export function screenOf(hash: string): string {
  return hash.replace(/^#\/?/, "").split(/[/?]/)[0] || "now";
}

export function scrub(message: string): string {
  return message
    .replace(/[^\s@]+@[^\s@]+\.[^\s@]+/g, "[email]")
    .replace(/\bhttps?:\/\/\S+/g, "[link]")
    .slice(0, 300);
}

export function describe(err: unknown): { kind: string; message: string } {
  if (err instanceof Error) return { kind: (err.name || "Error").slice(0, 100), message: scrub(err.message) };
  return { kind: "Error", message: scrub(typeof err === "string" ? err : "Unknown error") };
}

function platform(): ErrorReport["source"] {
  const p = Capacitor.getPlatform();
  return p === "android" || p === "ios" ? p : "web";
}

function post(report: ErrorReport) {
  fetch(`${API_BASE}/errors`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(report),
    keepalive: true,
  }).catch(() => {
    /* Offline, or the engine is down: the report is only a courtesy. */
  });
}

/** Sends one report, unless this page has sent enough or already sent this one. */
export function reportError(err: unknown, send: (r: ErrorReport) => void = post): boolean {
  if (sent >= MAX_PER_PAGE) return false;
  const { kind, message } = describe(err);
  const where = screenOf(typeof location === "undefined" ? "" : location.hash);
  const key = `${where} ${kind} ${message}`;
  if (seen.has(key)) return false;
  seen.add(key);
  sent += 1;
  send({ source: platform(), where, kind, message, version: __APP_VERSION__ });
  return true;
}

/** For tests. */
export function resetErrorReports() {
  sent = 0;
  seen.clear();
}

/** Reports errors that happen outside React: in timers, event handlers and promises. */
export function installErrorReports(win: Window = window) {
  win.addEventListener("error", (e) => reportError(e.error ?? e.message));
  win.addEventListener("unhandledrejection", (e) => reportError(e.reason));
}
