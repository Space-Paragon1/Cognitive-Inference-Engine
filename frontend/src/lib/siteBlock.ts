/* Long site blocks: sites kept away for days or months ("Block sites for longer"
   on Focus). The engine holds the block; the browser extension covers the sites
   until it ends. These work out when a block ends and how to say it. */

import { clock } from "./format";

export type BlockLength = "day" | "week" | "month" | "3months" | "date";

export const BLOCK_LENGTHS: { value: BlockLength; label: string }[] = [
  { value: "day", label: "1 day" },
  { value: "week", label: "1 week" },
  { value: "month", label: "1 month" },
  { value: "3months", label: "3 months" },
  { value: "date", label: "Until…" },
];

const DAY_MS = 24 * 60 * 60 * 1000;
/** The engine allows a block of 1 hour to 366 days; a chosen date is up to a year away. */
export const MAX_BLOCK_DAYS = 365;

/** "2027-03-16" for a date input, in local time. */
export function dateInput(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** The same day `n` months on, or the month's last day if it's shorter (31 Jan + 1 month = 28 Feb). */
export function addMonths(d: Date, n: number): Date {
  const out = new Date(d);
  const day = d.getDate();
  out.setDate(1);
  out.setMonth(out.getMonth() + n);
  const last = new Date(out.getFullYear(), out.getMonth() + 1, 0).getDate();
  out.setDate(Math.min(day, last));
  return out;
}

/** The earliest and latest dates "Until…" accepts: tomorrow, and a year from today. */
export function dateRange(now: Date): { min: string; max: string } {
  const min = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const max = new Date(now.getFullYear(), now.getMonth(), now.getDate() + MAX_BLOCK_DAYS);
  return { min: dateInput(min), max: dateInput(max) };
}

/**
 * When a block of this length ends (epoch ms), or null for a date that can't be
 * used. A chosen date blocks through the end of that day.
 */
export function blockEnd(length: BlockLength, now: Date, date = ""): number | null {
  switch (length) {
    case "day":
      return now.getTime() + DAY_MS;
    case "week":
      return now.getTime() + 7 * DAY_MS;
    case "month":
      return addMonths(now, 1).getTime();
    case "3months":
      return addMonths(now, 3).getTime();
    case "date": {
      const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
      if (!m) return null;
      const { min, max } = dateRange(now);
      if (date < min || date > max) return null;
      // Midnight at the end of the chosen day.
      return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + 1).getTime();
    }
  }
}

/** "16 March", with the year when it isn't this year's. */
export function dayText(ms: number, now = Date.now()): string {
  const d = new Date(ms);
  const month = d.toLocaleDateString("en-GB", { month: "long" });
  const year = d.getFullYear() !== new Date(now).getFullYear() ? ` ${d.getFullYear()}` : "";
  return `${d.getDate()} ${month}${year}`;
}

/** When the block ends: "today at 9:40 pm", "tomorrow at 9:40 pm", "16 March", or
 *  "the end of 16 March" for one that ends at midnight (a chosen date). */
export function untilText(untilMs: number, now = Date.now()): string {
  const end = new Date(untilMs);
  const today = new Date(now);
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(end) - startOf(today)) / DAY_MS);
  const midnight = end.getHours() === 0 && end.getMinutes() === 0;
  if (midnight) return `the end of ${dayText(untilMs - 1, now)}`;
  if (days === 0) return `today at ${clock(untilMs)}`;
  if (days === 1) return `tomorrow at ${clock(untilMs)}`;
  return dayText(untilMs, now);
}

/** "89 days to go", "5 hours to go", "20 minutes to go". */
export function leftText(ms: number): string {
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"} to go`;
  if (ms >= DAY_MS) return plural(Math.ceil(ms / DAY_MS), "day");
  if (ms >= 60 * 60 * 1000) return plural(Math.ceil(ms / (60 * 60 * 1000)), "hour");
  return plural(Math.max(1, Math.ceil(ms / 60000)), "minute");
}

/** "instagram.com", "instagram.com and tiktok.com", or "instagram.com and 2 more". */
export function sitesText(sites: string[]): string {
  if (sites.length <= 2) return sites.join(" and ");
  return `${sites[0]} and ${sites.length - 1} more`;
}
