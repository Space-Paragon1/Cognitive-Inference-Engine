import { describe, expect, it } from "vitest";
import { DUE_SOON_SECONDS, dueFull, dueLabel, isDueSoon, safeLink } from "./due";

// A Wednesday morning, local time, so the labels don't depend on the machine's zone.
const now = new Date(2027, 0, 13, 9, 0, 0).getTime() / 1000;
const at = (d: number, h: number, m = 0) => new Date(2027, 0, d, h, m).getTime() / 1000;
const clock = (s: number) => new Date(s * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

describe("isDueSoon", () => {
  it("is true within a day and when overdue", () => {
    expect(isDueSoon(now + 3600, now)).toBe(true);
    expect(isDueSoon(now + DUE_SOON_SECONDS, now)).toBe(true);
    expect(isDueSoon(now - 3600, now)).toBe(true);
  });
  it("is false further out and without a date", () => {
    expect(isDueSoon(now + DUE_SOON_SECONDS + 1, now)).toBe(false);
    expect(isDueSoon(null, now)).toBe(false);
    expect(isDueSoon(undefined, now)).toBe(false);
  });
});

describe("dueLabel", () => {
  it("says today, tomorrow, the weekday or the date", () => {
    expect(dueLabel(at(13, 17), now)).toEqual({ text: `Due today ${clock(at(13, 17))}`, tone: "soon" });
    expect(dueLabel(at(14, 8), now)).toEqual({ text: `Due tomorrow ${clock(at(14, 8))}`, tone: "soon" });
    expect(dueLabel(at(14, 23, 59), now).tone).toBe("later");
    const friday = dueLabel(at(15, 23, 59), now);
    expect(friday.text).toBe(`Due ${new Date(2027, 0, 15).toLocaleDateString([], { weekday: "short" })} ${clock(at(15, 23, 59))}`);
    expect(dueLabel(at(28, 12), now).text).toBe(`Due ${new Date(2027, 0, 28).toLocaleDateString([], { month: "short", day: "numeric" })}`);
  });
  it("says overdue once the time has passed", () => {
    expect(dueLabel(now - 60, now)).toEqual({ text: "Overdue", tone: "overdue" });
  });
  it("gives the full date for the tooltip", () => {
    expect(dueFull(at(15, 17))).toContain(new Date(2027, 0, 15).toLocaleDateString([], { weekday: "long" }));
  });
});

describe("safeLink", () => {
  it("keeps web addresses", () => {
    expect(safeLink("https://school.instructure.com/courses/1/assignments/2")).toBe("https://school.instructure.com/courses/1/assignments/2");
    expect(safeLink("http://moodle.example.edu/mod/assign/view.php?id=3")).toBe("http://moodle.example.edu/mod/assign/view.php?id=3");
  });
  it("drops anything else", () => {
    expect(safeLink("javascript:alert(1)")).toBeNull();
    expect(safeLink("data:text/html,hi")).toBeNull();
    expect(safeLink("/relative")).toBeNull();
    expect(safeLink("")).toBeNull();
    expect(safeLink(null)).toBeNull();
  });
});
