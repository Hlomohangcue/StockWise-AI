"""Operator-controlled database migration and recovery commands.

Every command requires an explicit database path. Existing unversioned
databases are never implicitly adopted or migrated.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from backend.app.migration_safety import (
    adopt_existing_database,
    create_verified_backup,
    restore_database,
    upgrade_database_safely,
    validate_existing_database,
    verify_database_integrity,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Explicit StockWise SQLite migration operations")
    commands = parser.add_subparsers(dest="command", required=True)

    fresh = commands.add_parser("fresh", help="Create a new database from the Alembic chain")
    fresh.add_argument("--database", required=True, type=Path)
    fresh.add_argument("--confirm-fresh", action="store_true")

    status = commands.add_parser("status", help="Read migration metadata without changing the database")
    status.add_argument("--database", required=True, type=Path)

    validate = commands.add_parser("validate-existing", help="Read-only check against the exact initial baseline")
    validate.add_argument("--database", required=True, type=Path)

    adopt = commands.add_parser("adopt-existing", help="Validate, back up, and explicitly adopt an existing baseline")
    adopt.add_argument("--database", required=True, type=Path)
    adopt.add_argument("--backup", required=True, type=Path)
    adopt.add_argument("--confirm-adoption", action="store_true")

    upgrade = commands.add_parser("upgrade", help="Back up, migrate a staged copy, and atomically publish it")
    upgrade.add_argument("--database", required=True, type=Path)
    upgrade.add_argument("--backup", type=Path)
    upgrade.add_argument("--revision", default="head")
    upgrade.add_argument("--confirm-upgrade", action="store_true")

    backup = commands.add_parser("backup", help="Create and verify a non-overwriting SQLite backup")
    backup.add_argument("--database", required=True, type=Path)
    backup.add_argument("--destination", required=True, type=Path)

    verify = commands.add_parser("verify", help="Verify SQLite and foreign-key integrity read-only")
    verify.add_argument("--database", required=True, type=Path)

    restore = commands.add_parser("restore", help="Restore a verified backup to an explicit destination")
    restore.add_argument("--backup", required=True, type=Path)
    restore.add_argument("--database", required=True, type=Path)
    restore.add_argument("--confirm-replace", action="store_true")
    restore.add_argument("--safety-backup", type=Path)
    return parser


def main() -> int:
    args = _parser().parse_args()
    if args.command == "fresh":
        if not args.confirm_fresh:
            raise SystemExit("Refusing fresh initialization without --confirm-fresh.")
        if args.database.exists():
            raise SystemExit("Fresh initialization requires a non-existent database path.")
        upgrade_database_safely(args.database, confirm_upgrade=True)
        print(f"Fresh database created and verified: {args.database.resolve()}")
    elif args.command == "status":
        path = args.database.resolve(strict=True)
        verify_database_integrity(path)
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            has_version_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()
            if has_version_table:
                revision = [row[0] for row in connection.execute("SELECT version_num FROM alembic_version")]
                print("Alembic revision(s): " + (", ".join(revision) or "empty version table"))
            else:
                print("Unversioned database; validate before any explicit adoption.")
        finally:
            connection.close()
    elif args.command == "validate-existing":
        result = validate_existing_database(args.database)
        print(
            f"Compatible baseline: {result.database_path}; tables={len(result.tables)}; "
            f"schema_objects={result.schema_object_count}; foreign_keys={result.foreign_key_count}"
        )
        print("No database metadata was changed. Adoption requires a separate explicit command.")
    elif args.command == "adopt-existing":
        if not args.confirm_adoption:
            raise SystemExit("Refusing adoption without --confirm-adoption.")
        backup_path = adopt_existing_database(
            args.database,
            args.backup,
            confirm_adoption=True,
        )
        print(f"Validated baseline adopted. Verified backup retained at: {backup_path}")
    elif args.command == "upgrade":
        backup_path = upgrade_database_safely(
            args.database,
            backup_path=args.backup,
            revision=args.revision,
            confirm_upgrade=args.confirm_upgrade,
        )
        print(f"Migration completed; verified backup: {backup_path or 'not needed for fresh database'}")
    elif args.command == "backup":
        print(create_verified_backup(args.database, args.destination))
    elif args.command == "verify":
        verify_database_integrity(args.database)
        print(f"SQLite integrity and foreign keys verified: {args.database.resolve()}")
    elif args.command == "restore":
        safety = restore_database(
            args.backup,
            args.database,
            confirm_replace=args.confirm_replace,
            safety_backup_path=args.safety_backup,
        )
        print(f"Verified backup restored. Replaced-database safety copy: {safety or 'not needed'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
