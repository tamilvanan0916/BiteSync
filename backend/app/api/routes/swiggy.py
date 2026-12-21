"""Read-only Swiggy Food MCP integration status and lookup endpoints.

Never exposes credentials, filesystem paths, or mutating/ordering operations.
Falls back honestly to SIMULATED_CATALOG for catalog reads and returns
status='unavailable' (never fabricated coupons) for live coupon lookups.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Path, Query

from app.api.deps import (
    get_rate_limiter,
    get_swiggy_adapter,
    require_demo_or_partner,
)
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.combos import (
    SwiggyCouponsResponse,
    SwiggyMenuResponse,
    SwiggyRestaurantSearchResponse,
    SwiggyStatusResponse,
)
from app.schemas.common import ErrorResponse
from app.swiggy.adapter import SwiggyCatalogAdapter

router = APIRouter(prefix="/api/integrations/swiggy", tags=["swiggy-integration"])


def _check_limit(limiter: SlidingWindowRateLimiter, key: str, limit: int = 30) -> None:
    allowed, retry_after = limiter.check(key, limit=limit, window_seconds=60.0)
    if not allowed:
        raise RateLimitedError(retry_after)


@router.get(
    "/status",
    response_model=SwiggyStatusResponse,
    responses={
        401: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_swiggy_status(
    auth: tuple[Literal["partner", "demo"], str] = Depends(require_demo_or_partner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    adapter: SwiggyCatalogAdapter = Depends(get_swiggy_adapter),
) -> dict[str, object]:
    """Report honest read-only Swiggy MCP configuration and capability status."""
    _role, actor_key = auth
    _check_limit(limiter, f"swiggy_status:{actor_key}", limit=60)
    return adapter.get_status()


@router.get(
    "/restaurants/search",
    response_model=SwiggyRestaurantSearchResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def search_swiggy_restaurants(
    q: str = Query(default="", max_length=100),
    campus_id: str | None = Query(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    latitude: float | None = Query(default=None, ge=-90.0, le=90.0),
    longitude: float | None = Query(default=None, ge=-180.0, le=180.0),
    address_id: str | None = Query(default=None, max_length=128),
    auth: tuple[Literal["partner", "demo"], str] = Depends(require_demo_or_partner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    adapter: SwiggyCatalogAdapter = Depends(get_swiggy_adapter),
) -> dict[str, object]:
    """Search restaurants via read-only Swiggy MCP or fall back to SIMULATED_CATALOG."""
    _role, actor_key = auth
    _check_limit(limiter, f"swiggy_search:{actor_key}")
    return await adapter.search_restaurants(
        q,
        campus_id=campus_id,
        latitude=latitude,
        longitude=longitude,
        address_id=address_id,
    )


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=SwiggyMenuResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_swiggy_restaurant_menu(
    restaurant_id: str = Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    address_id: str | None = Query(default=None, max_length=128),
    page_size: int = Query(default=8, ge=1, le=8),
    auth: tuple[Literal["partner", "demo"], str] = Depends(require_demo_or_partner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    adapter: SwiggyCatalogAdapter = Depends(get_swiggy_adapter),
) -> dict[str, object]:
    """Fetch restaurant menu via read-only Swiggy MCP or fall back to SIMULATED_CATALOG."""
    _role, actor_key = auth
    _check_limit(limiter, f"swiggy_menu:{actor_key}")
    return await adapter.get_restaurant_menu(
        restaurant_id,
        address_id=address_id,
        page_size=page_size,
    )


@router.get(
    "/coupons",
    response_model=SwiggyCouponsResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def fetch_swiggy_coupons(
    restaurant_id: str = Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    address_id: str | None = Query(default=None, max_length=128),
    auth: tuple[Literal["partner", "demo"], str] = Depends(require_demo_or_partner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    adapter: SwiggyCatalogAdapter = Depends(get_swiggy_adapter),
) -> dict[str, object]:
    """Fetch Swiggy coupons read-only; returns unavailable when unconfigured/offline."""
    _role, actor_key = auth
    _check_limit(limiter, f"swiggy_coupons:{actor_key}")
    return await adapter.fetch_food_coupons(
        restaurant_id=restaurant_id,
        address_id=address_id,
    )
