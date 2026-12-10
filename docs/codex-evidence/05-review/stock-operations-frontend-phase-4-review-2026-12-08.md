# Frontend MVP Milestone 2, Phase 4 review

**Review date:** 2026-12-08
**Scope:** Owner-only manual receive, issue, and target-balance adjustment from product details. Source/API contract review and mocked frontend tests only.

## Verified contracts

Routes and behavior were inspected in `backend/app/api/v1/inventory.py`, `backend/app/schemas/inventory.py`, `backend/app/services/inventory.py`, and `backend/tests/test_inventory_api.py` / `test_inventory_service.py`.

- `POST /api/v1/inventory/receive` and `/issue` accept `StockMovementRequest`, return HTTP 201 and `{balance, movement}`. Product id is >=1; quantity is Decimal >0 with up to 14 digits and 3 decimal places; reason is optional/nullable up to 500 chars; reference is optional/nullable up to 200 chars.
- `POST /api/v1/inventory/adjustments` accepts a nonnegative Decimal `target_quantity` with the same precision, requires nonempty reason (max 500), and allows optional reference (max 200). Changed adjustment returns 201 and a movement; no-change returns 200 with `movement: null` and the current balance.
- Operation response balance includes product_id, SKU, name, unit, and quantity_on_hand. Movement includes id, product_id, movement_type, quantity, quantity_before/after, reason, reference, and created_at. API quantity Decimals are JSON numbers; the existing API client parser preserves their raw decimal lexemes as strings.
- All three routes depend on `require_owner_mutation_principal`; service calls receive the trusted principal id. The schemas forbid extra fields, so actor ids are not accepted from frontend payloads. Staff and untrusted/cross-site mutation attempts are rejected by backend tests.
- Service quantity validation rejects >3 fractional digits and quantities >=100,000,000,000. Issue rejects insufficient balance. The route maps insufficient stock and transaction busy/conflict to a shared 409 response, preventing frontend distinction based on status. All operations are allowed for inactive but existing products.

## Implementation review

`StockOperationPanel.jsx` is rendered only for owner identity on product details. Product selection occurs by opening that product from the existing catalogue; the panel displays product name, SKU, unit, and current balance. Quantity inputs remain strings; no stock arithmetic occurs in the browser. Receive/issue require a positive quantity; adjustments accept zero and require a reason. Optional reason/reference are trimmed and omitted when blank; max lengths match schemas. A review screen precedes the explicit confirmation click. A synchronous ref and disabled pending state prevent repeat submission.

On confirmed API success, the operation response balance is displayed and the balance endpoint plus first/newest movement page are refreshed. The owner also has a manual balance refresh action, including after an ambiguous issue conflict; stock-changing requests are never automatically retried. The no-change adjustment response is a success with a clear no-movement message. Errors distinguish 401/session expiry, 403, 409, 422, network, and server failures. The issue conflict message acknowledges the API's combined insufficient-stock/busy 409 and explicitly states stock cannot become negative. No actor id or automatic write is sent; no update is shown before the backend confirms.

## Verification

- `node_modules/.bin/vitest.cmd run --configLoader runner`: corrected full run exit 0; 63 tests passed across 3 test files, including Phase 1–3 regression tests.
- `npm.cmd run lint`: exit 0; no Oxlint diagnostics.
- `node_modules/.bin/vite.cmd build --configLoader runner`: exit 0; 56 modules transformed.
- First full test run: 60 passed, 1 failed because an existing Phase 2 assertion expected one balance display; owner details now show the same balance in the operation context. The assertion was updated to allow both, then the full suite passed.

Tests use mocked API responses. No backend tests, live backend/browser E2E, application database, migrations, or dependency install was run. The restricted environment still requires `--configLoader runner` for Vitest/Vite config loading.

Repository-wide `git diff --check` reported the pre-existing trailing space at `CLAUDE.md:50`; that unrelated file was preserved and not modified during Phase 4.

## Limitations

The backend's shared issue 409 prevents the UI from identifying insufficient stock separately from a busy/update conflict; the user is told to refresh before retrying. Product selection is contextual to the product details page rather than a second selector in the operation form. There is no idempotency key in these APIs, so a network failure after server commit can leave the client uncertain; the UI does not auto-retry and advises refreshing balance before another attempt. No release is claimed.
