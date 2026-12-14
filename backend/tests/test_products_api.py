from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

from backend.app import main as main_module
from backend.app.database import Base, create_database_engine, get_db
from backend.app.models import InventoryBalance, Product, StockMovement, User
from backend.app.security.passwords import hash_password
from backend.app.security.rate_limit import LoginRateLimiter
from backend.app.schemas.product import ProductUpdate
from backend.app.services.inventory import receive_stock, run_inventory_write_transaction
from backend.app.services.products import (
    ProductUnitImmutableError,
    ProductUpdateBusyError,
    update_product,
)


ORIGIN = "https://stockwise.example.test"
OWNER_EMAIL = "owner@example.com"
OWNER_PASSWORD = "owner products password"
STAFF_EMAIL = "staff@example.com"
STAFF_PASSWORD = "staff products password"
TEMP_STAFF_EMAIL = "temporary-staff@example.com"
TEMP_STAFF_PASSWORD = "temporary staff password"
TEST_OWNER_ID = 1


@pytest.fixture
def test_database(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())
    database_file = tmp_path / "product-api" / "test.db"
    test_engine = create_database_engine(f"sqlite:///{database_file.as_posix()}")
    Base.metadata.create_all(test_engine)
    monkeypatch.setattr(main_module, "engine", test_engine)
    factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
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
        yield factory
    finally:
        main_module.app.dependency_overrides.clear()
        test_engine.dispose()


@pytest.fixture
def client(test_database):
    with TestClient(main_module.app, headers={"Origin": ORIGIN}) as test_client:
        assert login_as(test_client, OWNER_EMAIL, OWNER_PASSWORD).status_code == 200
        yield test_client


def product_payload(**overrides):
    payload = {
        "sku": "SKU-001",
        "name": "Tea",
        "description": "Black tea",
        "category": "Beverages",
        "unit": "box",
        "cost_price": "1.25",
        "selling_price": "2.50",
        "reorder_level": 5,
        "safety_stock": 2,
        "lead_time_days": 3,
    }
    payload.update(overrides)
    return payload


def create_product(client, **overrides):
    return client.post("/api/v1/products", json=product_payload(**overrides))


def login_as(client, email, password):
    return client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )


def product_mutation_requests(product_id=1):
    return [
        ("post", "/api/v1/products", product_payload(sku="DENIED-NEW")),
        ("patch", f"/api/v1/products/{product_id}", {"name": "Unauthorized edit"}),
        ("delete", f"/api/v1/products/{product_id}", None),
    ]


def send_request(client, method, path, payload=None, *, headers=None):
    request = getattr(client, method)
    if payload is None:
        return request(path, headers=headers)
    return request(path, json=payload, headers=headers)


def test_anonymous_requests_are_rejected_for_all_product_routes(client):
    client.cookies.clear()
    requests = [
        ("get", "/api/v1/products", None),
        ("get", "/api/v1/products/1", None),
        *product_mutation_requests(),
    ]

    for method, path, payload in requests:
        assert send_request(client, method, path, payload).status_code == 401


def test_staff_can_read_product_list_and_detail(client):
    product = create_product(client).json()
    assert login_as(client, STAFF_EMAIL, STAFF_PASSWORD).status_code == 200

    listing = client.get("/api/v1/products")
    detail = client.get(f"/api/v1/products/{product['id']}")

    assert listing.status_code == detail.status_code == 200
    assert listing.json()["total"] == 1
    assert detail.json()["id"] == product["id"]


