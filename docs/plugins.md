# Plugin Integration Guide

Plugins are the signal collectors. They observe the student's digital environment and POST telemetry to the CLR engine. Any tool can become a CLR plugin by sending HTTP events to `http://127.0.0.1:8765/telemetry/batch`.

---

## Browser Extension (Chrome / Firefox)

### Install (Development)

1. Open `chrome://extensions`
2. Enable **Developer mode** (top-right toggle)
3. Click **Load unpacked**
4. Select `plugins/browser-extension/`

The extension icon appears in the toolbar. Click it to see the live load gauge popup.

### What it collects

| Signal | How | Why |
|---|---|---|
| Tab switches | `chrome.tabs.onActivated` | Context switching rate |
| Navigation | `chrome.tabs.onUpdated` | Academic vs distraction detection |
| Scroll velocity | Content script `scroll` event | Attention depth indicator |
| Idle/active | `chrome.idle.onStateChanged` | Session energy estimation |

### Focus mode tab blocking

When the engine activates focus mode with `block_tabs: true`, the extension:
1. Polls `/actions/focus` every 3 seconds
2. Stores the focus state, with the student's blocked-sites list, in `chrome.storage.local`
3. Content script checks this and overlays a blocking screen on pages from a site on the list

Only the sites on the student's list are blocked; everything else stays open. Students edit the list in the app (Settings, Blocked sites, or "Edit list" on the Focus mode card). A page is blocked when its host is on the list or under one (`reddit.com` covers `old.reddit.com`). The CLR app and the engine are never blocked. With an engine too old to send a list, the extension uses the engine's starter list (`STARTER_SITES` in `content.js`; CI checks it matches `DEFAULT_BLOCKED_SITES` in `engine/settings.py`). Each focus session allows three 5-minute passes, one site each. The engine counts them per session (`POST /actions/focus/passes`), so every browser and the app show the same count, and adding time or switching blocking in the app keeps them. With an engine too old to count passes, the extension counts them itself and treats a session that starts again as a new one.

### Configuration

Edit `background.js`:
```js
const API_BASE = "http://127.0.0.1:8765";   // engine URL
const FLUSH_INTERVAL_MS = 5000;              // how often to flush events
```

---

## VSCode Extension

### Install (Development)

```bash
cd plugins/vscode-extension
npm install
npm run compile
```

Press **F5** in VSCode to open the Extension Development Host with the plugin active.

To install permanently: package with `vsce package` and install the `.vsix`.

### What it collects

| Signal | VSCode API | Internal event type |
|---|---|---|
| Compile errors | `vscode.languages.onDidChangeDiagnostics` | `COMPILE_ERROR` |
| Keystroke cadence | `workspace.onDidChangeTextDocument` | `KEYSTROKE` |
| File saves | `workspace.onDidSaveTextDocument` | `FILE_SAVE` |
| File switches | `window.onDidChangeActiveTextEditor` | `FILE_SWITCH` |
| Debug start/stop | `debug.onDidStartDebugSession` | `DEBUG_START` / `DEBUG_STOP` |

### Configuration

In VSCode settings (`Ctrl+Shift+P` → "Preferences: Open Settings"):

| Setting | Default | Description |
|---|---|---|
| `clr.engineUrl` | The hosted engine | Engine API URL; `http://127.0.0.1:8765` for one on this computer |
| `clr.telemetryEnabled` | `true` | Enable/disable data collection |

Or toggle via command palette: **CLR: Toggle Telemetry**

### Status bar

One item on the right: your load and context (`$(target) 62% Deep focus`), with
"· take a break" and the theme's warning colour at fatigue. While a Pomodoro
runs it adds the clock (`$(watch) 11:24`, `4:56 break`, or `11:24 paused`,
which holds still). The tooltip lists the directives CLR is applying; ones you
paused in the app drop out. Load comes live from the engine; the clock and
directives are read every 10 seconds and just after a phase ends.

