import { describe, expect, it } from "vitest";
import { accountMissesOnboarded, onboardingDue } from "./onboarding";
import type { AuthUser } from "../types";

const NOW = Date.UTC(2026, 11, 7, 12);
const HOUR = 3600;
const user = (over: Partial<AuthUser> = {}): AuthUser => ({
  id: 7,
  email: "sam@uni.edu",
  created_at: NOW / 1000 - HOUR,
  onboarded_at: null,
  ...over,
});

describe("onboardingDue", () => {
  it("shows it to a new account that hasn't finished it", () => {
    expect(onboardingDue(user(), [], NOW)).toBe(true);
  });

  it("skips it once it's finished on any device", () => {
    expect(onboardingDue(user({ onboarded_at: NOW / 1000 - 60 }), [], NOW)).toBe(false);
  });

  it("skips it when this device finished it, even if the account wasn't told", () => {
    expect(onboardingDue(user(), [7], NOW)).toBe(false);
    expect(onboardingDue(user(), [8], NOW)).toBe(true);
  });

  it("never shows it to accounts over a day old", () => {
    expect(onboardingDue(user({ created_at: NOW / 1000 - 25 * HOUR }), [], NOW)).toBe(false);
  });

  it("treats an engine that doesn't send the flag as not finished", () => {
    const { onboarded_at: _, ...older } = user();
    expect(onboardingDue(older, [], NOW)).toBe(true);
  });
});

describe("accountMissesOnboarded", () => {
  it("is true when only this device knows", () => {
    expect(accountMissesOnboarded(user(), [7])).toBe(true);
  });

  it("is false once the account has it, or when this device hasn't finished it", () => {
    expect(accountMissesOnboarded(user({ onboarded_at: 1 }), [7])).toBe(false);
    expect(accountMissesOnboarded(user(), [])).toBe(false);
  });
});
