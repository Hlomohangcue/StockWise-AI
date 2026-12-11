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

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 1 catalogue

Added `frontend/src/api/inventory.js` as a wrapper over the existing credentialed `apiRequest` client. It exposes product list, product detail, and product balance GET routes. The request client now forwards an optional `AbortSignal` so the catalogue can cancel reads when its page or activity filter changes. For these reads only, an opt-in JSON parser preserves product price and on-hand decimal number lexemes as strings so JavaScript floating-point conversion cannot round them.

Added the authenticated `/app/inventory` route in `frontend/src/App.jsx` and a shared Inventory link in `AppShell.jsx`; both owner and staff identities can view it. `InventoryPage.jsx` uses the backend pagination envelope and its `is_active` filter, with 20 products per page. For the visible page it fetches balances with at most four concurrent requests, aborts stale requests on navigation/filter changes, ignores late responses, and caches successful balances across page visits. A Refresh inventory control clears that cache and reloads current values. Product rows show SKU, name, category, unit, activity status, and on-hand quantity. No mutation controls, search, stock filters, totals, or unsupported sorting were added.

The exact schemas were inspected in `backend/app/schemas/product.py` and `backend/app/schemas/inventory.py`; route access and response behavior were checked in the corresponding API modules and existing API tests. Automated tests use mocked responses and do not start the backend or access an application database. Test, lint, and build outcomes are recorded under T-011. This phase remains uncommitted, and no release or deployment is claimed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 2 details and movement history

Extended `frontend/src/api/inventory.js` with the verified paginated product-movement GET endpoint. The API request preserves the quantity, before, and after decimal JSON lexemes as strings, matching Phase 1's treatment of balance and price Decimal fields.

Added `frontend/src/pages/ProductDetailsPage.jsx` at `/app/inventory/products/:productId`, linked from the catalogue. The protected page fetches product, balance, and first-page movement data through the existing API client. It displays product identity/description/category/unit/status, LSL prices, reorder settings, and current balance. Movement history displays the API fields and distinguishes RECEIVE, ISSUE, and ADJUSTMENT; it preserves server ordering and paginates only with the backend-provided metadata. Owners and staff have the same read-only access. No edit/deactivate or stock-operation controls were added.

Verified movement route/schema/pagination details are in `backend/app/api/v1/inventory.py`, `backend/app/schemas/inventory.py`, `backend/app/services/inventory.py`, and `backend/tests/test_inventory_api.py`. Phase 2 verification is recorded as T-012; tests use mocked responses, with no backend server or database access. The implementation remains uncommitted, and no release is claimed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 3 product administration

Extended `frontend/src/api/inventory.js` with credentialed product create (POST), partial update (PATCH), and soft-deactivation (DELETE) methods. The shared client now converts FastAPI 422 detail arrays to readable field-specific messages. Added `ProductFormPage.jsx` for owner-only create/edit routes, backend-aligned required/range/precision checks, partial updates, nullable description/category clearing, and explicit unit-history lock guidance. Prices remain strings and are not converted for arithmetic; integer planning fields are validated before JSON encoding.

The catalogue exposes Add product only to owners. Product details expose owner-only edit, confirmed deactivate, and reactivate actions; successful responses update the displayed product status, with notices confirming history preservation. Staff retain read-only catalogue and detail pages, and both owner routes use the existing role guard in addition to backend authorization. No stock operations were added. The Phase 3 review, test, lint, build, and documentation records are R-005, T-013, and D-013. Changes remain uncommitted; no release is claimed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 4 stock operations

Added `receiveStock`, `issueStock`, and `adjustStock` wrappers in `frontend/src/api/inventory.js`, using the existing credentialed API client and decimal-field parser. Added owner-only `StockOperationPanel.jsx` to product details, showing selected product identity and current balance. The panel offers Receive, Issue, and Set target balance; it validates quantity text to three fractional places without floating-point calculations, enforces positive receipt/issue quantities and nonnegative target balances, applies backend reason/reference limits, and requires a review then explicit confirmation before sending.

Requests contain the selected product id, exact quantity string, and only provided reason/reference; actor identity is omitted. Pending submission is guarded by both UI disabled state and a synchronous ref. Success feedback is built from the backend movement/balance response. The confirmed balance is shown immediately after the response (never optimistically); then the balance and newest movement page are reloaded. The owner can explicitly refresh the balance after an ambiguous issue conflict before deciding whether to retry. A successful adjustment with `movement: null` is reported as no change. Issue 409 feedback explains the API's ambiguous insufficient-stock/busy conflict and that stock cannot go negative. Staff do not see the operation panel. Tests and observed lint/build results are recorded in T-014; the first test run's existing Phase 2 duplicate-text assertion and its corrected rerun are documented there. No backend/database/dependency changes or release actions occurred.

