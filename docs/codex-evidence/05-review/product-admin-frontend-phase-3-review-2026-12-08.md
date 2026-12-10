# Frontend MVP Milestone 2, Phase 3 review

**Review date:** 2026-12-08
**Scope:** Owner-only product creation, editing, soft deactivation, and reactivation. Source review and frontend tests; no backend/database access.

## Contract review

Backend routes and schemas were re-read in `backend/app/api/v1/products.py`, `backend/app/schemas/product.py`, and `backend/app/services/products.py`, with behavior covered in `backend/tests/test_products_api.py`.

- `POST /api/v1/products` accepts `ProductCreate`, returns `ProductResponse` with HTTP 201, and is owner-only. SKU/name/unit are required, prices are nonnegative Decimal values with up to 12 digits and 2 decimal places, and reorder level/safety stock/lead time are nonnegative integers. Description/category may be null and `is_active` defaults true.
- `PATCH /api/v1/products/{product_id}` accepts a nonempty partial `ProductUpdate` and returns `ProductResponse`. Only description/category accept explicit null; all other supplied fields must be non-null. Duplicate SKU and a unit change locked by any balance row or movement return 409. Missing product returns 404 and schema errors return 422.
- `DELETE /api/v1/products/{product_id}` is owner-only soft deactivation and returns `ProductResponse`; it sets `is_active` false without removing product or history. Reactivation is a PATCH containing only `is_active: true`.
- Mutations use the existing credentialed `apiRequest`; frontend role gating is only a usability layer and does not replace API authorization.

## Implementation review

The catalogue exposes Add product only for owners. Details exposes Edit and activity controls only for owners. Staff remain read-only; the protected owner routes redirect staff. The create form sends all create fields. The edit form diffs normalized values against the loaded product and sends only changed fields; blank description/category become null. It includes the unit-history warning and sends an attempted unit value so the backend's lock error is not hidden. Duplicate-SKU, unit-lock, 422, missing-product, and session-expiry feedback is explicit. Deactivation requires confirmation; successful mutations update the displayed details state and status, while returning to the catalogue reloads its page. Prices stay as strings and are never used for floating-point arithmetic.

## Verification

- `node_modules/.bin/vitest.cmd run --configLoader runner`: exit 0; 54 passed across 3 files.
- `npm.cmd run lint`: exit 0; no Oxlint diagnostics.
- `node_modules/.bin/vite.cmd build --configLoader runner`: exit 0; 55 modules transformed.

The tests mock API responses and authentication. The config-loader workaround is required in the restricted execution environment because default esbuild config loading cannot read the parent directory. No backend tests, application database, migrations, or dependency installation were used.

## Findings and remaining boundaries

No Phase 3 contract mismatch was found. Backend validation remains authoritative. UI integer fields are constrained to JavaScript safe integers to avoid lossy JSON number encoding; backend Pydantic accepts unbounded Python integers, while persistent SQLite integer storage has practical signed bounds. Reorder and safety thresholds have no current balance/movement calculation in the UI. Product administration ends here: receiving, issuing, adjustments, and other stock-changing workflows are not implemented. No release is claimed.
