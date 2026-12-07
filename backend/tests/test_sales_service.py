from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from threading import Event, local
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import InventoryBalance, Product, Sale, SaleItem, StockMovement, User
from backend.app.schemas.sales import SaleCreate
from backend.app.services.inventory import (
    InsufficientStockError,
    issue_stock as _issue_stock,
    receive_stock as _receive_stock,
)
from backend.app.services.sales import (
    FutureSaleTimestampError,
    InactiveProductError,
    IdempotencyPayloadConflictError,
    InvalidIdempotencyKeyError,
    canonical_sale_fingerprint,
    record_sale,
)


TEST_ACTOR_ID = 1


def receive_stock(session, **kwargs):
    kwargs.setdefault("actor_user_id", TEST_ACTOR_ID)
    return _receive_stock(session, **kwargs)


def issue_stock(session, **kwargs):
    kwargs.setdefault("actor_user_id", TEST_ACTOR_ID)
    return _issue_stock(session, **kwargs)


@pytest.fixture
def database(tmp_path):
    database_file = tmp_path / "sales-service" / "test.db"
    engine = create_database_engine(f"sqlite:///{database_file.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        session.add(
            User(
                email="owner@sales-service.test",
                password_hash="$argon2id$test",
                role="owner",
            )
        )
        session.add(
            User(
                email="staff@sales-service.test",
                password_hash="$argon2id$test",
                role="staff",
            )
        )
        session.commit()
    try:
        yield engine, factory
    finally:
        engine.dispose()


def make_product(session, sku="SALES-001", *, active=True):
    product = Product(
        sku=sku,
        name=f"Product {sku}",
        unit="item",
        cost_price=Decimal("1.00"),
        selling_price=Decimal("2.00"),
        reorder_level=0,
        safety_stock=0,
        lead_time_days=0,
        is_active=active,
    )
    session.add(product)
    session.flush()
    product_id = product.id
    session.commit()
    return product_id


def record_as_owner(session, data, *, idempotency_key=None):
    actor_user_id = session.scalar(
        select(User.id).where(User.email == "owner@sales-service.test")
    )
    session.rollback()
    result = record_sale(
        session,
        data,
        actor_user_id=actor_user_id,
        idempotency_key=idempotency_key or f"sale-test-{uuid4().hex}",
    )
    return result.sale


def test_record_multiline_sale_calculates_decimal_totals_and_utc_time(database):
    _, factory = database
    with factory() as session:
        first_product = make_product(session)
        second_product = make_product(session, "SALES-002")
        receive_stock(session, product_id=first_product, quantity=Decimal("3.000"))
        receive_stock(session, product_id=second_product, quantity=Decimal("2.000"))

        sale = record_as_owner(
            session,
            SaleCreate(
                reference="receipt-17",
                sold_at=datetime(2025, 5, 1, 12, 0, tzinfo=timezone(timedelta(hours=2))),
                items=[
                    {"product_id": first_product, "quantity": "1.125", "unit_price": "2.00"},
                    {"product_id": second_product, "quantity": "0.500", "unit_price": "3.01"},
                ],
            ),
        )

        assert sale.reference == "receipt-17"
        assert sale.sold_at == datetime(2025, 5, 1, 10, 0)
        assert [item.line_total for item in sale.items] == [Decimal("2.25"), Decimal("1.51")]
        assert sale.total_amount == Decimal("3.76")
        assert sale.created_by_user_id == session.scalar(
            select(User.id).where(User.email == "owner@sales-service.test")
        )
        assert [item.stock_movement_id for item in sale.items] == [
            movement.id for movement in session.scalars(
                select(StockMovement).where(StockMovement.movement_type == "ISSUE").order_by(StockMovement.id)
            ).all()
        ]
        assert [item.product_name for item in sale.items] == ["Product SALES-001", "Product SALES-002"]


def test_record_sale_defaults_timestamp_and_uses_half_up_line_rounding(database):
    _, factory = database
    with factory() as session:
        product = make_product(session)
        receive_stock(session, product_id=product, quantity=Decimal("2.000"))
        before = datetime.now(timezone.utc).replace(tzinfo=None)

        sale = record_as_owner(
            session,
            SaleCreate(items=[{"product_id": product, "quantity": "1.005", "unit_price": "1.01"}]),
        )
        after = datetime.now(timezone.utc).replace(tzinfo=None)

        assert before <= sale.sold_at <= after
        assert sale.items[0].line_total == Decimal("1.02")
        assert sale.total_amount == Decimal("1.02")


