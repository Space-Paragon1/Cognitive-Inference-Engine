"""
Shared FastAPI dependencies: resolve the caller's per-user engine.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status

from ..auth.service import Principal, get_current_user, get_principal
from ..db.users import UserRecord
from ..runtime import AccountClosed, EngineRegistry, UserEngine


def get_registry(request: Request) -> EngineRegistry:
    return request.app.state.engines


def user_engine(
    user: UserRecord = Depends(get_current_user),
    registry: EngineRegistry = Depends(get_registry),
) -> UserEngine:
    """Engine for a signed-in user (JWT only)."""
    return _engine_for(registry, user.id)


def principal_engine(
    principal: Principal = Depends(get_principal),
    registry: EngineRegistry = Depends(get_registry),
) -> UserEngine:
    """Engine for a user or one of their paired devices."""
    return _engine_for(registry, principal.user.id)


def _engine_for(registry: EngineRegistry, user_id: int) -> UserEngine:
    try:
        return registry.get(user_id)
    except AccountClosed:
        # Deleted while this request was on its way in.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
