/* Push notifications in the Android app, through Firebase Cloud Messaging. The
   engine watches load as it ticks and pushes "Your load has been high for a
   while" itself (engine/push/service.py), so it arrives with the app closed.
   This file gets the phone's push address and gives it to the engine.

   A build without Firebase's google-services.json can't use push at all (the
   push plugin would crash the app), so the native ClrPush plugin says first
   whether this build has it. iPhone push needs Apple's paid developer account
   and isn't set up, so it's Android only. */
import { Capacitor, registerPlugin } from "@capacitor/core";
import { PushNotifications } from "@capacitor/push-notifications";
import { PUSH_TOKEN_KEY, registerPushToken } from "../api/client";

interface ClrPushPlugin {
  available(): Promise<{ available: boolean }>;
}
const ClrPush = registerPlugin<ClrPushPlugin>("ClrPush");

/** The channel the engine's pushes arrive on (engine/push/fcm.py's ANDROID_CHANNEL). */
export const PUSH_CHANNEL = "clr_alerts";

let available: Promise<boolean> | null = null;
let listening = false;
/** The engine has this phone's address and sends its alerts, so the app doesn't post its own in the background. */
let engineDelivers = false;

/** Whether this build can get push notifications (Android, with Firebase set up). */
export function pushAvailable(): Promise<boolean> {
  if (!available) {
    available =
      Capacitor.getPlatform() === "android"
        ? ClrPush.available().then((r) => r.available, () => false)
        : Promise.resolve(false);
  }
  return available;
}

/** True once the engine is pushing to this phone: it, not the app, sends "Load stayed high" in the background. */
export function pushDelivers(): boolean {
  return engineDelivers;
}

export function savedPushToken(): string | null {
  try {
    return localStorage.getItem(PUSH_TOKEN_KEY);
  } catch {
    return null;
  }
}

async function share(token: string, overload: boolean): Promise<void> {
  try {
    const status = await registerPushToken(token, overload);
    localStorage.setItem(PUSH_TOKEN_KEY, token);
    engineDelivers = status.configured;
  } catch {
    /* Offline or signed out: tried again when the app next comes to the front. */
  }
}

export interface PushHandlers {
  /** The "Load stayed high" switch on this phone, read when the address arrives. */
  overload: () => boolean;
  /** The student tapped a push. */
  onOpen: (kind: string | undefined) => void;
}

/**
 * Start push on this phone when notifications are allowed: make the alerts
 * channel, ask Firebase for the address, and give it to the engine. Safe to
 * call again (on each return to the front); a new address replaces the old one.
 */
export async function startPush(handlers: PushHandlers): Promise<void> {
  if (!(await pushAvailable())) return;
  try {
    if ((await PushNotifications.checkPermissions()).receive !== "granted") return;
    if (!listening) {
      listening = true;
      await PushNotifications.createChannel({
        id: PUSH_CHANNEL,
        name: "Load alerts",
        description: "When your load stays high for a while",
        importance: 4,
        visibility: 1,
      });
      await PushNotifications.addListener("registration", ({ value }) => void share(value, handlers.overload()));
      await PushNotifications.addListener("registrationError", (e) => console.warn("Push registration failed", e.error));
      await PushNotifications.addListener("pushNotificationActionPerformed", (a) => {
        const kind = (a.notification.data as Record<string, string> | undefined)?.kind;
        handlers.onOpen(kind);
      });
    }
    await PushNotifications.register();
  } catch (e) {
    console.warn("Push couldn't start", e);
  }
}

/** The student turned the "Load stayed high" alert on or off: tell the engine for this phone. */
export async function updatePushAlert(overload: boolean): Promise<void> {
  const token = savedPushToken();
  if (token && (await pushAvailable())) await share(token, overload);
}