@pytest.mark.parametrize("auth_mode", ["staff", "untrusted_origin", "cross_site"])
def test_rejected_product_mutations_leave_product_data_unchanged(client, test_database, auth_mode):
    original = create_product(client).json()
    if auth_mode == "staff":
        assert login_as(client, STAFF_EMAIL, STAFF_PASSWORD).status_code == 200
        headers = {"Origin": ORIGIN}
        expected_detail = "Owner access is required."
    elif auth_mode == "untrusted_origin":
        headers = {"Origin": "https://attacker.example"}
        expected_detail = "Request origin is not allowed."
    else:
        headers = {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"}
        expected_detail = "Request origin is not allowed."

    for method, path, payload in product_mutation_requests(original["id"]):
        response = send_request(client, method, path, payload, headers=headers)
        assert response.status_code == 403
        assert response.json() == {"detail": expected_detail}

    with test_database() as session:
        products = session.scalars(select(Product).order_by(Product.id)).all()
        assert len(products) == 1
        assert products[0].id == original["id"]
        assert products[0].name == original["name"]
        assert products[0].is_active is True


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/api/v1/products", None),
        ("get", "/api/v1/products/1", None),
        ("post", "/api/v1/products", product_payload(sku="TEMP-NEW")),
        ("patch", "/api/v1/products/1", {"name": "Temporary edit"}),
        ("delete", "/api/v1/products/1", None),
    ],
)
def test_temporary_password_staff_cannot_access_product_routes(client, method, path, payload):
    assert login_as(client, TEMP_STAFF_EMAIL, TEMP_STAFF_PASSWORD).status_code == 200
    assert send_request(client, method, path, payload).status_code == 403


def test_create_product_returns_created_product_with_decimal_values(client):
    response = create_product(client)

    assert response.status_code == 201
    assert response.json()["id"] == 1
    assert response.json()["sku"] == "SKU-001"
    assert response.json()["cost_price"] == "1.25"
    assert response.json()["selling_price"] == "2.50"
    assert response.json()["is_active"] is True
    assert response.json()["created_at"]
    assert response.json()["updated_at"]
    assert "stock" not in response.json()


def test_duplicate_sku_returns_conflict(client):
    assert create_product(client).status_code == 201

    response = create_product(client, name="Another product")

    assert response.status_code == 409
    assert response.json()["detail"] == "A product with this SKU already exists."


def test_product_listing_supports_pagination_and_total_information(client):
    for sku in ("SKU-001", "SKU-002", "SKU-003"):
        assert create_product(client, sku=sku).status_code == 201

    response = client.get("/api/v1/products?page=2&page_size=2")
    body = response.json()

    assert response.status_code == 200
    assert len(body["items"]) == 1
    assert body["items"][0]["sku"] == "SKU-003"
    assert body["total"] == 3
    assert body["page"] == 2
    assert body["page_size"] == 2
    assert body["total_pages"] == 2
    assert body["has_next"] is False
    assert body["has_previous"] is True


def test_product_listing_can_filter_active_and_inactive_products(client):
    active = create_product(client).json()
    inactive = create_product(client, sku="SKU-002").json()
    assert client.patch(f"/api/v1/products/{inactive['id']}", json={"is_active": False}).status_code == 200

    active_response = client.get("/api/v1/products?is_active=true")
    inactive_response = client.get("/api/v1/products?is_active=false")

    assert active_response.status_code == inactive_response.status_code == 200
    assert [item["id"] for item in active_response.json()["items"]] == [active["id"]]
    assert [item["id"] for item in inactive_response.json()["items"]] == [inactive["id"]]
    assert active_response.json()["total"] == inactive_response.json()["total"] == 1


def test_retrieve_existing_and_nonexistent_product(client):
    created = create_product(client).json()

    existing_response = client.get(f"/api/v1/products/{created['id']}")
    missing_response = client.get("/api/v1/products/999")

    assert existing_response.status_code == 200
    assert existing_response.json()["id"] == created["id"]
    assert missing_response.status_code == 404


def test_retrieve_inactive_product_after_deactivation(client):
    created = create_product(client).json()

    delete_response = client.delete(f"/api/v1/products/{created['id']}")
    retrieve_response = client.get(f"/api/v1/products/{created['id']}")

    assert delete_response.status_code == 200
    assert retrieve_response.status_code == 200
    assert retrieve_response.json()["id"] == created["id"]
    assert retrieve_response.json()["is_active"] is False


def test_patch_nonexistent_product_returns_not_found(client):
    response = client.patch("/api/v1/products/999", json={"name": "Missing product"})

    assert response.status_code == 404


