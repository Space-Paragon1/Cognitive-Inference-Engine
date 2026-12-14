"""
/settings — read and update the signed-in user's tunable settings.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from ...auth.service import get_current_user
from ...db.users import UserRecord
from ...settings import DEFAULTS, MAX_BLOCKED_SITES, SettingsStore, normalize_site

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingsPatch(BaseModel):
    short_break_seconds: Optional[int]   = Field(None, ge=60,   le=900)
    long_break_seconds:  Optional[int]   = Field(None, ge=300,  le=3600)
    high_load_threshold: Optional[float] = Field(None, ge=0.4,  le=0.95)
    fatigue_threshold:   Optional[float] = Field(None, ge=0.5,  le=0.99)
    session_gap_minutes: Optional[int]   = Field(None, ge=2,    le=60)
    # "How loaded do you feel?": 0 (never asks), or every 30, 60 or 120 minutes.
    check_in_every_minutes: Optional[Literal[0, 30, 60, 120]] = None
    # The whole list: send every site to keep. Each is cleaned up to its host.
    blocked_sites: Optional[List[str]] = Field(None, max_length=MAX_BLOCKED_SITES)

    @field_validator("blocked_sites")
    @classmethod
    def _clean_sites(cls, sites: Optional[List[str]]) -> Optional[List[str]]:
        if sites is None:
            return None
        clean: List[str] = []
        bad: List[str] = []
        for raw in sites:
            host = normalize_site(raw)
            if host is None:
                bad.append(raw)
            elif host not in clean:
                clean.append(host)
        if bad:
            raise ValueError(f"Not a site address: {', '.join(repr(b) for b in bad[:3])}")
        return clean


def _store(request: Request) -> SettingsStore:
    return request.app.state.settings_store


@router.get("")
def read_settings(
    user: UserRecord = Depends(get_current_user),
    store: SettingsStore = Depends(_store),
):
    """Return the user's settings with the defaults for reference."""
    return {"settings": store.get(user.id), "defaults": DEFAULTS}


@router.put("")
def write_settings(
    patch: SettingsPatch,
    user: UserRecord = Depends(get_current_user),
    store: SettingsStore = Depends(_store),
):
    """Apply a partial update. The fatigue threshold must stay above the high-load one."""
    data = {k: v for k, v in patch.model_dump().items() if v is not None}
    merged = {**store.get(user.id), **data}
    if merged["fatigue_threshold"] <= merged["high_load_threshold"]:
        raise HTTPException(
            status_code=422,
            detail="fatigue_threshold must be greater than high_load_threshold",
        )
    return {"settings": store.update(user.id, data)}
