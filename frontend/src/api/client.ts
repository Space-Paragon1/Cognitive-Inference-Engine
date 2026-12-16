import { Capacitor } from "@capacitor/core";
import { sampleAnswer, sampleTaskQueue } from "../sample/sampleData";
import { isSampleMode } from "../sample/sampleMode";
import type { ActiveActions, AuthUser, Baseline, CheckIn, CognitiveState, DailyStats, Device, FocusPatch, FocusState, HourlyStats, PairingCode, PomodoroState, ResetLink, SessionSummary, Settings, SettingsResponse, SiteBlock, Task, TaskPatch, TaskQueue, TimelineEntry, TimerSession, TokenResponse, WeekReflection } from "../types";

// VITE_API_URL is set to the Railway backend URL in production.
// In dev: empty → requests go through Vite's proxy at /api (strips the prefix).
// In prod (mobile/Railway): requests go directly to the backend — no /api prefix needed.
const API_ROOT = (import.meta.env.VITE_API_URL as string | undefined) ?? "";
const BASE = API_ROOT || "/api";
/** Where the engine is: its address, or "/api" through the dev server's proxy. */
export const API_BASE = BASE;

// ── The sign-in ──────────────────────────────────────────────────────────────
/* A sign-in is an access token that lasts 15 minutes and a refresh token that
   renews it (and changes each time). Both are kept in this browser's or phone's
   storage. Requests renew the access token shortly before it runs out, or after
   a 401; when the engine says the sign-in has ended, listeners are told and the
   app signs out. */

const TOKEN_KEY = "clr_token";
const REFRESH_KEY = "clr_refresh";
/** Renew this long before the access token runs out. */
const RENEW_EARLY_MS = 60_000;

export function getAuthToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

/** Keep a new sign-in (or renewed tokens). */
export function saveSignIn(tokens: TokenResponse): void {
  localStorage.setItem(TOKEN_KEY, tokens.access_token);
  if (tokens.refresh_token) localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
}

