# StockWise AI

StockWise AI is an inventory-management foundation for African small and medium-sized businesses, initially targeting Lesotho. The project aims to help businesses keep reliable product, stock, and purchasing records. The current application delivers authenticated product and inventory workflows; purchasing decision support and AI capabilities remain future work.

## Current implementation

### Frontend

The React/Vite application provides:

- Owner and staff login, session restoration, logout, protected routes, and role-aware navigation.
- A shared, paginated product catalogue with All, Active, and Inactive filters and current on-hand quantities.
- Product details and read-only, paginated movement history.
- Owner-only product creation, editing, deactivation, and reactivation. Staff retain read-only product and inventory views.
- Owner-only stock receiving, issuing, and target-balance adjustments. Operations require review and confirmation; the backend prevents issue operations from taking stock below zero.
- Sales history is available to owners and staff; only owners can record multi-item sales with explicit actual unit prices and a review/confirmation step.
- Uncertain sale submissions are saved locally with their original idempotency key and payload. The owner can explicitly replay that same request; the frontend does not automatically retry sale POSTs.
- Field-level validation feedback, accessible error associations and focus, and general error summaries.
- Cross-tab safeguards reduce duplicate stock-operation risk using origin-wide `localStorage` markers, a Web Lock per product, a shared-state lock, and storage events to notify other tabs. Required coordination and storage failures disable stock operations. Markers are limited to the same origin and browser profile; they do not coordinate across devices or separate profiles. Phase 7 tab-scoped `sessionStorage` guards are imported into shared state. Manual stock-operation APIs have no backend idempotency key, so these safeguards do not guarantee exactly-once execution. If a tab closes or crashes during an in-flight POST, its Web Lock is released while the pending marker remains. Another tab can reconcile and clear that marker after successful balance and movement-history reads, potentially before the original request commits; a duplicate operation could then become possible. This crash-window risk is accepted for the MVP. The UI does not automatically retry stock-changing requests.

The frontend does not provide product search or arbitrary sorting. It does not calculate authoritative stock balances or accept actor identities from the user interface.

### Backend

The FastAPI backend provides product and inventory APIs, local authentication and staff lifecycle operations, and sales recording/history APIs. Product and inventory reads are available to authenticated owners and staff; product and inventory mutations are owner-only. Backend dependencies enforce authorization independently of frontend controls. Passwords are Argon2id-hashed; opaque session cookies are validated server-side and only their hashes are stored. Protected mutations enforce configured Origin checks. Inventory movement actor identity is derived from the authenticated principal.

Sales are recorded by the backend when submitted and deduct inventory as part of that operation. The frontend displays server-returned sale totals and timestamps; it does not supply actor IDs, choose a sale timestamp, or calculate authoritative totals. Sales recovery uses a persistent browser marker and an explicit same-key replay, while backend idempotency remains authoritative. This is not an exactly-once guarantee; clearing or losing local recovery state can prevent the frontend from recovering the original key.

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

These capabilities are not implemented as application features: supplier or POS integrations; procurement or purchasing workflows; reorder recommendations or automation; dashboards and analytics; AI recommendations or explanations; CSV import/export; and Docker/Compose deployment. Complete physical-count semantics and movement reason codes also remain outstanding. The sales frontend has not been validated in a real browser against a live backend. See the [MVP implementation plan](docs/MVP_IMPLEMENTATION_PLAN.md) for status and intended sequence. The project is not presented as production-ready.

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
