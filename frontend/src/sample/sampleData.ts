/* Sample data: a made-up student's study week, worked out on the device.

   Sample mode (sampleMode.ts) answers the app's read-only requests for load and
   history from here, so a student with no sources yet can see what CLR does.
   Nothing here is sent to the engine. The dev mock engine (dev/mockEngine.ts) uses
   the same week.

   The live part is a 15-minute study session that repeats, tied to the clock so it
   carries on across reloads: deep focus, drifting into shallow work, stuck, tired,
   a break, and back to focus. */
import type {
  ActionDirective,
  ActiveActions,
  Baseline,
  CognitiveContext,
  CognitiveState,
  DailyStats,
  HourlyStats,
  SessionSummary,
  Task,
  TaskQueue,
  TimelineEntry,
} from "../types";

const DAY = 86400;

// ── The live session ─────────────────────────────────────────────────────────

/** One part of the story: until `end` seconds into the loop. Mix: intrinsic, extraneous, germane. */
interface Beat {
  end: number;
  context: CognitiveContext;
  load: number;
  mix: [number, number, number];
}

export const STORY_SECONDS = 900;

const STORY: Beat[] = [
  { end: 180, context: "deep_focus", load: 0.56, mix: [0.35, 0.15, 0.5] },
  { end: 330, context: "shallow_work", load: 0.66, mix: [0.25, 0.5, 0.25] },
  { end: 480, context: "stuck", load: 0.8, mix: [0.55, 0.3, 0.15] },
  { end: 630, context: "fatigue", load: 0.9, mix: [0.4, 0.35, 0.25] },
  { end: 780, context: "recovering", load: 0.3, mix: [0.3, 0.2, 0.5] },
  { end: 900, context: "deep_focus", load: 0.52, mix: [0.35, 0.15, 0.5] },
];

/** Seconds over which the load moves from one beat to the next. */
const RAMP_S = 40;

const clamp = (v: number) => Math.max(0.02, Math.min(0.98, v));

/** Where the story is at `nowS` (seconds since epoch). */
export function storyAt(nowS: number): { beat: Beat; load: number } {
  const t = ((nowS % STORY_SECONDS) + STORY_SECONDS) % STORY_SECONDS;
  const i = STORY.findIndex((b) => t < b.end);
  const beat = STORY[i];
  const prev = STORY[(i + STORY.length - 1) % STORY.length];
  const start = i === 0 ? 0 : STORY[i - 1].end;
  const into = t - start;
  const base = into < RAMP_S ? prev.load + ((beat.load - prev.load) * into) / RAMP_S : beat.load;
  const wobble = Math.sin(nowS / 8) * 0.025 + Math.sin(nowS / 23) * 0.02;
  return { beat, load: clamp(base + wobble) };
}

/** The reading the engine would send at `nowS`. */
export function sampleState(nowS: number): CognitiveState {
  const { beat, load } = storyAt(nowS);
  const [i, e, g] = beat.mix;
  return {
    load_score: load,
    context: beat.context,
    confidence: 0.86,
    breakdown: { intrinsic: load * i, extraneous: load * e, germane: load * g },
    timestamp: nowS,
    active: true,
    sources: { browser: nowS - 2, ide: nowS - 5 },
    estimator: "ml",
  };
}

/** The last `count` readings, one every 2 s, oldest first. */
export function sampleLoadHistory(nowS: number, count = 150): number[] {
  return Array.from({ length: count }, (_, k) => storyAt(nowS - (count - 1 - k) * 2).load);
}

// ── The week behind it ───────────────────────────────────────────────────────

export const CONTEXTS: CognitiveContext[] = ["deep_focus", "shallow_work", "stuck", "fatigue", "recovering"];

/** Finished sessions over the last seven days, at made-up but steady times. */
export function pastSessions(nowS: number): SessionSummary[] {
  const out: SessionSummary[] = [];
  const today = new Date(nowS * 1000);
  today.setHours(0, 0, 0, 0);
  const base = today.getTime() / 1000;
  for (let d = 6; d >= 0; d--) {
    const n = d === 0 ? 2 : 1 + (d % 3);
    for (let i = 0; i < n; i++) {
      const start = base - d * DAY + (14 + i * 3) * 3600 + ((d * 7) % 40) * 60;
      const dur = 25 + ((d * 13 + i * 17) % 70);
      const avg = 0.38 + ((d * 7 + i * 5) % 40) / 100;
      const dist: Record<string, number> = {};
      CONTEXTS.forEach((c, k) => (dist[c] = Math.max(0, ((d + k * 3 + i) % 6) / 15)));
      dist.deep_focus += 0.3;
      const sum = Object.values(dist).reduce((a, b) => a + b, 0);
      Object.keys(dist).forEach((k) => (dist[k] = dist[k] / sum));
      const dominant = Object.entries(dist).sort((a, b) => b[1] - a[1])[0][0];
      if (start + dur * 60 > nowS) continue;
      out.push({
        session_index: out.length,
        start_ts: start,
        end_ts: start + dur * 60,
        duration_minutes: dur,
        tick_count: dur * 30,
        avg_load_score: avg,
        peak_load_score: Math.min(0.97, avg + 0.22),
        context_distribution: dist,
        dominant_context: dominant,
      });
    }
  }
  return out;
}

