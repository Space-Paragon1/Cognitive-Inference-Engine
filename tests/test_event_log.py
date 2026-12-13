"""
Source events in the timeline, for the event log: discrete events are kept
with their type and at most a site or app name; nothing else, and no typing or
scrolling.
"""

from __future__ import annotations

import json
import time

import pytest
from sqlalchemy import create_engine

from engine.api.app import apply_retention
from engine.config import config
from engine.db.connection import metadata
from engine.inference.load_estimator import LoadEstimate
from engine.inference.signal_processor import TelemetryEvent
from engine.telemetry.aggregator import TelemetryAggregator
from engine.telemetry.event_log import MAX_PER_MINUTE, log_metadata, site_of
from engine.telemetry.sources.browser import parse_browser_event
from engine.telemetry.sources.desktop import parse_desktop_event
from engine.telemetry.sources.ide import parse_ide_event
from engine.telemetry.sources.lms import parse_lms_event
from engine.telemetry.timeline import CognitiveTimeline, TimelineEntry

from .conftest import make_user_token

USER = 9


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(time, "time", c)
    return c


@pytest.fixture
def tl():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return CognitiveTimeline(engine)


def _kept(tl, user_id=USER):
    """Stored source events, oldest first: (source, type, metadata)."""
    rows = [e for e in tl.query(user_id=user_id, limit=1000) if e.source != "engine"]
    return [(e.source, e.event_type, json.loads(e.metadata_json)) for e in reversed(rows)]


def _evt(event_type, source="browser", ts=None, **meta):
    return TelemetryEvent(
        source=source, event_type=event_type, timestamp=ts or time.time(), metadata=meta
    )


# ── Sites ───────────────────────────────────────────────────────────────────

class TestSites:
    @pytest.mark.parametrize("url, site", [
        ("https://www.Reddit.com/r/all?sort=new", "reddit.com"),
        ("http://user:secret@docs.python.org:8080/3/library", "docs.python.org"),
        ("https://canvas.uni.edu/courses/12/quizzes/3", "canvas.uni.edu"),
    ])
    def test_only_the_host(self, url, site):
        assert site_of(url) == site

    @pytest.mark.parametrize("url", [
        "", "chrome://newtab", "file:///Users/me/notes.txt", "not a url", None, 42,
        "http://[::1",
    ])
    def test_no_site(self, url):
        assert site_of(url) is None


# ── What is kept ────────────────────────────────────────────────────────────

class TestWhatIsKept:
    def test_a_tab_switch_keeps_the_site(self):
        e = parse_browser_event({"type": "TAB_SWITCH", "data": {
            "fromUrl": "https://mail.google.com/mail/u/0", "toUrl": "https://www.youtube.com/watch?v=x",
        }})
        assert log_metadata(e) == {"site": "youtube.com"}

    def test_a_desktop_switch_keeps_the_app_not_the_window_title(self):
        e = parse_desktop_event({"type": "WINDOW_FOCUS", "data": {
            "app": "Slack", "title": "DM with Sam: exam answers",
        }})
        assert log_metadata(e) == {"app": "Slack"}

    def test_vs_code_keeps_no_file_or_command(self):
        for payload in (
            {"type": "COMPILE_ERROR", "data": {"file": "/Users/me/secret.py", "errorCount": 3}},
            {"type": "FILE_SWITCH", "data": {"file": "/Users/me/diary.md"}},
            {"type": "TERMINAL_CMD", "data": {"command": "export TOKEN=abc"}},
        ):
            assert log_metadata(parse_ide_event(payload)) == {}

    def test_an_lms_page_keeps_the_platform_not_the_course_or_title(self):
        e = parse_lms_event({"type": "QUIZ_FAIL", "data": {
            "lms": "canvas", "course": "PSY 101", "title": "Midterm",
        }})
        assert log_metadata(e) == {"app": "canvas"}
        e = parse_lms_event({"type": "COURSE_NAVIGATE", "data": {
            "lms": "canvas", "course": "PSY 101", "url": "https://canvas.uni.edu/courses/12",
        }})
        assert log_metadata(e) == {"site": "canvas.uni.edu"}

    def test_long_names_are_cut(self):
        e = _evt("window_change", source="desktop", app="A" * 300)
        assert log_metadata(e) == {"app": "A" * 64}

    def test_unknown_apps_are_left_out(self):
        assert log_metadata(_evt("window_change", source="desktop", app="unknown")) == {}


