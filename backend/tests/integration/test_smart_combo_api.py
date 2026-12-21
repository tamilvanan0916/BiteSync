"""Integration tests for Smart Combo APIs, partner auth, lifecycle, analytics, and Swiggy routes."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.db.combo_models import init_combo_db
from app.db.seed import seed_simulated_catalog
from app.db.session import create_session_factory, create_sqlite_engine, init_db
from app.main import create_app
from app.services.synthetic_data_service import generate_synthetic_baskets

PARTNER_KEY = "test-partner-key-0123456789abcdef"


def _make_settings(tmp_path, *, partner_api_key: str | None = PARTNER_KEY) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "smart_combo_api.db",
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
        partner_api_key=partner_api_key,
        swiggy_mcp_enabled=False,
    )


def _seed_all(db_path):
    engine = create_sqlite_engine(db_path)
    init_db(engine)
    init_combo_db(engine)
    sf = create_session_factory(engine)
    seed_simulated_catalog(sf)
    generate_synthetic_baskets(sf, seed=42, baskets_per_restaurant=120)
    engine.dispose()


def test_partner_auth_fails_closed_and_protects_routes(tmp_path):
    # Unconfigured partner key -> 503 PARTNER_AUTH_NOT_CONFIGURED.
    s_unconf = _make_settings(tmp_path / "u", partner_api_key=None)
    with TestClient(create_app(s_unconf)) as client:
        r = client.get("/api/combos/recommendations")
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "PARTNER_AUTH_NOT_CONFIGURED"

    # Configured partner key -> missing/wrong key gives 401; wrong partner key does NOT fall back to demo.
    s_conf = _make_settings(tmp_path / "c")
    with TestClient(create_app(s_conf)) as client:
        demo_tok = client.post("/api/demo-session").json()["demo_token"]
        assert client.get("/api/combos/patterns").status_code == 401
        assert client.get("/api/combos/patterns", headers={"X-Demo-Token": demo_tok}).status_code == 401
        assert (
            client.get(
                "/api/combos",
                headers={"X-Partner-Key": "wrong-key-value", "X-Demo-Token": demo_tok},
            ).status_code
            == 401
        )
        # Static route must not be captured by /api/combos/{combo_id}.
        pat_res = client.get("/api/combos/patterns", headers={"X-Partner-Key": PARTNER_KEY})
        assert pat_res.status_code == 200
        assert "patterns" in pat_res.json()


def test_full_lifecycle_apply_undo_revalidate_snapshot_and_analytics(tmp_path):
    settings = _make_settings(tmp_path)
    _seed_all(settings.database_path)
    partner_hdr = {"X-Partner-Key": PARTNER_KEY}

    with TestClient(create_app(settings)) as client:
        demo_tok = client.post("/api/demo-session").json()["demo_token"]
        demo_hdr = {"X-Demo-Token": demo_tok}

        # Analyze rest_sim_01 via API
        ar = client.post(
            "/api/combos/analyze",
            headers=partner_hdr,
            json={"restaurant_id": "rest_sim_01"},
        )
        assert ar.status_code == 201
        assert ar.json()["status"] == "COMPLETED"
        assert ar.json()["recommendation_count"] >= 1

        # Create manual combo -> starts in PENDING_REVIEW
        mc = client.post(
            "/api/combos",
            headers=partner_hdr,
            json={
                "restaurant_id": "rest_sim_01",
                "name": "Biryani Starter Duo",
                "items": [
                    {"menu_item_id": "item_sim_0101", "quantity": 1},
                    {"menu_item_id": "item_sim_0103", "quantity": 1},
                ],
                "combo_price_paise": 30000,
            },
        )
        if mc.status_code == 422:
            # Exact same item pair may already have been mined from synthetic data; use unique pair.
            mc = client.post(
                "/api/combos",
                headers=partner_hdr,
                json={
                    "restaurant_id": "rest_sim_01",
                    "name": "Dosa Egg Rice Duo",
                    "items": [
                        {"menu_item_id": "item_sim_0104", "quantity": 1},
                        {"menu_item_id": "item_sim_0105", "quantity": 1},
                    ],
                    "combo_price_paise": 21000,
                },
            )
        assert mc.status_code == 201
        combo = mc.json()
        cid = combo["id"]
        assert combo["status"] == "PENDING_REVIEW"

        # Invalid transition: cannot activate directly from PENDING_REVIEW
        bad_act = client.post(f"/api/combos/{cid}/activate", headers=partner_hdr)
        assert bad_act.status_code == 409
        assert bad_act.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

        # Invalid price (>= original) rejected
        bad_price = client.patch(
            f"/api/combos/{cid}/price",
            headers=partner_hdr,
            json={"combo_price_paise": combo["original_price_paise"]},
        )
        assert bad_price.status_code == 422

        # Student cannot see PENDING_REVIEW combo
        assert client.get(f"/api/combos/{cid}", headers=demo_hdr).status_code == 404

        # Update name, price, approve, activate
        assert client.patch(f"/api/combos/{cid}/name", headers=partner_hdr, json={"name": "Campus Duo Special"}).status_code == 200
        assert client.patch(f"/api/combos/{cid}/price", headers=partner_hdr, json={"combo_price_paise": combo["original_price_paise"] - 3000}).status_code == 200
        ap = client.post(f"/api/combos/{cid}/approve", headers=partner_hdr)
        assert ap.status_code == 200 and ap.json()["approval_source"] == "bitesync_demo_partner"
        ac = client.post(f"/api/combos/{cid}/activate", headers=partner_hdr)
        assert ac.status_code == 200 and ac.json()["status"] == "ACTIVE"

        # Student can now see ACTIVE combo
        st_get = client.get(f"/api/combos/{cid}", headers=demo_hdr)
        assert st_get.status_code == 200 and st_get.json()["status"] == "ACTIVE"

        # Create group, join, add exact matching items across 2 members
        g = client.post(
            "/api/groups",
            json={"campus_id": "campus_main_01", "restaurant_id": "rest_sim_01", "display_name": "Kavi"},
        ).json()
        gid = g["group_id"]
        owner_hdr = {"X-Member-Token": g["member_token"]}
        j = client.post("/api/groups/join", json={"join_code": g["join_code"], "display_name": "Dev"}).json()
        mem_hdr = {"X-Member-Token": j["member_token"]}

        for idx, it in enumerate(combo["items"]):
            hdr = owner_hdr if idx == 0 else mem_hdr
            assert (
                client.post(
                    f"/api/groups/{gid}/items",
                    headers=hdr,
                    json={"swiggy_item_id": it["swiggy_item_id"], "quantity": it["quantity"]},
                ).status_code
                in (200, 201)
            )

        # Suggestions show EXACT match
        sugg = client.get(f"/api/groups/{gid}/combo-suggestions", headers=owner_hdr).json()
        entry = next(s for s in sugg["suggestions"] if s["combo"]["id"] == cid)
        assert entry["match_status"] == "EXACT"
        assert entry["can_apply"] is True

        # Apply combo twice -> second gives 409 COMBO_ALREADY_APPLIED
        a1 = client.post(f"/api/groups/{gid}/apply-combo", headers=owner_hdr, json={"combo_id": cid})
        assert a1.status_code == 200
        a2 = client.post(f"/api/groups/{gid}/apply-combo", headers=owner_hdr, json={"combo_id": cid})
        assert a2.status_code == 409
        assert a2.json()["error"]["code"] == "COMBO_ALREADY_APPLIED"

        # Undo combo and re-apply
        assert client.delete(f"/api/groups/{gid}/apply-combo", headers=owner_hdr).status_code == 200
        assert client.post(f"/api/groups/{gid}/apply-combo", headers=owner_hdr, json={"combo_id": cid}).status_code == 200

        # Pause combo -> finalize MUST fail with 409 and leave group OPEN
        assert client.post(f"/api/combos/{cid}/pause", headers=partner_hdr).status_code == 200
        f_fail = client.post(f"/api/groups/{gid}/finalize", headers=owner_hdr)
        assert f_fail.status_code == 409
        assert f_fail.json()["error"]["code"] == "COMBO_NOT_APPLICABLE"
        assert client.get(f"/api/groups/{gid}", headers=owner_hdr).json()["status"] == "OPEN"

        # Re-activate combo -> finalize succeeds and persists immutable snapshot
        assert client.post(f"/api/combos/{cid}/activate", headers=partner_hdr).status_code == 200
        f_ok = client.post(f"/api/groups/{gid}/finalize", headers=owner_hdr)
        assert f_ok.status_code == 200
        snap = client.get(f"/api/groups/{gid}/combo-savings", headers=mem_hdr).json()
        assert snap["snapshot"] is True
        assert snap["combo_applied"] is True
        assert sum(m["combo_discount_paise"] for m in snap["members"]) == 3000

        # Record simulated completion (owner-only)
        assert (
            client.post(
                f"/api/groups/{gid}/record-simulated-completion",
                headers=mem_hdr,
                json={"meal_period": "dinner"},
            ).status_code
            == 403
        )
        sc = client.post(
            f"/api/groups/{gid}/record-simulated-completion",
            headers=owner_hdr,
            json={"meal_period": "dinner"},
        )
        assert sc.status_code == 201
        assert sc.json()["data_source"] == "simulated_group_completion"

        # Analytics endpoints across today / 7d / 30d
        for period in ("today", "7d", "30d"):
            ov = client.get("/api/analytics/overview", params={"period": period}, headers=partner_hdr)
            assert ov.status_code == 200
            assert ov.json()["timezone"] == "Asia/Kolkata"
            assert ov.json()["data_source"] == "SMART_COMBO_SIMULATION"
        assert client.get("/api/analytics/restaurants", headers=partner_hdr).status_code == 200
        assert client.get("/api/analytics/meal-periods", headers=partner_hdr).status_code == 200
        assert client.get("/api/analytics/group-sizes", headers=partner_hdr).status_code == 200

        # Expired combo cannot be shown to students
        past_iso = (datetime.now(UTC) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        with create_sqlite_engine(settings.database_path).connect() as conn:
            conn.execute(text("UPDATE combos SET expires_at = :e WHERE id = :id"), {"e": past_iso, "id": cid})
            conn.commit()
        assert client.get(f"/api/combos/{cid}", headers=demo_hdr).status_code == 404

        # Swiggy read-only integration endpoints (unconfigured -> honest fallback/unavailable)
        sw_st = client.get("/api/integrations/swiggy/status", headers=demo_hdr)
        assert sw_st.status_code == 200
        assert sw_st.json()["backend_connected"] is False
        assert sw_st.json()["active_catalog_source"] == "SIMULATED_CATALOG"

        sw_srch = client.get("/api/integrations/swiggy/restaurants/search", params={"q": "biryani"}, headers=demo_hdr)
        assert sw_srch.status_code == 200
        assert sw_srch.json()["data_source"] == "SIMULATED_CATALOG"
        assert sw_srch.json()["fallback_used"] is True

        sw_cpn = client.get(
            "/api/integrations/swiggy/coupons",
            params={"restaurant_id": "rest_sim_01"},
            headers=demo_hdr,
        )
        assert sw_cpn.status_code == 200
        assert sw_cpn.json()["status"] == "unavailable"
        assert sw_cpn.json()["coupons"] == []


def test_empty_analytics_does_not_fabricate_data(tmp_path):
    settings = _make_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        ov = client.get("/api/analytics/overview", headers={"X-Partner-Key": PARTNER_KEY}).json()
        assert ov["completed_baskets"] == 0
        assert ov["combo_usage_count"] == 0
        assert ov["estimated_savings_paise"] == 0
        assert ov["average_basket_value_paise"] == 0
