"""Atomic first-owner bootstrap operation."""

from dataclasses import dataclass

from email_validator import EmailNotValidError, validate_email
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.app.models import User, UserRole
from backend.app.security.config import get_auth_settings
from backend.app.security.passwords import hash_password


class BootstrapError(Exception):
    """Safe, user-facing bootstrap failure without database details."""


class BootstrapConfigurationError(BootstrapError):
    """Raised when required authentication configuration is missing or invalid."""


class BootstrapCredentialsError(BootstrapError):
    """Raised when supplied owner credentials are invalid."""


class OwnerAlreadyExistsError(BootstrapError):
    """Raised when an owner already exists or an owner insert conflicts."""


class BootstrapBusyError(BootstrapError):
    """Raised when SQLite cannot acquire its write lock in time."""


@dataclass(frozen=True)
class BootstrappedOwner:
    id: int
    email: str


def _validated_email(email: str) -> str:
    if not isinstance(email, str):
        raise BootstrapCredentialsError("A valid owner email address is required.")
    try:
        validated = validate_email(email.strip(), check_deliverability=False)
    except EmailNotValidError:
        raise BootstrapCredentialsError("A valid owner email address is required.") from None
    return validated.normalized.strip().lower()


def create_first_owner(
    session: Session,
    *,
    email: str,
    password: str,
    password_confirmation: str,
) -> BootstrappedOwner:
    """Create the installation's first owner in a serialized transaction.

    Credentials and the Argon2id hash are validated before acquiring SQLite's
    writer lock. The owner check and insert then run after BEGIN IMMEDIATE in
    the same transaction. The database partial unique index is the final guard
    against concurrent or non-service owner creation.
    """
    try:
        get_auth_settings()
    except ValidationError:
        raise BootstrapConfigurationError(
            "Set STOCKWISE_AUTH_ENVIRONMENT to development, test, or production."
        ) from None

    normalized_email = _validated_email(email)
    if not isinstance(password, str) or not isinstance(password_confirmation, str):
        raise BootstrapCredentialsError("A valid password and confirmation are required.")
    if password != password_confirmation:
        raise BootstrapCredentialsError("Password confirmation does not match.")
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise BootstrapCredentialsError(str(exc)) from None

    if session.in_transaction():
        session.rollback()
        raise BootstrapError("Bootstrap requires a session with no active transaction.")

    try:
        connection = session.connection()
        if connection.dialect.name != "sqlite":
            raise BootstrapError("Owner bootstrap is configured for SQLite.")
        connection.exec_driver_sql("BEGIN IMMEDIATE")

        existing_owner = session.scalar(
            select(User.id).where(User.role == UserRole.OWNER.value).limit(1)
        )
        if existing_owner is not None:
            raise OwnerAlreadyExistsError("An owner account already exists.")

        owner = User(
            email=normalized_email,
            password_hash=password_hash,
            role=UserRole.OWNER,
        )
        session.add(owner)
        session.flush()
        result = BootstrappedOwner(id=owner.id, email=owner.email)
        session.commit()
        return result
    except OwnerAlreadyExistsError:
        session.rollback()
        raise
    except IntegrityError:
        session.rollback()
        raise OwnerAlreadyExistsError(
            "Bootstrap conflicts with an existing owner or account record."
        ) from None
    except OperationalError:
        session.rollback()
        raise BootstrapBusyError(
            "Bootstrap could not acquire the database write lock. Retry later."
        ) from None
    except BaseException:
        session.rollback()
        raise
