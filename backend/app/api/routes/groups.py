"""Stage 5C/5D anonymous group, cart, split, savings, leave, and finalize endpoints."""

from fastapi import APIRouter, Depends, Path, Request, Response, status

from app.api.deps import (
    enforce_empty_body,
    get_group_service,
    get_rate_limiter,
    require_group_member,
    require_group_owner,
)
from app.core.errors import RateLimitedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.schemas.common import ErrorResponse
from app.schemas.group import (
    CartItemDTO,
    CartItemMutationResponse,
    CartItemRequest,
    CreateGroupRequest,
    CreateGroupResponse,
    DeleteCartItemResponse,
    FinalizeGroupResponse,
    GroupDetailResponse,
    GroupRestaurantDTO,
    GroupSavingsResponse,
    GroupSplitResponse,
    JoinGroupRequest,
    JoinGroupResponse,
    LeaveGroupResponse,
    MemberSummaryDTO,
    SavingsMemberDTO,
    SplitMemberDTO,
)
from app.services.group_service import (
    CART_ITEM_ADD_RATE_LIMIT_PER_MIN,
    CART_ITEM_DELETE_RATE_LIMIT_PER_MIN,
    GROUP_CREATE_RATE_LIMIT_PER_MIN,
    GROUP_FINALIZE_RATE_LIMIT_PER_MIN,
    GROUP_LEAVE_RATE_LIMIT_PER_MIN,
    GROUP_READ_RATE_LIMIT_PER_MIN,
    GROUP_SAVINGS_RATE_LIMIT_PER_MIN,
    GROUP_SPLIT_RATE_LIMIT_PER_MIN,
    CartItemInfo,
    GroupService,
    SplitView,
    VerifiedMember,
)

router = APIRouter(prefix="/api", tags=["groups"])


def _to_cart_item_dto(item: CartItemInfo) -> CartItemDTO:
    return CartItemDTO(
        id=item.id,
        group_id=item.group_id,
        owner_member_id=item.owner_member_id,
        owner_display_name=item.owner_display_name,
        swiggy_item_id=item.swiggy_item_id,
        name_snapshot=item.name_snapshot,
        unit_price_paise=item.unit_price_paise,
        quantity=item.quantity,
        line_total_paise=item.line_total_paise,
        price_source=item.price_source,
        price_fetched_at=item.price_fetched_at,
        added_at=item.added_at,
    )


def _to_split_response(view: SplitView) -> GroupSplitResponse:
    return GroupSplitResponse(
        group_id=view.group_id,
        group_status=view.group_status,
        snapshot=view.snapshot,
        computed_at=view.computed_at,
        currency=view.currency,
        food_subtotal_paise=view.food_subtotal_paise,
        shared_charge_paise=view.shared_charge_paise,
        shared_charge_source=view.shared_charge_source,
        shared_charge_label=view.shared_charge_label,
        solo_fee_assumed_paise=view.solo_fee_assumed_paise,
        solo_fee_source=view.solo_fee_source,
        solo_fee_label=view.solo_fee_label,
        group_total_paise=view.group_total_paise,
        total_solo_baseline_paise=view.total_solo_baseline_paise,
        total_estimated_savings_paise=view.total_estimated_savings_paise,
        rounding_remainder_paise=view.rounding_remainder_paise,
        tie_break_rule=view.tie_break_rule,
        actual_savings_status=view.actual_savings_status,
        members=[
            SplitMemberDTO(
                member_id=m.member_id,
                display_name=m.display_name,
                join_order=m.join_order,
                counted=m.counted,
                reason=m.reason,
                food_subtotal_paise=m.food_subtotal_paise,
                allocated_shared_charge_paise=m.allocated_shared_charge_paise,
                remainder_paise_applied=m.remainder_paise_applied,
                payable_paise=m.payable_paise,
                solo_baseline_paise=m.solo_baseline_paise,
                estimated_savings_paise=m.estimated_savings_paise,
            )
            for m in view.members
        ],
    )