## 2026-12-08 Frontend MVP Milestone 2, Phase 5 reliability hardening

Updated `ProductDetailsPage.jsx` with a monotonically increasing balance request generation. Initial, manual, post-operation, and uncertain-outcome reconciliation reads may update balance/error/loading state only if their generation remains current and the component is mounted. A successful stock response increments the generation before writing its returned balance, invalidating earlier reads. The mount/effect cleanup invalidates pending generations. Concurrent balance reads are therefore last-request-wins, and stale `finally` blocks cannot clear a newer request's loading state.

Added an explicit `uncertainOnFailure` API-client option and enabled it only on `receiveStock`, `issueStock`, and `adjustStock`. Network rejection and successful stock responses whose body fails to read, is empty, or is invalid JSON become `ApiError(kind='uncertain')`; HTTP response status is retained when available. HTTP 409/422 still follow normal status-specific handling. The operation panel explains that processing may already have occurred, blocks confirmation/back-to-edit while unresolved, and requires successful refresh of balance and movement history before returning control to the owner. No request is retried automatically; no backend or API contract changed.

Focused deterministic tests cover stale balance completion after a confirmed operation, unmount cleanup, response-body failures, empty/malformed success bodies, network failure, 409 distinction, GET/product API behavior, and owner reconciliation messaging. Verification and the initial failed assertion/corrected rerun are recorded in T-015. Historical Phase 1–4 evidence is preserved.

## 2026-12-08 Frontend MVP Milestone 2, Phase 6 route-persistent uncertain-operation guard

Added `frontend/src/components/UncertainStockOperationProvider.jsx` above the route tree in `App.jsx`; context/hook definitions are in `uncertainStockOperationContext.js`. The provider keeps unresolved operation status keyed by string product ID, including reconciliation status and retryable failure text. `markUncertain` updates a ref-backed source immediately and invalidates an older snapshot. Receive/issue/adjustment controls consult the app-level guard, so remounting a details page cannot re-enable the affected product; other product IDs remain available.

The provider owns reconciliation and obtains balance plus newest movement page with `Promise.allSettled`. It keeps the product unresolved while either request is pending, and keeps it unresolved if either fails. A per-product version/attempt token rejects stale completions and the ref-backed `reconciling` flag prevents same-tick duplicate attempts. On paired success it stores the exact response snapshot and clears only the matching guard. `ProductDetailsPage.jsx` applies snapshots with request-generation invalidation, so earlier detail reads cannot replace reconciled data; navigation during a pending reconciliation is supported. The UI keeps all stock-operation inputs disabled until success and shows an incomplete/retry state after failure.

Updated `frontend/README.md` to document route persistence and the in-memory full-reload limitation. Regression tests cover uncertain marking, repeated navigation, per-product isolation, balance-only and movement-only refresh, each failure case, successful paired refresh and display, navigation during pending reconciliation, overlap prevention, and no automatic POST retry. Commands and corrected test iterations are recorded under T-016. Phase 1–5 evidence is retained.

## 2026-12-08 Frontend MVP Milestone 2, Phase 7 session-persisted uncertainty guards

Updated the Phase 6 app-level provider to synchronously load unresolved product ID strings from `sessionStorage` before the route tree renders. It stores only the ID array under a versioned key. `markUncertain` places the per-product guard in memory before attempting persistence; a failed write reports a persistence error and leaves that product disabled for the current provider session. Malformed JSON, invalid stored shape, and read exceptions block stock-operation controls globally for that session because unresolved IDs cannot be established reliably.

Reconciliation retains the existing paired balance and movement-history requests and attempt/version checks. It persists the remaining ID list before clearing the in-memory guard, so failed reads or a failed storage write cannot unlock an operation. Other product IDs remain independent. No POST retry or sensitive inventory/auth data persistence was added. App tests now cover stored ID restoration after provider remount, multiple products, independent reconciliation, failed reads/writes, malformed data, repeated uncertain outcomes, and no automatic retry. README and dated review/evidence records were updated; Phases 1–6 history is retained.

## 2026-12-08 Frontend MVP Milestone 2, Phase 8 field validation and accessibility

Added `frontend/src/utils/fieldValidation.js` to map backend field-prefixed 422 details to known form keys while retaining unassociated text for general alerts. `ProductFormPage.jsx` now holds validation errors by product field, renders adjacent messages with unique control/error IDs, uses conditional `aria-invalid` and `aria-describedby`, focuses the first invalid control, and revalidates a field as it changes. Product labels and input requirements remain intact.

