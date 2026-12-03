# Inventory API and documentation follow-up

**Evidence record date:** 2026-11-30
**Review type:** Read-only implementation and documentation audit, followed by a documentation-only reconciliation
**Repository baseline:** `366b1ab` (`fix: reject inactive products in new sales`)

This follow-up supplements the November 30 historical sales-hardening baseline in [code-review-findings.md](code-review-findings.md). It does not revise that earlier report or imply the earlier auditor inspected this later state.

## Repository milestones inspected

The current Git history includes these relevant commits. The latest confirmed milestone in this follow-up is `366b1ab`:

| Commit | Message |
|---|---|
| `7783631` | `feat: establish database and scaled-value migration foundation` |
| `c7bd24c` | `feat: implement authentication and route authorization` |
| `366b1ab` | `fix: reject inactive products in new sales` |

The migration revision files under `backend/migrations/versions/` form the chain `0001_initial` -> `0002_scaled_integer_values` -> `0003_auth_foundation` -> `0004_single_owner` -> `0005_staff_lifecycle`. The current head is `0005_staff_lifecycle`.

This follow-up records local Git history only. It does not verify remote synchronization of these later commits. The initial remote-tracking alignment recorded at `1dafd2c` remains a separate historical observation.

## Test evidence provenance

The prior implementation report supplied in the conversation reported the following commands and outcomes:

- Focused sales API/service command: **30 passed, 1 warning**.
- Full backend suite: **282 passed, 1 warning**.

These are historical, conversation-supplied test results. The raw run logs and run timestamps were not supplied with this follow-up. No tests were run during the read-only audit or documentation update recorded here; this record does not claim an independent rerun.

## Independently inspected audit findings

The follow-up audit inspected the current route, service, model, schema, test, and documentation source. It found:

- Implemented product, inventory, and sales routes enforce authenticated owner/staff access: mutations are owner-only; permitted reads allow both roles.
- Sales creation rejects inactive products with HTTP 409 before sale writes in the existing atomic transaction. Historical sales remain readable after deactivation.
- Inventory balance/movement writes use the existing SQLite `BEGIN IMMEDIATE` transaction path, with rollback on failures.
- Sale and inventory movement actor attribution are not implemented.
- The adjustment endpoint does not implement the complete approved physical-count fields and reason-code contract.
- Product unit-of-measure changes are not prevented after a balance or movement exists.
- Sales timestamp parsing and UTC normalization exist, but rejection of timestamps more than five minutes ahead is not implemented.
- Migration tests exist at `backend/tests/test_migrations.py`.

These findings are from source inspection, not test execution.

## Documentation changes recorded

This documentation task corrected current-state descriptions in README, API specification, architecture, implementation plan, testing strategy, and PRD; it also clarified the approved outstanding requirements in the business rules. The changes distinguish current behavior from target behavior and do not claim that outstanding features were implemented. The historical baseline report remains unchanged.

These documentation edits are in the working tree and are not committed evidence. Their presence does not establish a release or a completed challenge stage.

## Outstanding requirements

- Persist authenticated actor identity on inventory movements, with migration and tests.
- Persist the authenticated owner on each new sale and the same actor on its generated ISSUE movement, with migration and tests.
- Implement physical-count semantics, including counted quantity, before/after/difference, approved reason code, and optional note.
- Enforce unit immutability after a product has an inventory balance or movement history.
- Reject sale timestamps more than five minutes ahead while retaining timezone-aware input, UTC persistence, and backdated sales.
- Implement sale idempotency and other separately approved future sales workflows.

No application source, tests, database, or migrations were changed for this evidence update. No tests or migrations were run, and no files were staged, committed, or pushed.

## Documentation cleanup (2026-11-30)

This narrowly scoped cleanup updated only the documentation files listed in its task scope. It corrected Markdown table structure and spacing, normalized punctuation to ASCII where practical, clarified the initial currency as LSL, marked sale-line rounding order as proposed pending confirmation, and described password recovery as deferred/outside MVP. At that point the sale-actor decision was recorded as pending; the ADR below supersedes that interim status. The cleanup also clarified the initial four-commit snapshot versus later milestones and preserved the initial remote-alignment evidence separately from the later local commit history.

