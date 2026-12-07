# Build - implementation log

**Stage status: PARTIALLY VERIFIED**

## Objective

Record implemented project changes using repository artifacts and traceable milestones.

## Verified Git milestones at initial evidence capture

| Commit | Date/time (+02:00) | Recorded implementation |
|---|---|---|
| `bd5cf85263ea766cc903df17757b633b2447075d` | 2026-11-15 16:31:48 | Project foundation: backend/frontend scaffolding, product model foundation, initial database/health tests, project instructions, README, and PRD. |
| `65a072911e82d3303eae379343e80c1a6e84b290` | 2026-11-15 17:20:47 | Product CRUD API: routes, schemas, service, and API test source. |
| `2d6f2c473f834fb4b5eba34430f9b257aa57aaa2` | 2026-11-15 20:08:27 | Inventory movement foundation: balance/movement models, routes, service, and test source. |
| `1dafd2c52f0a7f92f34265c46fa8b34d353b3d81` | 2026-11-16 18:12:10 | Sales recording and atomic inventory deduction: sales models, schemas, service, routes, and test source. |

Subsequent milestones were recorded during the 2026-11-30 follow-up: `7783631` (database and scaled-value migration foundation), `c7bd24c` (authentication and route authorization), and `366b1ab` (inactive-product sales enforcement). Their exact full hashes and Git timestamps remain available in Git metadata; the follow-up record does not invent dates or AI authorship.

## 2026-12-01 follow-up: sale and generated ISSUE actor attribution

At this milestone, the working-tree implementation added nullable actor foreign keys for sales and stock movements, and Alembic revision `0006_sale_actor_attribution` extended the chain after `0005_staff_lifecycle`. New sale creation persists the authenticated owner on the Sale and its generated ISSUE movement. Database/model triggers require an actor for new Sale records, enforce matching actors and product/quantity/type linkage on SaleItem associations, preserve those associations against deletion, and prevent actor identity changes. Legacy sale and movement actor columns remain NULL after migration; no actor is inferred. Ordinary inventory movements created outside sale transactions still have NULL actors.

Automated verification on 2026-12-01 is recorded in [`04-test/test-results.md`](../04-test/test-results.md). It includes focused sales/inventory tests, migration tests, and the complete backend test suite. The migration regression creates legacy data at revision `0005_staff_lifecycle`, upgrades it, verifies NULL attribution is preserved, and checks append-only behavior.

The sale/generated-ISSUE actor implementation, migration, and related tests were subsequently committed in Commit 1, `b623c6c0847479d487443ab47eeab101bd1027ed`. The commit establishes the source and test changes; it does not establish a production migration or deployment.

## 2026-12-01 follow-up: future-dated sale restriction

The implementation adds a five-minute future timestamp limit to `record_sale`. The service captures one aware UTC server timestamp at the beginning of the existing inventory write transaction callback, uses it when `sold_at` is omitted, and rejects an explicit timestamp only when its UTC instant is greater than server time plus five minutes. Backdated values remain allowed, exact-boundary values are accepted, and accepted values continue to use the existing naive-UTC SQLite storage representation. The API maps the dedicated service error to HTTP 422. Validation precedes product reads and all sale or inventory writes. No schema or migration change was needed.

The sales service/API change and related tests were subsequently committed in Commit 1, `b623c6c0847479d487443ab47eeab101bd1027ed`. This does not claim that a migration or deployment occurred.

At this 2026-12-01 milestone, the implementation did not yet include sale idempotency, general inventory movement actor attribution, product-unit immutability, or complete physical-count/reason-code semantics. The subsequent product-unit immutability status is recorded below; the other listed requirements remain outstanding.

## 2026-12-03 follow-up: product unit-of-measure immutability

The implementation committed in Commit 1 rejects a real unit change when any `InventoryBalance` or `StockMovement` row exists for the product. The service checks before assigning submitted fields, allowing unchanged or omitted units and unrelated edits while rejecting a prohibited combined PATCH atomically. The SQLite trigger `trg_products_unit_immutable_after_inventory_history` is registered in SQLAlchemy metadata and installed by Alembic revision `0007_product_unit_immutability`, after `0006_sale_actor_attribution`. Revision 0007 creates the trigger only and does not rewrite, convert, or infer inventory records. The API maps unit-history and SQLite busy conflicts to safe HTTP 409 responses.

The focused product API tests cover zero/nonzero balances, RECEIVE/ISSUE/ADJUSTMENT movement history, same-unit and unrelated edits, atomic rejection, SKU regression behavior, and both coordinated write orderings. Migration tests cover trigger installation, direct SQL rejection, metadata parity, and preservation of existing product/balance/movement data. The history-first overlapping write is safely rejected as a SQLite busy conflict; a post-commit retry is rejected by the service check. The direct-SQL test independently exercises the database trigger, but the concurrency test does not assert that the trigger itself fired during the overlapping transaction.

Controlled test outcomes observed on 2026-12-03, including the final full-suite result, are recorded in [`04-test/test-results.md`](../04-test/test-results.md) under T-005. The implementation and tests were included in Commit 1. No application database was accessed or migrated as part of this verification, and no push or deployment is verified.

## 2026-12-03 follow-up: manual inventory movement actor attribution

