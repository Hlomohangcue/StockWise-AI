from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.models import User, UserRole
from backend.app.security.passwords import verify_password
from backend.app.services.bootstrap import (
    BootstrapConfigurationError,
    BootstrapCredentialsError,
    OwnerAlreadyExistsError,
    create_first_owner,
)


@pytest.fixture
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKWISE_AUTH_ENVIRONMENT", "test")
    path = tmp_path / "bootstrap" / "owners.db"
    engine = create_database_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield engine, factory
    finally:
        engine.dispose()


def create_owner(factory, email=" Owner@Example.COM ", password="a secure passphrase"):
    with factory() as session:
        return create_first_owner(
            session,
            email=email,
            password=password,
            password_confirmation=password,
        )


def test_success_normalizes_email_and_stores_only_verifiable_argon2id_hash(isolated_database):
    _engine, factory = isolated_database
    result = create_owner(factory)
    assert result.email == "owner@example.com"

    with factory() as session:
        user = session.scalar(select(User).where(User.id == result.id))
        assert user is not None
        assert user.role == UserRole.OWNER.value
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password("a secure passphrase", user.password_hash)
        assert "a secure passphrase" not in repr(user)
        assert user.password_hash not in repr(user)


def test_repeated_bootstrap_and_existing_owner_are_rejected(isolated_database):
    _engine, factory = isolated_database
    create_owner(factory)
    with factory() as session:
        with pytest.raises(OwnerAlreadyExistsError):
            create_first_owner(
                session,
                email="another@example.com",
                password="another secure phrase",
                password_confirmation="another secure phrase",
            )
        assert not session.in_transaction()


@pytest.mark.parametrize(
    ("email", "password", "confirmation"),
    [
        ("bad-email", "a secure passphrase", "a secure passphrase"),
        ("valid@example.com", "short", "short"),
        ("valid@example.com", "a secure passphrase", "a different phrase"),
    ],
)
def test_invalid_email_password_or_confirmation_is_rejected(
    isolated_database, email, password, confirmation
):
    _engine, factory = isolated_database
    with factory() as session:
        with pytest.raises(BootstrapCredentialsError):
            create_first_owner(
                session,
                email=email,
                password=password,
                password_confirmation=confirmation,
            )
        assert session.scalar(select(User.id)) is None


def test_missing_auth_configuration_fails_without_creating_user(isolated_database, monkeypatch):
    _engine, factory = isolated_database
    monkeypatch.delenv("STOCKWISE_AUTH_ENVIRONMENT")
    with factory() as session:
        with pytest.raises(BootstrapConfigurationError, match="STOCKWISE_AUTH_ENVIRONMENT"):
            create_first_owner(
                session,
                email="owner@example.com",
                password="a secure passphrase",
                password_confirmation="a secure passphrase",
            )
        assert session.scalar(select(User.id)) is None


def test_missing_credentials_are_rejected(isolated_database):
    _engine, factory = isolated_database
    with factory() as session:
        with pytest.raises(BootstrapCredentialsError):
            create_first_owner(
                session,
                email=None,
                password=None,
                password_confirmation=None,
            )


def test_database_partial_index_allows_multiple_staff_but_only_one_owner(isolated_database):
    _engine, factory = isolated_database
    with factory() as session:
        session.add_all(
            [
                User(email="staff1@example.com", password_hash="$argon2id$staff", role="staff"),
                User(email="staff2@example.com", password_hash="$argon2id$staff", role="staff"),
                User(email="owner1@example.com", password_hash="$argon2id$owner", role="owner"),
            ]
        )
        session.commit()
        session.add(User(email="owner2@example.com", password_hash="$argon2id$owner", role="owner"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        assert session.scalar(text("SELECT count(*) FROM users WHERE role='staff'")) == 2
        assert session.scalar(text("SELECT count(*) FROM users WHERE role='owner'")) == 1


def test_transaction_rolls_back_after_flush_failure(isolated_database, monkeypatch):
    _engine, factory = isolated_database
    with factory() as session:
        original_flush = session.flush

        def failed_flush(*args, **kwargs):
            original_flush(*args, **kwargs)
            raise RuntimeError("injected failure")

        monkeypatch.setattr(session, "flush", failed_flush)
        with pytest.raises(RuntimeError, match="injected failure"):
            create_first_owner(
                session,
                email="owner@example.com",
                password="a secure passphrase",
                password_confirmation="a secure passphrase",
            )
        monkeypatch.setattr(session, "flush", original_flush)
        assert not session.in_transaction()
        assert session.scalar(select(User.id)) is None


def test_concurrent_bootstrap_attempts_create_at_most_one_owner(isolated_database):
    engine, factory = isolated_database
    gate = Barrier(2, timeout=10)

    def attempt(email):
        gate.wait(timeout=10)
        with factory() as session:
            try:
                result = create_first_owner(
                    session,
                    email=email,
                    password="a secure passphrase",
                    password_confirmation="a secure passphrase",
                )
                return ("created", result.email)
            except OwnerAlreadyExistsError:
                return ("exists", None)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, ["first@example.com", "second@example.com"]))
        assert sorted(kind for kind, _ in outcomes) == ["created", "exists"]
        with factory() as session:
            owners = session.scalars(select(User).where(User.role == "owner")).all()
            assert len(owners) == 1
            assert verify_password("a secure passphrase", owners[0].password_hash)
    finally:
        gate.abort()


def test_cli_rejects_arguments_without_echo_and_never_prints_password_or_hash(
    isolated_database, monkeypatch, caplog
):
    from io import StringIO

    from backend.app.bootstrap_owner import main

    _engine, factory = isolated_database
    stdout, stderr = StringIO(), StringIO()
    password = "a secure passphrase"
    assert main(
        argv=[f"--password={password}"],
        session_factory=factory,
        stdout=stdout,
        stderr=stderr,
    ) == 2
    assert password not in stdout.getvalue() + stderr.getvalue()

    prompts = iter(["owner@example.com"])
    hidden = iter([password, password])
    assert main(
        argv=[],
        session_factory=factory,
        input_fn=lambda _prompt: next(prompts),
        password_prompt=lambda _prompt: next(hidden),
        stdout=stdout,
        stderr=stderr,
    ) == 0
    output = stdout.getvalue() + stderr.getvalue() + caplog.text
    assert password not in output
    assert "$argon2id$" not in output
