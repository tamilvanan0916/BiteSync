"""Strict Pydantic v2 DTOs for Stage 5C/5D groups, cart, split, savings, and finalization."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campus_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    restaurant_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    display_name: str = Field(min_length=1, max_length=40)
    title: str = Field(default="", max_length=80)
    max_members: int | None = None

    @field_validator("display_name")
    @classmethod
    def _validate_display_name(cls, value: str) -> str:
        stripped = value.strip()
        if not 1 <= len(stripped) <= 40:
            raise ValueError("display_name must be 1 to 40 characters.")
        return stripped

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) > 80:
            raise ValueError("title must be at most 80 characters.")
        return stripped

    @field_validator("max_members", mode="before")
    @classmethod
    def _validate_max_members(cls, value: object) -> int | None:
        if value is None:
            return None
        if type(value) is not int or not 1 <= value <= 10:
            raise ValueError("max_members must be an integer from 1 to 10.")
        return value


class JoinGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    join_code: str = Field(min_length=1, max_length=32)
    display_name: str = Field(min_length=1, max_length=40)

    @field_validator("display_name")
    @classmethod
    def _validate_display_name(cls, value: str) -> str:
        stripped = value.strip()
        if not 1 <= len(stripped) <= 40:
            raise ValueError("display_name must be 1 to 40 characters.")
        return stripped


class CreateGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    campus_id: str
    restaurant_id: str
    title: str
    status: Literal["OPEN"] = "OPEN"
    join_code: str
    join_code_expires_at: str
    max_members: int
    member_id: str
    display_name: str
    join_order: int
    is_owner: Literal[True] = True
    member_token: str
    token_expires_at: str


class JoinGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    member_id: str
    display_name: str
    join_order: int
    is_owner: Literal[False] = False
    member_token: str
    token_expires_at: str


class GroupRestaurantDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    campus_id: str
    name: str
    availability_status: Literal["OPEN", "CLOSED", "UNAVAILABLE"]
    data_source: Literal["simulated", "swiggy_mcp"]


class MemberSummaryDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str
    join_order: int
    is_owner: bool
    status: Literal["ACTIVE"] = "ACTIVE"
    joined_at: str


class CartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    swiggy_item_id: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    quantity: int

    @field_validator("quantity", mode="before")
    @classmethod
    def _validate_quantity(cls, value: object) -> int:
        if type(value) is not int or not 1 <= value <= 50:
            raise ValueError("quantity must be an integer from 1 to 50.")
        return value


class CartItemDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    group_id: str
    owner_member_id: str
    owner_display_name: str
    swiggy_item_id: str
    name_snapshot: str
    unit_price_paise: int
    quantity: int
    line_total_paise: int
    price_source: Literal["simulated", "swiggy_mcp"]
    price_fetched_at: str
    added_at: str


class CartItemMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: CartItemDTO
    merged: bool


class DeleteCartItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deleted: Literal[True] = True
    item_id: str


class GroupDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    campus_id: str
    restaurant: GroupRestaurantDTO
    title: str
    status: Literal["OPEN", "CLOSED", "CANCELLED"]
    join_code: str | None = None
    join_code_expires_at: str | None = None
    max_members: int
    member_count: int
    owner_member_id: str | None
    members: list[MemberSummaryDTO]
    items: list[CartItemDTO] = Field(default_factory=list)
    created_at: str
    closed_at: str | None = None


class LeaveGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    left: Literal[True] = True
    group_status: Literal["OPEN", "CANCELLED"]


class SplitMemberDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    member_id: str
    display_name: str
    join_order: int
    counted: bool
    reason: str | None = None
    food_subtotal_paise: int
    allocated_shared_charge_paise: int
    remainder_paise_applied: int
    payable_paise: int
    solo_baseline_paise: int
    estimated_savings_paise: int
    estimated: Literal[True] = True


class GroupSplitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    group_status: Literal["OPEN", "CLOSED"]
    snapshot: bool
    computed_at: str | None = None
    currency: Literal["INR"] = "INR"
    food_subtotal_paise: int
    shared_charge_paise: int
    shared_charge_source: Literal["simulated", "swiggy_mcp"]
    shared_charge_label: str
    solo_fee_assumed_paise: int
    solo_fee_source: Literal["assumption", "provider_quote"]
    solo_fee_label: str
    group_total_paise: int
    total_solo_baseline_paise: int
    total_estimated_savings_paise: int
    rounding_remainder_paise: int
    tie_break_rule: str
    estimated: Literal[True] = True
    actual_savings_status: Literal["not_available"] = "not_available"
    actual_savings_label: Literal["Actual savings unavailable"] = "Actual savings unavailable"
    order_disclaimer: Literal["Not a live Swiggy order"] = "Not a live Swiggy order"
    members: list[SplitMemberDTO]


class SavingsMemberDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    member_id: str
    display_name: str
    join_order: int
    counted: bool
    reason: str | None = None
    food_subtotal_paise: int
    allocated_shared_charge_paise: int
    payable_paise: int
    solo_baseline_paise: int
    estimated_savings_paise: int
    estimated: Literal[True] = True


class GroupSavingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    group_status: Literal["OPEN", "CLOSED"]
    snapshot: bool
    computed_at: str | None = None
    currency: Literal["INR"] = "INR"
    food_subtotal_paise: int
    shared_charge_paise: int
    shared_charge_source: Literal["simulated", "swiggy_mcp"]
    shared_charge_label: str
    solo_fee_assumed_paise: int
    solo_fee_source: Literal["assumption", "provider_quote"]
    solo_fee_label: str
    group_total_paise: int
    total_solo_baseline_paise: int
    total_estimated_savings_paise: int
    estimated: Literal[True] = True
    estimated_label: Literal["Estimated"] = "Estimated"
    actual_savings_status: Literal["not_available"] = "not_available"
    actual_savings_label: Literal["Actual savings unavailable"] = "Actual savings unavailable"
    order_disclaimer: Literal["Not a live Swiggy order"] = "Not a live Swiggy order"
    members: list[SavingsMemberDTO]


class FinalizeGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    status: Literal["CLOSED"] = "CLOSED"
    closed_at: str
    bill_split_id: str
    split: GroupSplitResponse
