# Document — documentation log

**Stage status: PARTIALLY VERIFIED**

## Objective

Keep project instructions, requirements, technical decisions, setup, and evidence provenance understandable and traceable to repository history.

## Available evidence

- Initial commit `bd5cf85263ea766cc903df17757b633b2447075d` contains `AGENTS.md`, `CLAUDE.md`, `README.md`, and `docs/PRD.md`.
- At the 2026-11-30 evidence snapshot, expanded architecture, authentication, business rules, database, API, testing, deployment, and implementation-plan documents were present in the working tree; several were then untracked. That snapshot does not describe the later Commit 2 contents.
- The project-owner-supplied November 30 audit is recorded in `05-review/code-review-findings.md` with its provenance and verification limitation stated.

## Work evidenced

Project documentation exists in both Git history and the working tree. Commit 2, `864fc264432a6993d76c19d0e6c5a046244c31e2`, committed exactly these eight product-documentation files:

- `README.md`
- `docs/API_SPECIFICATION.md`
- `docs/ARCHITECTURE.md`
- `docs/BUSINESS_RULES.md`
- `docs/DATABASE.md`
- `docs/DEPLOYMENT.md`
- `docs/MVP_IMPLEMENTATION_PLAN.md`
- `docs/TESTING_STRATEGY.md`

`docs/PRD.md` was excluded because its existing changes mixed product clarifications with unrelated Tailwind CSS and Recharts stack changes. The evidence pack itself was not part of Commit 2 and is staged but not committed. Other worktree changes, including `CLAUDE.md` and `.claude/` content, are also outside that commit. Commit 2 documents product behavior; it does not itself prove implementation or test execution.

## Verification status

**PARTIALLY VERIFIED.** Initial docs are verified by the first commit, and the exact eight-file Commit 2 scope is verified in Git history. The evidence pack and remaining working-tree documentation edits are not thereby committed; authorship/date for local documentation beyond recorded commit metadata is not established here.

## Outstanding evidence

- Obtain separate authorization before committing the staged Evidence Pack; this log does not authorize or perform a commit.
- Add source/date/version metadata to future evidence while preserving original source artifacts.
- Recover original prompts, decisions, test logs, and release material rather than paraphrasing absent records as contemporaneous documents.

## Subsequent evidence status (2026-12-03)

The exact Commit 2 scope above is verified from Git history. `docs/PRD.md` remains outside it; its current working-tree changes are uncommitted. The Codex evidence files in this directory are staged but not yet a committed evidence milestone. No claim is made here that all documentation or other working-tree changes were committed.

## 2026-12-07 follow-up: Frontend MVP Milestone 1 evidence

This update adds the frontend authentication/access-control implementation record, verified password-change contract, and observed frontend test/lint/build results to the existing Build, Test, Document, Ship, and register records. It preserves the November 30 and December 3 entries as dated historical snapshots. The implementation and this evidence update remain uncommitted and unstaged; no commit or push was made for Milestone 1. The pre-existing `CLAUDE.md`, `docs/MVP_IMPLEMENTATION_PLAN.md`, and `.claude/` changes were preserved.

The evidence includes `frontend/.tsupgrader/runtime-validation/standalone-result.json`. The runtime plan used an HTTP probe rather than browser recording; the result verifies Vite serves its root route, not a live authenticated backend session. No application database was accessed.

### Owner temporary-password correction (2026-12-07)

Follow-up review found no backend/database invariant preventing an owner row from carrying `must_change_password=true`, although the existing password-change endpoint is staff-only. The frontend now requires role confirmation before showing the staff form, blocks an owner in that state without calling the endpoint, and requires reauthentication when `/auth/me` returns the role-less temporary-password 403. The updated test/build/lint/runtime results are recorded as T-010; no backend or database files changed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 1

Updated the frontend README with the implemented catalogue behavior and current route/API limitations. Updated the Understand and Plan reports to record the inspected product/balance contract and approved phase boundary. Build and Test records contain the actual frontend changes and observed T-011 test/lint/build outcomes; a dated read-only review follow-up and evidence-register entries link these records. No ship/release status was changed. The documentation and implementation remain uncommitted; no dependency installation, backend change, migration, or application database operation occurred.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 2

Updated `frontend/README.md` to include product detail and read-only movement history. Added separate Phase 2 entries to the Understand, Plan, Build, Test, Review, Document, and evidence-register records; Phase 1 evidence was retained. The test results and runner-loader limitation are recorded from actual output. No Ship status was changed, and no backend/database/dependency or Git staging operation occurred.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 3

