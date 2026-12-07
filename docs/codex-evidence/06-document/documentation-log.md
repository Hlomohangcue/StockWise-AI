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
