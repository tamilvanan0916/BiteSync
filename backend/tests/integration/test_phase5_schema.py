"""Integration tests for BiteSync Phase 5A database schema, versioning, and seed.

All databases live strictly inside pytest tmp_path. No backend/data/ directory
is ever created.
"""

import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import IntegrityError

from app.db.base import SchemaMeta
from app.db.models import (
    EMPTY_CART_REASON,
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
from app.db.seed import seed_simulated_catalog
from app.db.session import (
    EXPECTED_SCHEMA_VERSION,
    SCHEMA_VERSION_KEY,
    SchemaVersionError,
    create_session_factory,
    create_sqlite_engine,
    init_db,
    read_session,
    write_transaction,
)
from tests.helpers import find_snapshot_changes, snapshot_tree

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAFE_ENV_KEYS = ("SYSTEMROOT", "PATH", "TEMP", "TMP")
TS = "2026-12-20T12:00:00Z"
EXP = "2026-12-21T12:00:00Z"

EXPECTED_TABLES = {
    "schema_meta",
    "campuses",
    "restaurants",
    "menu_items",
    "food_groups",
    "group_members",
    "cart_items",
    "bill_splits",
    "bill_split_lines",
}


def _digest(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _create_base_catalog(session, campus_id: str = "c1", rest_id: str = "r1") -> None:
    session.add(
        Campus(
            id=campus_id,
            code=f"CODE-{campus_id}",
            name=f"Campus {campus_id}",
            city="Chennai",
            created_at=TS,
        )
    )
    session.flush()
    session.add(
        Restaurant(
            id=rest_id,
            campus_id=campus_id,
            external_provider_id=f"ext_{rest_id}",
            name=f"Rest {rest_id}",
            fetched_at=TS,
        )
    )
    session.flush()
    session.add(
        MenuItem(
            id=f"m_{rest_id}",
            restaurant_id=rest_id,
            external_item_id=f"ext_item_{rest_id}",
            name="Veg Biryani",
            unit_price_paise=18900,
            is_veg=1,
            price_fetched_at=TS,
        )
    )
    session.flush()


def _create_group_with_owner(
    session,
    *,
    group_id: str = "g1",
    campus_id: str = "c1",
    rest_id: str = "r1",
    join_code: str = "ABCD2345",
    owner_id: str = "mem_owner",
    owner_name: str = "Alice",
) -> None:
    session.add(
        FoodGroup(
            id=group_id,
            campus_id=campus_id,
            restaurant_id=rest_id,
            join_code=join_code,
            join_code_expires_at=EXP,
            created_at=TS,
            updated_at=TS,
        )
    )
    session.flush()
    session.add(
        GroupMember(
            id=owner_id,
            group_id=group_id,
            display_name=owner_name,
            display_name_normalized=normalize_display_name(owner_name),
            token_hash=_digest(f"token-{owner_id}"),
            token_expires_at=EXP,
            is_owner=1,
            join_order=1,
            joined_at=TS,
        )
    )
    session.flush()


# --- tables & schema versioning --------------------------------------------


def test_init_db_creates_all_nine_tables_and_records_version_five(tmp_path):
    db_path = tmp_path / "phase5.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        session_factory = create_session_factory(engine)
        with read_session(session_factory) as session:
            tables = {
                name
                for (name,) in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert tables == EXPECTED_TABLES
            version = session.execute(
                select(SchemaMeta.value).where(SchemaMeta.key == SCHEMA_VERSION_KEY)
            ).scalar_one()
            assert version == EXPECTED_SCHEMA_VERSION == "5"
            assert session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    finally:
        engine.dispose()


def test_schema_version_transitions_non_destructively_from_phase4_and_v4(tmp_path):
    # Case 1: Phase 4 DB (schema_meta exists, no schema_version row, existing row preserved).
    db_p4 = tmp_path / "phase4_legacy.db"
    raw = sqlite3.connect(str(db_p4))
    raw.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    raw.execute("INSERT INTO schema_meta (key, value) VALUES ('phase', '4')")
    raw.commit()
    raw.close()

    engine_p4 = create_sqlite_engine(db_p4)
    try:
        init_db(engine_p4)
        sf = create_session_factory(engine_p4)
        with read_session(sf) as session:
            rows = {r.key: r.value for r in session.execute(select(SchemaMeta)).scalars().all()}
            assert rows == {"phase": "4", "schema_version": "5"}
            tables = {
                name
                for (name,) in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert tables == EXPECTED_TABLES
    finally:
        engine_p4.dispose()

    # Case 2: Existing schema_version == "4".
    db_v4 = tmp_path / "v4.db"
    raw2 = sqlite3.connect(str(db_v4))
    raw2.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    raw2.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '4')")
    raw2.execute("INSERT INTO schema_meta (key, value) VALUES ('custom', 'keep')")
    raw2.commit()
    raw2.close()

    engine_v4 = create_sqlite_engine(db_v4)
    try:
        init_db(engine_v4)
        sf = create_session_factory(engine_v4)
        with read_session(sf) as session:
            rows = {r.key: r.value for r in session.execute(select(SchemaMeta)).scalars().all()}
            assert rows == {"custom": "keep", "schema_version": "5"}
    finally:
        engine_v4.dispose()


def test_schema_version_five_does_not_rewrite_meta(tmp_path):
    db_path = tmp_path / "v5_idempotent.db"
    engine = create_sqlite_engine(db_path)
    statements: list[str] = []
    try:
        init_db(engine)

        @event.listens_for(engine, "connect")
        def _trace(dbapi_conn, _record):
            dbapi_conn.set_trace_callback(statements.append)

        # Dispose pooled connection so the next connect attaches tracing.
        engine.dispose()
        init_db(engine)
        mutating = [
            stmt
            for stmt in statements
            if stmt.upper().startswith(("INSERT", "UPDATE", "DELETE"))
            and "schema_meta" in stmt.lower()
        ]
        assert mutating == []
    finally:
        engine.dispose()


@pytest.mark.parametrize("bad_version", ["3", "6", "99", "invalid"])
def test_unsupported_schema_version_fails_before_create_all(tmp_path, bad_version):
    db_path = tmp_path / f"bad_{bad_version}.db"
    raw = sqlite3.connect(str(db_path))
    raw.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    raw.execute(
        "INSERT INTO schema_meta (key, value) VALUES ('schema_version', ?)",
        (bad_version,),
    )
    raw.commit()
    raw.close()

    engine = create_sqlite_engine(db_path)
    try:
        with pytest.raises(SchemaVersionError, match="expected 5"):
            init_db(engine)
    finally:
        engine.dispose()

    # Confirm zero destructive changes and no new tables created.
    verify = sqlite3.connect(str(db_path))
    try:
        tables = {
            name
            for (name,) in verify.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert tables == {"schema_meta"}
        rows = verify.execute("SELECT key, value FROM schema_meta").fetchall()
        assert rows == [("schema_version", bad_version)]
    finally:
        verify.close()


# --- foreign keys & composite foreign keys ---------------------------------


def test_foreign_keys_and_composite_fks_reject_mismatches(tmp_path):
    db_path = tmp_path / "fks.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        sf = create_session_factory(engine)

        with write_transaction(sf) as session:
            _create_base_catalog(session, campus_id="c1", rest_id="r1")
            _create_base_catalog(session, campus_id="c2", rest_id="r2")
            _create_group_with_owner(session, group_id="g1", campus_id="c1", rest_id="r1", join_code="ABCD2345", owner_id="m1")
            _create_group_with_owner(session, group_id="g2", campus_id="c2", rest_id="r2", join_code="WXYZ6789", owner_id="m2")

        # Ordinary FK: restaurant referencing missing campus.
        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    Restaurant(
                        id="r_orphan",
                        campus_id="missing_campus",
                        external_provider_id="ext_orphan",
                        name="Orphan Rest",
                        fetched_at=TS,
                    )
                )

        # Composite FK: group campus c1 cannot point to restaurant r2 (campus c2).
        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    FoodGroup(
                        id="g_bad_campus",
                        campus_id="c1",
                        restaurant_id="r2",
                        join_code="BCDE2345",
                        join_code_expires_at=EXP,
                        created_at=TS,
                        updated_at=TS,
                    )
                )

        # Composite FK: cart item in g1 cannot be owned by member m2 (belongs to g2).
        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    CartItem(
                        id="ci_cross_group",
                        group_id="g1",
                        owner_member_id="m2",
                        menu_item_id="m_r1",
                        swiggy_item_id="ext_item_r1",
                        name_snapshot="Veg Biryani",
                        unit_price_paise=18900,
                        quantity=1,
                        price_fetched_at=TS,
                        added_at=TS,
                    )
                )
    finally:
        engine.dispose()


# --- partial unique indexes & cart uniqueness ------------------------------


def test_partial_unique_indexes_and_cart_uniqueness(tmp_path):
    db_path = tmp_path / "uniques.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        sf = create_session_factory(engine)

        with write_transaction(sf) as session:
            _create_base_catalog(session)
            _create_group_with_owner(session, owner_id="m_owner", owner_name="Alice")
            _create_group_with_owner(
                session,
                group_id="g2",
                join_code="EFGH2345",
                owner_id="m_other_owner",
                owner_name="Alice",  # Same name allowed in different group.
            )

        # Duplicate active owner rejected.
        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    GroupMember(
                        id="m_owner2",
                        group_id="g1",
                        display_name="Bob",
                        display_name_normalized="bob",
                        token_hash=_digest("t-owner2"),
                        token_expires_at=EXP,
                        is_owner=1,
                        join_order=2,
                        joined_at=TS,
                    )
                )

        # Duplicate active display name rejected (casefold normalized).
        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    GroupMember(
                        id="m_dup_name",
                        group_id="g1",
                        display_name="  aLiCe  ",
                        display_name_normalized=normalize_display_name("  aLiCe  "),
                        token_hash=_digest("t-dup-name"),
                        token_expires_at=EXP,
                        is_owner=0,
                        join_order=2,
                        joined_at=TS,
                    )
                )

        # Leaving member frees active name and active owner slot.
        with write_transaction(sf) as session:
            owner = session.get(GroupMember, "m_owner")
            owner.status = "LEFT"
            owner.left_at = TS
            session.flush()
            session.add(
                GroupMember(
                    id="m_new_owner",
                    group_id="g1",
                    display_name="Alice",
                    display_name_normalized=normalize_display_name("Alice"),
                    token_hash=_digest("t-new-owner"),
                    token_expires_at=EXP,
                    is_owner=1,
                    join_order=2,
                    joined_at=TS,
                )
            )

        # Cart uniqueness prevents duplicate (group_id, owner_member_id, swiggy_item_id).
        with write_transaction(sf) as session:
            session.add(
                GroupMember(
                    id="m_bob",
                    group_id="g1",
                    display_name="Bob",
                    display_name_normalized="bob",
                    token_hash=_digest("t-bob"),
                    token_expires_at=EXP,
                    is_owner=0,
                    join_order=3,
                    joined_at=TS,
                )
            )
            session.flush()
            session.add(
                CartItem(
                    id="ci_1",
                    group_id="g1",
                    owner_member_id="m_new_owner",
                    menu_item_id="m_r1",
                    swiggy_item_id="ext_item_r1",
                    name_snapshot="Veg Biryani",
                    unit_price_paise=18900,
                    quantity=2,
                    price_fetched_at=TS,
                    added_at=TS,
                )
            )
            # Different member adding same item is allowed.
            session.add(
                CartItem(
                    id="ci_bob",
                    group_id="g1",
                    owner_member_id="m_bob",
                    menu_item_id="m_r1",
                    swiggy_item_id="ext_item_r1",
                    name_snapshot="Veg Biryani",
                    unit_price_paise=18900,
                    quantity=1,
                    price_fetched_at=TS,
                    added_at=TS,
                )
            )

        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    CartItem(
                        id="ci_dup",
                        group_id="g1",
                        owner_member_id="m_new_owner",
                        menu_item_id="m_r1",
                        swiggy_item_id="ext_item_r1",
                        name_snapshot="Veg Biryani",
                        unit_price_paise=18900,
                        quantity=3,
                        price_fetched_at=TS,
                        added_at=TS,
                    )
                )
    finally:
        engine.dispose()


