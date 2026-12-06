"""
Pausing one directive ("Pause" on Notifications silenced) and undoing a task
deferral ("Undo" on Hard tasks deferred, which pauses delay_hard_tasks).
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine

from engine.actions.task_queue import TaskQueueManager
from engine.db.connection import init_db
from engine.db.pauses import DirectivePauseStore
from engine.inference.context_classifier import CognitiveContext
from engine.inference.load_estimator import LoadEstimate
from engine.router.pauses import KNOWN_ACTIONS, DirectivePauses, paused_directive
from engine.router.rules import ActionDirective
from engine.router.scheduler import Difficulty, Task, TaskScheduler

from .conftest import make_user_token

USER = 5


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
    engine = create_engine(f"sqlite:///{tmp_path / 'pauses.db'}")
    init_db(engine)
    return DirectivePauseStore(engine)


def tasks():
    return [
        Task(id="h", title="Problem set", difficulty=Difficulty.HARD),
        Task(id="e", title="Reply to thread", difficulty=Difficulty.EASY),
        Task(id="m", title="Read chapter", difficulty=Difficulty.MEDIUM),
    ]


# ── Pauses ──────────────────────────────────────────────────────────────────

class TestPauses:
    def test_the_directives_that_can_be_paused(self):
        assert {"suppress_notifications", "delay_hard_tasks", "recommend_break"} <= KNOWN_ACTIONS

    def test_a_pause_lasts_its_minutes(self, store, clock):
        p = DirectivePauses(store, USER)
        until = p.pause("suppress_notifications", 30)
        assert until == clock.now + 30 * 60
        assert p.is_paused("suppress_notifications")
        clock.advance(30 * 60)
        assert not p.is_paused("suppress_notifications") and p.active() == {}

    def test_pausing_again_restarts_it(self, store, clock):
        p = DirectivePauses(store, USER)
        p.pause("suppress_notifications", 30)
        clock.advance(20 * 60)
        assert p.pause("suppress_notifications", 30) == clock.now + 30 * 60

    def test_resume_ends_it(self, store, clock):
        p = DirectivePauses(store, USER)
        p.pause("delay_hard_tasks")
        assert p.resume("delay_hard_tasks") is True
        assert not p.is_paused("delay_hard_tasks")
        assert p.resume("delay_hard_tasks") is False
        assert store.list(USER) == {}

    def test_pauses_are_kept_for_the_next_engine(self, store, clock):
        DirectivePauses(store, USER).pause("suppress_notifications", 60)
        clock.advance(10 * 60)
        again = DirectivePauses(store, USER)
        assert again.active() == {"suppress_notifications": clock.now + 50 * 60}

    def test_ended_pauses_are_dropped_from_the_store(self, store, clock):
        DirectivePauses(store, USER).pause("suppress_notifications", 5)
        clock.advance(5 * 60)
        assert store.list(USER) == {}

    def test_students_have_their_own(self, store, clock):
        DirectivePauses(store, USER).pause("suppress_notifications")
        assert DirectivePauses(store, USER + 1).active() == {}

    def test_a_pause_is_listed_with_the_directive_issued_now(self):
        now = ActionDirective("recommend_break", {"duration_min": 15}, 1, "now")
        assert paused_directive("recommend_break", {"recommend_break": now}) is now
        rules = paused_directive("recommend_break", {})
        assert rules.action_type == "recommend_break" and rules.reason


# ── Hard-task deferral ──────────────────────────────────────────────────────

class TestDeferral:
    def test_high_load_moves_hard_tasks_down(self):
        order = [t.id for t in TaskScheduler().reorder(tasks(), 0.9)]
        assert order == ["e", "m", "h"]

    def test_undone_deferral_keeps_the_usual_order(self):
        order = [t.id for t in TaskScheduler().reorder(tasks(), 0.9, defer_hard=False)]
        assert order == ["m", "h", "e"]

    def test_it_changes_nothing_below_high_load(self):
        s = TaskScheduler()
        for load in (0.2, 0.5):
            assert s.reorder(tasks(), load, False) == s.reorder(tasks(), load, True)

    def test_the_queue_follows_the_pause(self, store, clock):
        pauses = DirectivePauses(store, USER)
        q = TaskQueueManager(defer_hard=lambda: not pauses.is_paused("delay_hard_tasks"))
        for t in tasks():
            q.add_task(t)
        q.update_load(0.9)
        assert q.peek().id == "e"
        pauses.pause("delay_hard_tasks", 60)
        q.refresh_order()
        assert q.peek().id == "m"
        clock.advance(3600)                    # the pause ends; the next tick defers again
        q.update_load(0.9)
        assert q.peek().id == "e"


# ── API ─────────────────────────────────────────────────────────────────────

def _signed_in(app, email):
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


def _fatigued(app, email):
    """The student's engine reads fatigue at 92% and holds it (no ticks)."""
    engine = app.state.engines.get(app.state.users_db.get_by_email(email).id)
    agg = engine.aggregator
    agg.tick = lambda: agg._latest_estimate
    agg._latest_estimate = LoadEstimate(
        score=0.92, intrinsic=0.5, extraneous=0.3, germane=0.2, confidence=0.9
    )
    agg._latest_context = CognitiveContext.FATIGUE
    agg._active = True
    engine.task_queue.update_load(0.92)
    return engine


