from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
import backend.app.migration_safety as migration_safety
from backend.app.migration_safety import (
    AdoptionRecoveryError,
    BackupError,
    IncompatibleDatabaseVersionError,
    MigrationSafetyError,
    PublicationRecoveryError,
    SchemaValidationError,
    _expected_baseline_objects,
    _run_alembic,
    _alembic_config,
    adopt_existing_database,
    create_verified_backup,
    restore_database,
    upgrade_database_safely,
    validate_existing_database,
    verify_database_integrity,
    _canonical_sql,
)
from backend.app.models import InventoryBalance, Product, Sale, SaleItem, StockMovement, User


ACTIVE_DATABASE = (Path(__file__).resolve().parents[1] / "data" / "stockwise.db").resolve()
ARCHIVED_DATABASES = {
    path.resolve()
    for path in (Path(__file__).resolve().parents[1] / "data").glob("*.db")
    if path.resolve() != ACTIVE_DATABASE
}


def assert_isolated(path: Path) -> None:
    resolved = path.resolve()
    assert resolved != ACTIVE_DATABASE
    assert resolved not in ARCHIVED_DATABASES


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def model_schema_objects() -> dict[str, tuple[str, str, str]]:
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).all()
        return {
            str(name): (str(kind), str(table), _canonical_sql(str(sql or "")))
            for kind, name, table, sql in rows
        }
    finally:
        engine.dispose()


def test_fresh_database_is_created_by_alembic_baseline(tmp_path):
    database = tmp_path / "fresh" / "stockwise.db"
    assert_isolated(database)

    upgrade_database_safely(database, confirm_upgrade=True)

    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert tables == {
            "products",
            "inventory_balances",
            "stock_movements",
            "sales",
            "sale_items",
            "users",
            "auth_sessions",
            "ownership_transfers",
            "ownership_transfer_attempts",
            "alembic_version",
        }
        product_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(products)").fetchall()
        }
        assert {"tracking_started_at", "tracking_activated_by_user_id"} <= product_columns
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0013_product_tracking",
        )
    verify_database_integrity(database)


def test_canonical_sql_treats_quoted_identifiers_and_parenthesized_timestamp_defaults_as_equivalent():
    batch_emitted = (
        'CREATE TABLE "products" ('
        '"id" INTEGER NOT NULL, '
        '"sku" VARCHAR(100) NOT NULL, '
        '"created_at" DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, '
        '"updated_at" DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, '
        'CONSTRAINT "uq_products_sku" UNIQUE ("sku"), '
        'CONSTRAINT "ck_products_sku_nonempty" CHECK (length(trim("sku")) > 0), '
        'PRIMARY KEY ("id"))'
    )
    handwritten = (
        "CREATE TABLE products ("
        "id INTEGER NOT NULL, "
        "sku VARCHAR(100) NOT NULL, "
        "created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, "
        "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, "
        "CONSTRAINT uq_products_sku UNIQUE (sku), "
        "CONSTRAINT ck_products_sku_nonempty CHECK (length(trim(sku)) > 0), "
        "PRIMARY KEY (id))"
    )
    assert _canonical_sql(batch_emitted) == _canonical_sql(handwritten)


def test_canonical_sql_preserves_single_quoted_literals_inside_check_bodies():
    base = (
        "CREATE TABLE t (x INTEGER, "
        "CONSTRAINT ck_t CHECK (typeof(x) = 'integer' AND x BETWEEN 0 AND 99))"
    )
    same = (
        "CREATE TABLE t (x INTEGER, "
        "CONSTRAINT ck_t CHECK (typeof(x) = 'integer' AND x BETWEEN 0 AND 99))"
    )
    assert _canonical_sql(base) == _canonical_sql(same)

    different_literal = (
        "CREATE TABLE t (x INTEGER, "
        "CONSTRAINT ck_t CHECK (typeof(x) = 'text' AND x BETWEEN 0 AND 99))"
    )
    assert _canonical_sql(base) != _canonical_sql(different_literal)

    different_bound = (
        "CREATE TABLE t (x INTEGER, "
        "CONSTRAINT ck_t CHECK (typeof(x) = 'integer' AND x BETWEEN 0 AND 98))"
    )
    assert _canonical_sql(base) != _canonical_sql(different_bound)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        # Nullability must remain meaningful.
        (
            "CREATE TABLE t (id INTEGER NOT NULL)",
            "CREATE TABLE t (id INTEGER)",
        ),
        # Column types must remain meaningful.
        (
            "CREATE TABLE t (sku VARCHAR(100) NOT NULL)",
            "CREATE TABLE t (sku TEXT NOT NULL)",
        ),
        # Column order must remain meaningful.
        (
            "CREATE TABLE t (id INTEGER, sku TEXT)",
            "CREATE TABLE t (sku TEXT, id INTEGER)",
        ),
        # Foreign-key delete actions must remain meaningful.
        (
            "CREATE TABLE t (u INTEGER, CONSTRAINT fk_t FOREIGN KEY(u) REFERENCES users (id) ON DELETE RESTRICT)",
            "CREATE TABLE t (u INTEGER, CONSTRAINT fk_t FOREIGN KEY(u) REFERENCES users (id) ON DELETE CASCADE)",
        ),
        # Referenced table must remain meaningful.
        (
            "CREATE TABLE t (u INTEGER, CONSTRAINT fk_t FOREIGN KEY(u) REFERENCES users (id) ON DELETE RESTRICT)",
            "CREATE TABLE t (u INTEGER, CONSTRAINT fk_t FOREIGN KEY(u) REFERENCES roles (id) ON DELETE RESTRICT)",
        ),
        # Presence of a unique constraint must remain meaningful.
        (
            "CREATE TABLE t (id INTEGER, CONSTRAINT uq_t_sku UNIQUE (id))",
            "CREATE TABLE t (id INTEGER)",
        ),
        # Literal server defaults other than CURRENT_TIMESTAMP stay meaningful.
        (
            "CREATE TABLE t (is_active BOOLEAN DEFAULT '1' NOT NULL)",
            "CREATE TABLE t (is_active BOOLEAN DEFAULT 0 NOT NULL)",
        ),
        # Parenthesized defaults other than CURRENT_TIMESTAMP stay meaningful.
        (
            "CREATE TABLE t (n INTEGER DEFAULT (1 + 1))",
            "CREATE TABLE t (n INTEGER DEFAULT (2))",
        ),
        # Additional CHECK constraints stay meaningful.
        (
            "CREATE TABLE t (id INTEGER, CONSTRAINT ck_extra CHECK (id > 0))",
            "CREATE TABLE t (id INTEGER)",
        ),
    ],
)
def test_canonical_sql_keeps_materially_different_schemas_unequal(left, right):
    assert _canonical_sql(left) != _canonical_sql(right)


