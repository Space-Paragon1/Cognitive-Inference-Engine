/* System notifications: asking for permission and posting, on Android (Capacitor
   local notifications) and on the web (Notification API). In-app toasts cover the
   visible app; these are for when CLR is in the background. */
import { Capacitor } from "@capacitor/core";
import { LocalNotifications } from "@capacitor/local-notifications";

const native = Capacitor.isNativePlatform();
let nextId = 1;

/** The one notification slot for the timer ending, so a new schedule replaces the old. */
export const PHASE_END_ID = 900_001;

/** Fired on window when the student allows notifications in the Android app. */
export const NOTIFICATIONS_ALLOWED = "clrnotificationsallowed";

export type NotifyPermission = "granted" | "denied" | "default" | "unsupported";

export async function notificationPermission(): Promise<NotifyPermission> {
  try {
    if (native) {
      const p = await LocalNotifications.checkPermissions();
      return p.display === "granted" ? "granted" : p.display === "denied" ? "denied" : "default";
    }
    if (!("Notification" in window)) return "unsupported";
    return Notification.permission;
  } catch {
    return "unsupported";
  }
}

/** Shows the system prompt (Android 13+ or the browser). Resolves true when allowed. */
export async function requestNotifications(): Promise<boolean> {
  try {
    if (native) {
      const granted = (await LocalNotifications.requestPermissions()).display === "granted";
      // Push notifications start once they're allowed (live/usePush.ts).
      if (granted) window.dispatchEvent(new Event(NOTIFICATIONS_ALLOWED));
      return granted;
    }
    if (!("Notification" in window)) return false;
    return (await Notification.requestPermission()) === "granted";
  } catch {
    return false;
  }
}

export interface SystemNotification {
  title: string;
  body: string;
  /** Replaces an earlier notification with the same tag (web). */
  tag?: string;
}

/** Posts a notification if allowed. Resolves false when it couldn't. */
export async function postNotification(n: SystemNotification): Promise<boolean> {
  try {
    if (native) {
      if ((await LocalNotifications.checkPermissions()).display !== "granted") return false;
      await LocalNotifications.schedule({ notifications: [{ id: nextId++, title: n.title, body: n.body, schedule: { at: new Date(Date.now() + 100) } }] });
      return true;
    }
    if (!("Notification" in window) || Notification.permission !== "granted") return false;
    new Notification(n.title, { body: n.body, tag: n.tag });
    return true;
  } catch {
    return false;
  }
}

/**
 * Android only: schedules a notification for a set time, even if the app is
 * closed by then, in place of any earlier one with the same id. It is exact
 * where the phone allows exact alarms and within a few minutes otherwise.
 * Resolves false on the web or without permission.
 */
export async function scheduleNotification(id: number, n: SystemNotification, at: number): Promise<boolean> {
  if (!native) return false;
  try {
    if ((await LocalNotifications.checkPermissions()).display !== "granted") return false;
    await LocalNotifications.cancel({ notifications: [{ id }] });
    await LocalNotifications.schedule({
      notifications: [{ id, title: n.title, body: n.body, schedule: { at: new Date(at), allowWhileIdle: true } }],
    });
    return true;
  } catch {
    return false;
  }
}

/** Android only: cancels a scheduled notification, if there is one. */
export async function cancelNotification(id: number): Promise<void> {
  if (!native) return;
  try {
    await LocalNotifications.cancel({ notifications: [{ id }] });
  } catch {
    /* Nothing scheduled, or the plugin isn't there: nothing to cancel. */
  }
}

/**
 * Android only: whether the phone lets CLR set exact alarms, so the timer's end
 * arrives on time. Null on the web. Android 14 and later leave it off until the
 * student allows "Alarms & reminders"; older versions allow it.
 */
export async function exactAlarmsAllowed(): Promise<boolean | null> {
  if (!native) return null;
  try {
    return (await LocalNotifications.checkExactNotificationSetting()).exact_alarm === "granted";
  } catch {
    return null;
  }
}

/** Android only: opens "Alarms & reminders" for CLR. Resolves whether it's allowed afterwards. */
export async function allowExactAlarms(): Promise<boolean> {
  if (!native) return false;
  try {
    return (await LocalNotifications.changeExactNotificationSetting()).exact_alarm === "granted";
  } catch {
    return false;
  }
}
