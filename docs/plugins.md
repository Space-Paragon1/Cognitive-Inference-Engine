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

## Desktop Agent

The desktop agent reports which app is in front and when you're idle, at the OS level: no browser or IDE needed. It's a Python program in this repository (no extra packages) that runs in a terminal.

### Pair and run

Get a code in the CLR app (Settings → Connected sources → Desktop agent → Connect), then, from the repository:

```bash
python -m engine.telemetry.desktop_agent --pair XXXX-XXXX
```

It reports to the hosted engine, like the extensions (CI checks the address matches theirs). For an engine on this computer add `--url http://127.0.0.1:8765`, or set `CLR_ENGINE_URL`. The address and device token are saved in `~/.config/clr/desktop-agent.json` (`%APPDATA%\clr\` on Windows), so afterwards it's just:

```bash
python -m engine.telemetry.desktop_agent
```

It reports while it runs; Ctrl+C stops it. `python start.py --agent` starts a local engine and the agent together, and the agent then reports to that local engine unless it was paired with another.

On macOS, the first run asks to let your terminal control **System Events** (that's how it reads the front app's name). Without it, the agent sends idle time only.

### What it collects

| Signal | Platform API | Event |
|---|---|---|
| The front app's name | Win32 `GetForegroundWindow` / macOS `osascript` | `WINDOW_FOCUS` |
| No keyboard or mouse input for 60 s, and back | Win32 `GetLastInputInfo` / macOS `ioreg` (`HIDIdleTime`) / Linux `xprintidle` | `MOUSE_IDLE` / `MOUSE_ACTIVE` |

### Platform support

| Platform | Status |
|---|---|
| Windows | App name, window title and idle time (`ctypes`, no extra packages) |
| macOS | App name and idle time |
| Linux | Idle time only, with `xprintidle` installed; no app names yet |

The engine keeps each app switch and idle spell in your event log with the
app's name only. The Windows window title helps with the load estimate and
isn't stored.

### Options

```bash
python -m engine.telemetry.desktop_agent --url http://127.0.0.1:8765 --interval 1.0
```

`--interval` is how often it checks, in seconds (default 1).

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

# Terminal 2: simulate telemetry
python scripts/simulate.py                   # cycle all scenarios
python scripts/simulate.py --scenario stuck  # specific scenario
python scripts/simulate.py --loop --speed 2  # fast infinite loop
```

Open the dashboard at `http://localhost:5173` to watch the load gauge and timeline respond in real time.
