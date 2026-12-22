"""Reproducible 20-step Smart Combo Backend E2E demonstration script.

Runs strictly against an isolated temporary SQLite database (or an explicit
--db-path strictly outside backend/data/). Never mutates repository data,
never touches protected .db artefacts, and never claims live Swiggy orders.

Usage (from D:\\BiteSync\\backend):
    .\\.venv\\Scripts\\python.exe scripts\\run_smart_combo_demo.py
    .\\.venv\\Scripts\\python.exe scripts\\run_smart_combo_demo.py --db-path C:\\temp\\demo.db
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.db.combo_models import init_combo_db  # noqa: E402
from app.db.seed import seed_simulated_catalog  # noqa: E402
from app.db.session import create_session_factory, create_sqlite_engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.synthetic_data_service import generate_synthetic_baskets  # noqa: E402

DEMO_PARTNER_KEY = "demo-partner-ephemeral-key-not-for-prod"


def _resolve_safe_db_path(raw_path: str | None, temp_dir: Path) -> Path:
    backend_data = (BACKEND_DIR / "data").resolve()
    if raw_path is None:
        return (temp_dir / "bitesync_smart_combo_demo.db").resolve()
    candidate = Path(raw_path).resolve()
    if candidate == backend_data or candidate.is_relative_to(backend_data):
        raise ValueError("Refusing to write demo database inside backend/data/.")
    candidate.parent.mkdir(parents=True, exist_ok=True)
    return candidate


def run_demo(db_path: Path, *, seed: int = 42, baskets_per_rest: int = 400) -> dict[str, object]:
    """Execute the full 20-step Smart Combo backend workflow and return metrics."""
    engine = create_sqlite_engine(db_path)
    init_db(engine)
    init_combo_db(engine)
    session_factory = create_session_factory(engine)
    catalog_inserted = seed_simulated_catalog(session_factory)
    synthetic_stats = generate_synthetic_baskets(
        session_factory,
        seed=seed,
        baskets_per_restaurant=baskets_per_rest,
    )
    engine.dispose()

    settings = Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=db_path,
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
        partner_api_key=DEMO_PARTNER_KEY,
        swiggy_mcp_enabled=False,
    )
    partner_hdr = {"X-Partner-Key": DEMO_PARTNER_KEY}
    steps: list[dict[str, object]] = []

    def record(step_no: int, name: str, ok: bool, detail: dict[str, object]) -> None:
        if not ok:
            raise RuntimeError(f"Demo step {step_no} ({name}) failed: {detail}")
        steps.append({"step": step_no, "name": name, "status": "ok", "detail": detail})

    with TestClient(create_app(settings)) as client:
        # 1. Seeded catalog check (demo session)
        r = client.post("/api/demo-session")
        record(1, "create_demo_session", r.status_code == 201, {"status": r.status_code})
        demo_hdr = {"X-Demo-Token": r.json()["demo_token"]}

        # 2. Catalog restaurants loaded
        r = client.get("/api/restaurants/search", headers=demo_hdr)
        restaurants = r.json()["restaurants"]
        record(
            2,
            "simulated_catalog_ready",
            r.status_code == 200 and len(restaurants) == 4,
            {"catalog_inserted": catalog_inserted, "restaurant_count": len(restaurants)},
        )

        # 3. Synthetic dataset generated
        record(
            3,
            "synthetic_baskets_generated",
            int(synthetic_stats["inserted_baskets"]) == baskets_per_rest * 4,
            synthetic_stats,
        )

        # 4. Run FP-Growth analysis across all 4 simulated restaurants
        analysis_runs = []
        for rest in ("rest_sim_01", "rest_sim_02", "rest_sim_03", "rest_sim_04"):
            ar = client.post(
                "/api/combos/analyze",
                headers=partner_hdr,
                json={"restaurant_id": rest},
            )
            assert ar.status_code == 201, ar.text
            analysis_runs.append(ar.json())
        record(
            4,
            "fpgrowth_analysis_completed",
            all(run["status"] == "COMPLETED" for run in analysis_runs),
            {
                "total_itemsets": sum(r["frequent_itemset_count"] for r in analysis_runs),
                "total_rules": sum(r["rule_count"] for r in analysis_runs),
                "total_recommendations": sum(r["recommendation_count"] for r in analysis_runs),
                "per_restaurant": analysis_runs,
            },
        )

        # 5. List recommendations for Campus Spice Kitchen (rest_sim_01)
        rr = client.get(
            "/api/combos/recommendations",
            params={"restaurant_id": "rest_sim_01"},
            headers=partner_hdr,
        )
        recs = rr.json()["recommendations"]
        record(
            5,
            "list_recommendations",
            rr.status_code == 200 and len(recs) >= 1,
            {"count": len(recs), "top_name": recs[0]["name"]},
        )

        # Choose a 2-item recommendation for rest_sim_01 (fallback to first)
        target = next((c for c in recs if len(c["items"]) == 2), recs[0])
        combo_id = target["id"]

        # 6. Partner inspects recommendation detail
        rd = client.get(f"/api/combos/recommendations/{combo_id}", headers=partner_hdr)
        record(
            6,
            "inspect_recommendation",
            rd.status_code == 200 and rd.json()["status"] == "RECOMMENDED",
            {"combo_id": combo_id, "items": [i["name"] for i in target["items"]]},
        )

        # 7. Student CANNOT see unapproved recommendation yet
        rs_hidden = client.get(f"/api/combos/{combo_id}", headers=demo_hdr)
        record(
            7,
            "unapproved_combo_hidden_from_students",
            rs_hidden.status_code == 404,
            {"status": rs_hidden.status_code},
        )

        # 8. Submit for review
        sr = client.post(f"/api/combos/{combo_id}/submit-review", headers=partner_hdr)
        record(
            8,
            "submit_for_review",
            sr.status_code == 200 and sr.json()["status"] == "PENDING_REVIEW",
            {"status": sr.json()["status"]},
        )

        # 9. Partner updates combo price (10% discount integer paise)
        orig_paise = target["original_price_paise"]
        new_combo_price = orig_paise - max(100, (orig_paise * 15) // 100)
        up = client.patch(
            f"/api/combos/{combo_id}/price",
            headers=partner_hdr,
            json={"combo_price_paise": new_combo_price},
        )
        record(
            9,
            "partner_update_price",
            up.status_code == 200 and up.json()["combo_price_paise"] == new_combo_price,
            {
                "original_price_paise": orig_paise,
                "combo_price_paise": new_combo_price,
                "savings_paise": up.json()["savings_paise"],
            },
        )

        # 10. Partner approves combo (explicitly labelled demo approval)
        ap = client.post(f"/api/combos/{combo_id}/approve", headers=partner_hdr)
        record(
            10,
            "partner_approve",
            ap.status_code == 200 and ap.json()["status"] == "APPROVED",
            {"approval_source": ap.json()["approval_source"]},
        )

        # 11. Partner activates combo
        ac = client.post(f"/api/combos/{combo_id}/activate", headers=partner_hdr)
        record(
            11,
            "partner_activate",
            ac.status_code == 200 and ac.json()["status"] == "ACTIVE",
            {"status": ac.json()["status"]},
        )

        # 12. Student can now view active combo
        rv = client.get("/api/combos", headers=demo_hdr)
        active_ids = [c["id"] for c in rv.json()["combos"]]
        record(
            12,
            "student_lists_active_combos",
            rv.status_code == 200 and combo_id in active_ids,
            {"active_count": len(active_ids)},
        )

        # 13. Create collaborative food group
        gc = client.post(
            "/api/groups",
            json={
                "campus_id": "campus_main_01",
                "restaurant_id": "rest_sim_01",
                "display_name": "Arun",
                "title": "Demo Combo Dinner",
                "max_members": 4,
            },
        )
        g = gc.json()
        group_id = g["group_id"]
        owner_hdr = {"X-Member-Token": g["member_token"]}
        record(
            13,
            "create_group",
            gc.status_code == 201,
            {"group_id": group_id, "join_code_len": len(g["join_code"])},
        )

        # 14. Second member joins group
        gj = client.post(
            "/api/groups/join",
            json={"join_code": g["join_code"], "display_name": "Priya"},
        )
        mem2_hdr = {"X-Member-Token": gj.json()["member_token"]}
        record(14, "member_joins_group", gj.status_code == 201, {"join_order": gj.json()["join_order"]})

        # 15. Members add the required combo items across their carts (+ an extra unrelated item)
        for idx, c_item in enumerate(target["items"]):
            hdr = owner_hdr if idx % 2 == 0 else mem2_hdr
            ci = client.post(
                f"/api/groups/{group_id}/items",
                headers=hdr,
                json={"swiggy_item_id": c_item["swiggy_item_id"], "quantity": c_item["quantity"]},
            )
            assert ci.status_code in (200, 201), ci.text
        # Unrelated extra item if available
        combo_ext_ids = {i["swiggy_item_id"] for i in target["items"]}
        extra_ext = next(
            (x for x in ("sim_item_0105", "sim_item_0104", "sim_item_0103") if x not in combo_ext_ids),
            None,
        )
        if extra_ext:
            ci_extra = client.post(
                f"/api/groups/{group_id}/items",
                headers=owner_hdr,
                json={"swiggy_item_id": extra_ext, "quantity": 1},
            )
            assert ci_extra.status_code in (200, 201), ci_extra.text
        record(15, "members_populate_cart", True, {"combo_items_added": len(target["items"])})

        # 16. Group gets combo suggestions and sees EXACT match
        sg = client.get(f"/api/groups/{group_id}/combo-suggestions", headers=owner_hdr)
        matched = next(s for s in sg.json()["suggestions"] if s["combo"]["id"] == combo_id)
        record(
            16,
            "combo_suggestions_exact_match",
            sg.status_code == 200 and matched["match_status"] == "EXACT" and matched["can_apply"],
            {
                "match_status": matched["match_status"],
                "estimated_discount_paise": matched["estimated_discount_paise"],
            },
        )

        # 17. Apply combo & check exact member-wise reconciliation
        am = client.post(
            f"/api/groups/{group_id}/apply-combo",
            headers=owner_hdr,
            json={"combo_id": combo_id},
        )
        cs = am.json()
        ok_recon = (
            am.status_code == 200
            and sum(m["combo_discount_paise"] for m in cs["members"]) == cs["applied_discount_paise"]
            and sum(m["final_payable_paise"] for m in cs["members"]) == cs["final_group_total_paise"]
        )
        record(
            17,
            "apply_combo_and_reconcile",
            ok_recon,
            {
                "applied_discount_paise": cs["applied_discount_paise"],
                "final_group_total_paise": cs["final_group_total_paise"],
                "member_count": len(cs["members"]),
            },
        )

        # 18. Finalize group (atomic revalidation + immutable snapshot)
        fn = client.post(f"/api/groups/{group_id}/finalize", headers=owner_hdr)
        snap = client.get(f"/api/groups/{group_id}/combo-savings", headers=mem2_hdr)
        record(
            18,
            "finalize_with_immutable_snapshot",
            fn.status_code == 200 and snap.status_code == 200 and snap.json()["snapshot"] is True,
            {"bill_split_id": fn.json()["bill_split_id"], "snapshot_id": snap.json()["snapshot_id"]},
        )

        # 19. Record clearly labelled simulated completion event
        sc = client.post(
            f"/api/groups/{group_id}/record-simulated-completion",
            headers=owner_hdr,
            json={"meal_period": "dinner"},
        )
        record(
            19,
            "record_simulated_completion",
            sc.status_code == 201 and sc.json()["data_source"] == "simulated_group_completion",
            {"basket_id": sc.json()["basket_id"], "is_combo_driven": sc.json()["is_combo_driven"]},
        )

        # 20. Analytics overview + Swiggy MCP status
        ov = client.get("/api/analytics/overview", params={"period": "30d"}, headers=partner_hdr)
        sw = client.get("/api/integrations/swiggy/status", headers=demo_hdr)
        record(
            20,
            "analytics_and_swiggy_status",
            ov.status_code == 200 and sw.status_code == 200 and sw.json()["active_catalog_source"] == "SIMULATED_CATALOG",
            {
                "overview": ov.json(),
                "swiggy_backend_connected": sw.json()["backend_connected"],
                "swiggy_active_source": sw.json()["active_catalog_source"],
            },
        )

    return {
        "steps_completed": len(steps),
        "all_ok": True,
        "db_path_outside_backend_data": True,
        "steps": steps,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 20-step BiteSync Smart Combo E2E demo.")
    parser.add_argument("--db-path", default=None, help="Optional DB path outside backend/data/.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--baskets-per-restaurant", type=int, default=400)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="bitesync_combo_demo_") as tmp:
        db_path = _resolve_safe_db_path(args.db_path, Path(tmp))
        result = run_demo(
            db_path,
            seed=args.seed,
            baskets_per_rest=args.baskets_per_restaurant,
        )
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
