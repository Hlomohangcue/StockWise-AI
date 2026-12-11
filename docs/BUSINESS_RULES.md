# StockWise AI Business Rules

**Status:** approved target rules. Existing capabilities are identified separately; planned rules are not yet implemented. Product scope is in [PRD](PRD.md), schema proposals in [DATABASE](DATABASE.md), and wire contracts in [API](API_SPECIFICATION.md).

## Roles and access

Only `owner` and `staff` roles exist. Owner administers one business installation. All changes to products, inventory, sales, tracking, staff, and purchasing decisions are owner-only. Staff can read products, balances, movement history, line-level sales history, dashboard, reorder results, AI explanations, and permitted reports. Backend authorization is mandatory.

Only the current owner may transfer installation ownership, and only to an active staff account that has completed any required temporary-password change. The owner must reauthenticate with their current password. In one transaction, the former owner becomes staff, the target becomes the sole owner, all sessions for both accounts are revoked, and an immutable transfer record is written. The current session cookie is cleared after success. No public owner recovery or self-service reset flow is provided.

## Products

SKU is unique within this single-business database. Category remains optional free text. Product creation does not activate tracking. Missing lead time or safety stock differs from zero: explicit zero is valid; missing configuration makes a reorder result non-actionable. Lead time is an integer number of calendar days, including weekends and holidays.

Once a product has any inventory balance row, including a zero-quantity row, or any stock movement history, ordinary product edits must not change its unit of measure. Submitting the same unit value and changing unrelated fields remain allowed. A prohibited unit change returns HTTP 409, including when combined with other edits; the request is atomic. No unit conversion or ordinary-edit override is permitted.

## Inventory movements and physical counts

- Owner-only receive, manual issue, physical count, and adjustment.
- Normal issue cannot make stock negative.
- Every new change writes a movement with actor, UTC timestamp, product, movement type, quantity, before/after values, and appropriate reason/reference.
- Movements are append-only; correction is a new movement, not an edit.
- Preserve the existing `BEGIN IMMEDIATE` transaction behavior.
- A physical count records counted quantity. Difference = counted quantity - current system balance. Record prior balance, count, signed difference, owner actor, timestamp, code, and optional note.
- Approved adjustment reason codes: `physical_count`, `damaged`, `lost`, `found`, `other`.
- A negative adjustment cannot produce a negative balance.

## Sales, idempotency, and money

The initial currency is the Lesotho loti (LSL).

- Owner records sales; staff reads sale headers and line-level details.
- Every new sale records the authenticated owner who created it. Its generated ISSUE movement records the same actor. Sale creation and inventory deduction are atomic.
- Original sales/items are never silently edited or deleted. No external POS integration.
- New sales containing inactive products are rejected; deactivating a product does not hide or alter its historical sales.
- Sales are recorded as transactions when submitted; backdated sales are allowed subject to timestamp validation.
- Supplied sale timestamps must be timezone-aware and are stored in UTC. Timestamps exactly five minutes ahead of server time are accepted; reject timestamps further ahead.
- Sales are not scheduled for future execution. An accepted timestamp does not defer the transaction: StockWise does not queue sales, run scheduled sales in the background, or make automatic future inventory deductions.
- Each sale request has a unique idempotency key. Same key and same canonical payload returns the original sale; same key with a different payload is a conflict; a genuinely new sale requires a new key.
- Idempotency keys are ASCII strings of 16–128 letters, digits, underscores, or hyphens. The key is scoped to the authenticated owner actor. A replay returns HTTP 200 and does not create movements or change inventory; a payload conflict returns HTTP 409.
- Use Python `Decimal` for monetary calculations; do not use binary floating-point money calculations. Persist monetary values as integer minor units and expose currency amounts as decimal values with two decimal places at API boundaries. Use `ROUND_HALF_UP` where rounding is required.
- Proposed implementation rule pending confirmation: round each sale line total to two decimal places using `ROUND_HALF_UP`, then sum the rounded lines. This rounding order is not an approved business decision.
- Apply the same money policy to sales and compensating transactions.

