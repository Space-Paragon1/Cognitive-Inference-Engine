"""
CLR desktop agent: tells CLR which app is in front and when you're idle, for
apps outside Chrome and VS Code. One file, Python 3.9 or newer, nothing to
install. Only the app's name is kept by CLR; window titles are used while your
load is worked out and then dropped.

Get it from the CLR app (Settings → Connected sources → Desktop agent →
Connect), which shows the command with your pairing code:

    python3 clr-desktop-agent.py --pair K7QM-9TXR --install

--install copies the agent to CLR's folder (~/.config/clr, or %APPDATA%\\clr on
Windows), starts it now and at every login, and --uninstall undoes that. Other
options: --status, --stop, and --url for an engine other than the hosted one
(http://127.0.0.1:8765 for one on this computer; also CLR_ENGINE_URL).

On Linux it needs xdotool and xprintidle (X11; Wayland doesn't let apps see
the window in front).

This file is the same as engine/telemetry/desktop_agent.py in the CLR
repository; frontend/public/downloads/clr-desktop-agent.py is the copy the web
app serves, and a test checks they match.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

# ---------------------------------------------------------------------------
# Active window detection — platform implementations
# ---------------------------------------------------------------------------

@dataclass
class WindowInfo:
    app: str
    title: str


def _get_active_window_win32() -> Optional[WindowInfo]:
    """Use Win32 API via ctypes — zero extra dependencies."""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None

        # Window title
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd) + 1
        title_buf = ctypes.create_unicode_buffer(length)
        ctypes.windll.user32.GetWindowTextW(hwnd, title_buf, length)
        title = title_buf.value.strip()

        # Process name
        pid = ctypes.wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value
        )
        app = "unknown"
        if handle:
            buf = ctypes.create_unicode_buffer(260)
            size = ctypes.wintypes.DWORD(260)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)
            ):
                import os
                app = os.path.splitext(os.path.basename(buf.value))[0]
            ctypes.windll.kernel32.CloseHandle(handle)

        return WindowInfo(app=app, title=title)
    except Exception:
        return None


def _get_active_window_macos() -> Optional[WindowInfo]:
    try:
        import subprocess
        result = subprocess.run(
            ["osascript", "-e",
             "tell application \"System Events\" to get name of "
             "first application process whose frontmost is true"],
            capture_output=True, text=True, timeout=2,
        )
        app = result.stdout.strip()
        return WindowInfo(app=app, title="")
    except Exception:
        return None


def _get_active_window_linux() -> Optional[WindowInfo]:
    """X11 through xdotool: the window's process name and title."""
    try:
        def ask(*args: str) -> str:
            return subprocess.run(
                ["xdotool", "getactivewindow", *args], capture_output=True, text=True, timeout=2
            ).stdout.strip()

        pid = ask("getwindowpid")
        if not pid.isdigit():
            return None
        app = Path(f"/proc/{pid}/comm").read_text().strip() or "unknown"
        return WindowInfo(app=app, title=ask("getwindowname"))
    except Exception:
        return None


def _get_active_window() -> Optional[WindowInfo]:
    if sys.platform == "win32":
        return _get_active_window_win32()
    if sys.platform == "darwin":
        return _get_active_window_macos()
    return _get_active_window_linux()


# ---------------------------------------------------------------------------
# Input idle time (seconds since the last keyboard/mouse input)
# ---------------------------------------------------------------------------

def _input_idle_seconds_win32() -> Optional[float]:
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        millis = ctypes.windll.kernel32.GetTickCount() - info.dwTime
        return max(millis, 0) / 1000.0
    except Exception:
        return None


_HID_IDLE_RE = re.compile(r'"HIDIdleTime"\s*=\s*(\d+)')


def _input_idle_seconds_macos() -> Optional[float]:
    try:
        out = subprocess.run(
            ["ioreg", "-c", "IOHIDSystem", "-d", "4"],
            capture_output=True, text=True, timeout=2,
        ).stdout
        match = _HID_IDLE_RE.search(out)
        return int(match.group(1)) / 1e9 if match else None   # nanoseconds
    except Exception:
        return None


def _input_idle_seconds_linux() -> Optional[float]:
    try:   # needs the xprintidle package (X11)
        out = subprocess.run(["xprintidle"], capture_output=True, text=True, timeout=2).stdout
        return int(out.strip()) / 1000.0
    except Exception:
        return None


def _input_idle_seconds() -> Optional[float]:
    """None when the platform gives us no way to tell."""
    if sys.platform == "win32":
        return _input_idle_seconds_win32()
    if sys.platform == "darwin":
        return _input_idle_seconds_macos()
    return _input_idle_seconds_linux()