---

## This phone (Android)

The CLR Android app can count the phone as a source: which app is in front and when the screen turns on or off, so picking up the phone mid-study shows in the load like switching windows does. It's off until the student turns it on in Settings → Connected sources → **This phone** (shown in the Android app only).

**Turn on** opens Android's **Usage access** list, where the student allows CLR. `PhoneUsagePlugin` (`frontend/android/app/src/main/java/com/cognitiveloadrouter/app/PhoneUsagePlugin.java`) then reads Android's usage history (`UsageStatsManager.queryEvents`). Android keeps that history for days, so nothing runs in the background: when the app opens, comes back to the front, and every minute while it's open, `src/lib/phoneUsage.ts` reads what happened since the last time (at most 23 hours back) and sends it with the student's own sign-in to `POST /telemetry/batch`:

| On the phone | Sent | The engine reads it as |
|---|---|---|
| An app comes to the front (not CLR or the home screen) | `APP_FOREGROUND` with the app's name as the launcher shows it, never its package or anything inside it | `window_change` |
| The screen turns off / on | `SCREEN_OFF` / `SCREEN_ON` | `idle_start` / `idle_end` |

An app reopening straight after itself counts once, and a sync sends at most the newest 100 events (the event log takes 120 a minute). The timeline keeps the app's name and when (`engine/telemetry/sources/phone.py`). **Turn off** stops sending; the student can also take CLR off the Usage access list.

