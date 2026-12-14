/* "How loaded do you feel?" check-ins. The answer is kept by the engine next to
   what CLR estimated at that moment, as a label for retraining its estimator
   (engine/db/check_ins.py). The app asks only if the student turned it on in
   Settings, never during focus, and never without a live reading. */

export type Felt = 1 | 2 | 3 | 4 | 5;

export const FELT_OPTIONS: { value: Felt; label: string }[] = [
  { value: 1, label: "Very light" },
  { value: 2, label: "Light" },
  { value: 3, label: "Steady" },
  { value: 4, label: "Heavy" },
  { value: 5, label: "Overloaded" },
];

/** How often the app may ask, in minutes (0: it doesn't). The engine takes only these. */
export const CHECK_IN_INTERVALS = [0, 30, 60, 120] as const;
export type CheckInInterval = (typeof CHECK_IN_INTERVALS)[number];

export function intervalLabel(minutes: number): string {
  if (minutes === 0) return "Off";
  return minutes < 60 ? `${minutes} min` : minutes === 60 ? "1 h" : `${minutes / 60} h`;
}

/** "Does this feel right?" on Now: focus goes back to it when the question closes. */
export const CHECK_IN_LINK_ID = "check-in-link";

/** Where "Not now" is remembered on this device (epoch ms). */
export const SNOOZE_KEY = "clr_check_in_snoozed_at";

export interface DueInput {
  /** settings.check_in_every_minutes */
  every: number;
  /** The newest check-in (epoch ms), from any device; null if none. */
  lastAt: number | null;
  /** When "Not now" was last chosen here (epoch ms); null if never. */
  snoozedAt: number | null;
  now: number;
  /** There's a live reading to label. */
  live: boolean;
  /** Focus mode or a Pomodoro focus phase is running: don't interrupt. */
  focusing: boolean;
}

/** Whether the app should ask now. */
export function checkInDue({ every, lastAt, snoozedAt, now, live, focusing }: DueInput): boolean {
  if (!every || !live || focusing) return false;
  const since = Math.max(lastAt ?? 0, snoozedAt ?? 0);
  return now - since >= every * 60_000;
}

/** The toast after answering: what CLR read at that moment, now that it can't sway the answer. */
export function thanksLine(loadScore: number | null | undefined): string {
  if (loadScore == null) return "CLR had no reading just then, so only your answer was kept.";
  return `CLR read ${Math.round(loadScore * 100)}% then. Your answer helps it learn how you work.`;
}
