"""
Do Not Disturb: the engine remembers each student's setting, so every device
reads the same value.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from engine.actions.notifications import NotificationController
from engine.settings import coerce

from .conftest import make_user_token


@pytest.fixture(autouse=True)
def _no_os_changes(monkeypatch):
    """Never touch the test machine's own Do Not Disturb."""
    monkeypatch.setattr(NotificationController, "suppress", lambda self: True)
    monkeypatch.setattr(NotificationController, "allow", lambda self: True)


async def test_off_by_default(app, client):
    token = make_user_token(app, "dnd-new@example.com")
    r = await client.get("/actions/dnd", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json() == {"enabled": False}


async def test_setting_it_is_remembered(client):
    r = await client.post("/actions/dnd", json={"enabled": True})
    assert r.json()["enabled"] is True
    assert (await client.get("/actions/dnd")).json() == {"enabled": True}

    await client.post("/actions/dnd", json={"enabled": False})
    assert (await client.get("/actions/dnd")).json() == {"enabled": False}


async def test_each_student_has_their_own(app, client):
    await client.post("/actions/dnd", json={"enabled": True})
    other = make_user_token(app, "dnd-other@example.com")
    r = await client.get("/actions/dnd", headers={"Authorization": f"Bearer {other}"})
    assert r.json() == {"enabled": False}
    await client.post("/actions/dnd", json={"enabled": False})


async def test_another_device_of_the_same_student_sees_it(app, client):
    """A second sign-in (the phone) reads what the laptop set."""
    await client.post("/actions/dnd", json={"enabled": True})
    phone_token = make_user_token(app, "test@example.com")
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {phone_token}"},
    ) as phone:
        assert (await phone.get("/actions/dnd")).json() == {"enabled": True}
    await client.post("/actions/dnd", json={"enabled": False})


async def test_settings_page_cannot_change_it(client):
    await client.post("/actions/dnd", json={"enabled": False})
    r = await client.put("/settings", json={"dnd_enabled": True})
    assert r.status_code == 200
    assert (await client.get("/actions/dnd")).json() == {"enabled": False}


async def test_needs_sign_in(client):
    r = await client.get("/actions/dnd", headers={"Authorization": ""})
    assert r.status_code == 401


@pytest.mark.parametrize("value", ["false", "true", 1, 0, None])
def test_only_real_booleans_are_stored(value):
    assert coerce({"dnd_enabled": value}) == {}


def test_booleans_are_stored():
    assert coerce({"dnd_enabled": True}) == {"dnd_enabled": True}
