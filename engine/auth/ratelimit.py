"""
Tiny in-memory sliding-window rate limiter for the auth endpoints.

In-memory is enough for a single engine process (local or one Railway
instance). If the API is ever scaled horizontally, move this to Redis.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request, status

from ..config import config

_MAX_KEYS = 10_000


class RateLimiter:
    def __init__(self, limit: int, window_s: float):
        self.limit = limit
        self.window_s = window_s
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> Optional[float]:
        """
        Record an attempt. Returns None if allowed, or the number of seconds
        until the next attempt would be allowed.
        """
        now = time.time()
        cutoff = now - self.window_s
        with self._lock:
            if len(self._hits) > _MAX_KEYS:
                self._prune(cutoff)
            q = self._hits.setdefault(key, deque())
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.limit:
                return max(q[0] + self.window_s - now, 1.0)
            q.append(now)
            return None

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _prune(self, cutoff: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] < cutoff]:
            del self._hits[k]


def default_limiters() -> Dict[str, RateLimiter]:
    return {
        "login_email": RateLimiter(10, 15 * 60),
        "login_ip": RateLimiter(50, 15 * 60),
        "register_ip": RateLimiter(20, 60 * 60),
        "forgot_email": RateLimiter(5, 60 * 60),
        "forgot_ip": RateLimiter(20, 60 * 60),
        "claim_ip": RateLimiter(20, 15 * 60),
        "reset_ip": RateLimiter(30, 15 * 60),
        "export_user": RateLimiter(10, 60 * 60),
        "delete_user": RateLimiter(5, 15 * 60),
        "verify_send_user": RateLimiter(5, 60 * 60),
        "verify_ip": RateLimiter(30, 15 * 60),
        # Per refresh token: an app refreshes every 15 minutes or so; this only
        # stops a loop. (Guessing a token isn't possible: they are 256-bit.)
        "refresh_token": RateLimiter(30, 15 * 60),
        "feedback_user": RateLimiter(5, 60 * 60),
        # Check-ins: one every few minutes at most is plenty; this stops a loop.
        "check_in_user": RateLimiter(30, 60 * 60),
        # Registering a phone for push: on each app start at most. A test push
        # goes to the student's own phones; a few an hour is plenty.
        "push_register_user": RateLimiter(60, 60 * 60),
        "push_test_user": RateLimiter(5, 15 * 60),
        # "Not helpful" on a week's reflection, and Undo: a few times a week at most.
        "reflection_user": RateLimiter(30, 60 * 60),
        # Signing out is rare, so a whole campus behind one address won't reach it.
        "logout_ip": RateLimiter(120, 15 * 60),
        # Reading the account, listing sign-ins, signing out elsewhere: per account.
        "account_user": RateLimiter(300, 15 * 60),
        # Crash reports from the apps (engine/api/errors.py): no sign-in needed.
        "app_error_ip": RateLimiter(30, 60 * 60),
    }


def client_ip(request: Request) -> str:
    """
    Client address. Behind Railway's proxy the real client is the right-most
    X-Forwarded-For entry (the one the proxy appended; earlier entries are
    client-supplied and spoofable). Locally, use the socket address.
    """
    if config.is_production:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def enforce(request: Request, bucket: str, key: str) -> None:
    """Raise 429 if ``key`` has exceeded the limit for ``bucket``."""
    limiter: RateLimiter = request.app.state.rate_limiters[bucket]
    retry_after = limiter.hit(key)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(int(retry_after))},
        )
