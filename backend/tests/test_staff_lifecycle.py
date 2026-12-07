from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import (
    AuthSession,
    OwnershipTransfer,
    OwnershipTransferAttempt,
    User,
)
from backend.app.security.passwords import hash_password, verify_password
from backend.app.security.tokens import hash_session_token
from backend.app.services.authentication import (
    InvalidCurrentPasswordError,
    InvalidSessionError,
    change_staff_password,
    login as create_login_session,
    validate_session,
)
from backend.app.services.staff import (
    DuplicateStaffEmailError,
    create_staff_account,
    set_staff_active,
)


ORIGIN = "https://stockwise.example.test"
OWNER_PASSWORD = "owner account password"
STAFF_PASSWORD = "temporary staff password"
NEW_PASSWORD = "permanent staff password"


@pytest.fixture
def staff_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    path = tmp_path / "staff-lifecycle" / "accounts.db"
    engine = create_database_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        session.add(
            User(
                email="owner@example.com",
                password_hash=hash_password(OWNER_PASSWORD),
                role="owner",
            )
        )
        session.commit()

    from backend.app.api.v1.auth import get_auth_session_factory
    from backend.app.api.v1.users import get_staff_session_factory
    from backend.app.main import app

    from backend.app.security.rate_limit import LoginRateLimiter

    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())
    monkeypatch.setitem(app.dependency_overrides, get_auth_session_factory, lambda: factory)
    monkeypatch.setitem(app.dependency_overrides, get_staff_session_factory, lambda: factory)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            yield client, engine, factory, app
    finally:
        engine.dispose()


def api_login(client, email, password):
    return client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )


def owner_login(client):
    response = api_login(client, "owner@example.com", OWNER_PASSWORD)
    assert response.status_code == 200
    return response


def create_staff_via_api(client, *, email="staff@example.com", must_change=True):
    return client.post(
        "/api/v1/users",
        headers={"Origin": ORIGIN},
        json={
            "email": email,
            "initial_password": STAFF_PASSWORD,
            "must_change_password": must_change,
        },
    )


def add_staff(factory, *, email="staff@example.com", active=True, must_change=False):
    with factory() as session:
        staff = User(
            email=email,
            password_hash=hash_password(STAFF_PASSWORD),
            role="staff",
            is_active=active,
            must_change_password=must_change,
        )
        session.add(staff)
        session.commit()
        return staff.id


def test_owner_creates_staff_with_server_assigned_role_and_temporary_password(staff_environment, caplog):
    client, _engine, factory, _app = staff_environment
    owner_login(client)
    response = create_staff_via_api(client, email=" New.Staff@Example.COM ")
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new.staff@example.com"
    assert body["role"] == "staff"
    assert body["is_active"] is True
    assert body["must_change_password"] is True
    assert "password" not in body and "password_hash" not in body and "token" not in body
    assert STAFF_PASSWORD not in response.text + caplog.text
    with factory() as session:
        staff = session.scalar(select(User).where(User.email == "new.staff@example.com"))
        assert staff.role == "staff"
        assert staff.password_hash != STAFF_PASSWORD
        assert verify_password(STAFF_PASSWORD, staff.password_hash)
        assert staff.must_change_password is True


def test_creation_validates_email_duplicate_and_disallows_client_role(staff_environment):
    client, _engine, factory, _app = staff_environment
    owner_login(client)
    assert create_staff_via_api(client, email="bad-address").status_code == 422
    assert create_staff_via_api(client, email="staff@example.com").status_code == 201
    duplicate = create_staff_via_api(client, email=" STAFF@example.com ")
    assert duplicate.status_code == 409
    role_attempt = client.post(
        "/api/v1/users",
        headers={"Origin": ORIGIN},
        json={
            "email": "extra@example.com",
            "initial_password": "another staff password",
            "role": "owner",
        },
    )
    assert role_attempt.status_code == 422
    with factory() as session:
        assert session.scalar(text("SELECT count(*) FROM users WHERE role='owner'")) == 1
        assert session.scalar(text("SELECT count(*) FROM users WHERE email='extra@example.com'")) == 0


