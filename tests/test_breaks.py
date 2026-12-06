"""
Breaks on demand, with a chosen length: standalone breaks with the timer idle,
a break in place of the current focus phase, and changing a break's length.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine

from engine.actions.pomodoro import AdaptivePomodoro, PomodoroPhase
from engine.db.connection import init_db
from engine.db.sessions import POMODORO, TimerSessionStore

from .conftest import make_user_token

USER = 3
SHORT, LONG = 300, 1200          # the default break lengths (s)


class FakeClock:
    def __init__(self, start: float = 1_000_000.0):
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
def store(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'breaks.db'}")
    init_db(engine)
    return TimerSessionStore(engine)


@pytest.fixture
def timer(store):
    return AdaptivePomodoro(store=store, user_id=USER)


class TestStandaloneBreak:
    def test_a_break_with_the_timer_idle(self, timer, store, clock):
        state = timer.take_break()
        assert state.phase == PomodoroPhase.SHORT_BREAK
        assert state.duration_seconds == SHORT and state.standalone
        assert timer.run is None and store.list(USER) == []   # not a Pomodoro run

    def test_the_timer_goes_idle_when_it_ends(self, timer, clock):
        timer.take_break(minutes=5)
        clock.advance(5 * 60)
        state = timer.tick(0.5)
        assert state.phase == PomodoroPhase.IDLE and not state.standalone

    def test_ending_it_early_goes_idle(self, timer, clock):
        timer.take_break()
        timer.skip(0.5)
        assert timer.state.phase == PomodoroPhase.IDLE

    def test_starting_a_pomodoro_during_it_starts_focus(self, timer, store, clock):
        timer.take_break()
        state = timer.start_work(0.5)
        assert state.phase == PomodoroPhase.WORK and not state.standalone
        assert [s.kind for s in store.running(USER)] == [POMODORO]


class TestLength:
    def test_a_chosen_length(self, timer, clock):
        assert timer.take_break(minutes=10).duration_seconds == 600

    def test_a_long_break(self, timer, clock):
        state = timer.take_break(long=True)
        assert state.phase == PomodoroPhase.LONG_BREAK and state.duration_seconds == LONG

    def test_a_length_that_reaches_the_long_break_is_long(self, timer, clock):
        assert timer.take_break(minutes=20).phase == PomodoroPhase.LONG_BREAK
        timer.reset()
        assert timer.take_break(minutes=15).phase == PomodoroPhase.SHORT_BREAK

    def test_saying_short_wins(self, timer, clock):
        assert timer.take_break(minutes=30, long=False).phase == PomodoroPhase.SHORT_BREAK


class TestDuringAPomodoro:
    def test_a_break_replaces_focus_without_counting_it(self, timer, store, clock):
        timer.start_work(0.5)
        run = timer.run.id
        clock.advance(600)
        state = timer.take_break(minutes=5)
        assert state.phase == PomodoroPhase.SHORT_BREAK and not state.standalone
        assert state.sessions_completed == 0 and state.started_at == clock.now
        clock.advance(300)
        assert timer.tick(0.5).phase == PomodoroPhase.WORK      # the next focus follows
        assert timer.run.id == run and store.get(USER, run).pomodoros == 0

    def test_a_paused_focus_phase_gives_a_running_break(self, timer, clock):
        timer.start_work(0.5)
        timer.pause()
        state = timer.take_break()
        assert not state.paused
        clock.advance(60)
        assert state.elapsed_seconds() == pytest.approx(60)

    def test_a_break_changes_length_and_keeps_its_start(self, timer, clock):
        timer.start_work(0.5)
        timer.skip(0.5)                                     # the engine's short break
        started = timer.state.started_at
        clock.advance(60)
        state = timer.take_break(long=True)
        assert state.phase == PomodoroPhase.LONG_BREAK
        assert state.started_at == started and state.duration_seconds == LONG
        assert state.remaining_seconds() == pytest.approx(LONG - 60)
        assert state.sessions_completed == 1

    def test_shortening_a_break_past_its_time_ends_it(self, timer, clock):
        timer.start_work(0.5)
        timer.skip(0.5)
        clock.advance(4 * 60)
        timer.take_break(minutes=2)
        assert timer.tick(0.5).phase == PomodoroPhase.WORK


class TestRoute:
    async def _me(self, app, email):
        return {"Authorization": f"Bearer {make_user_token(app, email)}"}

    async def test_a_standalone_break(self, app, client):
        me = await self._me(app, "break-idle@example.com")
        r = await client.post("/actions/pomodoro/break", json={}, headers=me)
        assert r.status_code == 200
        body = r.json()
        assert body["phase"] == "short_break" and body["standalone"] is True
        assert body["duration_seconds"] == SHORT
        r = await client.post("/actions/pomodoro/skip", headers=me)
        assert r.json()["phase"] == "idle"

    async def test_a_chosen_length_during_focus(self, app, client):
        me = await self._me(app, "break-focus@example.com")
        await client.post("/actions/pomodoro/start", headers=me)
        r = await client.post("/actions/pomodoro/break", json={"minutes": 10}, headers=me)
        body = r.json()
        assert body["phase"] == "short_break" and body["standalone"] is False
        assert body["duration_seconds"] == 600 and body["sessions_completed"] == 0
        r = await client.post("/actions/pomodoro/break", json={"long": True}, headers=me)
        assert r.json()["phase"] == "long_break" and r.json()["duration_seconds"] == LONG
        await client.post("/actions/pomodoro/stop", headers=me)

    async def test_the_break_lengths_come_from_settings(self, app, client):
        me = await self._me(app, "break-settings@example.com")
        await client.put("/settings", json={"short_break_seconds": 420}, headers=me)
        r = await client.post("/actions/pomodoro/break", json={}, headers=me)
        assert r.json()["duration_seconds"] == 420
        await client.post("/actions/pomodoro/stop", headers=me)

    @pytest.mark.parametrize("minutes", [0, -1, 61])
    async def test_lengths_must_be_sensible(self, app, client, minutes):
        me = await self._me(app, "break-bounds@example.com")
        r = await client.post("/actions/pomodoro/break", json={"minutes": minutes}, headers=me)
        assert r.status_code == 422

    async def test_needs_a_signed_in_student(self, client):
        r = await client.post("/actions/pomodoro/break", json={}, headers={"Authorization": ""})
        assert r.status_code == 401
