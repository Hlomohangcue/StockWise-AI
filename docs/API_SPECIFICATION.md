# API Specification

**Status:** implemented product, inventory, and sales routes require authentication and enforce owner/staff permissions. New sales reject inactive products with HTTP 409; existing sales remain readable after product deactivation. Routes and payloads marked proposed below are not implemented. Prefix: `/api/v1`.

## Conventions

- JSON APIs; Pydantic validates requests/responses.
- The initial currency is the Lesotho loti (LSL). Currency is represented at API boundaries as decimal values with two decimal places; database persistence uses integer minor units.
- Inventory quantities use decimal values to three places.
- Authentication uses the session cookie; mutation requests require CSRF and valid Origin protections.
- Client-supplied actor IDs are not accepted. Each new sale and its generated ISSUE movement persist the same authenticated owner actor. Manual RECEIVE, ISSUE, and ADJUSTMENT operations persist the authenticated owner actor. Legacy records retain NULL actors without inference. New movement inserts require a non-NULL actor in both the service and SQLite trigger.
- Pagination defaults to `page=1`, `page_size=20`, maximum `100` for existing collection APIs.
- Statuses: 401 unauthenticated, 403 forbidden, 404 missing resource, 409 implemented business conflicts (including inactive-product sales) and proposed idempotency/stale conflicts, 422 validation failure, and safe generic 500 without SQL details.
- Existing FastAPI errors use a `detail` field. Keeping that response envelope is the compatibility proposal; exact error codes/body schema are not implemented or frozen.
- Existing busy/locked inventory writes return a safe 409. The application does not automatically retry writes.

## Implemented product, inventory, and sales routes

| Method/path | Current purpose | Access |
|---|---|---|
| `POST /api/v1/products` | Create product | Authenticated owner only; trusted-Origin mutation protection |
| `GET /api/v1/products` | List/filter/paginate products | Authenticated owner and staff |
| `GET /api/v1/products/{product_id}` | Retrieve product | Authenticated owner and staff |
| `PATCH /api/v1/products/{product_id}` | Update product; changing unit after a balance row or movement history exists returns 409 | Authenticated owner only; trusted-Origin mutation protection |
| `DELETE /api/v1/products/{product_id}` | Soft-deactivate product | Authenticated owner only; trusted-Origin mutation protection |
| `POST /api/v1/inventory/receive` | Receive stock | Authenticated owner only; trusted-Origin mutation protection |
| `POST /api/v1/inventory/issue` | Manual issue | Authenticated owner only; trusted-Origin mutation protection |
| `POST /api/v1/inventory/adjustments` | Set target balance/create adjustment | Authenticated owner only; trusted-Origin mutation protection |
| `GET /api/v1/inventory/{product_id}/balance` | Read balance | Authenticated owner and staff |
| `GET /api/v1/inventory/movements` | List/filter movements | Authenticated owner and staff |
| `GET /api/v1/inventory/{product_id}/movements` | Product movement history | Authenticated owner and staff |
| `POST /api/v1/sales` | Record multi-line sale; inactive products return 409; timestamps more than five minutes ahead return 422 | Authenticated owner only; requires `Idempotency-Key` |
| `GET /api/v1/sales` | Filter/page sales history | Authenticated owner and staff (line-level) |
| `GET /api/v1/sales/{sale_id}` | Sale detail and lines | Authenticated owner and staff |
| `GET /health` | Health response | Public |

Protected reads reject anonymous requests. Mutations reject anonymous and staff requests and apply shared trusted-Origin and cross-site checks. Sales creation validates timezone-aware timestamps, stores UTC values, permits backdating, uses server UTC when `sold_at` is omitted, and accepts timestamps through exactly five minutes ahead of server time. A timestamp further ahead returns HTTP 422 with `detail: "Sale timestamps cannot be more than five minutes in the future."` A sale is recorded and its inventory deduction is performed in the create request; the accepted timestamp does not schedule or defer execution. Future sale scheduling, background execution, and automatic future inventory deductions are not supported.

