# Cognitive Load Router

> A local-first cross-application intelligence layer that treats cognitive load as a schedulable system resource and dynamically routes student attention, task difficulty, and interruptions in real time.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        CLR Engine (Python)                      │
│                                                                 │
│  ┌────────────────┐   ┌────────────────┐   ┌────────────────┐  │
│  │   Telemetry    │──▶│   Inference    │──▶│    Router      │  │
│  │   Aggregator   │   │  Load Estimator│   │  Policy Engine │  │
│  └────────────────┘   └────────────────┘   └────────────────┘  │
│          ▲                    ▼                     ▼           │
│  ┌───────┴───────┐   ┌────────────────┐   ┌────────────────┐  │
│  │   Sources     │   │  CogTimeline   │   │  Action Layer  │  │
│  │ browser/ide/  │   │  (SQLite)      │   │ focus/notif/   │  │
│  │ desktop       │   └────────────────┘   │ pomodoro/tasks │  │
│  └───────────────┘                        └────────────────┘  │
│                                                                 │
│  ┌────────────────┐                                            │
│  │  Auth (JWT)    │  register · login · forgot/reset password  │
│  └────────────────┘                                            │
│                                                                 │
│                    FastAPI  :8765                               │
└──────────┬──────────────────────────────────────┬──────────────┘
           │  REST + WebSocket                    │
  ┌────────▼────────┐                   ┌─────────▼────────┐
  │ Browser Ext.    │                   │  React Dashboard │
  │ (Manifest V3)   │                   │  :5173           │
  └─────────────────┘                   └──────────────────┘
           │                                      │
  ┌────────▼────────┐                   ┌─────────▼────────┐
  │  VSCode Ext.    │                   │  Android App     │
  │  (TypeScript)   │                   │  (Capacitor 8)   │
  └─────────────────┘                   └──────────────────┘
```

## Repository Layout

```
.
├── engine/                  # Python backend
│   ├── config.py            # Config (env vars or config.json)
│   ├── main.py              # Entry point (uvicorn)
│   ├── auth/                # JWT auth — register, login, forgot/reset password
│   ├── db/                  # SQLite user store + password-reset tokens
│   ├── inference/           # Load estimator + context classifier
│   ├── telemetry/           # Aggregator, timeline, source parsers
│   ├── router/              # Policy engine + task scheduler
│   ├── actions/             # Focus mode, notifications, pomodoro, tasks
│   └── api/                 # FastAPI app + routers + schemas
│
├── plugins/
│   ├── browser-extension/   # Chrome/Firefox MV3 extension
│   └── vscode-extension/    # VSCode extension (TypeScript)
│
├── frontend/                # React + Vite dashboard + Android app
│   ├── src/
│   │   ├── auth/            # AuthContext — login/register/logout state
│   │   ├── components/      # LoadGauge, Timeline, TaskQueue, ControlPanel,
│   │   │                    # LoginPage (incl. forgot/reset password)
│   │   ├── hooks/           # useCognitiveState, useTimeline
│   │   ├── api/             # Typed API client (auth, state, timeline, …)
│   │   └── types/           # Shared TypeScript types
│   ├── android/             # Capacitor 8 Android project
│   └── capacitor.config.ts
│
├── data/                    # Runtime SQLite DBs (gitignored)
├── config.json.example      # Configuration template
└── pyproject.toml
```

## Quick Start

### 1. Start the engine

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"

python -m engine.main
# → Listening on http://127.0.0.1:8765
```

### 2. Start the dashboard

```bash
cd frontend
npm install
npm run dev
# → http://localhost:5173
```

Open the URL, create an account on the Sign In page, and you are in.

> Both `npm run dev` and `npm run preview` proxy `/api` requests to the backend at
> `http://127.0.0.1:8765`. Make sure the engine is running before opening the dashboard.

### 3. Load the browser extension

1. Open Chrome → `chrome://extensions`
2. Enable **Developer mode**
3. Click **Load unpacked** → select `plugins/browser-extension/`

