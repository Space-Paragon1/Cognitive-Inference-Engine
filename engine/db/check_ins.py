"""
"How loaded do you feel?" check-ins. Each keeps what the student said (1 very
light to 5 overloaded) next to what CLR estimated at that moment and the rhythm
features the estimator worked from (rates and fractions, never content). They
are the labels the estimator is retrained on. They belong to the account:
exported with it, deleted with it, and the student can undo one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Engine

from .connection import check_ins_table

FELT_MIN, FELT_MAX = 1, 5


def felt_as_load(felt: int) -> float:
    """1..5 on the 0..1 scale of CLR's load score (1 → 0.0, 3 → 0.5, 5 → 1.0)."""
    return (felt - FELT_MIN) / (FELT_MAX - FELT_MIN)


@dataclass(frozen=True)
class CheckIn:
    id: int
    user_id: int
    created_at: float
    felt: int
    load_score: Optional[float]
    context: Optional[str]
    confidence: Optional[float]
    estimator: Optional[str]
    features: Optional[Dict[str, float]]
    prompted: bool
    client: Optional[str]


def _check_in(row) -> CheckIn:
    return CheckIn(
        id=row["id"],
        user_id=row["user_id"],
        created_at=row["created_at"],
        felt=row["felt"],
        load_score=row["load_score"],
        context=row["context"],
        confidence=row["confidence"],
        estimator=row["estimator"],
        features=json.loads(row["features_json"]) if row["features_json"] else None,
        prompted=bool(row["prompted"]),
        client=row["client"],
    )


class CheckInStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(
        self,
        user_id: int,
        felt: int,
        snapshot: Dict[str, Any],
        prompted: bool,
        client: Optional[str],
        now: float,
    ) -> CheckIn:
        """Keep a check-in with CLR's ``snapshot`` from that moment (see
        TelemetryAggregator.label_snapshot). With no reading, only what the
        student said is kept."""
        if not FELT_MIN <= felt <= FELT_MAX:
            raise ValueError(f"felt must be {FELT_MIN} to {FELT_MAX}")
        reading = bool(snapshot.get("active"))
        values = dict(
            user_id=user_id,
            created_at=now,
            felt=felt,
            load_score=snapshot.get("load_score") if reading else None,
            context=snapshot.get("context") if reading else None,
            confidence=snapshot.get("confidence") if reading else None,
            estimator=snapshot.get("estimator") if reading else None,
            features_json=(
                json.dumps(snapshot["features"])
                if reading and snapshot.get("features") else None
            ),
            prompted=prompted,
            client=client,
        )
        with self._engine.begin() as conn:
            result = conn.execute(check_ins_table.insert().values(**values))
            values["id"] = int(result.inserted_primary_key[0])
        return _check_in(values)

    def recent(self, user_id: int, since: float = 0.0, limit: int = 100) -> List[CheckIn]:
        """The student's check-ins, newest first."""
        query = (
            select(check_ins_table)
            .where(and_(
                check_ins_table.c.user_id == user_id, check_ins_table.c.created_at >= since
            ))
            .order_by(check_ins_table.c.created_at.desc(), check_ins_table.c.id.desc())
            .limit(limit)
        )
        with self._engine.connect() as conn:
            return [_check_in(r) for r in conn.execute(query).mappings()]

    def count(self, user_id: int) -> int:
        with self._engine.connect() as conn:
            return int(
                conn.execute(
                    select(func.count()).select_from(check_ins_table)
                    .where(check_ins_table.c.user_id == user_id)
                ).scalar_one()
            )

    def delete(self, user_id: int, check_in_id: int) -> bool:
        """Undo one of the student's check-ins. False if they have no such one."""
        with self._engine.begin() as conn:
            result = conn.execute(
                check_ins_table.delete().where(
                    and_(check_ins_table.c.id == check_in_id, check_ins_table.c.user_id == user_id)
                )
            )
            return result.rowcount > 0

    def labelled(self, since: float = 0.0) -> Iterator[CheckIn]:
        """Every check-in with a reading and features, oldest first, for training."""
        query = (
            select(check_ins_table)
            .where(and_(
                check_ins_table.c.created_at >= since,
                check_ins_table.c.features_json.is_not(None),
            ))
            .order_by(check_ins_table.c.created_at, check_ins_table.c.id)
        )
        with self._engine.connect() as conn:
            for row in conn.execute(query).mappings():
                yield _check_in(row)
