"""
Hourly focus data for "Your best hours": minutes observed and in deep focus
for each local hour, from the engine's ticks.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine

from engine.db.connection import metadata
from engine.telemetry.timeline import CognitiveTimeline, TimelineEntry

from .conftest import make_user_token

USER = 4


@pytest.fixture
def tl():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return CognitiveTimeline(engine)


def at(text: str) -> float:
    """A UTC time, "2026-12-07 09:00"."""
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


def ticks(tl, start, minutes, step=2.0, context="deep_focus", load=0.5, user=USER):
    n = int(minutes * 60 / step)
    tl.append_many([
        TimelineEntry(None, start + i * step, "engine", "inference_tick", load, context, "{}", user)
        for i in range(n)
    ])


def hourly(tl, tz="UTC", since=0.0, until=4e9, user=USER):
    rows = tl.get_hourly_stats(since, until, ZoneInfo(tz), user_id=user)
    return {(h.date, h.hour): h for h in rows}


class TestBuckets:
    def test_minutes_in_the_hour(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 10)
        [(key, h)] = hourly(tl).items()
        assert key == ("2026-12-07", 9)
        assert h.minutes == 10 and h.focus_minutes == 10 and h.avg_load_score == 0.5

    def test_only_deep_focus_counts_as_focus(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 5, context="deep_focus")
        ticks(tl, at("2026-12-07 09:05"), 5, context="shallow_work")
        h = hourly(tl)[("2026-12-07", 9)]
        assert h.minutes == 10 and h.focus_minutes == 5

    def test_split_across_an_hour(self, tl):
        ticks(tl, at("2026-12-07 09:55"), 10)
        got = hourly(tl)
        assert got[("2026-12-07", 9)].minutes == 5 and got[("2026-12-07", 10)].minutes == 5

    def test_the_load_is_weighted_by_time(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 5, load=0.2)
        ticks(tl, at("2026-12-07 09:05"), 5, load=0.8)
        assert hourly(tl)[("2026-12-07", 9)].avg_load_score == pytest.approx(0.5)


class TestTime:
    def test_a_gap_is_not_observed_time(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 5)
        ticks(tl, at("2026-12-07 09:30"), 5)
        assert hourly(tl)[("2026-12-07", 9)].minutes == 10

    def test_ticks_thinned_to_one_a_minute_still_add_up(self, tl):
        ticks(tl, at("2026-11-20 14:00"), 60, step=60)
        assert hourly(tl)[("2026-11-20", 14)].minutes == 60


class TestTimeZones:
    def test_hours_are_local(self, tl):
        ticks(tl, at("2026-12-07 14:30"), 10)                # 9:30 am in New York (EST)
        assert list(hourly(tl, "America/New_York")) == [("2026-12-07", 9)]

    def test_dates_are_local(self, tl):
        ticks(tl, at("2026-12-07 20:00"), 10)                # 5 am the next day in Tokyo
        assert list(hourly(tl, "Asia/Tokyo")) == [("2026-12-08", 5)]

    def test_the_clocks_going_forward(self, tl):
        # London skips 1:00-2:00 on 29 March 2026: 00:30-01:30 UTC is 00:30-01:00
        # GMT, then 02:00-02:30 BST.
        ticks(tl, at("2026-03-29 00:30"), 60)
        got = hourly(tl, "Europe/London")
        assert {k: h.minutes for k, h in got.items()} == {
            ("2026-03-29", 0): 30, ("2026-03-29", 2): 30,
        }


class TestScope:
    def test_only_this_students_ticks(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 10, user=USER + 1)
        assert hourly(tl) == {}

    def test_source_events_are_not_ticks(self, tl):
        start = at("2026-12-07 09:00")
        tl.append(TimelineEntry(None, start, "browser", "tab_switch", 0.5, "deep_focus", "{}", 4))
        assert hourly(tl) == {}

    def test_only_inside_the_range(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 10)
        ticks(tl, at("2026-12-08 09:00"), 10)
        got = hourly(tl, since=at("2026-12-08 00:00"), until=at("2026-12-09 00:00"))
        assert list(got) == [("2026-12-08", 9)]


class TestApi:
    async def test_hourly_focus_in_the_students_time_zone(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'hourly@example.com')}"}
        uid = app.state.users_db.get_by_email("hourly@example.com").id
        ticks(app.state.timeline, at("2026-12-07 14:30"), 10, user=uid)
        r = await client.get("/timeline/stats/hourly", headers=me, params={
            "since": at("2026-12-07 00:00"), "until": at("2026-12-08 00:00"),
            "tz": "America/New_York",
        })
        assert r.status_code == 200
        assert r.json() == [{
            "date": "2026-12-07", "hour": 9, "minutes": 10.0, "focus_minutes": 10.0,
            "avg_load_score": 0.5,
        }]

    async def test_the_last_week_by_default(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'hourly-default@example.com')}"}
        uid = app.state.users_db.get_by_email("hourly-default@example.com").id
        ticks(app.state.timeline, at("2020-01-01 09:00"), 10, user=uid)
        r = await client.get("/timeline/stats/hourly", headers=me)
        assert r.status_code == 200 and r.json() == []

    @pytest.mark.parametrize("tz", ["Mars/Olympus", "../etc/passwd", ""])
    async def test_an_unknown_time_zone_is_refused(self, app, client, tz):
        me = {"Authorization": f"Bearer {make_user_token(app, 'hourly-tz@example.com')}"}
        r = await client.get("/timeline/stats/hourly", headers=me, params={"tz": tz})
        assert r.status_code == 422

    async def test_needs_a_signed_in_student(self, client):
        r = await client.get("/timeline/stats/hourly", headers={"Authorization": ""})
        assert r.status_code == 401
