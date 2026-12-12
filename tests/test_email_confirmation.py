"""
Email confirmation: a new account is emailed a link that confirms its address
(users.email_verified_at). The link is a signed token with a key of its own,
so it can't sign anyone in. Resetting the password through an emailed link
confirms the address too. Nothing is blocked while it's unconfirmed.
"""

from __future__ import annotations

import importlib.util
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jose import jwt
from sqlalchemy import create_engine, inspect, text

from engine.auth.email import NoMailer, Outbox, confirmation_email
from engine.auth.ratelimit import RateLimiter
from engine.auth.service import (
    _email_link_key,
    create_access_token,
    create_email_token,
    hash_password,
    resolve_token,
    user_for_email_token,
)
from engine.config import config
from engine.db.connection import init_db, metadata, users_table
from engine.db.erase import delete_account
from engine.db.sign_ins import SignInsDB
from engine.db.users import UsersDB

from .test_email import APP, Recorder

MIGRATION = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "007_user_email_verified.py"
)
INVALID = "Confirmation link is invalid or has expired."


def _db():
    engine = create_engine("sqlite:///:memory:")
    metadata.create_all(engine)
    return engine, UsersDB(engine)


def _token_from(email) -> str:
    return email.text.split("verify_token=")[1].split()[0]


# ── The store ───────────────────────────────────────────────────────────────

class TestStore:
    def test_keeps_the_first_time(self, monkeypatch):
        _, users = _db()
        user = users.create_user("a@uni.edu", "h")
        assert users.get_by_id(user.id).email_verified_at is None
        monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
        assert users.mark_email_verified(user.id) == 1_800_000_000.0
        monkeypatch.setattr(time, "time", lambda: 1_800_000_500.0)
        assert users.mark_email_verified(user.id) == 1_800_000_000.0
        assert users.get_by_email("a@uni.edu").email_verified_at == 1_800_000_000.0

    def test_an_unknown_account(self):
        _, users = _db()
        assert users.mark_email_verified(404) is None


class TestOlderDatabases:
    def _old(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE users (id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, "
                "email VARCHAR(255) NOT NULL UNIQUE, hashed_password TEXT NOT NULL, "
                "created_at FLOAT NOT NULL, onboarded_at FLOAT)"
            ))
            conn.execute(text(
                "INSERT INTO users (email, hashed_password, created_at) "
                "VALUES ('o@uni.edu', 'h', 1.0)"
            ))
        return engine

    def _columns(self, engine):
        return {c["name"] for c in inspect(engine).get_columns("users")}

    def _migration(self):
        spec = importlib.util.spec_from_file_location("migration_007", MIGRATION)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def _run(self, engine, step):
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext

        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                step()

    def test_startup_adds_the_column(self):
        engine = self._old()
        init_db(engine)
        assert UsersDB(engine).get_by_email("o@uni.edu").email_verified_at is None

    def test_the_migration_adds_it_and_can_run_twice_or_be_undone(self):
        engine, mod = self._old(), self._migration()
        assert (mod.revision, mod.down_revision) == ("007", "006")
        self._run(engine, mod.upgrade)
        self._run(engine, mod.upgrade)
        assert "email_verified_at" in self._columns(engine)
        self._run(engine, mod.downgrade)
        assert "email_verified_at" not in self._columns(engine)


# ── The link ────────────────────────────────────────────────────────────────

class TestLinkToken:
    def test_works_for_its_account(self):
        _, users = _db()
        user = users.create_user("a@uni.edu", "h")
        assert user_for_email_token(create_email_token(user), users).id == user.id

    def test_expires_after_a_day(self):
        _, users = _db()
        user = users.create_user("a@uni.edu", "h")
        old = datetime.now(timezone.utc) - timedelta(hours=25)
        token = jwt.encode(
            {"sub": str(user.id), "email": user.email, "iat": int(user.created_at),
             "exp": old + timedelta(hours=24)},
            _email_link_key(), algorithm="HS256",
        )
        assert user_for_email_token(token, users) is None

    def test_cant_sign_in_and_a_sign_in_token_cant_confirm(self):
        _, users = _db()
        user = users.create_user("a@uni.edu", "h")
        sign_ins = SignInsDB(users._engine)
        assert resolve_token(create_email_token(user), users, None, sign_ins) is None
        assert user_for_email_token(create_access_token(user.id, 1), users) is None
        assert user_for_email_token("not-a-token", users) is None

    def test_not_for_an_address_the_account_no_longer_has(self):
        engine, users = _db()
        user = users.create_user("a@uni.edu", "h")
        token = create_email_token(user)
        with engine.begin() as conn:
            conn.execute(users_table.update().values(email="new@uni.edu"))
        assert user_for_email_token(token, users) is None

    def test_not_for_a_deleted_account_or_a_later_one_with_its_id(self):
        engine, users = _db()
        user = users.create_user("a@uni.edu", "h")
        token = create_email_token(user)
        delete_account(engine, user.id)
        assert user_for_email_token(token, users) is None
        with engine.begin() as conn:                 # as if the id were given out again
            conn.execute(users_table.insert().values(
                id=user.id, email="a@uni.edu", hashed_password="h", created_at=time.time() + 5,
            ))
        assert user_for_email_token(token, users) is None


