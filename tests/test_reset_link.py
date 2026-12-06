"""
The reset-password form shows which account a link is for:
POST /auth/reset-password/check answers with the account's email and when the
link stops working, without using the link up.
"""

from __future__ import annotations

import time

import pytest

from engine.auth.ratelimit import RateLimiter

from .conftest import make_user_token

INVALID = "Reset link is invalid or has expired."


def _link(app, email: str, ttl: int = 3600) -> str:
    make_user_token(app, email)
    users = app.state.users_db
    return users.create_reset_token(users.get_by_email(email).id, ttl_seconds=ttl)


async def _check(client, token):
    return await client.post("/auth/reset-password/check", json={"token": token}, headers={})


class TestCheck:
    async def test_says_which_account_and_until_when(self, app, client):
        before = time.time()
        token = _link(app, "Reset.Check@Example.com")
        r = await _check(client, token)
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == "reset.check@example.com"
        assert before + 3599 <= body["expires_at"] <= time.time() + 3601

    async def test_needs_no_sign_in(self, app, client):
        token = _link(app, "reset-anon@example.com")
        r = await client.post(
            "/auth/reset-password/check", json={"token": token}, headers={"Authorization": ""}
        )
        assert r.status_code == 200

    async def test_the_link_still_works_afterwards(self, app, client):
        token = _link(app, "reset-after@example.com")
        assert (await _check(client, token)).status_code == 200
        r = await client.post(
            "/auth/reset-password", json={"token": token, "new_password": "brandnew123"}
        )
        assert r.status_code == 200 and "access_token" in r.json()

    async def test_a_used_link(self, app, client):
        token = _link(app, "reset-used@example.com")
        body = {"token": token, "new_password": "brandnew123"}
        assert (await client.post("/auth/reset-password", json=body)).status_code == 200
        r = await _check(client, token)
        assert r.status_code == 400 and r.json()["detail"] == INVALID

    async def test_an_expired_link(self, app, client):
        token = _link(app, "reset-expired@example.com", ttl=-1)
        r = await _check(client, token)
        assert r.status_code == 400 and r.json()["detail"] == INVALID

    async def test_an_older_link_after_a_newer_one(self, app, client):
        old = _link(app, "reset-twice@example.com")
        new = _link(app, "reset-twice@example.com")
        assert (await _check(client, old)).status_code == 400
        assert (await _check(client, new)).json()["email"] == "reset-twice@example.com"

    async def test_an_unknown_link_gives_nothing_away(self, client):
        r = await _check(client, "0" * 64)
        assert r.status_code == 400 and r.json() == {"detail": INVALID}

    @pytest.mark.parametrize("token", ["", "x" * 257])
    async def test_a_malformed_link(self, client, token):
        assert (await _check(client, token)).status_code == 422


class TestRateLimit:
    async def test_checking_and_resetting_are_limited(self, app, client, monkeypatch):
        monkeypatch.setitem(app.state.rate_limiters, "reset_ip", RateLimiter(3, 60))
        token = _link(app, "reset-limit@example.com")
        for _ in range(2):
            assert (await _check(client, token)).status_code == 200
        r = await client.post(
            "/auth/reset-password", json={"token": token, "new_password": "brandnew123"}
        )
        assert r.status_code == 200
        r = await _check(client, token)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