# --- CHECK constraints & bill snapshot schema ------------------------------


def test_quantity_money_group_and_join_code_check_constraints(tmp_path):
    db_path = tmp_path / "checks.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        sf = create_session_factory(engine)
        with write_transaction(sf) as session:
            _create_base_catalog(session)
            _create_group_with_owner(session)

        for bad_qty in (0, 51, -1):
            with pytest.raises(IntegrityError):
                with write_transaction(sf) as session:
                    session.add(
                        CartItem(
                            id=f"ci_qty_{bad_qty}",
                            group_id="g1",
                            owner_member_id="mem_owner",
                            menu_item_id="m_r1",
                            swiggy_item_id=f"item_{bad_qty}",
                            name_snapshot="Item",
                            unit_price_paise=1000,
                            quantity=bad_qty,
                            price_fetched_at=TS,
                            added_at=TS,
                        )
                    )

        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                session.add(
                    MenuItem(
                        id="m_neg",
                        restaurant_id="r1",
                        external_item_id="neg",
                        name="Bad Price",
                        unit_price_paise=-1,
                        price_fetched_at=TS,
                    )
                )

        for kwargs in (
            {"status": "PAID", "closed_at": TS},
            {"join_code": "SHORT"},
            {"join_code": "abcd2345"},
            {"max_members": 11},
            {"max_members": 0},
            {"status": "OPEN", "closed_at": TS},
            {"status": "CLOSED", "closed_at": None},
            {"shared_charge_paise": -1},
        ):
            base_kwargs = {
                "id": f"g_bad_{len(kwargs)}_{next(iter(kwargs))}_{next(iter(kwargs.values()))}",
                "campus_id": "c1",
                "restaurant_id": "r1",
                "join_code": "JKLM2345",
                "join_code_expires_at": EXP,
                "created_at": TS,
                "updated_at": TS,
            }
            base_kwargs.update(kwargs)
            with pytest.raises(IntegrityError):
                with write_transaction(sf) as session:
                    session.add(FoodGroup(**base_kwargs))
    finally:
        engine.dispose()


