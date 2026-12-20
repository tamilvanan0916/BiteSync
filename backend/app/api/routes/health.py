"""Health and non-secret readiness endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db_session_factory, get_rate_limiter, get_settings
from app.core.config import Settings
from app.core.errors import DatabaseBusyError, RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.session import read_session
from app.schemas.common import ErrorResponse, HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={429: {"model": ErrorResponse}},
)
def health(
    settings: Settings = Depends(get_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    session_factory: sessionmaker[Session] = Depends(get_db_session_factory),
) -> HealthResponse:
    """Return local readiness without secrets, paths, or Swiggy calls."""
    allowed, retry_after = limiter.check(
        "health:global",
        limit=settings.rate_limit_health_per_min,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    db_ready = False
    try:
        with read_session(session_factory) as session:
            session.execute(text("SELECT 1"))
            db_ready = True
    except (DatabaseBusyError, SQLAlchemyError):
        db_ready = False

    return HealthResponse(
        db_ready=db_ready,
        env_source=settings.env_source,
        swiggy_token_dir_configured=settings.swiggy_token_dir is not None,
        host=settings.host,
        port=settings.port,
        shared_charge_simulated_paise=settings.shared_charge_simulated_paise,
        solo_fee_assumed_paise=settings.solo_fee_assumed_paise,
    )