def test_migration_0013_preserves_product_values_adds_tracking_columns_and_keeps_unit_trigger(
    tmp_path,
):
    database = tmp_path / "migration-0013-tracking.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0012_sale_idempotency_validation")

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO users (email,password_hash,role,is_active,must_change_password) "
            "VALUES ('owner@0013.test','$argon2id$owner','owner',1,0)"
        )
        connection.execute(
            "INSERT INTO products "
            "(sku,name,unit,cost_price_cents,selling_price_cents,reorder_level,safety_stock,lead_time_days) "
            "VALUES ('TRK-1','Tracked candidate','kg',100,200,5,2,3)"
        )
        connection.execute(
            "INSERT INTO products "
            "(sku,name,unit,cost_price_cents,selling_price_cents,reorder_level,safety_stock,lead_time_days) "
            "VALUES ('TRK-2','Zero thresholds','kg',100,200,0,0,0)"
        )
        connection.execute(
            "INSERT INTO products "
            "(sku,name,unit,cost_price_cents,selling_price_cents,reorder_level,safety_stock,lead_time_days) "
            "VALUES ('TRK-3','No inventory history','kg',100,200,7,1,2)"
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id,quantity_on_hand_milli) VALUES (1,1500)"
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id,quantity_on_hand_milli) VALUES (2,0)"
        )
        before_products = connection.execute(
            "SELECT id,sku,name,unit,cost_price_cents,selling_price_cents,"
            "reorder_level,safety_stock,lead_time_days,is_active "
            "FROM products ORDER BY id"
        ).fetchall()
        connection.commit()

    _run_alembic(database, "upgrade", "0013_product_tracking")

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(products)").fetchall()
        }
        for name in ("tracking_started_at", "tracking_activated_by_user_id"):
            assert name in columns
            assert columns[name][3] == 0  # nullable
        for name in ("reorder_level", "safety_stock", "lead_time_days"):
            assert columns[name][2].upper() == "INTEGER"
            assert columns[name][3] == 0  # NOT NULL flag cleared by 0013
        assert connection.execute(
            "SELECT tracking_started_at, tracking_activated_by_user_id FROM products ORDER BY id"
        ).fetchall() == [(None, None), (None, None), (None, None)]
        assert connection.execute(
            "SELECT id,sku,name,unit,cost_price_cents,selling_price_cents,"
            "reorder_level,safety_stock,lead_time_days,is_active "
            "FROM products ORDER BY id"
        ).fetchall() == before_products
        assert connection.execute(
            "SELECT reorder_level,safety_stock,lead_time_days FROM products WHERE sku='TRK-2'"
        ).fetchone() == (0, 0, 0)

        tracking_fks = [
            row
            for row in connection.execute("PRAGMA foreign_key_list('products')").fetchall()
            if row[3] == "tracking_activated_by_user_id"
        ]
        assert len(tracking_fks) == 1
        assert tracking_fks[0][2] == "users"
        assert tracking_fks[0][6] == "RESTRICT"

        connection.execute(
            "UPDATE products SET tracking_started_at='2026-01-01 00:00:00', "
            "tracking_activated_by_user_id=1 WHERE sku='TRK-1'"
        )
        connection.execute(
            "UPDATE products SET reorder_level=NULL, safety_stock=NULL, lead_time_days=NULL "
            "WHERE sku='TRK-3'"
        )
        connection.commit()
        assert connection.execute(
            "SELECT tracking_started_at, tracking_activated_by_user_id FROM products WHERE sku='TRK-1'"
        ).fetchone() == ("2026-01-01 00:00:00", 1)
        assert connection.execute(
            "SELECT reorder_level,safety_stock,lead_time_days FROM products WHERE sku='TRK-3'"
        ).fetchone() == (None, None, None)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",
            ("trg_products_unit_immutable_after_inventory_history",),
        ).fetchone()
        assert trigger is not None

        with pytest.raises(
            sqlite3.IntegrityError,
            match="product unit immutable after inventory history",
        ):
            connection.execute("UPDATE products SET unit='each' WHERE sku='TRK-1'")
        connection.rollback()
        with pytest.raises(
            sqlite3.IntegrityError,
            match="product unit immutable after inventory history",
        ):
            connection.execute("UPDATE products SET unit='each' WHERE sku='TRK-2'")
        connection.rollback()

        connection.execute("UPDATE products SET unit='each' WHERE sku='TRK-3'")
        connection.execute("UPDATE products SET unit='kg' WHERE sku='TRK-1'")
        connection.execute("UPDATE products SET name='Renamed tracked candidate' WHERE sku='TRK-1'")
        assert connection.execute(
            "SELECT unit,name FROM products WHERE sku='TRK-1'"
        ).fetchone() == ("kg", "Renamed tracked candidate")

    verify_database_integrity(database)


def test_migration_0012_preserves_legacy_sales_items_actors_and_foreign_keys(tmp_path):
    database = tmp_path / "migration-0012-preservation.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0005_staff_lifecycle")

    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO users (email,password_hash,role,is_active,must_change_password) "
            "VALUES ('legacy-owner@0012.test','$argon2id$legacy','owner',1,0)"
        )
        connection.execute(
            "INSERT INTO products "
            "(sku,name,unit,cost_price_cents,selling_price_cents,reorder_level,safety_stock,lead_time_days) "
            "VALUES ('LEGACY-0012','Legacy 0012','item',100,250,0,0,0)"
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id,quantity_on_hand_milli) "
            "VALUES (1,1000)"
        )
        connection.execute(
            "INSERT INTO sales (sold_at,reference,total_amount_cents) "
            "VALUES ('2025-02-01 10:00:00','legacy-0012',250)"
        )
        connection.execute(
            "INSERT INTO stock_movements "
            "(product_id,movement_type,quantity_milli,quantity_before_milli,"
            "quantity_after_milli,reason,reference) "
            "VALUES (1,'ISSUE',1000,2000,1000,'Sale','legacy-0012')"
        )
        connection.execute(
            "INSERT INTO sale_items "
            "(sale_id,product_id,stock_movement_id,product_sku,product_name,"
            "quantity_milli,unit_price_cents,line_total_cents) "
            "VALUES (1,1,1,'LEGACY-0012','Legacy 0012',1000,250,250)"
        )
        connection.commit()

    _run_alembic(database, "upgrade", "0012_sale_idempotency_validation")

    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        assert connection.execute(
            "SELECT created_by_user_id,idempotency_key,idempotency_fingerprint "
            "FROM sales WHERE id=1"
        ).fetchone() == (None, None, None)
        assert connection.execute(
            "SELECT actor_user_id FROM stock_movements WHERE id=1"
        ).fetchone() == (None,)
        assert connection.execute(
            "SELECT sale_id,product_id,stock_movement_id,product_sku,product_name,"
            "quantity_milli,unit_price_cents,line_total_cents FROM sale_items WHERE id=1"
        ).fetchone() == (1, 1, 1, "LEGACY-0012", "Legacy 0012", 1000, 250, 250)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        sale_items_fks = {
            (row[2], row[3], row[4], row[6])
            for row in connection.execute("PRAGMA foreign_key_list('sale_items')")
        }
        assert ("sales", "sale_id", "id", "RESTRICT") in sale_items_fks
        assert ("products", "product_id", "id", "RESTRICT") in sale_items_fks
        assert ("stock_movements", "stock_movement_id", "id", "RESTRICT") in sale_items_fks

    verify_database_integrity(database)


