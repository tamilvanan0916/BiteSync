"""P1 simulated Smart Combo & campus analytics API routes (Asia/Kolkata windows)."""

from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import (
    get_analytics_service,
    get_rate_limiter,
    require_partner_auth,
)
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.combos import (
    AnalyticsGroupSizesResponse,
    AnalyticsMealPeriodsResponse,
    AnalyticsOverviewResponse,
    AnalyticsPeriod,
    AnalyticsRestaurantsResponse,
)
from app.schemas.common import ErrorResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

_ANALYTICS_RATE_LIMIT_PER_MIN = 120


def _check_analytics_limit(limiter: SlidingWindowRateLimiter) -> None:
    allowed, retry_after = limiter.check(
        "analytics:partner",
        limit=_ANALYTICS_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)


@router.get(
    "/overview",
    response_model=AnalyticsOverviewResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_analytics_overview(
    period: AnalyticsPeriod = Query(default="30d"),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: AnalyticsService = Depends(get_analytics_service),
) -> dict[str, object]:
    """Return simulated Smart Combo KPI overview for today/7d/30d in Asia/Kolkata."""
    _check_analytics_limit(limiter)
    return service.get_overview(period)


@router.get(
    "/restaurants",
    response_model=AnalyticsRestaurantsResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_analytics_restaurants(
    period: AnalyticsPeriod = Query(default="30d"),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: AnalyticsService = Depends(get_analytics_service),
) -> dict[str, object]:
    """Return per-restaurant simulated basket and combo usage breakdown."""
    _check_analytics_limit(limiter)
    return service.get_restaurants(period)


@router.get(
    "/meal-periods",
    response_model=AnalyticsMealPeriodsResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_analytics_meal_periods(
    period: AnalyticsPeriod = Query(default="30d"),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: AnalyticsService = Depends(get_analytics_service),
) -> dict[str, object]:
    """Return completed simulated basket counts grouped by meal period."""
    _check_analytics_limit(limiter)
    return service.get_meal_periods(period)


@router.get(
    "/group-sizes",
    response_model=AnalyticsGroupSizesResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_analytics_group_sizes(
    period: AnalyticsPeriod = Query(default="30d"),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: AnalyticsService = Depends(get_analytics_service),
) -> dict[str, object]:
    """Return completed simulated basket distribution by group size."""
    _check_analytics_limit(limiter)
    return service.get_group_sizes(period)
