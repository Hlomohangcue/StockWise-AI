# StockWise AI
## Product Requirements Document (PRD) — MVP v1.0

**Project duration:** 4 weeks
**Initial market:** Lesotho, with broader African SME applicability
**Primary objective:** Build a competition-ready AI-assisted inventory and procurement management product.

---

## 1. Product overview

StockWise AI is an intelligent inventory management and procurement assistant designed to help small and medium-sized businesses make better stock decisions.

It combines conventional inventory management with deterministic reorder calculations and an AI assistant that explains inventory conditions and recommendations using actual business data.

The product must help business owners and staff answer:

- What stock do we currently have?
- Which products are running low?
- Which products are at risk of running out?
- What quantities should we reorder?
- What should we purchase first?
- Why is a particular purchase being recommended?

StockWise AI must not invent inventory figures, sales history, supplier details or purchasing facts.

## 2. Problem statement

Many small businesses manage inventory using spreadsheets, notebooks or disconnected systems. This makes it difficult to identify low-stock products, estimate future demand, maintain appropriate safety stock and plan purchases.

Consequences include:
- Lost sales because products run out.
- Excess capital tied up in slow-moving stock.
- Emergency purchasing and avoidable procurement costs.
- Poor visibility into inventory performance.
- Decisions based on incomplete or outdated information.

StockWise AI aims to improve inventory visibility and provide understandable, evidence-based purchasing recommendations.

## 3. Target users

### Primary users
1. Retail shop owners and managers.
2. Wholesalers and distributors.
3. Hardware store owners and inventory managers.

### User roles for MVP
- **Business owner/admin:** Manages products, inventory, sales records and purchasing decisions.
- **Staff/operator:** Logs in, views inventory and movement history, views line-level sales history, and reviews recommendations. Staff cannot change inventory or record sales.

For the first MVP, implement one business per installation with two roles: `owner` and `staff`. The owner is the installation administrator. Full multi-tenant account management and sophisticated permissions are not required.

## 4. Product objectives

1. Maintain accurate product and inventory records.
2. Record stock movements with traceable history.
3. Identify products below their reorder thresholds.
4. Calculate suggested reorder quantities using transparent rules.
5. Explain recommendations in understandable language.
6. Allow users to review and approve purchase recommendations.
7. Import and export inventory information through CSV.
8. Demonstrate measurable improvements in inventory visibility and decision-making.

## 5. MVP functional requirements

### FR-01: Product management
Users must be able to:
- Add products.
- View and search products.
- Edit product details.
- Activate or deactivate products.
- Assign SKU, name, category and unit.
- Record cost price and selling price.
- Define reorder level, safety stock and supplier lead time.

Each product must have a unique SKU within the business.

Once a product has any inventory balance row, including a zero-quantity row, or any stock movement history, ordinary product edits must not change its unit of measure. Submitting the same unit and editing unrelated fields remain allowed. The application checks history and a SQLite trigger enforces the invariant; no unit conversion is performed. There is no ordinary-edit override.

### FR-02: Inventory tracking
Users must be able to:
- View current stock quantities.
- Record stock received.
- Record stock sold or issued.
- Record manual stock adjustments with a reason.
- View stock movement history.

All inventory-changing operations are owner-only in the initial release. Staff access is read-only. Physical count adjustments record the previous balance, counted quantity, difference, owner actor, UTC timestamp, and a reason (`physical_count`, `damaged`, `lost`, `found`, or `other`); an explanatory note may also be recorded. Adjustments create traceable movements and may not make stock negative.

Every stock movement must be traceable to its type, quantity, date and reference.
Every new manual RECEIVE, ISSUE, or ADJUSTMENT movement records the authenticated owner's actor ID. The actor is server-derived, never client-supplied. Legacy movements with NULL actor IDs remain unchanged; new movement inserts are protected by application validation and a SQLite trigger installed by migration `0008_inventory_movement_actor_required`.

Stock must never become negative through a normal sale or issue operation.

### FR-03: Sales history
Users must be able to:
- Record sales transactions.
- Associate sales quantities with products.
- View historical sales records.
- Use available sales history for demand calculations.

Only the owner may record sales. Staff may view line-level sales history and details. Sales are preserved; returns, completed cancellations, and corrections are separate linked transactions rather than edits or deletions. Each sale request requires an `Idempotency-Key` containing 16–128 ASCII letters, digits, underscores, or hyphens, scoped to the authenticated actor. A canonical SHA-256 fingerprint is built from normalized business fields, including UTC timestamps, integer cents, integer thousandths, and deterministically ordered item lines; duplicate lines remain separate. A matching retry returns the original sale with HTTP 200, while reusing the key with a different payload returns HTTP 409. Sale creation and its inventory movements are atomic. Each new sale and its generated ISSUE movement record the same authenticated actor.