`StockOperationPanel.jsx` applies the same pattern to quantity/target balance, adjustment reason, and reference. Product choice is fixed by the current product details route; no product selector exists in this operation form. On server 422, the panel returns to the edit form with entered values intact so associated errors are visible and correctable. The alert summary remains, and field state does not alter the Phase 7 per-product uncertain guard or reconciliation. Added keyboard-focus styling and non-color-only inline error text. README and Phase 8 evidence records were updated; no root README/backend changes.

## 2026-12-08 Frontend MVP Milestone 2, Phase 10 cross-tab stock-operation safety

Replaced tab-only operation coordination with a versioned, validated origin-wide marker store in `localStorage`. Each marker stores only a product ID, unique operation ID, and `pending`, `uncertain`, or `confirmed` status. `stockOperationCoordination.js` acquires a per-product Web Lock for the stock-operation submission and acquires it separately for reconciliation; the lock is not held continuously between those phases. Persistent `localStorage` markers preserve unresolved operation state across navigation and tab lifecycles. A short shared-state Web Lock serializes read-modify-write operations across products. This preserves independent POST execution for different products while avoiding lost marker updates. The provider imports legacy Phase 7 `sessionStorage` guard IDs under locks, restores shared markers before route controls render, and listens for `storage` events so open tabs learn of reservations/status changes. Submission writes the pending marker before invoking the API; definitive client rejection responses release the matching reservation, while network/invalid-response outcomes and ambiguous timeout/server errors retain it. Confirmed results remain locked until both balance and newest movement history refresh successfully. Reconciliation verifies the current operation ID before removing a marker. Crashed/closed tabs leave pending markers and do not automatically unlock. The accepted crash window remains: after a tab closes during an in-flight POST, another tab can reconcile and clear the marker before the original request commits, potentially allowing a duplicate operation. This does not guarantee exactly-once execution. Missing Web Locks, malformed/unavailable storage, listener installation failure, and persistence failures fail closed. No POST retries, backend/API/database/dependency changes, actor IDs, or idempotency claims were introduced.

The frontend README now explains the Web Locks/`localStorage` requirements, secure-context assumption, fail-closed behavior, legacy migration, cross-tab scope, and manual recovery after a crashed tab. New coordination tests exercise concurrent same-product exclusion, independent-product progress, active-operation lock retention, crash/reload persistence, storage-event updates, failed/stale reconciliation, unsupported coordination, malformed data, and storage failures. Phase 10 review and verification are recorded as B-018, T-020, R-012, and D-020; prior Phase 1–9 evidence remains preserved. No release is claimed.

## 2026-12-10 follow-up: Frontend MVP Milestone 3, sales recording and history

Added `frontend/src/api/sales.js` with validated paginated-history and sale-detail responses, strict decimal/timestamp/line fields, and owner sale creation using the required `Idempotency-Key` header. Added a separate `SalesSubmissionProvider` and coordination module; before POST it acquires a dedicated Web Lock, then persists the exact payload, original key, status, and owner binding in origin-wide storage. Uncertain requests are not retried automatically; only the original owner can explicitly replay the same payload and key. A conflict requires history review and deliberate local-block clearance. This separate sales flow does not alter stock-operation coordination or claim exactly-once execution.

Added shared sales history and detail routes for owners and staff and an owner-only sale-entry route. The form only lists active products, requires explicit actual prices and review/confirmation, omits `sold_at`, and never calculates the authoritative total. Server-returned totals and timestamps are displayed in Lesotho time. Tests cover API response validation, history completeness/pagination, owner/staff routing, explicit sale confirmation, decimal validation/focus, persistence across remount, manual same-key replay, owner binding, and retained recovery data when cleanup fails. Direct documentation was updated in the root/frontend READMEs, API specification, business rules, architecture, MVP plan, and testing strategy. Test outcomes are recorded as T-022. No backend, migration, database, or dependency changes were made; no staging, commit, push, live-backend E2E, or release is claimed.

On 2026-12-11, the replay authorization correction was verified to retain unresolved recovery state after HTTP 401/403 responses without automatically retrying. Post-correction frontend working-tree verification is recorded under T-026; it does not establish backend behavior, staged-index verification, or exactly-once execution. The accepted stock-operation crash-window limitation remains unchanged.

## 2026-12-11 final Sales milestone verification

Added a focused sales coordination regression for Web Lock contention: competing new-sale and replay attempts return busy without a POST, and conflict clearance does not clear the pending marker. The separate 10-test focused run and final frontend checks are recorded under T-027. The final candidate contained exactly the 27 approved Sales paths; no backend, database, migration, or dependency changes were made. Verification does not establish deployment or exactly-once execution.
