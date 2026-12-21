"""Unit tests for the pure integer-paise bill-splitting and savings engine."""

import pytest

from app.services.split_service import (
    ACTUAL_SAVINGS_STATUS,
    EMPTY_CART_REASON,
    TIE_BREAK_RULE,
    CartLineInput,
    MemberOrderInput,
    calculate_bill_split,
)


def _assert_int_money(result) -> None:
    for field in (
        result.food_subtotal_paise,
        result.shared_charge_paise,
        result.solo_fee_assumed_paise,
        result.group_total_paise,
        result.total_solo_baseline_paise,
        result.total_estimated_savings_paise,
        result.rounding_remainder_paise,
    ):
        assert type(field) is int
    for member in result.members:
        for field in (
            member.food_subtotal_paise,
            member.allocated_shared_charge_paise,
            member.remainder_paise_applied,
            member.payable_paise,
            member.solo_baseline_paise,
            member.estimated_savings_paise,
        ):
            assert type(field) is int


def test_normal_proportional_allocation_and_labels():
    members = [
        MemberOrderInput("a", "Alice", 1, (CartLineInput(10000, 2),)),
        MemberOrderInput("b", "Bob", 2, (CartLineInput(5000, 2),)),
    ]
    result = calculate_bill_split(members, shared_charge_paise=3000, solo_fee_assumed_paise=3000)

    _assert_int_money(result)
    assert result.currency == "INR"
    assert result.food_subtotal_paise == 30000
    assert result.shared_charge_paise == 3000
    assert result.shared_charge_source == "simulated"
    assert result.shared_charge_label == "Simulated shared delivery charge – ₹30"
    assert result.solo_fee_source == "assumption"
    assert result.solo_fee_label == "Assumed solo delivery fee – ₹30 (not a Swiggy quote)"
    assert result.group_total_paise == 33000
    assert result.total_estimated_savings_paise == 3000
    assert result.estimated is True
    assert result.actual_savings_status == ACTUAL_SAVINGS_STATUS == "not_available"
    assert result.tie_break_rule == TIE_BREAK_RULE

    by_id = {m.member_id: m for m in result.members}
    assert by_id["a"].allocated_shared_charge_paise == 2000
    assert by_id["a"].payable_paise == 22000
    assert by_id["a"].solo_baseline_paise == 23000
    assert by_id["a"].estimated_savings_paise == 1000
    assert by_id["b"].allocated_shared_charge_paise == 1000
    assert by_id["b"].payable_paise == 11000
    assert by_id["b"].estimated_savings_paise == 2000


def test_largest_remainder_beats_earliest_joiner():
    # C has larger remainder (36000 > 32000), so C gets the leftover paise, not A.
    members = [
        MemberOrderInput("a", "A", 1, (CartLineInput(33333, 1),)),
        MemberOrderInput("b", "B", 2, (CartLineInput(33333, 1),)),
        MemberOrderInput("c", "C", 3, (CartLineInput(33334, 1),)),
    ]
    result = calculate_bill_split(members, shared_charge_paise=4000, solo_fee_assumed_paise=4000)

    _assert_int_money(result)
    assert result.rounding_remainder_paise == 1
    assert [(m.member_id, m.allocated_shared_charge_paise, m.remainder_paise_applied) for m in result.members] == [
        ("a", 1333, 0),
        ("b", 1333, 0),
        ("c", 1334, 1),
    ]
    assert sum(m.allocated_shared_charge_paise for m in result.members) == 4000
    assert sum(m.payable_paise for m in result.members) == 104000


def test_join_order_tie_breaking_is_deterministic_regardless_of_input_order():
    # Remainders: A=28000, B=28000, C=12000; leftover=2 -> A and B get +1.
    ordered_input = [
        MemberOrderInput("c", "C", 3, (CartLineInput(10000, 1),)),
        MemberOrderInput("b", "B", 2, (CartLineInput(12000, 1),)),
        MemberOrderInput("a", "A", 1, (CartLineInput(12000, 1),)),
    ]
    original_order = [m.member_id for m in ordered_input]
    result = calculate_bill_split(ordered_input, shared_charge_paise=3000, solo_fee_assumed_paise=3000)

    # Input sequence must not be mutated.
    assert [m.member_id for m in ordered_input] == original_order
    assert [(m.member_id, m.allocated_shared_charge_paise) for m in result.members] == [
        ("a", 1059),
        ("b", 1059),
        ("c", 882),
    ]
    assert [(m.member_id, m.estimated_savings_paise) for m in result.members] == [
        ("a", 1941),
        ("b", 1941),
        ("c", 2118),
    ]

    # Tied 3-way split of 10000 -> earliest joiner gets leftover 1 paise.
    equal_members = [
        MemberOrderInput("m3", "C", 3, (CartLineInput(10000, 1),)),
        MemberOrderInput("m1", "A", 1, (CartLineInput(10000, 1),)),
        MemberOrderInput("m2", "B", 2, (CartLineInput(10000, 1),)),
    ]
    equal_res = calculate_bill_split(equal_members, shared_charge_paise=10000, solo_fee_assumed_paise=10000)
    assert [(m.member_id, m.allocated_shared_charge_paise, m.estimated_savings_paise) for m in equal_res.members] == [
        ("m1", 3334, 6666),
        ("m2", 3333, 6667),
        ("m3", 3333, 6667),
    ]


