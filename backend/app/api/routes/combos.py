"""Smart Combo Intelligence, partner review lifecycle, and group combo endpoints.

Static routes (/combos/analyze, /combos/recommendations, /combos/patterns) are
intentionally registered before /combos/{combo_id}.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status

from app.api.deps import (
    enforce_empty_body,
    get_combo_ml_service,
    get_combo_service,
    get_rate_limiter,
    require_demo_or_partner,
    require_group_member,
    require_group_owner,
    require_partner_auth,
)
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.combos import (
    AnalysisRunResponse,
    AnalyzeCombosRequest,
    AppliedGroupComboSavingsResponse,
    ApplyComboRequest,
    ComboDTO,
    ComboListResponse,
    ComboPatternListResponse,
    ComboStatus,
    CreateManualComboRequest,
    GroupComboSavingsResponse,
    GroupComboSuggestionsResponse,
    RecommendationListResponse,
    RejectComboRequest,
    RemoveAppliedComboResponse,
    SimulatedCompletionRequest,
    SimulatedCompletionResponse,
    UpdateComboNameRequest,
    UpdateComboPriceRequest,
)
from app.schemas.common import ErrorResponse
from app.services.combo_ml_service import AnalysisThresholds, ComboMLService
from app.services.combo_service import ComboService
from app.services.group_service import VerifiedMember

router = APIRouter(prefix="/api", tags=["smart-combos"])

_ID_PATH_PATTERN = r"^[A-Za-z0-9_-]+$"
_ANALYZE_LIMIT_PER_MIN = 10
_PARTNER_READ_LIMIT_PER_MIN = 120
_PARTNER_WRITE_LIMIT_PER_MIN = 60
_GROUP_COMBO_LIMIT_PER_MIN = 60


def _check_limit(
    limiter: SlidingWindowRateLimiter,
    key: str,
    limit: int,
) -> None:
    allowed, retry_after = limiter.check(key, limit=limit, window_seconds=60.0)
    if not allowed:
        raise RateLimitedError(retry_after)


# --- Static /combos/* routes MUST precede /combos/{combo_id} -----------------


@router.post(
    "/combos/analyze",
    response_model=AnalysisRunResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def analyze_restaurant_combos(
    payload: AnalyzeCombosRequest,
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    ml_service: ComboMLService = Depends(get_combo_ml_service),
) -> AnalysisRunResponse:
    """Run FP-Growth basket analysis for one restaurant and store RECOMMENDED combos."""
    _check_limit(limiter, "combos_analyze:partner", _ANALYZE_LIMIT_PER_MIN)
    thresholds = AnalysisThresholds(
        min_eligible_baskets=payload.min_eligible_baskets,
        min_cooccurrence=payload.min_cooccurrence,
        min_support=payload.min_support,
        min_confidence=payload.min_confidence,
        min_lift=payload.min_lift,
        max_itemset_size=payload.max_itemset_size,
        discount_percent=payload.discount_percent,
        max_recommendations=payload.max_recommendations,
    )
    summary = ml_service.analyze_restaurant(payload.restaurant_id, thresholds=thresholds)
    return AnalysisRunResponse(
        run_id=summary.run_id,
        restaurant_id=summary.restaurant_id,
        data_source=summary.data_source,
        status=summary.status,
        eligible_basket_count=summary.eligible_basket_count,
        frequent_itemset_count=summary.frequent_itemset_count,
        rule_count=summary.rule_count,
        recommendation_count=summary.recommendation_count,
        created_recommendation_ids=list(summary.created_recommendation_ids),
        note=summary.note,
        created_at=summary.created_at,
    )


@router.get(
    "/combos/recommendations",
    response_model=RecommendationListResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_combo_recommendations(
    restaurant_id: str | None = Query(default=None, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """List RECOMMENDED and PENDING_REVIEW combo candidates for demo partner review."""
    _check_limit(limiter, "combos_rec_list:partner", _PARTNER_READ_LIMIT_PER_MIN)
    items = service.list_recommendations(restaurant_id=restaurant_id)
    return {
        "data_source": "SMART_COMBO_SIMULATION",
        "count": len(items),
        "recommendations": items,
    }


@router.get(
    "/combos/recommendations/{recommendation_id}",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_combo_recommendation(
    recommendation_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Return a single combo recommendation record."""
    _check_limit(limiter, "combos_rec_get:partner", _PARTNER_READ_LIMIT_PER_MIN)
    return service.get_recommendation(recommendation_id)


