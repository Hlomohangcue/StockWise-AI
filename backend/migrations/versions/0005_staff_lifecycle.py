"""Add temporary-password state for staff account lifecycle.

Revision ID: 0005_staff_lifecycle
Revises: 0004_single_owner
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005_staff_lifecycle"
down_revision: Union[str, None] = "0004_single_owner"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            server_default=sa.text("'0'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0005 cannot be downgraded because removing temporary-password "
        "state could bypass a required credential change. Use a reviewed forward migration."
    )