The product update service checks for balance and movement rows before a real unit change; SQLite trigger `trg_products_unit_immutable_after_inventory_history` provides the final guard for direct SQL and concurrent writes. The same-unit value remains valid and unrelated fields can still be edited when locked. A forbidden change, including a combined PATCH, returns 409 with `detail: "Product unit cannot be changed after inventory history exists."` The migration is `0007_product_unit_immutability`, after `0006_sale_actor_attribution`. Migration `0008_inventory_movement_actor_required` follows 0007 and installs `trg_stock_movements_require_actor_before_insert`; it rejects a new movement with a NULL actor and does not rewrite historical rows. Manual inventory operations pass the authenticated owner ID to the service, which validates it before writing. A matching trigger failure is translated to a safe HTTP 409; raw SQLite errors are not exposed. The existing inventory response contract is unchanged and does not accept or return a client-supplied actor ID. Other approved requirements still outstanding are full physical-count fields and reason-code semantics and sale idempotency. Sale and generated ISSUE actor matching is implemented. The current adjustment route accepts a target quantity and free-text reason; it does not implement the proposed physical-count payload below.

Existing product, inventory, and sale response contracts should be preserved where compatible. The current adjustment payload still uses a free-text reason; implementing the approved reason code, physical-count fields, and optional note remains outstanding. Product schemas must support missing lead/safety configuration distinctly from zero.

### Proposed mutation payloads

- Product create/update: current product fields; `safety_stock` and `lead_time_days` may be null to represent missing configuration, while zero remains valid. Responses preserve null.
- Physical count: `product_id`, `counted_quantity`, `reason_code`, optional `note`; response includes prior quantity, counted quantity, signed difference, resulting balance, movement ID, authenticated actor, and UTC timestamp.
- Sale create: `items[]` containing `product_id`, `quantity`, and actual `unit_price`; optional timezone-aware `sold_at` and reference. The `Idempotency-Key` header is required for every new sale request. Keys contain 16–128 ASCII letters, digits, underscores, or hyphens. Keys are unique within the authenticated actor scope. Matching replay returns HTTP 200 and the original sale response without inventory or movement changes; a matching key with a different canonical payload returns HTTP 409. Missing or malformed keys return HTTP 422. The canonical fingerprint includes normalized UTC `sold_at` when supplied, `reference`, and sorted item tuples of product ID, integer thousandths, and integer cents. Omitted `sold_at` is canonicalized as null; duplicate item lines remain a multiset. Response includes sale ID/time, integer-cent-backed totals serialized as decimal values, product snapshots, item/movement IDs, and the authenticated owner actor. Legacy actors and idempotency fields remain NULL and are not inferred.
- Return: original sale item IDs and returned quantities, reason, and optional reference. Response includes linked return record and stock-in movement(s).
- Completed cancellation: reason and optional note; response links the original sale and compensating movement(s).
- Correction: original sale, reason, and replacement sale lines; response links original, reversal, replacement, and all movements. Exact line selection/quantity form must match the approved compensation schema.
- Tracking activation: no client timestamp or actor; response contains product ID, stable `tracking_started_at`, and activating actor ID.
- Reorder response: `as_of`, covered window/days, recorded units, ADD, lead/safety/reorder inputs, calculated/effective ROP, target, on-hand, suggested quantity, status/reason codes, `actionable`, and activity/tracking indicators. Missing configuration remains explicit.
- Dashboard response (proposed representation of approved product behavior): separate `actionable` and optional `diagnostics` sections. `actionable` contains product counts and status counts for currently active, explicitly tracked products, `reorder_attention_count`, `non_actionable_reorder_count`, and `stock_quantity_totals` grouped by unit, for example `[{"unit":"bottle","quantity":"100.000"},{"unit":"kg","quantity":"50.000"}]`. `diagnostics` may contain separate counts/product summaries and separately grouped quantity totals for inactive or not-yet-tracked products; these values must be labeled diagnostic and never included in actionable counts. Counts are product counts, not quantity totals. Quantities with different units are never added together.
- Purchase draft: selected product IDs/quantities and source calculation version; response stores draft version, item snapshot, status, and snapshot timestamp. Approve/reject responses include decision actor/time. A stale comparison returns 409 with changed item fields and requires refresh/revision.
- CSV preview response: import token or equivalent bounded preview reference, per-row validation state/errors, and aggregate valid/invalid counts. Confirm references that preview and commits all rows atomically; exact token mechanism is a technical choice.