/** The session running now in sample mode: the story, for the last 50 minutes. */
const CURRENT_MINUTES = 50;

function currentSession(nowS: number, index: number): SessionSummary {
  const start = nowS - CURRENT_MINUTES * 60;
  const dist: Record<string, number> = {};
  let sum = 0;
  let peak = 0;
  let n = 0;
  for (let t = start; t <= nowS; t += 10) {
    const { beat, load } = storyAt(t);
    dist[beat.context] = (dist[beat.context] ?? 0) + 1;
    sum += load;
    peak = Math.max(peak, load);
    n += 1;
  }
  Object.keys(dist).forEach((k) => (dist[k] = dist[k] / n));
  return {
    session_index: index,
    start_ts: start,
    end_ts: nowS,
    duration_minutes: CURRENT_MINUTES,
    tick_count: CURRENT_MINUTES * 30,
    avg_load_score: sum / n,
    peak_load_score: peak,
    context_distribution: dist,
    dominant_context: Object.entries(dist).sort((a, b) => b[1] - a[1])[0][0],
  };
}

/** Sample mode's sessions: the past week, then the one running now. */
export function sampleSessions(nowS: number): SessionSummary[] {
  const past = pastSessions(nowS).filter((s) => s.end_ts < nowS - CURRENT_MINUTES * 60);
  return [...past, currentSession(nowS, past.length)];
}

const localDate = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Like the engine with ?tz= set to this device's zone: a session counts on the day it started. */
export function dailyStats(sessions: SessionSummary[]): DailyStats[] {
  const byDay = new Map<string, SessionSummary[]>();
  for (const s of sessions) {
    const key = localDate(new Date(s.start_ts * 1000));
    byDay.set(key, [...(byDay.get(key) ?? []), s]);
  }
  return [...byDay.entries()].map(([date, ss]) => {
    const mins = ss.reduce((a, s) => a + s.duration_minutes, 0);
    const dist: Record<string, number> = {};
    ss.forEach((s) => Object.entries(s.context_distribution).forEach(([k, v]) => (dist[k] = (dist[k] ?? 0) + (v * s.duration_minutes) / mins)));
    return {
      date,
      tick_count: ss.reduce((a, s) => a + s.tick_count, 0),
      session_count: ss.length,
      avg_load_score: ss.reduce((a, s) => a + s.avg_load_score * s.duration_minutes, 0) / mins,
      peak_load_score: Math.max(...ss.map((s) => s.peak_load_score)),
      total_session_minutes: mins,
      focus_minutes: Math.round(mins * (dist.deep_focus ?? 0.4)),
      context_distribution: dist,
    };
  });
}

/** Like the engine, by local hour of this device's time zone. */
export function hourlyStats(sessions: SessionSummary[], since: number, until: number): HourlyStats[] {
  const key = (d: Date) => `${localDate(d)}|${d.getHours()}`;
  const rows = new Map<string, { minutes: number; focus: number; load: number }>();
  for (const s of sessions) {
    const deep = s.context_distribution.deep_focus ?? 0;
    for (let t = Math.max(s.start_ts, since); t < Math.min(s.end_ts, until); t += 60) {
      const k = key(new Date(t * 1000));
      const r = rows.get(k) ?? { minutes: 0, focus: 0, load: 0 };
      r.minutes += 1;
      r.focus += deep;
      r.load += s.avg_load_score;
      rows.set(k, r);
    }
  }
  return [...rows.entries()].sort().map(([k, r]) => {
    const [date, hour] = k.split("|");
    return { date, hour: Number(hour), minutes: r.minutes, focus_minutes: Math.round(r.focus * 100) / 100, avg_load_score: r.load / r.minutes };
  });
}

