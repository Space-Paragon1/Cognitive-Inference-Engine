"""
Daily stats in the student's time zone, and analytics that read every tick
in the range (a busy week runs past the old 10,000 and 50,000 row limits).
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine

from engine.db.connection import metadata
from engine.telemetry.timeline import CognitiveTimeline, TimelineEntry

from .conftest import make_user_token

USER = 6
LA = ZoneInfo("America/Los_Angeles")
TOKYO = ZoneInfo("Asia/Tokyo")
LONDON = ZoneInfo("Europe/London")


@pytest.fixture
def tl():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return CognitiveTimeline(engine)


def at(text: str) -> float:
    """A UTC time, "2026-12-08 01:00"."""
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


def ticks(tl, start, minutes, step=2.0, context="deep_focus", user=USER):
    n = int(minutes * 60 / step)
    tl.append_many([
        TimelineEntry(None, start + i * step, "engine", "inference_tick", 0.5, context, "{}", user)
        for i in range(n)
    ])


def days(tl, tz=timezone.utc, since=0.0, until=4e9):
    return {d.date: d for d in tl.get_daily_stats(since, until, user_id=USER, tz=tz)}


class TestLocalDays:
    def test_utc_by_default(self, tl):
        ticks(tl, at("2026-12-08 01:00"), 10)
        assert list(days(tl)) == ["2026-12-08"]

    def test_an_evening_west_of_utc_stays_on_its_day(self, tl):
        ticks(tl, at("2026-12-08 01:00"), 10)              # 5 pm on the 7th in Los Angeles
        [(date, d)] = days(tl, LA).items()
        assert date == "2026-12-07" and d.session_count == 1

    def test_a_morning_east_of_utc_moves_to_the_next_day(self, tl):
        ticks(tl, at("2026-12-07 20:00"), 10)              # 5 am on the 8th in Tokyo
        assert list(days(tl, TOKYO)) == ["2026-12-08"]

    def test_summer_time_is_used(self, tl):
        ticks(tl, at("2026-03-29 23:30"), 10)              # 00:30 BST on the 30th
        assert list(days(tl, LONDON)) == ["2026-03-30"]
        assert list(days(tl)) == ["2026-03-29"]

    def test_a_session_past_midnight_counts_on_the_day_it_started(self, tl):
        ticks(tl, at("2026-12-08 07:50"), 30)              # 11:50 pm to 12:20 am in Los Angeles
        got = days(tl, LA)
        assert got["2026-12-07"].session_count == 1
        assert got["2026-12-07"].total_session_minutes == pytest.approx(30, abs=0.1)
        assert got["2026-12-08"].session_count == 0        # its ticks still count there
        assert got["2026-12-07"].tick_count + got["2026-12-08"].tick_count == 900


class TestEveryTick:
    def test_a_busy_week_keeps_its_first_sessions(self, tl):
        # Three 4-hour sessions of 2-second ticks: 21,600 ticks.
        for day in ("2026-12-07", "2026-12-08", "2026-12-09"):
            ticks(tl, at(f"{day} 09:00"), 240)
        sessions = tl.get_sessions(since=0, until=4e9, user_id=USER)
        assert len(sessions) == 3
        assert sessions[0].start_ts == at("2026-12-07 09:00")
        got = days(tl)
        assert [d.session_count for d in got.values()] == [1, 1, 1]
        assert got["2026-12-07"].tick_count == 7200

    def test_load_during_a_long_stretch(self, tl):
        ticks(tl, at("2026-12-07 09:00"), 400, context="deep_focus")   # 12,000 ticks
        avg, ctx = tl.load_during(at("2026-12-07 09:00"), at("2026-12-07 16:00"), USER)
        assert avg == 0.5 and ctx == "deep_focus"


class TestApi:
    async def test_days_in_the_students_time_zone(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'daily-tz@example.com')}"}
        uid = app.state.users_db.get_by_email("daily-tz@example.com").id
        ticks(app.state.timeline, at("2026-12-08 01:00"), 10, user=uid)
        window = {"since": at("2026-12-07 00:00"), "until": at("2026-12-09 00:00")}
        r = await client.get("/timeline/stats/daily", headers=me, params=window)
        assert [d["date"] for d in r.json()] == ["2026-12-08"]
        r = await client.get(
            "/timeline/stats/daily", headers=me, params={**window, "tz": "America/Los_Angeles"}
        )
        assert r.status_code == 200
        assert [(d["date"], d["session_count"]) for d in r.json()] == [("2026-12-07", 1)]

    async def test_an_unknown_time_zone_is_refused(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'daily-tz-bad@example.com')}"}
        r = await client.get("/timeline/stats/daily", headers=me, params={"tz": "Nowhere/Land"})
        assert r.status_code == 422
