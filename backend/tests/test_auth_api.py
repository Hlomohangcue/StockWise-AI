import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import User
from backend.app.security.passwords import hash_password
from backend.app.security.rate_limit import LoginRateLimiter
from backend.app.security.tokens import hash_session_token


ORIGIN = "https://stockwise.example.test"


@pytest.fixture
def auth_client(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("STOCKWISE_AUTH_SESSION_COOKIE_NAME", "stockwise_session")
    monkeypatch.setattr("backend.app.api.v1.auth.login_rate_limiter", LoginRateLimiter())
    path = tmp_path / "authentication-api" / "auth.db"
    engine = create_database_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    from backend.app.api.v1.auth import get_auth_session_factory
    from backend.app.main import app

    monkeypatch.setitem(app.dependency_overrides, get_auth_session_factory, lambda: factory)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            yield client, engine, factory
    finally:
        engine.dispose()


def add_user(factory, *, active=True, email="owner@example.com", role="owner"):
    password = "a valid account password"
    with factory() as session:
        session.add(
            User(
                email=email,
                password_hash=hash_password(password),
                role=role,
                is_active=active,
            )
        )
        session.commit()
    return password


def login(client, password, *, email="owner@example.com"):
    return client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )


def test_successful_login_returns_identity_and_sets_protected_cookie(auth_client, caplog):
    client, engine, factory = auth_client
    password = add_user(factory)
    response = login(client, password, email=" OWNER@example.com ")
    assert response.status_code == 200
    assert response.json() == {
        "user_id": 1,
        "email": "owner@example.com",
        "role": "owner",
        "must_change_password": False,
    }
    assert "token" not in response.json()
    assert "password_hash" not in response.json()
    cookie = response.cookies.get("stockwise_session")
    assert cookie and len(cookie) >= 43
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "path=/" in set_cookie
    assert "max-age=43200" in set_cookie
    assert "secure" not in set_cookie
    with factory() as session:
        stored_hash = session.scalar(text("SELECT token_hash FROM auth_sessions"))
        assert stored_hash == hash_session_token(cookie)
        assert cookie != stored_hash
    assert cookie not in caplog.text
    assert stored_hash not in caplog.text
    assert password not in caplog.text


def test_login_failure_responses_are_indistinguishable_and_create_no_session(auth_client):
    client, _engine, factory = auth_client
    password = add_user(factory)
    wrong = login(client, "incorrect password")
    unknown = login(client, password, email="unknown@example.com")
    inactive_password = add_user(
        factory, active=False, email="inactive@example.com", role="staff"
    )
    inactive = login(client, inactive_password, email="inactive@example.com")
    assert wrong.status_code == unknown.status_code == inactive.status_code == 401
    assert wrong.json() == unknown.json() == inactive.json()
    with factory() as session:
        assert session.scalar(text("SELECT count(*) FROM auth_sessions")) == 0


def test_login_requires_an_explicit_trusted_origin(auth_client):
    client, _engine, factory = auth_client
    password = add_user(factory)
    missing = client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": password}
    )
    untrusted = client.post(
        "/api/v1/auth/login",
        headers={"Origin": "https://attacker.example"},
        json={"email": "owner@example.com", "password": password},
    )
    assert missing.status_code == untrusted.status_code == 403
    with factory() as session:
        assert session.scalar(text("SELECT count(*) FROM auth_sessions")) == 0


def test_production_fails_closed_without_trusted_origins(auth_client, monkeypatch):
    client, _engine, factory = auth_client
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "production")
    monkeypatch.delenv("STOCKWISE_AUTH_ALLOWED_ORIGINS")
    password = add_user(factory)
    response = login(client, password)
    assert response.status_code == 503
    assert "set-cookie" not in response.headers
    with factory() as session:
        assert session.scalar(text("SELECT count(*) FROM auth_sessions")) == 0


def test_auth_mutations_reject_cross_site_fetch_metadata(auth_client):
    client, _engine, factory = auth_client
    password = add_user(factory)
    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
        json={"email": "owner@example.com", "password": password},
    )
    assert response.status_code == 403
    with factory() as session:
        assert session.scalar(text("SELECT count(*) FROM auth_sessions")) == 0


