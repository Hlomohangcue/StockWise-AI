"""Owner-managed staff account lifecycle operations."""

from dataclasses import dataclass
from datetime import datetime

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models import AuthSession, User, UserRole
from backend.app.security.passwords import hash_password
from backend.app.security.sessions import to_naive_utc, utc_now_naive


class StaffLifecycleError(Exception):
    """Base class for safe staff lifecycle service failures."""


class InvalidStaffEmailError(StaffLifecycleError):
    """Staff email is malformed or unsupported."""


class DuplicateStaffEmailError(StaffLifecycleError):
    """Email is already assigned to an account."""


class StaffNotFoundError(StaffLifecycleError):
    """The requested staff account does not exist."""


class StaffCredentialError(StaffLifecycleError):
    """The initial password violates the existing password policy."""


@dataclass(frozen=True)
class StaffAccount:
    user_id: int
    email: str
    role: str
    is_active: bool
    must_change_password: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StaffPage:
    items: tuple[StaffAccount, ...]
    total: int


def _normalize_email(email: object) -> str:
    if not isinstance(email, str):
        raise InvalidStaffEmailError("A valid email address is required.")
    try:
        value = validate_email(email.strip(), check_deliverability=False).normalized
    except EmailNotValidError:
        raise InvalidStaffEmailError("A valid email address is required.") from None
    return value.strip().lower()


def _account(user: User) -> StaffAccount:
    return StaffAccount(
        user_id=user.id,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


def _begin_write(session: Session) -> None:
    if session.in_transaction():
        session.rollback()
        raise StaffLifecycleError("Staff operation requires a session with no active transaction.")
    connection = session.connection()
    if connection.dialect.name != "sqlite":
        raise StaffLifecycleError("Staff lifecycle operations are configured for SQLite.")
    connection.exec_driver_sql("BEGIN IMMEDIATE")


def create_staff_account(
    session: Session,
    *,
    email: object,
    initial_password: object,
    must_change_password: bool = True,
) -> StaffAccount:
    """Create a staff-only account; the caller cannot choose its role."""
    normalized = _normalize_email(email)
    if not isinstance(initial_password, str):
        raise StaffCredentialError("Initial password does not meet the password policy.")
    try:
        password_hash = hash_password(initial_password)
    except ValueError:
        raise StaffCredentialError(
            "Initial password does not meet the password policy."
        ) from None

    try:
        _begin_write(session)
        if session.scalar(select(User.id).where(User.email == normalized).limit(1)) is not None:
            raise DuplicateStaffEmailError("Email address is already in use.")
        user = User(
            email=normalized,
            password_hash=password_hash,
            role=UserRole.STAFF,
            is_active=True,
            must_change_password=must_change_password,
        )
        session.add(user)
        session.flush()
        result = _account(user)
        session.commit()
        return result
    except DuplicateStaffEmailError:
        session.rollback()
        raise
    except IntegrityError:
        session.rollback()
        raise DuplicateStaffEmailError("Email address is already in use.") from None
    except BaseException:
        session.rollback()
        raise


def list_staff_accounts(session: Session, *, page: int = 1, page_size: int = 50) -> StaffPage:
    total = session.scalar(
        select(func.count()).select_from(User).where(User.role == UserRole.STAFF.value)
    ) or 0
    users = session.scalars(
        select(User)
        .where(User.role == UserRole.STAFF.value)
        .order_by(User.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return StaffPage(items=tuple(_account(user) for user in users), total=total)


def get_staff_account(session: Session, user_id: int) -> StaffAccount:
    user = session.scalar(
        select(User).where(
            User.id == user_id,
            User.role == UserRole.STAFF.value,
        )
    )
    if user is None:
        raise StaffNotFoundError("Staff account not found.")
    return _account(user)


def set_staff_active(
    session: Session,
    *,
    user_id: int,
    is_active: bool,
    now: datetime | None = None,
) -> StaffAccount:
    """Deactivate/reactivate staff atomically; reactivation never restores sessions."""
    current = to_naive_utc(now or utc_now_naive())
    try:
        _begin_write(session)
        user = session.scalar(
            select(User).where(
                User.id == user_id,
                User.role == UserRole.STAFF.value,
            )
        )
        if user is None:
            raise StaffNotFoundError("Staff account not found.")
        user.is_active = is_active
        if not is_active:
            session.execute(
                update(AuthSession)
                .where(
                    AuthSession.user_id == user.id,
                    AuthSession.revoked_at.is_(None),
                )
                .values(revoked_at=current)
            )
        session.flush()
        result = _account(user)
        session.commit()
        return result
    except StaffLifecycleError:
        session.rollback()
        raise
    except BaseException:
        session.rollback()
        raise
