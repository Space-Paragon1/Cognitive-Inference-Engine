"""
Focus Mode — one student's focus sessions: notification suppression and the
tab-blocking signal the browser extension polls (it does the blocking).

Each session has an id and a start time. It can be extended, or have tab
blocking switched, without starting over, and it holds the student's passes:
3 per session, each letting one blocked site through for 5 minutes. With a
store, sessions are saved, so a running one survives an engine restart.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Optional

from ..db.sessions import FOCUS, TimerSession, TimerSessionStore, new_session_id
from .notifications import NotificationController

MAX_PASSES = 3
PASS_SECONDS = 5 * 60


def _now() -> float:
    """The clock (tests replace it)."""
    return time.time()


class FocusError(Exception):
    """A change that needs a running session, or a pass that isn't available."""


class NotActive(FocusError):
    def __init__(self) -> None:
        super().__init__("No focus session is running")


class NoPassesLeft(FocusError):
    def __init__(self) -> None:
        super().__init__(f"All {MAX_PASSES} passes for this focus session are used")


@dataclass
class FocusState:
    active: bool = False
    session_id: Optional[str] = None
    started_at: Optional[float] = None
    duration_minutes: int = 25           # with any time added
    added_minutes: int = 0
    block_tabs: bool = True
    reason: str = ""
    passes_used: int = 0
    passes: Dict[str, float] = field(default_factory=dict)   # site -> pass ends (epoch s)

    def elapsed_minutes(self) -> float:
        if not self.started_at:
            return 0.0
        return max(0.0, (_now() - self.started_at) / 60.0)

    def is_expired(self) -> bool:
        return self.active and self.elapsed_minutes() >= self.duration_minutes

    @property
    def ends_at(self) -> Optional[float]:
        return self.started_at + self.duration_minutes * 60 if self.started_at else None

    @property
    def passes_left(self) -> int:
        return max(0, MAX_PASSES - self.passes_used)

    def active_passes(self) -> Dict[str, float]:
        """Passes still running, by site."""
        now = _now()
        return {site: until for site, until in self.passes.items() if until > now}


class FocusModeController:
    """
    One user's focus mode. ``control_os_notifications`` toggles Do Not Disturb
    on the machine the engine runs on, which only makes sense when the engine
    runs locally on the student's own computer (never on a hosted server).
    """

    def __init__(
        self,
        control_os_notifications: bool = True,
        store: Optional[TimerSessionStore] = None,
        user_id: Optional[int] = None,
    ):
        self._notif = NotificationController() if control_os_notifications else None
        self._store = store
        self._user_id = user_id
        self.state = FocusState()
        self._restore()

    @property
    def is_busy(self) -> bool:
        return self.state.active

    # ── Sessions ──────────────────────────────────────────────────────────

    def activate(
        self, duration_minutes: int = 25, reason: str = "", block_tabs: bool = True
    ) -> FocusState:
        """Start a new session. One that is running ends first."""
        self.tick()
        if self.state.active:
            self._finish(_now())
        self.state = FocusState(
            active=True,
            session_id=new_session_id(),
            started_at=_now(),
            duration_minutes=duration_minutes,
            block_tabs=block_tabs,
            reason=reason,
        )
        if self._store:
            self._store.add(self._user_id, self._as_session())
        if self._notif:
            self._notif.suppress()
        return self.state

    def deactivate(self) -> FocusState:
        self.tick()                       # one whose time is up ends at its planned end
        if self.state.active:
            self._finish(_now())
        if self._notif:
            self._notif.allow()
        return self.state

    def tick(self) -> FocusState:
        """Call periodically; ends a session when its time is up (at its planned end)."""
        if self.state.is_expired():
            self._finish(self.state.ends_at)
            if self._notif:
                self._notif.allow()
        return self.state

    def extend(self, minutes: int) -> FocusState:
        """Add time to the running session; it keeps its id, start and passes."""
        self.require_active()
        self.state.duration_minutes += minutes
        self.state.added_minutes += minutes
        self._save()
        return self.state

    def set_block_tabs(self, on: bool) -> FocusState:
        """Turn tab blocking on or off for the running session."""
        self.require_active()
        self.state.block_tabs = on
        self._save()
        return self.state

    # ── Passes ────────────────────────────────────────────────────────────

    def take_pass(self, site: str) -> FocusState:
        """Let ``site`` through for 5 minutes. Asking again while its pass runs is
        free; once a pass has ended, another one counts."""
        self.require_active()
        if site in self.state.active_passes():
            return self.state
        if self.state.passes_used >= MAX_PASSES:
            raise NoPassesLeft()
        self.state.passes = {**self.state.active_passes(), site: _now() + PASS_SECONDS}
        self.state.passes_used += 1
        self._save()
        return self.state

    def end_pass(self, site: str) -> FocusState:
        """End a pass early ("Back to work now"). The pass still counts."""
        if site in self.state.passes:
            self.state.passes = {s: u for s, u in self.state.passes.items() if s != site}
            self._save()
        return self.state

    # ── Internals ─────────────────────────────────────────────────────────

    def require_active(self) -> None:
        """Raise NotActive unless a session is running (ending one whose time is up)."""
        self.tick()
        if not self.state.active:
            raise NotActive()

    def _finish(self, at: Optional[float]) -> None:
        self.state.active = False
        self.state.passes = {}
        self._save(ended_at=at)

    def _as_session(self, ended_at: Optional[float] = None) -> TimerSession:
        s = self.state
        return TimerSession(
            id=s.session_id or "",
            kind=FOCUS,
            started_at=s.started_at or _now(),
            ended_at=ended_at,
            planned_minutes=s.duration_minutes,
            added_minutes=s.added_minutes,
            block_tabs=s.block_tabs,
            reason=s.reason,
            passes_used=s.passes_used,
            passes=dict(s.passes),
        )

    def _save(self, ended_at: Optional[float] = None) -> None:
        if self._store and self.state.session_id:
            self._store.save(self._user_id, self._as_session(ended_at))

    def _restore(self) -> None:
        """Pick up a session that was running when the engine last stopped. One
        whose time ran out meanwhile is closed at its planned end."""
        if not self._store:
            return
        now = _now()
        for s in self._store.running(self._user_id, FOCUS):
            planned = s.planned_minutes or 25
            end = s.started_at + planned * 60
            if end > now and not self.state.active:
                self.state = FocusState(
                    active=True,
                    session_id=s.id,
                    started_at=s.started_at,
                    duration_minutes=planned,
                    added_minutes=s.added_minutes,
                    block_tabs=s.block_tabs,
                    reason=s.reason,
                    passes_used=s.passes_used,
                    passes=dict(s.passes),
                )
                if self._notif:
                    self._notif.suppress()
            else:
                s.ended_at = min(end, now)
                self._store.save(self._user_id, s)
