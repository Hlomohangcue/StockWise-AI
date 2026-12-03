# Review — Sales Backend Hardening baseline

**Stage status: PARTIALLY VERIFIED**

> This is a Codex-generated baseline review supplied by the project owner from the November 30, 2026 conversation. This evidence-capture task records that report; it did not independently repeat or verify the original audit. Test execution status remains NOT RUN.

## Review record

- **Review date:** 2026-11-30
- **Review type:** Read-only codebase and requirements audit
- **Scope:** Sales API, sales service, models, authentication, inventory, product endpoints, database, and tests
- **Result:** No files modified, no tests run, no migrations run
- **Implementation status:** NOT STARTED
- **Source:** Project-owner-supplied Codex review in the conversation; no contemporaneous report file or independent review log was supplied with it.

## Findings recorded in the supplied review

**Existing strengths:** Sales and inventory deductions use one SQLite `BEGIN IMMEDIATE` transaction; failed lines roll back; stock issue prevents overselling; monetary calculations use Decimal/integer scaled values; timezone-aware inputs normalize to UTC storage; sales API exposes no edit/delete routes.

**Critical gaps:** Sales creation/history routes are unauthenticated. Inventory receive/issue/adjustment and product mutation routes are also unauthenticated. Sales service accepts inactive products.

**Other gaps:** No sale idempotency mechanism; no authenticated actor attribution on sale or movement; no five-minute future-date validation.

**Test conflict:** `backend/tests/test_sales_api.py::test_unknown_product_returns_404_and_inactive_product_can_be_sold` expects the inactive sale to succeed, contrary to the approved policy.

## Requirements compliance matrix from the supplied review

| Requirement | Status in supplied report | Basis recorded in report |
|---|---|---|
| Exactly one owner per installation | PARTIAL | User model/index and bootstrap enforce one owner in supported schema; active installation schema was not inspected. |
| All inventory-changing operations are owner-only | FAIL | Sales and inventory mutation routes have no auth dependency; product mutations are also unprotected. |
| Staff may read sales history but cannot create sales | FAIL | Current routes do not authenticate or authorize either operation. |
| Reject new sales containing inactive products | FAIL | Service does not check activity; API test expects acceptance. |
| Allow backdated sales | PASS | No lower-bound validation. |
| Reject sale timestamps more than five minutes in the future | FAIL | No future-date validation. |
| Require timezone-aware timestamps and store UTC | PASS | Aware schema input, UTC normalization, UTC response serialization. |
| Sale and inventory deduction are atomic | PASS | Existing shared write transaction and rollback/concurrency test source. |
| Preserve sales through ordinary application operations | PASS | No sales update/delete routes; API test source expects 405. |
| Idempotent sale submissions | FAIL | No key, payload identity, replay, or conflict behavior. |
| Same authenticated actor on sale and ISSUE movement | FAIL | No actor fields or authenticated route principal. |

## Recommended implementation priorities from supplied report

1. Close route authorization gaps using the existing auth dependencies; add owner/staff/unauthenticated API checks, including other inventory mutations.
2. Reject inactive products within the sale transaction and replace the conflicting test expectation.
3. Add actor attribution and idempotency schema/persistence, retaining nullable attribution for legacy records and using the existing transaction boundary.
4. Enforce the five-minute future tolerance while retaining UTC normalization and backdated sales.
5. Add model, service, API, and disposable-database migration coverage.
6. Run focused tests only after implementation authorization; do not migrate the active development database without its separate compatibility review.

## Verification status and outstanding evidence

The matrix above is a faithful capture of the owner-supplied review, not a fresh audit result. To independently verify it, perform a new authorized read-only review and record the review scope, source revision, and findings. Do not change this report retroactively; append a separately dated follow-up.