def test_staff_list_and_detail_are_owner_only_and_exclude_secrets(staff_environment):
    client, _engine, factory, app = staff_environment
    staff_id = add_staff(factory)
    owner_login(client)
    listing = client.get("/api/v1/users")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert [item["user_id"] for item in listing.json()["items"]] == [staff_id]
    detail = client.get(f"/api/v1/users/{staff_id}")
    assert detail.status_code == 200
    assert detail.json()["email"] == "staff@example.com"
    for payload in (listing.json(), detail.json()):
        encoded = str(payload).lower()
        assert "password_hash" not in encoded and "token_hash" not in encoded

    with TestClient(app, base_url="https://testserver") as staff_client:
        api_login(staff_client, "staff@example.com", STAFF_PASSWORD)
        assert staff_client.get("/api/v1/users").status_code == 403
        assert staff_client.get(f"/api/v1/users/{staff_id}").status_code == 403
        assert create_staff_via_api(staff_client, email="attacker@example.com").status_code == 403
        assert staff_client.patch(
            f"/api/v1/users/{staff_id}/status",
            headers={"Origin": ORIGIN},
            json={"is_active": False},
        ).status_code == 403

    client.cookies.clear()
    assert client.get("/api/v1/users").status_code == 401


def test_owner_cannot_be_targeted_through_staff_status_routes(staff_environment):
    client, _engine, factory, _app = staff_environment
    owner_login(client)
    for active in (False, True):
        response = client.patch(
            "/api/v1/users/1/status",
            headers={"Origin": ORIGIN},
            json={"is_active": active},
        )
        assert response.status_code == 404
    with factory() as session:
        owner = session.scalar(select(User).where(User.role == "owner"))
        assert owner.is_active is True
    password_change = client.post(
        "/api/v1/auth/password",
        headers={"Origin": ORIGIN},
        json={
            "current_password": OWNER_PASSWORD,
            "new_password": NEW_PASSWORD,
            "confirmation": NEW_PASSWORD,
        },
    )
    assert password_change.status_code == 403


def test_owner_transfer_demotes_old_owner_promotes_staff_and_revokes_both_sessions(
    staff_environment,
):
    client, _engine, factory, _app = staff_environment
    target_id = add_staff(
        factory,
        email="next-owner@example.com",
        must_change=False,
    )
    owner_login(client)
    owner_token = client.cookies.get("stockwise_session")

    with factory() as session:
        other_owner_session = create_login_session(
            session,
            email="owner@example.com",
            password=OWNER_PASSWORD,
        )
    with factory() as session:
        target_session = create_login_session(
            session,
            email="next-owner@example.com",
            password=STAFF_PASSWORD,
        )

    response = client.post(
        "/api/v1/users/transfer-ownership",
        headers={"Origin": ORIGIN},
        json={
            "target_user_id": target_id,
            "current_password": OWNER_PASSWORD,
        },
    )

    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()
    with factory() as session:
        previous_owner = session.get(User, 1)
        new_owner = session.get(User, target_id)
        assert previous_owner.role == "staff"
        assert new_owner.role == "owner"
        assert session.scalar(
            select(func.count()).select_from(User).where(User.role == "owner")
        ) == 1

        audit = session.scalar(select(OwnershipTransfer))
        assert audit.previous_owner_id == previous_owner.id
        assert audit.new_owner_id == new_owner.id
        assert audit.transferred_at is not None

        revoked = session.scalars(
            select(AuthSession).where(
                AuthSession.user_id.in_((previous_owner.id, new_owner.id))
            )
        ).all()
        assert len(revoked) == 3
        assert all(item.revoked_at == audit.transferred_at for item in revoked)
        revoked_by_id = {item.id: item for item in revoked}
        assert revoked_by_id[other_owner_session.principal.session_id].revoked_at is not None
        assert revoked_by_id[target_session.principal.session_id].revoked_at is not None
        assert any(
            item.token_hash == hash_session_token(owner_token)
            for item in revoked
        )

    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.clear()
    new_owner_login = api_login(client, "next-owner@example.com", STAFF_PASSWORD)
    assert new_owner_login.status_code == 200
    assert new_owner_login.json()["role"] == "owner"
    assert client.get("/api/v1/users").status_code == 200