def _types(body, key="directives"):
    return {d["action_type"] for d in body[key]}


class TestApi:
    async def test_pause_and_resume_one_directive(self, app, client):
        me = _signed_in(app, "pause-one@example.com")
        _fatigued(app, "pause-one@example.com")
        r = await client.get("/actions/directives", headers=me)
        assert {"suppress_notifications", "delay_hard_tasks", "recommend_break"} <= _types(r.json())
        assert r.json()["paused"] == []

        before = time.time()
        r = await client.post("/actions/directives/suppress_notifications/pause", headers=me)
        assert r.status_code == 200
        until = r.json()["paused_until"]
        assert before + 3600 <= until <= time.time() + 3600

        r = await client.get("/actions/directives", headers=me)
        assert "suppress_notifications" not in _types(r.json())
        assert "recommend_break" in _types(r.json())        # the others carry on
        [paused] = r.json()["paused"]
        assert paused["action_type"] == "suppress_notifications"
        assert paused["paused_until"] == pytest.approx(until)

        r = await client.delete("/actions/directives/suppress_notifications/pause", headers=me)
        assert r.status_code == 200 and r.json()["paused_until"] is None
        r = await client.get("/actions/directives", headers=me)
        assert "suppress_notifications" in _types(r.json()) and r.json()["paused"] == []

    async def test_a_pause_is_listed_while_its_directive_is_not_issued(self, app, client):
        """Hard tasks stay in place while load is high in any context, so the
        pause is listed even when delay_hard_tasks isn't issued now."""
        email = "pause-listed@example.com"
        me = _signed_in(app, email)
        await client.post("/actions/directives/delay_hard_tasks/pause", headers=me)
        engine = _fatigued(app, email)
        engine.aggregator._latest_context = CognitiveContext.STUCK
        r = await client.get("/actions/directives", headers=me)
        assert "delay_hard_tasks" not in _types(r.json())
        [paused] = r.json()["paused"]
        assert paused["action_type"] == "delay_hard_tasks" and paused["paused_until"]

    async def test_a_pause_dropped_from_the_rules_is_not_listed(self, app, client):
        email = "pause-dropped@example.com"
        me = _signed_in(app, email)
        engine = _fatigued(app, email)
        engine.pauses.pause("retired_directive")
        r = await client.get("/actions/directives", headers=me)
        assert r.status_code == 200 and r.json()["paused"] == []

    async def test_a_chosen_length(self, app, client):
        me = _signed_in(app, "pause-length@example.com")
        r = await client.post(
            "/actions/directives/suppress_notifications/pause", json={"minutes": 30}, headers=me
        )
        assert r.json()["paused_until"] == pytest.approx(time.time() + 1800, abs=5)

    @pytest.mark.parametrize("minutes", [0, 4, 481])
    async def test_lengths_must_be_sensible(self, app, client, minutes):
        me = _signed_in(app, "pause-bounds@example.com")
        r = await client.post(
            "/actions/directives/suppress_notifications/pause",
            json={"minutes": minutes}, headers=me,
        )
        assert r.status_code == 422

    async def test_unknown_directives_are_refused(self, app, client):
        me = _signed_in(app, "pause-unknown@example.com")
        for method in ("post", "delete"):
            r = await getattr(client, method)("/actions/directives/make_coffee/pause", headers=me)
            assert r.status_code == 404

    async def test_undo_a_task_deferral(self, app, client):
        email = "pause-tasks@example.com"
        me = _signed_in(app, email)
        for t in (("h", "hard"), ("e", "easy"), ("m", "medium")):
            await client.post(
                "/actions/tasks", json={"id": t[0], "title": t[0], "difficulty": t[1]}, headers=me
            )
        _fatigued(app, email)

        async def order():
            r = await client.get("/actions/tasks", headers=me)
            return [t["id"] for t in r.json()["tasks"]]

        assert await order() == ["e", "m", "h"]              # hard work moved down
        await client.post("/actions/directives/delay_hard_tasks/pause", headers=me)
        assert await order() == ["m", "h", "e"]              # back in its usual place
        r = await client.get("/actions/directives", headers=me)
        assert "delay_hard_tasks" in _types(r.json(), "paused")
        await client.delete("/actions/directives/delay_hard_tasks/pause", headers=me)
        assert await order() == ["e", "m", "h"]

    async def test_a_pause_survives_the_engine_being_dropped(self, app, client):
        email = "pause-evict@example.com"
        me = _signed_in(app, email)
        await client.post("/actions/directives/suppress_notifications/pause", headers=me)
        app.state.engines._engines.clear()                   # as after a restart
        engine = _fatigued(app, email)
        assert engine.pauses.is_paused("suppress_notifications")
        r = await client.get("/actions/directives", headers=me)
        assert "suppress_notifications" in _types(r.json(), "paused")

    async def test_students_pause_only_their_own(self, app, client):
        a = _signed_in(app, "pause-a@example.com")
        _signed_in(app, "pause-b@example.com")
        await client.post("/actions/directives/suppress_notifications/pause", headers=a)
        b_engine = _fatigued(app, "pause-b@example.com")
        assert not b_engine.pauses.is_paused("suppress_notifications")

    async def test_needs_a_signed_in_student(self, client):
        r = await client.post(
            "/actions/directives/suppress_notifications/pause", headers={"Authorization": ""}
        )
        assert r.status_code == 401