def test_patch_updates_only_supplied_fields(client):
    created = create_product(client).json()

    response = client.patch(f"/api/v1/products/{created['id']}", json={"name": "Green tea"})

    assert response.status_code == 200
    updated = response.json()
    assert updated["name"] == "Green tea"
    assert updated["sku"] == created["sku"]
    assert updated["unit"] == created["unit"]
    assert updated["cost_price"] == created["cost_price"]
    assert updated["created_at"] == created["created_at"]


@pytest.mark.parametrize(
    "payload",
    [
        product_payload(cost_price="-0.01"),
        product_payload(selling_price="-1"),
        product_payload(reorder_level=-1),
        product_payload(safety_stock=-1),
        product_payload(lead_time_days=-1),
        product_payload(sku="   "),
        {key: value for key, value in product_payload().items() if key != "name"},
        product_payload(id=123),
    ],
)
def test_invalid_product_data_returns_validation_error(client, payload):
    response = client.post("/api/v1/products", json=payload)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "patch",
    [{}, {"name": None}, {"cost_price": -1}, {"id": 5}, {"created_at": "2024-01-01T00:00:00"}],
)
def test_invalid_patch_data_returns_validation_error(client, patch):
    created = create_product(client).json()

    response = client.patch(f"/api/v1/products/{created['id']}", json=patch)

    assert response.status_code == 422


def test_patch_null_unit_returns_validation_error_without_changing_unit(client, test_database):
    created = create_product(client).json()

    response = client.patch(
        f"/api/v1/products/{created['id']}",
        json={"unit": None},
    )

    assert response.status_code == 422
    with test_database() as session:
        stored = session.get(Product, created["id"])
        assert stored is not None
        assert stored.unit == created["unit"]


def test_patch_duplicate_sku_returns_conflict(client):
    first = create_product(client).json()
    second = create_product(client, sku="SKU-002").json()

    response = client.patch(f"/api/v1/products/{second['id']}", json={"sku": first["sku"]})

    assert response.status_code == 409


def test_duplicate_sku_rolls_back_session_and_allows_subsequent_create(client, test_database):
    original = create_product(client).json()
    session_factory_override = main_module.app.dependency_overrides[get_db]

    with test_database() as session:
        def use_same_session():
            yield session

        main_module.app.dependency_overrides[get_db] = use_same_session
        try:
            duplicate_response = create_product(client, name="Duplicate SKU")
            subsequent_response = create_product(
                client,
                sku="SKU-002",
                name="Valid subsequent product",
            )

            assert duplicate_response.status_code == 409
            assert subsequent_response.status_code == 201
            assert subsequent_response.json()["sku"] == "SKU-002"

            original_after_failure = session.get(Product, original["id"])
            assert original_after_failure is not None
            assert original_after_failure.sku == original["sku"]
            assert original_after_failure.name == original["name"]
        finally:
            main_module.app.dependency_overrides[get_db] = session_factory_override


def test_delete_deactivates_and_preserves_database_record(client, test_database):
    created = create_product(client).json()

    response = client.delete(f"/api/v1/products/{created['id']}")

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    with test_database() as session:
        stored_product = session.scalar(select(Product).where(Product.id == created["id"]))
        assert stored_product is not None
        assert stored_product.is_active is False


def test_delete_nonexistent_product_returns_not_found(client):
    assert client.delete("/api/v1/products/999").status_code == 404


def test_list_query_parameters_are_validated(client):
    assert client.get("/api/v1/products?page=0").status_code == 422
    assert client.get("/api/v1/products?page_size=101").status_code == 422


def test_product_response_prices_are_decimal_compatible(client):
    response = create_product(client, cost_price=Decimal("12.30").to_eng_string())

    assert response.status_code == 201
    assert response.json()["cost_price"] == "12.30"


def test_unit_change_is_allowed_without_balance_or_movement_history(client):
    product = create_product(client).json()

    response = client.patch(f"/api/v1/products/{product['id']}", json={"unit": "carton"})

    assert response.status_code == 200
    assert response.json()["unit"] == "carton"


