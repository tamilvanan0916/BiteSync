"""Phase 5A SQLAlchemy ORM models for BiteSync MVP.

Importing this module defines ORM metadata on app.db.base.Base without
creating any database file, directory, or seed rows. All monetary columns
are integer paise; all timestamps are UTC ISO-8601 text ending with 'Z'.
"""

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

EMPTY_CART_REASON = "Not counted – No items in cart"
TIE_BREAK_RULE = "largest_remainder_then_earliest_join_order"


def normalize_display_name(value: str) -> str:
    """Normalize display names in Python because SQLite lower() is ASCII-only."""
    return value.strip().casefold()


class Campus(Base):
    __tablename__ = "campuses"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("is_active IN (0, 1)", name="ck_campuses_is_active"),
        CheckConstraint(
            "length(trim(code)) BETWEEN 2 AND 32",
            name="ck_campuses_code_len",
        ),
        CheckConstraint(
            "length(trim(name)) BETWEEN 2 AND 100",
            name="ck_campuses_name_len",
        ),
        Index("ix_campuses_is_active", "is_active"),
    )


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    campus_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("campuses.id", ondelete="RESTRICT"),
        nullable=False,
    )
    external_provider_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    cuisine_summary: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default="",
    )
    availability_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="OPEN",
        server_default="OPEN",
    )
    eta_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="simulated",
        server_default="simulated",
    )
    fetched_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "campus_id",
            "external_provider_id",
            name="uq_restaurants_campus_provider",
        ),
        UniqueConstraint("id", "campus_id", name="uq_restaurants_id_campus"),
        CheckConstraint(
            "availability_status IN ('OPEN', 'CLOSED', 'UNAVAILABLE')",
            name="ck_restaurants_availability",
        ),
        CheckConstraint(
            "data_source IN ('simulated', 'swiggy_mcp')",
            name="ck_restaurants_data_source",
        ),
        CheckConstraint(
            "eta_minutes IS NULL OR eta_minutes BETWEEN 1 AND 240",
            name="ck_restaurants_eta",
        ),
        Index("ix_restaurants_campus_availability", "campus_id", "availability_status"),
        Index("ix_restaurants_external_provider_id", "external_provider_id"),
    )


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    external_item_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="General",
        server_default="General",
    )
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    is_veg: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    is_available: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    data_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="simulated",
        server_default="simulated",
    )
    price_fetched_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "restaurant_id",
            "external_item_id",
            name="uq_menu_items_restaurant_external",
        ),
        CheckConstraint("unit_price_paise >= 0", name="ck_menu_items_price"),
        CheckConstraint("is_veg IN (0, 1)", name="ck_menu_items_is_veg"),
        CheckConstraint("is_available IN (0, 1)", name="ck_menu_items_is_available"),
        CheckConstraint(
            "data_source IN ('simulated', 'swiggy_mcp')",
            name="ck_menu_items_data_source",
        ),
        CheckConstraint(
            "length(trim(name)) BETWEEN 1 AND 120",
            name="ck_menu_items_name_len",
        ),
        Index("ix_menu_items_restaurant_available", "restaurant_id", "is_available"),
        Index("ix_menu_items_restaurant_category", "restaurant_id", "category"),
        Index("ix_menu_items_external_item_id", "external_item_id"),
    )


