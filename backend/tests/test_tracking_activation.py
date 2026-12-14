"""Tests for the tracking activation endpoint and service function."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.app import main as main_module
from backend.app.database import Base, create_database_engine, get_db
from backend.app.models import Product, User
from backend.app.security.passwords import hash_password
from backend.app.security.rate_limit import LoginRateLimiter
from backend.app.services.products import activate_tracking, get_product


ORIGIN = "https://stockwise.tracking.test"
OWNER_EMAIL = "owner@tracking.test"
OWNER_PASSWORD = "owner tracking password"
STAFF_EMAIL = "staff@tracking.test"
STAFF_PASSWORD = "staff tracking password"


@pytest.fixture
def test_database(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())

    db_file = tmp_path / "tracking" / "test.db"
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
        with factory() as session:
            yield session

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
        resp = c.post("/api/v1/auth/login", json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
        assert resp.status_code == 200
        yield c


@pytest.fixture
def staff_client(test_database):
    with TestClient(main_module.app, headers={"Origin": ORIGIN}) as c:
        resp = c.post("/api/v1/auth/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD})
        assert resp.status_code == 200
        yield c


def _create_product(client, sku="TRK-001") -> dict:
    resp = client.post("/api/v1/products", json={
        "sku": sku, "name": f"Product {sku}", "unit": "box",
        "cost_price": "1.00", "selling_price": "2.00",
    })
    assert resp.status_code == 201
    return resp.json()


# ── service-layer tests ───────────────────────────────────────────────────────

class TestActivateTrackingService:
    def test_first_activation_sets_timestamp_and_actor(self, test_database):
        with test_database() as session:
            p = Product(sku="SVC-001", name="SVC", unit="u",
                        cost_price=Decimal("1"), selling_price=Decimal("2"),
                        is_active=True)
            session.add(p)
            session.commit()
            before = datetime.now(timezone.utc).replace(tzinfo=None)
            result = activate_tracking(session, p.id, actor_user_id=1)
            after = datetime.now(timezone.utc).replace(tzinfo=None)

        assert result.tracking_started_at is not None
        assert before <= result.tracking_started_at <= after
        assert result.tracking_activated_by_user_id == 1

    def test_idempotency_preserves_original_timestamp(self, test_database):
        original_time = datetime(2026, 1, 1, 10, 0, 0)
        with test_database() as session:
            p = Product(sku="SVC-002", name="SVC2", unit="u",
                        cost_price=Decimal("1"), selling_price=Decimal("2"),
                        is_active=True, tracking_started_at=original_time,
                        tracking_activated_by_user_id=1)
            session.add(p)
            session.commit()
            # Second activation with a different time
            later_time = datetime(2026, 6, 1, 0, 0, 0)
            result = activate_tracking(session, p.id, actor_user_id=1,
                                       now=later_time)

        assert result.tracking_started_at == original_time

    def test_activation_with_explicit_now(self, test_database):
        fixed_time = datetime(2026, 3, 15, 8, 30, 0)
        with test_database() as session:
            p = Product(sku="SVC-003", name="SVC3", unit="u",
                        cost_price=Decimal("1"), selling_price=Decimal("2"),
                        is_active=True)
            session.add(p)
            session.commit()
            result = activate_tracking(session, p.id, actor_user_id=1, now=fixed_time)

        assert result.tracking_started_at == fixed_time


# ── API endpoint tests ────────────────────────────────────────────────────────

class TestTrackingActivationEndpoint:
    def test_owner_activates_tracking_returns_200(self, owner_client):
        product = _create_product(owner_client)
        pid = product["id"]
        resp = owner_client.post(f"/api/v1/products/{pid}/tracking/activate")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tracking_started_at"] is not None
        assert data["tracking_activated_by_user_id"] is not None

    def test_staff_cannot_activate_tracking(self, staff_client, owner_client):
        product = _create_product(owner_client)
        pid = product["id"]
        resp = staff_client.post(
            f"/api/v1/products/{pid}/tracking/activate",
            headers={"Origin": ORIGIN},
        )
        assert resp.status_code == 403

    def test_unauthenticated_cannot_activate(self, owner_client):
        product = _create_product(owner_client)
        pid = product["id"]
        owner_client.cookies.clear()
        resp = owner_client.post(f"/api/v1/products/{pid}/tracking/activate")
        assert resp.status_code == 401

    def test_activation_is_idempotent(self, owner_client):
        product = _create_product(owner_client)
        pid = product["id"]
        resp1 = owner_client.post(f"/api/v1/products/{pid}/tracking/activate")
        assert resp1.status_code == 200
        first_ts = resp1.json()["tracking_started_at"]

        resp2 = owner_client.post(f"/api/v1/products/{pid}/tracking/activate")
        assert resp2.status_code == 200
        second_ts = resp2.json()["tracking_started_at"]

        assert first_ts == second_ts

    def test_activation_missing_product_returns_404(self, owner_client):
        resp = owner_client.post("/api/v1/products/99999/tracking/activate")
        assert resp.status_code == 404

    def test_untrusted_origin_rejected(self, owner_client, test_database):
        product = _create_product(owner_client)
        pid = product["id"]
        resp = owner_client.post(
            f"/api/v1/products/{pid}/tracking/activate",
            headers={"Origin": "https://evil.example.com"},
        )
        assert resp.status_code == 403

    def test_deactivating_product_does_not_clear_tracking_timestamp(self, owner_client):
        product = _create_product(owner_client)
        pid = product["id"]
        # Activate tracking
        activate_resp = owner_client.post(f"/api/v1/products/{pid}/tracking/activate")
        ts_before = activate_resp.json()["tracking_started_at"]

        # Deactivate product
        owner_client.delete(f"/api/v1/products/{pid}")

        # Verify tracking timestamp is preserved
        detail = owner_client.get(f"/api/v1/products/{pid}")
        assert detail.json()["tracking_started_at"] == ts_before

    def test_response_includes_tracking_fields(self, owner_client):
        """ProductResponse includes both new tracking fields."""
        product = _create_product(owner_client)
        pid = product["id"]
        # Before activation
        resp = owner_client.get(f"/api/v1/products/{pid}")
        data = resp.json()
        assert "tracking_started_at" in data
        assert data["tracking_started_at"] is None
        assert "tracking_activated_by_user_id" in data
        assert data["tracking_activated_by_user_id"] is None

    def test_product_create_with_null_thresholds(self, owner_client):
        """Creating a product without threshold fields stores NULL."""
        resp = owner_client.post("/api/v1/products", json={
            "sku": "NUL-001", "name": "Null thresholds", "unit": "kg",
            "cost_price": "1.00", "selling_price": "2.00",
            # reorder_level, safety_stock, lead_time_days omitted → NULL
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["reorder_level"] is None
        assert data["safety_stock"] is None
        assert data["lead_time_days"] is None

    def test_product_create_with_zero_thresholds(self, owner_client):
        """Explicit zero is stored as zero, not converted to NULL."""
        resp = owner_client.post("/api/v1/products", json={
            "sku": "ZERO-001", "name": "Zero thresholds", "unit": "kg",
            "cost_price": "1.00", "selling_price": "2.00",
            "reorder_level": 0, "safety_stock": 0, "lead_time_days": 0,
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["reorder_level"] == 0
        assert data["safety_stock"] == 0
        assert data["lead_time_days"] == 0


class TestConcurrentActivation:
    def test_concurrent_first_activation_keeps_single_original_timestamp_and_actor(
        self, test_database
    ):
        """Two racing first activations must converge on one committed pair.

        Each thread uses its own session/connection, so the serialized SQLite
        write transaction plus the ``tracking_started_at IS NULL`` update guard
        are the only protection. Exactly one timestamp/actor pair may persist,
        both callers must observe that same original pair, and a later replay
        with different inputs must leave it untouched.
        """
        early = datetime(2026, 1, 1, 9, 0, 0)
        late = datetime(2026, 6, 1, 9, 0, 0)
        replay_time = datetime(2026, 12, 1, 9, 0, 0)

        with test_database() as session:
            product = Product(
                sku="RACE-001", name="Race", unit="u",
                cost_price=Decimal("1"), selling_price=Decimal("2"),
                is_active=True,
            )
            session.add(product)
            session.commit()
            product_id = product.id

        barrier = Barrier(2, timeout=10)

        def attempt(activated_at, actor_user_id):
            barrier.wait(timeout=10)
            with test_database() as session:
                return activate_tracking(
                    session,
                    product_id,
                    actor_user_id=actor_user_id,
                    now=activated_at,
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(attempt, early, 1)
            second = pool.submit(attempt, late, 2)
            outcomes = [first.result(timeout=20), second.result(timeout=20)]

        with test_database() as session:
            persisted_ts, persisted_actor = session.execute(
                select(
                    Product.tracking_started_at,
                    Product.tracking_activated_by_user_id,
                ).where(Product.id == product_id)
            ).one()

        assert persisted_ts in (early, late)
        assert persisted_actor == (1 if persisted_ts == early else 2)
        assert all(
            outcome.tracking_started_at == persisted_ts for outcome in outcomes
        )
        assert all(
            outcome.tracking_activated_by_user_id == persisted_actor
            for outcome in outcomes
        )

        with test_database() as session:
            replayed = activate_tracking(
                session,
                product_id,
                actor_user_id=3,
                now=replay_time,
            )
        assert replayed.tracking_started_at == persisted_ts
        assert replayed.tracking_activated_by_user_id == persisted_actor
