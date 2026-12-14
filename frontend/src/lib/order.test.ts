import { describe, expect, it } from "vitest";
import { greeting, orderRule, orderTasks, pomodoroMinutes, upNextWhy, whyLine } from "./order";

const HIGH = 0.65;
const FATIGUE = 0.85;
const t = (id: string, difficulty: "easy" | "medium" | "hard" | "review") => ({ id, difficulty });

describe("orderRule", () => {
  it("uses the high rule at and above the threshold", () => {
    expect(orderRule(HIGH, HIGH)).toBe("high");
    expect(orderRule(0.9, HIGH)).toBe("high");
  });
  it("uses the low rule under 40%", () => {
    expect(orderRule(0.39, HIGH)).toBe("low");
    expect(orderRule(0.4, HIGH)).toBe("normal");
  });
  it("keeps the normal rule at high load once the deferral is undone", () => {
    expect(orderRule(0.9, HIGH, false)).toBe("normal");
    expect(orderRule(0.2, HIGH, false)).toBe("low");
  });
});

describe("orderTasks", () => {
  const tasks = [t("h", "hard"), t("e", "easy"), t("m", "medium"), t("r", "review")];

  it("puts easy and review first under high load", () => {
    expect(orderTasks(tasks, 0.8, HIGH).map((x) => x.id)).toEqual(["e", "r", "m", "h"]);
  });
  it("puts hard first under low load", () => {
    expect(orderTasks(tasks, 0.2, HIGH).map((x) => x.id)).toEqual(["h", "m", "r", "e"]);
  });
  it("puts medium first with hard close behind otherwise", () => {
    expect(orderTasks(tasks, 0.5, HIGH).map((x) => x.id)).toEqual(["m", "h", "r", "e"]);
  });
  it("keeps hard tasks in place under high load once the deferral is undone", () => {
    // The engine's test_undo_a_task_deferral gives the same order.
    expect(orderTasks(tasks, 0.9, HIGH, false).map((x) => x.id)).toEqual(["m", "h", "r", "e"]);
  });
  it("keeps the student's order within a difficulty", () => {
    const same = [t("a", "hard"), t("b", "hard"), t("c", "hard")];
    expect(orderTasks(same, 0.2, HIGH).map((x) => x.id)).toEqual(["a", "b", "c"]);
  });
  it("does not change the list it was given", () => {
    const copy = [...tasks];
    orderTasks(tasks, 0.8, HIGH);
    expect(tasks).toEqual(copy);
  });
  // The same cases as tests/test_deadlines.py TestOrder, so the app and the engine agree.
  const NOW = 1_800_000_000;
  const DAY = 24 * 3600;
  const d = (id: string, difficulty: "easy" | "medium" | "hard" | "review", due_at?: number) => ({ id, difficulty, due_at });

  it("puts a task due within a day first, even at high load", () => {
    expect(orderTasks([d("easy", "easy"), d("exam", "hard", NOW + 3600)], 0.9, HIGH, true, NOW).map((x) => x.id)).toEqual(["exam", "easy"]);
  });
  it("orders due-soon tasks soonest first and counts overdue ones", () => {
    const list = [d("later", "easy", NOW + 20 * 3600), d("overdue", "hard", NOW - 3600), d("soon", "medium", NOW + 3600)];
    expect(orderTasks(list, 0.2, HIGH, true, NOW).map((x) => x.id)).toEqual(["overdue", "soon", "later"]);
  });
  it("leaves a far deadline to the load order", () => {
    expect(orderTasks([d("easy", "easy"), d("hard", "hard", NOW + 5 * DAY)], 0.9, HIGH, true, NOW).map((x) => x.id)).toEqual(["easy", "hard"]);
  });
  it("puts a dated task before an undated one of the same difficulty", () => {
    const list = [d("plain", "medium"), d("dated", "medium", NOW + 4 * DAY), d("sooner", "medium", NOW + 2 * DAY)];
    expect(orderTasks(list, 0.5, HIGH, true, NOW).map((x) => x.id)).toEqual(["sooner", "dated", "plain"]);
  });
});

describe("pomodoroMinutes", () => {
  it("shortens as load rises", () => {
    expect(pomodoroMinutes(0.3, HIGH, FATIGUE)).toBe(35);
    expect(pomodoroMinutes(0.5, HIGH, FATIGUE)).toBe(25);
    expect(pomodoroMinutes(0.7, HIGH, FATIGUE)).toBe(15);
    expect(pomodoroMinutes(0.9, HIGH, FATIGUE)).toBe(10);
  });
});

describe("whyLine", () => {
  it("explains a missing reading", () => {
    expect(whyLine(25, null, HIGH, FATIGUE)).toBe("25 min because CLR has no reading yet, so it uses your normal length.");
  });
  it("names the band and the load", () => {
    expect(whyLine(15, 0.78, HIGH, FATIGUE)).toBe("15 min because your load is high (78%).");
    expect(whyLine(10, 0.9, HIGH, FATIGUE)).toBe("10 min because your load is showing fatigue (90%).");
  });
  it("flags a rough estimate", () => {
    expect(whyLine(25, 0.5, HIGH, FATIGUE, 0.3)).toMatch(/rough estimate\.$/);
  });
});

describe("upNextWhy for a deadline", () => {
  const NOW = new Date(2027, 0, 13, 9, 0).getTime() / 1000;
  it("says it is due soon whatever the load", () => {
    const due = new Date(2027, 0, 13, 17, 0).getTime() / 1000;
    expect(upNextWhy(0.9, HIGH, 1, true, due, NOW)).toMatch(/^Due today .+, so it goes first whatever your load\.$/);
    expect(upNextWhy(null, HIGH, 1, true, due, NOW)).toMatch(/^Due today/);
  });
  it("says when it is overdue", () => {
    expect(upNextWhy(0.5, HIGH, 1, true, NOW - 60, NOW)).toBe("It is overdue, so it goes first whatever your load.");
  });
  it("falls back to the load when the deadline is far", () => {
    expect(upNextWhy(0.2, HIGH, 1, true, NOW + 5 * 24 * 3600, NOW)).toBe(upNextWhy(0.2, HIGH));
  });
});

describe("upNextWhy", () => {
  it("follows the order rule", () => {
    expect(upNextWhy(0.2, HIGH)).toMatch(/^Load is low \(20%\)/);
    expect(upNextWhy(0.8, HIGH)).toMatch(/^Easy and review work suits a high 80%/);
    expect(upNextWhy(0.5, HIGH)).toMatch(/^Medium work suits a steady 50%/);
  });
  it("works without sources", () => {
    expect(upNextWhy(null, HIGH)).toMatch(/without sources/);
  });
  it("says when the student kept hard tasks in place", () => {
    expect(upNextWhy(0.8, HIGH, 1, false)).toBe("Load is high (80%), but you kept hard tasks in their usual place, so medium work leads.");
    expect(upNextWhy(0.5, HIGH, 1, false)).toMatch(/^Medium work suits a steady 50%/);
  });
});

describe("greeting", () => {
  it("follows the time of day", () => {
    expect(greeting(new Date(2026, 10, 23, 8))).toBe("Good morning");
    expect(greeting(new Date(2026, 10, 23, 13))).toBe("Good afternoon");
    expect(greeting(new Date(2026, 10, 23, 21))).toBe("Good evening");
    expect(greeting(new Date(2026, 10, 23, 3))).toBe("Good evening");
  });
});