class FoodGroup(Base):
    __tablename__ = "food_groups"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    campus_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("campuses.id", ondelete="RESTRICT"),
        nullable=False,
    )
    restaurant_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default="",
    )
    join_code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    join_code_expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="OPEN",
        server_default="OPEN",
    )
    max_members: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=10,
        server_default="10",
    )
    next_join_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=2,
        server_default="2",
    )
    shared_charge_paise: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3000,
        server_default="3000",
    )
    shared_charge_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="simulated",
        server_default="simulated",
    )
    solo_fee_assumed_paise: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3000,
        server_default="3000",
    )
    solo_fee_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="assumption",
        server_default="assumption",
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    closed_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "campus_id"],
            ["restaurants.id", "restaurants.campus_id"],
            name="fk_food_groups_restaurant_campus",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'CLOSED', 'CANCELLED')",
            name="ck_food_groups_status",
        ),
        CheckConstraint(
            "max_members BETWEEN 1 AND 10",
            name="ck_food_groups_max_members",
        ),
        CheckConstraint("next_join_order >= 1", name="ck_food_groups_next_join_order"),
        CheckConstraint("shared_charge_paise >= 0", name="ck_food_groups_shared_charge"),
        CheckConstraint("solo_fee_assumed_paise >= 0", name="ck_food_groups_solo_fee"),
        CheckConstraint(
            "shared_charge_source IN ('simulated', 'swiggy_mcp')",
            name="ck_food_groups_shared_source",
        ),
        CheckConstraint(
            "solo_fee_source IN ('assumption', 'provider_quote')",
            name="ck_food_groups_solo_source",
        ),
        CheckConstraint("length(join_code) = 8", name="ck_food_groups_join_code_len"),
        CheckConstraint(
            "join_code = upper(join_code)",
            name="ck_food_groups_join_code_upper",
        ),
        CheckConstraint("length(title) <= 80", name="ck_food_groups_title_len"),
        CheckConstraint(
            "(status = 'OPEN' AND closed_at IS NULL) OR "
            "(status IN ('CLOSED', 'CANCELLED') AND closed_at IS NOT NULL)",
            name="ck_food_groups_closed_at",
        ),
        Index(
            "ix_food_groups_campus_status_created",
            "campus_id",
            "status",
            "created_at",
        ),
        Index("ix_food_groups_restaurant_status", "restaurant_id", "status"),
    )


class GroupMember(Base):
    __tablename__ = "group_members"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    group_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("food_groups.id", ondelete="CASCADE"),
        nullable=False,
    )
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    display_name_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    token_kind: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="member",
        server_default="member",
    )
    token_expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    is_owner: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    join_order: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="ACTIVE",
        server_default="ACTIVE",
    )
    joined_at: Mapped[str] = mapped_column(Text, nullable=False)
    left_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("id", "group_id", name="uq_group_members_id_group"),
        UniqueConstraint(
            "group_id",
            "join_order",
            name="uq_group_members_group_join_order",
        ),
        Index(
            "uq_active_member_name",
            "group_id",
            "display_name_normalized",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "uq_one_active_owner",
            "group_id",
            unique=True,
            sqlite_where=text("is_owner = 1 AND status = 'ACTIVE'"),
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'LEFT')",
            name="ck_group_members_status",
        ),
        CheckConstraint("is_owner IN (0, 1)", name="ck_group_members_is_owner"),
        CheckConstraint("token_kind = 'member'", name="ck_group_members_token_kind"),
        CheckConstraint(
            "length(token_hash) = 64",
            name="ck_group_members_token_hash_len",
        ),
        CheckConstraint(
            "token_hash = lower(token_hash)",
            name="ck_group_members_token_hash_lower",
        ),
        CheckConstraint("join_order >= 1", name="ck_group_members_join_order"),
        CheckConstraint(
            "length(trim(display_name)) BETWEEN 1 AND 40",
            name="ck_group_members_display_name_len",
        ),
        CheckConstraint(
            "length(trim(display_name_normalized)) BETWEEN 1 AND 40",
            name="ck_group_members_norm_name_len",
        ),
        CheckConstraint(
            "(status = 'LEFT' AND left_at IS NOT NULL) OR "
            "(status = 'ACTIVE' AND left_at IS NULL)",
            name="ck_group_members_left_at",
        ),
        Index(
            "ix_group_members_group_status_order",
            "group_id",
            "status",
            "join_order",
        ),
    )


class CartItem(Base):
    __tablename__ = "cart_items"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    group_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("food_groups.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_member_id: Mapped[str] = mapped_column(Text, nullable=False)
    menu_item_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("menu_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    swiggy_item_id: Mapped[str] = mapped_column(Text, nullable=False)
    name_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    price_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="simulated",
        server_default="simulated",
    )
    price_fetched_at: Mapped[str] = mapped_column(Text, nullable=False)
    added_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_member_id", "group_id"],
            ["group_members.id", "group_members.group_id"],
            name="fk_cart_items_owner_group",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "group_id",
            "owner_member_id",
            "swiggy_item_id",
            name="uq_cart_items_group_owner_item",
        ),
        CheckConstraint("unit_price_paise >= 0", name="ck_cart_items_price"),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="ck_cart_items_quantity"),
        CheckConstraint(
            "price_source IN ('simulated', 'swiggy_mcp')",
            name="ck_cart_items_price_source",
        ),
        CheckConstraint(
            "length(trim(name_snapshot)) BETWEEN 1 AND 120",
            name="ck_cart_items_name_len",
        ),
        CheckConstraint(
            "length(trim(swiggy_item_id)) >= 1",
            name="ck_cart_items_swiggy_id",
        ),
        Index("ix_cart_items_group_owner", "group_id", "owner_member_id"),
        Index("ix_cart_items_group_added", "group_id", "added_at"),
    )


