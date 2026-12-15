# Cognitive Load Router roadmap

CLR treats a student's attention as a resource to schedule. Sources on the computer report activity, the engine estimates cognitive load and the student's state, and the apps show it and act on it: silencing interruptions, blocking distractions, ordering tasks and timing breaks.

This file is the plan from where the project stands to a public launch on the web, Google Play, the App Store and the extension stores. Phases run in order. An item is checked only when it is built, tested, passing in CI and documented.

**You** marks a step only the project owner can take: an account, a payment, a key, or a legal decision. Every open item before Phase 9 says what it's waiting on:

- **You (paid):** needs money: a store account, a subscription, a domain or a paid API.
- **You (free):** costs nothing, but needs your own account, device, password or decision.
- **Waiting on data:** built, and needs students to use it first.

Everything else before Phase 9 is built.

## How we work

- One branch per phase (`roadmap/phase-N-…`), merged into `main` when the phase is done.
- Every engine change comes with tests. Every app change passes the type check, lint, unit tests and build.
- `frontend/PORTING_LOG.md` lists what the app still works around. Items leave it as Phase 3 replaces them.

## Start these now (they take time)

- [ ] **You (paid):** Google Play Console account ($25, one time). New personal accounts must run a closed test with at least 12 testers for 14 days before they can publish, so testers are worth lining up early.
- [x] **You (free):** Install Xcode. Xcode 27.3 is installed (from developer.apple.com) with the iOS 27.3 platform.
- [ ] **You (paid):** Apple Developer Program ($99 a year), needed for TestFlight and the App Store.
- [ ] **You (paid):** Chrome Web Store developer account ($5, one time).
- [ ] **You (paid):** A domain name for the web app and the engine (optional, but it looks better than a Railway address in the stores).

---

## Phase 0: Built so far

**Engine (Python, FastAPI)**
- [x] Telemetry intake for browser, IDE, LMS and desktop events (`/telemetry/event`, `/telemetry/batch`)
- [x] Signal processing; rule-based load estimator (v1) and machine-learning estimator (v2, trained on simulated data)
- [x] Context classifier (deep focus, stuck, recovering, fatigued) and policy engine issuing directives
- [x] Actions: focus mode, Pomodoro, a task queue ordered by load and difficulty, Do Not Disturb, desktop notifications
- [x] Accounts: register, sign in, JWT, forgot and reset password, sign-in rate limits
- [x] One engine per user; device pairing with codes and device tokens
- [x] Timeline, sessions, daily stats and retention; live state over WebSocket; per-user settings
- [x] Postgres with Alembic migrations
- [x] 215 tests passing
- [x] Deployed on Railway with Postgres

**Design and apps**
- [x] Design system in `design/` (tokens, components, voice)
- [x] App rebuilt on the design system: sign-in, onboarding, Now, Focus, Tasks, History, Insights, Settings and More. The web and Android apps share this code.
- [x] Android app (Capacitor 8): builds, runs on the emulator, status bar follows the theme, Android back gesture
- [x] GitHub Actions builds a debug APK on every push to `main`
- [x] Browser extension: activity events, popup, blocked-tab overlay, pairing
- [x] LMS connector: Canvas, Blackboard and Moodle page events, pairing
- [x] VS Code extension: coding events, status bar, pairing, and an installer (`npm run package`)

## Phase 1: Quality gates

Every later change is checked automatically.

Done on `roadmap/phase-1-quality-gates`; the first CI run on GitHub passed all three jobs.

- [x] Lint clean across the engine, tests and scripts (`ruff check engine/ tests/ scripts/ alembic/ start.py`)
- [x] Commit Capacitor's generated plugin registration and the VS Code packaging setup
- [x] CI on every push and pull request: engine tests and lint (`.github/workflows/ci.yml`)
- [x] CI: app type check, ESLint with no warnings allowed, and production build
- [x] App unit tests (Vitest) for the logic in `src/lib`, run in CI (65 tests)
- [x] CI: VS Code extension compiles and packages; browser extension and LMS connector scripts parse; the extension's copy of the design system is current

