"""Integration tests for Stage 5D cart management, split, savings, and finalization."""

import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.core.config import Settings
from app.db.models import BillSplit, BillSplitLine, CartItem, FoodGroup, MenuItem
from app.db.seed import seed_simulated_catalog
from app.db.session import read_session, write_transaction
from app.main import create_app
from app.services.group_service import GroupService
from app.services.split_service import EMPTY_CART_REASON


def _make_settings(
    tmp_path: Path,
    *,
    shared_charge_paise: int = 3000,
    solo_fee_paise: int = 3000,
) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "stage5d" / "bitesync.db",
        swiggy_token_dir=None,
        max_group_size=10,
        shared_charge_simulated_paise=shared_charge_paise,
        solo_fee_assumed_paise=solo_fee_paise,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=50,
        rate_limit_health_per_min=60,
        rate_limit_demo_session_per_min=10,
        env_source="disabled",
        database_is_relative_to_backend=False,
    )


def _create_and_join(client: TestClient, *, members: tuple[str, ...] = ("Bob",)) -> tuple[dict, list[dict]]:
    owner = client.post(
        "/api/groups",
        json={
            "campus_id": "campus_main_01",
            "restaurant_id": "rest_sim_01",
            "display_name": "Alice",
            "title": "Stage 5D Dinner",
        },
    )
    assert owner.status_code == 201
    owner_data = owner.json()
    joined: list[dict] = []
    for name in members:
        resp = client.post(
            "/api/groups/join",
            json={"join_code": owner_data["join_code"], "display_name": name},
        )
        assert resp.status_code == 201
        joined.append(resp.json())
    return owner_data, joined


