# Architecture

## Overview

The Cognitive Load Router (CLR) sits between a student's study tools and their attention. Sources report *how* the student works (tab switches, idle time, running their code, which app is in front), never what they work on. The engine turns that into a load estimate and a context, and acts on it: Pomodoros sized to the load, focus mode, break prompts and the order of the task queue. The apps show it all and let the student steer.

It runs as a hosted service: the engine and the web app on Railway, next to Postgres. Each student has an account; their sources are paired to it with a one-time code. Everything also runs on one computer (SQLite instead of Postgres), which is how it's developed and tested.

```
  Sources (paired with a code)               Apps (signed in)
  ┌──────────────────────────┐               ┌──────────────────────────┐
  │ Browser extension        │               │ Web app (React, PWA)     │
  │ LMS connector            │               │ Android app (Capacitor)  │
  │ VS Code extension        │               │ iOS app (Capacitor)      │
  │ Desktop agent            │               └─────────────┬────────────┘
  │ This phone (Android app) │                             │
  └────────────┬─────────────┘                             │
               │ POST /telemetry/batch          REST + /state/ws
               ▼                                           ▼
  ┌────────────────────────────────────────────────────────────────────┐
  │ CLR engine (FastAPI, on Railway)                                    │
  │                                                                     │
  │  Accounts, sign-ins, pairing     EngineRegistry: one UserEngine     │
  │  (engine/auth, /devices)         per active student                 │
  │                                                                     │
  │  UserEngine:                                                        │
  │  Telemetry ─▶ SignalProcessor ─▶ Load estimator ─▶ Policy engine    │
  │  aggregator   (sliding window)   (ML model, or     (rules ─▶        │
  │                                   v1 rules)         directives)     │
  │                                                         │           │
  │                       Actions: focus mode · Pomodoro · task queue   │
  │                                                                     │
  │  Error log (last hour, in memory) ─▶ /health                        │
  └──────────────────────────────┬─────────────────────────────────────┘
                                 │ SQLAlchemy Core + Alembic
                                 ▼
          Postgres: users, sign-ins, devices, timeline, tasks,
          sessions, settings, check-ins, feedback (SQLite locally)
```

---

## Layer-by-layer description

### 1. Plugin Layer (Signal collection)

| Source | Language | Events collected |
|---|---|---|
| Browser extension (MV3, Chrome and Firefox) | JavaScript | tab switches and the site (host) in front, scroll velocity, idle and active |
| LMS connector | JavaScript | which learning-platform page is open, and deadlines from Canvas or a calendar feed, imported into the task queue |
| VS Code extension | TypeScript | compile errors, typing cadence (never the text), file switches, debug sessions, test runs |
| Desktop agent | Python | the app in front, idle and active; starts at login on macOS, Windows and Linux |
| This phone (Android app, opt-in) | Java + TypeScript | the app in front and when the screen turns on or off, from Android's usage stats |

Each source is paired to the student's account with a one-time code (`/devices`) and sends a device token. Sources buffer events and POST batches to `/telemetry/batch`; if the engine can't be reached they keep a short buffer and drop the rest, so they never block the student. The details of each are in [plugins.md](plugins.md).

### 2. Telemetry Aggregator

`engine/telemetry/aggregator.py`

Central event bus. All plugin events funnel through here:
1. Parse raw payload via source-specific parser
2. Push parsed `TelemetryEvent` into the `SignalProcessor` sliding window
3. Log enriched entries to the `CognitiveTimeline`

### 3. Inference Layer

Runs on a configurable tick (default: every 2 seconds).

**SignalProcessor** (`engine/inference/signal_processor.py`)
- Maintains a sliding window (default: 300s) of raw events
- Evicts stale events on each tick
- Derives a `SignalFeatures` vector: tab_switch_rate, compile_error_rate, typing_burst_score, task_switch_entropy, idle_fraction, scroll_velocity_norm, session_duration_min

**MLLoadEstimator** (`engine/inference/ml_estimator.py`)
- Uses the bundled gradient-boosting model (`data/load_estimator.joblib`, trained by `scripts/train_estimator.py` on simulated sessions) when it loads, and falls back to the rule-based v1 estimator below when it doesn't. `/health` says which (`ml` or `v1`).
- `scripts/retrain_estimator.py` scores it against students' "How loaded do you feel?" check-ins, and replaces it only with a model that does better on students it never saw.

**LoadEstimator** (`engine/inference/load_estimator.py`), the v1 rules
- Maps `SignalFeatures` → `LoadEstimate` (0.0–1.0 score)
- Decomposes into three CLT components:
  - **Intrinsic load** — task complexity (errors, typing variance)
  - **Extraneous load** — distraction/switching (tab rate, window entropy)
  - **Germane load** — productive engagement (session duration, idle fraction)
- Applies exponential moving average for temporal smoothing

**ContextClassifier** (`engine/inference/context_classifier.py`)
- Maps `(SignalFeatures, load_score)` → `CognitiveContext` enum
- Rule-based in v1; designed to be swapped for a trained classifier

