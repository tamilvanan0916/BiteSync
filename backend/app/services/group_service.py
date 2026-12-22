"""Group creation, joining, authentication, cart, split, savings, leave, and finalize service.

Uses Stage 5A ORM tables and write_transaction() (BEGIN IMMEDIATE) with no
schema changes. Plaintext member tokens are returned once on creation/join;
only SHA-256 hex digests are persisted. Raw join codes are never stored in
rate-limiter keys or logs.
"""

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import (
    DisplayNameTakenError,
    ForbiddenError,
    GroupEmptyError,
    GroupFullError,
    GroupNotOpenError,
    InternalServerError,
    InvalidJoinCodeError,
    ItemNotInRestaurantError,
    NotFoundError,
    OwnerCannotLeaveError,
    PriceUnavailableError,
    RateLimitedError,
    UnauthorizedError,
    ValidationFailedError,
)
from app.core.join_codes import (
    generate_join_code,
    hash_join_code,
    is_valid_join_code,
    normalize_join_code,
)
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import (
    MEMBER_TOKEN_KIND,
    generate_token,
    hash_token,
    verify_token_digest,
    verify_token_kind,
)
from app.db.models import (
    BillSplit,
    BillSplitLine,
    Campus,
    CartItem,
    FoodGroup,
    GroupMember,
    MenuItem,
    Restaurant,
    normalize_display_name,
)
from app.db.session import read_session, write_transaction
from app.services.combo_service import ComboService
from app.services.split_service import (
    CartLineInput,
    MemberOrderInput,
    _shared_charge_label,
    _solo_fee_label,
    calculate_bill_split,
)

JOIN_CODE_TTL_SECONDS = 86400
MEMBER_TOKEN_TTL_SECONDS = 86400
MAX_JOIN_CODE_ATTEMPTS = 5
MAX_CART_ITEM_QUANTITY = 50
JOIN_CODE_FAIL_LIMIT = 10
JOIN_CODE_FAIL_WINDOW_SECONDS = 900.0
JOIN_GLOBAL_RATE_LIMIT_PER_MIN = 30
GROUP_CREATE_RATE_LIMIT_PER_MIN = 10
GROUP_READ_RATE_LIMIT_PER_MIN = 120
GROUP_LEAVE_RATE_LIMIT_PER_MIN = 30
CART_ITEM_ADD_RATE_LIMIT_PER_MIN = 60
CART_ITEM_DELETE_RATE_LIMIT_PER_MIN = 60
GROUP_SPLIT_RATE_LIMIT_PER_MIN = 120
GROUP_SAVINGS_RATE_LIMIT_PER_MIN = 120
GROUP_FINALIZE_RATE_LIMIT_PER_MIN = 10

_TOKEN_FORMAT_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


def _default_wall_clock() -> datetime:
    return datetime.now(UTC)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_utc(value: str) -> datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


@dataclass(frozen=True)
class VerifiedMember:
    member_id: str
    group_id: str
    display_name: str
    join_order: int
    is_owner: bool
    token_hash: str
    expires_at_utc: datetime


@dataclass(frozen=True)
class CreatedGroupResult:
    group_id: str
    campus_id: str
    restaurant_id: str
    title: str
    join_code: str
    join_code_expires_at: str
    max_members: int
    member_id: str
    display_name: str
    join_order: int
    member_token: str
    token_expires_at: str


@dataclass(frozen=True)
class JoinedGroupResult:
    group_id: str
    member_id: str
    display_name: str
    join_order: int
    member_token: str
    token_expires_at: str


@dataclass(frozen=True)
class GroupRestaurantInfo:
    id: str
    campus_id: str
    name: str
    availability_status: str
    data_source: str


@dataclass(frozen=True)
class MemberSummaryInfo:
    id: str
    display_name: str
    join_order: int
    is_owner: bool
    status: str
    joined_at: str


@dataclass(frozen=True)
class CartItemInfo:
    id: str
    group_id: str
    owner_member_id: str
    owner_display_name: str
    swiggy_item_id: str
    name_snapshot: str
    unit_price_paise: int
    quantity: int
    line_total_paise: int
    price_source: str
    price_fetched_at: str
    added_at: str


