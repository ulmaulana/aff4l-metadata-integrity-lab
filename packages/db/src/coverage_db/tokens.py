"""Opaque random tokens and their stored form.

Session cookies, CSRF tokens and share links are 256-bit random tokens. Only
the SHA-256 of session and share tokens is stored, so a database dump cannot
be replayed as a cookie or a link. A plain hash is sufficient because the
tokens carry full entropy; passwords, which do not, are hashed with Argon2id
instead (coverage_db.credentials).
"""

import hashlib
import hmac
import secrets

TOKEN_BYTES = 32


def new_token() -> str:
    """A URL-safe random token with 256 bits of entropy."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """The stored form of a token: lowercase hex SHA-256 of its UTF-8 bytes."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_equal(first: str, second: str) -> bool:
    """Constant-time comparison of two token strings."""
    return hmac.compare_digest(first.encode("utf-8"), second.encode("utf-8"))
