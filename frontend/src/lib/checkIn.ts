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

// ── The invitation ─────────────────────────────────────────────────────────
// Students who left check-ins off are asked once, on Now, whether CLR may ask
// how loaded they feel: their answers are what the estimator is retrained on.
// Not on day one (onboarding just offered it), never during focus or without a
// live reading, and after "Not now" only once more, two weeks later.

/** Where the invitation's state is kept on this device. */
export const INVITE_KEY = "clr_check_in_invite";
/** How long after CLR first could invite before it does. */
export const INVITE_AFTER_MS = 2 * 24 * 3600_000;
/** How long after "Not now" before it invites again. */
export const INVITE_AGAIN_MS = 14 * 24 * 3600_000;
/** It stops after this many "Not now"s (or once accepted). */
export const INVITE_MAX = 2;
/** How often the app asks when the invitation is accepted, in minutes. */
export const INVITE_EVERY: CheckInInterval = 60;

export interface InviteState {
  /** When CLR first could have invited (check-ins off), epoch ms. */
  firstSeen: number;
  /** The last "Not now", epoch ms; null if never. */
  dismissedAt: number | null;
  /** "Not now"s so far; INVITE_MAX once accepted. */
  dismissals: number;
}

export interface InviteInput {
  every: number;
  live: boolean;
  focusing: boolean;
  sample: boolean;
  state: InviteState | null;
  now: number;
}

/** Whether to show the invitation now. */
export function inviteDue({ every, live, focusing, sample, state, now }: InviteInput): boolean {
  if (every || !live || focusing || sample || !state) return false;
  if (state.dismissals >= INVITE_MAX) return false;
  if (now - state.firstSeen < INVITE_AFTER_MS) return false;
  return state.dismissedAt == null || now - state.dismissedAt >= INVITE_AGAIN_MS;
}

export function readInvite(): InviteState | null {
  try {
    const v = JSON.parse(localStorage.getItem(INVITE_KEY) ?? "null") as Partial<InviteState> | null;
    if (!v || typeof v.firstSeen !== "number") return null;
    return { firstSeen: v.firstSeen, dismissedAt: typeof v.dismissedAt === "number" ? v.dismissedAt : null, dismissals: Number(v.dismissals) || 0 };
  } catch {
    return null;
  }
}

export function writeInvite(state: InviteState): void {
  try {
    localStorage.setItem(INVITE_KEY, JSON.stringify(state));
  } catch {
    /* storage blocked: it may invite again next visit */
  }
}
