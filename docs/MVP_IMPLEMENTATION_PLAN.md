# MVP Implementation Plan

**Status:** living plan. Product CRUD, inventory movement, sales, database migration foundations, local identities/bootstrap, and login/session/logout have been implemented. Remaining work is listed below; this plan does not authorize changes by itself.

## Current baseline

Implemented backend foundations: product CRUD; inventory movements; sales recording/history; Alembic revisions through `0012_sale_idempotency_validation` and migration safety; local owner/staff identities; one-time owner bootstrap; login/session/logout; owner-managed staff lifecycle with staff password change and controlled ownership transfer; and owner/staff authorization for implemented product, inventory, and sales routes. Product unit changes are rejected after a balance row, including zero quantity, or movement history exists; the same unit and unrelated fields remain editable, with a database trigger as final protection. New sales reject inactive products and remain atomic with inventory deductions. New sales/generated ISSUE and manual RECEIVE/ISSUE/ADJUSTMENT movements persist authenticated owner actors; legacy actors remain NULL. The 0008 SQLite trigger independently rejects new stock movement inserts without an actor. Owner transfer is limited to an active staff account that has completed password setup; the current owner reauthenticates, role changes and session revocation are atomic, immutable audit history is recorded, and reauthentication attempts are limited using shared SQLite state. Sale timestamps allow backdating, use server UTC when omitted, normalize timezone-aware values to UTC, accept exactly five minutes ahead, and reject further future timestamps with HTTP 422. Sale creation and stock deduction occur when submitted; the application does not schedule or defer future sales. Outstanding requirements include full physical-count fields/reason codes, compensation transactions, tracking, reorder, dashboard, AI, purchasing, CSV, Docker, and remaining business frontend workflows. Sale idempotency is implemented in revisions `0011_sale_idempotency` and `0012_sale_idempotency_validation`. See [PRD](PRD.md) and [Architecture](ARCHITECTURE.md).

## Milestones and gates

### 1. Schema and migration foundation

**Implemented in the current working tree:** Alembic revisions 0001–0012, ending at `0012_sale_idempotency_validation`; revisions `0011_sale_idempotency` and `0012_sale_idempotency_validation` extend the earlier migration chain. Implemented foundations include integer-scaled quantities and money, constrained auth/session tables, database-enforced at-most-one owner, atomic controlled ownership transfer with immutable audit history and database-shared reauthentication limits, sale/generated-ISSUE and manual movement actor attribution, product-unit history trigger, new-movement actor trigger, actor-scoped sale idempotency with canonical payload fingerprints, and explicit fresh/adoption/backup/restore safety commands with migration tests in `backend/tests/test_migrations.py`.

**Remaining operational gate:** before applying revisions to an existing installation, follow the documented read-only validation, separate verified backup, and explicit staged adoption/upgrade procedure. Do not run those procedures against a user database without separate authorization.

### 2. Authentication and authorization

**Implemented:** owner/staff schema, Argon2id, controlled first-owner bootstrap, local login, hash-only sessions, idle/absolute expiry, logout, Origin validation, process-local login rate limiting, database-shared ownership-transfer rate limiting, controlled owner transfer, and route authorization for implemented product, inventory, and sales endpoints. Sales creation rejects inactive products and preserves historical reads.

**Deferred/outside MVP:** password recovery. Authorization for future business routes must be applied as they are added. For inventory/sales integrity, complete physical-count fields and reason-code semantics remain outstanding. Sale idempotency is implemented in revisions `0011_sale_idempotency` and `0012_sale_idempotency_validation`. The normal principal dependency blocks temporary-password access to the protected routes.

**Acceptance:** every implemented business endpoint requires auth; implemented mutations are owner-only; permitted staff reads work; 401/403 behavior is covered by tests; auth lookup session closes before business write session; no secret leakage. Test coverage is present in the backend suite; execution results must be recorded separately. Future business endpoints require the same checks.

### 3. Inventory and sales integrity

**Implemented:** sale idempotency, sale/generated ISSUE actor attribution, and manual RECEIVE/ISSUE/ADJUSTMENT actor attribution. **Remaining work:** complete physical-count fields and reason-code semantics, linked returns/cancellations/corrections, and explicit movement relations.

**Acceptance:** original sales remain unchanged; each operation is one transaction; compensation caps cannot be exceeded; sales and generated ISSUE movements record the same authenticated actor, and all manual movements record the authenticated owner; sale retries do not duplicate records (implemented by the actor-scoped idempotency key and payload fingerprint); failures roll back all tables; movement-based net demand is not double-counted.

### 4. Tracking and deterministic reorder

**Work:** owner activation, missing configuration support, UTC calculation service, APIs.

**Acceptance:** exact 30/14/14 rules, backdated/future filters, Decimal precision, upward final rounding, inactive diagnostics, non-actionability, stable snapshot and no writes verified.

### 5. Dashboard and purchasing

**Work:** per-unit inventory summaries, alerts, versioned recommendation snapshots, stale detection, owner approval/rejection and history.

**Acceptance:** all metrics derive from DB; quantities group by unit; stale recommendations cannot be approved without refresh/revision; approval has no stock/order/payment effect.

### 6. AI explanations and CSV/reporting

**Work:** evidence-only AI explanation service with deterministic fallback; product import preview/atomic confirmation; product/inventory/reorder exports.

**Acceptance:** provider failure cannot disable core features; AI cannot alter numbers or records; invalid CSV row rejects the whole import; duplicate SKU errors are visible; no inventory import endpoint.

### 7. Frontend and deployment

**Implemented frontend milestones:** Milestone 1 authentication/access control; Milestone 2 inventory catalogue, product administration, and stock operations; Milestone 3 sales recording and history. Sales history/detail are readable by owner and staff; creation is owner-only. The sale UI requires actual unit prices and confirmation, uses server-returned totals/timestamps, and preserves uncertain requests for explicit same-key replay without automatic POST retries.

**Remaining work:** dashboard, reorder, and other approved business frontend features; Docker/Compose, persistent SQLite, and deployment/restore guide. Real-browser and live-backend validation of the frontend remains outstanding.

**Acceptance:** complete PRD demonstration workflow works; role restrictions match backend; Docker persists data; migrations and verified operator backup/restore procedure work.

## Cross-cutting requirements

- Preserve Product CRUD, inventory, sales, and health behavior unless a documented approved change says otherwise.
- Preserve `BEGIN IMMEDIATE`; do not let authentication autobegin the business write session.
- No inferred historical actors, tracking dates, suppliers, sales, or monetary values.
- Keep AI and recommendations out of stock-writing transactions.
- Each milestone receives code review and targeted/full tests as appropriate; test execution is not part of this plan or the documentation task.

## Dependencies

Migration foundation precedes schema-dependent work. Authentication precedes actors and protected UI. Compensation modeling precedes correct net reorder demand. Tracking precedes reorder sufficiency. Reorder precedes stale purchase snapshots and AI explanation. Stable APIs precede frontend integration and deployment acceptance.
