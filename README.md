# StockWise AI

StockWise AI is an inventory-management and reorder-intelligence application for African small and medium-sized businesses, initially targeting Lesotho. It helps businesses keep reliable product, stock, and purchasing records and identifies which products need replenishment. The current application delivers authenticated product and inventory workflows, deterministic reorder recommendations, an inventory overview dashboard, and deterministic replenishment recommendations. AI assistant, purchasing approval, and CSV workflows remain future work.

## Submission milestone summary (14 December 2026)

**What is built and locally verified:**

| Capability | Backend | Frontend |
|---|---|---|
| Product management (create, edit, deactivate/reactivate, unit immutability) | Implemented and tested | Implemented and tested |
| Inventory movements (receive, issue, adjust; movement history) | Implemented and tested | Implemented and tested |
| Sales recording and history (atomic, actor-attributed, idempotent) | Implemented and tested | Implemented and tested |
| Owner tracking activation (idempotent, server-attributed, atomic) | Implemented and tested | Implemented and tested |
| Deterministic reorder recommendations (30/14/14 rules, Decimal precision) | Implemented and tested | Implemented and tested |
| Inventory overview dashboard (stock classification, unit totals, diagnostics) | Implemented and tested (via reorder API) | Implemented and tested |
| Nullable reorder thresholds (NULL = unconfigured; 0 = explicit zero) | Implemented and tested | Implemented and tested |
| Local authentication, staff lifecycle, ownership transfer | Implemented and tested | Implemented and tested |
| Docker Compose deployment with persistent SQLite | Configured and running in production | — |

**What is NOT yet implemented:** product text/SKU search (FR-01); full physical-count workflow and reason codes (FR-02); returns, corrections, and cancellations (FR-03); AI inventory assistant (FR-06); purchase recommendations and approval (FR-07); CSV import/export (FR-08).

**Production deployment state:** application is live at `https://stockwise.slimeshustlers.com`. Production database is at migration `0012_sale_idempotency_validation`. **Migration `0013_product_tracking` and the updated backend and frontend images have NOT yet been released to production.** A controlled release sequence is required before the new tracking and reorder features become live.

## Current implementation

### Frontend

The React/Vite application provides:

- Owner and staff login, session restoration, logout, protected routes, and role-aware navigation (Overview, Reorder, Inventory, Sales).
- A shared, paginated product catalogue with All, Active, and Inactive filters and current on-hand quantities.
- Product details and read-only, paginated movement history. Product details page shows tracking activation state and, for owners, an activation control.
- Owner-only product creation, editing, deactivation, and reactivation. Reorder threshold fields (`Reorder level`, `Safety stock`, `Lead time`) support three states: blank (not yet configured — submits JSON null), explicit zero (submits numeric 0), and a positive integer. Staff retain read-only product and inventory views.
- Owner-only stock receiving, issuing, and target-balance adjustments.
- Sales history is available to owners and staff; only owners can record multi-item sales.
- Reorder recommendation list page: paginated list of all products with actionable/non-actionable status, suggested quantities (backend-calculated), and plain-language explanations of each reason code.
- Reorder recommendation detail page: full backend calculation breakdown (window, ADD, calculated and effective ROP, target stock, suggested quantity) and an explanation narrative.
- Inventory overview dashboard: active-product count, out-of-stock/low-stock/healthy/reorder-attention counts for active tracked products only; diagnostic counts for untracked, insufficient-history, missing-configuration, zero-demand, and inactive products; per-unit on-hand quantity totals (heterogeneous units never combined); recent stock movements. All figures come from the backend reorder API responses.
- Cross-tab safeguards for uncertain stock operations and uncertain sale durable recovery (see existing README text below).
- Field-level validation feedback, accessible error associations, and general error summaries.

The frontend does not calculate reorder recommendations, stock balances, or sale totals independently. All quantities, recommendations, and classifications are sourced from backend API responses.

### Backend

The FastAPI backend provides product and inventory APIs, local authentication and staff lifecycle operations, sales recording/history APIs, owner-only tracking activation, and paginated reorder recommendation APIs (readable by both owner and staff). Product and inventory reads are available to authenticated owners and staff; product and inventory mutations are owner-only. Tracking activation is owner-only, idempotent, server-attributed, and serialized at the database level. Reorder calculations are deterministic, read-only, and use Decimal arithmetic throughout; only the final suggested quantity is ceiling-rounded to 0.001.

Alembic migration chain in the working tree: 0001 through **0013_product_tracking** (13 migrations). Production is at **0012_sale_idempotency_validation**; migration 0013 has not yet been applied.

Backend dependencies enforce authorization independently of frontend controls. Passwords are Argon2id-hashed; opaque session cookies are validated server-side. Protected mutations enforce configured Origin checks.

