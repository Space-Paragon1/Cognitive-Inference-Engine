import { describe, expect, it } from "vitest";
import { tweenAt } from "./useTween";

describe("tweenAt", () => {
  it("runs from the start value to the target", () => {
    expect(tweenAt(0.2, 0.6, 1000, 1000, 600)).toEqual({ value: 0.2, done: false });
    expect(tweenAt(0.2, 0.6, 1000, 1600, 600)).toEqual({ value: 0.6, done: true });
    const mid = tweenAt(0.2, 0.6, 1000, 1300, 600).value;
    expect(mid).toBeGreaterThan(0.4); // ease-out: past halfway at half time
    expect(mid).toBeLessThan(0.6);
  });
  it("holds at the start when a frame's time is before the tween began", () => {
    // requestAnimationFrame passes when the frame began, which can be before
    // performance.now() at the start. Unclamped, -2 s of progress gave -255%.
    expect(tweenAt(0, 0.63, 5000, 4990, 600)).toEqual({ value: 0, done: false });
    expect(tweenAt(0, 0.63, 5000, 3000, 600)).toEqual({ value: 0, done: false });
  });
  it("stops at the target when a frame comes late", () => {
    expect(tweenAt(0.9, 0.3, 0, 10_000, 600)).toEqual({ value: 0.3, done: true });
  });
});