The manifest asks for `PACKAGE_USAGE_STATS` (granted only in Android's settings) and declares `<queries>` for launcher and home apps, so CLR can read app names without asking to see every installed package. For the Play Store's Data safety form, this is "App activity → Other actions/App interactions", collected optionally.

Tested in `tests/test_phone_source.py` and `src/lib/phoneUsage.test.ts`, and on the Android emulator against a local engine: turning it on opened Usage access, and after switching apps and turning the screen off and on, the engine's timeline had each app by name and the screen going off and on.

---

## Desktop Agent

The desktop agent reports which app is in front and when you're idle, at the OS level, for apps outside Chrome and VS Code. It's one Python file with no extra packages (Python 3.9 or newer), served by the web app at `/downloads/clr-desktop-agent.py`.

### Pair, and start at login

In the CLR app, open Settings → Connected sources → Desktop agent → Connect. Under the pairing code it links the download and shows the command to run in the folder you saved it to:

```bash
python3 clr-desktop-agent.py --pair XXXX-XXXX --install
```

(`py` instead of `python3` on Windows.) `--pair` saves the engine address and device token to `~/.config/clr/desktop-agent.json` (`%APPDATA%\clr\` on Windows). `--install` copies the agent to that folder and starts it now and at every login:

| Platform | Start at login |
|---|---|
| macOS | `~/Library/LaunchAgents/app.clr.desktop-agent.plist`, loaded with `launchctl`; output in `~/Library/Logs/clr-desktop-agent.log` |
| Windows | `CLR desktop agent.cmd` in the Startup folder, run with `pythonw` (no console window) |
| Linux | `~/.config/autostart/clr-desktop-agent.desktop` |

Other options:

| Option | What it does |
|---|---|
| `--uninstall` | Stops it, takes it out of login and deletes the installed copy. The pairing stays, so `--install` needs no new code. |
| `--status` | Whether it's paired, running and starting at login, and which engine it reports to |
| `--stop` | Stops the running agent (it starts again at the next login if installed) |
| `--url` | Another engine (`http://127.0.0.1:8765` for one on this computer, or `CLR_ENGINE_URL`). The app adds it to the command when it isn't talking to the hosted engine. |
| `--interval` | How often it checks, in seconds (default 1) |

Only one agent runs at a time: it holds `127.0.0.1:47219` (`CLR_AGENT_PORT`), which also answers `--status` and `--stop`, so starting a second copy (from a terminal while the login one runs, say) does nothing. It keeps a short log in CLR's folder (`desktop-agent.log`, never the token or what's in a window).

Run it without `--install` to report only while that terminal is open; Ctrl+C stops it. From the repository, `python -m engine.telemetry.desktop_agent` is the same program, and `python start.py --agent` starts a local engine and the agent together (the agent then reports to that local engine unless it was paired with another).

On macOS, the first run asks to let it control **System Events** (that's how it reads the front app's name). Without it, the agent sends idle time only.

### What it collects

| Signal | Platform API | Event |
|---|---|---|
| The front app's name | Win32 `GetForegroundWindow` / macOS `osascript` / Linux `xdotool` | `WINDOW_FOCUS` |
| No keyboard or mouse input for 60 s, and back | Win32 `GetLastInputInfo` / macOS `ioreg` (`HIDIdleTime`) / Linux `xprintidle` | `MOUSE_IDLE` / `MOUSE_ACTIVE` |

### Platform support

| Platform | Status |
|---|---|
| Windows | App name, window title and idle time (`ctypes`, no extra packages) |
| macOS | App name and idle time |
| Linux (X11) | App name, window title and idle time, with `xdotool` and `xprintidle` installed. Wayland doesn't let apps see the window in front, so there it sends nothing. |

The engine keeps each app switch and idle spell in your event log with the
app's name only. Window titles help with the load estimate and aren't stored.

### The download

`engine/telemetry/desktop_agent.py` is the source; `frontend/public/downloads/clr-desktop-agent.py` is the copy the web app serves (as a download, never cached). `tests/test_desktop_agent.py` fails if they differ, and checks the copy runs on its own outside the repository. After changing the agent:

```bash
cp engine/telemetry/desktop_agent.py frontend/public/downloads/clr-desktop-agent.py
```

---

## Building a Custom Plugin

Any process can be a CLR plugin. Minimum viable plugin in Python:

```python
import json, time, urllib.request

API = "http://127.0.0.1:8765"

def send(events):
    data = json.dumps(events).encode()
    req = urllib.request.Request(
        f"{API}/telemetry/batch", data=data,
        headers={"Content-Type": "application/json"}, method="POST"
    )
    urllib.request.urlopen(req, timeout=3)

# Example: send a custom event every 5 seconds
while True:
    send([{
        "source": "desktop",        # browser | ide | desktop
        "type": "WINDOW_FOCUS",
        "timestamp": time.time(),
        "data": {"app": "MyApp", "title": "My Window"}
    }])
    time.sleep(5)
```

### Minimum viable plugin in JavaScript (Node.js / browser)

```js
async function sendEvents(events) {
  await fetch("http://127.0.0.1:8765/telemetry/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(events),
  });
}
```

### Custom event sources

If you want to add a new `source` type (e.g. `"lms"` for an LMS integration), extend:

1. `engine/telemetry/sources/` — add `lms.py` with a `parse_lms_event()` function
2. `engine/api/routers/telemetry.py` — add the `elif event.source == "lms"` branch
3. `plugins/browser-extension/background.js` (optional) — if the LMS is web-based

---

## Simulation (No Plugins Required)

To test the full stack without any plugins installed:

```bash
# Terminal 1: start engine
python start.py

# Terminal 2: simulate telemetry, signed in as a test account
export CLR_TOKEN=$(curl -s -X POST http://127.0.0.1:8765/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email": "you@example.com", "password": "your test password"}' | python -c 'import sys, json; print(json.load(sys.stdin)["access_token"])')
python scripts/simulate.py                   # cycle all scenarios
python scripts/simulate.py --scenario stuck  # specific scenario
python scripts/simulate.py --loop --speed 2  # fast infinite loop
```

Make the test account in the app first. Access tokens last 15 minutes, so sign in again for a longer run. Open the app at `http://localhost:5173`, signed in as the same account, to watch the load gauge and timeline respond in real time.
