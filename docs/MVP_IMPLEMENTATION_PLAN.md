# MVP Implementation Plan

**Status:** living plan. Stage A (migration 0013, tracking activation, deterministic reorder engine) and Stage B (nullable threshold UI, tracking activation control, reorder recommendation pages, dashboard, and application integration) have been implemented and formally accepted. The latest Codex evidence update date is 2026-12-12. Outstanding requirements from the original PRD are listed at the end of this document. This plan does not authorize further changes by itself.

## Current baseline

Implemented backend: product CRUD; inventory movements; sales recording/history; Alembic revisions 0001–0013 (ending at `0013_product_tracking`), migration safety, and DDL canonicalization; local owner/staff identities; one-time owner bootstrap; login/session/logout; owner-managed staff lifecycle with staff password change and controlled ownership transfer; owner/staff authorization for all implemented product, inventory, sales, and reorder routes. Nullable reorder thresholds (`reorder_level`, `safety_stock`, `lead_time_days`) with NULL meaning "not configured" and explicit zero remaining a valid configuration. Owner-only idempotent tracking activation with server-supplied timestamp and actor, serialized under `BEGIN IMMEDIATE` with a conditional SQL NULL guard. Deterministic reorder calculation service (30-day lookback, 14-day minimum history, fractional elapsed days, Decimal throughout, `ROUND_CEILING` final quantity) and paginated reorder recommendation API (owner and staff read). Atomic tracking activation (concurrent first-activation race resolved by `BEGIN IMMEDIATE` plus conditional update). Batched sales aggregation in bulk reorder (single grouped SQL query joining `products`, `sales`, and `sale_items` to apply per-product window bounds without N+1 queries). PATCH null/zero regression coverage for all three threshold fields. Full backend suite: **433 passed, 1 warning** (Kiro-reported; Starlette/httpx deprecation warning only). Stage A formal audit verdict: **PASS**.

Implemented frontend: React/Vite application with login, session restoration, logout, protected routing, role-aware navigation; paginated product catalogue; product details with on-hand balance and movement history; owner-only product creation, editing, deactivation, and reactivation; nullable threshold form fields (blank = unconfigured, `0` = explicit zero, positive integer = configured value); owner-only stock receiving, issuing, and target-balance adjustments; owner-only sales entry with review/confirmation; sales history and details readable by both roles; uncertain stock-operation cross-tab coordination; uncertain sale durable recovery; Overview (dashboard) page with backend-sourced stock classification metrics, unit totals grouped by unit of measure, diagnostic counts, and recent movements; Reorder list page with paginated recommendations, actionable/non-actionable status, and reason labels; Reorder detail page with the full backend calculation breakdown and explanation; owner-only tracking activation control on the product details page; navigation including Overview, Reorder, Inventory, and Sales. Full frontend suite: **238 passed across 10 files** (Kiro-reported). Lint: **0 warnings and 0 errors** (Kiro-reported). Production build: **succeeded, 76 modules transformed** (Kiro-reported). Stage B formal audit verdict: **PASS WITH GAPS** (Medium: dashboard all-or-nothing `Promise.all`; Low: reorder response co-constraint not validated client-side; Low: tracking activation failure messaging).

Deployment state: application is live at `https://stockwise.slimeshustlers.com`. Production database was last confirmed at migration `0012_sale_idempotency_validation`. **Migration `0013_product_tracking` has NOT yet been applied to production.** The updated backend and frontend have NOT yet been deployed to production. Production migration, backend deployment, and frontend release require separate operator authorization following the controlled release sequence in [Deployment and Operations](DEPLOYMENT.md).

Outstanding requirements from the original PRD: FR-01 product text/SKU search; FR-02 full physical-count workflow and reason codes; FR-03 returns, corrections, and cancellations; FR-06 AI inventory assistant; FR-07 purchase recommendations and approval workflow; FR-08 CSV import/export.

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

**Implemented in the working tree:** owner-only idempotent tracking activation (server-supplied UTC timestamp and actor; `BEGIN IMMEDIATE` plus conditional `WHERE tracking_started_at IS NULL` update; HTTP 200 for first activation and replay); deterministic reorder calculation service (window `[max(as_of − 30 days, tracking_started_at), as_of)`, fractional elapsed days via `Decimal(str(timedelta.total_seconds()))`, ADD, calculated and effective ROP, 14-day coverage target, `ROUND_CEILING` to 0.001 on the final quantity only); bulk calculation using a single batched SQL aggregation; non-actionable taxonomy (inactive, untracked, insufficient history, missing configuration, zero demand, negative inventory); and paginated reorder recommendation API (`GET /api/v1/reorder-recommendations` and `GET /api/v1/reorder-recommendations/{product_id}`) readable by both owner and staff. Tracking activation: `POST /api/v1/products/{id}/tracking/activate` (owner-only). Migration `0013_product_tracking` adds `tracking_started_at`, `tracking_activated_by_user_id`, and makes the three threshold columns nullable.

