"""
A personal baseline: the load that's usual for a student, from their own last
two weeks, counted per minute, and thresholds suggested from it.
"""

from __future__ import annotations

import time

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine

from engine.db.connection import metadata
from engine.telemetry.baseline import (
    NEEDED_DAYS,
    NEEDED_MINUTES,
    compute_baseline,
    percentile,
    suggest_thresholds,
)
from engine.telemetry.timeline import CognitiveTimeline, TimelineEntry

from .conftest import make_user_token

DAY = 86400
NOW = 1_800_000_000.0  # a whole minute


def tick(ts: float, load: float, user_id: int = 1, **kw) -> TimelineEntry:
    return TimelineEntry(id=None, timestamp=ts, source=kw.get("source", "engine"),
                         event_type=kw.get("event_type", "inference_tick"), load_score=load,
                         context="deep_focus", user_id=user_id)


def minutes_over_days(loads_per_day: list[list[float]], now: float = NOW):
    """(minute, load) pairs: day 0 is the last 24 hours, day 1 the 24 before."""
    out = []
    for day, loads in enumerate(loads_per_day):
        start = int((now - day * DAY) // 60) - 60 * 2  # two hours back, so inside the day
        out += [(start - i, load) for i, load in enumerate(loads)]
    return sorted(out)


# ── The figures ─────────────────────────────────────────────────────────────

class TestPercentile:
    def test_interpolates_like_numpy(self):
        values = [0.1, 0.2, 0.3, 0.4, 0.5]
        assert percentile(values, 0.5) == 0.3
        assert percentile(values, 0.25) == 0.2
        assert percentile(values, 0.9) == pytest.approx(0.46)
        assert percentile([0.7], 0.9) == 0.7

    def test_needs_values(self):
        with pytest.raises(ValueError):
            percentile([], 0.5)


class TestBaseline:
    def test_not_ready_with_too_few_minutes(self):
        b = compute_baseline(minutes_over_days([[0.5] * 30] * 3), NOW)
        assert (b.ready, b.minutes, b.days) == (False, 90, 3)
        assert b.usual is None and b.suggested_high is None

    def test_not_ready_from_one_long_day(self):
        b = compute_baseline(minutes_over_days([[0.5] * 300]), NOW)
        assert (b.ready, b.minutes, b.days) == (False, 300, 1)

    def test_ready_after_two_hours_over_three_days(self):
        loads = [i / 100 for i in range(20, 80)]  # 60 minutes, 0.20 to 0.79, each day
        b = compute_baseline(minutes_over_days([loads] * 3), NOW)
        assert b.ready and b.minutes == 180 and b.days == 3
        assert b.minutes >= NEEDED_MINUTES and b.days >= NEEDED_DAYS
        assert b.low == pytest.approx(0.3475, abs=1e-3)
        assert b.usual == pytest.approx(0.495, abs=1e-3)
        assert b.high == pytest.approx(0.6425, abs=1e-3)
        assert b.p90 == pytest.approx(0.73, abs=1e-2)
        assert (b.suggested_high, b.suggested_fatigue) == (0.75, 0.85)

    def test_only_the_window_counts(self):
        old = minutes_over_days([[0.9] * 60] * 3, now=NOW - 20 * DAY)
        recent = minutes_over_days([[0.3] * 60] * 3)
        b = compute_baseline(old + recent, NOW)
        assert b.minutes == 180 and b.usual == 0.3

    def test_loads_out_of_range_are_clamped(self):
        b = compute_baseline(minutes_over_days([[1.4] * 60, [-0.2] * 60, [0.5] * 60]), NOW)
        assert b.ready and b.p90 == 1.0 and b.low == 0.0


class TestSuggestedThresholds:
    @pytest.mark.parametrize("p90, expected", [
        (0.62, (0.6, 0.7)),
        (0.73, (0.75, 0.85)),
        (0.2, (0.5, 0.6)),
        (0.97, (0.9, 0.99)),
    ])
    def test_high_load_where_one_minute_in_ten_goes(self, p90, expected):
        assert suggest_thresholds(p90) == expected

    def test_always_a_valid_setting(self):
        for i in range(101):
            high, fatigue = suggest_thresholds(i / 100)
            assert 0.4 <= high <= 0.95 and 0.5 <= fatigue <= 0.99 and fatigue > high


# ── Minutes from the timeline ───────────────────────────────────────────────

class TestMinuteLoads:
    @pytest.fixture
    def tl(self):
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        metadata.create_all(engine)
        return CognitiveTimeline(engine)

    def test_each_minute_once_whatever_the_tick_rate(self, tl):
        busy = [tick(NOW + s, 0.2 if s < 30 else 0.6) for s in range(0, 60, 2)]  # 30 ticks
        thinned = [tick(NOW - 600, 0.9)]  # one old tick for its minute
        tl.append_many(busy + thinned)
        assert tl.minute_loads(NOW - DAY, NOW + 60, user_id=1) == [
            (int((NOW - 600) // 60), 0.9),
            (int(NOW // 60), pytest.approx(0.4)),
        ]

    def test_only_this_students_inference_ticks(self, tl):
        tl.append_many([
            tick(NOW, 0.5),
            tick(NOW, 0.9, user_id=2),
            tick(NOW, 0.1, source="browser", event_type="TAB_SWITCH"),
        ])
        assert tl.minute_loads(NOW - 60, NOW + 60, user_id=1) == [(int(NOW // 60), 0.5)]


# ── The API ─────────────────────────────────────────────────────────────────

@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, app


def signed_in(app, email):
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


class TestApi:
    async def test_a_new_student_has_no_baseline_yet(self, env):
        ac, app = env
        r = await ac.get("/timeline/baseline", headers=signed_in(app, "new-baseline@example.com"))
        assert r.status_code == 200
        assert r.json() == {
            "ready": False, "window_days": 14, "minutes": 0, "days": 0,
            "needed_minutes": 120, "needed_days": 3, "low": None, "usual": None,
            "high": None, "p90": None, "suggested_thresholds": None,
        }

    async def test_two_weeks_of_readings_give_a_baseline(self, env):
        ac, app = env
        email = "baseline@example.com"
        user = signed_in(app, email)
        uid = app.state.users_db.get_by_email(email).id
        now = time.time()
        entries = []
        for day in range(4):
            start = now - day * DAY - 3 * 3600
            entries += [tick(start + m * 60, 0.3 + (m % 10) / 50, user_id=uid) for m in range(40)]
        app.state.timeline.append_many(entries)

        body = (await ac.get("/timeline/baseline", headers=user)).json()
        assert body["ready"] is True and body["minutes"] == 160 and body["days"] == 4
        assert body["low"] <= body["usual"] <= body["high"] <= body["p90"]
        assert 0.3 <= body["low"] and body["p90"] <= 0.48
        suggested = body["suggested_thresholds"]
        assert suggested == {"high_load_threshold": 0.5, "fatigue_threshold": 0.6}

        r = await ac.put("/settings", json=suggested, headers=user)
        assert r.status_code == 200

        # Another student sees none of it.
        other = await ac.get("/timeline/baseline", headers=signed_in(app, "other-b@example.com"))
        assert other.json()["minutes"] == 0

    @pytest.mark.parametrize("days", [6, 31])
    async def test_window_between_a_week_and_a_month(self, env, days):
        ac, app = env
        r = await ac.get("/timeline/baseline", params={"days": days},
                         headers=signed_in(app, "window@example.com"))
        assert r.status_code == 422

    async def test_paired_devices_cannot_read_it(self, env):
        ac, app = env
        user = signed_in(app, "device-b@example.com")
        code = (await ac.post("/devices/pairing-code", headers=user)).json()["code"]
        claim = {"code": code, "name": "Browser", "kind": "browser"}
        token = (await ac.post("/devices/claim", json=claim)).json()["device_token"]
        r = await ac.get("/timeline/baseline", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code in (401, 403)