In Firefox (140 or later), build the Firefox version first with `node plugins/scripts/package-browser.mjs`, then open `about:debugging` → **This Firefox** → **Load Temporary Add-on…** and pick `plugins/dist/firefox/browser-extension/manifest.json`. The LMS connector loads the same way from `plugins/lms-connector/` (Chrome) or `plugins/dist/firefox/lms-connector/` (Firefox).

The LMS connector runs on the hosted Canvas (`*.instructure.com`), Blackboard and Moodle addresses. If a school runs its own (like `canvas.yourschool.edu`), add it in the connector's options under **Your school's LMS**: the connector asks the browser for that one site and starts reading it (it recognises Canvas, Blackboard or Moodle from the page). `node plugins/scripts/check-lms-sites.mjs`, run in CI, checks the addresses it accepts and adding and removing them.

The connector also puts the student's deadlines in their task list: anything due in the next 14 days that isn't handed in, with a due label and a link back to the LMS. Anything due within a day goes to the top of the queue, whatever the load.

- **Canvas** works on its own while the student is signed in: the connector reads their Canvas planner (the To Do list) at most every 30 minutes.
- **Moodle, Blackboard and others:** paste the LMS's calendar address (iCal) in the connector's options under **Deadlines**. It is read every hour. The address is private to the student, so it stays in the browser and is never sent to the engine.

Marking a deadline done or deleting it sticks; importing again won't bring it back. `node plugins/scripts/check-deadlines.mjs`, run in CI, checks the Canvas and calendar parsing (time zones included) and the import.

The store images for both extensions (screenshots, small promo tile and marquee) are in `plugins/store/`; [plugins/store/README.md](plugins/store/README.md) says which goes where. `node plugins/scripts/store-images.mjs` makes them again from the extensions' own pages, so run it after changing the popup, the blocked page or the connector's options. `check-store-images.mjs`, run in CI, checks their sizes and format against the stores' rules.

It connects to the hosted engine. To use an engine on this computer, set the address in its popup's settings.

