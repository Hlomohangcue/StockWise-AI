"""Prevent changing product units after inventory history exists.

Revision ID: 0007_product_unit_immutability
Revises: 0006_sale_actor_attribution
"""

from typing import Sequence, Union

from alembic import op


revision: str = "0007_product_unit_immutability"
down_revision: Union[str, None] = "0006_sale_actor_attribution"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TRIGGER_NAME = "trg_products_unit_immutable_after_inventory_history"
TRIGGER_SQL = f"""CREATE TRIGGER {TRIGGER_NAME}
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
    op.execute(TRIGGER_SQL)


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0007 cannot be downgraded because doing so would remove product "
        "unit immutability. Use a reviewed forward migration."
    )
