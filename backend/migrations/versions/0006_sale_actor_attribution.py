"""Add authenticated actors to sales and their generated ISSUE movements.

Revision ID: 0006_sale_actor_attribution
Revises: 0005_staff_lifecycle
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_sale_actor_attribution"
down_revision: Union[str, None] = "0005_staff_lifecycle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # SQLite cannot add foreign keys through ALTER TABLE. Recreate each table
    # with metadata-matching SQL and copy every existing row, leaving legacy
    # actor fields NULL. env.py disables foreign-key checks during migration
    # and verifies them after the revision completes.
    op.execute(
        """CREATE TABLE sales_actor_data AS
            SELECT id, NULL AS created_by_user_id, sold_at, reference,
                   total_amount_cents, created_at FROM sales"""
    )
    op.drop_table("sales")
    op.execute(
        """CREATE TABLE sales (
            id INTEGER NOT NULL,
            created_by_user_id INTEGER,
            sold_at DATETIME NOT NULL,
            reference VARCHAR(200),
            total_amount_cents INTEGER NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT ck_sales_total_amount_cents_range CHECK (typeof(total_amount_cents) = 'integer' AND total_amount_cents BETWEEN 0 AND 9223372036854775807),
            CONSTRAINT fk_sales_created_by_user_id_users FOREIGN KEY(created_by_user_id)
                REFERENCES users (id) ON DELETE RESTRICT,
            PRIMARY KEY (id)
        )"""
    )
    op.execute(
        """INSERT INTO sales
            (id, created_by_user_id, sold_at, reference, total_amount_cents, created_at)
            SELECT id, created_by_user_id, sold_at, reference, total_amount_cents, created_at
            FROM sales_actor_data"""
    )
    op.drop_table("sales_actor_data")

    op.execute(
        """CREATE TABLE stock_movements_actor_data AS
            SELECT id, NULL AS actor_user_id, product_id, movement_type, quantity_milli,
                   quantity_before_milli, quantity_after_milli, reason, reference, created_at
            FROM stock_movements"""
    )
    op.drop_table("stock_movements")
    op.execute(
        """CREATE TABLE stock_movements (
            id INTEGER NOT NULL,
            actor_user_id INTEGER,
            product_id INTEGER NOT NULL,
            movement_type VARCHAR(20) NOT NULL,
            quantity_milli INTEGER NOT NULL,
            quantity_before_milli INTEGER NOT NULL,
            quantity_after_milli INTEGER NOT NULL,
            reason VARCHAR(500),
            reference VARCHAR(200),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT ck_stock_movements_type_valid CHECK (movement_type IN ('RECEIVE', 'ISSUE', 'ADJUSTMENT')),
            CONSTRAINT ck_stock_movements_quantity_milli_range CHECK (typeof(quantity_milli) = 'integer' AND quantity_milli BETWEEN 1 AND 99999999999999),
            CONSTRAINT ck_stock_movements_before_milli_range CHECK (typeof(quantity_before_milli) = 'integer' AND quantity_before_milli BETWEEN 0 AND 99999999999999),
            CONSTRAINT ck_stock_movements_after_milli_range CHECK (typeof(quantity_after_milli) = 'integer' AND quantity_after_milli BETWEEN 0 AND 99999999999999),
            CONSTRAINT ck_stock_movements_receive_arithmetic CHECK (movement_type != 'RECEIVE' OR quantity_after_milli = quantity_before_milli + quantity_milli),
            CONSTRAINT ck_stock_movements_issue_arithmetic CHECK (movement_type != 'ISSUE' OR quantity_before_milli = quantity_after_milli + quantity_milli),
            CONSTRAINT ck_stock_movements_adjustment_arithmetic CHECK (movement_type != 'ADJUSTMENT' OR (quantity_before_milli != quantity_after_milli AND quantity_milli = abs(quantity_after_milli - quantity_before_milli))),
            CONSTRAINT ck_stock_movements_adjustment_reason_required CHECK (movement_type != 'ADJUSTMENT' OR (reason IS NOT NULL AND length(trim(reason)) > 0)),
            CONSTRAINT fk_stock_movements_actor_user_id_users FOREIGN KEY(actor_user_id)
                REFERENCES users (id) ON DELETE RESTRICT,
            FOREIGN KEY(product_id) REFERENCES products (id) ON DELETE RESTRICT,
            PRIMARY KEY (id)
        )"""
    )
    op.execute(
        """INSERT INTO stock_movements
            (id, actor_user_id, product_id, movement_type, quantity_milli,
             quantity_before_milli, quantity_after_milli, reason, reference, created_at)
            SELECT id, actor_user_id, product_id, movement_type, quantity_milli,
                   quantity_before_milli, quantity_after_milli, reason, reference, created_at
            FROM stock_movements_actor_data"""
    )
    op.drop_table("stock_movements_actor_data")

    op.create_index("ix_sales_sold_at_id", "sales", ["sold_at", "id"])
    op.create_index("ix_sales_created_by_user_id", "sales", ["created_by_user_id"])
    op.create_index("ix_stock_movements_created_at_id", "stock_movements", ["created_at", "id"])
    op.create_index("ix_stock_movements_product_id", "stock_movements", ["product_id"])
    op.create_index("ix_stock_movements_actor_user_id", "stock_movements", ["actor_user_id"])
    op.execute(
        """CREATE TRIGGER trg_sales_require_actor_before_insert
        BEFORE INSERT ON sales
        WHEN NEW.created_by_user_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'new sales require created_by_user_id');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sales_actor_immutable
        BEFORE UPDATE OF created_by_user_id ON sales
        WHEN NEW.created_by_user_id IS NOT OLD.created_by_user_id
        BEGIN
            SELECT RAISE(ABORT, 'sale actor is immutable');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_stock_movements_actor_immutable
        BEFORE UPDATE OF actor_user_id ON stock_movements
        WHEN NEW.actor_user_id IS NOT OLD.actor_user_id
        BEGIN
            SELECT RAISE(ABORT, 'movement actor is immutable');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sale_items_validate_actor_before_insert
        BEFORE INSERT ON sale_items
        WHEN NOT EXISTS (
            SELECT 1
            FROM sales AS s
            JOIN stock_movements AS m ON m.id = NEW.stock_movement_id
            WHERE s.id = NEW.sale_id
              AND s.created_by_user_id IS NOT NULL
              AND m.movement_type = 'ISSUE'
              AND m.actor_user_id IS NOT NULL
              AND m.actor_user_id = s.created_by_user_id
              AND m.product_id = NEW.product_id
              AND m.quantity_milli = NEW.quantity_milli
        )
        BEGIN
            SELECT RAISE(ABORT, 'sale item requires a matching attributed ISSUE');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sale_items_validate_actor_before_update
        BEFORE UPDATE OF sale_id, stock_movement_id, product_id, quantity_milli ON sale_items
        WHEN NOT EXISTS (
            SELECT 1
            FROM sales AS s
            JOIN stock_movements AS m ON m.id = NEW.stock_movement_id
            WHERE s.id = NEW.sale_id
              AND s.created_by_user_id IS NOT NULL
              AND m.movement_type = 'ISSUE'
              AND m.actor_user_id IS NOT NULL
              AND m.actor_user_id = s.created_by_user_id
              AND m.product_id = NEW.product_id
              AND m.quantity_milli = NEW.quantity_milli
        )
        BEGIN
            SELECT RAISE(ABORT, 'sale item association must retain a matching ISSUE');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sale_items_prevent_delete
        BEFORE DELETE ON sale_items
        BEGIN
            SELECT RAISE(ABORT, 'sale item associations are immutable');
        END"""
    )


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0006 cannot be downgraded because doing so would delete persisted "
        "sale and ISSUE actor attribution. Use a reviewed forward migration."
    )
