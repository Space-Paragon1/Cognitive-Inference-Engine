"""
Sending CLR's emails: the password-reset link (and, later, sign-up verification).

Railway's Free, Trial and Hobby plans block SMTP, so a hosted engine sends
through an email service's HTTPS API. Set one of these on the engine:

  RESEND_API_KEY         Resend (the service Railway suggests)
  POSTMARK_SERVER_TOKEN  Postmark
  SMTP_USER, SMTP_PASSWORD, optionally SMTP_HOST (default smtp.gmail.com) and
  SMTP_PORT (587 with STARTTLS, or 465 with TLS): any SMTP server, for
                         Railway Pro or running the engine yourself

and with it:

  MAIL_FROM   Who the email is from, like "CLR <no-reply@example.com>". Its
              domain must be verified with the service. SMTP falls back to
              SMTP_USER.
  APP_URL     The web app's address. Reset links open there.

With no service, or without MAIL_FROM or APP_URL, nothing is sent: the engine
says so in its log at start and for each email. On a local engine it also logs
the email itself, so the link can be used while developing. Email is sent after
the response, so how fast the engine answers doesn't reveal whether an address
has an account.
"""

from __future__ import annotations

import html
import json
import logging
import os
import smtplib
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Mapping, Optional, Protocol

from ..config import config

log = logging.getLogger(__name__)

RESET_LINK_HOURS = 1        # keep in step with UsersDB.create_reset_token
EMAIL_LINK_HOURS = 24       # keep in step with service.EMAIL_LINK_HOURS
_TIMEOUT_S = 10


class MailError(RuntimeError):
    """The email service refused the email or couldn't be reached."""


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    html: str


class Mailer(Protocol):
    name: str

    def send(self, email: Email) -> None: ...


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------

def _post_json(service: str, url: str, payload: dict, headers: Mapping[str, str]) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "clr-engine",
            **headers,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_S):
            return
    except urllib.error.HTTPError as e:
        detail = e.read(300).decode(errors="replace").strip()
        raise MailError(f"{service} answered {e.code}: {detail}") from None
    except (urllib.error.URLError, OSError) as e:
        raise MailError(f"couldn't reach {service}: {e}") from None


@dataclass
class ResendMailer:
    api_key: str
    sender: str
    name: str = "Resend"

    def send(self, email: Email) -> None:
        _post_json(
            self.name,
            "https://api.resend.com/emails",
            {
                "from": self.sender,
                "to": [email.to],
                "subject": email.subject,
                "text": email.text,
                "html": email.html,
            },
            {"Authorization": f"Bearer {self.api_key}"},
        )


@dataclass
class PostmarkMailer:
    server_token: str
    sender: str
    name: str = "Postmark"

    def send(self, email: Email) -> None:
        _post_json(
            self.name,
            "https://api.postmarkapp.com/email",
            {
                "From": self.sender,
                "To": email.to,
                "Subject": email.subject,
                "TextBody": email.text,
                "HtmlBody": email.html,
                "MessageStream": "outbound",
                # The privacy policy promises no trackers.
                "TrackOpens": False,
                "TrackLinks": "None",
            },
            {"X-Postmark-Server-Token": self.server_token},
        )


@dataclass
class SmtpMailer:
    host: str
    port: int
    user: str
    password: str
    sender: str
    name: str = "SMTP"

    def send(self, email: Email) -> None:
        message = EmailMessage()
        message["Subject"] = email.subject
        message["From"] = self.sender
        message["To"] = email.to
        message.set_content(email.text)
        message.add_alternative(email.html, subtype="html")
        try:
            if self.port == 465:
                with smtplib.SMTP_SSL(self.host, self.port, timeout=_TIMEOUT_S) as server:
                    server.login(self.user, self.password)
                    server.send_message(message)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=_TIMEOUT_S) as server:
                    server.starttls()
                    server.login(self.user, self.password)
                    server.send_message(message)
        except (smtplib.SMTPException, OSError) as e:
            raise MailError(f"SMTP server {self.host}:{self.port}: {e}") from None


