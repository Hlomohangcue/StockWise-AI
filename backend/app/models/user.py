"""Authentication user model."""

from datetime import datetime
from enum import Enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from backend.app.database import Base


class UserRole(str, Enum):
    OWNER = "owner"
    STAFF = "staff"


class User(Base):
    """A local account; password material is stored only as an Argon2id hash."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint(
            "length(trim(email)) > 0 AND length(email) <= 320 AND "
            "email COLLATE BINARY = lower(trim(email)) COLLATE BINARY",
            name="ck_users_email_normalized",
        ),
        CheckConstraint(
            "role IN ('owner', 'staff')",
            name="ck_users_role_valid",
        ),
        CheckConstraint(
            "length(password_hash) BETWEEN 1 AND 255 "
            "AND password_hash GLOB '$argon2id$*'",
            name="ck_users_password_hash_argon2id",
        ),
        CheckConstraint("is_active IN (0, 1)", name="ck_users_is_active_boolean"),
        Index(
            "uq_users_single_owner",
            "role",
            unique=True,
            sqlite_where=text("role = 'owner'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320, collation="NOCASE"), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    sessions: Mapped[list["AuthSession"]] = relationship(back_populates="user")

    @validates("email")
    def normalize_email(self, _key: str, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Email must be a string.")
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("Email must not be empty.")
        if len(normalized) > 320:
            raise ValueError("Email must not exceed 320 characters.")
        return normalized

    @validates("role")
    def validate_role(self, _key: str, value: str | UserRole) -> str:
        try:
            return UserRole(value).value
        except (TypeError, ValueError) as exc:
            raise ValueError("Role must be 'owner' or 'staff'.") from exc

    @validates("password_hash")
    def validate_password_hash(self, _key: str, value: str) -> str:
        if (
            not isinstance(value, str)
            or len(value) > 255
            or not value.startswith("$argon2id$")
        ):
            raise ValueError("Password must be stored as an Argon2id hash.")
        return value

    def __repr__(self) -> str:
        return f"<User id={self.id!r} role={self.role!r} is_active={self.is_active!r}>"