Updated `frontend/README.md` to document owner-only create/edit/deactivate/reactivate controls and the read-only staff role. Appended Phase 3 contract and scope to Understand and Plan; appended implementation and actual 54-test, lint, and build outcomes to Build/Test; created a dated Phase 3 review; and added register entries B-012, R-005, T-013a–c, and D-013. Historical Phase 1/2 entries were retained. No release status was changed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 4

Updated `frontend/README.md` with owner-only receipt, issue, and target-balance adjustment behavior, review/confirmation, decimal precision, successful refresh, and API limitations. Appended the verified operation contracts and Phase 4 scope to Understand and Plan, recorded implementation and observed checks in Build/Test, added the dated Phase 4 review, and registered B-013/R-006/T-014/D-014. Historical Phase 1–3 entries were retained. No release status was changed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 5

Updated `frontend/README.md` to explain uncertain stock-operation outcomes and the required balance/movement inspection before resubmission. Appended Phase 5 implementation scope and verification to Understand, Plan, Build, Test, and this log; added a dated reliability review and B-014/R-007/T-015/D-015 register records. Historical Phase 1–4 evidence remains intact. No root README, backend, database, or release record was changed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 6

Updated `frontend/README.md` with the per-product guard's app-session route persistence, paired reconciliation requirement, and in-memory full-reload limitation. Appended Phase 6 implementation and verification records to Understand, Plan, Build, Test, and this log. Added a dated Phase 6 review and B-015/R-008/T-016/D-016 evidence-register entries. Historical Phase 1–5 evidence remains intact. The root README, backend, database, and release records were not changed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 7

Updated `frontend/README.md` with tab-session persistence, the ID-only storage contract, fail-closed handling for malformed/unavailable storage, and the in-memory limitation after failed writes. Appended Phase 7 architecture, plan, implementation, and actual verification records; added a dated review and B-016/R-009/T-017/D-017 register entries. Historical Phase 1–6 evidence remains intact. The root README, backend, database, and release status were not changed.

## 2026-12-08 follow-up: Frontend MVP Milestone 2, Phase 8

Updated `frontend/README.md` with product/stock field feedback, backend 422 mapping, first-invalid focus, and preserved stock-operation review/guard behavior. Appended Phase 8 understand, plan, build, test, and documentation records; added a dated review and B-017/R-010/T-018/D-018 evidence entries. Historical Phase 1–7 evidence remains intact. The root README, backend, database, and release status were not changed.

## 2026-12-08 follow-up: Phase 9 root README alignment

Replaced obsolete root README claims that the frontend was a starter with a fact-checked summary of the authenticated frontend through Inventory Management Phase 8, current backend capabilities and boundaries, stack, LSL/decimal conventions, local development and test commands, security boundaries, and not-yet-implemented features. The setup instructions were checked against the root pytest configuration, backend requirements/configuration and documented migration/bootstrap procedures, frontend package scripts/lockfile, and Vite proxy config. Added a dated review and D-019/R-011/T-019 evidence entries. No application source, backend, database, migration, dependency, frontend README, or unrelated documentation was changed. No application tests were run for this documentation-only task.

## 2026-12-08 follow-up: Phase 10 cross-tab safety

Updated `frontend/README.md` to describe Web Locks-backed cross-tab stock-operation reservations, `localStorage` marker contents, storage-event updates, legacy session guard migration, required secure context, fail-closed behavior, and explicit recovery for a marker left after tab crash/closure. Added Phase 10 understand/plan/build/test records, a dated review, and B-018/R-012/T-020/D-020 evidence-register entries without replacing Phase 1–9 records. No root README, `docs/ARCHITECTURE.md`, or `docs/TESTING_STRATEGY.md` change; no release status change.
## 2026-12-10 follow-up: Frontend MVP Milestone 3 sales workflow

Updated the root and frontend READMEs, API specification, business rules, architecture, MVP plan, and testing strategy to describe the implemented sales frontend and its boundaries. Build and Test records cover sales history/details for both roles, owner-only entry, active-product selection, explicit actual prices, server timestamps/totals, and durable explicit same-key recovery. T-022 records 183 passing frontend tests, clean lint, an isolated 69-module production build, and a local preview HTTP 200. No historical T-020/T-021 results were overwritten. No live backend/browser E2E, database, migration, dependency, staging, commit, push, or release activity occurred.

## 2026-12-11 follow-up: Sales documentation and evidence reconciliation

Corrected the frontend README to state that the Web Lock is acquired before the pending marker is persisted and the sale request is submitted; contention does not write the marker or send a POST, and unavailable Web Locks fail closed. T-026 records the post-correction working-tree verification: 194 frontend tests across six files, lint passed, and the production build passed. This is documentation maintenance, not a backend or database change; it makes no staging, commit, push, or release claim.