def test_owner_transfer_rejects_anonymous_staff_and_untrusted_origin(staff_environment):
    client, _engine, factory, app = staff_environment
    target_id = add_staff(factory, email="next-owner@example.com", must_change=False)
    payload = {
        "target_user_id": target_id,
        "current_password": OWNER_PASSWORD,
    }

    assert client.post(
        "/api/v1/users/transfer-ownership",
        headers={"Origin": ORIGIN},
        json=payload,
    ).status_code == 401

    owner_login(client)
    assert client.post(
        "/api/v1/users/transfer-ownership",
        json=payload,
    ).status_code == 403

    with TestClient(app, base_url="https://testserver") as staff_client:
        api_login(staff_client, "next-owner@example.com", STAFF_PASSWORD)
        denied = staff_client.post(
            "/api/v1/users/transfer-ownership",
            headers={"Origin": ORIGIN},
            json=payload,
        )
        assert denied.status_code == 403

    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(User).where(User.role == "owner")
        ) == 1
        assert session.scalar(select(OwnershipTransfer)) is None


def test_owner_transfer_requires_correct_password_and_eligible_staff_target(
    staff_environment,
):
    client, _engine, factory, _app = staff_environment
    ready_target_id = add_staff(
        factory,
        email="ready@example.com",
        must_change=False,
    )
    inactive_target_id = add_staff(
        factory,
        email="inactive@example.com",
        active=False,
        must_change=False,
    )
    temporary_target_id = add_staff(
        factory,
        email="temporary@example.com",
        must_change=True,
    )
    owner_login(client)

    wrong_password = client.post(
        "/api/v1/users/transfer-ownership",
        headers={"Origin": ORIGIN},
        json={
            "target_user_id": ready_target_id,
            "current_password": "wrong owner password",
        },
    )
    assert wrong_password.status_code == 401

    for target_id in (1, 999, inactive_target_id, temporary_target_id):
        response = client.post(
            "/api/v1/users/transfer-ownership",
            headers={"Origin": ORIGIN},
            json={
                "target_user_id": target_id,
                "current_password": OWNER_PASSWORD,
            },
        )
        assert response.status_code == 404

    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(User).where(User.role == "owner")
        ) == 1
        assert session.scalar(select(OwnershipTransfer)) is None
        assert session.get(User, ready_target_id).role == "staff"


def test_owner_transfer_reauthentication_is_rate_limited(staff_environment):
    client, _engine, factory, _app = staff_environment

    target_id = add_staff(factory, email="next-owner@example.com", must_change=False)
    owner_login(client)
    payload = {
        "target_user_id": target_id,
        "current_password": "incorrect owner password",
    }

    responses = [
        client.post(
            "/api/v1/users/transfer-ownership",
            headers={"Origin": ORIGIN},
            json=payload,
        )
        for _ in range(5)
    ]
    blocked = client.post(
        "/api/v1/users/transfer-ownership",
        headers={"Origin": ORIGIN},
        json=payload,
    )

    assert all(response.status_code == 401 for response in responses)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "900"
    with factory() as session:
        assert session.get(User, 1).role == "owner"
        assert session.get(User, target_id).role == "staff"
        assert session.scalar(select(OwnershipTransfer)) is None
        assert session.scalar(
            select(func.count()).select_from(OwnershipTransferAttempt).where(
                OwnershipTransferAttempt.owner_user_id == 1
            )
        ) == 5


def test_owner_transfer_rate_limit_is_shared_across_database_engines(staff_environment):
    _client, engine, factory, _app = staff_environment
    from backend.app.services.ownership_rate_limit import (
        record_ownership_transfer_attempt,
    )

    second_engine = create_database_engine(str(engine.url))
    second_factory = sessionmaker(
        bind=second_engine,
        autoflush=False,
        autocommit=False,
    )
    try:
        for attempt in range(5):
            session_factory = factory if attempt % 2 == 0 else second_factory
            with session_factory() as session:
                assert record_ownership_transfer_attempt(
                    session,
                    owner_user_id=1,
                    peer_address="192.0.2." + str(attempt + 1),
                )

        with second_factory() as session:
            assert not record_ownership_transfer_attempt(
                session,
                owner_user_id=1,
                peer_address="198.51.100.1",
            )
    finally:
        second_engine.dispose()


