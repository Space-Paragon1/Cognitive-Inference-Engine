import { describe, expect, it } from "vitest";
import type { PomodoroState } from "../types";
import { phaseEndNotice } from "./phaseEnd";

const NOW = 1_800_000_000_000;

function pomo(over: Partial<PomodoroState>): PomodoroState {
  return {
    phase: "work",
    elapsed_seconds: 0,
    remaining_seconds: 1500,
    sessions_completed: 0,
    duration_seconds: 1500,
    paused: false,
    ...over,
  };
}

describe("phaseEndNotice", () => {
  it("is due when the time left runs out", () => {
    expect(phaseEndNotice(pomo({}), 90.4, NOW)?.at).toBe(NOW + 90_400);
  });

  it("announces the break after a focus session, by its number", () => {
    expect(phaseEndNotice(pomo({ sessions_completed: 0 }), 60, NOW)).toMatchObject({
      title: "Break time",
      body: "Focus session 1 is done. Your short break has started.",
    });
  });

  it("says the break is long after every fourth session", () => {
    expect(phaseEndNotice(pomo({ sessions_completed: 3 }), 60, NOW)?.body).toBe(
      "Focus session 4 is done. Your long break has started."
    );
    expect(phaseEndNotice(pomo({ sessions_completed: 4 }), 60, NOW)?.body).toContain("short break");
  });

  it("says the next focus session starts when a Pomodoro break ends", () => {
    for (const phase of ["short_break", "long_break"] as const) {
      expect(phaseEndNotice(pomo({ phase }), 60, NOW)).toMatchObject({
        title: "Break is over",
        body: "Your next focus session has started.",
      });
    }
  });

  it("sends the student back to work gently after a standalone break", () => {
    expect(phaseEndNotice(pomo({ phase: "short_break", standalone: true }), 60, NOW)?.body).toBe(
      "Pick up where you left off when you're ready."
    );
  });

  it("has nothing to say when nothing will end on its own", () => {
    expect(phaseEndNotice(null, 60, NOW)).toBeNull();
    expect(phaseEndNotice(pomo({ phase: "idle" }), 60, NOW)).toBeNull();
    expect(phaseEndNotice(pomo({ paused: true }), 60, NOW)).toBeNull();
    expect(phaseEndNotice(pomo({}), 0, NOW)).toBeNull();
    expect(phaseEndNotice(pomo({}), Number.NaN, NOW)).toBeNull();
  });
});
