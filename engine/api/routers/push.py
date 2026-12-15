"""
/push — push notifications to the student's phones (Firebase Cloud Messaging).

The Android app registers its push address here once the student allows
notifications, with whether the "Load stayed high" alert is on there, and
removes it when it signs out. The engine then sends that alert itself (see
engine/push/service.py), so it arrives with the app closed. Only the app's
sign-ins can use these (not paired devices).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from ...auth.ratelimit import enforce
from ...db.push_tokens import MAX_TOKEN_LENGTH
from ...push.service import PushService
from ...runtime import UserEngine
from ..deps import user_engine

router = APIRouter(prefix="/push", tags=["push"])


class PushStatus(BaseModel):
    configured: bool = Field(..., description="The engine can send pushes (Firebase is set up)")
    phones: int = Field(..., description="The student's phones that get them")


class RegisterIn(BaseModel):
    token: str = Field(..., min_length=1, max_length=MAX_TOKEN_LENGTH,
                       description="Firebase Cloud Messaging's address for the app on this phone")
    platform: Literal["android", "ios"]
    overload: bool = Field(True, description="The \"Load stayed high\" alert is on on this phone")


class UnregisterIn(BaseModel):
    token: str = Field(..., min_length=1, max_length=MAX_TOKEN_LENGTH)


class TestOut(BaseModel):
    phones: int = Field(..., description="Phones it was sent to")
    reached: int = Field(..., description="Phones Firebase accepted it for")


def _push(request: Request) -> PushService:
    return request.app.state.push


@router.get("", response_model=PushStatus)
def push_status(
    engine: UserEngine = Depends(user_engine),
    push: PushService = Depends(_push),
):
    """Whether pushes are set up, and how many of the student's phones get them."""
    return PushStatus(configured=push.configured, phones=push.store.count(engine.user_id))


@router.post("/register", response_model=PushStatus)
def register_phone(
    body: RegisterIn,
    request: Request,
    engine: UserEngine = Depends(user_engine),
    push: PushService = Depends(_push),
):
    """Keep this phone's push address (or update its alert switch)."""
    enforce(request, "push_register_user", str(engine.user_id))
    push.store.register(engine.user_id, body.token.strip(), body.platform, body.overload)
    return PushStatus(configured=push.configured, phones=push.store.count(engine.user_id))


@router.post("/unregister", status_code=status.HTTP_204_NO_CONTENT)
def unregister_phone(
    body: UnregisterIn,
    engine: UserEngine = Depends(user_engine),
    push: PushService = Depends(_push),
):
    """Stop pushing to this phone (it signed out or turned notifications off)."""
    push.store.remove(engine.user_id, body.token.strip())


@router.post("/test", response_model=TestOut)
def test_push(
    request: Request,
    engine: UserEngine = Depends(user_engine),
    push: PushService = Depends(_push),
):
    """Send a test notification to each of the student's phones."""
    if not push.configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Push notifications aren't set up on this engine",
        )
    enforce(request, "push_test_user", str(engine.user_id))
    results = push.send_now(
        engine.user_id, "Notifications work",
        "CLR will tell you here when your load stays high, even with the app closed.",
        tag="test", kind="test",
    )
    return TestOut(phones=len(results), reached=sum(results))
