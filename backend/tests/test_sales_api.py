from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.app import main as main_module
from backend.app.database import Base, create_database_engine, get_db
from backend.app.models import InventoryBalance, Sale, SaleItem, StockMovement
from backend.app.models import User
from backend.app.security.passwords import hash_password
from backend.app.security.rate_limit import LoginRateLimiter


ORIGIN = "https://stockwise.example.test"
OWNER_EMAIL = "owner@example.com"
OWNER_PASSWORD = "owner sales password"
STAFF_EMAIL = "staff@example.com"
STAFF_PASSWORD = "staff sales password"
TEMP_STAFF_EMAIL = "temporary-staff@example.com"
TEMP_STAFF_PASSWORD = "temporary staff password"


@pytest.fixture
def sales_context(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())
    database_file = tmp_path / "sales-api" / "test.db"
    engine = create_database_engine(f"sqlite:///{database_file.as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main_module, "engine", engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        session.add_all(
            [
                User(
                    email=OWNER_EMAIL,
                    password_hash=hash_password(OWNER_PASSWORD),
                    role="owner",
                ),
                User(
                    email=STAFF_EMAIL,
                    password_hash=hash_password(STAFF_PASSWORD),
                    role="staff",
                ),
                User(
                    email=TEMP_STAFF_EMAIL,
                    password_hash=hash_password(TEMP_STAFF_PASSWORD),
                    role="staff",
                    must_change_password=True,
                ),
            ]
        )
        session.commit()

    def override_get_db():
        with factory() as session:
            yield session

    main_module.app.dependency_overrides[get_db] = override_get_db
    from backend.app.api.v1.auth import get_auth_session_factory

    main_module.app.dependency_overrides[get_auth_session_factory] = lambda: factory
    try:
        with TestClient(main_module.app) as client:
            assert login_as(client, OWNER_EMAIL, OWNER_PASSWORD).status_code == 200
            yield client, factory
    finally:
        main_module.app.dependency_overrides.clear()
        engine.dispose()


def product_payload(sku="SALE-API-001", **overrides):
    payload = {
        "sku": sku,
        "name": f"Product {sku}",
        "unit": "item",
        "cost_price": "1.00",
        "selling_price": "2.00",
        "reorder_level": 0,
        "safety_stock": 0,
        "lead_time_days": 0,
    }
    payload.update(overrides)
    return payload


def create_product(client, sku="SALE-API-001", **overrides):
    response = client.post(
        "/api/v1/products",
        headers={"Origin": ORIGIN},
        json=product_payload(sku, **overrides),
    )
    assert response.status_code == 201
    return response.json()


def receive(client, product_id, quantity):
    response = client.post(
        "/api/v1/inventory/receive",
        headers={"Origin": ORIGIN},
        json={"product_id": product_id, "quantity": quantity},
    )
    assert response.status_code == 201


def login_as(client, email, password):
    return client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )


def post_sale(client, items, *, origin=ORIGIN, **overrides):
    headers = {"Origin": origin} if origin is not None else {}
    idempotency_key = overrides.pop("idempotency_key", None)
    if idempotency_key is not False:
        if idempotency_key is None:
            payload = {"items": items, **overrides}
            digest = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            idempotency_key = f"sale-api-{digest[:24]}"
        headers["Idempotency-Key"] = idempotency_key
    return client.post(
        "/api/v1/sales",
        headers=headers,
        json={"items": items, **overrides},
    )


def test_sales_creation_requires_owner_and_trusted_origin(sales_context):
    client, factory = sales_context
    payload = [{"product_id": 1, "quantity": "1.000", "unit_price": "2.00"}]

    client.cookies.clear()
    anonymous = post_sale(client, payload)
    assert anonymous.status_code == 401

    assert login_as(client, STAFF_EMAIL, STAFF_PASSWORD).status_code == 200
    staff = post_sale(client, payload)
    assert staff.status_code == 403

    assert login_as(client, OWNER_EMAIL, OWNER_PASSWORD).status_code == 200
    missing_origin = post_sale(client, payload, origin=None)
    untrusted_origin = post_sale(client, payload, origin="https://attacker.example")
    assert missing_origin.status_code == untrusted_origin.status_code == 403

    product_id = create_product(client)["id"]
    receive(client, product_id, "1.000")
    owner_sale = post_sale(
        client,
        [{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}],
    )
    assert owner_sale.status_code == 201
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        owner_id = session.scalar(select(User.id).where(User.email == OWNER_EMAIL))
        sale = session.scalar(select(Sale))
        assert sale is not None
        assert sale.created_by_user_id == owner_id


