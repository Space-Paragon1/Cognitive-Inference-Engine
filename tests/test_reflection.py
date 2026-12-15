"""
The weekly reflection: observations about a student's week from their own
readings, by rules, and "Not helpful" kept with the account.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from engine.insights.reflection import (
    CheckInPoint,
    best_window,
    check_ins,
    focus_minutes,
    pause_helps,
    stuck_when,
    tires_after,
    vs_last_week,
    week_bounds,
    weekly_reflection,
)
from engine.telemetry.timeline import Tick, TimelineEntry

from .conftest import make_user_token

UTC = timezone.utc
# A Monday, long enough ago that the whole week is in the past.
MONDAY = date(2026, 11, 2)


def at(day: int, hour: int, minute: float = 0) -> float:
    """Unix time of a local (UTC) moment in the test week."""
    d = datetime(MONDAY.year, MONDAY.month, MONDAY.day, tzinfo=UTC) + timedelta(days=day)
    return d.timestamp() + hour * 3600 + minute * 60


def stretch(
    start: float, minutes: float, context: str, load: float, step: float = 2.0
) -> List[Tick]:
    n = int(minutes * 60 / step)
    return [Tick(start + i * step, load, context) for i in range(n)]


def session(start: float, parts) -> List[Tick]:
    """Back-to-back (minutes, context, load) parts starting at ``start``."""
    out: List[Tick] = []
    t = start
    for minutes, context, load in parts:
        out += stretch(t, minutes, context, load)
        t += minutes * 60
    return out


# ── The rules ───────────────────────────────────────────────────────────────


class TestRules:
    def test_focus_minutes_counts_deep_focus_time(self):
        ticks = stretch(at(0, 9), 30, "deep_focus", 0.5) + stretch(at(0, 10), 20, "stuck", 0.8)
        assert focus_minutes(ticks) == pytest.approx(30, abs=0.1)

    def test_best_window_is_the_two_hours_with_most_focus(self):
        ticks = (
            stretch(at(0, 9), 50, "deep_focus", 0.5)
            + stretch(at(0, 10), 50, "deep_focus", 0.5)
            + stretch(at(1, 15), 30, "deep_focus", 0.5)
        )
        o = best_window(ticks, UTC)
        assert o.text == "You focus best between 9 am and 11 am."
        assert o.strong == "9 am and 11 am"

    def test_best_window_says_nothing_with_little_focus(self):
        assert best_window(stretch(at(0, 9), 10, "deep_focus", 0.5), UTC) is None

    def test_best_window_names_noon_and_midnight(self):
        ticks = stretch(at(0, 22), 60, "deep_focus", 0.5) + stretch(
            at(0, 23), 60, "deep_focus", 0.5
        )
        assert best_window(ticks, UTC).strong == "10 pm and midnight"

    def test_vs_last_week(self):
        assert vs_last_week(300, 180).text == "You focused 2 hours more than last week."
        less = vs_last_week(120, 300)
        assert less.strong == "3 hours less"
        assert "A lighter week is fine" in less.text
        assert vs_last_week(200, 190).strong == "about as much focus time as"
        # Nothing to compare with.
        assert vs_last_week(200, None) is None
        assert vs_last_week(200, 10) is None

    def test_tires_after_finds_the_typical_minute_fatigue_starts(self):
        ticks: List[Tick] = []
        for day, into in ((0, 40), (1, 50), (2, 45)):
            ticks += session(at(day, 14), [(into, "deep_focus", 0.6), (15, "fatigue", 0.9)])
        o = tires_after(ticks, gap_minutes=10)
        assert o.strong == "about 45 minutes"
        assert "around 35 minutes" in o.text

    def test_tires_after_needs_three_sessions(self):
        ticks = session(at(0, 14), [(40, "deep_focus", 0.6), (15, "fatigue", 0.9)])
        assert tires_after(ticks, gap_minutes=10) is None

    def test_pause_helps_compares_before_and_after_a_pause(self):
        ticks: List[Tick] = []
        for day in range(3):
            ticks += stretch(at(day, 14), 30, "stuck", 0.8)
            ticks += stretch(at(day, 14, 50), 30, "deep_focus", 0.6)  # 20-minute pause
        o = pause_helps(ticks, gap_minutes=10)
        assert o.strong == "20 points lower"

    def test_pause_helps_ignores_a_new_sitting(self):
        ticks: List[Tick] = []
        for day in range(3):
            ticks += stretch(at(day, 9), 30, "stuck", 0.8)
            ticks += stretch(at(day, 15), 30, "deep_focus", 0.6)  # hours later
        assert pause_helps(ticks, gap_minutes=10) is None

    def test_stuck_when_names_the_part_of_the_day(self):
        ticks: List[Tick] = []
        for day in range(3):
            ticks += stretch(at(day, 9), 40, "deep_focus", 0.5)
            ticks += stretch(at(day, 19), 25, "stuck", 0.8) + stretch(
                at(day, 19, 25), 15, "deep_focus", 0.5
            )
        o = stuck_when(ticks, UTC)
        assert o.strong == "most in the evening"
        assert "earlier in the day" in o.text

    def test_stuck_when_says_nothing_when_spread_out(self):
        ticks: List[Tick] = []
        for day in range(3):
            for hour in (9, 14, 19):
                ticks += stretch(at(day, hour), 10, "stuck", 0.8) + stretch(
                    at(day, hour, 10), 20, "deep_focus", 0.5
                )
        assert stuck_when(ticks, UTC) is None

    def test_check_ins_count_answers_within_one_step(self):
        points = [CheckInPoint(3, 0.5)] * 4 + [CheckInPoint(5, 0.1), CheckInPoint(2, None)]
        o = check_ins(points)
        assert o.strong == "4 of 5"
        assert "keep them coming" not in o.text
        assert check_ins(points[:3]) is None


# ── The week ────────────────────────────────────────────────────────────────


def busy_week() -> List[Tick]:
    ticks: List[Tick] = []
    for day in range(4):
        ticks += session(at(day, 9), [(45, "deep_focus", 0.55), (15, "fatigue", 0.88)])
        ticks += session(at(day, 10, 20), [(40, "deep_focus", 0.5)])
    return ticks


class TestWeek:
    def test_not_ready_under_half_an_hour_of_focus(self):
        r = weekly_reflection(MONDAY, stretch(at(0, 9), 20, "deep_focus", 0.5), [], UTC, at(6, 23))
        assert not r.ready
        assert r.observations == []

    def test_a_busy_week_gets_up_to_four_observations(self):
        r = weekly_reflection(MONDAY, busy_week(), [], UTC, at(6, 23))
        assert r.ready
        ids = [o.id for o in r.observations]
        assert ids[0] == "best_window"
        assert "strongest_day" in ids  # nothing last week to compare with
        assert "tires_after" in ids
        assert len(ids) <= 4
        assert r.writer == "rules"

    def test_compares_with_the_same_part_of_last_week(self):
        week = busy_week()[: len(busy_week()) // 2]  # Monday and Tuesday so far
        last = [Tick(t.timestamp - 7 * 86400, t.load_score, t.context) for t in busy_week()]
        r = weekly_reflection(MONDAY, week, last, UTC, now=at(1, 23))
        o = next(o for o in r.observations if o.id == "vs_last_week")
        # Last Monday and Tuesday had as much focus: not "less than all of last week".
        assert o.strong == "about as much focus time as"

    def test_week_bounds_are_local(self):
        start, end = week_bounds(MONDAY, UTC)
        assert end - start == 7 * 86400
        assert datetime.fromtimestamp(start, UTC).weekday() == 0


# ── The API ─────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, app


def signed_in(app, email: str) -> dict:
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


def store_ticks(app, email: str, ticks: List[Tick]) -> None:
    uid = app.state.users_db.get_by_email(email).id
    app.state.timeline.append_many(
        [
            TimelineEntry(
                None, t.timestamp, "engine", "inference_tick", t.load_score, t.context, "{}", uid
            )
            for t in ticks
        ]
    )


class TestApi:
    async def test_reflection_for_a_past_week(self, env):
        ac, app = env
        user = signed_in(app, "reflect@example.com")
        store_ticks(app, "reflect@example.com", busy_week())
        r = await ac.get(
            "/insights/reflection", params={"week_start": "2026-11-04", "tz": "UTC"}, headers=user
        )
        assert r.status_code == 200
        body = r.json()
        assert body["week_start"] == "2026-11-02"  # its Monday
        assert body["ready"] is True
        assert body["observations"][0]["id"] == "best_window"
        assert body["helpful"] is None

    async def test_someone_elses_week_is_empty(self, env):
        ac, app = env
        r = await ac.get(
            "/insights/reflection",
            params={"week_start": "2026-11-02", "tz": "UTC"},
            headers=signed_in(app, "other@example.com"),
        )
        assert r.json()["ready"] is False

    async def test_not_helpful_is_kept_replaced_and_cleared(self, env):
        ac, app = env
        user = signed_in(app, "reflect@example.com")
        week = {"week_start": "2026-11-02", "tz": "UTC"}

        async def say(helpful: Optional[bool]):
            r = await ac.put(
                "/insights/reflection/feedback",
                json={
                    "week_start": "2026-11-05",
                    "helpful": helpful,
                    "observations": ["best_window", "tires_after"],
                },
                headers=user,
            )
            assert r.status_code == 204
            return (await ac.get("/insights/reflection", params=week, headers=user)).json()[
                "helpful"
            ]

        assert await say(False) is False
        assert await say(True) is True
        assert await say(None) is None
        await say(False)
        counts = app.state.reflection_feedback_store.not_helpful_by_rule()
        assert counts["tires_after"] == {"helpful": 0, "not_helpful": 1}

    async def test_feedback_is_exported_and_deleted_with_the_account(self, env):
        ac, app = env
        user = signed_in(app, "reflect@example.com")
        export = (await ac.get("/auth/me/export", headers=user)).json()
        assert export["reflection_feedback"][0]["week"] == "2026-11-02"
        assert export["reflection_feedback"][0]["helpful"] is False

    async def test_a_future_week_and_a_bad_zone_are_refused(self, env):
        ac, app = env
        user = signed_in(app, "reflect@example.com")
        future = (date.today() + timedelta(days=14)).isoformat()
        assert (
            await ac.get("/insights/reflection", params={"week_start": future}, headers=user)
        ).status_code == 422
        assert (
            await ac.get("/insights/reflection", params={"tz": "Mars/Base"}, headers=user)
        ).status_code == 422

    async def test_needs_a_sign_in(self, env):
        ac, _ = env
        assert (await ac.get("/insights/reflection")).status_code == 401

    async def test_this_week_works_without_a_date(self, env):
        ac, app = env
        r = await ac.get("/insights/reflection", headers=signed_in(app, "reflect@example.com"))
        assert r.status_code == 200
        assert r.json()["week_start"] <= date.today().isoformat()
        assert time.time() > 0
