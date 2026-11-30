"""Convert quantity and money columns to exact scaled integers.

Revision ID: 0002_scaled_integer_values
Revises: 0001_initial
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_scaled_integer_values"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MAX_INT64 = (1 << 63) - 1
MAX_PRICE_CENTS = 999_999_999_999
MAX_QUANTITY_MILLI = 99_999_999_999_999


def _scaled(value, scale: int, *, table: str, column: str, row_id: int) -> int:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{table}.{column} row {row_id} is null or invalid.")
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(f"{table}.{column} row {row_id} is not finite.")
        numerator, denominator = value.as_integer_ratio()
        scaled_numerator = numerator * (10**scale)
        if scaled_numerator % denominator:
            raise ValueError(
                f"{table}.{column} row {row_id} is an ambiguous SQLite REAL, not an exact scaled value."
            )
        result = scaled_numerator // denominator
        if result < 0 or result > MAX_INT64:
            raise ValueError(f"{table}.{column} row {row_id} is outside the signed 64-bit range.")
        return result
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{table}.{column} row {row_id} is not an exact decimal.") from exc
    if not amount.is_finite():
        raise ValueError(f"{table}.{column} row {row_id} is not finite.")
    with localcontext() as context:
        context.prec = max(100, len(amount.as_tuple().digits) + scale + 5)
        scaled = amount.scaleb(scale)
        integral = scaled.to_integral_value()
    if scaled != integral:
        raise ValueError(f"{table}.{column} row {row_id} has unsupported excess precision.")
    result = int(integral)
    if result < 0 or result > MAX_INT64:
        raise ValueError(f"{table}.{column} row {row_id} is outside the signed 64-bit range.")
    return result


def _line_cents(quantity_milli: int, price_cents: int, *, row_id: int) -> int:
    quotient, remainder = divmod(quantity_milli, 1000)
    remainder_cents = (remainder * price_cents + 500) // 1000
    if price_cents and quotient > (MAX_INT64 - remainder_cents) // price_cents:
        raise ValueError(f"sale_items row {row_id} line total exceeds signed 64-bit cents.")
    return quotient * price_cents + remainder_cents


def _snapshot(connection, table: str) -> list[dict]:
    return [dict(row) for row in connection.execute(sa.text(f'SELECT * FROM "{table}"')).mappings()]


def _datetime(value, *, table: str, column: str, row_id: int) -> datetime:
    try:
        return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{table}.{column} row {row_id} has an invalid timestamp.") from exc


def _new_table(table_name: str, *columns, constraints=(), metadata=None) -> sa.Table:
    return sa.Table(table_name, metadata or sa.MetaData(), *columns, *constraints)


def _replace_schema(connection, transformed: dict[str, list[dict]]) -> None:
    for name in ("sale_items", "stock_movements", "inventory_balances", "sales", "products"):
        op.drop_table(name)

    metadata = sa.MetaData()
    products = _new_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sku", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("category", sa.String(100)),
        sa.Column("unit", sa.String(50), nullable=False),
        sa.Column("cost_price_cents", sa.Integer(), nullable=False),
        sa.Column("selling_price_cents", sa.Integer(), nullable=False),
        sa.Column("reorder_level", sa.Integer(), nullable=False),
        sa.Column("safety_stock", sa.Integer(), nullable=False),
        sa.Column("lead_time_days", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("'1'"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        constraints=(
            sa.UniqueConstraint("sku", name="uq_products_sku"),
            sa.CheckConstraint("length(trim(sku)) > 0", name="ck_products_sku_nonempty"),
            sa.CheckConstraint("length(trim(name)) > 0", name="ck_products_name_nonempty"),
            sa.CheckConstraint("length(trim(unit)) > 0", name="ck_products_unit_nonempty"),
            sa.CheckConstraint(f"typeof(cost_price_cents) = 'integer' AND cost_price_cents BETWEEN 0 AND {MAX_PRICE_CENTS}", name="ck_products_cost_price_cents_range"),
            sa.CheckConstraint(f"typeof(selling_price_cents) = 'integer' AND selling_price_cents BETWEEN 0 AND {MAX_PRICE_CENTS}", name="ck_products_selling_price_cents_range"),
            sa.CheckConstraint("reorder_level >= 0", name="ck_products_reorder_level_nonnegative"),
            sa.CheckConstraint("safety_stock >= 0", name="ck_products_safety_stock_nonnegative"),
            sa.CheckConstraint("lead_time_days >= 0", name="ck_products_lead_time_days_nonnegative"),
        ),
        metadata=metadata,
    )
    balances = _new_table(
        "inventory_balances",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity_on_hand_milli", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        constraints=(
            sa.UniqueConstraint("product_id", name="uq_inventory_balances_product_id"),
            sa.CheckConstraint(f"typeof(quantity_on_hand_milli) = 'integer' AND quantity_on_hand_milli BETWEEN 0 AND {MAX_QUANTITY_MILLI}", name="ck_inventory_balances_quantity_milli_range"),
        ),
        metadata=metadata,
    )
    movements = _new_table(
        "stock_movements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("movement_type", sa.String(20), nullable=False),
        sa.Column("quantity_milli", sa.Integer(), nullable=False),
        sa.Column("quantity_before_milli", sa.Integer(), nullable=False),
        sa.Column("quantity_after_milli", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.Column("reference", sa.String(200)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        constraints=(
            sa.CheckConstraint("movement_type IN ('RECEIVE', 'ISSUE', 'ADJUSTMENT')", name="ck_stock_movements_type_valid"),
            sa.CheckConstraint(f"typeof(quantity_milli) = 'integer' AND quantity_milli BETWEEN 1 AND {MAX_QUANTITY_MILLI}", name="ck_stock_movements_quantity_milli_range"),
            sa.CheckConstraint(f"typeof(quantity_before_milli) = 'integer' AND quantity_before_milli BETWEEN 0 AND {MAX_QUANTITY_MILLI}", name="ck_stock_movements_before_milli_range"),
            sa.CheckConstraint(f"typeof(quantity_after_milli) = 'integer' AND quantity_after_milli BETWEEN 0 AND {MAX_QUANTITY_MILLI}", name="ck_stock_movements_after_milli_range"),
            sa.CheckConstraint("movement_type != 'RECEIVE' OR quantity_after_milli = quantity_before_milli + quantity_milli", name="ck_stock_movements_receive_arithmetic"),
            sa.CheckConstraint("movement_type != 'ISSUE' OR quantity_before_milli = quantity_after_milli + quantity_milli", name="ck_stock_movements_issue_arithmetic"),
            sa.CheckConstraint("movement_type != 'ADJUSTMENT' OR (quantity_before_milli != quantity_after_milli AND quantity_milli = abs(quantity_after_milli - quantity_before_milli))", name="ck_stock_movements_adjustment_arithmetic"),
            sa.CheckConstraint("movement_type != 'ADJUSTMENT' OR (reason IS NOT NULL AND length(trim(reason)) > 0)", name="ck_stock_movements_adjustment_reason_required"),
        ),
        metadata=metadata,
    )
    sales = _new_table(
        "sales",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sold_at", sa.DateTime(), nullable=False),
        sa.Column("reference", sa.String(200)),
        sa.Column("total_amount_cents", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        constraints=(sa.CheckConstraint(f"typeof(total_amount_cents) = 'integer' AND total_amount_cents BETWEEN 0 AND {MAX_INT64}", name="ck_sales_total_amount_cents_range"),),
        metadata=metadata,
    )
    line_check = (
        f"CASE WHEN unit_price_cents = 0 THEN line_total_cents = 0 "
        f"WHEN quantity_milli / 1000 <= ({MAX_INT64} - ((quantity_milli % 1000) * unit_price_cents + 500) / 1000) / unit_price_cents "
        "THEN line_total_cents = (quantity_milli / 1000) * unit_price_cents + ((quantity_milli % 1000) * unit_price_cents + 500) / 1000 ELSE 0 END"
    )
    sale_items = _new_table(
        "sale_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sale_id", sa.Integer(), sa.ForeignKey("sales.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("stock_movement_id", sa.Integer(), sa.ForeignKey("stock_movements.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_sku", sa.String(100), nullable=False),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("quantity_milli", sa.Integer(), nullable=False),
        sa.Column("unit_price_cents", sa.Integer(), nullable=False),
        sa.Column("line_total_cents", sa.Integer(), nullable=False),
        constraints=(
            sa.UniqueConstraint("stock_movement_id", name="uq_sale_items_stock_movement_id"),
            sa.CheckConstraint(f"typeof(quantity_milli) = 'integer' AND quantity_milli BETWEEN 1 AND {MAX_QUANTITY_MILLI}", name="ck_sale_items_quantity_milli_range"),
            sa.CheckConstraint(f"typeof(unit_price_cents) = 'integer' AND unit_price_cents BETWEEN 0 AND {MAX_PRICE_CENTS}", name="ck_sale_items_unit_price_cents_range"),
            sa.CheckConstraint(f"typeof(line_total_cents) = 'integer' AND line_total_cents BETWEEN 0 AND {MAX_INT64}", name="ck_sale_items_line_total_cents_range"),
            sa.CheckConstraint(line_check, name="ck_sale_items_line_total_matches_quantity_price"),
        ),
        metadata=metadata,
    )

    for table in (products, balances, movements, sales, sale_items):
        table.create(connection)

    for name, table, columns in (
        ("ix_products_name", "products", ["name"]),
        ("ix_products_category", "products", ["category"]),
        ("ix_products_is_active", "products", ["is_active"]),
        ("ix_stock_movements_product_id", "stock_movements", ["product_id"]),
        ("ix_stock_movements_created_at_id", "stock_movements", ["created_at", "id"]),
        ("ix_sales_sold_at_id", "sales", ["sold_at", "id"]),
        ("ix_sale_items_sale_id", "sale_items", ["sale_id"]),
        ("ix_sale_items_product_id", "sale_items", ["product_id"]),
        ("ix_sale_items_sale_id_id", "sale_items", ["sale_id", "id"]),
    ):
        op.create_index(name, table, columns)

    for table_name, values in transformed.items():
        if values:
            columns = list(values[0])
            names_sql = ", ".join(f'"{name}"' for name in columns)
            values_sql = ", ".join("?" for _ in columns)
            statement = f'INSERT INTO "{table_name}" ({names_sql}) VALUES ({values_sql})'
            parameters = [
                tuple(value.isoformat(sep=" ") if isinstance(value, datetime) else value for value in row.values())
                for row in values
            ]
            connection.exec_driver_sql(statement, parameters)


def _transform(rows: dict[str, list[dict]]) -> dict[str, list[dict]]:
    products: list[dict] = []
    for row in rows["products"]:
        cost_cents = _scaled(row["cost_price"], 2, table="products", column="cost_price", row_id=row["id"])
        selling_cents = _scaled(row["selling_price"], 2, table="products", column="selling_price", row_id=row["id"])
        if cost_cents > MAX_PRICE_CENTS or selling_cents > MAX_PRICE_CENTS:
            raise ValueError(f"products row {row['id']} exceeds the supported product price range.")
        products.append({
            "id": row["id"], "sku": row["sku"], "name": row["name"],
            "description": row["description"], "category": row["category"], "unit": row["unit"],
            "cost_price_cents": cost_cents,
            "selling_price_cents": selling_cents,
            "reorder_level": row["reorder_level"], "safety_stock": row["safety_stock"],
            "lead_time_days": row["lead_time_days"], "is_active": row["is_active"],
            "created_at": _datetime(row["created_at"], table="products", column="created_at", row_id=row["id"]),
            "updated_at": _datetime(row["updated_at"], table="products", column="updated_at", row_id=row["id"]),
        })

    balances = []
    for row in rows["inventory_balances"]:
        quantity = _scaled(row["quantity_on_hand"], 3, table="inventory_balances", column="quantity_on_hand", row_id=row["id"])
        if quantity > MAX_QUANTITY_MILLI:
            raise ValueError(f"inventory_balances row {row['id']} exceeds the supported quantity range.")
        balances.append({
            "id": row["id"], "product_id": row["product_id"], "quantity_on_hand_milli": quantity,
            "created_at": _datetime(row["created_at"], table="inventory_balances", column="created_at", row_id=row["id"]),
            "updated_at": _datetime(row["updated_at"], table="inventory_balances", column="updated_at", row_id=row["id"]),
        })
    movements = [
        {"id": row["id"], "product_id": row["product_id"], "movement_type": row["movement_type"],
         "quantity_milli": _scaled(row["quantity"], 3, table="stock_movements", column="quantity", row_id=row["id"]),
         "quantity_before_milli": _scaled(row["quantity_before"], 3, table="stock_movements", column="quantity_before", row_id=row["id"]),
         "quantity_after_milli": _scaled(row["quantity_after"], 3, table="stock_movements", column="quantity_after", row_id=row["id"]),
         "reason": row["reason"], "reference": row["reference"],
         "created_at": _datetime(row["created_at"], table="stock_movements", column="created_at", row_id=row["id"])}
        for row in rows["stock_movements"]
    ]
    movement_by_id = {movement["id"]: movement for movement in movements}
    for movement in movements:
        quantity = movement["quantity_milli"]
        before = movement["quantity_before_milli"]
        after = movement["quantity_after_milli"]
        if not (0 < quantity <= MAX_QUANTITY_MILLI and 0 <= before <= MAX_QUANTITY_MILLI and 0 <= after <= MAX_QUANTITY_MILLI):
            raise ValueError(f"stock_movements row {movement['id']} is outside supported quantity bounds.")
        kind = movement["movement_type"]
        valid = (
            (kind == "RECEIVE" and after == before + quantity)
            or (kind == "ISSUE" and before == after + quantity)
            or (kind == "ADJUSTMENT" and before != after and quantity == abs(after - before)
                and movement["reason"] is not None and movement["reason"].strip())
        )
        if not valid:
            raise ValueError(f"stock_movements row {movement['id']} violates exact movement arithmetic.")
    sales = [{
        "id": row["id"], "sold_at": _datetime(row["sold_at"], table="sales", column="sold_at", row_id=row["id"]), "reference": row["reference"],
        "total_amount_cents": _scaled(row["total_amount"], 2, table="sales", column="total_amount", row_id=row["id"]),
        "created_at": _datetime(row["created_at"], table="sales", column="created_at", row_id=row["id"]),
    } for row in rows["sales"]]
    sale_items = [
        {"id": row["id"], "sale_id": row["sale_id"], "product_id": row["product_id"],
         "stock_movement_id": row["stock_movement_id"], "product_sku": row["product_sku"],
         "product_name": row["product_name"],
         "quantity_milli": _scaled(row["quantity"], 3, table="sale_items", column="quantity", row_id=row["id"]),
         "unit_price_cents": _scaled(row["unit_price"], 2, table="sale_items", column="unit_price", row_id=row["id"]),
         "line_total_cents": _scaled(row["line_total"], 2, table="sale_items", column="line_total", row_id=row["id"])}
        for row in rows["sale_items"]
    ]

    items_by_sale: dict[int, list[dict]] = {}
    for item in sale_items:
        if item["quantity_milli"] > MAX_QUANTITY_MILLI or item["unit_price_cents"] > MAX_PRICE_CENTS:
            raise ValueError(f"sale_items row {item['id']} exceeds supported quantity or price bounds.")
        expected = _line_cents(item["quantity_milli"], item["unit_price_cents"], row_id=item["id"])
        if item["line_total_cents"] != expected:
            raise ValueError(f"sale_items row {item['id']} disagrees with exact half-up arithmetic.")
        movement = movement_by_id.get(item["stock_movement_id"])
        if (
            movement is None
            or movement["movement_type"] != "ISSUE"
            or movement["product_id"] != item["product_id"]
            or movement["quantity_milli"] != item["quantity_milli"]
        ):
            raise ValueError(f"sale_items row {item['id']} does not match its linked ISSUE movement.")
        items_by_sale.setdefault(item["sale_id"], []).append(item)
    for sale in sales:
        if sum(item["line_total_cents"] for item in items_by_sale.get(sale["id"], [])) != sale["total_amount_cents"]:
            raise ValueError(f"sales row {sale['id']} does not equal the sum of its rounded line totals.")

    return {
        "products": products,
        "inventory_balances": balances,
        "stock_movements": movements,
        "sales": sales,
        "sale_items": sale_items,
    }


def upgrade() -> None:
    connection = op.get_bind()
    rows = {name: _snapshot(connection, name) for name in ("products", "inventory_balances", "stock_movements", "sales", "sale_items")}
    transformed = _transform(rows)
    _replace_schema(connection, transformed)


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0002 cannot be downgraded without reintroducing inexact SQLite "
        "money arithmetic. Restore a verified backup or apply a reviewed forward migration."
    )
