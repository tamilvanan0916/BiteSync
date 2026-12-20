"""Additional Stage 5D unit tests for equal subtotals and single-member groups."""

from app.services.split_service import (
    ACTUAL_SAVINGS_STATUS,
    CartLineInput,
    MemberOrderInput,
    calculate_bill_split,
)


def test_two_member_equal_subtotals_split_shared_charge_evenly():
    members = [
        MemberOrderInput("m1", "Alice", 1, (CartLineInput(18900, 1),)),
        MemberOrderInput("m2", "Bob", 2, (CartLineInput(18900, 1),)),
    ]
    res = calculate_bill_split(members, shared_charge_paise=3000, solo_fee_assumed_paise=3000)

    assert res.food_subtotal_paise == 37800
    assert res.shared_charge_paise == 3000
    assert res.group_total_paise == 40800
    assert res.total_solo_baseline_paise == 43800
    assert res.total_estimated_savings_paise == 3000
    assert res.rounding_remainder_paise == 0
    assert res.estimated is True
    assert res.actual_savings_status == ACTUAL_SAVINGS_STATUS == "not_available"
    assert res.shared_charge_label == "Simulated shared delivery charge – ₹30"
    assert res.solo_fee_label == "Assumed solo delivery fee – ₹30 (not a Swiggy quote)"

    assert [(m.member_id, m.allocated_shared_charge_paise, m.payable_paise, m.estimated_savings_paise) for m in res.members] == [
        ("m1", 1500, 20400, 1500),
        ("m2", 1500, 20400, 1500),
    ]
    assert sum(m.payable_paise for m in res.members) == res.food_subtotal_paise + res.shared_charge_paise


def test_single_member_group_standard_and_positive_savings():
    solo = [MemberOrderInput("m1", "Solo", 1, (CartLineInput(22900, 2),))]

    equal_fee = calculate_bill_split(solo, shared_charge_paise=3000, solo_fee_assumed_paise=3000)
    assert equal_fee.group_total_paise == 48800
    assert equal_fee.total_solo_baseline_paise == 48800
    assert equal_fee.total_estimated_savings_paise == 0
    assert equal_fee.members[0].counted is True
    assert equal_fee.members[0].allocated_shared_charge_paise == 3000
    assert equal_fee.members[0].payable_paise == 48800
    assert type(equal_fee.members[0].estimated_savings_paise) is int

    lower_shared = calculate_bill_split(solo, shared_charge_paise=2000, solo_fee_assumed_paise=3000)
    assert lower_shared.total_estimated_savings_paise == 1000
    assert lower_shared.members[0].payable_paise == 47800
    assert lower_shared.members[0].solo_baseline_paise == 48800
