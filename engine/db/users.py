"""
Users store — SQLAlchemy Core backed store for registered accounts.
Works with both SQLite (local) and PostgreSQL (hosted).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..auth.tokens import hash_secret, new_reset_token
from .connection import password_reset_table, users_table


@dataclass
class UserRecord:
    id: int
    email: str
    hashed_password: str
    created_at: float
    onboarded_at: Optional[float] = None
    email_verified_at: Optional[float] = None


def _record(row) -> Optional[UserRecord]:
    if row is None:
        return None
    m = row._mapping
    return UserRecord(
        id=m["id"],
        email=m["email"],
        hashed_password=m["hashed_password"],
        created_at=m["created_at"],
        onboarded_at=m["onboarded_at"],
        email_verified_at=m["email_verified_at"],
    )


class UsersDB:
    """Thread-safe user account store backed by SQLAlchemy Core."""

    def __init__(self, engine: Engine):
        self._engine = engine

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def create_user(self, email: str, hashed_password: str) -> UserRecord:
        now = time.time()
        normalized = email.lower().strip()
        with self._engine.begin() as conn:
            result = conn.execute(
                users_table.insert().values(
                    email=normalized,
                    hashed_password=hashed_password,
                    created_at=now,
                )
            )
            return UserRecord(
                id=result.inserted_primary_key[0],
                email=normalized,
                hashed_password=hashed_password,
                created_at=now,
            )

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_email(self, email: str) -> Optional[UserRecord]:
        normalized = email.lower().strip()
        with self._engine.connect() as conn:
            row = conn.execute(
                users_table.select().where(users_table.c.email == normalized)
            ).fetchone()
        return _record(row)

    def get_by_id(self, user_id: int) -> Optional[UserRecord]:
        with self._engine.connect() as conn:
            row = conn.execute(
                users_table.select().where(users_table.c.id == user_id)
            ).fetchone()
        return _record(row)

    def update_password(self, user_id: int, hashed_password: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                users_table.update()
                .where(users_table.c.id == user_id)
                .values(hashed_password=hashed_password)
            )

    def mark_onboarded(self, user_id: int) -> Optional[float]:
        """
        Record that the student finished onboarding. The first time is kept, so
        finishing it again on another device changes nothing. Returns the time.
        """
        with self._engine.begin() as conn:
            conn.execute(
                users_table.update()
                .where(users_table.c.id == user_id, users_table.c.onboarded_at.is_(None))
                .values(onboarded_at=time.time())
            )
            return conn.execute(
                select(users_table.c.onboarded_at).where(users_table.c.id == user_id)
            ).scalar()

    def mark_email_verified(self, user_id: int) -> Optional[float]:
        """Record that the student confirmed their email. The first time is kept.
        Returns the time, or None if there is no such account."""
        with self._engine.begin() as conn:
            conn.execute(
                users_table.update()
                .where(users_table.c.id == user_id, users_table.c.email_verified_at.is_(None))
                .values(email_verified_at=time.time())
            )
            return conn.execute(
                select(users_table.c.email_verified_at).where(users_table.c.id == user_id)
            ).scalar()

    # ------------------------------------------------------------------
    # Password reset tokens
    # ------------------------------------------------------------------

    def create_reset_token(self, user_id: int, ttl_seconds: int = 3600) -> str:
        """
        Create a single-use reset token valid for ttl_seconds.
        Returns the raw token (to email); only its hash is stored.
        """
        token = new_reset_token()
        expires_at = time.time() + ttl_seconds
        # Delete any existing tokens for this user first
        with self._engine.begin() as conn:
            conn.execute(
                password_reset_table.delete().where(
                    password_reset_table.c.user_id == user_id
                )
            )
            conn.execute(
                password_reset_table.insert().values(
                    user_id=user_id,
                    token=hash_secret(token),
                    expires_at=expires_at,
                    used=False,
                )
            )
        return token

    def reset_token_info(self, token: str) -> Optional[tuple[int, float]]:
        """(user_id, expires_at) if the token is valid and unused, else None."""
        with self._engine.connect() as conn:
            row = conn.execute(
                password_reset_table.select().where(
                    password_reset_table.c.token == hash_secret(token)
                )
            ).fetchone()
        if row is None:
            return None
        m = row._mapping
        if m["used"] or time.time() > m["expires_at"]:
            return None
        return m["user_id"], m["expires_at"]

    def get_valid_reset_token(self, token: str) -> Optional[int]:
        """Return user_id if the token is valid and unused, else None."""
        info = self.reset_token_info(token)
        return info[0] if info else None

    def consume_reset_token(self, token: str) -> None:
        """Mark the token as used."""
        with self._engine.begin() as conn:
            conn.execute(
                password_reset_table.update()
                .where(password_reset_table.c.token == hash_secret(token))
                .values(used=True)
            )