def test_client_cannot_supply_or_override_sale_actor(sales_context):
    client, factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "1.000")

    response = client.post(
        "/api/v1/sales",
        headers={"Origin": ORIGIN},
        json={
            "items": [
                {"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}
            ],
            "created_by_user_id": 999999,
        },
    )

    assert response.status_code == 422
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 0


def test_sales_creation_rejects_cross_site_request_without_mutating_inventory(sales_context):
    client, factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "2.000")

    with factory() as session:
        starting_movement_count = session.scalar(
            select(func.count()).select_from(StockMovement)
        )
        starting_balance = session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        )

    response = client.post(
        "/api/v1/sales",
        headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
        json={
            "items": [
                {"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}
            ]
        },
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Request origin is not allowed."}
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == starting_movement_count
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ) == starting_balance == Decimal("2.000")


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/api/v1/sales", None),
        ("get", "/api/v1/sales/999", None),
        (
            "post",
            "/api/v1/sales",
            {"items": [{"product_id": 1, "quantity": "1.000", "unit_price": "2.00"}]},
        ),
    ],
)
def test_sales_routes_reject_temporary_password_accounts(sales_context, method, path, payload):
    client, _ = sales_context
    assert login_as(client, TEMP_STAFF_EMAIL, TEMP_STAFF_PASSWORD).status_code == 200
    request = getattr(client, method)
    headers = {"Origin": ORIGIN} if method == "post" else None
    response = request(path, json=payload, headers=headers) if payload is not None else request(path)
    assert response.status_code == 403


def test_sales_history_requires_authentication(sales_context):
    client, _ = sales_context
    client.cookies.clear()

    assert client.get("/api/v1/sales").status_code == 401
    assert client.get("/api/v1/sales/1").status_code == 401


