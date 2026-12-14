# Deployment and Operations

**Status:** Operational guidance for the current SQLite migration foundation and production deployment. The configured linear migration chain in the working tree ends at `0013_product_tracking`. **Production database was last confirmed at `0012_sale_idempotency_validation`.** Migration `0013_product_tracking` has NOT yet been applied to production. The updated backend and frontend have NOT yet been deployed to production. Docker and Docker Compose configuration (`compose.yaml`, `backend/Dockerfile`, `frontend/Dockerfile`, `.dockerignore`) remains untracked local deployment configuration and is excluded from the Stage A and Stage B commits. It is running in the existing live deployment. The release sequence required before the new tracking and reorder functionality becomes live is documented below.

## Target topology

- React/Vite frontend built and served behind an HTTPS endpoint.
- FastAPI backend serving API routes.
- One backend writer using one persistent SQLite database volume.
- Ownership-transfer rate limits are stored in that database and shared by worker processes using the same file. Separate database files do not share counters.
- Prefer same-origin routing for frontend/API. If origins differ, use explicit CORS allowlist and matching credential, CSRF, and Origin controls; never wildcard credentialed CORS.
- `/health` remains a non-sensitive health endpoint.

SQLite is the MVP database and a single-writer deployment assumption. Do not mount an ephemeral container filesystem for the database or run multiple app replicas against one SQLite file.

## Current versus intended setup

Verified backend configuration includes `DATABASE_URL`, default SQLite location `backend/data/stockwise.db`, a 10-second SQLite timeout, and per-connection foreign-key enablement in `backend/app/database.py`. `backend/requirements.txt` lists backend packages including Alembic. `frontend/package.json` provides Vite `dev`, `build`, `lint`, and `preview` scripts.

Docker Compose deployment remains untracked (`compose.yaml`, `backend/Dockerfile`, `frontend/Dockerfile`) and is running in the live environment at `https://stockwise.slimeshustlers.com` using a persistent named SQLite volume (`stockwise_ai_sqlite_data_v1`). The existing deployment uses a Cloudflare Tunnel for HTTPS termination.

The production database is at migration `0012_sale_idempotency_validation`. The working-tree migration chain continues through `0013_product_tracking`, which adds tracking activation columns and makes the three reorder threshold columns nullable. This migration has NOT been applied to production. The updated backend image (which implements the reorder engine and tracking activation endpoints) and updated frontend build (which surfaces these features) have NOT been deployed. Applying migration 0013 and releasing the updated images requires the controlled release sequence below.

## Current versus intended setup (legacy note)

Verified backend configuration includes `DATABASE_URL`, default SQLite location `backend/data/stockwise.db`, a 10-second SQLite timeout, and per-connection foreign-key enablement in `backend/app/database.py`. `backend/requirements.txt` lists backend packages, including Alembic. `frontend/package.json` provides Vite `dev`, `build`, `lint`, and `preview` scripts.

No backend start command is documented in the existing README and no Docker files exist. Alembic is configured; see the migration commands below. Commit `77836314a72d73eef64f9ec69bed63642c8b54ce` establishes the current database and migration foundation. Do not infer that Docker deployment is available.

The application does not create or migrate tables at startup. Alembic's configured migration chain is linear and currently ends at `0013_product_tracking` in the working tree. The production deployment is at `0012_sale_idempotency_validation`.

Working-tree migration chain:

1. `0001_initial`
2. `0002_scaled_integer_values`
3. `0003_auth_foundation`
4. `0004_single_owner`
5. `0005_staff_lifecycle`
6. `0006_sale_actor_attribution`
7. `0007_product_unit_immutability`
8. `0008_inventory_movement_actor_required`
9. `0009_controlled_owner_transfer`
10. `0010_shared_owner_transfer_rate_limit`
11. `0011_sale_idempotency`
12. `0012_sale_idempotency_validation`
13. `0013_product_tracking` *(not yet applied to production)*

Migration `0013_product_tracking` adds `tracking_started_at` (DateTime, nullable) and `tracking_activated_by_user_id` (Integer, FK → `users.id` ON DELETE RESTRICT, nullable) to the `products` table, and makes `reorder_level`, `safety_stock`, and `lead_time_days` nullable (NULL = not configured; explicit zero remains a valid configuration). The migration uses `op.batch_alter_table` and explicitly re-creates the `trg_products_unit_immutable_after_inventory_history` trigger after the table recreation. It follows the existing forward-only policy (downgrade raises `RuntimeError`).

