"""
Sign-ins: short-lived access tokens renewed with a refresh token that changes
each time, the list of places a student is signed in, signing out of one or of
all the others, and what ends a sign-in (signing out, a password reset, a copied
refresh token, 30 days unused, deleting the account).
"""

from __future__ import annotations

import importlib.util
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from starlette.websockets import WebSocketDisconnect

from engine.api.app import create_app
from engine.api.routers import state as state_router
from engine.auth.labels import sign_in_label
from engine.config import config
from engine.db import sign_ins as sign_ins_mod
from engine.db.connection import metadata, sign_ins_table
from engine.db.erase import delete_account
from engine.db.export import export_head
from engine.db.sign_ins import REUSE_GRACE_S, SignInsDB


def _claims(token: str) -> dict:
    """A token's claims, without checking it (the tests read what the engine wrote)."""
    return jwt.decode(token, options={"verify_signature": False})


MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "008_sign_ins.py"
PASSWORD = "goodpassword1"
T0 = 1_800_000_000.0
DAY = 86400.0


def _store():
    engine = create_engine("sqlite:///:memory:")
    metadata.create_all(engine)
    return SignInsDB(engine)


def _bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _sign_up(http, email, **extra) -> dict:
    r = await http.post("/auth/register", json={"email": email, "password": PASSWORD, **extra})
    assert r.status_code == 201
    return r.json()


async def _sign_in(http, email, headers=None, **extra) -> dict:
    r = await http.post(
        "/auth/login", json={"email": email, "password": PASSWORD, **extra}, headers=headers or {}
    )
    assert r.status_code == 200
    return r.json()


async def _me(http, tokens) -> int:
    return (await http.get("/auth/me", headers=_bearer(tokens))).status_code


# ── The store ───────────────────────────────────────────────────────────────

class TestStore:
    def test_renewing_changes_the_token(self):
        store = _store()
        first = store.create(7, "Chrome on macOS", now=T0)
        second = store.renew(first.refresh_token, now=T0 + 60)
        assert second.refresh_token != first.refresh_token
        assert second.sign_in.id == first.sign_in.id and second.sign_in.user_id == 7
        assert store.list_for(7, now=T0 + 60)[0].last_used_at == T0 + 60
        assert store.renew(second.refresh_token, now=T0 + 120) is not None

    def test_the_replaced_token_works_briefly_then_ends_the_sign_in(self):
        store = _store()
        first = store.create(7, "Chrome on macOS", now=T0)
        second = store.renew(first.refresh_token, now=T0)
        # Two tabs refreshing at once: the other one still gets in.
        assert store.renew(first.refresh_token, now=T0 + REUSE_GRACE_S - 1) is not None
        # Later, the old token can only be a copy: the sign-in ends for everyone.
        assert store.renew(first.refresh_token, now=T0 + REUSE_GRACE_S + 1) is None
        assert store.list_for(7, now=T0) == []
        assert store.renew(second.refresh_token, now=T0 + REUSE_GRACE_S + 2) is None

    def test_ends_after_the_days_unused_and_each_use_extends_it(self):
        store = _store()
        first = store.create(7, "Firefox on Windows", now=T0)
        later = store.renew(first.refresh_token, now=T0 + 20 * DAY)
        assert store.is_active(later.sign_in.id, 7, now=T0 + 45 * DAY)
        assert store.renew(later.refresh_token, now=T0 + 51 * DAY) is None
        assert not store.is_active(later.sign_in.id, 7, now=T0 + 51 * DAY)
        assert store.list_for(7, now=T0 + 51 * DAY) == []

    def test_unknown_tokens_dont_work(self):
        store = _store()
        store.create(7, "x", now=T0)
        assert store.renew("clr_rt_made-up", now=T0) is None
        assert store.end_by_token("clr_rt_made-up") is None

    def test_signing_out(self):
        store = _store()
        a = store.create(7, "a", now=T0)
        b = store.create(7, "b", now=T0 + 1)
        c = store.create(7, "c", now=T0 + 2)
        other = store.create(8, "theirs", now=T0)
        assert store.end_by_token(a.refresh_token) == 7
        assert not store.is_active(a.sign_in.id, 7, now=T0)
        assert not store.end(7, other.sign_in.id)          # not theirs
        assert store.end_all(7, keep=c.sign_in.id) == 1
        assert [s.id for s in store.list_for(7, now=T0)] == [c.sign_in.id]
        assert not store.is_active(b.sign_in.id, 7, now=T0)
        assert store.is_active(other.sign_in.id, 8, now=T0)

    def test_most_recently_used_first_and_ended_ones_tidied_away(self):
        store = _store()
        old = store.create(7, "old", now=T0)
        store.create(7, "new", now=T0 + 10)
        store.renew(old.refresh_token, now=T0 + 20)
        assert [s.label for s in store.list_for(7, now=T0 + 30)] == ["old", "new"]
        store.create(9, "much later", now=T0 + 100 * DAY)
        with store._engine.connect() as conn:
            assert conn.execute(sign_ins_table.select()).fetchall()[0].label == "much later"

    def test_ids_are_never_given_out_again(self):
        store = _store()
        first = store.create(7, "x", now=T0)
        store.end(7, first.sign_in.id)
        assert store.create(7, "y", now=T0).sign_in.id == first.sign_in.id + 1

    def test_a_token_older_than_its_sign_in_is_refused(self):
        store = _store()
        made = store.create(7, "x", now=T0)
        assert store.is_active(made.sign_in.id, 7, now=T0, issued_at=int(T0))
        assert not store.is_active(made.sign_in.id, 7, now=T0, issued_at=int(T0) - 5)

    def test_only_hashes_are_kept(self):
        store = _store()
        made = store.create(7, "x", now=T0)
        with store._engine.connect() as conn:
            row = conn.execute(sign_ins_table.select()).mappings().one()
        assert made.refresh_token.startswith("clr_rt_")
        assert made.refresh_token not in str(dict(row))