def test_excluded_members_and_zero_subtotal_edge_case():
    members = [
        MemberOrderInput("a", "A", 1, (CartLineInput(20000, 1),)),
        MemberOrderInput("b", "B", 2, (CartLineInput(10000, 1),)),
        MemberOrderInput("c", "C", 3, ()),
    ]
    res = calculate_bill_split(members, shared_charge_paise=3000, solo_fee_assumed_paise=3000)
    excluded = next(m for m in res.members if m.member_id == "c")
    assert excluded.counted is False
    assert excluded.reason == EMPTY_CART_REASON
    assert excluded.food_subtotal_paise == 0
    assert excluded.allocated_shared_charge_paise == 0
    assert excluded.payable_paise == 0
    assert excluded.solo_baseline_paise == 0
    assert excluded.estimated_savings_paise == 0
    assert sum(m.allocated_shared_charge_paise for m in res.members) == 3000

    # All-empty group -> allocated shared charge is 0.
    all_empty = calculate_bill_split(
        [
            MemberOrderInput("x", "X", 1, ()),
            MemberOrderInput("y", "Y", 2, (CartLineInput(0, 2),)),
        ],
        shared_charge_paise=3000,
        solo_fee_assumed_paise=3000,
    )
    _assert_int_money(all_empty)
    assert all_empty.food_subtotal_paise == 0
    assert all_empty.shared_charge_paise == 0
    assert all_empty.group_total_paise == 0
    assert all_empty.total_estimated_savings_paise == 0
    assert all(not m.counted and m.reason == EMPTY_CART_REASON for m in all_empty.members)


def test_negative_estimated_savings_preserved_verbatim():
    res = calculate_bill_split(
        [MemberOrderInput("a", "A", 1, (CartLineInput(15000, 1),))],
        shared_charge_paise=4500,
        solo_fee_assumed_paise=3000,
    )
    _assert_int_money(res)
    assert res.members[0].payable_paise == 19500
    assert res.members[0].solo_baseline_paise == 18000
    assert res.members[0].estimated_savings_paise == -1500
    assert res.members[0].estimated is True
    assert res.total_estimated_savings_paise == -1500
    assert res.estimated is True
    assert res.actual_savings_status == "not_available"


def test_conservation_invariant_across_prime_subtotals():
    members = [
        MemberOrderInput(f"m{i}", f"User {i}", i, (CartLineInput(price, 1),))
        for i, price in enumerate((101, 307, 509, 701, 907, 1103, 1307), start=1)
    ]
    for shared in (0, 1, 7, 2999, 3000, 3001, 9999):
        res = calculate_bill_split(members, shared_charge_paise=shared, solo_fee_assumed_paise=3000)
        _assert_int_money(res)
        assert sum(m.allocated_shared_charge_paise for m in res.members) == shared
        assert sum(m.payable_paise for m in res.members) == res.food_subtotal_paise + shared
        assert res.total_estimated_savings_paise == sum(m.estimated_savings_paise for m in res.members)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"shared_charge_paise": -1},
        {"shared_charge_paise": 30.0},
        {"shared_charge_paise": True},
        {"solo_fee_assumed_paise": -100},
        {"solo_fee_assumed_paise": False},
    ],
)
def test_invalid_fee_inputs_raise_value_error(kwargs):
    with pytest.raises(ValueError):
        calculate_bill_split([], **kwargs)


def test_invalid_member_and_item_inputs_raise_value_error():
    bad_cases = [
        [
            MemberOrderInput("a", "A", 1, ()),
            MemberOrderInput("a", "B", 2, ()),  # Duplicate ID
        ],
        [
            MemberOrderInput("a", "A", 1, ()),
            MemberOrderInput("b", "B", 1, ()),  # Duplicate join order
        ],
        [MemberOrderInput("", "A", 1, ())],
        [MemberOrderInput("a", "  ", 1, ())],
        [MemberOrderInput("a", "A", 0, ())],
        [MemberOrderInput("a", "A", True, ())],
        [MemberOrderInput("a", "A", 1, (CartLineInput(-1, 1),))],
        [MemberOrderInput("a", "A", 1, (CartLineInput(10.5, 1),))],
        [MemberOrderInput("a", "A", 1, (CartLineInput(1000, 0),))],
        [MemberOrderInput("a", "A", 1, (CartLineInput(1000, True),))],
    ]
    for members in bad_cases:
        with pytest.raises(ValueError):
            calculate_bill_split(members)
