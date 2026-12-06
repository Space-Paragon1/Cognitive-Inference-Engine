"""
Desktop agent: which engine it reports to. Like the extensions, it uses the
hosted engine unless told otherwise; start.py keeps it on the engine it starts.
"""

from __future__ import annotations

import json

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
