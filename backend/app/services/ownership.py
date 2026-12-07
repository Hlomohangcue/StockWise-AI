"""Controlled ownership transfer operations."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.models import AuthSession, OwnershipTransfer, User, UserRole
from backend.app.security.passwords import verify_password
from backend.app.security.sessions import to_naive_utc, utc_now_naive


class OwnershipTransferError(Exception):
    """Base class for safe ownership-transfer failures."""


class OwnerNoLongerAvailableError(OwnershipTransferError):
    """The authenticated account is no longer the active installation owner."""


class InvalidOwnerTransferPasswordError(OwnershipTransferError):
    """The current owner password did not verify."""


class TransferTargetUnavailableError(OwnershipTransferError):
    """The target is not an eligible, password-ready active staff account."""


class OwnershipTransferTransactionError(OwnershipTransferError):
    """The transfer could not guarantee its required SQLite transaction."""


@dataclass(frozen=True)
class OwnershipTransferResult:
    previous_owner_id: int
    new_owner_id: int
    transferred_at: datetime


def transfer_ownership(
    session: Session,
    *,
    current_owner_id: int,
    target_user_id: int,
    current_password: object,
    now: datetime | None = None,
) -> OwnershipTransferResult:
    """Atomically transfer ownership and revoke both accounts' sessions."""
    if session.in_transaction():
        session.rollback()
        raise OwnershipTransferTransactionError(
            "Ownership transfer requires a session with no active transaction."
        )

    transferred_at = to_naive_utc(now or utc_now_naive())
    try:
        connection = session.connection()
        if connection.dialect.name != "sqlite":
            raise OwnershipTransferTransactionError(
                "Ownership transfers are configured for SQLite."
            )
        connection.exec_driver_sql("BEGIN IMMEDIATE")

        owner = session.scalar(
            select(User).where(
                User.id == current_owner_id,
                User.role == UserRole.OWNER.value,
                User.is_active.is_(True),
            )
        )
        if owner is None:
            raise OwnerNoLongerAvailableError
        if not isinstance(current_password, str) or not verify_password(
            current_password, owner.password_hash
        ):
            raise InvalidOwnerTransferPasswordError

        target = session.scalar(
            select(User).where(
                User.id == target_user_id,
                User.role == UserRole.STAFF.value,
                User.is_active.is_(True),
                User.must_change_password.is_(False),
            )
        )
        if target is None:
            raise TransferTargetUnavailableError

        demoted = session.execute(
            update(User)
            .where(
                User.id == owner.id,
                User.role == UserRole.OWNER.value,
                User.is_active.is_(True),
            )
            .values(role=UserRole.STAFF.value)
        )
        if demoted.rowcount != 1:
            raise OwnerNoLongerAvailableError

        promoted = session.execute(
            update(User)
            .where(
                User.id == target.id,
                User.role == UserRole.STAFF.value,
                User.is_active.is_(True),
                User.must_change_password.is_(False),
            )
            .values(role=UserRole.OWNER.value)
        )
        if promoted.rowcount != 1:
            raise TransferTargetUnavailableError

        session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id.in_((owner.id, target.id)),
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=transferred_at)
        )
        session.add(
            OwnershipTransfer(
                previous_owner_id=owner.id,
                new_owner_id=target.id,
                transferred_at=transferred_at,
            )
        )
        session.flush()
        result = OwnershipTransferResult(
            previous_owner_id=owner.id,
            new_owner_id=target.id,
            transferred_at=transferred_at,
        )
        session.commit()
        return result
    except OwnershipTransferError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