def test_cart_add_validation_merge_price_snapshot_and_ownership(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)
        owner, [bob] = _create_and_join(client, members=("Bob",))
        other_group, _ = _create_and_join(client, members=())
        demo_token = client.post("/api/demo-session").json()["demo_token"]
        gid = owner["group_id"]
        owner_hdr = {"X-Member-Token": owner["member_token"]}
        bob_hdr = {"X-Member-Token": bob["member_token"]}

        # Valid add uses server-side price, name, source, and timestamp.
        added = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 2},
        )
        assert added.status_code == 201
        body = added.json()
        assert body["merged"] is False
        item = body["item"]
        assert item["swiggy_item_id"] == "sim_item_0101"
        assert item["name_snapshot"] == "Veg Dum Biryani"
        assert item["unit_price_paise"] == 18900
        assert item["quantity"] == 2
        assert item["line_total_paise"] == 37800
        assert item["price_source"] == "simulated"
        original_price_ts = item["price_fetched_at"]

        # Mutate catalog price and name; merging must preserve the original cart snapshot.
        with write_transaction(sf) as session:
            mi = session.get(MenuItem, "item_sim_0101")
            mi.unit_price_paise = 25000
            mi.name = "Veg Dum Biryani (Updated)"
            mi.price_fetched_at = "2026-12-21T00:00:00Z"

        merged = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 3},
        )
        assert merged.status_code == 200
        merged_body = merged.json()
        assert merged_body["merged"] is True
        assert merged_body["item"]["id"] == item["id"]
        assert merged_body["item"]["quantity"] == 5
        assert merged_body["item"]["unit_price_paise"] == 18900
        assert merged_body["item"]["name_snapshot"] == "Veg Dum Biryani"
        assert merged_body["item"]["price_fetched_at"] == original_price_ts
        assert merged_body["item"]["line_total_paise"] == 94500

        # Merged quantity > 50 fails cleanly with no partial update.
        over_cap = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 46},
        )
        assert over_cap.status_code == 422
        assert over_cap.json()["error"]["code"] == "VALIDATION_ERROR"
        with read_session(sf) as session:
            assert session.get(CartItem, item["id"]).quantity == 5

        # Different member adding same item gets a separate cart row (and current catalog price).
        bob_add = client.post(
            f"/api/groups/{gid}/items",
            headers=bob_hdr,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},
        )
        assert bob_add.status_code == 201
        assert bob_add.json()["merged"] is False
        bob_item = bob_add.json()["item"]
        assert bob_item["id"] != item["id"]
        assert bob_item["owner_member_id"] == bob["member_id"]
        assert bob_item["unit_price_paise"] == 25000

        # Invalid item ID and item from another restaurant both return 422 ITEM_NOT_IN_RESTAURANT.
        missing_item = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "does_not_exist", "quantity": 1},
        )
        assert missing_item.status_code == 422
        assert missing_item.json()["error"]["code"] == "ITEM_NOT_IN_RESTAURANT"

        other_rest_item = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "sim_item_0201", "quantity": 1},
        )
        assert other_rest_item.status_code == 422
        assert other_rest_item.json()["error"]["code"] == "ITEM_NOT_IN_RESTAURANT"

        # Unavailable item returns 503 PRICE_UNAVAILABLE.
        with write_transaction(sf) as session:
            session.get(MenuItem, "item_sim_0103").is_available = 0
        unavail = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "sim_item_0103", "quantity": 1},
        )
        assert unavail.status_code == 503
        assert unavail.json()["error"]["code"] == "PRICE_UNAVAILABLE"

        # Invalid quantities rejected without echoing inputs.
        for bad_qty in (0, -1, 51, 1.5, True, "2"):
            r = client.post(
                f"/api/groups/{gid}/items",
                headers=owner_hdr,
                json={"swiggy_item_id": "sim_item_0102", "quantity": bad_qty},
            )
            assert r.status_code == 422
            assert r.json()["error"]["code"] == "VALIDATION_ERROR"

        # Extra fields (including client-supplied price/name) rejected.
        extra = client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={
                "swiggy_item_id": "sim_item_0102",
                "quantity": 1,
                "unit_price_paise": 1,
                "SECRET_EXTRA_FIELD": "bad",
            },
        )
        assert extra.status_code == 422
        assert extra.json()["error"]["code"] == "VALIDATION_ERROR"
        assert "SECRET_EXTRA_FIELD" not in extra.text

        # Cart retrieval auth & no token/hash exposure.
        detail_resp = client.get(f"/api/groups/{gid}", headers=bob_hdr)
        assert detail_resp.status_code == 200
        detail_items = detail_resp.json()["items"]
        assert len(detail_items) == 2
        assert "token_hash" not in detail_resp.text
        assert owner["member_token"] not in detail_resp.text
        assert bob["member_token"] not in detail_resp.text
        assert client.get(f"/api/groups/{gid}").status_code == 401
        assert client.get(f"/api/groups/{gid}", headers={"X-Member-Token": demo_token}).status_code == 401
        assert (
            client.get(
                f"/api/groups/{gid}",
                headers={"X-Member-Token": other_group["member_token"]},
            ).status_code
            == 403
        )

        # Ownership enforcement on delete (even group owner cannot delete Bob's item).
        owner_del_bob = client.delete(
            f"/api/groups/{gid}/items/{bob_item['id']}",
            headers=owner_hdr,
        )
        assert owner_del_bob.status_code == 403
        assert owner_del_bob.json()["error"]["code"] == "FORBIDDEN"

        bob_del_owner = client.delete(
            f"/api/groups/{gid}/items/{item['id']}",
            headers=bob_hdr,
        )
        assert bob_del_owner.status_code == 403
        assert bob_del_owner.json()["error"]["code"] == "FORBIDDEN"

        # Missing item in group returns 404.
        assert (
            client.delete(f"/api/groups/{gid}/items/ci_missing", headers=bob_hdr).status_code
            == 404
        )

        # Owner of item can delete own item.
        bob_del_own = client.delete(
            f"/api/groups/{gid}/items/{bob_item['id']}",
            headers=bob_hdr,
        )
        assert bob_del_own.status_code == 200
        assert bob_del_own.json() == {"deleted": True, "item_id": bob_item["id"]}
        assert len(client.get(f"/api/groups/{gid}", headers=owner_hdr).json()["items"]) == 1


