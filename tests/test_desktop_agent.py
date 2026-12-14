"""
Desktop agent: which engine it reports to. Like the extensions, it uses the
hosted engine unless told otherwise; start.py keeps it on the engine it starts.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import start
from engine.telemetry import desktop_agent
from engine.telemetry.desktop_agent import DEFAULT_ENGINE_URL, DesktopAgent, config_path

HOSTED = "https://cognitive-inference-engine-production.up.railway.app"


@pytest.fixture(autouse=True)
def _clean_env(tmp_path, monkeypatch):
    """No saved pairing and no CLR_* variables from the machine running the tests."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("CLR_ENGINE_URL", raising=False)
    monkeypatch.delenv("CLR_DEVICE_TOKEN", raising=False)


def save(url: str) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"engine_url": url, "device_token": "t"}))


def test_the_hosted_engine_by_default():
    assert DEFAULT_ENGINE_URL == HOSTED
    assert DesktopAgent().engine_url == HOSTED


def test_a_saved_pairing_keeps_its_engine():
    save("http://127.0.0.1:8765")
    assert DesktopAgent().engine_url == "http://127.0.0.1:8765"


def test_the_environment_and_url_option_come_first(monkeypatch):
    save("http://127.0.0.1:8765")
    monkeypatch.setenv("CLR_ENGINE_URL", "https://other.example/")
    assert DesktopAgent().engine_url == "https://other.example"
    assert DesktopAgent(engine_url="https://third.example").engine_url == "https://third.example"


class TestStartPy:
    """python start.py --agent runs an engine here, so the agent reports to it."""

    @pytest.fixture(autouse=True)
    def _no_thread(self, monkeypatch):
        monkeypatch.setattr(desktop_agent.DesktopAgent, "start", lambda self: None)

    def test_uses_the_engine_it_starts(self):
        assert start.start_desktop_agent().engine_url == start.LOCAL_ENGINE_URL

    def test_unless_paired_elsewhere(self):
        save(HOSTED)
        assert start.start_desktop_agent().engine_url == HOSTED


# ── The download ────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]
DOWNLOAD = ROOT / "frontend" / "public" / "downloads" / "clr-desktop-agent.py"


def test_the_web_app_serves_this_same_file():
    source = ROOT / "engine" / "telemetry" / "desktop_agent.py"
    assert DOWNLOAD.read_bytes() == source.read_bytes(), (
        "Copy it again: cp engine/telemetry/desktop_agent.py "
        "frontend/public/downloads/clr-desktop-agent.py"
    )


def test_it_runs_on_its_own(tmp_path):
    """Only the standard library: it works as a downloaded file outside the repo."""
    script = tmp_path / "clr-desktop-agent.py"
    script.write_bytes(DOWNLOAD.read_bytes())
    out = subprocess.run([sys.executable, "-I", str(script), "--help"],
                         capture_output=True, text=True, cwd=tmp_path, timeout=30)
    assert out.returncode == 0, out.stderr
    assert "--install" in out.stdout and "--pair" in out.stdout


# ── Start at login ──────────────────────────────────────────────────────────

class TestAutostart:
    def test_macos_launch_agent(self, tmp_path):
        path, content = desktop_agent.autostart_entry(
            "darwin", "/usr/bin/python3", tmp_path / "a&b" / "agent.py", tmp_path)
        assert path == tmp_path / "Library" / "LaunchAgents" / "app.clr.desktop-agent.plist"
        assert "<string>/usr/bin/python3</string>" in content
        assert f"<string>{tmp_path}/a&amp;b/agent.py</string>" in content
        assert "<key>RunAtLoad</key>\n  <true/>" in content

    def test_windows_startup_folder(self, tmp_path, monkeypatch):
        monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
        path, content = desktop_agent.autostart_entry(
            "win32", r"C:\Python\pythonw.exe", Path(r"C:\Users\s\clr\agent.py"), tmp_path)
        startup = tmp_path / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        assert path.parent == startup / "Startup"
        assert path.name == "CLR desktop agent.cmd"
        assert r'start "" "C:\Python\pythonw.exe" "C:\Users\s\clr\agent.py"' in content

    def test_linux_autostart(self, tmp_path):
        path, content = desktop_agent.autostart_entry(
            "linux", "/usr/bin/python3", tmp_path / "agent.py", tmp_path)
        assert path == tmp_path / "autostart" / "clr-desktop-agent.desktop"  # XDG_CONFIG_HOME
        assert f'Exec="/usr/bin/python3" "{tmp_path}/agent.py"' in content

    def test_install_and_uninstall(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("HOME", str(tmp_path))
        started = []
        monkeypatch.setattr(desktop_agent.subprocess, "Popen",
                            lambda cmd, **kw: started.append(cmd))
        monkeypatch.setattr(desktop_agent, "ask_running", lambda command, port=0: None)
        source = tmp_path / "Downloads" / "clr-desktop-agent.py"
        source.parent.mkdir()
        source.write_text("# agent")

        entry = desktop_agent.install(source=source, python="/usr/bin/python3")
        installed = tmp_path / "clr" / "clr-desktop-agent.py"
        assert installed.read_text() == "# agent"
        assert entry.exists() and str(installed) in entry.read_text()
        assert started == [["/usr/bin/python3", str(installed)]]

        removed = desktop_agent.uninstall()
        assert set(removed) == {entry, installed}
        assert not entry.exists() and not installed.exists()
        assert desktop_agent.uninstall() == []

    def test_install_needs_a_pairing(self, capsys):
        with pytest.raises(SystemExit, match="Pair first"):
            desktop_agent.main(["--install"])


# ── One at a time ───────────────────────────────────────────────────────────

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_one_agent_at_a_time_and_it_answers_status_and_stop():
    port = free_port()
    agent = DesktopAgent(device_token="t", engine_url="https://engine.example")
    control = desktop_agent.Control(agent, port=port)
    control.start()
    try:
        with pytest.raises(desktop_agent.AlreadyRunning):
            desktop_agent.Control(DesktopAgent(), port=port)
        status = desktop_agent.ask_running("status", port=port)
        assert status["paired"] is True and status["engine_url"] == "https://engine.example"
        assert desktop_agent.ask_running("stop", port=port) == {"stopping": True}
        assert agent._stop_event.is_set()
        control.join(timeout=3)
        assert desktop_agent.ask_running("status", port=port) is None
    finally:
        agent.stop()


# ── Linux ───────────────────────────────────────────────────────────────────

def test_linux_reads_the_app_in_front_through_xdotool(monkeypatch, tmp_path):
    answers = {"getwindowpid": "4242\n", "getwindowname": "Lecture 7.pdf - Okular\n"}

    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=answers[cmd[-1]], stderr="")

    comm = tmp_path / "comm"
    comm.write_text("okular\n")
    real_path = desktop_agent.Path
    monkeypatch.setattr(desktop_agent.subprocess, "run", run)
    monkeypatch.setattr(desktop_agent, "Path",
                        lambda p: comm if p == "/proc/4242/comm" else real_path(p))
    win = desktop_agent._get_active_window_linux()
    assert (win.app, win.title) == ("okular", "Lecture 7.pdf - Okular")

    answers["getwindowpid"] = ""   # Wayland, or xdotool missing
    assert desktop_agent._get_active_window_linux() is None
