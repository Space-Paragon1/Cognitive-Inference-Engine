import { describe, expect, it } from "vitest";
import { CHECK_IN_INTERVALS, FELT_OPTIONS, checkInDue, intervalLabel, thanksLine } from "./checkIn";

const MIN = 60_000;
const base = { every: 60, lastAt: null, snoozedAt: null, now: 10 * 60 * MIN, live: true, focusing: false };

describe("checkInDue", () => {
  it("asks when it is on, there is a reading and nothing recent", () => {
    expect(checkInDue(base)).toBe(true);
  });
  it("never asks when it is off, without a reading or during focus", () => {
    expect(checkInDue({ ...base, every: 0 })).toBe(false);
    expect(checkInDue({ ...base, live: false })).toBe(false);
    expect(checkInDue({ ...base, focusing: true })).toBe(false);
  });
  it("waits the interval after the last check-in, from any device", () => {
    expect(checkInDue({ ...base, lastAt: base.now - 59 * MIN })).toBe(false);
    expect(checkInDue({ ...base, lastAt: base.now - 60 * MIN })).toBe(true);
  });
  it("waits the interval after Not now too", () => {
    expect(checkInDue({ ...base, lastAt: base.now - 300 * MIN, snoozedAt: base.now - 10 * MIN })).toBe(false);
    expect(checkInDue({ ...base, every: 30, snoozedAt: base.now - 31 * MIN })).toBe(true);
  });
});

describe("labels", () => {
  it("has five answers, light to overloaded", () => {
    expect(FELT_OPTIONS.map((o) => o.value)).toEqual([1, 2, 3, 4, 5]);
    expect(FELT_OPTIONS[0].label).toBe("Very light");
    expect(FELT_OPTIONS[4].label).toBe("Overloaded");
  });
  it("names the intervals the engine accepts", () => {
    expect(CHECK_IN_INTERVALS.map(intervalLabel)).toEqual(["Off", "30 min", "1 h", "2 h"]);
  });
  it("says what CLR read once the student has answered", () => {
    expect(thanksLine(0.634)).toBe("CLR read 63% then. Your answer helps it learn how you work.");
    expect(thanksLine(null)).toMatch(/no reading/);
  });
});