def test_split_savings_labels_negative_savings_and_finalize_snapshot_immutability(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)
        owner, [bob, charlie] = _create_and_join(client, members=("Bob", "Charlie"))
        other_group, _ = _create_and_join(client, members=())
        demo_token = client.post("/api/demo-session").json()["demo_token"]
        gid = owner["group_id"]
        owner_hdr = {"X-Member-Token": owner["member_token"]}
        bob_hdr = {"X-Member-Token": bob["member_token"]}

        # Empty group cannot be finalized -> 409 GROUP_EMPTY, stays OPEN.
        empty_fin = client.post(f"/api/groups/{gid}/finalize", headers=owner_hdr)
        assert empty_fin.status_code == 409
        assert empty_fin.json()["error"]["code"] == "GROUP_EMPTY"
        with read_session(sf) as session:
            assert session.get(FoodGroup, gid).status == "OPEN"
            assert session.execute(select(func.count(BillSplit.id))).scalar_one() == 0

        # Alice & Bob add items; Charlie stays empty (Decision K).
        client.post(
            f"/api/groups/{gid}/items",
            headers=owner_hdr,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},  # 18900
        )
        bob_item = client.post(
            f"/api/groups/{gid}/items",
            headers=bob_hdr,
            json={"swiggy_item_id": "sim_item_0102", "quantity": 1},  # 22900
        ).json()["item"]

        # Auth checks for split & savings.
        for ep in ("split", "savings"):
            assert client.get(f"/api/groups/{gid}/{ep}").status_code == 401
            assert client.get(f"/api/groups/{gid}/{ep}", headers={"X-Member-Token": demo_token}).status_code == 401
            assert (
                client.get(
                    f"/api/groups/{gid}/{ep}",
                    headers={"X-Member-Token": other_group["member_token"]},
                ).status_code
                == 403
            )

        # Live OPEN split & savings preview.
        split_open = client.get(f"/api/groups/{gid}/split", headers=bob_hdr)
        assert split_open.status_code == 200
        s = split_open.json()
        assert s["group_status"] == "OPEN"
        assert s["snapshot"] is False
        assert s["computed_at"] is None
        assert s["shared_charge_paise"] == 3000
        assert s["shared_charge_label"] == "Simulated shared delivery charge – ₹30"
        assert s["solo_fee_assumed_paise"] == 3000
        assert s["solo_fee_label"] == "Assumed solo delivery fee – ₹30 (not a Swiggy quote)"
        assert s["estimated"] is True
        assert s["actual_savings_status"] == "not_available"
        assert s["actual_savings_label"] == "Actual savings unavailable"
        assert s["order_disclaimer"] == "Not a live Swiggy order"
        assert "discount" not in split_open.text.casefold()
        assert sum(m["payable_paise"] for m in s["members"]) == s["food_subtotal_paise"] + 3000

        charlie_line = next(m for m in s["members"] if m["member_id"] == charlie["member_id"])
        assert charlie_line["counted"] is False
        assert charlie_line["reason"] == EMPTY_CART_REASON
        assert charlie_line["food_subtotal_paise"] == 0
        assert charlie_line["allocated_shared_charge_paise"] == 0
        assert charlie_line["payable_paise"] == 0
        assert charlie_line["solo_baseline_paise"] == 0
        assert charlie_line["estimated_savings_paise"] == 0

        sav_open = client.get(f"/api/groups/{gid}/savings", headers=bob_hdr)
        assert sav_open.status_code == 200
        sav = sav_open.json()
        assert sav["estimated_label"] == "Estimated"
        assert sav["actual_savings_label"] == "Actual savings unavailable"
        assert sav["order_disclaimer"] == "Not a live Swiggy order"
        assert sav["total_estimated_savings_paise"] == s["total_estimated_savings_paise"]
        assert "discount" not in sav_open.text.casefold()

        # Non-owner cannot finalize; non-empty body rejected.
        assert (
            client.post(f"/api/groups/{gid}/finalize", headers=bob_hdr).status_code == 403
        )
        assert (
            client.post(
                f"/api/groups/{gid}/finalize",
                headers=owner_hdr,
                json={"force": True},
            ).status_code
            == 422
        )

        # Owner finalizes atomically -> CLOSED with persisted snapshot.
        fin = client.post(f"/api/groups/{gid}/finalize", headers=owner_hdr)
        assert fin.status_code == 200
        fb = fin.json()
        assert fb["status"] == "CLOSED"
        assert fb["closed_at"].endswith("Z")
        assert fb["split"]["snapshot"] is True
        assert fb["split"]["group_status"] == "CLOSED"
        assert fb["split"]["group_total_paise"] == s["group_total_paise"]

        # Verify persisted BillSplit and BillSplitLine rows directly in SQLite.
        with read_session(sf) as session:
            grp = session.get(FoodGroup, gid)
            assert grp.status == "CLOSED"
            assert grp.closed_at == fb["closed_at"]
            bs = session.get(BillSplit, fb["bill_split_id"])
            assert bs is not None
            assert bs.actual_savings_status == "not_available"
            lines = session.execute(
                select(BillSplitLine)
                .where(BillSplitLine.bill_split_id == bs.id)
                .order_by(BillSplitLine.join_order)
            ).scalars().all()
            assert len(lines) == 3
            assert lines[2].counted == 0
            assert lines[2].reason == EMPTY_CART_REASON

        # Re-finalizing CLOSED group returns 409 GROUP_NOT_OPEN.
        refin = client.post(f"/api/groups/{gid}/finalize", headers=owner_hdr)
        assert refin.status_code == 409
        assert refin.json()["error"]["code"] == "GROUP_NOT_OPEN"

        # Cart mutations on CLOSED group return 409 GROUP_NOT_OPEN.
        assert (
            client.post(
                f"/api/groups/{gid}/items",
                headers=owner_hdr,
                json={"swiggy_item_id": "sim_item_0105", "quantity": 1},
            ).status_code
            == 409
        )
        assert (
            client.delete(
                f"/api/groups/{gid}/items/{bob_item['id']}",
                headers=bob_hdr,
            ).status_code
            == 409
        )

        # Mutate catalog price AND cart_item price after finalization; snapshot must stay unchanged.
        with write_transaction(sf) as session:
            session.get(MenuItem, "item_sim_0101").unit_price_paise = 99999
            session.get(CartItem, bob_item["id"]).unit_price_paise = 88888

        after_split = client.get(f"/api/groups/{gid}/split", headers=bob_hdr).json()
        assert after_split == fb["split"]
        after_savings = client.get(f"/api/groups/{gid}/savings", headers=bob_hdr).json()
        assert after_savings["snapshot"] is True
        assert after_savings["group_total_paise"] == s["group_total_paise"]

    # Separate app with higher simulated shared charge to verify negative estimated savings via API.
    neg_app = create_app(
        _make_settings(tmp_path / "neg", shared_charge_paise=4500, solo_fee_paise=3000)
    )
    with TestClient(neg_app) as client:
        seed_simulated_catalog(neg_app.state.session_factory)
        owner, _ = _create_and_join(client, members=())
        hdr = {"X-Member-Token": owner["member_token"]}
        client.post(
            f"/api/groups/{owner['group_id']}/items",
            headers=hdr,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},
        )
        neg_sav = client.get(f"/api/groups/{owner['group_id']}/savings", headers=hdr).json()
        assert neg_sav["total_estimated_savings_paise"] == -1500
        assert neg_sav["members"][0]["estimated_savings_paise"] == -1500
        assert neg_sav["estimated"] is True
        assert neg_sav["actual_savings_status"] == "not_available"


