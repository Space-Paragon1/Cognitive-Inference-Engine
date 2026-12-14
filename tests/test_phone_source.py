"""The phone as a source: what the Android app sends, and what CLR keeps of it."""

from __future__ import annotations

import json
import time

from engine.telemetry.sources.phone import parse_phone_event

from .conftest import make_user_token


class TestParser:
    def test_an_app_coming_to_the_front_is_a_window_change(self):
        e = parse_phone_event({"type": "APP_FOREGROUND", "timestamp": 1_700_000_000.5,
                               "data": {"app": "Instagram"}})
        assert (e.source, e.event_type, e.timestamp, e.metadata) == (
            "phone", "window_change", 1_700_000_000.5, {"app": "Instagram"})

    def test_the_screen_turning_off_and_on_is_idle(self):
        assert parse_phone_event({"type": "SCREEN_OFF"}).event_type == "idle_start"
        assert parse_phone_event({"type": "SCREEN_ON"}).event_type == "idle_end"
        assert parse_phone_event({"type": "SCREEN_ON"}).metadata == {}

    def test_long_or_missing_names(self):
        long = parse_phone_event({"type": "APP_FOREGROUND", "data": {"app": "x" * 500}})
        assert long.metadata["app"] == "x" * 100
        assert parse_phone_event({"type": "APP_FOREGROUND"}).metadata == {"app": "unknown"}

    def test_anything_else_is_ignored(self):
        assert parse_phone_event({"type": "NOTIFICATION", "data": {"text": "hi"}}) is None


class TestApi:
    async def test_the_signed_in_app_sends_its_phone_events(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'phone@example.com')}"}
        now = time.time()
        def ev(kind, ago, app=None):
            e = {"source": "phone", "type": kind, "timestamp": now - ago}
            return {**e, "data": {"app": app}} if app else e

        r = await client.post("/telemetry/batch", headers=me, json=[
            ev("SCREEN_ON", 300),
            ev("APP_FOREGROUND", 299, "Instagram"),
            ev("APP_FOREGROUND", 200, "Messages"),
            ev("SCREEN_OFF", 100),
        ])
        assert r.json() == {"accepted": 4, "total": 4}

        r = await client.get("/timeline", headers=me,
                             params={"since": now - 400, "source": "phone"})
        rows = [(round(now - e["timestamp"]), e["event_type"], json.loads(e["metadata_json"]))
                for e in reversed(r.json())]
        # Kept at the time they happened, with the app's name only.
        assert rows == [
            (300, "idle_end", {}),
            (299, "window_change", {"app": "Instagram"}),
            (200, "window_change", {"app": "Messages"}),
            (100, "idle_start", {}),
        ]

    async def test_a_single_event_too(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'phone-one@example.com')}"}
        event = {"source": "phone", "type": "APP_FOREGROUND", "data": {"app": "Maps"}}
        r = await client.post("/telemetry/event", headers=me, json=event)
        assert r.status_code == 202
