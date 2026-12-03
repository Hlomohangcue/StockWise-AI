# Testing Strategy

**Status:** test strategy and current verification record. Test execution evidence is maintained in [Codex evidence test results](codex-evidence/04-test/test-results.md); historical test source alone does not establish execution.

## Existing test coverage

Backend test source currently covers database/Product constraints, product API behavior, inventory models/services/APIs, sales models/services/APIs, authentication, staff lifecycle, migrations (`backend/tests/test_migrations.py`), and health. Sales tests include Decimal half-up rounding, rollback after a later-line failure, inactive-product rejection, and concurrent sale attempts. There is no frontend test setup. This document lists test source; it does not itself establish that any tests were executed.

Current implementation coverage includes authenticated owner/staff route access, owner-only inventory mutations, Origin/cross-site rejection, rejected-write stock preservation, sale/generated-ISSUE and manual movement actor attribution, deterministic sale timestamp boundaries, and product-unit immutability across zero/nonzero balance rows and movement history. Manual movement tests cover authenticated owner attribution for RECEIVE/ISSUE/ADJUSTMENT, rejection of client-supplied actor IDs, missing-actor service validation, safe translation of the specific trigger failure, and database rollback. Product tests cover same-unit and unrelated updates, atomic rejection, direct SQL trigger behavior, both coordinated SQLite write orderings, and safe busy conflicts. Migration tests verify 0008 installation, 0006 → 0007 → 0008 chain integrity, full-chain metadata parity, historical NULL actor and inventory preservation, valid/NULL direct inserts, and prior 0006/0007 behavior. Outstanding tests include complete physical-count semantics/reason codes and sale idempotency.

## Required future coverage

### Unit and service tests

- Dashboard classification: on-hand zero is out of stock; positive on-hand below the effective reorder point is low stock; positive on-hand exactly equal to the effective reorder point is low stock; on-hand above it is healthy. Exercise valid effective reorder points at each boundary and verify classifications are mutually exclusive.
- Missing lead time and missing safety stock each remain distinct from zero and do not silently produce an effective reorder point. Insufficient tracking history does not produce a fabricated actionable threshold. Zero on-hand remains out of stock when reorder calculation is unavailable; a positive balance with unavailable calculation is non-actionable and receives no unapproved stock status.
- Negative on-hand is rejected by the relevant integrity constraint or reported as a data-integrity failure; it is never assigned a normal dashboard classification.
- Dashboard quantity totals group products by unit of measure; quantities in different units are never added together; product counts remain distinct from quantity totals.

Dashboard and tracking test cases explicitly cover:

1. An inactive product with zero stock is excluded from actionable out-of-stock counts.
2. An inactive product with positive stock below its configured reorder level is excluded from actionable low-stock counts.
3. An inactive product is excluded from actionable reorder-attention counts.
4. An inactive product does not receive an actionable reorder recommendation.
5. An inactive product can remain visible in a separate diagnostic view/response.
6. Diagnostic visibility does not cause inactive products to enter actionable counts.
7. Creating a product does not activate tracking.
8. Recording the first inventory movement does not activate tracking.
9. Recording the first sale does not activate tracking.
10. Explicit owner-authorized tracking activation changes eligibility for actionable metrics only subject to the approved tracking-age, configuration, and history requirements.
11. Staff cannot activate product tracking.
12. For active tracked products, zero on-hand is out of stock; positive on-hand below or exactly equal to effective reorder point is low stock; on-hand above it is healthy.
13. Grouped stock quantity totals never combine different units, and product counts remain separate from quantity totals.
14. Missing lead time or safety stock is not treated as zero; insufficient tracking history does not produce a fabricated actionable threshold.
15. Negative inventory is rejected or treated as a data-integrity failure.
- Decimal to minor-unit conversions; range and exact-cent checks; half-cent `ROUND_HALF_UP`. Proposed pending confirmation: tests for rounding sale lines to cents before summing them; this order is not an approved business rule.
- Sale idempotency for same/different payload; concurrent duplicate key.
- Returns, cancellation, and correction quantity caps; prior returns; net demand counts compensation exactly once.
- Adjustment reason codes and physical-count difference semantics. Sale/generated-ISSUE and manual inventory movement actor attribution are implemented and covered by API, service, model, and migration tests; negative-balance prevention is covered by inventory service/API tests.
- Tracking UTC timestamp, idempotence, inactive products, and no stock mutation.
- Reorder formula, exact 14-day boundary, 30-day window, actual elapsed days, future/backdated sales, missing config, zero values, inactive diagnostic, and final upward rounding to .001.
- Purchasing transitions, version history, stale fingerprint, refresh requirement, concurrent approve/reject, and no side effect on inventory.
- CSV normalization, duplicate SKU handling, invalid rows, explicit confirmation, and all-or-nothing behavior.
- AI output validation and deterministic fallback without writes.

### API and authorization tests

- 401 without valid session and 403 for disallowed role across every business endpoint.
- Owner-only product changes, inventory mutations, sales/compensations, tracking, staff, and purchase decisions.
- Staff read-only inventory, line-level sales, dashboard, reorder, and approved reports.
- Validation 422, missing resource 404, idempotency/stale/busy conflicts 409, and generic safe internal error response.
- Pagination/order/date filters deterministic; Decimal API serialization accurate.
- Idempotency key behavior via actual HTTP requests and replay responses (planned; the feature is not implemented).

### Database and migration tests

- Fresh install from revision zero and existing database copy upgrade produce equivalent schema.
- SaleItem rounding discrepancy reconciliation; all monetary values convert to integer minor units exactly or migration aborts.
- Preserve monetary values, sale totals, records, FKs, indexes, check constraints, and NULL historical actors during the sale actor-attribution migration.
- Missing lead time/safety state remains distinct from zero.
- SQLite `foreign_keys` enabled on every application connection; post-migration FK integrity check.
- Migration failure/restore strategy verified on a disposable copy; never use developer DB as test data.

### Transaction/concurrency tests

- `BEGIN IMMEDIATE` occurs before relevant product/balance reads.
- Sale/return/cancellation/correction changes across all related tables are atomic and fully roll back on any failure.
- Concurrent sales cannot oversell; same idempotency key cannot create duplicate sales.
- Concurrent partial returns cannot exceed remaining quantity.
- Competing purchase approvals cannot both make incompatible transitions.
- Auth lookup uses a distinct short-lived session and leaves the business write session transaction-free.

### Frontend and end-to-end tests

- Login/logout, role-specific navigation, expiry, 401/403/conflict handling, accessible validation/loading/empty states.
- Staff cannot reach mutation controls; direct API tests independently prove server enforcement.
- E2E: create product, receive stock, record sale, inspect history, compute reorder, explain evidence, create/revise/approve purchase recommendation, export report.
- Docker persistent database, migration process, backup integrity, and restore acceptance.

## Isolation and data safety

Use temporary databases for tests. Migration tests operate on copies/fixtures, not the developer database. Avoid real credentials or personal business data. No test suite is run by this documentation task.
