/* Dev-only mock engine: `VITE_MOCK=1 npm run dev`. Replaces fetch and WebSocket
   with an in-memory engine so every screen and state can be checked without the
   Python engine. Never bundled into production (main.tsx imports it behind
   import.meta.env.DEV).

   Scenarios: add ?mock=<name> to the URL (remembered in sessionStorage):
     live (default) · high · fatigue · stuck · low · lowconf · nodata · empty
     reconnecting · offline · error
   ?mockauth=out starts signed out, ?mockauth=in signed in (for headless screenshots:
   plugins/scripts/store-images.mjs). Sample student: Sam, sam@uni.edu. */
import { DIRECTIVE_RULES, dailyStats, pastSessions, timelineEntries } from "../sample/sampleData";
import { normalizeSite } from "../lib/sites";
import type {
  CheckIn,
  CognitiveContext,
  CognitiveState,
  DailyStats,
  Device,
  FocusState,
  PomodoroState,
  SessionSummary,
  Settings,
  SiteBlock,
  Task,
  TimelineEntry,
  TimerSession,
} from "../types";

type Scenario =
  | "live"
  | "high"
  | "fatigue"
  | "stuck"
  | "low"
  | "lowconf"
  | "nodata"
  | "empty"
  | "reconnecting"
  | "offline"
  | "error";

const params = new URLSearchParams(window.location.search);
const fromUrl = params.get("mock");
if (fromUrl) sessionStorage.setItem("clr_mock", fromUrl);
const scenario = (sessionStorage.getItem("clr_mock") ?? "live") as Scenario;
if (params.get("mockauth") === "out") localStorage.removeItem("clr_token");
if (params.get("mockauth") === "in" && !localStorage.getItem("clr_token")) {
  localStorage.setItem("clr_token", "mock-token");
  localStorage.setItem("clr_refresh", "clr_rt_mock");
}

const BAND: Record<string, { base: number; ctx: CognitiveContext; conf: number }> = {
  live: { base: 0.62, ctx: "deep_focus", conf: 0.82 },
  high: { base: 0.78, ctx: "shallow_work", conf: 0.8 },
  fatigue: { base: 0.9, ctx: "fatigue", conf: 0.85 },
  stuck: { base: 0.72, ctx: "stuck", conf: 0.78 },
  low: { base: 0.3, ctx: "recovering", conf: 0.8 },
  lowconf: { base: 0.48, ctx: "shallow_work", conf: 0.35 },
};
let band = BAND[scenario] ?? BAND.live;
const now = () => Date.now() / 1000;
const t0 = now();

let tick = 0;
function liveState(): CognitiveState {
  tick++;
  if (scenario === "nodata") {
    return {
      load_score: 0,
      context: "unknown",
      confidence: 0,
      breakdown: { intrinsic: 0, extraneous: 0, germane: 0 },
      timestamp: now(),
      active: false,
      sources: {},
      estimator: "v1",
    };
  }
  const wobble = Math.sin(tick / 4) * 0.04 + Math.sin(tick / 11) * 0.03;
  const load = Math.max(0.02, Math.min(0.99, band.base + wobble));
  return {
    load_score: load,
    context: band.ctx,
    confidence: band.conf,
    breakdown: { intrinsic: load * 0.42, extraneous: load * 0.24, germane: load * 0.34 },
    timestamp: now(),
    active: true,
    sources: { browser: now() - 3, ide: now() - 5 },
    estimator: "ml",
  };
}
let current = liveState();

/* ---------- In-memory engine ---------- */
const settings: Settings = {
  short_break_seconds: 300,
  long_break_seconds: 1200,
  high_load_threshold: 0.75,
  fatigue_threshold: 0.85,
  session_gap_minutes: 10,
  blocked_sites: ["youtube.com", "reddit.com", "x.com", "instagram.com", "tiktok.com", "facebook.com", "netflix.com"],
  check_in_every_minutes: 0,
};
const defaults: Settings = { ...settings, blocked_sites: [...settings.blocked_sites] };

/** "How loaded do you feel?" answers, newest last. */
const checkIns: CheckIn[] = [];
let checkInId = 0;

let tasks: Task[] =
  scenario === "empty" || scenario === "nodata"
    ? []
    : [
        { id: "t1", title: "Linear algebra problem set 4", difficulty: "hard", estimated_minutes: 50, tags: ["MATH 221"] },
        { id: "t2", title: "Reply to group project thread", difficulty: "easy", estimated_minutes: 10, tags: ["CS 310"] },
        { id: "t3", title: "Read chapter 7: memory hierarchies", difficulty: "medium", estimated_minutes: 35, tags: ["CS 310"] },
        { id: "t4", title: "Review lecture notes from Tuesday", difficulty: "review", estimated_minutes: 20, tags: [] },
        // Deadlines the LMS connector imported (POST /actions/tasks/import).
        {
          id: "lms-canvas-demo-quiz-9",
          title: "Weekly quiz: cache coherence",
          difficulty: "hard",
          estimated_minutes: 30,
          tags: ["lms", "CS 310"],
          due_at: Date.now() / 1000 + 5 * 3600,
          url: "https://canvas.instructure.com/courses/1/quizzes/9",
        },
        {
          id: "lms-canvas-demo-assignment-41",
          title: "Essay draft: industrial revolution",
          difficulty: "medium",
          estimated_minutes: 50,
          tags: ["lms", "HIST 101"],
          due_at: Date.now() / 1000 + 4 * 86400,
          url: "https://canvas.instructure.com/courses/2/assignments/41",
        },
      ];

