"""
FastAPI application — cognitive load router API.
Runs on http://127.0.0.1:8765 by default.

All state lives on app.state, so each call to create_app() produces a fully
independent instance with no shared module-level globals. Cognitive state is
per user: app.state.engines holds one UserEngine per active account.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..auth.email import describe as describe_outbox
from ..auth.email import outbox_from_env
from ..auth.ratelimit import default_limiters
from ..config import config
from ..db.check_ins import CheckInStore
from ..db.connection import get_engine, init_db, reset_engine
from ..db.devices import DevicesDB
from ..db.feedback import FeedbackStore
from ..db.pauses import DirectivePauseStore
from ..db.push_tokens import PushTokenStore
from ..db.reflection_feedback import ReflectionFeedbackStore
from ..db.sessions import TimerSessionStore
from ..db.sign_ins import SignInsDB
from ..db.site_blocks import SiteBlockStore
from ..db.tasks import TaskStore
from ..db.users import UsersDB
from ..inference.ml_estimator import _MODEL_PATH, load_bundled_model
from ..push.fcm import FcmClient, ServiceAccountError, load_service_account
from ..push.service import PushService
from ..runtime import EngineRegistry
from ..settings import SettingsStore
from ..telemetry.timeline import CognitiveTimeline
from .errors import ErrorLog, route_of

log = logging.getLogger(__name__)

VERSION = "0.4.0"

_EVICT_EVERY_S = 60.0
_RETENTION_EVERY_S = 3600.0


# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------

# The engine answers with JSON (and file downloads), never pages, so it allows
# nothing to load or run and can't be framed. The development docs pages load
# Swagger UI from a CDN, so they're left alone.
_API_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}
_DOCS = ("/docs", "/redoc", "/openapi.json")


def security_headers_for(path: str) -> dict:
    headers = {} if path.startswith(_DOCS) else dict(_API_HEADERS)
    if config.is_production:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    # Tokens, account details and exports: never kept by a browser or proxy cache.
    if path.startswith("/auth") or path.startswith("/devices"):
        headers["Cache-Control"] = "no-store"
    return headers


# ---------------------------------------------------------------------------
# Background loop: inference ticks, idle-engine eviction, timeline retention
# ---------------------------------------------------------------------------

def apply_retention(timeline: CognitiveTimeline, now: float) -> None:
    """Thin old inference ticks, delete the oldest load history and old source
    events (see config)."""
    days = config.timeline_downsample_after_days
    if days > 0:
        thinned = timeline.downsample_before(now - days * 86400)
        if thinned:
            log.info("Timeline retention: thinned %d old inference ticks", thinned)
    keep = config.source_events_keep_days
    if keep > 0:
        deleted = timeline.delete_source_events_before(now - keep * 86400)
        if deleted:
            log.info("Timeline retention: deleted %d old source events", deleted)
    history = config.load_history_keep_days
    if history > 0:
        deleted = timeline.delete_inference_ticks_before(now - history * 86400)
        if deleted:
            log.info("Timeline retention: deleted %d inference ticks past %d days",
                     deleted, history)


async def _background_loop(app: FastAPI, interval_ms: int) -> None:
    registry: EngineRegistry = app.state.engines
    timeline: CognitiveTimeline = app.state.timeline
    loop = asyncio.get_running_loop()
    last_evict = last_retention = time.time()
    while True:
        await asyncio.sleep(interval_ms / 1000.0)
        try:
            await loop.run_in_executor(None, registry.tick_all)

            now = time.time()
            if now - last_evict >= _EVICT_EVERY_S:
                last_evict = now
                registry.evict_idle(now)

            if now - last_retention >= _RETENTION_EVERY_S:
                last_retention = now
                await loop.run_in_executor(None, apply_retention, timeline, now)
        except Exception:
            import traceback
            traceback.print_exc()


def _fcm_client():
    """Firebase, when CLR_FIREBASE_SERVICE_ACCOUNT is set; else no pushes."""
    try:
        account = load_service_account(config.firebase_service_account)
    except (ServiceAccountError, OSError) as e:
        log.warning("CLR_FIREBASE_SERVICE_ACCOUNT can't be used (%s), so no pushes are sent", e)
        return None
    if account is None:
        log.info("Push notifications are off (CLR_FIREBASE_SERVICE_ACCOUNT isn't set)")
        return None
    log.info("Push notifications on, through Firebase project %s", account["project_id"])
    return FcmClient(account)


# ---------------------------------------------------------------------------
# Lifespan — initialises and tears down all per-app state
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    config.check_secrets()
    weak = config.weak_secret_warning()
    if weak:
        log.warning(weak)

    db_path = config.data_dir / config.timeline_db
    engine = get_engine(db_path)
    init_db(engine)                              # create tables if not exist
    app.state.db_engine = engine
    app.state.timeline = CognitiveTimeline(engine)
    app.state.users_db = UsersDB(engine)
    app.state.devices_db = DevicesDB(engine)
    app.state.sign_ins_db = SignInsDB(engine)
    app.state.settings_store = SettingsStore(engine)
    app.state.task_store = TaskStore(engine)
    app.state.session_store = TimerSessionStore(engine)
    app.state.pause_store = DirectivePauseStore(engine)
    app.state.feedback_store = FeedbackStore(engine)
    app.state.check_in_store = CheckInStore(engine)
    app.state.reflection_feedback_store = ReflectionFeedbackStore(engine)
    app.state.site_block_store = SiteBlockStore(engine)
    app.state.push = PushService(PushTokenStore(engine), _fcm_client())
    app.state.rate_limiters = default_limiters()
    app.state.outbox = outbox_from_env()
    if app.state.outbox.ready or not config.is_production:
        log.info(describe_outbox(app.state.outbox))
    else:
        log.warning(describe_outbox(app.state.outbox))
    app.state.engines = EngineRegistry(
        timeline=app.state.timeline,
        settings_store=app.state.settings_store,
        task_store=app.state.task_store,
        idle_ttl_s=config.engine_idle_ttl_s,
        # Toggling OS Do Not Disturb only makes sense on the student's own machine.
        control_os_notifications=not config.is_production,
        session_store=app.state.session_store,
        pause_store=app.state.pause_store,
        push=app.state.push,
    )

    task = asyncio.create_task(_background_loop(app, config.inference_interval_ms))

    yield

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    app.state.push.stop()
    reset_engine()


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

# The Android and iPhone apps' own origins (Capacitor's web views), always
# allowed so the apps work whatever CLR_ALLOWED_ORIGINS says. Sign-ins travel
# in the Authorization header, so CORS guards no credentials.
APP_ORIGINS = ("https://localhost", "capacitor://localhost")


def allowed_origins(configured: str) -> list[str]:
    """The configured origins (comma-separated), then the apps' own."""
    origins = [o.strip() for o in configured.split(",") if o.strip()]
    return origins + [o for o in APP_ORIGINS if o not in origins]