These are proposed contracts, not implemented schemas. Use LSL currency decimal values at the API boundary; database values remain integer minor units.

## Authentication routes and proposed staff routes

| Method/path | Purpose | Access |
|---|---|---|
| `POST /api/v1/auth/login` | Authenticate and set HttpOnly session cookie | Implemented; public, rate-limited, exact trusted Origin required |
| `POST /api/v1/auth/logout` | Revoke current cookie session and clear cookie | Implemented; idempotent, exact trusted Origin required |
| `GET /api/v1/auth/me` | Validate session and return current principal without secrets | Implemented; authenticated by session cookie |
| `POST /api/v1/auth/password` | Staff changes their own password; revoke all sessions | Implemented; current password, confirmation, and trusted Origin required; clears cookie |
| `GET /api/v1/users` | Paginated staff list | Implemented; owner principal |
| `POST /api/v1/users` | Create staff with initial/temporary credential | Implemented; owner principal and trusted Origin; server assigns `staff` role |
| `GET /api/v1/users/{user_id}` | Staff account details | Implemented; owner principal; owner records excluded |
| `PATCH /api/v1/users/{user_id}/status` | Deactivate/reactivate existing staff; no role assignment | Implemented; owner principal and trusted Origin; deactivation revokes sessions |
| `POST /api/v1/users/transfer-ownership` | Transfer installation ownership to eligible staff | Implemented; current owner, trusted Origin, and current-password reauthentication; demotes former owner, revokes both accounts' sessions, and records the transfer |

Owner bootstrap and recovery are controlled operator procedures, not public endpoints. Exact paths are proposed.

### Authentication payload/response fields

- Login request: `email`, `password`; success sets the HttpOnly session cookie and returns `user_id`, normalized `email`, and `role`. Never return token/hash. Invalid authentication request errors are redacted so submitted credentials are not echoed.
- Current-user response: `user_id`, `email`, and `role`; no token or hash is returned.
- Staff create request: `email`, `initial_password`, and optional `must_change_password` (defaults true); response contains safe account fields and timestamps only. The owner role cannot be selected by the client. Deactivate/reactivate changes `is_active`; deactivation revokes active sessions, while reactivation does not restore them.
- Staff password change request: `current_password`, `new_password`, and `confirmation`; no user ID or role fields are accepted. Success clears `must_change_password`, revokes every account session including the current one, clears its cookie, and requires login again.
- Ownership transfer request: `target_user_id` and the current owner's `current_password`; extra fields are rejected. The target must be an active staff account with `must_change_password=false`. Success atomically demotes the current owner to staff, promotes the target, revokes sessions for both accounts, stores an immutable audit record, and clears the current cookie. Attempts are limited to five per owner and thirty per peer in a rolling 15-minute window using the shared SQLite database; excess attempts return 429 with `Retry-After`.
- A `must_change_password` principal is rejected by the normal authentication dependency until changing the password. Implemented product, inventory, and sales routes use that dependency or its owner-mutation counterpart, so temporary-password accounts cannot access them.

## Proposed tracking and sales compensation routes

| Method/path | Purpose | Access and behavior |
|---|---|---|
| `POST /api/v1/products/{product_id}/tracking/activate` | Set stable tracking start | Owner; idempotent; UTC server time; no stock/movement mutation. |
| `POST /api/v1/sales` | Record sale | Owner; `Idempotency-Key` required. Matching replay returns original sale; mismatch returns 409. |
| `POST /api/v1/sales/{sale_id}/returns` | Full/partial return | Owner; linked items, bounded remaining quantity, stock-in movement, atomic. |
| `POST /api/v1/sales/{sale_id}/cancellations` | Cancel completed sale | Owner; preserve original and reverse remaining inventory effect atomically. |
| `POST /api/v1/sales/{sale_id}/corrections` | Reversal and replacement | Owner; linked records and movements in one transaction. |

Return/correction payloads must identify original sale items and quantities, reason, and any replacement sale lines. Client actor/time values are rejected or ignored; server supplies them. Exact schemas are proposals and must align with `DATABASE.md`.

## Proposed dashboard, reorder, AI, and purchasing routes

