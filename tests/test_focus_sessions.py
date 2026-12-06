"""
Focus sessions with an id and a start time, extended or changed without
starting over; passes counted on the engine; Pomodoro runs recorded; and
/actions/sessions for Today's sessions.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine

from engine.actions.focus_mode import (
    MAX_PASSES,
    PASS_SECONDS,
    FocusModeController,
    NoPassesLeft,
    NotActive,
)
from engine.actions.pomodoro import AdaptivePomodoro, PomodoroPhase
from engine.db.connection import init_db
from engine.db.sessions import FOCUS, POMODORO, TimerSessionStore
from engine.telemetry.timeline import TimelineEntry

from .conftest import make_user_token

USER = 7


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
    engine = create_engine(f"sqlite:///{tmp_path / 'sessions.db'}")
    init_db(engine)
    return TimerSessionStore(engine)


def focus(store) -> FocusModeController:
    return FocusModeController(control_os_notifications=False, store=store, user_id=USER)


# ── Focus sessions ──────────────────────────────────────────────────────────

class TestFocusSessions:
    def test_a_session_has_an_id_and_a_start_time(self, store, clock):
        state = focus(store).activate(duration_minutes=30, reason="essay")
        assert state.session_id and state.started_at == clock.now
        saved = store.get(USER, state.session_id)
        assert saved.kind == FOCUS and saved.running
        assert saved.planned_minutes == 30 and saved.reason == "essay"

    def test_extending_keeps_the_session(self, store, clock):
        f = focus(store)
        first = f.activate(duration_minutes=25)
        sid, started = first.session_id, first.started_at
        clock.advance(20 * 60)
        state = f.extend(10)
        assert (state.session_id, state.started_at) == (sid, started)
        assert state.duration_minutes == 35 and state.added_minutes == 10
        clock.advance(10 * 60)                 # 30 min in: past 25, short of 35
        assert f.tick().active
        saved = store.get(USER, sid)
        assert saved.planned_minutes == 35 and saved.added_minutes == 10

    def test_turning_blocking_off_keeps_the_session(self, store, clock):
        f = focus(store)
        sid = f.activate(block_tabs=True).session_id
        state = f.set_block_tabs(False)
        assert state.session_id == sid and state.block_tabs is False
        assert store.get(USER, sid).block_tabs is False

    def test_changes_need_a_running_session(self, store, clock):
        f = focus(store)
        for change in (lambda: f.extend(5), lambda: f.set_block_tabs(False),
                       lambda: f.take_pass("reddit.com")):
            with pytest.raises(NotActive):
                change()

    def test_a_new_start_ends_the_running_session(self, store, clock):
        f = focus(store)
        old = f.activate().session_id
        clock.advance(300)
        new = f.activate().session_id
        assert new != old
        assert store.get(USER, old).ended_at == clock.now
        assert [s.id for s in store.running(USER, FOCUS)] == [new]

    def test_stopping_records_the_end(self, store, clock):
        f = focus(store)
        sid = f.activate().session_id
        clock.advance(600)
        f.deactivate()
        assert store.get(USER, sid).ended_at == clock.now

    def test_a_session_whose_time_is_up_ends_at_its_planned_end(self, store, clock):
        f = focus(store)
        state = f.activate(duration_minutes=25)
        sid, started = state.session_id, state.started_at
        clock.advance(40 * 60)                 # nobody ticked for a while
        assert not f.tick().active
        assert store.get(USER, sid).ended_at == started + 25 * 60

    def test_stopping_after_the_time_is_up_keeps_the_planned_end(self, store, clock):
        f = focus(store)
        state = f.activate(duration_minutes=25)
        sid, started = state.session_id, state.started_at
        clock.advance(30 * 60)                 # stopped before any tick noticed
        f.deactivate()
        assert store.get(USER, sid).ended_at == started + 25 * 60

    def test_it_works_without_a_store(self, clock):
        f = FocusModeController(control_os_notifications=False)
        f.activate()
        f.extend(5)
        f.take_pass("reddit.com")
        assert f.deactivate().active is False


class TestPasses:
    def test_three_passes_per_session(self, store, clock):
        f = focus(store)
        f.activate()
        for site in ("reddit.com", "youtube.com", "x.com"):
            f.take_pass(site)
        assert f.state.passes_used == MAX_PASSES and f.state.passes_left == 0
        with pytest.raises(NoPassesLeft):
            f.take_pass("twitch.tv")

    def test_a_pass_lasts_five_minutes(self, store, clock):
        f = focus(store)
        f.activate()
        f.take_pass("reddit.com")
        assert f.state.active_passes() == {"reddit.com": clock.now + PASS_SECONDS}
        clock.advance(PASS_SECONDS)
        assert f.state.active_passes() == {}

    def test_asking_again_while_a_pass_runs_is_free(self, store, clock):
        f = focus(store)
        f.activate()
        f.take_pass("reddit.com")
        clock.advance(60)
        f.take_pass("reddit.com")
        assert f.state.passes_used == 1
        clock.advance(PASS_SECONDS)            # that pass is over: another one counts
        f.take_pass("reddit.com")
        assert f.state.passes_used == 2

    def test_ending_a_pass_early_still_counts_it(self, store, clock):
        f = focus(store)
        f.activate()
        f.take_pass("reddit.com")
        f.end_pass("reddit.com")
        assert f.state.active_passes() == {} and f.state.passes_used == 1

    def test_a_new_session_starts_with_all_passes(self, store, clock):
        f = focus(store)
        f.activate()
        f.take_pass("reddit.com")
        f.activate()
        assert f.state.passes_used == 0 and f.state.passes == {}

    def test_passes_are_saved_with_the_session(self, store, clock):
        f = focus(store)
        sid = f.activate().session_id
        f.take_pass("reddit.com")
        saved = store.get(USER, sid)
        assert saved.passes_used == 1
        assert saved.passes == {"reddit.com": clock.now + PASS_SECONDS}


class TestRestart:
    def test_a_running_session_is_picked_up_again(self, store, clock):
        f = focus(store)
        sid = f.activate(duration_minutes=50, block_tabs=False).session_id
        f.extend(10)
        f.take_pass("reddit.com")
        clock.advance(120)
        state = focus(store).state             # the engine restarted
        assert state.active and state.session_id == sid
        assert state.duration_minutes == 60 and state.block_tabs is False
        assert state.passes_used == 1 and "reddit.com" in state.active_passes()

    def test_one_that_ran_out_meanwhile_ends_at_its_planned_end(self, store, clock):
        f = focus(store)
        state = f.activate(duration_minutes=25)
        sid, started = state.session_id, state.started_at
        clock.advance(2 * 3600)
        assert not focus(store).state.active
        assert store.get(USER, sid).ended_at == started + 25 * 60


# ── Pomodoro runs ───────────────────────────────────────────────────────────

class TestPomodoroRuns:
    def pomodoro(self, store) -> AdaptivePomodoro:
        return AdaptivePomodoro(store=store, user_id=USER)

    def test_a_run_counts_its_finished_focus_phases(self, store, clock):
        p = self.pomodoro(store)
        p.start_work(0.5)
        run = p.run.id
        p.skip(0.5)                            # focus done -> break
        assert p.state.phase == PomodoroPhase.SHORT_BREAK
        p.skip(0.5)                            # break done -> focus
        p.skip(0.5)                            # focus done
        assert store.get(USER, run).pomodoros == 2
        clock.advance(60)
        p.reset()
        saved = store.get(USER, run)
        assert saved.kind == POMODORO and saved.ended_at == clock.now
        assert p.run is None

    def test_starting_again_after_stopping_is_a_new_run(self, store, clock):
        p = self.pomodoro(store)
        p.start_work(0.5)
        first = p.run.id
        p.reset()
        p.start_work(0.5)
        assert p.run.id != first
        assert [s.id for s in store.running(USER, POMODORO)] == [p.run.id]

    def test_a_run_left_open_by_a_restart_ends_at_its_last_change(self, store, clock):
        p = self.pomodoro(store)
        p.start_work(0.5)
        run = p.run.id
        clock.advance(25 * 60)
        p.skip(0.5)                            # saved at this moment
        last = clock.now
        clock.advance(3600)
        self.pomodoro(store)                   # the engine restarted
        saved = store.get(USER, run)
        assert saved.ended_at == last and saved.pomodoros == 1


# ── API ─────────────────────────────────────────────────────────────────────

async def _as(app, client, email):
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


async def _device(client, headers):
    code = (await client.post("/devices/pairing-code", headers=headers)).json()["code"]
    r = await client.post(
        "/devices/claim", json={"code": code, "name": "Chrome", "kind": "browser"}
    )
    return {"Authorization": f"Bearer {r.json()['device_token']}"}


class TestFocusApi:
    async def test_start_extend_and_switch_blocking(self, app, client):
        me = await _as(app, client, "fs-extend@example.com")
        r = await client.post("/actions/focus/start", json={"duration_minutes": 25}, headers=me)
        started = r.json()
        assert started["session_id"] and started["started_at"]
        assert started["passes_left"] == MAX_PASSES and started["passes"] == {}

        r = await client.patch("/actions/focus", json={"add_minutes": 10}, headers=me)
        assert r.status_code == 200
        body = r.json()
        assert body["session_id"] == started["session_id"]
        assert body["started_at"] == started["started_at"]
        assert body["duration_minutes"] == 35 and body["added_minutes"] == 10

        r = await client.patch("/actions/focus", json={"block_tabs": False}, headers=me)
        assert r.json()["block_tabs"] is False
        assert r.json()["session_id"] == started["session_id"]
        r = await client.get("/actions/focus", headers=me)
        assert r.json()["session_id"] == started["session_id"]
        assert r.json()["duration_minutes"] == 35
        await client.post("/actions/focus/stop", headers=me)

    async def test_changes_without_a_session_are_refused(self, app, client):
        me = await _as(app, client, "fs-idle@example.com")
        for body in ({"add_minutes": 5}, {"block_tabs": False}, {}):
            r = await client.patch("/actions/focus", json=body, headers=me)
            assert r.status_code == 409
        r = await client.post("/actions/focus/passes", json={"site": "reddit.com"}, headers=me)
        assert r.status_code == 409

    @pytest.mark.parametrize("minutes", [0, -5, 181])
    async def test_added_time_must_be_sensible(self, app, client, minutes):
        me = await _as(app, client, "fs-bounds@example.com")
        r = await client.patch("/actions/focus", json={"add_minutes": minutes}, headers=me)
        assert r.status_code == 422

    async def test_passes(self, app, client):
        me = await _as(app, client, "fs-passes@example.com")
        await client.post("/actions/focus/start", json={}, headers=me)
        r = await client.post(
            "/actions/focus/passes", json={"site": "https://www.Reddit.com/r/all"}, headers=me
        )
        assert r.status_code == 200
        assert list(r.json()["passes"]) == ["reddit.com"]
        assert r.json()["passes_used"] == 1 and r.json()["passes_left"] == 2

        r = await client.post("/actions/focus/passes", json={"site": "reddit.com"}, headers=me)
        assert r.json()["passes_used"] == 1          # its pass is still running

        r = await client.delete("/actions/focus/passes/reddit.com", headers=me)
        assert r.json()["passes"] == {} and r.json()["passes_used"] == 1

        for site in ("youtube.com", "x.com"):
            await client.post("/actions/focus/passes", json={"site": site}, headers=me)
        r = await client.post("/actions/focus/passes", json={"site": "twitch.tv"}, headers=me)
        assert r.status_code == 409 and "passes" in r.json()["detail"]

        r = await client.post("/actions/focus/passes", json={"site": "not a site"}, headers=me)
        assert r.status_code == 422
        await client.post("/actions/focus/stop", headers=me)

    async def test_the_browser_extension_extends_and_takes_passes(self, app, client):
        me = await _as(app, client, "fs-device@example.com")
        device = await _device(client, me)
        r = await client.post("/actions/focus/start", json={}, headers=device)
        sid = r.json()["session_id"]
        r = await client.post("/actions/focus/passes", json={"site": "reddit.com"}, headers=device)
        assert r.status_code == 200 and r.json()["session_id"] == sid
        r = await client.patch("/actions/focus", json={"add_minutes": 5}, headers=device)
        assert r.status_code == 200
        r = await client.get("/actions/focus", headers=me)   # the app sees the same pass
        assert r.json()["passes_used"] == 1 and "reddit.com" in r.json()["passes"]
        await client.post("/actions/focus/stop", headers=me)

    async def test_a_session_survives_its_engine_being_dropped(self, app, client):
        me = await _as(app, client, "fs-evict@example.com")
        r = await client.post("/actions/focus/start", json={}, headers=me)
        sid = r.json()["session_id"]
        await client.post("/actions/focus/passes", json={"site": "reddit.com"}, headers=me)
        app.state.engines._engines.clear()     # as after a restart
        r = await client.get("/actions/focus", headers=me)
        assert r.json()["active"] and r.json()["session_id"] == sid
        assert r.json()["passes_used"] == 1
        await client.post("/actions/focus/stop", headers=me)


class TestSessionsApi:
    async def test_lists_focus_and_pomodoro_sessions_newest_first(self, app, client):
        me = await _as(app, client, "fs-list@example.com")
        since = time.time() - 1
        r = await client.post("/actions/focus/start", json={"duration_minutes": 30}, headers=me)
        sid = r.json()["session_id"]
        await client.post("/actions/focus/passes", json={"site": "reddit.com"}, headers=me)
        await client.post("/actions/focus/stop", headers=me)
        await client.post("/actions/pomodoro/start", headers=me)

        r = await client.get("/actions/sessions", params={"since": since}, headers=me)
        assert r.status_code == 200
        sessions = r.json()["sessions"]
        assert [s["kind"] for s in sessions] == ["pomodoro", "focus"]
        pomodoro, focus_session = sessions
        assert pomodoro["ended_at"] is None and pomodoro["pomodoros"] == 0
        assert focus_session["id"] == sid and focus_session["ended_at"] is not None
        assert focus_session["planned_minutes"] == 30 and focus_session["passes_used"] == 1
        assert focus_session["minutes"] >= 0
        await client.post("/actions/pomodoro/stop", headers=me)
        r = await client.get("/actions/sessions", params={"since": since}, headers=me)
        assert r.json()["sessions"][0]["ended_at"] is not None

    async def test_average_load_and_main_state_while_it_ran(self, app, client):
        me = await _as(app, client, "fs-load@example.com")
        user_id = app.state.users_db.get_by_email("fs-load@example.com").id
        r = await client.post("/actions/focus/start", json={}, headers=me)
        started = r.json()["started_at"]
        timeline = app.state.timeline
        for score, ctx in ((0.4, "deep_focus"), (0.6, "deep_focus"), (0.8, "overloaded")):
            timeline.append(TimelineEntry(
                id=None, timestamp=started, source="engine", event_type="inference_tick",
                load_score=score, context=ctx, user_id=user_id,
            ))
        r = await client.get("/actions/sessions", headers=me)
        s = r.json()["sessions"][0]
        assert s["avg_load"] == pytest.approx(0.6)
        assert s["dominant_context"] == "deep_focus"
        await client.post("/actions/focus/stop", headers=me)

    async def test_no_ticks_means_no_load(self, app, client):
        me = await _as(app, client, "fs-quiet@example.com")
        await client.post("/actions/focus/start", json={}, headers=me)
        s = (await client.get("/actions/sessions", headers=me)).json()["sessions"][0]
        assert s["avg_load"] is None and s["dominant_context"] is None
        await client.post("/actions/focus/stop", headers=me)

    async def test_students_see_only_their_own(self, app, client):
        a = await _as(app, client, "fs-a@example.com")
        b = await _as(app, client, "fs-b@example.com")
        await client.post("/actions/focus/start", json={}, headers=a)
        await client.post("/actions/focus/stop", headers=a)
        r = await client.get("/actions/sessions", headers=b)
        assert r.json()["sessions"] == []

    async def test_devices_cannot_list_sessions(self, app, client):
        me = await _as(app, client, "fs-nodevice@example.com")
        device = await _device(client, me)
        r = await client.get("/actions/sessions", headers=device)
        assert r.status_code in (401, 403)
