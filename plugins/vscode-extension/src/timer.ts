/**
 * The Pomodoro clock in the status bar, from GET /actions/pomodoro (which accepts
 * this editor's device token). No vscode imports, so
 * plugins/scripts/check-statusbar.mjs can run it in CI.
 */

/** The parts of the engine's Pomodoro state the status bar uses. */
export interface PomodoroState {
  phase: string;
  remaining_seconds: number;
  paused?: boolean;
}

export interface Timer {
  /** "work", "short_break" or "long_break". */
  phase: string;
  /** When the phase ends (ms); for a paused phase, when it would end if resumed now. */
  endsAt: number;
  paused: boolean;
  /** Seconds left when it was paused. */
  pausedLeft: number;
}

/** The timer to show, or null when it is idle. */
export function timerFrom(state: PomodoroState | null, now: number): Timer | null {
  if (!state || state.phase === "idle") return null;
  const left = Math.max(0, state.remaining_seconds);
  return { phase: state.phase, endsAt: now + left * 1000, paused: Boolean(state.paused), pausedLeft: Math.round(left) };
}

/** Seconds left now. A paused timer doesn't count down. */
export function secondsLeft(timer: Timer, now: number): number {
  return timer.paused ? timer.pausedLeft : Math.max(0, Math.round((timer.endsAt - now) / 1000));
}

/** "11:24", "4:59 break" or "11:24 paused", and the same for screen readers. */
export function clockText(timer: Timer, now: number): { text: string; spoken: string } {
  const left = secondsLeft(timer, now);
  const time = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  const mins = Math.max(1, Math.ceil(left / 60));
  const minutes = `${mins} minute${mins === 1 ? "" : "s"}`;
  const work = timer.phase === "work";
  if (timer.paused) {
    return { text: `${time} paused`, spoken: `${work ? "Pomodoro" : "break"} paused, ${minutes} left` };
  }
  return work
    ? { text: time, spoken: `Pomodoro, ${minutes} left` }
    : { text: `${time} break`, spoken: `break, ${minutes} left` };
}

/**
 * When to read the timer again (ms): the usual interval, or just after the
 * running phase ends, so the next phase shows without a wait.
 */
export function nextReadIn(timer: Timer | null, now: number, usual: number): number {
  if (!timer || timer.paused) return usual;
  return Math.max(1000, Math.min(usual, timer.endsAt - now + 500));
}