class TestLabels:
    @pytest.mark.parametrize("ua, client, label", [
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/131.0 Safari/537.36", None, "Chrome on macOS"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/131.0 Safari/537.36 Edg/131.0", None, "Edge on Windows"),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
         "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1", None, "Safari on iPhone"),
        ("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0", None,
         "Firefox on Linux"),
        ("Mozilla/5.0 (Linux; Android 15; wv) Chrome/131.0 Mobile", "android",
         "CLR app on Android"),
        ("python-httpx/0.28", None, "Unknown device"),
        (None, None, "Unknown device"),
    ])
    def test_names(self, ua, client, label):
        assert sign_in_label(ua, client) == label


class TestMigration:
    def test_creates_the_table_and_can_run_twice_or_be_undone(self):
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext

        spec = importlib.util.spec_from_file_location("migration_008", MIGRATION)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert (mod.revision, mod.down_revision) == ("008", "007")
        engine = create_engine("sqlite:///:memory:")

        def run(step):
            with engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):
                    step()

        run(mod.upgrade)
        run(mod.upgrade)
        columns = {c["name"] for c in inspect(engine).get_columns("sign_ins")}
        assert columns == {c.name for c in sign_ins_table.columns}
        run(mod.downgrade)
        assert "sign_ins" not in inspect(engine).get_table_names()


# ── API ─────────────────────────────────────────────────────────────────────

class TestTokens:
    async def test_signing_in_gives_a_short_lived_token_and_a_refresh_token(self, client):
        tokens = await _sign_up(client, "si-tokens@example.com")
        assert tokens["expires_in"] == config.access_token_minutes * 60 == 900
        assert tokens["refresh_token"].startswith("clr_rt_")
        assert await _me(client, tokens) == 200
        claims = _claims(tokens["access_token"])
        assert claims["exp"] - claims["iat"] == 900 and isinstance(claims["sid"], int)

    async def test_refreshing(self, client):
        first = await _sign_up(client, "si-refresh@example.com")
        r = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
        assert r.status_code == 200
        second = r.json()
        assert second["refresh_token"] != first["refresh_token"]
        assert await _me(client, second) == 200
        # The refreshed token belongs to the same sign-in.
        sid = _claims(first["access_token"])["sid"]
        assert _claims(second["access_token"])["sid"] == sid

    async def test_a_copied_refresh_token_ends_the_sign_in(self, client, monkeypatch):
        first = await _sign_up(client, "si-copied@example.com")
        r = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
        second = r.json()
        monkeypatch.setattr(sign_ins_mod, "REUSE_GRACE_S", -1.0)
        r = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
        assert r.status_code == 401
        assert await _me(client, second) == 401
        r = await client.post("/auth/refresh", json={"refresh_token": second["refresh_token"]})
        assert r.status_code == 401 and "Sign in again" in r.json()["detail"]

    async def test_an_expired_access_token_is_refused(self, client):
        tokens = await _sign_up(client, "si-expired@example.com")
        claims = _claims(tokens["access_token"])
        old = datetime.now(timezone.utc) - timedelta(minutes=1)
        stale = jwt.encode({**claims, "exp": old}, config.jwt_secret, algorithm="HS256")
        assert await _me(client, {"access_token": stale}) == 401

    async def test_tokens_from_before_sign_ins_are_refused(self, client):
        tokens = await _sign_up(client, "si-legacy@example.com")
        claims = _claims(tokens["access_token"])
        legacy = jwt.encode(
            {"sub": claims["sub"], "iat": claims["iat"],
             "exp": datetime.now(timezone.utc) + timedelta(days=7)},
            config.jwt_secret, algorithm="HS256",
        )
        assert await _me(client, {"access_token": legacy}) == 401

    async def test_a_refresh_token_cant_be_used_as_an_access_token(self, client):
        tokens = await _sign_up(client, "si-swap@example.com")
        assert await _me(client, {"access_token": tokens["refresh_token"]}) == 401


