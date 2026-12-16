export interface LoadBreakdown {
  intrinsic: number;
  extraneous: number;
  germane: number;
}

export type CognitiveContext =
  | "deep_focus"
  | "shallow_work"
  | "stuck"
  | "fatigue"
  | "recovering"
  | "unknown";

export interface CognitiveState {
  load_score: number;
  context: CognitiveContext;
  confidence: number;
  breakdown: LoadBreakdown;
  timestamp: number;
  /** "ml" when the trained model is in use, "v1" for the heuristic. */
  estimator?: "ml" | "v1";
  /** True when any telemetry arrived inside the inference window. */
  active?: boolean;
  /** Unix time each source (browser, ide, desktop, lms) was last heard from. */
  sources?: Record<string, number>;
}

export interface TimelineEntry {
  id: number | null;
  timestamp: number;
  source: string;
  event_type: string;
  load_score: number;
  context: string;
  metadata_json: string;
}

export interface Task {
  id: string;
  title: string;
  difficulty: "easy" | "medium" | "hard" | "review";
  estimated_minutes: number;
  tags: string[];
  /** When it was marked done (epoch seconds); null or absent while in the queue. */
  completed_at?: number | null;
  /** When it is due (epoch seconds), e.g. an assignment imported from the LMS. */
  due_at?: number | null;
  /** Where to open it (the assignment page in the LMS). */
  url?: string | null;
}

/** The fields of a task that can be edited. */
export type TaskPatch = Partial<Pick<Task, "title" | "difficulty" | "estimated_minutes" | "tags">>;

export interface TaskQueue {
  tasks: Task[];
  recommended_duration_minutes: number;
}

export interface FocusState {
  active: boolean;
  /** The session's id: the same while it is extended or its blocking changes. */
  session_id?: string | null;
  /** When it started (epoch s). */
  started_at?: number | null;
  elapsed_minutes: number;
  /** Its length, with any time added. */
  duration_minutes: number;
  added_minutes?: number;
  block_tabs: boolean;
  reason: string;
  /** The student's blocked-sites list (older engines leave it out). */
  blocked_sites?: string[];
  /** Passes: 3 per session, each lets one blocked site through for 5 minutes. */
  passes_used?: number;
  passes_left?: number;
  /** Passes still running: site -> when the pass ends (epoch s). */
  passes?: Record<string, number>;
  /** Sites blocked for days or months, while that lasts (older engines leave it out). */
  site_block?: SiteBlock | null;
}

/** A long block: sites kept away for days or months, focus session or not. */
export interface SiteBlock {
  active: boolean;
  sites: string[];
  /** When it started and ends (epoch s). */
  started_at: number | null;
  until: number | null;
}

/** A change to the running focus session. */
export interface FocusPatch {
  add_minutes?: number;
  block_tabs?: boolean;
}

/** One focus-mode session or Pomodoro run (Today's sessions). */
export interface TimerSession {
  id: string;
  kind: "focus" | "pomodoro";
  started_at: number;
  /** null while it is running. */
  ended_at: number | null;
  /** How long it ran (so far). */
  minutes: number;
  planned_minutes: number | null;
  /** Pomodoro: focus phases finished. */
  pomodoros: number;
  passes_used: number;
  /** Average load while it ran; null with no readings. */
  avg_load: number | null;
  dominant_context: string | null;
}

export interface PomodoroState {
  phase: "work" | "short_break" | "long_break" | "idle";
  elapsed_seconds: number;
  remaining_seconds: number;
  sessions_completed: number;
  duration_seconds: number;
  /** The phase is paused; remaining_seconds holds still until it resumes. */
  paused: boolean;
  /** A break taken with no Pomodoro running: the timer goes idle when it ends. */
  standalone?: boolean;
}

export interface SessionSummary {
  session_index: number;
  start_ts: number;
  end_ts: number;
  duration_minutes: number;
  tick_count: number;
  avg_load_score: number;
  peak_load_score: number;
  context_distribution: Record<string, number>;
  dominant_context: string;
}