**Outstanding:** coverage-period configurability (post-MVP); returns/corrections subtracted from demand window (depends on FR-03 compensation transactions).

**Acceptance:** exact 30/14/14 rules, fractional elapsed days, Decimal precision, upward final rounding, inactive diagnostics, non-actionability — all verified by backend test suite (433 passed).

### 5. Dashboard and purchasing

**Implemented (dashboard):** `DashboardPage` aggregates all backend reorder-recommendation pages (up to 50 × 100-item pages), reads active-product count from `GET /api/v1/products?is_active=true&page_size=1`, and reads recent movements from `GET /api/v1/inventory/movements?page_size=5`. Displays: active-product count; out-of-stock, low-stock, healthy-stock, and reorder-attention counts (actionable products only); non-actionable diagnostic counts by reason; per-unit stock quantity totals (never combining heterogeneous units); recent stock movements; and navigation links to reorder and inventory pages. Inactive and untracked products appear only in the diagnostics section and never in actionable metrics.

**Outstanding (purchasing):** versioned recommendation snapshots, stale detection, owner approval/rejection, and history remain not implemented.

**Acceptance:** all dashboard metrics derive from backend responses; no hardcoded figures; quantities grouped by unit; actionable and non-actionable classifications use backend-provided `actionable` flag and `reason` codes only. Verified by Stage B frontend test suite.

### 6. AI explanations and CSV/reporting

**Work:** evidence-only AI explanation service with deterministic fallback; product import preview/atomic confirmation; product/inventory/reorder exports.

**Acceptance:** provider failure cannot disable core features; AI cannot alter numbers or records; invalid CSV row rejects the whole import; duplicate SKU errors are visible; no inventory import endpoint.

### 7. Frontend and deployment

**Implemented frontend milestones:** Milestone 1 authentication/access control; Milestone 2 inventory catalogue, product administration, and stock operations; Milestone 3 sales recording and history; Stage B — nullable threshold form handling, owner tracking activation control, reorder recommendation list and detail pages, inventory overview dashboard, and application navigation integration (Overview, Reorder, Inventory, Sales). The product form now supports three threshold states: blank (unconfigured = JSON null), explicit zero, and positive integer. Tracking activation on the product details page is owner-only; it shows server-returned state without fabricating timestamps or actor details. Reorder pages use backend-calculated values only; no independent frontend calculation is performed. The dashboard derives all metrics from backend API responses.

**Docker/Compose deployment:** `compose.yaml`, `backend/Dockerfile`, and `frontend/Dockerfile` are present in the working tree as untracked files. The application is deployed at `https://stockwise.slimeshustlers.com` using Docker Compose with a persistent named SQLite volume. Production remains at migration `0012_sale_idempotency_validation`; migration `0013_product_tracking` has not yet been applied.

**Remaining work:** product text/SKU search (FR-01); full physical-count workflow and reason codes (FR-02); returns, corrections, and cancellations (FR-03); AI inventory assistant (FR-06); purchase recommendations and approval (FR-07); CSV import/export (FR-08). Real-browser E2E validation against the live backend has not been performed.

**Acceptance:** PRD demonstration workflow requires FR-05 (now backend-implemented), owner tracking activation (backend and frontend implemented), and dashboard/reorder pages (now implemented). Full PRD acceptance still requires the outstanding items above.

## Cross-cutting requirements

- Preserve Product CRUD, inventory, sales, and health behavior unless a documented approved change says otherwise.
- Preserve `BEGIN IMMEDIATE`; do not let authentication autobegin the business write session.
- No inferred historical actors, tracking dates, suppliers, sales, or monetary values.
- Keep AI and recommendations out of stock-writing transactions.
- Each milestone receives code review and targeted/full tests as appropriate; test execution is not part of this plan or the documentation task.

## Dependencies

Migration foundation precedes schema-dependent work. Authentication precedes actors and protected UI. Compensation modeling precedes correct net reorder demand. Tracking precedes reorder sufficiency. Reorder precedes stale purchase snapshots and AI explanation. Stable APIs precede frontend integration and deployment acceptance.
