"""
Auth service — password hashing, JWT creation and verification, and the
FastAPI dependencies that resolve who is calling.

Two kinds of bearer token are accepted:
  * user JWTs (access tokens), issued with a sign-in by /auth/login (the app and
    web app). They last config.access_token_minutes and name their sign-in
    ("sid"), so they stop working as soon as it ends; /auth/refresh renews them.
  * device tokens (``clr_dev_...``), issued by /devices/claim (plugins)

``get_current_user`` accepts user JWTs only. ``get_principal`` accepts either;
it is used on the few endpoints plugins need (telemetry, live state, focus).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError

from ..config import config
from ..db.devices import DeviceRecord, DevicesDB
from ..db.sign_ins import SignInsDB
from ..db.users import UserRecord, UsersDB
from .tokens import is_device_token

_ALGORITHM = "HS256"
_ph = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------------

def hash_password(plain: str) -> str:
    return _ph.hash(plain)


def verify_password(plain: str, hashed: Optional[str]) -> bool:
    """
    Check a password against its hash. With no hash (no such account) it checks
    a dummy one and says no, so the answer takes as long either way and its
    timing doesn't show whether an email has an account.
    """
    try:
        return _ph.verify(hashed or _dummy_hash(), plain) and hashed is not None
    except (VerifyMismatchError, VerificationError):
        return False


_DUMMY: list = []


def _dummy_hash() -> str:
    if not _DUMMY:
        _DUMMY.append(_ph.hash(secrets.token_hex(16)))
    return _DUMMY[0]


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------

def access_token_seconds() -> int:
    return config.access_token_minutes * 60


def create_access_token(user_id: int, sign_in_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "sid": sign_in_id,
        "iat": int(now.timestamp()),
        "exp": now + timedelta(seconds=access_token_seconds()),
    }
    return jwt.encode(payload, config.jwt_secret, algorithm=_ALGORITHM)


# Email confirmation links carry a token signed with a key of their own, so one
# can never be used to sign in (an access token is checked with jwt_secret).
EMAIL_LINK_HOURS = 24


def _email_link_key() -> str:
    secret = config.jwt_secret.encode()
    return hmac.new(secret, b"clr-email-confirmation", hashlib.sha256).hexdigest()


def create_email_token(user: UserRecord) -> str:
    """A link token for confirming this account's current email address."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "iat": int(now.timestamp()),
        "exp": now + timedelta(hours=EMAIL_LINK_HOURS),
    }
    return jwt.encode(payload, _email_link_key(), algorithm=_ALGORITHM)


def user_for_email_token(token: str, users_db: UsersDB) -> Optional[UserRecord]:
    """
    The account a confirmation link is for, or None when it is expired, forged,
    for a deleted account, or for an address the account no longer has.
    """
    try:
        payload = jwt.decode(token, _email_link_key(), algorithms=[_ALGORITHM])
        user_id, email, iat = int(payload["sub"]), str(payload["email"]), int(payload["iat"])
    except (PyJWTError, KeyError, TypeError, ValueError):
        return None
    user = users_db.get_by_id(user_id)
    if user is None or user.email != email or iat < int(user.created_at):
        return None
    return user


@dataclass
class _Claims:
    user_id: int
    issued_at: Optional[int]
    sign_in_id: Optional[int]     # tokens from before sign-ins have none


def _decode_token(token: str) -> Optional[_Claims]:
    try:
        payload = jwt.decode(token, config.jwt_secret, algorithms=[_ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None:
            return None
        iat, sid = payload.get("iat"), payload.get("sid")
        return _Claims(
            int(user_id),
            int(iat) if isinstance(iat, (int, float)) else None,
            sid if isinstance(sid, int) else None,
        )
    except (PyJWTError, ValueError):
        return None


def _user_for(
    claims: Optional[_Claims], users_db: UsersDB, sign_ins_db: SignInsDB
) -> Optional[UserRecord]:
    """
    The account a token is for, while its sign-in lasts. Refused: tokens from
    before sign-ins (no "sid"; the app asks to sign in again), tokens whose
    sign-in was signed out, and tokens issued before the account existed (for an
    earlier, deleted account with the same id).
    """
    if claims is None or claims.sign_in_id is None:
        return None
    if not sign_ins_db.is_active(
        claims.sign_in_id, claims.user_id, issued_at=claims.issued_at
    ):
        return None
    user = users_db.get_by_id(claims.user_id)
    if user is None:
        return None
    if claims.issued_at is not None and claims.issued_at < int(user.created_at):
        return None
    return user


# ---------------------------------------------------------------------------
# Principal resolution
# ---------------------------------------------------------------------------

@dataclass
class Principal:
    """Who is calling: a user, through a sign-in or a paired device."""
    user: UserRecord
    device: Optional[DeviceRecord] = None
    sign_in_id: Optional[int] = None


def resolve_token(
    raw: str, users_db: UsersDB, devices_db: DevicesDB, sign_ins_db: SignInsDB
) -> Optional[Principal]:
    """Resolve a bearer token (user JWT or device token) to a Principal, or None."""
    if not raw:
        return None
    if is_device_token(raw):
        device = devices_db.get_by_token(raw)
        if device is None:
            return None
        user = users_db.get_by_id(device.user_id)
        if user is None:
            return None
        devices_db.touch(device.id)
        return Principal(user=user, device=device)
    claims = _decode_token(raw)
    user = _user_for(claims, users_db, sign_ins_db)
    return Principal(user=user, sign_in_id=claims.sign_in_id) if user else None


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------

def _get_users_db(request: Request) -> UsersDB:
    return request.app.state.users_db


def _get_devices_db(request: Request) -> DevicesDB:
    return request.app.state.devices_db


def _get_sign_ins_db(request: Request) -> SignInsDB:
    return request.app.state.sign_ins_db


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_principal(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    users_db: UsersDB = Depends(_get_users_db),
    devices_db: DevicesDB = Depends(_get_devices_db),
    sign_ins_db: SignInsDB = Depends(_get_sign_ins_db),
) -> Principal:
    """Accept a user JWT or a device token."""
    if credentials is None:
        raise _unauthorized("Not authenticated")
    principal = resolve_token(credentials.credentials, users_db, devices_db, sign_ins_db)
    if principal is None:
        raise _unauthorized("Invalid, expired or revoked token")
    return principal


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    users_db: UsersDB = Depends(_get_users_db),
    sign_ins_db: SignInsDB = Depends(_get_sign_ins_db),
) -> UserRecord:
    """
    Accept a user JWT only (device tokens are limited to plugin endpoints). The
    token's sign-in is left in request.state.sign_in_id.
    """
    if credentials is None:
        raise _unauthorized("Not authenticated")
    if is_device_token(credentials.credentials):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Device tokens cannot access this endpoint",
        )
    claims = _decode_token(credentials.credentials)
    if claims is None:
        raise _unauthorized("Invalid or expired token")
    user = _user_for(claims, users_db, sign_ins_db)
    if user is None:
        raise _unauthorized("Signed out, or the account no longer exists")
    request.state.sign_in_id = claims.sign_in_id
    return user
