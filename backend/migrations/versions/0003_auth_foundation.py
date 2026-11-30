"""Add local authentication users and revocable session records.

Revision ID: 0003_auth_foundation
Revises: 0002_scaled_integer_values
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_auth_foundation"
down_revision: Union[str, None] = "0002_scaled_integer_values"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=320, collation="NOCASE"), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("'1'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint(
            "length(trim(email)) > 0 AND length(email) <= 320 AND "
            "email COLLATE BINARY = lower(trim(email)) COLLATE BINARY",
            name="ck_users_email_normalized",
        ),
        sa.CheckConstraint("role IN ('owner', 'staff')", name="ck_users_role_valid"),
        sa.CheckConstraint(
            "length(password_hash) BETWEEN 1 AND 255 "
            "AND password_hash GLOB '$argon2id$*'",
            name="ck_users_password_hash_argon2id",
        ),
        sa.CheckConstraint("is_active IN (0, 1)", name="ck_users_is_active_boolean"),
    )

    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "last_activity_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        sa.CheckConstraint(
            "length(token_hash) = 64 AND token_hash NOT GLOB '*[^0-9a-f]*'",
            name="ck_auth_sessions_token_hash_sha256_hex",
        ),
    )
    op.create_index(
        "ix_auth_sessions_user_revoked",
        "auth_sessions",
        ["user_id", "revoked_at"],
    )
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0003 cannot be downgraded because it would delete authentication "
        "identities and session records. Use a reviewed forward migration."
    )