export function clearAuthToken(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

/** When an access token runs out (ms), or null if it isn't a JWT we can read. */
export function tokenExpiry(token: string): number | null {
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    const json = JSON.parse(atob(part.replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: unknown };
    return typeof json.exp === "number" ? json.exp * 1000 : null;
  } catch {
    return null;
  }
}

const ended = new EventTarget();

/** Called when the engine says this sign-in has ended (signed out elsewhere, expired, password reset). */
export function onSignInEnded(listener: () => void): () => void {
  ended.addEventListener("ended", listener);
  return () => ended.removeEventListener("ended", listener);
}

function endSignInHere() {
  clearAuthToken();
  ended.dispatchEvent(new Event("ended"));
}

/** Which app is signing in, so Settings → Account can say "CLR app on Android". */
function clientName(): "web" | "android" | "ios" {
  const platform = Capacitor.getPlatform();
  return platform === "android" || platform === "ios" ? platform : "web";
}

export type Renewal = "ok" | "ended" | "offline";

let renewing: Promise<Renewal> | null = null;

/** One renewal at a time in this tab, and across tabs where the browser can lock. */
export function renewSignIn(stale: string | null = getAuthToken()): Promise<Renewal> {
  if (!renewing) {
    const run = (): Promise<Renewal> => renew(stale);
    const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
    // request() resolves with what run() resolves with; its typing wraps it once more.
    const pending: Promise<Renewal> = locks ? locks.request("clr-renew-sign-in", run).then((outcome) => outcome) : run();
    renewing = pending.finally(() => {
      renewing = null;
    });
  }
  return renewing;
}

async function renew(stale: string | null): Promise<Renewal> {
  // Another tab may have renewed while this one waited for the lock.
  const current = getAuthToken();
  if (current && current !== stale) {
    const exp = tokenExpiry(current);
    if (exp === null || exp - Date.now() > RENEW_EARLY_MS) return "ok";
  }
  const refresh = getRefreshToken();
  if (!refresh) {
    if (current) endSignInHere();
    return "ended";
  }
  let res: Response;
  try {
    res = await fetch(`${API_ROOT}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
    });
  } catch {
    return "offline";
  }
  if (res.status === 401) {
    endSignInHere();
    return "ended";
  }
  if (!res.ok) return "offline";
  saveSignIn((await res.json()) as TokenResponse);
  return "ok";
}

/** The access token, renewed first if it's about to run out. */
export async function freshAccessToken(): Promise<string | null> {
  const token = getAuthToken();
  if (!token || !getRefreshToken()) return token;
  const exp = tokenExpiry(token);
  if (exp !== null && exp - Date.now() < RENEW_EARLY_MS) await renewSignIn(token);
  return getAuthToken();
}

function withAuth(init: RequestInit, token: string | null): RequestInit {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return { ...init, headers };
}

/** fetch with the sign-in: renews the token when it's due or refused, then tries once more. */
async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const token = await freshAccessToken();
  let res = await fetch(url, withAuth(init, token));
  if (res.status === 401 && token) {
    const outcome = await renewSignIn(token);
    if (outcome === "ok") res = await fetch(url, withAuth(init, getAuthToken()));
    else if (outcome === "ended") return res;
    // Still refused with a token just renewed: the sign-in has ended.
    if (res.status === 401) endSignInHere();
  }
  return res;
}

/** Sign out here: the engine ends this sign-in, so its tokens stop working everywhere. */
export async function signOut(): Promise<void> {
  const refresh = getRefreshToken();
  // This phone stops getting the account's push notifications (lib/push.ts).
  const push = localStorage.getItem(PUSH_TOKEN_KEY);
  if (push) {
    localStorage.removeItem(PUSH_TOKEN_KEY);
    await unregisterPushToken(push).catch(() => undefined);
  }
  clearAuthToken();
  if (refresh) await signOutOf(refresh);
}

/** End a sign-in by its refresh token (the delete page's sign-in, when deleting fails). */
export async function signOutOf(refresh: string): Promise<void> {
  try {
    await fetch(`${API_ROOT}/auth/logout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
      keepalive: true,
    });
  } catch {
    /* offline: it ends by itself after 30 days unused */
  }
}

// ── HTTP helpers ─────────────────────────────────────────────────────────────

async function get<T>(path: string): Promise<T> {
  if (isSampleMode()) {
    const sample = sampleAnswer(path);
    if (sample !== undefined) return sample as T;
  }
  const res = await authFetch(`${BASE}${path}`);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  const res = await authFetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function patch_<T>(path: string, body: unknown): Promise<T> {
  const res = await authFetch(`${BASE}${path}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function del(path: string): Promise<void> {
  const res = await authFetch(`${BASE}${path}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
}

function httpError(res: Response): HttpError {
  const retry = Number(res.headers.get("Retry-After"));
  return new HttpError(res.status, `${res.status} ${res.statusText}`, Number.isFinite(retry) && retry > 0 ? retry : null);
}

// ── WebSocket ────────────────────────────────────────────────────────────────

function getWsBaseUrl(): string {
  if (API_ROOT) {
    return API_ROOT.replace(/^https/, "wss").replace(/^http/, "ws");
  }
  return `ws://${window.location.hostname}:8765`;
}

/**
 * Open the live state stream. The token is sent as the first message rather
 * than in the URL, so it never shows up in proxy or server logs.
 */
export function createStateWebSocket(onMessage: (s: CognitiveState) => void): WebSocket {
  const ws = new WebSocket(`${getWsBaseUrl()}/state/ws`);
  ws.addEventListener("open", () => {
    // The engine gives 5 seconds for this; renewing first takes far less.
    void freshAccessToken().then((token) => {
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "auth", token: token ?? "" }));
    });
  });
  ws.addEventListener("message", (e) => onMessage(JSON.parse(e.data) as CognitiveState));
  return ws;
}

// ── Auth ─────────────────────────────────────────────────────────────────────

/** A failed auth request, with the status so the forms can word the error. */
export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
    /** Seconds from Retry-After on a 429. */
    public retryAfter: number | null = null
  ) {
    super(message);
    this.name = "HttpError";
  }
}

