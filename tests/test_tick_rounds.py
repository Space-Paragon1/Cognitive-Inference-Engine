"""
A tick round under many students: every active student's reading is written in
one transaction, the round's time is kept and shown on /health, and a SQLite
database is in WAL mode so reads don't queue behind writes (docs/load-test.md).
"""

from __future__ import annotations

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from engine.runtime import TickStats

from .conftest import make_user_token


@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, app


async def browse(ac, app, email: str) -> int:
    headers = {"Authorization": f"Bearer {make_user_token(app, email)}"}
    batch = [
        {
            "source": "browser",
            "type": "TAB_SWITCH",
            "data": {"fromUrl": f"https://a{i}.example.org", "toUrl": "https://b.example.org"},
        }
        for i in range(12)
    ]
    res = await ac.post("/telemetry/batch", json=batch, headers=headers)
    assert res.status_code == 202
    return app.state.users_db.get_by_email(email).id


def readings(app, user_id: int) -> int:
    rows = app.state.timeline.query(limit=1000, user_id=user_id)
    return sum(1 for r in rows if r.event_type == "inference_tick")


class TestTickRound:
    async def test_readings_for_every_active_student_in_one_write(self, env, monkeypatch):
        ac, app = env
        ids = [await browse(ac, app, f"round{i}@example.com") for i in range(5)]
        before = {uid: readings(app, uid) for uid in ids}

        timeline = app.state.timeline
        single, many = [], []
        monkeypatch.setattr(timeline, "append", lambda e: single.append(e))
        real_many = timeline.append_many
        monkeypatch.setattr(
            timeline, "append_many", lambda es: (many.append(len(es)), real_many(es))
        )

        app.state.engines.tick_all()

        assert single == []  # no write per student
        assert len(many) == 1 and many[0] >= 5  # one write for the round
        for uid in ids:
            assert readings(app, uid) == before[uid] + 1

    async def test_no_reading_for_an_account_deleted_during_the_round(self, env):
        ac, app = env
        gone = await browse(ac, app, "gone-mid-round@example.com")
        stays = await browse(ac, app, "stays-mid-round@example.com")
        before = readings(app, stays)
        registry = app.state.engines
        engine = registry.get(gone)
        real_tick = engine.aggregator.tick

        def tick_then_delete(sink=None):
            estimate = real_tick(sink=sink)
            registry.drop(gone)  # the account is deleted while the round runs
            return estimate

        engine.aggregator.tick = tick_then_delete
        registry.tick_all()
        assert readings(app, gone) == 0
        assert readings(app, stays) == before + 1

    async def test_a_failed_write_does_not_stop_the_round(self, env, monkeypatch):
        ac, app = env
        uid = await browse(ac, app, "failwrite@example.com")

        def boom(entries):
            raise RuntimeError("database away")

        monkeypatch.setattr(app.state.timeline, "append_many", boom)
        app.state.engines.tick_all()  # doesn't raise
        state = app.state.engines.get(uid).aggregator.current_state()
        assert state["active"] is True  # the reading still reached the app

    async def test_health_shows_the_rounds(self, env):
        ac, app = env
        app.state.engines.tick_all()
        ticks = (await ac.get("/health")).json()["ticks"]
        assert ticks["rounds"] >= 1
        assert ticks["engines"] == len(app.state.engines)
        assert set(ticks) == {"rounds", "engines", "last_ms", "p95_ms", "max_ms", "late"}

    async def test_sqlite_is_in_wal_mode(self, env):
        _, app = env
        engine = app.state.timeline._engine
        if engine.url.get_backend_name() != "sqlite":
            return
        with engine.connect() as conn:
            assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"


class TestTickStats:
    def test_empty(self):
        assert TickStats().summary(2.0) == {"rounds": 0}

    def test_late_rounds_are_counted(self):
        stats = TickStats(keep=3)
        for seconds in (0.1, 0.2, 2.5, 0.3):  # the first falls out (keep=3)
            stats.record(seconds, 10)
        s = stats.summary(2.0)
        assert s["rounds"] == 3
        assert s["late"] == 1
        assert s["max_ms"] == 2500.0
        assert s["last_ms"] == 300.0
        assert s["engines"] == 10