def test_finalize_cancelled_group_and_atomic_rollback(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)

        # CANCELLED group with active owner token rejects add/delete/split/savings/finalize with 409.
        g_cancel, _ = _create_and_join(client, members=())
        hdr_cancel = {"X-Member-Token": g_cancel["member_token"]}
        ci = client.post(
            f"/api/groups/{g_cancel['group_id']}/items",
            headers=hdr_cancel,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},
        ).json()["item"]
        with write_transaction(sf) as session:
            grp = session.get(FoodGroup, g_cancel["group_id"])
            grp.status = "CANCELLED"
            grp.closed_at = "2026-12-20T12:00:00Z"

        for resp in (
            client.post(
                f"/api/groups/{g_cancel['group_id']}/items",
                headers=hdr_cancel,
                json={"swiggy_item_id": "sim_item_0102", "quantity": 1},
            ),
            client.delete(
                f"/api/groups/{g_cancel['group_id']}/items/{ci['id']}",
                headers=hdr_cancel,
            ),
            client.get(f"/api/groups/{g_cancel['group_id']}/split", headers=hdr_cancel),
            client.get(f"/api/groups/{g_cancel['group_id']}/savings", headers=hdr_cancel),
            client.post(f"/api/groups/{g_cancel['group_id']}/finalize", headers=hdr_cancel),
        ):
            assert resp.status_code == 409
            assert resp.json()["error"]["code"] == "GROUP_NOT_OPEN"

        # Atomic rollback 1: trigger aborts bill_split_lines insert.
        g_rb1, _ = _create_and_join(client, members=())
        hdr_rb1 = {"X-Member-Token": g_rb1["member_token"]}
        client.post(
            f"/api/groups/{g_rb1['group_id']}/items",
            headers=hdr_rb1,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},
        )
        with write_transaction(sf) as session:
            session.execute(
                text(
                    "CREATE TRIGGER abort_bsl_insert "
                    "BEFORE INSERT ON bill_split_lines "
                    f"WHEN NEW.member_id = '{g_rb1['member_id']}' "
                    "BEGIN SELECT RAISE(ABORT, 'simulated line failure'); END"
                )
            )
        owner_obj1 = app.state.group_service.authenticate_member(
            g_rb1["member_token"], group_id=g_rb1["group_id"], require_owner=True
        )
        with pytest.raises(Exception):
            app.state.group_service.finalize_group(g_rb1["group_id"], owner_obj1)
        with read_session(sf) as session:
            grp = session.get(FoodGroup, g_rb1["group_id"])
            assert grp.status == "OPEN"
            assert grp.closed_at is None
            assert session.execute(select(func.count(BillSplit.id))).scalar_one() == 0
            assert session.execute(select(func.count(BillSplitLine.id))).scalar_one() == 0

        # Atomic rollback 2: trigger aborts food_groups status update after snapshot rows flushed.
        g_rb2, _ = _create_and_join(client, members=())
        hdr_rb2 = {"X-Member-Token": g_rb2["member_token"]}
        client.post(
            f"/api/groups/{g_rb2['group_id']}/items",
            headers=hdr_rb2,
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},
        )
        with write_transaction(sf) as session:
            session.execute(
                text(
                    "CREATE TRIGGER abort_group_close "
                    "BEFORE UPDATE OF status ON food_groups "
                    f"WHEN NEW.id = '{g_rb2['group_id']}' AND NEW.status = 'CLOSED' "
                    "BEGIN SELECT RAISE(ABORT, 'simulated close failure'); END"
                )
            )
        owner_obj2 = app.state.group_service.authenticate_member(
            g_rb2["member_token"], group_id=g_rb2["group_id"], require_owner=True
        )
        with pytest.raises(Exception):
            app.state.group_service.finalize_group(g_rb2["group_id"], owner_obj2)
        with read_session(sf) as session:
            grp = session.get(FoodGroup, g_rb2["group_id"])
            assert grp.status == "OPEN"
            assert grp.closed_at is None
            assert session.execute(select(func.count(BillSplit.id))).scalar_one() == 0
            assert session.execute(select(func.count(BillSplitLine.id))).scalar_one() == 0


