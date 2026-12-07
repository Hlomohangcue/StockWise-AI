# Database and Migration Design

**Status:** current schema facts and the Phase 1 migration foundation are documented below. Later target entities remain proposals.

## Current database

The configured default path is `backend/data/stockwise.db` (`backend/app/database.py`). The active file was previously inspected read-only and has `products`, `inventory_balances`, `stock_movements`, `sales`, and `sale_items`, with no Alembic version table. It remains on that legacy schema; it has not been modified by these corrections. Application startup no longer calls `Base.metadata.create_all()`.

| Current table | Relevant current fields/constraints |
|---|---|
| `products` | SKU unique; free-text category; `cost_price` and `selling_price` are `NUMERIC(12,2)`; `reorder_level`, `safety_stock`, `lead_time_days` are non-null integers; activity and timestamps. |
| `inventory_balances` | One row per product; nonnegative `quantity_on_hand NUMERIC(14,3)`; product FK. |
| `stock_movements` | Product FK; type constrained to RECEIVE/ISSUE/ADJUSTMENT; positive quantity; nonnegative before/after; three-decimal checks; arithmetic/reason checks; creation time. No actor or compensation FK. |
| `sales` | `sold_at`, reference, `total_amount NUMERIC(26,2)`, `created_at`. No actor, idempotency key, or compensation state. |
| `sale_items` | Sale/product/movement FKs; unique movement link; SKU/name snapshots; quantity `NUMERIC(14,3)`; `unit_price NUMERIC(12,2)`; `line_total NUMERIC(24,2)`. |

The ORM `SaleItem` line-total check includes `+ 0.000000001`; the pre-existing active SQLite schema does not. Phase 1 selected the ORM rule and included it in the migration baseline. The active database was not changed and is not eligible for adoption under the new exact-baseline validator until its schema discrepancy is addressed through a separately authorized, reviewed migration plan. Monetary business-row values were not queried or inspected during the original schema review.

## Target entities and relationships (proposed physical design)

Names below describe a design proposal, not existing tables or finalized names.

| Entity | Purpose and relationships |
|---|---|
| User | Unique normalized email, Argon2id hash, owner/staff role, active state, timestamps. Keep user rows so historical FKs remain meaningful. |
| UserSession | User FK, unique token hash, created/last activity/absolute expiry/revocation timestamps. Never store raw token. |
| Product | Existing product data plus nullable `tracking_started_at` and nullable activating-user FK; missing lead time/safety stock distinguishable from zero. |
| InventoryBalance | One current nonnegative balance per product. |
| StockMovement | Immutable RECEIVE/ISSUE/ADJUSTMENT record; product FK, actor FK nullable for legacy, timestamp, quantities, reason code/note and explicit source relation where applicable. |
| Sale / SaleItem | Original immutable sale and item snapshots; actor; idempotency key/fingerprint; integer monetary fields; item links to its ISSUE movement. |
| Return / ReturnItem | Separate record linked to original sale and item; returned quantity, actor, UTC time, reason and unique associated stock-in movement. |
| Cancellation / cancellation lines | Separate completed-sale cancellation linked to original transaction and compensating movement(s). Never delete original sale. |
| Correction / correction lines | Link original sale, reversal and replacement; retain actor/time/reason and per-item quantities/movements. |
| PurchaseRecommendation / item/version / decision | Draft snapshots and revisions; preserve rejected/approved versions and immutable decision actor/time. |

The exact physical compensation schema remains a technical design. Prefer explicit FKs from compensation item rows to original SaleItem and corresponding movement, with uniqueness preventing one movement from satisfying multiple compensation lines. Avoid polymorphic free-text references as authoritative links.

## Monetary storage

Implemented at migration head: **all database money values are integer minor units**. M10.25 is stored as integer `1025` lisente. SQLAlchemy `MoneyCents` maps those SQLite integers to and from API/service `Decimal` values without float conversion. Physical columns are `cost_price_cents`, `selling_price_cents`, `total_amount_cents`, `unit_price_cents`, and `line_total_cents`; public model/API attribute names and decimal response values remain unchanged. Quantities are stored as integer thousandths in `*_milli` columns, preventing SQLite REAL arithmetic in stock comparisons and monetary checks.

Current monetary fields requiring conversion:

- Product `cost_price`, `selling_price`.
- Sale `total_amount`.
- SaleItem `unit_price`, `line_total`.
- New return/cancellation/correction monetary amounts, if persisted.

Application inputs and outputs remain Decimal with two money places and three quantity places. Product prices retain the existing API maximum from `NUMERIC(12,2)`: LSL 9,999,999,999.99. Quantities retain the existing `NUMERIC(14,3)` API maximum: 99,999,999,999.999. Sale line and header totals are capped at signed 64-bit cents: 9,223,372,036,854,775,807 lisente (LSL 92,233,720,368,547,758.07). Any line or sale total above this range is rejected without wraparound or truncation.

