# Frontend MVP Milestone 2, Phase 1 review

**Review date:** 2026-12-08
**Review type:** Source review and frontend implementation review
**Repository baseline:** `main` at `cf4ba6e47f5c6f508dd827d22ec603b06fe14615`, equal to `origin/main`
**Outcome:** Phase 1 implemented and frontend checks passed; work remains uncommitted.

## Scope and safety

The approved scope was the product/inventory API foundation and shared read-only product catalogue. Before editing, Git status and existing diffs were inspected. Existing changes to `CLAUDE.md` and `docs/MVP_IMPLEMENTATION_PLAN.md`, and untracked `.claude/` and `frontend/.tsupgrader/runtime-validation/standalone-result.json`, were preserved. No reset, clean, stash, checkout, rebase, pull, dependency installation, backend change, migration, application database access, stage, commit, or push occurred.

## Contract review

The catalogue uses only:

- `GET /api/v1/products?page=...&page_size=...&is_active=...`, returning the paginated product envelope.
- `GET /api/v1/products/{product_id}`.
- `GET /api/v1/inventory/{product_id}/balance`, returning `quantity_on_hand` as the product's on-hand Decimal. The backend returns zero when no balance row exists.

Product/activity and balance contracts were checked against `backend/app/schemas/product.py`, `backend/app/schemas/inventory.py`, `backend/app/api/v1/products.py`, `backend/app/api/v1/inventory.py`, and their API tests. Owner and staff can read the catalogue; backend authorization remains authoritative. The frontend adds no product mutation or stock-operation controls.

## Findings and limitations

- Product list pagination and active-state filtering are available. Server-side product search and arbitrary sorting are not.
- Balances are separate per-product requests, so the page fetches only its visible products and caps concurrent balance reads at four. Requests are aborted on page/filter changes, late results are ignored, and successful balances are cached for the mounted page component until the user explicitly refreshes.
- The API client preserves the JSON number lexemes for price and on-hand Decimal fields as strings on these inventory reads. Quantity display is presentation-only; the UI performs no quantity or price arithmetic and does not aggregate units.
- Product details, product administration, stock operations, and movement history remain unimplemented in this phase.
- A standalone backend or browser E2E verification was not performed. Tests mock the API and do not access a database.

## Verification evidence

T-011a records 34 passing frontend tests across three files. T-011b records a clean Oxlint run. T-011c records a successful Vite production build. The default esbuild config loader failed under the restricted execution environment when it attempted to read `../../..`; Vitest and Vite build passed with `--configLoader runner`. No release or deployment is claimed.

## Review conclusion

The implementation stays within the approved Phase 1 scope and uses the verified read API. The principal follow-on constraint is that search and richer stock workflows require their own contract/scope review; the frontend should not approximate unsupported server behavior.