# ---------------------------------------------------------------------------
# Saved pairing (engine URL + device token)
# ---------------------------------------------------------------------------

# The hosted engine, like the browser and VS Code extensions. Keep in step with
# them: plugins/scripts/check-defaults.mjs checks it in CI.
DEFAULT_ENGINE_URL = "https://cognitive-inference-engine-production.up.railway.app"


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "clr"


def config_path() -> Path:
    return config_dir() / "desktop-agent.json"


LOG_MAX_BYTES = 512 * 1024


def log(message: str) -> None:
    """Print, and keep a short log in CLR's folder (the agent often runs with no
    window, from login). Never the device token or what's in a window."""
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    print(f"[CLR desktop agent] {message}")
    try:
        path = config_dir() / "desktop-agent.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            path.replace(path.with_suffix(".log.1"))
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load_saved_config() -> dict:
    try:
        return json.loads(config_path().read_text())
    except (OSError, ValueError):
        return {}


def save_config(engine_url: str, device_token: str) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"engine_url": engine_url, "device_token": device_token}, indent=2))
    try:
        path.chmod(0o600)   # the token is a credential
    except OSError:
        pass
    return path


def pair(engine_url: str, code: str) -> dict:
    """Exchange a pairing code for a device token and save it. Returns the claim response."""
    engine_url = engine_url.rstrip("/")
    body = json.dumps({
        "code": code,
        "name": f"Desktop agent on {socket.gethostname() or platform.system()}",
        "kind": "desktop",
    }).encode()
    req = urllib.request.Request(
        f"{engine_url}/devices/claim",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            data = json.loads(res.read())
    except urllib.error.HTTPError as e:
        detail = json.loads(e.read() or b"{}").get("detail", f"HTTP {e.code}")
        raise RuntimeError(detail) from None
    save_config(engine_url, data["device_token"])
    return data


# ---------------------------------------------------------------------------
# Desktop Agent
# ---------------------------------------------------------------------------

class DesktopAgent(threading.Thread):
    """
    Background thread that:
    1. Polls the active window every `poll_interval_s` seconds
    2. Emits WINDOW_FOCUS events when the app changes
    3. Emits MOUSE_IDLE / MOUSE_ACTIVE from the OS input-idle time
    4. POSTs events to the CLR engine in small batches, with the device token
    """

    def __init__(
        self,
        engine_url: Optional[str] = None,
        device_token: Optional[str] = None,
        poll_interval_s: float = 1.0,
        idle_threshold_s: float = 60.0,
    ):
        super().__init__(daemon=True, name="CLR-DesktopAgent")
        saved = load_saved_config()
        self.engine_url = (
            engine_url or os.environ.get("CLR_ENGINE_URL") or saved.get("engine_url")
            or DEFAULT_ENGINE_URL
        ).rstrip("/")
        self.device_token = (
            device_token or os.environ.get("CLR_DEVICE_TOKEN") or saved.get("device_token")
        )
        self.poll_interval_s = poll_interval_s
        self.idle_threshold_s = idle_threshold_s
        self._stop_event = threading.Event()
        self._buffer: list[dict] = []
        self._last_app = ""
        self._is_idle = False
        self._warned_auth = False

    # ------------------------------------------------------------------
    # Thread lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if not self.device_token:
            log("Not paired, so nothing will be sent. Get a code in the CLR app "
                "(Settings → Connected sources → Desktop agent), then run this with --pair <code>.")
        super().start()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        flush_counter = 0
        while not self._stop_event.is_set():
            self._tick()
            flush_counter += 1
            if flush_counter >= 5:          # flush every ~5 polls
                self._flush()
                flush_counter = 0
            time.sleep(self.poll_interval_s)
        self._flush()                        # final flush on shutdown

    # ------------------------------------------------------------------
    # Polling logic
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        idle_s = _input_idle_seconds()
        if idle_s is not None:
            if idle_s >= self.idle_threshold_s and not self._is_idle:
                self._push_event("MOUSE_IDLE", {"duration_s": round(idle_s, 1)})
                self._is_idle = True
            elif idle_s < self.idle_threshold_s and self._is_idle:
                self._push_event("MOUSE_ACTIVE", {})
                self._is_idle = False

        win = _get_active_window()
        if win is None:
            return
        if win.app != self._last_app:
            self._push_event("WINDOW_FOCUS", {"app": win.app, "title": win.title})
            self._last_app = win.app

    def _push_event(self, event_type: str, data: dict) -> None:
        self._buffer.append({
            "source": "desktop",
            "type": event_type,
            "timestamp": time.time(),
            "data": data,
        })
        if len(self._buffer) > 500:
            del self._buffer[:-500]

    # ------------------------------------------------------------------
    # HTTP flush
    # ------------------------------------------------------------------

    def _flush(self) -> None:
        if not self._buffer:
            return
        if not self.device_token:
            self._buffer.clear()   # not paired: don't hold activity data for nobody
            return
        batch = self._buffer[:]
        self._buffer.clear()
        try:
            req = urllib.request.Request(
                f"{self.engine_url}/telemetry/batch",
                data=json.dumps(batch).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.device_token}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
        except urllib.error.HTTPError as e:
            if e.code == 401 and not self._warned_auth:
                self._warned_auth = True
                log("CLR no longer accepts this pairing (disconnected in the app?). "
                    "Pair again with --pair <code>.")
            elif e.code >= 500:
                self._buffer[:0] = batch
        except (urllib.error.URLError, OSError):
            self._buffer[:0] = batch[-500:]   # engine unreachable — retry next flush


# ---------------------------------------------------------------------------
# One agent at a time: a local socket that also answers --status and --stop
# ---------------------------------------------------------------------------

CONTROL_HOST = "127.0.0.1"
CONTROL_PORT = int(os.environ.get("CLR_AGENT_PORT", "47219"))


class AlreadyRunning(RuntimeError):
    """Another agent holds the control port on this computer."""


class Control(threading.Thread):
    """Holds 127.0.0.1:CONTROL_PORT while the agent runs, so a second copy (from
    login and from a terminal, say) stops instead of sending everything twice.
    It answers "status" with a line of JSON and "stop" by stopping the agent."""

    def __init__(self, agent: "DesktopAgent", port: int = CONTROL_PORT):
        super().__init__(daemon=True, name="CLR-DesktopAgent-control")
        self.agent = agent
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.bind((CONTROL_HOST, port))
        except OSError:
            self.sock.close()
            raise AlreadyRunning(f"port {port} is in use") from None
        self.sock.listen(4)
        self.sock.settimeout(0.5)

    def run(self) -> None:
        while not self.agent._stop_event.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2)
                try:
                    command = conn.recv(64).decode(errors="ignore").strip()
                except OSError:
                    continue
                if command == "stop":
                    conn.sendall(b'{"stopping": true}\n')
                    self.agent.stop()
                elif command == "status":
                    conn.sendall((json.dumps({
                        "pid": os.getpid(),
                        "engine_url": self.agent.engine_url,
                        "paired": bool(self.agent.device_token),
                    }) + "\n").encode())
        self.sock.close()


