"""Database-shared rate limiting for owner-transfer reauthentication."""

from datetime import datetime, timedelta
from hashlib import sha256

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.app.models import OwnershipTransferAttempt
from backend.app.security.sessions import to_naive_utc, utc_now_naive


ATTEMPT_WINDOW = timedelta(minutes=15)
OWNER_ATTEMPT_LIMIT = 5
PEER_ATTEMPT_LIMIT = 30


class OwnershipTransferRateLimitUnavailableError(Exception):
    """The shared SQLite rate limiter cannot safely record an attempt."""


def record_ownership_transfer_attempt(
    session: Session,
    *,
    owner_user_id: int,
    peer_address: str,
    now: datetime | None = None,
) -> bool:
    """Atomically reserve an attempt, shared by workers using the same SQLite DB."""
    if session.in_transaction():
        session.rollback()
        raise OwnershipTransferRateLimitUnavailableError

    attempted_at = to_naive_utc(now or utc_now_naive())
    cutoff = attempted_at - ATTEMPT_WINDOW
    peer_hash = sha256(peer_address.encode("utf-8")).hexdigest()

    try:
        connection = session.connection()
        if connection.dialect.name != "sqlite":
            raise OwnershipTransferRateLimitUnavailableError
        connection.exec_driver_sql("BEGIN IMMEDIATE")

        session.execute(
            delete(OwnershipTransferAttempt).where(
                OwnershipTransferAttempt.attempted_at <= cutoff
            )
        )
        owner_attempts = session.scalar(
            select(func.count(OwnershipTransferAttempt.id)).where(
                OwnershipTransferAttempt.owner_user_id == owner_user_id,
                OwnershipTransferAttempt.attempted_at > cutoff,
            )
        )
        peer_attempts = session.scalar(
            select(func.count(OwnershipTransferAttempt.id)).where(
                OwnershipTransferAttempt.peer_hash == peer_hash,
                OwnershipTransferAttempt.attempted_at > cutoff,
            )
        )
        if (
            owner_attempts >= OWNER_ATTEMPT_LIMIT
            or peer_attempts >= PEER_ATTEMPT_LIMIT
        ):
            session.commit()
            return False

        session.add(
            OwnershipTransferAttempt(
                owner_user_id=owner_user_id,
                peer_hash=peer_hash,
                attempted_at=attempted_at,
            )
        )
        session.commit()
        return True
    except OwnershipTransferRateLimitUnavailableError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
