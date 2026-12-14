"""
Per-user tunable settings, stored in the ``user_settings`` table.

    store = SettingsStore(engine)
    store.get(user_id)                       # full dict, defaults filled in
    store.update(user_id, {"session_gap_minutes": 15})

Reads are cached in memory (settings are read on every inference tick); the
cache is updated on write, so a single engine process always sees fresh values.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.engine import Engine

from .db.connection import user_settings_table

# A starter list of common distractions; the student edits it in Settings.
DEFAULT_BLOCKED_SITES: List[str] = [
    "youtube.com", "reddit.com", "x.com", "instagram.com",
    "tiktok.com", "facebook.com", "netflix.com",
]
MAX_BLOCKED_SITES = 100

DEFAULTS: Dict[str, Any] = {
    "short_break_seconds": 300,      # 5 min short break
    "long_break_seconds":  1200,     # 20 min long break
    "high_load_threshold": 0.75,     # load >= this → "high"
    "fatigue_threshold":   0.85,     # load >= this → "fatigue / overload"
    "session_gap_minutes": 10,       # idle gap that splits sessions
    "dnd_enabled":         False,    # Do Not Disturb, set with POST /actions/dnd
    # How often the app asks "How loaded do you feel?" (minutes); 0 = it doesn't.
    "check_in_every_minutes": 0,
    # Sites focus mode covers when tab blocking is on (and their subdomains).
    "blocked_sites":       DEFAULT_BLOCKED_SITES,
}

_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$"
)


def normalize_site(raw: str) -> Optional[str]:
    """A site address as the student typed or pasted it, reduced to its host
    ("https://www.Reddit.com/r/x" -> "reddit.com"). None if it isn't one."""
    text = str(raw).strip().lower()
    if not text:
        return None
    if "://" not in text:
        text = "http://" + text
    try:
        host = urlsplit(text).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.rstrip(".")
    try:
        # Names in other scripts are kept in their ASCII form, as browsers report them.
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    if host.startswith("www."):
        host = host[4:]
    return host if _HOSTNAME.match(host) else None


SettingsProvider = Callable[[], Dict[str, Any]]


def defaults_provider() -> Dict[str, Any]:
    """Provider for code paths with no user (unit tests, scripts)."""
    return copy.deepcopy(DEFAULTS)


def coerce(values: Dict[str, Any]) -> Dict[str, Any]:
    """Keep known keys only and coerce each to its default's type."""
    out: Dict[str, Any] = {}
    for k, v in values.items():
        if k in DEFAULTS:
            if isinstance(DEFAULTS[k], bool):
                if isinstance(v, bool):  # bool("false") would be True
                    out[k] = v
                continue
            if isinstance(DEFAULTS[k], list):
                if isinstance(v, list):  # list("abc") would be ["a", "b", "c"]
                    out[k] = [str(x) for x in v]
                continue
            try:
                out[k] = type(DEFAULTS[k])(v)
            except (TypeError, ValueError):
                continue
    return out


class SettingsStore:
    def __init__(self, engine: Engine):
        self._engine = engine
        self._cache: Dict[int, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def get(self, user_id: int) -> Dict[str, Any]:
        """Return a copy of the user's settings with defaults filled in."""
        with self._lock:
            cached = self._cache.get(user_id)
        if cached is not None:
            return copy.deepcopy(cached)

        with self._engine.connect() as conn:
            row = conn.execute(
                select(user_settings_table.c.settings_json).where(
                    user_settings_table.c.user_id == user_id
                )
            ).fetchone()
        merged = copy.deepcopy(DEFAULTS)
        if row is not None:
            try:
                merged.update(coerce(json.loads(row.settings_json)))
            except (ValueError, TypeError):
                pass  # malformed row → defaults
        with self._lock:
            self._cache[user_id] = merged
        return copy.deepcopy(merged)

    def update(self, user_id: int, patch: Dict[str, Any]) -> Dict[str, Any]:
        """Apply a partial update (unknown keys ignored) and return full settings."""
        merged = self.get(user_id)
        merged.update(coerce(patch))
        payload = json.dumps(merged)
        now = time.time()
        with self._engine.begin() as conn:
            updated = conn.execute(
                user_settings_table.update()
                .where(user_settings_table.c.user_id == user_id)
                .values(settings_json=payload, updated_at=now)
            )
            if updated.rowcount == 0:
                conn.execute(
                    user_settings_table.insert().values(
                        user_id=user_id, settings_json=payload, updated_at=now
                    )
                )
        with self._lock:
            self._cache[user_id] = merged
        return copy.deepcopy(merged)

    def provider_for(self, user_id: int) -> SettingsProvider:
        return lambda: self.get(user_id)
