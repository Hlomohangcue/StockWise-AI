# StockWise AI Architecture

**Status:** architecture and implementation reference. The current-state column describes implemented capabilities; the target column and identified future flows describe approved work that is not yet implemented. See [MVP implementation plan](MVP_IMPLEMENTATION_PLAN.md) for the approved sequence.

## Goals and boundaries

StockWise AI helps small businesses manage products, stock, sales, and evidence-based purchasing decisions. The [PRD](PRD.md) remains the product-scope authority. This document describes system boundaries and how approved requirements fit together; [business rules](BUSINESS_RULES.md), [authentication](AUTHENTICATION.md), [database](DATABASE.md), and [API](API_SPECIFICATION.md) documents contain the normative detail for their subjects.

The initial deployment is **one business per installation**. Do not add a Business model, `business_id`, branches, or multiple stock locations. Separate installations use separate databases and deployment configuration.

## Current implementation and target

| Area | Verified current state | Approved target |
|---|---|---|
| Backend | FastAPI application with product, inventory, sales, and local authentication routers; schemas, services, SQLAlchemy models, and backend tests. | Retain this separation; add returns/corrections, tracking, reorder, dashboard, AI explanation, purchasing, and CSV services/routes. |
| Database | SQLite; products, balances, movements, sales/items, users, and sessions; working-tree Alembic revisions through `0012_sale_idempotency_validation` (revisions 0001–0012) and explicit migration safety tools. Product unit changes are guarded by service validation and a SQLite trigger once a balance row or movement exists. New sales/generated ISSUE and manual RECEIVE/ISSUE/ADJUSTMENT movements persist the authenticated owner actor; legacy values remain NULL. New movement inserts without actors are rejected by application validation and a SQLite trigger. | Continue reviewed Alembic changes for tracking, compensation, and purchasing records. |
| Security | Local owner/staff identities, controlled owner bootstrap, Argon2id login, hash-only opaque sessions, `/me`, logout, owner-managed staff lifecycle, staff password change, Origin checks, and process-local login limiting. Implemented product, inventory, and sales routes enforce owner/staff access and temporary-password restrictions. | Apply the same boundary to future business routes. Frontend controls are not a security boundary. |
| Frontend | React/Vite application with login, session restoration and logout; protected routes and role-aware navigation; paginated product catalogue with activity filters and visible-page balances; product details and read-only movement history; owner-only product administration, stock operations, and sale entry; owner/staff sales history and details. A credentialed API client preserves decimal values. Separate providers coordinate uncertain stock operations and durable same-key sales recovery. | Dashboard, reorder, procurement, analytics, and AI workflows described in the PRD and implementation plan. |
| Deployment | No Docker/Compose files were found. | Docker/Compose with persistent SQLite and one application writer. |

Treat only capabilities in the current-state column and the implemented details below as available. Target capabilities are not claims of implementation.

## Component responsibilities

- **React/Vite frontend:** login and session UX, protected routing, role-aware navigation, product/inventory forms and views, and sales history/detail with owner-only sale entry. Its credentialed API client calls the FastAPI routes and presents their responses; it does not replace server authorization or calculate stock balances or authoritative sale totals. `AuthProvider` restores the current identity through the authentication API. `UncertainStockOperationProvider` coordinates stock-operation markers; `SalesSubmissionProvider` preserves unresolved sale payloads and idempotency keys for explicit replay.
- **FastAPI routes:** HTTP validation/status mapping, authentication and role dependencies, and delegation to services.
- **Pydantic schemas:** request/response validation and conversion between API Decimal values and database integer minor units.
- **Implemented backend services:** product, inventory, and sales rules, plus local authentication and staff lifecycle. Future correction, reorder, dashboard, purchasing, CSV, and AI orchestration remain planned.
- **SQLAlchemy models/database:** constraints, relationships, session handling, and persistence. SQLite remains the MVP database.
- **Future AI explanation service:** if implemented, it will receive verified structured results and return explanations only; it will not mutate data or override deterministic calculations.

The product API supplies catalogue pagination (`page`, `page_size`) and active/inactive filtering (`is_active`). The inventory API supplies product balances and paginated movement history. Both owners and staff may read these views. Owners may create/update/deactivate products and receive, issue, or adjust stock. The product form sends create and partial-update requests; the details page presents balance and newest-first movement pages. Staff see read-only product and inventory views. Product units become immutable after a balance row or movement exists, enforced by the backend.

The frontend API client includes credentials and preserves product price and stock Decimal values as strings. It does not send movement actor IDs; the authenticated backend principal supplies the actor. Normal role and input validation is enforced by the API, independently of frontend route and control restrictions.

The sales API client reads paginated history and sale details and submits owner-confirmed sale payloads with the required `Idempotency-Key`. Both roles may read sales; only owners may create them. The form uses active products and explicit actual unit prices, omits `sold_at`, and displays server-returned totals and timestamps. An uncertain submission is persisted before POST and can only be replayed by an explicit owner action with its original payload and key. This does not constitute an exactly-once guarantee; backend idempotency remains authoritative.

## Transaction boundaries

