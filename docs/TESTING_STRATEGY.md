# Testing Strategy

**Status:** test strategy and current verification record. Test execution evidence is maintained in [Codex evidence test results](codex-evidence/04-test/test-results.md); historical test source alone does not establish execution.

## Existing test coverage

Backend test source covers database/product constraints, product API behavior, inventory models/services/APIs, sales models/services/APIs, authentication, staff lifecycle, migrations (`backend/tests/test_migrations.py`), and health. Sales tests include Decimal rounding, rollback, inactive-product rejection, concurrent sale attempts, idempotency key validation, replay/payload conflicts, and concurrent identical/conflicting retries. Sale idempotency is implemented and tested; it does not extend to manual stock-operation POSTs.

### Frontend automated tests

The frontend uses Vitest with the `jsdom` environment and React Testing Library. API modules are mocked in UI tests; API-client tests mock `fetch`. The main test files are:

- `frontend/src/App.test.jsx`: authentication/session restoration, protected routes, owner/staff access, catalogue pagination/filtering and visible-page balances, product details/history, product administration, stock operations, decimal formatting, validation/accessibility, loading/error/session-expiry states, and Phase 5–10 regressions.
- `frontend/src/api/client.test.js` and `frontend/src/api/inventory.test.js`: credentialed request behavior, exact inventory paths/query parameters, response/error parsing, Decimal string preservation, and uncertain stock-operation response classification.
- `frontend/src/components/stockOperationCoordination.test.js`: Phase 10 coordination using Web Locks and browser-storage test doubles. It exercises simultaneous same-product exclusion, independent products, marker persistence, reconciliation, stale attempts, and fail-closed errors. App tests simulate `storage` events. These tests do not open real browser tabs or verify browser Web Locks interoperability.
- `frontend/src/api/sales.test.js` and `frontend/src/components/salesSubmissionCoordination.test.js`: sales API envelope/precision validation, incomplete and empty history-page metadata, exact idempotency header usage, persistent uncertain-request recovery, explicit same-key replay, owner binding, and retention when marker cleanup fails. App tests cover shared history access, owner-only creation, review/confirmation, field validation, pagination, recovery across remount, and blocking replay/clear when the marker's original owner is no longer the current owner.

The `frontend/package.json` scripts are `npm test` (`vitest run`), `npm run lint` (Oxlint), and `npm run build` (Vite production build). In this environment, recorded frontend verification uses `.\node_modules\.bin\vitest.cmd run --configLoader runner` and `.\node_modules\.bin\vite.cmd build --configLoader runner`, with `npm.cmd run lint`. T-021 (2026-12-10) is the latest prior Milestone 2 record; the new sales-milestone run and its exact outcomes are recorded separately under T-022 in [Codex evidence test results](codex-evidence/04-test/test-results.md). Test results are scoped to the source state on which they were run and do not establish live-browser or live-backend behavior.

Current implementation coverage includes authenticated owner/staff route access, owner-only inventory mutations, Origin/cross-site rejection, rejected-write stock preservation, sale/generated-ISSUE and manual movement actor attribution, deterministic sale timestamp boundaries, and product-unit immutability across zero/nonzero balance rows and movement history. Manual movement tests cover authenticated owner attribution for RECEIVE/ISSUE/ADJUSTMENT, rejection of client-supplied actor IDs, missing-actor service validation, safe translation of the specific trigger failure, and database rollback. Product tests cover same-unit and unrelated updates, atomic rejection, direct SQL trigger behavior, both coordinated SQLite write orderings, and safe busy conflicts. Migration tests verify 0008 installation, the 0006 → 0007 → 0008 dependency segment, full-chain metadata parity through `0012_sale_idempotency_validation`, historical NULL actor and inventory preservation, valid/NULL direct inserts, and prior 0006/0007 behavior. Complete physical-count semantics and reason codes remain outstanding.

## Required future coverage

The current product and inventory endpoints, Milestone 2 frontend workflows, and sales frontend workflows have tests, as summarized under Existing test coverage and recorded in the Codex test results. Backend API tests use isolated test database fixtures; frontend component/API tests use mocked responses. These are regression requirements to retain as the implementation evolves, not missing future test work:

- Both roles can read products, balances, movement history, and sales; staff are denied owner-only product changes, inventory mutations, and sale creation. Frontend route/control tests complement, but do not replace, backend authorization tests.
- A pending sale remains bound to its original actor across ownership transfer. A former owner who is now staff and a different new owner cannot replay or clear that marker; only the original actor, if restored as an authorized owner, may explicitly replay the original payload and key.
- Product pagination, activity filtering, product details, balance responses, movement fields/order/pagination, and product validation/conflict behavior are covered by backend tests; catalogue, details, and history behavior is covered by mocked frontend tests.
- Receive, issue, and target-balance adjustment validation and results, including insufficient stock, zero target/no-change adjustment, actor attribution, and stock preservation on rejected requests are covered by backend tests. Mocked frontend tests cover owner-only controls, review/confirmation, decimal-string display, errors, refresh, and uncertain-operation guards.
- Sales and inventory transaction, actor-attribution, the tested migration chain through `0012_sale_idempotency_validation`, the 0002 scaled-money conversion/line-total checks, and actor-scoped sale-idempotency coverage described above remain regression coverage. Manual stock-operation POSTs do not have backend idempotency keys.

