"""Argon2id password hashing and verification."""

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.app.security.config import get_auth_settings


PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128


def _validate_password(password: object) -> str:
    if not isinstance(password, str):
        raise ValueError("Password must be a string.")
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError(
            f"Password must be between {PASSWORD_MIN_LENGTH} and "
            f"{PASSWORD_MAX_LENGTH} characters."
        )
    return password


def _password_hasher() -> PasswordHasher:
    # Loading the required explicit environment on use avoids imposing auth
    # configuration on unrelated API functionality before authentication ships.
    get_auth_settings()
    return PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    """Return an Argon2id PHC hash; never truncate or log the password."""
    return _password_hasher().hash(_validate_password(password))


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a password safely, returning False for invalid credentials."""
    if not isinstance(encoded_hash, str) or not encoded_hash.startswith("$argon2id$"):
        return False
    try:
        candidate = _validate_password(password)
    except ValueError:
        return False

    try:
        return _password_hasher().verify(encoded_hash, candidate)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
