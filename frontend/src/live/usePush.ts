/* Android: push notifications from the engine (lib/push.ts). Starts when the app
   opens, when it comes back to the front, and as soon as the student allows
   notifications; keeps the engine told whether "Load stayed high" is on here. */
import { useEffect, useRef } from "react";
import { App as CapApp } from "@capacitor/app";
import { Capacitor } from "@capacitor/core";
import { NOTIFICATIONS_ALLOWED } from "../lib/notify";
import { pushAvailable, startPush, updatePushAlert } from "../lib/push";
import { navigate } from "../lib/router";
import { usePrefs } from "./PrefsState";

export function usePush(): void {
  const { alerts } = usePrefs();
  const overload = useRef(alerts.overload);
  overload.current = alerts.overload;

  useEffect(() => {
    if (Capacitor.getPlatform() !== "android") return;
    let live = true;
    const start = () =>
      void startPush({
        overload: () => overload.current,
        onOpen: () => navigate("now"),
      });
    void pushAvailable().then((ok) => {
      if (!ok || !live) return;
      start();
    });
    const handle = CapApp.addListener("appStateChange", ({ isActive }) => {
      if (isActive) start();
    });
    window.addEventListener(NOTIFICATIONS_ALLOWED, start);
    return () => {
      live = false;
      void handle.then((h) => h.remove());
      window.removeEventListener(NOTIFICATIONS_ALLOWED, start);
    };
  }, []);

  // The switch changed in Settings: the engine stops (or starts) sending it to this phone.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    void updatePushAlert(alerts.overload);
  }, [alerts.overload]);
}
