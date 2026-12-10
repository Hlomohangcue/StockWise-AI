# Understand — architecture and codebase review

**Stage status: PARTIALLY VERIFIED**

## Objective

Establish the product problem, intended users, requirements, technical boundaries, and relevant existing code before planning implementation.

## Available evidence

- `docs/PRD.md` is part of the initial repository commit `bd5cf85263ea766cc903df17757b633b2447075d` (2026-11-15 16:31:48 +02:00). It records the product overview, target users, FR-01 through FR-08, acceptance criteria, exclusions, and an initial four-week plan.
- `AGENTS.md` is in the same initial commit. It directs Codex to treat the PRD as product source of truth, inspect before implementing, separate business logic from routes, validate inputs, preserve movement traceability, and report test outcomes accurately.
- The current working tree contains `docs/ARCHITECTURE.md`, `docs/AUTHENTICATION.md`, `docs/BUSINESS_RULES.md`, `docs/DATABASE.md`, and `docs/API_SPECIFICATION.md`. These provide more specific architecture, auth, data, and policy detail, but were untracked in the repository snapshot reviewed for the evidence audit.

## Work evidenced

The repository has a written product scope and technical baseline. Requirements identify the owner/staff roles and the sales-history workflow. Later local documentation distinguishes implemented behavior from approved target behavior. The November 30 sales audit also documents a codebase review, but its findings are recorded separately in the Review stage and were supplied by the project owner.

## Verification status

**PARTIALLY VERIFIED.** The committed PRD and instructions are verifiable repository artifacts. At the November 30 snapshot reviewed, the expanded local documentation was available but not committed; Commit 2 subsequently committed the eight product-documentation files listed in the Document stage. No dated record of the earliest problem discovery or requirement conversations was found in the repository.

## Outstanding evidence

- Recover original Nov 13–14 ideation/specification conversations or dated notes if they are to be cited.
- Recover workshop attendance evidence for Nov 15 if required by the challenge.
- Preserve prompt exports with their original timestamps and source; do not recreate prompts from memory.
- Establish whether the stated Nov 16 date refers to GitHub repository creation, project handoff, or another event. The first Git commit is dated Nov 15 and does not answer that question.

## 2026-12-08 follow-up: inventory API and frontend Phase 1

Read-only inspection for Frontend MVP Milestone 2 confirmed the implemented product list/detail and inventory balance contracts in `backend/app/api/v1/products.py`, `backend/app/api/v1/inventory.py`, and their Pydantic schemas. Product listing supports page, page size, and `is_active` only; current stock is obtained separately per product, and a product without a balance row returns zero. Product and inventory reads allow owner and staff; mutations are owner-only. The frontend now uses the verified list and balance contracts for the catalogue. Search, stock-level filters, tracking/dashboard metrics, physical-count semantics, and stock mutation UI remain outside this phase.

### Phase 2 movement-history contract verification (2026-12-08)

The product movement route is `GET /api/v1/inventory/{product_id}/movements`; `page` defaults to 1 and must be at least 1, while `page_size` defaults to 20 and is limited to 1–100. The response uses the items/total/page/page_size/total_pages/has_next/has_previous envelope. Each item exposes id, product_id, movement_type, quantity, quantity_before, quantity_after, nullable reason/reference, and created_at. `services/inventory.py::list_movements` orders by `created_at DESC, id DESC`; `test_inventory_api.py::test_movement_history_is_newest_first_filterable_and_paginated` verifies ordering and pagination. `test_staff_can_read_all_inventory_routes` verifies staff access to product movement history. Phase 2 uses these exact fields and does not add client-side sorting or mutation access.

### Phase 3 product administration contract verification (2026-12-08)

`backend/app/api/v1/products.py` confirms owner-only `POST /api/v1/products` (201), `PATCH /api/v1/products/{product_id}`, and soft-deactivation `DELETE /api/v1/products/{product_id}`; each returns `ProductResponse`. `ProductCreate` requires nonempty SKU/name/unit, nonnegative decimal prices (12 digits, 2 decimal places), and nonnegative integer reorder/safety/lead-time values; description and category are nullable and `is_active` defaults true. `ProductUpdate` is partial, disallows an empty body and null for every field except description/category, and forbids extra fields. `services/products.py::update_product` changes only supplied fields; any actual unit change is rejected with 409 if a balance row or movement exists. Duplicate SKU is 409; missing records are 404; request validation is 422. `deactivate_product` sets `is_active=False` and leaves the product record/history intact. The existing product API tests exercise these outcomes. Phase 3 frontend changes use only these three verified routes and keep authorization enforced by the API.

### Phase 4 stock-operation contract verification (2026-12-08)

