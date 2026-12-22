"""FastAPI application factory for the BiteSync backend.

No application instance or database is created at module import time.
init_db() runs strictly during application lifespan startup, and the engine
is disposed on shutdown.
"""

import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.routes import (
    analytics,
    campuses,
    catalog,
    combos,
    demo_session,
    groups,
    health,
    swiggy,
)
from app.core.config import Settings, load_settings
from app.core.errors import error_payload, register_exception_handlers
from app.core.logging import configure_logging
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.combo_models import init_combo_db
from app.db.session import create_session_factory, create_sqlite_engine, init_db
from app.services.analytics_service import AnalyticsService
from app.services.catalog_service import LocalSimulatedCatalogProvider
from app.services.combo_ml_service import ComboMLService
from app.services.combo_service import ComboService
from app.services.demo_session_service import DemoSessionService
from app.services.group_service import GroupService
from app.swiggy.adapter import SwiggyCatalogAdapter
from app.swiggy.client import ReadOnlySwiggyMCPClient

MAX_JSON_BODY_BYTES = 16384
_CONTENT_LENGTH_RE = re.compile(rb"[0-9]+")
_PAYLOAD_TOO_LARGE_BODY = json.dumps(
    error_payload("PAYLOAD_TOO_LARGE", "Request body exceeds the maximum allowed size."),
    separators=(",", ":"),
).encode("utf-8")


def _is_json_content_type(raw_value: bytes) -> bool:
    media_type = raw_value.decode("latin-1").split(";", 1)[0].strip().lower()
    if "/" not in media_type:
        return False
    return media_type == "application/json" or media_type.endswith("+json")


class _MaxJsonBodySizeMiddleware:
    """Pure ASGI middleware bounding JSON request bodies to max_bytes."""

    def __init__(self, app: ASGIApp, *, max_bytes: int = MAX_JSON_BODY_BYTES) -> None:
        if type(max_bytes) is not int or max_bytes < 1:
            raise ValueError("max_bytes must be a positive integer.")
        self.app = app
        self.max_bytes = max_bytes

    async def _send_payload_too_large(self, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(_PAYLOAD_TOO_LARGE_BODY)).encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                ],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": _PAYLOAD_TOO_LARGE_BODY,
                "more_body": False,
            }
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = scope.get("headers", ())
        content_types = [value for name, value in headers if name.lower() == b"content-type"]
        if not any(_is_json_content_type(value) for value in content_types):
            await self.app(scope, receive, send)
            return

        content_lengths = [
            value for name, value in headers if name.lower() == b"content-length"
        ]
        if len(content_lengths) == 1:
            raw_length = content_lengths[0].strip()
            if _CONTENT_LENGTH_RE.fullmatch(raw_length) is not None:
                if int(raw_length) > self.max_bytes:
                    await self._send_payload_too_large(send)
                    return

        chunks: list[bytes] = []
        total_bytes = 0
        while True:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                break

            chunk = message.get("body", b"")
            total_bytes += len(chunk)
            if total_bytes > self.max_bytes:
                chunks.clear()
                await self._send_payload_too_large(send)
                return

            if chunk:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        full_body = b"".join(chunks)
        delivered = False

        async def replay_receive() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


class _NoSniffMiddleware:
    """Pure ASGI middleware adding X-Content-Type-Options: nosniff."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                if not any(name.lower() == b"x-content-type-options" for name, _ in headers):
                    headers.append((b"x-content-type-options", b"nosniff"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_header)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a configured BiteSync FastAPI application without eager DB I/O."""
    configure_logging()
    resolved_settings = load_settings() if settings is None else settings

    engine = create_sqlite_engine(resolved_settings.database_path)
    session_factory = create_session_factory(engine)
    rate_limiter = SlidingWindowRateLimiter()
    catalog_provider = LocalSimulatedCatalogProvider(session_factory)
    group_service = GroupService(
        session_factory,
        max_group_size=resolved_settings.max_group_size,
        shared_charge_simulated_paise=resolved_settings.shared_charge_simulated_paise,
        solo_fee_assumed_paise=resolved_settings.solo_fee_assumed_paise,
    )
    demo_session_service = DemoSessionService(
        ttl_seconds=resolved_settings.demo_session_ttl_seconds,
        max_active_sessions=resolved_settings.demo_session_max_active,
    )
    combo_service = ComboService(session_factory)
    combo_ml_service = ComboMLService(session_factory)
    analytics_service = AnalyticsService(session_factory)
    swiggy_client = ReadOnlySwiggyMCPClient(
        enabled=resolved_settings.swiggy_mcp_enabled,
        server_url=resolved_settings.swiggy_mcp_url,
        token_dir=resolved_settings.swiggy_token_dir,
        timeout_seconds=resolved_settings.swiggy_mcp_timeout_seconds,
    )
    swiggy_adapter = SwiggyCatalogAdapter(
        client=swiggy_client,
        fallback_catalog=catalog_provider,
        campus_lat=resolved_settings.swiggy_campus_lat,
        campus_lng=resolved_settings.swiggy_campus_lng,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(engine)
        init_combo_db(engine)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title="BiteSync Backend",
        version="0.7.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.rate_limiter = rate_limiter
    app.state.catalog_provider = catalog_provider
    app.state.group_service = group_service
    app.state.demo_session_service = demo_session_service
    app.state.combo_service = combo_service
    app.state.combo_ml_service = combo_ml_service
    app.state.analytics_service = analytics_service
    app.state.swiggy_adapter = swiggy_adapter

    app.add_middleware(_MaxJsonBodySizeMiddleware, max_bytes=MAX_JSON_BODY_BYTES)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[resolved_settings.frontend_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Demo-Token", "X-Member-Token", "X-Partner-Key"],
        expose_headers=["Retry-After"],
    )
    app.add_middleware(_NoSniffMiddleware)

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(demo_session.router)
    app.include_router(campuses.router)
    app.include_router(catalog.router)
    app.include_router(groups.router)
    app.include_router(combos.router)
    app.include_router(analytics.router)
    app.include_router(swiggy.router)
    return app
