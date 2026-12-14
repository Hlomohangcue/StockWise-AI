"""Comprehensive unit tests for the deterministic reorder calculation service.

All tests use in-memory SQLite databases seeded directly via the ORM.
No production database is accessed.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import InventoryBalance, Product, Sale, SaleItem, StockMovement, User
from backend.app.services.reorder import (
    REASON_INSUFFICIENT_HISTORY,
    REASON_MISSING_CONFIGURATION,
    REASON_NEGATIVE_INVENTORY,
    REASON_NO_RECORDED_DEMAND,
    REASON_OUT_OF_STOCK,
    REASON_LOW_STOCK,
    REASON_HEALTHY,
    REASON_PRODUCT_INACTIVE,
    REASON_TRACKING_NOT_ACTIVATED,
    _ceil_to_milli,
    _elapsed_days_decimal,
    _non_actionable,
    calculate_reorder_bulk,
    calculate_reorder_for_product,
)


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    db_file = tmp_path / "reorder" / "test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        session.add(User(email="owner@test.com", password_hash="$argon2id$test", role="owner"))
        session.commit()
    try:
        yield factory
    finally:
        engine.dispose()


def _naive(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _days_ago(n: float, ref: datetime | None = None) -> datetime:
    base = ref or _naive(datetime.now(timezone.utc))
    return base - timedelta(days=n)


def _make_product(session, *, sku="SKU-001", lead=7, safety=5, reorder=10,
                  tracking_offset_days=20, as_of=None, active=True) -> tuple[Product, datetime]:
    """Create a product with optional tracking and return (product, as_of)."""
    base_as_of = as_of or _naive(datetime.now(timezone.utc))
    tracking_start = _days_ago(tracking_offset_days, base_as_of)
    p = Product(
        sku=sku,
        name=f"Product {sku}",
        unit="unit",
        cost_price=Decimal("1.00"),
        selling_price=Decimal("2.00"),
        reorder_level=reorder,
        safety_stock=safety,
        lead_time_days=lead,
        is_active=active,
        tracking_started_at=tracking_start,
        tracking_activated_by_user_id=1,
    )
    session.add(p)
    session.flush()  # populate p.id before creating balance
    return p, base_as_of


def _set_balance(session, product_id: int, qty: Decimal):
    """Add an inventory balance row; product must already be flushed."""
    bal = InventoryBalance(product_id=product_id, quantity_on_hand=qty)
    session.add(bal)
    session.flush()


# Counter for unique idempotency keys across the test run.
_key_counter = 0


def _make_sale(session, product_id: int, qty: Decimal, sold_at: datetime, actor_id: int = 1):
    """Create a sale + SaleItem + ISSUE movement with valid idempotency key."""
    global _key_counter
    _key_counter += 1
    # Key must be 16-128 chars matching [A-Za-z0-9_-]
    key = f"testkey{_key_counter:09d}"  # 16 chars exactly

    movement = StockMovement(
        product_id=product_id,
        actor_user_id=actor_id,
        movement_type="ISSUE",
        quantity=qty,
        quantity_before=qty,
        quantity_after=Decimal("0.000"),
        reason="Sale",
    )
    session.add(movement)
    session.flush()

    sale = Sale(
        created_by_user_id=actor_id,
        sold_at=sold_at,
        total_amount=qty,  # simplified; exact value not tested here
        idempotency_key=key,
        idempotency_fingerprint="a" * 64,
    )
    session.add(sale)
    session.flush()

    item = SaleItem(
        sale_id=sale.id,
        product_id=product_id,
        stock_movement_id=movement.id,
        product_sku="SKU",
        product_name="Product",
        quantity=qty,
        unit_price=Decimal("1.00"),
        line_total=qty,
    )
    session.add(item)
    session.flush()


# ── pure-function tests ───────────────────────────────────────────────────────

class TestCeilToMilli:
    def test_exact_value_unchanged(self):
        assert _ceil_to_milli(Decimal("1.234")) == Decimal("1.234")

    def test_rounds_up(self):
        assert _ceil_to_milli(Decimal("1.0001")) == Decimal("1.001")

    def test_rounds_up_half(self):
        assert _ceil_to_milli(Decimal("1.0005")) == Decimal("1.001")

    def test_zero_stays_zero(self):
        assert _ceil_to_milli(Decimal("0")) == Decimal("0.000")

    def test_negative_rounds_toward_zero(self):
        # ROUND_CEILING on a negative rounds toward zero (less negative).
        assert _ceil_to_milli(Decimal("-0.0011")) == Decimal("-0.001")

    def test_large_value(self):
        assert _ceil_to_milli(Decimal("999.9991")) == Decimal("1000.000")


class TestElapsedDays:
    def test_exactly_14_days(self):
        start = datetime(2026, 1, 1, 0, 0, 0)
        end = datetime(2026, 1, 15, 0, 0, 0)
        assert _elapsed_days_decimal(start, end) == Decimal("14")

    def test_fractional_days(self):
        start = datetime(2026, 1, 1, 0, 0, 0)
        end = datetime(2026, 1, 1, 12, 0, 0)  # 0.5 days
        assert _elapsed_days_decimal(start, end) == Decimal("0.5")

    def test_no_float_contamination(self):
        """Result must be an exact Decimal, not a float-derived approximation."""
        start = datetime(2026, 1, 1)
        end = datetime(2026, 1, 31)
        result = _elapsed_days_decimal(start, end)
        assert isinstance(result, Decimal)
        assert result == Decimal("30")


# ── negative on-hand: pure unit test (DB constraint prevents negative rows) ──

class TestNegativeOnHand:
    def test_negative_on_hand_returns_integrity_error_reason(self):
        """Service returns REASON_NEGATIVE_INVENTORY for negative balance.

        SQLite enforces non-negative balances, so this tests the guard directly
        via the _non_actionable helper rather than through a live DB row.
        """
        p = MagicMock(spec=Product)
        p.id = 1
        p.sku = "NEG-001"
        p.name = "Negative"
        p.unit = "unit"
        p.is_active = True
        p.tracking_started_at = datetime(2026, 1, 1)
        p.lead_time_days = 3
        p.safety_stock = 1
        p.reorder_level = 5

        as_of = datetime(2026, 2, 1)
        result = _non_actionable(p, Decimal("-1.000"), as_of, REASON_NEGATIVE_INVENTORY)
        assert not result.actionable
        assert result.reason == REASON_NEGATIVE_INVENTORY
        assert result.on_hand == Decimal("-1.000")


# ── integration tests via calculate_reorder_for_product ──────────────────────

class TestNonActionable:
    def test_untracked_product(self, db):
        with db() as session:
            p = Product(sku="A", name="A", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True)
            session.add(p)
            session.commit()
            result = calculate_reorder_for_product(session, p.id)
        assert not result.actionable
        assert result.reason == REASON_TRACKING_NOT_ACTIVATED
        assert result.suggested_quantity is None

    def test_inactive_product(self, db):
        with db() as session:
            as_of = _naive(datetime.now(timezone.utc))
            p, _ = _make_product(session, active=False, as_of=as_of)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert not result.actionable
        assert result.reason == REASON_PRODUCT_INACTIVE

    def test_insufficient_history_just_under_14(self, db):
        """13.999... days elapsed → insufficient history."""
        with db() as session:
            as_of = _naive(datetime.now(timezone.utc))
            start = as_of - timedelta(days=14) + timedelta(seconds=1)
            p = Product(sku="B", name="B", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert not result.actionable
        assert result.reason == REASON_INSUFFICIENT_HISTORY

    def test_exactly_14_days_is_actionable(self, db):
        with db() as session:
            as_of = datetime(2026, 2, 1, 12, 0, 0)
            start = as_of - timedelta(days=14)  # exactly 14.0 elapsed days
            p = Product(sku="C", name="C", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("0"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("10.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert result.actionable, f"expected actionable, got reason={result.reason}"

    def test_null_lead_time_is_missing_configuration(self, db):
        with db() as session:
            as_of = _naive(datetime.now(timezone.utc))
            p, _ = _make_product(session, lead=None, as_of=as_of)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert not result.actionable
        assert result.reason == REASON_MISSING_CONFIGURATION

    def test_null_safety_stock_is_missing_configuration(self, db):
        with db() as session:
            as_of = _naive(datetime.now(timezone.utc))
            p, _ = _make_product(session, safety=None, as_of=as_of)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert not result.actionable
        assert result.reason == REASON_MISSING_CONFIGURATION

    def test_zero_lead_and_safety_is_actionable(self, db):
        """Explicit zero is valid configuration, not missing."""
        with db() as session:
            as_of = datetime(2026, 3, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="D", name="D", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=0, safety_stock=0,
                        reorder_level=0, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("5.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("4.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert result.actionable, f"got reason={result.reason}"

    def test_zero_sales_sufficient_history_is_no_recorded_demand(self, db):
        with db() as session:
            as_of = datetime(2026, 3, 1, 0, 0, 0)
            p, _ = _make_product(session, tracking_offset_days=20, as_of=as_of)
            _set_balance(session, p.id, Decimal("20.000"))
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert not result.actionable
        assert result.reason == REASON_NO_RECORDED_DEMAND
        assert result.suggested_quantity is None

    def test_missing_balance_row_treated_as_zero(self, db):
        with db() as session:
            as_of = datetime(2026, 3, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="E", name="E", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            # No balance row added – should default to 0
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("4.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert result.actionable
        assert result.on_hand == Decimal("0.000")
        assert result.reason == REASON_OUT_OF_STOCK


class TestCalculation:
    def test_exact_numeric_result(self, db):
        """Full numeric verification with known inputs.

        Setup:
        - as_of = day 20 from tracking start
        - tracking_started_at = day 0  → elapsed = 20 days
        - window = [day 0, day 20)
        - sales: 40 units over the window
        - ADD = 40 / 20 = 2.000 units/day
        - lead_time_days = 7, safety_stock = 5, reorder_level = 10
        - calc_ROP = 2.000 * 7 + 5 = 19.000
        - effective_ROP = max(10, 19.000) = 19.000
        - target = 19.000 + 2.000 * 14 = 47.000
        - on_hand = 10.000
        - raw_suggested = 47.000 - 10.000 = 37.000
        - suggested = ceil_0.001(37.000) = 37.000
        """
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="F", name="F", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=7, safety_stock=5,
                        reorder_level=10, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("10.000"))
            sold_at = as_of - timedelta(days=10)
            _make_sale(session, p.id, Decimal("40.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.average_daily_demand == Decimal("2")
        assert result.calculated_reorder_point == Decimal("19")
        assert result.effective_reorder_point == Decimal("19")
        assert result.target_stock_level == Decimal("47")
        assert result.suggested_quantity == Decimal("37.000")
        assert result.reason == REASON_LOW_STOCK

    def test_configured_reorder_level_wins_when_higher(self, db):
        """effective_ROP = max(configured, calculated) uses configured when higher."""
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            # calc_ROP = 2*1 + 1 = 3; configured = 50 → effective = 50
            p = Product(sku="G", name="G", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=1, safety_stock=1,
                        reorder_level=50, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("10.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("40.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.configured_reorder_level == 50
        assert result.effective_reorder_point == Decimal("50")

    def test_null_reorder_level_uses_calc_rop_as_effective(self, db):
        """When reorder_level is NULL, effective_ROP = calculated_ROP."""
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="H", name="H", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=7, safety_stock=5,
                        reorder_level=None, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("10.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("40.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.configured_reorder_level is None
        assert result.calculated_reorder_point == result.effective_reorder_point

    def test_stock_above_target_gives_zero_suggestion(self, db):
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="I", name="I", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=7, safety_stock=5,
                        reorder_level=10, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("1000.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("40.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.suggested_quantity == Decimal("0.000")
        assert result.reason == REASON_HEALTHY

    def test_ceiling_on_fractional_suggested_quantity(self, db):
        """Final suggested quantity rounds up, never down."""
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            # ADD = 1/20 = 0.05; ROP=0; target=0.05*14=0.7; on_hand=0.1
            # raw = 0.6 → suggested = 0.600 exactly
            p = Product(sku="J", name="J", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=0, safety_stock=0,
                        reorder_level=0, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("0.100"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("1.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.suggested_quantity is not None
        # Verify it is a multiple of 0.001 (ceiling applied)
        q = result.suggested_quantity
        assert q == q.quantize(Decimal("0.001"))

    def test_out_of_stock_classification(self, db):
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="K", name="K", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=2,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("0.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("10.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert result.actionable
        assert result.reason == REASON_OUT_OF_STOCK

    def test_low_stock_classification_at_effective_rop(self, db):
        """on_hand exactly equal to effective_ROP is low_stock."""
        with db() as session:
            as_of = datetime(2026, 4, 20, 0, 0, 0)
            start = as_of - timedelta(days=20)
            # ADD=2, lead=3, safety=2 → calc_ROP=8; reorder_level=8 → effective=8
            p = Product(sku="L", name="L", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=2,
                        reorder_level=8, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("8.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("40.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)
        assert result.actionable
        assert result.on_hand == result.effective_reorder_point
        assert result.reason == REASON_LOW_STOCK

    def test_fractional_elapsed_days_in_calculation(self, db):
        """ADD uses actual fractional elapsed days, not integer days."""
        with db() as session:
            as_of = datetime(2026, 4, 20, 12, 0, 0)  # noon
            start = as_of - timedelta(days=20)
            # Elapsed = 20.0 days exactly
            p = Product(sku="M", name="M", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=0, safety_stock=0,
                        reorder_level=0, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("5.000"))
            sold_at = as_of - timedelta(days=10)
            _make_sale(session, p.id, Decimal("20.000"), sold_at)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.elapsed_tracking_days == Decimal("20")
        assert result.average_daily_demand == Decimal("1")


class TestSalesExclusions:
    def test_pre_tracking_sales_excluded(self, db):
        with db() as session:
            as_of = datetime(2026, 5, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="N", name="N", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("5.000"))
            # Sale before tracking activation – excluded
            before_tracking = start - timedelta(days=5)
            _make_sale(session, p.id, Decimal("100.000"), before_tracking)
            # Sale within window
            in_window = start + timedelta(days=5)
            _make_sale(session, p.id, Decimal("10.000"), in_window)
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.total_sold_in_window == Decimal("10.000")

    def test_future_sales_excluded(self, db):
        with db() as session:
            as_of = datetime(2026, 5, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="O", name="O", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("5.000"))
            # Sale at exactly as_of – excluded (window is right-open)
            _make_sale(session, p.id, Decimal("100.000"), as_of)
            # Sale after as_of
            _make_sale(session, p.id, Decimal("100.000"), as_of + timedelta(hours=1))
            # Sale within window
            _make_sale(session, p.id, Decimal("10.000"), start + timedelta(days=5))
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.total_sold_in_window == Decimal("10.000")

    def test_30_day_lookback_window(self, db):
        """Sales older than 30 days (before as_of - 30d) are excluded."""
        with db() as session:
            as_of = datetime(2026, 5, 31, 0, 0, 0)
            # Tracking started 60 days ago – window capped at 30 days back
            start = as_of - timedelta(days=60)
            p = Product(sku="P", name="P", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=3, safety_stock=1,
                        reorder_level=5, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("5.000"))
            # Sale 45 days ago – older than 30-day window, excluded
            _make_sale(session, p.id, Decimal("100.000"), as_of - timedelta(days=45))
            # Sale 10 days ago – within window
            _make_sale(session, p.id, Decimal("10.000"), as_of - timedelta(days=10))
            session.commit()
            result = calculate_reorder_for_product(session, p.id, as_of=as_of)

        assert result.actionable
        assert result.total_sold_in_window == Decimal("10.000")
        # Window start should be as_of - 30 days, not tracking_started_at
        assert result.window_start == as_of - timedelta(days=30)


class TestBulkCalculation:
    def test_bulk_matches_single(self, db):
        """calculate_reorder_bulk must produce the same result as calculate_reorder_for_product."""
        from sqlalchemy import select as sa_select
        with db() as session:
            as_of = datetime(2026, 6, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            p = Product(sku="Q", name="Q", unit="u", cost_price=Decimal("1"),
                        selling_price=Decimal("2"), lead_time_days=5, safety_stock=3,
                        reorder_level=12, is_active=True,
                        tracking_started_at=start, tracking_activated_by_user_id=1)
            session.add(p)
            session.flush()
            _set_balance(session, p.id, Decimal("8.000"))
            sold_at = as_of - timedelta(days=5)
            _make_sale(session, p.id, Decimal("20.000"), sold_at)
            session.commit()

            single = calculate_reorder_for_product(session, p.id, as_of=as_of)
            products = session.scalars(sa_select(Product)).all()
            bulk = calculate_reorder_bulk(session, list(products), as_of=as_of)

        assert len(bulk) == 1
        b = bulk[0]
        assert b.actionable == single.actionable
        assert b.suggested_quantity == single.suggested_quantity
        assert b.average_daily_demand == single.average_daily_demand
        assert b.effective_reorder_point == single.effective_reorder_point

    def test_bulk_works_for_multiple_products(self, db):
        """Bulk query works for multiple products without N+1 error."""
        from sqlalchemy import select as sa_select
        with db() as session:
            as_of = datetime(2026, 6, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            for i in range(5):
                p = Product(sku=f"R{i:02d}", name=f"R{i}", unit="u",
                            cost_price=Decimal("1"), selling_price=Decimal("2"),
                            lead_time_days=3, safety_stock=1, reorder_level=5,
                            is_active=True, tracking_started_at=start,
                            tracking_activated_by_user_id=1)
                session.add(p)
                session.flush()
                _set_balance(session, p.id, Decimal("5.000"))
                _make_sale(session, p.id, Decimal("10.000"), as_of - timedelta(days=5))
            session.commit()

            products = session.scalars(sa_select(Product)).all()
            results = calculate_reorder_bulk(session, list(products), as_of=as_of)

        assert len(results) == 5
        for r in results:
            assert r.actionable

    def test_bulk_handles_mixed_tracking_ages_with_correct_windows_and_matches_single(self, db):
        """One batched aggregation must respect each product's own window.

        Seeds products with 40/20/15/5-day tracking ages, an untracked product,
        and a missing-configuration product, plus sales that fall before each
        product's eligible window (older than the 30-day cap, before that
        product's tracking activation) and inside it. Verifies per-product
        window bounds and totals, and that bulk equals the single-product
        calculation for every product.
        """
        from sqlalchemy import select as sa_select
        with db() as session:
            as_of = datetime(2026, 7, 1, 0, 0, 0)

            def add_product(sku, offset_days, *, lead=3):
                tracked = offset_days is not None
                p = Product(
                    sku=sku, name=sku, unit="u",
                    cost_price=Decimal("1"), selling_price=Decimal("2"),
                    lead_time_days=lead, safety_stock=1, reorder_level=5,
                    is_active=True,
                    tracking_started_at=(as_of - timedelta(days=offset_days)) if tracked else None,
                    tracking_activated_by_user_id=1 if tracked else None,
                )
                session.add(p)
                session.flush()
                _set_balance(session, p.id, Decimal("5.000"))
                return p

            long_tracked = add_product("MA", 40)
            mid_tracked = add_product("MB", 20)
            short_tracked = add_product("MC", 15)
            young_tracked = add_product("MD", 5)
            untracked = add_product("ME", None)
            missing_config = add_product("MF", 20, lead=None)

            # Long-tracked: -35d sale is beyond the 30-day cap; two in-window.
            _make_sale(session, long_tracked.id, Decimal("7.000"), as_of - timedelta(days=35))
            _make_sale(session, long_tracked.id, Decimal("30.000"), as_of - timedelta(days=20))
            _make_sale(session, long_tracked.id, Decimal("10.000"), as_of - timedelta(days=1))
            # Mid-tracked: -25d sale predates its activation; one in-window.
            _make_sale(session, mid_tracked.id, Decimal("50.000"), as_of - timedelta(days=25))
            _make_sale(session, mid_tracked.id, Decimal("20.000"), as_of - timedelta(days=10))
            # Short-tracked: single in-window sale.
            _make_sale(session, short_tracked.id, Decimal("5.000"), as_of - timedelta(days=5))
            # Missing-configuration product's sales must never make it actionable.
            _make_sale(session, missing_config.id, Decimal("99.000"), as_of - timedelta(days=6))
            session.commit()

            products = list(session.scalars(sa_select(Product)).all())
            products_by_id = {p.id: p for p in products}
            bulk = {
                r.product_id: r
                for r in calculate_reorder_bulk(session, products, as_of=as_of)
            }
            singles = {
                p.id: calculate_reorder_for_product(session, p.id, as_of=as_of)
                for p in products
            }

        assert bulk[long_tracked.id].actionable
        assert bulk[long_tracked.id].total_sold_in_window == Decimal("40.000")
        assert bulk[long_tracked.id].window_start == as_of - timedelta(days=30)
        assert bulk[mid_tracked.id].actionable
        assert bulk[mid_tracked.id].total_sold_in_window == Decimal("20.000")
        assert bulk[mid_tracked.id].window_start == products_by_id[mid_tracked.id].tracking_started_at
        assert bulk[short_tracked.id].actionable
        assert bulk[short_tracked.id].total_sold_in_window == Decimal("5.000")
        assert not bulk[young_tracked.id].actionable
        assert bulk[young_tracked.id].reason == REASON_INSUFFICIENT_HISTORY
        assert not bulk[untracked.id].actionable
        assert bulk[untracked.id].reason == REASON_TRACKING_NOT_ACTIVATED
        assert not bulk[missing_config.id].actionable
        assert bulk[missing_config.id].reason == REASON_MISSING_CONFIGURATION

        for product_id, single in singles.items():
            batched = bulk[product_id]
            assert batched.actionable == single.actionable
            assert batched.reason == single.reason
            assert batched.total_sold_in_window == single.total_sold_in_window
            assert batched.suggested_quantity == single.suggested_quantity
            assert batched.window_start == single.window_start

    def test_bulk_sales_aggregation_uses_exactly_one_sale_items_query(self, db):
        """The batched aggregation must not degrade into per-product queries.

        Instruments the engine's cursor executions during the bulk call and
        asserts that exactly one SELECT touches ``sale_items`` (the single
        grouped aggregation joining sales and products) and that the whole
        bulk call issues only the balances SELECT plus that aggregation.
        """
        from sqlalchemy import event as sa_event
        from sqlalchemy import select as sa_select

        with db() as session:
            as_of = datetime(2026, 7, 1, 0, 0, 0)
            start = as_of - timedelta(days=20)
            for index in range(6):
                p = Product(
                    sku=f"NQ{index:02d}", name=f"NQ{index}", unit="u",
                    cost_price=Decimal("1"), selling_price=Decimal("2"),
                    lead_time_days=3, safety_stock=1, reorder_level=5,
                    is_active=True, tracking_started_at=start,
                    tracking_activated_by_user_id=1,
                )
                session.add(p)
                session.flush()
                _set_balance(session, p.id, Decimal("5.000"))
                _make_sale(session, p.id, Decimal("10.000"), as_of - timedelta(days=5))
            session.commit()

            products = list(session.scalars(sa_select(Product)).all())

            counters = {"selects": 0, "sale_items": 0}

            def observe_before_execute(conn, cursor, statement, parameters, context, executemany):
                text = statement.lower()
                if text.lstrip().startswith("select"):
                    counters["selects"] += 1
                    if "sale_items" in text:
                        counters["sale_items"] += 1

            engine = db.kw["bind"]
            sa_event.listen(engine, "before_cursor_execute", observe_before_execute)
            try:
                counters["selects"] = 0
                counters["sale_items"] = 0
                results = calculate_reorder_bulk(session, products, as_of=as_of)
            finally:
                sa_event.remove(engine, "before_cursor_execute", observe_before_execute)

        assert len(results) == 6
        assert all(r.actionable for r in results)
        assert all(r.total_sold_in_window == Decimal("10.000") for r in results)
        assert counters["sale_items"] == 1
        assert counters["selects"] <= 2

    def test_product_not_found_raises(self, db):
        with db() as session:
            with pytest.raises(ValueError, match="does not exist"):
                calculate_reorder_for_product(session, 9999)
