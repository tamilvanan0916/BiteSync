"""Simulated restaurant search and menu read endpoints (demo-session protected)."""

from fastapi import APIRouter, Depends, Path, Query

from app.api.deps import get_catalog_provider, get_rate_limiter, require_demo_session
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.catalog import (
    MenuItemDTO,
    RestaurantDTO,
    RestaurantMenuResponse,
    RestaurantSearchResponse,
)
from app.schemas.common import ErrorResponse
from app.services.catalog_service import CatalogProvider, RestaurantRecord
from app.services.demo_session_service import VerifiedDemoSession

router = APIRouter(prefix="/api", tags=["catalog"])
CATALOG_DEMO_RATE_LIMIT_PER_MIN = 60


def _to_restaurant_dto(record: RestaurantRecord) -> RestaurantDTO:
    return RestaurantDTO(
        id=record.id,
        campus_id=record.campus_id,
        external_provider_id=record.external_provider_id,
        name=record.name,
        cuisine_summary=record.cuisine_summary,
        availability_status=record.availability_status,
        eta_minutes=record.eta_minutes,
        data_source="simulated",
        fetched_at=record.fetched_at,
    )


def _check_catalog_limit(
    demo_session: VerifiedDemoSession,
    limiter: SlidingWindowRateLimiter,
) -> None:
    allowed, retry_after = limiter.check(
        f"catalog:{demo_session.token_hash}",
        limit=CATALOG_DEMO_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)


@router.get(
    "/restaurants/search",
    response_model=RestaurantSearchResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def search_restaurants(
    q: str = Query(default="", max_length=100),
    campus_id: str | None = Query(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=20, ge=1, le=50),
    demo_session: VerifiedDemoSession = Depends(require_demo_session),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    provider: CatalogProvider = Depends(get_catalog_provider),
) -> RestaurantSearchResponse:
    """Search active open simulated restaurants."""
    _check_catalog_limit(demo_session, limiter)
    result = provider.search_restaurants(
        query=q,
        campus_id=campus_id,
        offset=offset,
        limit=limit,
    )
    return RestaurantSearchResponse(
        data_source="simulated",
        fetched_at=result.fetched_at,
        restaurants=[_to_restaurant_dto(row) for row in result.restaurants],
        next_offset=result.next_offset,
    )


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=RestaurantMenuResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def get_restaurant_menu(
    restaurant_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=50),
    veg_only: bool = Query(default=False),
    demo_session: VerifiedDemoSession = Depends(require_demo_session),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    provider: CatalogProvider = Depends(get_catalog_provider),
) -> RestaurantMenuResponse:
    """Return paginated simulated menu items for a restaurant."""
    _check_catalog_limit(demo_session, limiter)
    result = provider.get_restaurant_menu(
        restaurant_id,
        page=page,
        page_size=page_size,
        veg_only=veg_only,
    )
    return RestaurantMenuResponse(
        data_source="simulated",
        fetched_at=result.fetched_at,
        restaurant=_to_restaurant_dto(result.restaurant),
        items=[
            MenuItemDTO(
                id=item.id,
                restaurant_id=item.restaurant_id,
                swiggy_item_id=item.swiggy_item_id,
                name=item.name,
                category=item.category,
                price_paise=item.price_paise,
                is_veg=item.is_veg,
                is_available=item.is_available,
                data_source="simulated",
                price_fetched_at=item.price_fetched_at,
            )
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        has_more=result.has_more,
    )
