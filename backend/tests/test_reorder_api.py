"""Integration tests for reorder recommendation API endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app import main as main_module
from backend.app.database import Base, create_database_engine, get_db
from backend.app.models import InventoryBalance, Product, Sale, SaleItem, StockMovement, User
from backend.app.security.passwords import hash_password
from backend.app.security.rate_limit import LoginRateLimiter


ORIGIN = "https://stockwise.reorder.test"
OWNER_EMAIL = "owner@reorder.test"
OWNER_PASSWORD = "owner reorder password"
STAFF_EMAIL = "staff@reorder.test"
STAFF_PASSWORD = "staff reorder password"


@pytest.fixture
def test_database(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())

    db_file = tmp_path / "reorder-api" / "test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main_module, "engine", engine)

    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        session.add_all([
            User(email=OWNER_EMAIL, password_hash=hash_password(OWNER_PASSWORD), role="owner"),
            User(email=STAFF_EMAIL, password_hash=hash_password(STAFF_PASSWORD), role="staff"),
        ])
        session.commit()

    def override_get_db():
        with factory() as s:
            yield s

    main_module.app.dependency_overrides[get_db] = override_get_db
    from backend.app.api.v1.auth import get_auth_session_factory
    main_module.app.dependency_overrides[get_auth_session_factory] = lambda: factory
    try:
        yield factory
    finally:
        main_module.app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture
def owner_client(test_database):
    with TestClient(main_module.app, headers={"Origin": ORIGIN}) as c:
        r = c.post("/api/v1/auth/login", json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
        assert r.status_code == 200
        yield c


@pytest.fixture
def staff_client(test_database):
    with TestClient(main_module.app, headers={"Origin": ORIGIN}) as c:
        r = c.post("/api/v1/auth/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD})
        assert r.status_code == 200
        yield c


def _seed_actionable_product(factory, sku="RORD-001") -> int:
    """Seed a product that will produce an actionable reorder result."""
    with factory() as session:
        as_of = datetime.now(timezone.utc).replace(tzinfo=None)
        start = as_of - timedelta(days=20)
        p = Product(sku=sku, name=f"Product {sku}", unit="box",
                    cost_price=Decimal("1"), selling_price=Decimal("2"),
                    lead_time_days=5, safety_stock=3, reorder_level=10,
                    is_active=True, tracking_started_at=start,
                    tracking_activated_by_user_id=1)
        session.add(p)
        bal = InventoryBalance(product_id=None, quantity_on_hand=Decimal("5.000"))
        session.flush()
        bal.product_id = p.id
        session.add(bal)
        session.flush()
        movement = StockMovement(
            product_id=p.id, actor_user_id=1, movement_type="ISSUE",
            quantity=Decimal("20.000"), quantity_before=Decimal("20.000"),
            quantity_after=Decimal("0.000"), reason="Sale",
        )
        session.add(movement)
        session.flush()
        sale = Sale(
            created_by_user_id=1,
            sold_at=as_of - timedelta(days=5),
            total_amount=Decimal("20.00"),
            idempotency_key=f"seed-key-{sku}",
            idempotency_fingerprint="b" * 64,
        )
        session.add(sale)
        session.flush()
        item = SaleItem(
            sale_id=sale.id, product_id=p.id, stock_movement_id=movement.id,
            product_sku=sku, product_name=f"Product {sku}",
            quantity=Decimal("20.000"), unit_price=Decimal("1.00"),
            line_total=Decimal("20.00"),
        )
        session.add(item)
        session.commit()
        return p.id


# ── authentication and authorization ─────────────────────────────────────────

class TestReorderAuth:
    def test_unauthenticated_list_returns_401(self, owner_client):
        owner_client.cookies.clear()
        assert owner_client.get("/api/v1/reorder-recommendations").status_code == 401

    def test_unauthenticated_detail_returns_401(self, owner_client, test_database):
        pid = _seed_actionable_product(test_database)
        owner_client.cookies.clear()
        assert owner_client.get(f"/api/v1/reorder-recommendations/{pid}").status_code == 401

    def test_staff_can_read_list(self, staff_client):
        assert staff_client.get("/api/v1/reorder-recommendations").status_code == 200

    def test_staff_can_read_detail(self, staff_client, test_database):
        pid = _seed_actionable_product(test_database)
        assert staff_client.get(f"/api/v1/reorder-recommendations/{pid}").status_code == 200

    def test_owner_can_read_list(self, owner_client):
        assert owner_client.get("/api/v1/reorder-recommendations").status_code == 200

    def test_owner_can_read_detail(self, owner_client, test_database):
        pid = _seed_actionable_product(test_database)
        assert owner_client.get(f"/api/v1/reorder-recommendations/{pid}").status_code == 200


# ── list endpoint ─────────────────────────────────────────────────────────────

class TestReorderList:
    def test_empty_database_returns_empty_list(self, owner_client):
        resp = owner_client.get("/api/v1/reorder-recommendations")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 0
        assert data["items"] == []
        assert "as_of" in data

    def test_actionable_product_appears_in_list(self, owner_client, test_database):
        pid = _seed_actionable_product(test_database)
        resp = owner_client.get("/api/v1/reorder-recommendations")
        assert resp.status_code == 200
        items = resp.json()["items"]
        match = next((i for i in items if i["product_id"] == pid), None)
        assert match is not None
        assert match["actionable"] is True
        assert match["suggested_quantity"] is not None

    def test_untracked_product_in_list_is_non_actionable(self, owner_client):
        # Create product via API so it has no tracking
        resp = owner_client.post("/api/v1/products", json={
            "sku": "UNTRK-001", "name": "Untracked", "unit": "kg",
            "cost_price": "1.00", "selling_price": "2.00",
            "lead_time_days": 3, "safety_stock": 1, "reorder_level": 5,
        })
        pid = resp.json()["id"]
        list_resp = owner_client.get("/api/v1/reorder-recommendations")
        items = list_resp.json()["items"]
        match = next((i for i in items if i["product_id"] == pid), None)
        assert match is not None
        assert match["actionable"] is False
        assert match["reason"] == "tracking_not_activated"

    def test_pagination_defaults(self, owner_client, test_database):
        for i in range(3):
            _seed_actionable_product(test_database, sku=f"PAG-{i:03d}")
        resp = owner_client.get("/api/v1/reorder-recommendations?page=1&page_size=2")
        data = resp.json()
        assert data["page"] == 1
        assert data["page_size"] == 2
        assert len(data["items"]) == 2
        assert data["has_next"] is True
        assert data["has_previous"] is False

    def test_pagination_second_page(self, owner_client, test_database):
        for i in range(3):
            _seed_actionable_product(test_database, sku=f"PG2-{i:03d}")
        resp = owner_client.get("/api/v1/reorder-recommendations?page=2&page_size=2")
        data = resp.json()
        assert data["page"] == 2
        assert len(data["items"]) >= 1
        assert data["has_previous"] is True

    def test_ordering_is_stable_by_product_id(self, owner_client, test_database):
        for i in range(4):
            _seed_actionable_product(test_database, sku=f"ORD-{i:03d}")
        resp = owner_client.get("/api/v1/reorder-recommendations?page_size=100")
        ids = [i["product_id"] for i in resp.json()["items"]]
        assert ids == sorted(ids)

    def test_response_contains_as_of_field(self, owner_client):
        resp = owner_client.get("/api/v1/reorder-recommendations")
        assert "as_of" in resp.json()

    def test_page_size_limit(self, owner_client):
        resp = owner_client.get("/api/v1/reorder-recommendations?page_size=101")
        assert resp.status_code == 422


# ── detail endpoint ───────────────────────────────────────────────────────────

class TestReorderDetail:
    def test_actionable_detail_response_shape(self, owner_client, test_database):
        pid = _seed_actionable_product(test_database)
        resp = owner_client.get(f"/api/v1/reorder-recommendations/{pid}")
        assert resp.status_code == 200
        data = resp.json()
        required_fields = [
            "product_id", "sku", "name", "unit", "is_active",
            "tracking_started_at", "as_of", "window_start", "window_end",
            "elapsed_tracking_days", "total_sold_in_window",
            "average_daily_demand", "lead_time_days", "safety_stock",
            "configured_reorder_level", "calculated_reorder_point",
            "effective_reorder_point", "on_hand", "target_stock_level",
            "suggested_quantity", "actionable", "reason",
        ]
        for f in required_fields:
            assert f in data, f"Missing field: {f}"

    def test_non_existent_product_returns_404(self, owner_client):
        resp = owner_client.get("/api/v1/reorder-recommendations/99999")
        assert resp.status_code == 404

    def test_non_actionable_detail_has_null_calculation_fields(self, owner_client):
        # Create product via API – no tracking activated
        resp = owner_client.post("/api/v1/products", json={
            "sku": "DETAIL-NA", "name": "No tracking", "unit": "pc",
            "cost_price": "1.00", "selling_price": "2.00",
        })
        pid = resp.json()["id"]
        detail = owner_client.get(f"/api/v1/reorder-recommendations/{pid}")
        data = detail.json()
        assert data["actionable"] is False
        assert data["suggested_quantity"] is None
        assert data["average_daily_demand"] is None
        assert data["effective_reorder_point"] is None
