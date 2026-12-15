"""
Push notifications: phones' push addresses, signing in to Firebase, the
"Load stayed high" rule the engine applies on each tick, and the /push API.
Nothing here reaches Google: the Firebase client gets a fake HTTP function.
"""

from __future__ import annotations

import json
import urllib.parse

import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine

from engine.db.connection import init_db
from engine.db.push_tokens import MAX_TOKENS_PER_USER, PushTokenStore
from engine.push.fcm import (
    ANDROID_CHANNEL,
    SCOPE,
    FcmClient,
    ServiceAccountError,
    load_service_account,
)
from engine.push.service import (
    HOLD_TICKS,
    OVERLOAD_TITLE,
    REPEAT_S,
    OverloadWatch,
    PushService,
    overload_body,
)

from .conftest import make_user_token

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PEM = _KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()
ACCOUNT = {
    "type": "service_account",
    "project_id": "clr-test",
    "private_key_id": "key-1",
    "private_key": _PEM,
    "client_email": "push@clr-test.iam.gserviceaccount.com",
    "token_uri": "https://oauth2.googleapis.com/token",
}


class FakeGoogle:
    """Answers the token endpoint and FCM's send, and records what was asked."""

    def __init__(self):
        self.sign_ins = 0
        self.sent: list = []
        self.answers: dict = {}  # token -> (status, body)

    def __call__(self, url, headers, body):
        if url == ACCOUNT["token_uri"]:
            form = urllib.parse.parse_qs(body.decode())
            claims = jwt.decode(
                form["assertion"][0], _KEY.public_key(), algorithms=["RS256"],
                audience=ACCOUNT["token_uri"],
                options={"verify_exp": False, "verify_iat": False},  # tests use a fake clock
            )
            assert claims["exp"] - claims["iat"] == 3600
            assert claims["iss"] == ACCOUNT["client_email"] and claims["scope"] == SCOPE
            assert jwt.get_unverified_header(form["assertion"][0])["kid"] == "key-1"
            self.sign_ins += 1
            return 200, json.dumps({"access_token": f"ya29.{self.sign_ins}", "expires_in": 3599})
        assert url == "https://fcm.googleapis.com/v1/projects/clr-test/messages:send"
        assert headers["Authorization"].startswith("Bearer ya29.")
        message = json.loads(body)["message"]
        self.sent.append(message)
        return self.answers.get(message["token"], (200, '{"name": "projects/clr-test/messages/1"}'))


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'push.db'}")
    init_db(engine)
    return engine


# ── Push addresses ──────────────────────────────────────────────────────────

class TestStore:
    def test_register_and_list(self, db):
        store = PushTokenStore(db)
        store.register(1, "tok-a", "android", now=100)
        store.register(1, "tok-b", "android", overload=False, now=200)
        tokens = store.tokens_for(1)
        assert [(t.token, t.overload) for t in tokens] == [("tok-b", False), ("tok-a", True)]
        assert store.tokens_for(2) == []

    def test_registering_again_updates_the_switch(self, db):
        store = PushTokenStore(db)
        store.register(1, "tok", "android", now=100)
        store.register(1, "tok", "android", overload=False, now=200)
        [t] = store.tokens_for(1)
        assert t.overload is False and t.updated_at == 200

    def test_a_phone_signed_in_to_another_account_moves(self, db):
        store = PushTokenStore(db)
        store.register(1, "shared-phone", "android")
        store.register(2, "shared-phone", "android")
        assert store.tokens_for(1) == []
        assert [t.token for t in store.tokens_for(2)] == ["shared-phone"]

    def test_only_the_newest_phones_are_kept(self, db):
        store = PushTokenStore(db)
        for i in range(MAX_TOKENS_PER_USER + 3):
            store.register(1, f"tok-{i}", "android", now=1000 + i)
        tokens = [t.token for t in store.tokens_for(1)]
        assert len(tokens) == MAX_TOKENS_PER_USER
        assert "tok-0" not in tokens and f"tok-{MAX_TOKENS_PER_USER + 2}" in tokens

    def test_remove_is_per_account(self, db):
        store = PushTokenStore(db)
        store.register(1, "tok", "android")
        assert store.remove(2, "tok") is False
        assert store.remove(1, "tok") is True
        assert store.count(1) == 0


# ── The service account ─────────────────────────────────────────────────────

