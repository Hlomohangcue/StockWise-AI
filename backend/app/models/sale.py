"""Sales headers and immutable product lines."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DDL,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    event,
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
        CheckConstraint(
            "(idempotency_key IS NULL AND idempotency_fingerprint IS NULL) "
            "OR (idempotency_key IS NOT NULL AND idempotency_fingerprint IS NOT NULL)",
            name="ck_sales_idempotency_pair",
        ),
        CheckConstraint(
            "idempotency_key IS NULL OR "
            "(typeof(idempotency_key) = 'text' AND length(idempotency_key) BETWEEN 16 AND 128 "
            "AND idempotency_key NOT GLOB "
            "'*[^0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_-]*')",
            name="ck_sales_idempotency_key_format",
        ),
        CheckConstraint(
            "idempotency_fingerprint IS NULL OR "
            "(typeof(idempotency_fingerprint) = 'text' "
            "AND length(idempotency_fingerprint) = 64 "
            "AND idempotency_fingerprint NOT GLOB '*[^0123456789abcdef]*')",
            name="ck_sales_idempotency_fingerprint_format",
        ),
        Index("ix_sales_sold_at_id", "sold_at", "id"),
        Index(
            "uq_sales_actor_idempotency_key",
            "created_by_user_id",
            "idempotency_key",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
            name="fk_sales_created_by_user_id_users",
        ),
        nullable=True,
        index=True,
    )
    # SQLite stores UTC as a timezone-naive timestamp; service and schemas
    # normalize inputs to UTC and serialize responses with a UTC offset.
    sold_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    total_amount: Mapped[Decimal] = mapped_column("total_amount_cents", MoneyCents(), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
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


event.listen(
    Sale.__table__,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_sales_require_actor_before_insert
        BEFORE INSERT ON sales
        WHEN NEW.created_by_user_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'new sales require created_by_user_id');
        END"""
    ).execute_if(dialect="sqlite"),
)
event.listen(
    Sale.__table__,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_sales_actor_immutable
        BEFORE UPDATE OF created_by_user_id ON sales
        WHEN NEW.created_by_user_id IS NOT OLD.created_by_user_id
        BEGIN
            SELECT RAISE(ABORT, 'sale actor is immutable');
        END"""
    ).execute_if(dialect="sqlite"),
)
event.listen(
    Sale.__table__,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_sales_idempotency_immutable
        BEFORE UPDATE OF idempotency_key, idempotency_fingerprint ON sales
        WHEN NEW.idempotency_key IS NOT OLD.idempotency_key
          OR NEW.idempotency_fingerprint IS NOT OLD.idempotency_fingerprint
        BEGIN
            SELECT RAISE(ABORT, 'sale idempotency fields are immutable');
        END"""
    ).execute_if(dialect="sqlite"),
)
event.listen(
    SaleItem.__table__,
    "after_create",
    DDL(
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
    ).execute_if(dialect="sqlite"),
)
event.listen(
    SaleItem.__table__,
    "after_create",
    DDL(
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
    ).execute_if(dialect="sqlite"),
)
event.listen(
    SaleItem.__table__,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_sale_items_prevent_delete
        BEFORE DELETE ON sale_items
        BEGIN
            SELECT RAISE(ABORT, 'sale item associations are immutable');
        END"""
    ).execute_if(dialect="sqlite"),
)
