"""Integration tests for Stage 5C group creation, join, auth, rate limits, read, and leave."""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.deps import require_group_owner
from app.core.config import Settings
from app.core.errors import InternalServerError
from app.core.security import hash_token
from app.db.models import Campus, CartItem, FoodGroup, GroupMember, Restaurant
from app.db.seed import seed_simulated_catalog
from app.db.session import read_session, write_transaction
from app.main import create_app
from app.services.group_service import GroupService, VerifiedMember

TS = "2026-12-20T12:00:00Z"


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "groups_api" / "bitesync.db",
        swiggy_token_dir=None,
        max_group_size=10,
        shared_charge_simulated_paise=3000,
        solo_fee_assumed_paise=3000,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=50,
        rate_limit_health_per_min=60,
        rate_limit_demo_session_per_min=10,
        env_source="disabled",
        database_is_relative_to_backend=False,
    )


def _create_group(
    client: TestClient,
    *,
    display_name: str = "Alice",
    restaurant_id: str = "rest_sim_01",
    max_members: int | None = None,
    title: str = "Hostel Dinner",
):
    payload: dict[str, object] = {
        "campus_id": "campus_main_01",
        "restaurant_id": restaurant_id,
        "display_name": display_name,
        "title": title,
    }
    if max_members is not None:
        payload["max_members"] = max_members
    return client.post("/api/groups", json=payload)


def test_create_group_success_digest_only_and_validations(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)

        # Add a second campus + restaurant + closed restaurant for relationship validation.
        with write_transaction(sf) as session:
            session.add(
                Campus(id="campus_other", code="OTHER", name="Other Campus", city="Pune", created_at=TS)
            )
            session.flush()
            session.add(
                Restaurant(
                    id="rest_other_campus",
                    campus_id="campus_other",
                    external_provider_id="ext_other",
                    name="Other Rest",
                    availability_status="OPEN",
                    fetched_at=TS,
                )
            )
            session.add(
                Restaurant(
                    id="rest_closed",
                    campus_id="campus_main_01",
                    external_provider_id="ext_closed",
                    name="Closed Rest",
                    availability_status="CLOSED",
                    fetched_at=TS,
                )
            )

        resp = _create_group(client)
        assert resp.status_code == 201
        assert resp.headers.get("cache-control") == "no-store"
        assert resp.headers.get("x-content-type-options") == "nosniff"
        body = resp.json()
        assert body["status"] == "OPEN"
        assert body["is_owner"] is True
        assert body["join_order"] == 1
        assert len(body["join_code"]) == 8
        assert len(body["member_token"]) >= 43

        # Plaintext token must never be stored in SQLite; only SHA-256 digest.
        with read_session(sf) as session:
            member = session.get(GroupMember, body["member_id"])
            assert member.token_hash == hash_token(body["member_token"])
            assert member.token_hash != body["member_token"]

        # Mismatched campus/restaurant rejected.
        mismatch = _create_group(client, restaurant_id="rest_other_campus")
        assert mismatch.status_code == 422
        assert mismatch.json()["error"]["code"] == "VALIDATION_ERROR"

        # Closed restaurant rejected.
        closed = _create_group(client, restaurant_id="rest_closed")
        assert closed.status_code == 422
        assert closed.json()["error"]["code"] == "VALIDATION_ERROR"

        # Invalid max_members rejected.
        for bad_max in (0, 11, True):
            r_bad = client.post(
                "/api/groups",
                json={
                    "campus_id": "campus_main_01",
                    "restaurant_id": "rest_sim_01",
                    "display_name": "Alice",
                    "max_members": bad_max,
                },
            )
            assert r_bad.status_code == 422


def test_join_code_collision_retry_and_exhaustion(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)

        first = _create_group(client, display_name="Owner1")
        assert first.status_code == 201
        existing_code = first.json()["join_code"]

        # First candidate collides, second succeeds.
        codes = iter([existing_code, "ZZZZ2345"])
        svc_retry = GroupService(sf, join_code_generator=lambda: next(codes))
        created = svc_retry.create_group(
            campus_id="campus_main_01",
            restaurant_id="rest_sim_01",
            display_name="Owner2",
        )
        assert created.join_code == "ZZZZ2345"

        # Exhausting all retries raises InternalServerError cleanly.
        svc_fail = GroupService(sf, join_code_generator=lambda: existing_code)
        with pytest.raises(InternalServerError):
            svc_fail.create_group(
                campus_id="campus_main_01",
                restaurant_id="rest_sim_01",
                display_name="Owner3",
            )


