from __future__ import annotations

import logging.config
import os

from alembic import context
from sqlalchemy import Connection

from backend.app.database import Base, create_database_engine
from backend.app import models  # noqa: F401 -- register all mapped tables


config = context.config
if config.config_file_name is not None:
    logging.config.fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    url = (
        config.attributes.get("database_url")
        or os.environ.get("DATABASE_URL")
        or config.get_main_option("sqlalchemy.url")
    )
    if not url:
        raise RuntimeError(
            "Set DATABASE_URL or pass an explicit sqlalchemy.url; migrations never "
            "select the development database implicitly."
        )
    if not url.startswith("sqlite:"):
        raise RuntimeError("The approved Phase 1 migration baseline supports SQLite only.")
    return url


def run_migrations_offline() -> None:
    raise RuntimeError(
        "Offline SQL generation is unavailable because revision 0002 validates and "
        "converts existing rows using Python Decimal arithmetic."
    )


def _run_with_connection(connection: Connection) -> None:
    if connection.dialect.name != "sqlite":
        raise RuntimeError("The approved migration chain supports SQLite only.")
    # SQLite cannot change this pragma inside an active database transaction.
    # Migrations run against a stopped application and a staged copy; foreign
    # keys are checked again before the staged database can be published.
    connection.commit()
    connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    connection.commit()
    try:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
    finally:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.commit()
    violations = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
    if violations:
        raise RuntimeError(f"Migration produced foreign-key violations: {violations[:5]!r}")


def run_migrations_online() -> None:
    supplied_connection = config.attributes.get("connection")
    if supplied_connection is not None:
        _run_with_connection(supplied_connection)
        return

    if not config.attributes.get("stockwise_guarded_operation"):
        raise RuntimeError(
            "Direct Alembic execution is disabled; use the explicit guarded "
            "backend.app.db_migrations operations."
        )

    migration_engine = create_database_engine(_database_url())
    try:
        with migration_engine.connect() as connection:
            _run_with_connection(connection)
    finally:
        migration_engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
