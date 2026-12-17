# Changelog

What changed in each release of CLR's engine and apps (web, Android, iOS).
The browser extension, LMS connector and VS Code extension have their own
versions, set by each store's rules.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/). To make a release,
see "Releases" in the README.

## [Unreleased]

### Added

- **Block sites for days or months.** Focus → Block sites for longer: pick sites
  from your list and how long (1 day to a year). The browser extension (0.6.0)
  keeps them blocked until then, focus session or not, with no 5-minute passes,
  and even while CLR can't be reached. It can be changed or ended early only in
  the app. The blocked page says until when, and the extension's popup shows it.
- **Add another browser.** Connected sources gets a pairing code for one more
  browser (or computer, or VS Code) while one is already connected, and says how
  many are. The browser extension (0.6.1) and LMS connector (0.3.1) have a
  **Get a code in the CLR app** button that opens that page.

- **Load test.** `scripts/load_test.py` runs many simulated students against a
  local engine and reports each request's latency; `docs/load-test.md` has the
  results for 200 students. `/health` now shows how long the engine's tick
  rounds take and how many ran late (`ticks`).

- **Text size.** Settings → Notifications (or More on a phone) → Text size:
  Default, Large, Larger or Largest (150%). Every font size is now in rem, so
  the browser's own font size setting counts too, and layouts wrap instead of
  scrolling sideways.
- **Accessibility checks in CI.** `npm run a11y` checks WCAG 2.1 AA contrast for
  every text and control colour in both themes, that text is sized in rem, and
  that icon buttons, images, meters and sliders have names. Pages now have a
  `main` landmark, and the load breakdown bars are named for screen readers.
- **Help CLR learn.** Onboarding's last step can turn on "How loaded do you
  feel?" check-ins (about once an hour). If they're off, Now invites the
  student once, two days in: "Ask me every hour" or "Not now" (asked again at
  most once, two weeks later). Never during focus or with sample data. The
  answers are what CLR's estimator is retrained on.
- **Weekly reflection from your own numbers.** Insights → Weekly reflection now
  comes from the engine (`GET /insights/reflection`): up to four observations
  about the week, such as your best two focus hours, focus against the same
  part of last week, how far into a session you tend to tire, whether pauses
  bring your load down, when you get stuck, and how often CLR matched your
  check-ins. Worked out by rules, with no AI. "Not helpful" hides it for the
  week on every device and records which rules wrote it, with Undo. The
  "Preview" badge is gone.
- **Sample data.** "Show me with sample data" on an empty Now screen (and in
  More → Help and feedback) fills the app with a made-up study session and a
  week of history, worked out on the device. The student's own tasks reorder
  to it. It turns off by itself when a source starts sending, writes nothing to
  the account, and pauses check-ins while it's on.
- **Push notifications on Android.** The engine sends "Your load has been high
  for a while" through Firebase Cloud Messaging, so it reaches the phone with
  the app closed: at most every 15 minutes, never during Do Not Disturb or a
  break, and only where Overload warnings are on. Settings → Notifications has
  a Test button. Off until the Firebase project is set up (README → Push
  notifications); builds without it never start push. Phones are in the data
  export and the privacy policy, and deleted with the account.

### Changed

- **The engine writes every student's reading in one go.** Each 2-second round
  of readings is now one database transaction instead of one per student, which
  takes a round from 72 ms to 42 ms with 200 students. A database on a computer
  (SQLite) uses write-ahead logging, so reads don't wait for writes.

### Fixed

- **Disconnect** on a source with several browsers or computers paired removed
  all of them without saying so. It now reads **Disconnect all**.

## [0.4.0] - 2026-12-14

The first tagged release: everything built so far, ready for the stores.

### Added

- **Phone apps.** The Android app, with icons, splash screens and break
  notifications that arrive while the app is closed, and a release App Bundle
  signed with the upload key. The iOS app, built and opened on a simulator in
  CI on every push.
- **The phone as a source** (Android, opt-in): which app is in front and when the
  screen turns on or off, with usage access the student grants.
- **A desktop agent** students download from the web app, pair with a code, and
  start at login on macOS, Windows and Linux.
- **The LMS connector** imports real deadlines from Canvas and calendar feeds
  into the task queue, on a school's own LMS address. Firefox versions of the
  browser extension and LMS connector, and store images for all three
  extensions.
- **"How loaded do you feel?" check-ins**, saved as labels, and a personal
  baseline for each student worked out from their own last 14 days.
- **Retraining on real answers** (`scripts/retrain_estimator.py`): scores the
  bundled model against students' answers and replaces it only when a retrained
  one does better on students it never saw.
- **Accounts you control**: email confirmation, password-reset emails (Resend,
  Postmark or SMTP), short-lived sign-ins with refresh, signing out of other
  devices, exporting your data, and deleting your data and account in the app or
  from a web page. A draft privacy policy and terms in the app and on the web.
- **Help and feedback** that reaches the engine.
- **Store listings** for Google Play and the App Store (`store/`): text within
  each store's limits, screenshots of the real app, and the Data safety and
  privacy label answers.
- **Error monitoring**: the engine counts its own errors and the apps' crash
  reports for an hour and shows them on `/health` with the deployed commit;
  the apps show a "Reload" screen instead of a blank page when a screen fails.
- **Uptime alerts**: a GitHub workflow checks the engine and web app every 15
  minutes and opens an issue when something is down.
- **Releases**: one version across the engine and apps, this changelog, and a
  workflow that publishes a GitHub release with the downloads when a version
  tag is pushed.
- The app shows its version in Settings → Help and feedback.

### Changed

- Load history is kept for one year.
- The engine always accepts the Android and iOS apps' own origins, so they can
  sign in without a hosting setting.
- Security pass: rate limits, security headers, a dependency audit and a
  secrets scan in CI; tokens are signed with PyJWT.
- Node 26, Python 3.13 and current GitHub Actions.

### Fixed

- The load gauge no longer drops below zero when it starts counting.

## [0.3.0] - 2026-12-06

Versions before 0.4.0 were never tagged; these entries are rebuilt from the
commit history.

### Added

- Per-student engines, device pairing, and sign-in for the extensions.
- The redesigned app: Now, Focus, Tasks, History, Insights and Settings, with
  the app shell, charts and every shared component rebuilt from the design.
- Pomodoro pause, resume and skip; breaks on demand; focus sessions; Do Not
  Disturb per student; a blocked-sites list used by the browser extension's
  focus mode.
- Tasks that keep their history, can be edited and undone from any device.
- Daily stats in the student's time zone, "Your best hours", and source events
  in the timeline.
- The web app installs and opens offline, served from a Caddy container on
  Railway; CI checks the engine, the app and the extensions on every push.

## [0.2.0] - 2026-03-13

### Added

- Accounts: registration, sign-in with JWTs, forgot-password, and every API
  route and the live WebSocket behind sign-in.
- Postgres on Railway through SQLAlchemy, with Alembic migrations (SQLite
  locally).
- The Android app through Capacitor, with native notifications and haptics,
  built in CI.
- A mobile layout with bottom tab navigation.

## [0.1.0] - 2026-03-07

### Added

- The cognitive load engine: telemetry in, a load score and context out, and
  directives from the policy engine.
- The dashboard: live load, the cognitive timeline and replay, analytics,
  the directives feed, adaptive Pomodoro and settings.
- The VS Code extension: a status bar with the live load score, and task and
  test tracking.
- The browser extension and the first LMS connector.