@dataclass(frozen=True)
class SplitMemberView:
    member_id: str
    display_name: str
    join_order: int
    counted: bool
    reason: str | None
    food_subtotal_paise: int
    allocated_shared_charge_paise: int
    remainder_paise_applied: int
    payable_paise: int
    solo_baseline_paise: int
    estimated_savings_paise: int


@dataclass(frozen=True)
class SplitView:
    group_id: str
    group_status: str
    snapshot: bool
    computed_at: str | None
    currency: str
    food_subtotal_paise: int
    shared_charge_paise: int
    shared_charge_source: str
    shared_charge_label: str
    solo_fee_assumed_paise: int
    solo_fee_source: str
    solo_fee_label: str
    group_total_paise: int
    total_solo_baseline_paise: int
    total_estimated_savings_paise: int
    rounding_remainder_paise: int
    tie_break_rule: str
    actual_savings_status: str
    members: tuple[SplitMemberView, ...]


@dataclass(frozen=True)
class FinalizedGroupResult:
    group_id: str
    closed_at: str
    bill_split_id: str
    split: SplitView


@dataclass(frozen=True)
class GroupDetailResult:
    group_id: str
    campus_id: str
    restaurant: GroupRestaurantInfo
    title: str
    status: str
    join_code: str | None
    join_code_expires_at: str | None
    max_members: int
    member_count: int
    owner_member_id: str | None
    members: tuple[MemberSummaryInfo, ...]
    items: tuple[CartItemInfo, ...]
    created_at: str
    closed_at: str | None


