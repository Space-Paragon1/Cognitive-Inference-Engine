"""
Firebase Cloud Messaging (HTTP v1): sends a notification to one phone.

The engine signs in to Google as the Firebase project's service account: it
signs a short JWT with the account's private key, trades it for an access token
(cached for its hour), and posts each message with that token. The key comes
from CLR_FIREBASE_SERVICE_ACCOUNT, the service account's JSON file's text or
its path; with none set the engine sends no pushes.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

import jwt

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
# The Android notification channel the app creates for these alerts.
ANDROID_CHANNEL = "clr_alerts"
TIMEOUT_S = 10.0
_REFRESH_EARLY_S = 120

# (status, body); status 0 when the request didn't reach the server.
Http = Callable[[str, Dict[str, str], bytes], Tuple[int, str]]


def _urllib_post(url: str, headers: Dict[str, str], body: bytes) -> Tuple[int, str]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return 0, str(e)


class ServiceAccountError(ValueError):
    """CLR_FIREBASE_SERVICE_ACCOUNT isn't a usable service account key."""


def load_service_account(value: str) -> Optional[dict]:
    """The service account from the setting's JSON text or file path; None if unset."""
    value = (value or "").strip()
    if not value:
        return None
    text = value if value.startswith("{") else Path(value).expanduser().read_text()
    try:
        account = json.loads(text)
    except ValueError as e:
        raise ServiceAccountError("it isn't JSON") from e
    missing = [k for k in ("project_id", "client_email", "private_key") if not account.get(k)]
    if missing:
        raise ServiceAccountError("it has no " + ", ".join(missing))
    return account


@dataclass
class SendResult:
    ok: bool
    # The token no longer reaches an install (the app was removed or its data cleared).
    gone: bool = False
    detail: str = ""


class FcmClient:
    def __init__(
        self, account: dict, http: Http = _urllib_post, clock: Callable[[], float] = time.time
    ):
        self.project_id: str = account["project_id"]
        self._email: str = account["client_email"]
        self._key: str = account["private_key"]
        self._key_id: Optional[str] = account.get("private_key_id")
        self._token_uri: str = account.get("token_uri") or GOOGLE_TOKEN_URI
        self._http = http
        self._clock = clock
        self._access: Optional[str] = None
        self._expires = 0.0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Signing in
    # ------------------------------------------------------------------

    def _assertion(self, now: float) -> str:
        claims = {
            "iss": self._email,
            "scope": SCOPE,
            "aud": self._token_uri,
            "iat": int(now),
            "exp": int(now) + 3600,
        }
        headers = {"kid": self._key_id} if self._key_id else None
        return jwt.encode(claims, self._key, algorithm="RS256", headers=headers)

    def access_token(self) -> Optional[str]:
        with self._lock:
            now = self._clock()
            if self._access and now < self._expires - _REFRESH_EARLY_S:
                return self._access
            body = urllib.parse.urlencode({
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": self._assertion(now),
            }).encode()
            status, text = self._http(
                self._token_uri, {"Content-Type": "application/x-www-form-urlencoded"}, body
            )
            if status != 200:
                log.warning("Firebase sign-in failed (%s): %s", status, text[:300])
                return None
            try:
                data = json.loads(text)
                self._access = data["access_token"]
                self._expires = now + float(data.get("expires_in", 3600))
            except (ValueError, KeyError):
                log.warning("Firebase sign-in answered without a token")
                return None
            return self._access

    def _drop_access(self) -> None:
        with self._lock:
            self._access = None

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------

    def send(
        self, token: str, title: str, body: str, tag: str = "clr",
        data: Optional[Dict[str, str]] = None,
    ) -> SendResult:
        access = self.access_token()
        if access is None:
            return SendResult(False, detail="couldn't sign in to Firebase")
        message = {
            "message": {
                "token": token,
                "notification": {"title": title, "body": body},
                "data": {"tag": tag, **(data or {})},
                "android": {
                    "priority": "high",
                    # A newer alert of the same kind replaces the one still showing.
                    "notification": {"channel_id": ANDROID_CHANNEL, "tag": tag},
                },
            }
        }
        status, text = self._http(
            SEND_URL.format(project=self.project_id),
            {"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
            json.dumps(message).encode(),
        )
        if status == 200:
            return SendResult(True)
        if status == 401:
            self._drop_access()
        gone = status == 404 or "UNREGISTERED" in text or (
            status == 400 and "registration token" in text.lower()
        )
        return SendResult(False, gone=gone, detail=f"{status}: {text[:200]}")
