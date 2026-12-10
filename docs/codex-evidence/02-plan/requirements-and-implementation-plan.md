# Plan — requirements and implementation plan

**Stage status: PARTIALLY VERIFIED**

## Objective

Turn verified requirements into sequenced, reviewable implementation work with explicit constraints and acceptance checks.

## Available evidence

- The initial committed `docs/PRD.md` contains functional requirements, acceptance criteria, explicit exclusions, and a four-week delivery outline.
- `AGENTS.md` sets implementation constraints: inspect first, keep business logic separate, validate inputs, write tests for new business logic, and report verification truthfully.
- `docs/MVP_IMPLEMENTATION_PLAN.md` exists in the reviewed local working tree but was untracked. It is a planning artifact, not proof that each proposed package was implemented.
- The Nov 30 baseline audit supplied by the owner recommends this risk order for sales hardening: enforce authorization; align inactive-product policy; add actor and idempotency persistence; enforce timestamp tolerance; expand model/API/migration tests; then run targeted tests after implementation authorization.

## Work evidenced

Requirements and a staged delivery outline are documented. A later sales hardening plan was proposed in a read-only review. No prompt-to-plan approval record or dated execution checklist was found in the repository.

## Verification status

**PARTIALLY VERIFIED.** The PRD and instruction files are committed; the detailed local implementation plan and owner-supplied review recommendation are not equivalent to a committed, approved project plan.

## Outstanding work

- Recover original planning prompts/decisions, if available.
- Record scope decisions and acceptance criteria before each implementation milestone.
- Link planned items to resulting commits and executed tests without backdating evidence.
- Mark deferred requirements explicitly rather than inferring completion from code presence.

## 2026-12-08 follow-up: Milestone 2, Phase 1 scope and outcome

The approved phase scope was the frontend API foundation and shared read-only product catalogue. It is implemented at `/app/inventory` for both owner and staff roles, using only verified product-list, product-detail, and balance GET endpoints. The catalogue provides server pagination and the supported activity filter; visible-page balances are loaded with bounded concurrency and stale-request cancellation. Tests and observed checks are recorded in `04-test/test-results.md` as T-011a through T-011c.

Product detail UI, product administration, stock mutations, movement history, search, stock-level filtering, dashboard/reorder metrics, and unsupported sorting were excluded and remain unimplemented. Further detail or movement-history work should have its scope checked against the verified backend contract.

## 2026-12-08 follow-up: Milestone 2, Phase 2 scope and outcome

Phase 2 implements the linked read-only product detail page and per-product movement history, including server-supported pagination. Both owner and staff can view these pages. Product administration and inventory-changing controls remain excluded. Test, lint, build, and review evidence is recorded separately under T-012 and R-004; Phase 1 records remain unchanged.

## 2026-12-08 follow-up: Milestone 2, Phase 3 scope and outcome

The approved Phase 3 scope adds owner-only product creation, partial editing, soft deactivation, and reactivation to the existing catalogue/detail experience. The implementation uses the verified POST, PATCH, and DELETE product routes; staff keep the Phase 1/2 read-only experience. Form validation mirrors the backend's required fields, text limits, price precision, and nonnegative integer rules, while API validation remains authoritative. Product units are never silently omitted when changed; the UI explains the history lock and presents the backend 409. Receiving, issuing, adjustments, and other stock operations remain deferred. Actual implementation and checks are recorded under B-012, T-013, R-005, and D-013.

## 2026-12-08 follow-up: Milestone 2, Phase 4 scope and outcome

The approved Phase 4 frontend scope adds owner-only receive, issue, and target-balance adjustment actions to product details. It uses only the verified `/inventory/receive`, `/issue`, and `/adjustments` POST routes, with decimal-string quantity inputs, client validation, explicit review/confirmation, pending-submit protection, API-derived success feedback, and balance/history refresh. Staff remain read-only and no actor id is sent. The API conflates insufficient-stock and busy-update conflicts into one 409, so the issue error explains both possibilities and the nonnegative-stock rule. The adjustment API's HTTP 200 with `movement: null` is a successful no-change result. Actual implementation, verification, review, and documentation are recorded as B-013, T-014, R-006, and D-014. No release is claimed.

