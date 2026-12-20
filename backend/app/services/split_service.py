"""Pure integer-paise bill-splitting and illustrative savings engine.

Zero database, HTTP, or FastAPI dependencies. Inputs are never mutated.
All monetary calculations use exact Python integer arithmetic (paise only).
No verified discounts or coupon calculations exist in the MVP.
"""

from collections.abc import Sequence
from dataclasses import dataclass

EMPTY_CART_REASON = "Not counted – No items in cart"
TIE_BREAK_RULE = "largest_remainder_then_earliest_join_order"
ACTUAL_SAVINGS_STATUS = "not_available"
DEFAULT_SHARED_CHARGE_PAISE = 3000
DEFAULT_SOLO_FEE_ASSUMED_PAISE = 3000


def _require_non_negative_int(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative int (bool rejected).")
    return value


def _require_positive_int(value: object, name: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive int (bool rejected).")
    return value


def _require_non_empty_str(value: object, name: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value


def _format_inr(paise: int) -> str:
    rupees, rem = divmod(paise, 100)
    if rem == 0:
        return f"₹{rupees}"
    return f"₹{rupees}.{rem:02d}"


def _shared_charge_label(paise: int) -> str:
    return f"Simulated shared delivery charge – {_format_inr(paise)}"


def _solo_fee_label(paise: int) -> str:
    return f"Assumed solo delivery fee – {_format_inr(paise)} (not a Swiggy quote)"


@dataclass(frozen=True)
class CartLineInput:
    unit_price_paise: int
    quantity: int


@dataclass(frozen=True)
class MemberOrderInput:
    member_id: str
    display_name: str
    join_order: int
    items: tuple[CartLineInput, ...] = ()


@dataclass(frozen=True)
class MemberSplitResult:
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
    estimated: bool = True


@dataclass(frozen=True)
class BillSplitResult:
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
    estimated: bool
    actual_savings_status: str
    members: tuple[MemberSplitResult, ...]


def calculate_bill_split(
    members: Sequence[MemberOrderInput],
    *,
    shared_charge_paise: int = DEFAULT_SHARED_CHARGE_PAISE,
    solo_fee_assumed_paise: int = DEFAULT_SOLO_FEE_ASSUMED_PAISE,
) -> BillSplitResult:
    """Compute exact proportional bill split and illustrative savings in paise."""
    shared_fee = _require_non_negative_int(shared_charge_paise, "shared_charge_paise")
    solo_fee = _require_non_negative_int(
        solo_fee_assumed_paise,
        "solo_fee_assumed_paise",
    )

    seen_ids: set[str] = set()
    seen_orders: set[int] = set()
    prepared: list[tuple[str, str, int, int]] = []

    for member in members:
        if not isinstance(member, MemberOrderInput):
            raise ValueError("Each entry in members must be a MemberOrderInput.")
        member_id = _require_non_empty_str(member.member_id, "member_id")
        display_name = _require_non_empty_str(member.display_name, "display_name")
        join_order = _require_positive_int(member.join_order, "join_order")
        if member_id in seen_ids:
            raise ValueError("Duplicate member_id is not allowed.")
        if join_order in seen_orders:
            raise ValueError("Duplicate join_order is not allowed.")
        seen_ids.add(member_id)
        seen_orders.add(join_order)

        subtotal = 0
        for item in member.items:
            if not isinstance(item, CartLineInput):
                raise ValueError("Each cart entry must be a CartLineInput.")
            unit_price = _require_non_negative_int(
                item.unit_price_paise,
                "unit_price_paise",
            )
            qty = _require_positive_int(item.quantity, "quantity")
            subtotal += unit_price * qty

        prepared.append((member_id, display_name, join_order, subtotal))

    prepared.sort(key=lambda entry: entry[2])
    total_subtotal = sum(entry[3] for entry in prepared)

    if total_subtotal == 0:
        empty_results = tuple(
            MemberSplitResult(
                member_id=member_id,
                display_name=display_name,
                join_order=join_order,
                counted=False,
                reason=EMPTY_CART_REASON,
                food_subtotal_paise=0,
                allocated_shared_charge_paise=0,
                remainder_paise_applied=0,
                payable_paise=0,
                solo_baseline_paise=0,
                estimated_savings_paise=0,
                estimated=True,
            )
            for member_id, display_name, join_order, _subtotal in prepared
        )
        return BillSplitResult(
            currency="INR",
            food_subtotal_paise=0,
            shared_charge_paise=0,
            shared_charge_source="simulated",
            shared_charge_label=_shared_charge_label(0),
            solo_fee_assumed_paise=solo_fee,
            solo_fee_source="assumption",
            solo_fee_label=_solo_fee_label(solo_fee),
            group_total_paise=0,
            total_solo_baseline_paise=0,
            total_estimated_savings_paise=0,
            rounding_remainder_paise=0,
            tie_break_rule=TIE_BREAK_RULE,
            estimated=True,
            actual_savings_status=ACTUAL_SAVINGS_STATUS,
            members=empty_results,
        )

    active_allocations: list[tuple[str, int, int, int]] = []
    for member_id, _display_name, join_order, subtotal in prepared:
        if subtotal > 0:
            floor_share = (shared_fee * subtotal) // total_subtotal
            rem_numerator = (shared_fee * subtotal) % total_subtotal
            active_allocations.append((member_id, join_order, floor_share, rem_numerator))

    leftover = shared_fee - sum(entry[2] for entry in active_allocations)
    bonus_ids = {
        entry[0]
        for entry in sorted(
            active_allocations,
            key=lambda entry: (-entry[3], entry[1]),
        )[:leftover]
    }
    floor_map = {entry[0]: entry[2] for entry in active_allocations}

    results: list[MemberSplitResult] = []
    for member_id, display_name, join_order, subtotal in prepared:
        if subtotal == 0:
            results.append(
                MemberSplitResult(
                    member_id=member_id,
                    display_name=display_name,
                    join_order=join_order,
                    counted=False,
                    reason=EMPTY_CART_REASON,
                    food_subtotal_paise=0,
                    allocated_shared_charge_paise=0,
                    remainder_paise_applied=0,
                    payable_paise=0,
                    solo_baseline_paise=0,
                    estimated_savings_paise=0,
                    estimated=True,
                )
            )
            continue

        remainder_applied = 1 if member_id in bonus_ids else 0
        allocated_fee = floor_map[member_id] + remainder_applied
        payable = subtotal + allocated_fee
        solo_baseline = subtotal + solo_fee
        estimated_savings = solo_baseline - payable
        results.append(
            MemberSplitResult(
                member_id=member_id,
                display_name=display_name,
                join_order=join_order,
                counted=True,
                reason=None,
                food_subtotal_paise=subtotal,
                allocated_shared_charge_paise=allocated_fee,
                remainder_paise_applied=remainder_applied,
                payable_paise=payable,
                solo_baseline_paise=solo_baseline,
                estimated_savings_paise=estimated_savings,
                estimated=True,
            )
        )

    allocated_sum = sum(r.allocated_shared_charge_paise for r in results)
    group_total = sum(r.payable_paise for r in results)
    total_solo = sum(r.solo_baseline_paise for r in results)
    total_savings = sum(r.estimated_savings_paise for r in results)

    assert allocated_sum == shared_fee
    assert group_total == total_subtotal + shared_fee
    assert total_savings == total_solo - group_total

    return BillSplitResult(
        currency="INR",
        food_subtotal_paise=total_subtotal,
        shared_charge_paise=shared_fee,
        shared_charge_source="simulated",
        shared_charge_label=_shared_charge_label(shared_fee),
        solo_fee_assumed_paise=solo_fee,
        solo_fee_source="assumption",
        solo_fee_label=_solo_fee_label(solo_fee),
        group_total_paise=group_total,
        total_solo_baseline_paise=total_solo,
        total_estimated_savings_paise=total_savings,
        rounding_remainder_paise=leftover,
        tie_break_rule=TIE_BREAK_RULE,
        estimated=True,
        actual_savings_status=ACTUAL_SAVINGS_STATUS,
        members=tuple(results),
    )