## Technology

- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, Alembic, Argon2id password hashing.
- **Frontend:** React, Vite, React Router, CSS, Vitest, Testing Library, and Oxlint.
- **Database:** SQLite for the MVP, with explicit Alembic migration and migration-safety procedures.

Product prices use the Lesotho loti (LSL), represented at API boundaries with two decimal places and persisted as integer minor units (lisente). Stock quantities are represented with up to three decimal places and persisted as integer thousandths. The frontend preserves API decimal values rather than using floating-point stock or money calculations.

## Local development

Use Python and Node.js/npm installations available in your environment. Backend dependencies are listed in `backend/requirements.txt`; frontend dependencies and the npm lockfile are under `frontend/`.

From the repository root, install backend requirements and initialize a **new, unused** local SQLite file using the repository's explicit fresh-database command:

```powershell
python -m pip install -r backend/requirements.txt
python -m backend.app.db_migrations fresh --database .\backend\data\stockwise.db --confirm-fresh
```

The application does not create or migrate the schema at startup. Never run the `fresh` command against an existing database. For migration safety, supported baselines, and existing databases, follow [Deployment and Operations](docs/DEPLOYMENT.md) and [Database and Migration Design](docs/DATABASE.md).

Configure authentication for the local frontend origin in the same PowerShell session used to run the backend, then use the interactive owner bootstrap. The bootstrap uses `DATABASE_URL` (defaulting to `backend/data/stockwise.db`), asks for credentials without echoing the password, and refuses if an owner already exists. Do not put passwords or tokens in shell commands or source files.

```powershell
$env:STOCKWISE_AUTH_ENVIRONMENT = "development"
$env:STOCKWISE_AUTH_ALLOWED_ORIGINS = "http://localhost:5173"
python -m backend.app.bootstrap_owner
python -m uvicorn backend.app.main:app --reload
```

In another terminal, run the frontend:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Vite proxies `/api` to `http://127.0.0.1:8000` by default. Set `VITE_API_PROXY_TARGET` if the backend is listening elsewhere. The backend default database and authentication configuration are implemented in `backend/app/database.py` and `backend/app/security/config.py`; see [Authentication and Authorization](docs/AUTHENTICATION.md) for session and security details.

## Tests and checks

From the repository root, run backend tests with:

```text
python -m pytest
```

The root `pytest.ini` selects `backend/tests`. Frontend scripts are defined in `frontend/package.json`; run them from `frontend/`:

```text
npm test
npm run lint
npm run build
```

Frontend milestone tests use mocked API responses. This README does not claim live backend integration, browser end-to-end verification, or real-browser/screen-reader accessibility testing.

## Current limitations

**Not yet implemented** (original PRD requirements still outstanding):

- **FR-01** Product text/SKU search and arbitrary sorting.
- **FR-02** Full physical-count workflow with reason codes (`physical_count`, `damaged`, `lost`, `found`, `other`) and counted-quantity model; the current adjustment endpoint accepts a free-text reason and a target balance only.
- **FR-03** Returns, corrections, and cancellations as separate linked transactions.
- **FR-06** AI inventory assistant and OpenAI integration.
- **FR-07** Purchase recommendations and approval workflow.
- **FR-08** CSV product import and export.

**Not yet released to production** (implemented locally and built):

- Migration `0013_product_tracking` and the updated backend image.
- Stage B frontend build (reorder pages, dashboard, tracking activation, nullable thresholds).
- Production smoke checks after the controlled release.

**Known frontend audit gaps (Stage B, PASS WITH GAPS):**

- Medium: Dashboard `Promise.all` causes total failure when any one of three API calls fails; partial metrics cannot be shown.
- Low: Frontend reorder response validator does not enforce that `suggested_quantity` and `effective_reorder_point` are non-null when `actionable: true` (the current backend guarantees this, but a future contract change would not be caught client-side).
- Low: Tracking activation failure messaging could more explicitly invite retry.

Sales, stock-operation cross-tab coordination, and sale durable recovery caveats remain as documented previously. No real-browser E2E validation has been run against the live backend. The project is not presented as production-ready for the new features until the controlled release sequence is completed.

## Project documentation

- [Product requirements](docs/PRD.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Database and migrations](docs/DATABASE.md)
- [Authentication and authorization](docs/AUTHENTICATION.md)
- [Business rules](docs/BUSINESS_RULES.md)
- [API specification](docs/API_SPECIFICATION.md)
- [MVP implementation plan](docs/MVP_IMPLEMENTATION_PLAN.md)
- [Testing strategy](docs/TESTING_STRATEGY.md)
- [Deployment and operations](docs/DEPLOYMENT.md)