def test_owner_transfer_audit_failure_rolls_back_roles_and_session_revocations(
    staff_environment,
):
    client, _engine, factory, _app = staff_environment
    target_id = add_staff(factory, email="next-owner@example.com", must_change=False)
    owner_login(client)
    owner_token = client.cookies.get("stockwise_session")
    with factory() as session:
        session.execute(
            text(
                "CREATE TRIGGER reject_owner_transfer_audit "
                "BEFORE INSERT ON ownership_transfers "
                "BEGIN SELECT RAISE(ABORT, 'injected'); END"
            )
        )
        session.commit()

    response = client.post(
        "/api/v1/users/transfer-ownership",
        headers={"Origin": ORIGIN},
        json={
            "target_user_id": target_id,
            "current_password": OWNER_PASSWORD,
        },
    )
    assert response.status_code == 503

    with factory() as session:
        assert session.get(User, 1).role == "owner"
        assert session.get(User, target_id).role == "staff"
        assert session.scalar(select(OwnershipTransfer)) is None
        auth_session = session.scalar(
            select(AuthSession).where(
                AuthSession.token_hash == hash_session_token(owner_token)
            )
        )
        assert auth_session.revoked_at is None
        session.execute(text("DROP TRIGGER reject_owner_transfer_audit"))
        session.commit()


def test_temporary_staff_must_change_password_and_is_gated_by_normal_principal(
    staff_environment,
):
    client, _engine, factory, _app = staff_environment
    owner_login(client)
    created = create_staff_via_api(client)
    staff_id = created.json()["user_id"]

    with TestClient(_app, base_url="https://testserver") as staff_client:
        login_response = api_login(staff_client, "staff@example.com", STAFF_PASSWORD)
        assert login_response.status_code == 200
        assert login_response.json()["must_change_password"] is True
        assert staff_client.get("/api/v1/auth/me").status_code == 403
        with factory() as session:
            other_session = create_login_session(
                session, email="staff@example.com", password=STAFF_PASSWORD
            )
        # The explicit password-change route remains available to temporary credentials.
        failed = staff_client.post(
            "/api/v1/auth/password",
            headers={"Origin": ORIGIN},
            json={
                "current_password": "wrong current password",
                "new_password": NEW_PASSWORD,
                "confirmation": NEW_PASSWORD,
            },
        )
        assert failed.status_code == 401
        with factory() as session:
            staff = session.get(User, staff_id)
            assert staff.must_change_password is True
            original_hash = staff.password_hash

        changed = staff_client.post(
            "/api/v1/auth/password",
            headers={"Origin": ORIGIN},
            json={
                "current_password": STAFF_PASSWORD,
                "new_password": NEW_PASSWORD,
                "confirmation": NEW_PASSWORD,
            },
        )
        assert changed.status_code == 204
        assert "max-age=0" in changed.headers["set-cookie"].lower()
        assert staff_client.get("/api/v1/auth/me").status_code == 401
        with factory() as session:
            staff = session.get(User, staff_id)
            assert staff.must_change_password is False
            assert staff.password_hash != original_hash
            assert verify_password(NEW_PASSWORD, staff.password_hash)
            assert not verify_password(STAFF_PASSWORD, staff.password_hash)
            assert session.scalar(
                select(AuthSession.id).where(
                    AuthSession.user_id == staff_id,
                    AuthSession.revoked_at.is_(None),
                )
            ) is None
            assert session.scalar(
                select(text("count(*)")).select_from(AuthSession).where(
                    AuthSession.user_id == staff_id,
                    AuthSession.revoked_at.is_not(None),
                )
            ) == 2
        staff_client.cookies.set("stockwise_session", other_session.token)
        assert staff_client.get("/api/v1/auth/me").status_code == 401
        staff_client.cookies.clear()
        fresh = api_login(staff_client, "staff@example.com", NEW_PASSWORD)
        assert fresh.status_code == 200
        assert fresh.json()["must_change_password"] is False
        assert staff_client.get("/api/v1/auth/me").status_code == 200


