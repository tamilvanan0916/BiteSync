"""Unit tests for synthetic basket generation and mlxtend FP-Growth Smart Combo ML."""

from datetime import UTC, datetime

from sqlalchemy import text

from app.db.combo_models import init_combo_db
from app.db.seed import seed_simulated_catalog
from app.db.session import create_session_factory, create_sqlite_engine, init_db
from app.services.combo_ml_service import AnalysisThresholds, ComboMLService
from app.services.synthetic_data_service import generate_synthetic_baskets


def _setup_db(tmp_path):
    engine = create_sqlite_engine(tmp_path / "ml_test.db")
    init_db(engine)
    init_combo_db(engine)
    sf = create_session_factory(engine)
    seed_simulated_catalog(sf)
    return engine, sf


def test_synthetic_data_reproducible_idempotent_and_isolated_per_restaurant(tmp_path):
    anchor = datetime(2026, 12, 21, 14, 0, tzinfo=UTC)
    eng1, sf1 = _setup_db(tmp_path / "run1")
    eng2, sf2 = _setup_db(tmp_path / "run2")
    try:
        res1 = generate_synthetic_baskets(sf1, seed=101, baskets_per_restaurant=80, anchor_utc=anchor)
        res1_again = generate_synthetic_baskets(sf1, seed=101, baskets_per_restaurant=80, anchor_utc=anchor)
        res2 = generate_synthetic_baskets(sf2, seed=101, baskets_per_restaurant=80, anchor_utc=anchor)

        assert res1["inserted_baskets"] == 320
        assert res1_again["inserted_baskets"] == 0
        assert res1_again["skipped_existing"] == 320
        assert res1["inserted_items"] == res2["inserted_items"]

        # Verify every basket contains items from strictly ONE restaurant.
        with sf1() as session:
            mixed = session.execute(
                text(
                    "SELECT COUNT(*) FROM ("
                    "SELECT bi.basket_id FROM order_basket_items bi "
                    "JOIN menu_items mi ON mi.id = bi.menu_item_id "
                    "GROUP BY bi.basket_id HAVING COUNT(DISTINCT mi.restaurant_id) > 1"
                    ")"
                )
            ).scalar_one()
            assert mixed == 0

            bad_source = session.execute(
                text("SELECT COUNT(*) FROM order_baskets WHERE data_source != 'synthetic_demo'")
            ).scalar_one()
            assert bad_source == 0
    finally:
        eng1.dispose()
        eng2.dispose()