async function authPost<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_ROOT}/auth/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { detail?: unknown };
    const retry = Number(res.headers.get("Retry-After"));
    throw new HttpError(res.status, typeof data.detail === "string" ? data.detail : `${res.status} ${res.statusText}`, Number.isFinite(retry) && retry > 0 ? retry : null);
  }
  return res.json() as Promise<T>;
}

export const login = (email: string, password: string) => authPost<TokenResponse>("login", { email, password, client: clientName() });

export const register = (email: string, password: string) => authPost<TokenResponse>("register", { email, password, client: clientName() });

export const getMe = () =>
  authFetch(`${API_ROOT}/auth/me`).then((r) => {
    if (!r.ok) throw new HttpError(r.status, r.status === 401 ? "Unauthorized" : `${r.status} ${r.statusText}`);
    return r.json() as Promise<AuthUser>;
  });

/** Onboarding is finished (or skipped): kept on the account, so no device shows it again. */
export const postOnboarded = () =>
  authFetch(`${API_ROOT}/auth/me/onboarded`, { method: "POST" }).then((r) => {
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    return r.json() as Promise<AuthUser>;
  });

// ── Where the student is signed in ──────────────────────────────────────────

export interface SignIn {
  id: number;
  /** "Chrome on macOS", "CLR app on Android". */
  label: string;
  created_at: number;
  last_used_at: number;
  /** This browser or phone. */
  current: boolean;
}

export async function listSignIns(): Promise<SignIn[]> {
  const res = await authFetch(`${API_ROOT}/auth/me/sign-ins`);
  if (!res.ok) throw httpError(res);
  return ((await res.json()) as { sign_ins: SignIn[] }).sign_ins;
}

/** Sign out of one other place. 404 if it had already ended. */
export async function endSignIn(id: number): Promise<void> {
  const res = await authFetch(`${API_ROOT}/auth/me/sign-ins/${id}`, { method: "DELETE" });
  if (!res.ok) throw httpError(res);
}

/** Sign out everywhere else; this one stays signed in. How many ended. */
export async function endOtherSignIns(): Promise<number> {
  const res = await authFetch(`${API_ROOT}/auth/me/sign-ins/end-others`, { method: "POST" });
  if (!res.ok) throw httpError(res);
  return ((await res.json()) as { signed_out: number }).signed_out;
}

export async function forgotPassword(email: string): Promise<void> {
  await authPost<unknown>("forgot-password", { email });
}

export const resetPassword = (token: string, newPassword: string) => authPost<TokenResponse>("reset-password", { token, new_password: newPassword, client: clientName() });

/** "Export my data": a file the engine writes. 429 (with Retry-After) after 10 in an hour. */
async function exportFile(path: string): Promise<string> {
  const res = await authFetch(`${API_ROOT}/auth/${path}`);
  if (!res.ok) throw httpError(res);
  return res.text();
}

/** Everything the engine stores about the student, as JSON. */
export const getExport = () => exportFile("me/export");

/** The whole timeline as CSV. */
export const getTimelineCsv = () => exportFile("me/export/timeline.csv");

/** Deletes the account and everything CLR stores about it. Needs the password again:
    403 when it's wrong, 429 (with Retry-After) after 5 tries in 15 minutes. */
export async function deleteAccount(password: string, token?: string): Promise<void> {
  const init: RequestInit = {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  };
  const url = `${API_ROOT}/auth/me/delete`;
  // A token passed in is from signing in just for this (the web page).
  const res = token ? await fetch(url, withAuth(init, token)) : await authFetch(url, init);
  if (!res.ok) throw httpError(res);
}

/** Which account a reset link is for. 400 when it's used, replaced or past its hour. */
export const checkResetLink = (token: string) => authPost<ResetLink>("reset-password/check", { token });

/** Confirms the address from the emailed link; needs no sign-in. 400 when the link is expired or not for this address any more. */
export const confirmEmail = (token: string) => authPost<{ email: string; email_verified_at: number }>("verify-email", { token });