class BillSplit(Base):
    __tablename__ = "bill_splits"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    group_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("food_groups.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    currency: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="INR",
        server_default="INR",
    )
    food_subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    shared_charge_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    shared_charge_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="simulated",
        server_default="simulated",
    )
    solo_fee_assumed_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    solo_fee_source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="assumption",
        server_default="assumption",
    )
    group_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    total_solo_baseline_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    total_estimated_savings_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    rounding_remainder_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    tie_break_rule: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=TIE_BREAK_RULE,
        server_default=TIE_BREAK_RULE,
    )
    actual_savings_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="not_available",
        server_default="not_available",
    )
    computed_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("currency = 'INR'", name="ck_bill_splits_currency"),
        CheckConstraint("food_subtotal_paise >= 0", name="ck_bill_splits_subtotal"),
        CheckConstraint("shared_charge_paise >= 0", name="ck_bill_splits_shared_charge"),
        CheckConstraint("solo_fee_assumed_paise >= 0", name="ck_bill_splits_solo_fee"),
        CheckConstraint(
            "group_total_paise = food_subtotal_paise + shared_charge_paise",
            name="ck_bill_splits_total_eq",
        ),
        CheckConstraint(
            "total_solo_baseline_paise >= 0",
            name="ck_bill_splits_solo_baseline",
        ),
        CheckConstraint(
            "total_estimated_savings_paise = total_solo_baseline_paise - group_total_paise",
            name="ck_bill_splits_savings_eq",
        ),
        CheckConstraint(
            "rounding_remainder_paise >= 0",
            name="ck_bill_splits_remainder",
        ),
        CheckConstraint(
            "shared_charge_source IN ('simulated', 'swiggy_mcp')",
            name="ck_bill_splits_shared_source",
        ),
        CheckConstraint(
            "solo_fee_source IN ('assumption', 'provider_quote')",
            name="ck_bill_splits_solo_source",
        ),
        CheckConstraint(
            "actual_savings_status = 'not_available'",
            name="ck_bill_splits_actual_status",
        ),
    )


class BillSplitLine(Base):
    __tablename__ = "bill_split_lines"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    bill_split_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("bill_splits.id", ondelete="CASCADE"),
        nullable=False,
    )
    member_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("group_members.id", ondelete="RESTRICT"),
        nullable=False,
    )
    display_name_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    join_order: Mapped[int] = mapped_column(Integer, nullable=False)
    counted: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    food_subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    allocated_shared_charge_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    remainder_paise_applied: Mapped[int] = mapped_column(Integer, nullable=False)
    payable_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    solo_baseline_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_savings_paise: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "bill_split_id",
            "member_id",
            name="uq_bill_split_lines_split_member",
        ),
        CheckConstraint("join_order >= 1", name="ck_bsl_join_order"),
        CheckConstraint("counted IN (0, 1)", name="ck_bsl_counted"),
        CheckConstraint(
            "remainder_paise_applied IN (0, 1)",
            name="ck_bsl_remainder",
        ),
        CheckConstraint("food_subtotal_paise >= 0", name="ck_bsl_subtotal"),
        CheckConstraint(
            "allocated_shared_charge_paise >= 0",
            name="ck_bsl_shared_charge",
        ),
        CheckConstraint(
            "payable_paise = food_subtotal_paise + allocated_shared_charge_paise",
            name="ck_bsl_payable_eq",
        ),
        CheckConstraint("solo_baseline_paise >= 0", name="ck_bsl_solo_baseline"),
        CheckConstraint(
            "estimated_savings_paise = solo_baseline_paise - payable_paise",
            name="ck_bsl_savings_eq",
        ),
        CheckConstraint(
            "(counted = 1 AND reason IS NULL) OR "
            f"(counted = 0 AND reason = '{EMPTY_CART_REASON}' "
            "AND food_subtotal_paise = 0 "
            "AND allocated_shared_charge_paise = 0 "
            "AND remainder_paise_applied = 0 "
            "AND payable_paise = 0 "
            "AND solo_baseline_paise = 0 "
            "AND estimated_savings_paise = 0)",
            name="ck_bsl_excluded_invariant",
        ),
    )
