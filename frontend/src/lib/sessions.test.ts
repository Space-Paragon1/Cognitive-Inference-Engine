import { describe, expect, it } from "vitest";
import { sessionType } from "./sessions";

describe("sessionType", () => {
  it("names focus-mode sessions", () => {
    expect(sessionType({ kind: "focus", pomodoros: 0 })).toBe("Focus mode");
  });

  it("counts a run's Pomodoros once there is more than one", () => {
    expect(sessionType({ kind: "pomodoro", pomodoros: 0 })).toBe("Pomodoro");
    expect(sessionType({ kind: "pomodoro", pomodoros: 1 })).toBe("Pomodoro");
    expect(sessionType({ kind: "pomodoro", pomodoros: 3 })).toBe("Pomodoro × 3");
  });
});