| Method/path | Purpose | Access |
|---|---|---|
| `GET /api/v1/dashboard` | Actionable metrics for active tracked products, separately labeled inactive/not-yet-tracked diagnostics, per-unit quantity totals, alerts, recent movements | Owner, staff |
| `GET /api/v1/reorder-recommendations` | Page/filter diagnostics and actionable recommendations | Owner, staff; read-only |
| `GET /api/v1/reorder-recommendations/{product_id}` | Product detail calculation | Owner, staff; read-only |
| `POST /api/v1/assistant/questions` | Explain verified results | Owner, staff; no business writes |
| `POST /api/v1/purchase-recommendations` | Create draft snapshot/version | Owner |
| `GET /api/v1/purchase-recommendations` and `/{id}` | List/detail recommendations | Owner; staff read scope to confirm if relevant |
| `PATCH /api/v1/purchase-recommendations/{id}` | Edit draft/revision | Owner; draft only |
| `POST /api/v1/purchase-recommendations/{id}/submit` | Move draft to pending | Owner |
| `POST /api/v1/purchase-recommendations/{id}/approve` | Approve current non-stale version | Owner; stale data returns 409 |
| `POST /api/v1/purchase-recommendations/{id}/reject` | Reject and record reason | Owner |

Exact purchasing routes and staff visibility are proposals. Approval never creates stock, an external supplier order, or payment.

Only currently active products with explicit tracking activation contribute to actionable low-stock, out-of-stock, healthy-stock, or reorder-attention counts. Inactive or not-yet-tracked products are excluded from actionable metrics and recommendations; optional diagnostic summaries are separate and labeled non-actionable. Product creation, first movement, and first sale do not activate tracking. For eligible active tracked products, stock status follows the approved mutually exclusive definitions in `BUSINESS_RULES.md`: zero on-hand is out of stock; positive on-hand at or below the effective reorder point is low stock; greater than the effective reorder point is healthy. A zero balance remains out of stock even if reorder calculation is unavailable. For positive balances where missing configuration or insufficient tracking history prevents calculating an effective reorder point, do not substitute zero or count the product as low/healthy; expose its non-actionable reorder calculation separately. Negative on-hand is a data-integrity failure, not a response status. The response fields above are a proposed wire representation, not an implemented endpoint or frozen schema.

## Proposed CSV and report routes

| Method/path | Purpose | Access |
|---|---|---|
| `POST /api/v1/products/import/preview` | Parse/validate CSV and return row results | Owner |
| `POST /api/v1/products/import/confirm` | Commit previously validated import atomically | Owner; explicit confirmation; any invalid row blocks all |
| `GET /api/v1/exports/products.csv` | Product export | Owner, staff |
| `GET /api/v1/exports/inventory.csv` | Inventory export | Owner, staff |
| `GET /api/v1/reports/reorder.csv` | Reorder report | Owner, staff |

Duplicate SKUs inside the file or against existing products are row errors; never silently overwrite. Trim surrounding whitespace consistently with existing product request schemas. Case-insensitive SKU matching is not approved; retain current database uniqueness semantics unless separately decided. Inventory import is not an MVP endpoint. Export access must not exceed role permissions.

## Pagination, date filters, and consistency

Use deterministic ordering with a unique tie-breaker. Sales date filters use UTC-aware values and a documented half-open interval. Reorder calculates with one UTC `as_of` and one consistent database snapshot. Mutating sale/compensation endpoints are idempotent/transactional as specified in `BUSINESS_RULES.md`.

## Unresolved/proposed contract details

- Exact route paths and field names for compensation records are proposals.
- Purchase recommendation read access for staff is not specified by the approved decisions; the proposed safe default is owner-only until a read policy is confirmed.
- Exact purchasing snapshot fields are not approved; store only data needed to explain and detect stale inputs.
- Exact dashboard response field names and representation are proposed; the stock classification behavior and grouped-unit totals are approved.
- CSV SKU case normalization is not approved. Preserve existing trim/uniqueness behavior and surface conflicts rather than overwriting.
- Error status classes are approved by this specification, but exact response body structure remains a contract decision; retain compatibility with FastAPI's current `detail` form unless changed deliberately.
