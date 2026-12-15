import { describe, expect, it } from "vitest";
import type { ActiveActions, Baseline, CognitiveState, DailyStats, SessionSummary, Task, TimelineEntry } from "../types";
import { STORY_SECONDS, sampleAnswer, sampleState, sampleTaskQueue, storyAt } from "./sampleData";

// A fixed moment at the start of the story's loop.
const T0 = Math.floor(1_765_800_000 / STORY_SECONDS) * STORY_SECONDS;

const task = (id: string, difficulty: Task["difficulty"], extra: Partial<Task> = {}): Task => ({
  id,
  title: id,
  difficulty,
  estimated_minutes: 30,
  tags: [],
  ...extra,
});

describe("the sample study session", () => {
  it("goes through every context, with load rising into fatigue and falling in the break", () => {
    const seen = new Map<string, number[]>();
    for (let t = T0; t < T0 + STORY_SECONDS; t += 5) {
      const { beat, load } = storyAt(t);
      seen.set(beat.context, [...(seen.get(beat.context) ?? []), load]);
    }
    expect([...seen.keys()].sort()).toEqual(["deep_focus", "fatigue", "recovering", "shallow_work", "stuck"]);
    const late = (c: string) => seen.get(c)!.slice(-3);
    expect(Math.min(...late("fatigue"))).toBeGreaterThan(0.8);
    expect(Math.max(...late("recovering"))).toBeLessThan(0.4);
  });

  it("repeats, tied to the clock, and keeps load in range", () => {
    expect(storyAt(T0 + 100).load).toBeCloseTo(storyAt(T0 + 100 + STORY_SECONDS).load, 1);
    for (let t = T0; t < T0 + STORY_SECONDS; t += 7) {
      const { load } = storyAt(t);
      expect(load).toBeGreaterThan(0);
      expect(load).toBeLessThan(1);
    }
  });

  it("moves smoothly between parts: no jump bigger than the wobble", () => {
    for (let t = T0; t < T0 + STORY_SECONDS; t += 2) {
      expect(Math.abs(storyAt(t + 2).load - storyAt(t).load)).toBeLessThan(0.05);
    }
  });

  it("reads like the engine's state, with sources sending", () => {
    const s = sampleState(T0 + 10);
    expect(s.active).toBe(true);
    expect(Object.keys(s.sources ?? {})).toEqual(["browser", "ide"]);
    const b = s.breakdown;
    expect(b.intrinsic + b.extraneous + b.germane).toBeCloseTo(s.load_score, 5);
  });
});

describe("sampleAnswer: the requests it answers", () => {
  const now = T0 + 400;

  it("answers live state and the last five minutes", () => {
    expect((sampleAnswer("/state", now) as CognitiveState).load_score).toBe(sampleState(now).load_score);
    const h = sampleAnswer("/timeline/load-history?window_s=300", now) as { scores: number[]; count: number };
    expect(h.count).toBe(150);
    expect(h.scores).toHaveLength(150);
    expect(h.scores[h.scores.length - 1]).toBeCloseTo(sampleState(now).load_score, 5);
  });

  it("has a week of sessions ending in the one running now", () => {
    const all = sampleAnswer("/timeline/sessions", now) as SessionSummary[];
    expect(all.length).toBeGreaterThan(5);
    const last = all[all.length - 1];
    expect(last.end_ts).toBe(now);
    expect(all.every((s) => s.end_ts <= now)).toBe(true);
    const since = now - 2 * 3600;
    const recent = sampleAnswer(`/timeline/sessions?since=${since}`, now) as SessionSummary[];
    expect(recent.every((s) => s.start_ts >= since)).toBe(true);
  });

  it("adds up days and hours from the same sessions", () => {
    const days = sampleAnswer("/timeline/stats/daily", now) as DailyStats[];
    const sessions = sampleAnswer("/timeline/sessions", now) as SessionSummary[];
    expect(days.reduce((a, d) => a + d.session_count, 0)).toBe(sessions.length);
    const hours = sampleAnswer(`/timeline/stats/hourly?since=${now - 7 * 86400}&until=${now}&tz=UTC`, now) as { minutes: number }[];
    expect(hours.length).toBeGreaterThan(0);
  });

  it("lists timeline rows newest first, filtered by source", () => {
    const rows = sampleAnswer(`/timeline?since=${now - 600}&limit=50`, now) as TimelineEntry[];
    expect(rows).toHaveLength(50);
    expect(rows[0].timestamp).toBeGreaterThanOrEqual(rows[1].timestamp);
    const ide = sampleAnswer(`/timeline?since=${now - 3600}&source=ide`, now) as TimelineEntry[];
    expect(ide.every((r) => r.source === "ide")).toBe(true);
  });

  it("gives a ready baseline and the directives for the current context", () => {
    expect((sampleAnswer("/timeline/baseline", now) as Baseline).ready).toBe(true);
    const d = sampleAnswer("/actions/directives", now) as ActiveActions;
    expect(d.context).toBe(sampleState(now).context);
    expect(d.directives.length).toBeGreaterThan(0);
  });

  it("leaves the student's own things to the engine", () => {
    for (const path of ["/actions/tasks", "/actions/pomodoro", "/actions/focus", "/settings", "/devices", "/check-ins?limit=1"]) {
      expect(sampleAnswer(path, now)).toBeUndefined();
    }
  });
});

describe("sampleTaskQueue: the student's tasks at the sample load", () => {
  const queue = { tasks: [task("hard", "hard"), task("easy", "easy"), task("medium", "medium"), task("review", "review")], recommended_duration_minutes: 25 };
  const at = (context: string) => {
    for (let t = T0; t < T0 + STORY_SECONDS; t += 5) {
      const { beat } = storyAt(t);
      // Well inside the part, past the ramp.
      if (beat.context === context && context === storyAt(t - 60).beat.context) return t;
    }
    throw new Error(context);
  };

  it("puts easy work first when tired, hard work first when rested", () => {
    const tired = sampleTaskQueue(queue, at("fatigue"));
    expect(tired.tasks.map((t) => t.id)).toEqual(["easy", "review", "medium", "hard"]);
    expect(tired.recommended_duration_minutes).toBe(10);
    const rested = sampleTaskQueue(queue, at("recovering"));
    expect(rested.tasks.map((t) => t.id)).toEqual(["hard", "medium", "review", "easy"]);
    expect(rested.recommended_duration_minutes).toBe(35);
  });

  it("keeps anything due within a day at the top", () => {
    const t = at("fatigue");
    const due = sampleTaskQueue({ ...queue, tasks: [...queue.tasks, task("quiz", "hard", { due_at: t + 3600 })] }, t);
    expect(due.tasks[0].id).toBe("quiz");
  });
});