## Phase 2: Web app live

The web app is the same code as the Android app.

Status: the web app is live at https://pretty-grace-production-e75e9439.up.railway.app, and the extensions point at it and at the engine. Signing in from the web app works. Left: the Railway dashboard settings and the domain.

- [x] Host the built web app: a second Railway service from this repo (`frontend/Dockerfile`, Caddy serving the build), with CI building and checking the same container
- [x] Production engine address built in; engine CORS allows the web app's address and reset emails link to it. `CLR_ALLOWED_ORIGINS` and `APP_URL` are set on the engine service, and signing in from the web app works (checked 6 December 2026).
- [x] Installable web app: manifest, icons from the design system's mark, theme colour that follows the app's theme, offline app shell (service worker)
- [x] Extensions default to the hosted engine and web app, so students don't type addresses. CI checks that the extensions' addresses agree. The desktop agent defaults to the hosted engine too (it was missed at first), and CI checks it with the others.
- [x] The engine's Railway settings (watch paths, health check, restart policy) entered in its dashboard and the root `railway.json` removed, before Railway stops reading config files on 1 January 2027. The README's Deployment section lists every setting for both services.
- [x] Engine and web app redeploy only when their own files change. The engine watches its own paths (README, Deployment); the web app watches `**` inside its `/frontend` root directory, and redeployed by itself from a frontend commit (3a2f6cb).
- [x] "Wait for CI" on for both services, so Railway deploys only commits that passed CI.
- [ ] Custom domain with HTTPS for the app and the engine. **You (paid):** buy the domain and add its DNS records.

## Phase 3: Finish the engine API

The app already has controls for each of these; today they fall back to on-device workarounds.

Status: on `roadmap/phase-3-engine-api`.

