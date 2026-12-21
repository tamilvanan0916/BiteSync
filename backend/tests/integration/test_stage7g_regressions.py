"""Regression tests for all Stage 7G High, Medium, and Low audit fixes."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings, load_settings
from app.core.errors import ConfigError
from app.db.combo_models import init_combo_db
from app.db.seed import seed_simulated_catalog
from app.db.session import create_session_factory, create_sqlite_engine, init_db
from app.main import create_app
from app.services.combo_ml_service import AnalysisThresholds, ComboMLService

PARTNER_KEY = "stage7g-partner-key-0123456789abcdef"


def _make_settings(tmp_path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "stage7g.db",
        swiggy_token_dir=None,
        max_group_size=10,
        shared_charge_simulated_paise=3000,
        solo_fee_assumed_paise=3000,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=50,
        rate_limit_health_per_min=120,
        rate_limit_demo_session_per_min=60,
        env_source="disabled",
        database_is_relative_to_backend=False,
        partner_api_key=PARTNER_KEY,
        swiggy_mcp_enabled=False,
    )


def _seed_catalog(db_path):
    eng = create_sqlite_engine(db_path)
    init_db(eng)
    init_combo_db(eng)
    sf = create_session_factory(eng)
    seed_simulated_catalog(sf)
    return eng, sf


def test_expires_at_validation_matrix(tmp_path):
    settings = _make_settings(tmp_path)
    eng, _sf = _seed_catalog(settings.database_path)
    ph = {"X-Partner-Key": PARTNER_KEY}
    try:
        with TestClient(create_app(settings)) as client:
            base = {
                "restaurant_id": "rest_sim_01",
                "name": "Expiry Test Combo",
                "items": [
                    {"menu_item_id": "item_sim_0104", "quantity": 1},
                    {"menu_item_id": "item_sim_0105", "quantity": 1},
                ],
                "combo_price_paise": 21000,
            }
            # Invalid formats, empty, calendar invalid, date-only, and past -> all 422 VALIDATION_ERROR.
            for idx, bad in enumerate([
                "not-a-date",
                "",
                "   ",
                "2027-02-30T10:00:00Z",
                "2027-12-31",
                (datetime.now(UTC) - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            ]):
                r = client.post(
                    "/api/combos",
                    headers=ph,
                    json={**base, "name": f"Bad {idx}", "expires_at": bad},
                )
                assert r.status_code == 422, (bad, r.status_code, r.text)
                assert r.json()["error"]["code"] == "VALIDATION_ERROR"

            # Valid UTC timestamp.
            future_utc = (datetime.now(UTC) + timedelta(days=5)).replace(microsecond=0)
            r_utc = client.post(
                "/api/combos",
                headers=ph,
                json={**base, "name": "Valid UTC Combo", "expires_at": future_utc.isoformat().replace("+00:00", "Z")},
            )
            assert r_utc.status_code == 201
            assert r_utc.json()["expires_at"].endswith("Z")

            # Valid timezone offset timestamp (+05:30) normalized to UTC Z.
            r_off = client.post(
                "/api/combos",
                headers=ph,
                json={
                    "restaurant_id": "rest_sim_01",
                    "name": "Valid Offset Combo",
                    "items": [
                        {"menu_item_id": "item_sim_0101", "quantity": 1},
                        {"menu_item_id": "item_sim_0103", "quantity": 1},
                    ],
                    "combo_price_paise": 30000,
                    "expires_at": (future_utc + timedelta(hours=5, minutes=30)).replace(tzinfo=None).isoformat() + "+05:30",
                },
            )
            assert r_off.status_code == 201
            assert r_off.json()["expires_at"].endswith("Z")
    finally:
        eng.dispose()


def test_all_openapi_operations_have_typed_response_models(tmp_path):
    spec = create_app(_make_settings(tmp_path)).openapi()
    count = 0
    for path, methods in spec["paths"].items():
        for method, op in methods.items():
            if method not in ("get", "post", "patch", "delete", "put"):
                continue
            count += 1
            resp = op["responses"].get("200") or op["responses"].get("201")
            assert resp is not None, f"Missing 200/201 on {method} {path}"
            schema = resp["content"]["application/json"]["schema"]
            is_typed = "$ref" in schema or "anyOf" in schema
            assert is_typed, f"Untyped response schema on {method.upper()} {path}: {schema}"
    assert count == 41


def test_expired_combo_analytics_uses_effective_status_without_mutation(tmp_path):
    settings = _make_settings(tmp_path)
    eng, _sf = _seed_catalog(settings.database_path)
    ph = {"X-Partner-Key": PARTNER_KEY}
    try:
        with TestClient(create_app(settings)) as client:
            pairs = [
                ("Active Future", [("item_sim_0101", 1), ("item_sim_0103", 1)], 30000),
                ("Active Expired", [("item_sim_0102", 1), ("item_sim_0104", 1)], 32000),
                ("Paused Future", [("item_sim_0101", 1), ("item_sim_0105", 1)], 25000),
                ("Rejected Past", [("item_sim_0104", 1), ("item_sim_0105", 1)], 21000),
            ]
            ids = {}
            for name, items, price in pairs:
                r = client.post(
                    "/api/combos",
                    headers=ph,
                    json={
                        "restaurant_id": "rest_sim_01",
                        "name": name,
                        "items": [{"menu_item_id": m, "quantity": q} for m, q in items],
                        "combo_price_paise": price,
                    },
                )
                assert r.status_code == 201
                ids[name] = r.json()["id"]

            for name in ("Active Future", "Active Expired", "Paused Future"):
                assert client.post(f"/api/combos/{ids[name]}/approve", headers=ph).status_code == 200
            for name in ("Active Future", "Active Expired"):
                assert client.post(f"/api/combos/{ids[name]}/activate", headers=ph).status_code == 200
            assert client.post(f"/api/combos/{ids['Paused Future']}/pause", headers=ph).status_code == 200
            assert client.post(f"/api/combos/{ids['Rejected Past']}/reject", headers=ph, json={"reason": "No"}).status_code == 200

            past_iso = (datetime.now(UTC) - timedelta(hours=3)).isoformat().replace("+00:00", "Z")
            with eng.connect() as conn:
                conn.execute(text("UPDATE combos SET expires_at = :e WHERE id = :id"), {"e": past_iso, "id": ids["Active Expired"]})
                conn.execute(text("UPDATE combos SET expires_at = :e WHERE id = :id"), {"e": past_iso, "id": ids["Rejected Past"]})
                conn.commit()

            ov = client.get("/api/analytics/overview", headers=ph).json()
            assert ov["active_combos"] == 1
            assert ov["expired_combos"] == 1
            assert ov["paused_combos"] == 1
            assert ov["rejected_combos"] == 1

            rest_row = next(
                r for r in client.get("/api/analytics/restaurants", headers=ph).json()["restaurants"]
                if r["restaurant_id"] == "rest_sim_01"
            )
            assert rest_row["active_combos"] == 1
            assert rest_row["total_combos"] == 4

            # Verify analytics did NOT mutate stored status column.
            with eng.connect() as conn:
                stored = conn.execute(text("SELECT status FROM combos WHERE id = :id"), {"id": ids["Active Expired"]}).scalar_one()
                assert stored == "ACTIVE"
    finally:
        eng.dispose()


def test_per_demo_session_rate_limiting_isolation(tmp_path):
    settings = _make_settings(tmp_path)
    eng, _sf = _seed_catalog(settings.database_path)
    try:
        app = create_app(settings)
        with TestClient(app) as client:
            t1 = client.post("/api/demo-session").json()["demo_token"]
            t2 = client.post("/api/demo-session").json()["demo_token"]

            for _ in range(120):
                assert client.get("/api/combos", headers={"X-Demo-Token": t1}).status_code == 200
            assert client.get("/api/combos", headers={"X-Demo-Token": t1}).status_code == 429
            # Independent second demo session must NOT be starved.
            assert client.get("/api/combos", headers={"X-Demo-Token": t2}).status_code == 200

            for _ in range(60):
                assert client.get("/api/integrations/swiggy/status", headers={"X-Demo-Token": t1}).status_code == 200
            assert client.get("/api/integrations/swiggy/status", headers={"X-Demo-Token": t1}).status_code == 429
            assert client.get("/api/integrations/swiggy/status", headers={"X-Demo-Token": t2}).status_code == 200

            # Raw demo tokens must never appear in limiter keys.
            bucket_keys = list(app.state.rate_limiter._buckets.keys())
            assert all(t1 not in k and t2 not in k for k in bucket_keys)
    finally:
        eng.dispose()


def test_applied_combo_price_lock_billing_docs_and_completion_idempotency(tmp_path):
    settings = _make_settings(tmp_path)
    eng, _sf = _seed_catalog(settings.database_path)
    ph = {"X-Partner-Key": PARTNER_KEY}
    try:
        with TestClient(create_app(settings)) as client:
            mc = client.post(
                "/api/combos",
                headers=ph,
                json={
                    "restaurant_id": "rest_sim_01",
                    "name": "Locked Price Duo",
                    "items": [
                        {"menu_item_id": "item_sim_0104", "quantity": 1},
                        {"menu_item_id": "item_sim_0105", "quantity": 1},
                    ],
                    "combo_price_paise": 21000,
                },
            ).json()
            cid = mc["id"]
            assert client.post(f"/api/combos/{cid}/approve", headers=ph).status_code == 200
            assert client.post(f"/api/combos/{cid}/activate", headers=ph).status_code == 200

            g = client.post(
                "/api/groups",
                json={"campus_id": "campus_main_01", "restaurant_id": "rest_sim_01", "display_name": "Host"},
            ).json()
            gid = g["group_id"]
            oh = {"X-Member-Token": g["member_token"]}
            client.post(f"/api/groups/{gid}/items", headers=oh, json={"swiggy_item_id": "sim_item_0104", "quantity": 1})
            client.post(f"/api/groups/{gid}/items", headers=oh, json={"swiggy_item_id": "sim_item_0105", "quantity": 1})
            assert client.post(f"/api/groups/{gid}/apply-combo", headers=oh, json={"combo_id": cid}).status_code == 200

            # Pause and attempt price update while still applied to OPEN group -> 409.
            assert client.post(f"/api/combos/{cid}/pause", headers=ph).status_code == 200
            locked = client.patch(f"/api/combos/{cid}/price", headers=ph, json={"combo_price_paise": 19000})
            assert locked.status_code == 409
            assert locked.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

            # Remove combo from group -> update price succeeds -> reactivate -> reapply.
            assert client.delete(f"/api/groups/{gid}/apply-combo", headers=oh).status_code == 200
            upd = client.patch(f"/api/combos/{cid}/price", headers=ph, json={"combo_price_paise": 19000})
            assert upd.status_code == 200
            assert client.post(f"/api/combos/{cid}/activate", headers=ph).status_code == 200
            reapply = client.post(f"/api/groups/{gid}/apply-combo", headers=oh, json={"combo_id": cid})
            assert reapply.status_code == 200
            assert reapply.json()["combo_price_paise"] == 19000
            assert reapply.json()["applied_discount_paise"] == 5800

            # Documented contract: /split and /finalize.split remain pre-combo (27800),
            # while /combo-savings is authoritative post-combo (22000).
            split_open = client.get(f"/api/groups/{gid}/split", headers=oh).json()
            assert split_open["food_subtotal_paise"] == 24800
            assert split_open["group_total_paise"] == 27800

            fn = client.post(f"/api/groups/{gid}/finalize", headers=oh).json()
            assert fn["split"]["group_total_paise"] == 27800

            cs = client.get(f"/api/groups/{gid}/combo-savings", headers=oh).json()
            assert cs["snapshot"] is True
            assert cs["food_subtotal_after_discount_paise"] == 19000
            assert cs["final_group_total_paise"] == 22000

            with eng.connect() as conn:
                gac = conn.execute(
                    text("SELECT original_price_paise, combo_price_paise, discount_paise FROM group_applied_combos WHERE group_id=:g"),
                    {"g": gid},
                ).fetchone()
                gcs = conn.execute(
                    text("SELECT original_eligible_paise, combo_discount_paise, final_food_subtotal_paise FROM group_combo_snapshots WHERE group_id=:g"),
                    {"g": gid},
                ).fetchone()
                assert gac == (24800, 19000, 5800)
                assert gcs == (24800, 5800, 19000)

            # Simulated completion: first call 201, repeat call 200, identical schema, discounted total_paise.
            sc1 = client.post(f"/api/groups/{gid}/record-simulated-completion", headers=oh, json={"meal_period": "dinner"})
            sc2 = client.post(f"/api/groups/{gid}/record-simulated-completion", headers=oh, json={"meal_period": "dinner"})
            assert sc1.status_code == 201
            assert sc2.status_code == 200
            assert set(sc1.json().keys()) == set(sc2.json().keys())
            assert sc1.json()["already_recorded"] is False
            assert sc2.json()["already_recorded"] is True
            assert sc1.json()["total_paise"] == 19000
            assert sc2.json()["total_paise"] == 19000
            assert sc1.json()["is_combo_driven"] is True
            assert sc2.json()["is_combo_driven"] is True

            # Verify no duplicate basket row.
            with eng.connect() as conn:
                b_cnt = conn.execute(text("SELECT COUNT(*) FROM order_baskets WHERE external_ref = :g"), {"g": gid}).scalar_one()
                assert b_cnt == 1

            # Also verify completion without combo keeps pre-combo food total.
            g2 = client.post(
                "/api/groups",
                json={"campus_id": "campus_main_01", "restaurant_id": "rest_sim_01", "display_name": "Solo"},
            ).json()
            oh2 = {"X-Member-Token": g2["member_token"]}
            client.post(f"/api/groups/{g2['group_id']}/items", headers=oh2, json={"swiggy_item_id": "sim_item_0105", "quantity": 2})
            assert client.post(f"/api/groups/{g2['group_id']}/finalize", headers=oh2).status_code == 200
            nc1 = client.post(f"/api/groups/{g2['group_id']}/record-simulated-completion", headers=oh2, json={"meal_period": "lunch"})
            nc2 = client.post(f"/api/groups/{g2['group_id']}/record-simulated-completion", headers=oh2, json={"meal_period": "lunch"})
            assert nc1.status_code == 201 and nc2.status_code == 200
            assert nc1.json()["total_paise"] == 19800
            assert nc1.json()["is_combo_driven"] is False
            assert set(nc1.json().keys()) == set(nc2.json().keys())
    finally:
        eng.dispose()


def test_low_priority_security_and_boundary_cleanups(tmp_path, monkeypatch):
    # 1. MCP URL port restriction (allow default/443, reject non-443 and malformed port).
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_SWIGGY_MCP_URL", "https://mcp.swiggy.com:443/food")
    assert load_settings().swiggy_mcp_url == "https://mcp.swiggy.com:443/food"
    for bad_url in ("https://mcp.swiggy.com:9999/food", "https://mcp.swiggy.com:abc/food"):
        monkeypatch.setenv("BITESYNC_SWIGGY_MCP_URL", bad_url)
        try:
            load_settings()
            raise AssertionError(f"Expected ConfigError for {bad_url}")
        except ConfigError:
            pass
    monkeypatch.delenv("BITESYNC_SWIGGY_MCP_URL", raising=False)

    # 2. Duplicate X-Partner-Key headers rejected with 401.
    settings = _make_settings(tmp_path)
    eng, sf = _seed_catalog(settings.database_path)
    try:
        with TestClient(create_app(settings)) as client:
            dup = client.get(
                "/api/combos/patterns",
                headers=[("X-Partner-Key", PARTNER_KEY), ("X-Partner-Key", "second-spoof")],
            )
            assert dup.status_code == 401

            # 3. activate_combo rejects if an item is unavailable.
            mc = client.post(
                "/api/combos",
                headers={"X-Partner-Key": PARTNER_KEY},
                json={
                    "restaurant_id": "rest_sim_01",
                    "name": "Unavailable Item Combo",
                    "items": [
                        {"menu_item_id": "item_sim_0104", "quantity": 1},
                        {"menu_item_id": "item_sim_0105", "quantity": 1},
                    ],
                    "combo_price_paise": 21000,
                },
            ).json()
            assert client.post(f"/api/combos/{mc['id']}/approve", headers={"X-Partner-Key": PARTNER_KEY}).status_code == 200
            with eng.connect() as conn:
                conn.execute(text("UPDATE menu_items SET is_available = 0 WHERE id = 'item_sim_0105'"))
                conn.commit()
            act = client.post(f"/api/combos/{mc['id']}/activate", headers={"X-Partner-Key": PARTNER_KEY})
            assert act.status_code == 409
            assert act.json()["error"]["code"] == "COMBO_NOT_APPLICABLE"
            with eng.connect() as conn:
                conn.execute(text("UPDATE menu_items SET is_available = 1 WHERE id = 'item_sim_0105'"))
                conn.commit()

        # 4. Exact min_cooccurrence / min_support boundary (30 / 100 = 0.30).
        with sf() as session:
            for i in range(30):
                session.execute(
                    text(
                        "INSERT INTO order_baskets (id, restaurant_id, campus_id, group_size, meal_period, status, is_combo_driven, data_source, ordered_at, total_paise) "
                        "VALUES (:id, 'rest_sim_02', 'campus_main_01', 2, 'lunch', 'COMPLETED', 0, 'synthetic_demo', '2026-12-20T07:00:00Z', 35800)"
                    ),
                    {"id": f"bnd_pair_{i}"},
                )
                session.execute(
                    text(
                        "INSERT INTO order_basket_items (id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise) "
                        "VALUES (:a, :b, 'item_sim_0201', 'sim_item_0201', 1, 15900), (:c, :b, 'item_sim_0204', 'sim_item_0204', 1, 19900)"
                    ),
                    {"a": f"ba_{i}", "c": f"bc_{i}", "b": f"bnd_pair_{i}"},
                )
            for i in range(70):
                session.execute(
                    text(
                        "INSERT INTO order_baskets (id, restaurant_id, campus_id, group_size, meal_period, status, is_combo_driven, data_source, ordered_at, total_paise) "
                        "VALUES (:id, 'rest_sim_02', 'campus_main_01', 1, 'lunch', 'COMPLETED', 0, 'synthetic_demo', '2026-12-20T07:00:00Z', 14500)"
                    ),
                    {"id": f"bnd_solo_{i}"},
                )
                session.execute(
                    text(
                        "INSERT INTO order_basket_items (id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise) "
                        "VALUES (:a, :b, 'item_sim_0203', 'sim_item_0203', 1, 14500)"
                    ),
                    {"a": f"bs_{i}", "b": f"bnd_solo_{i}"},
                )
            session.commit()

        summary = ComboMLService(sf).analyze_restaurant(
            "rest_sim_02",
            thresholds=AnalysisThresholds(
                min_eligible_baskets=50,
                min_cooccurrence=30,
                min_support=0.30,
                min_confidence=0.90,
                min_lift=1.10,
            ),
        )
        assert summary.status == "COMPLETED"
        assert summary.recommendation_count == 1
    finally:
        eng.dispose()
