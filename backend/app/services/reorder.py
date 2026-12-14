"""Deterministic, read-only reorder recommendation engine.

All arithmetic uses ``Decimal`` throughout.  Only the final suggested
quantity is rounded – upward to the nearest 0.001 using ``ROUND_CEILING``.
No binary floats are used in any calculation.

The calculation follows the approved PRD rules exactly:

    window_start  = max(as_of - 30 days, tracking_started_at)
    window        = [window_start, as_of)   (right-exclusive)
    elapsed_days  = actual fractional days in the window
    ADD           = total_sold / elapsed_days
    calc_ROP      = ADD * lead_time_days + safety_stock
    effective_ROP = max(configured_reorder_level, calc_ROP)
                    (if reorder_level is NULL, effective_ROP = calc_ROP)
    target        = effective_ROP + ADD * 14
    suggested     = max(0, ceil_0.001(target - on_hand))

Non-actionable conditions (returned with actionable=False):
    - product is inactive
    - tracking has not been activated (tracking_started_at is NULL)
    - elapsed tracking days < 14
    - lead_time_days or safety_stock is NULL (missing configuration)
    - zero sales in a sufficient window (no_recorded_demand)
    - negative on_hand (integrity error)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import InventoryBalance, Product, Sale, SaleItem


# ── reason codes ────────────────────────────────────────────────────────────

REASON_PRODUCT_INACTIVE = "product_inactive"
REASON_TRACKING_NOT_ACTIVATED = "tracking_not_activated"
REASON_INSUFFICIENT_HISTORY = "insufficient_history"
REASON_MISSING_CONFIGURATION = "missing_configuration"
REASON_NO_RECORDED_DEMAND = "no_recorded_demand"
REASON_NEGATIVE_INVENTORY = "negative_inventory_integrity_error"
REASON_LOW_STOCK = "low_stock"
REASON_OUT_OF_STOCK = "out_of_stock"
REASON_HEALTHY = "healthy"

_MIN_ELAPSED_DAYS = Decimal("14")
_COVERAGE_DAYS = Decimal("14")
_MAX_LOOKBACK_DAYS = 30  # integer used only for timedelta construction


# ── result dataclass ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ReorderResult:
    product_id: int
    sku: str
    name: str
    unit: str
    is_active: bool
    tracking_started_at: datetime | None
    as_of: datetime
    window_start: datetime | None
    window_end: datetime | None
    elapsed_tracking_days: Decimal | None
    total_sold_in_window: Decimal | None
    average_daily_demand: Decimal | None
    lead_time_days: int | None
    safety_stock: int | None
    configured_reorder_level: int | None
    calculated_reorder_point: Decimal | None
    effective_reorder_point: Decimal | None
    on_hand: Decimal
    target_stock_level: Decimal | None
    suggested_quantity: Decimal | None
    actionable: bool
    reason: str | None


# ── helpers ──────────────────────────────────────────────────────────────────

def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ceil_to_milli(value: Decimal) -> Decimal:
    """Round a Decimal upward to the nearest 0.001.

    Uses ``ROUND_CEILING`` which rounds toward positive infinity.
    A value of exactly 0.000 stays 0.000; negative values round toward zero.
    """
    return value.quantize(Decimal("0.001"), rounding=ROUND_CEILING)


def _elapsed_days_decimal(start: datetime, end: datetime) -> Decimal:
    """Return the fractional number of days between two naive UTC datetimes.

    Converts via ``str()`` to avoid any binary-float contamination from
    ``timedelta.total_seconds()`` (which returns a Python float).
    """
    delta = end - start
    total_seconds = Decimal(str(delta.total_seconds()))
    return total_seconds / Decimal("86400")


def _non_actionable(product: Product, on_hand: Decimal, as_of: datetime,
                    reason: str) -> ReorderResult:
    return ReorderResult(
        product_id=product.id,
        sku=product.sku,
        name=product.name,
        unit=product.unit,
        is_active=product.is_active,
        tracking_started_at=product.tracking_started_at,
        as_of=as_of,
        window_start=None,
        window_end=None,
        elapsed_tracking_days=None,
        total_sold_in_window=None,
        average_daily_demand=None,
        lead_time_days=product.lead_time_days,
        safety_stock=product.safety_stock,
        configured_reorder_level=product.reorder_level,
        calculated_reorder_point=None,
        effective_reorder_point=None,
        on_hand=on_hand,
        target_stock_level=None,
        suggested_quantity=None,
        actionable=False,
        reason=reason,
    )


# ── core calculation ─────────────────────────────────────────────────────────

def _calculate_one(
    product: Product,
    on_hand: Decimal,
    total_sold_milli: int,
    as_of: datetime,
) -> ReorderResult:
    """Run the full reorder calculation for one product.

    Caller guarantees:
    - product.is_active is True
    - product.tracking_started_at is not None
    - elapsed tracking days >= 14
    - product.lead_time_days and product.safety_stock are not None
    - on_hand >= 0
    - total_sold_milli is the pre-fetched window aggregate (may be 0)
    """
    tracking_started = product.tracking_started_at  # naive UTC
    window_start = max(as_of - timedelta(days=_MAX_LOOKBACK_DAYS), tracking_started)
    window_end = as_of  # exclusive

    elapsed = _elapsed_days_decimal(window_start, window_end)

    total_sold = Decimal(str(total_sold_milli)) / Decimal("1000")

    if total_sold == Decimal("0"):
        return ReorderResult(
            product_id=product.id,
            sku=product.sku,
            name=product.name,
            unit=product.unit,
            is_active=product.is_active,
            tracking_started_at=tracking_started,
            as_of=as_of,
            window_start=window_start,
            window_end=window_end,
            elapsed_tracking_days=_elapsed_days_decimal(tracking_started, as_of),
            total_sold_in_window=Decimal("0.000"),
            average_daily_demand=Decimal("0"),
            lead_time_days=product.lead_time_days,
            safety_stock=product.safety_stock,
            configured_reorder_level=product.reorder_level,
            calculated_reorder_point=None,
            effective_reorder_point=None,
            on_hand=on_hand,
            target_stock_level=None,
            suggested_quantity=None,
            actionable=False,
            reason=REASON_NO_RECORDED_DEMAND,
        )

    add = total_sold / elapsed

    lead = Decimal(str(product.lead_time_days))
    safety = Decimal(str(product.safety_stock))
    calc_rop = add * lead + safety

    if product.reorder_level is not None:
        effective_rop = max(Decimal(str(product.reorder_level)), calc_rop)
    else:
        effective_rop = calc_rop

    target = effective_rop + add * _COVERAGE_DAYS
    raw_suggested = target - on_hand
    suggested = max(Decimal("0"), _ceil_to_milli(raw_suggested))

    # Determine human-readable stock attention reason.
    if on_hand == Decimal("0"):
        reason = REASON_OUT_OF_STOCK
    elif on_hand <= effective_rop:
        reason = REASON_LOW_STOCK
    else:
        reason = REASON_HEALTHY

    return ReorderResult(
        product_id=product.id,
        sku=product.sku,
        name=product.name,
        unit=product.unit,
        is_active=product.is_active,
        tracking_started_at=tracking_started,
        as_of=as_of,
        window_start=window_start,
        window_end=window_end,
        elapsed_tracking_days=_elapsed_days_decimal(tracking_started, as_of),
        total_sold_in_window=total_sold,
        average_daily_demand=add,
        lead_time_days=product.lead_time_days,
        safety_stock=product.safety_stock,
        configured_reorder_level=product.reorder_level,
        calculated_reorder_point=calc_rop,
        effective_reorder_point=effective_rop,
        on_hand=on_hand,
        target_stock_level=target,
        suggested_quantity=suggested,
        actionable=True,
        reason=reason,
    )


# ── public API ────────────────────────────────────────────────────────────────

def calculate_reorder_for_product(
    session: Session,
    product_id: int,
    *,
    as_of: datetime | None = None,
) -> ReorderResult:
    """Calculate the reorder recommendation for a single product.

    ``as_of`` must be naive UTC if supplied; defaults to the current server
    UTC time.  One consistent timestamp is used throughout.
    """
    effective_as_of = as_of if as_of is not None else _naive_utc_now()

    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} does not exist.")

    # Fetch on-hand balance; missing row means zero.
    balance = session.scalar(
        select(InventoryBalance).where(InventoryBalance.product_id == product_id)
    )
    on_hand = balance.quantity_on_hand if balance is not None else Decimal("0.000")

    # Guard: negative inventory is an integrity error.
    if on_hand < Decimal("0"):
        return _non_actionable(product, on_hand, effective_as_of, REASON_NEGATIVE_INVENTORY)

    if not product.is_active:
        return _non_actionable(product, on_hand, effective_as_of, REASON_PRODUCT_INACTIVE)

    if product.tracking_started_at is None:
        return _non_actionable(product, on_hand, effective_as_of, REASON_TRACKING_NOT_ACTIVATED)

    elapsed = _elapsed_days_decimal(product.tracking_started_at, effective_as_of)
    if elapsed < _MIN_ELAPSED_DAYS:
        return _non_actionable(product, on_hand, effective_as_of, REASON_INSUFFICIENT_HISTORY)

    if product.lead_time_days is None or product.safety_stock is None:
        return _non_actionable(product, on_hand, effective_as_of, REASON_MISSING_CONFIGURATION)

    # Build the sales aggregate for this single product.
    window_start = max(
        effective_as_of - timedelta(days=_MAX_LOOKBACK_DAYS),
        product.tracking_started_at,
    )
    total_milli = _fetch_sales_milli_single(session, product_id, window_start, effective_as_of)

    return _calculate_one(product, on_hand, total_milli, effective_as_of)


def calculate_reorder_bulk(
    session: Session,
    products: list[Product],
    *,
    as_of: datetime,
) -> list[ReorderResult]:
    """Calculate reorder results for a list of pre-fetched products.

    Uses batch queries to avoid N+1 database round-trips:
    1. Balances for all product IDs in one query.
    2. One sales aggregation for every tracked candidate, joining products so
       each row's window lower bound is ``sold_at >= max(as_of - 30 days,
       products.tracking_started_at)`` and its upper bound is ``sold_at < as_of``.
       Mixed tracking ages therefore need no per-product sales query.

    ``as_of`` must be naive UTC.
    """
    if not products:
        return []

    product_ids = [p.id for p in products]

    # Batch fetch balances.
    balance_rows = session.scalars(
        select(InventoryBalance).where(InventoryBalance.product_id.in_(product_ids))
    ).all()
    balances: dict[int, Decimal] = {b.product_id: b.quantity_on_hand for b in balance_rows}

    # Identify products that need a sales query (active, tracked, >= 14 days,
    # have both lead_time_days and safety_stock configured).
    earliest_window = as_of - timedelta(days=_MAX_LOOKBACK_DAYS)
    tracked_ids = []
    for p in products:
        if (
            p.is_active
            and p.tracking_started_at is not None
            and _elapsed_days_decimal(p.tracking_started_at, as_of) >= _MIN_ELAPSED_DAYS
            and p.lead_time_days is not None
            and p.safety_stock is not None
        ):
            tracked_ids.append(p.id)

    # Batch fetch sales aggregates in one query for every tracked candidate.
    # Joining products lets the per-product window lower bound be expressed as
    # ``sold_at >= as_of - 30 days AND sold_at >= products.tracking_started_at``,
    # which is exactly ``sold_at >= max(as_of - 30 days, tracking_started_at)``:
    # sales before tracking activation and sales at or after ``as_of`` are
    # excluded for every product regardless of its tracking age.
    sales_milli: dict[int, int] = {}
    if tracked_ids:
        rows = session.execute(
            select(
                SaleItem.product_id,
                func.sum(SaleItem.quantity).label("total_milli_decimal"),
            )
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(
                SaleItem.product_id.in_(tracked_ids),
                Sale.sold_at >= earliest_window,
                Sale.sold_at < as_of,
                Sale.sold_at >= Product.tracking_started_at,
            )
            .group_by(SaleItem.product_id)
        ).all()
        # SaleItem.quantity returns Decimal via QuantityMilli; convert to raw milli int.
        for product_id, total_decimal in rows:
            from backend.app.money import quantity_milli
            sales_milli[product_id] = quantity_milli(total_decimal)

    results: list[ReorderResult] = []
    for product in products:
        on_hand = balances.get(product.id, Decimal("0.000"))

        if on_hand < Decimal("0"):
            results.append(_non_actionable(product, on_hand, as_of, REASON_NEGATIVE_INVENTORY))
            continue

        if not product.is_active:
            results.append(_non_actionable(product, on_hand, as_of, REASON_PRODUCT_INACTIVE))
            continue

        if product.tracking_started_at is None:
            results.append(_non_actionable(product, on_hand, as_of, REASON_TRACKING_NOT_ACTIVATED))
            continue

        elapsed = _elapsed_days_decimal(product.tracking_started_at, as_of)
        if elapsed < _MIN_ELAPSED_DAYS:
            results.append(_non_actionable(product, on_hand, as_of, REASON_INSUFFICIENT_HISTORY))
            continue

        if product.lead_time_days is None or product.safety_stock is None:
            results.append(_non_actionable(product, on_hand, as_of, REASON_MISSING_CONFIGURATION))
            continue

        # The single batched aggregation already applied this product's exact
        # window ``[max(as_of - 30d, tracking_started_at), as_of)`` through its
        # join predicates, so no per-product sales query is issued here.
        total_milli = sales_milli.get(product.id, 0)

        results.append(_calculate_one(product, on_hand, total_milli, as_of))

    return results


def _fetch_sales_milli_single(
    session: Session,
    product_id: int,
    window_start: datetime,
    window_end: datetime,
) -> int:
    """Sum quantity_milli for one product in [window_start, window_end)."""
    row = session.execute(
        select(func.sum(SaleItem.quantity).label("total"))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            SaleItem.product_id == product_id,
            Sale.sold_at >= window_start,
            Sale.sold_at < window_end,
        )
    ).one()
    if row.total is None:
        return 0
    from backend.app.money import quantity_milli
    return quantity_milli(row.total)