def test_sale_idempotency_migration_preserves_history_and_enforces_unique_keys(tmp_path):
    database = tmp_path / "sale-idempotency.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0010_shared_owner_transfer_rate_limit")

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO users (email,password_hash,role,is_active,must_change_password) "
            "VALUES ('owner@idempotency.test','$argon2id$legacy','owner',1,0)"
        )
        owner_id = connection.execute(
            "SELECT id FROM users WHERE email='owner@idempotency.test'"
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO sales "
            "(created_by_user_id,sold_at,reference,total_amount_cents) "
            "VALUES (?, '2025-01-01 10:00:00', 'legacy', 250)",
            (owner_id,),
        )
        connection.execute(
            "INSERT INTO sales "
            "(created_by_user_id,sold_at,reference,total_amount_cents) "
            "VALUES (?, '2025-01-02 10:00:00', 'legacy-two', 500)",
            (owner_id,),
        )
        connection.commit()

    _run_alembic(database, "upgrade", "0011_sale_idempotency")
    _run_alembic(database, "upgrade", "0012_sale_idempotency_validation")

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(sales)").fetchall()
        }
        assert "idempotency_key" in columns
        assert "idempotency_fingerprint" in columns
        assert connection.execute(
            "SELECT count(*) FROM sales "
            "WHERE idempotency_key IS NULL AND idempotency_fingerprint IS NULL"
        ).fetchone() == (2,)

        fingerprint = "a" * 64
        connection.execute(
            "INSERT INTO sales "
            "(created_by_user_id,sold_at,reference,total_amount_cents,"
            "idempotency_key,idempotency_fingerprint) "
            "VALUES (?, '2025-01-03 10:00:00', 'new', 100, ?, ?)",
            (owner_id, "sale-idempotency-001", fingerprint),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO sales "
                "(created_by_user_id,sold_at,reference,total_amount_cents,"
                "idempotency_key,idempotency_fingerprint) "
                "VALUES (?, '2025-01-04 10:00:00', 'duplicate', 200, ?, ?)",
                (owner_id, "sale-idempotency-001", "b" * 64),
            )
        connection.rollback()

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO sales "
                "(created_by_user_id,sold_at,reference,total_amount_cents,"
                "idempotency_key,idempotency_fingerprint) "
                "VALUES (?, '2025-01-05 10:00:00', 'partial', 100, ?, NULL)",
                (owner_id, "sale-idempotency-002"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO sales "
                "(created_by_user_id,sold_at,reference,total_amount_cents,"
                "idempotency_key,idempotency_fingerprint) "
                "VALUES (?, '2025-01-06 10:00:00', 'bad-key', 100, ?, ?)",
                (owner_id, "bad/key-xxxxxxx", "a" * 64),
            )
        for key in ("short", "x" * 129):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO sales "
                    "(created_by_user_id,sold_at,reference,total_amount_cents,"
                    "idempotency_key,idempotency_fingerprint) "
                    "VALUES (?, '2025-01-06 10:00:00', 'bad-key-length', 100, ?, ?)",
                    (owner_id, key, "b" * 64),
                )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO sales "
                "(created_by_user_id,sold_at,reference,total_amount_cents,"
                "idempotency_key,idempotency_fingerprint) "
                "VALUES (?, '2025-01-07 10:00:00', 'bad-fingerprint', 100, ?, ?)",
                (owner_id, "sale-idempotency-003", "A" * 64),
            )

    verify_database_integrity(database)

def test_migration_schema_matches_model_schema_objects(tmp_path):
    migrated = tmp_path / "migrated.db"
    assert_isolated(migrated)
    upgrade_database_safely(migrated, confirm_upgrade=True)

    with sqlite3.connect(migrated) as connection:
        migration_objects = {
            str(name): (str(kind), str(table), _canonical_sql(str(sql or "")))
            for kind, name, table, sql in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "WHERE name NOT LIKE 'sqlite_%' AND name != 'alembic_version' ORDER BY type, name"
            )
        }
    expected = model_schema_objects()
    assert migration_objects == expected


def test_product_unit_immutability_migration_preserves_history_and_installs_trigger(tmp_path):
    database = tmp_path / "product-unit-immutability.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0006_sale_actor_attribution")

    with sqlite3.connect(database) as connection:
        connection.executemany(
            "INSERT INTO products "
            "(sku,name,unit,cost_price_cents,selling_price_cents,reorder_level,safety_stock,lead_time_days) "
            "VALUES (?, ?, 'kg', 100, 200, 0, 0, 0)",
            [(f"UNIT-{index}", f"Product {index}") for index in range(1, 5)],
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id, quantity_on_hand_milli) VALUES (2, 0)"
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id, quantity_on_hand_milli) VALUES (4, 1500)"
        )
        connection.executemany(
            "INSERT INTO stock_movements "
            "(product_id,movement_type,quantity_milli,quantity_before_milli,quantity_after_milli) "
            "VALUES (?, 'RECEIVE', 1000, 0, 1000)",
            [(3,), (4,)],
        )
        before_products = connection.execute(
            "SELECT id,sku,name,unit,cost_price_cents,selling_price_cents "
            "FROM products ORDER BY id"
        ).fetchall()
        before_balances = connection.execute(
            "SELECT product_id,quantity_on_hand_milli FROM inventory_balances ORDER BY product_id"
        ).fetchall()
        before_movements = connection.execute(
            "SELECT id,product_id,movement_type,quantity_milli,quantity_before_milli,"
            "quantity_after_milli,reason,reference FROM stock_movements ORDER BY id"
        ).fetchall()

    _run_alembic(database, "upgrade", "0007_product_unit_immutability")

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT id,sku,name,unit,cost_price_cents,selling_price_cents "
            "FROM products ORDER BY id"
        ).fetchall() == before_products
        assert connection.execute(
            "SELECT product_id,quantity_on_hand_milli FROM inventory_balances ORDER BY product_id"
        ).fetchall() == before_balances
        assert connection.execute(
            "SELECT id,product_id,movement_type,quantity_milli,quantity_before_milli,"
            "quantity_after_milli,reason,reference FROM stock_movements ORDER BY id"
        ).fetchall() == before_movements
        trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",
            ("trg_products_unit_immutable_after_inventory_history",),
        ).fetchone()
        assert trigger is not None

        connection.execute("UPDATE products SET unit='each' WHERE id=1")
        with pytest.raises(
            sqlite3.IntegrityError,
            match="product unit immutable after inventory history",
        ):
            connection.execute("UPDATE products SET unit='each' WHERE id=2")
        with pytest.raises(
            sqlite3.IntegrityError,
            match="product unit immutable after inventory history",
        ):
            connection.execute("UPDATE products SET unit='each' WHERE id=3")
        with pytest.raises(
            sqlite3.IntegrityError,
            match="product unit immutable after inventory history",
        ):
            connection.execute("UPDATE products SET unit='each' WHERE id=4")

        connection.execute("UPDATE products SET unit='kg' WHERE id=2")
        connection.execute("UPDATE products SET name='Renamed product' WHERE id=2")
        assert connection.execute(
            "SELECT unit,name FROM products WHERE id=2"
        ).fetchone() == ("kg", "Renamed product")

def test_auth_foundation_migration_creates_constrained_user_and_session_tables(tmp_path):
    database = tmp_path / "auth-foundation.db"
    assert_isolated(database)
    upgrade_database_safely(database, confirm_upgrade=True)

    with sqlite3.connect(database) as connection:
        user_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()[0]
        session_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='auth_sessions'"
        ).fetchone()[0]
        assert "ck_users_email_normalized" in user_sql
        assert "ck_users_role_valid" in user_sql
        assert "ck_users_password_hash_argon2id" in user_sql
        assert "ck_auth_sessions_token_hash_sha256_hex" in session_sql
        assert connection.execute("PRAGMA foreign_key_list('auth_sessions')").fetchall()
        indexes = {
            row[1]
            for row in connection.execute("PRAGMA index_list('auth_sessions')").fetchall()
        }
        assert "ix_auth_sessions_user_revoked" in indexes
        assert "ix_auth_sessions_expires_at" in indexes
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0013_product_tracking",
        )