- [x] Pomodoro pause, resume and skip: the engine holds the time while paused, so every device shows the same timer, and skipping focus goes to its break
- [x] Read the current Do Not Disturb setting: stored per student, so every device shows the same value
- [x] Complete a task and keep it (completed history); edit a task. Done tasks stay on the engine with when they were done, so "Done today" matches on every device, and Undo reopens the task. Tasks are edited from their ⋮ menu.
- [x] Blocked-sites list: read and edit in Settings, served to the browser extension. Focus mode now blocks only the student's own sites (and pages under them) instead of everything but a few study sites. The list is edited in Settings, from "Edit list" on the Focus mode card, or from "Edit" on the tab-blocking directive.
- [x] Focus sessions with an id and start time; extend a session; passes counted on the engine; session type in Today's sessions. Sessions are saved on the engine, so a running one survives a restart. "Add 10 min" and the blocking switch keep the session and its passes, the browser extension (0.5.0) and the app show the same pass count, and Today's sessions lists focus-mode sessions and Pomodoro runs with their type.
- [x] Start a break on demand, with a chosen length. "Take 5 minutes" and the Take a break directive's "Start break" start a break on the engine, so every device shows it. With no Pomodoro running it is a standalone break; during focus it takes that phase's place. The break screen switches between the student's short and long break.
- [x] Pause one directive; undo a task deferral. "Pause" on Notifications silenced and "Undo" on Hard tasks deferred pause that directive on the engine for an hour, so it holds on every device. While the deferral is undone, hard tasks keep their usual place in the engine's queue and in the app. A paused directive stays in the feed as a quieter card with when the pause ends and "Resume" (or "Defer again").
- [x] Paired devices can read the timer and directives (the VS Code status bar). A paired editor reads the Pomodoro and the directives with its device token; changing them still needs the signed-in student. The status bar (extension 0.4.0) shows the clock, holds it with "paused" while paused, marks breaks and drops "take a break" during one, lists the directives in its tooltip, and reads the timer again as soon as a phase ends.
- [x] Source events in the timeline (event type and site or app name only) for the event log. Tab and window switches, idle, compile errors, saves and debugging are kept with their type and at most a site (its host) or app name; never URLs, titles, file names or commands. Typing and scrolling aren't kept. Kept for 30 days, at most 120 a minute per student. The event log in History lists them ("Switched tab: youtube.com", "Switched to Slack"), and the privacy copy says what is kept.
- [x] Hourly focus data for "Your best hours". The engine counts minutes observed and in deep focus for each hour, local to the student's time zone (daylight-saving changes included), from its own ticks. "Your best hours" uses it and drops the Preview badge; if it can't be read, the card falls back to the estimate from sessions and says so. CI checks the engine's base image has the time-zone database.
- [x] Daily stats in the student's time zone. Days are the student's own calendar days (`?tz=`, sent by the app), so an evening session west of UTC no longer lands on the next day; a session past midnight counts on the day it started. Sessions and daily stats now read every tick in the range: a week with more than about 5½ hours of activity used to lose its earliest sessions to a row limit. Today's card matches today by local date and no longer falls back to another day's numbers.
- [x] Onboarding finished is stored on the account, not the device. Finishing or skipping onboarding is kept on the account (`onboarded_at`), so a second phone or browser goes straight to Now. A device that finished it before this, or couldn't reach the engine at the time, tells the account at the next sign-in. Accounts over a day old never see it, as before. Settings → Notifications can now allow system notifications on a device that never went through onboarding.
- [x] The reset-password form shows which account it is for. Opening a reset link asks the engine who it is for (`POST /auth/reset-password/check`, which doesn't use the link up), so the form says "For sam@uni.edu" and password managers save the new password against that account. A used, replaced or expired link says so straight away, before anything is typed, and "Request a new link" fills in the email when it's known. Checking and resetting are rate-limited per address.

## Phase 4: Accounts, privacy and trust

Google Play and the App Store require account deletion and a privacy policy before they accept the app.

- [x] Export my data: a full download of everything CLR stores. The engine writes it (`GET /auth/me/export`): the account, settings, tasks, sessions, directive pauses, paired devices, when reset links and pairing codes were made, and the whole timeline, with no password hash, tokens or codes. It used to be stitched together in the app and stopped at 30 days of timeline. The timeline also comes as CSV. Both stream, and a student can export 10 times an hour.
- [x] Delete my data and account, in the app and from a web page. Settings → Privacy → Delete my data asks for DELETE and the password, then removes the account and every row CLR keeps about it in one transaction (`POST /auth/me/delete`); the app signs out and says the account is deleted. `/delete-account` on the web app does the same without the app, for the store listings. The running engine is stopped first, so paired extensions and open connections are cut off at once, and an account id is never given out again. A wrong password removes nothing, and there are 5 tries every 15 minutes.
- [x] Privacy policy and terms pages, linked from sign-up, Settings and the store listings. The facts are filled with placeholders (9 December 2026) and the pages stay marked as a draft; reviewing and approving them is the first item of Phase 9.
  - Built: `/privacy` and `/terms` on the web app (for the store listings), and in the app from the sign-up checkbox, Settings → Privacy and More. Both say "Draft, not in effect yet" until `approved` is set in `facts.ts`, and highlight any fact still empty.
- [ ] Password-reset emails delivered. **You (paid):** the email services' free plans (Resend's, for example) only send from a domain you've verified, so this waits for the domain; then add the provider's key on Railway.
  - Engine side built: it sends through Resend or Postmark over HTTPS (Railway's Hobby plan blocks SMTP), or SMTP on Pro. The email goes out after the answer, so timing doesn't show whether an address has an account, and failures are logged. Left for you: pick the service, verify a sending domain with it, and set `RESEND_API_KEY` (or `POSTMARK_SERVER_TOKEN`), `MAIL_FROM` and `APP_URL` on the engine. Then fill `emailProvider` in `frontend/src/components/Legal/facts.ts`.
- [x] Email verification on sign-up. Signing up emails a link that confirms the address (`users.email_verified_at`); it opens the app signed in or out and says how it went. The link is signed with a key of its own, so it can't sign anyone in, and it works for 24 hours. Settings → Account says whether the email is confirmed and sends a new link (5 an hour). A password reset through an emailed link confirms the address too. Nothing is blocked while it's unconfirmed. The emails reach students once an email service is set up (the item above).
- [x] Short-lived sign-in tokens with refresh; sign out of all devices. Access tokens last 15 minutes and name their sign-in; the app renews them with a refresh token that changes each time (a copied one ends the sign-in). Each sign-in is kept as a hash with a label like "Chrome on macOS" and ends 30 days after it was last used. Settings → Account (More on phones) lists where you're signed in and signs out of one or all the others, straight away, live stream included. A password reset signs out everywhere. Everyone signs in once more after this update.
- [x] Help and feedback sends feedback to the engine. A problem, an idea or anything else, up to 2,000 characters and 5 an hour, from More on phones and Settings → Help and feedback on desktop. The student chooses whether CLR may email them about it. It's kept with the account (exported and deleted with it); read it in Railway's database view or with `scripts/feedback.py`.
- [x] Security pass: rate limits on every auth route, security headers, dependency audit in CI, secrets review. Every sign-in, account, pairing and feedback route has a limit, and a test fails if one is added without. The engine sends a locked-down Content-Security-Policy, no-store on sign-in answers and HSTS, takes no cross-origin credentials and hides its API docs when hosted. The web app's Content-Security-Policy is built from each release (no inline scripts but the theme script, by hash), and CI checks it. Sign-in with an unknown email takes as long as a wrong password. CI fails on known vulnerable packages (pip-audit, npm audit); updates are made by hand rather than by Dependabot. A secrets scan of every file and commit found nothing and now runs with the tests; `.gitignore` covers signing keys. Details in SECURITY.md; sign-up still says when an email has an account, until sign-up goes through email.

## Phase 5: Android on Google Play

- [x] Replace Capacitor's leftover icon and splash images. `npm run icons` now draws every Android PNG from the design system's mark too: the rounded and round launcher icons older Android versions use, the adaptive icon's foreground, and the portrait and landscape splash screens (the mark at 96 dp on the app's navy, like the launch theme). CI fails if any icon, web or Android, no longer matches the mark.
- [ ] Release signing; CI builds a signed App Bundle. Built: every push to `main` builds the release App Bundle with a rising `versionCode` (the run number) and the version from `package.json`, signed with the upload key from four GitHub secrets (or a git-ignored `keystore.properties`) and checked with `jarsigner`, unsigned until the key exists. **You (free, needs your password):** run `scripts/android-upload-key.sh` on your own computer: it makes the key outside the repository and adds the four secrets with the GitHub CLI. Keep the key file and password safe (README, Android release signing).
- [ ] Break notifications while the app is closed, checked on a real phone. Built and checked on the Android emulator (Android 16): going to the background schedules the end of the running phase as a notification, coming back cancels it, and with the app's process killed "Break is over" arrived when a one-minute break ended. **You (free):** run a Pomodoro on your own phone, lock it, and check that "Break time" arrives.
- [ ] Store listing: screenshots, description, Data safety form, content rating. Built: `store/` has the title and descriptions within Play's limits, four phone screenshots of the real app (1080 × 1920), the feature graphic and the 512 px icon, made by `node store/make-images.mjs` and checked in CI (`store/check.mjs`), and `store/README.md` has the Data safety answers, the permission explanations and the content-rating answers, matching the privacy policy. **You (paid):** Play Console account ($25), then paste them in.
- [ ] Closed test with at least 12 testers for 14 days. **You (paid):** needs the Play Console account; then invite the testers.
- [ ] Production release. **You (paid):** after the closed test, in the Play Console.

