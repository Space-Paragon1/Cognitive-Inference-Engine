import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHECK_IN_INTERVALS, FELT_OPTIONS, INVITE_KEY, INVITE_MAX, checkInDue, intervalLabel, inviteDue, readInvite, thanksLine, writeInvite } from "./checkIn";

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

describe("inviteDue", () => {
  const DAY = 24 * 3600_000;
  const now = 100 * DAY;
  const base = { every: 0, live: true, focusing: false, sample: false, now };
  const seen = (daysAgo: number, dismissedDaysAgo: number | null = null, dismissals = 0) => ({
    firstSeen: now - daysAgo * DAY,
    dismissedAt: dismissedDaysAgo == null ? null : now - dismissedDaysAgo * DAY,
    dismissals,
  });

  it("waits two days after CLR first could invite", () => {
    expect(inviteDue({ ...base, state: seen(1) })).toBe(false);
    expect(inviteDue({ ...base, state: seen(2) })).toBe(true);
    expect(inviteDue({ ...base, state: null })).toBe(false);
  });
  it("never when check-ins are on, during focus, without a live reading or with sample data", () => {
    const state = seen(5);
    expect(inviteDue({ ...base, state, every: 60 })).toBe(false);
    expect(inviteDue({ ...base, state, focusing: true })).toBe(false);
    expect(inviteDue({ ...base, state, live: false })).toBe(false);
    expect(inviteDue({ ...base, state, sample: true })).toBe(false);
  });
  it("asks once more two weeks after Not now, then stops", () => {
    expect(inviteDue({ ...base, state: seen(30, 13, 1) })).toBe(false);
    expect(inviteDue({ ...base, state: seen(30, 14, 1) })).toBe(true);
    expect(inviteDue({ ...base, state: seen(60, 30, INVITE_MAX) })).toBe(false);
  });
});

describe("readInvite / writeInvite", () => {
  beforeEach(() => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("keeps the state, and ignores what it can't read", () => {
    expect(readInvite()).toBeNull();
    writeInvite({ firstSeen: 5, dismissedAt: null, dismissals: 1 });
    expect(readInvite()).toEqual({ firstSeen: 5, dismissedAt: null, dismissals: 1 });
    localStorage.setItem(INVITE_KEY, "not json");
    expect(readInvite()).toBeNull();
  });
});