Line rounding uses exact integer arithmetic. If `q` is quantity in thousandths, `p` is price in cents, and `q = 1000a + r`, rounded line cents are `a*p + floor((r*p + 500)/1000)`. The remainder product is bounded by `999 * 999,999,999,999`; the SQL `CASE` checks the final signed-64-bit range before evaluating `a*p`. This matches nonnegative Decimal `ROUND_HALF_UP` exactly without floating-point arithmetic. Each line is rounded first; the header total sums those rounded line cents and rejects overflow.

The ORM and Alembic head share the same integer columns and SQLite checks. Direct SQL must write scaled integers; the SaleItem constraint independently checks the line total. Application validation performs the same calculation before inventory writes. Returns/cancellations/corrections must use this policy when implemented. Do not use binary floats for money.

Revision `0002_scaled_integer_values` validates every legacy amount and quantity before rebuilding tables. It converts only values whose exact SQLite storage representation is already an integer number of cents or thousandths. Legacy SQLite REAL values are checked by their exact binary rational; if they are not exactly on the target scale (common for values such as 2.01), migration fails closed. It never rounds a value to make it fit. It also verifies movement arithmetic, SaleItem-to-ISSUE product/quantity links, each exact line total, and each sale header against the sum of rounded item totals. Any discrepancy aborts the staged migration; the original file remains untouched and its verified external backup is retained. Ambiguous legacy values require a separately reviewed conversion decision, not automatic reinterpretation.

## Missing reorder configuration

Current `safety_stock` and `lead_time_days` are non-null integers. Target must distinguish missing from explicit zero because missing makes recommendations non-actionable, while zero is valid. Recommended representation is nullable integer columns with nonnegative checks when non-null. Product create/update/response schemas must preserve `null`; lead time must be a whole number of calendar days. No migration may infer values for existing records.

## Constraints and retention

- Preserve product SKU uniqueness and existing product, balance, movement, sale/item checks and indexes unless an explicit migration review changes them.
- Foreign keys are enabled by the current SQLAlchemy SQLite connect listener. Verify enforcement on every new app connection in migration/application tests.
- Keep legacy actor FKs nullable. New authenticated operations must populate actor IDs.
- Deactivate users instead of deleting them; preserve historical attribution.
- Preserve products/sales/movements and compensation rows. No API hard-delete for historical records.
- Physical stock adjustment requires a reason code from the approved set; optional explanatory note.
- Every return/reversal quantity is bounded by the original item quantity remaining after previous compensations.

## Alembic and existing-database adoption

Implemented Alembic sequence:

1. `0001_initial` captures the original model schema; `0002_scaled_integer_values` converts quantity and money fields and installs exact integer checks.
2. A fresh database follows both revisions and is compared against current model metadata.
3. An existing unversioned database must exactly match revision 0001 before explicit adoption. The adopted staged copy can then be upgraded through the verified backup/staging workflow.
4. The active development database still has the old SaleItem check `round(quantity * unit_price, 2)` and fails exact revision-0001 validation. It has not been adopted, migrated, or altered. Do not bypass validation or stamp it. A separate, explicitly authorized compatibility path must be designed and tested against a disposable copy of that exact legacy schema.
5. Revision 0002 downgrade deliberately refuses because it would reintroduce floating-point money arithmetic. Restore a verified backup or apply a reviewed forward migration.

SQLite batch migrations must preserve FKs and indexes. Avoid toggling `PRAGMA foreign_keys` inside an active transaction and assuming it changed. Before a live migration, an authorized operator creates and verifies a separate backup; document restoration and post-restore integrity checks. Downgrades that discard business history are not an acceptable recovery strategy; prefer a forward fix or verified restore.

## Implemented Phase 1 migration operations

Alembic is configured in `alembic.ini` with migrations under `backend/migrations`. The current working-tree chain runs through `0010_shared_owner_transfer_rate_limit`: `0006_sale_actor_attribution` → `0007_product_unit_immutability` → `0008_inventory_movement_actor_required` → `0009_controlled_owner_transfer` → `0010_shared_owner_transfer_rate_limit`. All five revisions must be included in a deployment using this working-tree implementation. Revision 0006 adds nullable `sales.created_by_user_id` and `stock_movements.actor_user_id` foreign keys and indexes, then installs SQLite triggers requiring an actor on new sales, keeping sale and generated ISSUE actors matched, and preserving sale-item associations. Revision 0007 adds a SQLite trigger that rejects a real product unit change when an inventory balance row or any stock movement row exists. Revision 0008 adds `trg_stock_movements_require_actor_before_insert`, which rejects new `stock_movements` rows with a NULL `actor_user_id` using the marker `stock movement actor required`. The trigger is also registered in SQLAlchemy metadata and has matching behavior. The application service validates the authenticated owner actor before a write; the database trigger is the final guard for direct inserts. Migration 0008 changes no existing rows: historical sales and movement actors remain NULL where previously NULL, with no inference or backfill. Revision 0009 creates `ownership_transfers`, an immutable audit table that references the previous and new owner and records the UTC transfer timestamp; it does not alter existing users or sessions. Revision 0010 adds `ownership_transfer_attempts` for shared owner-transfer reauthentication throttling. It stores only the owner ID, a SHA-256 hash of the network peer, and the UTC attempt time; it does not backfill historical attempts or alter existing users, sessions, or transfers. The rate-limit service deletes expired attempt rows and uses `BEGIN IMMEDIATE` to count and record attempts atomically, sharing limits among worker processes connected to the same SQLite database. Application startup does not call `Base.metadata.create_all()`.

