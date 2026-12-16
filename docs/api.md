# API Reference

Base URL: `https://cognitive-inference-engine-production.up.railway.app` (the hosted engine), or `http://127.0.0.1:8765` when you run it yourself.

Interactive docs: [`/api-docs/`](https://pretty-grace-production-e75e9439.up.railway.app/api-docs/) on the web app lists every route with its fields, and "Try it" sends real requests to the hosted engine. It reads `frontend/public/api-docs/openapi.json`, which `python scripts/export_openapi.py` writes from the engine (CI fails if it's out of date). A local engine also serves Swagger UI at `http://127.0.0.1:8765/docs`; the hosted one doesn't.

Most routes need a sign-in: `POST /auth/login` (below) gives an access token, sent as `Authorization: Bearer <token>`. Paired sources (the extensions, the desktop agent) send their device token the same way.

---

## Health

### `GET /health`

No sign-in. The uptime check (`scripts/uptime_check.py`) reads it every 15 minutes.

```json
{
  "status": "ok",
  "version": "0.4.0",
  "estimator": "ml",
  "active_engines": 3,
  "ticks": { "rounds": 150, "engines": 3, "last_ms": 4.2, "p95_ms": 6.8, "max_ms": 12.1, "late": 0 },
  "commit": "fc71c31",
  "errors_last_hour": { "engine": 0, "apps": 2 }
}
```

| Field | Description |
|---|---|
| `estimator` | `ml` with the bundled model, `v1` with the rule-based estimator |
| `active_engines` | Students with a live engine in memory |
| `ticks` | The last 150 rounds of readings (every 2 seconds the engine works out each active student's load, one after another): how many engines the last round had, how long it took (last, 95th percentile, longest), and how many ran past the 2 seconds, which means readings arrive late. `{"rounds": 0}` until the first round |
| `commit` | The commit Railway deployed (`null` when not on Railway) |
| `errors_last_hour` | The engine's own failures (requests that ended in a 5xx) and the apps' crash reports, kept in memory for an hour |

### `POST /errors`

An app reports a crash (`frontend/src/lib/errorReports.ts`). No sign-in, since an app can fail before or during sign-in; 30 an hour per address. Answers 204. Nothing is saved: the report is counted on `/health` for an hour and written to the log.

```json
{ "source": "web", "where": "tasks", "kind": "TypeError", "message": "x is undefined", "version": "0.4.0" }
```

`source` is `web`, `android`, `ios`, `extension`, `vscode` or `desktop` (anything else counts as `web`). `where` is the screen, without ids; the app blanks email addresses and links in `message`.

---

## Accounts

| Endpoint | Method | Sign-in | Description |
|---|---|---|---|
| `/auth/register` | POST | — | `{"email", "password"}`: create the account, email a confirmation link, and sign in (access and refresh tokens) |
| `/auth/login` | POST | — | `{"email", "password"}`: an access token (15 minutes) and a refresh token that keeps the sign-in going |
| `/auth/refresh` | POST | — | `{"refresh_token"}`: new tokens. The refresh token changes each time; the one just replaced works for 30 more seconds, and using it after that ends the sign-in. 401 once the sign-in has ended |
| `/auth/logout` | POST | — | `{"refresh_token"}`: sign out here. Its access token stops working too |
| `/auth/me` | GET | required | The account, with `onboarded_at` and `email_verified_at` |
| `/auth/me/onboarded` | POST | required | Record that onboarding is finished, so no device shows it again |
| `/auth/me/sign-ins` | GET | required | Where the student is signed in, most recently used first, marking this one |
| `/auth/me/sign-ins/{id}` | DELETE | required | Sign out of one place |
| `/auth/me/sign-ins/end-others` | POST | required | Sign out everywhere else; paired sources stay connected (see Devices) |
| `/auth/me/export` | GET | required | Everything CLR stores about the student, as one JSON file (10 an hour) |
| `/auth/me/export/timeline.csv` | GET | required | The whole timeline as CSV (counts towards the same limit) |
| `/auth/me/delete` | POST | required | `{"password"}`: delete the account and everything stored about it; 403 if the password is wrong |
| `/auth/me/verify-email/send` | POST | required | Email a new confirmation link (5 an hour) |
| `/auth/verify-email` | POST | — | `{"token"}` from the emailed link: confirm the address; 400 if the link no longer works |
| `/auth/forgot-password` | POST | — | `{"email"}`: email a reset link if the account exists. The answer is the same either way |
| `/auth/reset-password/check` | POST | — | `{"token"}`: which account the link is for and until when it works |
| `/auth/reset-password` | POST | — | `{"token", "new_password"}`: set the password, end every sign-in, and sign in here |

Sign-in, reset, delete and export attempts are rate limited per address and account (429 with `Retry-After`).

---

## Devices

Paired sources: the browser extension, LMS connector, VS Code extension and desktop agent. The app makes a code; the source claims it for a long-lived device token, which it sends as `Authorization: Bearer <device token>`. Device tokens can send telemetry and read the state, timer and directives, but not the account.

| Endpoint | Method | Sign-in | Description |
|---|---|---|---|
| `/devices/pairing-code` | POST | student | A single-use code like `K7QM-9TXR` (201), replacing any older one |
| `/devices/claim` | POST | — | `{"code", "name", "kind"}`, where `kind` is `browser`, `ide`, `desktop`, `lms` or `other`: a device token (shown only once), the device and the account's email (201) |
| `/devices` | GET | student | The student's paired sources, newest first |
| `/devices/{id}` | DELETE | student | Disconnect one; its token stops working straight away (404 if it isn't theirs) |
| `/devices/whoami` | GET | either | Whose account a token is for, and which device if it is a device token |
| `/devices/self` | DELETE | device | A source disconnects itself (400 for a student's sign-in token) |

---

## Feedback

### `POST /feedback`

Help and feedback in the app. Signed-in students only (paired devices get 403); 5 an hour.

```json
{ "kind": "problem", "message": "The timer froze after a break.", "may_contact": true, "client": "android" }
```

`kind` is `problem`, `idea` or `other`; `client` is `web`, `android` or `ios`. Answers 201.

---

## Cognitive State

### `GET /state`

Returns the current cognitive load snapshot.

**Response**
```json
{
  "load_score": 0.72,
  "context": "stuck",
  "confidence": 0.85,
  "breakdown": {
    "intrinsic": 0.45,
    "extraneous": 0.81,
    "germane": 0.12
  },
  "timestamp": 1700000000.123
}
```

| Field | Type | Description |
|---|---|---|
| `load_score` | float 0–1 | Overall cognitive load (0 = none, 1 = maximum) |
| `context` | string | `deep_focus` `shallow_work` `stuck` `fatigue` `recovering` `unknown` |
| `confidence` | float 0–1 | Estimator confidence (rises as history accumulates) |
| `breakdown.intrinsic` | float | Task complexity component |
| `breakdown.extraneous` | float | Distraction/switching component |
| `breakdown.germane` | float | Productive engagement component |

### `WS /state/ws`

WebSocket stream. Pushes the same JSON shape as `GET /state` every 2 seconds. The app uses this for live updates. The first message must sign in; the socket closes with 4001 if the token is missing or wrong, or once the sign-in is signed out.

```js
const ws = new WebSocket("wss://cognitive-inference-engine-production.up.railway.app/state/ws");
ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));
ws.onmessage = (e) => console.log(JSON.parse(e.data));
```

---

## Telemetry

### `POST /telemetry/event`

Ingest a single event from a plugin.

**Body**
```json
{
  "source": "browser",
  "type": "TAB_SWITCH",
  "timestamp": 1700000000.123,
  "data": {
    "fromUrl": "https://reddit.com",
    "toUrl": "https://arxiv.org/abs/1234"
  }
}
```

| Field | Required | Values |
|---|---|---|
| `source` | yes | `browser` `ide` `desktop` |
| `type` | yes | See event type tables below |
| `timestamp` | no | Unix float, defaults to now |
| `data` | no | Event-specific payload |

**Response**: `202 Accepted` `{"status": "accepted"}`

**Errors**:
- `400` — unknown source
- `422` — unknown event type for that source

### `POST /telemetry/batch`

Ingest multiple events at once (preferred for plugins that buffer).

**Body**: array of event objects (same shape as above)

**Response**: `202 Accepted` `{"accepted": 3, "total": 3}`

---

### Browser event types

| `type` | Description | Key `data` fields |
|---|---|---|
| `TAB_SWITCH` | Active tab changed | `fromUrl`, `toUrl` |
| `NAVIGATION` | Page navigation completed | `url` |
| `PAGE_SCROLL` | User scrolled | `deltaY`, `url` |
| `FOCUS_LOST` | Browser lost focus | — |
| `FOCUS_GAINED` | Browser gained focus | — |
| `IDLE_START` | Browser idle detected | `state` |
| `IDLE_END` | User became active | — |

### IDE event types

| `type` | Description | Key `data` fields |
|---|---|---|
| `COMPILE_ERROR` | Build/lint error | `errorCount`, `language`, `file` |
| `COMPILE_SUCCESS` | Build passed | `language` |
| `FILE_SAVE` | File saved | `language`, `file` |
| `FILE_SWITCH` | Active file changed | `language`, `file` |
| `KEYSTROKE` | Key pressed | `intervalMs` (ms since last key) |
| `DEBUG_START` | Debug session started | — |
| `DEBUG_STOP` | Debug session ended | — |
| `TEST_FAIL` | Test run failed | `errorCount` |
| `TEST_PASS` | Test run passed | — |
| `TERMINAL_CMD` | Terminal command run | `command` |

### Desktop event types

| `type` | Description | Key `data` fields |
|---|---|---|
| `WINDOW_FOCUS` | App window focused | `app`, `title` |
| `WINDOW_BLUR` | App window lost focus | `app` |
| `MOUSE_IDLE` | Mouse/keyboard idle | — |
| `MOUSE_ACTIVE` | Activity resumed | — |
| `SCREEN_LOCK` | Screen locked | — |
| `SCREEN_UNLOCK` | Screen unlocked | — |

---

## Actions

### `GET /actions/directives`

Returns the routing engine's current recommended actions. Paired devices may
read it with their device token (the VS Code status bar lists the directives in
its tooltip). Directives the
student paused are listed under `paused` instead, with `paused_until` (epoch
seconds). Every running pause is listed there, whether or not its directive
would be issued right now, because its effect stays off either way.

**Response**
```json
{
  "directives": [
    {
      "action_type": "suggest_task",
      "params": { "type": "review", "difficulty": "easy" },
      "priority": 2,
      "reason": "Surface prerequisite material",
      "paused_until": null
    }
  ],
  "paused": [
    {
      "action_type": "suppress_notifications",
      "params": {},
      "priority": 1,
      "reason": "Student is stuck — eliminate interruptions",
      "paused_until": 1796598600.0
    }
  ],
  "load_score": 0.78,
  "context": "stuck"
}
```

### Pausing a directive

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/actions/directives/{action_type}/pause` | POST | `{"minutes": 60}` (optional, 5 to 480; default 60) | Pause one directive. It isn't issued until the pause ends, and its effect stops too. Pausing again restarts the pause. Returns `{"action_type", "paused_until"}` |
| `/actions/directives/{action_type}/pause` | DELETE | — | End the pause now. Returns `paused_until: null` |

Pauses are stored per student, so they hold on every device and across
restarts. An `action_type` the rules can't issue gives 404. Signed-in students
only (not device tokens).

Pausing `delay_hard_tasks` is "Undo" on the app's Hard tasks deferred card:
while it's paused, the task queue keeps its normal order at high load
(medium, then hard, then review, then easy) instead of moving hard tasks down.

### Focus Mode

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/actions/focus` | GET | — | Get focus state |
| `/actions/focus/start` | POST | `{"duration_minutes": 25, "block_tabs": true, "reason": ""}` | Start a new session (one that is running ends first) |
| `/actions/focus` | PATCH | `{"add_minutes": 10}`, `{"block_tabs": false}` or both | Change the running session: add 1 to 180 minutes, or turn tab blocking on or off. It keeps its id, start time and passes. 409 when none is running |
| `/actions/focus/stop` | POST | — | End the session |
| `/actions/focus/passes` | POST | `{"site": "reddit.com"}` | Take a pass: the site is let through for 5 minutes. 3 per session; asking again while that site's pass runs is free. 409 when no session is running or all 3 are used, 422 for something that isn't a site |
| `/actions/focus/passes/{site}` | DELETE | — | End a pass early ("Back to work now"). It still counts as used |

Paired devices can use all of these with their device token: the browser extension starts and stops sessions and takes passes.

**Focus state response**
```json
{
  "active": true,
  "session_id": "4f9c2d0e8b7a4c1f9e2d3b4a5c6d7e8f",
  "started_at": 1733493600.0,
  "elapsed_minutes": 7.3,
  "duration_minutes": 35,
  "added_minutes": 10,
  "block_tabs": true,
  "reason": "Auto: deep focus detected",
  "blocked_sites": ["youtube.com", "reddit.com", "x.com"],
  "passes_used": 1,
  "passes_left": 2,
  "passes": {"reddit.com": 1733494200.0},
  "site_block": null
}
```

`duration_minutes` includes any time added. `passes` lists the passes still running, by site, with when each ends (epoch seconds).

`blocked_sites` is the student's list from [Settings](#settings), sent with every focus state so the browser extension (with its device token) knows what to block. It blocks a page when its host is on the list or under one (`reddit.com` covers `old.reddit.com`), and never the CLR app or engine.

Sessions are saved, so one that is running carries on, with its passes, after the engine restarts. One whose time ran out meanwhile is recorded as ending at its planned end.

### Long site blocks

Sites blocked for days or months, focus session or not ("Block sites for longer" on Focus). The browser extension covers them until the block ends, with no passes, and keeps covering them while the engine can't be reached. One block per student.

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/actions/site-block` | GET | — | The block, or `{"active": false, …}`. Device tokens too |
| `/actions/site-block` | PUT | `{"sites": ["instagram.com"], "until": 1797292800}` | Start a block, or change the running one (it keeps its `started_at`). `until` is 1 hour to 366 days away; 1 to 50 sites, each reduced to its host as in Settings. 422 otherwise. Signed-in student only |
| `/actions/site-block` | DELETE | — | End it early. Signed-in student only, so it can't be ended from a blocked page |

```json
{ "active": true, "sites": ["instagram.com"], "started_at": 1797033600.0, "until": 1797292800.0 }
```

The focus state carries the same object as `site_block` while a block lasts (`null` otherwise), so the extension learns of it from the focus state it already polls.

### Task Queue

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/actions/tasks` | GET | — | The queue: open tasks, ordered for the current load. Anything due within a day comes first |
| `/actions/tasks` | POST | task object | Add a task, or replace the one with the same id. Adding a done task's id puts it back in the queue |
| `/actions/tasks/{id}` | PATCH | some task fields | Change the title, difficulty, estimate (1 to 480 minutes) or tags. Only the fields sent change |
| `/actions/tasks/{id}/complete` | POST | — | Mark it done. It leaves the queue and is kept with `completed_at`. Completing it again keeps the first time |
| `/actions/tasks/{id}/reopen` | POST | — | Put a done task back in the queue (Undo) |
| `/actions/tasks/completed` | GET | — | Done tasks, most recent first. `?since=` (epoch seconds) and `?limit=` (1 to 500, default 100) |
| `/actions/tasks/{id}` | DELETE | — | Delete a task for good, open or done. An imported deadline (`lms-…`) is hidden instead, so importing again doesn't bring it back |
| `/actions/tasks/import` | POST | `{"items": [deadline, …]}` | The LMS connector's deadlines (see below). Answers `{"added": n, "updated": n}` |

The routes that name a task answer 404 for an id the student doesn't have.

**Task object**
```json
{
  "id": "uuid-or-custom-string",
  "title": "Implement binary search",
  "difficulty": "hard",
  "estimated_minutes": 25,
  "tags": ["algorithms", "cs"],
  "completed_at": null,
  "due_at": 1799999999,
  "url": "https://school.instructure.com/courses/7/assignments/41"
}
```

`difficulty` values: `easy` `medium` `hard` `review`. `completed_at` is when it was marked done (epoch seconds), or null while it is in the queue. `due_at` (epoch seconds) and `url` (`https://` or `http://` only) are optional.

**Order.** A task due within 24 hours, or overdue, goes to the top whatever the load, soonest first. The rest follow the load rule, and within a difficulty a task with a due date goes before one without, soonest first.

**Importing deadlines.** `POST /actions/tasks/import` takes up to 200 deadlines from the student's LMS. It takes the student's sign-in or a paired LMS connector's token; another kind of paired device (a browser extension, say) gets 403.

```json
{
  "items": [
    {
      "id": "lms-canvas-1a2b3c4d-quiz-9",
      "title": "Weekly quiz",
      "due_at": 1799999999,
      "url": "https://school.instructure.com/courses/8/quizzes/9",
      "kind": "quiz",
      "course": "PHYS 101"
    }
  ]
}
```

`id` starts with `lms-` and has lowercase letters, digits and hyphens only. `kind` is `assignment` (medium, 50 min), `quiz` (hard, 30 min), `exam` (hard, 60 min) or `discussion` (easy, 25 min); that sets a new task's difficulty and estimate, tagged `lms` and the course. Importing again changes only the title, due time and link, so a difficulty or estimate the student changed stays. A deadline they marked done stays done, and one they deleted stays deleted (unless they add it again by hand).

The apps show "Done today" by asking for `/actions/tasks/completed?since=` with midnight in the student's own time zone.

**Task queue response**
```json
{
  "tasks": [ ... ],
  "recommended_duration_minutes": 15
}
```

### Pomodoro

| Endpoint | Method | Description |
|---|---|---|
| `/actions/pomodoro` | GET | Get timer state |
| `/actions/pomodoro/start` | POST | Start a work session (duration set by load score) |
| `/actions/pomodoro/stop` | POST | Stop and return to idle. The next start begins a new run, counting to 4 from zero |
| `/actions/pomodoro/pause` | POST | Freeze the current phase; time paused doesn't count. 409 when idle |
| `/actions/pomodoro/resume` | POST | Continue a paused phase. 409 when idle |
| `/actions/pomodoro/skip` | POST | End the current phase now: focus goes to its break and counts as finished, a break goes to the next focus (or, for a standalone break, back to idle). 409 when idle |
| `/actions/pomodoro/break` | POST | Take a break now, with a chosen length. Body `{"minutes": 10}` (1 to 60), `{"long": true}`, both, or `{}` |

Pausing or resuming twice changes nothing. Skipping a paused phase starts the next one running.

Paired devices may read the timer (`GET /actions/pomodoro`) with their device token, for the clock in the VS Code status bar. Only the signed-in student can change it: the other routes answer 403 to a device token.

**Breaks on demand.** With no `minutes`, the break is the student's short break, or their long break with `"long": true` (both from [Settings](#settings)). With `minutes` and no `long`, it counts as a long break when it reaches the long-break length. What happens depends on the timer:

- Idle: a standalone break (`"standalone": true`). No Pomodoro run is recorded, and the timer goes back to idle when it ends or is skipped.
- Focus: the break replaces the focus phase, which doesn't count as finished, and the next focus follows it.
- On a break: the break changes length and keeps its start, so "make it a long break" adds time rather than starting over.

**Pomodoro state response**
```json
{
  "phase": "work",
  "elapsed_seconds": 423.1,
  "remaining_seconds": 1076.9,
  "sessions_completed": 2,
  "duration_seconds": 1500,
  "paused": false,
  "standalone": false
}
```

`phase` values: `work` `short_break` `long_break` `idle`. `standalone` is true for a break taken with no Pomodoro running.

### Timer sessions

| Endpoint | Method | Description |
|---|---|---|
| `/actions/sessions` | GET | Focus-mode sessions and Pomodoro runs, newest first. `?since=` (epoch seconds) and `?limit=` (1 to 200, default 50). Signed-in users only |

A Pomodoro run lasts from Start to Stop, through its focus phases and breaks. The apps show Today's sessions by asking with midnight in the student's own time zone as `since`.

**Sessions response**
```json
{
  "sessions": [
    {
      "id": "9b1e6c3d2a4f4e0b8c7d6e5f4a3b2c1d",
      "kind": "pomodoro",
      "started_at": 1733497200.0,
      "ended_at": null,
      "minutes": 52.4,
      "planned_minutes": null,
      "pomodoros": 2,
      "passes_used": 0,
      "avg_load": 0.58,
      "dominant_context": "deep_focus"
    }
  ]
}
```

`kind` is `focus` (focus mode) or `pomodoro`. `ended_at` is null while it runs, and `minutes` is how long it has run so far. `planned_minutes` is a focus session's length with time added; `pomodoros` is how many focus phases a run finished. `avg_load` and `dominant_context` come from the engine's readings while it ran, and are null when there were none.

### Do Not Disturb

| Endpoint | Method | Description |
|---|---|---|
| `/actions/dnd` | GET | The student's setting: `{"enabled": false}`. The same on every device |
| `/actions/dnd` | POST | `{"enabled": true}` turns it on and remembers it |

The POST answers `{"enabled": true, "ok": false}`. `ok` is true only when the engine runs on the student's own computer and changed that computer's setting too; a hosted engine never touches its server's OS. The apps pause CLR's own alerts while it is on either way.

---

## Timeline

### `GET /timeline`

Query the cognitive activity log: the engine's own `inference_tick` rows
(source `engine`, every 2 s while the student is observed), and the source
events kept for the event log.

**Query parameters**

| Param | Type | Description |
|---|---|---|
| `since` | float | Unix timestamp lower bound |
| `until` | float | Unix timestamp upper bound |
| `source` | string | Filter: `browser` `ide` `desktop` `lms` `engine` |
| `limit` | int | Max results (default 200, max 1000) |

**Entry shape**
```json
{
  "id": 1042,
  "timestamp": 1700000000.0,
  "source": "engine",
  "event_type": "inference_tick",
  "load_score": 0.72,
  "context": "stuck",
  "metadata_json": "{\"intrinsic\": 0.45, \"extraneous\": 0.81}"
}
```

**Source events.** Each discrete event a plugin sends is kept as a row with
its source, its type (`tab_switch`, `navigation`, `window_change`,
`idle_start`, `idle_end`, `compile_error`, `compile_success`, `file_save`,
`debug_start`, `debug_stop`, `terminal_cmd`), the load and context at the time,
and at most one name in `metadata_json`:

| Kept | When |
|---|---|
| `{"site": "youtube.com"}` | The event had a web address: only its host, without `www.` |
| `{"app": "Slack"}` | A desktop app switch: the app's name, never the window title |
| `{"app": "canvas"}` | An LMS event without an address: the platform |
| `{}` | Everything else, VS Code included: no file names, commands, code or course names |

Typing and scrolling aren't kept (they're continuous, and their effect shows in
the load). A student's log takes at most 120 events a minute. Source events are
deleted after 30 days (`source_events_keep_days`; 0 keeps them); inference
ticks older than 7 days are thinned to one a minute.

### `GET /timeline/sessions`

Work sessions in a time range: a session ends when there is a gap of more than `gap_minutes` between readings (the student's setting if not given). Query: `since`, `until` (epoch seconds), `gap_minutes`.

### `GET /timeline/load-history`

Returns an array of recent load scores for charting.

**Query parameters**: `window_s` (default 300)

**Response**
```json
{
  "scores": [0.31, 0.34, 0.41, 0.58, 0.72],
  "window_seconds": 300,
  "count": 5
}
```

### `GET /timeline/baseline`

The student's personal baseline: what load is usual for them, from their own
last `days` days (default 14, 7 to 30). Every observed minute counts once, so
recent readings (one every 2 seconds) don't outweigh older ones (thinned to one
a minute). Until there are 2 hours of readings over 3 different days it isn't
`ready` and the figures are `null`; `minutes` and `days` say how far it has got.
Days are 24-hour stretches back from now, so no time zone is needed. Signed-in
students only. Nothing new is stored: it's worked out from the timeline each time.

**Response**
```json
{
  "ready": true,
  "window_days": 14,
  "minutes": 1840,
  "days": 11,
  "needed_minutes": 120,
  "needed_days": 3,
  "low": 0.38,
  "usual": 0.46,
  "high": 0.55,
  "p90": 0.63,
  "suggested_thresholds": {"high_load_threshold": 0.65, "fatigue_threshold": 0.75}
}
```

`low`, `usual` and `high` are the 25th, 50th and 75th percentiles of the
student's minute averages; the app draws `low` to `high` on the gauge and says
whether a reading is higher than usual, usual or lower. `suggested_thresholds`
puts high load at `p90` (where only 1 in 10 of their minutes goes) to the
nearest 5%, kept between 50% and 90%, and fatigue 10 points above it (at most
99%). Settings offers them as "Use these"; they're never applied on their own.

### `GET /timeline/stats/hourly`

Minutes observed and minutes in deep focus for each hour of the student's day,
with the average load: the data behind "Your best hours". Hours and dates are
local to `tz`, so a week of rows maps straight onto weekday and hour,
daylight-saving changes included. Only hours with observed time are listed.

**Query parameters**

| Param | Type | Description |
|---|---|---|
| `since` | float | Unix timestamp lower bound (default: 7 days before `until`) |
| `until` | float | Unix timestamp upper bound (default: now) |
| `tz` | string | IANA time zone, such as `Europe/London` (default `UTC`). An unknown zone gives 422 |

**Response**
```json
[
  { "date": "2026-12-07", "hour": 9, "minutes": 52.4, "focus_minutes": 38.0, "avg_load_score": 0.57 }
]
```

Each of the engine's ticks counts for the time until the next one, so ticks
thinned to one a minute after 7 days still add up; a wait over 90 seconds is a
gap, not observed time. Signed-in students only.

### `GET /timeline/stats/daily`

One row per calendar day with activity: ticks, sessions, average and peak
load, session minutes, focus minutes (session minutes times the day's
deep-focus share) and the context mix.

**Query parameters**: `since`, `until` (Unix timestamps; default the last 7
days), `gap_minutes` (the session gap; default the student's setting), and
`tz`, an IANA time zone for the days (default `UTC`; an unknown zone gives
422). Ticks count on the local day they fall on; a session counts on the day it
started, so one that runs past midnight stays whole.

```json
[
  {
    "date": "2026-12-07", "tick_count": 1800, "session_count": 2,
    "avg_load_score": 0.54, "peak_load_score": 0.88,
    "total_session_minutes": 61.5, "focus_minutes": 37.2,
    "context_distribution": { "deep_focus": 0.6, "shallow_work": 0.4 }
  }
]
```

Sessions and daily stats read every tick in the range, however many there are.

---

## Settings

The signed-in student's own settings. Paired devices can't read or change them (403); the browser extension gets the blocked-sites list with the focus state instead.

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/settings` | GET | — | `{"settings": {...}, "defaults": {...}}` |
| `/settings` | PUT | some settings | Change the fields sent; answers `{"settings": {...}}` |

| Field | Range | Default |
|---|---|---|
| `short_break_seconds` | 60 to 900 | 300 |
| `long_break_seconds` | 300 to 3600 | 1200 |
| `high_load_threshold` | 0.4 to 0.95 | 0.75 |
| `fatigue_threshold` | 0.5 to 0.99, above `high_load_threshold` | 0.85 |
| `session_gap_minutes` | 2 to 60 | 10 |
| `blocked_sites` | up to 100 sites | `youtube.com`, `reddit.com`, `x.com`, `instagram.com`, `tiktok.com`, `facebook.com`, `netflix.com` |
| `check_in_every_minutes` | `0`, `30`, `60` or `120` | 0 (the app doesn't ask) |

`blocked_sites` replaces the whole list, so send every site to keep (`[]` blocks nothing). Each entry is cleaned up to its host: `https://www.Reddit.com/r/all` is stored as `reddit.com`, and repeats are dropped. An entry that isn't a site address (`"reddit"`, `"localhost"`) refuses the whole update with 422 and names it. Do Not Disturb has its own route ([above](#do-not-disturb)) and can't be changed here.

`check_in_every_minutes` is how often the app's Now screen asks "How loaded do you feel?" ([check-ins](#check-ins)). It never asks during focus mode or a Pomodoro focus phase, or without a live reading, and waits the whole interval after the last check-in from any device or after "Not now" on that device.

## Check-ins

"How loaded do you feel?" answers, kept as labels for checking and retraining the estimator. Each one stores the answer next to what CLR estimated at that moment: its load score, context, confidence, which estimator made it (`ml` or `v1`) and the eight activity rates it worked from (tab switches a minute, share of time idle and so on, never content). With no live reading only the answer is kept. Signed-in students only: paired devices get 403. At most 30 an hour.

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/check-ins` | POST | `{"felt": 1-5, "prompted": false, "client": "web" \| "android" \| "ios"}` | Keep an answer (1 very light, 3 steady, 5 overloaded). `prompted` says the app asked rather than the student choosing to. Answers 201 with `{id, created_at, felt, load_score, context, prompted}` |
| `/check-ins` | GET | `?since=<epoch s>&limit=1-500` (default 50) | `{"check_ins": [...], "total": n}`, newest first; `total` counts them all |
| `/check-ins/{id}` | DELETE | — | Undo one (204), or 404 if it isn't the student's |

They're in the data export (with the activity rates) and deleted with the account. `CheckInStore.labelled()` reads every answer that has a reading, oldest first, for training.

## Push notifications

The Android app registers the phone's Firebase Cloud Messaging address here once the student allows notifications. The engine then watches each tick and sends "Your load has been high for a while" itself, so it reaches the phone with the app closed: three readings in a row above the student's fatigue line with confidence of at least 0.5, at most once every 15 minutes, never while Do Not Disturb is on or during a Pomodoro break, and only to phones where the alert is on. The engine sends pushes only when `CLR_FIREBASE_SERVICE_ACCOUNT` holds the Firebase project's service account key (the JSON file's text or its path). Signed-in students only: paired devices get 403.

| Endpoint | Method | Body | Description |
|---|---|---|---|
| `/push` | GET | — | `{"configured": bool, "phones": n}`: whether the engine can send pushes, and how many of the student's phones get them |
| `/push/register` | POST | `{"token": "...", "platform": "android" \| "ios", "overload": true}` | Keep this phone's push address, or update its "Load stayed high" switch. A token another account had moves to this one. Keeps the newest 10 phones. At most 60 an hour |
| `/push/unregister` | POST | `{"token": "..."}` | Stop pushing to this phone (204). The app calls it when it signs out |
| `/push/test` | POST | — | Send "Notifications work" to each of the student's phones: `{"phones": n, "reached": n}`. 503 when push isn't set up. At most 5 in 15 minutes |

A phone Firebase says is gone (the app was removed) is forgotten. Phones are in the data export, without their push addresses, and deleted with the account.

## Weekly reflection

Insights → Weekly reflection: up to four short observations about one week, worked out on the engine by rules from the student's own readings. No AI writes them and nothing is sent anywhere. Each has an `id` naming the rule, its `text`, and `strong`, the words in the text to show in bold. The rules, in the order they're shown:

| id | Says | Shown when |
|---|---|---|
| `best_window` | The two local hours with the most deep focus | 20+ minutes of focus in them |
| `vs_last_week` | Focus time against the same part of last week (Monday to now, not the whole week) | Last week had 30+ minutes by then |
| `strongest_day` | The day with the most focus, in place of `vs_last_week` | No comparison, 20+ minutes that day |
| `tires_after` | How far into a session fatigue tends to start, and when a break might help | 3+ sessions of 30+ minutes reached fatigue, typically 15+ minutes in |
| `pause_helps` | How much lower load is in the 5 minutes after a pause (under 2 hours) than the 5 before | 3+ pauses, 5+ points lower on average |
| `stuck_when` | The part of the day the student gets stuck in most | 10+ minutes stuck, 10% of the week, and one part 1.5× any other |
| `check_ins` | How often CLR was within one step of a check-in answer (as retraining measures it) | 5+ check-ins with a reading that week |

| Endpoint | Method | Body / Query | Description |
|---|---|---|---|
| `/insights/reflection` | GET | `week_start` (any day of the week; default this week), `tz` (IANA zone, default `UTC`) | `{"week_start": "YYYY-MM-DD", "ready": bool, "observations": [{"id", "text", "strong"}], "focus_minutes": n, "writer": "rules", "helpful": bool \| null}`. Not `ready` under 30 minutes of focus. 422 for a week that hasn't started or an unknown zone |
| `/insights/reflection/feedback` | PUT | `{"week_start": "YYYY-MM-DD", "helpful": false, "observations": ["best_window", ...]}` | "Not helpful" (or helpful) on that week's reflection, with the ids it showed (204). One answer per week; `helpful: null` clears it (Undo). At most 30 an hour |

The answers are kept with the ids only, never the text, so the rules nobody finds useful can be changed: `ReflectionFeedbackStore.not_helpful_by_rule()` counts them per rule. They're in the data export and deleted with the account.
