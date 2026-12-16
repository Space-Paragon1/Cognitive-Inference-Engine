import { describe, expect, it } from "vitest";
import { addMonths, blockEnd, dateRange, leftText, sitesText, untilText } from "./siteBlock";

const at = (y: number, mo: number, d: number, h = 15, mi = 40) => new Date(y, mo - 1, d, h, mi);
const DAY = 24 * 60 * 60 * 1000;

describe("blockEnd", () => {
  const now = at(2026, 12, 16);
  it("adds days and weeks", () => {
    expect(blockEnd("day", now)).toBe(now.getTime() + DAY);
    expect(blockEnd("week", now)).toBe(now.getTime() + 7 * DAY);
  });
  it("adds calendar months, same time of day", () => {
    expect(new Date(blockEnd("month", now)!)).toEqual(at(2027, 1, 16));
    expect(new Date(blockEnd("3months", now)!)).toEqual(at(2027, 3, 16));
  });
  it("blocks through the end of a chosen day", () => {
    expect(new Date(blockEnd("date", now, "2027-03-16")!)).toEqual(new Date(2027, 2, 17));
  });
  it("refuses a day that is today, past, over a year away or not a date", () => {
    expect(blockEnd("date", now, "2026-12-16")).toBeNull();
    expect(blockEnd("date", now, "2026-11-01")).toBeNull();
    expect(blockEnd("date", now, "2027-12-17")).toBeNull();
    expect(blockEnd("date", now, "")).toBeNull();
    expect(blockEnd("date", now, "2027-12-16")).not.toBeNull();
  });
});

describe("addMonths", () => {
  it("keeps to the month's last day", () => {
    expect(addMonths(at(2027, 1, 31), 1)).toEqual(at(2027, 2, 28));
    expect(addMonths(at(2026, 11, 30), 3)).toEqual(at(2027, 2, 28));
  });
});

describe("dateRange", () => {
  it("is tomorrow to a year from today", () => {
    expect(dateRange(at(2026, 12, 16))).toEqual({ min: "2026-12-17", max: "2027-12-16" });
  });
});

describe("untilText", () => {
  const now = at(2026, 12, 16, 9, 0).getTime();
  it("says today or tomorrow with the time", () => {
    expect(untilText(at(2026, 12, 16, 21, 40).getTime(), now)).toBe("today at 9:40 pm");
    expect(untilText(at(2026, 12, 17, 21, 40).getTime(), now)).toBe("tomorrow at 9:40 pm");
  });
  it("says the date, with a year when it isn't this one", () => {
    expect(untilText(at(2026, 12, 30).getTime(), now)).toBe("30 December");
    expect(untilText(at(2027, 3, 16).getTime(), now)).toBe("16 March 2027");
  });
  it("says a chosen day's end", () => {
    expect(untilText(new Date(2027, 2, 17).getTime(), now)).toBe("the end of 16 March 2027");
  });
});

describe("leftText and sitesText", () => {
  it("counts down in days, then hours, then minutes", () => {
    expect(leftText(89.2 * DAY)).toBe("90 days to go");
    expect(leftText(DAY)).toBe("1 day to go");
    expect(leftText(5 * 60 * 60 * 1000 - 1)).toBe("5 hours to go");
    expect(leftText(30 * 1000)).toBe("1 minute to go");
  });
  it("names one or two sites, then counts", () => {
    expect(sitesText(["instagram.com"])).toBe("instagram.com");
    expect(sitesText(["instagram.com", "tiktok.com"])).toBe("instagram.com and tiktok.com");
    expect(sitesText(["a.com", "b.com", "c.com"])).toBe("a.com and 2 more");
  });
});