`node plugins/scripts/package-browser.mjs` writes the store packages to `plugins/dist/`: a Chrome and a Firefox zip of each extension, from the same files. Only the Firefox manifest differs: its background runs as an event page, and it has an add-on id and declares what it collects (`data_collection_permissions`, which addons.mozilla.org requires). CI builds them on every push (the run's **browser-extensions** artifact).

During focus mode it blocks the sites on your list, and pages under them. You edit the list in the app (Settings → Blocked sites); new accounts start with a few common ones (YouTube, Reddit, X, Instagram, TikTok, Facebook, Netflix).

### 4. Install the VSCode extension

```bash
cd plugins/vscode-extension
npm install
npm run package
```
This writes `clr-vscode.vsix`. In VS Code, open the Extensions view, choose **… → Install from VSIX**, then run **CLR: Connect to Engine**. To work on the extension itself, run `npm run compile` and press **F5** to launch the Extension Development Host.

### 5. Build the Android app

```bash
cd frontend

# Build web assets and sync to Android project
npm run cap:sync

# Open in Android Studio (then run on device / emulator)
npm run cap:android
```

The `build:mobile` script sets `VITE_API_URL` to the Railway production backend.
For local development against your own backend, use `npm run dev` in the browser instead.

The timer's end reaches the student even when the app is closed: when the Android app goes to the background with a Pomodoro phase or break running, it schedules "Break time" or "Break is over" for the moment the phase ends (`frontend/src/live/usePhaseEndNotification.ts`), and cancels it when the app comes back, where the in-app alerts take over. A new phase, a pause or a skip from another device while in the background replaces the schedule. It is on time where Android allows exact alarms (`SCHEDULE_EXACT_ALARM`, which Android 14 and later leave off until the student turns on "Alarms & reminders" for CLR), and otherwise can arrive a minute or more late (the emulator allowed up to 40 seconds; a sleeping phone may wait longer). The Breaks switch in Settings → Notifications turns it off.

### 6. Build the iOS app

The iOS project is in `frontend/ios` (Capacitor, with Swift Package Manager, so no CocoaPods). It needs the full Xcode from the Mac App Store:

```bash
cd frontend
npm run cap:ios   # builds the web app, copies it into ios/ and opens Xcode
```

Then pick an iPhone simulator and press Run. `npm run icons` draws the app icon and launch screens from the CLR mark too (`ios/App/App/Assets.xcassets`, without the alpha channel the App Store refuses).

Without Xcode on your Mac, CI does it: `.github/workflows/ios.yml` builds the app for the Simulator on GitHub's macOS machines on every push to `main`, opens it on an iPhone simulator, checks it is still running 20 seconds later, and keeps the build and a screenshot as the run's artifact. That build is unsigned; TestFlight and the App Store need the Apple Developer Program and signing.

---

## Authentication

All API endpoints (except `/health`) require a JWT Bearer token. Every sign-in, account and pairing route is rate limited, and the engine and web app send security headers (a Content-Security-Policy, HSTS and others): [SECURITY.md](SECURITY.md) lists them all, with how to report a problem. The interactive API docs (`/docs`) are only on a local engine.

**Flow:**
1. `POST /auth/register` or `POST /auth/login` — receive `access_token`, `expires_in` (900 seconds) and `refresh_token`. Add `"client": "android"` (or `"ios"`) from the apps; browsers are named from their User-Agent.
2. Include the access token in every request: `Authorization: Bearer <token>`
3. Before it runs out (or after a 401), `POST /auth/refresh` `{"refresh_token"}` for new tokens. The refresh token changes every time.
4. `POST /auth/logout` `{"refresh_token"}` signs out here.

**Sign-ins:** each sign-in is a row in `sign_ins` with a SHA-256 hash of its refresh token, a label like "Chrome on macOS" (not the User-Agent or IP address), and when it was made and last used. Access tokens are JWTs that last 15 minutes (`CLR_ACCESS_TOKEN_MINUTES`) and name their sign-in, so every request checks it's still there: signing out anywhere stops that sign-in's tokens straight away, and an open live stream closes with 4001 within 30 seconds. A sign-in ends 30 days after it was last used (`CLR_SIGN_IN_DAYS`). A refresh token that was replaced still works for 30 seconds (two tabs refreshing at once); used after that, it was copied, so the whole sign-in ends. Settings → Account (More on phones) lists the sign-ins (`GET /auth/me/sign-ins`) and signs out of one (`DELETE /auth/me/sign-ins/{id}`) or all the others (`POST /auth/me/sign-ins/end-others`). Setting a new password through a reset link signs out everywhere. Paired sources use device tokens instead and are disconnected under Connected sources. Tokens from before sign-ins (no `sid`) are refused, so after this update everyone signs in once more.

**Confirming the email:** signing up emails a link (`?verify_token=`) that confirms the address; the app confirms it with `POST /auth/verify-email` `{"token"}`, signed in or not, and `GET /auth/me` then has `email_verified_at`. The link is a token signed with a key derived from the JWT secret, so it can't be used to sign in; it works for 24 hours, and not for an address the account no longer has or a deleted account. Settings → Account sends a new one (`POST /auth/me/verify-email/send`, 5 an hour; 503 if the engine can't send email). Setting a new password through a reset link confirms the address too. Nothing is blocked while it's unconfirmed: the app just asks.

**Forgot password:**
1. `POST /auth/forgot-password` — sends a reset link to the registered email
2. Click the link (contains `?reset_token=xxx`) — the app auto-detects the token and shows the reset form, which calls `POST /auth/reset-password/check` to show which account it is for (or that the link has expired)
3. `POST /auth/reset-password` — set new password: every other sign-in ends, and this one starts with fresh tokens

The reset link is valid for **1 hour**, and a newer link replaces it. Checking a link doesn't use it up. Both calls are limited to 30 per 15 minutes from one address.