def test_sale_timestamp_cutoff_accepts_exactly_five_minutes_and_backdated_values(database, monkeypatch):
    _, factory = database
    server_now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    clock_calls = []

    def fixed_now():
        clock_calls.append(None)
        return server_now

    monkeypatch.setattr("backend.app.services.sales._utc_now", fixed_now)
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("3.000"))

        exact_cutoff = record_as_owner(
            session,
            SaleCreate(
                sold_at=server_now + timedelta(minutes=5),
                items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}],
            ),
        )
        backdated = record_as_owner(
            session,
            SaleCreate(
                sold_at=datetime(2020, 1, 1, tzinfo=timezone(timedelta(hours=2))),
                items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}],
            ),
        )

        assert exact_cutoff.sold_at == datetime(2026, 12, 1, 10, 5)
        assert backdated.sold_at == datetime(2019, 12, 31, 22, 0)
        assert len(clock_calls) == 2


def test_sale_timestamp_more_than_five_minutes_ahead_rolls_back_before_writes(database, monkeypatch):
    _, factory = database
    server_now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    clock_calls = []

    def fixed_now():
        clock_calls.append(None)
        return server_now

    monkeypatch.setattr("backend.app.services.sales._utc_now", fixed_now)
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("2.000"))
        with pytest.raises(FutureSaleTimestampError):
            record_as_owner(
                session,
                SaleCreate(
                    sold_at=server_now + timedelta(minutes=5, microseconds=1),
                    items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}],
                ),
            )
        assert len(clock_calls) == 1

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 0
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product_id
            )
        ) == Decimal("2.000")


def test_omitted_sale_timestamp_uses_single_captured_utc_clock_value(database, monkeypatch):
    _, factory = database
    server_now = datetime(2026, 12, 1, 10, 0, 12, 345678, tzinfo=timezone.utc)
    clock_calls = []

    def fixed_now():
        clock_calls.append(None)
        return server_now

    monkeypatch.setattr("backend.app.services.sales._utc_now", fixed_now)
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("1.000"))
        sale = record_as_owner(
            session,
            SaleCreate(items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}]),
        )
        assert sale.sold_at == datetime(2026, 12, 1, 10, 0, 12, 345678)
        assert len(clock_calls) == 1


def test_sale_sums_line_totals_after_rounding_each_line(database):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("0.003"))
        sale = record_as_owner(
            session,
            SaleCreate(
                items=[
                    {"product_id": product_id, "quantity": "0.001", "unit_price": "2.49"},
                    {"product_id": product_id, "quantity": "0.001", "unit_price": "2.49"},
                    {"product_id": product_id, "quantity": "0.001", "unit_price": "2.49"},
                ]
            ),
        )
        assert [item.line_total for item in sale.items] == [
            Decimal("0.00"), Decimal("0.00"), Decimal("0.00")
        ]
        assert sale.total_amount == Decimal("0.00")


def test_insufficient_later_line_rolls_back_all_sale_and_inventory_writes(database):
    _, factory = database
    with factory() as session:
        first_product = make_product(session)
        second_product = make_product(session, "SALES-002")
        receive_stock(session, product_id=first_product, quantity=Decimal("5.000"))
        receive_stock(session, product_id=second_product, quantity=Decimal("1.000"))

        with pytest.raises(InsufficientStockError):
            record_as_owner(
                session,
                SaleCreate(
                    items=[
                        {"product_id": first_product, "quantity": "2.000", "unit_price": "2.00"},
                        {"product_id": second_product, "quantity": "2.000", "unit_price": "3.00"},
                    ]
                ),
            )

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == 2
        balances = session.scalars(select(InventoryBalance).order_by(InventoryBalance.product_id)).all()
        assert [balance.quantity_on_hand for balance in balances] == [
            Decimal("5.000"), Decimal("1.000")
        ]


def test_inactive_product_rejects_sale_before_any_sale_or_inventory_writes(database):
    _, factory = database
    with factory() as session:
        active_product = make_product(session)
        inactive_product = make_product(session, "SALES-INACTIVE", active=False)
        receive_stock(session, product_id=active_product, quantity=Decimal("2.000"))
        receive_stock(session, product_id=inactive_product, quantity=Decimal("2.000"))

        with pytest.raises(InactiveProductError):
            record_as_owner(
                session,
                SaleCreate(
                    items=[
                        {"product_id": active_product, "quantity": "1.000", "unit_price": "2.00"},
                        {"product_id": inactive_product, "quantity": "1.000", "unit_price": "2.00"},
                    ]
                ),
            )

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == 2
        balances = {
            balance.product_id: balance.quantity_on_hand
            for balance in session.scalars(select(InventoryBalance)).all()
        }
        assert balances == {
            active_product: Decimal("2.000"),
            inactive_product: Decimal("2.000"),
        }


