# Frontend Inventory Reliability Hardening — Phase 5 Review

**Date:** 2026-12-08
**Scope:** Address only the stale balance response race and uncertain stock-operation outcome findings from the Milestone 2 audit.
**Review type:** Source review and mocked frontend tests; no live backend or browser E2E.

## Findings addressed

### Balance refresh ordering

`frontend/src/pages/ProductDetailsPage.jsx` assigns every balance read a monotonically increasing generation. Initial loading, manual refresh, post-operation refresh, and reconciliation update the balance only when their generation remains current and the component is mounted. A successful operation advances the generation before displaying the backend-confirmed balance, invalidating all earlier reads. Stale failures and `finally` handlers cannot overwrite the latest error or loading state. Component/effect cleanup invalidates pending work. Tests cover a deferred earlier refresh completing after a successful receive and a pending read resolving after unmount.

### Uncertain stock-operation outcomes

`frontend/src/api/client.js` uses an opt-in `uncertainOnFailure` setting, enabled only by the receive, issue, and adjustment POST wrappers in `frontend/src/api/inventory.js`. Network failures, unreadable response bodies, empty successful bodies, and invalid JSON after a successful stock response produce `ApiError(kind='uncertain')`. The status is retained when an HTTP response was received. Normal HTTP conflicts and validation errors remain status-classified; unrelated GET and product calls do not opt in. Response reading failures are wrapped rather than leaking a raw body-read exception.

`frontend/src/components/StockOperationPanel.jsx` tells the owner that the operation may have been processed, instructs them not to resubmit immediately, and blocks confirmation/back-to-edit until balance and movement history have both refreshed. After successful reconciliation it asks the owner to inspect the state before deciding whether to submit again. There are no automatic retries.

## Verification

- Focused Vitest first run: 69 passed, 1 failed because the new callback was not destructured in the panel. The callback wiring was corrected; the focused rerun passed 70 tests across 3 files.
- Full frontend Vitest: 72 passed across 3 files.
- Oxlint: exit 0, no diagnostics.
- Production build: exit 0, 56 modules transformed.
- `git diff --check -- frontend docs/codex-evidence`: exit 0; Git emitted only LF-to-CRLF warnings for modified Markdown files.

Exact commands and results are recorded as T-015a–e in `04-test/test-results.md`. API responses and network failures were mocked. No application database, backend test suite, live backend, browser E2E, migrations, or dependency installation were used.

## Remaining limitation

The backend has no idempotency key or operation-status endpoint. If a stock request is accepted but its response is lost, the frontend cannot prove whether the operation committed. Refreshing balance/history and blocking immediate resubmission reduces duplicate risk but does not provide exactly-once execution. The backend's issue HTTP 409 also remains shared by insufficient-stock and concurrent/busy conflicts.

Phase 5 is not a release or shipment declaration. All changes remain unstaged and uncommitted.
