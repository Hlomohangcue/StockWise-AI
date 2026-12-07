"""Immutable audit records for installation owner transfers."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DDL,
    DateTime,
    ForeignKey,
    Index,
    String,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


class OwnershipTransfer(Base):
    """Record each successful owner transfer without storing credentials."""

    __tablename__ = "ownership_transfers"
    __table_args__ = (
        CheckConstraint(
            "previous_owner_id <> new_owner_id",
            name="ck_ownership_transfers_distinct_users",
        ),
        Index("ix_ownership_transfers_previous_owner_id", "previous_owner_id"),
        Index("ix_ownership_transfers_new_owner_id", "new_owner_id"),
        Index("ix_ownership_transfers_transferred_at", "transferred_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    previous_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    new_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    transferred_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class OwnershipTransferAttempt(Base):
    """Short-lived ownership reauthentication attempts for shared throttling."""

    __tablename__ = "ownership_transfer_attempts"
    __table_args__ = (
        Index(
            "ix_ownership_transfer_attempts_owner_time",
            "owner_user_id",
            "attempted_at",
        ),
        Index(
            "ix_ownership_transfer_attempts_peer_time",
            "peer_hash",
            "attempted_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    peer_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


event.listen(
    Base.metadata,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_ownership_transfers_no_update
        BEFORE UPDATE ON ownership_transfers
        BEGIN
            SELECT RAISE(ABORT, 'ownership transfer records are immutable');
        END"""
    ).execute_if(dialect="sqlite"),
)

event.listen(
    Base.metadata,
    "after_create",
    DDL(
        """CREATE TRIGGER trg_ownership_transfers_no_delete
        BEFORE DELETE ON ownership_transfers
        BEGIN
            SELECT RAISE(ABORT, 'ownership transfer records are immutable');
        END"""
    ).execute_if(dialect="sqlite"),
)