class TestEmail:
    def test_links_to_the_app_and_says_how_long(self):
        e = confirmation_email("sam@uni.edu", "tok", APP)
        assert e.subject == "Confirm your email for CLR"
        assert f"{APP}/?verify_token=tok" in e.text and "24 hours" in e.text
        assert f'href="{APP}/?verify_token=tok"' in e.html and "<img" not in e.html

    def test_escapes_the_address(self):
        assert "&lt;b&gt;" in confirmation_email("x<b>@uni.edu", "t", APP).html


# ── API ─────────────────────────────────────────────────────────────────────

async def _register(client, email):
    r = await client.post("/auth/register", json={"email": email, "password": "goodpassword1"})
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class TestApi:
    async def test_sign_up_sends_a_link_that_confirms(self, app, client):
        recorder = Recorder()
        app.state.outbox = Outbox(recorder, APP)
        me = await _register(client, "confirm-me@example.com")
        (sent,) = recorder.sent
        assert sent.to == "confirm-me@example.com"
        assert (await client.get("/auth/me", headers=me)).json()["email_verified_at"] is None

        r = await client.post("/auth/verify-email", json={"token": _token_from(sent)})
        assert r.status_code == 200 and r.json()["email"] == "confirm-me@example.com"
        when = r.json()["email_verified_at"]
        assert (await client.get("/auth/me", headers=me)).json()["email_verified_at"] == when
        again = await client.post("/auth/verify-email", json={"token": _token_from(sent)})
        assert again.status_code == 200 and again.json()["email_verified_at"] == when

    async def test_a_bad_link(self, client):
        r = await client.post("/auth/verify-email", json={"token": "nope"})
        assert r.status_code == 400 and r.json()["detail"] == INVALID
        assert (await client.post("/auth/verify-email", json={"token": ""})).status_code == 422

    async def test_sign_up_works_without_email(self, app, client):
        app.state.outbox = Outbox(NoMailer("not set up", False), APP)
        me = await _register(client, "no-mail@example.com")
        assert (await client.get("/auth/me", headers=me)).status_code == 200

    async def test_sending_a_new_link(self, app, client):
        recorder = Recorder()
        app.state.outbox = Outbox(recorder, APP)
        me = await _register(client, "resend-me@example.com")
        r = await client.post("/auth/me/verify-email/send", headers=me)
        assert r.status_code == 200 and r.json()["sent"] is True
        assert len(recorder.sent) == 2
        await client.post("/auth/verify-email", json={"token": _token_from(recorder.sent[1])})
        r = await client.post("/auth/me/verify-email/send", headers=me)
        assert r.json() == {"sent": False, "detail": "Your email is already confirmed."}
        assert len(recorder.sent) == 2

    async def test_sending_is_limited(self, app, client, monkeypatch):
        monkeypatch.setitem(app.state.rate_limiters, "verify_send_user", RateLimiter(2, 3600))
        app.state.outbox = Outbox(Recorder(), APP)
        me = await _register(client, "resend-limit@example.com")
        for _ in range(2):
            assert (await client.post("/auth/me/verify-email/send", headers=me)).status_code == 200
        r = await client.post("/auth/me/verify-email/send", headers=me)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1

    async def test_sending_says_when_email_isnt_set_up(self, app, client):
        app.state.outbox = Outbox(NoMailer("not set up", False), APP)
        me = await _register(client, "resend-off@example.com")
        r = await client.post("/auth/me/verify-email/send", headers=me)
        assert r.status_code == 503
        assert r.json()["detail"] == "Email isn't set up on this server yet."

    async def test_checking_links_is_limited(self, app, client, monkeypatch):
        monkeypatch.setitem(app.state.rate_limiters, "verify_ip", RateLimiter(2, 900))
        for _ in range(2):
            await client.post("/auth/verify-email", json={"token": "nope"})
        assert (await client.post("/auth/verify-email", json={"token": "nope"})).status_code == 429

    async def test_a_password_reset_confirms_the_address(self, app, client):
        users = app.state.users_db
        user = users.create_user("reset-confirms@example.com", hash_password("oldpassword1"))
        token = users.create_reset_token(user.id)
        r = await client.post(
            "/auth/reset-password", json={"token": token, "new_password": "newpassword1"},
        )
        assert r.status_code == 200
        assert users.get_by_id(user.id).email_verified_at is not None

    async def test_export_includes_it(self, app, client):
        app.state.outbox = Outbox(Recorder(), APP)
        me = await _register(client, "export-confirm@example.com")
        doc = (await client.get("/auth/me/export", headers=me)).json()
        assert "email_verified_at" in doc["account"] and doc["account"]["email_verified_at"] is None


def test_the_signing_key_is_not_the_sign_in_secret():
    assert _email_link_key() != config.jwt_secret


def test_link_lifetime_matches_the_email():
    from engine.auth import email, service
    assert service.EMAIL_LINK_HOURS == email.EMAIL_LINK_HOURS == 24