class TestSigningOut:
    async def test_signing_out_here(self, client):
        tokens = await _sign_up(client, "si-logout@example.com")
        r = await client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        assert await _me(client, tokens) == 401
        r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401
        again = await client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})
        assert again.status_code == 200

    async def test_the_list_of_sign_ins(self, client):
        android = await _sign_up(client, "si-list@example.com", client="android")
        chrome_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
        chrome = await _sign_in(client, "si-list@example.com", headers={"User-Agent": chrome_ua})
        r = await client.get("/auth/me/sign-ins", headers=_bearer(chrome))
        assert r.status_code == 200
        listed = r.json()["sign_ins"]
        assert [(s["label"], s["current"]) for s in listed] == [
            ("Chrome on Windows", True), ("CLR app on Android", False),
        ]
        mine = (await client.get("/auth/me/sign-ins", headers=_bearer(android))).json()
        assert [s["current"] for s in mine["sign_ins"]] == [False, True]

    async def test_signing_out_of_one_place(self, client):
        phone = await _sign_up(client, "si-one@example.com", client="android")
        laptop = await _sign_in(client, "si-one@example.com")
        listed = (await client.get("/auth/me/sign-ins", headers=_bearer(laptop))).json()
        phone_id = next(s["id"] for s in listed["sign_ins"] if not s["current"])
        r = await client.delete(f"/auth/me/sign-ins/{phone_id}", headers=_bearer(laptop))
        assert r.status_code == 200
        assert await _me(client, phone) == 401 and await _me(client, laptop) == 200
        again = await client.delete(f"/auth/me/sign-ins/{phone_id}", headers=_bearer(laptop))
        assert again.status_code == 404

    async def test_cant_sign_someone_else_out(self, client):
        theirs = await _sign_up(client, "si-victim@example.com")
        mine = await _sign_up(client, "si-attacker@example.com")
        their_id = _claims(theirs["access_token"])["sid"]
        r = await client.delete(f"/auth/me/sign-ins/{their_id}", headers=_bearer(mine))
        assert r.status_code == 404 and await _me(client, theirs) == 200

    async def test_signing_out_of_all_other_devices(self, client):
        a = await _sign_up(client, "si-others@example.com")
        b = await _sign_in(client, "si-others@example.com")
        here = await _sign_in(client, "si-others@example.com")
        r = await client.post("/auth/me/sign-ins/end-others", headers=_bearer(here))
        assert r.status_code == 200 and r.json()["signed_out"] == 2
        assert [await _me(client, t) for t in (a, b, here)] == [401, 401, 200]
        listed = (await client.get("/auth/me/sign-ins", headers=_bearer(here))).json()
        assert [s["current"] for s in listed["sign_ins"]] == [True]

    async def test_a_device_token_cant_list_or_end_sign_ins(self, client):
        r = await client.get("/auth/me/sign-ins", headers={"Authorization": "Bearer clr_dev_x"})
        assert r.status_code == 403

    async def test_a_password_reset_signs_out_everywhere(self, app, client):
        old = await _sign_up(client, "si-reset-all@example.com")
        users = app.state.users_db
        token = users.create_reset_token(users.get_by_email("si-reset-all@example.com").id)
        r = await client.post(
            "/auth/reset-password", json={"token": token, "new_password": "anotherpass1"}
        )
        assert r.status_code == 200
        assert await _me(client, old) == 401 and await _me(client, r.json()) == 200

    async def test_deleting_the_account_removes_its_sign_ins(self, app, client):
        tokens = await _sign_up(client, "si-gone@example.com")
        user_id = int(_claims(tokens["access_token"])["sub"])
        removed = delete_account(app.state.db_engine, user_id)
        assert removed["sign_ins"] == 1
        r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401

    async def test_the_export_lists_them_without_tokens(self, app, client):
        tokens = await _sign_up(client, "si-export@example.com", client="ios")
        user = app.state.users_db.get_by_email("si-export@example.com")
        head = export_head(app.state.db_engine, user, time.time())
        (listed,) = head["sign_ins"]
        assert listed["label"] == "CLR app on iPhone or iPad"
        assert set(listed) == {"label", "created_at", "last_used_at", "expires_at"}
        assert tokens["refresh_token"] not in str(head)


# ── The live stream ─────────────────────────────────────────────────────────

def test_the_live_stream_closes_once_its_sign_in_ends(monkeypatch):
    monkeypatch.setattr(state_router, "_WS_SIGN_IN_CHECK_S", 0.0)
    monkeypatch.setattr(state_router, "_WS_PUSH_INTERVAL_S", 0.01)
    app = create_app()
    with TestClient(app) as tc:
        r = tc.post("/auth/register", json={"email": "si-ws-out@example.com", "password": PASSWORD})
        tokens = r.json()
        with tc.websocket_connect("/state/ws") as ws:
            ws.send_json({"type": "auth", "token": tokens["access_token"]})
            assert "load_score" in ws.receive_json()
            tc.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})
            with pytest.raises(WebSocketDisconnect) as exc:
                for _ in range(200):
                    ws.receive_json()
        assert exc.value.code == 4001
