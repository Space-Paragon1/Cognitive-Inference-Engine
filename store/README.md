# Store listings

Everything the store forms ask for, ready to paste once the accounts exist
(ROADMAP, Phases 5 to 7). The images and text are checked in CI
(`node store/check.mjs`); the answers below follow the privacy policy, so
change both together.

| File | What it is |
|---|---|
| `listings.json` | Title, descriptions and keywords for Google Play, the App Store, and the browser extension and LMS connector (Chrome Web Store and Firefox Add-ons), within each store's limits |
| `google-play/phone-{1..4}.png` | Phone screenshots, 1080 × 1920: Now, Focus, Tasks, History |
| `google-play/feature-graphic.png` | The feature graphic, 1024 × 500 (required) |
| `google-play/icon-512.png` | The hi-res icon, 512 × 512 |
| `app-store/iphone-6.9-{1..4}.png` | iPhone 6.9" screenshots, 1320 × 2868 (App Store Connect scales them for smaller iPhones) |
| `images.json` | What each image shows, for alt text |

The screenshots are the real app with its mock engine and the sample student,
not drawn by hand. After changing a screen, make them again from the repo root
(needs Chrome and `npm ci` in `frontend/`):

```bash
node store/make-images.mjs
node store/check.mjs
```

The extensions' images are in `plugins/store/`.

---

## Google Play Console

**App content → Privacy policy:** `https://pretty-grace-production-e75e9439.up.railway.app/privacy`

**App content → Data safety.** CLR collects data, encrypts it in transit
(HTTPS), and lets students delete it (Settings → Privacy → Delete my data, and
`/delete-account` on the web). Nothing is shared with third parties: the email
provider only delivers CLR's own emails (that counts as a service provider,
not sharing). Nothing is used for ads or sold.