def test_owner_transfer_migration_preserves_accounts_and_creates_immutable_audit(tmp_path):
    database = tmp_path / "owner-transfer-audit.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0008_inventory_movement_actor_required")

    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO users (email,password_hash,role) VALUES "
            "('owner@example.com','$argon2id$owner','owner'),"
            "('staff@example.com','$argon2id$staff','staff')"
        )
        connection.execute(
            "INSERT INTO auth_sessions (user_id,token_hash,expires_at) "
            "VALUES (1, ?, '2030-01-01 00:00:00')",
            ("a" * 64,),
        )
        users_before = connection.execute(
            "SELECT id,email,role,is_active,must_change_password FROM users ORDER BY id"
        ).fetchall()
        sessions_before = connection.execute(
            "SELECT id,user_id,token_hash,expires_at,revoked_at FROM auth_sessions"
        ).fetchall()

    _run_alembic(database, "upgrade", "0009_controlled_owner_transfer")

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT id,email,role,is_active,must_change_password FROM users ORDER BY id"
        ).fetchall() == users_before
        assert connection.execute(
            "SELECT id,user_id,token_hash,expires_at,revoked_at FROM auth_sessions"
        ).fetchall() == sessions_before
        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info('ownership_transfers')"
            ).fetchall()
        }
        assert columns == {
            "id",
            "previous_owner_id",
            "new_owner_id",
            "transferred_at",
        }
        foreign_keys = connection.execute(
            "PRAGMA foreign_key_list('ownership_transfers')"
        ).fetchall()
        assert len(foreign_keys) == 2
        indexes = {
            row[1]
            for row in connection.execute(
                "PRAGMA index_list('ownership_transfers')"
            ).fetchall()
        }
        assert indexes == {
            "ix_ownership_transfers_previous_owner_id",
            "ix_ownership_transfers_new_owner_id",
            "ix_ownership_transfers_transferred_at",
        }

        connection.execute(
            "INSERT INTO ownership_transfers (previous_owner_id,new_owner_id) "
            "VALUES (1,2)"
        )
        with pytest.raises(
            sqlite3.IntegrityError,
            match="ownership transfer records are immutable",
        ):
            connection.execute(
                "UPDATE ownership_transfers SET new_owner_id=1 WHERE id=1"
            )
        with pytest.raises(
            sqlite3.IntegrityError,
            match="ownership transfer records are immutable",
        ):
            connection.execute("DELETE FROM ownership_transfers WHERE id=1")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO ownership_transfers (previous_owner_id,new_owner_id) "
                "VALUES (1,1)"
            )
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() == ("0009_controlled_owner_transfer",)

    from alembic import command

    from backend.app.migration_safety import _alembic_config

    with pytest.raises(RuntimeError, match="ownership-transfer history"):
        command.downgrade(
            _alembic_config(database),
            "0008_inventory_movement_actor_required",
        )

def test_shared_owner_transfer_rate_limit_migration_preserves_data_and_refuses_downgrade(
    tmp_path,
):
    from alembic import command

    database = tmp_path / "owner-transfer-rate-limit.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0009_controlled_owner_transfer")

    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO users (email,password_hash,role) VALUES "
            "('owner@example.com','$argon2id$owner','owner'),"
            "('staff@example.com','$argon2id$staff','staff')"
        )
        connection.execute(
            "INSERT INTO auth_sessions (user_id,token_hash,expires_at) "
            "VALUES (1, ?, '2030-01-01 00:00:00')",
            ("a" * 64,),
        )
        users_before = connection.execute(
            "SELECT id,email,role,is_active,must_change_password FROM users ORDER BY id"
        ).fetchall()
        sessions_before = connection.execute(
            "SELECT id,user_id,token_hash,expires_at,revoked_at FROM auth_sessions"
        ).fetchall()

    _run_alembic(database, "upgrade", "0010_shared_owner_transfer_rate_limit")

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT id,email,role,is_active,must_change_password FROM users ORDER BY id"
        ).fetchall() == users_before
        assert connection.execute(
            "SELECT id,user_id,token_hash,expires_at,revoked_at FROM auth_sessions"
        ).fetchall() == sessions_before
        assert connection.execute(
            "SELECT COUNT(*) FROM ownership_transfer_attempts"
        ).fetchone() == (0,)
        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info('ownership_transfer_attempts')"
            ).fetchall()
        }
        assert columns == {"id", "owner_user_id", "peer_hash", "attempted_at"}
        foreign_keys = connection.execute(
            "PRAGMA foreign_key_list('ownership_transfer_attempts')"
        ).fetchall()
        assert len(foreign_keys) == 1
        assert foreign_keys[0][6].upper() == "CASCADE"
        indexes = {
            row[1]
            for row in connection.execute(
                "PRAGMA index_list('ownership_transfer_attempts')"
            ).fetchall()
        }
        assert indexes == {
            "ix_ownership_transfer_attempts_owner_time",
            "ix_ownership_transfer_attempts_peer_time",
        }
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() == ("0010_shared_owner_transfer_rate_limit",)

    from backend.app.migration_safety import _alembic_config

    with pytest.raises(RuntimeError, match="0010"):
        command.downgrade(_alembic_config(database), "0009_controlled_owner_transfer")

def test_staff_lifecycle_migration_defaults_existing_accounts_and_refuses_downgrade(tmp_path):
    from alembic import command

    from backend.app.migration_safety import _alembic_config

    database = tmp_path / "staff-lifecycle-migration.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0004_single_owner")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO users (email,password_hash,role) VALUES "
            "('owner@example.com','$argon2id$placeholder','owner'),"
            "('staff@example.com','$argon2id$placeholder','staff')"
        )

    command.upgrade(_alembic_config(database), "0005_staff_lifecycle")
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT email,must_change_password FROM users ORDER BY id"
        ).fetchall() == [("owner@example.com", 0), ("staff@example.com", 0)]
        connection.execute(
            "UPDATE users SET must_change_password=1 WHERE role='staff'"
        )

    with pytest.raises(RuntimeError, match="temporary-password state"):
        command.downgrade(_alembic_config(database), "0004_single_owner")

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT role,must_change_password FROM users ORDER BY id"
        ).fetchall() == [("owner", 0), ("staff", 1)]
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='uq_users_single_owner'"
        ).fetchone() is not None


def test_single_owner_migration_enforces_partial_unique_index_and_refuses_downgrade(tmp_path):
    from alembic import command

    from backend.app.migration_safety import _alembic_config

    database = tmp_path / "single-owner.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0004_single_owner")

    with sqlite3.connect(database) as connection:
        index = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='uq_users_single_owner'"
        ).fetchone()
        assert index is not None
        assert "UNIQUE INDEX" in index[0].upper()
        assert "WHERE role = 'owner'" in index[0]
        connection.execute(
            "INSERT INTO users (email,password_hash,role) VALUES "
            "('owner@example.com','$argon2id$placeholder','owner')"
        )
        connection.execute(
            "INSERT INTO users (email,password_hash,role) VALUES "
            "('staff1@example.com','$argon2id$placeholder','staff'),"
            "('staff2@example.com','$argon2id$placeholder','staff')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO users (email,password_hash,role) VALUES "
                "('owner2@example.com','$argon2id$placeholder','owner')"
            )

    with pytest.raises(RuntimeError, match="one-owner invariant"):
        command.downgrade(_alembic_config(database), "0003_auth_foundation")

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM users WHERE role='owner'"
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM users WHERE role='staff'"
        ).fetchone() == (2,)


