"""Unit tests for pure integer-paise combo cart matching and discount allocation."""

import pytest

from app.services.combo_matching_service import (
    CartEntryForMatch,
    ComboRequirement,
    allocate_combo_discount,
    match_combo_to_cart,
)


def _reqs():
    return [
        ComboRequirement("m1", "ext1", "Biryani", 1, 20000),
        ComboRequirement("m2", "ext2", "Starter", 1, 10000),
    ]


def test_exact_partial_none_and_guards():
    reqs = _reqs()
    entries = [
        CartEntryForMatch("c1", "u1", "A", 1, "m1", "ext1", "Biryani", 20000, 1, "t1"),
        CartEntryForMatch("c2", "u2", "B", 2, "m2", "ext2", "Starter", 10000, 1, "t2"),
        CartEntryForMatch("c3", "u2", "B", 2, "m9", "ext9", "Tea", 5000, 1, "t3"),
    ]
    exact = match_combo_to_cart(reqs, entries, combo_price_paise=25000, original_price_paise=30000)
    assert exact.match_status == "EXACT"
    assert exact.can_apply is True
    assert exact.unmatched_cart_item_ids == ("c3",)
    assert exact.estimated_discount_paise == 5000

    # Partial match (missing Starter)
    partial = match_combo_to_cart(reqs, entries[:1], combo_price_paise=25000, original_price_paise=30000)
    assert partial.match_status == "PARTIAL"
    assert partial.can_apply is False
    assert partial.missing_items[0].shortfall_quantity == 1

    # Restaurant mismatch -> NONE
    wrong_rest = match_combo_to_cart(
        reqs, entries, combo_price_paise=25000, original_price_paise=30000, same_restaurant=False
    )
    assert wrong_rest.match_status == "NONE"
    assert wrong_rest.can_apply is False

    # Unavailable item -> cannot apply
    unavail = match_combo_to_cart(
        reqs, entries, combo_price_paise=25000, original_price_paise=30000, all_items_available=False
    )
    assert unavail.can_apply is False


def test_quantity_shortfall_detected():
    reqs = [ComboRequirement("m1", "ext1", "Roll", 3, 10000)]
    entries = [CartEntryForMatch("c1", "u1", "A", 1, "m1", "ext1", "Roll", 10000, 2, "t1")]
    res = match_combo_to_cart(reqs, entries, combo_price_paise=25000, original_price_paise=30000)
    assert res.match_status == "PARTIAL"
    assert res.matched_unit_count == 2
    assert res.missing_items[0].shortfall_quantity == 1


def test_largest_remainder_tie_break_empty_member_and_reconciliation():
    # Three members each contributing 10000 paise eligible food; discount = 100 paise.
    # 100 / 3 = 33 remainder 1 -> earliest join_order gets the extra 1 paisa (34, 33, 33).
    reqs = [ComboRequirement("m1", "ext1", "Roll", 3, 10000)]
    members = [("u1", "First", 1), ("u2", "Second", 2), ("u3", "Third", 3), ("u4", "Empty", 4)]
    entries = [
        CartEntryForMatch("c1", "u1", "First", 1, "m1", "ext1", "Roll", 10000, 1, "t1"),
        CartEntryForMatch("c2", "u2", "Second", 2, "m1", "ext1", "Roll", 10000, 1, "t2"),
        CartEntryForMatch("c3", "u3", "Third", 3, "m1", "ext1", "Roll", 10000, 1, "t3"),
        CartEntryForMatch("c4", "u3", "Third", 3, "m9", "ext9", "Drink", 5000, 1, "t4"),
    ]
    bd = allocate_combo_discount(
        combo_id="cmb_1",
        combo_name="Triple Roll",
        original_price_paise=30000,
        combo_price_paise=29900,
        requirements=reqs,
        active_members=members,
        cart_entries=entries,
        shared_charge_paise=3000,
        solo_fee_assumed_paise=3000,
    )
    by_id = {m.member_id: m for m in bd.members}
    assert by_id["u1"].combo_discount_paise == 34
    assert by_id["u2"].combo_discount_paise == 33
    assert by_id["u3"].combo_discount_paise == 33
    assert by_id["u3"].unrelated_food_paise == 5000
    assert by_id["u4"].counted is False
    assert by_id["u4"].combo_discount_paise == 0
    assert by_id["u4"].final_payable_paise == 0
    assert sum(m.combo_discount_paise for m in bd.members) == 100
    assert sum(m.final_payable_paise for m in bd.members) == bd.final_group_total_paise
    assert all(m.discounted_food_subtotal_paise >= 0 for m in bd.members)


def test_discount_never_causes_negative_member_total():
    reqs = [ComboRequirement("m1", "ext1", "Item", 1, 100)]
    members = [("u1", "One", 1)]
    entries = [CartEntryForMatch("c1", "u1", "One", 1, "m1", "ext1", "Item", 100, 1, "t1")]
    # Even if configured discount (900) exceeds cart eligible price (100), cap at 99.
    bd = allocate_combo_discount(
        combo_id="cmb_cap",
        combo_name="Capped",
        original_price_paise=1000,
        combo_price_paise=100,
        requirements=reqs,
        active_members=members,
        cart_entries=entries,
    )
    assert bd.applied_discount_paise == 99
    assert bd.members[0].discounted_food_subtotal_paise == 1


def test_invalid_combo_pricing_rejected():
    with pytest.raises(ValueError):
        match_combo_to_cart(_reqs(), [], combo_price_paise=30000, original_price_paise=30000)
