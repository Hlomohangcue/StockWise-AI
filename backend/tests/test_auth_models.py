from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import AuthSession, Product, User, UserRole
from backend.app.security.tokens import hash_session_token


@pytest.fixture
def database(tmp_path):
    database_file = tmp_path / "authentication-models" / "auth.db"
    engine = create_database_engine(f"sqlite:///{database_file.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield engine, factory
    finally:
        engine.dispose()


def add_user(session, *, email="owner@example.com", role=UserRole.OWNER):
    user = User(email=email, password_hash="$argon2id$test-hash", role=role)
    session.add(user)
    session.commit()
    return user


@pytest.mark.parametrize("role", [UserRole.OWNER, UserRole.STAFF, "owner", "staff"])
def test_user_accepts_only_the_two_supported_roles(database, role):
    _engine, factory = database
    with factory() as session:
        user = add_user(session, role=role)
        assert user.role in {"owner", "staff"}


@pytest.mark.parametrize("role", ["admin", "Owner", "operator", ""])
def test_user_rejects_unsupported_role_at_assignment(database, role):
    _engine, factory = database
    with factory() as session:
        with pytest.raises(ValueError, match="owner.*staff"):
            User(email="invalid-role@example.com", password_hash="$argon2id$test", role=role)


def test_database_constraint_rejects_invalid_role_and_plaintext_password(database):
    engine, factory = database
    with factory() as session:
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO users (email,password_hash,role) "
                    "VALUES ('invalid@example.com','$argon2id$placeholder','admin')"
                )
            )
        session.rollback()

        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO users (email,password_hash,role) "
                    "VALUES ('plain@example.com','plaintext-password','owner')"
                )
            )
        session.rollback()

    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == 0


def test_email_is_normalized_and_unique(database):
    _engine, factory = database
    with factory() as session:
        user = add_user(session, email="  Owner@Example.COM  ")
        assert user.email == "owner@example.com"

        session.add(
            User(
                email="OWNER@example.com",
                password_hash="$argon2id$another-hash",
                role=UserRole.STAFF,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_database_constraint_rejects_non_normalized_email(database):
    _engine, factory = database
    with factory() as session:
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO users (email,password_hash,role) "
                    "VALUES ('UPPER@example.com','$argon2id$placeholder','owner')"
                )
            )


def test_email_and_password_hash_length_limits_are_enforced(database):
    _engine, factory = database
    with factory() as session:
        with pytest.raises(ValueError, match="320 characters"):
            User(
                email="a" * 321,
                password_hash="$argon2id$placeholder",
                role="owner",
            )

        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO users (email,password_hash,role) "
                    "VALUES ('long-hash@example.com',:hash,'owner')"
                ),
                {"hash": "$argon2id$" + "x" * 256},
            )


def test_session_stores_only_token_hash_and_relationship_is_available(database):
    _engine, factory = database
    raw_token = "opaque-session-token-that-is-never-persisted"
    digest = hash_session_token(raw_token)
    with factory() as session:
        user = add_user(session)
        auth_session = AuthSession(
            user_id=user.id,
            token_hash=digest,
            expires_at=datetime(2027, 1, 1),
        )
        session.add(auth_session)
        session.commit()
        session.refresh(auth_session)

        assert auth_session.user.email == "owner@example.com"
        assert auth_session.token_hash == digest
        assert not hasattr(auth_session, "token")
        assert raw_token not in repr(auth_session)
        assert digest not in repr(auth_session)
        assert digest not in repr(user)

        stored_hash = session.execute(
            text("SELECT token_hash FROM auth_sessions WHERE id = :id"),
            {"id": auth_session.id},
        ).scalar_one()
        assert stored_hash == digest
        assert raw_token != stored_hash


def test_session_hash_validation_unique_index_and_expiry_index(database):
    engine, factory = database
    with factory() as session:
        user = add_user(session)
        with pytest.raises(ValueError, match="SHA-256"):
            AuthSession(
                user_id=user.id,
                token_hash="raw-token",
                expires_at=datetime(2027, 1, 1),
            )

        first = AuthSession(
            user_id=user.id,
            token_hash=hash_session_token("first"),
            expires_at=datetime(2027, 1, 1),
        )
        session.add(first)
        session.commit()
        session.add(
            AuthSession(
                user_id=user.id,
                token_hash=first.token_hash,
                expires_at=datetime(2027, 1, 2),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()

    indexes = {index["name"] for index in inspect(engine).get_indexes("auth_sessions")}
    assert "ix_auth_sessions_user_revoked" in indexes
    assert "ix_auth_sessions_expires_at" in indexes
    engine.dispose()


def test_session_foreign_key_is_enforced(database):
    _engine, factory = database
    with factory() as session:
        session.add(
            AuthSession(
                user_id=9999,
                token_hash=hash_session_token("orphaned"),
                expires_at=datetime(2027, 1, 1),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_auth_models_do_not_change_product_money_storage(database):
    _engine, factory = database
    with factory() as session:
        product = Product(
            sku="AUTH-REGRESSION-1",
            name="Auth regression product",
            unit="item",
            cost_price=Decimal("1.23"),
            selling_price=Decimal("2.34"),
            reorder_level=0,
            safety_stock=0,
            lead_time_days=0,
        )
        session.add(product)
        session.commit()
        session.refresh(product)
        assert product.cost_price == Decimal("1.23")
        assert product.selling_price == Decimal("2.34")