@pytest.mark.parametrize("history_state", ["zero_balance", "nonzero_balance", "movement_only", "both"])
def test_unit_change_is_rejected_when_balance_or_movement_history_exists(
    client, test_database, history_state
):
    product = create_product(client).json()
    with test_database() as session:
        if history_state in {"zero_balance", "both"}:
            session.add(
                InventoryBalance(
                    product_id=product["id"], quantity_on_hand=Decimal("0.000")
                )
            )
        elif history_state == "nonzero_balance":
            session.add(
                InventoryBalance(
                    product_id=product["id"], quantity_on_hand=Decimal("1.000")
                )
            )
        if history_state in {"movement_only", "both"}:
            session.add(
                StockMovement(
                    actor_user_id=TEST_OWNER_ID,
                    product_id=product["id"],
                    movement_type="RECEIVE",
                    quantity=Decimal("1.000"),
                    quantity_before=Decimal("0.000"),
                    quantity_after=Decimal("1.000"),
                )
            )
        session.commit()

    response = client.patch(
        f"/api/v1/products/{product['id']}",
        json={"unit": "carton", "name": "Changed name"},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Product unit cannot be changed after inventory history exists."
    }
    with test_database() as session:
        stored = session.get(Product, product["id"])
        assert stored is not None
        assert stored.unit == product["unit"]
        assert stored.name == product["name"]


@pytest.mark.parametrize(
    ("movement_type", "quantity_before", "quantity_after", "reason"),
    [
        ("RECEIVE", Decimal("0.000"), Decimal("1.000"), None),
        ("ISSUE", Decimal("1.000"), Decimal("0.000"), None),
        ("ADJUSTMENT", Decimal("0.000"), Decimal("1.000"), "Count correction"),
    ],
)
def test_any_movement_type_locks_product_unit(
    client, test_database, movement_type, quantity_before, quantity_after, reason
):
    product = create_product(client).json()
    with test_database() as session:
        session.add(
            StockMovement(
                actor_user_id=TEST_OWNER_ID,
                product_id=product["id"],
                movement_type=movement_type,
                quantity=abs(quantity_after - quantity_before),
                quantity_before=quantity_before,
                quantity_after=quantity_after,
                reason=reason,
            )
        )
        session.commit()

    response = client.patch(
        f"/api/v1/products/{product['id']}", json={"unit": "carton"}
    )

    assert response.status_code == 409
    with test_database() as session:
        stored = session.get(Product, product["id"])
        assert stored is not None
        assert stored.unit == product["unit"]


def test_same_unit_and_unrelated_fields_remain_editable_with_inventory_history(
    client, test_database
):
    product = create_product(client).json()
    with test_database() as session:
        session.add(
            InventoryBalance(
                product_id=product["id"], quantity_on_hand=Decimal("0.000")
            )
        )
        session.commit()

    for payload in (
        {"unit": product["unit"]},
        {"name": "Updated tea"},
        {"description": "Updated description"},
        {"reorder_level": 9},
        {"name": "Tea final", "description": "Final description", "reorder_level": 11},
    ):
        response = client.patch(f"/api/v1/products/{product['id']}", json=payload)
        assert response.status_code == 200
        assert response.json()["unit"] == product["unit"]

    with test_database() as session:
        stored = session.get(Product, product["id"])
        assert stored is not None
        assert stored.unit == product["unit"]
        assert stored.name == "Tea final"
        assert stored.description == "Final description"
        assert stored.reorder_level == 11


def test_unlocked_product_accepts_unit_and_other_fields_atomically(client):
    product = create_product(client).json()

    response = client.patch(
        f"/api/v1/products/{product['id']}",
        json={"unit": "carton", "name": "Tea cartons"},
    )

    assert response.status_code == 200
    assert response.json()["unit"] == "carton"
    assert response.json()["name"] == "Tea cartons"


