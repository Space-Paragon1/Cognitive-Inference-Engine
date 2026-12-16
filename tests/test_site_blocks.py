"""
Long site blocks: sites blocked for days or months, focus session or not. Only
the signed-in student starts, changes or ends one; the browser extension reads it.
"""

from __future__ import annotations

import time

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from engine.db.erase import delete_account
from engine.db.export import export_head

from .conftest import make_user_token

DAY = 24 * 60 * 60


@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, app


def signed_in(app, email: str) -> dict:
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


def device(app, email: str) -> dict:
    make_user_token(app, email)
    uid = app.state.users_db.get_by_email(email).id
    code, _ = app.state.devices_db.create_pairing_code(uid)
    _, token = app.state.devices_db.claim_pairing_code(code, "Chrome", "browser")
    return {"Authorization": f"Bearer {token}"}


class TestSiteBlock:
    async def test_none_at_first(self, env):
        ac, app = env
        res = await ac.get("/actions/site-block", headers=signed_in(app, "none@example.com"))
        assert res.json() == {"active": False, "sites": [], "started_at": None, "until": None}

    async def test_block_for_three_months(self, env):
        ac, app = env
        me = signed_in(app, "months@example.com")
        until = time.time() + 90 * DAY
        res = await ac.put(
            "/actions/site-block",
            json={
                "sites": ["https://www.Instagram.com/explore", "tiktok.com", "instagram.com"],
                "until": until,
            },
            headers=me,
        )
        assert res.status_code == 200
        block = res.json()
        assert block["active"] is True
        assert block["sites"] == ["instagram.com", "tiktok.com"]  # hosts, once each
        assert block["until"] == until
        assert abs(block["started_at"] - time.time()) < 5
        assert (await ac.get("/actions/site-block", headers=me)).json() == block

    async def test_the_focus_state_carries_it_with_no_session(self, env):
        ac, app = env
        me = signed_in(app, "carried@example.com")
        until = time.time() + 7 * DAY
        await ac.put(
            "/actions/site-block", json={"sites": ["reddit.com"], "until": until}, headers=me
        )
        focus = (await ac.get("/actions/focus", headers=me)).json()
        assert focus["active"] is False
        assert focus["site_block"]["sites"] == ["reddit.com"]
        assert focus["site_block"]["until"] == until

    async def test_changing_it_keeps_its_start(self, env):
        ac, app = env
        me = signed_in(app, "longer@example.com")
        first = (
            await ac.put(
                "/actions/site-block",
                json={"sites": ["x.com"], "until": time.time() + DAY},
                headers=me,
            )
        ).json()
        later = time.time() + 30 * DAY
        second = (
            await ac.put(
                "/actions/site-block",
                json={"sites": ["x.com", "youtube.com"], "until": later},
                headers=me,
            )
        ).json()
        assert second["started_at"] == first["started_at"]
        assert second["until"] == later
        assert second["sites"] == ["x.com", "youtube.com"]

    async def test_ending_it_early(self, env):
        ac, app = env
        me = signed_in(app, "early@example.com")
        await ac.put(
            "/actions/site-block", json={"sites": ["x.com"], "until": time.time() + DAY}, headers=me
        )
        res = await ac.delete("/actions/site-block", headers=me)
        assert res.status_code == 200 and res.json()["active"] is False
        assert (await ac.get("/actions/focus", headers=me)).json()["site_block"] is None

    async def test_it_ends_by_itself(self, env):
        ac, app = env
        me = signed_in(app, "expires@example.com")
        uid = app.state.users_db.get_by_email("expires@example.com").id
        app.state.site_block_store.set(uid, ["x.com"], until=time.time() - 1)
        assert (await ac.get("/actions/site-block", headers=me)).json()["active"] is False

    async def test_lengths_and_sites_are_checked(self, env):
        ac, app = env
        me = signed_in(app, "checked@example.com")
        now = time.time()
        for body in (
            {"sites": ["x.com"], "until": now + 60},  # under an hour
            {"sites": ["x.com"], "until": now + 400 * DAY},  # over 366 days
            {"sites": ["x.com"], "until": now - DAY},  # in the past
            {"sites": [], "until": now + DAY},  # nothing to block
            {"sites": ["not a site"], "until": now + DAY},
            {"sites": [f"s{i}.com" for i in range(51)], "until": now + DAY},
        ):
            res = await ac.put("/actions/site-block", json=body, headers=me)
            assert res.status_code == 422, body
        res = await ac.put(
            "/actions/site-block",
            json={"sites": ["x.com"], "until": now + 366 * DAY - 5},
            headers=me,
        )
        assert res.status_code == 200

    async def test_a_device_reads_it_but_cant_change_or_end_it(self, env):
        ac, app = env
        email = "device-block@example.com"
        ext = device(app, email)
        me = signed_in(app, email)
        until = time.time() + 14 * DAY
        await ac.put("/actions/site-block", json={"sites": ["x.com"], "until": until}, headers=me)

        assert (await ac.get("/actions/site-block", headers=ext)).json()["until"] == until
        assert (await ac.get("/actions/focus", headers=ext)).json()["site_block"]["until"] == until
        assert (await ac.delete("/actions/site-block", headers=ext)).status_code == 403
        res = await ac.put(
            "/actions/site-block",
            json={"sites": ["x.com"], "until": time.time() + DAY},
            headers=ext,
        )
        assert res.status_code == 403
        assert (await ac.get("/actions/site-block", headers=me)).json()["until"] == until

    async def test_signed_out_is_refused(self, env):
        ac, _ = env
        assert (await ac.get("/actions/site-block")).status_code == 401

    async def test_export_and_delete(self, env):
        ac, app = env
        email = "export-block@example.com"
        me = signed_in(app, email)
        until = time.time() + 30 * DAY
        await ac.put(
            "/actions/site-block", json={"sites": ["instagram.com"], "until": until}, headers=me
        )
        user = app.state.users_db.get_by_email(email)
        head = export_head(app.state.timeline._engine, user, time.time())
        assert head["site_blocks"][0]["sites"] == ["instagram.com"]
        assert head["site_blocks"][0]["until"] == until

        removed = delete_account(app.state.timeline._engine, user.id)
        assert removed["site_blocks"] == 1
        assert app.state.site_block_store.get(user.id) is None
