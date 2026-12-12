"""
/feedback — Help and feedback in the app: a problem, an idea or anything else.
"""

from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field, field_validator

from ...auth.ratelimit import enforce
from ...auth.schemas import Client
from ...auth.service import get_current_user
from ...db.feedback import MAX_MESSAGE, FeedbackStore
from ...db.users import UserRecord

router = APIRouter(prefix="/feedback", tags=["feedback"])


class FeedbackIn(BaseModel):
    kind: Literal["problem", "idea", "other"] = "other"
    message: str = Field(..., max_length=MAX_MESSAGE)
    may_contact: bool = False
    client: Client = None

    @field_validator("message")
    @classmethod
    def _not_blank(cls, message: str) -> str:
        message = message.strip()
        if not message:
            raise ValueError("Write something first.")
        return message


def _store(request: Request) -> FeedbackStore:
    return request.app.state.feedback_store


@router.post("", status_code=status.HTTP_201_CREATED)
def send_feedback(
    body: FeedbackIn,
    request: Request,
    user: UserRecord = Depends(get_current_user),
    store: FeedbackStore = Depends(_store),
):
    """Keep the student's feedback (5 an hour). Only the app's sign-ins can send it."""
    enforce(request, "feedback_user", str(user.id))
    feedback_id = store.add(
        user.id, body.kind, body.message, body.may_contact, body.client, time.time()
    )
    return {"received": True, "id": feedback_id}
