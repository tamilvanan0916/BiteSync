"""Unit tests for join-code utilities and non-incrementing rate-limiter methods."""

from app.core.join_codes import (
    JOIN_CODE_ALPHABET,
    JOIN_CODE_LENGTH,
    generate_join_code,
    hash_join_code,
    is_valid_join_code,
    normalize_join_code,
)
from app.core.rate_limit import SlidingWindowRateLimiter


def test_join_code_generation_and_validation():
    for _ in range(50):
        code = generate_join_code()
        assert len(code) == JOIN_CODE_LENGTH == 8
        assert is_valid_join_code(code) is True
        for ambiguous in ("0", "O", "1", "I"):
            assert ambiguous not in JOIN_CODE_ALPHABET
            assert ambiguous not in code

    assert normalize_join_code("  abcd2345  ") == "ABCD2345"
    assert is_valid_join_code("SHORT") is False
    assert is_valid_join_code("ABCD01OI") is False
    assert is_valid_join_code("abcd2345") is False

    raw = "abcd2345"
    digest = hash_join_code(raw)
    assert len(digest) == 64
    assert digest == hash_join_code("ABCD2345")
    assert raw.upper() not in digest


def test_rate_limiter_is_blocked_and_record_failure_do_not_cross_contaminate():
    now = [100.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])
    raw_code = "WXYZ2345"
    key = f"group_join_fail:{hash_join_code(raw_code)}"

    # Peeking never increments failure count.
    for _ in range(5):
        assert limiter.is_blocked(key, limit=2, window_seconds=900.0) == (False, 0)
    assert key not in limiter._buckets

    limiter.record_failure(key, window_seconds=900.0)
    assert limiter.is_blocked(key, limit=2, window_seconds=900.0) == (False, 0)

    limiter.record_failure(key, window_seconds=900.0)
    blocked, retry_after = limiter.is_blocked(key, limit=2, window_seconds=900.0)
    assert blocked is True
    assert retry_after == 900
    assert all(raw_code not in k for k in limiter._buckets)

    now[0] += 900.0
    assert limiter.is_blocked(key, limit=2, window_seconds=900.0) == (False, 0)
    assert key not in limiter._buckets