def test_failed_sale_session_can_be_reused_for_a_valid_sale(database):
    _, factory = database
    with factory() as session:
        product = make_product(session)
        receive_stock(session, product_id=product, quantity=Decimal("1.000"))
        with pytest.raises(InsufficientStockError):
            record_as_owner(
                session,
                SaleCreate(items=[{"product_id": product, "quantity": "2.000", "unit_price": "2.00"}]),
            )

        sale = record_as_owner(
            session,
            SaleCreate(items=[{"product_id": product, "quantity": "1.000", "unit_price": "2.00"}]),
        )
        assert sale.total_amount == Decimal("2.00")


def test_concurrent_sales_serialize_on_distinct_connections_and_cannot_oversell(database, monkeypatch):
    engine, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("5.000"))

    import backend.app.services.sales as sales_service

    first_in_issue = Event()
    second_begin_attempted = Event()
    worker_context = local()
    connection_ids = {}
    original_issue = sales_service.issue_stock_in_transaction

    def observe_begin(connection, _cursor, statement, _parameters, _context, _executemany):
        if statement.strip().upper() == "BEGIN IMMEDIATE":
            connection_ids[worker_context.label] = id(connection)
            if worker_context.label == "second":
                second_begin_attempted.set()

    def hold_first_issue(*args, **kwargs):
        if worker_context.label == "first":
            first_in_issue.set()
            assert second_begin_attempted.wait(timeout=5)
        return original_issue(*args, **kwargs)

    monkeypatch.setattr(sales_service, "issue_stock_in_transaction", hold_first_issue)
    event.listen(engine, "before_cursor_execute", observe_begin)

    def attempt_sale(label):
        worker_context.label = label
        with factory() as session:
            try:
                return record_as_owner(
                    session,
                    SaleCreate(
                        items=[{"product_id": product_id, "quantity": "4.000", "unit_price": "2.00"}]
                    ),
                ).id
            except InsufficientStockError:
                return "insufficient"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(attempt_sale, "first")
            assert first_in_issue.wait(timeout=5)
            second = executor.submit(attempt_sale, "second")
            results = [first.result(timeout=10), second.result(timeout=10)]
    finally:
        event.remove(engine, "before_cursor_execute", observe_begin)

    assert connection_ids["first"] != connection_ids["second"]
    assert sum(result != "insufficient" for result in results) == 1
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(InventoryBalance.product_id == product_id)
        ) == Decimal("1.000")
        movements = session.scalars(
            select(StockMovement).where(StockMovement.movement_type == "ISSUE")
        ).all()
        items = session.scalars(select(SaleItem)).all()
        assert len(movements) == len(items) == 1
        assert items[0].stock_movement_id == movements[0].id
        assert movements[0].actor_user_id == session.scalar(
            select(User.id).where(User.email == "owner@sales-service.test")
        )
        assert movements[0].quantity_before == Decimal("5.000")
        assert movements[0].quantity_after == Decimal("1.000")


def test_record_sale_rejects_missing_actor_before_any_writes(database):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("1.000"))
        with pytest.raises(ValueError, match="Sale actor is required"):
            record_sale(
                session,
                SaleCreate(items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}]),
                actor_user_id=None,
                idempotency_key="sale-missing-actor-key",
            )

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product_id
            )
        ) == Decimal("1.000")


def test_invalid_actor_foreign_key_rolls_back_sale_and_inventory(database):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("1.000"))
        with pytest.raises(IntegrityError):
            record_sale(
                session,
                SaleCreate(items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}]),
                actor_user_id=999999,
                idempotency_key="sale-invalid-actor-key",
            )

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product_id
            )
        ) == Decimal("1.000")


def test_sale_item_trigger_failure_rolls_back_sale_and_inventory(database, monkeypatch):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("1.000"))
        other_actor_id = session.scalar(
            select(User.id).where(User.email == "staff@sales-service.test")
        )

    import backend.app.services.sales as sales_service

    original_issue = sales_service.issue_stock_in_transaction

    def use_wrong_actor(*args, **kwargs):
        kwargs["actor_user_id"] = other_actor_id
        return original_issue(*args, **kwargs)

    monkeypatch.setattr(sales_service, "issue_stock_in_transaction", use_wrong_actor)
    with factory() as session:
        with pytest.raises(IntegrityError):
            record_as_owner(
                session,
                SaleCreate(items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}]),
            )

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product_id
            )
        ) == Decimal("1.000")