## Phase 6: iOS on the App Store

- [ ] **You (paid):** Apple Developer Program joined ($99 a year). Xcode 27.3 is installed.
- [x] iOS project added (`npx cap add ios`): icon, splash, safe areas, status bar, keyboard, haptics, notifications. `frontend/ios` uses Swift Package Manager (no CocoaPods) with the app's five plugins (app, haptics, local notifications, splash screen, status bar), so haptics, notifications and the status bar work through the same code as on Android. `npm run icons` draws the 1024 px app icon and the launch screens from the mark, without an alpha channel, and CI checks they match it. The web app already pads for the notch and home indicator (`viewport-fit=cover` and `safe-area-inset`), and the iOS web view resizes for the keyboard by itself. `Info.plist` says the app uses no non-exempt encryption, which saves a question on every TestFlight upload.
- [ ] Tested on the iOS Simulator and a real iPhone. CI opens it on a simulator on every push (above). Checked by hand on 15 December 2026 on an iPhone 18 Pro simulator (Xcode 27.3) against the live engine: signing in, every tab, live load and the source chips, and the Sources page. **You (free):** try it on your own iPhone (a free Apple account can run it there for 7 days at a time; steps in README → Build the iOS app).
- [x] CI builds the iOS app. `.github/workflows/ios.yml` builds it for the Simulator on GitHub's macOS machines on every push to `main` and every pull request, checks `cap sync` leaves the project as committed, opens it on an iPhone simulator, checks it's still running 20 seconds later, and keeps the build and a screenshot. Signed builds for TestFlight wait for the Apple Developer Program.
- [ ] TestFlight beta, then App Store review (privacy labels, account deletion). Ready: the listing text and iPhone 6.9" screenshots in `store/`, and the privacy label, review notes and age rating in `store/README.md`; account deletion is in the app. **You (paid):** Apple Developer Program ($99 a year), then signing, TestFlight and a demo account for App Review (sample data fills the screens, so it needs no sources).

