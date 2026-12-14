"""
"How loaded do you feel?" check-ins: what the student said, kept next to what
CLR estimated then and the features it estimated from, as labels for retraining.
"""

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, text

from engine.db.check_ins import CheckInStore, felt_as_load
from engine.db.connection import init_db, metadata
from engine.inference.ml_estimator import FEATURE_COLS
from engine.inference.signal_processor import TelemetryEvent
from engine.telemetry.aggregator import TelemetryAggregator
from engine.telemetry.timeline import CognitiveTimeline

from .conftest import make_user_token


@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, app


def signed_in(app, email: str) -> dict:
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


def user_id(app, email: str) -> int:
    return app.state.users_db.get_by_email(email).id


async def busy(ac, app, user, email):
    """Some activity, then a tick, so CLR has a reading."""
    for i in range(12):
        await ac.post(
            "/telemetry/event",
            json={"source": "browser", "type": "TAB_SWITCH",
                  "data": {"fromUrl": f"https://a{i}.example.org", "toUrl": "https://b.example.org"}},
            headers=user,
        )
    app.state.engines.get(user_id(app, email)).aggregator.tick()


# ── The API ─────────────────────────────────────────────────────────────────

class TestCheckIn:
    async def test_without_a_reading_only_the_answer_is_kept(self, env):
        ac, app = env
        user = signed_in(app, "quiet@example.com")
        r = await ac.post("/check-ins", json={"felt": 4}, headers=user)
        assert r.status_code == 201
        body = r.json()
        assert body["felt"] == 4 and body["load_score"] is None and body["context"] is None
        assert body["prompted"] is False

    async def test_with_a_reading_clrs_estimate_and_features_are_kept(self, env):
        ac, app = env
        email = "busy@example.com"
        user = signed_in(app, email)
        await busy(ac, app, user, email)
        state = (await ac.get("/state", headers=user)).json()
        assert state["active"] is True

        r = await ac.post("/check-ins", json={"felt": 2, "prompted": True, "client": "android"},
                          headers=user)
        assert r.status_code == 201
        body = r.json()
        assert body["load_score"] == pytest.approx(state["load_score"])
        assert body["context"] == state["context"]
        assert body["prompted"] is True

        export = (await ac.get("/auth/me/export", headers=user)).json()
        [kept] = export["check_ins"]
        assert kept["felt"] == 2 and kept["client"] == "android"
        assert set(kept["features"]) == set(FEATURE_COLS)
        assert kept["features"]["tab_switch_rate"] > 0
        assert kept["estimator"] in ("ml", "v1")

    async def test_listing_is_newest_first_with_a_total(self, env):
        ac, app = env
        user = signed_in(app, "list@example.com")
        for felt in (1, 3, 5):
            await ac.post("/check-ins", json={"felt": felt}, headers=user)
        r = await ac.get("/check-ins", params={"limit": 2}, headers=user)
        assert r.status_code == 200
        assert [c["felt"] for c in r.json()["check_ins"]] == [5, 3]
        assert r.json()["total"] == 3

    @pytest.mark.parametrize("bad", [{"felt": 0}, {"felt": 6}, {"felt": "heavy"}, {},
                                     {"felt": 3, "client": "fridge"}])
    async def test_bad_answers_are_refused(self, env, bad):
        ac, app = env
        r = await ac.post("/check-ins", json=bad, headers=signed_in(app, "bad@example.com"))
        assert r.status_code == 422

    async def test_undo(self, env):
        ac, app = env
        user = signed_in(app, "undo@example.com")
        made = (await ac.post("/check-ins", json={"felt": 3}, headers=user)).json()
        assert (await ac.delete(f"/check-ins/{made['id']}", headers=user)).status_code == 204
        assert (await ac.delete(f"/check-ins/{made['id']}", headers=user)).status_code == 404
        assert (await ac.get("/check-ins", headers=user)).json()["total"] == 0

    async def test_nobody_can_see_or_undo_anyone_elses(self, env):
        ac, app = env
        mine = signed_in(app, "mine@example.com")
        theirs = signed_in(app, "theirs@example.com")
        made = (await ac.post("/check-ins", json={"felt": 3}, headers=mine)).json()
        assert (await ac.delete(f"/check-ins/{made['id']}", headers=theirs)).status_code == 404
        assert (await ac.get("/check-ins", headers=theirs)).json()["total"] == 0
        assert (await ac.get("/check-ins", headers=mine)).json()["total"] == 1

    async def test_only_the_apps_sign_ins_can_check_in(self, env):
        ac, app = env
        user = signed_in(app, "device@example.com")
        code = (await ac.post("/devices/pairing-code", headers=user)).json()["code"]
        claim = {"code": code, "name": "Browser", "kind": "browser"}
        r = await ac.post("/devices/claim", json=claim)
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        assert (await ac.post("/check-ins", json={"felt": 3}, headers=device)).status_code == 403
        assert (await ac.post("/check-ins", json={"felt": 3})).status_code == 401

    async def test_too_many_in_an_hour_are_refused(self, env):
        ac, app = env
        user = signed_in(app, "loop@example.com")
        codes = [(await ac.post("/check-ins", json={"felt": 3}, headers=user)).status_code
                 for _ in range(31)]
        assert codes[:30] == [201] * 30 and codes[30] == 429

    async def test_deleting_the_account_deletes_them(self, env):
        ac, app = env
        email = "leaving@example.com"
        user = signed_in(app, email)
        uid = user_id(app, email)
        await ac.post("/check-ins", json={"felt": 3}, headers=user)
        r = await ac.post("/auth/me/delete", json={"password": "testpassword"}, headers=user)
        assert r.status_code in (200, 204), r.text
        assert app.state.check_in_store.recent(uid) == []