### Frontend sales workflow

The owner-facing sale form requires an explicitly entered actual unit price and a review/confirmation action; it does not substitute the catalogue price. The form omits `sold_at`, so the backend assigns server UTC, and the UI formats returned timestamps for `Africa/Maseru`. Totals come from the server response; the frontend does not calculate an authoritative total or send actor IDs. An uncertain submission is saved with its exact request payload and idempotency key and can only be replayed by an explicit action from the original user while that user is authorized as owner. A different owner cannot replay, clear, or take over the marker because idempotency is actor-scoped. After ownership transfer, restoring the original user's owner role through the existing audited process may permit same-actor replay, but this may not be possible and does not guarantee every in-flight request has settled. If restoration is unavailable or the outcome remains uncertain, preserve the marker and escalate; do not clear it or submit a replacement sale. No automatic POST retry is permitted. Browser coordination is not an exactly-once guarantee; backend idempotency is authoritative.

## Current implementation gaps

The implemented product, inventory, and sales routes enforce the approved owner/staff authorization policy. Product unit changes are rejected after any balance row or movement history exists; the service checks row existence and a SQLite trigger is the final database guard. Same-unit submissions and unrelated edits remain available. A trigger conflict returns HTTP 409. Inactive products are rejected in new sales with HTTP 409, historical sales remain readable, and sale creation with inventory deduction is atomic. Each new sale and its generated ISSUE movement persist the same authenticated owner actor. Manual RECEIVE, ISSUE, and ADJUSTMENT movements persist the authenticated owner's actor ID; client actor IDs are not accepted. Migration `0006_sale_actor_attribution` preserves historical records with NULL actor values and does not infer attribution. Migration `0008_inventory_movement_actor_required`, after `0007_product_unit_immutability`, adds a SQLite `BEFORE INSERT` trigger that rejects new stock movements without an actor while preserving existing NULL rows. Application services validate actors before writing, and the database trigger protects direct inserts. Sale timestamps must be timezone-aware when supplied, are stored in UTC, allow backdating, and permit values exactly five minutes ahead while rejecting anything further ahead with HTTP 422; omitted values use server UTC. Sale idempotency is implemented through migrations `0011_sale_idempotency` and `0012_sale_idempotency_validation`, using actor-scoped keys and canonical payload fingerprints. Remaining inventory/sales-integrity gaps are implementation of the full physical-count fields and approved reason-code semantics.

## Returns, cancellations, and corrections

- Returns are separate immutable records linked to the original sale and specific sale item. Partial and full returns are supported. A return records quantity, owner actor, UTC timestamp, reason, original reference, and a corresponding stock-in movement. It cannot exceed the unreturned quantity.
- A completed-sale cancellation preserves the sale and writes a linked cancellation record plus compensating movement(s), actor, time, and reason.
- Completed-sale correction uses reversal-and-replacement. Preserve and link the original, reversal, and replacement; perform related inventory and sale records atomically. Do not reverse more than the remaining unreturned/unreversed quantity.
- Movement relationships use explicit FKs/relations, not free-text reference as the source of truth.
- Reorder demand counts completed replacement sales and subtracts return/cancellation/reversal quantities exactly once. Stock movements themselves are not sales demand.
- A pre-completion cancellation has no finalized sale, stock deduction, or reorder demand. An operational cancellation record is optional and not a required MVP behavior.

The exact table design is proposed in [DATABASE](DATABASE.md); route contracts are proposed in [API](API_SPECIFICATION.md).

## Tracking and reorder recommendations

Tracking starts only when an owner explicitly activates it. Record server-generated UTC timestamp and actor; activation is idempotent and never resets the original date. Product creation, first movement, and first sale do not activate tracking. A product is eligible for actionable dashboard stock counts and reorder recommendations only when it is currently active (`is_active=true`) and tracking has been explicitly activated. Inactive or not-yet-tracked products are diagnostic-only; they never contribute to actionable low-stock, out-of-stock, or reorder-attention counts and never receive actionable reorder recommendations. They may be shown separately with verified balances and history. Deactivating a product removes it from actionable metrics; reactivating it does not reset its established tracking start date.