let focus: FocusState = { active: false, elapsed_minutes: 0, duration_minutes: 50, block_tabs: true, reason: "", passes_used: 0, passes_left: 3, passes: {} };
let focusStart = 0;
/** Focus-mode sessions and Pomodoro runs started in this tab (the engine records them). */
const runs: TimerSession[] = [];
let focusRun: TimerSession | null = null;
let pomoRun: TimerSession | null = null;

function newRun(kind: TimerSession["kind"], planned: number | null): TimerSession {
  const r: TimerSession = { id: Math.random().toString(16).slice(2), kind, started_at: now(), ended_at: null, minutes: 0, planned_minutes: planned, pomodoros: 0, passes_used: 0, avg_load: null, dominant_context: null };
  runs.unshift(r);
  return r;
}

function endRun(r: TimerSession | null, at = now()) {
  if (r && r.ended_at == null) r.ended_at = at;
}

/** Today's sessions: a few made-up earlier ones, then the ones run in this tab. */
function timerSessions(since: number): TimerSession[] {
  const earlier: TimerSession[] = sessions()
    .filter((s) => s.start_ts >= since)
    .map((s, i) => ({
      id: `seed-${s.session_index}`,
      kind: i % 2 ? "focus" : "pomodoro",
      started_at: s.start_ts,
      ended_at: s.end_ts,
      minutes: s.duration_minutes,
      planned_minutes: i % 2 ? 50 : null,
      pomodoros: i % 2 ? 0 : Math.max(1, Math.round(s.duration_minutes / 30)),
      passes_used: i % 2 ? 1 : 0,
      avg_load: s.avg_load_score,
      dominant_context: s.dominant_context,
    }));
  const mine = runs
    .filter((r) => r.started_at >= since)
    .map((r) => ({
      ...r,
      minutes: ((r.ended_at ?? now()) - r.started_at) / 60,
      avg_load: scenario === "nodata" ? null : current.load_score,
      dominant_context: scenario === "nodata" ? null : current.context,
    }));
  return [...mine, ...earlier.reverse()];
}
let mockDnd = false;
/** Paused directives: action type -> until (s), as the engine keeps them. */
let mockPauses: Record<string, number> = {};
function activePauses(): Record<string, number> {
  mockPauses = Object.fromEntries(Object.entries(mockPauses).filter(([, until]) => until > now()));
  return mockPauses;
}
/** Done tasks, most recent first (the engine keeps them). */
let doneTasks: Task[] = [];
let pomo: {
  phase: PomodoroState["phase"];
  start: number;
  duration: number;
  done: number;
  /** When it was paused (s), and the seconds spent paused before that. */
  pausedAt: number | null;
  pausedFor: number;
  /** A break taken with no Pomodoro running: idle again when it ends. */
  standalone: boolean;
} = { phase: "idle", start: 0, duration: 0, done: 0, pausedAt: null, pausedFor: 0, standalone: false };

function pomoElapsed() {
  return pomo.phase === "idle" ? 0 : Math.max(0, (pomo.pausedAt ?? now()) - pomo.start - pomo.pausedFor);
}

function startPhase(phase: PomodoroState["phase"], duration: number, standalone = false) {
  pomo = { ...pomo, phase, start: now(), duration, pausedAt: null, pausedFor: 0, standalone };
}

/** End the current phase, as when its time runs out or the student skips it. */
function advancePhase() {
  if (pomo.phase === "work") {
    pomo.done += 1;
    if (pomoRun) pomoRun.pomodoros += 1;
    const long = pomo.done % 4 === 0;
    startPhase(long ? "long_break" : "short_break", long ? settings.long_break_seconds : settings.short_break_seconds);
  } else if (pomo.standalone) {
    pomo = { ...pomo, phase: "idle", start: 0, duration: 0, pausedAt: null, pausedFor: 0, standalone: false };
  } else {
    startPhase("work", pomodoroMinutes(current.load_score) * 60);
  }
}

function pomodoroMinutes(load: number) {
  if (load >= settings.fatigue_threshold) return 10;
  if (load >= settings.high_load_threshold) return 15;
  if (load >= 0.45) return 25;
  return 35;
}

