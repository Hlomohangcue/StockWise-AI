"""Hash-only persistence helper for opaque authentication tokens."""

import hashlib
import secrets


def generate_session_token() -> str:
    """Generate a URL-safe opaque token with 256 bits of entropy."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """Return a SHA-256 hex digest without retaining or logging the raw token."""
    if not isinstance(token, str) or not token:
        raise ValueError("Session token must be a non-empty string.")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
