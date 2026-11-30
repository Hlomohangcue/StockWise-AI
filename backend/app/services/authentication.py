"""Login, authenticated session validation, and revocation business logic."""

from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.models import AuthSession, User
from backend.app.security.passwords import hash_password, verify_password
from backend.app.security.sessions import (
    ABSOLUTE_SESSION_LIFETIME,
    IDLE_SESSION_TIMEOUT,
    to_naive_utc,
    utc_now_naive,
)
from backend.app.security.tokens import generate_session_token, hash_session_token


class InvalidCredentialsError(Exception):
    """Credentials do not identify an active account with a matching password."""


class InvalidSessionError(Exception):
    """Session is absent, unknown, revoked, expired, or belongs to an inactive user."""


class PasswordChangeError(Exception):
    """Base class for safe staff password-change failures."""


class InvalidCurrentPasswordError(PasswordChangeError):
    """Current credential did not verify."""


class PasswordConfirmationError(PasswordChangeError):
    """New password confirmation did not match."""


class PasswordPolicyError(PasswordChangeError):
    """New password violates the existing password policy."""


class StaffAccountUnavailableError(PasswordChangeError):
    """Account is missing, inactive, or not a staff account."""


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    user_id: int
    email: str
    role: str
    session_id: int
    must_change_password: bool


@dataclass(frozen=True)
class LoginSession:
    principal: AuthenticatedPrincipal
    token: str = field(repr=False)


def normalize_login_email(email: object) -> str:
    return email.strip().lower() if isinstance(email, str) else ""


def login(
    session: Session,
    *,
    email: object,
    password: object,
    now: datetime | None = None,
) -> LoginSession:
    """Verify credentials and persist exactly one hash-only session on success."""
    normalized_email = normalize_login_email(email)
    current = to_naive_utc(now or utc_now_naive())
    try:
        user = session.scalar(select(User).where(User.email == normalized_email))
        valid_password = isinstance(password, str) and verify_password(
            password, user.password_hash if user is not None else _dummy_hash()
        )
        if user is None or not valid_password or not user.is_active:
            session.rollback()
            raise InvalidCredentialsError

        raw_token = generate_session_token()
        auth_session = AuthSession(
            user_id=user.id,
            token_hash=hash_session_token(raw_token),
            created_at=current,
            last_activity_at=current,
            expires_at=current + ABSOLUTE_SESSION_LIFETIME,
        )
        session.add(auth_session)
        session.flush()
        principal = AuthenticatedPrincipal(
            user_id=user.id,
            email=user.email,
            role=user.role,
            session_id=auth_session.id,
            must_change_password=user.must_change_password,
        )
        session.commit()
        return LoginSession(principal=principal, token=raw_token)
    except InvalidCredentialsError:
        raise
    except BaseException:
        session.rollback()
        raise


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """Return a process-local dummy Argon2 hash for unknown-email timing parity."""
    return hash_password("stockwise-auth-dummy-only")


def validate_session(
    session: Session,
    token: object,
    *,
    now: datetime | None = None,
) -> AuthenticatedPrincipal:
    """Validate and touch activity, committing before returning a safe principal."""
    if not isinstance(token, str) or not token:
        raise InvalidSessionError
    token_hash = hash_session_token(token)
    current = to_naive_utc(now or utc_now_naive())
    try:
        row = session.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(AuthSession.token_hash == token_hash)
        ).one_or_none()
        if row is None:
            raise InvalidSessionError
        auth_session, user = row
        idle_cutoff = current - IDLE_SESSION_TIMEOUT
        absolute_deadline = auth_session.created_at + ABSOLUTE_SESSION_LIFETIME
        if (
            auth_session.revoked_at is not None
            or not user.is_active
            or current >= auth_session.expires_at
            or current >= absolute_deadline
            or auth_session.last_activity_at <= idle_cutoff
        ):
            raise InvalidSessionError

        # Conditional update protects against concurrent logout/revocation and
        # ensures the session is still live at the point activity is recorded.
        result = session.execute(
            update(AuthSession)
            .where(
                AuthSession.id == auth_session.id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > current,
                AuthSession.last_activity_at > idle_cutoff,
            )
            .values(last_activity_at=current)
        )
        if result.rowcount != 1:
            raise InvalidSessionError
        principal = AuthenticatedPrincipal(
            user_id=user.id,
            email=user.email,
            role=user.role,
            session_id=auth_session.id,
            must_change_password=user.must_change_password,
        )
        session.commit()
        return principal
    except InvalidSessionError:
        session.rollback()
        raise
    except BaseException:
        session.rollback()
        raise


def revoke_session(
    session: Session,
    token: object,
    *,
    now: datetime | None = None,
) -> None:
    """Revoke only the supplied token; missing and already-revoked tokens are no-ops."""
    if not isinstance(token, str) or not token:
        return
    try:
        session.execute(
            update(AuthSession)
            .where(
                AuthSession.token_hash == hash_session_token(token),
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=to_naive_utc(now or utc_now_naive()))
        )
        session.commit()
    except BaseException:
        session.rollback()
        raise


def change_staff_password(
    session: Session,
    *,
    user_id: int,
    current_password: object,
    new_password: object,
    confirmation: object,
    now: datetime | None = None,
) -> None:
    """Change the authenticated staff member's password and revoke all sessions.

    A fresh session starts ``BEGIN IMMEDIATE`` before reading the account. The
    credential check, password update, temporary-password clearance, and
    revocation of every session (including the current one) commit atomically.
    The caller must clear the cookie and require a fresh login after success.
    """
    if not isinstance(new_password, str) or not isinstance(confirmation, str):
        raise PasswordPolicyError("New password does not meet the password policy.")
    if new_password != confirmation:
        raise PasswordConfirmationError("New password confirmation does not match.")
    if session.in_transaction():
        session.rollback()
        raise PasswordChangeError("Password change requires a session with no active transaction.")

    current = to_naive_utc(now or utc_now_naive())
    try:
        connection = session.connection()
        if connection.dialect.name != "sqlite":
            raise PasswordChangeError("Password changes are configured for SQLite.")
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        user = session.get(User, user_id)
        if user is None or user.role != "staff" or not user.is_active:
            raise StaffAccountUnavailableError("Staff account is unavailable.")
        if not isinstance(current_password, str) or not verify_password(
            current_password, user.password_hash
        ):
            raise InvalidCurrentPasswordError("Current password is incorrect.")
        try:
            encoded = hash_password(new_password)
        except ValueError:
            raise PasswordPolicyError(
                "New password does not meet the password policy."
            ) from None

        user.password_hash = encoded
        user.must_change_password = False
        session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user.id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=current)
        )
        session.commit()
    except PasswordChangeError:
        session.rollback()
        raise
    except BaseException:
        session.rollback()
        raise
