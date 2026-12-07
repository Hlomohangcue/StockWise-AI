# StockWise AI Architecture

**Status:** approved target architecture; most features in this document are not yet implemented. See [MVP implementation plan](MVP_IMPLEMENTATION_PLAN.md) for current status and sequence.

## Goals and boundaries

StockWise AI helps small businesses manage products, stock, sales, and evidence-based purchasing decisions. The [PRD](PRD.md) remains the product-scope authority. This document describes system boundaries and how approved requirements fit together; [business rules](BUSINESS_RULES.md), [authentication](AUTHENTICATION.md), [database](DATABASE.md), and [API](API_SPECIFICATION.md) documents contain the normative detail for their subjects.

The initial deployment is **one business per installation**. Do not add a Business model, `business_id`, branches, or multiple stock locations. Separate installations use separate databases and deployment configuration.

## Current implementation and target

| Area | Verified current state | Approved target |
|---|---|---|
| Backend | FastAPI application with product, inventory, sales, and local authentication routers; schemas, services, SQLAlchemy models, and backend tests. | Retain this separation; add returns/corrections, tracking, reorder, dashboard, AI explanation, purchasing, and CSV services/routes. |
| Database | SQLite; products, balances, movements, sales/items, users, and sessions; working-tree Alembic revisions through `0008_inventory_movement_actor_required` and explicit migration safety tools. The chain is 0006 → 0007 → 0008. Product unit changes are guarded by service validation and a SQLite trigger once a balance row or movement exists. New sales/generated ISSUE and manual RECEIVE/ISSUE/ADJUSTMENT movements persist the authenticated owner actor; legacy values remain NULL. New movement inserts without actors are rejected by application validation and a SQLite trigger. | Continue reviewed Alembic changes for tracking, compensation, and purchasing records. |
| Security | Local owner/staff identities, controlled owner bootstrap, Argon2id login, hash-only opaque sessions, `/me`, logout, owner-managed staff lifecycle, staff password change, Origin checks, and process-local login limiting. Implemented product, inventory, and sales routes enforce owner/staff access and temporary-password restrictions. | Apply the same boundary to future business routes. Frontend controls are not a security boundary. |
| Frontend | React/Vite starter page. | Authenticated owner/staff workflows, role-aware navigation, and API client. |
| Deployment | No Docker/Compose files were found. | Docker/Compose with persistent SQLite and one application writer. |

The current implementation facts above describe the implementation at this milestone. Do not treat target capabilities as implemented unless listed in the current column.

## Component responsibilities

- **React/Vite frontend:** forms, navigation, loading/error states, session UX, and presentation of API responses. It does not calculate authoritative reorder values or enforce authorization.
- **FastAPI routes:** HTTP validation/status mapping, authentication and role dependencies, and delegation to services.
- **Pydantic schemas:** request/response validation and conversion between API Decimal values and database integer minor units.
- **Backend services:** product, inventory, sales, correction, reorder, dashboard, purchasing, CSV, and AI orchestration rules.
- **SQLAlchemy models/database:** constraints, relationships, session handling, and persistence. SQLite remains the MVP database.
- **AI explanation service:** receives verified structured results and returns explanations only. It cannot mutate data or override deterministic calculations.

## Transaction boundaries

`run_inventory_write_transaction()` in `backend/app/services/inventory.py` currently owns SQLite inventory write transactions and issues `BEGIN IMMEDIATE`. Preserve that behavior. Sales already use a transaction-scoped ISSUE operation so sale, sale items, inventory balance changes, and movements share a transaction.

The authentication lookup uses a separate short-lived SQLAlchemy session. It returns an immutable principal and closes before downstream route handling; otherwise SQLAlchemy autobegin can cause an active transaction before `BEGIN IMMEDIATE` in a later protected business route.

Each sale, return, completed cancellation, or correction is one atomic transaction covering its immutable business records and all associated balance/movement changes. A failed operation rolls back the complete unit. Reorder/dashboard queries use one consistent read snapshot and one UTC `as_of` per calculation.

## Authorization boundary

Roles are exactly `owner` and `staff`; owner is installation administrator. All inventory changes, product administration, sale creation, tracking activation, staff management, and purchase decisions are owner-only. Staff reads inventory, movement history, sales detail, reorder results, dashboard, and approved reports. `/health` remains public. See [Authentication](AUTHENTICATION.md) and [API specification](API_SPECIFICATION.md).

Implemented routes enforce owner-only inventory and product mutations, owner-only sale creation, and authenticated owner/staff reads for products, inventory, and sales. Product unit changes are rejected after any balance row, including zero quantity, or any movement exists. The service check and SQLite trigger allow same-unit and unrelated-field updates while rejecting a combined prohibited change with HTTP 409. New sales reject inactive products while historical sales remain available. New sales/generated ISSUE and manual RECEIVE/ISSUE/ADJUSTMENT movements persist the authenticated owner actor. A service guard and the 0008 SQLite insert trigger require attribution for new movements while preserving legacy NULL values. Supplied sale timestamps are timezone-aware and normalized to UTC; backdating is allowed, omitted values use server UTC, exactly five minutes ahead is accepted, and greater future timestamps return HTTP 422. Sale creation and inventory deduction occur in the create request; StockWise does not queue future sales, execute them in the background, or defer inventory deductions. Approved physical-count fields/reason codes remain outstanding. Sale idempotency is implemented through actor-scoped keys and canonical fingerprints.

## Data flow

1. Auth dependency validates the cookie using its own short-lived DB session and produces an immutable principal.
2. A role dependency authorizes the route.
3. The route validates the request and invokes a domain service. Client actor IDs are never trusted. Sale creation and manual inventory mutations pass the authenticated principal to services, which persist the owner on each new sale or movement. The database trigger independently rejects unattributed movement inserts.
4. Mutating inventory/sales services acquire the write transaction before business reads and commit all related records together.
5. Read-only reorder service calculates results from a consistent snapshot.
6. Optional AI receives only those validated results and explains them; deterministic values remain authoritative.
7. Purchasing approval checks the captured snapshot against current relevant values and blocks stale approval until refresh/revision.

## Deployment assumptions

SQLite is a single-writer database for this MVP. Run one backend writer against a persistent database volume. Do not use ephemeral container storage or multiple application replicas writing the same SQLite file. Prefer same-origin HTTPS frontend/API deployment. See [Deployment](DEPLOYMENT.md).