## Phase 7: Extensions in their stores

- [x] Browser extension icons and store images. `npm run icons` draws the browser extension's and LMS connector's toolbar and store icons (16 to 128 px) and the VS Code extension's Marketplace icon from the mark, and CI checks they match it. `node plugins/scripts/store-images.mjs` makes the store screenshots (1280 × 800), small promo tiles (440 × 280) and marquees (1400 × 560) in `plugins/store/` from the extensions' own popup, blocked page and options page, and from the web app's task list with sample data. `check-store-images.mjs` checks them against the Chrome, Firefox and Edge rules in CI.
- [ ] Chrome Web Store listing. Ready: the listing text in `store/listings.json` (checked against the store's limits and the manifests in CI), the images in `plugins/store/`, and the single purpose, permission reasons and data disclosures in `store/README.md`. **You (paid):** Chrome Web Store developer account ($5), then upload the zips.
- [ ] Firefox version and Firefox Add-ons listing. Built: `plugins/scripts/package-browser.mjs` packages the browser extension and LMS connector for Firefox 140+ (event-page background, add-on ids, the data-collection declaration) next to the Chrome zips, checked in CI. The listing text is in `store/listings.json`, and `store/README.md` → Firefox Add-ons walks through the submission. **You (free):** try them in Firefox, then make a free addons.mozilla.org account and submit the `-firefox-` zips from the release.
- [x] LMS connector works on a school's own LMS address (not only `*.instructure.com` and the other hosted addresses). The connector's options have **Your school's LMS**: the student adds an address, the browser asks for that one site, and the connector registers its content script there (and again when the browser starts). Removing it unregisters the script and gives the permission back. `check-lms-sites.mjs` checks the addresses and the add, sync and remove steps in CI.
- [x] LMS connector imports real deadlines (Canvas planner or calendar feed) into the task queue. Canvas is read from the student's planner while they are signed in (at most every 30 minutes). Other LMSs work through the calendar (iCal) address pasted in the connector's options, read hourly and kept in the browser. Deadlines due in the next 14 days arrive through `POST /actions/tasks/import` (LMS connector only) with a due date and a link. Anything due within a day goes to the top whatever the load, and a deadline the student marked done or deleted stays that way. Tested in `tests/test_deadlines.py`, `check-deadlines.mjs` and the app's `due.test.ts`.
- [ ] VS Code Marketplace and Open VSX listings. Built: Actions → "Publish the VS Code extension" (`.github/workflows/publish-vscode.yml`) packages it and publishes to each store whose token is in the repository's secrets. The Marketplace page (the extension's README) and its description, categories and keywords are written; `store/README.md` → VS Code Marketplace has the steps. **You (free, needs your accounts):** make a Marketplace publisher and an Open VSX account, set `publisher` in `plugins/vscode-extension/package.json` to your publisher id, add the `VSCE_PAT` and `OVSX_PAT` secrets, and run it.