/** A past session's reading at `t`, rising and falling around its average. */
function pastTick(s: SessionSummary, t: number): { load: number; context: CognitiveContext; confidence: number } {
  const k = (t - s.start_ts) / 2;
  const load = Math.max(0.05, Math.min(0.97, s.avg_load_score + Math.sin(k / 70) * 0.2 + Math.sin(k / 9) * 0.04));
  const context: CognitiveContext = load > 0.86 ? "fatigue" : load > 0.74 ? "stuck" : load > 0.48 ? "deep_focus" : load > 0.34 ? "shallow_work" : "recovering";
  return { load, context, confidence: Math.min(0.92, 0.25 + k / 90) };
}

/** Sources' events, as the engine keeps them: the type and at most a site or app name. */
const EVENTS: [string, string, Record<string, unknown>][] = [
  ["browser", "tab_switch", { site: "stackoverflow.com" }],
  ["ide", "compile_error", {}],
  ["ide", "compile_error", {}],
  ["browser", "navigation", { site: "docs.python.org" }],
  ["ide", "file_save", {}],
  ["desktop", "window_change", { app: "Slack" }],
  ["browser", "tab_switch", { site: "youtube.com" }],
  ["desktop", "idle_start", {}],
  ["desktop", "idle_end", {}],
];

/** Like the engine: an "inference_tick" row (source "engine") every 2 s inside each
    session, plus a few source events; newest first, at most `limit` rows. The live
    session's ticks follow the story when `live` is set. */
export function timelineEntries(
  sessions: SessionSummary[],
  opts: { nowS: number; since?: number; until?: number; source?: string | null; limit?: number; live?: boolean }
): TimelineEntry[] {
  const out: TimelineEntry[] = [];
  const end = opts.until ?? opts.nowS;
  const start = opts.since ?? end - 3600;
  const source = opts.source;
  let id = 1;
  for (const s of sessions) {
    const a = Math.max(start, s.start_ts);
    const b = Math.min(end, s.end_ts);
    if (a > b) continue;
    const isLive = opts.live && s.end_ts >= opts.nowS - 1;
    for (let t = s.start_ts; t <= s.end_ts; t += 2) {
      const k = (t - s.start_ts) / 2;
      if (t < a || t > b) continue;
      const tick = isLive ? { load: storyAt(t).load, context: storyAt(t).beat.context, confidence: 0.86 } : pastTick(s, t);
      if (!source || source === "engine") {
        out.push({ id: id++, timestamp: t, source: "engine", event_type: "inference_tick", load_score: tick.load, context: tick.context, metadata_json: JSON.stringify({ confidence: tick.confidence }) });
      }
      if (k > 0 && k % 23 === 0) {
        const [src, ev, meta] = EVENTS[(k / 23) % EVENTS.length];
        if (!source || source === src) {
          out.push({ id: id++, timestamp: t + 0.5, source: src, event_type: ev, load_score: tick.load, context: tick.context, metadata_json: JSON.stringify(meta) });
          if (ev === "compile_error") {
            out.push({ id: id++, timestamp: t + 9, source: src, event_type: ev, load_score: tick.load, context: tick.context, metadata_json: "{}" });
          }
        }
      }
    }
  }
  return out.sort((x, y) => y.timestamp - x.timestamp).slice(0, opts.limit ?? 200);
}

/** What the engine's rules issue in each context (engine/actions/policy_engine.py). */
export const DIRECTIVE_RULES: Partial<Record<CognitiveContext, ActionDirective[]>> = {
  stuck: [
    { action_type: "suppress_notifications", params: {}, priority: 1, reason: "Student is stuck — eliminate interruptions" },
    { action_type: "suggest_task", params: { type: "review", difficulty: "easy" }, priority: 2, reason: "Surface prerequisite material" },
    { action_type: "block_distracting_tabs", params: {}, priority: 2, reason: "Limit scope of context switches" },
    { action_type: "shorten_focus_interval", params: { minutes: 10 }, priority: 3, reason: "Reduce pressure by shortening session" },
  ],
  deep_focus: [
    { action_type: "suppress_notifications", params: {}, priority: 1, reason: "Protect deep focus window" },
    { action_type: "block_distracting_tabs", params: {}, priority: 2, reason: "Reduce extraneous load" },
  ],
  fatigue: [
    { action_type: "recommend_break", params: { duration_min: 15 }, priority: 1, reason: "Cognitive recovery needed" },
    { action_type: "suppress_notifications", params: {}, priority: 1, reason: "Reduce stimulus during recovery" },
    { action_type: "delay_hard_tasks", params: {}, priority: 2, reason: "Defer high-difficulty work until recovery" },
  ],
  shallow_work: [
    { action_type: "suggest_task", params: { type: "current", difficulty: "medium" }, priority: 3, reason: "Bring attention back to primary task" },
  ],
  recovering: [
    { action_type: "schedule_hard_task", params: {}, priority: 4, reason: "Low load is ideal for high-difficulty material" },
    { action_type: "allow_notifications", params: {}, priority: 5, reason: "Student has capacity for minor interruptions" },
  ],
};

