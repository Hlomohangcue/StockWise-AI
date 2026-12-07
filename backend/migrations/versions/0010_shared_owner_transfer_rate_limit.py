"""Add shared ownership-transfer reauthentication attempt records.

Revision ID: 0010_shared_owner_transfer_rate_limit
Revises: 0009_controlled_owner_transfer
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_shared_owner_transfer_rate_limit"
down_revision: Union[str, None] = "0009_controlled_owner_transfer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ownership_transfer_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), nullable=False),
        sa.Column("peer_hash", sa.String(length=64), nullable=False),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ownership_transfer_attempts_owner_time",
        "ownership_transfer_attempts",
        ["owner_user_id", "attempted_at"],
    )
    op.create_index(
        "ix_ownership_transfer_attempts_peer_time",
        "ownership_transfer_attempts",
        ["peer_hash", "attempted_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0010 cannot be downgraded. Use a reviewed forward migration."
    )