`run_inventory_write_transaction()` in `backend/app/services/inventory.py` currently owns SQLite inventory write transactions and issues `BEGIN IMMEDIATE`. Preserve that behavior. Sales already use a transaction-scoped ISSUE operation so sale, sale items, inventory balance changes, and movements share a transaction.

The authentication lookup uses a separate short-lived SQLAlchemy session. It returns an immutable principal and closes before downstream route handling; otherwise SQLAlchemy autobegin can cause an active transaction before `BEGIN IMMEDIATE` in a later protected business route.

Currently, sale creation and its inventory deduction/movements share a transaction. Manual inventory changes use the inventory write transaction, which serializes SQLite writers and commits the balance and movement together. Returns, cancellation, and correction transaction flows are future work. Reorder/dashboard snapshot behavior is also planned; no such frontend or backend workflow is claimed here.

## Authorization boundary

Roles are exactly `owner` and `staff`; owner is installation administrator. In the implemented product and inventory routes, both roles can read products, balances, and movement history; product mutations and manual stock operations are owner-only. Sale creation and staff lifecycle changes are also owner-only. Frontend role guards improve navigation and usability; backend dependencies enforce authorization. `/health` remains public. Tracking, reorder, dashboard, purchasing, and report permissions apply when those planned routes are implemented. See [Authentication](AUTHENTICATION.md) and [API specification](API_SPECIFICATION.md).

Implemented routes enforce owner-only product/inventory mutations and sale creation, with authenticated owner/staff reads for products, inventory, and sales. Product unit changes are rejected after any balance row, including zero quantity, or any movement exists. The service check and SQLite trigger allow same-unit and unrelated-field updates while rejecting a combined prohibited change with HTTP 409. New sales reject inactive products while historical sales remain available. New sales/generated ISSUE and manual RECEIVE/ISSUE/ADJUSTMENT movements persist the authenticated owner actor. A service guard and the 0008 SQLite insert trigger require attribution for new movements while preserving legacy NULL values. Supplied sale timestamps are timezone-aware and normalized to UTC; backdating is allowed, omitted values use server UTC, exactly five minutes ahead is accepted, and greater future timestamps return HTTP 422. Sale creation and inventory deduction occur in the create request; StockWise does not queue future sales, execute them in the background, or defer inventory deductions. Approved physical-count fields/reason codes remain outstanding. Sale idempotency is implemented through actor-scoped keys and canonical fingerprints; manual stock-operation POSTs do not have backend idempotency keys.

The frontend routes are protected by the existing authentication context. Both roles may open the inventory catalogue, product details, sales history, and sale details; owner-only routes/actions provide product administration, stock operations, and sale creation. This is a presentation boundary only; direct API access remains subject to backend authentication and authorization.

## Implemented request flows

1. The authentication dependency validates the cookie using a short-lived database session and produces an immutable principal. The frontend restores session state using the credentialed authentication client and follows protected routes based on the returned role.
2. A backend role dependency authorizes the route. The route validates its Pydantic request and calls the relevant product, inventory, or sales service.
3. The browser API client sends product, inventory, and sales requests with credentials. It never supplies actor IDs; the backend derives actors from the authenticated principal.
4. An owner confirms the sale review; the frontend persists the exact payload and idempotency key before submitting. Uncertain outcomes are not retried automatically; an owner may explicitly replay the same request.
5. Inventory and sales services use their transaction boundaries to commit related balance, movement, sale, and sale-item changes. The database trigger independently rejects unattributed movement inserts.

## Planned request flows

Reorder and dashboard calculations, AI explanations, and purchasing approval/snapshot refresh remain future work. Their approved requirements do not imply current routes or screens.

## Uncertain stock-operation coordination

Phase 5 classifies transport failures and unreadable/invalid successful stock-operation responses as uncertain. Phase 6 moves unresolved state above the route tree; Phase 7 persists legacy unresolved product IDs in tab-scoped `sessionStorage`. Phase 10 coordinates active and unresolved operations across tabs using origin-wide `localStorage` markers containing only product ID, unique operation ID, and status (`pending`, `uncertain`, or `confirmed`). A per-product Web Lock is acquired for the stock-operation submission and acquired separately for reconciliation; the persistent marker protects unresolved state between these phases. A separate short shared-state lock serializes marker map updates for different products. `storage` events notify other tabs, while every reservation/reconciliation rereads shared state under lock; event delivery alone does not provide exclusion.

Confirmed and uncertain markers are removed only after both balance and movement-history reads succeed for the same operation ID. Definitive HTTP rejections release only their matching reservation. Timeout/server errors remain guarded. If Web Locks, storage, or storage-event monitoring is unavailable or fails, the UI fails closed. A tab crash releases its Web Lock but leaves the persisted marker; an owner must explicitly reconcile it. Markers do not expire. This protection is limited to the same origin and browser profile and is not backend idempotency. Manual inventory operations have no server idempotency key, so users must inspect reconciled state before deciding whether to submit again. No real-browser cross-tab verification is claimed by this architecture record.

## Deployment assumptions

SQLite is a single-writer database for this MVP. Run one backend writer against a persistent database volume. Do not use ephemeral container storage or multiple application replicas writing the same SQLite file. Prefer same-origin HTTPS frontend/API deployment. See [Deployment](DEPLOYMENT.md).
