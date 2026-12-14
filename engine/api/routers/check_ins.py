"""
/check-ins — "How loaded do you feel?" from the app. Each answer is kept with
what CLR estimated at that moment, as a label for retraining the estimator.
Only the app's sign-ins can check in (not paired devices).
"""

from __future__ import annotations

import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from ...auth.ratelimit import enforce
from ...auth.schemas import Client
from ...db.check_ins import FELT_MAX, FELT_MIN, CheckIn, CheckInStore
from ...runtime import UserEngine
from ..deps import user_engine

router = APIRouter(prefix="/check-ins", tags=["check-ins"])


class CheckInIn(BaseModel):
    felt: int = Field(
        ..., ge=FELT_MIN, le=FELT_MAX,
        description="1 very light, 2 light, 3 steady, 4 heavy, 5 overloaded",
    )
    prompted: bool = Field(
        False, description="The app asked (true), or the student checked in on their own"
    )
    client: Client = None


class CheckInOut(BaseModel):
    id: int
    created_at: float
    felt: int
    load_score: Optional[float] = Field(
        None, description="CLR's estimate then; null if it had no reading"
    )
    context: Optional[str] = None
    prompted: bool


class CheckInsOut(BaseModel):
    check_ins: List[CheckInOut] = Field(..., description="Newest first")
    total: int = Field(..., description="All the student's check-ins")


def _store(request: Request) -> CheckInStore:
    return request.app.state.check_in_store


def _out(c: CheckIn) -> CheckInOut:
    return CheckInOut(
        id=c.id, created_at=c.created_at, felt=c.felt,
        load_score=c.load_score, context=c.context, prompted=c.prompted,
    )


@router.post("", response_model=CheckInOut, status_code=status.HTTP_201_CREATED)
def check_in(
    body: CheckInIn,
    request: Request,
    engine: UserEngine = Depends(user_engine),
    store: CheckInStore = Depends(_store),
):
    """Keep how loaded the student feels, with CLR's estimate and its features right now."""
    enforce(request, "check_in_user", str(engine.user_id))
    saved = store.add(
        engine.user_id, body.felt, engine.aggregator.label_snapshot(),
        body.prompted, body.client, time.time(),
    )
    return _out(saved)


@router.get("", response_model=CheckInsOut)
def list_check_ins(
    since: float = Query(0.0, ge=0, description="Epoch seconds"),
    limit: int = Query(50, ge=1, le=500),
    engine: UserEngine = Depends(user_engine),
    store: CheckInStore = Depends(_store),
):
    """The student's check-ins, newest first."""
    return CheckInsOut(
        check_ins=[_out(c) for c in store.recent(engine.user_id, since, limit)],
        total=store.count(engine.user_id),
    )


@router.delete("/{check_in_id}", status_code=status.HTTP_204_NO_CONTENT)
def undo_check_in(
    check_in_id: int,
    engine: UserEngine = Depends(user_engine),
    store: CheckInStore = Depends(_store),
):
    """Undo a check-in."""
    if not store.delete(engine.user_id, check_in_id):
        raise HTTPException(status_code=404, detail="No such check-in")
