"""Server-side authentication session model."""

from datetime import datetime
import re

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from backend.app.database import Base
from backend.app.models.user import User


_TOKEN_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class AuthSession(Base):
    """A revocable session row containing only a SHA-256 token digest."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        CheckConstraint(
            "length(token_hash) = 64 AND token_hash NOT GLOB '*[^0-9a-f]*'",
            name="ck_auth_sessions_token_hash_sha256_hex",
        ),
        Index("ix_auth_sessions_user_revoked", "user_id", "revoked_at"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")

    @validates("token_hash")
    def validate_token_hash(self, _key: str, value: str) -> str:
        if not isinstance(value, str) or _TOKEN_HASH_PATTERN.fullmatch(value) is None:
            raise ValueError("Session token_hash must be a lowercase SHA-256 hex digest.")
        return value

    def __repr__(self) -> str:
        return (
            f"<AuthSession id={self.id!r} user_id={self.user_id!r} "
            f"revoked={self.revoked_at is not None}>"
        )
