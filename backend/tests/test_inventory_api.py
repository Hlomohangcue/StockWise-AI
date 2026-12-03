from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.app import main as main_module
from backend.app.database import Base, create_database_engine, get_db
from backend.app.models import InventoryBalance, Product, StockMovement, User
from backend.app.security.passwords import hash_password
from backend.app.security.rate_limit import LoginRateLimiter
from backend.app.services.inventory import InventoryActorRequiredError


ORIGIN = "https://stockwise.example.test"
OWNER_EMAIL = "owner@example.com"
OWNER_PASSWORD = "owner inventory password"
STAFF_EMAIL = "staff@example.com"
STAFF_PASSWORD = "staff inventory password"
TEMP_STAFF_EMAIL = "temporary-staff@example.com"
TEMP_STAFF_PASSWORD = "temporary staff password"


@pytest.fixture
def inventory_client(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())
    database_file = tmp_path / "inventory-api" / "test.db"
    engine = create_database_engine(f"sqlite:///{database_file.as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main_module, "engine", engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        session.add_all(
            [
                User(email=OWNER_EMAIL, password_hash=hash_password(OWNER_PASSWORD), role="owner"),
                User(email=STAFF_EMAIL, password_hash=hash_password(STAFF_PASSWORD), role="staff"),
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
        with TestClient(main_module.app, headers={"Origin": ORIGIN}) as client:
            assert login_as(client, OWNER_EMAIL, OWNER_PASSWORD).status_code == 200
            yield client
    finally:
        main_module.app.dependency_overrides.clear()
        engine.dispose()


def product_payload(**overrides):
    payload = {
        "sku": "INVENTORY-001",
        "name": "Inventory test product",
        "unit": "kg",
        "cost_price": "1.00",
        "selling_price": "2.00",
        "reorder_level": 0,
        "safety_stock": 0,
        "lead_time_days": 0,
    }
    payload.update(overrides)
    return payload


def create_product(client, **overrides):
    return client.post("/api/v1/products", json=product_payload(**overrides)).json()


def login_as(client, email, password):
    return client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )


def inventory_mutation_requests(product_id=1):
    return [
        (
            "post",
            "/api/v1/inventory/receive",
            {"product_id": product_id, "quantity": "1.000"},
        ),
        (
            "post",
            "/api/v1/inventory/issue",
            {"product_id": product_id, "quantity": "1.000"},
        ),
        (
            "post",
            "/api/v1/inventory/adjustments",
            {"product_id": product_id, "target_quantity": "3.000", "reason": "Count"},
        ),
    ]


def send_request(client, method, path, payload=None, *, headers=None):
    request = getattr(client, method)
    if payload is None:
        return request(path, headers=headers)
    return request(path, json=payload, headers=headers)


def test_anonymous_requests_are_rejected_for_all_inventory_routes(inventory_client):
    inventory_client.cookies.clear()
    requests = [
        ("get", "/api/v1/inventory/1/balance", None),
        ("get", "/api/v1/inventory/movements", None),
        ("get", "/api/v1/inventory/1/movements", None),
        *inventory_mutation_requests(),
    ]

    for method, path, payload in requests:
        assert send_request(inventory_client, method, path, payload).status_code == 401


def test_staff_can_read_all_inventory_routes(inventory_client):
    product = create_product(inventory_client)
    received = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "2.000"},
    )
    assert received.status_code == 201
    assert login_as(inventory_client, STAFF_EMAIL, STAFF_PASSWORD).status_code == 200

    responses = [
        inventory_client.get(f"/api/v1/inventory/{product['id']}/balance"),
        inventory_client.get("/api/v1/inventory/movements"),
        inventory_client.get(f"/api/v1/inventory/{product['id']}/movements"),
    ]

    assert [response.status_code for response in responses] == [200, 200, 200]


