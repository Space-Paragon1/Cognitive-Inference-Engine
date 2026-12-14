/* Due dates on tasks (deadlines imported from the LMS, mostly). Mirrors
   engine/router/scheduler.py: a task due within a day, or overdue, goes to the
   top of the queue whatever the load. Times are epoch seconds, as the engine
   sends them. */

export const DUE_SOON_SECONDS = 24 * 3600;

/** Due within a day, or already overdue. */
export function isDueSoon(due: number | null | undefined, now = Date.now() / 1000): boolean {
  return due != null && due <= now + DUE_SOON_SECONDS;
}

export type DueTone = "overdue" | "soon" | "later";

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

function clock(d: Date): string {
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** "Due today 5:00 PM", "Due tomorrow 9:00 AM", "Due Fri 11:59 PM", "Due Dec 28" or "Overdue". */
export function dueLabel(due: number, now = Date.now() / 1000): { text: string; tone: DueTone } {
  const tone: DueTone = due < now ? "overdue" : isDueSoon(due, now) ? "soon" : "later";
  if (tone === "overdue") return { text: "Overdue", tone };
  const at = new Date(due * 1000);
  const today = new Date(now * 1000);
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  const inAWeek = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 6, 23, 59, 59);
  if (sameDay(at, today)) return { text: `Due today ${clock(at)}`, tone };
  if (sameDay(at, tomorrow)) return { text: `Due tomorrow ${clock(at)}`, tone };
  if (at <= inAWeek) return { text: `Due ${at.toLocaleDateString([], { weekday: "short" })} ${clock(at)}`, tone };
  return { text: `Due ${at.toLocaleDateString([], { month: "short", day: "numeric" })}`, tone };
}

/** The full date and time, for the label's tooltip and screen readers. */
export function dueFull(due: number): string {
  return new Date(due * 1000).toLocaleString([], { weekday: "long", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** A task's link, only if it is a web address: never javascript: and the like. */
export function safeLink(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch {
    return null;
  }
}
