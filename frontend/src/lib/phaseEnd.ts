/* What to tell the student when the current timer phase ends, and when. The
   Android app schedules this as a notification when it goes to the background,
   so the timer ending reaches the student even if the app is closed. The words
   match the in-app alerts (components/Alerts). */
import type { PomodoroState } from "../types";

export interface PhaseEndNotice {
  /** When the phase ends, in milliseconds since the epoch. */
  at: number;
  title: string;
  body: string;
}

/** Every fourth focus session is followed by a long break (engine/actions/pomodoro.py). */
const LONG_BREAK_EVERY = 4;

/**
 * The notice for the end of the running phase, or null when nothing will end on
 * its own: no timer, idle, paused, or already over. `remainingSeconds` is the
 * time left as the app counts it; `now` is the current time in milliseconds.
 */
export function phaseEndNotice(
  pomodoro: PomodoroState | null,
  remainingSeconds: number,
  now: number
): PhaseEndNotice | null {
  if (!pomodoro || pomodoro.phase === "idle" || pomodoro.paused) return null;
  if (!(remainingSeconds > 0)) return null;
  const at = now + Math.round(remainingSeconds * 1000);

  if (pomodoro.phase === "work") {
    const session = pomodoro.sessions_completed + 1;
    const kind = session % LONG_BREAK_EVERY === 0 ? "long" : "short";
    return { at, title: "Break time", body: `Focus session ${session} is done. Your ${kind} break has started.` };
  }
  if (pomodoro.standalone) {
    return { at, title: "Break is over", body: "Pick up where you left off when you're ready." };
  }
  return { at, title: "Break is over", body: "Your next focus session has started." };
}