def test_fpgrowth_discovers_rules_excludes_noise_and_never_auto_publishes(tmp_path):
    engine, sf = _setup_db(tmp_path)
    try:
        with sf() as session:
            # 60 eligible completed baskets pairing item_sim_0101 + item_sim_0103.
            for idx in range(60):
                bid = f"elig_{idx}"
                session.execute(
                    text(
                        "INSERT INTO order_baskets "
                        "(id, restaurant_id, campus_id, group_size, meal_period, status, "
                        "is_combo_driven, data_source, ordered_at, total_paise) "
                        "VALUES (:id, 'rest_sim_01', 'campus_main_01', 2, 'dinner', 'COMPLETED', "
                        "0, 'synthetic_demo', '2026-12-20T14:00:00Z', 35800)"
                    ),
                    {"id": bid},
                )
                # Use high quantity (10) on half to verify qty does not inflate distinct presence.
                qty = 10 if idx % 2 == 0 else 1
                session.execute(
                    text(
                        "INSERT INTO order_basket_items "
                        "(id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise) "
                        "VALUES (:i1, :b, 'item_sim_0101', 'sim_item_0101', :q, 18900), "
                        "(:i2, :b, 'item_sim_0103', 'sim_item_0103', 1, 16900)"
                    ),
                    {"i1": f"obi1_{idx}", "i2": f"obi2_{idx}", "b": bid, "q": qty},
                )
            # 40 eligible single-item baskets with item_sim_0105 (so lift for 0101+0103 > 1).
            for idx in range(40):
                bid = f"solo_{idx}"
                session.execute(
                    text(
                        "INSERT INTO order_baskets "
                        "(id, restaurant_id, campus_id, group_size, meal_period, status, "
                        "is_combo_driven, data_source, ordered_at, total_paise) "
                        "VALUES (:id, 'rest_sim_01', 'campus_main_01', 1, 'lunch', 'COMPLETED', "
                        "0, 'synthetic_demo', '2026-12-20T07:00:00Z', 9900)"
                    ),
                    {"id": bid},
                )
                session.execute(
                    text(
                        "INSERT INTO order_basket_items "
                        "(id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise) "
                        "VALUES (:i1, :b, 'item_sim_0105', 'sim_item_0105', 1, 9900)"
                    ),
                    {"i1": f"obis_{idx}", "b": bid},
                )
            # Noise: 50 INCOMPLETE + 50 combo-driven baskets pairing 0102+0104 (MUST be excluded!).
            for idx in range(50):
                for prefix, st, combo_flag in (("inc", "INCOMPLETE", 0), ("cmb", "COMPLETED", 1)):
                    bid = f"{prefix}_{idx}"
                    session.execute(
                        text(
                            "INSERT INTO order_baskets "
                            "(id, restaurant_id, campus_id, group_size, meal_period, status, "
                            "is_combo_driven, data_source, ordered_at, total_paise) "
                            "VALUES (:id, 'rest_sim_01', 'campus_main_01', 2, 'dinner', :st, "
                            ":cf, 'synthetic_demo', '2026-12-20T14:00:00Z', 37800)"
                        ),
                        {"id": bid, "st": st, "cf": combo_flag},
                    )
                    session.execute(
                        text(
                            "INSERT INTO order_basket_items "
                            "(id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise) "
                            "VALUES (:i1, :b, 'item_sim_0102', 'sim_item_0102', 1, 22900), "
                            "(:i2, :b, 'item_sim_0104', 'sim_item_0104', 1, 14900)"
                        ),
                        {"i1": f"o1_{prefix}_{idx}", "i2": f"o2_{prefix}_{idx}", "b": bid},
                    )
            session.commit()

        ml = ComboMLService(sf)
        summary = ml.analyze_restaurant("rest_sim_01")
        assert summary.status == "COMPLETED"
        assert summary.eligible_basket_count == 100
        assert summary.frequent_itemset_count >= 1
        assert summary.rule_count >= 1
        assert summary.recommendation_count == 1

        # Re-running must deduplicate (0 new combos created).
        second = ml.analyze_restaurant("rest_sim_01")
        assert second.recommendation_count == 0

        with sf() as session:
            combos = session.execute(
                text("SELECT status, original_price_paise, combo_price_paise, savings_paise, frequency FROM combos")
            ).fetchall()
            assert len(combos) == 1
            st, orig, cprice, sav, freq = combos[0]
            assert st == "RECOMMENDED"  # Never auto-published.
            assert orig == 18900 + 16900
            assert 0 < cprice < orig
            assert sav == orig - cprice
            assert freq == 60  # Distinct basket count, NOT inflated by qty=10.

            # Noise pair (0102 + 0104) must never appear in patterns.
            noise_hits = session.execute(
                text("SELECT COUNT(*) FROM combo_patterns WHERE item_ids_json LIKE '%item_sim_0102%'")
            ).scalar_one()
            assert noise_hits == 0
    finally:
        engine.dispose()


def test_fpgrowth_reports_insufficient_data_honestly(tmp_path):
    engine, sf = _setup_db(tmp_path)
    try:
        generate_synthetic_baskets(sf, seed=7, baskets_per_restaurant=10)
        ml = ComboMLService(sf)
        summary = ml.analyze_restaurant(
            "rest_sim_01",
            thresholds=AnalysisThresholds(min_eligible_baskets=50),
        )
        assert summary.status == "INSUFFICIENT_DATA"
        assert summary.eligible_basket_count < 50
        assert summary.frequent_itemset_count == 0
        assert summary.rule_count == 0
        assert summary.recommendation_count == 0
    finally:
        engine.dispose()
