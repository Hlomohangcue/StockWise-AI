"""Initial StockWise schema baseline matching the current MVP models.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sku", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=100), nullable=True),
        sa.Column("unit", sa.String(length=50), nullable=False),
        sa.Column("cost_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("selling_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reorder_level", sa.Integer(), nullable=False),
        sa.Column("safety_stock", sa.Integer(), nullable=False),
        sa.Column("lead_time_days", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("'1'"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sku", name="uq_products_sku"),
        sa.CheckConstraint("length(trim(sku)) > 0", name="ck_products_sku_nonempty"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_products_name_nonempty"),
        sa.CheckConstraint("length(trim(unit)) > 0", name="ck_products_unit_nonempty"),
        sa.CheckConstraint("cost_price >= 0", name="ck_products_cost_price_nonnegative"),
        sa.CheckConstraint("selling_price >= 0", name="ck_products_selling_price_nonnegative"),
        sa.CheckConstraint("reorder_level >= 0", name="ck_products_reorder_level_nonnegative"),
        sa.CheckConstraint("safety_stock >= 0", name="ck_products_safety_stock_nonnegative"),
        sa.CheckConstraint("lead_time_days >= 0", name="ck_products_lead_time_days_nonnegative"),
    )
    op.create_index("ix_products_name", "products", ["name"], unique=False)
    op.create_index("ix_products_category", "products", ["category"], unique=False)
    op.create_index("ix_products_is_active", "products", ["is_active"], unique=False)

    op.create_table(
        "inventory_balances",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("quantity_on_hand", sa.Numeric(precision=14, scale=3), server_default=sa.text("'0.000'"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", name="uq_inventory_balances_product_id"),
        sa.CheckConstraint("quantity_on_hand >= 0", name="ck_inventory_balances_quantity_nonnegative"),
    )

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("movement_type", sa.String(length=20), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("quantity_before", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("quantity_after", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("reference", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("movement_type IN ('RECEIVE', 'ISSUE', 'ADJUSTMENT')", name="ck_stock_movements_type_valid"),
        sa.CheckConstraint("quantity > 0", name="ck_stock_movements_quantity_positive"),
        sa.CheckConstraint("quantity_before >= 0", name="ck_stock_movements_before_nonnegative"),
        sa.CheckConstraint("quantity_after >= 0", name="ck_stock_movements_after_nonnegative"),
        sa.CheckConstraint("quantity = round(quantity, 3)", name="ck_stock_movements_quantity_scale"),
        sa.CheckConstraint("quantity_before = round(quantity_before, 3)", name="ck_stock_movements_before_scale"),
        sa.CheckConstraint("quantity_after = round(quantity_after, 3)", name="ck_stock_movements_after_scale"),
        sa.CheckConstraint(
            "movement_type != 'RECEIVE' OR round(quantity_after, 3) = round(quantity_before + quantity, 3)",
            name="ck_stock_movements_receive_arithmetic",
        ),
        sa.CheckConstraint(
            "movement_type != 'ISSUE' OR round(quantity_before, 3) = round(quantity_after + quantity, 3)",
            name="ck_stock_movements_issue_arithmetic",
        ),
        sa.CheckConstraint(
            "movement_type != 'ADJUSTMENT' OR (quantity_before != quantity_after AND round(quantity, 3) = round(abs(quantity_after - quantity_before), 3))",
            name="ck_stock_movements_adjustment_arithmetic",
        ),
        sa.CheckConstraint(
            "movement_type != 'ADJUSTMENT' OR (reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_stock_movements_adjustment_reason_required",
        ),
    )
    op.create_index("ix_stock_movements_product_id", "stock_movements", ["product_id"], unique=False)
    op.create_index("ix_stock_movements_created_at_id", "stock_movements", ["created_at", "id"], unique=False)

    op.create_table(
        "sales",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sold_at", sa.DateTime(), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=True),
        sa.Column("total_amount", sa.Numeric(precision=26, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("total_amount >= 0", name="ck_sales_total_nonnegative"),
        sa.CheckConstraint("total_amount = round(total_amount, 2)", name="ck_sales_total_scale"),
    )
    op.create_index("ix_sales_sold_at_id", "sales", ["sold_at", "id"], unique=False)

    op.create_table(
        "sale_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("stock_movement_id", sa.Integer(), nullable=False),
        sa.Column("product_sku", sa.String(length=100), nullable=False),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("line_total", sa.Numeric(precision=24, scale=2), nullable=False),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["stock_movement_id"], ["stock_movements.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_movement_id", name="uq_sale_items_stock_movement_id"),
        sa.CheckConstraint("quantity > 0", name="ck_sale_items_quantity_positive"),
        sa.CheckConstraint("quantity = round(quantity, 3)", name="ck_sale_items_quantity_scale"),
        sa.CheckConstraint("unit_price >= 0", name="ck_sale_items_unit_price_nonnegative"),
        sa.CheckConstraint("unit_price = round(unit_price, 2)", name="ck_sale_items_unit_price_scale"),
        sa.CheckConstraint("line_total >= 0", name="ck_sale_items_line_total_nonnegative"),
        sa.CheckConstraint("line_total = round(line_total, 2)", name="ck_sale_items_line_total_scale"),
        # SQLite ROUND is half-away-from-zero. The scale-checked nonnegative
        # quantity and price are on .001/.01 grids; this epsilon corrects the
        # binary-float representation of exact half-cent products and matches
        # the service's Decimal ROUND_HALF_UP rule without accepting adjacent
        # representable input-grid values.
        sa.CheckConstraint(
            "line_total = round(quantity * unit_price + 0.000000001, 2)",
            name="ck_sale_items_line_total_matches_quantity_price",
        ),
    )
    op.create_index("ix_sale_items_sale_id", "sale_items", ["sale_id"], unique=False)
    op.create_index("ix_sale_items_product_id", "sale_items", ["product_id"], unique=False)
    op.create_index("ix_sale_items_sale_id_id", "sale_items", ["sale_id", "id"], unique=False)


def downgrade() -> None:
    raise RuntimeError(
        "The initial schema has no safe downgrade target. Restore a verified backup "
        "or apply a reviewed forward migration; do not drop business tables."
    )
