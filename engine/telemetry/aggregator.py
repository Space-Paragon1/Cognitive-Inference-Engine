"""
Telemetry Aggregator — receives one user's events from all sources, pushes
them to the SignalProcessor, and writes enriched entries to the
CognitiveTimeline: its own inference ticks, and the source events the event
log keeps (see event_log.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import asdict
from typing import Callable, List, Optional, Sequence

from ..config import config
from ..inference.context_classifier import CognitiveContext, ContextClassifier
from ..inference.load_estimator import LoadEstimate
from ..inference.ml_estimator import MLLoadEstimator
from ..inference.signal_processor import SignalFeatures, SignalProcessor, TelemetryEvent
from ..settings import SettingsProvider, defaults_provider
from .event_log import EventLog
from .timeline import CognitiveTimeline, TimelineEntry

log = logging.getLogger(__name__)

# Confidence also depends on how much was observed: fewer than this many
# events in the window scales confidence down proportionally.
_EVENTS_FOR_FULL_CONFIDENCE = 20

_NO_DATA = LoadEstimate(score=0.0, intrinsic=0.0, extraneous=0.0, germane=0.0, confidence=0.0)


class TelemetryAggregator:
    """
    Central bus for one user's telemetry.

    Usage:
        agg = TelemetryAggregator(timeline, user_id=42)
        agg.push_event(TelemetryEvent(source="browser", event_type="tab_switch"))
        agg.tick()
        state = agg.current_state()
    """

    def __init__(
        self,
        timeline: CognitiveTimeline,
        user_id: Optional[int] = None,
        settings: Optional[SettingsProvider] = None,
    ):
        self._timeline = timeline
        self._user_id = user_id
        self._settings = settings or defaults_provider
        self._processor = SignalProcessor(window_seconds=config.load_history_window_s)
        self._estimator = MLLoadEstimator()   # auto-falls back to v1 if no usable model
        self._classifier = ContextClassifier()
        self._latest_estimate: Optional[LoadEstimate] = None
        self._latest_context: CognitiveContext = CognitiveContext.UNKNOWN
        self._active = False
        self._latest_features: Optional[SignalFeatures] = None
        self._listeners: list[Callable] = []
        self._lock = threading.Lock()
        self._event_log = EventLog(user_id)

    @property
    def using_ml_model(self) -> bool:
        return self._estimator.using_ml_model

    # ------------------------------------------------------------------
    # Event ingestion
    # ------------------------------------------------------------------

    def push_event(self, event: TelemetryEvent) -> None:
        self.push_events([event])

    def push_events(self, events: Sequence[TelemetryEvent]) -> None:
        """Feed events to inference and keep the discrete ones in the event log,
        in one write, with the load and context at the time."""
        with self._lock:
            for event in events:
                self._processor.push(event)
            est = self._latest_estimate
            load = est.score if est is not None and self._active else 0.0
            entries = self._event_log.entries(events, load, self._latest_context.value)
        if not entries:
            return
        try:
            self._timeline.append_many(entries)
        except Exception:
            # The log is a record, not an input: inference carries on without it.
            log.warning("Couldn't store %d source events", len(entries), exc_info=True)

    async def push_event_async(self, event: TelemetryEvent) -> None:
        """Non-blocking ingestion from async contexts."""
        await self.push_events_async([event])

    async def push_events_async(self, events: Sequence[TelemetryEvent]) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.push_events, list(events))

    # ------------------------------------------------------------------
    # Inference tick (called by the main loop)
    # ------------------------------------------------------------------

    def tick(self, sink: Optional[List[TimelineEntry]] = None) -> LoadEstimate:
        """
        Work out the load now and tell the listeners. The reading is written to
        the timeline, or added to ``sink`` for the caller to write with the
        other students' (one transaction a round instead of one each).
        """
        with self._lock:
            self._processor.session_gap_s = (
                float(self._settings()["session_gap_minutes"]) * 60.0
            )
            active = self._processor.has_recent_activity()
            n_events = len(self._processor._events)
            features: SignalFeatures = self._processor.extract_features()

        if active:
            estimate = self._estimator.estimate(features)
            estimate.confidence = round(
                estimate.confidence * min(n_events / _EVENTS_FOR_FULL_CONFIDENCE, 1.0), 4
            )
            context = self._classifier.classify(features, estimate.score)
        else:
            # Nothing observed for a whole window: report "no data" rather than
            # running the estimator on zeros (which would also skew its smoothing).
            estimate = _NO_DATA
            context = CognitiveContext.UNKNOWN

        self._latest_estimate = estimate
        self._latest_context = context
        self._latest_features = features if active else None
        self._active = active

        # Only persist ticks while the user is actually being observed, so an
        # idle account does not write a row every couple of seconds forever.
        if active:
            entry = TimelineEntry(
                id=None,
                timestamp=time.time(),
                source="engine",
                event_type="inference_tick",
                load_score=estimate.score,
                context=context.value,
                metadata_json=json.dumps(
                    {
                        "intrinsic": estimate.intrinsic,
                        "extraneous": estimate.extraneous,
                        "germane": estimate.germane,
                        "confidence": estimate.confidence,
                    }
                ),
                user_id=self._user_id,
            )
            if sink is None:
                self._timeline.append(entry)
            else:
                sink.append(entry)

        # Notify registered listeners (task queue, focus, Pomodoro)
        for listener in self._listeners:
            try:
                listener(estimate, context)
            except Exception:
                pass

        return estimate

    # ------------------------------------------------------------------
    # State access
    # ------------------------------------------------------------------

    @property
    def latest_estimate(self) -> Optional[LoadEstimate]:
        return self._latest_estimate

    @property
    def latest_context(self) -> CognitiveContext:
        return self._latest_context

    def current_state(self) -> dict:
        est = self._latest_estimate
        with self._lock:
            sources = self._processor.source_last_seen()
        return {
            "load_score": est.score if est else 0.0,
            "context": self._latest_context.value,
            "confidence": est.confidence if est else 0.0,
            "breakdown": {
                "intrinsic": est.intrinsic if est else 0.0,
                "extraneous": est.extraneous if est else 0.0,
                "germane": est.germane if est else 0.0,
            },
            "timestamp": time.time(),
            "estimator": "ml" if self._estimator.using_ml_model else "v1",
            "active": self._active,
            "sources": sources,
        }

    def label_snapshot(self) -> dict:
        """What CLR estimated just now and the features it estimated from, to keep
        next to a "How loaded do you feel?" check-in. ``active`` is False (and
        there are no features) when there's no reading."""
        state = self.current_state()
        features = self._latest_features
        return {
            "active": bool(state["active"]),
            "load_score": state["load_score"],
            "context": state["context"],
            "confidence": state["confidence"],
            "estimator": state["estimator"],
            "features": (
                {k: round(float(v), 6) for k, v in asdict(features).items() if k != "timestamp"}
                if features is not None
                else None
            ),
        }

    def register_listener(self, fn: Callable) -> None:
        """Register a callback(estimate, context) called on every tick."""
        self._listeners.append(fn)
