# Cognitive Load Router for VS Code

Shows your study load in the status bar, worked out from how you code: your typing rhythm, compile errors and file switches. Never your code.

[Cognitive Load Router](https://pretty-grace-production-e75e9439.up.railway.app/about/) (CLR) estimates how mentally loaded you are while you study and adjusts around you: Pomodoros sized to your load, break reminders, and a task list in the right order. This extension is one of its sources. You need a free CLR account.

## Install

From the Extensions view, search for "Cognitive Load Router". Or download `clr-vscode-<version>.vsix` from the [latest release](https://github.com/Space-Paragon1/Cognitive-Inference-Engine/releases/latest), then in the Extensions view open the **…** menu → **Install from VSIX…**.

## Connect

1. Run **CLR: Connect to Engine** from the Command Palette.
2. Enter the code shown in the CLR app under Settings → Connected sources.

The extension uses the hosted engine. To use an engine running on this computer instead, set `clr.engineUrl` to `http://127.0.0.1:8765` in Settings first.

The status bar item shows your load once the engine has a few seconds of activity. While a Pomodoro runs it also shows the time left (or "paused", or "break"), and its tooltip lists what CLR is doing, such as silencing notifications.

## What it sends

- The time between keystrokes, never the keys themselves
- File saves and switches: the file name and its language
- The number of compile errors in a file
- Debugging starting and stopping, tests passing or failing, task names

It never sends your code. The engine uses these events to estimate your load. For your event log in History it keeps when you saved, switched file, hit compile errors or debugged, without file names, for 30 days. Typing isn't kept.

Turn sending off at any time with **CLR: Toggle Telemetry**, or remove this editor with **CLR: Disconnect**.

The [privacy policy](https://pretty-grace-production-e75e9439.up.railway.app/privacy) covers everything CLR keeps and how to download or delete it.

## Build the installer

```bash
npm install
npm run package
```

This writes `clr-vscode.vsix`. Install it from the Extensions view (… menu → Install from VSIX).
