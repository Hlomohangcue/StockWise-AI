"""Enforce at most one owner account per installation.

Revision ID: 0004_single_owner
Revises: 0003_auth_foundation
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_single_owner"
down_revision: Union[str, None] = "0003_auth_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "uq_users_single_owner",
        "users",
        ["role"],
        unique=True,
        sqlite_where=sa.text("role = 'owner'"),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0004 cannot be downgraded because that would remove the "
        "database-enforced one-owner invariant."
    )
