/* The personal baseline: what load is usual for this student (engine/telemetry/baseline.py). */
import type { Baseline } from "../types";

export type VsUsual = "above" | "usual" | "below";

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** The middle half of the student's minutes, for the gauge band; null until ready. */
export function usualRange(b: Baseline | null | undefined): { low: number; high: number } | null {
  if (!b?.ready || b.low == null || b.high == null) return null;
  return { low: b.low, high: b.high };
}

/** How a reading compares with the student's middle half. */
export function vsUsual(load: number | null | undefined, b: Baseline | null | undefined): VsUsual | null {
  const r = usualRange(b);
  if (load == null || !r) return null;
  if (load > r.high) return "above";
  if (load < r.low) return "below";
  return "usual";
}

export const VS_USUAL_LABEL: Record<VsUsual, string> = {
  above: "Higher than usual for you",
  usual: "Usual for you",
  below: "Lower than usual for you",
};

/** "Usually 38–52%" (the same both ends: "Usually 45%"). */
export function usualText(b: Baseline): string {
  const r = usualRange(b);
  if (!r) return "";
  const lo = Math.round(r.low * 100);
  const hi = Math.round(r.high * 100);
  return lo === hi ? `Usually ${lo}%` : `Usually ${lo}–${hi}%`;
}

/** Before it's ready: how far CLR has got. */
export function learningText(b: Baseline): string {
  const mins = Math.min(b.minutes, b.needed_minutes);
  const days = Math.min(b.days, b.needed_days);
  return `Learning your usual load: ${mins} of ${b.needed_minutes} min, ${days} of ${b.needed_days} days`;
}

/** The suggested thresholds differ from the student's own. */
export function suggestionDiffers(b: Baseline | null | undefined, current: { high: number; fatigue: number }): boolean {
  const s = b?.suggested_thresholds;
  if (!s) return false;
  return Math.abs(s.high_load_threshold - current.high) > 0.004 || Math.abs(s.fatigue_threshold - current.fatigue) > 0.004;
}

export { pct as baselinePct };
