"""Explicit, fail-closed SQLite migration adoption and recovery helpers.

These helpers never migrate automatically. Existing databases are inspected
read-only and may only be adopted after exact baseline validation, a verified
backup, and an explicit operator confirmation.
"""

from __future__ import annotations
import ctypes
import hashlib
import os
import re
import shutil
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from sqlalchemy import create_engine

from backend.app.database import Base
from backend.app import models  # noqa: F401 -- register mapped tables for fresh-schema verification


BASELINE_REVISION = "0001_initial"
MINIMUM_SQLITE_VERSION = (3, 6, 19)  # first release with enforceable foreign keys


class MigrationSafetyError(RuntimeError):
    """Base class for a rejected migration/adoption operation."""


class SchemaValidationError(MigrationSafetyError):
    """Raised when a SQLite database is not an exact supported baseline."""


class IncompatibleDatabaseVersionError(SchemaValidationError):
    """Raised for an already-versioned or unsupported SQLite database."""


class BackupError(MigrationSafetyError):
    """Raised when a backup or restore cannot be verified safely."""


class AdoptionRecoveryError(MigrationSafetyError):
    """Raised when adoption failed and automatic restoration also failed."""


class PublicationRecoveryError(MigrationSafetyError):
    """Raised when publication failed and automatic recovery could not be verified."""


@dataclass(frozen=True)
class SchemaValidationResult:
    database_path: Path
    tables: tuple[str, ...]
    schema_object_count: int
    foreign_key_count: int

_IDENTIFIER_LIKE = re.compile(r"^[^\"',()\s]+$")

def _strip_identifier_quotes(sql: str) -> str:
    """Drop SQLite double-quoted identifier quoting outside string literals.

    Single-quoted string literals (CHECK bodies, text defaults) are copied
    verbatim, including doubled-quote escapes, so their contents never
    participate in identifier unquoting. A double-quoted span is unquoted only
    when its contents form an identifier-like token; any other quoted span is
    preserved so unusual expressions are never silently rewritten.
    """
    parts: list[str] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char == "'":
            end = index + 1
            while end < length:
                if sql[end] == "'":
                    if end + 1 < length and sql[end + 1] == "'":
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
            parts.append(sql[index:end])
            index = end
            continue
        if char == '"':
            closing = sql.find('"', index + 1)
            if closing != -1 and _IDENTIFIER_LIKE.match(sql[index + 1 : closing]):
                parts.append(sql[index + 1 : closing])
                index = closing + 1
                continue
        parts.append(char)
        index += 1
    return "".join(parts)


def _canonical_sql(value: str) -> str:
    """Normalize formatting and table-constraint order, retaining SQL meaning.

    Two semantically equivalent SQLite spellings are also normalized so that
    schema produced by handwritten migration DDL compares equal to schema
    emitted by SQLAlchemy/Alembic batch operations:

    * Double-quoted identifier spelling: ``"products"`` and ``products`` name
      the same object, and so do quoted column/constraint identifiers. Quotes
      are dropped only for identifier-like tokens outside string literals.
    * Parenthesized ``CURRENT_TIMESTAMP`` server defaults: SQLite stores both
      ``DEFAULT CURRENT_TIMESTAMP`` and ``DEFAULT (CURRENT_TIMESTAMP)`` with
      identical runtime behaviour.

    Nothing else is normalized: column order and types, nullability, foreign
    keys and their ON DELETE actions, CHECK bodies, unique constraints, and
    any other literal server defaults must match exactly.
    """
    sql = re.sub(r"\s+", " ", value).strip().rstrip(";").casefold()
    sql = _strip_identifier_quotes(sql)
    sql = re.sub(
        r"default\s*\(\s*current_timestamp\s*\)",
        "default current_timestamp",
        sql,
    )
    if not sql.startswith("create table "):
        return sql

    open_at = sql.find("(")
    depth = 0
    quote: str | None = None
    close_at = -1
    for index in range(open_at, len(sql)):
        char = sql[index]
        if quote:
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    continue
                quote = None
        elif char in ("'", '"', "`"):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                close_at = index
                break
    if open_at < 0 or close_at < 0:
        return sql

    definitions = _split_top_level(sql[open_at + 1 : close_at])
    columns: list[str] = []
    constraints: list[str] = []
    constraint_start = re.compile(
        r"^(?:constraint\s+\S+\s+)?(?:primary key|unique|check|foreign key)\b"
    )
    for definition in definitions:
        definition = re.sub(r"\s+", " ", definition).strip()
        (constraints if constraint_start.match(definition) else columns).append(definition)
    normalized_body = ", ".join(columns + sorted(constraints))
    return sql[:open_at] + "(" + normalized_body + ")" + sql[close_at + 1 :]