class TestServiceAccount:
    def test_unset_means_no_pushes(self):
        assert load_service_account("") is None
        assert load_service_account("   ") is None

    def test_json_text_or_a_file(self, tmp_path):
        assert load_service_account(json.dumps(ACCOUNT))["project_id"] == "clr-test"
        path = tmp_path / "key.json"
        path.write_text(json.dumps(ACCOUNT))
        assert load_service_account(str(path))["client_email"] == ACCOUNT["client_email"]

    def test_a_broken_key_says_why(self):
        with pytest.raises(ServiceAccountError, match="isn't JSON"):
            load_service_account("{not json")
        with pytest.raises(ServiceAccountError, match="private_key"):
            load_service_account(json.dumps({"project_id": "x", "client_email": "y"}))


# ── Sending through Firebase ────────────────────────────────────────────────

class TestFcmClient:
    def test_signs_in_once_an_hour(self):
        google, now = FakeGoogle(), [1000.0]
        client = FcmClient(ACCOUNT, http=google, clock=lambda: now[0])
        assert client.send("tok", "Hi", "There").ok
        assert client.send("tok", "Hi", "Again").ok
        assert google.sign_ins == 1
        now[0] += 3600
        assert client.send("tok", "Hi", "Later").ok
        assert google.sign_ins == 2

    def test_the_message(self):
        google = FakeGoogle()
        FcmClient(ACCOUNT, http=google).send("tok", "Title", "Body", tag="overload",
                                             data={"kind": "overload"})
        [m] = google.sent
        assert m["token"] == "tok"
        assert m["notification"] == {"title": "Title", "body": "Body"}
        assert m["data"] == {"tag": "overload", "kind": "overload"}
        assert m["android"]["priority"] == "high"
        assert m["android"]["notification"] == {"channel_id": ANDROID_CHANNEL, "tag": "overload"}

    def test_an_uninstalled_app_is_gone(self):
        google = FakeGoogle()
        google.answers["old"] = (404, '{"error": {"status": "NOT_FOUND", "details": '
                                      '[{"errorCode": "UNREGISTERED"}]}}')
        google.answers["bad"] = (400, '{"error": {"message": "The registration token is '
                                      'not a valid FCM registration token"}}')
        google.answers["busy"] = (503, '{"error": {"status": "UNAVAILABLE"}}')
        client = FcmClient(ACCOUNT, http=google)
        assert client.send("old", "t", "b").gone
        assert client.send("bad", "t", "b").gone
        busy = client.send("busy", "t", "b")
        assert not busy.ok and not busy.gone

    def test_a_failed_sign_in_sends_nothing(self):
        client = FcmClient(ACCOUNT, http=lambda url, h, b: (400, '{"error": "invalid_grant"}'))
        result = client.send("tok", "t", "b")
        assert not result.ok and not result.gone and "sign in" in result.detail

    def test_a_rejected_access_token_is_dropped(self):
        google = FakeGoogle()
        google.answers["tok"] = (401, "{}")
        client = FcmClient(ACCOUNT, http=google)
        client.send("tok", "t", "b")
        client.send("tok", "t", "b")
        assert google.sign_ins == 2


# ── When "Load stayed high" is due ──────────────────────────────────────────

def _ticks(watch, n, load=0.9, confidence=0.8, start=0.0, step=2.0, **kw):
    said = []
    for i in range(n):
        args = dict(fatigue=0.85, muted=False, resting=False)
        args.update(kw)
        said.append(watch.observe(1, load, confidence, now=start + i * step, **args))
    return said