Sale timestamps, when supplied, must be timezone-aware and are stored in UTC. Backdated sales are allowed; timestamps exactly five minutes ahead of server time are accepted and timestamps further ahead are rejected with HTTP 422. Omitted timestamps use server UTC time. Sales are recorded as transactions when submitted; the five-minute timestamp tolerance does not schedule or defer execution. StockWise does not support future sale scheduling, background execution of scheduled sales, or automatic future inventory deductions. New sales containing inactive products are rejected with HTTP 409; historical sales remain readable after product deactivation. New sales persist the authenticated owner's identity, and the associated generated ISSUE movement persists the same actor. Legacy records retain NULL actor values; the migration does not infer historical identities. Sale idempotency is implemented with the `Idempotency-Key` header, actor-scoped keys, canonical SHA-256 payload fingerprints, replay responses, and payload conflicts.

The MVP will not integrate with an external POS system.

### FR-04: Inventory dashboard
The dashboard must show:
- Total active products.
- Stock quantity totals grouped by unit of measure; quantities with different units must never be combined.
- Actionable low-stock, out-of-stock, and healthy-stock product counts for active tracked products only.
- Actionable products requiring reorder attention for active tracked products only.
- Diagnostic information for inactive or not-yet-tracked products, kept separate from actionable metrics.
- Recent stock movements.
- Important inventory alerts.

All figures must come from the application database.

Only products that are currently active and whose tracking has been explicitly activated contribute to actionable stock-status and reorder-attention counts. Product creation, the first inventory movement, or the first sale does not activate tracking. Inactive or not-yet-tracked products may appear in a separate diagnostic view using verified information, but must not appear as actionable alerts or recommendations. For eligible active tracked products, classify stock using the effective reorder point (`max(configured reorder level, calculated reorder point)`): zero on-hand is **out of stock**; positive on-hand less than or equal to the effective reorder point is **low stock**; on-hand greater than the effective reorder point is **healthy stock**. Thus zero is not also counted as low stock, and equality with the threshold is low stock. Negative on-hand is invalid and must be surfaced as a data-integrity error, not classified. If the effective reorder point is unavailable because required configuration or tracking history is missing, do not substitute zero or classify the positive balance as low or healthy; retain the reorder result as non-actionable and distinguish that calculation state from the three stock classifications. A zero balance remains out of stock regardless of reorder-calculation availability.

### FR-05: Reorder recommendation engine
The application must calculate reorder recommendations using deterministic, testable Python logic.

Initial calculation rules:

**Average daily demand**

Average daily demand = Units sold during the selected historical period / Number of days in that period.

**Lead-time demand**

Lead-time demand = Average daily demand × Supplier lead time in days.

**Reorder point**

Reorder point = Lead-time demand + Safety stock.

**Suggested reorder quantity**

Suggested reorder quantity = max(0, Target stock level − Current stock).

The target stock level must account for lead-time demand and safety stock. The initial release uses a fixed additional coverage period of 14 calendar days; owner-configurable coverage is deferred until after MVP. The approved calculation uses a 30-day maximum lookback and requires at least 14 elapsed tracking days. Tracking begins only when the owner explicitly activates it; product creation, first movement, or first sale do not establish a tracking start.

The system must:
- Identify products at or below their reorder point.
- Explain why a product needs attention.
- Show the current stock, reorder point and suggested quantity.
- Identify insufficient sales history.
- Avoid presenting estimates as actual sales data.

The calculation is deterministic, read-only, and uses one UTC `as_of` timestamp. Its window is `[max(as_of - 30 days, tracking_started_at), as_of)`. Future sales and sales created before tracking activation are excluded. Missing inventory balance means zero on hand. Missing lead time or safety stock makes a recommendation non-actionable; explicit zero is valid. Inactive products may appear in diagnostics but are not actionable. Only the final suggested quantity is rounded upward to 0.001; all calculation inputs and intermediate values use Decimal.

### FR-06: AI inventory assistant
Users must be able to ask questions such as:
- Which products need reordering?
- Why is this product considered low stock?
- Which products have the highest inventory risk?
- Summarise the current inventory position.
- Explain the recommended purchase quantities.

The assistant must:
- Retrieve relevant information from application services.
- Use actual inventory data as its evidence.
- Clearly distinguish facts from estimates.
- State when information is unavailable.
- Avoid changing inventory or approving purchases.
- Never invent suppliers, prices, sales figures or stock quantities.

The AI explains verified structured application results. It does not calculate or override authoritative reorder values, mutate business records, create or edit sales, approve purchases, place orders, or initiate payments. Deterministic backend logic remains the source of truth.

If the AI provider is unavailable, deterministic inventory functionality must continue working.

### FR-07: Purchase recommendations and approval
Users must be able to:
- Generate a draft purchase recommendation.
- Review suggested products and quantities.
- Edit a suggested quantity.
- Approve or reject the recommendation.
- View approval status and timestamps.