@dataclass
class NoMailer:
    """No email service is set up: nothing is sent."""
    reason: str
    show_emails: bool          # log the email itself (a local engine only)
    name: str = "none"

    def send(self, email: Email) -> None:
        if self.show_emails:
            log.info("Email not sent (%s). It would have said:\n%s", self.reason, email.text)
        else:
            log.warning("Email not sent: %s", self.reason)


# ---------------------------------------------------------------------------
# Choosing one
# ---------------------------------------------------------------------------

def _get(env: Mapping[str, str], key: str) -> str:
    return (env.get(key) or "").strip()


def _valid_sender(sender: str) -> bool:
    return "@" in parseaddr(sender)[1]


@dataclass
class Outbox:
    """The engine's email service and the app address its links open."""
    mailer: Mailer
    app_url: str

    @property
    def ready(self) -> bool:
        return not isinstance(self.mailer, NoMailer)

    @property
    def can_send(self) -> bool:
        """An email would go somewhere: a service, or a local engine's log."""
        return self.ready or getattr(self.mailer, "show_emails", False)

    def password_reset(self, to: str, token: str) -> None:
        self.mailer.send(reset_email(to, token, self.app_url))

    def email_confirmation(self, to: str, token: str) -> None:
        self.mailer.send(confirmation_email(to, token, self.app_url))


def outbox_from_env(
    env: Optional[Mapping[str, str]] = None, local: Optional[bool] = None
) -> Outbox:
    env = os.environ if env is None else env
    local = (not config.is_production) if local is None else local
    app_url = _get(env, "APP_URL").rstrip("/")
    sender = _get(env, "MAIL_FROM")

    mailer: Mailer
    if _get(env, "RESEND_API_KEY"):
        mailer = ResendMailer(_get(env, "RESEND_API_KEY"), sender)
    elif _get(env, "POSTMARK_SERVER_TOKEN"):
        mailer = PostmarkMailer(_get(env, "POSTMARK_SERVER_TOKEN"), sender)
    elif _get(env, "SMTP_USER") and _get(env, "SMTP_PASSWORD"):
        port = _get(env, "SMTP_PORT") or "587"
        mailer = SmtpMailer(
            host=_get(env, "SMTP_HOST") or "smtp.gmail.com",
            port=int(port) if port.isdigit() else 587,
            user=_get(env, "SMTP_USER"),
            password=_get(env, "SMTP_PASSWORD"),
            sender=sender or _get(env, "SMTP_USER"),
        )
    else:
        reason = "no email service is set up (RESEND_API_KEY, POSTMARK_SERVER_TOKEN or SMTP_*)"
        return Outbox(NoMailer(reason, local), app_url or "http://localhost:5173")

    # A service is set, but emails would be refused or their links wouldn't work.
    if not _valid_sender(getattr(mailer, "sender", "")):
        reason = f"{mailer.name} is set up, but MAIL_FROM isn't an email address"
        return Outbox(NoMailer(reason, local), app_url or "http://localhost:5173")
    if not app_url and not local:
        reason = f"{mailer.name} is set up, but APP_URL isn't, so reset links would go nowhere"
        return Outbox(NoMailer(reason, local), "http://localhost:5173")
    return Outbox(mailer, app_url or "http://localhost:5173")


def describe(outbox: Outbox) -> str:
    """One line for the start-up log; never includes keys or passwords."""
    if isinstance(outbox.mailer, NoMailer):
        return f"Email: off, {outbox.mailer.reason}."
    return f"Email: sending through {outbox.mailer.name}; links open {outbox.app_url}."


# ---------------------------------------------------------------------------
# The emails
# ---------------------------------------------------------------------------

# Light colours from design/tokens.css: most email apps show a light page.
_BG, _CARD, _LINE = "#f5f4f0", "#ffffff", "#dcdde5"
_INK, _MUTED, _ACCENT, _ON_ACCENT = "#171a2b", "#4f546a", "#4b4bd6", "#ffffff"


def _hours(n: int) -> str:
    return "1 hour" if n == 1 else f"{n} hours"