@pytest.mark.parametrize(
    ("new_password", "confirmation", "expected_status"),
    [
        ("short", "short", 422),
        (NEW_PASSWORD, "a different valid password", 422),
    ],
)
def test_failed_password_change_preserves_hash_flag_and_sessions(
    staff_environment, new_password, confirmation, expected_status
):
    client, _engine, factory, _app = staff_environment
    owner_login(client)
    created = create_staff_via_api(client)
    staff_id = created.json()["user_id"]
    with TestClient(_app, base_url="https://testserver") as staff_client:
        api_login(staff_client, "staff@example.com", STAFF_PASSWORD)
        with factory() as session:
            initial_hash = session.get(User, staff_id).password_hash
        response = staff_client.post(
            "/api/v1/auth/password",
            headers={"Origin": ORIGIN},
            json={
                "current_password": STAFF_PASSWORD,
                "new_password": new_password,
                "confirmation": confirmation,
            },
        )
        assert response.status_code == expected_status
        with factory() as session:
            staff = session.get(User, staff_id)
            assert staff.password_hash == initial_hash
            assert staff.must_change_password is True
            assert session.scalar(
                select(AuthSession.id).where(
                    AuthSession.user_id == staff_id,
                    AuthSession.revoked_at.is_(None),
                )
            ) is not None


def test_password_change_has_no_target_user_or_role_fields(staff_environment):
    client, _engine, factory, app = staff_environment
    staff_id = add_staff(factory, must_change=False)
    with TestClient(app, base_url="https://testserver") as staff_client:
        api_login(staff_client, "staff@example.com", STAFF_PASSWORD)
        response = staff_client.post(
            "/api/v1/auth/password",
            headers={"Origin": ORIGIN},
            json={
                "current_password": STAFF_PASSWORD,
                "new_password": NEW_PASSWORD,
                "confirmation": NEW_PASSWORD,
                "user_id": 1,
                "role": "owner",
            },
        )
        assert response.status_code == 422
    with factory() as session:
        staff = session.get(User, staff_id)
        owner = session.get(User, 1)
        assert verify_password(STAFF_PASSWORD, staff.password_hash)
        assert not verify_password(NEW_PASSWORD, staff.password_hash)
        assert owner.role == "owner"