def test_current_migration_head_refuses_downgrade(tmp_path):
    from alembic import command

    database = tmp_path / "auth-no-downgrade.db"
    assert_isolated(database)
    upgrade_database_safely(database, confirm_upgrade=True)

    with pytest.raises(RuntimeError, match="0013"):
        command.downgrade(_alembic_config(database), "0002_scaled_integer_values")


def test_actor_attribution_migration_still_refuses_downgrade(tmp_path):
    from alembic import command

    database = tmp_path / "actor-attribution-no-downgrade.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0006_sale_actor_attribution")

    with pytest.raises(RuntimeError, match="sale and ISSUE actor attribution"):
        command.downgrade(_alembic_config(database), "0005_staff_lifecycle")


def test_legacy_sale_item_delete_is_rejected_after_actor_migration(tmp_path):
    database = tmp_path / "legacy-actor-attribution.db"
    assert_isolated(database)
    _run_alembic(database, "upgrade", "0005_staff_lifecycle")

    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO users (email,password_hash,role) VALUES "
            "('owner@legacy-test.test','$argon2id$legacy','owner')"
        )
        connection.execute(
            "INSERT INTO products "
            "(sku,name,unit,cost_price_cents,selling_price_cents,reorder_level,safety_stock,lead_time_days) "
            "VALUES ('LEGACY-1','Legacy product','unit',100,200,0,0,0)"
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id,quantity_on_hand_milli) VALUES (1,1000)"
        )
        connection.execute(
            "INSERT INTO sales (sold_at,reference,total_amount_cents) "
            "VALUES ('2025-01-02 03:04:05','legacy-sale',200)"
        )
        connection.execute(
            "INSERT INTO stock_movements "
            "(product_id,movement_type,quantity_milli,quantity_before_milli,quantity_after_milli,reason,reference) "
            "VALUES (1,'ISSUE',1000,2000,1000,'Sale','legacy-sale')"
        )
        connection.execute(
            "INSERT INTO sale_items "
            "(sale_id,product_id,stock_movement_id,product_sku,product_name,"
            "quantity_milli,unit_price_cents,line_total_cents) "
            "VALUES (1,1,1,'LEGACY-1','Legacy product',1000,200,200)"
        )
        connection.commit()

        before = {
            "sale": connection.execute(
                "SELECT id,sold_at,reference,total_amount_cents,created_at FROM sales WHERE id=1"
            ).fetchone(),
            "movement": connection.execute(
                "SELECT id,product_id,movement_type,quantity_milli,quantity_before_milli,"
                "quantity_after_milli,reason,reference,created_at FROM stock_movements WHERE id=1"
            ).fetchone(),
            "item": connection.execute(
                "SELECT id,sale_id,product_id,stock_movement_id,product_sku,product_name,"
                "quantity_milli,unit_price_cents,line_total_cents FROM sale_items WHERE id=1"
            ).fetchone(),
            "balance": connection.execute(
                "SELECT product_id,quantity_on_hand_milli FROM inventory_balances WHERE product_id=1"
            ).fetchone(),
        }

    _run_alembic(database, "upgrade", "head")

    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        assert connection.execute(
            "SELECT created_by_user_id FROM sales WHERE id=1"
        ).fetchone() == (None,)
        assert connection.execute(
            "SELECT actor_user_id FROM stock_movements WHERE id=1"
        ).fetchone() == (None,)
        actor_trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' "
            "AND name='trg_stock_movements_require_actor_before_insert'"
        ).fetchone()
        assert actor_trigger is not None
        sales_actor_fk = next(
            row for row in connection.execute("PRAGMA foreign_key_list('sales')")
            if row[3] == "created_by_user_id"
        )
        movement_actor_fk = next(
            row for row in connection.execute("PRAGMA foreign_key_list('stock_movements')")
            if row[3] == "actor_user_id"
        )
        assert sales_actor_fk[2] == movement_actor_fk[2] == "users"
        assert sales_actor_fk[6] == movement_actor_fk[6] == "RESTRICT"
        assert "ix_sales_created_by_user_id" in {
            row[1] for row in connection.execute("PRAGMA index_list('sales')")
        }
        assert "ix_stock_movements_actor_user_id" in {
            row[1] for row in connection.execute("PRAGMA index_list('stock_movements')")
        }
        with pytest.raises(sqlite3.IntegrityError, match="sale actor is immutable"):
            connection.execute(
                "UPDATE sales SET created_by_user_id=1 WHERE id=1"
            )
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="movement actor is immutable"):
            connection.execute(
                "UPDATE stock_movements SET actor_user_id=1 WHERE id=1"
            )
        connection.rollback()
        after = {
            "sale": connection.execute(
                "SELECT id,sold_at,reference,total_amount_cents,created_at FROM sales WHERE id=1"
            ).fetchone(),
            "movement": connection.execute(
                "SELECT id,product_id,movement_type,quantity_milli,quantity_before_milli,"
                "quantity_after_milli,reason,reference,created_at FROM stock_movements WHERE id=1"
            ).fetchone(),
            "item": connection.execute(
                "SELECT id,sale_id,product_id,stock_movement_id,product_sku,product_name,"
                "quantity_milli,unit_price_cents,line_total_cents FROM sale_items WHERE id=1"
            ).fetchone(),
            "balance": connection.execute(
                "SELECT product_id,quantity_on_hand_milli FROM inventory_balances WHERE product_id=1"
            ).fetchone(),
        }
        assert after == before

        with pytest.raises(sqlite3.IntegrityError, match="sale item associations are immutable"):
            connection.execute("DELETE FROM sale_items WHERE id=1")
        connection.rollback()

        assert connection.execute("SELECT count(*) FROM sale_items WHERE id=1").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM sales WHERE id=1").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM stock_movements WHERE id=1").fetchone() == (1,)
        assert connection.execute(
            "SELECT stock_movement_id FROM sale_items WHERE id=1"
        ).fetchone() == (1,)

        with pytest.raises(sqlite3.IntegrityError, match="new sales require created_by_user_id"):
            connection.execute(
                "INSERT INTO sales (sold_at,reference,total_amount_cents) "
                "VALUES ('2026-01-01 00:00:00','missing-actor',0)"
            )
        connection.rollback()
        connection.execute(
            "INSERT INTO sales (created_by_user_id,sold_at,reference,total_amount_cents) "
            "VALUES (1,'2026-01-01 00:00:00','attributed-sale',0)"
        )
        assert connection.execute(
            "SELECT created_by_user_id FROM sales WHERE reference='attributed-sale'"
        ).fetchone() == (1,)

        with pytest.raises(
            sqlite3.IntegrityError,
            match="stock movement actor required",
        ):
            connection.execute(
                "INSERT INTO stock_movements "
                "(product_id,movement_type,quantity_milli,quantity_before_milli,"
                "quantity_after_milli) VALUES (1,'RECEIVE',500,1000,1500)"
            )
        connection.rollback()
        connection.execute(
            "INSERT INTO stock_movements "
            "(actor_user_id,product_id,movement_type,quantity_milli,"
            "quantity_before_milli,quantity_after_milli) "
            "VALUES (1,1,'RECEIVE',500,1000,1500)"
        )
        assert connection.execute(
            "SELECT actor_user_id,quantity_milli FROM stock_movements WHERE id=2"
        ).fetchone() == (1, 500)


