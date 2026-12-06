import type { TimerSession } from "../types";

/** The Type column of Today's sessions: "Focus mode", "Pomodoro", "Pomodoro × 3". */
export function sessionType(s: Pick<TimerSession, "kind" | "pomodoros">): string {
  if (s.kind === "focus") return "Focus mode";
  return s.pomodoros > 1 ? `Pomodoro × ${s.pomodoros}` : "Pomodoro";
}