def ask_running(command: str, port: int = CONTROL_PORT) -> Optional[dict]:
    """Send "status" or "stop" to the running agent. None if none is running."""
    try:
        with socket.create_connection((CONTROL_HOST, port), timeout=2) as conn:
            conn.sendall(command.encode() + b"\n")
            reply = conn.recv(4096).decode(errors="ignore").strip()
            return json.loads(reply) if reply else {}
    except (OSError, ValueError):
        return None


def stop_running(wait_s: float = 5.0) -> bool:
    """Stop the running agent, if any, and wait until it has let go of the port.
    True if one was running."""
    if ask_running("stop") is None:
        return False
    end = time.time() + wait_s
    while time.time() < end and ask_running("status") is not None:
        time.sleep(0.2)
    return True


# ---------------------------------------------------------------------------
# Start at login: --install / --uninstall
# ---------------------------------------------------------------------------

AGENT_FILE = "clr-desktop-agent.py"
LAUNCH_LABEL = "app.clr.desktop-agent"


def installed_script() -> Path:
    return config_dir() / AGENT_FILE


def background_python(python: str) -> str:
    """On Windows, pythonw.exe runs without a console window, if it's there."""
    if sys.platform == "win32" and python.lower().endswith("python.exe"):
        quiet = python[: -len("python.exe")] + "pythonw.exe"
        if Path(quiet).exists():
            return quiet
    return python


