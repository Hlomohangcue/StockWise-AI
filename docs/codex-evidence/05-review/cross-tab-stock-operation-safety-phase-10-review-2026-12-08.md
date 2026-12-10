# Phase 10 Review — Cross-Tab Stock-Operation Safety

**Date:** 2026-12-08
**Scope:** Frontend coordination for receive, issue, and target-balance adjustment requests across same-origin browser tabs. Phases 1–9 remain in place.

## Coordination design

- `stockOperationCoordination.js` persists a strict versioned record in origin-wide `localStorage`. Each marker contains only `productId`, `operationId`, and a `pending`, `uncertain`, or `confirmed` status. Unexpected persisted properties are rejected so balance, movement, credential, or other data cannot be accepted as marker state.
- Web Locks provide mutual exclusion within each phase. A per-product exclusive lock is held while writing the pending marker, sending one stock POST attempt, and recording its outcome. Reconciliation acquires the same named product lock separately for both reads and marker removal; it is not held continuously between submission and reconciliation. The persistent marker protects unresolved state in that interval. A separate brief shared-state lock protects JSON map updates across product IDs; network POSTs for different products can run concurrently.
- An exclusive marker is written and read back before the API callback is invoked. A second tab cannot pass the same product lock and find the product available while the first operation is pending.
- `storage` events update other mounted tabs. The storage event is a notification mechanism only; each submission and reconciliation rereads the shared marker after acquiring a Web Lock.
- Phase 7 tab-session markers are synchronously restored as locked state and imported into the shared store under coordination locks. Legacy IDs are removed only after both reconciliation reads succeed.
- Definitive client rejections release only their matching reservation. Network/invalid-success-body outcomes, timeouts, and server errors retain a marker; successful operations remain locked until balance and movement history both refresh successfully. A stale operation ID cannot clear a replacement marker.

## Recovery and compatibility

- A reload, crash, or closed tab releases its browser lock automatically, but the persisted `pending` marker remains. The owner can reconcile the marker, but the accepted crash window remains: another tab may clear it before an in-flight original POST commits, allowing a duplicate operation. Manual stock operations are not guaranteed exactly-once. The UI never assumes a request failed because its tab closed. Markers have no automatic expiry.
- Current browser support was checked against [MDN Navigator.locks](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/locks) and [MDN secure contexts](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts): Web Locks is broadly available in modern browsers and restricted to secure contexts, including loopback localhost. The application requires Web Locks, localStorage, and storage-event monitoring. Missing or failed coordination/storage fails closed. No fallback based on non-atomic localStorage read-modify-write or BroadcastChannel-only notification is used.
- This is same-origin and browser-profile coordination. It does not coordinate across devices or browser profiles, does not add backend idempotency, and does not guarantee a live browser-level integration beyond the mocked concurrency tests.

## Tests and verification

Final commands and observed outcomes:

- `.\node_modules\.bin\vitest.cmd run --configLoader runner src/components/stockOperationCoordination.test.js src/App.test.jsx --reporter=dot` — exit 0; 82 passed across 2 files.
- `.\node_modules\.bin\vitest.cmd run --configLoader runner` — exit 0; 106 passed across 4 files.
- `npm.cmd run lint` — exit 0; no diagnostics on final rerun.
- `.\node_modules\.bin\vite.cmd build --configLoader runner` — exit 0; 60 modules transformed.
- `git diff --check -- frontend docs/codex-evidence README.md` — exit 0; no whitespace errors, with LF-to-CRLF warnings for modified Markdown.

The first focused test attempt had three failures from a synchronous unsupported-lock error expectation and App tests reflecting old tab-only storage behavior. Corrected focused reruns passed. The initial lint run had one rule warning at the pre-paint listener-failure guard; the final run was clean after adding a narrow documented suppression. Tests use mocked API responses and a Web Locks/storage test double. No backend, application database, migration, dependency install, browser E2E, or live service was used.

## Disposition

Phase 10 preserves owner-only stock controls, review/confirmation, decimal-string values, no automatic POST retry, and paired reconciliation. No release status is asserted.
