"""Product catalog model."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DDL,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base
from backend.app.money import MAX_PRICE_CENTS
from backend.app.scaled_types import MoneyCents


class Product(Base):
    """A catalog item and its purchasing thresholds (without stock balance)."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("sku", name="uq_products_sku"),
        CheckConstraint("length(trim(sku)) > 0", name="ck_products_sku_nonempty"),
        CheckConstraint("length(trim(name)) > 0", name="ck_products_name_nonempty"),
        CheckConstraint("length(trim(unit)) > 0", name="ck_products_unit_nonempty"),
        CheckConstraint(
            f"typeof(cost_price_cents) = 'integer' AND cost_price_cents BETWEEN 0 AND {MAX_PRICE_CENTS}",
            name="ck_products_cost_price_cents_range",
        ),
        CheckConstraint(
            f"typeof(selling_price_cents) = 'integer' AND selling_price_cents BETWEEN 0 AND {MAX_PRICE_CENTS}",
            name="ck_products_selling_price_cents_range",
        ),
        CheckConstraint("reorder_level >= 0", name="ck_products_reorder_level_nonnegative"),
        CheckConstraint("safety_stock >= 0", name="ck_products_safety_stock_nonnegative"),
        CheckConstraint("lead_time_days >= 0", name="ck_products_lead_time_days_nonnegative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    cost_price: Mapped[Decimal] = mapped_column("cost_price_cents", MoneyCents(), nullable=False)
    selling_price: Mapped[Decimal] = mapped_column("selling_price_cents", MoneyCents(), nullable=False)
    reorder_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    safety_stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    # Tracking activation – NULL means tracking has not been activated yet.
    # Both columns are set atomically by the activate_tracking service function;
    # neither is set by product creation or any inventory/sales operation.
    tracking_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tracking_activated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
            name="fk_products_tracking_activated_by_user_id_users",
        ),
        nullable=True,
    )


event.listen(
    Base.metadata,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_products_unit_immutable_after_inventory_history
        BEFORE UPDATE OF unit ON products
        WHEN NEW.unit IS NOT OLD.unit
          AND (
            EXISTS (SELECT 1 FROM inventory_balances WHERE product_id = OLD.id)
            OR EXISTS (SELECT 1 FROM stock_movements WHERE product_id = OLD.id)
          )
        BEGIN
            SELECT RAISE(ABORT, 'product unit immutable after inventory history');
        END"""
    ).execute_if(dialect="sqlite"),
)
