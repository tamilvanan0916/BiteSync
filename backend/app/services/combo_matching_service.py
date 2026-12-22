"""Pure integer-paise combo cart matching and member-wise discount allocation.

Zero database, HTTP, or floating-point financial dependencies.
Deterministic largest-remainder allocation with earliest join_order tie-break.
Preserves unrelated items, prevents negative member totals, excludes empty
members from charges and discounts, and preserves existing delivery allocation.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.split_service import (
    DEFAULT_SHARED_CHARGE_PAISE,
    DEFAULT_SOLO_FEE_ASSUMED_PAISE,
    EMPTY_CART_REASON,
    CartLineInput,
    MemberOrderInput,
    calculate_bill_split,
)

DISCOUNT_TIE_BREAK_RULE = "largest_remainder_then_earliest_join_order"


@dataclass(frozen=True)
class ComboRequirement:
    menu_item_id: str
    swiggy_item_id: str
    name: str
    quantity: int
    unit_price_snapshot_paise: int


@dataclass(frozen=True)
class CartEntryForMatch:
    cart_item_id: str
    owner_member_id: str
    owner_display_name: str
    join_order: int
    menu_item_id: str | None
    swiggy_item_id: str
    name_snapshot: str
    unit_price_paise: int
    quantity: int
    added_at: str


@dataclass(frozen=True)
class MatchedItemLine:
    menu_item_id: str
    swiggy_item_id: str
    name: str
    required_quantity: int
    cart_quantity: int
    matched_quantity: int
    shortfall_quantity: int


@dataclass(frozen=True)
class ComboMatchResult:
    match_status: str  # "EXACT" | "PARTIAL" | "NONE"
    can_apply: bool
    matched_items: tuple[MatchedItemLine, ...]
    missing_items: tuple[MatchedItemLine, ...]
    unmatched_cart_item_ids: tuple[str, ...]
    matched_unit_count: int
    required_unit_count: int
    eligible_food_paise: int
    estimated_discount_paise: int


@dataclass(frozen=True)
class MemberComboSavingsLine:
    member_id: str
    display_name: str
    join_order: int
    counted: bool
    reason: str | None
    food_subtotal_paise: int
    eligible_food_paise: int
    unrelated_food_paise: int
    combo_discount_paise: int
    discount_remainder_applied: int
    discounted_food_subtotal_paise: int
    allocated_shared_charge_paise: int
    final_payable_paise: int
    solo_baseline_paise: int
    estimated_total_savings_paise: int


@dataclass(frozen=True)
class ComboSavingsBreakdown:
    currency: str
    combo_id: str
    combo_name: str
    combo_original_price_paise: int
    combo_price_paise: int
    configured_discount_paise: int
    eligible_food_paise: int
    applied_discount_paise: int
    food_subtotal_before_discount_paise: int
    food_subtotal_after_discount_paise: int
    shared_charge_paise: int
    solo_fee_assumed_paise: int
    final_group_total_paise: int
    total_solo_baseline_paise: int
    total_estimated_savings_paise: int
    discount_remainder_paise: int
    tie_break_rule: str
    members: tuple[MemberComboSavingsLine, ...]


def match_combo_to_cart(
    requirements: Sequence[ComboRequirement],
    cart_entries: Sequence[CartEntryForMatch],
    *,
    combo_price_paise: int,
    original_price_paise: int,
    same_restaurant: bool = True,
    same_campus: bool = True,
    combo_is_active: bool = True,
    all_items_available: bool = True,
) -> ComboMatchResult:
    """Evaluate exact vs partial combo match without mutating any cart items."""
    if not requirements:
        raise ValueError("Combo must contain at least one item requirement.")
    if type(combo_price_paise) is not int or combo_price_paise <= 0:
        raise ValueError("combo_price_paise must be a positive int.")
    if type(original_price_paise) is not int or original_price_paise <= combo_price_paise:
        raise ValueError("original_price_paise must exceed combo_price_paise.")

    # Aggregate cart quantities by menu_item_id (fallback to swiggy_item_id match).
    qty_by_menu_id: dict[str, int] = {}
    entries_by_menu_id: dict[str, list[CartEntryForMatch]] = {}
    for entry in cart_entries:
        if entry.menu_item_id is not None:
            qty_by_menu_id[entry.menu_item_id] = (
                qty_by_menu_id.get(entry.menu_item_id, 0) + entry.quantity
            )
            entries_by_menu_id.setdefault(entry.menu_item_id, []).append(entry)

    matched_lines: list[MatchedItemLine] = []
    missing_lines: list[MatchedItemLine] = []
    matched_cart_ids: set[str] = set()
    total_required = 0
    total_matched = 0
    eligible_food_paise = 0

    for req in requirements:
        if type(req.quantity) is not int or req.quantity < 1:
            raise ValueError("Combo requirement quantity must be a positive int.")
        total_required += req.quantity
        cart_qty = qty_by_menu_id.get(req.menu_item_id, 0) if same_restaurant and same_campus else 0
        matched_qty = min(cart_qty, req.quantity)
        shortfall = req.quantity - matched_qty
        total_matched += matched_qty

        line = MatchedItemLine(
            menu_item_id=req.menu_item_id,
            swiggy_item_id=req.swiggy_item_id,
            name=req.name,
            required_quantity=req.quantity,
            cart_quantity=cart_qty,
            matched_quantity=matched_qty,
            shortfall_quantity=shortfall,
        )
        if matched_qty > 0:
            matched_lines.append(line)
            # Allocate deterministic cart units in (join_order, added_at, cart_item_id) order.
            needed = matched_qty
            ordered = sorted(
                entries_by_menu_id.get(req.menu_item_id, ()),
                key=lambda e: (e.join_order, e.added_at, e.cart_item_id),
            )
            for ent in ordered:
                if needed <= 0:
                    break
                take = min(needed, ent.quantity)
                eligible_food_paise += take * ent.unit_price_paise
                matched_cart_ids.add(ent.cart_item_id)
                needed -= take
        if shortfall > 0:
            missing_lines.append(line)

    unmatched_ids = tuple(
        sorted(e.cart_item_id for e in cart_entries if e.cart_item_id not in matched_cart_ids)
    )
    if not same_restaurant or not same_campus or total_matched == 0:
        status = "NONE"
    elif total_matched == total_required:
        status = "EXACT"
    else:
        status = "PARTIAL"

    configured_discount = original_price_paise - combo_price_paise
    can_apply = (
        status == "EXACT"
        and combo_is_active
        and same_restaurant
        and same_campus
        and all_items_available
        and eligible_food_paise > 0
        and configured_discount < eligible_food_paise
    )
    est_discount = (
        min(configured_discount, max(0, eligible_food_paise - 1))
        if status == "EXACT" and eligible_food_paise > 0
        else 0
    )
    return ComboMatchResult(
        match_status=status,
        can_apply=can_apply,
        matched_items=tuple(matched_lines),
        missing_items=tuple(missing_lines),
        unmatched_cart_item_ids=unmatched_ids,
        matched_unit_count=total_matched,
        required_unit_count=total_required,
        eligible_food_paise=eligible_food_paise,
        estimated_discount_paise=est_discount,
    )


def allocate_combo_discount(
    *,
    combo_id: str,
    combo_name: str,
    original_price_paise: int,
    combo_price_paise: int,
    requirements: Sequence[ComboRequirement],
    active_members: Sequence[tuple[str, str, int]],  # (member_id, display_name, join_order)
    cart_entries: Sequence[CartEntryForMatch],
    shared_charge_paise: int = DEFAULT_SHARED_CHARGE_PAISE,
    solo_fee_assumed_paise: int = DEFAULT_SOLO_FEE_ASSUMED_PAISE,
) -> ComboSavingsBreakdown:
    """Allocate a combo discount proportionally in integer paise with exact reconciliation.

    1. Allocates up to combo quantity per item in deterministic (join_order, added_at, id)
       order so excess unmatched units keep their full original price.
    2. Splits combo discount across members proportionally to eligible food value using
       largest-remainder allocation with earliest join_order tie-breaking.
    3. Preserves existing delivery charge allocation from split_service.calculate_bill_split().
    4. Prevents negative member totals and excludes empty-cart members.
    """
    if type(combo_price_paise) is not int or combo_price_paise <= 0:
        raise ValueError("combo_price_paise must be a positive int.")
    if type(original_price_paise) is not int or original_price_paise <= combo_price_paise:
        raise ValueError("original_price_paise must exceed combo_price_paise.")
    configured_discount = original_price_paise - combo_price_paise

    ordered_members = sorted(active_members, key=lambda m: m[2])
    member_subtotals: dict[str, int] = {m[0]: 0 for m in ordered_members}
    cart_lines_by_member: dict[str, list[CartLineInput]] = {m[0]: [] for m in ordered_members}
    entries_by_menu: dict[str, list[CartEntryForMatch]] = {}

    for entry in cart_entries:
        if entry.owner_member_id not in member_subtotals:
            raise ValueError("Cart entry belongs to a member not in active_members.")
        if type(entry.unit_price_paise) is not int or entry.unit_price_paise < 0:
            raise ValueError("unit_price_paise must be a non-negative int.")
        if type(entry.quantity) is not int or entry.quantity < 1:
            raise ValueError("quantity must be a positive int.")
        member_subtotals[entry.owner_member_id] += entry.unit_price_paise * entry.quantity
        cart_lines_by_member[entry.owner_member_id].append(
            CartLineInput(entry.unit_price_paise, entry.quantity)
        )
        if entry.menu_item_id is not None:
            entries_by_menu.setdefault(entry.menu_item_id, []).append(entry)

    # Compute eligible food value per member from matched combo units only.
    eligible_by_member: dict[str, int] = {m[0]: 0 for m in ordered_members}
    for req in requirements:
        needed = req.quantity
        candidates = sorted(
            entries_by_menu.get(req.menu_item_id, ()),
            key=lambda e: (e.join_order, e.added_at, e.cart_item_id),
        )
        available = sum(e.quantity for e in candidates)
        if available < needed:
            raise ValueError("Cart does not contain required combo quantity.")
        for ent in candidates:
            if needed <= 0:
                break
            take = min(needed, ent.quantity)
            eligible_by_member[ent.owner_member_id] += take * ent.unit_price_paise
            needed -= take

    total_eligible = sum(eligible_by_member.values())
    if total_eligible <= 0:
        raise ValueError("Eligible food value must be positive.")

    # Never allow discount to make eligible food negative (preserve >= 1 paisa food value).
    applied_discount = min(configured_discount, max(0, total_eligible - 1))
    if applied_discount <= 0:
        raise ValueError("Applied combo discount must be positive.")

    # Preserve existing delivery-charge allocation verbatim from split_service.
    base_split = calculate_bill_split(
        tuple(
            MemberOrderInput(
                member_id=m_id,
                display_name=d_name,
                join_order=j_order,
                items=tuple(cart_lines_by_member[m_id]),
            )
            for m_id, d_name, j_order in ordered_members
        ),
        shared_charge_paise=shared_charge_paise,
        solo_fee_assumed_paise=solo_fee_assumed_paise,
    )
    base_by_member = {m.member_id: m for m in base_split.members}

    # Largest-remainder allocation of applied_discount proportional to eligible_by_member.
    alloc_rows: list[tuple[str, int, int, int]] = []
    for m_id, _d_name, j_order in ordered_members:
        elig = eligible_by_member[m_id]
        if elig > 0:
            floor_disc = (applied_discount * elig) // total_eligible
            rem_num = (applied_discount * elig) % total_eligible
            alloc_rows.append((m_id, j_order, floor_disc, rem_num))

    leftover = applied_discount - sum(r[2] for r in alloc_rows)
    bonus_ids = {
        r[0]
        for r in sorted(alloc_rows, key=lambda r: (-r[3], r[1]))[:leftover]
    }
    floor_map = {r[0]: r[2] for r in alloc_rows}

    member_results: list[MemberComboSavingsLine] = []
    for m_id, d_name, j_order in ordered_members:
        base_line = base_by_member[m_id]
        if not base_line.counted:
            member_results.append(
                MemberComboSavingsLine(
                    member_id=m_id,
                    display_name=d_name,
                    join_order=j_order,
                    counted=False,
                    reason=EMPTY_CART_REASON,
                    food_subtotal_paise=0,
                    eligible_food_paise=0,
                    unrelated_food_paise=0,
                    combo_discount_paise=0,
                    discount_remainder_applied=0,
                    discounted_food_subtotal_paise=0,
                    allocated_shared_charge_paise=0,
                    final_payable_paise=0,
                    solo_baseline_paise=0,
                    estimated_total_savings_paise=0,
                )
            )
            continue

        elig = eligible_by_member[m_id]
        subtotal = member_subtotals[m_id]
        rem_applied = 1 if (elig > 0 and m_id in bonus_ids) else 0
        member_disc = (floor_map[m_id] + rem_applied) if elig > 0 else 0
        # Guard against negative discounted food totals.
        if member_disc > elig:
            raise ValueError("Allocated member discount exceeds eligible food value.")
        discounted_food = subtotal - member_disc
        assert discounted_food >= 0
        unrelated_food = subtotal - elig
        final_payable = discounted_food + base_line.allocated_shared_charge_paise
        solo_baseline = base_line.solo_baseline_paise
        total_savings = solo_baseline - final_payable
        member_results.append(
            MemberComboSavingsLine(
                member_id=m_id,
                display_name=d_name,
                join_order=j_order,
                counted=True,
                reason=None,
                food_subtotal_paise=subtotal,
                eligible_food_paise=elig,
                unrelated_food_paise=unrelated_food,
                combo_discount_paise=member_disc,
                discount_remainder_applied=rem_applied,
                discounted_food_subtotal_paise=discounted_food,
                allocated_shared_charge_paise=base_line.allocated_shared_charge_paise,
                final_payable_paise=final_payable,
                solo_baseline_paise=solo_baseline,
                estimated_total_savings_paise=total_savings,
            )
        )

    food_before = sum(m.food_subtotal_paise for m in member_results)
    food_after = sum(m.discounted_food_subtotal_paise for m in member_results)
    discount_sum = sum(m.combo_discount_paise for m in member_results)
    final_group_total = food_after + base_split.shared_charge_paise
    payable_sum = sum(m.final_payable_paise for m in member_results)
    solo_sum = sum(m.solo_baseline_paise for m in member_results)
    savings_sum = sum(m.estimated_total_savings_paise for m in member_results)

    # Mandatory exact integer-paise conservation invariants.
    assert discount_sum == applied_discount
    assert food_after == food_before - applied_discount
    assert payable_sum == final_group_total
    assert savings_sum == solo_sum - final_group_total

    return ComboSavingsBreakdown(
        currency="INR",
        combo_id=combo_id,
        combo_name=combo_name,
        combo_original_price_paise=original_price_paise,
        combo_price_paise=combo_price_paise,
        configured_discount_paise=configured_discount,
        eligible_food_paise=total_eligible,
        applied_discount_paise=applied_discount,
        food_subtotal_before_discount_paise=food_before,
        food_subtotal_after_discount_paise=food_after,
        shared_charge_paise=base_split.shared_charge_paise,
        solo_fee_assumed_paise=base_split.solo_fee_assumed_paise,
        final_group_total_paise=final_group_total,
        total_solo_baseline_paise=solo_sum,
        total_estimated_savings_paise=savings_sum,
        discount_remainder_paise=leftover,
        tie_break_rule=DISCOUNT_TIE_BREAK_RULE,
        members=tuple(member_results),
    )
