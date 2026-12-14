"""
Error monitoring without an outside service.

The engine keeps the last hour of its own failures (requests that ended in a
5xx, or raised) and of crashes the apps report, in memory only. /health shows
how many there were, and the uptime check (scripts/uptime_check.py) opens a
GitHub issue when there are too many. Each one is also written to the log, so
Railway's logs have the details.

Nothing here is saved, and an app's report carries only where it happened, the
error's name and message, and the app's version: never the student's data.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..auth.ratelimit import client_ip, enforce

log = logging.getLogger(__name__)

WINDOW_S = 3600.0
_MAX_KEPT = 500
_APPS = ("web", "android", "ios", "extension", "vscode", "desktop")


@dataclass(frozen=True)
class RecordedError:
    at: float
    source: str  # "engine" or one of _APPS
    where: str  # the route, or the app's screen
    kind: str  # the exception's or error's name


class ErrorLog:
    """The last hour of errors, oldest first."""

    def __init__(self, window_s: float = WINDOW_S, clock=time.time):
        self._window_s = window_s
        self._clock = clock
        self._errors: Deque[RecordedError] = deque(maxlen=_MAX_KEPT)

    def record(self, source: str, where: str, kind: str) -> None:
        self._errors.append(RecordedError(self._clock(), source, where, kind))

    def recent(self) -> list[RecordedError]:
        cutoff = self._clock() - self._window_s
        while self._errors and self._errors[0].at < cutoff:
            self._errors.popleft()
        return list(self._errors)

    def summary(self) -> dict:
        recent = self.recent()
        return {
            "engine": sum(1 for e in recent if e.source == "engine"),
            "apps": sum(1 for e in recent if e.source != "engine"),
        }


def route_of(request: Request) -> str:
    """The route's template ("/devices/{device_id}"), so ids never reach the log."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return f"{request.method} {path or 'unmatched'}"


# ---------------------------------------------------------------------------
# Crash reports from the apps
# ---------------------------------------------------------------------------


class AppErrorReport(BaseModel):
    source: str = Field(..., description=f"Which app: one of {', '.join(_APPS)}")
    where: str = Field("", max_length=100, description="The screen or part of the app")
    kind: str = Field(..., max_length=100, description='The error\'s name, e.g. "TypeError"')
    message: str = Field("", max_length=300, description="The error's message")
    version: str = Field("", max_length=40, description="The app's version")


router = APIRouter(tags=["health"])


@router.post("/errors", status_code=204)
def report_app_error(body: AppErrorReport, request: Request) -> None:
    """
    An app reports a crash. No sign-in is needed, since an app can fail before
    or during sign-in; each address may send 30 an hour.
    """
    enforce(request, "app_error_ip", client_ip(request))
    source = body.source if body.source in _APPS else "web"
    errors: Optional[ErrorLog] = getattr(request.app.state, "errors", None)
    if errors is not None:
        errors.record(source, body.where, body.kind)
    log.warning(
        "App error from %s %s at %s: %s: %s",
        source,
        body.version or "?",
        body.where or "?",
        body.kind,
        body.message,
    )
