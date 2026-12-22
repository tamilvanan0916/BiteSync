"""Stage 6I regression tests for per-bucket rate-limit window tracking and pruning."""

from collections import deque
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.routes import campuses as campuses_route
from app.api.routes import catalog as catalog_route
from app.core.config import (
    DEFAULT_RATE_LIMIT_DEMO_SESSION_PER_MIN,
    DEFAULT_RATE_LIMIT_HEALTH_PER_MIN,
    Settings,
)
from app.core.join_codes import hash_join_code
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.seed import seed_simulated_catalog
from app.main import create_app
from app.services.group_service import (
    CART_ITEM_ADD_RATE_LIMIT_PER_MIN,
    CART_ITEM_DELETE_RATE_LIMIT_PER_MIN,
    GROUP_CREATE_RATE_LIMIT_PER_MIN,
    GROUP_FINALIZE_RATE_LIMIT_PER_MIN,
    GROUP_LEAVE_RATE_LIMIT_PER_MIN,
    GROUP_READ_RATE_LIMIT_PER_MIN,
    GROUP_SAVINGS_RATE_LIMIT_PER_MIN,
    GROUP_SPLIT_RATE_LIMIT_PER_MIN,
    JOIN_CODE_FAIL_LIMIT,
    JOIN_CODE_FAIL_WINDOW_SECONDS,
    JOIN_GLOBAL_RATE_LIMIT_PER_MIN,
)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "stage6i" / "bitesync.db",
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


def test_cross_window_pruning_preserves_900s_join_lockouts_above_and_below_max_keys():
    now = [1000.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0], max_keys=1024)

    # 10 active 900s join-failure lockouts + 1020 60s buckets (> 1024 total).
    fail_keys = [f"group_join_fail:{hash_join_code(f'ABCD{i:04d}')}" for i in range(10)]
    short_keys = [f"group_read:tok_{i}" for i in range(1020)]

    for fk in fail_keys:
        for _ in range(JOIN_CODE_FAIL_LIMIT):
            limiter.record_failure(fk, window_seconds=JOIN_CODE_FAIL_WINDOW_SECONDS)
    for sk in short_keys:
        assert limiter.check(sk, limit=120, window_seconds=60.0) == (True, 0)

    assert len(limiter._buckets) == 1030

    # Advance 61s and trigger pruning from a 60s caller.
    now[0] += 61.0
    assert limiter.check("catalog:trigger_60", limit=60, window_seconds=60.0) == (True, 0)

    # Expired 60s buckets must be removed; all 900s lockouts must stay intact and blocked.
    for sk in short_keys:
        assert sk not in limiter._buckets
        assert sk not in limiter._windows
    for fk in fail_keys:
        assert fk in limiter._buckets
        assert limiter.is_blocked(fk, limit=JOIN_CODE_FAIL_LIMIT, window_seconds=900.0) == (
            True,
            839,
        )

    # Also verify expired 60s buckets are cleaned when total keys < 1024.
    small = SlidingWindowRateLimiter(clock=lambda: now[0], max_keys=1024)
    fk_small = f"group_join_fail:{hash_join_code('WXYZ2345')}"
    small.record_failure(fk_small, window_seconds=900.0)
    small.check("short_below_cap", limit=5, window_seconds=60.0)
    now[0] += 61.0
    small.check("another_below_cap", limit=5, window_seconds=60.0)
    assert "short_below_cap" not in small._buckets
    assert "short_below_cap" not in small._windows
    assert fk_small in small._buckets


def test_join_failure_900s_expiry_and_new_attempt():
    now = [200.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])
    key = f"group_join_fail:{hash_join_code('EFGH6789')}"

    for _ in range(JOIN_CODE_FAIL_LIMIT):
        limiter.record_failure(key, window_seconds=900.0)

    now[0] += 899.0
    assert limiter.is_blocked(key, limit=10, window_seconds=900.0) == (True, 1)

    now[0] += 1.0
    assert limiter.is_blocked(key, limit=10, window_seconds=900.0) == (False, 0)
    assert key not in limiter._buckets
    assert key not in limiter._windows

    limiter.record_failure(key, window_seconds=900.0)
    assert limiter.is_blocked(key, limit=10, window_seconds=900.0) == (False, 0)
    assert len(limiter._buckets[key]) == 1


