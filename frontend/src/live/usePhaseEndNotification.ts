/* Android: while the app is in the background, the end of the running timer
   phase is scheduled as a system notification, so "Break time" and "Break is
   over" arrive even when the app is closed or the phone is asleep. In the
   foreground the in-app alerts cover it and the schedule is cancelled. */
import { useEffect, useRef } from "react";
import { Capacitor } from "@capacitor/core";
import { App as CapApp } from "@capacitor/app";
import { phaseEndNotice } from "../lib/phaseEnd";
import { cancelNotification, PHASE_END_ID, scheduleNotification } from "../lib/notify";
import { usePrefs } from "./PrefsState";
import { useTimer } from "./TimerState";

export function usePhaseEndNotification(): void {
  const timer = useTimer();
  const prefs = usePrefs();
  const wanted = prefs.alerts.breaks;
  const background = useRef(false);

  // The latest values, read when the app goes to the background.
  const latest = useRef({ timer, wanted });
  latest.current = { timer, wanted };

  const sync = useRef(() => {
    const { timer, wanted } = latest.current;
    const notice = background.current && wanted ? phaseEndNotice(timer.pomodoro, timer.pomodoroRemaining, Date.now()) : null;
    if (notice) void scheduleNotification(PHASE_END_ID, notice, notice.at);
    else void cancelNotification(PHASE_END_ID);
  });

  useEffect(() => {
    if (!Capacitor.isNativePlatform()) return;
    const handle = CapApp.addListener("appStateChange", ({ isActive }) => {
      background.current = !isActive;
      sync.current();
    });
    return () => {
      void handle.then((h) => h.remove());
    };
  }, []);

  // A change while in the background (another device skipped or paused, or a
  // poll landed before the app was suspended) replaces the schedule.
  const p = timer.pomodoro;
  useEffect(() => {
    if (Capacitor.isNativePlatform() && background.current) sync.current();
  }, [p?.phase, p?.sessions_completed, p?.paused, p?.standalone, p?.duration_seconds, wanted]);
}