def test_manual_issue_records_actor_attribution(database):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("1.000"))
        result = issue_stock(session, product_id=product_id, quantity=Decimal("0.500"))
        assert result.movement is not None
        assert result.movement.id is not None
        movement = session.get(StockMovement, result.movement.id)
        assert movement is not None
        assert movement.actor_user_id == TEST_ACTOR_ID


def test_idempotent_replay_conflict_and_actor_scope(database):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        receive_stock(session, product_id=product_id, quantity=Decimal("3.000"))
        session.rollback()
        owner_id = session.scalar(
            select(User.id).where(User.email == "owner@sales-service.test")
        )
        staff_id = session.scalar(
            select(User.id).where(User.email == "staff@sales-service.test")
        )
        data = SaleCreate(
            reference="idempotent",
            items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}],
        )
        session.rollback()

        first = record_sale(
            session,
            data,
            actor_user_id=owner_id,
            idempotency_key="sale-idempotency-service-key",
        )
        session.rollback()
        replay = record_sale(
            session,
            data,
            actor_user_id=owner_id,
            idempotency_key="sale-idempotency-service-key",
        )
        assert first.replayed is False
        assert replay.replayed is True
        assert replay.sale.id == first.sale.id

        session.rollback()
        with pytest.raises(IdempotencyPayloadConflictError):
            record_sale(
                session,
                SaleCreate(
                    reference="idempotent",
                    items=[{"product_id": product_id, "quantity": "2.000", "unit_price": "2.00"}],
                ),
                actor_user_id=owner_id,
                idempotency_key="sale-idempotency-service-key",
            )

        other_actor = record_sale(
            session,
            data,
            actor_user_id=staff_id,
            idempotency_key="sale-idempotency-service-key",
        )
        assert other_actor.replayed is False
        assert other_actor.sale.created_by_user_id == staff_id

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 2
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 2
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product_id
            )
        ) == Decimal("1.000")


def test_canonical_sale_fingerprint_normalizes_fields(database):
    first = SaleCreate.model_validate({
        "items": [
            {"unit_price": "1.10", "quantity": "1.000", "product_id": 2},
            {"quantity": "0.001", "product_id": 1, "unit_price": "0.50"},
            {"product_id": 2, "quantity": "1.000", "unit_price": "1.1"},
        ],
        "sold_at": "2026-12-01T12:00:00+02:00",
        "reference": " normalized ",
    })
    second = SaleCreate.model_validate({
        "reference": "normalized",
        "sold_at": "2026-12-01T10:00:00Z",
        "items": [
            {"product_id": 2, "quantity": "1", "unit_price": "1.10"},
            {"product_id": 1, "unit_price": "0.5", "quantity": "0.001"},
            {"unit_price": "1.1", "product_id": 2, "quantity": "1.000"},
        ],
    })

    assert canonical_sale_fingerprint(first) == canonical_sale_fingerprint(second)
    assert len(canonical_sale_fingerprint(first)) == 64

    duplicate_lines = SaleCreate.model_validate({
        "items": [
            {"product_id": 1, "quantity": "1.000", "unit_price": "2.00"},
            {"product_id": 1, "quantity": "1.000", "unit_price": "2.00"},
        ],
    })
    reversed_duplicate_lines = SaleCreate.model_validate({
        "items": [
            {"unit_price": "2.0", "product_id": 1, "quantity": "1"},
            {"quantity": "1.000", "unit_price": "2.00", "product_id": 1},
        ],
    })
    assert canonical_sale_fingerprint(duplicate_lines) == canonical_sale_fingerprint(
        reversed_duplicate_lines
    )

    property_order_a = SaleCreate.model_validate(json.loads(
        '{"items":[{"product_id":1,"quantity":"1.000","unit_price":"2.00"}],'
        '"reference":"json","sold_at":"2026-12-01T10:00:00Z"}'
    ))
    property_order_b = SaleCreate.model_validate(json.loads(
        '{"sold_at":"2026-12-01T12:00:00+02:00","reference":"json",'
        '"items":[{"unit_price":"2.0","quantity":"1","product_id":1}]}'
    ))
    assert canonical_sale_fingerprint(property_order_a) == canonical_sale_fingerprint(
        property_order_b
    )


def test_idempotency_key_validation(database):
    _, factory = database
    with factory() as session:
        product_id = make_product(session)
        data = SaleCreate(items=[{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}])
        for key in (None, "", "too-short", "bad/key-xxxxxxxx", "x" * 129):
            with pytest.raises(InvalidIdempotencyKeyError):
                record_sale(
                    session,
                    data,
                    actor_user_id=TEST_ACTOR_ID,
                    idempotency_key=key,
                )
