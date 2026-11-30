"""Immutable inventory movement history."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base
from backend.app.money import MAX_QUANTITY_MILLI
from backend.app.scaled_types import QuantityMilli


class StockMovement(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('RECEIVE', 'ISSUE', 'ADJUSTMENT')",
            name="ck_stock_movements_type_valid",
        ),
        CheckConstraint(
            f"typeof(quantity_milli) = 'integer' AND quantity_milli BETWEEN 1 AND {MAX_QUANTITY_MILLI}",
            name="ck_stock_movements_quantity_milli_range",
        ),
        CheckConstraint(
            f"typeof(quantity_before_milli) = 'integer' AND "
            f"quantity_before_milli BETWEEN 0 AND {MAX_QUANTITY_MILLI}",
            name="ck_stock_movements_before_milli_range",
        ),
        CheckConstraint(
            f"typeof(quantity_after_milli) = 'integer' AND "
            f"quantity_after_milli BETWEEN 0 AND {MAX_QUANTITY_MILLI}",
            name="ck_stock_movements_after_milli_range",
        ),
        CheckConstraint(
            "movement_type != 'RECEIVE' OR "
            "quantity_after_milli = quantity_before_milli + quantity_milli",
            name="ck_stock_movements_receive_arithmetic",
        ),
        CheckConstraint(
            "movement_type != 'ISSUE' OR "
            "quantity_before_milli = quantity_after_milli + quantity_milli",
            name="ck_stock_movements_issue_arithmetic",
        ),
        CheckConstraint(
            "movement_type != 'ADJUSTMENT' OR "
            "(quantity_before_milli != quantity_after_milli AND "
            "quantity_milli = abs(quantity_after_milli - quantity_before_milli))",
            name="ck_stock_movements_adjustment_arithmetic",
        ),
        CheckConstraint(
            "movement_type != 'ADJUSTMENT' OR "
            "(reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_stock_movements_adjustment_reason_required",
        ),
        Index("ix_stock_movements_created_at_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    movement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    # Quantity is always a positive magnitude. For adjustments, the signed
    # direction is represented by quantity_after relative to quantity_before.
    quantity: Mapped[Decimal] = mapped_column("quantity_milli", QuantityMilli(), nullable=False)
    quantity_before: Mapped[Decimal] = mapped_column("quantity_before_milli", QuantityMilli(), nullable=False)
    quantity_after: Mapped[Decimal] = mapped_column("quantity_after_milli", QuantityMilli(), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
