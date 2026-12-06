"""
Blocked sites: the student's list of distracting sites, edited in Settings and
served to the browser extension with the focus state.
"""

from __future__ import annotations

import pytest

from engine.settings import DEFAULT_BLOCKED_SITES, MAX_BLOCKED_SITES, coerce, normalize_site

from .conftest import make_user_token


@pytest.mark.parametrize("raw, host", [
    ("reddit.com", "reddit.com"),
    ("  Reddit.COM  ", "reddit.com"),
    ("www.youtube.com", "youtube.com"),
    ("https://www.youtube.com/watch?v=abc", "youtube.com"),
    ("http://news.ycombinator.com:8080/item?id=1", "news.ycombinator.com"),
    ("m.facebook.com", "m.facebook.com"),
    ("example.co.uk/", "example.co.uk"),
    ("xn--bcher-kva.example", "xn--bcher-kva.example"),
    ("bücher.example", "xn--bcher-kva.example"),
    ("reddit.com.", "reddit.com"),
])
def test_site_addresses_are_cleaned_up(raw, host):
    assert normalize_site(raw) == host


@pytest.mark.parametrize("raw", [
    "", "   ", "reddit", "not a site", "localhost", "http://", "-bad-.com", "a..com",
    "javascript:alert(1)", "x" * 300 + ".com",
])
def test_non_sites_are_refused(raw):
    assert normalize_site(raw) is None


class TestSettings:
    async def test_new_students_start_with_the_starter_list(self, app, client):
        token = make_user_token(app, "sites-new@example.com")
        r = await client.get("/settings", headers={"Authorization": f"Bearer {token}"})
        assert r.json()["settings"]["blocked_sites"] == DEFAULT_BLOCKED_SITES
        assert r.json()["defaults"]["blocked_sites"] == DEFAULT_BLOCKED_SITES

    async def test_the_list_is_replaced_and_cleaned_up(self, client):
        r = await client.put("/settings", json={"blocked_sites": [
            "https://www.Reddit.com/r/all", "reddit.com", "twitch.tv",
        ]})
        assert r.status_code == 200
        assert r.json()["settings"]["blocked_sites"] == ["reddit.com", "twitch.tv"]
        r = await client.get("/settings")
        assert r.json()["settings"]["blocked_sites"] == ["reddit.com", "twitch.tv"]

    async def test_an_empty_list_blocks_nothing(self, client):
        r = await client.put("/settings", json={"blocked_sites": []})
        assert r.status_code == 200
        assert r.json()["settings"]["blocked_sites"] == []

    async def test_other_settings_leave_the_list_alone(self, client):
        await client.put("/settings", json={"blocked_sites": ["twitch.tv"]})
        r = await client.put("/settings", json={"session_gap_minutes": 12})
        assert r.json()["settings"]["blocked_sites"] == ["twitch.tv"]

    async def test_a_bad_entry_is_refused_and_named(self, client):
        await client.put("/settings", json={"blocked_sites": ["twitch.tv"]})
        r = await client.put("/settings", json={"blocked_sites": ["reddit.com", "not a site"]})
        assert r.status_code == 422
        assert "not a site" in r.text
        r = await client.get("/settings")
        assert r.json()["settings"]["blocked_sites"] == ["twitch.tv"]

    async def test_too_many_sites(self, client):
        sites = [f"site{i}.com" for i in range(MAX_BLOCKED_SITES + 1)]
        r = await client.put("/settings", json={"blocked_sites": sites})
        assert r.status_code == 422

    async def test_each_student_has_their_own(self, app, client):
        await client.put("/settings", json={"blocked_sites": ["twitch.tv"]})
        other = make_user_token(app, "sites-other@example.com")
        r = await client.get("/settings", headers={"Authorization": f"Bearer {other}"})
        assert r.json()["settings"]["blocked_sites"] == DEFAULT_BLOCKED_SITES


class TestFocusState:
    async def test_focus_state_carries_the_list(self, client):
        await client.put("/settings", json={"blocked_sites": ["twitch.tv", "reddit.com"]})
        r = await client.get("/actions/focus")
        assert r.json()["blocked_sites"] == ["twitch.tv", "reddit.com"]
        r = await client.post("/actions/focus/start", json={"duration_minutes": 25})
        assert r.json()["blocked_sites"] == ["twitch.tv", "reddit.com"]
        r = await client.post("/actions/focus/stop")
        assert r.json()["blocked_sites"] == ["twitch.tv", "reddit.com"]

    async def test_the_browser_extension_reads_it_with_its_device_token(self, client):
        await client.put("/settings", json={"blocked_sites": ["twitch.tv"]})
        code = (await client.post("/devices/pairing-code")).json()["code"]
        r = await client.post(
            "/devices/claim", json={"code": code, "name": "Chrome", "kind": "browser"},
            headers={"Authorization": ""},
        )
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        r = await client.get("/actions/focus", headers=device)
        assert r.status_code == 200
        assert r.json()["blocked_sites"] == ["twitch.tv"]

    async def test_devices_cannot_change_it(self, client):
        code = (await client.post("/devices/pairing-code")).json()["code"]
        r = await client.post(
            "/devices/claim", json={"code": code, "name": "Chrome", "kind": "browser"},
            headers={"Authorization": ""},
        )
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        r = await client.put("/settings", json={"blocked_sites": []}, headers=device)
        assert r.status_code == 403


def test_stored_lists_are_never_split_into_letters():
    assert coerce({"blocked_sites": "reddit.com"}) == {}
    assert coerce({"blocked_sites": ["reddit.com"]}) == {"blocked_sites": ["reddit.com"]}