class TestOverloadWatch:
    def test_after_three_high_readings(self):
        said = _ticks(OverloadWatch(), HOLD_TICKS)
        assert said[:-1] == [None] * (HOLD_TICKS - 1)
        assert said[-1] == "Above 85%. A short break could help."

    def test_says_how_long(self):
        assert overload_body(0.85, 1) == "Above 85% for 1 minute. A short break could help."
        assert overload_body(0.8, 12) == "Above 80% for 12 minutes. A short break could help."

    def test_not_again_until_the_repeat(self):
        watch = OverloadWatch()
        ticks = int(REPEAT_S // 2) + 10
        said = [s for s in _ticks(watch, ticks) if s]
        assert len(said) == 2
        assert said[1].startswith("Above 85% for 15 minutes")

    def test_a_dip_starts_the_count_again(self):
        watch = OverloadWatch()
        _ticks(watch, 2)
        assert watch.observe(1, 0.5, 0.8, 0.85, False, False, now=4) is None
        assert _ticks(watch, 2, start=6) == [None, None]

    def test_unsure_readings_dont_count(self):
        assert not any(_ticks(OverloadWatch(), 10, confidence=0.3))

    def test_at_the_line_isnt_above_it(self):
        assert not any(_ticks(OverloadWatch(), 10, load=0.85))

    def test_quiet_during_do_not_disturb_and_breaks(self):
        assert not any(_ticks(OverloadWatch(), 10, muted=True))
        assert not any(_ticks(OverloadWatch(), 10, resting=True))

    def test_held_back_alert_isnt_sent_when_unmuted(self):
        watch = OverloadWatch()
        _ticks(watch, HOLD_TICKS, muted=True)
        assert not any(_ticks(watch, 5, start=10))

    def test_each_student_separately(self):
        watch = OverloadWatch()
        for t in range(HOLD_TICKS - 1):
            watch.observe(1, 0.9, 0.8, 0.85, False, False, now=t)
        assert watch.observe(2, 0.9, 0.8, 0.85, False, False, now=5) is None


class TestPushService:
    def _service(self, db):
        google = FakeGoogle()
        service = PushService(PushTokenStore(db), FcmClient(ACCOUNT, http=google),
                              clock=lambda: 0.0)
        return service, google

    def test_overload_goes_to_phones_with_the_alert_on(self, db):
        service, google = self._service(db)
        service.store.register(1, "on", "android")
        service.store.register(1, "off", "android", overload=False)
        for _ in range(HOLD_TICKS):
            service.on_tick(1, 0.9, 0.8, fatigue=0.85, muted=False, resting=False)
        service.drain()
        assert [m["token"] for m in google.sent] == ["on"]
        assert google.sent[0]["notification"]["title"] == OVERLOAD_TITLE
        service.stop()

    def test_a_test_push_goes_to_every_phone(self, db):
        service, google = self._service(db)
        service.store.register(1, "on", "android")
        service.store.register(1, "off", "android", overload=False)
        assert service.send_now(1, "t", "b", tag="test", kind="test") == [True, True]

    def test_gone_phones_are_forgotten(self, db):
        service, google = self._service(db)
        service.store.register(1, "old", "android")
        google.answers["old"] = (404, '{"error": {"status": "NOT_FOUND"}}')
        assert service.send_now(1, "t", "b", tag="test", kind="test") == [False]
        assert service.store.count(1) == 0

    def test_without_firebase_nothing_happens(self, db):
        service = PushService(PushTokenStore(db), None)
        service.store.register(1, "tok", "android")
        for _ in range(HOLD_TICKS):
            service.on_tick(1, 0.9, 0.8, fatigue=0.85, muted=False, resting=False)
        assert not service.configured
        assert service.send_now(1, "t", "b", tag="test", kind="test") == []


# ── The API ─────────────────────────────────────────────────────────────────

@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, app


def signed_in(app, email: str) -> dict:
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


class TestApi:
    async def test_register_and_unregister(self, env):
        ac, app = env
        me = signed_in(app, "push-me@example.com")
        r = await ac.get("/push", headers=me)
        assert r.json() == {"configured": False, "phones": 0}
        r = await ac.post("/push/register", headers=me,
                          json={"token": "fcm-1", "platform": "android", "overload": False})
        assert r.status_code == 200 and r.json()["phones"] == 1
        [t] = app.state.push.store.tokens_for(
            app.state.users_db.get_by_email("push-me@example.com").id
        )
        assert t.overload is False
        r = await ac.post("/push/unregister", headers=me, json={"token": "fcm-1"})
        assert r.status_code == 204
        assert (await ac.get("/push", headers=me)).json()["phones"] == 0

    async def test_needs_a_sign_in(self, env):
        ac, _ = env
        r = await ac.post("/push/register", json={"token": "x", "platform": "android"})
        assert r.status_code == 401

    async def test_rejects_an_unknown_platform_and_huge_tokens(self, env):
        ac, app = env
        me = signed_in(app, "push-bad@example.com")
        r = await ac.post("/push/register", headers=me, json={"token": "x", "platform": "web"})
        assert r.status_code == 422
        r = await ac.post("/push/register", headers=me,
                          json={"token": "x" * 600, "platform": "android"})
        assert r.status_code == 422

    async def test_test_push_without_firebase(self, env):
        ac, app = env
        r = await ac.post("/push/test", headers=signed_in(app, "push-test@example.com"))
        assert r.status_code == 503

    async def test_test_push_with_firebase(self, env):
        ac, app = env
        google = FakeGoogle()
        app.state.push.client = FcmClient(ACCOUNT, http=google)
        try:
            me = signed_in(app, "push-ok@example.com")
            await ac.post("/push/register", headers=me,
                          json={"token": "fcm-ok", "platform": "android"})
            r = await ac.post("/push/test", headers=me)
            assert r.json() == {"phones": 1, "reached": 1}
            assert google.sent[0]["notification"]["title"] == "Notifications work"
        finally:
            app.state.push.client = None