@pytest.mark.parametrize("auth_mode", ["staff", "untrusted_origin", "cross_site"])
def test_rejected_inventory_mutations_do_not_change_stock(inventory_client, auth_mode):
    product = create_product(inventory_client)
    received = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "2.000"},
    )
    assert received.status_code == 201
    if auth_mode == "staff":
        assert login_as(inventory_client, STAFF_EMAIL, STAFF_PASSWORD).status_code == 200
        headers = {"Origin": ORIGIN}
        expected_detail = "Owner access is required."
    elif auth_mode == "untrusted_origin":
        headers = {"Origin": "https://attacker.example"}
        expected_detail = "Request origin is not allowed."
    else:
        headers = {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"}
        expected_detail = "Request origin is not allowed."

    for method, path, payload in inventory_mutation_requests(product["id"]):
        response = send_request(inventory_client, method, path, payload, headers=headers)
        assert response.status_code == 403
        assert response.json() == {"detail": expected_detail}

    # The test fixture's database is isolated; inspect it through the app's
    # configured engine to prove rejected requests had no inventory effects.
    engine = main_module.engine
    with engine.connect() as connection:
        balance = connection.execute(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ).scalar_one()
        movement_count = connection.execute(
            select(func.count()).select_from(StockMovement)
        ).scalar_one()
    assert balance == Decimal("2.000")
    assert movement_count == 1


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/api/v1/inventory/1/balance", None),
        ("get", "/api/v1/inventory/movements", None),
        ("get", "/api/v1/inventory/1/movements", None),
        *inventory_mutation_requests(),
    ],
)
def test_temporary_password_staff_cannot_access_inventory_routes(
    inventory_client, method, path, payload
):
    assert login_as(inventory_client, TEMP_STAFF_EMAIL, TEMP_STAFF_PASSWORD).status_code == 200
    assert send_request(inventory_client, method, path, payload).status_code == 403


def test_receive_and_balance_for_new_product(inventory_client):
    product = create_product(inventory_client)

    response = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "2.375", "reference": "delivery-1"},
    )

    assert response.status_code == 201
    assert response.json()["balance"]["quantity_on_hand"] == "2.375"
    assert response.json()["movement"]["movement_type"] == "RECEIVE"
    assert response.json()["movement"]["quantity_before"] == "0.000"
    assert response.json()["movement"]["quantity_after"] == "2.375"
    assert response.json()["movement"]["reference"] == "delivery-1"

    balance = inventory_client.get(f"/api/v1/inventory/{product['id']}/balance")
    assert balance.status_code == 200
    assert balance.json()["quantity_on_hand"] == "2.375"


def test_balance_without_movement_is_zero_and_does_not_require_active_product(inventory_client):
    product = create_product(inventory_client, is_active=False)

    response = inventory_client.get(f"/api/v1/inventory/{product['id']}/balance")

    assert response.status_code == 200
    assert response.json()["quantity_on_hand"] == "0.000"
    assert response.json()["sku"] == product["sku"]


def test_receive_existing_inactive_product_is_allowed_and_documented_behavior(inventory_client):
    product = create_product(inventory_client, is_active=False)

    response = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "1.000"},
    )

    assert response.status_code == 201
    assert response.json()["balance"]["quantity_on_hand"] == "1.000"


def test_issue_updates_balance_and_rejects_insufficient_stock(inventory_client):
    product = create_product(inventory_client)
    inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "1.250"},
    )

    issued = inventory_client.post(
        "/api/v1/inventory/issue",
        json={"product_id": product["id"], "quantity": "1.250"},
    )
    rejected = inventory_client.post(
        "/api/v1/inventory/issue",
        json={"product_id": product["id"], "quantity": "0.001"},
    )

    assert issued.status_code == 201
    assert issued.json()["balance"]["quantity_on_hand"] == "0.000"
    with main_module.engine.connect() as connection:
        assert connection.execute(
            select(StockMovement.actor_user_id).where(
                StockMovement.movement_type == "ISSUE"
            )
        ).scalars().all() == [
            connection.execute(
                select(User.id).where(User.email == OWNER_EMAIL)
            ).scalar_one()
        ]
    assert rejected.status_code == 409
    assert "internal" not in rejected.json()["detail"].lower()