/** The sample student's usual range, as if they'd used CLR for 11 days. */
export const SAMPLE_BASELINE: Baseline = {
  ready: true,
  window_days: 14,
  minutes: 1840,
  days: 11,
  needed_minutes: 120,
  needed_days: 3,
  low: 0.38,
  usual: 0.46,
  high: 0.55,
  p90: 0.63,
  suggested_thresholds: { high_load_threshold: 0.65, fatigue_threshold: 0.75 },
};

// ── The student's own tasks, at the sample load ──────────────────────────────

/** The engine's default thresholds (engine/router/scheduler.py). */
const HIGH_LOAD = 0.65;
const FATIGUE_LOAD = 0.75;
const DUE_SOON_S = DAY;

/**
 * The student's real queue, put in the order the engine would choose at the
 * sample load: due within a day first, then easy work when load is high and
 * hard work when it's low. The next focus length follows the load too.
 */
export function sampleTaskQueue(queue: TaskQueue, nowS = Date.now() / 1000): TaskQueue {
  const load = sampleState(nowS).load_score;
  const order: Task["difficulty"][] =
    load >= HIGH_LOAD ? ["easy", "review", "medium", "hard"] : load >= 0.4 ? ["medium", "hard", "review", "easy"] : ["hard", "medium", "review", "easy"];
  const key = (t: Task): [number, number, number] => {
    const due = t.due_at ?? Infinity;
    return due <= nowS + DUE_SOON_S ? [0, due, 0] : [1, order.indexOf(t.difficulty), due];
  };
  const tasks = [...queue.tasks].sort((a, b) => {
    const ka = key(a);
    const kb = key(b);
    return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2] || 0;
  });
  const minutes = load >= FATIGUE_LOAD ? 10 : load >= HIGH_LOAD ? 15 : load >= 0.45 ? 25 : 35;
  return { tasks, recommended_duration_minutes: minutes };
}

// ── Answering the app's requests ─────────────────────────────────────────────

/**
 * The sample answer to a GET the app makes (`path` as passed to the API client,
 * like "/timeline/sessions?since=…"), or undefined for requests that stay real:
 * tasks, timers, settings, devices and the account are the student's own.
 */
export function sampleAnswer(path: string, nowS = Date.now() / 1000): unknown {
  const url = new URL(path, "https://sample.invalid");
  const q = url.searchParams;
  const num = (name: string) => Number(q.get(name)) || undefined;
  switch (url.pathname) {
    case "/state":
      return sampleState(nowS);
    case "/timeline/load-history": {
      const count = Math.min(150, Math.round((num("window_s") ?? 300) / 2));
      const scores = sampleLoadHistory(nowS, count);
      return { scores, window_seconds: count * 2, count };
    }
    case "/timeline":
      return timelineEntries(sampleSessions(nowS), {
        nowS,
        since: num("since"),
        until: num("until"),
        source: q.get("source"),
        limit: Math.min(1000, num("limit") ?? 200),
        live: true,
      });
    case "/timeline/sessions": {
      const since = num("since") ?? 0;
      const until = num("until") ?? Infinity;
      return sampleSessions(nowS).filter((s) => s.start_ts >= since && s.start_ts < until);
    }
    case "/timeline/stats/daily": {
      const since = num("since") ?? 0;
      return dailyStats(sampleSessions(nowS)).filter((d) => new Date(d.date).getTime() / 1000 >= since - DAY);
    }
    case "/timeline/stats/hourly":
      return hourlyStats(sampleSessions(nowS), num("since") ?? nowS - 7 * DAY, num("until") ?? nowS);
    case "/timeline/baseline":
      return SAMPLE_BASELINE;
    case "/actions/directives": {
      const state = sampleState(nowS);
      const answer: ActiveActions = {
        directives: DIRECTIVE_RULES[state.context] ?? [],
        paused: [],
        load_score: state.load_score,
        context: state.context,
      };
      return answer;
    }
    default:
      return undefined;
  }
}