def test_staff_can_read_sales_history_and_detail(sales_context):
    client, _ = sales_context
    product = create_product(client)
    receive(client, product["id"], "1.000")
    sale = post_sale(
        client,
        [{"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}],
    )
    assert sale.status_code == 201

    assert login_as(client, STAFF_EMAIL, STAFF_PASSWORD).status_code == 200
    history = client.get("/api/v1/sales")
    detail = client.get(f"/api/v1/sales/{sale.json()['id']}")
    assert history.status_code == detail.status_code == 200
    assert history.json()["total"] == 1
    assert detail.json()["id"] == sale.json()["id"]


def test_create_multiline_sale_records_actual_prices_and_linked_issue_movements(sales_context):
    client, factory = sales_context
    first = create_product(client)
    second = create_product(client, "SALE-API-002")
    receive(client, first["id"], "3.000")
    receive(client, second["id"], "2.000")

    response = post_sale(
        client,
        [
            {"product_id": first["id"], "quantity": "1.125", "unit_price": "2.00"},
            {"product_id": second["id"], "quantity": "0.500", "unit_price": "3.01"},
        ],
        reference="receipt-42",
        sold_at="2025-05-01T12:00:00+02:00",
    )

    assert response.status_code == 201
    body = response.json()
    assert body["reference"] == "receipt-42"
    assert datetime.fromisoformat(body["sold_at"].replace("Z", "+00:00")) == datetime(
        2025, 5, 1, 10, 0, tzinfo=timezone.utc
    )
    assert body["total_amount"] == "3.76"
    assert [item["unit_price"] for item in body["items"]] == ["2.00", "3.01"]
    assert [item["line_total"] for item in body["items"]] == ["2.25", "1.51"]
    assert [item["product_name"] for item in body["items"]] == [first["name"], second["name"]]

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 2
        movements = session.scalars(
            select(StockMovement).where(StockMovement.movement_type == "ISSUE").order_by(StockMovement.id)
        ).all()
        items = session.scalars(select(SaleItem).order_by(SaleItem.id)).all()
        owner_id = session.scalar(select(User.id).where(User.email == OWNER_EMAIL))
        sale = session.scalar(select(Sale))
        assert sale is not None
        assert sale.created_by_user_id == owner_id
        assert len(movements) == len(items) == 2
        assert [movement.actor_user_id for movement in movements] == [owner_id, owner_id]
        assert [item.stock_movement_id for item in items] == [movement.id for movement in movements]
        assert [(movement.quantity_before, movement.quantity_after) for movement in movements] == [
            (Decimal("3.000"), Decimal("1.875")),
            (Decimal("2.000"), Decimal("1.500")),
        ]


@pytest.mark.parametrize(
    "line",
    [
        {"product_id": 1, "quantity": "0", "unit_price": "1.00"},
        {"product_id": 1, "quantity": "-1", "unit_price": "1.00"},
        {"product_id": 1, "quantity": "1.0001", "unit_price": "1.00"},
        {"product_id": 1, "quantity": "100000000000", "unit_price": "1.00"},
        {"product_id": 1, "quantity": "1.000", "unit_price": "-0.01"},
        {"product_id": 1, "quantity": "1.000", "unit_price": "1.001"},
    ],
)
def test_invalid_sale_line_returns_422(sales_context, line):
    client, _ = sales_context
    response = post_sale(client, [line])
    assert response.status_code == 422


def test_sale_requires_at_least_one_line_and_timezone_aware_sold_at(sales_context):
    client, _ = sales_context

    assert post_sale(client, []).status_code == 422
    assert post_sale(
        client,
        [{"product_id": 1, "quantity": "1.000", "unit_price": "1.00"}],
        sold_at="2025-05-01T12:00:00",
    ).status_code == 422


def test_sale_future_timestamp_cutoff_is_enforced_before_mutation(sales_context, monkeypatch):
    client, factory = sales_context
    import backend.app.services.sales as sales_service

    server_now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(sales_service, "_utc_now", lambda: server_now)
    product = create_product(client)
    receive(client, product["id"], "2.000")
    items = [{"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}]

    accepted = post_sale(
        client,
        items,
        sold_at=(server_now + timedelta(minutes=5)).isoformat(),
    )
    assert accepted.status_code == 201
    assert accepted.json()["sold_at"] == "2026-12-01T10:05:00Z"

    rejected = post_sale(
        client,
        items,
        sold_at=(server_now + timedelta(minutes=5, microseconds=1)).isoformat(),
    )
    assert rejected.status_code == 422
    assert rejected.json() == {
        "detail": "Sale timestamps cannot be more than five minutes in the future."
    }
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 1
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ) == Decimal("1.000")


def test_sale_rejects_line_and_header_totals_over_signed_64_bit_cents(sales_context):
    client, _ = sales_context
    maximum_quantity = "99999999999.999"
    maximum_price = "9999999999.99"
    assert post_sale(
        client,
        [{"product_id": 1, "quantity": maximum_quantity, "unit_price": maximum_price}],
    ).status_code == 422

    large_line = {
        "product_id": 1,
        "quantity": "5000000.000",
        "unit_price": maximum_price,
    }
    assert post_sale(client, [large_line, large_line]).status_code == 422


def test_unknown_product_returns_404_and_inactive_products_are_rejected_atomically(sales_context):
    client, factory = sales_context
    unknown = post_sale(
        client,
        [{"product_id": 999, "quantity": "1.000", "unit_price": "2.00"}],
    )
    assert unknown.status_code == 404

    active_product = create_product(client)
    inactive_product = create_product(client, "SALE-API-002")
    receive(client, active_product["id"], "2.000")
    receive(client, inactive_product["id"], "2.000")
    assert client.patch(
        f"/api/v1/products/{inactive_product['id']}",
        headers={"Origin": ORIGIN},
        json={"is_active": False},
    ).status_code == 200

    rejected_sales = [
        [{"product_id": inactive_product["id"], "quantity": "1.000", "unit_price": "1.75"}],
        [
            {"product_id": active_product["id"], "quantity": "1.000", "unit_price": "2.00"},
            {"product_id": inactive_product["id"], "quantity": "1.000", "unit_price": "1.75"},
        ],
    ]
    for items in rejected_sales:
        response = post_sale(client, items)
        assert response.status_code == 409
        assert response.json() == {"detail": "Inactive products cannot be sold."}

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
            active_product["id"]: Decimal("2.000"),
            inactive_product["id"]: Decimal("2.000"),
        }


def test_historical_sale_remains_readable_after_product_deactivation(sales_context):
    client, _factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "2.000")
    created = post_sale(
        client,
        [{"product_id": product["id"], "quantity": "1.000", "unit_price": "1.75"}],
    )
    assert created.status_code == 201
    original_sale = created.json()
    original_item = original_sale["items"][0].copy()

    deactivated = client.patch(
        f"/api/v1/products/{product['id']}",
        headers={"Origin": ORIGIN},
        json={"is_active": False},
    )
    assert deactivated.status_code == 200

    detail = client.get(f"/api/v1/sales/{original_sale['id']}")
    history = client.get("/api/v1/sales")
    assert detail.status_code == history.status_code == 200
    assert detail.json() == original_sale
    assert detail.json()["items"][0] == original_item
    assert history.json()["total"] == 1
    assert history.json()["items"][0] == original_sale


def test_insufficient_stock_returns_conflict_without_creating_sale(sales_context):
    client, factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "1.000")

    response = post_sale(
        client,
        [{"product_id": product["id"], "quantity": "1.001", "unit_price": "2.00"}],
    )

    assert response.status_code == 409
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(InventoryBalance.product_id == product["id"])
        ) == Decimal("1.000")


