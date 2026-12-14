"""
Phone receiver: events from the CLR Android app when the student turns on
"This phone" (Settings → Connected sources). The app reads Android's usage
history (usage access, which the student grants in Android's settings) and
sends which app came to the front and when the screen turned on or off.
Nothing from inside an app is read.
"""

from __future__ import annotations

import time
from typing import Any, Dict

from ...inference.signal_processor import TelemetryEvent

_EVENT_MAP: Dict[str, str] = {
    "APP_FOREGROUND": "window_change",
    "SCREEN_OFF": "idle_start",
    "SCREEN_ON": "idle_end",
}

MAX_APP_NAME = 100


def parse_phone_event(payload: Dict[str, Any]) -> TelemetryEvent | None:
    """
    Parse a phone event payload.

    Expected shape:
    {
        "type": "APP_FOREGROUND",
        "timestamp": 1700000000.123,
        "data": { "app": "Instagram" }
    }
    """
    internal_type = _EVENT_MAP.get(payload.get("type", ""))
    if not internal_type:
        return None

    timestamp = float(payload.get("timestamp", time.time()))
    metadata: Dict[str, Any] = {}
    if internal_type == "window_change":
        app = payload.get("data", {}).get("app")
        metadata["app"] = str(app)[:MAX_APP_NAME] if app else "unknown"

    return TelemetryEvent(
        source="phone",
        event_type=internal_type,
        timestamp=timestamp,
        metadata=metadata,
    )