def test_concurrent_merge_concurrent_finalize_rate_limits_and_openapi(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)
        svc = GroupService(sf, wall_clock=lambda: datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC))
        app.state.group_service = svc

        owner, _ = _create_and_join(client, members=())
        gid = owner["group_id"]
        owner_member = svc.authenticate_member(
            owner["member_token"], group_id=gid, require_owner=True
        )

        # Concurrent merge: 6 threads each add qty 10 -> exactly 5 succeed (total 50), 1 gets 422.
        barrier = threading.Barrier(6)
        merge_results: list[int] = []
        lock = threading.Lock()

        def merge_worker() -> None:
            barrier.wait(timeout=5)
            try:
                svc.add_cart_item(
                    gid,
                    owner_member,
                    swiggy_item_id="sim_item_0101",
                    quantity=10,
                )
                with lock:
                    merge_results.append(200)
            except Exception as exc:
                with lock:
                    merge_results.append(getattr(exc, "status_code", 500))

        threads = [threading.Thread(target=merge_worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        assert merge_results.count(200) == 5
        assert merge_results.count(422) == 1
        with read_session(sf) as session:
            items = session.execute(select(CartItem).where(CartItem.group_id == gid)).scalars().all()
            assert len(items) == 1
            assert items[0].quantity == 50

        # Concurrent finalize: 5 threads race to finalize -> 1 succeeds, 4 get 409 GROUP_NOT_OPEN.
        fin_barrier = threading.Barrier(5)
        fin_results: list[tuple[int, str]] = []

        def fin_worker() -> None:
            fin_barrier.wait(timeout=5)
            try:
                svc.finalize_group(gid, owner_member)
                with lock:
                    fin_results.append((200, "OK"))
            except Exception as exc:
                with lock:
                    fin_results.append((getattr(exc, "status_code", 500), getattr(exc, "code", "")))

        fin_threads = [threading.Thread(target=fin_worker) for _ in range(5)]
        for t in fin_threads:
            t.start()
        for t in fin_threads:
            t.join(timeout=10)

        assert fin_results.count((200, "OK")) == 1
        assert fin_results.count((409, "GROUP_NOT_OPEN")) == 4
        with read_session(sf) as session:
            assert session.execute(select(func.count(BillSplit.id))).scalar_one() == 1

        # Rate limits on cart add (60/m) and finalize (10/m).
        g_rl, _ = _create_and_join(client, members=())
        hdr_rl = {"X-Member-Token": g_rl["member_token"]}
        app.state.rate_limiter._buckets.clear()
        for _ in range(60):
            r = client.post(
                f"/api/groups/{g_rl['group_id']}/items",
                headers=hdr_rl,
                json={"swiggy_item_id": "does_not_exist", "quantity": 1},
            )
            assert r.status_code == 422
        r_add_429 = client.post(
            f"/api/groups/{g_rl['group_id']}/items",
            headers=hdr_rl,
            json={"swiggy_item_id": "does_not_exist", "quantity": 1},
        )
        assert r_add_429.status_code == 429
        assert r_add_429.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r_add_429.headers["retry-after"]) >= 1

        for _ in range(10):
            r = client.post(f"/api/groups/{g_rl['group_id']}/finalize", headers=hdr_rl)
            assert r.status_code == 409
        r_fin_429 = client.post(f"/api/groups/{g_rl['group_id']}/finalize", headers=hdr_rl)
        assert r_fin_429.status_code == 429
        assert r_fin_429.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r_fin_429.headers["retry-after"]) >= 1

        # OpenAPI contains all Stage 5D routes and still excludes public GET /api/groups.
        paths = client.get("/openapi.json").json()["paths"]
        assert "get" not in paths.get("/api/groups", {})
        assert "post" in paths["/api/groups/{group_id}/items"]
        assert "delete" in paths["/api/groups/{group_id}/items/{item_id}"]
        assert "get" in paths["/api/groups/{group_id}/split"]
        assert "get" in paths["/api/groups/{group_id}/savings"]
        assert "post" in paths["/api/groups/{group_id}/finalize"]
