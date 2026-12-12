"""
Sign-ins: where a student is signed in, and the refresh tokens that keep each
one going.

Signing in makes a row and hands out a refresh token (only its hash is kept).
The app trades it for a new access token every 15 minutes or so, and gets a new
refresh token each time ("rotation"). The token just replaced still works for a
few seconds, for two tabs refreshing at once or an answer lost on the way; used
after that, it was copied, so the sign-in ends.

Signing out deletes the row. One not used for config.sign_in_days ends too.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy import delete, or_, select, update
from sqlalchemy.engine import Engine

from ..auth.tokens import hash_secret, new_refresh_token
from ..config import config
from .connection import sign_ins_table

# How long the refresh token just replaced is still accepted.
REUSE_GRACE_S = 30.0

_t = sign_ins_table


@dataclass
class SignIn:
    id: int
    user_id: int
    label: str
    created_at: float
    last_used_at: float
    expires_at: float


@dataclass
class Renewed:
    sign_in: SignIn
    refresh_token: str


def _record(m) -> SignIn:
    return SignIn(
        id=m["id"],
        user_id=m["user_id"],
        label=m["label"],
        created_at=m["created_at"],
        last_used_at=m["last_used_at"],
        expires_at=m["expires_at"],
    )


def _lifetime() -> float:
    return config.sign_in_days * 86400.0


class SignInsDB:
    def __init__(self, engine: Engine):
        self._engine = engine

    def create(self, user_id: int, label: str, now: Optional[float] = None) -> Renewed:
        now = time.time() if now is None else now
        token = new_refresh_token()
        with self._engine.begin() as conn:
            # Sign-ins that ended long ago go here, so the table doesn't grow.
            conn.execute(delete(_t).where(_t.c.expires_at < now))
            new_id = conn.execute(
                _t.insert().values(
                    user_id=user_id,
                    token_hash=hash_secret(token),
                    label=label[:64],
                    created_at=now,
                    last_used_at=now,
                    expires_at=now + _lifetime(),
                )
            ).inserted_primary_key[0]
        sign_in = SignIn(new_id, user_id, label[:64], now, now, now + _lifetime())
        return Renewed(sign_in, token)

    def renew(self, refresh_token: str, now: Optional[float] = None) -> Optional[Renewed]:
        """
        Trade a refresh token for a new one. None when it doesn't work: unknown,
        expired, signed out, or the replaced token used again too late (which
        also ends the sign-in).
        """
        now = time.time() if now is None else now
        presented = hash_secret(refresh_token)
        with self._engine.begin() as conn:
            row = conn.execute(
                select(_t).where(or_(_t.c.token_hash == presented, _t.c.previous_hash == presented))
            ).mappings().first()
            if row is None:
                return None
            if row["expires_at"] <= now:
                conn.execute(delete(_t).where(_t.c.id == row["id"]))
                return None
            if row["token_hash"] != presented:
                # The token this one replaced.
                rotated = row["rotated_at"] or 0.0
                if now - rotated > REUSE_GRACE_S:
                    conn.execute(delete(_t).where(_t.c.id == row["id"]))
                    return None
            token = new_refresh_token()
            values = {
                "token_hash": hash_secret(token),
                "last_used_at": now,
                "expires_at": now + _lifetime(),
            }
            if row["token_hash"] == presented:
                values.update(previous_hash=presented, rotated_at=now)
            # Only if nothing renewed it meanwhile (two engines, or a race).
            changed = conn.execute(
                update(_t)
                .where(_t.c.id == row["id"], _t.c.token_hash == row["token_hash"])
                .values(**values)
            ).rowcount
            if not changed:
                return None
        sign_in = _record({**row, "last_used_at": now, "expires_at": now + _lifetime()})
        return Renewed(sign_in, token)

    def is_active(
        self,
        sign_in_id: int,
        user_id: int,
        now: Optional[float] = None,
        issued_at: Optional[int] = None,
    ) -> bool:
        """
        Whether the sign-in still lasts. With `issued_at` (a token's "iat"), also
        whether the token was made after it started: ids aren't reused, but a
        restored database could give one out again.
        """
        now = time.time() if now is None else now
        with self._engine.connect() as conn:
            row = conn.execute(
                select(_t.c.expires_at, _t.c.created_at)
                .where(_t.c.id == sign_in_id, _t.c.user_id == user_id)
            ).first()
        if row is None or row.expires_at <= now:
            return False
        return issued_at is None or issued_at >= int(row.created_at)

    def list_for(self, user_id: int, now: Optional[float] = None) -> List[SignIn]:
        """The student's sign-ins, most recently used first."""
        now = time.time() if now is None else now
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(_t)
                .where(_t.c.user_id == user_id, _t.c.expires_at > now)
                .order_by(_t.c.last_used_at.desc(), _t.c.id.desc())
            ).mappings().all()
        return [_record(r) for r in rows]

    def end(self, user_id: int, sign_in_id: int) -> bool:
        """Sign out of one place. False if there was no such sign-in."""
        with self._engine.begin() as conn:
            return conn.execute(
                delete(_t).where(_t.c.id == sign_in_id, _t.c.user_id == user_id)
            ).rowcount > 0

    def end_by_token(self, refresh_token: str) -> Optional[int]:
        """Sign out with the refresh token (current or just replaced). The user id, or None."""
        presented = hash_secret(refresh_token)
        with self._engine.begin() as conn:
            row = conn.execute(
                select(_t.c.id, _t.c.user_id)
                .where(or_(_t.c.token_hash == presented, _t.c.previous_hash == presented))
            ).first()
            if row is None:
                return None
            conn.execute(delete(_t).where(_t.c.id == row.id))
            return row.user_id

    def end_all(self, user_id: int, keep: Optional[int] = None) -> int:
        """Sign out everywhere, except the sign-in `keep`. How many ended."""
        query = delete(_t).where(_t.c.user_id == user_id)
        if keep is not None:
            query = query.where(_t.c.id != keep)
        with self._engine.begin() as conn:
            return conn.execute(query).rowcount