The initial workflow is Draft → Pending approval → Approved or Rejected. Only the owner may approve or reject. Rejected recommendations are preserved; revisions create new versions. Before approval, the application compares the recommendation's recorded inventory/reorder snapshot with current data. Stale recommendations require refresh or revision and owner confirmation. Approval does not change stock, place an order, or initiate payment.

Approval must not automatically send orders to suppliers or make payments.

### FR-08: CSV import and export
Users must be able to:
- Import product information from a CSV file.
- Validate required columns and data types.
- Preview validation errors.
- Export product and inventory information.
- Download inventory and reorder reports.

Product import follows Preview → Validate → Confirm → Atomic commit. Any invalid row prevents the whole import. Duplicate SKUs within the file or against existing products are validation errors; existing records are not silently overwritten. Inventory import is not part of the initial release.

Invalid rows must not silently corrupt existing inventory records.

## 6. Non-functional requirements

### NFR-01: Accuracy
Inventory calculations must be deterministic and covered by automated tests.

### NFR-02: Reliability
Core inventory functionality must remain available if the AI provider is unavailable.

### NFR-03: Security
- Validate all API inputs.
- Keep API keys and secrets in environment variables.
- Do not commit secrets to Git.
- Use appropriate error handling.
- Do not expose sensitive internal errors to users.

### NFR-04: Usability
The interface must be responsive, understandable and suitable for non-technical business users.

### NFR-05: Maintainability
Use modular backend services, documented API contracts and reusable frontend components.

### NFR-06: Deployment
The MVP must be runnable locally and packaged using Docker.

### NFR-07: Testability
Core business rules, API endpoints and important user workflows must have automated tests.

## 7. Proposed technical architecture

**Frontend**
- React
- Vite
- Tailwind CSS (proposed styling option; not mandatory for MVP)
- Recharts (proposed charting option; use only if required by the selected dashboard design)

**Backend**
- Python
- FastAPI
- Pydantic
- SQLAlchemy

**Database**
- SQLite for the MVP.

**AI**
- OpenAI API through a dedicated AI service.
- Structured application data supplied to the assistant through controlled backend tools.
- Deterministic fallback when AI is unavailable.

**Data processing**
- Python CSV processing; Pandas where it provides a clear benefit.

**Testing**
- Pytest for backend tests.
- Frontend tests for important interface behaviour.
- API integration tests.

**Deployment and version control**
- Docker and Docker Compose.
- Git and GitHub.

## 8. Initial data entities

- Product
- Category
- InventoryBalance
- StockMovement
- Sale
- SaleItem
- Supplier (basic optional reference data)
- PurchaseRecommendation
- PurchaseRecommendationItem
- ApprovalRecord

Use database relationships and constraints to preserve data integrity.

## 9. Explicit exclusions from MVP

To protect the one-month timeline, the following are deferred:
- Live supplier integrations.
- Automated supplier ordering.
- Payment processing.
- WhatsApp integration.
- Accounting integrations.
- External POS integrations.
- Predictive machine-learning models.
- Complex multi-tenant SaaS infrastructure.
- Advanced role-based access control.
- Native mobile applications.

These can be evaluated after the MVP.

## 10. Acceptance criteria

The MVP is considered functionally complete when:

1. A user can create, update and view products.
2. Inventory movements update stock correctly.
3. Sales reduce stock and are recorded in history.
4. The dashboard reflects actual database values and groups quantity totals by unit of measure without combining heterogeneous units.
5. Actionable low-stock, out-of-stock, healthy-stock, and reorder-attention counts include active tracked products only; inactive or not-yet-tracked products are diagnostic-only and remain separate from actionable metrics.
6. Dashboard stock status for eligible products follows the approved boundaries; unavailable reorder calculations are not replaced with zero, and negative inventory is treated as a data-integrity error.
7. Reorder calculations pass defined test cases.
8. Recommendations explain their underlying calculations.
9. The AI assistant can answer inventory questions using real application data.
10. AI failure does not disable core inventory operations.
11. A purchase recommendation can be reviewed, edited, approved or rejected.
12. CSV import validates data and reports errors.
13. CSV export produces usable reports.
14. The application runs locally and through Docker.
15. Automated tests and documented setup instructions are available.

## 11. Success measures for the demonstration

Demonstrate the following using a realistic sample business dataset:

- A product being created and stocked.
- Sales reducing its stock.
- The reorder engine identifying a low-stock product.
- A suggested quantity being calculated and explained.
- The AI assistant answering a question using the same records.
- A manager reviewing and approving a draft purchase recommendation.
- An exported inventory report.

The demonstration must use traceable sample data, not fabricated live business results.

## 12. Four-week delivery plan

