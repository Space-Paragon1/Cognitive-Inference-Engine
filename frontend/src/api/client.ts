import type { ActiveActions, AuthUser, CognitiveState, DailyStats, Device, FocusPatch, FocusState, HourlyStats, PairingCode, PomodoroState, ResetLink, SessionSummary, Settings, SettingsResponse, Task, TaskPatch, TaskQueue, TimelineEntry, TimerSession, TokenResponse } from "../types";

// VITE_API_URL is set to the Railway backend URL in production.
// In dev: empty → requests go through Vite's proxy at /api (strips the prefix).
// In prod (mobile/Railway): requests go directly to the backend — no /api prefix needed.
const API_ROOT = (import.meta.env.VITE_API_URL as string | undefined) ?? "";
const BASE = API_ROOT || "/api";

// ── Token storage ────────────────────────────────────────────────────────────

const TOKEN_KEY = "clr_token";

export function getAuthToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setAuthToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearAuthToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

// ── HTTP helpers ─────────────────────────────────────────────────────────────

function authHeaders(): Record<string, string> {
  const token = getAuthToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function patch_<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function del(path: string): Promise<void> {
  const res = await fetch(`${BASE}${path}`, { method: "DELETE", headers: authHeaders() });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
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
    ws.send(JSON.stringify({ type: "auth", token: getAuthToken() ?? "" }));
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

export const login = (email: string, password: string) => authPost<TokenResponse>("login", { email, password });

export const register = (email: string, password: string) => authPost<TokenResponse>("register", { email, password });

export const getMe = () =>
  fetch(`${API_ROOT}/auth/me`, { headers: authHeaders() }).then((r) => {
    if (!r.ok) throw new Error("Unauthorized");
    return r.json() as Promise<AuthUser>;
  });

/** Onboarding is finished (or skipped): kept on the account, so no device shows it again. */
export const postOnboarded = () =>
  fetch(`${API_ROOT}/auth/me/onboarded`, { method: "POST", headers: authHeaders() }).then((r) => {
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    return r.json() as Promise<AuthUser>;
  });

export async function forgotPassword(email: string): Promise<void> {
  await authPost<unknown>("forgot-password", { email });
}

export const resetPassword = (token: string, newPassword: string) => authPost<TokenResponse>("reset-password", { token, new_password: newPassword });

/** "Export my data": a file the engine writes. 429 (with Retry-After) after 10 in an hour. */
async function exportFile(path: string): Promise<string> {
  const res = await fetch(`${API_ROOT}/auth/${path}`, { headers: authHeaders() });
  if (!res.ok) {
    const retry = Number(res.headers.get("Retry-After"));
    throw new HttpError(res.status, `${res.status} ${res.statusText}`, Number.isFinite(retry) && retry > 0 ? retry : null);
  }
  return res.text();
}

/** Everything the engine stores about the student, as JSON. */
export const getExport = () => exportFile("me/export");

/** The whole timeline as CSV. */
export const getTimelineCsv = () => exportFile("me/export/timeline.csv");

/** Deletes the account and everything CLR stores about it. Needs the password again:
    403 when it's wrong, 429 (with Retry-After) after 5 tries in 15 minutes. */
export async function deleteAccount(password: string, token: string | null = getAuthToken()): Promise<void> {
  const res = await fetch(`${API_ROOT}/auth/me/delete`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ password }),
  });
  if (!res.ok) {
    const retry = Number(res.headers.get("Retry-After"));
    throw new HttpError(res.status, `${res.status} ${res.statusText}`, Number.isFinite(retry) && retry > 0 ? retry : null);
  }
}

/** Which account a reset link is for. 400 when it's used, replaced or past its hour. */
export const checkResetLink = (token: string) => authPost<ResetLink>("reset-password/check", { token });

/** Confirms the address from the emailed link; needs no sign-in. 400 when the link is expired or not for this address any more. */
export const confirmEmail = (token: string) => authPost<{ email: string; email_verified_at: number }>("verify-email", { token });

/** Emails the signed-in student a new confirmation link. 429 (with Retry-After) after 5 an hour; 503 when the engine can't send email. */
export async function sendEmailConfirmation(): Promise<{ sent: boolean }> {
  const res = await fetch(`${API_ROOT}/auth/me/verify-email/send`, { method: "POST", headers: authHeaders() });
  if (!res.ok) {
    const retry = Number(res.headers.get("Retry-After"));
    throw new HttpError(res.status, `${res.status} ${res.statusText}`, Number.isFinite(retry) && retry > 0 ? retry : null);
  }
  return res.json() as Promise<{ sent: boolean }>;
}

// ── State ──────────────────────────────────────────────────────────────────

export const getState = () => get<CognitiveState>("/state");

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

// ── Actions ────────────────────────────────────────────────────────────────

export const getFocusState = () => get<FocusState>("/actions/focus");
export const startFocus = (durationMinutes = 25, blockTabs = true) =>
  post<FocusState>("/actions/focus/start", { duration_minutes: durationMinutes, block_tabs: blockTabs });
export const stopFocus = () => post<FocusState>("/actions/focus/stop");
/** Add time to the running focus session, or switch its tab blocking; it keeps its id and passes. */
export const updateFocus = (patch: FocusPatch) => patch_<FocusState>("/actions/focus", patch);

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

export const getTasks = () => get<TaskQueue>("/actions/tasks");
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
  const res = await fetch(`${BASE}/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders() },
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