export interface Settings {
  short_break_seconds: number;
  long_break_seconds: number;
  high_load_threshold: number;
  fatigue_threshold: number;
  session_gap_minutes: number;
  /** Sites focus mode blocks when tab blocking is on, as bare hosts ("reddit.com"). */
  blocked_sites: string[];
  /** How often the app asks "How loaded do you feel?" (minutes): 0 (never), 30, 60 or 120. */
  check_in_every_minutes: number;
}

/** GET /timeline/baseline: the load that's usual for this student, from their last two weeks. */
export interface Baseline {
  /** Enough readings yet: needed_minutes over needed_days. */
  ready: boolean;
  window_days: number;
  minutes: number;
  days: number;
  needed_minutes: number;
  needed_days: number;
  /** Quartiles and 90th percentile of their minute loads; null until ready. */
  low: number | null;
  usual: number | null;
  high: number | null;
  p90: number | null;
  suggested_thresholds: { high_load_threshold: number; fatigue_threshold: number } | null;
}

/** A "How loaded do you feel?" answer, kept with what CLR estimated then. */
export interface CheckIn {
  id: number;
  created_at: number;
  /** 1 very light … 5 overloaded */
  felt: number;
  /** CLR's load then; null if it had no reading. */
  load_score: number | null;
  context: string | null;
  /** The app asked, or the student checked in on their own. */
  prompted: boolean;
}

export interface SettingsResponse {
  settings: Settings;
  defaults: Settings;
}

export interface DailyStats {
  date: string;
  tick_count: number;
  session_count: number;
  avg_load_score: number;
  peak_load_score: number;
  total_session_minutes: number;
  focus_minutes: number;
  context_distribution: Record<string, number>;
}

/** One local hour of one local date, from GET /timeline/stats/hourly. */
export interface HourlyStats {
  /** YYYY-MM-DD in the time zone asked for. */
  date: string;
  /** 0–23 in that time zone. */
  hour: number;
  minutes: number;
  focus_minutes: number;
  avg_load_score: number;
}

export interface ActionDirective {
  action_type: string;
  params: Record<string, unknown>;
  priority: number;
  reason: string;
  /** Set when the student paused it: when the pause ends (epoch s). */
  paused_until?: number | null;
}

export interface ActiveActions {
  directives: ActionDirective[];
  /** Directives that apply now but the student paused (older engines leave it out). */
  paused?: ActionDirective[];
  load_score: number;
  context: string;
}

export interface AuthUser {
  id: number;
  email: string;
  created_at: number;
  /** When onboarding was finished or skipped, on any device; null until then. */
  onboarded_at?: number | null;
  /** When the email address was confirmed; null until then. */
  email_verified_at?: number | null;
}

/** Who a password-reset link is for, and until when it works (epoch seconds). */
export interface ResetLink {
  email: string;
  expires_at: number;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  /** Seconds the access token lasts. */
  expires_in?: number;
  /** Renews the sign-in at /auth/refresh; changes each time. */
  refresh_token?: string;
}

export interface PairingCode {
  code: string;
  expires_at: number;
}

export interface Device {
  id: number;
  name: string;
  kind: "browser" | "ide" | "desktop" | "lms" | "other";
  created_at: number;
  last_seen_at: number | null;
}

/** One observation in the weekly reflection: the rule that wrote it, its text, and the words to show in bold. */
export interface ReflectionObservation {
  id: string;
  text: string;
  strong: string;
}

/** GET /insights/reflection: a week's reflection, worked out on the engine from the student's own readings. */
export interface WeekReflection {
  week_start: string;
  ready: boolean;
  observations: ReflectionObservation[];
  focus_minutes: number;
  writer: string;
  /** What the student said about it: false for "Not helpful"; null for nothing. */
  helpful: boolean | null;
}
