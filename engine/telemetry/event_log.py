"""
The event log: which source events the timeline keeps, and what of them.

Discrete events (tab and window switches, idle, compile errors and passing
builds, saves, debugging, LMS pages) are stored with their type and at most
one name: the site (its host, never the page) or the app. Nothing else is
kept: no URLs, page or window titles, file names, commands or course names.

Typing and scrolling are continuous signals rather than events, so they
aren't stored; their effect shows in the load. A student's log takes at most
``MAX_PER_MINUTE`` events a minute, so a misbehaving plugin can't flood it.
"""

from __future__ import annotations

import json
import time
from typing import Dict, List, Optional, Sequence
from urllib.parse import urlparse

from ..inference.signal_processor import TelemetryEvent
from .timeline import TimelineEntry

KEPT_TYPES = frozenset({
    "tab_switch",
    "navigation",
    "window_change",
    "idle_start",
    "idle_end",
    "compile_error",
    "compile_success",
    "file_save",
    "debug_start",
    "debug_stop",
    "terminal_cmd",
})

MAX_PER_MINUTE = 120
_MAX_NAME = 64
# Plugins buffer events while offline; older or future timestamps are clamped to now.
_MAX_AGE_S = 86_400
_MAX_AHEAD_S = 60


def site_of(url: object) -> Optional[str]:
    """The host of a web address, without "www.": never the path or query."""
    if not isinstance(url, str) or not url:
        return None
    try:
        parts = urlparse(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    return host.lower().removeprefix("www.")[:253]


def _name(value: object, unknown: str) -> Optional[str]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:_MAX_NAME] if value and value != unknown else None


def log_metadata(event: TelemetryEvent) -> Dict[str, str]:
    """What the log keeps besides the type: {"site": host}, {"app": name} or nothing."""
    m = event.metadata or {}
    site = site_of(m.get("to_url") or m.get("url"))
    if site:
        return {"site": site}
    if event.source in ("desktop", "phone") and event.event_type == "window_change":
        app = _name(m.get("app"), "unknown")
        return {"app": app} if app else {}
    if event.source == "lms":
        lms = _name(m.get("lms"), "lms")                # the platform, e.g. "canvas"
        return {"app": lms} if lms else {}
    return {}


class EventLog:
    """One student's log: turns their events into timeline rows, within the cap."""

    def __init__(self, user_id: Optional[int], max_per_minute: int = MAX_PER_MINUTE):
        self._user_id = user_id
        self._max = max_per_minute
        self._minute: Optional[int] = None
        self._count = 0

    def entries(
        self, events: Sequence[TelemetryEvent], load: float, context: str
    ) -> List[TimelineEntry]:
        now = time.time()
        minute = int(now // 60)
        if minute != self._minute:
            self._minute, self._count = minute, 0
        out: List[TimelineEntry] = []
        for e in events:
            if e.event_type not in KEPT_TYPES:
                continue
            if self._count >= self._max:
                break
            self._count += 1
            ts = e.timestamp if now - _MAX_AGE_S <= e.timestamp <= now + _MAX_AHEAD_S else now
            out.append(
                TimelineEntry(
                    id=None,
                    timestamp=ts,
                    source=e.source,
                    event_type=e.event_type,
                    load_score=load,
                    context=context,
                    metadata_json=json.dumps(log_metadata(e)),
                    user_id=self._user_id,
                )
            )
        return out