function pomodoroState(): PomodoroState {
  if (pomo.phase !== "idle" && pomo.pausedAt == null && pomoElapsed() >= pomo.duration) advancePhase();
  const elapsed = pomoElapsed();
  return {
    phase: pomo.phase,
    elapsed_seconds: Math.round(elapsed),
    remaining_seconds: pomo.phase === "idle" ? 0 : Math.max(0, Math.round(pomo.duration - elapsed)),
    sessions_completed: pomo.done,
    duration_seconds: pomo.duration,
    paused: pomo.pausedAt != null,
    standalone: pomo.standalone,
  };
}

// A long block (days or months), kept for the tab like the engine keeps it.
let siteBlock: SiteBlock | null = null;
const activeBlock = (): SiteBlock | null => (siteBlock && (siteBlock.until ?? 0) > now() ? siteBlock : null);
const NO_BLOCK: SiteBlock = { active: false, sites: [], started_at: null, until: null };
const withSites = (f: FocusState): FocusState => ({ ...f, blocked_sites: [...settings.blocked_sites], site_block: activeBlock() });

function focusState(): FocusState {
  if (focus.active) {
    const elapsed = (now() - focusStart) / 60;
    if (elapsed >= focus.duration_minutes) {
      endRun(focusRun, focusStart + focus.duration_minutes * 60);
      focus = { ...focus, active: false, elapsed_minutes: 0, passes: {} };
    } else {
      const passes = Object.fromEntries(Object.entries(focus.passes ?? {}).filter(([, until]) => until > now()));
      focus = { ...focus, elapsed_minutes: elapsed, passes };
    }
  }
  return focus;
}

const RULES = DIRECTIVE_RULES;

// The same week sample mode shows (src/sample/sampleData.ts).
function sessions(): SessionSummary[] {
  if (scenario === "empty" || scenario === "nodata") return [];
  return pastSessions(now());
}
const daily = (): DailyStats[] => dailyStats(sessions());
const timeline = (since?: number, until?: number, source?: string | null, limit = 200): TimelineEntry[] =>
  timelineEntries(sessions(), { nowS: now(), since, until, source, limit });

let devices: Device[] =
  scenario === "nodata"
    ? []
    : [
        { id: 1, name: "Chrome on MacBook", kind: "browser", created_at: t0 - 86400 * 20, last_seen_at: t0 - 3 },
        { id: 2, name: "VS Code", kind: "ide", created_at: t0 - 86400 * 12, last_seen_at: t0 - 5 },
      ];
let pairing: { code: string; expires_at: number } | null = null;

/* ---------- fetch ---------- */
/* Where the mock account is signed in (Settings → Account), kept for the tab. */
interface MockSignIn {
  id: number;
  label: string;
  created_at: number;
  last_used_at: number;
  current: boolean;
}
function mockSignIns(): MockSignIn[] {
  const saved = sessionStorage.getItem("clr_mock_sign_ins");
  if (saved) return JSON.parse(saved) as MockSignIn[];
  const now = Date.now() / 1000;
  return [
    { id: 3, label: "Chrome on macOS", created_at: now - 86400 * 9, last_used_at: now - 60, current: true },
    { id: 2, label: "CLR app on Android", created_at: now - 86400 * 20, last_used_at: now - 7200, current: false },
    { id: 1, label: "Safari on iPhone", created_at: now - 86400 * 26, last_used_at: now - 86400 * 4, current: false },
  ];
}
function saveMockSignIns(list: MockSignIn[]) {
  sessionStorage.setItem("clr_mock_sign_ins", JSON.stringify(list));
}

const realFetch = window.fetch.bind(window);
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const delay = (ms: number) => new Promise((r) => setTimeout(r, ms));

