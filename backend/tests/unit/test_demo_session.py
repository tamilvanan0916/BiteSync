"""Unit tests for DemoSessionService (digest-only, TTL, bounds, thread safety)."""

import threading
from datetime import UTC, datetime

import pytest

from app.core.errors import (
    DemoSessionExpiredError,
    DemoSessionLimitError,
    UnauthorizedError,
)
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import DEMO_TOKEN_KIND, MEMBER_TOKEN_KIND
from app.services.demo_session_service import MAX_EXPIRED_HASHES, DemoSessionService


def test_issue_stores_digest_only_and_verifies_token():
    service = DemoSessionService(ttl_seconds=120, max_active_sessions=10)
    issued = service.issue()

    assert len(issued.demo_token) >= 43
    assert issued.token_kind == DEMO_TOKEN_KIND
    assert service.active_count() == 1
    assert issued.demo_token not in service._active
    assert all(len(digest) == 64 for digest in service._active)

    verified = service.verify(issued.demo_token, expected_kind=DEMO_TOKEN_KIND)
    assert verified.token_kind == DEMO_TOKEN_KIND
    assert verified.expires_at == issued.expires_at


def test_verify_rejects_missing_unknown_and_wrong_kind():
    service = DemoSessionService()
    issued = service.issue()

    for bad_token in ("", "unknown-token", None, 123):
        with pytest.raises(UnauthorizedError):
            service.verify(bad_token)

    with pytest.raises(UnauthorizedError):
        service.verify(issued.demo_token, expected_kind=MEMBER_TOKEN_KIND)


def test_expiry_returns_distinct_error_and_reclaims_active_slot():
    mono = [100.0]
    wall = [datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)]
    service = DemoSessionService(
        ttl_seconds=60,
        max_active_sessions=1,
        monotonic_clock=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )

    first = service.issue()
    with pytest.raises(DemoSessionLimitError):
        service.issue()

    mono[0] += 60.0
    assert service.active_count() == 0
    assert service.expired_count() == 1

    with pytest.raises(DemoSessionExpiredError) as exc_info:
        service.verify(first.demo_token)
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "DEMO_SESSION_EXPIRED"

    with pytest.raises(UnauthorizedError) as unknown_exc:
        service.verify("never-issued-token")
    assert unknown_exc.value.status_code == 401
    assert unknown_exc.value.code == "UNAUTHORIZED"

    # Reclaimed slot allows a new session.
    second = service.issue()
    assert service.verify(second.demo_token).token_kind == DEMO_TOKEN_KIND


def test_bounded_expired_token_tracking():
    assert MAX_EXPIRED_HASHES == 500
    mono = [0.0]
    service = DemoSessionService(
        ttl_seconds=10,
        max_active_sessions=5,
        max_expired_hashes=3,
        monotonic_clock=lambda: mono[0],
    )

    tokens = []
    for _ in range(4):
        issued = service.issue()
        tokens.append(issued.demo_token)
        mono[0] += 10.0
        assert service.expired_count() <= 3

    assert service.expired_count() == 3
    # Oldest expired token was evicted and now returns generic UNAUTHORIZED.
    with pytest.raises(UnauthorizedError):
        service.verify(tokens[0])
    # Recent 3 expired tokens retain DEMO_SESSION_EXPIRED.
    for token in tokens[1:]:
        with pytest.raises(DemoSessionExpiredError):
            service.verify(token)


def test_concurrent_issue_enforces_cap_and_uniqueness():
    service = DemoSessionService(ttl_seconds=300, max_active_sessions=5)
    issued_tokens: list[str] = []
    limited_count = [0]
    lock = threading.Lock()
    barrier = threading.Barrier(12)

    def worker() -> None:
        barrier.wait(timeout=5)
        try:
            issued = service.issue()
            with lock:
                issued_tokens.append(issued.demo_token)
        except DemoSessionLimitError:
            with lock:
                limited_count[0] += 1

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()

    assert len(issued_tokens) == 5
    assert len(set(issued_tokens)) == 5
    assert limited_count[0] == 7
    assert service.active_count() == 5


def test_demo_session_rate_limit_integration():
    now = [10.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])
    service = DemoSessionService()

    for _ in range(10):
        allowed, _ = limiter.check("demo_session:global", limit=10, window_seconds=60.0)
        assert allowed is True
        service.issue()

    allowed, retry_after = limiter.check("demo_session:global", limit=10, window_seconds=60.0)
    assert allowed is False
    assert retry_after == 60
