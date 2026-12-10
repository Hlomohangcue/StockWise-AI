# Phase 7 Review — Session-Persisted Uncertain Stock Operations

**Date:** 2026-12-08
**Scope:** Preserve unresolved product IDs across provider remounts and page reloads within the browser tab session, requiring successful reconciliation before operations are enabled.

## Review findings

- `UncertainStockOperationProvider` reads a versioned `sessionStorage` key synchronously during initialization before rendering its route children. The stored schema is only a JSON array of non-empty product ID strings.
- An uncertain operation adds its product to the ref-backed in-memory guard before attempting the storage write. A failed write keeps that product disabled in the current provider session and shows a persistence warning. Other product IDs remain independent.
- The provider restores each persisted ID as unresolved. It does not persist balance, movement, reason/reference, credentials, or tokens.
- Reconciliation still waits for both balance and movement-history reads and checks the current version/attempt token. It writes the remaining product ID set before clearing memory state; a failed read or write keeps the product locked. Thus a stale attempt cannot clear a newer marker.
- Malformed stored JSON, a non-array/invalid array value, or storage read exception disables all stock operations for the current session. This fails closed because the provider cannot safely determine which products have unresolved outcomes.
- There is no automatic retry of receive, issue, or adjustment POSTs. Session storage is scoped to the tab session and is not durable if the tab/session closes. If persisting an uncertain result fails, the in-memory fallback cannot survive a subsequent full reload.

## Verification observed

- `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` — exit 0; 88 tests passed across 3 files.
- `frontend`: `npm.cmd run lint` — exit 0; no Oxlint diagnostics.
- `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` — exit 0; 58 modules transformed and production bundles emitted.
- Repository: `git diff --check -- frontend docs/codex-evidence` — exit 0 after this evidence update; Git emitted only LF-to-CRLF normalization warnings for modified Markdown (T-017d).

The first focused App run had 59 passed and 5 failed due to test selectors/flow assuming the review screen persisted through remount and a fresh quantity after reconciliation. These assertions were corrected; focused reruns and the full suite passed. All API behavior was mocked. No browser E2E, live backend, or application database was used.

## Disposition

The Phase 6 navigation guard now persists unresolved product IDs for the current tab session and fails closed for storage uncertainty. Persistence is not durable beyond the session, and a failed write has only an in-memory fallback. No release status is asserted.
