"""
Push tokens: where to send a student's push notifications.

The Android app asks Firebase Cloud Messaging for its address on the phone (a
token) and registers it here after the student allows notifications. A token
belongs to one app install, so registering one that another account had (a
shared phone, a new sign-in) moves it to the new account.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.engine import Engine

from .connection import push_tokens_table

PLATFORMS = {"android", "ios"}
MAX_TOKEN_LENGTH = 512
# A phone signed in to several times still has one token; this caps a
# student's phones, so a loop in a client can't fill the table.
MAX_TOKENS_PER_USER = 10


@dataclass
class PushToken:
    user_id: int
    token: str
    platform: str
    overload: bool
    updated_at: float


def _row(row) -> PushToken:
    return PushToken(
        user_id=row.user_id, token=row.token, platform=row.platform,
        overload=bool(row.overload), updated_at=row.updated_at,
    )


class PushTokenStore:
    def __init__(self, engine: Engine):
        self._engine = engine

    def register(
        self, user_id: int, token: str, platform: str, overload: bool = True,
        now: Optional[float] = None,
    ) -> PushToken:
        """Keep (or refresh) the phone's token for this student."""
        now = time.time() if now is None else now
        t = push_tokens_table
        with self._engine.begin() as conn:
            # The token is the phone's: whoever registered it before, it's this account's now.
            conn.execute(t.delete().where(t.c.token == token))
            conn.execute(
                t.insert().values(
                    user_id=user_id, token=token, platform=platform,
                    overload=overload, created_at=now, updated_at=now,
                )
            )
            # The oldest go first when a student has more phones than the cap.
            extra = conn.execute(
                select(t.c.id).where(t.c.user_id == user_id)
                .order_by(t.c.updated_at.desc(), t.c.id.desc())
                .offset(MAX_TOKENS_PER_USER)
            ).scalars().all()
            if extra:
                conn.execute(t.delete().where(t.c.id.in_(extra)))
        return PushToken(user_id, token, platform, overload, now)

    def remove(self, user_id: int, token: str) -> bool:
        """The phone signed out or turned notifications off."""
        t = push_tokens_table
        with self._engine.begin() as conn:
            result = conn.execute(
                t.delete().where(t.c.user_id == user_id, t.c.token == token)
            )
        return result.rowcount > 0

    def forget(self, token: str) -> None:
        """Firebase says the token no longer reaches anything (the app was removed)."""
        t = push_tokens_table
        with self._engine.begin() as conn:
            conn.execute(t.delete().where(t.c.token == token))

    def tokens_for(self, user_id: int) -> List[PushToken]:
        t = push_tokens_table
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(t).where(t.c.user_id == user_id).order_by(t.c.updated_at.desc())
            ).fetchall()
        return [_row(r) for r in rows]

    def count(self, user_id: int) -> int:
        return len(self.tokens_for(user_id))