class GroupService:
    """Transactional service for anonymous group lifecycle operations."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        max_group_size: int = 10,
        shared_charge_simulated_paise: int = 3000,
        solo_fee_assumed_paise: int = 3000,
        wall_clock: Callable[[], datetime] = _default_wall_clock,
        join_code_generator: Callable[[], str] = generate_join_code,
    ) -> None:
        self._session_factory = session_factory
        self._max_group_size = max_group_size
        self._shared_charge_paise = shared_charge_simulated_paise
        self._solo_fee_paise = solo_fee_assumed_paise
        self._wall_clock = wall_clock
        self._join_code_generator = join_code_generator

    def create_group(
        self,
        *,
        campus_id: str,
        restaurant_id: str,
        display_name: str,
        title: str = "",
        max_members: int | None = None,
    ) -> CreatedGroupResult:
        cleaned_name = display_name.strip()
        if not 1 <= len(cleaned_name) <= 40:
            raise ValidationFailedError("Display name must be 1 to 40 characters.")
        cleaned_title = title.strip()
        if len(cleaned_title) > 80:
            raise ValidationFailedError("Title must be at most 80 characters.")

        limit_members = self._max_group_size if max_members is None else max_members
        if type(limit_members) is not int or not 1 <= limit_members <= self._max_group_size:
            raise ValidationFailedError("Maximum members must be between 1 and 10.")

        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        join_expires_iso = _format_utc(now + timedelta(seconds=JOIN_CODE_TTL_SECONDS))
        token_expires_iso = _format_utc(now + timedelta(seconds=MEMBER_TOKEN_TTL_SECONDS))
        group_id = f"grp_{uuid.uuid4().hex}"
        member_id = f"mem_{uuid.uuid4().hex}"
        member_token = generate_token()
        token_digest = hash_token(member_token)

        with write_transaction(self._session_factory) as session:
            campus = session.execute(
                select(Campus).where(
                    Campus.id == campus_id,
                    Campus.is_active == 1,
                )
            ).scalar_one_or_none()
            if campus is None:
                raise NotFoundError("Campus not found.")

            restaurant = session.execute(
                select(Restaurant).where(Restaurant.id == restaurant_id)
            ).scalar_one_or_none()
            if restaurant is None:
                raise NotFoundError("Restaurant not found.")
            if restaurant.campus_id != campus.id:
                raise ValidationFailedError(
                    "Restaurant does not belong to the selected campus."
                )
            if restaurant.availability_status != "OPEN":
                raise ValidationFailedError(
                    "Restaurant is not currently open for new groups."
                )

            selected_code: str | None = None
            for _ in range(MAX_JOIN_CODE_ATTEMPTS):
                candidate = normalize_join_code(self._join_code_generator())
                if not is_valid_join_code(candidate):
                    raise InternalServerError("Could not generate a valid join code.")
                try:
                    with session.begin_nested():
                        session.add(
                            FoodGroup(
                                id=group_id,
                                campus_id=campus.id,
                                restaurant_id=restaurant.id,
                                title=cleaned_title,
                                join_code=candidate,
                                join_code_expires_at=join_expires_iso,
                                status="OPEN",
                                max_members=limit_members,
                                next_join_order=2,
                                shared_charge_paise=self._shared_charge_paise,
                                shared_charge_source="simulated",
                                solo_fee_assumed_paise=self._solo_fee_paise,
                                solo_fee_source="assumption",
                                created_at=now_iso,
                                updated_at=now_iso,
                                closed_at=None,
                            )
                        )
                        session.flush()
                    selected_code = candidate
                    break
                except IntegrityError:
                    continue

            if selected_code is None:
                raise InternalServerError("Could not generate a unique join code.")

            session.add(
                GroupMember(
                    id=member_id,
                    group_id=group_id,
                    display_name=cleaned_name,
                    display_name_normalized=normalize_display_name(cleaned_name),
                    token_hash=token_digest,
                    token_kind=MEMBER_TOKEN_KIND,
                    token_expires_at=token_expires_iso,
                    is_owner=1,
                    join_order=1,
                    status="ACTIVE",
                    joined_at=now_iso,
                    left_at=None,
                )
            )

        return CreatedGroupResult(
            group_id=group_id,
            campus_id=campus_id,
            restaurant_id=restaurant_id,
            title=cleaned_title,
            join_code=selected_code,
            join_code_expires_at=join_expires_iso,
            max_members=limit_members,
            member_id=member_id,
            display_name=cleaned_name,
            join_order=1,
            member_token=member_token,
            token_expires_at=token_expires_iso,
        )

    def join_group(
        self,
        *,
        raw_join_code: str,
        display_name: str,
        rate_limiter: SlidingWindowRateLimiter,
    ) -> JoinedGroupResult:
        cleaned_name = display_name.strip()
        if not 1 <= len(cleaned_name) <= 40:
            raise ValidationFailedError("Display name must be 1 to 40 characters.")
        normalized_name = normalize_display_name(cleaned_name)

        allowed, retry_after = rate_limiter.check(
            "group_join:global",
            limit=JOIN_GLOBAL_RATE_LIMIT_PER_MIN,
            window_seconds=60.0,
        )
        if not allowed:
            raise RateLimitedError(retry_after)

        normalized_code = normalize_join_code(raw_join_code)
        fail_key = f"group_join_fail:{hash_join_code(normalized_code)}"
        blocked, retry_after = rate_limiter.is_blocked(
            fail_key,
            limit=JOIN_CODE_FAIL_LIMIT,
            window_seconds=JOIN_CODE_FAIL_WINDOW_SECONDS,
        )
        if blocked:
            raise RateLimitedError(retry_after)

        if not is_valid_join_code(normalized_code):
            rate_limiter.record_failure(
                fail_key,
                window_seconds=JOIN_CODE_FAIL_WINDOW_SECONDS,
            )
            raise InvalidJoinCodeError()

        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        token_expires_iso = _format_utc(now + timedelta(seconds=MEMBER_TOKEN_TTL_SECONDS))
        member_id = f"mem_{uuid.uuid4().hex}"
        member_token = generate_token()
        token_digest = hash_token(member_token)

        with write_transaction(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.join_code == normalized_code)
            ).scalar_one_or_none()
            if (
                group is None
                or group.status != "OPEN"
                or _parse_utc(group.join_code_expires_at) <= now
            ):
                rate_limiter.record_failure(
                    fail_key,
                    window_seconds=JOIN_CODE_FAIL_WINDOW_SECONDS,
                )
                raise InvalidJoinCodeError()

            active_count = session.execute(
                select(func.count(GroupMember.id)).where(
                    GroupMember.group_id == group.id,
                    GroupMember.status == "ACTIVE",
                )
            ).scalar_one()
            if active_count >= group.max_members:
                raise GroupFullError()

            existing_name = session.execute(
                select(GroupMember.id).where(
                    GroupMember.group_id == group.id,
                    GroupMember.display_name_normalized == normalized_name,
                    GroupMember.status == "ACTIVE",
                )
            ).scalar_one_or_none()
            if existing_name is not None:
                raise DisplayNameTakenError()

            join_order = group.next_join_order
            group.next_join_order = join_order + 1
            group.updated_at = now_iso
            target_group_id = group.id

            try:
                session.add(
                    GroupMember(
                        id=member_id,
                        group_id=target_group_id,
                        display_name=cleaned_name,
                        display_name_normalized=normalized_name,
                        token_hash=token_digest,
                        token_kind=MEMBER_TOKEN_KIND,
                        token_expires_at=token_expires_iso,
                        is_owner=0,
                        join_order=join_order,
                        status="ACTIVE",
                        joined_at=now_iso,
                        left_at=None,
                    )
                )
                session.flush()
            except IntegrityError:
                raise DisplayNameTakenError() from None

        return JoinedGroupResult(
            group_id=target_group_id,
            member_id=member_id,
            display_name=cleaned_name,
            join_order=join_order,
            member_token=member_token,
            token_expires_at=token_expires_iso,
        )

    def authenticate_member(
        self,
        raw_token: object,
        *,
        group_id: str | None = None,
        require_owner: bool = False,
    ) -> VerifiedMember:
        if type(raw_token) is not str or _TOKEN_FORMAT_PATTERN.fullmatch(raw_token) is None:
            raise UnauthorizedError()

        candidate_digest = hash_token(raw_token)
        now = self._wall_clock().astimezone(UTC)

        with read_session(self._session_factory) as session:
            row = session.execute(
                select(GroupMember).where(GroupMember.token_hash == candidate_digest)
            ).scalar_one_or_none()
            if row is None:
                raise UnauthorizedError()
            if not verify_token_digest(raw_token, row.token_hash):
                raise UnauthorizedError()
            if not verify_token_kind(row.token_kind, MEMBER_TOKEN_KIND):
                raise UnauthorizedError()
            if row.status != "ACTIVE":
                raise UnauthorizedError()
            expires_at = _parse_utc(row.token_expires_at)
            if expires_at <= now:
                raise UnauthorizedError()

            verified = VerifiedMember(
                member_id=row.id,
                group_id=row.group_id,
                display_name=row.display_name,
                join_order=row.join_order,
                is_owner=bool(row.is_owner),
                token_hash=row.token_hash,
                expires_at_utc=expires_at,
            )

        if group_id is not None and verified.group_id != group_id:
            raise ForbiddenError()
        if require_owner and not verified.is_owner:
            raise ForbiddenError()
        return verified

    def get_group_details(
        self,
        group_id: str,
        member: VerifiedMember,
    ) -> GroupDetailResult:
        with read_session(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.id == group_id)
            ).scalar_one_or_none()
            if group is None:
                raise NotFoundError("Group not found.")

            restaurant = session.execute(
                select(Restaurant).where(Restaurant.id == group.restaurant_id)
            ).scalar_one()

            member_rows = session.execute(
                select(GroupMember)
                .where(
                    GroupMember.group_id == group_id,
                    GroupMember.status == "ACTIVE",
                )
                .order_by(GroupMember.join_order)
            ).scalars().all()

            summaries = tuple(
                MemberSummaryInfo(
                    id=row.id,
                    display_name=row.display_name,
                    join_order=row.join_order,
                    is_owner=bool(row.is_owner),
                    status=row.status,
                    joined_at=row.joined_at,
                )
                for row in member_rows
            )
            member_names = {m.id: m.display_name for m in summaries}
            cart_rows = session.execute(
                select(CartItem)
                .where(CartItem.group_id == group_id)
                .order_by(CartItem.added_at, CartItem.id)
            ).scalars().all()
            cart_items = tuple(
                CartItemInfo(
                    id=item.id,
                    group_id=item.group_id,
                    owner_member_id=item.owner_member_id,
                    owner_display_name=member_names.get(item.owner_member_id, ""),
                    swiggy_item_id=item.swiggy_item_id,
                    name_snapshot=item.name_snapshot,
                    unit_price_paise=item.unit_price_paise,
                    quantity=item.quantity,
                    line_total_paise=item.unit_price_paise * item.quantity,
                    price_source=item.price_source,
                    price_fetched_at=item.price_fetched_at,
                    added_at=item.added_at,
                )
                for item in cart_rows
            )
            owner_member_id = next((m.id for m in summaries if m.is_owner), None)
            restaurant_info = GroupRestaurantInfo(
                id=restaurant.id,
                campus_id=restaurant.campus_id,
                name=restaurant.name,
                availability_status=restaurant.availability_status,
                data_source=restaurant.data_source,
            )

            return GroupDetailResult(
                group_id=group.id,
                campus_id=group.campus_id,
                restaurant=restaurant_info,
                title=group.title,
                status=group.status,
                join_code=group.join_code if member.is_owner else None,
                join_code_expires_at=(
                    group.join_code_expires_at if member.is_owner else None
                ),
                max_members=group.max_members,
                member_count=len(summaries),
                owner_member_id=owner_member_id,
                members=summaries,
                items=cart_items,
                created_at=group.created_at,
                closed_at=group.closed_at,
            )

    def _require_active_member_in_tx(
        self,
        session: Session,
        group_id: str,
        member: VerifiedMember,
        now: datetime,
        *,
        require_owner: bool = False,
    ) -> GroupMember:
        db_member = session.execute(
            select(GroupMember).where(
                GroupMember.id == member.member_id,
                GroupMember.group_id == group_id,
                GroupMember.status == "ACTIVE",
            )
        ).scalar_one_or_none()
        if db_member is None:
            raise UnauthorizedError()
        if _parse_utc(db_member.token_expires_at) <= now:
            raise UnauthorizedError()
        if require_owner and db_member.is_owner != 1:
            raise ForbiddenError()
        return db_member

    def _build_member_order_inputs(
        self,
        member_rows: list[GroupMember],
        cart_rows: list[CartItem],
    ) -> tuple[MemberOrderInput, ...]:
        items_by_member: dict[str, list[CartLineInput]] = {}
        for row in cart_rows:
            items_by_member.setdefault(row.owner_member_id, []).append(
                CartLineInput(
                    unit_price_paise=row.unit_price_paise,
                    quantity=row.quantity,
                )
            )
        return tuple(
            MemberOrderInput(
                member_id=m.id,
                display_name=m.display_name,
                join_order=m.join_order,
                items=tuple(items_by_member.get(m.id, ())),
            )
            for m in member_rows
        )

    def _build_open_split_view(self, session: Session, group: FoodGroup) -> SplitView:
        member_rows = list(
            session.execute(
                select(GroupMember)
                .where(
                    GroupMember.group_id == group.id,
                    GroupMember.status == "ACTIVE",
                )
                .order_by(GroupMember.join_order)
            ).scalars().all()
        )
        cart_rows = list(
            session.execute(
                select(CartItem)
                .where(CartItem.group_id == group.id)
                .order_by(CartItem.added_at, CartItem.id)
            ).scalars().all()
        )
        calc = calculate_bill_split(
            self._build_member_order_inputs(member_rows, cart_rows),
            shared_charge_paise=group.shared_charge_paise,
            solo_fee_assumed_paise=group.solo_fee_assumed_paise,
        )
        return SplitView(
            group_id=group.id,
            group_status="OPEN",
            snapshot=False,
            computed_at=None,
            currency=calc.currency,
            food_subtotal_paise=calc.food_subtotal_paise,
            shared_charge_paise=calc.shared_charge_paise,
            shared_charge_source=group.shared_charge_source,
            shared_charge_label=calc.shared_charge_label,
            solo_fee_assumed_paise=calc.solo_fee_assumed_paise,
            solo_fee_source=group.solo_fee_source,
            solo_fee_label=calc.solo_fee_label,
            group_total_paise=calc.group_total_paise,
            total_solo_baseline_paise=calc.total_solo_baseline_paise,
            total_estimated_savings_paise=calc.total_estimated_savings_paise,
            rounding_remainder_paise=calc.rounding_remainder_paise,
            tie_break_rule=calc.tie_break_rule,
            actual_savings_status=calc.actual_savings_status,
            members=tuple(
                SplitMemberView(
                    member_id=line.member_id,
                    display_name=line.display_name,
                    join_order=line.join_order,
                    counted=line.counted,
                    reason=line.reason,
                    food_subtotal_paise=line.food_subtotal_paise,
                    allocated_shared_charge_paise=line.allocated_shared_charge_paise,
                    remainder_paise_applied=line.remainder_paise_applied,
                    payable_paise=line.payable_paise,
                    solo_baseline_paise=line.solo_baseline_paise,
                    estimated_savings_paise=line.estimated_savings_paise,
                )
                for line in calc.members
            ),
        )

    def _build_closed_split_view(self, session: Session, group: FoodGroup) -> SplitView:
        bill_split = session.execute(
            select(BillSplit).where(BillSplit.group_id == group.id)
        ).scalar_one_or_none()
        if bill_split is None:
            raise InternalServerError("Bill snapshot is missing for closed group.")
        line_rows = session.execute(
            select(BillSplitLine)
            .where(BillSplitLine.bill_split_id == bill_split.id)
            .order_by(BillSplitLine.join_order)
        ).scalars().all()
        return SplitView(
            group_id=group.id,
            group_status="CLOSED",
            snapshot=True,
            computed_at=bill_split.computed_at,
            currency=bill_split.currency,
            food_subtotal_paise=bill_split.food_subtotal_paise,
            shared_charge_paise=bill_split.shared_charge_paise,
            shared_charge_source=bill_split.shared_charge_source,
            shared_charge_label=_shared_charge_label(bill_split.shared_charge_paise),
            solo_fee_assumed_paise=bill_split.solo_fee_assumed_paise,
            solo_fee_source=bill_split.solo_fee_source,
            solo_fee_label=_solo_fee_label(bill_split.solo_fee_assumed_paise),
            group_total_paise=bill_split.group_total_paise,
            total_solo_baseline_paise=bill_split.total_solo_baseline_paise,
            total_estimated_savings_paise=bill_split.total_estimated_savings_paise,
            rounding_remainder_paise=bill_split.rounding_remainder_paise,
            tie_break_rule=bill_split.tie_break_rule,
            actual_savings_status=bill_split.actual_savings_status,
            members=tuple(
                SplitMemberView(
                    member_id=line.member_id,
                    display_name=line.display_name_snapshot,
                    join_order=line.join_order,
                    counted=bool(line.counted),
                    reason=line.reason,
                    food_subtotal_paise=line.food_subtotal_paise,
                    allocated_shared_charge_paise=line.allocated_shared_charge_paise,
                    remainder_paise_applied=line.remainder_paise_applied,
                    payable_paise=line.payable_paise,
                    solo_baseline_paise=line.solo_baseline_paise,
                    estimated_savings_paise=line.estimated_savings_paise,
                )
                for line in line_rows
            ),
        )

    def add_cart_item(
        self,
        group_id: str,
        member: VerifiedMember,
        *,
        swiggy_item_id: str,
        quantity: int,
    ) -> tuple[CartItemInfo, bool]:
        if type(quantity) is not int or not 1 <= quantity <= MAX_CART_ITEM_QUANTITY:
            raise ValidationFailedError("Quantity must be an integer from 1 to 50.")

        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)

        with write_transaction(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.id == group_id)
            ).scalar_one_or_none()
            if group is None:
                raise NotFoundError("Group not found.")
            if group.status != "OPEN":
                raise GroupNotOpenError()

            db_member = self._require_active_member_in_tx(session, group_id, member, now)

            menu_item = session.execute(
                select(MenuItem).where(
                    MenuItem.restaurant_id == group.restaurant_id,
                    MenuItem.external_item_id == swiggy_item_id,
                )
            ).scalar_one_or_none()
            if menu_item is None:
                raise ItemNotInRestaurantError()
            if menu_item.is_available != 1:
                raise PriceUnavailableError()

            existing = session.execute(
                select(CartItem).where(
                    CartItem.group_id == group.id,
                    CartItem.owner_member_id == db_member.id,
                    CartItem.swiggy_item_id == menu_item.external_item_id,
                )
            ).scalar_one_or_none()

            if existing is not None:
                merged_qty = existing.quantity + quantity
                if merged_qty > MAX_CART_ITEM_QUANTITY:
                    raise ValidationFailedError(
                        "Total quantity for an item cannot exceed 50."
                    )
                existing.quantity = merged_qty
                group.updated_at = now_iso
                session.flush()
                cart_row = existing
                merged = True
            else:
                cart_row = CartItem(
                    id=f"ci_{uuid.uuid4().hex}",
                    group_id=group.id,
                    owner_member_id=db_member.id,
                    menu_item_id=menu_item.id,
                    swiggy_item_id=menu_item.external_item_id,
                    name_snapshot=menu_item.name,
                    unit_price_paise=menu_item.unit_price_paise,
                    quantity=quantity,
                    price_source=menu_item.data_source,
                    price_fetched_at=menu_item.price_fetched_at,
                    added_at=now_iso,
                )
                session.add(cart_row)
                group.updated_at = now_iso
                session.flush()
                merged = False

            info = CartItemInfo(
                id=cart_row.id,
                group_id=cart_row.group_id,
                owner_member_id=cart_row.owner_member_id,
                owner_display_name=db_member.display_name,
                swiggy_item_id=cart_row.swiggy_item_id,
                name_snapshot=cart_row.name_snapshot,
                unit_price_paise=cart_row.unit_price_paise,
                quantity=cart_row.quantity,
                line_total_paise=cart_row.unit_price_paise * cart_row.quantity,
                price_source=cart_row.price_source,
                price_fetched_at=cart_row.price_fetched_at,
                added_at=cart_row.added_at,
            )
            return info, merged

    def delete_cart_item(
        self,
        group_id: str,
        item_id: str,
        member: VerifiedMember,
    ) -> None:
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)

        with write_transaction(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.id == group_id)
            ).scalar_one_or_none()
            if group is None:
                raise NotFoundError("Group not found.")
            if group.status != "OPEN":
                raise GroupNotOpenError()

            db_member = self._require_active_member_in_tx(session, group_id, member, now)

            cart_row = session.execute(
                select(CartItem).where(
                    CartItem.id == item_id,
                    CartItem.group_id == group_id,
                )
            ).scalar_one_or_none()
            if cart_row is None:
                raise NotFoundError("Cart item not found.")
            if cart_row.owner_member_id != db_member.id:
                raise ForbiddenError("You can only delete your own cart items.")

            session.delete(cart_row)
            group.updated_at = now_iso
            session.flush()

    def get_group_split(self, group_id: str, _member: VerifiedMember) -> SplitView:
        with read_session(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.id == group_id)
            ).scalar_one_or_none()
            if group is None:
                raise NotFoundError("Group not found.")
            if group.status == "OPEN":
                return self._build_open_split_view(session, group)
            if group.status == "CLOSED":
                return self._build_closed_split_view(session, group)
            raise GroupNotOpenError()

    def get_group_savings(self, group_id: str, member: VerifiedMember) -> SplitView:
        return self.get_group_split(group_id, member)

    def finalize_group(
        self,
        group_id: str,
        member: VerifiedMember,
    ) -> FinalizedGroupResult:
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)

        with write_transaction(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.id == group_id)
            ).scalar_one_or_none()
            if group is None:
                raise NotFoundError("Group not found.")
            if group.status != "OPEN":
                raise GroupNotOpenError()

            self._require_active_member_in_tx(
                session,
                group_id,
                member,
                now,
                require_owner=True,
            )

            member_rows = list(
                session.execute(
                    select(GroupMember)
                    .where(
                        GroupMember.group_id == group_id,
                        GroupMember.status == "ACTIVE",
                    )
                    .order_by(GroupMember.join_order)
                ).scalars().all()
            )
            cart_rows = list(
                session.execute(
                    select(CartItem)
                    .where(CartItem.group_id == group_id)
                    .order_by(CartItem.added_at, CartItem.id)
                ).scalars().all()
            )
            if not cart_rows:
                raise GroupEmptyError()

            calc = calculate_bill_split(
                self._build_member_order_inputs(member_rows, cart_rows),
                shared_charge_paise=group.shared_charge_paise,
                solo_fee_assumed_paise=group.solo_fee_assumed_paise,
            )

            bill_split_id = f"bs_{uuid.uuid4().hex}"
            session.add(
                BillSplit(
                    id=bill_split_id,
                    group_id=group.id,
                    currency=calc.currency,
                    food_subtotal_paise=calc.food_subtotal_paise,
                    shared_charge_paise=calc.shared_charge_paise,
                    shared_charge_source=group.shared_charge_source,
                    solo_fee_assumed_paise=calc.solo_fee_assumed_paise,
                    solo_fee_source=group.solo_fee_source,
                    group_total_paise=calc.group_total_paise,
                    total_solo_baseline_paise=calc.total_solo_baseline_paise,
                    total_estimated_savings_paise=calc.total_estimated_savings_paise,
                    rounding_remainder_paise=calc.rounding_remainder_paise,
                    tie_break_rule=calc.tie_break_rule,
                    actual_savings_status=calc.actual_savings_status,
                    computed_at=now_iso,
                )
            )
            session.flush()

            for line in calc.members:
                session.add(
                    BillSplitLine(
                        id=f"bsl_{uuid.uuid4().hex}",
                        bill_split_id=bill_split_id,
                        member_id=line.member_id,
                        display_name_snapshot=line.display_name,
                        join_order=line.join_order,
                        counted=1 if line.counted else 0,
                        reason=line.reason,
                        food_subtotal_paise=line.food_subtotal_paise,
                        allocated_shared_charge_paise=line.allocated_shared_charge_paise,
                        remainder_paise_applied=line.remainder_paise_applied,
                        payable_paise=line.payable_paise,
                        solo_baseline_paise=line.solo_baseline_paise,
                        estimated_savings_paise=line.estimated_savings_paise,
                    )
                )
            session.flush()

            # Revalidate and snapshot any applied Smart Combo atomically before closing.
            ComboService(
                self._session_factory,
                wall_clock=self._wall_clock,
            ).persist_snapshot_if_applied_in_session(
                session,
                group.id,
                bill_split_id,
                now,
            )

            group.status = "CLOSED"
            group.closed_at = now_iso
            group.updated_at = now_iso
            session.flush()

            split_view = SplitView(
                group_id=group.id,
                group_status="CLOSED",
                snapshot=True,
                computed_at=now_iso,
                currency=calc.currency,
                food_subtotal_paise=calc.food_subtotal_paise,
                shared_charge_paise=calc.shared_charge_paise,
                shared_charge_source=group.shared_charge_source,
                shared_charge_label=calc.shared_charge_label,
                solo_fee_assumed_paise=calc.solo_fee_assumed_paise,
                solo_fee_source=group.solo_fee_source,
                solo_fee_label=calc.solo_fee_label,
                group_total_paise=calc.group_total_paise,
                total_solo_baseline_paise=calc.total_solo_baseline_paise,
                total_estimated_savings_paise=calc.total_estimated_savings_paise,
                rounding_remainder_paise=calc.rounding_remainder_paise,
                tie_break_rule=calc.tie_break_rule,
                actual_savings_status=calc.actual_savings_status,
                members=tuple(
                    SplitMemberView(
                        member_id=line.member_id,
                        display_name=line.display_name,
                        join_order=line.join_order,
                        counted=line.counted,
                        reason=line.reason,
                        food_subtotal_paise=line.food_subtotal_paise,
                        allocated_shared_charge_paise=line.allocated_shared_charge_paise,
                        remainder_paise_applied=line.remainder_paise_applied,
                        payable_paise=line.payable_paise,
                        solo_baseline_paise=line.solo_baseline_paise,
                        estimated_savings_paise=line.estimated_savings_paise,
                    )
                    for line in calc.members
                ),
            )
            return FinalizedGroupResult(
                group_id=group.id,
                closed_at=now_iso,
                bill_split_id=bill_split_id,
                split=split_view,
            )

    def leave_group(self, group_id: str, member: VerifiedMember) -> str:
        now_iso = _format_utc(self._wall_clock().astimezone(UTC))

        with write_transaction(self._session_factory) as session:
            group = session.execute(
                select(FoodGroup).where(FoodGroup.id == group_id)
            ).scalar_one_or_none()
            if group is None:
                raise NotFoundError("Group not found.")
            if group.status != "OPEN":
                raise GroupNotOpenError()

            db_member = session.execute(
                select(GroupMember).where(
                    GroupMember.id == member.member_id,
                    GroupMember.group_id == group_id,
                    GroupMember.status == "ACTIVE",
                )
            ).scalar_one_or_none()
            if db_member is None:
                raise UnauthorizedError()

            active_count = session.execute(
                select(func.count(GroupMember.id)).where(
                    GroupMember.group_id == group_id,
                    GroupMember.status == "ACTIVE",
                )
            ).scalar_one()

            if db_member.is_owner == 1 and active_count > 1:
                raise OwnerCannotLeaveError()

            session.execute(
                delete(CartItem).where(
                    CartItem.group_id == group_id,
                    CartItem.owner_member_id == db_member.id,
                )
            )
            db_member.status = "LEFT"
            db_member.left_at = now_iso

            if db_member.is_owner == 1:
                group.status = "CANCELLED"
                group.closed_at = now_iso
                new_status = "CANCELLED"
            else:
                new_status = "OPEN"

            group.updated_at = now_iso
            return new_status