window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  const url = new URL(raw, window.location.origin);
  if (url.origin !== window.location.origin || (!url.pathname.startsWith("/api") && !url.pathname.startsWith("/auth"))) {
    return realFetch(input, init);
  }
  const path = url.pathname.replace(/^\/api/, "");
  const method = (init?.method ?? "GET").toUpperCase();
  const body = init?.body ? JSON.parse(String(init.body)) : undefined;
  await delay(scenario === "live" ? 120 : 250);
  const MOCK_TOKENS = { access_token: "mock-token", token_type: "bearer", expires_in: 900, refresh_token: "clr_rt_mock" };

  if (path.startsWith("/auth/")) {
    // Passwords "wrong" (401) and "limit" (429), email "taken@uni.edu" (409) and reset
    // token "expired" (400, on opening the link too) show the error states. A new
    // account opens onboarding.
    if (path === "/auth/login" || path === "/auth/register") {
      if (body?.password === "limit") return new Response(JSON.stringify({ detail: "Too many attempts. Please wait and try again." }), { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "120" } });
      if (path === "/auth/login" && body?.password === "wrong") return json({ detail: "Incorrect email or password" }, 401);
      if (path === "/auth/register" && body?.email === "taken@uni.edu") return json({ detail: "An account with that email already exists" }, 409);
      if (path === "/auth/register") {
        sessionStorage.setItem("clr_mock_new", String(Math.floor(Date.now() / 1000)));
        sessionStorage.removeItem("clr_mock_onboarded");
      }
      return json(MOCK_TOKENS);
    }
    // ?mock=live&signedout=1: this sign-in was ended on another device.
    const signedOut = new URLSearchParams(window.location.search).get("signedout") === "1";
    if (path === "/auth/refresh") return signedOut ? json({ detail: "This sign-in has ended. Sign in again." }, 401) : json(MOCK_TOKENS);
    if (path === "/auth/logout") return json({ signed_out: true });
    if (signedOut && path.startsWith("/auth/me")) return json({ detail: "Signed out, or the account no longer exists" }, 401);
    if (path === "/auth/me/sign-ins" && method === "GET") return json({ sign_ins: mockSignIns() });
    if (path === "/auth/me/sign-ins/end-others") {
      const ended = mockSignIns().filter((x) => !x.current).length;
      saveMockSignIns(mockSignIns().filter((x) => x.current));
      return json({ signed_out: ended });
    }
    if (path.startsWith("/auth/me/sign-ins/") && method === "DELETE") {
      const id = Number(path.split("/").pop());
      if (!mockSignIns().some((x) => x.id === id && !x.current)) return json({ detail: "No such sign-in" }, 404);
      saveMockSignIns(mockSignIns().filter((x) => x.id !== id));
      return json({ signed_out: 1 });
    }
    if (path === "/auth/me" || path === "/auth/me/onboarded") {
      // The usual account finished onboarding long ago; a new one hasn't until it says so.
      if (!new Headers(init?.headers).get("Authorization")) return json({ detail: "Unauthorized" }, 401);
      const fresh = Number(sessionStorage.getItem("clr_mock_new"));
      if (path === "/auth/me/onboarded" && !sessionStorage.getItem("clr_mock_onboarded")) {
        sessionStorage.setItem("clr_mock_onboarded", String(Date.now() / 1000));
      }
      const created = fresh || t0 - 86400 * 30;
      const onboarded = Number(sessionStorage.getItem("clr_mock_onboarded")) || (fresh ? null : created + 600);
      const verified = Number(sessionStorage.getItem("clr_mock_verified")) || null;
      return json({ id: 1, email: "sam@uni.edu", created_at: created, onboarded_at: onboarded, email_verified_at: verified });
    }
    if (path === "/auth/me/verify-email/send") {
      // ?mock=live&mail=off shows the "can't send emails yet" state.
      if (new URLSearchParams(window.location.search).get("mail") === "off") return json({ detail: "Email isn't set up on this server yet." }, 503);
      return json({ sent: true, detail: "Confirmation link sent." });
    }
    if (path === "/auth/verify-email") {
      // A link with verify_token=expired shows the expired state.
      if (body?.token === "expired") return json({ detail: "Confirmation link is invalid or has expired." }, 400);
      const at = Number(sessionStorage.getItem("clr_mock_verified")) || Date.now() / 1000;
      sessionStorage.setItem("clr_mock_verified", String(at));
      return json({ email: "sam@uni.edu", email_verified_at: at });
    }
    if (path === "/auth/me/delete") {
      // Password "wrong" (403) and "limit" (429) show the error states.
      if (body?.password === "wrong") return json({ detail: "Password is incorrect" }, 403);
      if (body?.password === "limit") return new Response(JSON.stringify({ detail: "Too many attempts. Please wait and try again." }), { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "600" } });
      return json({ deleted: true, removed: { users: 1 } });
    }
    if (path === "/auth/forgot-password") return json({ detail: "If that email is registered, a reset link has been sent." });
    if (path === "/auth/reset-password/check") {
      if (body?.token === "expired") return json({ detail: "Reset link is invalid or has expired." }, 400);
      return json({ email: "sam@uni.edu", expires_at: Date.now() / 1000 + 3600 });
    }
    if (path === "/auth/reset-password") {
      if (body?.token === "expired") return json({ detail: "Reset link is invalid or has expired." }, 400);
      return json(MOCK_TOKENS);
    }
  }

  if (scenario === "offline") throw new TypeError("Failed to fetch");
  if (scenario === "error") return json({ detail: "Internal error" }, 500);

  // Help and feedback: a message of "limit" shows the 5-an-hour state.
  if (path === "/feedback" && method === "POST") {
    if (body?.message === "limit") return new Response(JSON.stringify({ detail: "Too many attempts. Please wait and try again." }), { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "1800" } });
    return json({ received: true, id: 1 }, 201);
  }

  // The weekly reflection, as the engine words it; "Not helpful" is kept per week.
  if (path === "/insights/reflection" && method === "GET") {
    const week = url.searchParams.get("week_start") ?? "";
    return json({
      week_start: week,
      ready: true,
      writer: "rules",
      focus_minutes: 640,
      helpful: sessionStorage.getItem(`clr_mock_reflection_${week}`) === "false" ? false : null,
      observations: [
        { id: "best_window", text: "You focus best between 9 am and 11 am.", strong: "9 am and 11 am" },
        { id: "vs_last_week", text: "You focused 1.5 hours more than last week.", strong: "1.5 hours more" },
        { id: "tires_after", text: "You tended to tire about 50 minutes into a session. A short break around 40 minutes could keep you fresher.", strong: "about 50 minutes" },
        { id: "pause_helps", text: "After a pause your load started 18 points lower than where you stopped. Breaks are working for you.", strong: "18 points lower" },
      ],
    });
  }
  if (path === "/insights/reflection/feedback" && method === "PUT") {
    const key = `clr_mock_reflection_${body?.week_start}`;
    if (body?.helpful === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, String(body?.helpful));
    return new Response(null, { status: 204 });
  }

  // Check-ins: kept with the reading at that moment.
  if (path === "/check-ins" && method === "POST") {
    const felt = Number(body?.felt);
    if (!(felt >= 1 && felt <= 5)) return json({ detail: "felt must be 1 to 5" }, 422);
    const active = current.load_score > 0 && current.confidence > 0;
    const made: CheckIn = {
      id: ++checkInId,
      created_at: Date.now() / 1000,
      felt,
      load_score: active ? current.load_score : null,
      context: active ? current.context : null,
      prompted: !!body?.prompted,
    };
    checkIns.push(made);
    return json(made, 201);
  }
  if (path === "/check-ins" && method === "GET") {
    const limit = Number(url.searchParams.get("limit") ?? 50);
    return json({ check_ins: [...checkIns].reverse().slice(0, limit), total: checkIns.length });
  }
  if (path.startsWith("/check-ins/") && method === "DELETE") {
    const at = checkIns.findIndex((c) => c.id === Number(path.split("/").pop()));
    if (at < 0) return json({ detail: "No such check-in" }, 404);
    checkIns.splice(at, 1);
    return new Response(null, { status: 204 });
  }

  switch (`${method} ${path}`) {
    case "GET /state":
      return json(current);
    case "GET /timeline/baseline": {
      // ?baseline=learning shows the state before there's enough history.
      const base = { window_days: 14, needed_minutes: 120, needed_days: 3 };
      if (scenario === "nodata" || new URLSearchParams(window.location.search).get("baseline") === "learning") {
        return json({ ...base, ready: false, minutes: 45, days: 1, low: null, usual: null, high: null, p90: null, suggested_thresholds: null });
      }
      return json({
        ...base,
        ready: true,
        minutes: 1840,
        days: 11,
        low: 0.38,
        usual: 0.46,
        high: 0.55,
        p90: 0.63,
        suggested_thresholds: { high_load_threshold: 0.65, fatigue_threshold: 0.75 },
      });
    }
    case "GET /timeline/load-history": {
      if (scenario === "nodata") return json({ scores: [], window_seconds: 300, count: 0 });
      const scores = Array.from({ length: 150 }, (_, i) => Math.max(0.05, band.base + Math.sin((i - 150) / 4) * 0.04 + Math.sin((i - 150) / 11) * 0.03));
      return json({ scores, window_seconds: 300, count: 150 });
    }
    case "GET /timeline":
      if (scenario === "nodata" || scenario === "empty") return json([]);
      return json(
        timeline(
          Number(url.searchParams.get("since")) || undefined,
          Number(url.searchParams.get("until")) || undefined,
          url.searchParams.get("source"),
          Math.min(1000, Number(url.searchParams.get("limit")) || 200)
        )
      );
    case "GET /timeline/sessions": {
      const since = Number(url.searchParams.get("since")) || 0;
      const until = Number(url.searchParams.get("until")) || Infinity;
      return json(sessions().filter((s) => s.start_ts >= since && s.start_ts < until));
    }
    case "GET /timeline/stats/hourly": {
      // Like the engine, by local hour; the mock runs in the browser's own time zone.
      const since = Number(url.searchParams.get("since")) || now() - 7 * 86400;
      const until = Number(url.searchParams.get("until")) || now();
      const key = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}|${d.getHours()}`;
      const rows = new Map<string, { minutes: number; focus: number; load: number }>();
      for (const s of sessions()) {
        const deep = s.context_distribution.deep_focus ?? 0;
        for (let t = Math.max(s.start_ts, since); t < Math.min(s.end_ts, until); t += 60) {
          const r = rows.get(key(new Date(t * 1000))) ?? { minutes: 0, focus: 0, load: 0 };
          r.minutes += 1;
          r.focus += deep;
          r.load += s.avg_load_score;
          rows.set(key(new Date(t * 1000)), r);
        }
      }
      return json(
        [...rows.entries()].sort().map(([k, r]) => {
          const [date, hour] = k.split("|");
          return { date, hour: Number(hour), minutes: r.minutes, focus_minutes: Math.round(r.focus * 100) / 100, avg_load_score: r.load / r.minutes };
        })
      );
    }
    case "GET /timeline/stats/daily": {
      const since = Number(url.searchParams.get("since")) || 0;
      return json(daily().filter((d) => new Date(d.date).getTime() / 1000 >= since - 86400));
    }
    case "GET /actions/focus":
      return json(withSites(focusState()));
    case "GET /actions/site-block":
      return json(activeBlock() ?? NO_BLOCK);
    case "PUT /actions/site-block": {
      const until = Number(body.until);
      if (!(until >= now() + 3540 && until <= now() + 366 * 86400)) return json({ detail: "A block lasts 1 hour to 366 days." }, 422);
      const sites = [...new Set(((body.sites ?? []) as string[]).map((s) => normalizeSite(String(s))))];
      if (!sites.length || sites.some((s) => !s)) return json({ detail: "Not a website" }, 422);
      siteBlock = { active: true, sites: sites as string[], started_at: activeBlock()?.started_at ?? now(), until };
      return json(siteBlock);
    }
    case "DELETE /actions/site-block":
      siteBlock = null;
      return json(NO_BLOCK);
    case "POST /actions/focus/start":
      if (focus.active) endRun(focusRun);
      focusStart = now();
      focusRun = newRun("focus", body.duration_minutes);
      focus = {
        active: true,
        session_id: focusRun.id,
        started_at: focusStart,
        elapsed_minutes: 0,
        duration_minutes: body.duration_minutes,
        added_minutes: 0,
        block_tabs: body.block_tabs,
        reason: "manual",
        passes_used: 0,
        passes_left: 3,
        passes: {},
      };
      return json(withSites(focus));
    case "POST /actions/focus/stop":
      if (focus.active) endRun(focusRun);
      focus = { ...focus, active: false, elapsed_minutes: 0, passes: {} };
      return json(withSites(focus));
    case "PATCH /actions/focus": {
      if (!focusState().active) return json({ detail: "No focus session is running" }, 409);
      const add = Number(body.add_minutes ?? 0);
      if (body.add_minutes != null && !(add >= 1 && add <= 180)) return json({ detail: "add_minutes must be 1-180" }, 422);
      focus = {
        ...focus,
        duration_minutes: focus.duration_minutes + add,
        added_minutes: (focus.added_minutes ?? 0) + add,
        block_tabs: body.block_tabs ?? focus.block_tabs,
      };
      if (focusRun) focusRun.planned_minutes = focus.duration_minutes;
      return json(withSites(focusState()));
    }
    case "POST /actions/focus/passes": {
      if (!focusState().active) return json({ detail: "No focus session is running" }, 409);
      const site = normalizeSite(String(body.site ?? ""));
      if (!site) return json({ detail: "Not a website" }, 422);
      const passes = focus.passes ?? {};
      if (!passes[site]) {
        const used = focus.passes_used ?? 0;
        if (used >= 3) return json({ detail: "All 3 passes for this focus session are used" }, 409);
        focus = { ...focus, passes: { ...passes, [site]: now() + 300 }, passes_used: used + 1, passes_left: 2 - used };
        if (focusRun) focusRun.passes_used = used + 1;
      }
      return json(withSites(focusState()));
    }
    case "GET /actions/sessions":
      return json({ sessions: timerSessions(Number(url.searchParams.get("since")) || 0) });
    case "GET /actions/pomodoro":
      return json(pomodoroState());
    case "POST /actions/pomodoro/start":
      if (pomo.phase === "idle" || !pomoRun) pomoRun = newRun("pomodoro", null);
      startPhase("work", pomodoroMinutes(current.load_score) * 60);
      return json(pomodoroState());
    case "POST /actions/pomodoro/stop":
      endRun(pomoRun);
      pomoRun = null;
      pomo = { phase: "idle", start: 0, duration: 0, done: 0, pausedAt: null, pausedFor: 0, standalone: false };
      return json(pomodoroState());
    case "POST /actions/pomodoro/break": {
      const minutes = body?.minutes == null ? null : Number(body.minutes);
      if (minutes != null && !(Number.isInteger(minutes) && minutes >= 1 && minutes <= 60)) return json({ detail: "minutes must be 1-60" }, 422);
      const long = body?.long ?? (minutes != null && minutes * 60 >= settings.long_break_seconds);
      const duration = minutes ? minutes * 60 : long ? settings.long_break_seconds : settings.short_break_seconds;
      const phase = long ? "long_break" : "short_break";
      if (pomo.phase === "short_break" || pomo.phase === "long_break") pomo = { ...pomo, phase, duration };
      else {
        if (pomo.phase === "idle") pomoRun = null;
        startPhase(phase, duration, pomo.phase === "idle");
      }
      return json(pomodoroState());
    }
    case "POST /actions/pomodoro/pause":
    case "POST /actions/pomodoro/resume":
    case "POST /actions/pomodoro/skip":
      if (pomo.phase === "idle") return json({ detail: "No Pomodoro is running" }, 409);
      if (path.endsWith("/pause") && pomo.pausedAt == null) pomo.pausedAt = now();
      if (path.endsWith("/resume") && pomo.pausedAt != null) {
        pomo.pausedFor += now() - pomo.pausedAt;
        pomo.pausedAt = null;
      }
      if (path.endsWith("/skip")) advancePhase();
      return json(pomodoroState());
    case "GET /actions/tasks":
      return json({ tasks, recommended_duration_minutes: pomodoroMinutes(current.load_score) });
    case "POST /actions/tasks":
      doneTasks = doneTasks.filter((t) => t.id !== body.id);
      tasks = [...tasks.filter((t) => t.id !== body.id), { ...body, completed_at: null }];
      return json({ ...body, completed_at: null });
    case "GET /actions/tasks/completed": {
      const since = Number(url.searchParams.get("since") ?? 0);
      return json({ tasks: doneTasks.filter((t) => (t.completed_at ?? 0) >= since) });
    }
    case "GET /actions/directives": {
      const all = scenario === "empty" || scenario === "nodata" ? [] : RULES[current.context] ?? [];
      const pauses = activePauses();
      // Every pause is listed, issued now or not, as the engine does.
      const rules = Object.values(RULES).flatMap((ds) => ds ?? []);
      const directive = (type: string) => all.find((d) => d.action_type === type) ?? rules.find((d) => d.action_type === type);
      return json({
        directives: all.filter((d) => !pauses[d.action_type]),
        paused: Object.entries(pauses)
          .sort(([, a], [, b]) => a - b)
          .flatMap(([type, until]) => {
            const d = directive(type);
            return d ? [{ ...d, paused_until: until }] : [];
          }),
        load_score: current.load_score,
        context: current.context,
      });
    }
    case "GET /actions/dnd":
      return json({ enabled: mockDnd });
    case "POST /actions/dnd":
      mockDnd = body.enabled;
      return json({ enabled: body.enabled, ok: false });
    case "GET /settings":
      return json({ settings, defaults });
    case "GET /auth/me/export": {
      // The engine's export, with the last day of the timeline.
      const rows = timeline(now() - 86400, undefined, null, 5000).reverse();
      const doc = {
        format: "clr-export",
        version: 1,
        exported_at: new Date().toISOString(),
        about: "Everything Cognitive Load Router stores about you. Times are Unix seconds (UTC).",
        account: { id: 1, email: "sam@uni.edu", created_at: t0 - 86400 * 30, onboarded_at: t0 - 86400 * 30 + 600 },
        settings: { values: settings, updated_at: t0 },
        tasks: [...tasks, ...doneTasks].map((t) => ({ ...t, created_at: t0 - 86400 })),
        timer_sessions: [],
        directive_pauses: Object.entries(activePauses()).map(([action_type, until]) => ({ action_type, until })),
        devices: devices.map(({ name, kind, created_at, last_seen_at }) => ({ name, kind, created_at, last_seen_at, revoked: false })),
        password_reset_links: [],
        pairing_codes: [],
        timeline_count: rows.length,
        timeline: rows.map(({ timestamp, source, event_type, load_score, context, metadata_json }) => ({ timestamp, source, event_type, load_score, context, metadata: JSON.parse(metadata_json) })),
      };
      return json(doc);
    }
    case "GET /auth/me/export/timeline.csv": {
      const rows = timeline(now() - 86400, undefined, null, 5000).reverse();
      const lines = rows.map((e) => {
        const m = JSON.parse(e.metadata_json) as { site?: string; app?: string };
        return [e.timestamp, new Date(e.timestamp * 1000).toISOString(), e.source, e.event_type, e.load_score.toFixed(4), e.context, m.site ?? "", m.app ?? ""].join(",");
      });
      const csv = ["timestamp,iso_time,source,event_type,load_score,context,site,app", ...lines].join("\n") + "\n";
      return new Response(csv, { headers: { "Content-Type": "text/csv; charset=utf-8" } });
    }
    case "PUT /settings":
      if (Array.isArray(body.blocked_sites)) {
        // Cleaned up the way the engine does it; a bad entry is refused.
        const hosts = (body.blocked_sites as string[]).map(normalizeSite);
        if (hosts.some((h) => !h)) return json({ detail: "Not a site address" }, 422);
        body.blocked_sites = [...new Set(hosts)];
      }
      Object.assign(settings, body);
      return json({ settings });
    case "POST /devices/pairing-code":
      pairing = { code: String(100000 + Math.floor(Math.random() * 899999)).replace(/(\d{3})(\d{3})/, "$1-$2"), expires_at: now() + 600 };
      return json(pairing);
    case "GET /devices":
      return json(devices);
  }
  const taskAction = path.match(/^\/actions\/tasks\/([^/]+)(?:\/(complete|reopen))?$/);
  if (taskAction) {
    const id = decodeURIComponent(taskAction[1]);
    const open = tasks.find((t) => t.id === id);
    const done = doneTasks.find((t) => t.id === id);
    const found = open ?? done;
    if (!found) return json({ detail: "Task not found" }, 404);
    if (method === "DELETE") {
      tasks = tasks.filter((t) => t.id !== id);
      doneTasks = doneTasks.filter((t) => t.id !== id);
      return json({ status: "removed" });
    }
    if (method === "PATCH") {
      const edited = { ...found, ...body };
      tasks = tasks.map((t) => (t.id === id ? edited : t));
      doneTasks = doneTasks.map((t) => (t.id === id ? edited : t));
      return json(edited);
    }
    if (method === "POST" && taskAction[2] === "complete") {
      if (done) return json(done);
      const finished = { ...found, completed_at: now() };
      tasks = tasks.filter((t) => t.id !== id);
      doneTasks = [finished, ...doneTasks];
      return json(finished);
    }
    if (method === "POST" && taskAction[2] === "reopen") {
      const reopened = { ...found, completed_at: null };
      doneTasks = doneTasks.filter((t) => t.id !== id);
      tasks = [...tasks.filter((t) => t.id !== id), reopened];
      return json(reopened);
    }
  }
  const pauseAction = path.match(/^\/actions\/directives\/([^/]+)\/pause$/);
  if (pauseAction && (method === "POST" || method === "DELETE")) {
    const type = decodeURIComponent(pauseAction[1]);
    const known = new Set(Object.values(RULES).flatMap((ds) => (ds ?? []).map((d) => d.action_type)));
    if (!known.has(type)) return json({ detail: "No such directive" }, 404);
    if (method === "DELETE") {
      const { [type]: _ended, ...rest } = activePauses();
      mockPauses = rest;
      return json({ action_type: type, paused_until: null });
    }
    const minutes = body?.minutes ?? 60;
    if (!(Number.isInteger(minutes) && minutes >= 5 && minutes <= 480)) return json({ detail: "minutes must be 5-480" }, 422);
    mockPauses = { ...activePauses(), [type]: now() + minutes * 60 };
    return json({ action_type: type, paused_until: mockPauses[type] });
  }
  if (method === "DELETE" && path.startsWith("/actions/focus/passes/")) {
    const site = normalizeSite(decodeURIComponent(path.split("/").pop() ?? ""));
    if (!site) return json({ detail: "Not a website" }, 422);
    const { [site]: _ended, ...rest } = focus.passes ?? {};
    focus = { ...focus, passes: rest };
    return json(withSites(focusState()));
  }
  if (method === "DELETE" && path.startsWith("/devices/")) {
    const id = Number(path.split("/").pop());
    devices = devices.filter((d) => d.id !== id);
    return json({ status: "revoked" });
  }
  return json({ detail: `Mock has no ${method} ${path}` }, 404);
};

/* ---------- WebSocket ---------- */
class MockSocket extends EventTarget {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  readyState = 0;
  private timer: number | null = null;
  private sent = 0;
  constructor(public url: string) {
    super();
    window.setTimeout(() => {
      if (scenario === "offline") {
        this.finish(1006);
        return;
      }
      this.readyState = 1;
      this.dispatchEvent(new Event("open"));
      this.timer = window.setInterval(() => {
        if (scenario === "reconnecting" && this.sent >= 3) return; // goes silent
        current = liveState();
        this.sent++;
        this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(current) }));
      }, 2000);
    }, 300);
  }
  send() {}
  close() {
    this.finish(1000);
  }
  private finish(code: number) {
    if (this.timer) window.clearInterval(this.timer);
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.dispatchEvent(new CloseEvent("close", { code }));
  }
}
(window as unknown as { WebSocket: unknown }).WebSocket = MockSocket;

console.info(`[mock engine] scenario "${scenario}". Change with ?mock=live|high|fatigue|stuck|low|lowconf|nodata|empty|reconnecting|offline|error`);

/** Console helpers for QA: clrMock.finishPhase() ends the current Pomodoro phase now;
    clrMock.band("stuck") moves the live readings to another band (context toasts). */
(window as unknown as { clrMock: unknown }).clrMock = {
  finishPhase() {
    if (pomo.phase !== "idle") pomo = { ...pomo, start: now() - pomo.duration - pomo.pausedFor - 1, pausedAt: null };
  },
  band(name: string) {
    band = BAND[name] ?? band;
  },
};