def _split_top_level(value: str) -> list[str]:
    parts: list[str] = []
    start = depth = 0
    quote: str | None = None
    index = 0
    while index < len(value):
        char = value[index]
        if quote:
            if char == quote:
                if index + 1 < len(value) and value[index + 1] == quote:
                    index += 1
                else:
                    quote = None
        elif char in ("'", '"', "`"):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(value[start:index])
            start = index + 1
        index += 1
    parts.append(value[start:])
    return parts


def _schema_objects(connection: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    return {
        str(name): (str(kind), str(table), _canonical_sql(str(sql or "")))
        for kind, name, table, sql in rows
    }


def _expected_baseline_objects() -> dict[str, tuple[str, str, str]]:
    """Build the immutable revision-0001 reference schema in memory only."""
    from alembic import command
    from alembic.config import Config

    repository_root = Path(__file__).resolve().parents[2]
    reference_engine = create_engine("sqlite://")
    try:
        with reference_engine.connect() as connection:
            config = Config(str(repository_root / "alembic.ini"))
            config.set_main_option("script_location", str(repository_root / "backend" / "migrations"))
            config.attributes["connection"] = connection
            command.upgrade(config, BASELINE_REVISION)
            rows = connection.exec_driver_sql(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "WHERE name NOT LIKE 'sqlite_%' AND name != 'alembic_version' ORDER BY type, name"
            ).all()
        return {
            str(name): (str(kind), str(table), _canonical_sql(str(sql or "")))
            for kind, name, table, sql in rows
        }
    finally:
        reference_engine.dispose()


def _expected_model_objects() -> dict[str, tuple[str, str, str]]:
    """Build current model schema in memory for fresh/head migration checks."""
    reference_engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(reference_engine)
        with reference_engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).all()
        return {
            str(name): (str(kind), str(table), _canonical_sql(str(sql or "")))
            for kind, name, table, sql in rows
        }
    finally:
        reference_engine.dispose()


