import { describe, expect, it } from "vitest";
import { passLine } from "./passes";

describe("passLine", () => {
  it("offers the passes before any is used", () => {
    expect(passLine({ passes_used: 0 })).toBe("You can let yourself through for 5 minutes, 3 times this session.");
  });

  it("counts the ones used", () => {
    expect(passLine({ passes_used: 1 })).toBe("1 of 3 passes used this session. Each lets a site through for 5 minutes.");
    expect(passLine({ passes_used: 2 })).toMatch(/^2 of 3 passes used/);
  });

  it("says when they're all used", () => {
    expect(passLine({ passes_used: 3 })).toBe("All 3 passes used this session.");
    expect(passLine({ passes_used: 5 })).toBe("All 3 passes used this session.");
  });

  it("keeps the general hint for an engine that doesn't count passes", () => {
    expect(passLine({})).toBe("You can always let yourself through for 5 minutes.");
  });
});
