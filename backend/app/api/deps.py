"""FastAPI dependency providers and bounded empty-body helper."""

import hmac
import json
import re
from contextlib import aclosing
from typing import Literal

from fastapi import Depends, Path, Request
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.errors import (
    PartnerAuthNotConfiguredError,
    UnauthorizedError,
    ValidationFailedError,
)
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import DEMO_TOKEN_KIND
from app.schemas.common import EmptyRequest
from app.services.analytics_service import AnalyticsService
from app.services.catalog_service import CatalogProvider
from app.services.combo_ml_service import ComboMLService
from app.services.combo_service import ComboService
from app.services.demo_session_service import DemoSessionService, VerifiedDemoSession
from app.services.group_service import GroupService, VerifiedMember
from app.swiggy.adapter import SwiggyCatalogAdapter

MAX_EMPTY_BODY_BYTES = 16384
_CONTENT_LENGTH_RE = re.compile(r"[0-9]+")


async def enforce_empty_body(
    request: Request,
    *,
    max_bytes: int = MAX_EMPTY_BODY_BYTES,
) -> None:
    """Validate an empty or {} request body without unbounded buffering."""
    content_lengths = request.headers.getlist("content-length")
    if len(content_lengths) == 1:
        raw_length = content_lengths[0].strip()
        if _CONTENT_LENGTH_RE.fullmatch(raw_length) is not None:
            if int(raw_length) > max_bytes:
                raise ValidationFailedError()

    chunks: list[bytes] = []
    total = 0
    async with aclosing(request.stream()) as stream:
        async for chunk in stream:
            total += len(chunk)
            if total > max_bytes:
                chunks.clear()
                raise ValidationFailedError()
            if chunk:
                chunks.append(chunk)

    raw_body = b"".join(chunks)
    if not raw_body or not raw_body.strip():
        return
    try:
        parsed = json.loads(raw_body)
    except ValueError:
        raise ValidationFailedError() from None
    try:
        EmptyRequest.model_validate(parsed)
    except ValidationError:
        raise ValidationFailedError() from None


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    return request.app.state.rate_limiter


def get_demo_session_service(request: Request) -> DemoSessionService:
    return request.app.state.demo_session_service


def get_db_session_factory(request: Request) -> sessionmaker[Session]:
    return request.app.state.session_factory


def get_catalog_provider(request: Request) -> CatalogProvider:
    return request.app.state.catalog_provider


def get_group_service(request: Request) -> GroupService:
    return request.app.state.group_service


def get_combo_service(request: Request) -> ComboService:
    return request.app.state.combo_service


def get_combo_ml_service(request: Request) -> ComboMLService:
    return request.app.state.combo_ml_service


def get_analytics_service(request: Request) -> AnalyticsService:
    return request.app.state.analytics_service


def get_swiggy_adapter(request: Request) -> SwiggyCatalogAdapter:
    return request.app.state.swiggy_adapter


def require_partner_auth(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> Literal["partner"]:
    """Validate isolated demo partner X-Partner-Key using constant-time comparison."""
    configured_key = settings.partner_api_key
    if not configured_key:
        raise PartnerAuthNotConfiguredError()
    provided_keys = request.headers.getlist("x-partner-key")
    if len(provided_keys) != 1 or not provided_keys[0]:
        raise UnauthorizedError()
    if not hmac.compare_digest(
        provided_keys[0].encode("utf-8"),
        configured_key.encode("utf-8"),
    ):
        raise UnauthorizedError()
    return "partner"


def require_demo_or_partner(
    request: Request,
    settings: Settings = Depends(get_settings),
    demo_service: DemoSessionService = Depends(get_demo_session_service),
) -> tuple[Literal["partner", "demo"], str]:
    """Authenticate either a demo partner or a demo student session.

    Returns (role, rate_limit_key) where rate_limit_key is 'partner' or the
    demo session's SHA-256 token_hash (never the raw token).
    If X-Partner-Key is supplied, validate it strictly (never fall back to X-Demo-Token).
    """
    if "x-partner-key" in {k.lower() for k in request.headers.keys()}:
        return (require_partner_auth(request, settings), "partner")
    token = request.headers.get("X-Demo-Token")
    if not token:
        raise UnauthorizedError()
    verified = demo_service.verify(token, expected_kind=DEMO_TOKEN_KIND)
    return ("demo", verified.token_hash)


def require_demo_session(
    request: Request,
    service: DemoSessionService = Depends(get_demo_session_service),
) -> VerifiedDemoSession:
    """Validate X-Demo-Token header for pre-group catalog access."""
    token = request.headers.get("X-Demo-Token")
    if not token:
        raise UnauthorizedError()
    return service.verify(token, expected_kind=DEMO_TOKEN_KIND)


def require_group_member(
    request: Request,
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    service: GroupService = Depends(get_group_service),
) -> VerifiedMember:
    """Validate X-Member-Token header and enforce exact group scope."""
    token = request.headers.get("X-Member-Token")
    if not token:
        raise UnauthorizedError()
    return service.authenticate_member(token, group_id=group_id, require_owner=False)


def require_group_owner(
    request: Request,
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    service: GroupService = Depends(get_group_service),
) -> VerifiedMember:
    """Validate X-Member-Token header, group scope, and owner privilege."""
    token = request.headers.get("X-Member-Token")
    if not token:
        raise UnauthorizedError()
    return service.authenticate_member(token, group_id=group_id, require_owner=True)