def _readonly_connection(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise SchemaValidationError(f"Database file does not exist: {path}")
    try:
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        connection.execute("PRAGMA foreign_keys=ON")
        enabled = connection.execute("PRAGMA foreign_keys").fetchone()
        if enabled is None or enabled[0] != 1:
            connection.close()
            raise SchemaValidationError("SQLite foreign-key enforcement is unavailable.")
        return connection
    except sqlite3.Error as exc:
        raise SchemaValidationError(f"Cannot inspect SQLite database {path}: {exc}") from exc


def _assert_sqlite_version(version: tuple[int, ...] | None = None) -> None:
    actual = version or sqlite3.sqlite_version_info
    if actual < MINIMUM_SQLITE_VERSION:
        required = ".".join(map(str, MINIMUM_SQLITE_VERSION))
        found = ".".join(map(str, actual))
        raise IncompatibleDatabaseVersionError(
            f"SQLite {found} is unsupported; SQLite {required} or newer is required."
        )


def validate_existing_database(database_path: str | Path) -> SchemaValidationResult:
    """Read-only exact validation of the unversioned Phase 1 baseline.

    SQLite introspection compares all user schema objects, including table DDL
    (columns, checks, unique/FK constraints), indexes, triggers, and views.
    Any difference is rejected rather than repaired or stamped.
    """
    _assert_sqlite_version()
    path = Path(database_path).resolve()
    with closing(_readonly_connection(path)) as connection:
        version_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone()
        if version_table:
            revisions = [row[0] for row in connection.execute("SELECT version_num FROM alembic_version")]
            raise IncompatibleDatabaseVersionError(
                "Database already has Alembic version metadata "
                f"({', '.join(revisions) or 'empty'}); use the versioned upgrade path, not adoption."
            )
        user_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if user_version != 0:
            raise IncompatibleDatabaseVersionError(
                f"SQLite user_version is {user_version}; expected an unversioned database (0)."
            )

        actual = _schema_objects(connection)
        expected = _expected_baseline_objects()
        missing = sorted(expected.keys() - actual.keys())
        unexpected = sorted(actual.keys() - expected.keys())
        changed = sorted(name for name in expected.keys() & actual.keys() if expected[name] != actual[name])
        if missing or unexpected or changed:
            details: list[str] = []
            if missing:
                details.append("missing schema objects: " + ", ".join(missing))
            if unexpected:
                details.append("unexpected schema objects: " + ", ".join(unexpected))
            if changed:
                details.append("incompatible object definitions: " + ", ".join(changed))
            raise SchemaValidationError("Existing database does not match the supported baseline; " + "; ".join(details))

        integrity = connection.execute("PRAGMA integrity_check").fetchall()
        if integrity != [("ok",)]:
            raise SchemaValidationError(f"SQLite integrity_check failed: {integrity!r}")
        foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_errors:
            raise SchemaValidationError(
                f"SQLite foreign_key_check found violations: {foreign_key_errors[:5]!r}"
            )
        fk_count = sum(
            len(connection.execute(f'PRAGMA foreign_key_list("{table}")').fetchall())
            for table in sorted(
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            )
        )
        tables = tuple(
            sorted(
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            )
        )
        return SchemaValidationResult(path, tables, len(actual), fk_count)


def verify_database_integrity(database_path: str | Path) -> None:
    """Verify SQLite integrity and foreign-key consistency read-only."""
    path = Path(database_path).resolve()
    with closing(_readonly_connection(path)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchall()
        if integrity != [("ok",)]:
            raise BackupError(f"SQLite integrity_check failed for {path}: {integrity!r}")
        foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_errors:
            raise BackupError(f"SQLite foreign_key_check failed for {path}: {foreign_key_errors[:5]!r}")


def create_verified_backup(source_path: str | Path, backup_path: str | Path) -> Path:
    """Create a consistent SQLite backup and refuse to overwrite any file."""
    source = Path(source_path).resolve(strict=True)
    target = Path(backup_path).resolve()
    if source == target:
        raise BackupError("Backup destination must differ from the source database.")
    if target.exists():
        raise BackupError(f"Backup destination already exists; refusing to overwrite: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        created = True
        with closing(_readonly_connection(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
        verify_database_integrity(target)
        return target
    except Exception as exc:
        if created and target.exists():
            target.unlink()
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"Verified backup creation failed: {exc}") from exc


def _copy_database(source: Path, destination: Path) -> Path:
    """Make a verified, consistent SQLite copy at a new destination."""
    if destination.exists():
        raise BackupError(f"Refusing to overwrite database copy: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        with closing(_readonly_connection(source)) as src, closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
        verify_database_integrity(destination)
        return destination
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def _stage_path(destination: Path) -> Path:
    return destination.with_name(f".{destination.name}.stockwise-stage-{uuid.uuid4().hex}.db")

def _replace_existing_file(source: Path, destination: Path) -> None:
    """Atomically replace an existing file using the platform's native API."""
    if os.name != "nt":
        os.replace(source, destination)
        return

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    replace_file = kernel32.ReplaceFileW
    replace_file.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    replace_file.restype = ctypes.c_int

    succeeded = replace_file(
        str(destination),
        str(source),
        None,
        0,
        None,
        None,
    )

    if not succeeded:
        error_code = ctypes.get_last_error()
        raise OSError(
            error_code,
            ctypes.FormatError(error_code),
            str(destination),
        )


def _rollback_path(destination: Path) -> Path:
    return destination.with_name(f".{destination.name}.stockwise-rollback-{uuid.uuid4().hex}.db")

def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def _create_exact_rollback_copy(source: Path, destination: Path) -> Path:
    """Keep an exclusive byte-for-byte source copy beside the publication path."""
    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        shutil.copyfile(source, destination)
        with destination.open("r+b") as copied:
            copied.flush()
            os.fsync(copied.fileno())
        if _file_digest(source) != _file_digest(destination):
            raise BackupError("Exact adoption rollback copy failed its byte comparison.")
        verify_database_integrity(destination)
        return destination
    except Exception:
        destination.unlink(missing_ok=True)
        raise 
def _publish_with_recovery(
    staged: Path,
    destination: Path,
    *,
    original_existed: bool,
    original_digest: str | None,
) -> None:
    """Publish a staged database and recover the exact original on failure.

    For existing destinations, retain the exact rollback artifact until the
    published database has passed final integrity verification. If recovery
    fails, preserve that artifact and report its path.
    """
    published_digest = _file_digest(staged)
    created_destination = False

    if original_existed:
        if original_digest is None or not destination.is_file():
            raise MigrationSafetyError(
                "Original database disappeared before publication; operation cancelled."
            )
        if _file_digest(destination) != original_digest:
            raise MigrationSafetyError(
                "Original database changed before publication; operation cancelled."
            )
        rollback = _rollback_path(destination)
        _create_exact_rollback_copy(destination, rollback)
        if _file_digest(destination) != original_digest:
            rollback.unlink(missing_ok=True)
            raise MigrationSafetyError(
                "Original database changed while its rollback copy was being created; "
                "publication was cancelled."
            )
    else:
        if destination.exists():
            raise MigrationSafetyError(
                "Destination appeared before fresh database publication; operation cancelled."
            )
        rollback = None

    try:
        if original_existed:
            os.replace(staged, destination)
        else:
            os.link(staged, destination)
            created_destination = True

        verify_database_integrity(destination)

    except Exception as publication_error:
        if not original_existed:
            try:
                if created_destination and destination.exists():
                    if not staged.exists() or not os.path.samefile(staged, destination):
                        raise BackupError(
                            "Published fresh database is no longer the file created by this operation; "
                            "refusing to remove it."
                        )
                    if _file_digest(destination) != published_digest:
                        raise BackupError(
                            "Published fresh database changed unexpectedly; refusing to remove it."
                        )
                    destination.unlink()

                if created_destination and destination.exists():
                    raise BackupError("Fresh database removal could not be verified.")
            except Exception as recovery_error:
                raise PublicationRecoveryError(
                    "Fresh database publication failed and cleanup could not be verified: "
                    f"{recovery_error}"
                ) from publication_error
            raise

        assert rollback is not None
        recovery_stage = _stage_path(destination)

        try:
            if not rollback.is_file() or _file_digest(rollback) != original_digest:
                raise BackupError("Exact rollback artifact is missing or has changed.")

            descriptor = os.open(
                recovery_stage,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            os.close(descriptor)
            shutil.copyfile(rollback, recovery_stage)

            with recovery_stage.open("r+b") as recovered:
                recovered.flush()
                os.fsync(recovered.fileno())

            if _file_digest(recovery_stage) != original_digest:
                raise BackupError("Recovery staging copy failed exact digest verification.")

            verify_database_integrity(recovery_stage)
            _replace_existing_file(recovery_stage, destination)

            if _file_digest(destination) != original_digest:
                raise BackupError("Restored database does not match the original byte-for-byte.")

            verify_database_integrity(destination)
        except Exception as recovery_error:
            raise PublicationRecoveryError(
                "Database publication failed and automatic recovery could not be verified. "
                f"Preserve exact rollback copy at {rollback}. "
                f"Recovery error: {recovery_error}"
            ) from publication_error
        finally:
            try:
                recovery_stage.unlink(missing_ok=True)
            except OSError:
                pass

        try:
            rollback.unlink()
        except OSError as cleanup_error:
            raise PublicationRecoveryError(
                "Original database was restored and verified, but the rollback artifact "
                f"could not be removed. Preserve it at {rollback}. Error: {cleanup_error}"
            ) from publication_error

        raise MigrationSafetyError(
            "Database publication failed; original database was restored byte-for-byte "
            "and integrity-checked."
        ) from publication_error
        
    if not original_existed:
        try:
            staged.unlink()
        except OSError as exc:
            raise PublicationRecoveryError(
                "Fresh database was published and verified, but the staging link "
                f"could not be removed: {staged}. Error: {exc}"
            ) from exc

    if rollback is not None:
        try:
            rollback.unlink()
        except OSError as exc:
            raise PublicationRecoveryError(
                "Database publication passed final verification, but its exact rollback "
                f"copy could not be removed. Preserve it at {rollback}."
            ) from exc
           
def _assert_no_sqlite_sidecars(source: Path) -> None:
    sidecars = [Path(str(source) + suffix) for suffix in ("-wal", "-shm", "-journal")]
    present = [str(path) for path in sidecars if path.exists()]
    if present:
        raise MigrationSafetyError(
            "Stop application/database writers and resolve SQLite sidecar files before adoption: "
            + ", ".join(present)
        )  
def _publish_adoption_with_recovery(
    staged: Path,
    source: Path,
    *,
    original_digest: str,
) -> None:
    """Publish atomically and restore the exact source if final checks fail.

    The rollback copy is retained until the published path passes its final
    baseline and integrity checks. Same-filesystem atomic rename is assumed.
    """
    if _file_digest(source) != original_digest:
        raise MigrationSafetyError("Source database changed during adoption; publication was cancelled.")
    rollback = _rollback_path(source)
    _create_exact_rollback_copy(source, rollback)
    try:
        os.replace(staged, source)
        _verify_adopted_baseline(source)
    except Exception as publication_error:
        try:
            if not source.exists() or _file_digest(source) != original_digest:
                os.replace(rollback, source)
            if _file_digest(source) != original_digest:
                raise BackupError("Restored database does not match the original byte-for-byte.")
            verify_database_integrity(source)
            rollback.unlink(missing_ok=True)
        except Exception as recovery_error:
            raise AdoptionRecoveryError(
                "Adoption failed and automatic recovery could not be verified. "
                f"Preserve rollback copy at {rollback} and external backup; recovery error: {recovery_error}"
            ) from publication_error
        raise MigrationSafetyError(
            "Adoption publication failed; original database was restored byte-for-byte and integrity-checked."
        ) from publication_error
    try:
        rollback.unlink()
    except OSError as exc:
        raise AdoptionRecoveryError(
            "Adoption passed post-publication verification, but its exact rollback copy "
            f"could not be removed. The adopted database is active; preserve rollback copy at {rollback}."
        ) from exc

def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"

def _alembic_config(database_path: Path):
    from alembic.config import Config

    repository_root = Path(__file__).resolve().parents[2]
    config = Config(str(repository_root / "alembic.ini"))
    config.set_main_option("script_location", str(repository_root / "backend" / "migrations"))
    config.set_main_option("sqlalchemy.url", _sqlite_url(database_path).replace("%", "%%"))
    config.attributes["database_url"] = _sqlite_url(database_path)
    config.attributes["stockwise_guarded_operation"] = True
    return config

def _run_alembic(database_path: Path, action: str, revision: str) -> None:
    from alembic import command

    config = _alembic_config(database_path)
    if action == "stamp":
        command.stamp(config, revision)
    else:
        command.upgrade(config, revision)

def _verify_adopted_baseline(database_path: Path) -> None:
    with closing(_readonly_connection(database_path)) as connection:
        actual = _schema_objects(connection)
        expected = _expected_baseline_objects()
        version = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall()
        if version != [(BASELINE_REVISION,)]:
            raise SchemaValidationError(f"Adoption produced unexpected Alembic version state: {version!r}")
        actual.pop("alembic_version", None)
        if actual != expected:
            missing = sorted(expected.keys() - actual.keys())
            unexpected = sorted(actual.keys() - expected.keys())
            changed = sorted(name for name in expected.keys() & actual.keys() if expected[name] != actual[name])
            raise SchemaValidationError(
                "Adoption changed the validated baseline schema unexpectedly: "
                f"missing={missing}, unexpected={unexpected}, changed={changed}; "
                "definition differences="
                f"{[(name, expected[name], actual[name]) for name in changed]!r}."
            )
    verify_database_integrity(database_path)

def _verify_database_at_head(database_path: Path) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = _alembic_config(database_path)
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise SchemaValidationError(f"Expected one Alembic head; found {heads!r}")
    with closing(_readonly_connection(database_path)) as connection:
        actual = _schema_objects(connection)
        version = connection.execute("SELECT version_num FROM alembic_version").fetchall()
        if version != [(heads[0],)]:
            raise SchemaValidationError(f"Database revision does not match Alembic head {heads[0]}: {version!r}")
        actual.pop("alembic_version", None)
        expected = _expected_model_objects()
        if actual != expected:
            missing = sorted(expected.keys() - actual.keys())
            unexpected = sorted(actual.keys() - expected.keys())
            changed = sorted(name for name in expected.keys() & actual.keys() if expected[name] != actual[name])
            raise SchemaValidationError(
                "Migrated database does not match current model metadata: "
                f"missing={missing}, unexpected={unexpected}, changed={changed}."
            )
    verify_database_integrity(database_path)

def adopt_existing_database(
    database_path: str | Path,
    backup_path: str | Path,
    *,
    confirm_adoption: bool = False,
) -> Path:
    """Validate, back up, stamp a staged copy, then atomically publish it.

    This is the only supported adoption path. Validation and adoption are
    separate operations; no automatic stamp or schema repair is performed.
    """
    if not confirm_adoption:
        raise MigrationSafetyError("Explicit confirm_adoption=True is required.")
    source = Path(database_path).resolve(strict=True)
    _assert_no_sqlite_sidecars(source)
    original_digest = _file_digest(source)
    validate_existing_database(source)
    backup = create_verified_backup(source, backup_path)
    staged = _stage_path(source)
    try:
        _copy_database(source, staged)
        _run_alembic(staged, "stamp", BASELINE_REVISION)
        _verify_adopted_baseline(staged)
        _publish_adoption_with_recovery(
            staged,
            source,
            original_digest=original_digest,
        )
        return backup
    except Exception:
        staged.unlink(missing_ok=True)
        raise

def _versioned_database(path: Path) -> bool:
    with closing(_readonly_connection(path)) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone()
        if not exists:
            return False
        revisions = [row[0] for row in connection.execute("SELECT version_num FROM alembic_version")]
        if not revisions:
            raise IncompatibleDatabaseVersionError("Alembic version table is empty.")
    return True

def upgrade_database_safely(
    database_path: str | Path,
    *,
    backup_path: str | Path | None = None,
    revision: str = "head",
    confirm_upgrade: bool = False,
    upgrade_runner: Callable[[Path, str], None] | None = None,
) -> Path | None:
    """Upgrade a fresh or versioned database on a staged copy.

    For an existing database, a new verified external backup is mandatory.
    Unversioned databases must first pass explicit adoption. On any migration
    failure the original file is untouched and the verified backup is kept.
    """
    if not confirm_upgrade:
        raise MigrationSafetyError("Explicit confirm_upgrade=True is required.")
    destination = Path(database_path).resolve()
    existed = destination.exists()

    if existed:
        _assert_no_sqlite_sidecars(destination)

    original_digest = _file_digest(destination) if existed else None
    backup: Path | None = None
    if existed:
        if not _versioned_database(destination):
            raise IncompatibleDatabaseVersionError(
                "Existing database is unversioned; validate and explicitly adopt it before upgrading."
            )
        if backup_path is None:
            raise BackupError("A separate backup path is required before upgrading an existing database.")
        backup = create_verified_backup(destination, backup_path)
        if _file_digest(destination) != original_digest:
            raise MigrationSafetyError(
                "Original database changed while its safety backup was being created; "
                "upgrade was cancelled."
            )
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)

    staged = _stage_path(destination)
    try:
        if existed:
            _copy_database(destination, staged)
        else:
            staged.touch(exist_ok=False)
        runner = upgrade_runner or (lambda path, rev: _run_alembic(path, "upgrade", rev))
        runner(staged, revision)
        _verify_database_at_head(staged)
        _publish_with_recovery(
            staged,
            destination,
            original_existed=existed,
            original_digest=original_digest,
        )
        return backup
    except Exception:
        staged.unlink(missing_ok=True)
        raise

def restore_database(
    backup_path: str | Path,
    destination_path: str | Path,
    *,
    confirm_replace: bool = False,
    safety_backup_path: str | Path | None = None,
) -> Path | None:
    """Restore a verified backup, preserving any existing destination copy."""
    backup = Path(backup_path).resolve(strict=True)
    destination = Path(destination_path).resolve()
    verify_database_integrity(backup)
    if backup == destination:
        raise BackupError("Restore source and destination must be different files.")

    destination_existed = destination.exists()
    original_digest = _file_digest(destination) if destination_existed else None

    safety_backup: Path | None = None
    if destination_existed:
        if not confirm_replace:
            raise BackupError("Destination exists; explicit confirm_replace=True is required.")
        if safety_backup_path is None:
            raise BackupError("A separate safety backup is required before replacing an existing database.")
        safety_backup = create_verified_backup(destination, safety_backup_path)
        if _file_digest(destination) != original_digest:
            raise MigrationSafetyError(
                "Original database changed while its safety backup was being created; "
                "restore was cancelled."
            )

    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = _stage_path(destination)
    try:
        _copy_database(backup, staged)
        _publish_with_recovery(
            staged,
            destination,
            original_existed=destination_existed,
            original_digest=original_digest,
        )
        return safety_backup
    except Exception:
        staged.unlink(missing_ok=True)
        raise
