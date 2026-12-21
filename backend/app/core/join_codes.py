"""Cryptographically secure 8-character join-code helpers."""

import hashlib
import secrets

JOIN_CODE_LENGTH = 8
# 32 unambiguous uppercase alphanumeric characters (excludes 0, O, 1, I).
JOIN_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_ALPHABET_SET = frozenset(JOIN_CODE_ALPHABET)


def generate_join_code() -> str:
    """Generate an 8-character CSPRNG join code from the unambiguous alphabet."""
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


def normalize_join_code(raw_code: str) -> str:
    """Strip surrounding whitespace and uppercase a join code candidate."""
    return raw_code.strip().upper()


def is_valid_join_code(code: str) -> bool:
    """Return True only if code matches exact length and allowed alphabet."""
    return len(code) == JOIN_CODE_LENGTH and all(ch in _ALPHABET_SET for ch in code)


def hash_join_code(raw_code: str) -> str:
    """Return SHA-256 hex digest of the normalized code for rate-limiter keys."""
    normalized = normalize_join_code(raw_code)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