class TestStoring:
    def test_discrete_events_are_kept_with_the_load_at_the_time(self, tl, clock):
        agg = TelemetryAggregator(tl, user_id=USER)
        agg._latest_estimate = LoadEstimate(0.7, 0.4, 0.2, 0.1, 0.8)
        agg._active = True
        agg.push_events([
            parse_browser_event({"type": "TAB_SWITCH", "data": {"toUrl": "https://arxiv.org/abs/1"}}),
            parse_ide_event({"type": "FILE_SAVE", "data": {"file": "a.py"}}),
            parse_desktop_event({"type": "MOUSE_IDLE", "data": {}}),
        ])
        assert _kept(tl) == [
            ("browser", "tab_switch", {"site": "arxiv.org"}),
            ("ide", "file_save", {}),
            ("desktop", "idle_start", {}),
        ]
        assert {e.load_score for e in tl.query(user_id=USER)} == {0.7}

    def test_typing_and_scrolling_are_not_kept(self, tl, clock):
        agg = TelemetryAggregator(tl, user_id=USER)
        agg.push_events([
            parse_ide_event({"type": "KEYSTROKE", "data": {"intervalMs": 120}}),
            parse_browser_event({"type": "PAGE_SCROLL", "data": {"deltaY": 900, "url": "https://x.com/a"}}),
        ])
        assert _kept(tl) == []
        assert len(agg._processor._events) == 2          # still used for the load

    def test_nothing_sensitive_reaches_the_database(self, tl, clock):
        agg = TelemetryAggregator(tl, user_id=USER)
        nav = {"url": "https://bank.com/acct?id=SECRET1"}
        window = {"app": "Notes", "title": "SECRET2"}
        page = {"course": "SECRET4", "title": "S5"}
        agg.push_events([
            parse_browser_event({"type": "NAVIGATION", "data": nav}),
            parse_desktop_event({"type": "WINDOW_FOCUS", "data": window}),
            parse_ide_event({"type": "COMPILE_ERROR", "data": {"file": "SECRET3.py"}}),
            parse_lms_event({"type": "ASSIGNMENT_VIEW", "data": page}),
        ])
        stored = " ".join(e.metadata_json for e in tl.query(user_id=USER, limit=1000))
        assert "SECRET" not in stored and "S5" not in stored and "acct" not in stored

    def test_the_plugin_timestamp_is_kept_unless_it_is_far_off(self, tl, clock):
        agg = TelemetryAggregator(tl, user_id=USER)
        agg.push_events([
            _evt("file_save", source="ide", ts=clock.now - 30),
            _evt("file_save", source="ide", ts=clock.now - 3 * 86400),
            _evt("file_save", source="ide", ts=clock.now + 3600),
        ])
        stamps = sorted(e.timestamp for e in tl.query(user_id=USER))
        assert stamps == [clock.now - 30, clock.now, clock.now]

    def test_at_most_so_many_a_minute(self, tl, clock):
        agg = TelemetryAggregator(tl, user_id=USER)
        agg.push_events([_evt("tab_switch") for _ in range(MAX_PER_MINUTE + 30)])
        assert len(_kept(tl)) == MAX_PER_MINUTE
        clock.advance(60)
        agg.push_events([_evt("tab_switch")])
        assert len(_kept(tl)) == MAX_PER_MINUTE + 1

    def test_students_have_their_own(self, tl, clock):
        TelemetryAggregator(tl, user_id=USER).push_event(_evt("idle_start"))
        assert _kept(tl, USER + 1) == []

    def test_a_storage_failure_does_not_stop_inference(self, tl, clock):
        agg = TelemetryAggregator(tl, user_id=USER)

        def broken(entries):
            raise RuntimeError("database down")

        tl.append_many = broken
        agg.push_event(_evt("tab_switch"))
        assert len(agg._processor._events) == 1