def test_migrated_sale_item_check_matches_model_and_enforces_half_up(tmp_path):
    database = tmp_path / "sale-item-check.db"
    assert_isolated(database)
    upgrade_database_safely(database, confirm_upgrade=True)
    engine = create_engine(sqlite_url(database))
    try:
        model_engine = create_engine("sqlite://")
        try:
            Base.metadata.create_all(model_engine)
            model_checks = {
                item["name"]: " ".join(item["sqltext"].split())
                for item in inspect(model_engine).get_check_constraints("sale_items")
            }
            migrated_checks = {
                item["name"]: " ".join(item["sqltext"].split())
                for item in inspect(engine).get_check_constraints("sale_items")
            }
            assert migrated_checks == model_checks
            assert "quantity_milli" in migrated_checks[
                "ck_sale_items_line_total_matches_quantity_price"
            ]
        finally:
            model_engine.dispose()

        factory = sessionmaker(bind=engine)
        with factory() as session:
            owner = User(
                email="owner@migration-test.test",
                password_hash="$argon2id$test",
                role="owner",
            )
            session.add(owner)
            session.flush()
            product = Product(
                sku="ROUND-HALF-UP",
                name="Rounding test",
                unit="item",
                cost_price=Decimal("1.00"),
                selling_price=Decimal("2.01"),
                reorder_level=0,
                safety_stock=0,
                lead_time_days=0,
            )
            sale = Sale(
                created_by_user_id=owner.id,
                sold_at=datetime(2026, 1, 1),
                total_amount=Decimal("1.01"),
            )
            session.add_all([product, sale])
            session.flush()
            valid_movement = StockMovement(
                product_id=product.id,
                actor_user_id=owner.id,
                movement_type="ISSUE",
                quantity=Decimal("0.500"),
                quantity_before=Decimal("1.000"),
                quantity_after=Decimal("0.500"),
            )
            invalid_movement = StockMovement(
                product_id=product.id,
                actor_user_id=owner.id,
                movement_type="ISSUE",
                quantity=Decimal("0.500"),
                quantity_before=Decimal("1.000"),
                quantity_after=Decimal("0.500"),
            )
            session.add_all([valid_movement, invalid_movement])
            session.commit()
            ids = product.id, sale.id, valid_movement.id, invalid_movement.id

        product_id, sale_id, valid_movement_id, invalid_movement_id = ids
        insert = text(
            "INSERT INTO sale_items "
            "(sale_id, product_id, stock_movement_id, product_sku, product_name, "
            "quantity_milli, unit_price_cents, line_total_cents) "
            "VALUES (:sale, :product, :movement, 'ROUND-HALF-UP', 'Rounding test', "
            "500, 201, :total)"
        )
        with engine.begin() as connection:
            connection.execute(
                insert,
                {"sale": sale_id, "product": product_id, "movement": valid_movement_id, "total": 101},
            )
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    insert,
                    {"sale": sale_id, "product": product_id, "movement": invalid_movement_id, "total": 100},
                )
    finally:
        engine.dispose()


def compatible_unversioned_fixture(path: Path) -> Path:
    assert_isolated(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _run_alembic(path, "upgrade", "0001_initial")
    engine = create_engine(sqlite_url(path))
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE alembic_version")
    finally:
        engine.dispose()
    return path

def versioned_baseline_fixture(path: Path, *, cost_price="1.25") -> Path:
    assert_isolated(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _run_alembic(path, "upgrade", "0001_initial")
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO products (sku,name,unit,cost_price,selling_price,reorder_level,safety_stock,lead_time_days) "
            "VALUES ('MIGRATE-1','Migrated item','unit',?,2.50,0,0,0)",
            (cost_price,),
        )
        connection.execute(
            "INSERT INTO inventory_balances (product_id,quantity_on_hand) VALUES (1,0.500)"
        )
        connection.execute(
            "INSERT INTO stock_movements (product_id,movement_type,quantity,quantity_before,quantity_after) "
            "VALUES (1,'ISSUE',0.500,1.000,0.500)"
        )
        connection.execute(
            "INSERT INTO sales (sold_at,total_amount) VALUES ('2026-01-01 00:00:00',1.25)"
        )
        connection.execute(
            "INSERT INTO sale_items (sale_id,product_id,stock_movement_id,product_sku,product_name,quantity,unit_price,line_total) "
            "VALUES (1,1,1,'MIGRATE-1','Migrated item',0.500,2.50,1.25)"
        )
        connection.commit()
    return path


def test_integer_scaled_upgrade_preserves_exact_decimal_business_values(tmp_path):
    from backend.app.models import InventoryBalance

    database = versioned_baseline_fixture(tmp_path / "versioned-with-data.db")
    backup = tmp_path / "backup" / "before-scaled-values.db"
    upgrade_database_safely(
        database,
        backup_path=backup,
        confirm_upgrade=True,
    )
    verify_database_integrity(backup)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT cost_price_cents,selling_price_cents FROM products"
        ).fetchone() == (125, 250)
        assert connection.execute(
            "SELECT quantity_on_hand_milli FROM inventory_balances"
        ).fetchone() == (500,)
        assert connection.execute(
            "SELECT quantity_milli,quantity_before_milli,quantity_after_milli FROM stock_movements"
        ).fetchone() == (500, 1000, 500)
        assert connection.execute(
            "SELECT total_amount_cents FROM sales"
        ).fetchone() == (125,)
        assert connection.execute(
            "SELECT quantity_milli,unit_price_cents,line_total_cents FROM sale_items"
        ).fetchone() == (500, 250, 125)

    engine = create_engine(sqlite_url(database))
    try:
        with sessionmaker(bind=engine)() as session:
            product = session.query(Product).one()
            balance = session.query(InventoryBalance).one()
            sale = session.query(Sale).one()
            item = session.query(SaleItem).one()
            assert product.cost_price == Decimal("1.25")
            assert product.selling_price == Decimal("2.50")
            assert balance.quantity_on_hand == Decimal("0.500")
            assert sale.total_amount == Decimal("1.25")
            assert item.unit_price == Decimal("2.50")
            assert item.line_total == Decimal("1.25")
    finally:
        engine.dispose()


@pytest.mark.parametrize("cost_price", ["1.234", "2.01"])
def test_integer_scaled_upgrade_rejects_ambiguous_legacy_real_and_preserves_source(
    tmp_path, cost_price
):
    database = versioned_baseline_fixture(
        tmp_path / "versioned-invalid-decimal.db",
        cost_price=cost_price,
    )
    before = digest(database)
    backup = tmp_path / "backup" / "invalid-pre-upgrade.db"

    with pytest.raises(ValueError, match="ambiguous SQLite REAL"):
        upgrade_database_safely(
            database,
            backup_path=backup,
            confirm_upgrade=True,
        )

    assert digest(database) == before
    verify_database_integrity(backup)
    assert not list(database.parent.glob(".*.stockwise-stage-*.db"))


def test_compatible_existing_schema_validates_then_requires_explicit_adoption(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "existing.db")

    result = validate_existing_database(database)
    assert "products" in result.tables
    assert result.foreign_key_count > 0

    before = digest(database)
    backup = tmp_path / "backups" / "existing-before-adoption.db"
    with pytest.raises(MigrationSafetyError, match="confirm_adoption"):
        adopt_existing_database(database, backup)
    assert digest(database) == before
    assert not backup.exists()

    created_backup = adopt_existing_database(
        database, backup, confirm_adoption=True
    )
    assert created_backup == backup.resolve()
    verify_database_integrity(backup)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0001_initial",
        )


