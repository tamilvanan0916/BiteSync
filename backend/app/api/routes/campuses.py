"""Active campus listing endpoint (demo-session protected)."""

from fastapi import APIRouter, Depends

from app.api.deps import get_catalog_provider, get_rate_limiter, require_demo_session
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.catalog import CampusDTO, CampusListResponse
from app.schemas.common import ErrorResponse
from app.services.catalog_service import CatalogProvider
from app.services.demo_session_service import VerifiedDemoSession

router = APIRouter(prefix="/api", tags=["catalog"])
CATALOG_DEMO_RATE_LIMIT_PER_MIN = 60


@router.get(
    "/campuses",
    response_model=CampusListResponse,
    responses={
        401: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def list_campuses(
    demo_session: VerifiedDemoSession = Depends(require_demo_session),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    provider: CatalogProvider = Depends(get_catalog_provider),
) -> CampusListResponse:
    """Return active campuses from the local simulated catalog."""
    allowed, retry_after = limiter.check(
        f"catalog:{demo_session.token_hash}",
        limit=CATALOG_DEMO_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    campuses = provider.list_campuses()
    return CampusListResponse(
        campuses=[
            CampusDTO(
                id=campus.id,
                code=campus.code,
                name=campus.name,
                city=campus.city,
                is_active=campus.is_active,
            )
            for campus in campuses
        ]
    )
