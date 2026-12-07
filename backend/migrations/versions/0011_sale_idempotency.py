"""Add actor-scoped sale idempotency keys and canonical fingerprints.

Revision ID: 0011_sale_idempotency
Revises: 0010_shared_owner_transfer_rate_limit
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_sale_idempotency"
down_revision: Union[str, None] = "0010_shared_owner_transfer_rate_limit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE sales_idempotency_data AS
        SELECT id, created_by_user_id, sold_at, reference, total_amount_cents,
               NULL AS idempotency_key, NULL AS idempotency_fingerprint, created_at
        FROM sales"""
    )
    op.drop_table("sales")
    op.execute(
        """CREATE TABLE sales (
            id INTEGER NOT NULL,
            created_by_user_id INTEGER,
            sold_at DATETIME NOT NULL,
            reference VARCHAR(200),
            total_amount_cents INTEGER NOT NULL,
            idempotency_key VARCHAR(128),
            idempotency_fingerprint VARCHAR(64),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT ck_sales_total_amount_cents_range
                CHECK (typeof(total_amount_cents) = 'integer'
                       AND total_amount_cents BETWEEN 0 AND 9223372036854775807),
            CONSTRAINT fk_sales_created_by_user_id_users
                FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
            PRIMARY KEY (id)
        )"""
    )
    op.execute(
        """INSERT INTO sales
            (id, created_by_user_id, sold_at, reference, total_amount_cents,
             idempotency_key, idempotency_fingerprint, created_at)
        SELECT id, created_by_user_id, sold_at, reference, total_amount_cents,
               idempotency_key, idempotency_fingerprint, created_at
        FROM sales_idempotency_data"""
    )
    op.drop_table("sales_idempotency_data")
    op.create_index("ix_sales_sold_at_id", "sales", ["sold_at", "id"])
    op.create_index("ix_sales_created_by_user_id", "sales", ["created_by_user_id"])
    op.create_index(
        "uq_sales_actor_idempotency_key",
        "sales",
        ["created_by_user_id", "idempotency_key"],
        unique=True,
    )
    op.execute(
        """CREATE TRIGGER trg_sales_require_actor_before_insert
        BEFORE INSERT ON sales
        WHEN NEW.created_by_user_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'new sales require created_by_user_id');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sales_actor_immutable
        BEFORE UPDATE OF created_by_user_id ON sales
        WHEN NEW.created_by_user_id IS NOT OLD.created_by_user_id
        BEGIN
            SELECT RAISE(ABORT, 'sale actor is immutable');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sales_idempotency_before_insert
        BEFORE INSERT ON sales
        WHEN (NEW.idempotency_key IS NULL) != (NEW.idempotency_fingerprint IS NULL)
          OR (NEW.idempotency_key IS NOT NULL AND (
            length(NEW.idempotency_key) < 16
            OR length(NEW.idempotency_key) > 128
          ))
          OR (NEW.idempotency_fingerprint IS NOT NULL AND (
            length(NEW.idempotency_fingerprint) != 64
          ))
        BEGIN
            SELECT RAISE(ABORT, 'invalid sale idempotency fields');
        END"""
    )
    op.execute(
        """CREATE TRIGGER trg_sales_idempotency_immutable
        BEFORE UPDATE OF idempotency_key, idempotency_fingerprint ON sales
        WHEN NEW.idempotency_key IS NOT OLD.idempotency_key
          OR NEW.idempotency_fingerprint IS NOT OLD.idempotency_fingerprint
        BEGIN
            SELECT RAISE(ABORT, 'sale idempotency fields are immutable');
        END"""
    )


def downgrade() -> None:
    raise RuntimeError(
        "Revision 0011 cannot be downgraded because it removes idempotency replay "
        "identity and may affect persisted sales. Use a reviewed forward migration."
    )