def test_mixed_windows_never_shorten_retention_and_missing_meta_fails_safe():
    now = [500.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])

    limiter.check("w30", limit=2, window_seconds=30.0)
    limiter.check("w60", limit=2, window_seconds=60.0)
    limiter.check("w300", limit=2, window_seconds=300.0)
    limiter.record_failure("w900", window_seconds=900.0)

    # Calling the same key with a shorter window must not shorten its 900s retention.
    limiter.check("w900", limit=5, window_seconds=60.0)
    assert limiter._windows["w900"] == 900.0

    # Inject inconsistent metadata (present in _buckets with timestamps, absent from _windows).
    limiter._buckets["orphan_active"] = deque([now[0]])

    now[0] += 31.0
    limiter.check("p1", limit=5, window_seconds=30.0)
    assert "w30" not in limiter._buckets
    assert {"w60", "w300", "w900", "orphan_active"} <= set(limiter._buckets)

    now[0] += 30.0  # t + 61
    limiter.check("p2", limit=5, window_seconds=60.0)
    assert "w60" not in limiter._buckets
    assert {"w300", "w900", "orphan_active"} <= set(limiter._buckets)

    now[0] += 240.0  # t + 301
    limiter.check("p3", limit=5, window_seconds=30.0)
    assert "w300" not in limiter._buckets
    assert {"w900", "orphan_active"} <= set(limiter._buckets)

    now[0] += 600.0  # t + 901
    limiter.check("p4", limit=5, window_seconds=30.0)
    assert "w900" not in limiter._buckets
    assert "w900" not in limiter._windows
    assert "orphan_active" in limiter._buckets


def test_direct_buckets_clear_handles_stale_windows_safely():
    now = [100.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])

    limiter.record_failure("group_join_fail:abc", window_seconds=900.0)
    limiter.check("short", limit=2, window_seconds=60.0)
    assert len(limiter._windows) == 2

    limiter._buckets.clear()
    # Stale metadata must not crash is_blocked or preserve old longer windows on reuse.
    assert limiter.is_blocked("group_join_fail:abc", limit=1, window_seconds=900.0) == (False, 0)
    assert limiter.check("short", limit=2, window_seconds=60.0) == (True, 0)
    assert limiter._windows == {"short": 60.0}
    assert "group_join_fail:abc" not in limiter._windows


def test_existing_rate_limit_thresholds_preserved():
    assert DEFAULT_RATE_LIMIT_HEALTH_PER_MIN == 60
    assert DEFAULT_RATE_LIMIT_DEMO_SESSION_PER_MIN == 10
    assert GROUP_CREATE_RATE_LIMIT_PER_MIN == 10
    assert JOIN_GLOBAL_RATE_LIMIT_PER_MIN == 30
    assert JOIN_CODE_FAIL_LIMIT == 10
    assert JOIN_CODE_FAIL_WINDOW_SECONDS == 900.0
    assert campuses_route.CATALOG_DEMO_RATE_LIMIT_PER_MIN == 60
    assert catalog_route.CATALOG_DEMO_RATE_LIMIT_PER_MIN == 60
    assert GROUP_READ_RATE_LIMIT_PER_MIN == 120
    assert GROUP_LEAVE_RATE_LIMIT_PER_MIN == 30
    assert CART_ITEM_ADD_RATE_LIMIT_PER_MIN == 60
    assert CART_ITEM_DELETE_RATE_LIMIT_PER_MIN == 60
    assert GROUP_SPLIT_RATE_LIMIT_PER_MIN == 120
    assert GROUP_SAVINGS_RATE_LIMIT_PER_MIN == 120
    assert GROUP_FINALIZE_RATE_LIMIT_PER_MIN == 10


def test_api_429_envelope_retry_after_and_hashed_join_keys_preserved(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        seed_simulated_catalog(app.state.session_factory)

        # Valid group + successful join / duplicate name / full must not increment fail counter.
        created = client.post(
            "/api/groups",
            json={
                "campus_id": "campus_main_01",
                "restaurant_id": "rest_sim_01",
                "display_name": "Alice",
                "max_members": 2,
            },
        ).json()
        code = created["join_code"]
        assert (
            client.post("/api/groups/join", json={"join_code": code, "display_name": "alice"}).status_code
            == 409
        )
        assert (
            client.post("/api/groups/join", json={"join_code": code, "display_name": "Bob"}).status_code
            == 201
        )
        assert (
            client.post("/api/groups/join", json={"join_code": code, "display_name": "Charlie"}).status_code
            == 409
        )
        assert not [k for k in app.state.rate_limiter._buckets if k.startswith("group_join_fail:")]

        # 10 invalid attempts on one code -> 11th returns exact 429 envelope + Retry-After, no raw code stored.
        bad_code = "ZZZZ9999"
        for _ in range(10):
            r = client.post("/api/groups/join", json={"join_code": bad_code, "display_name": "Guess"})
            assert r.status_code == 400
        blocked = client.post("/api/groups/join", json={"join_code": bad_code, "display_name": "Guess"})
        assert blocked.status_code == 429
        assert blocked.json() == {
            "error": {
                "code": "RATE_LIMITED",
                "message": "Rate limit exceeded.",
            }
        }
        assert int(blocked.headers["retry-after"]) >= 1
        assert all(bad_code not in k for k in app.state.rate_limiter._buckets)
        assert all(bad_code not in k for k in app.state.rate_limiter._windows)
