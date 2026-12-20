"""Pre-group demo-session issuance endpoint."""

from datetime import UTC

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import (
    enforce_empty_body,
    get_demo_session_service,
    get_rate_limiter,
    get_settings,
)
from app.core.config import Settings
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.common import DemoSessionResponse, ErrorResponse
from app.services.demo_session_service import DemoSessionService

router = APIRouter(prefix="/api", tags=["demo-session"])


@router.post(
    "/demo-session",
    status_code=status.HTTP_201_CREATED,
    response_model=DemoSessionResponse,
    responses={
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def create_demo_session(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: DemoSessionService = Depends(get_demo_session_service),
) -> DemoSessionResponse:
    """Issue a one-time demo token with strict empty body and no-store header."""
    await enforce_empty_body(request)

    allowed, retry_after = limiter.check(
        "demo_session:global",
        limit=settings.rate_limit_demo_session_per_min,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    issued = service.issue()
    response.headers["Cache-Control"] = "no-store"
    expires_at = issued.expires_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return DemoSessionResponse(
        demo_token=issued.demo_token,
        expires_at=expires_at,
    )