No application source, tests, database models, migrations, configuration, or application behavior were changed. The global `git diff --check` reported pre-existing trailing whitespace at out-of-scope `CLAUDE.md:49` and returned exit code 2. The scoped check was run separately; Git checks tracked diffs only, while all 11 in-scope documents are untracked. A separate read-only UTF-8, ASCII-punctuation, and trailing-whitespace scan passed for those 11 documents. Tests and migrations were not run. Nothing was staged, committed, or pushed.

## ADR reconciliation: Sale and Inventory Movement Actor Attribution

On 2026-11-30, the project owner supplied an ADR in conversation and marked it APPROVED for the StockWise AI Initial Release. It confirms that every new sale retains its authenticated owner actor and the corresponding ISSUE movement retains the same actor. Sale creation and inventory deduction remain atomic; idempotency is required; only the owner creates sales; staff retain read-only sales-history access; and historical records remain preserved under the append-only compensation approach.

This owner-supplied decision aligns with PRD FR-03 and supersedes the interim pending-approval wording in the preceding cleanup record. The decision is recorded here from conversation; no separate ADR file was supplied or created. Implementation, schema migration, and verification remain outstanding. The ADR does not authorize application-code changes or migrations. No application source or tests were changed, and no tests or migrations were run for this reconciliation. Nothing was staged, committed, or pushed.

## December 3, 2026 addendum — reconciliation after Commits 1 and 2

This addendum records later repository state and does not revise the November 30 audit findings above. Those findings describe the `366b1ab` baseline at the time of that review.

### Commit 1: implementation and test source

Commit `b623c6c0847479d487443ab47eeab101bd1027ed` (`feat: enforce product and movement attribution invariants`) was created locally on `main` on December 3. It includes the sale/generated-ISSUE actor attribution work, product unit-of-measure immutability, the five-minute future-sale timestamp restriction, required attribution for new manual RECEIVE/ISSUE/ADJUSTMENT movements, migrations `0006_sale_actor_attribution` through `0008_inventory_movement_actor_required`, and their related tests.

The commit contains implementation and test source; it does not establish that migrations were run against an application or production database, that a deployment occurred, or that the commit was pushed. Historical NULL actor values are preserved. The test outcomes and their evidence limitations remain recorded in [`04-test/test-results.md`](../04-test/test-results.md): T-005 covers product-unit immutability, T-006a the targeted manual-movement regression run, and T-006b the distinct full backend suite. T-007 remains a previously reported focused regression with no recorded execution date or archived raw log.

### Commit 2: product documentation

Commit `864fc264432a6993d76c19d0e6c5a046244c31e2` (`docs: clarify StockWise product and operational rules`) was created locally on `main` on December 3. It includes exactly these eight product-documentation paths: `README.md`, `docs/API_SPECIFICATION.md`, `docs/ARCHITECTURE.md`, `docs/BUSINESS_RULES.md`, `docs/DATABASE.md`, `docs/DEPLOYMENT.md`, `docs/MVP_IMPLEMENTATION_PLAN.md`, and `docs/TESTING_STRATEGY.md`.

`docs/PRD.md` was excluded because its existing changes combined legitimate product clarifications with unrelated Tailwind CSS and Recharts stack changes. The evidence pack and other working-tree changes were not part of Commit 2. The committed documentation records the no-scheduled-sales rule: sales are processed when submitted, backdating is permitted subject to timestamp validation, the five-minute future tolerance does not schedule execution, and future scheduling/deferred inventory deductions are not supported.

### Remaining requirements and operational status

Sale idempotency and complete physical-count semantics/reason-code behavior remain unresolved and are not claimed as implemented. No CI workflow/run, push of Commit 1 or Commit 2, deployment, production release, production migration, or application database operation is evidenced in this workflow. The commits are verified as local Git history only. This addendum is an evidence update; the evidence pack is staged but not committed, pending separate commit authorization.