def autostart_entry(platform_name: str, python: str, script: Path, home: Path) -> Tuple[Path, str]:
    """Where the start-at-login entry goes on this kind of computer, and what's in it."""
    if platform_name == "darwin":
        log_path = home / "Library" / "Logs" / "clr-desktop-agent.log"
        path = home / "Library" / "LaunchAgents" / f"{LAUNCH_LABEL}.plist"
        content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{LAUNCH_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{_xml(python)}</string>
    <string>{_xml(str(script))}</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>StandardOutPath</key>
  <string>{_xml(str(log_path))}</string>
  <key>StandardErrorPath</key>
  <string>{_xml(str(log_path))}</string>
</dict>
</plist>
"""
        return path, content
    if platform_name == "win32":
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        startup = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        content = f'@echo off\r\nstart "" "{python}" "{script}"\r\n'
        return startup / "CLR desktop agent.cmd", content
    autostart = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "autostart"
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=CLR desktop agent\n"
        "Comment=Tells CLR which app is in front and when you're idle\n"
        f'Exec="{python}" "{script}"\n'
        "X-GNOME-Autostart-enabled=true\n"
        "NoDisplay=true\n"
    )
    return autostart / "clr-desktop-agent.desktop", content


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _run(cmd: list) -> None:
    try:
        subprocess.run(cmd, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def install(source: Optional[Path] = None, python: Optional[str] = None) -> Path:
    """Copy the agent to CLR's folder, add it to login, and start it now."""
    source = Path(source or __file__).resolve()
    script = installed_script()
    script.parent.mkdir(parents=True, exist_ok=True)
    if source != script.resolve():
        shutil.copyfile(source, script)
    python = background_python(python or sys.executable)
    path, content = autostart_entry(sys.platform, python, script, Path.home())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    stop_running()   # an older copy, so the installed one takes over
    if sys.platform == "darwin":
        _run(["launchctl", "unload", str(path)])
        _run(["launchctl", "load", "-w", str(path)])
    else:
        flags = {}
        if sys.platform == "win32":
            flags["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        else:
            flags["start_new_session"] = True
        try:
            subprocess.Popen([python, str(script)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
        except OSError:
            pass
    return path


def uninstall() -> list:
    """Take the agent out of login, stop it, and delete the installed copy. The
    pairing stays, so installing again needs no new code."""
    removed = []
    path, _ = autostart_entry(sys.platform, sys.executable, installed_script(), Path.home())
    if path.exists():
        if sys.platform == "darwin":
            _run(["launchctl", "unload", "-w", str(path)])
        path.unlink()
        removed.append(path)
    stop_running()
    if installed_script().exists():
        installed_script().unlink()
        removed.append(installed_script())
    return removed


# ---------------------------------------------------------------------------
# Standalone entry point
# ---------------------------------------------------------------------------

def main(argv: Optional[list] = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(
        prog="clr-desktop-agent",
        description="CLR desktop agent: which app is in front and when you're idle.",
    )
    parser.add_argument("--url", default=None, help="Engine address (remembered after --pair)")
    parser.add_argument("--pair", metavar="CODE", help="Pairing code from the CLR app")
    parser.add_argument("--install", action="store_true",
                        help="Start the agent now and at every login")
    parser.add_argument("--uninstall", action="store_true",
                        help="Stop it and stop starting it at login")
    parser.add_argument("--status", action="store_true", help="Say whether it's paired and running")
    parser.add_argument("--stop", action="store_true", help="Stop the running agent")
    parser.add_argument("--interval", type=float, default=1.0, help="Poll interval (seconds)")
    args = parser.parse_args(argv)

    if args.pair:
        url = args.url or load_saved_config().get("engine_url") or DEFAULT_ENGINE_URL
        try:
            data = pair(url, args.pair)
        except (RuntimeError, urllib.error.URLError, OSError) as e:
            raise SystemExit(f"Pairing failed: {e}")
        print(f"Paired as {data['user_email']}.")

    if args.uninstall:
        removed = uninstall()
        print("Stopped, and it won't start at login." if removed else "It wasn't installed.")
        return
    if args.install:
        if not load_saved_config().get("device_token"):
            raise SystemExit("Pair first: add --pair <code> from the CLR app.")
        path = install()
        print(f"Running, and it will start at every login ({path}).")
        return
    if args.status:
        saved = load_saved_config()
        running = ask_running("status")
        print(f"Paired: {'yes' if saved.get('device_token') else 'no'}")
        print(f"Engine: {saved.get('engine_url') or DEFAULT_ENGINE_URL}")
        print(f"Running: {'yes, process ' + str(running.get('pid')) if running else 'no'}")
        path, _ = autostart_entry(sys.platform, sys.executable, installed_script(), Path.home())
        print(f"Starts at login: {'yes' if path.exists() else 'no'}")
        return
    if args.stop:
        print("Stopped." if stop_running() else "It wasn't running.")
        return
    if args.pair and not args.install:
        print("Starting it here. To start it at every login, run this again with --install.")

    agent = DesktopAgent(engine_url=args.url, poll_interval_s=args.interval)
    try:
        control = Control(agent)
    except AlreadyRunning:
        # Exit cleanly: from login, an error would have macOS start it again and again.
        print("The desktop agent is already running on this computer.")
        return
    agent.start()
    control.start()
    log(f"Running, reporting to {agent.engine_url}")
    try:
        while agent.is_alive():
            agent.join(timeout=1)
    except KeyboardInterrupt:
        log("Stopping")
        agent.stop()
        agent.join(timeout=5)


if __name__ == "__main__":
    main()