def test_later_line_failure_rolls_back_header_items_and_earlier_issue(sales_context):
    client, factory = sales_context
    first = create_product(client)
    second = create_product(client, "SALE-API-002")
    receive(client, first["id"], "5.000")
    receive(client, second["id"], "1.000")

    response = post_sale(
        client,
        [
            {"product_id": first["id"], "quantity": "2.000", "unit_price": "2.00"},
            {"product_id": second["id"], "quantity": "2.000", "unit_price": "3.00"},
        ],
    )

    assert response.status_code == 409
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 0
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 0
        assert session.scalar(select(func.count()).select_from(StockMovement)) == 2
        balances = session.scalars(select(InventoryBalance).order_by(InventoryBalance.product_id)).all()
        assert [balance.quantity_on_hand for balance in balances] == [
            Decimal("5.000"), Decimal("1.000")
        ]


def test_sales_history_detail_pagination_product_and_date_filters(sales_context):
    client, _ = sales_context
    first = create_product(client)
    second = create_product(client, "SALE-API-002")
    receive(client, first["id"], "5.000")
    receive(client, second["id"], "5.000")
    created = []
    for product_id, sold_at in (
        (first["id"], "2025-01-01T10:00:00+00:00"),
        (second["id"], "2025-01-02T10:00:00+00:00"),
        (first["id"], "2025-01-03T10:00:00+00:00"),
    ):
        result = post_sale(
            client,
            [{"product_id": product_id, "quantity": "1.000", "unit_price": "2.00"}],
            sold_at=sold_at,
        )
        assert result.status_code == 201
        created.append(result.json())

    product_history = client.get(f"/api/v1/sales?product_id={first['id']}&page_size=1")
    date_history = client.get(
        "/api/v1/sales?sold_from=2025-01-02T00:00:00Z&sold_before=2025-01-04T00:00:00Z"
    )
    detail = client.get(f"/api/v1/sales/{created[0]['id']}")
    paginated = client.get("/api/v1/sales?page=1&page_size=2")

    assert product_history.status_code == date_history.status_code == detail.status_code == paginated.status_code == 200
    assert product_history.json()["total"] == 2
    assert product_history.json()["items"][0]["id"] == created[2]["id"]
    assert date_history.json()["total"] == 2
    assert [item["id"] for item in date_history.json()["items"]] == [
        created[2]["id"], created[1]["id"]
    ]
    assert detail.json()["id"] == created[0]["id"]
    assert len(detail.json()["items"]) == 1
    assert len(paginated.json()["items"]) == 2
    assert paginated.json()["has_next"] is True


def test_sales_history_rejects_invalid_ranges_and_unknown_filters(sales_context):
    client, _ = sales_context
    assert client.get(
        "/api/v1/sales?sold_from=2025-01-02T00:00:00Z&sold_before=2025-01-02T00:00:00Z"
    ).status_code == 422
    assert client.get("/api/v1/sales?sold_from=2025-01-02T00:00:00").status_code == 422
    assert client.get("/api/v1/sales?product_id=999").status_code == 404
    assert client.get("/api/v1/sales/999").status_code == 404