## 2026-12-08 follow-up: Milestone 2, Phase 5 reliability hardening

The focused follow-up addresses only the audit's two medium findings. Balance reads use request generations and mounted guards so older requests cannot overwrite a later confirmed stock operation or update state after cleanup. Only stock receive/issue/adjustment POST wrappers opt into uncertain-outcome classification. HTTP errors keep status-based validation/conflict handling; uncertain outcomes block resubmission until the owner refreshes both balance and newest movement history and inspects them. No backend idempotency behavior is implied, and no other inventory workflows are changed. See B-014, T-015, R-007, and D-015 for implementation and observed checks.

## 2026-12-08 follow-up: Milestone 2, Phase 6 uncertain-operation guard

The Phase 6 scope is limited to retaining an unresolved stock-operation result across route unmounts. `UncertainStockOperationProvider` is mounted above `Routes`, keys guards by product ID, and disables all stock-operation inputs for only the unresolved product. It owns paired balance/history reconciliation, waits for both requests to settle, blocks overlapping attempts, retains a retryable failure, and clears only the matching current attempt after both succeed. Shared reconciliation snapshots refresh the detail display even if navigation occurs during the request. The guard is session-memory only. No automatic stock POST retry, API contract, backend, or database change is introduced. Phase 6 evidence is B-015, T-016, R-008, and D-016.

## 2026-12-08 follow-up: Milestone 2, Phase 7 session-scoped guard persistence

Persist only unresolved product ID strings in `sessionStorage`. Read synchronously in the app-level provider before route/control rendering. Keep guards per product and remove an ID only after both balance and movement history succeed for the current reconciliation attempt and the updated ID list is saved. Malformed data/read failures fail closed globally for the current session; failed writes after uncertain outcomes keep that product locked in memory. Do not persist operation payloads, balance/history data, credentials, or tokens. Preserve no-retry behavior. Phase 7 evidence is B-016, T-017, R-009, and D-017.

## 2026-12-08 follow-up: Milestone 2, Phase 8 field-level validation accessibility

Add field-keyed client and recognized backend validation feedback to product administration and stock operations. Keep current labels/input semantics, stable control/error IDs, adjacent messages, conditional `aria-invalid`, and `aria-describedby`; retain alert summaries and focus the first invalid control. Clear a field error as its value becomes valid. A stock-operation 422 returns to the editable form so the associated invalid field can be reached. Do not alter uncertain-outcome state, persistence, role checks, or the operation confirmation flow for valid submissions. No backend or root README change.

## 2026-12-08 follow-up: Milestone 2, Phase 10 cross-tab safety

Before each owner stock POST, acquire an exclusive per-product Web Lock, atomically (under that lock and a shared-store lock) persist a unique pending marker, then issue one POST attempt while retaining the submission lock. Keep the marker after uncertain or confirmed outcomes; release it only after a definitive HTTP rejection or successful paired balance/history reconciliation for the matching operation ID. Reconciliation acquires the same named per-product lock separately for both GETs and verifies the marker before removal. The persistent marker, not a continuously held lock, protects unresolved state between phases. The accepted crash window remains: another tab may reconcile and clear the marker before an in-flight original POST commits, allowing a duplicate operation; no exactly-once guarantee is provided. Synchronize open tabs with `storage` events, but treat locked shared storage as authoritative. Persist only product ID, operation ID, and status. Import Phase 7 tab-session IDs under locks. Fail closed when Web Locks, storage, or event monitoring is unavailable. Pending markers do not expire after crash/close and require explicit reconciliation. No backend, database, dependency, API idempotency, or retry change.
