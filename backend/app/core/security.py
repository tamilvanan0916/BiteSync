"""Token generation, hashing, and constant-time comparison helpers."""

import hashlib
import hmac
import secrets

DEMO_TOKEN_KIND = "demo"
MEMBER_TOKEN_KIND = "member"
TOKEN_BYTES = 32  # 256 bits of CSPRNG entropy.


def generate_token() -> str:
    """Generate a URL-safe random token with 256 bits of entropy."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """Return the lowercase SHA-256 hex digest of a non-empty string token."""
    if type(token) is not str or not token:
        raise ValueError("Token must be a non-empty string.")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token_digest(candidate_token: object, stored_digest: object) -> bool:
    """Verify a candidate token against a stored SHA-256 hex digest."""
    if type(candidate_token) is not str or not candidate_token:
        return False
    if type(stored_digest) is not str or len(stored_digest) != 64:
        return False
    return hmac.compare_digest(hash_token(candidate_token), stored_digest)


def verify_token_kind(actual_kind: object, expected_kind: object) -> bool:
    """Compare token kinds in constant time."""
    if type(actual_kind) is not str or type(expected_kind) is not str:
        return False
    return hmac.compare_digest(actual_kind, expected_kind)
