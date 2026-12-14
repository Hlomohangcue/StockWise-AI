"""Product persistence operations and domain errors."""

from datetime import datetime, timezone
from math import ceil

import sqlite3

from sqlalchemy import exists, func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.app.models import InventoryBalance, Product, StockMovement
from backend.app.schemas.product import ProductCreate, ProductUpdate
from backend.app.services.inventory import run_inventory_write_transaction


class DuplicateSKUError(Exception):
    """Raised when a product SKU is already in use."""


class ProductNotFoundError(Exception):
    """Raised when a requested product does not exist."""


class ProductUnitImmutableError(Exception):
    """Raised when inventory history prevents changing a product's unit."""


class ProductUpdateBusyError(Exception):
    """Raised when a concurrent SQLite write prevents a product update."""


def _translate_integrity_error(error: IntegrityError) -> None:
    """Translate only SKU uniqueness failures into a domain error."""
    message = str(error.orig).lower()
    if "products.sku" in message or "uq_products_sku" in message:
        raise DuplicateSKUError from error
    raise error


def _is_sqlite_busy(error: OperationalError) -> bool:
    original = error.orig
    code = getattr(original, "sqlite_errorcode", None)
    if code is not None and code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return True
    message = str(original).lower()
    return "database is locked" in message or "database is busy" in message or "database table is locked" in message


def create_product(session: Session, data: ProductCreate) -> Product:
    product = Product(**data.model_dump())
    session.add(product)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        _translate_integrity_error(error)
    session.refresh(product)
    return product


def list_products(
    session: Session,
    *,
    page: int,
    page_size: int,
    is_active: bool | None,
) -> tuple[list[Product], int, int]:
    query = select(Product)
    count_query = select(func.count()).select_from(Product)
    if is_active is not None:
        query = query.where(Product.is_active.is_(is_active))
        count_query = count_query.where(Product.is_active.is_(is_active))

    total = session.scalar(count_query) or 0
    products = session.scalars(
        query.order_by(Product.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    total_pages = ceil(total / page_size) if total else 0
    return list(products), total, total_pages


def get_product(session: Session, product_id: int) -> Product:
    product = session.get(Product, product_id)
    if product is None:
        raise ProductNotFoundError
    return product


def update_product(session: Session, product_id: int, data: ProductUpdate) -> Product:
    product = get_product(session, product_id)
    updates = data.model_dump(exclude_unset=True)
    unit_change_requested = "unit" in updates and updates["unit"] != product.unit
    if unit_change_requested:
        has_balance = bool(
            session.scalar(
                select(exists().where(InventoryBalance.product_id == product_id))
            )
        )
        has_movement = bool(
            session.scalar(
                select(exists().where(StockMovement.product_id == product_id))
            )
        )
        if has_balance or has_movement:
            session.rollback()
            raise ProductUnitImmutableError

    for field_name, value in updates.items():
        setattr(product, field_name, value)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        if "product unit immutable after inventory history" in str(error.orig).lower():
            raise ProductUnitImmutableError from error
        _translate_integrity_error(error)
    except OperationalError as error:
        session.rollback()
        if unit_change_requested and _is_sqlite_busy(error):
            raise ProductUpdateBusyError from error
        raise
    session.refresh(product)
    return product


def deactivate_product(session: Session, product_id: int) -> Product:
    product = get_product(session, product_id)
    product.is_active = False
    session.commit()
    session.refresh(product)
    return product


def activate_tracking(
    session: Session,
    product_id: int,
    *,
    actor_user_id: int,
    now: datetime | None = None,
) -> Product:
    """Activate inventory tracking for a product atomically and idempotently.

    The first activation runs inside the shared serialized SQLite write
    transaction (``BEGIN IMMEDIATE``) and persists the server-supplied UTC
    timestamp and actor through a conditional UPDATE guarded by
    ``tracking_started_at IS NULL``. Concurrent first activations therefore
    cannot overwrite the winning timestamp or actor: the serialized writer
    plus the NULL-guard make the persisted pair atomic at the database level.
    Any later call — including one that raced and lost — observes the
    committed timestamp and returns the product unchanged, so the original
    attribution is never rewritten. Owner-only authorization, the HTTP 200
    replay contract, and the response schema are unchanged.
    """
    activated_at = now or datetime.now(timezone.utc).replace(tzinfo=None)

    # SQLAlchemy autobegin can leave a read-only transaction open on this
    # session (for example after lazy attribute refresh following an earlier
    # commit). Discard that snapshot so the serialized writer below is the
    # first statement of the transaction, preserving begin-first ordering.
    if session.in_transaction():
        session.rollback()

    def operation() -> Product:
        product = session.get(Product, product_id)
        if product is None:
            raise ProductNotFoundError
        if product.tracking_started_at is not None:
            # Idempotent replay: never touch the original activation record.
            return product
        session.execute(
            update(Product)
            .where(Product.id == product_id, Product.tracking_started_at.is_(None))
            .values(
                tracking_started_at=activated_at,
                tracking_activated_by_user_id=actor_user_id,
            )
            .execution_options(synchronize_session=False)
        )
        # Reload the row so the returned instance reflects the committed pair
        # regardless of the in-memory identity map state.
        session.expire(product, ["tracking_started_at", "tracking_activated_by_user_id"])
        return product

    product = run_inventory_write_transaction(session, operation)
    session.refresh(product)
    return product