def reset_email(to: str, token: str, app_url: str) -> Email:
    """The password-reset email, in plain text and HTML. No images or tracking."""
    link = f"{app_url.rstrip('/')}/?reset_token={token}"
    hours = _hours(RESET_LINK_HOURS)
    text = (
        f"Set a new password for your CLR account, {to}:\n\n"
        f"{link}\n\n"
        f"The link works once, for {hours}. If you didn't ask to reset your password, "
        "ignore this email: your password stays the same.\n\n"
        "CLR, Cognitive Load Router\n"
    )
    page = _page(
        title="Reset your CLR password",
        heading="Set a new password",
        lead=f"For your CLR account, <b style=\"color:{_INK};\">{html.escape(to)}</b>. "
        f"The link works once, for {hours}.",
        button="Set a new password",
        link=link,
        note="If you didn't ask to reset your password, ignore this email: "
        "your password stays the same.",
    )
    return Email(to=to, subject="Reset your CLR password", text=text, html=page)


def confirmation_email(to: str, token: str, app_url: str) -> Email:
    """The email confirming a new account's address. No images or tracking."""
    link = f"{app_url.rstrip('/')}/?verify_token={token}"
    hours = _hours(EMAIL_LINK_HOURS)
    text = (
        f"Confirm that {to} is your email for CLR:\n\n"
        f"{link}\n\n"
        f"The link works for {hours}. You can send a new one from CLR, in Settings under "
        "Account. If you didn't create a CLR account, ignore this email.\n\n"
        "CLR, Cognitive Load Router\n"
    )
    page = _page(
        title="Confirm your email for CLR",
        heading="Confirm your email",
        lead=f"So CLR can reach you at <b style=\"color:{_INK};\">{html.escape(to)}</b>, "
        f"for example to reset your password. The link works for {hours}.",
        button="Confirm my email",
        link=link,
        note="If you didn't create a CLR account, ignore this email.",
    )
    return Email(to=to, subject="Confirm your email for CLR", text=text, html=page)


def _page(*, title: str, heading: str, lead: str, button: str, link: str, note: str) -> str:
    """One email's HTML. `lead` may hold markup: escape what goes in it."""
    href = html.escape(link, quote=True)
    return f"""\
<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(title)}</title></head>
<body style="margin:0;padding:32px 16px;background:{_BG};color:{_INK};
font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
<div style="max-width:480px;margin:0 auto;background:{_CARD};border:1px solid {_LINE};
border-radius:16px;padding:32px;">
<p style="margin:0 0 24px;font-size:14px;font-weight:600;color:{_MUTED};">CLR</p>
<h1 style="margin:0 0 12px;font-size:22px;line-height:1.3;">{html.escape(heading)}</h1>
<p style="margin:0 0 24px;font-size:16px;line-height:1.5;color:{_MUTED};">
{lead}</p>
<a href="{href}" style="display:inline-block;padding:12px 24px;border-radius:12px;
background:{_ACCENT};color:{_ON_ACCENT};font-size:16px;font-weight:600;
text-decoration:none;">{html.escape(button)}</a>
<p style="margin:24px 0 0;font-size:14px;line-height:1.5;color:{_MUTED};">
{html.escape(note)}</p>
<p style="margin:16px 0 0;font-size:13px;line-height:1.5;color:{_MUTED};
word-break:break-all;">Or open: {html.escape(link)}</p>
</div>
</body>
</html>
"""


def deliver_password_reset(outbox: Outbox, user_id: int, to: str, token: str) -> None:
    """Run after the response. Failures are logged (without the address or link)."""
    try:
        outbox.password_reset(to, token)
    except Exception as e:                                   # noqa: BLE001
        log.warning("Password-reset email for user %s not sent: %s", user_id, e)


def deliver_email_confirmation(outbox: Outbox, user_id: int, to: str, token: str) -> None:
    """Run after the response. Failures are logged (without the address or link)."""
    try:
        outbox.email_confirmation(to, token)
    except Exception as e:                                   # noqa: BLE001
        log.warning("Email confirmation for user %s not sent: %s", user_id, e)