`backend/app/api/v1/inventory.py` exposes owner-only `POST /api/v1/inventory/receive`, `/issue`, and `/adjustments` through `require_owner_mutation_principal`. Receive/issue use `StockMovementRequest`: required positive product_id and Decimal quantity (`max_digits=14`, `decimal_places=3`), nullable optional reason (max 500) and reference (max 200); success is HTTP 201. Adjustment uses `StockAdjustmentRequest`: product_id, nonnegative `target_quantity` with the same Decimal precision, required nonempty reason (max 500), and optional reference (max 200). It returns 201 with a movement when changed, or 200 with `movement: null` when unchanged. All responses use `{balance, movement}`, with balance product_id/SKU/name/unit/quantity_on_hand and movement id/product_id/type/quantity/before/after/reason/reference/created_at. The frontend API parser preserves decimal JSON number lexemes as strings.

`services/inventory.py::_validate_quantity` also rejects more than three fractional digits and quantities at or above 100,000,000,000. `issue_stock_in_transaction` prevents over-issue; the route maps insufficient-stock and concurrent/busy conflicts to the same HTTP 409 detail, so the frontend cannot distinguish those causes from response status alone. The route passes authenticated owner id to services; request schemas forbid extra actor fields. Existing API tests verify staff/origin rejection, server-derived actor binding, no-negative-stock behavior, adjustment zero/no-op semantics, and validation. Operations also work for inactive but existing products per route descriptions.

### Phase 5 reliability review (2026-12-08)

Reinspection confirmed that `ProductDetailsPage.jsx` shared balance state among initial load, manual refresh, and post-operation refresh without ordering protection. It now increments a request generation for each balance read, guards success/error/loading state updates by the latest generation, invalidates earlier reads before installing a confirmed operation balance, and invalidates pending generations during effect cleanup/unmount. The shared `apiRequest` client now recognizes the three stock-operation POSTs through an explicit opt-in flag; fetch/network failures, unreadable or empty successful bodies, and invalid JSON from successful stock responses produce `ApiError(kind='uncertain')` while preserving an HTTP status when one exists. Other product and GET calls do not opt in. The backend still lacks idempotency keys and combines insufficient-stock and busy-update causes into HTTP 409; frontend reconciliation reduces accidental duplicate submissions but cannot establish server-side exactly-once processing.

### Phase 6 route-persistent reconciliation review (2026-12-08)

The Phase 5 per-panel outcome flag was confirmed not to survive a product-details route unmount. Phase 6 places per-product unresolved-operation state in `UncertainStockOperationProvider`, mounted above `Routes`. Reconciliation is provider-owned and uses a unique attempt/version token per product; `Promise.allSettled` waits for both balance and movement-history reads before either clearing the guard or allowing a retry. Failure keeps the product locked with a retryable message, and stale attempts cannot clear a newer unresolved version. Successful responses are retained as per-product snapshots and applied to the detail view, including when navigation occurs during reconciliation. The guard survives SPA route changes in the current app session; it is in-memory and does not survive a full reload. No backend or idempotency behavior changed.

### Phase 7 session-scoped persistence review (2026-12-08)

Phase 7 adds a synchronous provider initialization read of a versioned `sessionStorage` key containing only an array of unresolved product ID strings. This restores guards before application routes (and therefore owner stock controls) render. Successful paired reconciliation removes only that product ID after verifying the current attempt token; failures retain the persisted ID. Invalid data or storage read failure globally disables stock operations for the current session because the set of unresolved products cannot be known safely. A failed write after an uncertain operation keeps that product locked in provider memory and reports the persistence limitation. No credentials, tokens, balances, movements, reasons, or references are persisted. Persistence is tab-session scoped, not durable across a new session.

### Phase 10 cross-tab coordination review (2026-12-08)

Phase 10 uses origin-wide `localStorage` operation markers and Web Locks. An exclusive per-product lock is acquired for stock-operation submission and acquired separately for reconciliation; it is not held continuously across both phases. The persistent marker protects unresolved state between them and prevents casual resubmission. A separate short-lived shared-state lock serializes the JSON read-modify-write store across product IDs; product locks remain independent while network POSTs run. `storage` events prompt open tabs to update their view, while each submit rereads the authoritative marker after acquiring a lock. Phase 7 `sessionStorage` IDs are imported under locks. Markers contain only product ID, operation ID, and status. The accepted crash window remains: another tab may reconcile and clear a marker before an in-flight original POST commits, so a duplicate operation can still occur; this does not guarantee exactly-once execution. Web Locks is widely available in current major browsers, but requires a secure context; unsupported APIs/storage fail closed. See MDN's [Navigator.locks documentation](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/locks).

### Phase 8 form-validation accessibility review (2026-12-08)

Product create/edit forms and the stock-operation form now maintain field-keyed errors, render each message adjacent to its input, associate error IDs with `aria-describedby`, and set `aria-invalid` only for fields with an active error. Submission focuses the first invalid control. Backend 422 detail prefixes are parsed into known fields; unmapped details stay in a general alert. Stock selection is product-route context rather than an editable product selector, so there is no product selection control to validate in the operation panel. Field state is independent from the app-level Phase 7 guard; uncertain outcomes still disable controls pending persisted reconciliation.