def test_sqlite_busy_unit_update_returns_safe_conflict(client, monkeypatch):
    import backend.app.api.v1.products as product_routes

    product = create_product(client).json()

    def busy_update(*_args, **_kwargs):
        raise ProductUpdateBusyError

    monkeypatch.setattr(product_routes, "update_product", busy_update)
    response = client.patch(
        f"/api/v1/products/{product['id']}", json={"unit": "carton"}
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Product is being updated. Retry the request."}


def test_inventory_history_wins_concurrent_unit_change_and_trigger_blocks_patch(client, test_database):
    product = create_product(client).json()
    inventory_written = Event()
    release_inventory = Event()

    def write_inventory_then_pause():
        with test_database() as session:
            def operation():
                session.add(
                    InventoryBalance(
                        product_id=product["id"], quantity_on_hand=Decimal("1.000")
                    )
                )
                session.add(
                    StockMovement(
                        actor_user_id=TEST_OWNER_ID,
                        product_id=product["id"],
                        movement_type="RECEIVE",
                        quantity=Decimal("1.000"),
                        quantity_before=Decimal("0.000"),
                        quantity_after=Decimal("1.000"),
                    )
                )
                session.flush()
                inventory_written.set()
                assert release_inventory.wait(timeout=5)

            run_inventory_write_transaction(session, operation)

    def attempt_unit_change_during_inventory_write():
        with test_database() as session:
            session.connection().exec_driver_sql("PRAGMA busy_timeout=100")
            try:
                update_product(
                    session,
                    product["id"],
                    ProductUpdate(unit="carton", name="Should roll back"),
                )
            except (ProductUnitImmutableError, ProductUpdateBusyError) as error:
                return error
            raise AssertionError("Concurrent unit change unexpectedly succeeded.")

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            inventory_future = executor.submit(write_inventory_then_pause)
            assert inventory_written.wait(timeout=5)
            unit_change_future = executor.submit(attempt_unit_change_during_inventory_write)
            concurrent_error = unit_change_future.result(timeout=5)
            release_inventory.set()
            inventory_future.result(timeout=10)
    finally:
        release_inventory.set()

    assert isinstance(concurrent_error, ProductUpdateBusyError)
    response = client.patch(
        f"/api/v1/products/{product['id']}",
        json={"unit": "carton", "name": "Should remain unchanged"},
    )
    assert response.status_code == 409
    assert response.json() == {
        "detail": "Product unit cannot be changed after inventory history exists."
    }
    with test_database() as session:
        stored = session.get(Product, product["id"])
        assert stored is not None
        assert stored.unit == product["unit"]
        assert stored.name == product["name"]
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ) == Decimal("1.000")
        assert session.scalar(
            select(StockMovement.id).where(StockMovement.product_id == product["id"])
        ) is not None