@pytest.mark.parametrize(
    ("path", "payload", "movement_type", "initial_quantity"),
    [
        (
            "/api/v1/inventory/receive",
            {"quantity": "1.000"},
            "RECEIVE",
            None,
        ),
        (
            "/api/v1/inventory/issue",
            {"quantity": "1.000"},
            "ISSUE",
            "2.000",
        ),
        (
            "/api/v1/inventory/adjustments",
            {"target_quantity": "1.000", "reason": "Count"},
            "ADJUSTMENT",
            "2.000",
        ),
    ],
)
def test_manual_inventory_operations_record_authenticated_owner(
    inventory_client, path, payload, movement_type, initial_quantity
):
    product = create_product(inventory_client)
    if initial_quantity is not None:
        received = inventory_client.post(
            "/api/v1/inventory/receive",
            json={"product_id": product["id"], "quantity": initial_quantity},
        )
        assert received.status_code == 201

    response = inventory_client.post(
        path,
        json={"product_id": product["id"], **payload},
    )

    assert response.status_code == 201
    assert "actor_user_id" not in response.json()["movement"]
    with main_module.engine.connect() as connection:
        owner_id = connection.execute(
            select(User.id).where(User.email == OWNER_EMAIL)
        ).scalar_one()
        movement = connection.execute(
            select(StockMovement.actor_user_id, StockMovement.movement_type)
            .where(StockMovement.product_id == product["id"])
            .order_by(StockMovement.id.desc())
            .limit(1)
        ).one()
    assert movement == (owner_id, movement_type)


@pytest.mark.parametrize(
    ("path", "payload", "initial_quantity"),
    [
        ("/api/v1/inventory/receive", {"quantity": "1.000"}, None),
        ("/api/v1/inventory/issue", {"quantity": "1.000"}, "2.000"),
        (
            "/api/v1/inventory/adjustments",
            {"target_quantity": "1.000", "reason": "Count"},
            "2.000",
        ),
    ],
)
def test_manual_inventory_operations_reject_client_actor_identity(
    inventory_client, path, payload, initial_quantity
):
    product = create_product(inventory_client)
    if initial_quantity is not None:
        inventory_client.post(
            "/api/v1/inventory/receive",
            json={"product_id": product["id"], "quantity": initial_quantity},
        )

    with main_module.engine.connect() as connection:
        before = connection.execute(
            select(StockMovement.id, StockMovement.actor_user_id)
            .where(StockMovement.product_id == product["id"])
            .order_by(StockMovement.id)
        ).all()
    response = inventory_client.post(
        path,
        json={"product_id": product["id"], **payload, "actor_user_id": 999999},
    )
    with main_module.engine.connect() as connection:
        after = connection.execute(
            select(StockMovement.id, StockMovement.actor_user_id)
            .where(StockMovement.product_id == product["id"])
            .order_by(StockMovement.id)
        ).all()

    assert response.status_code == 422
    assert before == after


def test_actor_trigger_failure_returns_safe_conflict(inventory_client, monkeypatch):
    import backend.app.api.v1.inventory as inventory_routes

    def reject_missing_actor(*_args, **_kwargs):
        raise InventoryActorRequiredError

    monkeypatch.setattr(inventory_routes, "receive_stock", reject_missing_actor)
    product = create_product(inventory_client)
    response = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "1.000"},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Inventory movement actor could not be recorded. Retry the operation."
    }


@pytest.mark.parametrize("quantity", ["0", "-1", "0.0001", "100000000000"])
def test_movement_rejects_invalid_or_overprecision_quantity(inventory_client, quantity):
    product = create_product(inventory_client)

    response = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": quantity},
    )

    assert response.status_code == 422


def test_movement_and_balance_endpoints_return_not_found_for_missing_product(inventory_client):
    receive = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": 999, "quantity": "1.000"},
    )

    assert receive.status_code == 404
    assert inventory_client.get("/api/v1/inventory/999/balance").status_code == 404
    assert inventory_client.get("/api/v1/inventory/999/movements").status_code == 404


def test_adjustment_increase_decrease_reason_and_no_op(inventory_client):
    product = create_product(inventory_client)
    url = "/api/v1/inventory/adjustments"

    increased = inventory_client.post(
        url,
        json={"product_id": product["id"], "target_quantity": "3.250", "reason": "Opening count"},
    )
    decreased = inventory_client.post(
        url,
        json={"product_id": product["id"], "target_quantity": "2.000", "reason": "Count correction"},
    )
    unchanged = inventory_client.post(
        url,
        json={"product_id": product["id"], "target_quantity": "2.000", "reason": "Count confirmed"},
    )

    assert increased.status_code == decreased.status_code == 201
    assert increased.json()["movement"]["quantity"] == "3.250"
    assert decreased.json()["movement"]["quantity"] == "1.250"
    assert decreased.json()["movement"]["quantity_before"] == "3.250"
    assert decreased.json()["movement"]["quantity_after"] == "2.000"
    assert unchanged.status_code == 200
    assert unchanged.json()["movement"] is None
    assert unchanged.json()["balance"]["quantity_on_hand"] == "2.000"