def test_bill_split_and_line_constraints_and_no_discount_columns(tmp_path):
    db_path = tmp_path / "bills.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        sf = create_session_factory(engine)
        with read_session(sf) as session:
            split_cols = {
                row[1] for row in session.execute(text("PRAGMA table_info(bill_splits)")).fetchall()
            }
            line_cols = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(bill_split_lines)")).fetchall()
            }
            assert "verified_discount_paise" not in split_cols
            assert "allocated_verified_discount_paise" not in line_cols

        with write_transaction(sf) as session:
            _create_base_catalog(session)
            _create_group_with_owner(session, owner_id="m_a", owner_name="A")
            session.add(
                GroupMember(
                    id="m_b",
                    group_id="g1",
                    display_name="B",
                    display_name_normalized="b",
                    token_hash=_digest("t-b"),
                    token_expires_at=EXP,
                    is_owner=0,
                    join_order=2,
                    joined_at=TS,
                )
            )
            session.flush()
            # Valid snapshot allowing negative estimated savings verbatim.
            session.add(
                BillSplit(
                    id="bs_1",
                    group_id="g1",
                    food_subtotal_paise=15000,
                    shared_charge_paise=4500,
                    solo_fee_assumed_paise=3000,
                    group_total_paise=19500,
                    total_solo_baseline_paise=18000,
                    total_estimated_savings_paise=-1500,
                    rounding_remainder_paise=0,
                    computed_at=TS,
                )
            )
            session.flush()
            session.add(
                BillSplitLine(
                    id="bsl_a",
                    bill_split_id="bs_1",
                    member_id="m_a",
                    display_name_snapshot="A",
                    join_order=1,
                    counted=1,
                    reason=None,
                    food_subtotal_paise=15000,
                    allocated_shared_charge_paise=4500,
                    remainder_paise_applied=0,
                    payable_paise=19500,
                    solo_baseline_paise=18000,
                    estimated_savings_paise=-1500,
                )
            )
            session.add(
                BillSplitLine(
                    id="bsl_b",
                    bill_split_id="bs_1",
                    member_id="m_b",
                    display_name_snapshot="B",
                    join_order=2,
                    counted=0,
                    reason=EMPTY_CART_REASON,
                    food_subtotal_paise=0,
                    allocated_shared_charge_paise=0,
                    remainder_paise_applied=0,
                    payable_paise=0,
                    solo_baseline_paise=0,
                    estimated_savings_paise=0,
                )
            )

        # Invalid excluded line with non-zero payable fails CHECK specifically.
        with write_transaction(sf) as session:
            session.add(
                GroupMember(
                    id="m_d",
                    group_id="g1",
                    display_name="D",
                    display_name_normalized="d",
                    token_hash=_digest("t-d"),
                    token_expires_at=EXP,
                    is_owner=0,
                    join_order=3,
                    joined_at=TS,
                )
            )
        with pytest.raises(IntegrityError, match="ck_bsl_excluded_invariant"):
            with write_transaction(sf) as session:
                session.add(
                    BillSplitLine(
                        id="bsl_bad",
                        bill_split_id="bs_1",
                        member_id="m_d",
                        display_name_snapshot="D",
                        join_order=3,
                        counted=0,
                        reason=EMPTY_CART_REASON,
                        food_subtotal_paise=0,
                        allocated_shared_charge_paise=100,
                        remainder_paise_applied=0,
                        payable_paise=100,
                        solo_baseline_paise=0,
                        estimated_savings_paise=-100,
                    )
                )

        # Invalid actual_savings_status rejected.
        with pytest.raises(IntegrityError):
            with write_transaction(sf) as session:
                _create_group_with_owner(
                    session,
                    group_id="g2",
                    join_code="PQRS2345",
                    owner_id="m_c",
                    owner_name="C",
                )
                session.add(
                    BillSplit(
                        id="bs_bad",
                        group_id="g2",
                        food_subtotal_paise=10000,
                        shared_charge_paise=3000,
                        solo_fee_assumed_paise=3000,
                        group_total_paise=13000,
                        total_solo_baseline_paise=13000,
                        total_estimated_savings_paise=0,
                        rounding_remainder_paise=0,
                        actual_savings_status="verified",
                        computed_at=TS,
                    )
                )
    finally:
        engine.dispose()