def test_product_unit_change_wins_before_inventory_write_and_new_unit_is_used(
    client, test_database
):
    product = create_product(client).json()
    product_update_executed = Event()
    release_product_update = Event()
    inventory_begin_attempted = Event()
    engine = main_module.engine

    def pause_product_update(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("UPDATE PRODUCTS"):
            product_update_executed.set()
            assert release_product_update.wait(timeout=5)

    def observe_inventory_begin(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.strip().upper() == "BEGIN IMMEDIATE":
            inventory_begin_attempted.set()

    event.listen(engine, "after_cursor_execute", pause_product_update)
    event.listen(engine, "before_cursor_execute", observe_inventory_begin)

    def receive_after_unit_update():
        with test_database() as session:
            return receive_stock(
                session,
                product_id=product["id"],
                quantity=Decimal("1.000"),
                actor_user_id=TEST_OWNER_ID,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            patch_future = executor.submit(
                client.patch,
                f"/api/v1/products/{product['id']}",
                json={"unit": "carton"},
            )
            assert product_update_executed.wait(timeout=5)
            inventory_future = executor.submit(receive_after_unit_update)
            assert inventory_begin_attempted.wait(timeout=5)
            release_product_update.set()
            response = patch_future.result(timeout=10)
            inventory_result = inventory_future.result(timeout=10)
    finally:
        release_product_update.set()
        event.remove(engine, "after_cursor_execute", pause_product_update)
        event.remove(engine, "before_cursor_execute", observe_inventory_begin)

    assert response.status_code == 200
    assert response.json()["unit"] == "carton"
    assert inventory_result.product.unit == "carton"
    assert inventory_result.quantity_on_hand == Decimal("1.000")
    with test_database() as session:
        assert session.scalar(
            select(Product.unit).where(Product.id == product["id"])
        ) == "carton"
        assert session.scalar(
            select(InventoryBalance.quantity_on_hand).where(
                InventoryBalance.product_id == product["id"]
            )
        ) == Decimal("1.000")


def _persisted_thresholds(test_database, product_id):
    """Read the three threshold columns straight from the ORM for SQL-level assertions."""
    with test_database() as session:
        row = session.execute(
            select(
                Product.reorder_level,
                Product.safety_stock,
                Product.lead_time_days,
            ).where(Product.id == product_id)
        ).one()
    return tuple(row)


def test_patch_null_thresholds_persist_as_sql_null_and_preserve_other_fields(client, test_database):
    created = create_product(
        client, reorder_level=5, safety_stock=2, lead_time_days=3
    ).json()
    product_id = created["id"]

    response = client.patch(
        f"/api/v1/products/{product_id}",
        json={"reorder_level": None, "safety_stock": None, "lead_time_days": None},
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["reorder_level"], body["safety_stock"], body["lead_time_days"]) == (None, None, None)
    assert body["sku"] == created["sku"]
    assert body["name"] == created["name"]
    assert body["unit"] == created["unit"]
    assert body["cost_price"] == created["cost_price"]
    assert body["selling_price"] == created["selling_price"]
    assert body["is_active"] == created["is_active"]
    assert _persisted_thresholds(test_database, product_id) == (None, None, None)

    detail = client.get(f"/api/v1/products/{product_id}").json()
    assert (
        detail["reorder_level"],
        detail["safety_stock"],
        detail["lead_time_days"],
    ) == (None, None, None)


def test_patch_zero_thresholds_persist_as_zero_and_not_null(client, test_database):
    created = create_product(
        client, reorder_level=7, safety_stock=4, lead_time_days=2
    ).json()
    product_id = created["id"]

    response = client.patch(
        f"/api/v1/products/{product_id}",
        json={"reorder_level": 0, "safety_stock": 0, "lead_time_days": 0},
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["reorder_level"], body["safety_stock"], body["lead_time_days"]) == (0, 0, 0)
    assert body["sku"] == created["sku"]
    assert body["unit"] == created["unit"]
    assert _persisted_thresholds(test_database, product_id) == (0, 0, 0)

    detail = client.get(f"/api/v1/products/{product_id}").json()
    assert (
        detail["reorder_level"],
        detail["safety_stock"],
        detail["lead_time_days"],
    ) == (0, 0, 0)


def test_patch_partial_threshold_updates_leave_omitted_thresholds_unchanged(client, test_database):
    created = create_product(
        client, reorder_level=7, safety_stock=4, lead_time_days=2
    ).json()
    product_id = created["id"]

    first = client.patch(
        f"/api/v1/products/{product_id}", json={"safety_stock": 9}
    ).json()
    assert (first["reorder_level"], first["safety_stock"], first["lead_time_days"]) == (7, 9, 2)
    assert _persisted_thresholds(test_database, product_id) == (7, 9, 2)

    second = client.patch(
        f"/api/v1/products/{product_id}", json={"reorder_level": None}
    ).json()
    assert (
        second["reorder_level"],
        second["safety_stock"],
        second["lead_time_days"],
    ) == (None, 9, 2)
    assert _persisted_thresholds(test_database, product_id) == (None, 9, 2)


@pytest.mark.parametrize("field", ["reorder_level", "safety_stock", "lead_time_days"])
@pytest.mark.parametrize("value", [-1, "abc"])
def test_patch_invalid_threshold_values_are_rejected_and_leave_data_unchanged(
    client, test_database, field, value
):
    created = create_product(
        client, reorder_level=6, safety_stock=3, lead_time_days=1
    ).json()
    product_id = created["id"]
    before = _persisted_thresholds(test_database, product_id)

    response = client.patch(
        f"/api/v1/products/{product_id}", json={field: value}
    )

    assert response.status_code == 422
    assert _persisted_thresholds(test_database, product_id) == before
    detail = client.get(f"/api/v1/products/{product_id}").json()
    assert (
        detail["reorder_level"],
        detail["safety_stock"],
        detail["lead_time_days"],
    ) == (6, 3, 1)
