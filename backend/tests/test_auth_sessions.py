from datetime import datetime, timedelta, timezone
from base64 import urlsafe_b64decode

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import AuthSession, User
from backend.app.security.passwords import hash_password
from backend.app.security.sessions import ABSOLUTE_SESSION_LIFETIME, IDLE_SESSION_TIMEOUT
from backend.app.security.tokens import generate_session_token, hash_session_token
from backend.app.services.authentication import (
    InvalidCredentialsError,
    InvalidSessionError,
    login,
    revoke_session,
    validate_session,
)


@pytest.fixture
def auth_database(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    path = tmp_path / "auth-session-tests" / "auth.db"
    engine = create_database_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield engine, factory
    finally:
        engine.dispose()


def add_user(factory, *, active=True, password="a valid account password"):
    with factory() as session:
        user = User(
            email="  Owner@Example.COM ",
            password_hash=hash_password(password),
            role="owner",
            is_active=active,
        )
        session.add(user)
        session.commit()
        return user.id


def test_login_normalizes_email_and_persists_only_hash_with_utc_expiry(auth_database):
    _engine, factory = auth_database
    user_id = add_user(factory)
    supplied_now = datetime(2026, 11, 27, 15, tzinfo=timezone(timedelta(hours=2)))
    with factory() as session:
        logged_in = login(
            session,
            email=" OWNER@example.com ",
            password="a valid account password",
            now=supplied_now,
        )

    assert logged_in.principal.user_id == user_id
    assert logged_in.principal.email == "owner@example.com"
    assert logged_in.principal.role == "owner"
    assert logged_in.token not in repr(logged_in)
    assert len(logged_in.token) >= 43
    with factory() as session:
        stored = session.scalar(select(AuthSession))
        assert stored.token_hash == hash_session_token(logged_in.token)
        assert stored.token_hash != logged_in.token
        assert stored.created_at == datetime(2026, 11, 27, 13)
        assert stored.last_activity_at == stored.created_at
        assert stored.expires_at == stored.created_at + ABSOLUTE_SESSION_LIFETIME
        assert logged_in.token not in session.scalar(text("SELECT token_hash FROM auth_sessions"))


def test_generated_session_tokens_have_256_bits_and_are_distinct():
    tokens = [generate_session_token() for _ in range(8)]
    assert len(set(tokens)) == len(tokens)
    assert all(len(urlsafe_b64decode(token + "==")) == 32 for token in tokens)


@pytest.mark.parametrize(
    ("email", "password", "active"),
    [
        ("missing@example.com", "a valid account password", True),
        ("owner@example.com", "incorrect account password", True),
        ("owner@example.com", "a valid account password", False),
    ],
)
def test_login_failures_are_generic_and_do_not_create_sessions(auth_database, email, password, active):
    _engine, factory = auth_database
    if email == "owner@example.com":
        add_user(factory, active=active)
    with factory() as session:
        with pytest.raises(InvalidCredentialsError):
            login(session, email=email, password=password)
        assert session.scalar(text("SELECT count(*) FROM auth_sessions")) == 0


def test_session_validation_updates_activity_but_not_absolute_expiry(auth_database):
    _engine, factory = auth_database
    add_user(factory)
    start = datetime(2026, 11, 27, 12)
    with factory() as session:
        created = login(
            session,
            email="owner@example.com",
            password="a valid account password",
            now=start,
        )
    with factory() as session:
        principal = validate_session(
            session,
            created.token,
            now=start + IDLE_SESSION_TIMEOUT - timedelta(microseconds=1),
        )
        assert principal.user_id == created.principal.user_id
    with factory() as session:
        stored = session.scalar(select(AuthSession))
        absolute_expiry = stored.expires_at
        assert stored.last_activity_at == start + IDLE_SESSION_TIMEOUT - timedelta(microseconds=1)
        session.execute(
            update(AuthSession)
            .where(AuthSession.id == stored.id)
            .values(last_activity_at=start + timedelta(hours=11))
        )
        session.commit()
        validate_session(session, created.token, now=start + timedelta(hours=11))
    with factory() as session:
        stored = session.scalar(select(AuthSession))
        assert stored.expires_at == absolute_expiry
    with factory() as session:
        with pytest.raises(InvalidSessionError):
            validate_session(session, created.token, now=start + ABSOLUTE_SESSION_LIFETIME)


def test_idle_timeout_boundary_is_expired(auth_database):
    _engine, factory = auth_database
    add_user(factory)
    start = datetime(2026, 11, 27, 12)
    with factory() as session:
        created = login(session, email="owner@example.com", password="a valid account password", now=start)
    with factory() as session:
        with pytest.raises(InvalidSessionError):
            validate_session(session, created.token, now=start + IDLE_SESSION_TIMEOUT)


def test_unknown_revoked_and_inactive_user_sessions_are_rejected(auth_database):
    _engine, factory = auth_database
    user_id = add_user(factory)
    start = datetime(2026, 11, 27, 12)
    with factory() as session:
        created = login(session, email="owner@example.com", password="a valid account password", now=start)
    with factory() as session:
        with pytest.raises(InvalidSessionError):
            validate_session(session, "unknown-token", now=start)
    with factory() as session:
        revoke_session(session, created.token, now=start + timedelta(minutes=1))
    with factory() as session:
        with pytest.raises(InvalidSessionError):
            validate_session(session, created.token, now=start + timedelta(minutes=2))
    with factory() as session:
        session.execute(
            text("UPDATE users SET is_active=0 WHERE id=:user_id"), {"user_id": user_id}
        )
        session.commit()
        session.execute(
            text("UPDATE auth_sessions SET revoked_at=NULL WHERE token_hash=:hash"),
            {"hash": hash_session_token(created.token)},
        )
        session.commit()
    with factory() as session:
        with pytest.raises(InvalidSessionError):
            validate_session(session, created.token, now=start + timedelta(minutes=3))


def test_logout_revoke_is_idempotent_and_only_targets_its_token(auth_database):
    _engine, factory = auth_database
    add_user(factory)
    with factory() as session:
        first = login(session, email="owner@example.com", password="a valid account password")
    with factory() as session:
        second = login(session, email="owner@example.com", password="a valid account password")
    with factory() as session:
        revoke_session(session, first.token)
        revoke_session(session, first.token)
    with factory() as session:
        rows = session.scalars(select(AuthSession).order_by(AuthSession.id)).all()
        assert rows[0].revoked_at is not None
        assert rows[1].revoked_at is None
    with factory() as session:
        with pytest.raises(InvalidSessionError):
            validate_session(session, first.token)
        assert validate_session(session, second.token).user_id == first.principal.user_id
