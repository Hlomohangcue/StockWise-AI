# Frontend MVP Milestone 2, Phase 2 review

**Review date:** 2026-12-08
**Review type:** API contract and frontend implementation review
**Repository baseline:** `main` at `cf4ba6e47f5c6f508dd827d22ec603b06fe14615`, equal to `origin/main`
**Outcome:** Phase 2 implemented; frontend checks passed; changes remain uncommitted.

## Scope and safety

The scope was product details and read-only per-product movement history, extending Phase 1. Existing Phase 1 files and unrelated working-tree changes were preserved. No backend source, migrations, database, dependencies, staging, commit, or push were used.

## Verified API contract

- Product details: `GET /api/v1/products/{product_id}`; `ProductResponse` fields are defined in `backend/app/schemas/product.py`.
- Balance: `GET /api/v1/inventory/{product_id}/balance`; `InventoryBalanceResponse` includes `quantity_on_hand` in `backend/app/schemas/inventory.py`.
- Product movement history: `GET /api/v1/inventory/{product_id}/movements?page=…&page_size=…`; page defaults to 1, page size defaults to 20 and is bounded 1–100. The response envelope and `StockMovementResponse` fields are in `backend/app/schemas/inventory.py`.
- `backend/app/services/inventory.py::list_movements` orders newest first by `created_at DESC, id DESC`. Existing tests verify newest-first pagination and that staff can read product movement history.

## Implementation review

The catalogue links product names to the protected details route. The details page reads product, balance, and history with the shared credentialed client; aborts obsolete requests; displays inactive status; distinguishes RECEIVE, ISSUE, and ADJUSTMENT; renders decimal values without calculations; and uses backend pagination without client sorting. Owner and staff access is shared and read-only. No edit, deactivate, receive, issue, or adjustment controls were added.

## Verification and limitations

T-012a records 44 passing frontend tests; T-012b records clean Oxlint; T-012c records a successful production build. Tests mock API responses and do not provide live backend/browser integration verification. The runner-loader workaround is required in this restricted environment because default config bundling cannot read `../../..`. No release or deployment is claimed.

The page shows server timestamps verbatim with a UTC label, matching the existing backend storage/API representation. Price and quantity fields are preserved as decimal strings; no currency conversion, calculation, or rounding is performed in the frontend.
