"""Error monitoring: the engine's own failures and the apps' crash reports."""

import pytest
from httpx import ASGITransport, AsyncClient

from engine.api.app import create_app
from engine.api.errors import ErrorLog


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def test_the_log_keeps_only_the_last_hour():
    clock = Clock()
    errors = ErrorLog(clock=clock)
    errors.record("engine", "GET /state", "KeyError")
    clock.now += 3000
    errors.record("web", "Now", "TypeError")
    assert errors.summary() == {"engine": 1, "apps": 1}
    clock.now += 1000  # the first is now over an hour old
    assert errors.summary() == {"engine": 0, "apps": 1}
    assert [e.kind for e in errors.recent()] == ["TypeError"]


@pytest.fixture
async def bare():
    app = create_app()

    def boom(item_id: str):
        raise RuntimeError("something broke")

    app.add_api_route("/boom/{item_id}", boom, methods=["GET"])
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            yield app, c


async def test_health_reports_errors_and_the_deployed_commit(bare, monkeypatch):
    app, c = bare
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "fc71c31d2e9a0b")
    body = (await c.get("/health")).json()
    assert body["commit"] == "fc71c31"
    assert body["errors_last_hour"] == {"engine": 0, "apps": 0}

    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA")
    assert (await c.get("/health")).json()["commit"] is None


async def test_a_crash_answers_500_and_is_counted_by_route_not_by_id(bare):
    app, c = bare
    r = await c.get("/boom/student-42", headers={"Origin": "https://localhost"})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error"}
    # The app can still read the answer.
    assert r.headers["access-control-allow-origin"] == "https://localhost"
    [err] = app.state.errors.recent()
    assert (err.source, err.where, err.kind) == ("engine", "GET /boom/{item_id}", "RuntimeError")
    health = (await c.get("/health")).json()
    assert health["errors_last_hour"] == {"engine": 1, "apps": 0}


async def test_a_handled_error_is_not_counted(bare):
    app, c = bare
    assert (await c.get("/state")).status_code == 401
    assert (await c.get("/no-such-page")).status_code == 404
    assert app.state.errors.recent() == []


async def test_apps_report_crashes_without_signing_in(bare):
    app, c = bare
    report = {
        "source": "android",
        "where": "Focus",
        "kind": "TypeError",
        "message": "x is undefined",
        "version": "0.4.0",
    }
    assert (await c.post("/errors", json=report)).status_code == 204
    assert (await c.post("/errors", json={**report, "source": "toaster"})).status_code == 204
    assert [(e.source, e.where) for e in app.state.errors.recent()] == [
        ("android", "Focus"),
        ("web", "Focus"),
    ]
    assert (await c.get("/health")).json()["errors_last_hour"] == {"engine": 0, "apps": 2}


async def test_crash_reports_are_limited_and_checked(bare):
    app, c = bare
    assert (await c.post("/errors", json={"source": "web", "kind": "x" * 101})).status_code == 422
    report = {"source": "web", "kind": "Error"}
    codes = [(await c.post("/errors", json=report)).status_code for _ in range(31)]
    assert codes[:30] == [204] * 30
    assert codes[30] == 429
