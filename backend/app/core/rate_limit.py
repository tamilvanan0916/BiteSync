"""Thread-safe in-memory sliding-window rate limiter.

Single-worker only: rate-limit state is stored in process memory and is
not shared across multiple worker processes.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window limiter with per-bucket TTL housekeeping.

    Note: max_keys triggers expiry pruning rather than evicting active keys,
    so active restrictions (such as join-code lockouts) are never dropped.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 1024,
    ) -> None:
        self._clock = clock
        self._max_keys = max(1, max_keys)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._windows: dict[str, float] = {}
        self._last_prune: float | None = None

    def _should_prune_locked(self, now: float, *, creating_new: bool) -> bool:
        if creating_new or len(self._buckets) >= self._max_keys:
            return True
        if len(self._windows) != len(self._buckets):
            return True
        if self._last_prune is None or now < self._last_prune:
            return True
        return (now - self._last_prune) >= 1.0

    def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float = 60.0,
    ) -> tuple[bool, int]:
        """Record an attempt for key and return (allowed, retry_after_seconds)."""
        if limit < 1 or window_seconds <= 0:
            raise ValueError("Rate limit and window_seconds must be positive.")

        now = self._clock()

        with self._lock:
            creating_new = key not in self._buckets
            if self._should_prune_locked(now, creating_new=creating_new):
                self._prune_expired(now)

            bucket = self._buckets.get(key)
            if bucket is None:
                self._windows.pop(key, None)
                bucket = deque()
                self._buckets[key] = bucket
                self._windows[key] = window_seconds
                effective_window = window_seconds
            else:
                stored_window = self._windows.get(key, window_seconds)
                effective_window = max(stored_window, window_seconds)
                self._windows[key] = effective_window

            cutoff = now - effective_window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) < limit:
                bucket.append(now)
                return True, 0

            retry_after = max(1, math.ceil((bucket[0] + effective_window) - now))
            return False, retry_after

    def is_blocked(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float = 60.0,
    ) -> tuple[bool, int]:
        """Inspect whether key has reached limit without recording an attempt."""
        if limit < 1 or window_seconds <= 0:
            raise ValueError("Rate limit and window_seconds must be positive.")

        now = self._clock()

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                self._windows.pop(key, None)
                return False, 0

            stored_window = self._windows.get(key, window_seconds)
            effective_window = max(stored_window, window_seconds)
            cutoff = now - effective_window

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if not bucket:
                self._buckets.pop(key, None)
                self._windows.pop(key, None)
                return False, 0

            if len(bucket) >= limit:
                retry_after = max(1, math.ceil((bucket[0] + effective_window) - now))
                return True, retry_after
            return False, 0

    def record_failure(
        self,
        key: str,
        *,
        window_seconds: float = 60.0,
    ) -> None:
        """Record a single failure timestamp for key."""
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")

        now = self._clock()

        with self._lock:
            creating_new = key not in self._buckets
            if self._should_prune_locked(now, creating_new=creating_new):
                self._prune_expired(now)

            bucket = self._buckets.get(key)
            if bucket is None:
                self._windows.pop(key, None)
                bucket = deque()
                self._buckets[key] = bucket
                self._windows[key] = window_seconds
                effective_window = window_seconds
            else:
                stored_window = self._windows.get(key, window_seconds)
                effective_window = max(stored_window, window_seconds)
                self._windows[key] = effective_window

            cutoff = now - effective_window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            bucket.append(now)

    def _prune_expired(self, now: float) -> None:
        stale_meta = [key for key in self._windows if key not in self._buckets]
        for key in stale_meta:
            del self._windows[key]

        expired_keys: list[str] = []
        for key, timestamps in self._buckets.items():
            if not timestamps:
                expired_keys.append(key)
                continue
            bucket_window = self._windows.get(key)
            if bucket_window is None:
                # Fail safe when metadata is inconsistent and timestamps exist.
                continue
            if timestamps[-1] <= now - bucket_window:
                expired_keys.append(key)

        for key in expired_keys:
            self._buckets.pop(key, None)
            self._windows.pop(key, None)
        self._last_prune = now
