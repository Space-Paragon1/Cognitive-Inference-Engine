"""
Password-reset emails: which email service the engine uses, what each sends,
what the email says, and that sending happens after the answer and never
breaks it.
"""

from __future__ import annotations

import json
import logging
import smtplib
import urllib.error
import urllib.request
from io import BytesIO

import pytest
from httpx import ASGITransport, AsyncClient

from engine.api.app import create_app
from engine.auth import email as mail
from engine.auth.email import (
    Email,
    MailError,
    NoMailer,
    Outbox,
    PostmarkMailer,
    ResendMailer,
    SmtpMailer,
    describe,
    outbox_from_env,
    reset_email,
)
from engine.auth.service import hash_password

SENDER = "CLR <no-reply@clr.example>"
APP = "https://app.clr.example"


class Recorder:
    name = "recorder"

    def __init__(self, fail: bool = False):
        self.sent: list[Email] = []
        self.fail = fail

    def send(self, email: Email) -> None:
        if self.fail:
            raise MailError("Resend answered 500: down")
        self.sent.append(email)


# ── Choosing a service ──────────────────────────────────────────────────────

class TestChoosing:
    def test_resend(self):
        box = outbox_from_env({"RESEND_API_KEY": "re_x", "MAIL_FROM": SENDER, "APP_URL": APP + "/"})
        assert isinstance(box.mailer, ResendMailer) and box.ready and box.app_url == APP

    def test_postmark(self):
        box = outbox_from_env({"POSTMARK_SERVER_TOKEN": "pm", "MAIL_FROM": SENDER, "APP_URL": APP})
        assert isinstance(box.mailer, PostmarkMailer)

    def test_smtp_keeps_the_old_settings_working(self):
        box = outbox_from_env({"SMTP_USER": "me@gmail.com", "SMTP_PASSWORD": "pw", "APP_URL": APP})
        m = box.mailer
        assert isinstance(m, SmtpMailer)
        assert (m.host, m.port, m.sender) == ("smtp.gmail.com", 587, "me@gmail.com")

    def test_smtp_settings(self):
        box = outbox_from_env({
            "SMTP_USER": "resend", "SMTP_PASSWORD": "pw", "SMTP_HOST": "smtp.resend.com",
            "SMTP_PORT": "465", "MAIL_FROM": SENDER, "APP_URL": APP,
        })
        assert (box.mailer.host, box.mailer.port, box.mailer.sender) == (
            "smtp.resend.com", 465, SENDER,
        )

    def test_nothing_set(self):
        box = outbox_from_env({}, local=False)
        assert isinstance(box.mailer, NoMailer) and not box.ready
        assert "no email service" in describe(box)

    def test_a_service_needs_a_sender(self):
        box = outbox_from_env({"RESEND_API_KEY": "re_x", "APP_URL": APP}, local=False)
        assert not box.ready and "MAIL_FROM" in box.mailer.reason

    def test_a_hosted_engine_needs_the_app_address(self):
        env = {"RESEND_API_KEY": "re_x", "MAIL_FROM": SENDER}
        assert not outbox_from_env(env, local=False).ready
        assert "APP_URL" in outbox_from_env(env, local=False).mailer.reason
        local = outbox_from_env(env, local=True)
        assert local.ready and local.app_url == "http://localhost:5173"

    def test_the_log_line_names_the_service_but_never_its_key(self):
        box = outbox_from_env({"RESEND_API_KEY": "re_secret", "MAIL_FROM": SENDER, "APP_URL": APP})
        line = describe(box)
        assert "Resend" in line and APP in line and "re_secret" not in line


# ── The email ───────────────────────────────────────────────────────────────

class TestResetEmail:
    def test_says_who_it_is_for_and_links_to_the_app(self):
        e = reset_email("sam@uni.edu", "tok123", APP + "/")
        assert e.subject == "Reset your CLR password" and e.to == "sam@uni.edu"
        link = f"{APP}/?reset_token=tok123"
        assert link in e.text and "sam@uni.edu" in e.text and "1 hour" in e.text
        assert f'href="{link}"' in e.html

    def test_escapes_the_address(self):
        e = reset_email('a"<b>@uni.edu', "tok", APP)
        assert "<b>@" not in e.html and "&lt;b&gt;" in e.html

    def test_has_no_images_or_remote_content(self):
        page = reset_email("sam@uni.edu", "tok", APP).html.lower()
        assert "<img" not in page and "<script" not in page and "url(" not in page
        assert page.count("http") == 2        # the link: on the button and written out


# ── Each service ────────────────────────────────────────────────────────────

class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def http(monkeypatch):
    calls = []

    def urlopen(request, timeout):
        calls.append(request)
        if getattr(urlopen, "error", None):
            raise urlopen.error
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    urlopen.calls = calls
    return urlopen


EMAIL = Email(to="sam@uni.edu", subject="Hi", text="plain", html="<p>html</p>")


