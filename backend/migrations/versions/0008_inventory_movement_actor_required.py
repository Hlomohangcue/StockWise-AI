"""Require actors on newly inserted inventory movements.

Revision ID: 0008_inventory_movement_actor_required
Revises: 0007_product_unit_immutability
"""

from typing import Sequence, Union

from alembic import op


revision: str = "0008_inventory_movement_actor_required"
down_revision: Union[str, None] = "0007_product_unit_immutability"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TRIGGER_NAME = "trg_stock_movements_require_actor_before_insert"
TRIGGER_ERROR = "stock movement actor required"
TRIGGER_SQL = f"""CREATE TRIGGER {TRIGGER_NAME}
BEFORE INSERT ON stock_movements
WHEN NEW.actor_user_id IS NULL
BEGIN
    SELECT RAISE(ABORT, '{TRIGGER_ERROR}');
END"""


def upgrade() -> None:
    op.execute(TRIGGER_SQL)


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0008 cannot be downgraded because doing so would remove the "
        "required actor attribution for new inventory movements."
    )