The implementation passes the authenticated owner's user ID from the owner-authorized RECEIVE, ISSUE, and ADJUSTMENT API routes to the inventory service. The service rejects a missing actor before inventory writes and persists the actor on each new movement. The response contract does not accept or return a client-supplied actor ID. The database keeps the actor FK nullable for legacy rows; Alembic revision `0008_inventory_movement_actor_required`, after `0007_product_unit_immutability`, adds an SQLite `BEFORE INSERT` trigger that rejects new rows with a NULL actor. The same trigger is registered in SQLAlchemy metadata. Migration 0008 does not rewrite, backfill, or infer historical actor values.

The API translates the specific trigger failure into a safe HTTP 409. Migration tests verify the 0006 → 0007 → 0008 chain, trigger installation/parity, and preservation of existing NULL actors; API, service, and model tests cover authenticated attribution, client-actor rejection, missing-actor validation, rollback, and direct inserts. Relevant implementation and test files are `backend/app/api/v1/inventory.py`, `backend/app/services/inventory.py`, `backend/app/models/stock_movement.py`, `backend/migrations/versions/0008_inventory_movement_actor_required.py`, `backend/tests/test_inventory_api.py`, `backend/tests/test_inventory_service.py`, `backend/tests/test_inventory_models.py`, `backend/tests/test_migrations.py`, and the sale regression tests.

The focused and full-suite results observed on 2026-12-03 are recorded as T-006a and T-006b in [`04-test/test-results.md`](../04-test/test-results.md). The implementation and tests were included in Commit 1, `b623c6c0847479d487443ab47eeab101bd1027ed`. Commit 2 separately committed eight product-documentation files; the evidence-register details that scope. No application database was accessed, migrated, or modified as part of this verification, and no push or deployment is verified.

## Working-tree caution

At the initial evidence capture, the reviewed checkout contained modified and untracked application, auth, migration, test, and documentation files not represented by the four-commit snapshot. Commits 1 and 2 were created locally afterward and are now in the recorded `main` history. Their existence does not establish that they were pushed, deployed, or applied to an application database. The Git author/committer identity records commit metadata; it does not establish which person or tool authored individual lines.

## Verification status

**PARTIALLY VERIFIED.** Commit contents and dates verify repository changes. They do not verify test execution, deployment, authorship by an AI tool, or completion of the current uncommitted work.

## Future log template

For each future milestone, record: date; objective; linked original prompt or mark unavailable; affected commit(s); files/features; review decision; tests actually run and their captured results; known limitations. Never turn a source test into a claimed test result.

## 2026-12-07 follow-up: Frontend MVP Milestone 1 authentication and access control

The frontend now has a session-based authentication shell. `frontend/src/api/client.js` centralizes `/api/v1` requests with `credentials: "include"`; the backend-managed HttpOnly cookie is not read or persisted by frontend code. `frontend/src/auth/AuthProvider.jsx` restores identity from `GET /api/v1/auth/me`, tracks authenticated, unauthenticated, loading, temporary-password, and error states, and clears client authentication only after successful logout or password change. A 401 from a protected API request signals session expiry; a generic 403 remains an access-denied state. On `/auth/me`, only the verified temporary-password-required 403 detail enters a role-unverified state and requires a fresh login before the password-change flow is available.

`frontend/src/App.jsx` defines protected routes and owner/staff workspace routes. `frontend/src/components/AppShell.jsx` shows role-specific navigation; `ProtectedRoute.jsx` redirects unauthenticated users and prevents a staff user from opening the owner route. These client-side checks are usability controls only; the existing backend remains authoritative for authorization. The owner/staff pages are placeholders; no product, inventory, sales, dashboard, or procurement UI was added.

The backend password-change contract was verified in `backend/app/api/v1/auth.py`, `backend/app/schemas/auth.py`, and `backend/tests/test_staff_lifecycle.py`: `POST /api/v1/auth/password` takes `current_password`, `new_password`, and `confirmation`, is staff-session and trusted-Origin protected, and returns 204 with no body. A successful change clears `must_change_password`, revokes all staff sessions, and clears the cookie, so the frontend asks the user to sign in again. The UI distinguishes the tested incorrect-current-password 401 from the invalid-session 401; it does not treat all 403 responses as session expiry.

### Owner temporary-password edge case

The backend does not guarantee that an owner has `must_change_password=false`: the user column defaults to false but has no role-specific database constraint. The supported staff-creation service is the normal writer of the true flag, while `POST /api/v1/auth/password` explicitly returns 403 for owner principals. The frontend therefore treats only a role-confirmed staff account as eligible for the password form. An owner returned by login with the flag set sees a blocked, sign-out-only state and never calls the staff endpoint. Because the temporary-password `/auth/me` 403 omits the role, the frontend requires a fresh login before showing the staff flow. A backend owner password-change path remains unavailable and is not simulated in the UI.

Login, session restoration, logout, protected navigation, role navigation, expiry, API errors, temporary-password setup, and non-persistence of tokens are covered by isolated Vitest/jsdom tests in `frontend/src/App.test.jsx` and `frontend/src/api/client.test.js`. The Vite development server proxies `/api` to `VITE_API_PROXY_TARGET` (default `http://127.0.0.1:8000`); production should use same-origin API routing. No backend/CORS changes or database operations were part of this milestone. The frontend source and evidence update are uncommitted as of this capture; no commit or push was made for this milestone.