# --- seed helper -----------------------------------------------------------


def test_seed_creates_expected_records_is_idempotent_and_preserves_edits(tmp_path):
    db_path = tmp_path / "seed.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        sf = create_session_factory(engine)

        first = seed_simulated_catalog(sf)
        assert first == {"campuses": 1, "restaurants": 4, "menu_items": 18}

        with read_session(sf) as session:
            assert session.execute(select(func.count(Campus.id))).scalar_one() == 1
            assert session.execute(select(func.count(Restaurant.id))).scalar_one() == 4
            assert session.execute(select(func.count(MenuItem.id))).scalar_one() == 18
            veg = session.execute(
                select(func.count(MenuItem.id)).where(MenuItem.is_veg == 1)
            ).scalar_one()
            non_veg = session.execute(
                select(func.count(MenuItem.id)).where(MenuItem.is_veg == 0)
            ).scalar_one()
            assert veg > 0 and non_veg > 0
            sources = {
                s for (s,) in session.execute(select(MenuItem.data_source)).fetchall()
            } | {
                s for (s,) in session.execute(select(Restaurant.data_source)).fetchall()
            }
            assert sources == {"simulated"}

        # User-modified record must survive repeated seed calls.
        with write_transaction(sf) as session:
            item = session.get(MenuItem, "item_sim_0101")
            item.name = "Custom Campus Biryani"
            item.unit_price_paise = 19900

        second = seed_simulated_catalog(sf)
        assert second == {"campuses": 0, "restaurants": 0, "menu_items": 0}

        with read_session(sf) as session:
            item = session.get(MenuItem, "item_sim_0101")
            assert item.name == "Custom Campus Biryani"
            assert item.unit_price_paise == 19900
            assert session.execute(select(func.count(MenuItem.id))).scalar_one() == 18
    finally:
        engine.dispose()


# --- import-time & CLI isolation -------------------------------------------


def test_importing_db_modules_and_cli_check_config_have_no_side_effects(tmp_path):
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env["BITESYNC_ENV_FILE"] = ""
    env["BITESYNC_DATABASE_PATH"] = str(tmp_path / "never_created" / "bitesync.db")

    before = snapshot_tree(BACKEND_DIR)
    import_result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "import app.db.base, app.db.models, app.db.seed, app.db.session"
            ),
            str(BACKEND_DIR),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert import_result.returncode == 0, import_result.stderr
    assert not (tmp_path / "never_created").exists()

    cli_env = dict(env)
    cli_env["PYTHONPATH"] = str(BACKEND_DIR)
    cli_result = subprocess.run(
        [sys.executable, "-m", "app.cli", "--check-config"],
        cwd=tmp_path,
        env=cli_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    after = snapshot_tree(BACKEND_DIR)

    assert cli_result.returncode == 0, cli_result.stderr
    assert not (tmp_path / "never_created").exists()
    # The snapshot includes any local data directory and its pre-existing files.
    assert find_snapshot_changes(before, after) == []