Revisions 0006–0010 are intentionally forward-only; each `downgrade()` refuses automatic reversal rather than removing its triggers, protections, ownership-transfer history, or rate-limit state. Deliver corrections through reviewed subsequent forward migrations, not an assumed Alembic downgrade. Operational recovery from a failed or problematic deployment requires an appropriate verified backup-and-restore plan. Before relying on a backup, verify it; restoring it may discard legitimate writes made after it was taken, so stop writers, assess that write window, and reconcile or retain needed data before restore. Plan this recovery before deploying these revisions. This guidance does not claim that a general backup-and-restore procedure has been tested.

Revision `0011_sale_idempotency` follows `0010_shared_owner_transfer_rate_limit`. It adds nullable `idempotency_key` and `idempotency_fingerprint` columns to `sales`, a unique `(created_by_user_id, idempotency_key)` index, and insert/immutability triggers. Historical sales retain NULL values. New rows require matching key/fingerprint fields; key format and SHA-256 fingerprint format are constrained. Downgrade is refused.

Revision `0012_sale_idempotency_validation` follows `0011_sale_idempotency` and strengthens SQLite database validation with table checks for complete key/fingerprint pairs, 16–128 character ASCII key format, and 64-character lowercase hexadecimal fingerprints. Historical NULL pairs remain valid. Downgrade is refused.

All commands require an explicit database path. Example from the project root:

```powershell
python -m backend.app.db_migrations fresh --database .\backend\data\new-stockwise.db --confirm-fresh
python -m backend.app.db_migrations status --database .\backend\data\new-stockwise.db
python -m backend.app.db_migrations verify --database .\backend\data\new-stockwise.db
```

For an existing unversioned database, first run the read-only exact-schema check, then create an independently verified backup and perform explicit adoption only after reviewing the result:

```powershell
python -m backend.app.db_migrations validate-existing --database .\path\to\existing.db
python -m backend.app.db_migrations adopt-existing --database .\path\to\existing.db --backup .\backups\before-adoption.db --confirm-adoption
```

Adoption refuses schema differences and does not repair the schema. It validates first, retains a verified external backup, stamps a staged copy, verifies the copy, keeps an exact rollback copy through atomic publication and post-publication verification, and restores that exact copy on ordinary verification failure. It refuses to proceed if SQLite sidecar files remain. Never run raw Alembic commands as a substitute for the guarded CLI.

For an already-versioned database, create a new backup outside the database directory, stop application writers, then run the explicit staged upgrade:

```powershell
python -m backend.app.db_migrations upgrade --database .\path\to\existing.db --backup .\backups\before-upgrade.db --confirm-upgrade
```

The original stays in place unless the staged migration reaches one Alembic head and passes schema, integrity, and foreign-key checks. A failed migration leaves the source and verified backup available. Downgrade of revision `0002_scaled_integer_values` refuses to restore the inexact money schema; use a reviewed forward migration or restore a verified backup.

To create a separate verified backup or restore one, use explicit non-overwriting paths. Replacing an existing destination requires both `--confirm-replace` and a separate `--safety-backup` path:

```powershell
python -m backend.app.db_migrations backup --database .\path\to\source.db --destination .\backups\source-copy.db
python -m backend.app.db_migrations verify --database .\backups\source-copy.db
python -m backend.app.db_migrations restore --backup .\backups\source-copy.db --database .\path\to\destination.db --confirm-replace --safety-backup .\backups\before-restore.db
```

The active development database and all archived databases remain untouched; none was migrated, stamped, or used as a test fixture. The active schema differs from revision `0001_initial` at the SaleItem line-total check, so validation rejects it. Do not bypass exact validation or infer that similarly named active and archived databases are interchangeable. Ordinary exceptions during adoption trigger byte-for-byte restoration; abrupt process termination or filesystem failure may leave a discoverable `.stockwise-rollback-*.db` file and requires operator recovery. Same-volume atomic rename and a stopped application with no SQLite sidecars are required assumptions. The verified external backup is retained.