@pytest.mark.parametrize(
    "failure_stage",
    ["staging-copy", "stamping", "staged-validation", "publication", "post-publication"],
)
def test_adoption_failures_preserve_original_bytes_and_verified_backup(
    tmp_path, monkeypatch, failure_stage
):
    database = compatible_unversioned_fixture(tmp_path / f"adoption-{failure_stage}.db")
    original_hash = digest(database)
    backup = tmp_path / "backups" / f"{failure_stage}.db"

    if failure_stage == "staging-copy":
        monkeypatch.setattr(
            migration_safety,
            "_copy_database",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("injected staging-copy failure")),
        )
    elif failure_stage == "stamping":
        monkeypatch.setattr(
            migration_safety,
            "_run_alembic",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("injected stamping failure")),
        )
    elif failure_stage == "staged-validation":
        original_integrity_check = migration_safety.verify_database_integrity

        def fail_staged_integrity(path):
            if ".stockwise-stage-" in path.name:
                raise BackupError("injected staged integrity-check failure")
            return original_integrity_check(path)

        monkeypatch.setattr(
            migration_safety,
            "verify_database_integrity",
            fail_staged_integrity,
        )
    elif failure_stage == "publication":
        monkeypatch.setattr(
            migration_safety.os,
            "replace",
            lambda *_args: (_ for _ in ()).throw(OSError("injected publication failure")),
        )
    else:
        original_integrity_check = migration_safety.verify_database_integrity
        failed = False

        def fail_after_publish(path):
            nonlocal failed
            if path.resolve() == database.resolve() and digest(path) != original_hash and not failed:
                failed = True
                raise BackupError("injected post-publication verification failure")
            return original_integrity_check(path)

        monkeypatch.setattr(migration_safety, "verify_database_integrity", fail_after_publish)

    with pytest.raises((RuntimeError, OSError, MigrationSafetyError)):
        adopt_existing_database(database, backup, confirm_adoption=True)

    assert digest(database) == original_hash
    verify_database_integrity(database)
    assert backup.is_file()
    verify_database_integrity(backup)
    assert not list(database.parent.glob(".*.stockwise-stage-*.db"))
    assert not list(database.parent.glob(".*.stockwise-rollback-*.db"))


def test_adoption_validation_failure_and_existing_backup_are_non_destructive(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "validation-failure.db")
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE products DROP COLUMN updated_at")
    original_hash = digest(database)
    backup = tmp_path / "backups" / "must-not-be-created.db"
    with pytest.raises(SchemaValidationError):
        adopt_existing_database(database, backup, confirm_adoption=True)
    assert digest(database) == original_hash
    assert not backup.exists()

    valid_database = compatible_unversioned_fixture(tmp_path / "existing-backup.db")
    valid_hash = digest(valid_database)
    existing_backup = tmp_path / "backups" / "user-file.db"
    existing_backup.parent.mkdir(parents=True, exist_ok=True)
    existing_backup.write_bytes(b"user-owned backup bytes")
    backup_hash = digest(existing_backup)
    with pytest.raises(BackupError, match="refusing to overwrite"):
        adopt_existing_database(valid_database, existing_backup, confirm_adoption=True)
    assert digest(valid_database) == valid_hash
    assert digest(existing_backup) == backup_hash


def test_recovery_failure_retains_exact_rollback_copy_and_reports_its_path(tmp_path, monkeypatch):
    database = compatible_unversioned_fixture(tmp_path / "recovery-failure.db")
    original_hash = digest(database)
    backup = tmp_path / "backups" / "recovery-failure.db"
    real_replace = migration_safety.os.replace
    real_verify = migration_safety._verify_adopted_baseline
    calls = 0
    verification_calls = 0

    def fail_restore(source, destination):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected rollback rename failure")
        return real_replace(source, destination)

    def fail_post_publish(path):
        nonlocal verification_calls
        verification_calls += 1
        if verification_calls == 1:
            return real_verify(path)
        raise SchemaValidationError("injected verification failure before recovery")

    monkeypatch.setattr(migration_safety.os, "replace", fail_restore)
    monkeypatch.setattr(migration_safety, "_verify_adopted_baseline", fail_post_publish)
    with pytest.raises(AdoptionRecoveryError, match="rollback copy") as error:
        adopt_existing_database(database, backup, confirm_adoption=True)

    rollback_files = list(database.parent.glob(".*.stockwise-rollback-*.db"))
    assert len(rollback_files) == 1
    assert digest(rollback_files[0]) == original_hash
    assert str(rollback_files[0]) in str(error.value)
    verify_database_integrity(rollback_files[0])
    

def test_publication_verification_failure_restores_original_exactly(tmp_path, monkeypatch):
    database = tmp_path / "publication-recovery.db"
    staged = tmp_path / ".publication-stage.db"
    assert_isolated(database)
    assert_isolated(staged)

    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE original_data (value TEXT)")
        connection.execute("INSERT INTO original_data VALUES ('original')")
    connection.close()
    with sqlite3.connect(staged) as connection:
        connection.execute("CREATE TABLE replacement_data (value TEXT)")
        connection.execute("INSERT INTO replacement_data VALUES ('replacement')")
    connection.close()

    original_hash = digest(database)
    real_verify = migration_safety.verify_database_integrity
    failed = False

    def fail_first_published_verification(path):
        nonlocal failed
        if path.resolve() == database.resolve() and not failed:
            failed = True
            raise BackupError("injected post-publication verification failure")
        return real_verify(path)

    monkeypatch.setattr(
        migration_safety,
        "verify_database_integrity",
        fail_first_published_verification,
    )

    with pytest.raises(MigrationSafetyError, match="restored byte-for-byte"):
        migration_safety._publish_with_recovery(
            staged,
            database,
            original_existed=True,
            original_digest=original_hash,
        )

    assert failed
    assert digest(database) == original_hash
    verify_database_integrity(database)
    assert not list(database.parent.glob(".*.stockwise-rollback-*.db"))
    assert not list(database.parent.glob(".*.stockwise-stage-*.db"))


def test_publication_recovery_failure_retains_exact_rollback_copy(tmp_path, monkeypatch):
    database = tmp_path / "publication-recovery-failure.db"
    staged = tmp_path / ".publication-stage.db"
    assert_isolated(database)
    assert_isolated(staged)

    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE original_data (value TEXT)")
        connection.execute("INSERT INTO original_data VALUES ('original')")
    connection.close()
    with sqlite3.connect(staged) as connection:
        connection.execute("CREATE TABLE replacement_data (value TEXT)")
        connection.execute("INSERT INTO replacement_data VALUES ('replacement')")
    connection.close()

    original_hash = digest(database)
    real_verify = migration_safety.verify_database_integrity
    real_replace = migration_safety._replace_existing_file
    verification_failed = False
    replace_calls = 0

    def fail_published_verification(path):
        nonlocal verification_failed
        if path.resolve() == database.resolve() and not verification_failed:
            verification_failed = True
            raise BackupError("injected post-publication verification failure")
        return real_verify(path)

    def fail_recovery_replace(source, destination):
        nonlocal replace_calls
        replace_calls += 1
        raise OSError("injected recovery replacement failure")

    monkeypatch.setattr(
        migration_safety,
        "verify_database_integrity",
        fail_published_verification,
    )
    
    monkeypatch.setattr(
        migration_safety,
        "_replace_existing_file",
        fail_recovery_replace,
    )

    with pytest.raises(PublicationRecoveryError, match="Preserve exact rollback copy") as error:
        migration_safety._publish_with_recovery(
            staged,
            database,
            original_existed=True,
            original_digest=original_hash,
        )

    rollback_files = list(database.parent.glob(".*.stockwise-rollback-*.db"))
    assert len(rollback_files) == 1
    assert digest(rollback_files[0]) == original_hash
    assert str(rollback_files[0]) in str(error.value)
    verify_database_integrity(rollback_files[0])
    assert not list(database.parent.glob(".*.stockwise-stage-*.db"))


