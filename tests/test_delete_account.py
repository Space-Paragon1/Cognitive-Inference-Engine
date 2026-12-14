"""
"Delete my data and account": POST /auth/me/delete removes the account and
everything CLR stores about it, needs the password again, and leaves every
other student alone. Its devices, tokens and open sockets stop working.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from starlette.websockets import WebSocketDisconnect

from engine.api.app import create_app
from engine.api.routers import state as state_router
from engine.auth import router as auth_router
from engine.auth.ratelimit import RateLimiter
from engine.auth.service import create_access_token, resolve_token
from engine.db.connection import init_db, metadata, users_table
from engine.db.erase import USER_TABLES, delete_account
from engine.db.users import UsersDB
from engine.runtime import AccountClosed

from .conftest import make_user_token
from .test_export import _fill

PASSWORD = "testpassword"           # what make_user_token gives every account


def _count(db, table, user_id):
    column = table.c.id if table is users_table else table.c.user_id
    with db.connect() as conn:
        return conn.execute(
            select(func.count()).select_from(table).where(column == user_id)
        ).scalar_one()


def _everything(db, user_id):
    return {t.name: _count(db, t, user_id) for t in (*USER_TABLES, users_table)}


# ── The store ───────────────────────────────────────────────────────────────

class TestErase:
    def test_every_table_with_a_students_rows_is_covered(self):
        owned = {t.name for t in metadata.tables.values() if "user_id" in t.c}
        assert owned == {t.name for t in USER_TABLES}

    def test_removes_everything_and_says_how_much(self):
        db = create_engine("sqlite:///:memory:")
        metadata.create_all(db)
        users = UsersDB(db)
        me = users.create_user("me@uni.edu", "h")
        users.create_reset_token(me.id)
        _fill(db, me.id, "mine")
        removed = delete_account(db, me.id)
        assert removed["users"] == 1 and removed["timeline"] == 4 and removed["tasks"] == 2
        assert removed["password_reset_tokens"] == 1
        assert set(_everything(db, me.id).values()) == {0}

    def test_other_students_keep_theirs(self):
        db = create_engine("sqlite:///:memory:")
        metadata.create_all(db)
        users = UsersDB(db)
        me, other = users.create_user("a@uni.edu", "h"), users.create_user("b@uni.edu", "h")
        _fill(db, me.id, "mine")
        _fill(db, other.id, "theirs")
        before = _everything(db, other.id)
        delete_account(db, me.id)
        assert _everything(db, other.id) == before
        assert users.get_by_email("b@uni.edu") is not None


# ── API ─────────────────────────────────────────────────────────────────────

async def _delete(client, headers, password=PASSWORD):
    return await client.post("/auth/me/delete", headers=headers, json={"password": password})


class TestApi:
    async def test_deletes_the_account_and_its_data(self, app, client):
        token = make_user_token(app, "delete-me@example.com")
        me = {"Authorization": f"Bearer {token}"}
        uid = app.state.users_db.get_by_email("delete-me@example.com").id
        _fill(app.state.db_engine, uid, "gone")
        await client.post("/actions/tasks", headers=me, json={
            "id": "t-api", "title": "Read", "difficulty": "easy", "estimated_minutes": 10,
        })

        r = await _delete(client, me)
        assert r.status_code == 200
        assert r.json()["deleted"] is True and r.json()["removed"]["users"] == 1
        assert set(_everything(app.state.db_engine, uid).values()) == {0}

        assert (await client.get("/auth/me", headers=me)).status_code == 401
        assert (await client.get("/state", headers=me)).status_code == 401
        login = {"email": "delete-me@example.com", "password": PASSWORD}
        assert (await client.post("/auth/login", json=login)).status_code == 401

    async def test_needs_the_password(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'delete-pw@example.com')}"}
        uid = app.state.users_db.get_by_email("delete-pw@example.com").id
        _fill(app.state.db_engine, uid, "kept")
        before = _everything(app.state.db_engine, uid)
        r = await _delete(client, me, password="not-it-at-all")
        assert r.status_code == 403 and r.json()["detail"] == "Password is incorrect"
        assert _everything(app.state.db_engine, uid) == before
        assert (await client.get("/auth/me", headers=me)).status_code == 200
        assert (await client.post("/auth/me/delete", headers=me, json={})).status_code == 422

    async def test_tries_are_limited(self, app, client, monkeypatch):
        monkeypatch.setitem(app.state.rate_limiters, "delete_user", RateLimiter(2, 900))
        me = {"Authorization": f"Bearer {make_user_token(app, 'delete-limit@example.com')}"}
        for _ in range(2):
            assert (await _delete(client, me, password="wrong-guess")).status_code == 403
        r = await _delete(client, me)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        assert (await client.get("/auth/me", headers=me)).status_code == 200

    async def test_its_paired_devices_stop_working(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'delete-dev@example.com')}"}
        code = (await client.post("/devices/pairing-code", headers=me)).json()["code"]
        claim = {"code": code, "name": "Mac", "kind": "desktop"}
        r = await client.post("/devices/claim", json=claim)
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        assert (await client.get("/state", headers=device)).status_code == 200
        # A device can't delete the account itself.
        assert (await _delete(client, device)).status_code == 403
        assert (await _delete(client, me)).status_code == 200
        assert (await client.get("/state", headers=device)).status_code == 401
        r = await client.post("/telemetry/batch", headers=device, json=[
            {"source": "browser", "type": "TAB_SWITCH", "data": {"toUrl": "https://a.com"}},
        ])
        assert r.status_code == 401

    async def test_the_email_can_sign_up_again_from_scratch(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'delete-again@example.com')}"}
        old_id = app.state.users_db.get_by_email("delete-again@example.com").id
        _fill(app.state.db_engine, old_id, "before")
        assert (await _delete(client, me)).status_code == 200
        r = await client.post("/auth/register", json={
            "email": "delete-again@example.com", "password": "brandnew123",
        })
        assert r.status_code == 201
        fresh = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert (await client.get("/auth/me", headers=fresh)).json()["id"] > old_id
        doc = (await client.get("/auth/me/export", headers=fresh)).json()
        assert doc["tasks"] == [] and doc["timeline"] == []
        # The deleted account's token doesn't open the new one.
        assert (await client.get("/auth/me", headers=me)).status_code == 401

    async def test_a_failure_removes_nothing(self, app, client, monkeypatch):
        me = {"Authorization": f"Bearer {make_user_token(app, 'delete-fail@example.com')}"}
        uid = app.state.users_db.get_by_email("delete-fail@example.com").id

        def broken(engine, user_id):
            raise RuntimeError("database down")

        monkeypatch.setattr(auth_router, "delete_account", broken)
        # The engine answers 500 (and counts the error, engine/api/errors.py).
        assert (await _delete(client, me)).status_code == 500
        assert app.state.users_db.get_by_id(uid) is not None
        assert app.state.engines.get(uid).user_id == uid      # not left closed
        assert (await client.get("/state", headers=me)).status_code == 200


# ── Ids are never given out again ───────────────────────────────────────────

class TestIds:
    def _db(self, tmp_path):
        return create_engine(f"sqlite:///{tmp_path / 'clr.db'}")

    def test_the_newest_accounts_id_is_not_reused(self, tmp_path):
        db = self._db(tmp_path)
        init_db(db)
        users = UsersDB(db)
        users.create_user("a@uni.edu", "h")
        last = users.create_user("b@uni.edu", "h")
        delete_account(db, last.id)
        assert users.create_user("c@uni.edu", "h").id == last.id + 1

    def test_an_old_local_database_is_upgraded_with_its_accounts(self, tmp_path):
        db = self._db(tmp_path)
        with db.begin() as conn:
            conn.execute(text(
                "CREATE TABLE users (id INTEGER NOT NULL PRIMARY KEY, email VARCHAR(255) "
                "NOT NULL UNIQUE, hashed_password TEXT NOT NULL, created_at FLOAT NOT NULL)"
            ))
            conn.execute(text(
                "INSERT INTO users (id, email, hashed_password, created_at) "
                "VALUES (1, 'a@uni.edu', 'h1', 1.0), (2, 'b@uni.edu', 'h2', 2.0)"
            ))
        init_db(db)
        init_db(db)                                    # a second start changes nothing
        users = UsersDB(db)
        assert [(u.id, u.email, u.hashed_password) for u in (
            users.get_by_id(1), users.get_by_id(2)
        )] == [(1, "a@uni.edu", "h1"), (2, "b@uni.edu", "h2")]
        delete_account(db, 2)
        assert users.create_user("c@uni.edu", "h").id == 3
        with pytest.raises(IntegrityError):
            users.create_user("a@uni.edu", "h")         # email still unique

    def test_a_token_from_before_the_account_existed_is_refused(self, app):
        users = app.state.users_db
        me = users.create_user("ids-token@example.com", "h")
        sign_ins = app.state.sign_ins_db
        token = create_access_token(me.id, sign_ins.create(me.id, "Test").sign_in.id)
        assert resolve_token(token, users, app.state.devices_db, sign_ins).user.id == me.id
        with app.state.db_engine.begin() as conn:      # as if the id were given out later
            conn.execute(users_table.update().where(users_table.c.id == me.id)
                         .values(created_at=time.time() + 5))
        assert resolve_token(token, users, app.state.devices_db, sign_ins) is None


# ── The running engine ──────────────────────────────────────────────────────

class TestRunningEngine:
    def test_the_registry_never_makes_its_engine_again(self, app):
        registry = app.state.engines
        registry.get(987_654)
        registry.drop(987_654)
        assert registry.peek(987_654) is None
        with pytest.raises(AccountClosed):
            registry.get(987_654)

    def test_an_open_socket_is_closed(self, monkeypatch):
        monkeypatch.setattr(state_router, "_WS_PUSH_INTERVAL_S", 0.05)
        app = create_app()
        with TestClient(app) as tc:
            token = make_user_token(app, "delete-ws@example.com")
            with tc.websocket_connect("/state/ws") as ws:
                ws.send_json({"type": "auth", "token": token})
                assert "load_score" in ws.receive_json()
                r = tc.post(
                    "/auth/me/delete", headers={"Authorization": f"Bearer {token}"},
                    json={"password": PASSWORD},
                )
                assert r.status_code == 200
                with pytest.raises(WebSocketDisconnect) as exc:
                    for _ in range(100):
                        ws.receive_json()
            assert exc.value.code == 4001
