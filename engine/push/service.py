"""
Push alerts: the engine watches each student's load as it ticks and, when it has
stayed high, sends "Your load has been high for a while" to their phones through
Firebase. It reaches the phone with the app closed, which the app's own alert
can't.

The rule is the app's (components/Alerts/Alerts.tsx): three readings in a row
above the student's fatigue line, each with confidence of at least 0.5. Nothing
is sent while Do Not Disturb is on or during a Pomodoro break, nor to a phone
where the student turned the alert off. A phone hears it at most once every
REPEAT_S while load stays high.

Sending happens on one background thread, so a slow Firebase never holds up a tick.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from ..db.push_tokens import PushTokenStore
from .fcm import FcmClient

log = logging.getLogger(__name__)

HOLD_TICKS = 3
MIN_CONFIDENCE = 0.5
REPEAT_S = 15 * 60
OVERLOAD_TITLE = "Your load has been high for a while"


def _minutes(m: int) -> str:
    return f"{m} minute{'' if m == 1 else 's'}"


def overload_body(fatigue: float, minutes: int) -> str:
    line = f"{round(fatigue * 100)}%"
    if minutes >= 1:
        return f"Above {line} for {_minutes(minutes)}. A short break could help."
    return f"Above {line}. A short break could help."


@dataclass
class _Watch:
    count: int = 0
    since: float = 0.0
    last: float = field(default=float("-inf"))


class OverloadWatch:
    """Decides when a student's load has stayed high long enough to alert."""

    def __init__(self, repeat_s: float = REPEAT_S):
        self._repeat_s = repeat_s
        self._users: Dict[int, _Watch] = {}
        self._lock = threading.Lock()

    def observe(
        self, user_id: int, load: float, confidence: float, fatigue: float,
        muted: bool, resting: bool, now: float,
    ) -> Optional[str]:
        """The alert's text when one is due now, else None."""
        with self._lock:
            w = self._users.setdefault(user_id, _Watch())
            if load > fatigue and confidence >= MIN_CONFIDENCE:
                if w.count == 0:
                    w.since = now
                w.count += 1
            else:
                w.count = 0
            if w.count < HOLD_TICKS or now - w.last < self._repeat_s:
                return None
            # Counted as said even when muted, as in the app: turning Do Not
            # Disturb off doesn't set off an alert that was held back.
            w.last = now
            if muted or resting:
                return None
            return overload_body(fatigue, int((now - w.since) // 60))

    def forget(self, user_id: int) -> None:
        with self._lock:
            self._users.pop(user_id, None)


@dataclass
class _Job:
    user_id: int
    title: str
    body: str
    tag: str
    kind: str


class PushService:
    def __init__(
        self, store: PushTokenStore, client: Optional[FcmClient],
        watch: Optional[OverloadWatch] = None, clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.client = client
        self.watch = watch or OverloadWatch()
        self._clock = clock
        self._jobs: "queue.Queue[Optional[_Job]]" = queue.Queue(maxsize=1000)
        self._worker: Optional[threading.Thread] = None

    @property
    def configured(self) -> bool:
        return self.client is not None

    # ------------------------------------------------------------------
    # Called on every tick (from EngineRegistry)
    # ------------------------------------------------------------------

    def on_tick(
        self, user_id: int, load: float, confidence: float, fatigue: float,
        muted: bool, resting: bool,
    ) -> None:
        if self.client is None:
            return
        body = self.watch.observe(
            user_id, load, confidence, fatigue, muted, resting, self._clock()
        )
        if body is not None:
            self.enqueue(user_id, OVERLOAD_TITLE, body, tag="overload", kind="overload")

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------

    def enqueue(self, user_id: int, title: str, body: str, tag: str, kind: str) -> None:
        self._start()
        try:
            self._jobs.put_nowait(_Job(user_id, title, body, tag, kind))
        except queue.Full:
            log.warning("Push queue full; dropping an alert")

    def send_now(self, user_id: int, title: str, body: str, tag: str, kind: str) -> List[bool]:
        """Send to each of the student's phones now; one True per phone reached."""
        if self.client is None:
            return []
        results = []
        for t in self.store.tokens_for(user_id):
            if kind == "overload" and not t.overload:
                continue
            r = self.client.send(t.token, title, body, tag=tag, data={"kind": kind})
            if r.gone:
                self.store.forget(t.token)
            elif not r.ok:
                log.warning("Push to a %s phone failed: %s", t.platform, r.detail)
            results.append(r.ok)
        return results

    def _start(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._run, name="clr-push", daemon=True)
            self._worker.start()

    def _run(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            try:
                self.send_now(job.user_id, job.title, job.body, job.tag, job.kind)
            except Exception:
                log.exception("Sending a push failed")
            finally:
                self._jobs.task_done()

    def drain(self, timeout: float = 5.0) -> None:
        """Wait for queued pushes to go (tests, shutdown)."""
        end = time.time() + timeout
        while self._jobs.unfinished_tasks and time.time() < end:
            time.sleep(0.01)

    def stop(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            self._jobs.put(None)
            self._worker.join(timeout=2)