| Data type (Play's name) | Collected | Optional | Why (Play's purposes) |
|---|---|---|---|
| Personal info → Email address | Yes | No (needed for an account) | Account management, App functionality |
| App activity → App interactions | Yes: tab and window switches, idle, timers, tasks, load readings | No | App functionality, Analytics (the student's own insights) |
| App activity → Other user-generated content | Yes: task titles, check-in answers, feedback | Yes | App functionality |
| App activity → Installed apps / Other actions | Yes, only with This phone on: the name of the app in front and when the screen turns on or off | Yes | App functionality |
| App info and performance → Crash logs | Yes: the screen, the error's name and message, the app's version | No | App functionality (fixing problems); not linked to the account |
| Location, contacts, photos, messages, financial, health | No | | |

**Account deletion URL:** `https://pretty-grace-production-e75e9439.up.railway.app/delete-account`

**Permissions declarations.** `PACKAGE_USAGE_STATS` is a special access the
student grants in Android's Settings → Usage access, only after turning on This
phone; explain it as "Shows which app is in front, so picking up the phone
mid-study counts in the student's load. Off until they turn it on." The app
declares `<queries>` for launcher apps instead of asking for
`QUERY_ALL_PACKAGES`, so no declaration is needed for that.
`SCHEDULE_EXACT_ALARM` is for the break timer ending on time: an alarm-clock
style use the student can turn off.

**Content rating (IARC questionnaire).** Category: Utility, productivity,
communication or other. No violence, sexuality, language, controlled
substances, gambling or user-to-user communication. Users can't share content
with each other. It doesn't share the user's location. Expected rating:
Everyone / PEGI 3.

**Target audience.** 18 and over, or 13 and over if schools will use it. Under
13 brings Google's Families policy, which CLR doesn't meet (it has accounts
with email sign-up and no parental consent), so don't choose it.

**Ads:** No ads.

---

## App Store Connect

**App Privacy (privacy nutrition label).** Data linked to the user, none used
for tracking:

| Apple's category | Data | Purpose |
|---|---|---|
| Contact Info → Email Address | The account's email | App Functionality |
| User Content → Other User Content | Task titles, check-in answers, feedback | App Functionality |
| Usage Data → Product Interaction | Load readings, timers, focus sessions, events from the sources the student connects | App Functionality, Analytics |
| Identifiers → User ID | The account id | App Functionality |
| Diagnostics → Crash Data | The screen, the error's name and message, the app's version (not linked to the student) | App Functionality |

"Data Used to Track You": none. The iOS app has no phone source (Apple doesn't
let apps read other apps' usage).

**Review notes.** CLR needs an account, so App Review needs a demo account:
make one on the hosted app, and give its email and password in "Sign-In
Information". It needs no paired sources: say that **Show me with sample data**
on the Now screen fills every screen with a made-up study session (More → Help
and feedback → Sample data turns it off). Account deletion is in
the app (More → Privacy → Delete my data), which Apple requires.

**Export compliance.** `ITSAppUsesNonExemptEncryption` is `false` in
`Info.plist` (HTTPS only), so App Store Connect doesn't ask on each upload.

**Age rating.** None of the content descriptors apply: 4+.

---

## Chrome Web Store (browser extension and LMS connector)

**Single purpose.** Browser extension: "Measures browsing rhythm (tab
switches, scrolling, idle) so Cognitive Load Router can estimate the student's
study load, and blocks distracting sites during focus mode." LMS connector:
"Sends learning-platform activity and upcoming deadlines to Cognitive Load
Router."

**Permission justifications (browser extension):**

| Permission | Why |
|---|---|
| `tabs` | Notices when the student switches tabs and which site (host only) is in front |
| `activeTab`, `scripting` | Shows the focus-mode overlay on a blocked site |
| `idle` | Notices when the student steps away, so idle time doesn't count as load |
| `storage` | Keeps the pairing, the engine's address and the blocked-sites list |
| `alarms` | Sends buffered events and checks focus mode every minute |
| Host permission for the CLR engine | Sends the events to the student's own CLR account |

**Permission justifications (LMS connector):** `storage` (pairing, the
calendar address, which stays in the browser), `idle`, `alarms` (reads
deadlines at most every 30 minutes), `scripting` (registers the content script
on a school's own LMS address, only after the student adds it), and host
permissions for the hosted Canvas, Blackboard and Moodle addresses.

**Data usage disclosures.** Collects "Web history" (the host of the tab in
front) and "User activity" (tab switches, scroll speed, idle), only to provide
the extension's purpose; not sold, not used for anything unrelated, not used
for credit decisions. Privacy policy: the address above.

**The listing text** is `browserExtension` and `lmsConnector` in
`listings.json`: name, summary (the manifest's description), description,
category, support email, homepage and privacy policy. Upload the `-chrome-`
zips from the latest [release](https://github.com/Space-Paragon1/Cognitive-Inference-Engine/releases),
or make them with `node plugins/scripts/package-browser.mjs`.

---

## Firefox Add-ons (browser extension and LMS connector)

Free: a Mozilla account at addons.mozilla.org, then **Submit a New Add-on**
once for each extension.

1. **How to distribute:** "On this site".
2. **Upload** the `-firefox-` zip from the latest release (or
   `node plugins/scripts/package-browser.mjs`). It already has its add-on id
   (`browser@cognitiveloadrouter.app`, `lms@cognitiveloadrouter.app`), Firefox
   140 or later (142 on Android), and the data it collects, which Firefox shows
   at install.
3. **Source code:** answer **No**. The extensions are plain JavaScript, not
   minified or bundled, so reviewers read the zip itself.
4. **Describe:** paste `browserExtension` or `lmsConnector` from
   `listings.json`; pick the category listed there; the screenshots are in
   `plugins/store/` (Firefox shows them at 1280 × 800).
5. **Notes to reviewer:** "The add-on sends activity to the user's own CLR
   account. To try it, make a free account at
   https://pretty-grace-production-e75e9439.up.railway.app, open Settings →
   Connected sources → Browser (or LMS) → Connect, and enter the code in the
   add-on's popup (or options page)."

Each later version: bump `version` in the manifest, package, and upload the
new zip under **Manage My Submissions → Upload New Version**.

---

## VS Code Marketplace and Open VSX (VS Code extension)

The page is `plugins/vscode-extension/README.md`; the name, description,
categories, keywords and links come from its `package.json`. Both are free.

1. **Marketplace:** sign in at https://marketplace.visualstudio.com/manage with
   a Microsoft account and create a publisher. Its id goes in `publisher` in
   `plugins/vscode-extension/package.json` (now `clr`, a placeholder).
2. **Token:** at https://dev.azure.com (same account) make a personal access
   token with the **Marketplace → Manage** scope and "All accessible
   organizations". Add it to the repository's secrets as `VSCE_PAT`.
3. **Open VSX** (for VSCodium, Cursor and other editors): sign in at
   https://open-vsx.org with GitHub, sign the publisher agreement, make an
   access token, and add it as `OVSX_PAT`. Create the namespace once with the
   same id as the publisher (`npx ovsx create-namespace <id> -p <token>`).
4. **Publish:** Actions → "Publish the VS Code extension" → Run workflow. It
   publishes to each store whose token is set, and skips the other.

Each later version: bump `version` in its `package.json` and run the workflow
again.