def test_adjustment_requires_reason_and_nonnegative_target(inventory_client):
    product = create_product(inventory_client)

    missing_reason = inventory_client.post(
        "/api/v1/inventory/adjustments",
        json={"product_id": product["id"], "target_quantity": "1.000"},
    )
    blank_reason = inventory_client.post(
        "/api/v1/inventory/adjustments",
        json={"product_id": product["id"], "target_quantity": "1.000", "reason": "   "},
    )
    negative = inventory_client.post(
        "/api/v1/inventory/adjustments",
        json={"product_id": product["id"], "target_quantity": "-0.001", "reason": "Count"},
    )

    assert missing_reason.status_code == blank_reason.status_code == negative.status_code == 422


def test_inventory_operations_continue_for_product_with_locked_unit(inventory_client):
    product = create_product(inventory_client)
    initial_receive = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "2.000"},
    )
    assert initial_receive.status_code == 201
    with main_module.engine.connect() as connection:
        initial_movement_ids = set(
            connection.execute(
            select(StockMovement.id).where(StockMovement.product_id == product["id"])
            ).scalars().all()
        )

    rejected_unit_change = inventory_client.patch(
        f"/api/v1/products/{product['id']}", json={"unit": "each"}
    )
    received = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": "1.000"},
    )
    issued = inventory_client.post(
        "/api/v1/inventory/issue",
        json={"product_id": product["id"], "quantity": "0.500"},
    )
    adjusted = inventory_client.post(
        "/api/v1/inventory/adjustments",
        json={"product_id": product["id"], "target_quantity": "2.000", "reason": "Count"},
    )

    assert rejected_unit_change.status_code == 409
    assert received.status_code == issued.status_code == adjusted.status_code == 201
    assert received.json()["balance"]["quantity_on_hand"] == "3.000"
    assert issued.json()["balance"]["quantity_on_hand"] == "2.500"
    assert adjusted.json()["balance"]["quantity_on_hand"] == "2.000"
    with main_module.engine.connect() as connection:
        product_unit = connection.execute(
            select(Product.unit).where(Product.id == product["id"])
        ).scalar_one()
        movement_ids = set(
            connection.execute(
                select(StockMovement.id).where(StockMovement.product_id == product["id"])
            ).scalars().all()
        )
        movement_count = connection.execute(
            select(func.count()).select_from(StockMovement).where(
                StockMovement.product_id == product["id"]
            )
        ).scalar_one()
    assert product_unit == product["unit"]
    assert initial_movement_ids.issubset(movement_ids)
    assert movement_count == 4


def test_movement_history_is_newest_first_filterable_and_paginated(inventory_client):
    first_product = create_product(inventory_client)
    second_product = create_product(inventory_client, sku="INVENTORY-002")
    for product, quantity in ((first_product, "1.000"), (second_product, "2.000"), (first_product, "3.000")):
        inventory_client.post(
            "/api/v1/inventory/receive",
            json={"product_id": product["id"], "quantity": quantity},
        )

    product_history = inventory_client.get(
        f"/api/v1/inventory/{first_product['id']}/movements?page=1&page_size=1"
    )
    global_history = inventory_client.get("/api/v1/inventory/movements?page=1&page_size=2")
    filtered_history = inventory_client.get(
        f"/api/v1/inventory/movements?product_id={second_product['id']}"
    )

    assert product_history.status_code == global_history.status_code == filtered_history.status_code == 200
    assert product_history.json()["total"] == 2
    assert product_history.json()["items"][0]["quantity"] == "3.000"
    assert product_history.json()["has_next"] is True
    assert len(global_history.json()["items"]) == 2
    assert global_history.json()["items"][0]["id"] > global_history.json()["items"][1]["id"]
    assert filtered_history.json()["total"] == 1
    assert filtered_history.json()["items"][0]["product_id"] == second_product["id"]


def test_movement_history_has_no_edit_or_delete_api_routes(inventory_client):
    product = create_product(inventory_client)
    receive = inventory_client.post(
        "/api/v1/inventory/receive",
        json={"product_id": product["id"], "quantity": Decimal("1.000").to_eng_string()},
    )
    movement_id = receive.json()["movement"]["id"]

    assert inventory_client.patch(f"/api/v1/inventory/movements/{movement_id}", json={"reason": "changed"}).status_code == 404
    assert inventory_client.delete(f"/api/v1/inventory/movements/{movement_id}").status_code == 404
