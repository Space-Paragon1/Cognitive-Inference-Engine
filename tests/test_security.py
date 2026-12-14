"""
Hardening: rate limits on every sign-in and pairing route, hashed reset tokens,
the production secret check, security headers, and secrets kept out of the
repository.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from engine.api import app as app_module
from engine.api.app import create_app, security_headers_for
from engine.api.routers import devices, feedback
from engine.auth.ratelimit import default_limiters
from engine.auth.router import router as auth_router
from engine.config import DEFAULT_JWT_SECRET, Config, config
from engine.db.connection import password_reset_table
from tests.conftest import make_user_token

ROOT = Path(__file__).resolve().parents[1]


@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield app, ac


class TestLoginRateLimit:
    async def test_repeated_failures_are_throttled(self, env):
        app, ac = env
        make_user_token(app, "limited@example.com")
        statuses = []
        for _ in range(11):
            r = await ac.post(
                "/auth/login", json={"email": "limited@example.com", "password": "wrongpass1"}
            )
            statuses.append(r.status_code)
        assert statuses[:10] == [401] * 10
        assert statuses[10] == 429
        assert "retry-after" in {k.lower() for k in r.headers}

    async def test_success_resets_the_counter(self, env):
        app, ac = env
        make_user_token(app, "resets@example.com", password="rightpass1")
        for _ in range(9):
            await ac.post(
                "/auth/login", json={"email": "resets@example.com", "password": "nope12345"}
            )
        r = await ac.post(
            "/auth/login", json={"email": "resets@example.com", "password": "rightpass1"}
        )
        assert r.status_code == 200
        for _ in range(9):
            r = await ac.post(
                "/auth/login", json={"email": "resets@example.com", "password": "nope12345"}
            )
        assert r.status_code == 401   # not 429: the earlier success cleared the count


class TestResetTokens:
    async def test_reset_tokens_are_stored_hashed(self, env):
        app, _ = env
        make_user_token(app, "reset@example.com")
        users_db = app.state.users_db
        user = users_db.get_by_email("reset@example.com")
        raw = users_db.create_reset_token(user.id)

        with app.state.db_engine.connect() as conn:
            stored = [r.token for r in conn.execute(password_reset_table.select())]
        assert raw not in stored
        assert users_db.get_valid_reset_token(raw) == user.id

    async def test_reset_flow_still_works(self, env):
        app, ac = env
        make_user_token(app, "reset2@example.com")
        users_db = app.state.users_db
        raw = users_db.create_reset_token(users_db.get_by_email("reset2@example.com").id)
        r = await ac.post(
            "/auth/reset-password", json={"token": raw, "new_password": "brandnew123"}
        )
        assert r.status_code == 200
        r = await ac.post("/auth/reset-password", json={"token": raw, "new_password": "again12345"})
        assert r.status_code == 400   # single use


class TestProductionSecret:
    def test_default_secret_refused_in_production(self):
        with pytest.raises(RuntimeError, match="CLR_JWT_SECRET"):
            Config(env="production", jwt_secret=DEFAULT_JWT_SECRET).check_secrets()

    def test_postgres_url_implies_production(self):
        cfg = Config(database_url="postgresql://u:p@h/db", jwt_secret=DEFAULT_JWT_SECRET)
        assert cfg.is_production
        with pytest.raises(RuntimeError):
            cfg.check_secrets()

    def test_real_secret_accepted(self):
        Config(env="production", jwt_secret="x" * 64).check_secrets()

    def test_development_allows_default(self):
        Config(env="development", jwt_secret=DEFAULT_JWT_SECRET).check_secrets()


# ── Every route is rate limited ─────────────────────────────────────────────

def _limited(route: APIRoute) -> bool:
    """The route calls enforce(), or depends on something that does."""
    seen, stack = set(), [route.endpoint]
    while stack:
        fn = stack.pop()
        if fn in seen:
            continue
        seen.add(fn)
        if "enforce(" in inspect.getsource(fn):
            return True
        for param in inspect.signature(fn).parameters.values():
            dep = getattr(param.default, "dependency", None)
            if dep is not None:
                stack.append(dep)
    return False


# ── Rate limits ─────────────────────────────────────────────────────────────

def test_every_sign_in_and_pairing_route_is_rate_limited():
    routes = [
        r for router in (auth_router, devices.router, feedback.router)
        for r in router.routes if isinstance(r, APIRoute)
    ]
    assert len(routes) >= 24
    missing = sorted(f"{sorted(r.methods)[0]} {r.path}" for r in routes if not _limited(r))
    assert missing == [], f"add a rate limit (enforce) to: {missing}"


def test_limits_are_named_once_and_used():
    sources = "\n".join(
        p.read_text() for p in (ROOT / "engine").rglob("*.py") if "enforce(" in p.read_text()
    )
    used = set(re.findall(r'enforce\(\s*request,\s*"(\w+)"', sources))
    assert used == set(default_limiters()), "a limit is defined but unused, or used but undefined"


class TestAccountLimit:
    async def test_reading_the_account_is_limited_per_account(self, app, client):
        token = make_user_token(app, "sec-limit@example.com")
        headers = {"Authorization": f"Bearer {token}"}
        app.state.rate_limiters["account_user"].limit = 3
        try:
            for _ in range(3):
                assert (await client.get("/auth/me", headers=headers)).status_code == 200
            r = await client.get("/auth/me/sign-ins", headers=headers)
            assert r.status_code == 429 and "Retry-After" in r.headers
            other = {"Authorization": f"Bearer {make_user_token(app, 'sec-other@example.com')}"}
            assert (await client.get("/auth/me", headers=other)).status_code == 200
        finally:
            app.state.rate_limiters["account_user"].limit = 300

    async def test_signing_out_is_limited_per_address(self, app, client):
        limiter = app.state.rate_limiters["logout_ip"]
        limiter.limit = 2
        try:
            for _ in range(2):
                r = await client.post("/auth/logout", json={"refresh_token": "clr_rt_nothing"})
                assert r.status_code == 200
            r = await client.post("/auth/logout", json={"refresh_token": "clr_rt_nothing"})
            assert r.status_code == 429
        finally:
            limiter.limit = 120


# ── Security headers ────────────────────────────────────────────────────────

class TestHeaders:
    async def test_every_answer_has_them(self, env):
        _, ac = env
        for path in ("/health", "/auth/me", "/nowhere"):
            r = await ac.get(path)
            assert r.headers["x-content-type-options"] == "nosniff"
            assert r.headers["x-frame-options"] == "DENY"
            assert r.headers["referrer-policy"] == "no-referrer"
            csp = r.headers["content-security-policy"]
            assert csp == "default-src 'none'; frame-ancestors 'none'"

    async def test_sign_in_answers_are_never_cached(self, env):
        _, ac = env
        body = {"email": "nobody@example.com", "password": "whatever1"}
        r = await ac.post("/auth/login", json=body)
        assert r.headers["cache-control"] == "no-store"
        assert "cache-control" not in (await ac.get("/health")).headers

    def test_https_only_when_hosted(self, monkeypatch):
        assert "Strict-Transport-Security" not in security_headers_for("/health")
        monkeypatch.setattr(app_module.config, "env", "production")
        assert security_headers_for("/health")["Strict-Transport-Security"] == "max-age=31536000"

    def test_the_development_docs_keep_their_scripts(self):
        assert "Content-Security-Policy" not in security_headers_for("/docs")

    async def test_cross_origin_requests_carry_no_credentials(self, env):
        _, ac = env
        origin = config.allowed_origins.split(",")[0].strip()
        r = await ac.options(
            "/auth/me", headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
        )
        assert r.headers["access-control-allow-origin"] == origin
        assert "access-control-allow-credentials" not in r.headers

    async def test_the_android_and_iphone_apps_are_always_allowed(self, env):
        _, ac = env
        for origin in ("https://localhost", "capacitor://localhost"):
            r = await ac.options(
                "/auth/login",
                headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
            )
            assert r.headers["access-control-allow-origin"] == origin
        r = await ac.options(
            "/auth/login",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        assert "access-control-allow-origin" not in r.headers

    def test_app_origins_are_added_once(self):
        assert app_module.allowed_origins("https://web.example, capacitor://localhost") == [
            "https://web.example", "capacitor://localhost", "https://localhost",
        ]


class TestProductionApp:
    def test_no_api_docs_when_hosted(self, monkeypatch):
        monkeypatch.setattr(app_module.config, "env", "production")
        paths = {getattr(r, "path", None) for r in create_app().routes}
        assert not paths & {"/docs", "/redoc", "/openapi.json"}

    def test_docs_while_developing(self):
        paths = {getattr(r, "path", None) for r in create_app().routes}
        assert {"/docs", "/openapi.json"} <= paths

    def test_a_short_hosted_secret_is_flagged(self):
        assert Config(env="production", jwt_secret="short-but-not-default").weak_secret_warning()
        assert Config(env="production", jwt_secret="x" * 64).weak_secret_warning() is None
        assert Config(env="development", jwt_secret="short").weak_secret_warning() is None


# ── Secrets ─────────────────────────────────────────────────────────────────

def _check_secrets():
    import importlib.util

    path = ROOT / "scripts" / "check_secrets.py"
    spec = importlib.util.spec_from_file_location("check_secrets", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSecrets:
    def test_the_repository_has_none(self):
        assert _check_secrets().tracked() == []

    @pytest.mark.parametrize("line, kind", [
        # Built from parts, so this file doesn't hold anything that looks real.
        ("RESEND_API_KEY=" + "re_" + "a1B2c3D4e5F6g7H8i9" + "_" + "J0kLmNoPqR", "Resend API key"),
        ("key = '" + "AKIA" + "ABCDEFGHIJKLMNOP" + "'", "AWS access key"),
        ("-----BEGIN " + "RSA PRIVATE KEY-----", "private key"),
        ("CLR_DATABASE_URL=postgresql://clr:" + "s3cr3tpw" + "@db.internal.example:5432/clr",
         "database URL with a password"),
        ("CLR_JWT_SECRET=" + "9f" * 32, "JWT secret"),
        ("storePassword " + "hunter2hunter2", "signing password"),
        ("token: " + "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTYifQ" + ".abcdefghijklmnop",
         "a signed-in token (JWT)"),
        ('storePassword "' + "hunter2hunter2" + '"', "signing password"),
    ])
    def test_spots_secrets(self, line, kind):
        assert _check_secrets().find([("some/file", line)]) == [(kind, "some/file")]

    @pytest.mark.parametrize("line", [
        "CLR_JWT_SECRET=replace-this-with-a-strong-random-secret",
        "CLR_DATABASE_URL=postgresql://user:password@host:5432/clr",
        "cfg = Config(database_url=\"postgresql://u:p@h/db\")",
        "storePassword System.getenv(\"CLR_STORE_PASSWORD\")",
        "storePassword signingValue('CLR_UPLOAD_STORE_PASSWORD', 'storePassword')",
        "RESEND_API_KEY=",
        "keyPassword keystoreProperties['keyPassword']",
    ])
    def test_leaves_placeholders_alone(self, line):
        assert _check_secrets().find([(".env.example", line)]) == []

    @pytest.mark.parametrize("path, secret", [
        (".env", True), ("frontend/.env.local", True), (".env.example", False),
        ("frontend/android/app/upload.jks", True), ("release.keystore", True),
        ("keystore.properties", True), ("server.pem", True), ("README.md", False),
    ])
    def test_secret_files_by_name(self, path, secret):
        assert bool(_check_secrets().SECRET_FILES.search(path)) is secret


class TestSignInTiming:
    async def test_an_unknown_email_takes_the_same_slow_check(self, env, monkeypatch):
        from engine.auth import service

        app, ac = env
        make_user_token(app, "timing@example.com", password="rightpass1")
        calls = []
        real = service._ph

        class Counting:
            def verify(self, hashed, plain):
                calls.append(hashed)
                return real.verify(hashed, plain)

            def hash(self, plain):
                return real.hash(plain)

        monkeypatch.setattr(service, "_ph", Counting())
        for email in ("timing@example.com", "no-such-account@example.com"):
            r = await ac.post("/auth/login", json={"email": email, "password": "wrongpass1"})
            assert r.status_code == 401
            assert r.json()["detail"] == "Incorrect email or password"
        assert len(calls) == 2, "both answers ran the password hash"

    def test_no_hash_is_never_a_match(self):
        from engine.auth.service import verify_password

        assert verify_password("anything", None) is False
