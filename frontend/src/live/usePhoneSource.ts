/* Android: sends what happened on the phone (lib/phoneUsage.ts) when the app
   opens, when it comes back to the front, and every minute while it's open. */
import { useEffect } from "react";
import { App as CapApp } from "@capacitor/app";
import { postTelemetry } from "../api/client";
import { phoneSupported, syncPhone } from "../lib/phoneUsage";

const EVERY_MS = 60_000;

export function usePhoneSource(): void {
  useEffect(() => {
    if (!phoneSupported()) return;
    const sync = () => void syncPhone(postTelemetry);
    sync();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") sync();
    }, EVERY_MS);
    const handle = CapApp.addListener("appStateChange", ({ isActive }) => {
      if (isActive) sync();
    });
    return () => {
      window.clearInterval(timer);
      void handle.then((h) => h.remove());
    };
  }, []);
}
