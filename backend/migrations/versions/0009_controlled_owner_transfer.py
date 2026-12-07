"""Add immutable audit history for controlled owner transfers.

Revision ID: 0009_controlled_owner_transfer
Revises: 0008_inventory_movement_actor_required
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009_controlled_owner_transfer"
down_revision: Union[str, None] = "0008_inventory_movement_actor_required"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TRIGGER_UPDATE_SQL = """CREATE TRIGGER trg_ownership_transfers_no_update
BEFORE UPDATE ON ownership_transfers
BEGIN
    SELECT RAISE(ABORT, 'ownership transfer records are immutable');
END"""

TRIGGER_DELETE_SQL = """CREATE TRIGGER trg_ownership_transfers_no_delete
BEFORE DELETE ON ownership_transfers
BEGIN
    SELECT RAISE(ABORT, 'ownership transfer records are immutable');
END"""


def upgrade() -> None:
    op.create_table(
        "ownership_transfers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("previous_owner_id", sa.Integer(), nullable=False),
        sa.Column("new_owner_id", sa.Integer(), nullable=False),
        sa.Column(
            "transferred_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["previous_owner_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["new_owner_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "previous_owner_id <> new_owner_id",
            name="ck_ownership_transfers_distinct_users",
        ),
    )
    op.create_index(
        "ix_ownership_transfers_previous_owner_id",
        "ownership_transfers",
        ["previous_owner_id"],
    )
    op.create_index(
        "ix_ownership_transfers_new_owner_id",
        "ownership_transfers",
        ["new_owner_id"],
    )
    op.create_index(
        "ix_ownership_transfers_transferred_at",
        "ownership_transfers",
        ["transferred_at"],
    )
    op.execute(TRIGGER_UPDATE_SQL)
    op.execute(TRIGGER_DELETE_SQL)


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0009 cannot be downgraded because doing so would delete "
        "ownership-transfer history. Use a reviewed forward migration."
    )
