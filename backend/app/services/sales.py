"""Sales persistence and history queries."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from math import ceil

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from backend.app.models import Product, Sale, SaleItem
from backend.app.money import MAX_INT64, decimal_from_cents, line_total_cents, price_cents, quantity_milli
from backend.app.schemas.sales import SaleCreate
from backend.app.services.inventory import (
    InventoryOperation,
    ProductNotFoundError,
    issue_stock_in_transaction,
    run_inventory_write_transaction,
)


class SaleNotFoundError(Exception):
    """Raised when a requested sale does not exist."""


class InactiveProductError(Exception):
    """Raised when a new sale contains a product that is no longer active."""


class FutureSaleTimestampError(Exception):
    """Raised when a sale timestamp exceeds the allowed future tolerance."""


class InvalidIdempotencyKeyError(ValueError):
    """Raised when an Idempotency-Key header is missing or malformed."""


class IdempotencyPayloadConflictError(Exception):
    """Raised when an existing key is reused with a different canonical payload."""


IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


@dataclass(frozen=True)
class SalePage:
    items: list[Sale]
    total: int
    total_pages: int


@dataclass(frozen=True)
class SaleCreationResult:
    sale: Sale
    replayed: bool


def _utc_naive(value: datetime) -> datetime:
    """Convert an aware timestamp to UTC for SQLite's timezone-naive storage."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Sale timestamps must include a timezone.")
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _utc_now() -> datetime:
    """Return the current timezone-aware server time in UTC."""
    return datetime.now(timezone.utc)


def validate_idempotency_key(value: str | None) -> str:
    if not isinstance(value, str) or not IDEMPOTENCY_KEY_PATTERN.fullmatch(value):
        raise InvalidIdempotencyKeyError(
            "Idempotency-Key must contain 16 to 128 ASCII letters, digits, underscores, or hyphen characters."
        )
    return value


def canonical_sale_fingerprint(data: SaleCreate) -> str:
    """Hash the normalized business fields of a sale request."""
    sold_at = None
    if data.sold_at is not None:
        sold_at = (
            data.sold_at.astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )

    items = sorted(
        (
            item.product_id,
            quantity_milli(item.quantity),
            price_cents(item.unit_price),
        )
        for item in data.items
    )
    canonical = {
        "reference": data.reference,
        "sold_at": sold_at,
        "items": [
            {
                "product_id": product_id,
                "quantity_milli": quantity,
                "unit_price_cents": unit_price,
            }
            for product_id, quantity, unit_price in items
        ],
        "version": 1,
    }
    serialized = json.dumps(
        canonical,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(serialized.encode("ascii")).hexdigest()


def _run_sale_line(
    session: Session,
    *,
    sale_id: int,
    request_line,
    reference: str | None,
    actor_user_id: int,
) -> int:
    # This shared inventory operation updates the balance and inserts an ISSUE
    # movement without committing the sale's outer BEGIN IMMEDIATE transaction.
    inventory_result: InventoryOperation = issue_stock_in_transaction(
        session,
        product_id=request_line.product_id,
        quantity=request_line.quantity,
        reason="Sale",
        reference=reference,
        actor_user_id=actor_user_id,
    )
    movement = inventory_result.movement
    assert movement is not None
    cents = line_total_cents(request_line.quantity, request_line.unit_price)
    line_total = decimal_from_cents(cents)
    session.add(
        SaleItem(
            sale_id=sale_id,
            product_id=inventory_result.product.id,
            stock_movement_id=movement.id,
            product_sku=inventory_result.product.sku,
            product_name=inventory_result.product.name,
            quantity=request_line.quantity,
            unit_price=request_line.unit_price,
            line_total=line_total,
        )
    )
    session.flush()
    return cents


def record_sale(
    session: Session,
    data: SaleCreate,
    *,
    actor_user_id: int,
    idempotency_key: str | None,
) -> SaleCreationResult:
    """Record or replay a multi-item sale atomically with inventory movements."""
    if actor_user_id is None:
        raise ValueError("Sale actor is required.")
    idempotency_key = validate_idempotency_key(idempotency_key)
    fingerprint = canonical_sale_fingerprint(data)

    def operation() -> tuple[int, bool]:
        existing = session.scalar(
            select(Sale).where(
                Sale.created_by_user_id == actor_user_id,
                Sale.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.idempotency_fingerprint != fingerprint:
                raise IdempotencyPayloadConflictError
            return existing.id, True

        server_now = _utc_now()
        if data.sold_at is not None:
            if data.sold_at.tzinfo is None or data.sold_at.utcoffset() is None:
                raise ValueError("Sale timestamps must include a timezone.")
            submitted_sold_at_utc = data.sold_at.astimezone(timezone.utc)
            if submitted_sold_at_utc > server_now + timedelta(minutes=5):
                raise FutureSaleTimestampError
            sold_at = _utc_naive(submitted_sold_at_utc)
        else:
            sold_at = _utc_naive(server_now)

        products = [
            session.get(Product, product_id)
            for product_id in dict.fromkeys(item.product_id for item in data.items)
        ]
        if any(product is None for product in products):
            raise ProductNotFoundError
        if any(not product.is_active for product in products if product is not None):
            raise InactiveProductError

        sale = Sale(
            created_by_user_id=actor_user_id,
            sold_at=sold_at,
            reference=data.reference,
            total_amount=Decimal("0.00"),
            idempotency_key=idempotency_key,
            idempotency_fingerprint=fingerprint,
        )
        session.add(sale)
        session.flush()

        sale_total_cents = 0
        for item in data.items:
            sale_total_cents += _run_sale_line(
                session,
                sale_id=sale.id,
                request_line=item,
                reference=data.reference,
                actor_user_id=actor_user_id,
            )
            if sale_total_cents > MAX_INT64:
                raise ValueError("Sale total exceeds the supported 64-bit cent range.")
        sale.total_amount = decimal_from_cents(sale_total_cents)
        session.flush()
        return sale.id, False

    sale_id, replayed = run_inventory_write_transaction(session, operation)
    sale = get_sale(session, sale_id)
    return SaleCreationResult(sale, replayed)


def get_sale(session: Session, sale_id: int) -> Sale:
    sale = session.scalar(
        select(Sale)
        .options(selectinload(Sale.items))
        .where(Sale.id == sale_id)
    )
    if sale is None:
        raise SaleNotFoundError
    return sale


def list_sales(
    session: Session,
    *,
    page: int,
    page_size: int,
    product_id: int | None = None,
    sold_from: datetime | None = None,
    sold_before: datetime | None = None,
) -> SalePage:
    if sold_from is not None and sold_before is not None and sold_from >= sold_before:
        raise ValueError("sold_from must be earlier than sold_before.")

    query = select(Sale).options(selectinload(Sale.items))
    count_query = select(func.count()).select_from(Sale)
    if product_id is not None:
        if session.get(Product, product_id) is None:
            raise ProductNotFoundError
        product_filter = Sale.items.any(SaleItem.product_id == product_id)
        query = query.where(product_filter)
        count_query = count_query.where(product_filter)
    if sold_from is not None:
        start = _utc_naive(sold_from)
        query = query.where(Sale.sold_at >= start)
        count_query = count_query.where(Sale.sold_at >= start)
    if sold_before is not None:
        end = _utc_naive(sold_before)
        query = query.where(Sale.sold_at < end)
        count_query = count_query.where(Sale.sold_at < end)

    total = session.scalar(count_query) or 0
    items = session.scalars(
        query.order_by(Sale.sold_at.desc(), Sale.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return SalePage(list(items), total, ceil(total / page_size) if total else 0)
