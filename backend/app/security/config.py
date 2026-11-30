"""Explicit authentication environment configuration."""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AuthSettings(BaseSettings):
    """Settings required before password security operations are used.

    The environment must be explicitly selected with
    ``STOCKWISE_AUTH_ENVIRONMENT``. This foundation needs no application
    secret: Argon2id salts password hashes, and opaque session tokens are
    stored only as one-way SHA-256 digests.
    """

    model_config = SettingsConfigDict(env_prefix="STOCKWISE_AUTH_", extra="ignore")

    environment: Literal["development", "test", "production"] = Field()
    allowed_origins: str = Field(default="")
    session_cookie_name: str = Field(
        default="stockwise_session", pattern=r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}$"
    )

    @property
    def trusted_origins(self) -> frozenset[str]:
        return frozenset(
            origin.strip().rstrip("/")
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        )

    @property
    def secure_cookies(self) -> bool:
        return self.environment == "production"


def get_auth_settings() -> AuthSettings:
    """Load auth settings at use time so missing configuration fails safely."""
    return AuthSettings()