class TestServices:
    def test_resend_request(self, http):
        ResendMailer("re_key", SENDER).send(EMAIL)
        (req,) = http.calls
        assert req.full_url == "https://api.resend.com/emails" and req.get_method() == "POST"
        assert req.get_header("Authorization") == "Bearer re_key"
        assert json.loads(req.data) == {
            "from": SENDER, "to": ["sam@uni.edu"], "subject": "Hi",
            "text": "plain", "html": "<p>html</p>",
        }

    def test_postmark_request_turns_tracking_off(self, http):
        PostmarkMailer("pm_token", SENDER).send(EMAIL)
        (req,) = http.calls
        assert req.full_url == "https://api.postmarkapp.com/email"
        assert req.get_header("X-postmark-server-token") == "pm_token"
        body = json.loads(req.data)
        assert body["To"] == "sam@uni.edu" and body["From"] == SENDER
        assert body["TrackOpens"] is False and body["TrackLinks"] == "None"

    def test_a_refusal_is_a_mail_error_with_the_reason(self, http):
        http.error = urllib.error.HTTPError(
            "u", 422, "Unprocessable", {}, BytesIO(b'{"message":"domain not verified"}')
        )
        with pytest.raises(MailError, match="Resend answered 422.*domain not verified"):
            ResendMailer("re_key", SENDER).send(EMAIL)

    def test_no_connection_is_a_mail_error(self, http):
        http.error = urllib.error.URLError("timed out")
        with pytest.raises(MailError, match="couldn't reach Postmark"):
            PostmarkMailer("pm", SENDER).send(EMAIL)


class FakeSmtp:
    made: list = []

    def __init__(self, host, port, timeout):
        self.host, self.port, self.steps = host, port, []
        FakeSmtp.made.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.steps.append("starttls")

    def login(self, user, password):
        self.steps.append(("login", user))

    def send_message(self, message):
        self.steps.append(("send", message["To"], message["From"], message.is_multipart()))


class TestSmtp:
    @pytest.fixture(autouse=True)
    def fake(self, monkeypatch):
        FakeSmtp.made = []
        monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
        monkeypatch.setattr(smtplib, "SMTP_SSL", type("SSL", (FakeSmtp,), {}))

    def test_587_uses_starttls(self):
        SmtpMailer("smtp.x", 587, "u", "p", SENDER).send(EMAIL)
        (server,) = FakeSmtp.made
        assert type(server) is FakeSmtp
        assert server.steps == ["starttls", ("login", "u"), ("send", "sam@uni.edu", SENDER, True)]

    def test_465_uses_tls_from_the_start(self):
        SmtpMailer("smtp.x", 465, "u", "p", SENDER).send(EMAIL)
        (server,) = FakeSmtp.made
        assert type(server).__name__ == "SSL" and "starttls" not in server.steps

    def test_a_failure_is_a_mail_error(self, monkeypatch):
        def refuse(*a, **k):
            raise smtplib.SMTPAuthenticationError(535, b"bad login")

        monkeypatch.setattr(smtplib, "SMTP", refuse)
        with pytest.raises(MailError, match="smtp.x:587"):
            SmtpMailer("smtp.x", 587, "u", "p", SENDER).send(EMAIL)


class TestNoService:
    def test_a_local_engine_logs_the_email(self, caplog):
        with caplog.at_level(logging.INFO, logger=mail.log.name):
            Outbox(NoMailer("not set up", True), "http://localhost:5173").password_reset(
                "sam@uni.edu", "tok"
            )
        assert "reset_token=tok" in caplog.text

    def test_a_hosted_engine_never_logs_the_link(self, caplog):
        with caplog.at_level(logging.INFO, logger=mail.log.name):
            Outbox(NoMailer("not set up", False), APP).password_reset("sam@uni.edu", "tok")
        assert "Email not sent: not set up" in caplog.text
        assert "tok" not in caplog.text and "sam@uni.edu" not in caplog.text


# ── Through the API ─────────────────────────────────────────────────────────

class TestForgotPassword:
    async def test_sends_a_link_that_works(self, app, client):
        recorder = Recorder()
        app.state.outbox = Outbox(recorder, APP)
        app.state.users_db.create_user("mail-me@example.com", hash_password("oldpassword1"))
        r = await client.post("/auth/forgot-password", json={"email": "Mail-Me@example.com"})
        assert r.status_code == 200
        (sent,) = recorder.sent
        assert sent.to == "mail-me@example.com"
        token = sent.text.split("reset_token=")[1].split()[0]
        check = await client.post("/auth/reset-password/check", json={"token": token})
        assert check.status_code == 200 and check.json()["email"] == "mail-me@example.com"

    async def test_an_unknown_address_gets_the_same_answer_and_no_email(self, app, client):
        recorder = Recorder()
        app.state.outbox = Outbox(recorder, APP)
        r = await client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
        assert r.status_code == 200
        assert r.json() == {"detail": "If that email is registered, a reset link has been sent."}
        assert recorder.sent == []

    async def test_a_failed_send_is_logged_and_the_answer_is_unchanged(self, app, caplog):
        app.state.outbox = Outbox(Recorder(fail=True), APP)
        app.state.users_db.create_user("mail-fail@example.com", hash_password("oldpassword1"))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            with caplog.at_level(logging.WARNING, logger=mail.log.name):
                r = await c.post("/auth/forgot-password", json={"email": "mail-fail@example.com"})
        assert r.status_code == 200
        assert "not sent: Resend answered 500" in caplog.text
        assert "mail-fail@example.com" not in caplog.text

    async def test_the_engine_sets_up_email_at_start_and_says_how(self, monkeypatch, caplog):
        for key in ("RESEND_API_KEY", "POSTMARK_SERVER_TOKEN", "SMTP_USER", "SMTP_PASSWORD"):
            monkeypatch.delenv(key, raising=False)
        fresh = create_app()
        with caplog.at_level(logging.INFO, logger="engine.api.app"):
            async with fresh.router.lifespan_context(fresh):
                assert isinstance(fresh.state.outbox, Outbox) and not fresh.state.outbox.ready
        assert "Email: off, no email service is set up" in caplog.text
