import type { FocusState } from "../types";

/** Passes per focus session; each lets one blocked site through for 5 minutes. */
export const MAX_PASSES = 3;

/** The tab-blocking hint during a session: how many of its passes are used.
 * The engine counts them, so the browser and the app agree. */
export function passLine(f: Pick<FocusState, "passes_used">): string {
  if (f.passes_used == null) return "You can always let yourself through for 5 minutes."; // older engine
  const used = Math.min(f.passes_used, MAX_PASSES);
  if (used === 0) return `You can let yourself through for 5 minutes, ${MAX_PASSES} times this session.`;
  if (used >= MAX_PASSES) return `All ${MAX_PASSES} passes used this session.`;
  return `${used} of ${MAX_PASSES} passes used this session. Each lets a site through for 5 minutes.`;
}