def test_join_group_rules_concurrency_and_auth_checks(tmp_path):
    wall = [datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)]
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)
        app.state.group_service = GroupService(sf, wall_clock=lambda: wall[0])

        @app.get("/api/groups/{group_id}/_test-owner-only")
        def _owner_only(member: VerifiedMember = Depends(require_group_owner)):
            return {"owner": member.member_id}

        created = _create_group(client, display_name="Alice", max_members=4)
        assert created.status_code == 201
        g = created.json()
        other = _create_group(client, display_name="OtherOwner").json()
        demo_token = client.post("/api/demo-session").json()["demo_token"]

        # Duplicate active display name rejected (case-insensitive trimmed).
        dup = client.post(
            "/api/groups/join",
            json={"join_code": g["join_code"].lower(), "display_name": "  aLiCe  "},
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "DISPLAY_NAME_TAKEN"

        # Concurrent join race: 8 threads competing for 3 remaining slots.
        barrier = threading.Barrier(8)
        results: list[tuple[int, dict]] = []
        lock = threading.Lock()

        def worker(i: int) -> None:
            barrier.wait(timeout=5)
            try:
                res = app.state.group_service.join_group(
                    raw_join_code=g["join_code"],
                    display_name=f"Student{i}",
                    rate_limiter=app.state.rate_limiter,
                )
                with lock:
                    results.append((201, {"join_order": res.join_order, "hash": hash_token(res.member_token)}))
            except Exception as exc:
                with lock:
                    results.append((getattr(exc, "status_code", 500), {"code": getattr(exc, "code", "")}))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        successes = [r for r in results if r[0] == 201]
        full_errors = [r for r in results if r[0] == 409 and r[1]["code"] == "GROUP_FULL"]
        assert len(successes) == 3
        assert len(full_errors) == 5
        assert sorted(r[1]["join_order"] for r in successes) == [2, 3, 4]

        # Ensure failed display-name and group-full responses did NOT record per-code failures.
        fail_keys = [k for k in app.state.rate_limiter._buckets if k.startswith("group_join_fail:")]
        assert fail_keys == []

        # Pick one joined regular member token by issuing a fresh group for read/auth tests.
        g2 = _create_group(client, display_name="OwnerA", max_members=3).json()
        j2 = client.post(
            "/api/groups/join",
            json={"join_code": g2["join_code"], "display_name": "MemberB"},
        )
        assert j2.status_code == 201
        assert j2.headers.get("cache-control") == "no-store"
        m2 = j2.json()
        assert m2["is_owner"] is False
        assert m2["join_order"] == 2

        # Owner sees join_code; regular member does not; token_hash never serialized.
        owner_view = client.get(
            f"/api/groups/{g2['group_id']}",
            headers={"X-Member-Token": g2["member_token"]},
        )
        assert owner_view.status_code == 200
        assert owner_view.json()["join_code"] == g2["join_code"]
        assert "token_hash" not in owner_view.text

        member_view = client.get(
            f"/api/groups/{g2['group_id']}",
            headers={"X-Member-Token": m2["member_token"]},
        )
        assert member_view.status_code == 200
        assert member_view.json()["join_code"] is None
        assert member_view.json()["join_code_expires_at"] is None
        assert member_view.json()["member_count"] == 2
        assert "token_hash" not in member_view.text

        # Auth checks: missing, invalid, demo token, cross-group, owner-only.
        assert client.get(f"/api/groups/{g2['group_id']}").status_code == 401
        assert (
            client.get(
                f"/api/groups/{g2['group_id']}",
                headers={"X-Member-Token": "invalid_token_value_123456"},
            ).status_code
            == 401
        )
        assert (
            client.get(
                f"/api/groups/{g2['group_id']}",
                headers={"X-Demo-Token": demo_token},
            ).status_code
            == 401
        )
        assert (
            client.get(
                f"/api/groups/{g2['group_id']}",
                headers={"X-Member-Token": demo_token},
            ).status_code
            == 401
        )
        assert (
            client.get(
                f"/api/groups/{g2['group_id']}",
                headers={"X-Member-Token": other["member_token"]},
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/groups/{g2['group_id']}/_test-owner-only",
                headers={"X-Member-Token": m2["member_token"]},
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/groups/{g2['group_id']}/_test-owner-only",
                headers={"X-Member-Token": g2["member_token"]},
            ).status_code
            == 200
        )

        # Verify successful join did NOT record any per-code failure counter.
        assert not [k for k in app.state.rate_limiter._buckets if k.startswith("group_join_fail:")]

        # Simulate expiry (>24h) -> 401 UNAUTHORIZED (no MEMBER_TOKEN_EXPIRED).
        wall[0] = wall[0] + timedelta(hours=25)
        expired_resp = client.get(
            f"/api/groups/{g2['group_id']}",
            headers={"X-Member-Token": m2["member_token"]},
        )
        assert expired_resp.status_code == 401
        assert expired_resp.json()["error"]["code"] == "UNAUTHORIZED"

        # Expired group join returns generic 400 INVALID_JOIN_CODE.
        expired_join = client.post(
            "/api/groups/join",
            json={"join_code": g2["join_code"], "display_name": "LateUser"},
        )
        assert expired_join.status_code == 400
        assert expired_join.json()["error"]["code"] == "INVALID_JOIN_CODE"


def test_join_rate_limiting_and_hashed_keys(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)

        bad_code = "ZZZZ9999"
        for _ in range(10):
            resp = client.post(
                "/api/groups/join",
                json={"join_code": bad_code, "display_name": "Guesser"},
            )
            assert resp.status_code == 400
            assert resp.json()["error"]["code"] == "INVALID_JOIN_CODE"

        blocked = client.post(
            "/api/groups/join",
            json={"join_code": bad_code, "display_name": "Guesser"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMITED"
        assert int(blocked.headers["retry-after"]) >= 1
        assert all(bad_code not in key for key in app.state.rate_limiter._buckets)

        # Non-OPEN group join also returns INVALID_JOIN_CODE and counts as failure.
        g_closed = _create_group(client, display_name="OwnerC").json()
        with write_transaction(sf) as session:
            grp = session.get(FoodGroup, g_closed["group_id"])
            grp.status = "CLOSED"
            grp.closed_at = TS
        r_closed = client.post(
            "/api/groups/join",
            json={"join_code": g_closed["join_code"], "display_name": "Bob"},
        )
        assert r_closed.status_code == 400
        assert r_closed.json()["error"]["code"] == "INVALID_JOIN_CODE"

        # Global 30/min limit triggers after 30 total requests.
        app.state.rate_limiter._buckets.clear()
        for idx in range(30):
            r = client.post(
                "/api/groups/join",
                json={"join_code": f"CODE{idx:04d}", "display_name": "Spam"},
            )
            assert r.status_code == 400
        r_global = client.post(
            "/api/groups/join",
            json={"join_code": "WXYZ2345", "display_name": "Spam"},
        )
        assert r_global.status_code == 429
        assert int(r_global.headers["retry-after"]) >= 1


def test_leave_lifecycle_cart_cleanup_and_openapi_scope(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        sf = app.state.session_factory
        seed_simulated_catalog(sf)

        g = _create_group(client, display_name="Owner").json()
        m = client.post(
            "/api/groups/join",
            json={"join_code": g["join_code"], "display_name": "Member"},
        ).json()

        # Insert one cart row each to verify atomic cleanup on leave (no cart APIs in 5C).
        with write_transaction(sf) as session:
            session.add(
                CartItem(
                    id="ci_owner",
                    group_id=g["group_id"],
                    owner_member_id=g["member_id"],
                    menu_item_id="item_sim_0101",
                    swiggy_item_id="sim_item_0101",
                    name_snapshot="Veg Dum Biryani",
                    unit_price_paise=18900,
                    quantity=1,
                    price_fetched_at=TS,
                    added_at=TS,
                )
            )
            session.add(
                CartItem(
                    id="ci_member",
                    group_id=g["group_id"],
                    owner_member_id=m["member_id"],
                    menu_item_id="item_sim_0102",
                    swiggy_item_id="sim_item_0102",
                    name_snapshot="Chicken Dum Biryani",
                    unit_price_paise=22900,
                    quantity=1,
                    price_fetched_at=TS,
                    added_at=TS,
                )
            )

        # Owner cannot leave while another active member exists.
        owner_blocked = client.post(
            f"/api/groups/{g['group_id']}/leave",
            headers={"X-Member-Token": g["member_token"]},
        )
        assert owner_blocked.status_code == 409
        assert owner_blocked.json()["error"]["code"] == "OWNER_CANNOT_LEAVE"

        # Non-owner leaves -> own cart row removed, owner's row preserved, group OPEN.
        member_left = client.post(
            f"/api/groups/{g['group_id']}/leave",
            headers={"X-Member-Token": m["member_token"]},
        )
        assert member_left.status_code == 200
        assert member_left.json() == {"left": True, "group_status": "OPEN"}

        # Departed member token is immediately rejected.
        assert (
            client.get(
                f"/api/groups/{g['group_id']}",
                headers={"X-Member-Token": m["member_token"]},
            ).status_code
            == 401
        )
        with read_session(sf) as session:
            assert session.get(CartItem, "ci_member") is None
            assert session.get(CartItem, "ci_owner") is not None

        # Sole active owner leaving cancels the group and removes owner's cart row.
        owner_left = client.post(
            f"/api/groups/{g['group_id']}/leave",
            headers={"X-Member-Token": g["member_token"]},
        )
        assert owner_left.status_code == 200
        assert owner_left.json() == {"left": True, "group_status": "CANCELLED"}

        with read_session(sf) as session:
            grp = session.get(FoodGroup, g["group_id"])
            assert grp.status == "CANCELLED"
            assert grp.closed_at is not None
            assert session.execute(select(func.count(CartItem.id))).scalar_one() == 0

        # Terminal group rejects subsequent operations cleanly (token now LEFT -> 401).
        assert (
            client.post(
                f"/api/groups/{g['group_id']}/leave",
                headers={"X-Member-Token": g["member_token"]},
            ).status_code
            == 401
        )

        # Terminal group (CLOSED while member is still ACTIVE) rejects leave with 409 GROUP_NOT_OPEN.
        g_closed = _create_group(client, display_name="OwnerTerm").json()
        with write_transaction(sf) as session:
            grp_term = session.get(FoodGroup, g_closed["group_id"])
            grp_term.status = "CLOSED"
            grp_term.closed_at = TS
        leave_closed = client.post(
            f"/api/groups/{g_closed['group_id']}/leave",
            headers={"X-Member-Token": g_closed["member_token"]},
        )
        assert leave_closed.status_code == 409
        assert leave_closed.json()["error"]["code"] == "GROUP_NOT_OPEN"

        # Atomic rollback on leave: trigger fails UPDATE after DELETE FROM cart_items.
        g_rb = _create_group(client, display_name="OwnerRB").json()
        m_rb = client.post(
            "/api/groups/join",
            json={"join_code": g_rb["join_code"], "display_name": "MemberRB"},
        ).json()
        with write_transaction(sf) as session:
            session.add(
                CartItem(
                    id="ci_rb",
                    group_id=g_rb["group_id"],
                    owner_member_id=m_rb["member_id"],
                    menu_item_id="item_sim_0101",
                    swiggy_item_id="sim_item_0101",
                    name_snapshot="Veg Dum Biryani",
                    unit_price_paise=18900,
                    quantity=1,
                    price_fetched_at=TS,
                    added_at=TS,
                )
            )
            from sqlalchemy import text as sa_text

            session.execute(
                sa_text(
                    "CREATE TRIGGER abort_member_leave "
                    "BEFORE UPDATE OF status ON group_members "
                    f"WHEN NEW.id = '{m_rb['member_id']}' AND NEW.status = 'LEFT' "
                    "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
                )
            )
        member_obj = app.state.group_service.authenticate_member(
            m_rb["member_token"],
            group_id=g_rb["group_id"],
        )
        with pytest.raises(Exception):
            app.state.group_service.leave_group(g_rb["group_id"], member_obj)
        with read_session(sf) as session:
            assert session.get(CartItem, "ci_rb") is not None
            assert session.get(GroupMember, m_rb["member_id"]).status == "ACTIVE"

        # OpenAPI includes Stage 5C routes and excludes Stage 5D/public list routes.
        openapi_paths = client.get("/openapi.json").json()["paths"]
        assert "get" not in openapi_paths.get("/api/groups", {})
        assert "post" in openapi_paths["/api/groups"]
        assert "post" in openapi_paths["/api/groups/join"]
        assert "get" in openapi_paths["/api/groups/{group_id}"]
        assert "post" in openapi_paths["/api/groups/{group_id}/leave"]
        assert "post" in openapi_paths["/api/groups/{group_id}/items"]
        assert "delete" in openapi_paths["/api/groups/{group_id}/items/{item_id}"]
        assert "get" in openapi_paths["/api/groups/{group_id}/split"]
        assert "get" in openapi_paths["/api/groups/{group_id}/savings"]
        assert "post" in openapi_paths["/api/groups/{group_id}/finalize"]
