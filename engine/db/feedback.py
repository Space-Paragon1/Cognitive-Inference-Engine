"""
Feedback a student sends from Help and feedback: a problem, an idea or anything
else, in their own words. It's kept with the account (exported and deleted with
it). Read it in the database's `feedback` table, or with scripts/feedback.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.engine import Engine

from .connection import feedback_table, users_table

KINDS = ("problem", "idea", "other")
MAX_MESSAGE = 2000


@dataclass(frozen=True)
class FeedbackEntry:
    id: int
    user_id: int
    kind: str
    message: str
    may_contact: bool
    client: Optional[str]
    created_at: float
    # Only when the student said CLR may email them about it.
    reply_to: Optional[str] = None


class FeedbackStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(
        self,
        user_id: int,
        kind: str,
        message: str,
        may_contact: bool,
        client: Optional[str],
        now: float,
    ) -> int:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        with self._engine.begin() as conn:
            result = conn.execute(
                feedback_table.insert().values(
                    user_id=user_id,
                    kind=kind,
                    message=message[:MAX_MESSAGE],
                    may_contact=may_contact,
                    client=client,
                    created_at=now,
                )
            )
            return int(result.inserted_primary_key[0])

    def recent(self, limit: int = 50, since: float = 0.0) -> List[FeedbackEntry]:
        """Newest first, with the student's email only where they asked for a reply."""
        query = (
            select(feedback_table, users_table.c.email)
            .join(users_table, users_table.c.id == feedback_table.c.user_id, isouter=True)
            .where(feedback_table.c.created_at >= since)
            .order_by(feedback_table.c.created_at.desc(), feedback_table.c.id.desc())
            .limit(limit)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [
            FeedbackEntry(
                id=r["id"],
                user_id=r["user_id"],
                kind=r["kind"],
                message=r["message"],
                may_contact=bool(r["may_contact"]),
                client=r["client"],
                created_at=r["created_at"],
                reply_to=r["email"] if r["may_contact"] else None,
            )
            for r in rows
        ]