def test_sales_are_append_only_and_openapi_routes_are_registered(sales_context):
    client, _ = sales_context
    product = create_product(client)
    receive(client, product["id"], "1.000")
    sale = post_sale(
        client,
        [{"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}],
    ).json()

    assert client.patch(f"/api/v1/sales/{sale['id']}", json={"reference": "changed"}).status_code == 405
    assert client.delete(f"/api/v1/sales/{sale['id']}").status_code == 405
    openapi = client.get("/openapi.json").json()
    assert "/api/v1/sales" in openapi["paths"]
    assert "/api/v1/sales/{sale_id}" in openapi["paths"]


def test_sale_idempotency_replay_and_payload_conflict(sales_context):
    client, factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "2.000")
    items = [{"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}]

    first = post_sale(client, items, idempotency_key="sale-idempotency-api-key")
    replay = post_sale(client, items, idempotency_key="sale-idempotency-api-key")
    conflict = post_sale(
        client,
        [{"product_id": product["id"], "quantity": "1.000", "unit_price": "3.00"}],
        idempotency_key="sale-idempotency-api-key",
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert conflict.status_code == 409

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 1
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ) == Decimal("1.000")
        sale = session.scalar(select(Sale))
        assert sale is not None
        assert sale.idempotency_key == "sale-idempotency-api-key"
        assert len(sale.idempotency_fingerprint or "") == 64


def test_sale_idempotency_key_validation(sales_context):
    client, _ = sales_context
    product = create_product(client)
    receive(client, product["id"], "1.000")
    items = [{"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}]

    assert post_sale(client, items, idempotency_key=False).status_code == 422
    assert post_sale(client, items, idempotency_key="").status_code == 422
    assert post_sale(client, items, idempotency_key="too-short").status_code == 422
    assert post_sale(client, items, idempotency_key="bad/key".ljust(16, "x")).status_code == 422
    assert post_sale(client, items, idempotency_key="x" * 129).status_code == 422


def test_concurrent_identical_sale_retries_create_one_sale(sales_context):
    client, factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "5.000")
    items = [{"product_id": product["id"], "quantity": "1.000", "unit_price": "2.00"}]
    key = "concurrent-identical-sale-key"
    worker_count = 4
    barrier = Barrier(worker_count)

    def submit():
        barrier.wait(timeout=10)
        return post_sale(client, items, idempotency_key=key).status_code

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        statuses = list(executor.map(lambda _: submit(), range(worker_count)))

    assert statuses.count(201) == 1
    assert statuses.count(200) == worker_count - 1

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 1
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 1
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ) == Decimal("4.000")


def test_concurrent_conflicting_sale_payloads_create_one_sale(sales_context):
    client, factory = sales_context
    product = create_product(client)
    receive(client, product["id"], "5.000")
    key = "concurrent-conflicting-sale-key"
    worker_count = 4
    barrier = Barrier(worker_count)

    def submit(quantity):
        barrier.wait(timeout=10)
        items = [{"product_id": product["id"], "quantity": quantity, "unit_price": "2.00"}]
        return post_sale(client, items, idempotency_key=key).status_code

    quantities = ["1.000", "2.000", "3.000", "4.000"]
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        statuses = list(executor.map(submit, quantities))

    assert statuses.count(201) == 1
    assert statuses.count(409) == worker_count - 1

    with factory() as session:
        sale = session.scalar(select(Sale))
        movement = session.scalar(
            select(StockMovement).where(StockMovement.movement_type == "ISSUE")
        )
        balance = session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        )
        assert sale is not None
        assert movement is not None
        assert session.scalar(select(func.count()).select_from(Sale)) == 1
        assert session.scalar(select(func.count()).select_from(SaleItem)) == 1
        assert session.scalar(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.movement_type == "ISSUE"
            )
        ) == 1
        assert balance == Decimal("5.000") - movement.quantity
        assert movement.quantity in (
            Decimal("1.000"),
            Decimal("2.000"),
            Decimal("3.000"),
            Decimal("4.000"),
        )