def test_auth_validation_errors_never_echo_submitted_password(auth_client):
    client, _engine, _factory = auth_client
    password = "password-must-not-appear-" * 60
    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "owner@example.com", "password": password},
    )
    assert response.status_code == 422
    assert password not in response.text
    assert response.json() == {"detail": "Invalid authentication request."}


@pytest.mark.parametrize(
    ("environment", "secure"), [("development", False), ("production", True)]
)
def test_cookie_secure_attribute_follows_environment(
    auth_client, monkeypatch, environment, secure
):
    client, _engine, factory = auth_client
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", environment)
    password = add_user(factory)
    response = login(client, password)
    assert response.status_code == 200
    attrs = response.headers["set-cookie"].lower()
    assert ("; secure" in attrs) is secure
    assert "httponly" in attrs and "samesite=lax" in attrs


def test_me_validates_cookie_and_rejects_missing_unknown_revoked_and_inactive(auth_client):
    client, _engine, factory = auth_client
    password = add_user(factory)
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.set("stockwise_session", "unknown-token")
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.clear()

    response = login(client, password)
    token = response.cookies.get("stockwise_session")
    assert client.get("/api/v1/auth/me").json()["email"] == "owner@example.com"

    logout = client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})
    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    # Reusing a revoked token is rejected, even if the client manually restores it.
    client.cookies.set("stockwise_session", token)
    assert client.get("/api/v1/auth/me").status_code == 401

    with factory() as session:
        session.execute(text("UPDATE users SET is_active=0 WHERE id=1"))
        session.commit()
        session.execute(text("UPDATE auth_sessions SET revoked_at=NULL"))
        session.commit()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_repeated_request_is_safe_and_clears_matching_cookie(auth_client):
    client, _engine, factory = auth_client
    password = add_user(factory)
    login(client, password)
    first = client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})
    second = client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})
    assert first.status_code == second.status_code == 204
    clear_cookie = first.headers["set-cookie"].lower()
    assert "max-age=0" in clear_cookie
    assert "httponly" in clear_cookie and "samesite=lax" in clear_cookie
    with factory() as session:
        assert session.scalar(text("SELECT count(*) FROM auth_sessions WHERE revoked_at IS NOT NULL")) == 1


def test_rate_limit_uses_email_and_peer_and_returns_controlled_429(auth_client):
    client, _engine, factory = auth_client
    add_user(factory)
    from backend.app.api.v1 import auth as auth_module

    auth_module.login_rate_limiter = LoginRateLimiter(identity_limit=2, peer_limit=5)
    first = login(client, "wrong password")
    second = login(client, "wrong password")
    blocked = login(client, "wrong password")
    assert first.status_code == second.status_code == 401
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "900"
    assert blocked.json()["detail"] == "Too many authentication attempts. Try again later."


def test_auth_dependency_closes_its_session_before_downstream_work(tmp_path, monkeypatch):
    from starlette.requests import Request

    from backend.app.api.v1.auth import get_current_principal
    from backend.app.services.authentication import login as service_login

    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    monkeypatch.setenv("STOCKWISE_AUTH_ALLOWED_ORIGINS", ORIGIN)
    path = tmp_path / "auth-close-order" / "auth.db"
    engine = create_database_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    closed = []

    class TrackingSession(Session):
        def close(self):
            closed.append(True)
            super().close()

    factory = sessionmaker(bind=engine, class_=TrackingSession, autoflush=False)
    try:
        password = add_user(factory)
        with factory() as session:
            logged_in = service_login(session, email="owner@example.com", password=password)
        closed.clear()
        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/v1/auth/me",
            "raw_path": b"/api/v1/auth/me",
            "query_string": b"",
            "headers": [(b"cookie", f"stockwise_session={logged_in.token}".encode())],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        principal = get_current_principal(Request(scope), factory)
        assert principal.user_id == 1
        assert closed == [True]
        # Starting a separate business transaction happens only after the auth
        # dependency has returned and closed its own session.
        with sessionmaker(bind=engine)() as business_session:
            assert business_session.execute(text("SELECT 1")).scalar_one() == 1
            assert closed == [True]
    finally:
        engine.dispose()
