/* Load-aware task order, mirroring engine/router/scheduler.py so the UI and the
   engine agree: at or above the high-load threshold easy and review come first;
   under 40% hard comes first; otherwise medium first with hard close behind.
   Whatever the load, a task due within a day (or overdue) goes first, soonest
   first, and a dated task goes before an undated one of the same difficulty. */
import type { Task } from "../types";
import type { Difficulty } from "../types/ui";
import { dueLabel, isDueSoon } from "./due";

export type OrderRule = "high" | "normal" | "low";

/** ``deferHard`` is false while the student has undone "Hard tasks deferred":
 * high load then keeps the normal order, as the engine does. */
export function orderRule(load: number, high: number, deferHard = true): OrderRule {
  if (load >= high) return deferHard ? "high" : "normal";
  if (load < 0.4) return "low";
  return "normal";
}

const RANK: Record<OrderRule, Record<Difficulty, number>> = {
  high: { easy: 0, review: 1, medium: 2, hard: 3 },
  normal: { medium: 0, hard: 1, review: 2, easy: 3 },
  low: { hard: 0, medium: 1, review: 2, easy: 3 },
};

/** Stable sort: due within a day first (soonest first), then by the rule for this load. */
export function orderTasks<T extends Pick<Task, "difficulty" | "due_at">>(
  tasks: T[],
  load: number,
  high: number,
  deferHard = true,
  now = Date.now() / 1000,
): T[] {
  const rank = RANK[orderRule(load, high, deferHard)];
  const key = (t: T): [number, number, number] => {
    const due = t.due_at ?? Infinity;
    return isDueSoon(t.due_at, now) ? [0, due, 0] : [1, rank[t.difficulty], due];
  };
  return tasks
    .map((t, i) => ({ t, i, k: key(t) }))
    .sort((a, b) => a.k[0] - b.k[0] || a.k[1] - b.k[1] || (a.k[2] === b.k[2] ? 0 : a.k[2] < b.k[2] ? -1 : 1) || a.i - b.i)
    .map((x) => x.t);
}

/** "How the order works" lines from voice.md. */
export const RULE_COPY: Record<OrderRule, string> = {
  high: "Easy and review first",
  normal: "Medium first, hard close behind",
  low: "Hard first, while you are fresh",
};

/** Pomodoro length from load, mirroring scheduler.suggest_pomodoro_duration. */
export function pomodoroMinutes(load: number, high: number, fatigue: number): number {
  if (load >= fatigue) return 10;
  if (load >= high) return 15;
  if (load >= 0.45) return 25;
  return 35;
}

/** The why line: "15 min because your load is high (78%)." */
export function whyLine(minutes: number, load: number | null, high: number, fatigue: number, confidence = 1): string {
  if (load == null) return `${minutes} min because CLR has no reading yet, so it uses your normal length.`;
  const v = Math.round(load * 100);
  const band =
    load >= fatigue ? "showing fatigue" : load >= high ? "high" : load < 0.45 ? "low" : "in your normal range";
  const rough = confidence < 0.5 ? " This is a rough estimate." : "";
  return `${minutes} min because your load is ${band} (${v}%).${rough}`;
}

/** The line under Up next: why this task comes first right now. ``due`` is the
 * task's due time: one due within a day leads whatever the load. */
export function upNextWhy(
  load: number | null,
  high: number,
  confidence = 1,
  deferHard = true,
  due: number | null = null,
  now = Date.now() / 1000,
): string {
  if (due != null && isDueSoon(due, now)) {
    const { text, tone } = dueLabel(due, now);
    return tone === "overdue"
      ? "It is overdue, so it goes first whatever your load."
      : `${text}, so it goes first whatever your load.`;
  }
  if (load == null) return "Tasks still work without sources. They reorder once CLR can read your load.";
  const v = `${Math.round(load * 100)}%`;
  const rough = confidence < 0.5 ? " The order may shift as CLR learns how you work today." : "";
  if (load >= high && !deferHard) return `Load is high (${v}), but you kept hard tasks in their usual place, so medium work leads.${rough}`;
  switch (orderRule(load, high)) {
    case "high":
      return `Easy and review work suits a high ${v}. Hard tasks wait until your load settles.${rough}`;
    case "low":
      return `Load is low (${v}), so hard work goes first while you are fresh.${rough}`;
    default:
      return `Medium work suits a steady ${v}. Hard tasks stay on deck for a lower-load window.${rough}`;
  }
}

/** "Good morning" / "Good afternoon" / "Good evening". */
export function greeting(d = new Date()): string {
  const h = d.getHours();
  if (h >= 5 && h < 12) return "Good morning";
  if (h >= 12 && h < 17) return "Good afternoon";
  return "Good evening";
}