def _to_savings_response(view: SplitView) -> GroupSavingsResponse:
    return GroupSavingsResponse(
        group_id=view.group_id,
        group_status=view.group_status,
        snapshot=view.snapshot,
        computed_at=view.computed_at,
        currency=view.currency,
        food_subtotal_paise=view.food_subtotal_paise,
        shared_charge_paise=view.shared_charge_paise,
        shared_charge_source=view.shared_charge_source,
        shared_charge_label=view.shared_charge_label,
        solo_fee_assumed_paise=view.solo_fee_assumed_paise,
        solo_fee_source=view.solo_fee_source,
        solo_fee_label=view.solo_fee_label,
        group_total_paise=view.group_total_paise,
        total_solo_baseline_paise=view.total_solo_baseline_paise,
        total_estimated_savings_paise=view.total_estimated_savings_paise,
        actual_savings_status=view.actual_savings_status,
        members=[
            SavingsMemberDTO(
                member_id=m.member_id,
                display_name=m.display_name,
                join_order=m.join_order,
                counted=m.counted,
                reason=m.reason,
                food_subtotal_paise=m.food_subtotal_paise,
                allocated_shared_charge_paise=m.allocated_shared_charge_paise,
                payable_paise=m.payable_paise,
                solo_baseline_paise=m.solo_baseline_paise,
                estimated_savings_paise=m.estimated_savings_paise,
            )
            for m in view.members
        ],
    )