class TestSetting:
    async def test_off_by_default_and_only_set_intervals(self, env):
        ac, app = env
        user = signed_in(app, "settings@example.com")
        key = "check_in_every_minutes"
        assert (await ac.get("/settings", headers=user)).json()["settings"][key] == 0
        r = await ac.put("/settings", json={key: 60}, headers=user)
        assert r.status_code == 200 and r.json()["settings"][key] == 60
        assert (await ac.put("/settings", json={key: 45}, headers=user)).status_code == 422
        r = await ac.put("/settings", json={key: 0}, headers=user)
        assert r.json()["settings"][key] == 0


# ── The snapshot and the store ──────────────────────────────────────────────

@pytest.fixture
def tl():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return CognitiveTimeline(engine)


class TestSnapshot:
    def test_no_reading_has_no_features(self, tl):
        agg = TelemetryAggregator(tl)
        agg.tick()
        snap = agg.label_snapshot()
        assert snap["active"] is False and snap["features"] is None

    def test_a_reading_has_the_estimators_inputs(self, tl):
        agg = TelemetryAggregator(tl)
        for i in range(10):
            agg.push_event(TelemetryEvent(source="browser", event_type="TAB_SWITCH",
                                          timestamp=time.time(),
                                          metadata={"toUrl": f"https://s{i}.example.org"}))
        agg.tick()
        snap = agg.label_snapshot()
        assert snap["active"] is True
        assert list(snap["features"]) == FEATURE_COLS
        assert snap["load_score"] == agg.current_state()["load_score"]


class TestStore:
    @pytest.fixture
    def store(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
        init_db(engine)
        return CheckInStore(engine)

    def test_training_rows_are_those_with_features(self, store):
        features = {c: 0.1 for c in FEATURE_COLS}
        store.add(1, 2, {"active": False, "features": features}, False, None, 10.0)
        reading = {"active": True, "load_score": 0.7, "context": "stuck",
                   "confidence": 0.9, "estimator": "ml", "features": features}
        store.add(1, 4, reading, True, "web", 20.0)
        store.add(2, 5, {**reading, "load_score": 0.9}, False, None, 30.0)
        rows = list(store.labelled())
        assert [(r.user_id, r.felt) for r in rows] == [(1, 4), (2, 5)]
        assert rows[0].features == features
        assert list(store.labelled(since=25.0))[0].user_id == 2

    def test_felt_on_the_load_scale(self):
        assert [felt_as_load(f) for f in range(1, 6)] == [0.0, 0.25, 0.5, 0.75, 1.0]

    def test_out_of_range_is_refused(self, store):
        with pytest.raises(ValueError):
            store.add(1, 9, {}, False, None, 1.0)


class TestMigration:
    def test_creates_the_table_and_can_run_twice_or_be_undone(self):
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext

        path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "011_check_ins.py"
        spec = importlib.util.spec_from_file_location("migration_011", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert (mod.revision, mod.down_revision) == ("011", "010")

        engine = create_engine("sqlite:///:memory:")

        def run(step):
            with engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):
                    step()

        run(mod.upgrade)
        run(mod.upgrade)
        assert "check_ins" in inspect(engine).get_table_names()
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO check_ins (user_id, created_at, felt) VALUES (1, 1.0, 3)"
            ))
            prompted = conn.execute(text("SELECT prompted FROM check_ins")).scalar()
            assert json.dumps(prompted) in ("0", "false")
        run(mod.downgrade)
        assert "check_ins" not in inspect(engine).get_table_names()