For one UTC `as_of`:

```text
window_start = max(as_of - 30 days, tracking_started_at)
window = [window_start, as_of)
ADD = recorded units / actual covered elapsed days
calculated ROP = ADD * lead_time_days + safety_stock
effective ROP = max(configured reorder_level, calculated ROP)
target stock = effective ROP + ADD * 14 days
suggested quantity = max(0, target stock - on_hand)
```

Additional coverage is fixed at 14 days for MVP; owner-configurable coverage is post-MVP. Minimum history is 14 elapsed days. Exclude future sales and sales created before activation, even if `sold_at` is in the window. Use Decimal throughout and round only the final suggested quantity upward to 0.001. Missing balance is zero. Missing lead time/safety stock and insufficient history are non-actionable. Zero observed sales after sufficient history is reported as no recorded sales, not proof of zero future demand. Inactive products are diagnostic-only. Reorder is deterministic, read-only, and uses one database snapshot and `as_of`.

## Dashboard

Show active product count, actionable stock-status counts and reorder attention for active tracked products, recent movements, and in-app alerts. Keep product counts separate from quantity totals. Group actionable stock quantity totals **by unit of measure**; never sum quantities across heterogeneous units. Any diagnostic information about inactive or not-yet-tracked products, including optional quantity totals, must be presented separately and labeled diagnostic rather than actionable.

For a product with an available effective reorder point, use these mutually exclusive stock classifications:

| Status | Condition |
|---|---|
| `out_of_stock` | `on_hand == 0` |
| `low_stock` | `on_hand > 0` and `on_hand <= effective_reorder_point` |
| `healthy` | `on_hand > effective_reorder_point` |

Zero is out of stock, not low stock. A positive balance exactly equal to the effective reorder point is low stock. A balance above it is healthy. Negative inventory is invalid under the inventory rules; treat it as a data-integrity error and never classify it as a normal status.

The effective reorder point is `max(configured reorder level, calculated reorder point)` and follows the approved reorder rules above. If missing lead time/safety stock or insufficient tracking history makes the calculation unavailable, do not substitute zero. Keep the reorder result non-actionable and distinguish it from stock classification: zero on-hand can still be classified as out of stock, while positive on-hand has no low/healthy classification until an effective reorder point is available. This unavailable-calculation state is not a new stock status. External notifications are deferred.

## AI decision support

AI explains verified structured results, trends, attention items, missing data, and purchasing context. It cannot calculate/override reorder values, mutate data, create/edit sales, approve purchasing, order, pay, or invent facts. If the provider fails or returns invalid output, use a deterministic explanation. Core functionality remains available.

## Purchasing

Lifecycle: Draft -> Pending approval -> Approved or Rejected. Only owner approves/rejects. Preserve rejected versions; revisions create new versions. Record actor and UTC time. Capture a versioned inventory/reorder snapshot, compare it before approval, show changed products/stock/reorder values, and require refresh/revision if stale. Never silently change or approve stale data. Approval does not change stock or create supplier orders/payments. Exact snapshot fields remain a technical design proposal.

## CSV

Product import workflow is Preview -> Validate -> Confirm -> Atomic commit. Validate file structure, required fields, data types, and product rules. Show valid/invalid rows; any invalid row blocks the entire import. Explicit confirmation is required; all rows commit together. Duplicate SKU conflicts within the file or against existing products are errors; do not overwrite. Export products, inventory, and reorder reports. Inventory import is excluded from MVP.

## Open implementation details

- **SKU normalization in CSV:** preserve the current product API's whitespace trimming and database uniqueness behavior unless a case-insensitive SKU rule is separately approved. Duplicate rows must never silently overwrite.
- **Compensation model:** business behavior is approved; table names, exact FK placement, and request payloads remain technical proposals in `DATABASE.md` and `API_SPECIFICATION.md`.
- **Purchasing snapshot:** version/fingerprint behavior is approved; exact field list is a proposal. Preserve the distinction in those documents.