@router.post(
    "/groups",
    status_code=status.HTTP_201_CREATED,
    response_model=CreateGroupResponse,
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def create_group(
    payload: CreateGroupRequest,
    response: Response,
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> CreateGroupResponse:
    """Create an OPEN group and return the owner's one-time member token."""
    allowed, retry_after = limiter.check(
        "group_create:global",
        limit=GROUP_CREATE_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    result = service.create_group(
        campus_id=payload.campus_id,
        restaurant_id=payload.restaurant_id,
        display_name=payload.display_name,
        title=payload.title,
        max_members=payload.max_members,
    )
    response.headers["Cache-Control"] = "no-store"
    return CreateGroupResponse(
        group_id=result.group_id,
        campus_id=result.campus_id,
        restaurant_id=result.restaurant_id,
        title=result.title,
        join_code=result.join_code,
        join_code_expires_at=result.join_code_expires_at,
        max_members=result.max_members,
        member_id=result.member_id,
        display_name=result.display_name,
        join_order=result.join_order,
        member_token=result.member_token,
        token_expires_at=result.token_expires_at,
    )


@router.post(
    "/groups/join",
    status_code=status.HTTP_201_CREATED,
    response_model=JoinGroupResponse,
    responses={
        400: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def join_group(
    payload: JoinGroupRequest,
    response: Response,
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> JoinGroupResponse:
    """Join an OPEN group using an 8-character join code."""
    result = service.join_group(
        raw_join_code=payload.join_code,
        display_name=payload.display_name,
        rate_limiter=limiter,
    )
    response.headers["Cache-Control"] = "no-store"
    return JoinGroupResponse(
        group_id=result.group_id,
        member_id=result.member_id,
        display_name=result.display_name,
        join_order=result.join_order,
        member_token=result.member_token,
        token_expires_at=result.token_expires_at,
    )


@router.get(
    "/groups/{group_id}",
    response_model=GroupDetailResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def get_group(
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> GroupDetailResponse:
    """Return group state and active members (join code visible to owner only)."""
    allowed, retry_after = limiter.check(
        f"group_read:{member.token_hash}",
        limit=GROUP_READ_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    detail = service.get_group_details(group_id, member)
    return GroupDetailResponse(
        group_id=detail.group_id,
        campus_id=detail.campus_id,
        restaurant=GroupRestaurantDTO(
            id=detail.restaurant.id,
            campus_id=detail.restaurant.campus_id,
            name=detail.restaurant.name,
            availability_status=detail.restaurant.availability_status,
            data_source=detail.restaurant.data_source,
        ),
        title=detail.title,
        status=detail.status,
        join_code=detail.join_code,
        join_code_expires_at=detail.join_code_expires_at,
        max_members=detail.max_members,
        member_count=detail.member_count,
        owner_member_id=detail.owner_member_id,
        members=[
            MemberSummaryDTO(
                id=m.id,
                display_name=m.display_name,
                join_order=m.join_order,
                is_owner=m.is_owner,
                status=m.status,
                joined_at=m.joined_at,
            )
            for m in detail.members
        ],
        items=[_to_cart_item_dto(item) for item in detail.items],
        created_at=detail.created_at,
        closed_at=detail.closed_at,
    )


@router.post(
    "/groups/{group_id}/items",
    status_code=status.HTTP_201_CREATED,
    response_model=CartItemMutationResponse,
    responses={
        200: {"model": CartItemMutationResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def add_cart_item(
    payload: CartItemRequest,
    response: Response,
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> CartItemMutationResponse:
    """Add a server-priced menu item to the caller's cart or merge quantities."""
    allowed, retry_after = limiter.check(
        f"cart_add:{member.token_hash}",
        limit=CART_ITEM_ADD_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    item, merged = service.add_cart_item(
        group_id,
        member,
        swiggy_item_id=payload.swiggy_item_id,
        quantity=payload.quantity,
    )
    response.status_code = status.HTTP_200_OK if merged else status.HTTP_201_CREATED
    return CartItemMutationResponse(item=_to_cart_item_dto(item), merged=merged)


@router.delete(
    "/groups/{group_id}/items/{item_id}",
    response_model=DeleteCartItemResponse,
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
def delete_cart_item(
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    item_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> DeleteCartItemResponse:
    """Delete one of the caller's own cart items while the group is OPEN."""
    allowed, retry_after = limiter.check(
        f"cart_delete:{member.token_hash}",
        limit=CART_ITEM_DELETE_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    service.delete_cart_item(group_id, item_id, member)
    return DeleteCartItemResponse(item_id=item_id)


@router.get(
    "/groups/{group_id}/split",
    response_model=GroupSplitResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def get_group_split(
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> GroupSplitResponse:
    """Return live split preview (OPEN) or persisted snapshot (CLOSED)."""
    allowed, retry_after = limiter.check(
        f"group_split:{member.token_hash}",
        limit=GROUP_SPLIT_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    view = service.get_group_split(group_id, member)
    return _to_split_response(view)


@router.get(
    "/groups/{group_id}/savings",
    response_model=GroupSavingsResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def get_group_savings(
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> GroupSavingsResponse:
    """Return clearly labelled illustrative savings estimates (not Swiggy quotes)."""
    allowed, retry_after = limiter.check(
        f"group_savings:{member.token_hash}",
        limit=GROUP_SAVINGS_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    view = service.get_group_savings(group_id, member)
    return _to_savings_response(view)


@router.post(
    "/groups/{group_id}/finalize",
    response_model=FinalizeGroupResponse,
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
async def finalize_group(
    request: Request,
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_owner),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> FinalizeGroupResponse:
    """Atomically finalize an OPEN group and persist its immutable bill snapshot."""
    await enforce_empty_body(request)

    allowed, retry_after = limiter.check(
        f"group_finalize:{member.token_hash}",
        limit=GROUP_FINALIZE_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    result = service.finalize_group(group_id, member)
    return FinalizeGroupResponse(
        group_id=result.group_id,
        closed_at=result.closed_at,
        bill_split_id=result.bill_split_id,
        split=_to_split_response(result.split),
    )


@router.post(
    "/groups/{group_id}/leave",
    response_model=LeaveGroupResponse,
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
async def leave_group(
    request: Request,
    group_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
    member: VerifiedMember = Depends(require_group_member),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    service: GroupService = Depends(get_group_service),
) -> LeaveGroupResponse:
    """Leave an OPEN group atomically (sole owner leaving cancels the group)."""
    await enforce_empty_body(request)

    allowed, retry_after = limiter.check(
        f"group_leave:{member.token_hash}",
        limit=GROUP_LEAVE_RATE_LIMIT_PER_MIN,
        window_seconds=60.0,
    )
    if not allowed:
        raise RateLimitedError(retry_after)

    new_status = service.leave_group(group_id, member)
    return LeaveGroupResponse(group_status=new_status)
