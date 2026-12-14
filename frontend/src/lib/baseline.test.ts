import { describe, expect, it } from "vitest";
import type { Baseline } from "../types";
import { learningText, suggestionDiffers, usualRange, usualText, vsUsual } from "./baseline";

const ready: Baseline = {
  ready: true,
  window_days: 14,
  minutes: 640,
  days: 9,
  needed_minutes: 120,
  needed_days: 3,
  low: 0.384,
  usual: 0.45,
  high: 0.521,
  p90: 0.62,
  suggested_thresholds: { high_load_threshold: 0.6, fatigue_threshold: 0.7 },
};
const learning: Baseline = { ...ready, ready: false, minutes: 45, days: 1, low: null, usual: null, high: null, p90: null, suggested_thresholds: null };

describe("baseline", () => {
  it("compares a reading with the middle half of the student's minutes", () => {
    expect(vsUsual(0.6, ready)).toBe("above");
    expect(vsUsual(0.45, ready)).toBe("usual");
    expect(vsUsual(0.521, ready)).toBe("usual");
    expect(vsUsual(0.2, ready)).toBe("below");
  });
  it("says nothing until it's ready or without a reading", () => {
    expect(vsUsual(0.6, learning)).toBeNull();
    expect(vsUsual(null, ready)).toBeNull();
    expect(usualRange(learning)).toBeNull();
    expect(usualRange(null)).toBeNull();
  });
  it("words the range and the progress", () => {
    expect(usualText(ready)).toBe("Usually 38–52%");
    expect(usualText({ ...ready, low: 0.451, high: 0.449 })).toBe("Usually 45%");
    expect(learningText(learning)).toBe("Learning your usual load: 45 of 120 min, 1 of 3 days");
    expect(learningText({ ...learning, minutes: 500, days: 2 })).toBe("Learning your usual load: 120 of 120 min, 2 of 3 days");
  });
  it("offers the suggestion only when it changes something", () => {
    expect(suggestionDiffers(ready, { high: 0.75, fatigue: 0.85 })).toBe(true);
    expect(suggestionDiffers(ready, { high: 0.6, fatigue: 0.7 })).toBe(false);
    expect(suggestionDiffers(learning, { high: 0.75, fatigue: 0.85 })).toBe(false);
  });
});