def create_app() -> FastAPI:
    # The interactive API docs are for development: a hosted engine doesn't publish them.
    docs = not config.is_production
    app = FastAPI(
        title="Cognitive Load Router",
        description="Cognitive state API for student productivity",
        version=VERSION,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )

    app.state.errors = ErrorLog()

    # Registered before the security headers and CORS, so they wrap it and the
    # 500 it answers with still reaches the app.
    @app.middleware("http")
    async def record_errors(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception as exc:
            request.app.state.errors.record("engine", route_of(request), type(exc).__name__)
            log.exception("Unhandled error in %s", route_of(request))
            return JSONResponse({"detail": "Internal server error"}, status_code=500)
        if response.status_code >= 500:
            request.app.state.errors.record(
                "engine", route_of(request), f"HTTP {response.status_code}"
            )
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in security_headers_for(request.url.path).items():
            response.headers.setdefault(name, value)
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(config.allowed_origins),
        allow_methods=["*"],
        allow_headers=["*"],
        # Sign-ins travel in the Authorization header, never in cookies, so
        # browsers needn't send credentials across origins.
        allow_credentials=False,
    )

    from ..auth.router import router as auth_router
    from .errors import router as errors_router
    from .routers import (
        actions,
        check_ins,
        devices,
        feedback,
        insights,
        push,
        settings,
        state,
        telemetry,
        timeline,
    )

    app.include_router(auth_router)
    app.include_router(devices.router)
    app.include_router(state.router)
    app.include_router(telemetry.router)
    app.include_router(actions.router)
    app.include_router(timeline.router)
    app.include_router(settings.router)
    app.include_router(feedback.router)
    app.include_router(check_ins.router)
    app.include_router(push.router)
    app.include_router(insights.router)
    app.include_router(errors_router)

    @app.get("/health", tags=["health"])
    def health(request: Request):
        """Is the engine up: its version, estimator, deployed commit and recent errors."""
        estimator = "ml" if load_bundled_model(_MODEL_PATH) is not None else "v1"
        registry = getattr(request.app.state, "engines", None)
        return {
            "status": "ok",
            "version": VERSION,
            "estimator": estimator,
            "active_engines": len(registry) if registry is not None else 0,
            # How long the last rounds of ticks took; "late" ones ran past the interval.
            "ticks": (
                registry.tick_stats.summary(config.inference_interval_ms / 1000)
                if registry is not None
                else {"rounds": 0}
            ),
            # The commit Railway deployed, so a rolled-back engine is easy to spot.
            "commit": os.environ.get("RAILWAY_GIT_COMMIT_SHA", "")[:7] or None,
            # Errors in the last hour, from the engine and from the apps' reports.
            "errors_last_hour": request.app.state.errors.summary(),
        }

    return app


app = create_app()