def test_deactivation_revokes_all_sessions_and_reactivation_requires_fresh_login(
    staff_environment,
):
    client, _engine, factory, app = staff_environment
    owner_login(client)
    created = create_staff_via_api(client, must_change=False)
    staff_id = created.json()["user_id"]
    with factory() as session:
        first = create_login_session(
            session, email="staff@example.com", password=STAFF_PASSWORD
        )
    with factory() as session:
        second = create_login_session(
            session, email="staff@example.com", password=STAFF_PASSWORD
        )
    owner_token = client.cookies.get("stockwise_session")

    deactivated = client.patch(
        f"/api/v1/users/{staff_id}/status",
        headers={"Origin": ORIGIN},
        json={"is_active": False},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    with factory() as session:
        sessions = session.scalars(
            select(AuthSession).where(AuthSession.user_id == staff_id)
        ).all()
        assert len(sessions) == 2 and all(item.revoked_at is not None for item in sessions)
        assert session.scalar(
            select(AuthSession.revoked_at).where(
                AuthSession.token_hash == hash_session_token(owner_token)
            )
        ) is None
        with pytest.raises(InvalidSessionError):
            validate_session(session, first.token)

    repeated = client.patch(
        f"/api/v1/users/{staff_id}/status",
        headers={"Origin": ORIGIN},
        json={"is_active": False},
    )
    assert repeated.status_code == 200

    reactivated = client.patch(
        f"/api/v1/users/{staff_id}/status",
        headers={"Origin": ORIGIN},
        json={"is_active": True},
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["user_id"] == staff_id
    assert reactivated.json()["is_active"] is True
    repeated_reactivation = client.patch(
        f"/api/v1/users/{staff_id}/status",
        headers={"Origin": ORIGIN},
        json={"is_active": True},
    )
    assert repeated_reactivation.status_code == 200
    assert repeated_reactivation.json()["user_id"] == staff_id
    assert repeated_reactivation.json()["is_active"] is True
    with factory() as session:
        assert session.scalar(
            select(AuthSession.id).where(
                AuthSession.user_id == staff_id,
                AuthSession.revoked_at.is_(None),
            )
        ) is None

    with TestClient(app, base_url="https://testserver") as staff_client:
        staff_client.cookies.set("stockwise_session", second.token)
        assert staff_client.get("/api/v1/auth/me").status_code == 401
        assert api_login(staff_client, "staff@example.com", STAFF_PASSWORD).status_code == 200
        assert staff_client.get("/api/v1/auth/me").status_code == 200


def test_staff_services_roll_back_password_and_activity_on_failed_operation(
    staff_environment, monkeypatch
):
    _client, _engine, factory, _app = staff_environment
    staff_id = add_staff(factory, must_change=True)
    with factory() as session:
        logged_in = create_login_session(
            session, email="staff@example.com", password=STAFF_PASSWORD
        )
    with factory() as session:
        original_hash = session.get(User, staff_id).password_hash
        session.execute(
            text(
                "CREATE TRIGGER reject_session_revoke BEFORE UPDATE ON auth_sessions "
                "WHEN NEW.revoked_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'injected'); END"
            )
        )
        session.commit()
    with factory() as session:
        with pytest.raises(IntegrityError):
            change_staff_password(
                session,
                user_id=staff_id,
                current_password=STAFF_PASSWORD,
                new_password=NEW_PASSWORD,
                confirmation=NEW_PASSWORD,
            )
    with factory() as session:
        staff = session.get(User, staff_id)
        auth_session = session.scalar(select(AuthSession))
        assert staff.password_hash == original_hash
        assert staff.must_change_password is True
        assert auth_session.revoked_at is None
        session.execute(text("DROP TRIGGER reject_session_revoke"))
        session.commit()


def test_concurrent_same_email_creation_has_single_winner(staff_environment):
    _client, _engine, factory, _app = staff_environment
    barrier = Barrier(2, timeout=10)

    def attempt():
        barrier.wait(timeout=10)
        with factory() as session:
            try:
                create_staff_account(
                    session,
                    email="racing@example.com",
                    initial_password="racing staff password",
                    must_change_password=True,
                )
                return "created"
            except DuplicateStaffEmailError:
                return "duplicate"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        assert sorted(results) == ["created", "duplicate"]
        with factory() as session:
            assert session.scalar(
                select(func.count()).select_from(User).where(User.email == "racing@example.com")
            ) == 1
            assert session.scalar(
                select(func.count()).select_from(User).where(User.role == "owner")
            ) == 1
    finally:
        barrier.abort()


def test_concurrent_password_changes_serialize_and_only_one_old_credential_wins(
    staff_environment,
):
    _client, _engine, factory, _app = staff_environment
    staff_id = add_staff(factory, must_change=True)
    with factory() as session:
        first_session = create_login_session(
            session, email="staff@example.com", password=STAFF_PASSWORD
        )
    barrier = Barrier(2, timeout=10)

    def attempt(new_password):
        barrier.wait(timeout=10)
        with factory() as session:
            try:
                change_staff_password(
                    session,
                    user_id=staff_id,
                    current_password=STAFF_PASSWORD,
                    new_password=new_password,
                    confirmation=new_password,
                )
                return "changed"
            except InvalidCurrentPasswordError:
                return "stale-current-password"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, ["first replacement password", "second replacement password"]))
        assert sorted(results) == ["changed", "stale-current-password"]
        with factory() as session:
            staff = session.get(User, staff_id)
            assert staff.must_change_password is False
            assert verify_password("first replacement password", staff.password_hash) ^ verify_password(
                "second replacement password", staff.password_hash
            )
            auth_session = session.get(AuthSession, first_session.principal.session_id)
            assert auth_session.revoked_at is not None
    finally:
        barrier.abort()