**Week 1 — Foundation**
- Confirm architecture and repository structure.
- Establish backend and frontend projects.
- Configure database and initial models.
- Implement product management.
- Implement inventory movement foundations.
- Add sample data and initial automated tests.

**Week 2 — Inventory intelligence**
- Complete stock movement workflows.
- Implement sales records.
- Implement deterministic reorder calculations.
- Build low-stock alerts and dashboard summaries.
- Add calculation and API tests.

**Week 3 — AI and procurement**
- Implement AI assistant integration.
- Add evidence-based inventory explanations.
- Implement purchase recommendations.
- Add human approval and rejection workflows.
- Implement CSV import and export.

**Week 4 — Product readiness**
- Complete frontend workflows.
- Test end-to-end scenarios.
- Fix bugs and improve validation.
- Add Docker deployment.
- Complete README and technical documentation.
- Prepare demonstration data, video and competition presentation.

## 13. Engineering principles

1. Correct inventory data takes priority over AI-generated explanations.
2. Business calculations must be deterministic and independently testable.
3. AI must not have unrestricted database write access.
4. Every stock change must have a traceable movement record.
5. Purchasing actions require human approval.
6. Build the smallest complete workflow before adding optional features.
7. Every significant Codex change must be reviewed and tested.
8. Do not commit credentials, personal business data or secrets.

---

**Document status:** Initial requirements baseline — ready for implementation review.

**Version:** 1.0

## 14. Approved MVP clarifications

This section records approved clarifications to the original MVP baseline. It does not remove the functional requirements or acceptance criteria above.

- **Installation and roles:** one business per installation; exactly `owner` and `staff`; no separate admin role, multi-tenancy, branches, or multiple inventory locations. The owner administers the installation. Backend authorization is mandatory.
- **Staff permissions:** staff are read-only for inventory and may view line-level sales history. All inventory changes, sale entry, product administration, tracking activation, staff management, and purchasing decisions are owner-only.
- **Product units:** once any balance row (including zero quantity) or movement history exists, ordinary product edits cannot change the unit of measure. Same-unit submissions and unrelated edits remain allowed; a genuine change returns HTTP 409. Service validation and a SQLite trigger enforce the rule. No conversion or ordinary-edit override is permitted.
- **Authentication:** local email/password, Argon2id, opaque server-managed sessions with token hashes only, 12-hour absolute and 30-minute idle expiry, logout/revocation, secure cookies, CSRF/Origin safeguards, authentication rate limiting, and no public registration. See `AUTHENTICATION.md`.
- **Movement and sale history:** new sales and their generated ISSUE movements include the same authenticated owner actor; manual RECEIVE, ISSUE, and ADJUSTMENT movements also record the authenticated owner. Actor identity is server-derived. Existing actor identity is not fabricated: legacy actor columns remain NULL, and migration `0008_inventory_movement_actor_required` only guards new inserts. Sales, returns, cancellations, and corrections preserve original records and use linked compensating transactions. Sale idempotency is implemented with actor-scoped `Idempotency-Key` values and canonical SHA-256 fingerprints; matching retries return the original sale, and payload mismatches conflict.
- **Current inventory/sales gaps:** full physical-count fields/reason-code semantics remain approved requirements not yet implemented. Product unit immutability is enforced after any balance row or movement exists. Existing sale creation and inventory deduction are atomic; inactive products are rejected for new sales and historical sales remain readable. Sale timestamp validation allows backdating, normalizes aware values to UTC, uses server UTC when omitted, accepts through exactly five minutes ahead, and rejects greater future values with HTTP 422.
- **Money:** monetary values are stored in integer minor units; application calculations use Decimal and `ROUND_HALF_UP`. Existing values require a validated migration. See `DATABASE.md` and `BUSINESS_RULES.md`.
- **Tracking and reorder:** tracking is explicitly activated by the owner. Reorder uses the approved 30-day lookback, 14-day minimum history, and fixed 14-day additional coverage. Coverage configurability is post-MVP. Missing required lead time or safety stock is non-actionable, not zero.
- **Dashboard quantities:** inventory totals are grouped by unit of measure. Heterogeneous units are never combined into one total.
- **Purchasing:** recommendation versions and approval history are preserved. Stale snapshots cannot be approved without refresh/revision. Approval never orders or pays.
- **CSV:** product import is all-or-nothing after preview, validation, and confirmation. Inventory import is excluded from MVP.
- **Safeguards:** preserve `BEGIN IMMEDIATE`; authentication lookup uses a separate short-lived database session; no general-purpose audit-event system. Before schema migration, an authorized operator creates and verifies a separate backup and has a documented restore procedure. Automated backup schedules and formal RPO/RTO are not MVP commitments.

Implementation status: these clarifications describe approved target behavior; they do not mean those features are already implemented. Current implementation gaps and sequencing are documented in `MVP_IMPLEMENTATION_PLAN.md`.
