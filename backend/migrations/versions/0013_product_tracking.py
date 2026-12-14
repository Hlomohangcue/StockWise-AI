"""Add product tracking activation columns and make threshold fields nullable.

Adds ``tracking_started_at`` and ``tracking_activated_by_user_id`` to the
products table and makes ``reorder_level``, ``safety_stock``, and
``lead_time_days`` nullable so that NULL can represent "not yet configured"
while an explicitly supplied zero remains valid.

The batch-alter table recreation in SQLite drops all triggers on the products
table, so this migration explicitly re-creates
``trg_products_unit_immutable_after_inventory_history`` after the alter.

Revision ID: 0013_product_tracking
Revises: 0012_sale_idempotency_validation
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0013_product_tracking"
down_revision: Union[str, None] = "0012_sale_idempotency_validation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Reproduced verbatim from migration 0007 so it is re-created identically.
_UNIT_IMMUTABILITY_TRIGGER = """CREATE TRIGGER trg_products_unit_immutable_after_inventory_history
BEFORE UPDATE OF unit ON products
WHEN NEW.unit IS NOT OLD.unit
  AND (
    EXISTS (SELECT 1 FROM inventory_balances WHERE product_id = OLD.id)
    OR EXISTS (SELECT 1 FROM stock_movements WHERE product_id = OLD.id)
  )
BEGIN
    SELECT RAISE(ABORT, 'product unit immutable after inventory history');
END"""


def upgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        # New tracking columns – nullable, no default.
        batch_op.add_column(
            sa.Column("tracking_started_at", sa.DateTime(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "tracking_activated_by_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="RESTRICT",
                              name="fk_products_tracking_activated_by_user_id_users"),
                nullable=True,
            )
        )
        # Make the three threshold columns nullable (remove NOT NULL).
        # Non-negative CHECK constraints are retained; SQLite evaluates
        # ``NULL >= 0`` as NULL, which does not violate a CHECK constraint.
        batch_op.alter_column("reorder_level", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("safety_stock", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("lead_time_days", existing_type=sa.Integer(), nullable=True)

    # The batch-alter drops and recreates the products table, which removes the
    # trigger installed by migration 0007.  Recreate it now.
    op.execute(_UNIT_IMMUTABILITY_TRIGGER)


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0013 cannot be downgraded.  Nullable threshold fields and "
        "tracking columns cannot be removed without data loss.  Use a reviewed "
        "forward migration."
    )
