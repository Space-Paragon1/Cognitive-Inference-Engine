"""
Onboarding finished is kept on the account (users.onboarded_at), so a student
who finished it on one device doesn't see it again on another.
"""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

from engine.db.connection import init_db, metadata
from engine.db.users import UsersDB

from .conftest import make_user_token

MIGRATION = Path(__file__).parent.parent / "alembic" / "versions" / "006_user_onboarded.py"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return UsersDB(engine)


def _old_users_table(engine):
    """The users table as it was before onboarded_at, with one account in it."""
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "email VARCHAR(255) NOT NULL UNIQUE, hashed_password TEXT NOT NULL, "
            "created_at FLOAT NOT NULL)"
        ))
        conn.execute(text(
            "INSERT INTO users (email, hashed_password, created_at) "
            "VALUES ('old@uni.edu', 'h', 1.0)"
        ))


def _columns(engine, table="users"):
    return {c["name"] for c in inspect(engine).get_columns(table)}


# ── Store ───────────────────────────────────────────────────────────────────

class TestStore:
    def test_a_new_account_has_not_finished_it(self, db):
        user = db.create_user("new@uni.edu", "h")
        assert user.onboarded_at is None
        assert db.get_by_id(user.id).onboarded_at is None

    def test_finishing_it_is_kept(self, db, monkeypatch):
        user = db.create_user("a@uni.edu", "h")
        monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
        assert db.mark_onboarded(user.id) == 1_800_000_000.0
        assert db.get_by_id(user.id).onboarded_at == 1_800_000_000.0
        assert db.get_by_email("a@uni.edu").onboarded_at == 1_800_000_000.0

    def test_finishing_it_again_keeps_the_first_time(self, db, monkeypatch):
        user = db.create_user("b@uni.edu", "h")
        monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
        db.mark_onboarded(user.id)
        monkeypatch.setattr(time, "time", lambda: 1_800_086_400.0)
        assert db.mark_onboarded(user.id) == 1_800_000_000.0

    def test_only_that_account(self, db):
        a = db.create_user("c@uni.edu", "h")
        b = db.create_user("d@uni.edu", "h")
        db.mark_onboarded(a.id)
        assert db.get_by_id(b.id).onboarded_at is None

    def test_an_unknown_account(self, db):
        assert db.mark_onboarded(999) is None


# ── Older databases ─────────────────────────────────────────────────────────

class TestOlderDatabases:
    def test_startup_adds_the_column_to_an_old_local_database(self):
        engine = create_engine("sqlite:///:memory:")
        _old_users_table(engine)
        init_db(engine)
        assert "onboarded_at" in _columns(engine)
        users = UsersDB(engine)
        old = users.get_by_email("old@uni.edu")
        assert old.created_at == 1.0 and old.onboarded_at is None
        assert users.mark_onboarded(old.id) is not None

    def _migration(self):
        spec = importlib.util.spec_from_file_location("migration_006", MIGRATION)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def _run(self, engine, step):
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                step()

    def test_the_migration_adds_the_column(self):
        engine = create_engine("sqlite:///:memory:")
        _old_users_table(engine)
        mod = self._migration()
        assert (mod.revision, mod.down_revision) == ("006", "005")
        self._run(engine, mod.upgrade)
        assert "onboarded_at" in _columns(engine)
        # Read the one column: later migrations add more that UsersDB expects.
        with engine.connect() as conn:
            row = conn.execute(text("SELECT onboarded_at FROM users WHERE email = 'old@uni.edu'"))
            assert row.scalar_one() is None

    def test_the_migration_is_safe_when_the_column_is_there(self):
        engine = create_engine("sqlite:///:memory:")
        metadata.create_all(engine)
        self._run(engine, self._migration().upgrade)
        assert "onboarded_at" in _columns(engine)

    def test_the_migration_can_be_undone(self):
        engine = create_engine("sqlite:///:memory:")
        _old_users_table(engine)
        mod = self._migration()
        self._run(engine, mod.upgrade)
        self._run(engine, mod.downgrade)
        assert "onboarded_at" not in _columns(engine)


# ── API ─────────────────────────────────────────────────────────────────────

class TestApi:
    async def test_finished_on_one_device_is_finished_on_all(self, app, client):
        token = make_user_token(app, "onboard@example.com")
        phone = {"Authorization": f"Bearer {token}"}
        laptop = {"Authorization": f"Bearer {token}"}

        r = await client.get("/auth/me", headers=phone)
        assert r.status_code == 200 and r.json()["onboarded_at"] is None

        before = time.time()
        r = await client.post("/auth/me/onboarded", headers=phone)
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == "onboard@example.com"
        assert before - 1 <= body["onboarded_at"] <= time.time() + 1

        r = await client.get("/auth/me", headers=laptop)
        assert r.json()["onboarded_at"] == body["onboarded_at"]

    async def test_finishing_it_again_keeps_the_first_time(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'onboard-twice@example.com')}"}
        first = (await client.post("/auth/me/onboarded", headers=me)).json()["onboarded_at"]
        again = (await client.post("/auth/me/onboarded", headers=me)).json()["onboarded_at"]
        assert again == first

    async def test_another_account_is_not_changed(self, app, client):
        a = {"Authorization": f"Bearer {make_user_token(app, 'onboard-a@example.com')}"}
        b = {"Authorization": f"Bearer {make_user_token(app, 'onboard-b@example.com')}"}
        await client.post("/auth/me/onboarded", headers=a)
        assert (await client.get("/auth/me", headers=b)).json()["onboarded_at"] is None

    async def test_needs_a_signed_in_student(self, client):
        r = await client.post("/auth/me/onboarded", headers={"Authorization": ""})
        assert r.status_code == 401

    async def test_a_paired_device_cannot_set_it(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'onboard-device@example.com')}"}
        code = (await client.post("/devices/pairing-code", headers=me)).json()["code"]
        claim = {"code": code, "name": "Mac", "kind": "desktop"}
        r = await client.post("/devices/claim", json=claim)
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        r = await client.post("/auth/me/onboarded", headers=device)
        assert r.status_code == 403
        assert (await client.get("/auth/me", headers=me)).json()["onboarded_at"] is None