@router.get(
    "/combos/patterns",
    response_model=ComboPatternListResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_combo_patterns(
    restaurant_id: str | None = Query(default=None, max_length=64, pattern=_ID_PATH_PATTERN),
    pattern_type: Literal["ITEMSET", "RULE"] | None = Query(default=None),
    run_id: str | None = Query(default=None, max_length=64, pattern=_ID_PATH_PATTERN),
    limit: int = Query(default=100, ge=1, le=200),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """List mined FP-Growth frequent itemsets and association rules."""
    _check_limit(limiter, "combos_patterns:partner", _PARTNER_READ_LIMIT_PER_MIN)
    patterns = service.list_patterns(
        restaurant_id=restaurant_id,
        pattern_type=pattern_type,
        run_id=run_id,
        limit=limit,
    )
    return {
        "data_source": "SMART_COMBO_SIMULATION",
        "count": len(patterns),
        "patterns": patterns,
    }


@router.get(
    "/combos",
    response_model=ComboListResponse,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_combos(
    restaurant_id: str | None = Query(default=None, max_length=64, pattern=_ID_PATH_PATTERN),
    campus_id: str | None = Query(default=None, max_length=64, pattern=_ID_PATH_PATTERN),
    combo_status: ComboStatus | None = Query(default=None, alias="status"),
    auth: tuple[Literal["partner", "demo"], str] = Depends(require_demo_or_partner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """List combos (demo student sessions see ACTIVE non-expired combos only)."""
    role, actor_key = auth
    _check_limit(limiter, f"combos_list:{actor_key}", _PARTNER_READ_LIMIT_PER_MIN)
    active_only = role != "partner"
    combos = service.list_combos(
        restaurant_id=restaurant_id,
        campus_id=campus_id,
        status_filter=combo_status,
        active_only=active_only,
    )
    return {
        "role": role,
        "count": len(combos),
        "combos": combos,
    }


@router.post(
    "/combos",
    response_model=ComboDTO,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def create_manual_combo(
    payload: CreateManualComboRequest,
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Create a manual combo in PENDING_REVIEW status (never auto-published)."""
    _check_limit(limiter, "combos_create:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.create_manual_combo(
        restaurant_id=payload.restaurant_id,
        name=payload.name,
        items=[(item.menu_item_id, item.quantity) for item in payload.items],
        combo_price_paise=payload.combo_price_paise,
        description=payload.description,
        recommended_group_size=payload.recommended_group_size,
        meal_period=payload.meal_period,
        expires_at=payload.expires_at,
    )


# --- Dynamic /combos/{combo_id} routes ---------------------------------------


@router.get(
    "/combos/{combo_id}",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_combo(
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    auth: tuple[Literal["partner", "demo"], str] = Depends(require_demo_or_partner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Fetch a single combo (demo sessions may view ACTIVE non-expired combos only)."""
    role, actor_key = auth
    _check_limit(limiter, f"combos_get:{actor_key}", _PARTNER_READ_LIMIT_PER_MIN)
    return service.get_combo(combo_id, active_only=(role != "partner"))


@router.post(
    "/combos/{combo_id}/submit-review",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def submit_combo_for_review(
    request: Request,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    await enforce_empty_body(request)
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.submit_for_review(combo_id)


@router.post(
    "/combos/{combo_id}/approve",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def approve_combo(
    request: Request,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    await enforce_empty_body(request)
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.approve_combo(combo_id)


@router.post(
    "/combos/{combo_id}/reject",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def reject_combo(
    payload: RejectComboRequest,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.reject_combo(combo_id, reason=payload.reason)


@router.patch(
    "/combos/{combo_id}/price",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def update_combo_price(
    payload: UpdateComboPriceRequest,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.update_combo_price(combo_id, payload.combo_price_paise)


@router.patch(
    "/combos/{combo_id}/name",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def update_combo_name(
    payload: UpdateComboNameRequest,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.update_combo_name(combo_id, payload.name)


@router.post(
    "/combos/{combo_id}/activate",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def activate_combo(
    request: Request,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    await enforce_empty_body(request)
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.activate_combo(combo_id)


@router.post(
    "/combos/{combo_id}/pause",
    response_model=ComboDTO,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def pause_combo(
    request: Request,
    combo_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    _partner: Literal["partner"] = Depends(require_partner_auth),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    await enforce_empty_body(request)
    _check_limit(limiter, "combos_write:partner", _PARTNER_WRITE_LIMIT_PER_MIN)
    return service.pause_combo(combo_id)


# --- Group Smart Combo endpoints ---------------------------------------------


@router.get(
    "/groups/{group_id}/combo-suggestions",
    response_model=GroupComboSuggestionsResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def get_group_combo_suggestions(
    group_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Match active combos for the group's restaurant against its current cart."""
    _check_limit(limiter, f"combo_suggest:{member.token_hash}", _GROUP_COMBO_LIMIT_PER_MIN)
    return service.get_group_combo_suggestions(group_id)


@router.post(
    "/groups/{group_id}/apply-combo",
    response_model=AppliedGroupComboSavingsResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def apply_combo_to_group(
    payload: ApplyComboRequest,
    group_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Explicitly apply one ACTIVE exactly-matching combo to an OPEN group."""
    _check_limit(limiter, f"combo_apply:{member.token_hash}", _GROUP_COMBO_LIMIT_PER_MIN)
    return service.apply_combo_to_group(group_id, payload.combo_id, member.member_id)


@router.delete(
    "/groups/{group_id}/apply-combo",
    response_model=RemoveAppliedComboResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def remove_applied_combo(
    group_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Remove/undo the applied combo from an OPEN group."""
    _check_limit(limiter, f"combo_remove:{member.token_hash}", _GROUP_COMBO_LIMIT_PER_MIN)
    return service.remove_applied_combo(group_id)


@router.get(
    "/groups/{group_id}/combo-savings",
    response_model=GroupComboSavingsResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def get_group_combo_savings(
    group_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Return authoritative post-combo member-wise discount + delivery savings reconciliation."""
    _check_limit(limiter, f"combo_savings:{member.token_hash}", _GROUP_COMBO_LIMIT_PER_MIN)
    return service.get_group_combo_savings(group_id)


@router.post(
    "/groups/{group_id}/record-simulated-completion",
    response_model=SimulatedCompletionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": SimulatedCompletionResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def record_simulated_completion(
    payload: SimulatedCompletionRequest,
    response: Response,
    group_id: str = Path(min_length=1, max_length=64, pattern=_ID_PATH_PATTERN),
    member: VerifiedMember = Depends(require_group_owner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: ComboService = Depends(get_combo_service),
) -> dict[str, object]:
    """Owner-only idempotent simulated completion event for a CLOSED group (not a live order)."""
    _check_limit(limiter, f"combo_sim_cmp:{member.token_hash}", 20)
    result = service.record_simulated_completion(group_id, meal_period=payload.meal_period)
    response.status_code = (
        status.HTTP_200_OK if result["already_recorded"] else status.HTTP_201_CREATED
    )
    return result
