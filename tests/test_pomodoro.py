"""
Pomodoro pause, resume and skip: the timer itself and the /actions/pomodoro routes.
"""

from __future__ import annotations

import pytest

from engine.actions import pomodoro as pomodoro_module
from engine.actions.pomodoro import AdaptivePomodoro, PomodoroPhase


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
    monkeypatch.setattr(pomodoro_module.time, "time", c)
    return c


@pytest.fixture
def timer(clock):
    t = AdaptivePomodoro()
    t.start_work(load_score=0.5)
    return t


class TestPause:
    def test_paused_time_does_not_count(self, timer, clock):
        clock.advance(60)
        timer.pause()
        clock.advance(600)
        assert timer.state.paused
        assert timer.state.elapsed_seconds() == pytest.approx(60)

    def test_resume_continues_where_it_stopped(self, timer, clock):
        clock.advance(60)
        timer.pause()
        clock.advance(600)
        timer.resume()
        clock.advance(30)
        assert not timer.state.paused
        assert timer.state.elapsed_seconds() == pytest.approx(90)
        assert timer.state.remaining_seconds() == pytest.approx(timer.state.duration_seconds - 90)

    def test_two_pauses_add_up(self, timer, clock):
        for _ in range(2):
            clock.advance(10)
            timer.pause()
            clock.advance(100)
            timer.resume()
        assert timer.state.elapsed_seconds() == pytest.approx(20)

    def test_pausing_twice_keeps_the_first_pause(self, timer, clock):
        clock.advance(10)
        timer.pause()
        clock.advance(50)
        timer.pause()
        timer.resume()
        assert timer.state.elapsed_seconds() == pytest.approx(10)

    def test_resume_when_running_changes_nothing(self, timer, clock):
        clock.advance(10)
        timer.resume()
        assert timer.state.elapsed_seconds() == pytest.approx(10)

    def test_paused_phase_never_finishes(self, timer, clock):
        timer.pause()
        clock.advance(timer.state.duration_seconds * 3)
        timer.tick(load_score=0.5)
        assert timer.state.phase == PomodoroPhase.WORK
        assert timer.state.sessions_completed == 0

    def test_idle_timer_cannot_pause(self, clock):
        t = AdaptivePomodoro()
        t.pause()
        assert not t.state.paused
        assert t.state.phase == PomodoroPhase.IDLE


class TestSkip:
    def test_skipping_focus_goes_to_a_short_break_and_counts(self, timer):
        timer.skip(load_score=0.5)
        assert timer.state.phase == PomodoroPhase.SHORT_BREAK
        assert timer.state.sessions_completed == 1

    def test_every_fourth_session_gets_a_long_break(self, timer):
        for _ in range(3):
            timer.skip(load_score=0.5)  # focus -> break
            timer.skip(load_score=0.5)  # break -> focus
        timer.skip(load_score=0.5)
        assert timer.state.phase == PomodoroPhase.LONG_BREAK
        assert timer.state.sessions_completed == 4

    def test_skipping_a_break_starts_focus_and_keeps_the_count(self, timer):
        timer.skip(load_score=0.5)
        timer.skip(load_score=0.5)
        assert timer.state.phase == PomodoroPhase.WORK
        assert timer.state.sessions_completed == 1

    def test_skipping_while_paused_starts_the_next_phase_running(self, timer, clock):
        timer.pause()
        timer.skip(load_score=0.5)
        assert not timer.state.paused
        clock.advance(5)
        assert timer.state.elapsed_seconds() == pytest.approx(5)

    def test_idle_timer_cannot_skip(self, clock):
        t = AdaptivePomodoro()
        t.skip(load_score=0.5)
        assert t.state.phase == PomodoroPhase.IDLE


class TestRoutes:
    async def test_pause_resume_skip(self, client):
        await client.post("/actions/pomodoro/stop")
        r = await client.post("/actions/pomodoro/start")
        assert r.json()["phase"] == "work"
        assert r.json()["paused"] is False

        r = await client.post("/actions/pomodoro/pause")
        assert r.status_code == 200
        assert r.json()["paused"] is True
        frozen = r.json()["remaining_seconds"]

        r = await client.get("/actions/pomodoro")
        assert r.json()["paused"] is True
        assert r.json()["remaining_seconds"] == pytest.approx(frozen)

        r = await client.post("/actions/pomodoro/resume")
        assert r.status_code == 200
        assert r.json()["paused"] is False

        r = await client.post("/actions/pomodoro/skip")
        assert r.status_code == 200
        assert r.json()["phase"] == "short_break"
        assert r.json()["sessions_completed"] == 1

        r = await client.post("/actions/pomodoro/skip")
        assert r.json()["phase"] == "work"
        assert r.json()["sessions_completed"] == 1

        await client.post("/actions/pomodoro/stop")

    @pytest.mark.parametrize("action", ["pause", "resume", "skip"])
    async def test_nothing_to_act_on_when_idle(self, client, action):
        await client.post("/actions/pomodoro/stop")
        r = await client.post(f"/actions/pomodoro/{action}")
        assert r.status_code == 409

    @pytest.mark.parametrize("action", ["pause", "resume", "skip"])
    async def test_needs_sign_in(self, client, action):
        r = await client.post(f"/actions/pomodoro/{action}", headers={"Authorization": ""})
        assert r.status_code == 401
