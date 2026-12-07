# Deployment and Operations

**Status:** Operational guidance for the current SQLite migration foundation and intended deployment. The configured linear migration chain currently ends at `0012_sale_idempotency_validation`, after `0011_sale_idempotency` and `0010_shared_owner_transfer_rate_limit`. No Docker/Compose configuration currently exists in the repository.

## Target topology

- React/Vite frontend built and served behind an HTTPS endpoint.
- FastAPI backend serving API routes.
- One backend writer using one persistent SQLite database volume.
- Ownership-transfer rate limits are stored in that database and shared by worker processes using the same file. Separate database files do not share counters.
- Prefer same-origin routing for frontend/API. If origins differ, use explicit CORS allowlist and matching credential, CSRF, and Origin controls; never wildcard credentialed CORS.
- `/health` remains a non-sensitive health endpoint.

SQLite is the MVP database and a single-writer deployment assumption. Do not mount an ephemeral container filesystem for the database or run multiple app replicas against one SQLite file.

## Current versus intended setup

Verified backend configuration includes `DATABASE_URL`, default SQLite location `backend/data/stockwise.db`, a 10-second SQLite timeout, and per-connection foreign-key enablement in `backend/app/database.py`. `backend/requirements.txt` lists backend packages, including Alembic. `frontend/package.json` provides Vite `dev`, `build`, `lint`, and `preview` scripts.

No backend start command is documented in the existing README and no Docker files exist. Alembic is configured; see the migration commands below. Commit `77836314a72d73eef64f9ec69bed63642c8b54ce` establishes the current database and migration foundation. Do not infer that Docker deployment is available.

## Phase 1 database operations

The application does not create or migrate tables at startup. Alembic's configured migration chain is linear and currently ends at `0012_sale_idempotency_validation`:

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

For a fresh database, the explicit `fresh` command applies the full chain, including `0006_sale_actor_attribution`, its dependent `0007_product_unit_immutability`, `0008_inventory_movement_actor_required`, `0009_controlled_owner_transfer`, `0010_shared_owner_transfer_rate_limit`, `0011_sale_idempotency`, and `0012_sale_idempotency_validation`, to the current Alembic head; do not manually stop after revisions `0001` or `0002`. For an existing database, use only the documented validation/adoption or backed-up upgrade procedure supported for that database's exact baseline. Migration commands and safety rules are documented in [Database and Migration Design](DATABASE.md#implemented-phase-1-migration-operations).

For a fresh installation, choose and record the intended database path, then initialize it explicitly. The command refuses an existing database path and applies the full configured chain through `0012_sale_idempotency_validation`, after revisions `0006_sale_actor_attribution`, `0007_product_unit_immutability`, `0008_inventory_movement_actor_required`, `0009_controlled_owner_transfer`, `0010_shared_owner_transfer_rate_limit`, and `0011_sale_idempotency`:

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