/** Emails the signed-in student a new confirmation link. 429 (with Retry-After) after 5 an hour; 503 when the engine can't send email. */
export async function sendEmailConfirmation(): Promise<{ sent: boolean }> {
  const res = await authFetch(`${API_ROOT}/auth/me/verify-email/send`, { method: "POST" });
  if (!res.ok) throw httpError(res);
  return res.json() as Promise<{ sent: boolean }>;
}

// ── Feedback ───────────────────────────────────────────────────────────────

export type FeedbackKind = "problem" | "idea" | "other";
export const FEEDBACK_MAX = 2000;

/** Help and feedback: kept with the account. Throws HttpError (429 after 5 an hour). */
export async function sendFeedback(kind: FeedbackKind, message: string, mayContact: boolean): Promise<void> {
  const res = await authFetch(`${BASE}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, message, may_contact: mayContact, client: clientName() }),
  });
  if (!res.ok) throw httpError(res);
}

// ── Personal baseline ──────────────────────────────────────────────────────

export const getBaseline = () => get<Baseline>("/timeline/baseline");

// ── Push notifications ──────────────────────────────────────────────────────

/** Where the phone's push address is kept once the engine has it (lib/push.ts). */
export const PUSH_TOKEN_KEY = "clr_push_token";

export interface PushStatus {
  configured: boolean;
  phones: number;
}

export const getPushStatus = () => get<PushStatus>("/push");

/** Keep this phone's push address, with its "Load stayed high" switch. */
export const registerPushToken = (token: string, overload: boolean) =>
  post<PushStatus>("/push/register", { token, platform: "android", overload });

export async function unregisterPushToken(token: string): Promise<void> {
  const res = await authFetch(`${BASE}/push/unregister`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
    keepalive: true,
  });
  if (!res.ok) throw httpError(res);
}

/** Send "Notifications work" to each of the student's phones. Throws HttpError (503: not set up). */
export async function sendTestPush(): Promise<{ phones: number; reached: number }> {
  const res = await authFetch(`${BASE}/push/test`, { method: "POST" });
  if (!res.ok) throw httpError(res);
  return res.json() as Promise<{ phones: number; reached: number }>;
}

// ── Check-ins ──────────────────────────────────────────────────────────────

/** "How loaded do you feel?" (1 to 5), kept with CLR's estimate right now. Throws HttpError (429 after 30 an hour). */
export async function postCheckIn(felt: number, prompted: boolean): Promise<CheckIn> {
  // Sample readings must never become labels for the load model.
  if (isSampleMode()) throw new Error("Check-ins are paused while sample data is showing.");
  const res = await authFetch(`${BASE}/check-ins`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ felt, prompted, client: clientName() }),
  });
  if (!res.ok) throw httpError(res);
  return res.json() as Promise<CheckIn>;
}

/** The newest check-ins (newest first) and how many there are in all. */
export const listCheckIns = (limit = 1) => get<{ check_ins: CheckIn[]; total: number }>(`/check-ins?limit=${limit}`);

export const undoCheckIn = (id: number) => del(`/check-ins/${id}`);

// ── Telemetry ──────────────────────────────────────────────────────────────

/** Events this app collects itself (the phone, on Android), sent with the student's sign-in. */
export const postTelemetry = (events: { source: string; type: string; timestamp?: number; data?: Record<string, unknown> }[]) =>
  post<{ accepted: number; total: number }>("/telemetry/batch", events);

// ── State ──────────────────────────────────────────────────────────────────

export const getState = () => get<CognitiveState>("/state");

/** The student's own reading, even in sample mode (to notice their data arriving). */
export async function getOwnState(): Promise<CognitiveState> {
  const res = await authFetch(`${BASE}/state`);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<CognitiveState>;
}

// ── Timeline ───────────────────────────────────────────────────────────────

export const getTimeline = (params?: {
  since?: number;
  until?: number;
  source?: string;
  limit?: number;
}) => {
  const q = new URLSearchParams();
  if (params?.since) q.set("since", String(params.since));
  if (params?.until) q.set("until", String(params.until));
  if (params?.source) q.set("source", params.source);
  if (params?.limit) q.set("limit", String(params.limit));
  const qs = q.toString() ? `?${q.toString()}` : "";
  return get<TimelineEntry[]>(`/timeline${qs}`);
};

export const getLoadHistory = (windowS = 300) =>
  get<{ scores: number[]; window_seconds: number; count: number }>(
    `/timeline/load-history?window_s=${windowS}`
  );

export const getSessions = (params?: {
  since?: number;
  until?: number;
  gap_minutes?: number;
}) => {
  const q = new URLSearchParams();
  if (params?.since) q.set("since", String(params.since));
  if (params?.until) q.set("until", String(params.until));
  if (params?.gap_minutes) q.set("gap_minutes", String(params.gap_minutes));
  const qs = q.toString() ? `?${q.toString()}` : "";
  return get<SessionSummary[]>(`/timeline/sessions${qs}`);
};

/** Per-day stats. Pass the student's time zone (`localZone()`) so days are their own calendar days. */
export const getDailyStats = (params?: { since?: number; until?: number; tz?: string }) => {
  const q = new URLSearchParams();
  if (params?.since) q.set("since", String(params.since));
  if (params?.until) q.set("until", String(params.until));
  if (params?.tz) q.set("tz", params.tz);
  const qs = q.toString() ? `?${q.toString()}` : "";
  return get<DailyStats[]>(`/timeline/stats/daily${qs}`);
};

/** Focus by local hour ("Your best hours"), in the student's time zone. */
export const getHourlyStats = (params: { since: number; until: number; tz: string }) => {
  const q = new URLSearchParams({ since: String(params.since), until: String(params.until), tz: params.tz });
  return get<HourlyStats[]>(`/timeline/stats/hourly?${q.toString()}`);
};

// ── Weekly reflection ──────────────────────────────────────────────────────

/** The week's reflection from the engine. Sample data has none (the app writes one from the sample week). */
export const getReflection = (weekStart: string, tz: string): Promise<WeekReflection | null> => {
  if (isSampleMode()) return Promise.resolve(null);
  const q = new URLSearchParams({ week_start: weekStart, tz });
  return get<WeekReflection>(`/insights/reflection?${q.toString()}`);
};

/** "Not helpful" (false) on a week's reflection, with the ids of what it showed; null clears it (Undo). */
export async function sendReflectionFeedback(weekStart: string, helpful: boolean | null, observations: string[]): Promise<void> {
  if (isSampleMode()) return;
  const res = await authFetch(`${BASE}/insights/reflection/feedback`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ week_start: weekStart, helpful, observations }),
  });
  if (!res.ok) throw httpError(res);
}

// ── Actions ────────────────────────────────────────────────────────────────

export const getFocusState = () => get<FocusState>("/actions/focus");
export const startFocus = (durationMinutes = 25, blockTabs = true) =>
  post<FocusState>("/actions/focus/start", { duration_minutes: durationMinutes, block_tabs: blockTabs });
export const stopFocus = () => post<FocusState>("/actions/focus/stop");
/** Add time to the running focus session, or switch its tab blocking; it keeps its id and passes. */
export const updateFocus = (patch: FocusPatch) => patch_<FocusState>("/actions/focus", patch);

/** Block sites until `until` (epoch s, 1 hour to 366 days away), or change the running block. */
export async function setSiteBlock(sites: string[], until: number): Promise<SiteBlock> {
  const res = await authFetch(`${BASE}/actions/site-block`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sites, until }),
  });
  if (!res.ok) throw httpError(res);
  return res.json() as Promise<SiteBlock>;
}
/** End the block early. */
export async function endSiteBlock(): Promise<SiteBlock> {
  const res = await authFetch(`${BASE}/actions/site-block`, { method: "DELETE" });
  if (!res.ok) throw httpError(res);
  return res.json() as Promise<SiteBlock>;
}

/** Focus-mode sessions and Pomodoro runs started at or after ``since`` (epoch s), newest first. */
export const getTimerSessions = (since?: number) =>
  get<{ sessions: TimerSession[] }>(`/actions/sessions${since ? `?since=${since}` : ""}`).then((r) => r.sessions);

export const getPomodoro = () => get<PomodoroState>("/actions/pomodoro");
export const startPomodoro = () => post<PomodoroState>("/actions/pomodoro/start");
export const stopPomodoro = () => post<PomodoroState>("/actions/pomodoro/stop");
export const pausePomodoro = () => post<PomodoroState>("/actions/pomodoro/pause");
export const resumePomodoro = () => post<PomodoroState>("/actions/pomodoro/resume");
/** End the current phase now: focus goes to its break, a break to the next focus. */
export const skipPomodoro = () => post<PomodoroState>("/actions/pomodoro/skip");
/** A break now. With no Pomodoro running it is a standalone break; during focus it
 * replaces that phase; on a break it changes the length. Left out, the length is the
 * student's short (or, with long, long) break. */
export const takeBreak = (opts: { minutes?: number; long?: boolean } = {}) =>
  post<PomodoroState>("/actions/pomodoro/break", opts);

/** In sample mode, in the order the sample load suggests (the tasks are still the student's own). */
export const getTasks = () => get<TaskQueue>("/actions/tasks").then((q) => (isSampleMode() ? sampleTaskQueue(q) : q));
export const addTask = (task: Omit<Task, "tags"> & { tags?: string[] }) =>
  post<Task>("/actions/tasks", { ...task, tags: task.tags ?? [] });
export const removeTask = (id: string) => del(`/actions/tasks/${encodeURIComponent(id)}`);
/** Mark a task done; the engine keeps it with when it was done. */
export const completeTask = (id: string) => post<Task>(`/actions/tasks/${encodeURIComponent(id)}/complete`);
/** Put a done task back in the queue. */
export const reopenTask = (id: string) => post<Task>(`/actions/tasks/${encodeURIComponent(id)}/reopen`);
export const updateTask = (id: string, patch: TaskPatch) => patch_<Task>(`/actions/tasks/${encodeURIComponent(id)}`, patch);
/** Done tasks since a time (epoch seconds), most recent first. */
export const getCompletedTasks = (since: number) =>
  get<{ tasks: Task[] }>(`/actions/tasks/completed?since=${Math.floor(since)}&limit=200`);

export const getDirectives = () => get<ActiveActions>("/actions/directives");
/** Pause one directive (default an hour). Pausing delay_hard_tasks undoes the deferral. */
export const pauseDirective = (type: string, minutes?: number) =>
  post<{ action_type: string; paused_until: number }>(`/actions/directives/${encodeURIComponent(type)}/pause`, minutes ? { minutes } : {});
/** End a pause now. */
export const resumeDirective = (type: string) => del(`/actions/directives/${encodeURIComponent(type)}/pause`);

// ── Settings ────────────────────────────────────────────────────────────────

export const getSettings = () => get<SettingsResponse>("/settings");
export async function putSettings(patch: Partial<Settings>): Promise<{ settings: Settings }> {
  const res = await authFetch(`${BASE}/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { detail?: unknown };
    throw new Error(typeof data.detail === "string" ? data.detail : `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<{ settings: Settings }>;
}

// ── Devices (plugin pairing) ────────────────────────────────────────────────

export const createPairingCode = () => post<PairingCode>("/devices/pairing-code");
export const listDevices = () => get<Device[]>("/devices");
export const revokeDevice = (id: number) => del(`/devices/${id}`);

/** The engine URL plugins should be pointed at (shown next to the pairing code). */
export function engineUrlForPlugins(): string {
  return API_ROOT || "http://127.0.0.1:8765";
}

// ── Do Not Disturb ──────────────────────────────────────────────────────────

/** The student's Do Not Disturb setting, the same on every device. */
export const getDnD = () => get<{ enabled: boolean }>("/actions/dnd");
export const setDnD = (enabled: boolean) =>
  post<{ enabled: boolean; ok: boolean }>("/actions/dnd", { enabled });
