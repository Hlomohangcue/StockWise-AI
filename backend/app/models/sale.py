"""Sales headers and immutable product lines."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base
from backend.app.money import MAX_INT64, MAX_PRICE_CENTS, MAX_QUANTITY_MILLI
from backend.app.scaled_types import MoneyCents, QuantityMilli


class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (
        CheckConstraint(
            f"typeof(total_amount_cents) = 'integer' AND total_amount_cents BETWEEN 0 AND {MAX_INT64}",
            name="ck_sales_total_amount_cents_range",
        ),
        Index("ix_sales_sold_at_id", "sold_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # SQLite stores UTC as a timezone-naive timestamp; service and schemas
    # normalize inputs to UTC and serialize responses with a UTC offset.
    sold_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    total_amount: Mapped[Decimal] = mapped_column("total_amount_cents", MoneyCents(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    items: Mapped[list["SaleItem"]] = relationship(
        back_populates="sale", order_by="SaleItem.id"
    )


class SaleItem(Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        UniqueConstraint("stock_movement_id", name="uq_sale_items_stock_movement_id"),
        CheckConstraint(
            f"typeof(quantity_milli) = 'integer' AND quantity_milli BETWEEN 1 AND {MAX_QUANTITY_MILLI}",
            name="ck_sale_items_quantity_milli_range",
        ),
        CheckConstraint(
            f"typeof(unit_price_cents) = 'integer' AND unit_price_cents BETWEEN 0 AND {MAX_PRICE_CENTS}",
            name="ck_sale_items_unit_price_cents_range",
        ),
        CheckConstraint(
            f"typeof(line_total_cents) = 'integer' AND line_total_cents BETWEEN 0 AND {MAX_INT64}",
            name="ck_sale_items_line_total_cents_range",
        ),
        CheckConstraint(
            # Split quantity_milli into quotient/remainder before multiplying.
            # The remainder product is bounded by 999 * MAX_PRICE_CENTS;
            # CASE checks the final range before evaluating quotient * price.
            f"CASE WHEN unit_price_cents = 0 THEN line_total_cents = 0 "
            f"WHEN quantity_milli / 1000 <= ({MAX_INT64} - "
            "((quantity_milli % 1000) * unit_price_cents + 500) / 1000) / unit_price_cents "
            "THEN line_total_cents = (quantity_milli / 1000) * unit_price_cents + "
            "((quantity_milli % 1000) * unit_price_cents + 500) / 1000 ELSE 0 END",
            name="ck_sale_items_line_total_matches_quantity_price",
        ),
        Index("ix_sale_items_sale_id_id", "sale_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(
        ForeignKey("sales.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    stock_movement_id: Mapped[int] = mapped_column(
        ForeignKey("stock_movements.id", ondelete="RESTRICT"), nullable=False
    )
    product_sku: Mapped[str] = mapped_column(String(100), nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[Decimal] = mapped_column("quantity_milli", QuantityMilli(), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column("unit_price_cents", MoneyCents(), nullable=False)
    line_total: Mapped[Decimal] = mapped_column("line_total_cents", MoneyCents(), nullable=False)

    sale: Mapped[Sale] = relationship(back_populates="items")
