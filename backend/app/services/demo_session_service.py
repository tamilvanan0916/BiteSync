"""In-memory hash-only demo-session service with bounded expiry tracking.

Single-worker only: session state lives in process memory and is never
persisted to SQLite or returned in logs. Plaintext tokens are returned once
on creation; only SHA-256 hex digests are stored.
"""

import hmac
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.errors import (
    DemoSessionExpiredError,
    DemoSessionLimitError,
    UnauthorizedError,
)
from app.core.security import (
    DEMO_TOKEN_KIND,
    generate_token,
    hash_token,
    verify_token_digest,
    verify_token_kind,
)

MAX_EXPIRED_HASHES = 500


@dataclass(frozen=True)
class _SessionRecord:
    token_hash: str
    token_kind: str
    expires_at_monotonic: float
    expires_at_utc: datetime


@dataclass(frozen=True)
class IssuedDemoSession:
    demo_token: str
    token_kind: str
    expires_at: datetime


@dataclass(frozen=True)
class VerifiedDemoSession:
    token_hash: str
    token_kind: str
    expires_at: datetime


def _default_wall_clock() -> datetime:
    return datetime.now(UTC)


class DemoSessionService:
    """Thread-safe demo-session store enforcing TTL, cap, and token kind."""

    def __init__(
        self,
        *,
        ttl_seconds: int = 7200,
        max_active_sessions: int = 50,
        max_expired_hashes: int = MAX_EXPIRED_HASHES,
        monotonic_clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = _default_wall_clock,
    ) -> None:
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive.")
        if max_active_sessions < 1:
            raise ValueError("max_active_sessions must be positive.")
        if max_expired_hashes < 1:
            raise ValueError("max_expired_hashes must be positive.")

        self._ttl_seconds = ttl_seconds
        self._max_active_sessions = max_active_sessions
        self._max_expired_hashes = max_expired_hashes
        self._monotonic_clock = monotonic_clock
        self._wall_clock = wall_clock
        self._lock = threading.Lock()
        self._active: dict[str, _SessionRecord] = {}
        self._expired: OrderedDict[str, float] = OrderedDict()

    def _sweep_expired_locked(self, now: float) -> None:
        expired_hashes = [
            digest
            for digest, record in self._active.items()
            if record.expires_at_monotonic <= now
        ]
        for digest in expired_hashes:
            self._active.pop(digest, None)
            self._expired[digest] = now
            self._expired.move_to_end(digest)
            while len(self._expired) > self._max_expired_hashes:
                self._expired.popitem(last=False)

    def issue(self) -> IssuedDemoSession:
        """Issue a new demo token if active session capacity allows."""
        now_mono = self._monotonic_clock()
        now_wall = self._wall_clock().astimezone(UTC)
        with self._lock:
            self._sweep_expired_locked(now_mono)
            if len(self._active) >= self._max_active_sessions:
                raise DemoSessionLimitError()

            token = generate_token()
            digest = hash_token(token)
            while digest in self._active or digest in self._expired:
                token = generate_token()
                digest = hash_token(token)

            expires_mono = now_mono + self._ttl_seconds
            expires_utc = now_wall + timedelta(seconds=self._ttl_seconds)
            self._active[digest] = _SessionRecord(
                token_hash=digest,
                token_kind=DEMO_TOKEN_KIND,
                expires_at_monotonic=expires_mono,
                expires_at_utc=expires_utc,
            )
            return IssuedDemoSession(
                demo_token=token,
                token_kind=DEMO_TOKEN_KIND,
                expires_at=expires_utc,
            )

    def verify(
        self,
        token: object,
        *,
        expected_kind: str = DEMO_TOKEN_KIND,
    ) -> VerifiedDemoSession:
        """Validate a demo token in constant time with distinct expiry errors."""
        if type(token) is not str or not token:
            raise UnauthorizedError()
        if not verify_token_kind(expected_kind, DEMO_TOKEN_KIND):
            raise UnauthorizedError()

        candidate_digest = hash_token(token)
        now_mono = self._monotonic_clock()

        with self._lock:
            self._sweep_expired_locked(now_mono)

            matched_record: _SessionRecord | None = None
            for stored_digest, record in self._active.items():
                if verify_token_digest(token, stored_digest):
                    matched_record = record

            if matched_record is not None:
                if not verify_token_kind(matched_record.token_kind, expected_kind):
                    raise UnauthorizedError()
                return VerifiedDemoSession(
                    token_hash=matched_record.token_hash,
                    token_kind=matched_record.token_kind,
                    expires_at=matched_record.expires_at_utc,
                )

            seen_expired = False
            for expired_digest in self._expired:
                if hmac.compare_digest(candidate_digest, expired_digest):
                    seen_expired = True

            if seen_expired:
                raise DemoSessionExpiredError()
            raise UnauthorizedError()

    def active_count(self) -> int:
        now_mono = self._monotonic_clock()
        with self._lock:
            self._sweep_expired_locked(now_mono)
            return len(self._active)

    def expired_count(self) -> int:
        now_mono = self._monotonic_clock()
        with self._lock:
            self._sweep_expired_locked(now_mono)
            return len(self._expired)