### 4. Attention Routing Engine

**PolicyEngine** (`engine/router/policy_engine.py`)
- Evaluates the declarative rule registry (`engine/router/rules.py`) against the current `(context, load_score)`
- Returns a priority-sorted list of `ActionDirective` objects

**TaskScheduler** (`engine/router/scheduler.py`)
- Reorders the task queue based on load score (hard tasks when load is low, review when overloaded)
- Computes adaptive Pomodoro session duration (10–35 min range)

### 5. Action Layer

| Controller | File | What it does |
|---|---|---|
| `FocusModeController` | `actions/focus_mode.py` | Activates DnD + tab-blocking signal; auto-expires |
| `NotificationController` | `actions/notifications.py` | OS-level DnD via Win32/macOS/GNOME APIs |
| `TaskQueueManager` | `actions/task_queue.py` | In-memory queue with load-aware ordering |
| `AdaptivePomodoro` | `actions/pomodoro.py` | Auto-cycles work/break phases with load-adjusted durations |

### 6. Cognitive Timeline

`engine/telemetry/timeline.py`

Append-only store (SQLite locally, Postgres when hosted). Every inference tick
writes a row, and so does each discrete source event, for the event log:
```
(timestamp, source, event_type, load_score, context, metadata_json)
```

A source event keeps only its type and a site (host) or app name
(`telemetry/event_log.py`); typing and scrolling aren't stored. A retention job
thins ticks to one a minute after 7 days, deletes them after a year, and deletes
source events after 30 days (`engine/config.py`).

The student's baseline (`telemetry/baseline.py`) is worked out from their own
last 14 days: what load is usual for them, and thresholds fitted to it.

The dashboard queries this for:
- Rolling load score charts
- Context distribution histograms
- "Replay" of attention history

---

## Data flow (per inference tick)

```
[plugins push events] ──▶ TelemetryAggregator.push_event()
                              │
                              ▼
                         SignalProcessor (sliding window)
                              │ extract_features()
                              ▼
                         SignalFeatures vector
                              │
                    ┌─────────┴─────────┐
                    ▼                   ▼
              LoadEstimator       (same features)
              .estimate()              │
                    │           ContextClassifier
                    └─────┬─────.classify()
                          │
                    LoadEstimate + CognitiveContext
                          │
                    PolicyEngine.evaluate()
                          │
                    [ActionDirectives]
                          │
            ┌─────────────┼──────────────┐
            ▼             ▼              ▼
      TaskQueue      FocusMode      Pomodoro
      .update_load() .tick()        .tick()
```

---

## Accounts and per-student engines

Each student signs in with an email and password (`engine/auth`): a 15-minute access token and a refresh token that rotates on every use, so a copied one ends the sign-in. Students can see and end their sign-ins, export everything CLR keeps, and delete their account. Paired sources hold device tokens instead, which can send telemetry and read the state, but not the account.

`EngineRegistry` (`engine/runtime.py`) keeps one `UserEngine` (aggregator, estimator, policy engine, timers, task queue) per active student, built on their first request and evicted after 30 idle minutes. Their history, tasks, sessions and settings live in the database, so an evicted engine loses nothing.

---

## Hosting and operations

- **Railway** runs the engine (the root `Dockerfile`: migrations, then the API) and the web app (`frontend/Dockerfile`: a Vite build served by Caddy, with a Content-Security-Policy made from the built page). Railway waits for CI before deploying a push to `main`.
- **GitHub Actions** checks every push (`ci.yml`: engine lint, tests and audit; app types, lint, tests and build; both containers; the extensions), builds the Android APK and App Bundle (`android.yml`) and the iOS app on a simulator (`ios.yml`).
- **Monitoring**: the engine counts its own failures and the apps' crash reports for an hour (`engine/api/errors.py`) and shows them on `/health` with the deployed commit; the **Uptime** workflow checks the engine and web app every 15 minutes and opens an issue when something is down.
- **Releases**: one version for the engine and apps, checked by `scripts/check_release.py`; pushing a `v*` tag publishes a GitHub release with the changelog entry and the downloads (`release.yml`).
- **Docs**: the web app also serves the landing page (`/about/`) and the interactive API docs (`/api-docs/`), which read `openapi.json` written from the engine by `scripts/export_openapi.py`.

---

## State management

The FastAPI app stores all runtime singletons on `app.state` (not module globals). This means:
- Each `create_app()` call is fully independent (critical for testing)
- No shared state between test modules
- Clean startup/shutdown via `asynccontextmanager` lifespan

---

## Configuration

Priority order (highest wins):
1. `CLR_*` environment variables
2. `config.json` in the project root
3. Built-in defaults in `engine/config.py`

```bash
# Examples
CLR_API_PORT=9000 python start.py
CLR_INFERENCE_INTERVAL_MS=1000 python start.py   # 1s ticks
CLR_LOAD_HISTORY_WINDOW_S=600 python start.py    # 10 min window
```
