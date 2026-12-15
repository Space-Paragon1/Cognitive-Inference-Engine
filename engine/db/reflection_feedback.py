"""
What a student said about a week's reflection: helpful or not, and which rules
wrote it. One answer per week; a new one replaces it, and clearing it (Undo)
removes it. It belongs to the account: exported and deleted with it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, List, Optional

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Engine

from .connection import reflection_feedback_table as T


@dataclass(frozen=True)
class ReflectionFeedback:
    week: str
    helpful: bool
    observations: List[str]
    writer: str
    updated_at: float


class ReflectionFeedbackStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _where(self, user_id: int, week: str):
        return and_(T.c.user_id == user_id, T.c.week == week)

    def get(self, user_id: int, week: str) -> Optional[ReflectionFeedback]:
        with self._engine.connect() as conn:
            r = conn.execute(select(T).where(self._where(user_id, week))).mappings().first()
        if r is None:
            return None
        return ReflectionFeedback(
            week=r["week"],
            helpful=bool(r["helpful"]),
            observations=json.loads(r["observations_json"] or "[]"),
            writer=r["writer"],
            updated_at=r["updated_at"],
        )

    def set(
        self,
        user_id: int,
        week: str,
        helpful: Optional[bool],
        observations: List[str],
        writer: str,
        now: float,
    ) -> None:
        """Keep the answer for the week; ``helpful=None`` clears it."""
        with self._engine.begin() as conn:
            if helpful is None:
                conn.execute(T.delete().where(self._where(user_id, week)))
                return
            values = dict(
                helpful=helpful,
                observations_json=json.dumps(observations[:10]),
                writer=writer,
                updated_at=now,
            )
            done = conn.execute(T.update().where(self._where(user_id, week)).values(**values))
            if done.rowcount == 0:
                conn.execute(
                    T.insert().values(user_id=user_id, week=week, created_at=now, **values)
                )

    def not_helpful_by_rule(self, since: float = 0.0) -> Dict[str, Dict[str, int]]:
        """For each rule, how many weeks it was in a reflection marked helpful or not."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(T.c.helpful, T.c.observations_json).where(T.c.updated_at >= since)
            ).all()
        out: Dict[str, Dict[str, int]] = {}
        for helpful, ids in rows:
            for rule in json.loads(ids or "[]"):
                counts = out.setdefault(rule, {"helpful": 0, "not_helpful": 0})
                counts["helpful" if helpful else "not_helpful"] += 1
        return out

    def count(self) -> int:
        with self._engine.connect() as conn:
            return int(conn.execute(select(func.count()).select_from(T)).scalar_one())
