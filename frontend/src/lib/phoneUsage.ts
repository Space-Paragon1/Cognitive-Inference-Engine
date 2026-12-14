/* "This phone" as a CLR source, on Android only and off until the student turns
   it on (Settings → Connected sources). PhoneUsagePlugin (android/…/PhoneUsagePlugin.java)
   reads Android's usage history, which the student allows in Settings → Usage
   access: which app came to the front, and when the screen turned on or off.
   Android keeps that history for days, so the app sends what happened since it
   last looked whenever it's open; nothing runs in the background. */
import { Capacitor, registerPlugin } from "@capacitor/core";

export interface PhoneUsageRow {
  type: "APP_FOREGROUND" | "SCREEN_ON" | "SCREEN_OFF";
  /** Milliseconds. */
  time: number;
  app?: string;
}

interface PhoneUsagePlugin {
  status(): Promise<{ granted: boolean }>;
  openSettings(): Promise<void>;
  events(options: { since: number }): Promise<{ events: PhoneUsageRow[]; until: number }>;
}

export const PhoneUsage = registerPlugin<PhoneUsagePlugin>("PhoneUsage");

export const phoneSupported = (): boolean => Capacitor.getPlatform() === "android";

export interface PhoneEvent {
  source: "phone";
  type: PhoneUsageRow["type"];
  /** Seconds, as the engine takes them. */
  timestamp: number;
  data: { app?: string };
}

/** At most this many events in one sync: the engine's log takes 120 a minute. */
export const MAX_SEND = 100;
/** The engine keeps an event at its own time only within the last day. */
export const MAX_BACK_MS = 23 * 3_600_000;

/** Android's rows as telemetry: an app reopened straight after itself (rotating,
    a dialog) is one switch, and only the newest MAX_SEND are sent. */
export function toTelemetry(rows: PhoneUsageRow[], lastApp?: string): { events: PhoneEvent[]; lastApp?: string } {
  const events: PhoneEvent[] = [];
  let app = lastApp;
  for (const row of rows) {
    if (row.type === "APP_FOREGROUND") {
      if (!row.app || row.app === app) continue;
      app = row.app;
    }
    events.push({
      source: "phone",
      type: row.type,
      timestamp: row.time / 1000,
      data: row.type === "APP_FOREGROUND" ? { app: row.app } : {},
    });
  }
  return { events: events.slice(-MAX_SEND), lastApp: app };
}

/* What the app remembers on this phone. */
export interface PhoneSource {
  on: boolean;
  /** Read from here on next time (ms). */
  since: number;
  lastApp?: string;
  /** When events were last sent (ms). */
  sentAt?: number;
}

const KEY = "clr.phone";
const listeners = new Set<() => void>();

export function phoneSource(): PhoneSource {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "null") as PhoneSource | null;
    if (v && typeof v.on === "boolean" && typeof v.since === "number") return v;
  } catch {
    /* fall through */
  }
  return { on: false, since: 0 };
}

export function savePhoneSource(next: PhoneSource): void {
  localStorage.setItem(KEY, JSON.stringify(next));
  listeners.forEach((l) => l());
}

export function onPhoneSource(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Where the next read starts: from the last one, or from now when turned on, never past a day back. */
export function readFrom(source: PhoneSource, now: number): number {
  return Math.max(source.since, now - MAX_BACK_MS);
}

let running: Promise<void> | null = null;

/** Sends what happened on the phone since the last time. Does nothing when off,
    without usage access, or while a send is already going. */
export function syncPhone(send: (events: PhoneEvent[]) => Promise<unknown>): Promise<void> {
  if (running) return running;
  running = (async () => {
    const source = phoneSource();
    if (!source.on || !phoneSupported()) return;
    if (!(await PhoneUsage.status()).granted) return;
    const { events: rows, until } = await PhoneUsage.events({ since: readFrom(source, Date.now()) });
    const { events, lastApp } = toTelemetry(rows, source.lastApp);
    if (events.length) await send(events);
    // Turned off meanwhile? Keep it off.
    if (phoneSource().on) savePhoneSource({ ...phoneSource(), since: until, lastApp, sentAt: events.length ? Date.now() : source.sentAt });
  })()
    .catch(() => {
      /* offline or signed out: the same events are read again next time */
    })
    .finally(() => {
      running = null;
    });
  return running;
}