class TestRetention:
    def test_old_source_events_are_deleted(self, tl, monkeypatch):
        now = 1_800_000_000.0
        old, recent = now - 31 * 86400, now - 86400
        for ts in (old, recent):
            tl.append(TimelineEntry(None, ts, "browser", "tab_switch", 0.5, "x", "{}", USER))
            tl.append(TimelineEntry(None, ts, "engine", "inference_tick", 0.5, "x", "{}", USER))
        monkeypatch.setattr(config, "source_events_keep_days", 30)
        monkeypatch.setattr(config, "timeline_downsample_after_days", 0)
        apply_retention(tl, now)
        left = {(e.source, e.timestamp) for e in tl.query(limit=100)}
        assert left == {("browser", recent), ("engine", old), ("engine", recent)}

    def test_load_history_past_a_year_is_deleted(self, tl, monkeypatch):
        now = 1_800_000_000.0
        old, kept = now - 366 * 86400, now - 364 * 86400
        for ts in (old, kept):
            tl.append(TimelineEntry(None, ts, "engine", "inference_tick", 0.5, "x", "{}", USER))
        tl.append(TimelineEntry(None, old, "engine", "directive", 0.5, "x", "{}", USER))
        monkeypatch.setattr(config, "load_history_keep_days", 365)
        monkeypatch.setattr(config, "source_events_keep_days", 0)
        monkeypatch.setattr(config, "timeline_downsample_after_days", 0)
        apply_retention(tl, now)
        left = {(e.event_type, e.timestamp) for e in tl.query(limit=100)}
        assert left == {("inference_tick", kept), ("directive", old)}

    def test_zero_keeps_them(self, tl, monkeypatch):
        tl.append(TimelineEntry(None, 1.0, "browser", "tab_switch", 0.5, "x", "{}", USER))
        tl.append(TimelineEntry(None, 1.0, "engine", "inference_tick", 0.5, "x", "{}", USER))
        monkeypatch.setattr(config, "source_events_keep_days", 0)
        monkeypatch.setattr(config, "load_history_keep_days", 0)
        apply_retention(tl, 1_800_000_000.0)
        assert len(tl.query()) == 2


# ── API ─────────────────────────────────────────────────────────────────────

class TestApi:
    async def test_a_paired_device_fills_the_event_log(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'eventlog@example.com')}"}
        code = (await client.post("/devices/pairing-code", headers=me)).json()["code"]
        claim = {"code": code, "name": "Mac", "kind": "desktop"}
        r = await client.post("/devices/claim", json=claim)
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        before = time.time() - 1

        r = await client.post("/telemetry/batch", headers=device, json=[
            {"source": "browser", "type": "TAB_SWITCH",
             "data": {"toUrl": "https://www.youtube.com/watch?v=abc"}},
            {"source": "desktop", "type": "WINDOW_FOCUS", "data": {"app": "Slack", "title": "DM"}},
            {"source": "ide", "type": "KEYSTROKE", "data": {"intervalMs": 90}},
            {"source": "ide", "type": "COMPILE_ERROR", "data": {"file": "secret.py"}},
        ])
        assert r.json() == {"accepted": 4, "total": 4}

        r = await client.get("/timeline", params={"since": before}, headers=me)
        rows = [(e["source"], e["event_type"], json.loads(e["metadata_json"]))
                for e in reversed(r.json()) if e["source"] != "engine"]
        assert rows == [
            ("browser", "tab_switch", {"site": "youtube.com"}),
            ("desktop", "window_change", {"app": "Slack"}),
            ("ide", "compile_error", {}),
        ]

        other = {"Authorization": f"Bearer {make_user_token(app, 'eventlog-b@example.com')}"}
        r = await client.get("/timeline", params={"since": before}, headers=other)
        assert [e for e in r.json() if e["source"] != "engine"] == []

    async def test_one_event_at_a_time_too(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'eventlog-one@example.com')}"}
        before = time.time() - 1
        await client.post("/telemetry/event", headers=me, json={
            "source": "browser", "type": "NAVIGATION", "data": {"url": "https://arxiv.org/abs/1"},
        })
        r = await client.get("/timeline", params={"since": before, "source": "browser"}, headers=me)
        assert [json.loads(e["metadata_json"]) for e in r.json()] == [{"site": "arxiv.org"}]
