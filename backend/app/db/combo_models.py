"""Additive Smart Combo Intelligence SQLite schema (separate from Base.metadata).

Uses a standalone DDL initializer tracked in schema_meta['combo_schema_version']
so Phase 5A Base.metadata stays strictly unchanged (preserving all Phase 5A
schema tests and zero-risk compatibility with existing databases).
All monetary columns are integer paise; all timestamps are UTC ISO-8601 'Z'.
"""

import sqlite3
from pathlib import Path

from sqlalchemy import Engine, select, text
from sqlalchemy.exc import OperationalError as SQLAlchemyOperationalError

from app.core.errors import DatabaseBusyError
from app.db.base import SchemaMeta
from app.db.session import _is_sqlite_busy_error, create_session_factory, write_transaction

COMBO_SCHEMA_VERSION_KEY = "combo_schema_version"
EXPECTED_COMBO_SCHEMA_VERSION = "1"

COMBO_STATUSES = (
    "RECOMMENDED",
    "PENDING_REVIEW",
    "APPROVED",
    "ACTIVE",
    "PAUSED",
    "REJECTED",
    "EXPIRED",
)

MEAL_PERIODS = ("breakfast", "lunch", "snacks", "dinner", "late_night")

_COMBO_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS order_baskets (
        id TEXT PRIMARY KEY,
        restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
        campus_id TEXT NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
        group_size INTEGER NOT NULL CHECK (group_size >= 1 AND group_size <= 20),
        meal_period TEXT NOT NULL CHECK (meal_period IN ('breakfast', 'lunch', 'snacks', 'dinner', 'late_night')),
        status TEXT NOT NULL CHECK (status IN ('COMPLETED', 'INCOMPLETE', 'CANCELLED')),
        is_combo_driven INTEGER NOT NULL DEFAULT 0 CHECK (is_combo_driven IN (0, 1)),
        data_source TEXT NOT NULL CHECK (data_source IN ('synthetic_demo', 'simulated_group_completion', 'verified_order')),
        ordered_at TEXT NOT NULL,
        total_paise INTEGER NOT NULL CHECK (total_paise >= 0),
        external_ref TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_order_baskets_rest_status ON order_baskets (restaurant_id, status, is_combo_driven)",
    "CREATE INDEX IF NOT EXISTS ix_order_baskets_ordered_at ON order_baskets (ordered_at)",
    """
    CREATE TABLE IF NOT EXISTS order_basket_items (
        id TEXT PRIMARY KEY,
        basket_id TEXT NOT NULL REFERENCES order_baskets(id) ON DELETE CASCADE,
        menu_item_id TEXT NOT NULL REFERENCES menu_items(id) ON DELETE RESTRICT,
        swiggy_item_id TEXT NOT NULL CHECK (length(trim(swiggy_item_id)) >= 1),
        quantity INTEGER NOT NULL CHECK (quantity >= 1),
        unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise >= 0),
        UNIQUE (basket_id, menu_item_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_order_basket_items_basket ON order_basket_items (basket_id)",
    """
    CREATE TABLE IF NOT EXISTS combo_analysis_runs (
        id TEXT PRIMARY KEY,
        restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
        data_source TEXT NOT NULL CHECK (data_source IN ('synthetic_demo', 'simulated_group_completion', 'mixed_simulated', 'verified_order')),
        eligible_basket_count INTEGER NOT NULL CHECK (eligible_basket_count >= 0),
        min_eligible_baskets INTEGER NOT NULL CHECK (min_eligible_baskets >= 1),
        min_cooccurrence INTEGER NOT NULL CHECK (min_cooccurrence >= 1),
        min_support REAL NOT NULL CHECK (min_support > 0.0 AND min_support <= 1.0),
        min_confidence REAL NOT NULL CHECK (min_confidence > 0.0 AND min_confidence <= 1.0),
        min_lift REAL NOT NULL CHECK (min_lift > 0.0),
        max_itemset_size INTEGER NOT NULL CHECK (max_itemset_size BETWEEN 2 AND 6),
        frequent_itemset_count INTEGER NOT NULL CHECK (frequent_itemset_count >= 0),
        rule_count INTEGER NOT NULL CHECK (rule_count >= 0),
        recommendation_count INTEGER NOT NULL CHECK (recommendation_count >= 0),
        status TEXT NOT NULL CHECK (status IN ('COMPLETED', 'INSUFFICIENT_DATA')),
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_combo_runs_rest_created ON combo_analysis_runs (restaurant_id, created_at)",
    """
    CREATE TABLE IF NOT EXISTS combo_patterns (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES combo_analysis_runs(id) ON DELETE CASCADE,
        restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
        pattern_type TEXT NOT NULL CHECK (pattern_type IN ('ITEMSET', 'RULE')),
        item_ids_json TEXT NOT NULL,
        antecedent_ids_json TEXT,
        consequent_ids_json TEXT,
        item_names_json TEXT NOT NULL,
        frequency INTEGER NOT NULL CHECK (frequency >= 1),
        eligible_baskets INTEGER NOT NULL CHECK (eligible_baskets >= 1),
        support REAL NOT NULL CHECK (support >= 0.0 AND support <= 1.0),
        confidence REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
        lift REAL CHECK (lift IS NULL OR lift >= 0.0),
        avg_group_size REAL NOT NULL CHECK (avg_group_size >= 1.0),
        meal_period_summary_json TEXT NOT NULL,
        data_source TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_combo_patterns_run ON combo_patterns (run_id, pattern_type)",
    "CREATE INDEX IF NOT EXISTS ix_combo_patterns_rest ON combo_patterns (restaurant_id, pattern_type)",
    """
    CREATE TABLE IF NOT EXISTS combos (
        id TEXT PRIMARY KEY,
        restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
        campus_id TEXT NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
        source_run_id TEXT REFERENCES combo_analysis_runs(id) ON DELETE SET NULL,
        source_pattern_id TEXT REFERENCES combo_patterns(id) ON DELETE SET NULL,
        dedup_key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 2 AND 120),
        description TEXT NOT NULL DEFAULT '',
        explanation TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK (status IN ('RECOMMENDED', 'PENDING_REVIEW', 'APPROVED', 'ACTIVE', 'PAUSED', 'REJECTED', 'EXPIRED')),
        original_price_paise INTEGER NOT NULL CHECK (original_price_paise > 0),
        combo_price_paise INTEGER NOT NULL CHECK (combo_price_paise > 0),
        savings_paise INTEGER NOT NULL CHECK (savings_paise = original_price_paise - combo_price_paise AND savings_paise > 0),
        recommended_group_size INTEGER NOT NULL DEFAULT 2 CHECK (recommended_group_size >= 1),
        meal_period TEXT NOT NULL DEFAULT 'all' CHECK (meal_period IN ('all', 'breakfast', 'lunch', 'snacks', 'dinner', 'late_night')),
        support REAL CHECK (support IS NULL OR (support >= 0.0 AND support <= 1.0)),
        confidence REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
        lift REAL CHECK (lift IS NULL OR lift >= 0.0),
        frequency INTEGER CHECK (frequency IS NULL OR frequency >= 0),
        eligible_baskets INTEGER CHECK (eligible_baskets IS NULL OR eligible_baskets >= 0),
        data_source TEXT NOT NULL CHECK (data_source IN ('SMART_COMBO_SIMULATION', 'PARTNER_MANUAL')),
        approval_source TEXT,
        approved_at TEXT,
        activated_at TEXT,
        paused_at TEXT,
        rejected_at TEXT,
        rejection_reason TEXT,
        expires_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (combo_price_paise < original_price_paise)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_combos_status_rest ON combos (status, restaurant_id)",
    "CREATE INDEX IF NOT EXISTS ix_combos_campus_status ON combos (campus_id, status)",
    """
    CREATE TABLE IF NOT EXISTS combo_items (
        id TEXT PRIMARY KEY,
        combo_id TEXT NOT NULL REFERENCES combos(id) ON DELETE CASCADE,
        menu_item_id TEXT NOT NULL REFERENCES menu_items(id) ON DELETE RESTRICT,
        swiggy_item_id TEXT NOT NULL CHECK (length(trim(swiggy_item_id)) >= 1),
        name_snapshot TEXT NOT NULL CHECK (length(trim(name_snapshot)) BETWEEN 1 AND 120),
        quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 50),
        unit_price_snapshot_paise INTEGER NOT NULL CHECK (unit_price_snapshot_paise >= 0),
        UNIQUE (combo_id, menu_item_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_combo_items_combo ON combo_items (combo_id)",
    """
    CREATE TABLE IF NOT EXISTS combo_audit_events (
        id TEXT PRIMARY KEY,
        combo_id TEXT NOT NULL REFERENCES combos(id) ON DELETE CASCADE,
        action TEXT NOT NULL,
        from_status TEXT,
        to_status TEXT NOT NULL,
        actor_type TEXT NOT NULL CHECK (actor_type IN ('system', 'demo_partner')),
        detail TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_combo_audit_combo ON combo_audit_events (combo_id, created_at)",
    """
    CREATE TABLE IF NOT EXISTS group_applied_combos (
        group_id TEXT PRIMARY KEY REFERENCES food_groups(id) ON DELETE CASCADE,
        combo_id TEXT NOT NULL REFERENCES combos(id) ON DELETE RESTRICT,
        applied_by_member_id TEXT NOT NULL REFERENCES group_members(id) ON DELETE RESTRICT,
        combo_name_snapshot TEXT NOT NULL,
        original_price_paise INTEGER NOT NULL CHECK (original_price_paise > 0),
        combo_price_paise INTEGER NOT NULL CHECK (combo_price_paise > 0),
        discount_paise INTEGER NOT NULL CHECK (discount_paise = original_price_paise - combo_price_paise AND discount_paise > 0),
        applied_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS group_combo_snapshots (
        id TEXT PRIMARY KEY,
        group_id TEXT NOT NULL UNIQUE REFERENCES food_groups(id) ON DELETE CASCADE,
        bill_split_id TEXT NOT NULL UNIQUE REFERENCES bill_splits(id) ON DELETE CASCADE,
        combo_id TEXT NOT NULL REFERENCES combos(id) ON DELETE RESTRICT,
        combo_name_snapshot TEXT NOT NULL,
        original_eligible_paise INTEGER NOT NULL CHECK (original_eligible_paise > 0),
        combo_discount_paise INTEGER NOT NULL CHECK (combo_discount_paise > 0 AND combo_discount_paise < original_eligible_paise),
        final_food_subtotal_paise INTEGER NOT NULL CHECK (final_food_subtotal_paise >= 0),
        shared_charge_paise INTEGER NOT NULL CHECK (shared_charge_paise >= 0),
        final_group_total_paise INTEGER NOT NULL CHECK (final_group_total_paise = final_food_subtotal_paise + shared_charge_paise),
        allocation_json TEXT NOT NULL,
        data_source TEXT NOT NULL DEFAULT 'SMART_COMBO_SIMULATION',
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_group_combo_snapshots_combo ON group_combo_snapshots (combo_id, created_at)",
)


def init_combo_db(engine: Engine) -> None:
    """Idempotently create additive Smart Combo tables without touching Base.metadata."""
    database = engine.url.database
    if not database or database.casefold() == ":memory:":
        raise ValueError("File-backed SQLite engine is required for init_combo_db().")
    Path(database).parent.mkdir(parents=True, exist_ok=True)

    try:
        session_factory = create_session_factory(engine)
        with write_transaction(session_factory) as session:
            existing = session.execute(
                select(SchemaMeta).where(SchemaMeta.key == COMBO_SCHEMA_VERSION_KEY)
            ).scalar_one_or_none()
            if existing is not None and existing.value != EXPECTED_COMBO_SCHEMA_VERSION:
                raise RuntimeError(
                    "Unsupported Smart Combo schema version; "
                    f"expected {EXPECTED_COMBO_SCHEMA_VERSION}."
                )
            for ddl in _COMBO_DDL_STATEMENTS:
                session.execute(text(ddl))
            if existing is None:
                session.add(
                    SchemaMeta(
                        key=COMBO_SCHEMA_VERSION_KEY,
                        value=EXPECTED_COMBO_SCHEMA_VERSION,
                    )
                )
    except (SQLAlchemyOperationalError, sqlite3.OperationalError) as exc:
        if _is_sqlite_busy_error(exc):
            raise DatabaseBusyError() from None
        raise
