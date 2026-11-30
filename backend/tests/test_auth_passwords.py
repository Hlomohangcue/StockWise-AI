import hashlib
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.app.security.config import get_auth_settings
from backend.app.security.passwords import hash_password, verify_password
from backend.app.security.tokens import hash_session_token


@pytest.fixture(autouse=True)
def explicit_test_auth_environment(monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")


def test_auth_configuration_requires_explicit_supported_environment(monkeypatch):
    monkeypatch.delenv("STOCKWISE_AUTH_ENVIRONMENT", raising=False)
    with pytest.raises(ValidationError):
        get_auth_settings()

    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "staging")
    with pytest.raises(ValidationError):
        get_auth_settings()

    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "production")
    assert get_auth_settings().environment == "production"


def test_password_hash_is_argon2id_and_verifies_without_exposing_plaintext(caplog):
    password = "correct horse battery staple"
    password_hash = hash_password(password)

    assert password_hash.startswith("$argon2id$")
    assert password not in password_hash
    assert verify_password(password, password_hash) is True
    assert verify_password("incorrect horse battery staple", password_hash) is False
    assert password not in caplog.text
    assert password_hash not in caplog.text


@pytest.mark.parametrize("password", ["", "short-pass", "x" * 11, "x" * 129, None, 12345])
def test_password_hashing_rejects_invalid_input_and_never_truncates(password):
    with pytest.raises(ValueError, match="Password"):
        hash_password(password)


def test_password_policy_accepts_exact_minimum_and_maximum_lengths():
    minimum = "a" * 12
    maximum = "b" * 128
    minimum_hash = hash_password(minimum)
    maximum_hash = hash_password(maximum)

    assert verify_password(minimum, minimum_hash)
    assert verify_password(maximum, maximum_hash)
    assert not verify_password("a" * 11, minimum_hash)
    assert not verify_password("b" * 129, maximum_hash)


@pytest.mark.parametrize("password", [None, 12345, "short", "x" * 129])
def test_password_verification_safely_rejects_invalid_password_input(password):
    assert verify_password(password, "$argon2id$not-a-valid-hash") is False


def test_password_verification_safely_rejects_malformed_hash():
    assert verify_password("a valid password", "plaintext-password") is False
    assert verify_password("a valid password", "$argon2id$malformed") is False


def test_session_token_hash_is_one_way_sha256_hex_without_retaining_raw_token():
    token = "opaque-random-session-token"
    token_hash = hash_session_token(token)

    assert token_hash == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert len(token_hash) == 64
    assert token_hash != token
    with pytest.raises(ValueError, match="non-empty"):
        hash_session_token("")
    with pytest.raises(ValueError, match="non-empty"):
        hash_session_token(Decimal("1"))