def test_fresh_publication_verification_failure_removes_only_created_destination(
    tmp_path, monkeypatch
):
    database = tmp_path / "fresh-publication.db"
    staged = tmp_path / ".fresh-publication-stage.db"
    assert_isolated(database)
    assert_isolated(staged)

    with sqlite3.connect(staged) as connection:
        connection.execute("CREATE TABLE staged_data (value TEXT)")
        connection.execute("INSERT INTO staged_data VALUES ('staged')")

    real_verify = migration_safety.verify_database_integrity
    failed = False

    def fail_first_published_verification(path):
        nonlocal failed
        if path.resolve() == database.resolve() and not failed:
            failed = True
            raise BackupError("injected fresh publication verification failure")
        return real_verify(path)

    monkeypatch.setattr(
        migration_safety,
        "verify_database_integrity",
        fail_first_published_verification,
    )

    with pytest.raises(BackupError, match="fresh publication verification failure"):
        migration_safety._publish_with_recovery(
            staged,
            database,
            original_existed=False,
            original_digest=None,
        )

    assert failed
    assert not database.exists()
    assert staged.is_file()
    verify_database_integrity(staged)

def test_existing_schema_with_missing_table_is_rejected(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "missing-table.db")
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("DROP TABLE sales")
    with pytest.raises(SchemaValidationError, match="missing schema objects"):
        validate_existing_database(database)


def test_existing_schema_with_missing_column_is_rejected(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "missing-column.db")
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE products DROP COLUMN updated_at")
    with pytest.raises(SchemaValidationError, match="products"):
        validate_existing_database(database)


def test_existing_schema_with_unexpected_check_constraint_is_rejected(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "extra-check.db")
    with sqlite3.connect(database) as connection:
        create_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='products'"
        ).fetchone()[0]
        changed = create_sql.replace(
            "PRIMARY KEY (id),",
            "CONSTRAINT ck_unexpected_sku_limit CHECK (length(sku) < 90), PRIMARY KEY (id),",
        )
        assert changed != create_sql
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("PRAGMA legacy_alter_table=ON")
        connection.execute("ALTER TABLE products RENAME TO products_previous")
        connection.execute(changed)
        connection.execute("DROP TABLE products_previous")
        connection.execute("CREATE INDEX ix_products_name ON products (name)")
        connection.execute("CREATE INDEX ix_products_category ON products (category)")
        connection.execute("CREATE INDEX ix_products_is_active ON products (is_active)")
    with pytest.raises(SchemaValidationError, match="products"):
        validate_existing_database(database)


def test_existing_database_with_incompatible_version_is_rejected(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "unsupported-version.db")
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('9999_unknown')")
    with pytest.raises(IncompatibleDatabaseVersionError, match="already has Alembic"):
        validate_existing_database(database)


def test_unexpected_sqlite_user_version_is_rejected(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "user-version.db")
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA user_version=42")
    with pytest.raises(IncompatibleDatabaseVersionError, match="user_version"):
        validate_existing_database(database)


def test_existing_unversioned_database_requires_explicit_adoption_before_upgrade(tmp_path):
    database = compatible_unversioned_fixture(tmp_path / "unversioned-upgrade.db")
    before = digest(database)
    backup = tmp_path / "backups" / "should-not-exist.db"

    with pytest.raises(IncompatibleDatabaseVersionError, match="explicitly adopt"):
        upgrade_database_safely(
            database,
            backup_path=backup,
            confirm_upgrade=True,
        )

    assert digest(database) == before
    assert not backup.exists()


def test_initial_baseline_refuses_destructive_downgrade(tmp_path):
    from alembic import command

    from backend.app.migration_safety import _alembic_config

    database = tmp_path / "no-destructive-downgrade.db"
    assert_isolated(database)
    upgrade_database_safely(database, confirm_upgrade=True)
    before = digest(database)

    with pytest.raises(RuntimeError, match="cannot be downgraded"):
        command.downgrade(_alembic_config(database), "0001_initial")

    assert digest(database) == before
    verify_database_integrity(database)


def test_backup_is_integrity_checked_and_never_overwritten(tmp_path):
    database = tmp_path / "source" / "source.db"
    upgrade_database_safely(database, confirm_upgrade=True)
    backup = tmp_path / "external-backups" / "verified.db"

    assert create_verified_backup(database, backup) == backup.resolve()
    verify_database_integrity(backup)
    original_backup_digest = digest(backup)
    with pytest.raises(BackupError, match="refusing to overwrite"):
        create_verified_backup(database, backup)
    assert digest(backup) == original_backup_digest
    
@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_upgrade_refuses_existing_database_with_sqlite_sidecars(tmp_path, suffix):
    database = tmp_path / "source" / "versioned.db"
    upgrade_database_safely(database, confirm_upgrade=True)

    assert_isolated(database)
    before = digest(database)
    sidecar = Path(f"{database}{suffix}")
    sidecar.write_bytes(b"simulated SQLite sidecar")

    backup = tmp_path / "backups" / "should-not-exist.db"
    migration_called = False

    def unexpected_migration(_staged_path: Path, _revision: str) -> None:
        nonlocal migration_called
        migration_called = True

    with pytest.raises(MigrationSafetyError, match="sidecar"):
        upgrade_database_safely(
            database,
            backup_path=backup,
            confirm_upgrade=True,
            upgrade_runner=unexpected_migration,
        )

    assert digest(database) == before
    assert sidecar.exists()
    assert not backup.exists()
    assert not migration_called
    assert not list(database.parent.glob(".*.stockwise-stage-*.db"))


def test_failed_staged_migration_preserves_original_and_verified_backup(tmp_path):
    database = tmp_path / "source" / "versioned.db"
    upgrade_database_safely(database, confirm_upgrade=True)
    before = digest(database)
    backup = tmp_path / "verified-backups" / "pre-upgrade.db"

    def failing_migration(staged_path: Path, _revision: str) -> None:
        connection = sqlite3.connect(staged_path)
        try:
            connection.execute("CREATE TABLE staged_partial_change (id INTEGER PRIMARY KEY)")
            connection.commit()
        finally:
            connection.close()
        raise RuntimeError("simulated migration failure")

    with pytest.raises(RuntimeError, match="simulated migration failure"):
        upgrade_database_safely(
            database,
            backup_path=backup,
            confirm_upgrade=True,
            upgrade_runner=failing_migration,
        )
    assert digest(database) == before
    verify_database_integrity(backup)
    assert not list(database.parent.glob(".*.stockwise-stage-*.db"))


def test_restore_requires_safety_copy_and_restores_verified_backup(tmp_path):
    database = tmp_path / "destination" / "app.db"
    upgrade_database_safely(database, confirm_upgrade=True)
    backup = create_verified_backup(database, tmp_path / "backups" / "good.db")
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE post_backup_change (id INTEGER PRIMARY KEY)")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(BackupError, match="safety backup"):
        restore_database(backup, database, confirm_replace=True)

    safety = tmp_path / "backups" / "before-restore.db"
    assert restore_database(
        backup,
        database,
        confirm_replace=True,
        safety_backup_path=safety,
    ) == safety.resolve()
    verify_database_integrity(database)
    verify_database_integrity(safety)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='post_backup_change'"
        ).fetchone() is None
