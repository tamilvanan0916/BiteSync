"""Strict Pydantic v2 request and response DTOs for Smart Combo, Analytics, and Swiggy APIs."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MealPeriod = Literal["breakfast", "lunch", "snacks", "dinner", "late_night"]
ComboMealPeriod = Literal["all", "breakfast", "lunch", "snacks", "dinner", "late_night"]
ComboStatus = Literal[
    "RECOMMENDED",
    "PENDING_REVIEW",
    "APPROVED",
    "ACTIVE",
    "PAUSED",
    "REJECTED",
    "EXPIRED",
]
AnalyticsPeriod = Literal["today", "7d", "30d"]


def _parse_iso_timestamp_to_utc_z(value: str | None) -> str | None:
    if value is None:
        return None
    if type(value) is not str:
        raise ValueError("expires_at must be an ISO-8601 timestamp string.")
    raw = value.strip()
    if not raw or ("T" not in raw and "t" not in raw):
        raise ValueError("expires_at must be a valid ISO-8601 date-time string.")
    normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        raise ValueError("expires_at must be a valid ISO-8601 date-time string.") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


# --- Request DTOs ------------------------------------------------------------


class AnalyzeCombosRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    min_eligible_baskets: int = Field(default=50, ge=1, le=10000)
    min_cooccurrence: int = Field(default=10, ge=1, le=10000)
    min_support: float = Field(default=0.05, gt=0.0, le=1.0)
    min_confidence: float = Field(default=0.50, gt=0.0, le=1.0)
    min_lift: float = Field(default=1.10, gt=0.0, le=100.0)
    max_itemset_size: int = Field(default=4, ge=2, le=6)
    discount_percent: int = Field(default=12, ge=1, le=50)
    max_recommendations: int = Field(default=10, ge=1, le=50)


class ManualComboItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    menu_item_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    quantity: int = Field(default=1, ge=1, le=50)


class CreateManualComboRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    items: list[ManualComboItemInput] = Field(min_length=1, max_length=20)
    combo_price_paise: int = Field(gt=0)
    description: str = Field(default="", max_length=400)
    recommended_group_size: int = Field(default=2, ge=1, le=10)
    meal_period: ComboMealPeriod = "all"
    expires_at: str | None = Field(default=None, max_length=64)

    @field_validator("expires_at", mode="before")
    @classmethod
    def _validate_expires_at(cls, value: object) -> str | None:
        if value is None:
            return None
        if type(value) is not str:
            raise ValueError("expires_at must be an ISO-8601 timestamp string.")
        return _parse_iso_timestamp_to_utc_z(value)


class RejectComboRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="", max_length=300)


class UpdateComboPriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    combo_price_paise: int = Field(gt=0)


class UpdateComboNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)


class ApplyComboRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    combo_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class SimulatedCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meal_period: MealPeriod = "dinner"


# --- Smart Combo Response DTOs -----------------------------------------------


class AnalysisRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    restaurant_id: str
    data_source: str
    status: Literal["COMPLETED", "INSUFFICIENT_DATA"]
    eligible_basket_count: int
    frequent_itemset_count: int
    rule_count: int
    recommendation_count: int
    created_recommendation_ids: list[str]
    note: str
    created_at: str


class ComboItemDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    menu_item_id: str
    swiggy_item_id: str
    name: str
    quantity: int
    unit_price_snapshot_paise: int


class ComboDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    restaurant_id: str
    campus_id: str
    source_run_id: str | None
    source_pattern_id: str | None
    name: str
    description: str
    explanation: str
    status: ComboStatus
    original_price_paise: int
    combo_price_paise: int
    savings_paise: int
    recommended_group_size: int
    meal_period: ComboMealPeriod
    support: float | None
    confidence: float | None
    lift: float | None
    frequency: int | None
    eligible_baskets: int | None
    data_source: Literal["SMART_COMBO_SIMULATION", "PARTNER_MANUAL"]
    approval_source: str | None
    approval_label: str | None
    approved_at: str | None
    activated_at: str | None
    paused_at: str | None
    rejected_at: str | None
    rejection_reason: str | None
    expires_at: str | None
    created_at: str
    updated_at: str
    items: list[ComboItemDTO]


class RecommendationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["SMART_COMBO_SIMULATION"]
    count: int
    recommendations: list[ComboDTO]


class ComboPatternDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    run_id: str
    restaurant_id: str
    pattern_type: Literal["ITEMSET", "RULE"]
    item_ids: list[str]
    antecedent_ids: list[str] | None
    consequent_ids: list[str] | None
    item_names: list[str]
    frequency: int
    eligible_baskets: int
    support: float
    confidence: float | None
    lift: float | None
    avg_group_size: float
    meal_period_summary: dict[str, int]
    data_source: str
    created_at: str


class ComboPatternListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["SMART_COMBO_SIMULATION"]
    count: int
    patterns: list[ComboPatternDTO]


class ComboListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["partner", "demo"]
    count: int
    combos: list[ComboDTO]


class MatchedItemLineDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    menu_item_id: str
    swiggy_item_id: str
    name: str
    required_quantity: int
    cart_quantity: int
    matched_quantity: int
    shortfall_quantity: int


class ComboSuggestionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    combo: ComboDTO
    match_status: Literal["EXACT", "PARTIAL", "NONE"]
    can_apply: bool
    already_applied: bool
    matched_items: list[MatchedItemLineDTO]
    missing_items: list[MatchedItemLineDTO]
    unmatched_cart_item_ids: list[str]
    matched_unit_count: int
    required_unit_count: int
    eligible_food_paise: int
    estimated_discount_paise: int


class GroupComboSuggestionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    group_status: str
    applied_combo_id: str | None
    data_source: Literal["SMART_COMBO_SIMULATION"]
    suggestions: list[ComboSuggestionDTO]


class MemberComboSavingsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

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


class AppliedGroupComboSavingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    group_status: str
    combo_applied: Literal[True]
    snapshot: bool
    snapshot_id: str | None = None
    computed_at: str | None = None
    applied_at: str
    currency: Literal["INR"]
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
    shared_charge_source: str
    solo_fee_assumed_paise: int
    solo_fee_source: str
    final_group_total_paise: int
    total_solo_baseline_paise: int
    total_estimated_savings_paise: int
    discount_remainder_paise: int
    tie_break_rule: str
    data_source: Literal["SMART_COMBO_SIMULATION"]
    actual_delivery_savings_status: Literal["not_available"]
    approval_label: str
    disclaimer: str
    members: list[MemberComboSavingsDTO]


class NoComboAppliedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    group_status: str
    combo_applied: Literal[False]
    snapshot: bool
    data_source: Literal["SMART_COMBO_SIMULATION"]
    disclaimer: str


GroupComboSavingsResponse = AppliedGroupComboSavingsResponse | NoComboAppliedResponse


class RemoveAppliedComboResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    removed: bool
    group_id: str


class SimulatedCompletionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basket_id: str
    already_recorded: bool
    data_source: Literal["simulated_group_completion"]
    is_combo_driven: bool
    total_paise: int
    disclaimer: str


# --- Analytics Response DTOs -------------------------------------------------


class AnalyticsOverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: AnalyticsPeriod
    timezone: Literal["Asia/Kolkata"]
    window_start_utc: str
    data_source: Literal["SMART_COMBO_SIMULATION"]
    disclaimer: str
    analysed_baskets: int
    completed_baskets: int
    total_baskets_in_window: int
    frequent_itemsets: int
    association_rules: int
    recommendations: int
    pending_combos: int
    approved_combos: int
    active_combos: int
    paused_combos: int
    rejected_combos: int
    expired_combos: int
    combo_usage_count: int
    estimated_savings_paise: int
    average_basket_value_paise: int
    adoption_rate: float


class AnalyticsRestaurantItemDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str
    name: str
    completed_baskets: int
    average_basket_value_paise: int
    combo_driven_baskets: int
    active_combos: int
    total_combos: int
    combo_usage_count: int
    estimated_savings_paise: int


class AnalyticsRestaurantsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: AnalyticsPeriod
    timezone: Literal["Asia/Kolkata"]
    window_start_utc: str
    data_source: Literal["SMART_COMBO_SIMULATION"]
    restaurants: list[AnalyticsRestaurantItemDTO]


class MealPeriodBucketDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meal_period: str
    basket_count: int
    total_value_paise: int


class AnalyticsMealPeriodsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: AnalyticsPeriod
    timezone: Literal["Asia/Kolkata"]
    window_start_utc: str
    data_source: Literal["SMART_COMBO_SIMULATION"]
    buckets: list[MealPeriodBucketDTO]


class GroupSizeBucketDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_size: int
    basket_count: int


class AnalyticsGroupSizesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: AnalyticsPeriod
    timezone: Literal["Asia/Kolkata"]
    window_start_utc: str
    data_source: Literal["SMART_COMBO_SIMULATION"]
    distribution: list[GroupSizeBucketDTO]


# --- Swiggy Integration Response DTOs ----------------------------------------


class SwiggyConfigStatusDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    server_url_configured: bool
    token_dir_configured: bool
    oauth_token_present: bool
    live_ready: bool


class SwiggyCapabilitiesDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_search: bool
    menu_lookup: bool
    coupon_lookup: bool
    cart_sync: Literal[False]
    checkout_and_payment: Literal[False]
    order_placement: Literal[False]
    delivery_tracking: Literal[False]


class SwiggyStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    integration: Literal["swiggy_food_mcp"]
    mode: Literal["READ_ONLY"]
    backend_connected: bool
    antigravity_ide_connection_reusable: Literal[False]
    active_catalog_source: Literal["SWIGGY_MCP", "SIMULATED_CATALOG"]
    fallback_available: bool
    allowed_read_only_tools: list[str]
    blocked_tool_count: int
    coordinates_configured: bool
    configuration: SwiggyConfigStatusDTO
    capabilities: SwiggyCapabilitiesDTO
    note: str


class SwiggyRestaurantItemDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_provider_id: str
    name: str
    cuisine_summary: str
    eta_minutes: int | None
    availability_status: str


class SwiggyRestaurantSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["SWIGGY_MCP", "SIMULATED_CATALOG"]
    fallback_used: bool
    fallback_reason: str | None = None
    restaurants: list[SwiggyRestaurantItemDTO]


class SwiggyMenuItemDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    swiggy_item_id: str
    name: str
    category: str
    price_paise: int
    is_veg: bool
    is_available: bool


class SwiggyMenuResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["SWIGGY_MCP", "SIMULATED_CATALOG"]
    fallback_used: bool
    fallback_reason: str | None = None
    items: list[SwiggyMenuItemDTO]


class SwiggyCouponDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    title: str
    description: str
    auto_applied: bool
    estimated_discount_paise: int | None
    note: str


class SwiggyCouponsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["SWIGGY_MCP", "UNAVAILABLE"]
    status: Literal["ok", "unavailable", "bad_response"]
    coupons: list[SwiggyCouponDTO]
    reason: str | None = None
    note: str | None = None