**Sending email:** Railway's Free, Trial and Hobby plans block SMTP, so the hosted engine sends through an email service's HTTPS API: set `RESEND_API_KEY` (Resend, which Railway suggests) or `POSTMARK_SERVER_TOKEN` (Postmark), with `MAIL_FROM` (like `CLR <no-reply@yourdomain.com>`, on a domain verified with the service) and `APP_URL`. SMTP (`SMTP_USER`, `SMTP_PASSWORD`, `SMTP_HOST`, `SMTP_PORT`) still works on Railway Pro or an engine you run yourself. The email goes out after the engine answers, so the answer and its timing are the same whether or not the address has an account. The engine's start-up log says which service it uses (`Email: sending through Resend; links open …`) or why it sends nothing; a failed send is logged without the address or link. With no service, a local engine logs the email, so the reset link can be copied from the log. The email has no images or tracking.

**Help and feedback:** `POST /feedback` `{"kind": "problem" | "idea" | "other", "message", "may_contact", "client"}` keeps a student's feedback (up to 2,000 characters, 5 an hour) with their account, so it's exported and deleted with it. Paired devices can't send it. To read it, open the `feedback` table in Railway's database view, or run `python scripts/feedback.py` (`--days 7`, `--limit 200`) with `CLR_DATABASE_URL` set; it shows the student's email only when they ticked "CLR can email me about this".

**Export my data:** `GET /auth/me/export` downloads everything CLR stores about the signed-in student as one JSON file: the account (never the password hash), settings, tasks (done ones too), focus and Pomodoro sessions, directive pauses, paired devices (never their tokens), sign-ins, feedback, check-ins, when reset links and pairing codes were made (never the codes) and the whole timeline, one entry per line. `GET /auth/me/export/timeline.csv` gives the timeline as CSV, with the site or app name in its own column. Both stream, so a long history never sits in memory, and together they allow 10 downloads an hour per student. Paired devices can't use them.

**Delete my data and account:** `POST /auth/me/delete` with `{"password"}` removes the account and everything CLR stores about it (timeline, tasks, sessions, directive pauses, settings, paired devices, pairing codes and reset links) in one transaction. The password is asked for again: a wrong one gets 403 and removes nothing, and there are 5 tries per 15 minutes. The student's running engine is stopped first, so their paired devices and open `/state/ws` connections stop at once (the socket closes with 4001). Ids are never given out again, and a token issued before an account existed isn't accepted for it. Paired devices can't call it. In the app it's Settings → Privacy → Delete my data; without the app, the web app's `/delete-account` page signs in just for this and deletes the account (link the store listings to it).