The remaining cases below are for planned capabilities, expanded future migrations, or real-browser verification. Add access/validation/conflict tests when new endpoints are implemented, and retain the current regression coverage above rather than treating it as an unimplemented gap.

### Planned-capability unit and service tests

- Dashboard classification: on-hand zero is out of stock; positive on-hand below the effective reorder point is low stock; positive on-hand exactly equal to the effective reorder point is low stock; on-hand above it is healthy. Exercise valid effective reorder points at each boundary and verify classifications are mutually exclusive.
- Missing lead time and missing safety stock each remain distinct from zero and do not silently produce an effective reorder point. Insufficient tracking history does not produce a fabricated actionable threshold. Zero on-hand remains out of stock when reorder calculation is unavailable; a positive balance with unavailable calculation is non-actionable and receives no unapproved stock status.
- Dashboard quantity totals group products by unit of measure; quantities in different units are never added together; product counts remain distinct from quantity totals.

Once dashboard and tracking capabilities are implemented, test cases should cover:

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

Additional planned unit/service test requirements:

- Proposed pending confirmation: tests for rounding sale lines to cents before summing them; this order is not an approved business rule. Extend current monetary boundary tests only after the business rule is approved.
- Returns, cancellation, and correction quantity caps; prior returns; net demand counts compensation exactly once.
- Adjustment reason codes and physical-count difference semantics remain outstanding.
- Tracking UTC timestamp, idempotence, inactive products, and no stock mutation.
- Reorder formula, exact 14-day boundary, 30-day window, actual elapsed days, future/backdated sales, missing config, zero values, inactive diagnostic, and final upward rounding to .001.
- Purchasing transitions, version history, stale fingerprint, refresh requirement, concurrent approve/reject, and no side effect on inventory.
- CSV normalization, duplicate SKU handling, invalid rows, explicit confirmation, and all-or-nothing behavior.
- AI output validation and deterministic fallback without writes.

### API and authorization tests for new endpoints

- 401 without a valid session and 403 for disallowed roles on each new business endpoint.
- Owner/staff permissions for new compensation, tracking, dashboard, reorder, purchasing, and report routes according to approved policy.
- Validation 422, missing resource 404, applicable idempotency/stale/busy conflicts 409, and generic safe internal error response.
- Deterministic pagination/order/date filters and accurate Decimal serialization for new endpoints.

### Future database and migration tests

- Fresh install from revision zero and existing database copy upgrade produce equivalent schema.
- Apply the tested exact monetary conversion and SaleItem line-total reconciliation safeguards to future monetary migrations; reject ambiguous values rather than rounding or truncating them silently.
- For future data migrations, preserve applicable monetary values, totals, records, FKs, indexes, check constraints, and historical NULL actor values.
- Missing lead time/safety state remains distinct from zero.
- SQLite `foreign_keys` enabled on every application connection; post-migration FK integrity check.
- Migration failure/restore strategy verified on a disposable copy; never use developer DB as test data.

### Future transaction and concurrency tests

- Extend transaction and concurrency coverage to future compensation/purchasing flows. Current tests cover serialized inventory writes, atomic sale/inventory updates, concurrent sale oversell protection, and actor-scoped sale-idempotency replay/conflict/concurrency.
- Concurrent partial returns cannot exceed remaining quantity.
- Competing purchase approvals cannot both make incompatible transitions.

### Real-browser and end-to-end verification

- Real-browser/manual checks for authentication, route navigation, responsive layouts, keyboard focus, and visual presentation.
- Real-browser accessibility and screen-reader checks. Component assertions for ARIA attributes and focus do not establish assistive-technology verification.
- Real-browser multi-tab verification of Web Locks, `localStorage` event propagation, and crash/reload recovery. Phase 10 evidence records test doubles only.
- Browser E2E against a live backend. Milestone 2 evidence does not claim this was run.
- Real-browser and live-backend end-to-end validation of the sales workflow, plus future flows for reorder recommendations, purchasing, and reports.
- Docker persistent database, migration process, backup integrity, and restore acceptance.

## Isolation and data safety

Use temporary databases for tests. Migration tests operate on copies/fixtures, not the developer database. Avoid real credentials or personal business data. Record actual execution outcomes in the Codex evidence test results; this strategy describes coverage and verification boundaries, not a fresh test run.