## Controlled production release sequence (required before 0013 and new images)

This sequence must be authorized separately before execution.

1. Create a verified backup of the production database using the guarded backup command.
2. Confirm backup integrity (`python -m backend.app.db_migrations verify`).
3. Stop the API container to release all SQLite writer connections.
4. Apply migration `0013_product_tracking` to the production database using the guarded upgrade command.
5. Verify the resulting revision (`python -m backend.app.db_migrations status`).
6. Restart the API container with the updated backend image.
7. Serve the updated frontend build.
8. Perform smoke checks: `/health`, owner login, product details with tracking panel, reorder recommendation list, and dashboard.

Do not execute these steps without separate authorization.

## Fresh-database setup

For a fresh installation, choose and record the intended database path, then initialize it explicitly. The command refuses an existing database path and applies the full configured chain through the current head (`0013_product_tracking`), through all prior revisions including `0012_sale_idempotency_validation`, `0011_sale_idempotency`, and all earlier migrations:

```powershell
python -m backend.app.db_migrations fresh --database .\backend\data\stockwise.db --confirm-fresh
```

Never run the fresh command against an existing file. For an existing database, stop the application and all SQLite writers, inspect migration status, follow exact validation/adoption, and retain the verified external backup. Adoption refuses SQLite `-wal`, `-shm`, or `-journal` sidecars. The utility requires explicit paths and confirmation flags and never migrates at startup. Revision 0002 stores money as integer lisente and quantities as integer thousandths; signed-64-bit overflow guards apply to line and sale totals. Legacy values not exactly representable in cents/thousandths fail closed without rounding or reinterpretation. The active database has the old SaleItem check and is not a supported adoption baseline; it was not modified or migrated.

This MVP migration workflow assumes one SQLite writer, a local same-filesystem atomic rename, and an operator-run migration. Adoption retains an exact rollback copy through publication and post-publication verification, restores it on ordinary verification failure, and keeps the verified external backup. Abrupt termination can leave a discoverable rollback copy; filesystem/device failure can prevent automatic recovery. Do not run migration commands concurrently with application writes or from multiple replicas.

Revisions 0006–0012 are forward-only; Alembic downgrade refuses automatic reversal. Apply corrections through a subsequent forward migration. Before deployment, verify an external backup and define recovery: restoring it may discard writes made afterward, so stop writers and assess/reconcile that data before restore. See [Database and Migration Design](DATABASE.md#alembic-and-existing-database-adoption) for the policy.

## Secrets and security

- Supply secrets through protected environment or deployment secret mechanisms; never commit `.env`, credentials, tokens, or API keys.
- Bootstrap owner credentials must be protected, never defaulted or logged, and bootstrap must refuse if an owner already exists.
- Production session cookies use `Secure`, `HttpOnly`, and appropriate `SameSite`; enforce CSRF and Origin checks.
- Terminate TLS at a maintained HTTPS ingress/reverse proxy. Exact hostnames and termination arrangement are deployment-specific and not set here.
- Logs must exclude passwords, raw tokens, cookie values, password hashes, and sensitive business data not needed for operations.

## Schema migration procedure (target)

1. Confirm database path and expected schema/revision.
2. Authorized operator creates a separate secure backup and verifies it.
3. Run the reviewed migration once, not concurrently from application replicas.
4. Verify migration revision, table/constraint/index shape, FK integrity, money preservation, and essential application behavior.
5. If verification fails, stop traffic and follow the documented restore or forward-fix procedure; never delete/recreate the database as a shortcut.

The backup/restore procedure is an approved safeguard. Automated daily backups, retention promises, off-site infrastructure, formal RPO/RTO, and enterprise DR are not MVP commitments.

## Monitoring and operational policy

Monitor process health, disk capacity, migration result, SQLite busy/locked conflicts, and backup verification outcome. Do not log sensitive request bodies. Define actual alert thresholds during deployment review. Define and test a restore procedure; do not claim recovery objectives until approved and measured.

## Deployment acceptance

- Persistent DB survives container replacement.
- Fresh deployment reaches the current schema; only databases matching the explicitly supported baseline can use existing-database adoption.
- No application starts against an unverified schema.
- HTTPS cookie, CORS/Origin, and CSRF settings match the actual topology.
- Backup is separate, verified, and restorable; post-restore integrity and essential workflows pass.
- No secret or database file is included in source control or image artifacts.
