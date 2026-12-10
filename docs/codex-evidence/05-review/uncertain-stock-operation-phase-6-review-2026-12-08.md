# Phase 6 Review — Route-Persistent Uncertain Stock Operations

**Date:** 2026-12-08
**Scope:** Preserve unresolved stock-operation outcomes by product across product-detail route unmounts and require successful balance and movement-history reconciliation before enabling another operation.

## Review findings

- `UncertainStockOperationProvider` is mounted above the route tree and stores guard state keyed by product ID. Its ref-backed lookup blocks submission synchronously, while React state drives the visible warning and disabled controls.
- An uncertain POST outcome marks its product unresolved immediately. No stock-changing POST retry is performed. Other product IDs remain usable.
- Reconciliation is single-flight per product and captures a version/attempt token. It waits for both balance and movement-history reads. Either failure retains the guard and exposes a retryable error; only both successes for the current version clear it and publish a snapshot to the product page.
- A route unmount during reconciliation does not discard the pending guard or successful snapshot. A new uncertain attempt invalidates an older attempt's authority to clear state.
- The guard is in application memory: it survives SPA navigation during the current session, but not a full page reload or process loss. Backend idempotency and live reconciliation were not tested.

## Verification observed

- `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` — exit 0; 81 tests passed across 3 files. Earlier App test attempts exposed incorrect test selectors and fixture/call-count assumptions (first full App attempt: 48 passed, 8 failed; later runs narrowed failures to 3 and then 1). Those test expectations were corrected. A focused navigation-during-reconciliation test also first failed on a missing catalogue fixture, then on an incorrect expected balance-call count; corrected focused run passed (1 passed, 56 skipped), followed by the full passing suite.
- `frontend`: `npm.cmd run lint` — exit 0; no Oxlint diagnostics.
- `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` — exit 0; 58 modules transformed.
- Repository: `git diff --check -- frontend docs/codex-evidence` — exit 0. Git emitted only LF-to-CRLF normalization warnings for modified Markdown files.

All API behavior in tests is mocked. No browser E2E, live backend, or application database verification was performed.

## Disposition

The confirmed navigation-persistence defect is addressed within the approved frontend scope. The app-session-only persistence boundary remains a known limitation. No release or shipment status is asserted.