**Privacy policy and terms:** the web app serves them at `/privacy` and `/terms` (no sign-in needed; link the store listings here), and the app shows them in a sheet from the sign-up checkbox, Settings → Privacy and More. The text is in `frontend/src/components/Legal/` and the facts only the person running CLR can give (who runs it, contact email, minimum age, law, server region, email provider, backup days, the date it takes effect) are in `facts.ts`. They hold placeholders for now (reviewed before launch; see the ROADMAP's Phase 9), and until `approved` is set both pages say they are a draft and highlight any fact still empty. `tests/test_legal_text.py` fails if the retention times or what the event log keeps change without the policy. Links that must work from the phone apps use `WEB_URL` in `facts.ts`.

**Onboarding:** `GET /auth/me` includes `onboarded_at`, when the student finished or skipped onboarding (null until then). The app calls `POST /auth/me/onboarded` when they do, so no other device shows it again; calling it again keeps the first time.

---

## Development Commands

CI (`.github/workflows/ci.yml`) runs the engine lint and tests, the app's type check, lint, unit tests and build, and packages the VS Code extension on every push to `main` or a `roadmap/**` branch and on every pull request. The plan for the rest of the project is in [ROADMAP.md](ROADMAP.md).

### Backend

```bash
# Run all tests
pytest

# Verbose output, stop on first failure
pytest -v -x

# Run a specific test file
pytest tests/test_auth.py -v

# Lint — check for issues (the same paths CI checks)
ruff check engine/ tests/ scripts/ alembic/ start.py

# Lint — auto-fix safe issues (unused imports, import ordering)
ruff check engine/ tests/ scripts/ --fix

# Start engine
python -m engine.main
```

### Frontend

```bash
cd frontend

# Development server with hot reload (port 5173)
npm run dev

# Development server against a built-in mock engine (no backend needed)
VITE_MOCK=1 npm run dev

# Type check, lint (no warnings allowed) and unit tests, as CI runs them
npm run typecheck
npm run lint
npm test

# Type-check + build production bundle
npm run build

# Serve the production build locally (port 4173)
npm run preview

# Build for mobile (Railway backend URL baked in)
npm run build:mobile

# Build + sync to Android / iOS
npm run cap:sync

# Sync and open Android Studio
npm run cap:android
```

### Train the ML load estimator (v2)

```bash
# On simulated students (the bundled data/load_estimator.joblib)
python scripts/train_estimator.py

# On what real students said in "How loaded do you feel?" check-ins: compares what
# CLR showed, the bundled model and a retrained one (tested on students it never
# saw), writes the table, and with --save replaces the model only if the retrained
# one is better and there are at least 200 answers from 10 students.
# Set CLR_DATABASE_URL to read Railway's database.
python scripts/retrain_estimator.py --report docs/model-accuracy.md
python scripts/retrain_estimator.py --save

# Look for API keys, tokens and passwords in the repository (--history: every commit)
python scripts/check_secrets.py
```

---

## Deployment

Both services run on Railway from this repository, next to a Postgres database. Railway is retiring config files (`railway.json`): new services can't use them, and from 1 January 2027 it stops reading them. So each service's settings live in its **Settings** tab in the Railway dashboard, and the tables below are the record of what they should be.

Live addresses:

- Engine: https://cognitive-inference-engine-production.up.railway.app
- Web app: https://pretty-grace-production-e75e9439.up.railway.app

The browser extension, LMS connector and VS Code extension use these by default (`node plugins/scripts/check-defaults.mjs`, run in CI, checks they agree).

### Engine

Built from the root `Dockerfile`. It runs the database migrations, then the API.

| Setting | Value |
|---|---|
| Source → Root Directory | empty (the repository root) |
| Build → Watch Paths | `/engine/**`, `/alembic/**`, `/alembic.ini`, `/requirements.txt`, `/pyproject.toml`, `/data/load_estimator.joblib`, `/Dockerfile` |
| Deploy → Healthcheck Path | `/health` |
| Deploy → Restart Policy | On Failure, 3 retries |
| Wait for CI | On |

| Variable | Value |
|---|---|
| `CLR_DATABASE_URL` | `${{Postgres.DATABASE_URL}}`, a reference to the Postgres service |
| `CLR_JWT_SECRET` | A long random string (`python3 -c "import secrets; print(secrets.token_hex(32))"`) |
| `CLR_ACCESS_TOKEN_MINUTES`, `CLR_SIGN_IN_DAYS` | Optional: how long access tokens last (15) and how many days unused a sign-in lasts (30). `CLR_JWT_EXPIRE_DAYS` is no longer used and can be removed |
| `CLR_ALLOWED_ORIGINS` | Comma-separated addresses allowed to call the API: the web app's address and any local development addresses. The Android and iPhone apps (`https://localhost`, `capacitor://localhost`) are always allowed |
| `APP_URL` | The web app's address. Password-reset emails link here. |
| `RESEND_API_KEY` or `POSTMARK_SERVER_TOKEN` | The email service that sends password-reset emails (an HTTPS API: Railway's Hobby plan blocks SMTP) |
| `MAIL_FROM` | Who the emails are from, like `CLR <no-reply@yourdomain.com>`; the domain must be verified with the email service |
| `SMTP_USER`, `SMTP_PASSWORD` (and optionally `SMTP_HOST`, `SMTP_PORT`) | Instead of an email service's API, an SMTP server (Railway Pro only) |

### Web app

Built from `frontend/Dockerfile`: Vite builds the app, and Caddy serves the files with long caching for hashed assets, security headers and a `/health` check. CI builds and checks the same image on every push.

To create the service, choose **New → GitHub Repo** in the Railway project and pick this repository. Then:

| Setting | Value |
|---|---|
| Source → Root Directory | `/frontend` |
| Build → Watch Paths | `**` (see below) |
| Deploy → Healthcheck Path | `/health` |
| Networking → Public Networking | **Generate Domain** |
| Wait for CI | On |

Watch paths: with a Root Directory of `/frontend`, Railway never matched `/frontend/**` (it skipped every web app commit with "watched paths not modified", though its docs say patterns start from the repository root), so the pattern is `**`. If a commit that changes `frontend/` still shows that message on GitHub, deploy it by hand: pretty-grace → Deployments → the skipped commit's menu → **Deploy commit**.

Railway sets `PORT` and Caddy listens on it. An optional `VITE_API_URL` variable builds the app against a different engine; it defaults to the production engine. After the domain exists, add it to the engine's `CLR_ALLOWED_ORIGINS` and set the engine's `APP_URL` to it.

The web app installs from the browser (manifest and icons in `frontend/public`, made by `npm run icons` from `design/assets/Logos/clr-mark.svg`) and opens offline: `frontend/sw/sw.js` saves the app's files, and the build fills in the list and version. The Android and iOS apps don't register it.

### Android release signing

Every push to `main` builds a debug APK and the release App Bundle (`.aab`) that Google Play takes (Actions → **Build Android APK and App Bundle** → the run's artifacts). The bundle's `versionCode` is the run number, so each one is higher than the last, and its version name is `version` in `frontend/package.json`. App icons and splash screens come from `npm run icons`, like the web app's.

The bundle is signed with your **upload key** once the repository has it. Make the key once, on your own computer, and keep the file and its password somewhere safe (a password manager): Google Play only accepts bundles signed with it, and with Play App Signing a lost upload key can be reset but it takes days.

The quickest way, with the GitHub CLI signed in: it asks for a password, writes the key to `~/clr-keys/clr-upload.jks` (outside the repository) and adds the four secrets below.

```bash
scripts/android-upload-key.sh
```

Or by hand:

```bash
keytool -genkeypair -keystore clr-upload.jks -alias upload -keyalg RSA -keysize 2048 -validity 10000
```

Then add four repository secrets (GitHub → Settings → Secrets and variables → Actions), each typed or pasted into GitHub, never into a file in the repository:

| Secret | Value |
|---|---|
| `ANDROID_UPLOAD_KEYSTORE_BASE64` | The key file as text: `base64 -i clr-upload.jks \| pbcopy` copies it |
| `ANDROID_UPLOAD_STORE_PASSWORD` | The keystore password you chose |
| `ANDROID_UPLOAD_KEY_ALIAS` | `upload` |
| `ANDROID_UPLOAD_KEY_PASSWORD` | The key password (the same as the keystore's unless you chose another) |

The next build's bundle is signed and checked with `jarsigner`. To sign a release build on your own computer instead, put `storeFile`, `storePassword`, `keyAlias` and `keyPassword` in `frontend/android/keystore.properties`, which git ignores. Without a key, release builds come out unsigned. `scripts/check_secrets.py` fails if a signing password or key file is ever committed.

---

## Troubleshooting

### `npm run preview` — API calls return 404

The production preview server (`npm run preview`) uses a proxy just like the dev server.
If you see 404s on API calls after building, make sure the engine is running:

```bash
# Terminal 1
python -m engine.main

# Terminal 2
cd frontend && npm run preview
```

The proxy config lives in [frontend/vite.config.ts](frontend/vite.config.ts) under both
`server.proxy` (dev) and `preview.proxy` (preview).

---

### `ruff check engine/` reports errors

Run the auto-fixer first — it handles unused imports and import ordering automatically:

```bash
ruff check engine/ --fix
```

For the remaining issues (lines too long, unused variables), fix them manually and re-run
`ruff check engine/` until it reports **All checks passed**.

---

### `pytest` — collected 0 items for a test file

Check that the file name matches `test_*.py` and that the functions are named `test_*`.
Also verify you are running pytest from the project root (where `pyproject.toml` lives):

```bash
# From project root
pytest tests/test_settings.py -v
```

---

### Frontend build warning: chunk size > 500 kB

```
(!) Some chunks are larger than 500 kB after minification.
```

This is expected — `recharts` is a large charting library (~400 kB). The warning does not
affect functionality for a local-first app. To silence it, raise the limit in
[frontend/vite.config.ts](frontend/vite.config.ts):

```ts
build: {
  chunkSizeWarningLimit: 600,
}
```

---

### Settings not saving

Each student's settings are stored in the database (the `user_settings` table), so they
follow the account to every device. Anything missing from a stored row falls back to the
defaults in `engine/settings.py`. The app saves 400 ms after the last change and keeps
changes on the device while offline. A 422 answer means a value is out of range or a
blocked site isn't a site address (see [Settings in docs/api.md](docs/api.md#settings)).

---

### ML model version warning on startup

```
InconsistentVersionWarning: Trying to unpickle estimator StandardScaler from version 1.5.2
```

The saved model was trained with an older scikit-learn version. Retrain it:

```bash
python scripts/train_estimator.py
```

The engine falls back to the v1 heuristic estimator until a compatible model exists.

---

## API Reference

### Auth

| Endpoint | Method | Auth | Description |
|---|---|---|---|
| `/auth/register` | POST | — | Create account and sign in: access and refresh tokens |
| `/auth/login` | POST | — | Sign in: access token (15 min) and refresh token |
| `/auth/refresh` | POST | — | `{"refresh_token"}`: new tokens; 401 once the sign-in has ended |
| `/auth/logout` | POST | — | `{"refresh_token"}`: sign out here |
| `/auth/me/sign-ins` | GET | required | Where the student is signed in, with which is this one |
| `/auth/me/sign-ins/{id}` | DELETE | required | Sign out of one place |
| `/auth/me/sign-ins/end-others` | POST | required | Sign out everywhere else |
| `/auth/me` | GET | required | Current user info, with `onboarded_at` and `email_verified_at` |
| `/auth/me/onboarded` | POST | required | Record that onboarding is finished (on every device) |
| `/auth/me/export` | GET | required | Everything CLR stores about the student, as a JSON download |
| `/auth/me/export/timeline.csv` | GET | required | The whole timeline as a CSV download |
| `/auth/me/delete` | POST | required | `{"password"}`: delete the account and all its data; 403 if the password is wrong |
| `/auth/me/verify-email/send` | POST | required | Email a new link to confirm the address (5 an hour) |
| `/auth/verify-email` | POST | — | `{"token"}` from the emailed link: confirms the address; 400 if it no longer works |
| `/auth/forgot-password` | POST | — | Email a reset link if the address has an account (same answer either way) |
| `/auth/reset-password/check` | POST | — | `{"token"}`: the account's email and when the link expires; 400 if it no longer works |
| `/auth/reset-password` | POST | — | Set new password, sign out everywhere else, and sign in |
| `/health` | GET | — | Engine health + estimator mode |

### Core (all require `Authorization: Bearer <token>`)

| Endpoint | Method | Description |
|---|---|---|
| `/state` | GET | Current cognitive load snapshot |
| `/state/ws` | WS | Live state stream (2 s interval) |
| `/telemetry/event` | POST | Ingest single event |
| `/telemetry/batch` | POST | Ingest event batch |
| `/actions/directives` | GET | Active routing directives, and the ones the student paused (paired devices can read them too) |
| `/actions/directives/{type}/pause` | POST, DELETE | Pause one directive (an hour by default) or end the pause |
| `/actions/focus` | GET | Focus mode state, with the student's blocked sites |
| `/actions/focus/start` | POST | Start a focus session |
| `/actions/focus` | PATCH | Add time to the running session, or switch its tab blocking |
| `/actions/focus/stop` | POST | End the focus session |
| `/actions/focus/passes` | POST | Let a blocked site through for 5 minutes (3 per session) |
| `/actions/focus/passes/{site}` | DELETE | End a pass early |
| `/actions/tasks` | GET/POST | Task queue |
| `/actions/tasks/{id}` | PATCH, DELETE | Edit or delete a task |
| `/actions/tasks/{id}/complete`, `/reopen` | POST | Mark done (kept as history) or put back |
| `/actions/tasks/completed` | GET | Done tasks, most recent first (`?since=`) |
| `/actions/tasks/import` | POST | Deadlines from the LMS connector |
| `/actions/pomodoro` | GET | Pomodoro state (paired devices can read it too) |
| `/actions/pomodoro/start` | POST | Start adaptive Pomodoro |
| `/actions/pomodoro/stop` | POST | Stop Pomodoro |
| `/actions/pomodoro/pause`, `/resume`, `/skip` | POST | Pause or resume the current phase, or end it now |
| `/actions/pomodoro/break` | POST | Take a break now, with a chosen length |
| `/actions/sessions` | GET | Focus sessions and Pomodoro runs, newest first (`?since=`) |
| `/actions/dnd` | GET, POST | Read or set Do Not Disturb (stored per student) |
| `/timeline` | GET | Query cognitive timeline |
| `/timeline/load-history` | GET | Rolling load score array |
| `/timeline/baseline` | GET | The student's usual load from their last 14 days, with thresholds fitted to it |
| `/timeline/sessions` | GET | Detected work sessions |
| `/timeline/stats/daily` | GET | Per-day productivity stats, days in the student's time zone (`?tz=`) |
| `/timeline/stats/hourly` | GET | Focus by local hour, in the student's time zone (`?tz=`) |
| `/settings` | GET | Read current user settings + defaults |
| `/settings` | PUT | Update one or more settings (partial patch), including the blocked-sites list |
| `/feedback` | POST | Send feedback from Help and feedback (5 an hour) |
| `/check-ins` | POST, GET | "How loaded do you feel?" answers, kept with CLR's estimate then (30 an hour) |
| `/check-ins/{id}` | DELETE | Undo a check-in |

---

## Cognitive Load Model

The estimator decomposes load into three components from **Cognitive Load Theory** (Sweller, 1988):

| Component | Signal sources | Meaning |
|---|---|---|
| **Intrinsic** | Compile errors, typing variance | Task complexity |
| **Extraneous** | Tab switches, window changes, app entropy | Environmental distraction |
| **Germane** | Session duration, idle fraction | Productive engagement |

Final score = weighted combination with exponential smoothing.

---

## Context States

| State | Description | Triggered When |
|---|---|---|
| `deep_focus` | Optimal flow state | Low switching + moderate load |
| `shallow_work` | Scattered attention | High switching entropy |
| `stuck` | Repetitive error loop | High errors + rapid tab switching |
| `fatigue` | Cognitive overload over time | High load + long session |
| `recovering` | Post-fatigue rest | High idle + declining load |

---

## Configuration

Copy `config.json.example` → `config.json` and adjust values.
All fields can also be set via `CLR_*` environment variables (e.g. `CLR_API_PORT=9000`).
Retention: `CLR_TIMELINE_DOWNSAMPLE_AFTER_DAYS` (default 7) thins old inference
ticks to one a minute, `CLR_LOAD_HISTORY_KEEP_DAYS` (default 365) deletes
inference ticks older than that, and `CLR_SOURCE_EVENTS_KEEP_DAYS` (default 30)
deletes old source events from the event log. 0 turns any of them off. Thinned
load history is about 80 MB a year per active student, so watch the Postgres
volume's size in Railway as students join.

---

## License

MIT © 2026 Alex Chidera Umeasalugo