## Phase 8: Smarter CLR

- [x] Optional "How loaded do you feel?" check-ins in the app, saved as labels. Off until the student picks how often in Settings (every 30 minutes, hour or 2 hours); Now never asks during focus or without a live reading, and "Does this feel right?" under the reading checks in any time. Each answer (1 very light to 5 overloaded) is kept by `POST /check-ins` with CLR's load score, context, confidence, estimator and the eight activity rates at that moment, so it can label training data. Undo, export and account deletion cover them, and the privacy policy says so. Tested in `tests/test_check_ins.py` and the app's `checkIn.test.ts`.
- [ ] Retrain the estimator on real labelled data and publish its accuracy against the simulated model. Built: `scripts/retrain_estimator.py` reads the check-in answers, scores what CLR showed, the bundled (simulated) model and a model retrained on the answers plus the simulated data, testing the retrained one only on students it never saw (mean error, within one step, rank correlation), writes the table to `docs/model-accuracy.md`, and with `--save` replaces the model only when it's better and there are at least 200 answers from 10 students. Tested in `tests/test_retrain_estimator.py`. **Waiting on data, not money:** students answering check-ins; then run it against Railway's database and publish the table.
- [x] A personal baseline for each student. `GET /timeline/baseline` works out what load is usual for the student from their own last 14 days, counting every observed minute once, and is ready after 2 hours of readings over 3 days. Now draws the usual range (the middle half of their minutes) just outside the gauge's arc and says whether a reading is higher than usual, usual or lower; before it's ready it shows how far it has got. Settings → Load thresholds offers thresholds fitted to the student (high load where only 1 in 10 of their minutes goes), with Undo, and never applies them by itself. Tested in `tests/test_baseline.py` and the app's `baseline.test.ts`.
- [x] Weekly reflection from the student's own numbers, with "Not helpful" feedback. `GET /insights/reflection` works out up to four observations about a week on the engine, by rules, with no AI and nothing sent anywhere: the best two focus hours, focus against the same part of last week (or the strongest day), how far into a session fatigue tends to start, how much lower load is after a pause, the part of the day the student gets stuck in most, and how often CLR matched their check-ins. Insights shows them (the app's own shorter version offline or with sample data). "Not helpful" hides it for the week on every device and keeps which rules wrote it (`PUT /insights/reflection/feedback`, with Undo), so the unhelpful ones can be found; export, deletion and the privacy policy cover it. Tested in `tests/test_reflection.py` and the app's `insights.test.ts`.
- [ ] An AI writer for the weekly reflection: the same observations, worded by a model. The rules stay the facts; only `write()` in `engine/insights/reflection.py` changes. **You (paid):** an AI provider's API key, which is billed per use.
- [ ] Push notifications from the engine (FCM and APNs) for breaks and overload. Breaks already reach a closed Android app as scheduled notifications (Phase 5). Built for Android (FCM): the engine watches each tick and pushes "Your load has been high for a while" with the app closed (at most every 15 minutes, never during Do Not Disturb or a break, only where Overload warnings are on); the app registers the phone through `/push` once notifications are allowed and stops on sign-out; Settings → Notifications → Test sends one; a build without Firebase never starts push (`ClrPushPlugin.java`). Tested in `tests/test_push.py` (signing in to Google, the message, gone phones, the rule, the API) and the app's tests, and on the Android emulator with and without a Firebase file. **You (free, needs your Google account):** make the Firebase project, add the `GOOGLE_SERVICES_JSON` secret and the engine's `CLR_FIREBASE_SERVICE_ACCOUNT` variable (README → Push notifications), then press Test on your phone. **You (paid):** iPhone push (APNs) needs the Apple Developer Program.
- [x] The phone as a source: Android usage access, opt-in only. Settings → Connected sources → This phone (Android app only) is off until the student turns it on and allows CLR in Android's Usage access list. The app then sends which app came to the front (by name) and when the screen turned off and on, read from Android's own usage history whenever CLR is open, so nothing runs in the background. The engine reads them as window changes and idle (`engine/telemetry/sources/phone.py`) and keeps only the app's name. The privacy policy says so. Tested in `tests/test_phone_source.py` and the app's `phoneUsage.test.ts`, and on the Android emulator end to end against a local engine.
- [x] A desktop agent for apps outside Chrome and VS Code (the engine already reads desktop events). One Python file with no extra packages, downloaded from the web app (`/downloads/clr-desktop-agent.py`). Connecting it in the app shows the download and one command, `python3 clr-desktop-agent.py --pair <code> --install`, which pairs it and starts it now and at every login (a LaunchAgent on macOS, the Startup folder on Windows, XDG autostart on Linux). `--uninstall`, `--status` and `--stop` too, and only one copy runs at a time. Linux now reads the app in front through `xdotool`. Tested in `tests/test_desktop_agent.py` (login entries for each system, install and uninstall, one copy at a time, Linux, and that the download is the engine's copy and runs on its own) and the app's `desktopAgent.test.ts`; paired and run end to end against a local engine.

## Phase 9: Launch

- [ ] **You:** review the privacy policy and terms to your standard before launch. The facts in `frontend/src/components/Legal/facts.ts` are placeholders from 9 December 2026: who runs CLR (the LICENSE name), the contact email (a Gmail address for now), the governing law (no state named), the server region (check Railway), the email provider (Resend) and backup days (30). Then set `effective` to the launch date and `approved: true`, which takes "Draft" off both pages.
- [x] Error monitoring and uptime alerts for the engine and the apps. The engine counts its own failures and the apps' crash reports for an hour and shows them on `/health` with the deployed commit (`engine/api/errors.py`); the apps report crashes without the student's data and show a "Reload" screen instead of a blank page. The Uptime workflow checks the engine and web app every 15 minutes and opens an issue when something is down, closing it once it's back (README → Monitoring). An outside service like Sentry would add stack traces; it needs your free account.
- [x] README, architecture and API docs up to date; interactive API docs published at `/api-docs/` on the web app, where "Try it" sends real requests to the hosted engine. CI fails if `openapi.json` falls behind the engine, a route has no description, or a route is missing from `docs/api.md`.
- [x] Sample data for a first look, for store reviewers and for the demo video. **Show me with sample data** on an empty Now screen, and **More → Help and feedback → Sample data** any time, fill the app with a made-up 15-minute study session that repeats (deep focus, shallow work, stuck, fatigue, a break, back to focus) and a week of history, worked out on the device (`frontend/src/sample/`). The student's own tasks reorder to the sample load and the suggested Pomodoro length follows it. A banner says so on every screen. Started from Now, it switches to the student's own data as soon as a source sends. Nothing is written to the account, and check-ins are paused so sample readings never become training labels. The dev mock engine uses the same week. Tested in `sampleData.test.ts` and `sampleMode.test.ts`, and checked in the browser and on the iPhone simulator.
- [ ] Demo video, screenshots and a landing page. Built: the landing page at `/about/` with the store screenshots, and the video's script and shot list in `docs/demo-video.md`. **You (free):** record the video with a demo account.
- [x] Versioned releases with a changelog. [v0.4.0](https://github.com/Space-Paragon1/Cognitive-Inference-Engine/releases/tag/v0.4.0) is the first. Built: one version (0.4.0) for the engine and apps, checked in CI by `scripts/check_release.py`; `CHANGELOG.md`; and the Release workflow, which publishes a GitHub release with the downloads when a `v*` tag is pushed (README → Releases).
