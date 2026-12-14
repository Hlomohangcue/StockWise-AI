# Test - test results

**Stage status: PARTIALLY VERIFIED**

## Objective

Preserve reproducible evidence that defined checks were executed and record their actual outcomes.

## Available evidence

- `pytest.ini` configures pytest discovery under `backend/tests`.
- The repository contains database, health, product, inventory, sales, auth, staff, money, and migration test source. Sales tests include model constraints, monetary calculations, rollback after a failed line, history routes, and concurrent oversell coverage.
- Phase A actor-attribution tests cover sale and generated ISSUE identity, rejection of client-supplied actor IDs, actor/association immutability, and a legacy migration from `0005_staff_lifecycle` with NULL actor preservation.
- `docs/TESTING_STRATEGY.md` distinguishes current source coverage from planned test cases.

## Results

The November 30 baseline review reported `NOT RUN` for that audit. The historical results below were supplied in conversation and are distinguished from the 2026-12-01 runs executed during the actor-attribution implementation task. Test source alone does not prove execution. The earlier raw logs were not archived; the current summaries below were observed from pytest output during execution.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-002a | Run timestamp not captured | `.venv\Scripts\python.exe -m pytest backend/tests/test_sales_api.py backend/tests/test_sales_service.py -q` | Reported: 30 passed, 1 warning | Prior implementation result supplied in conversation; raw log not archived | PARTIALLY VERIFIED |
| T-002b | Run timestamp not captured | `.venv\Scripts\python.exe -m pytest backend/tests -q` | Reported: 282 passed, 1 warning | Prior implementation result supplied in conversation; raw log not archived | PARTIALLY VERIFIED |
| T-003a | 2026-12-01 | `.venv\Scripts\python.exe -m pytest backend/tests/test_sales_api.py backend/tests/test_sales_service.py backend/tests/test_sales_models.py backend/tests/test_inventory_api.py -q` | Exit 0; 74 passed, 1 warning in 41.55s | Pytest output observed during implementation; summary recorded here | VERIFIED |
| T-003b | 2026-12-01 | `.venv\Scripts\python.exe -m pytest backend/tests/test_migrations.py -q` | Exit 0; 29 passed in 11.65s | Pytest output observed during implementation; summary recorded here | VERIFIED |
| T-003c | 2026-12-01 | `.venv\Scripts\python.exe -m pytest backend/tests -q` | Exit 0; 297 passed, 1 warning in 115.17s | Pytest output observed during implementation; summary recorded here | VERIFIED |
| T-004a | 2026-12-01 | `.venv\Scripts\python.exe -m pytest backend/tests/test_sales_service.py backend/tests/test_sales_api.py -q` | Exit 0; 39 passed, 1 warning in 29.09s | Pytest output observed during future-sale restriction implementation; summary recorded here | VERIFIED |
| T-004b | 2026-12-01 | `.venv\Scripts\python.exe -m pytest backend/tests/test_sales_models.py backend/tests/test_inventory_api.py backend/tests/test_migrations.py -q` | Exit 0; 68 passed, 1 warning in 46.22s | Pytest output observed during future-sale restriction implementation; summary recorded here | VERIFIED |
| T-004c | 2026-12-01 | `.venv\Scripts\python.exe -m pytest backend/tests -q` | Exit 0; 301 passed, 1 warning in 177.28s | Pytest output observed during future-sale restriction implementation; summary recorded here | VERIFIED |

The one warning in T-003a, T-003c, and T-004a–T-004c is the existing `StarletteDeprecationWarning` that using `httpx` with `starlette.testclient` is deprecated and suggests `httpx2`. No dependency changes were made for this task.

## 2026-12-03 controlled verification

Before running tests, the relevant fixtures were inspected. Product, inventory, sales, auth, staff, and model/service tests use file-backed databases below pytest `tmp_path` or in-memory SQLite. Migration tests use `tmp_path` and `assert_isolated()` to reject the active and archived application database paths. The `DATABASE_URL` subprocess test also points to a `tmp_path` file. No test command was run against an application database.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-005a | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests/test_products_api.py -q -k "unit_change or same_unit or sqlite_busy or inventory_history_wins or product_unit_change_wins"` | Exit 0; 9 passed, 38 deselected, 1 warning in 9.67s. Run before adding explicit movement-type cases. | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-005b | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests/test_migrations.py -q` | Exit 0; 31 passed in 15.48s | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-005c | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests/test_inventory_api.py -q` | Exit 0; 25 passed, 1 warning in 16.81s | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-005d | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests/test_sales_api.py backend/tests/test_sales_service.py backend/tests/test_sales_models.py backend/tests/test_inventory_api.py -q` | Exit 0; 79 passed, 1 warning in 42.81s | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-005e | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests -q` | Exit 0; 314 passed, 1 warning in 183.87s. Run before adding explicit movement-type cases. | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-005f | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests/test_products_api.py -q -k "unit or sqlite_busy or inventory_history_wins"` | Exit 0; 13 passed, 37 deselected, 1 warning in 13.79s | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-005g | 2026-12-03 | `.venv\Scripts\python.exe -m pytest backend/tests -q` | Exit 0; 317 passed, 1 warning in 188.54s. Final full-suite run after adding the movement-type regression cases. | Pytest output observed during this verification; raw log not archived | VERIFIED |

T-005 confirms the current working tree, including migration `0007_product_unit_immutability`, with 317 passing backend tests. No tests were skipped. The single warning is the existing `StarletteDeprecationWarning` for using `httpx` with `starlette.testclient`, which recommends `httpx2`; it is unrelated to this task. The first focused and full-suite runs preceded the additional parametrized regression cases; T-005f and T-005g are the post-addition results.

Concurrency verification uses file-backed temporary SQLite databases and deterministic `threading.Event` coordination, not sleeps. The product-update-first test confirms that the subsequent inventory operation uses the new unit. The history-first test confirms the competing update is safely rejected as busy; after inventory commits, a retry is rejected by the service history check. Direct-SQL migration tests separately prove that the installed trigger blocks unit changes with history and permits unchanged units and unrelated-field updates. The test does not observe the trigger firing during the overlapping transaction itself; SQLite's busy conflict provides the concurrent rejection in that scenario.

No application database was accessed, migrated, or modified. No commit or push was made.

## 2026-12-03 manual inventory movement actor attribution verification

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-006a | 2026-12-03 | `.\.venv\Scripts\python.exe -m pytest backend/tests/test_inventory_api.py backend/tests/test_inventory_service.py backend/tests/test_inventory_models.py backend/tests/test_migrations.py backend/tests/test_sales_api.py backend/tests/test_sales_service.py backend/tests/test_sales_models.py -q` | Exit 0; 156 passed, 1 existing warning in 63.24s | Pytest output observed during this verification; raw log not archived | VERIFIED |
| T-006b | 2026-12-03 | `.\.venv\Scripts\python.exe -m pytest backend/tests -q` | Exit 0; 328 passed, 1 existing warning in 125.78s | Pytest output observed during this verification; raw log not archived | VERIFIED |

Before these runs, relevant fixtures and database configuration were inspected. The suite's database tests use `tmp_path` or in-memory SQLite; the migration tests explicitly reject active/archived application database paths, and the `DATABASE_URL` subprocess test points to a temporary path. No application database was accessed or migrated. The only warning in both runs is the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`, recommending `httpx2`.

The movement attribution coverage verifies authenticated actor persistence for manual RECEIVE/ISSUE/ADJUSTMENT operations, rejection of client-supplied actor IDs, service rejection when the actor is missing, safe API translation of the trigger marker, rollback, direct NULL/valid-actor inserts, migration/model trigger parity, and preservation of legacy NULL actors. The trigger applies to every new stock movement insert; no actor-specific concurrent ordering test was required or run. The separate product-unit concurrency coverage and its limitation remain recorded under T-005.

An earlier focused inventory service/model/API attempt in this implementation sequence initially had 71 passed and 1 failed because its test module lacked an import for `run_inventory_write_transaction`. The test import was corrected and the rerun had 72 passed with the existing warning. The raw output and exact initial command were not retained; T-006a and T-006b above are the exact commands and observed final outcomes for this close-out.

## Previously reported focused product-unit regression

The execution date for this result was not recorded. This focused test is separate from T-006a and T-006b; it does not represent a rerun of the full backend suite. `test_patch_null_unit_returns_validation_error_without_changing_unit` verifies that PATCH with `unit: null` returns HTTP 422 and leaves the persisted product unit unchanged.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-007 | Not recorded; previously reported | `.\.venv\Scripts\python.exe -m pytest backend/tests/test_products_api.py -q -k patch_null_unit` | Reported: 1 passed, 50 deselected; 1 existing Starlette/httpx deprecation warning | Previously reported result in conversation; raw log not archived | PARTIALLY VERIFIED |

## Outstanding evidence

- Preserve full raw logs or a CI artifact for T-003 runs if stronger archival evidence is required.
- Include failing results and subsequent reruns, not only the final green run.
- Recover raw logs for T-002 reported runs if available. At the 2026-12-03 record point, tests remained outstanding for idempotent replay/conflict/concurrency and complete physical-count/reason-code semantics. Sale idempotency was implemented later, but its backend test outcomes are not added to this record here. Manual inventory movement actor attribution is covered by T-006a and T-006b; their raw logs were not archived. Product-unit immutability tests were executed in T-005; their raw logs were not archived.
- Run migration tests only on isolated disposable databases; never use a developer database as a test fixture.

## 2026-12-07 Frontend MVP Milestone 1 verification

The frontend authentication tests use Vitest with jsdom and mocked API responses; they do not start the backend or access an application database. The login, session restore, logout, owner/staff navigation, protected routes, 401/403/network handling, temporary-password flow, and browser-storage non-persistence assertions are recorded in the source test files.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-008 | 2026-12-07 | `frontend` working directory: `npm test` | Exit 0; 20 passed across 2 test files; 0 failed/skipped | Vitest output observed during implementation; standalone result at `frontend/.tsupgrader/runtime-validation/standalone-result.json` | VERIFIED |
| T-009a | 2026-12-07 | `frontend` working directory: `npm run lint` | Exit 0; no lint diagnostics | Command output observed during implementation; also passed in standalone validation | VERIFIED |
| T-009b | 2026-12-07 | `frontend` working directory: `npm run build` | Exit 0; Vite production build completed | Command output observed during implementation; also passed in standalone validation | VERIFIED |
| T-009c | 2026-12-07 | Standalone runtime plan `frontend/.tsupgrader/runtime-validation/eval-plan.json` | Setup `npm ci` succeeded; 4/4 assertions passed: tests (20/20), lint, production build, and HTTP probe of Vite `/` returned 200 | `frontend/.tsupgrader/runtime-validation/standalone-result.json` | VERIFIED |
| T-010 | 2026-12-07 | Standalone runtime plan replay after owner temporary-password correction | Setup `npm ci` succeeded; 4/4 assertions passed. Vitest: 21 passed across 2 files; lint and production build passed; Vite `/` HTTP probe returned 200 | Updated `frontend/.tsupgrader/runtime-validation/standalone-result.json` | VERIFIED |

No browser-recorded E2E flow was run; the selected runtime check was the HTTP probe, while behavior is exercised by isolated jsdom tests. After the owner-state correction, `git diff --check -- frontend docs/codex-evidence` passed. Repository-wide `git diff --check` exited 2 on pre-existing trailing whitespace in modified `CLAUDE.md` line 50; that unrelated content was not changed by this milestone. No backend tests, migrations, or application databases were accessed for the frontend work.

The T-010 regression tests verify that an owner login with `must_change_password=true` receives no password form and makes no staff password-change request; a staff temporary-password login still reaches the form; and a role-less `/auth/me` temporary-password 403 requires reauthentication before the role-specific flow is shown.

## 2026-12-08 Frontend MVP Milestone 2, Phase 1 verification

Vitest/jsdom tests mock authentication and inventory API responses. They cover exact product/detail/balance request paths and query parameters, owner and staff catalogue access, pagination and activity filtering, visible-page-only balance requests with a maximum of four concurrent requests, decimal display without quantity arithmetic, loading/empty/error/session-expiry states, and the absence of unsupported search and mutation controls. No backend server or application database was used.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-011a | 2026-12-08 | `frontend`: `vitest run --configLoader runner` via `node_modules/.bin/vitest.cmd` | Exit 0; 34 passed across 3 test files | Vitest output observed during this implementation; source tests in `App.test.jsx` and `api/inventory.test.js` | VERIFIED |
| T-011b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no diagnostics | Oxlint output observed during this implementation | VERIFIED |
| T-011c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; Vite production build completed (53 modules transformed) | Build output observed during this implementation | VERIFIED |

The default Vitest/Vite config-bundling invocation failed in this restricted execution environment because esbuild could not read the `../../..` directory while loading `vite.config.js`. The same test and build commands passed using Vite's `--configLoader runner` option. A first test attempt had one failed assertion because it selected the authentication session-loading status rather than the catalogue loading status; the selector was corrected and the final run is T-011a. No dependency installation, backend tests, migrations, or application database operations occurred.

## 2026-12-08 Frontend MVP Milestone 2, Phase 2 verification

Vitest/jsdom tests mock authentication and product/inventory responses. They cover the details API integration and link from the catalogue for owner and staff, balance and product-field rendering, exact decimal preservation, RECEIVE/ISSUE/ADJUSTMENT history rendering in backend order, backend pagination, missing products, inactive products, empty history, API errors/retry, session expiry, and no mutation controls. No backend server or application database was used.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-012a | 2026-12-08 | `frontend`: `vitest run --configLoader runner` via `node_modules/.bin/vitest.cmd` | Exit 0; 44 passed across 3 test files | Vitest output observed during this implementation; source tests in `App.test.jsx` and `api/inventory.test.js` | VERIFIED |
| T-012b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no diagnostics | Oxlint output observed during this implementation | VERIFIED |
| T-012c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; Vite production build completed (54 modules transformed) | Build output observed during this implementation | VERIFIED |

The first full test attempt exposed a missing movement-page-size export in the shared test mock (36 passed, 7 failed). After that correction, one assertion expected the product-level server message for a movement-history error; it was corrected to the movement-specific message and a focused rerun passed (1 passed, 42 skipped). The final full run is T-012a. The Vite/Vitest runner-loader workaround remains necessary in this restricted environment because the default esbuild config loader cannot read `../../..`. No dependencies were installed; no backend tests, migrations, or application databases were accessed.

## 2026-12-08 Frontend MVP Milestone 2, Phase 3 verification

Vitest/jsdom coverage mocks the API and identity. The final run covers product API methods and request bodies, owner/staff access, create validation, PATCH-only intended changes and nullable clears, SKU/unit 409 feedback, confirmed soft deactivation, reactivation, missing product handling, 422 details, session expiry, and read-only staff controls. A first run found two assertions expecting numeric route IDs and a read-only assertion that did not account for owner controls; expectations were corrected and the final run below passed.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-013a | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` | Exit 0; 54 passed across 3 test files | Vitest output observed during this implementation; source in `App.test.jsx`, `api/inventory.test.js`, and `api/client.test.js` | VERIFIED |
| T-013b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics | Oxlint output observed during this implementation | VERIFIED |
| T-013c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; Vite production build completed (55 modules transformed) | Build output observed during this implementation | VERIFIED |

The runner-loader workaround remains necessary in this restricted environment. Tests used mocked API responses only. No backend tests, migrations, application database access, or dependency installation occurred.

## 2026-12-08 Frontend MVP Milestone 2, Phase 4 verification

Vitest/jsdom tests mock API responses and auth. Coverage includes operation paths/body/credential settings, decimal-string response preservation, owner-only visibility and staff read-only access, positive receive and issue success, local overprecision validation, issue 409, adjustment target movement, required reason, zero-target no-change response, review/confirmation, pending duplicate-submit protection, API 422/network/401 messages, and balance/history refresh. Existing Phase 1–3 tests also ran in the same full suite.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-014a | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` (corrected full rerun) | Exit 0; 63 passed across 3 test files | Vitest output observed during this implementation; `App.test.jsx`, `api/inventory.test.js`, and `api/client.test.js` | VERIFIED |
| T-014b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics | Oxlint output observed during this implementation | VERIFIED |
| T-014c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; Vite production build completed (56 modules transformed) | Build output observed during this implementation | VERIFIED |

The first Phase 4 full test run had 60 passed and one failed existing Phase 2 assertion: the balance is now rendered both in product details and the owner operation context. The assertion was changed to accept both intended displays. The corrected full rerun passed 63 tests. The config-loader workaround remains necessary in the restricted environment. No live backend/browser E2E, backend tests, migrations, database access, or dependency installation were performed.

Final repository-wide `git diff --check` reported the already-existing trailing space on `CLAUDE.md:50` (the file was pre-modified at preflight and was not changed during Phase 4). No Phase 4 source/docs whitespace issue was emitted before that unrelated finding; the unrelated file was preserved.

## 2026-12-08 Frontend MVP Milestone 2, Phase 5 verification

The focused Vitest coverage verifies request-generation ordering, component cleanup, and API uncertainty classification using mocked requests. It also checks 409 remains an HTTP conflict, GET/product requests remain non-uncertain, the owner is instructed to inspect refreshed state, and no stock request is automatically retried. No backend server or application database was used.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-015a | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner src/App.test.jsx src/api/client.test.js src/api/inventory.test.js` | First focused attempt: 69 passed, 1 failed because the panel had not destructured the reconciliation callback. After wiring correction: exit 0; 70 passed across 3 files. | Vitest output observed during this implementation; focused source tests | VERIFIED |
| T-015b | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` | Exit 0; 72 passed across 3 files. | Full Vitest output observed during this implementation; all frontend test files | VERIFIED |
| T-015c | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics. | Command output observed during this implementation | VERIFIED |
| T-015d | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; Vite production build completed (56 modules transformed). | Build output observed during this implementation | VERIFIED |
| T-015e | 2026-12-08 | repository: `git diff --check -- frontend docs/codex-evidence` | Exit 0; no whitespace errors. Git emitted only LF-to-CRLF working-copy warnings for modified Markdown. | Command output observed during this implementation | VERIFIED |

All test APIs were mocked. No backend tests, live backend/browser E2E, database access, migrations, or dependency installation occurred. The tests cannot prove the backend did not commit an operation before a disconnect; the backend has no idempotency key, so users must inspect refreshed state before another submission.

## 2026-12-08 Frontend MVP Milestone 2, Phase 6 verification

New mocked App/jsdom coverage checks the route-persistent product guard, repeated navigation, per-product isolation, balance-only and movement-only reads, failure of either reconciliation request, paired success and displayed snapshot, pending reconciliation across route unmount/remount, duplicate-attempt prevention, and no automatic stock POST retry. Existing Phase 1–5 tests ran in the same full suite.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-016a | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` | Exit 0; 81 passed across 3 test files. | Full Vitest output observed during this implementation; App and API test files | VERIFIED |
| T-016b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics. | Command output observed during this implementation | VERIFIED |
| T-016c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; Vite production build completed (58 modules transformed). | Build output observed during this implementation | VERIFIED |
| T-016d | 2026-12-08 | repository: `git diff --check -- frontend docs/codex-evidence` | Exit 0; only LF-to-CRLF normalization warnings for modified Markdown files. | Command output observed after evidence updates | VERIFIED |

Test iterations: the first complete `App.test.jsx` run had 48 passed and 8 failed due to selectors that assumed an operation-review step or exact link label across route changes; follow-up runs reduced the failures to 3, then 1 as the selectors were corrected. The targeted paired-reconciliation test initially lacked a catalogue fixture, then expected 3 balance calls despite the catalogue loading two visible-page balances; after correcting both test assumptions, the targeted test passed. A later App suite and the final full suite passed. No backend or browser E2E, database, migration, or dependency-install check was run.

## 2026-12-08 Frontend MVP Milestone 2, Phase 7 verification

Mocked App/jsdom tests verify session-scoped ID persistence and remount restoration before controls are enabled, product isolation, clearing one marker without clearing another, paired-success clearing, persisted state on reconciliation failure, malformed storage, read/write exceptions, repeated uncertain outcomes, and no automatic stock-operation retry. Existing Phase 1–6 frontend tests ran in the same full suite.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-017a | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` | Exit 0; 88 passed across 3 test files. | Full Vitest output observed during this implementation | VERIFIED |
| T-017b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics. | Oxlint output observed during this implementation | VERIFIED |
| T-017c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; 58 modules transformed; production bundles emitted. | Vite output observed during this implementation | VERIFIED |
| T-017d | 2026-12-08 | repository: `git diff --check -- frontend docs/codex-evidence` | Exit 0; only LF-to-CRLF normalization warnings for modified Markdown files. | Command output observed after evidence updates | VERIFIED |

The first focused App run had 59 passed and 5 failed because added assertions assumed the operation review panel survived a remount and did not account for the still-filled quantity after returning to edit; one assertion also queried the edit-form selector while the panel remained in review mode. The selectors and test flow were corrected; focused storage/session reruns passed, followed by the full 88-test suite. No live backend, browser E2E, application database, migration, or dependency installation was used.

## 2026-12-08 Frontend MVP Milestone 2, Phase 8 verification

App/jsdom coverage checks required product fields and first-invalid focus, decimal precision and correction, backend product 422 association, required stock quantity, quantity precision and correction, adjustment reason, backend stock 422 field association, and continued operation/error guard behavior. Full Phase 1–7 tests ran in the same suite.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-018a | 2026-12-08 | `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` | Exit 0; 90 passed across 3 test files. | Full Vitest output observed during this implementation | VERIFIED |
| T-018b | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics. | Oxlint output observed during this implementation | VERIFIED |
| T-018c | 2026-12-08 | `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` | Exit 0; 59 modules transformed; production bundles emitted. | Vite output observed during this implementation | VERIFIED |
| T-018d | 2026-12-08 | repository: `git diff --check -- frontend docs/codex-evidence` | Exit 0; only LF-to-CRLF normalization warnings for modified Markdown files. | Command output observed after Phase 8 evidence updates | VERIFIED |

Test iterations: the first focused validation selection had 3 failures due duplicate summary/inline message queries and the stock panel keeping the review-only view after a 422; it was changed to assert both message locations and return to the editable form for server validation. The first integrated App run had 6 failures including those selector/workflow assumptions; corrected focused tests passed (6 selected) and the integrated App suite passed (66 tests), followed by the full 90-test suite. No browser E2E, live backend, application database, migration, or dependency installation was used.

## 2026-12-08 Frontend MVP Milestone 2, Phase 10 cross-tab safety verification

Focused mocked tests exercise concurrent same-product POST exclusion while the first request is pending, independent products progressing concurrently, storage-event updates, persisted markers after reload/crash, definitive rejection cleanup, uncertain and server-error retention, successful paired reconciliation, failed/stale reconciliation, malformed state, storage write/removal errors, unsupported Web Locks, listener installation failure, and no automatic POST retry. The full suite includes Phase 1–9 regression tests.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-020a | 2026-12-08 | `frontend`: `.\node_modules\.bin\vitest.cmd run --configLoader runner src/components/stockOperationCoordination.test.js src/App.test.jsx --reporter=dot` | Exit 0; 82 passed across 2 files. | Focused output observed during Phase 10 verification | VERIFIED |
| T-020b | 2026-12-08 | `frontend`: `.\node_modules\.bin\vitest.cmd run --configLoader runner` | Exit 0; 106 passed across 4 files. | Full Vitest output observed during Phase 10 verification | VERIFIED |
| T-020c | 2026-12-08 | `frontend`: `npm.cmd run lint` | Exit 0; no diagnostics. | Oxlint output observed on final rerun | VERIFIED |
| T-020d | 2026-12-08 | `frontend`: `.\node_modules\.bin\vite.cmd build --configLoader runner` | Exit 0; 60 modules transformed; production bundles emitted. | Vite output observed on final rerun | VERIFIED |
| T-020e | 2026-12-08 | repository: `git diff --check -- frontend docs/codex-evidence README.md` | Exit 0; no whitespace errors; only LF-to-CRLF normalization warnings for modified Markdown. | Git output observed after Phase 10 documentation updates | VERIFIED |

Test iterations: the first coordination/App run had 3 failures: the lock test double expected a promise rejection although unsupported-lock detection throws synchronously, and two App assertions reflected Phase 7 tab-only storage and an earlier fail-closed path. Tests and integration expectations were updated for origin-wide markers and fail-closed preflight; focused reruns passed (78, then 80, then final 82 tests). The full final suite passed 106 tests. The first lint run exited 0 with one `react/set-state-in-effect` warning in the required pre-paint fail-closed listener path; a narrow documented Oxlint suppression was added and the final lint rerun had no diagnostics. The production build and scoped diff check passed. All API/lock/storage tests are mocked. No browser E2E, live backend, application database, migration, or dependency installation was used.

## 2026-12-10 Latest reported frontend verification

The following are the latest reported results across reconciliation arithmetic validation and the three App test fixture corrections. T-021a is the focused coordination run after arithmetic validation; the fixture-specific and full-suite runs followed the App test corrections. The earlier T-020 results above remain historical Phase 10 results and have not been overwritten.

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-021a | 2026-12-10 | `frontend`: `.\node_modules\.bin\vitest.cmd run --configLoader runner src/components/stockOperationCoordination.test.js` | Exit 0; 75 passed. | Focused stock-operation reconciliation suite. |
| T-021b | 2026-12-10 | `frontend`: targeted Vitest run in `src/App.test.jsx` | Exit 0; 3 passed. | The three corrected reconciliation fixture tests. |
| T-021c | 2026-12-10 | `frontend`: `.\node_modules\.bin\vitest.cmd run --configLoader runner` | Exit 0; 167 passed across 4 files. | Full frontend Vitest suite after fixture correction. |
| T-021d | 2026-12-10 | `frontend`: `npm run lint` | Exit 0; no diagnostics. | Oxlint. |
| T-021e | 2026-12-10 | `frontend`: `npm run build -- --outDir <isolated session temporary directory>` | Exit 0; 60 modules transformed and production bundles emitted. | Temporary build output was removed after verification. |
| T-021f | 2026-12-10 | repository: `git diff --check -- frontend/src/components/stockOperationCoordination.js frontend/src/components/stockOperationCoordination.test.js docs/ARCHITECTURE.md` and `git diff --check -- frontend/src/App.test.jsx` | Exit 0 for both commands. | Scoped working-tree checks for the four corrected files. |
| T-021g | 2026-12-10 | repository: `git diff --cached --check` | Exit 0. | Cached staged-set whitespace check. |

These results do not establish live-browser end-to-end behavior, real-browser multi-tab behavior, backend end-to-end behavior, or database/migration verification. No application database was accessed for these frontend checks. The accepted crash-window race remains: another tab may reconcile and clear a marker before an in-flight original POST commits, so manual stock operations are not guaranteed exactly-once. No automatic POST retry was added.

## 2026-12-10 Frontend MVP Milestone 3, sales workflow verification

Frontend tests use Vitest/jsdom with mocked sales, inventory, and authentication APIs. They cover owner/staff access, exact request bodies and idempotency header, sale-page pagination/response validation, explicit review and confirmation, validation focus, durable uncertain-state restoration across app remount, explicit same-key replay, and local marker retention when cleanup fails. These checks do not exercise a live backend or database.

| Run ID | Date | Command/environment | Result | Captured log/source | Status |
|---|---|---|---|---|---|
| T-022a | 2026-12-10 | `frontend`: `npm.cmd test -- --configLoader runner` | Exit 0; 183 passed across 6 test files. | Vitest output observed during this implementation; source tests in `App.test.jsx`, `api/sales.test.js`, and `components/salesSubmissionCoordination.test.js` | VERIFIED |
| T-022b | 2026-12-10 | `frontend`: `npm.cmd run lint` | Exit 0; no Oxlint diagnostics. | Oxlint output observed after lint corrections | VERIFIED |
| T-022c | 2026-12-10 | `frontend`: `npm.cmd run build -- --configLoader runner --outDir <isolated session directory>` | Exit 0; 69 modules transformed and production bundles emitted. | Vite output observed; isolated output directories were removed after verification | VERIFIED |
| T-022d | 2026-12-10 | `frontend`: Vite production preview and `curl.exe` GET of `/` | HTTP 200. | Local preview output/probe observed; preview process stopped after the check | VERIFIED |

An intermediate focused run exposed a recovery-marker serialization defect: parsed payload data was being included as an extra stored field when changing marker status. The write path was corrected to persist only the validated record fields and regression coverage was added. A later full-suite attempt exposed a missing sale-line index in the rendered item legend; that was corrected. The final T-022a run passed all 183 tests. No browser-recorded E2E, live backend/API validation, database access, migration, dependency installation, staging, commit, or push was performed. The accepted stock-operation crash-window limitation remains unchanged; no exactly-once guarantee or automatic POST retry was introduced.

## 2026-12-10 post-review frontend verification

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-023a | 2026-12-10 | `frontend`: `npm test` | Exit 0; 185 passed across 6 test files. | Full frontend Vitest suite after final review fixes. |
| T-023b | 2026-12-10 | `frontend`: `npm run lint` | Exit 0; no Oxlint diagnostics. | Full frontend lint. |
| T-023c | 2026-12-10 | `frontend`: `npm run build` | Exit 0; 69 modules transformed and production bundles emitted. | Production build using existing installed dependencies. |
| T-023d | 2026-12-10 | Local Vite dev server; GET `http://127.0.0.1:4179/` | HTTP 200. | Server was stopped after the probe. |

These are frontend-only checks. No browser-recorded E2E, live backend/API validation, database access, migration, dependency installation, staging, commit, or push was performed. The accepted stock-operation crash-window limitation remains unchanged; no exactly-once guarantee or automatic POST retry was introduced.

## 2026-12-10 final frontend verification

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-024a | 2026-12-10 | `frontend`: `npm test` | Exit 0; 186 passed across 6 test files. | Full frontend Vitest suite after conflict-recovery lock handling and regression coverage. |
| T-024b | 2026-12-10 | `frontend`: `npm run lint` | Exit 0; no Oxlint diagnostics. | Full frontend lint. |
| T-024c | 2026-12-10 | `frontend`: `npm run build` | Exit 0; 69 modules transformed and production bundles emitted. | Production build using existing installed dependencies. |

These are frontend-only checks. No browser-recorded E2E, live backend/API validation, database access, migration, dependency installation, staging, commit, or push was performed. The accepted stock-operation crash-window limitation remains unchanged; no exactly-once guarantee or automatic POST retry was introduced.

## 2026-12-11 frontend working-tree verification before replay-authorization correction

The following results are from the authorized working-tree verification before the replay-authorization correction and its regression tests were added. They are not staged-index verification and do not verify the correction recorded after these runs. The exact focused selector text and raw execution logs were not retained.

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-025a | 2026-12-11 | `frontend`: focused Vitest run for `src/api/sales.test.js` | 7 passed. | Sales API tests. |
| T-025b | 2026-12-11 | `frontend`: focused Vitest run in `src/App.test.jsx` using the former-owner/new-owner recovery test selector | 2 passed; 74 filtered. | Ownership-transfer recovery cases. |
| T-025c | 2026-12-11 | `frontend`: full Vitest suite | 189 passed across 6 test files. | Full frontend suite. |
| T-025d | 2026-12-11 | `frontend`: `npm run lint` | Exit 0; lint passed. | Full frontend lint. |
| T-025e | 2026-12-11 | `frontend`: `npm run build` | Exit 0; production build passed. | Production build using existing installed dependencies. |

These are working-tree results only; the staged index was empty. No post-correction tests, lint, or build were run, so the results above do not verify the HTTP 401/403 replay recovery change or its new regression tests. No live backend, browser E2E, database, or migration verification was performed. The accepted stock-operation crash-window limitation remains unchanged; no exactly-once guarantee or automatic POST retry was introduced.

## 2026-12-11 post-correction frontend working-tree verification

The following checks were run after the replay HTTP 401/403 correction. All five commands exited with code 0. They verify the working tree, not the staged index; the staged index was empty. Raw command logs are not archived.

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-026a | 2026-12-11 | `frontend`: `npm.cmd test -- --configLoader runner src/components/salesSubmissionCoordination.test.js` | Exit 0; 9 passed in 1 file. | Focused sales recovery coordination tests. |
| T-026b | 2026-12-11 | `frontend`: `npm.cmd test -- --configLoader runner src/App.test.jsx -t 'sale\|cannot replay or clear'` | Exit 0; 7 passed; 69 filtered by the selector. | Sales submission and recovery UI tests. |
| T-026c | 2026-12-11 | `frontend`: `npm.cmd test -- --configLoader runner` | Exit 0; 194 passed across 6 files. | Complete frontend test suite. |
| T-026d | 2026-12-11 | `frontend`: `npm.cmd run lint` | Exit 0; passed. | Frontend lint. |
| T-026e | 2026-12-11 | `frontend`: `npm.cmd run build` | Exit 0; passed, 69 modules transformed. | Production build. |

The focused regression tests confirm that replay HTTP 401 and 403 preserve the exact pending marker, idempotency key, and original payload; replay failure does not trigger an automatic retry or duplicate submission; explicit same-key replay still succeeds; and definitive rejection handling for new sales remains unchanged. The full suite ran without skipped tests. Frontend tests use mocked APIs; backend tests were not rerun and no application database was accessed.

These results do not verify a staged index, and no commit or push was performed. The scoped working-tree whitespace check for the four evidence files passed; `git diff --cached --check` passed with an empty index. The full working-tree `git diff --check` still exits 2 because of pre-existing unrelated trailing whitespace in `CLAUDE.md:53`; the repository is not claimed to be whitespace-clean. The accepted stock-operation crash-window limitation remains unchanged, and no exactly-once guarantee is made.

## 2026-12-11 final Sales milestone verification

The following checks are recorded separately from T-026. T-027a is the focused run after adding the busy-lock regression and was completed against the working tree before release staging. T-027b–d were run from `frontend` against the final working tree after the 27 approved Sales paths had been staged. The candidate paths had no unstaged changes during those checks; these commands ran against working-tree files, not a separate staged-index checkout.

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-027a | 2026-12-11 | `frontend`: `npm.cmd test -- --configLoader runner src/components/salesSubmissionCoordination.test.js` | Exit 0; 10 passed in 1 file. | Focused coordination suite including the new busy-lock regression; separate from the final full-suite count. |
| T-027b | 2026-12-11 | `frontend`: `npm.cmd test -- --configLoader runner` | Exit 0; 195 passed across 6 test files. | Final full frontend suite with the 27 approved paths staged and no unstaged changes to those paths. |
| T-027c | 2026-12-11 | `frontend`: `npm.cmd run lint` | Exit 0; passed. | Final frontend lint. |
| T-027d | 2026-12-11 | `frontend`: `npm.cmd run build` | Exit 0; passed; 69 modules transformed. | Final production build. |

No backend tests were run. No application database was accessed, and no migration or deployment was performed. The accepted stock-operation crash-window limitation remains; no exactly-once guarantee is claimed. The build output is ignored under `frontend/dist/`.

## 2026-12-14 Stage A and Stage B operator verification

These checks were run on the dirty `main` working tree before the Stage A and Stage B commits. `DATABASE_URL` for the pytest process pointed at a new temporary SQLite file outside `backend/data`. No active or archived application database was accessed, and migration `0013_product_tracking` was not applied to production. The 2026-12-12 Kiro-reported counts were not reused. R-014 remains **PASS WITH GAPS**; this run did not change the dashboard `Promise.all` failure behavior, the reorder actionable co-constraint, or the tracking-activation retry copy.

| Run ID | Date | Command/environment | Result | Scope and evidence |
|---|---|---|---|---|
| T-033 | 2026-12-14 | repo root: `.\.venv\Scripts\python.exe -m pytest backend/tests -q --tb=line -p no:cacheprovider` | Exit 0; 433 passed, 1 warning, 318.46s. | Full backend suite. The warning is `StarletteDeprecationWarning` from `fastapi/testclient.py` importing Starlette's `TestClient` (`httpx` versus `httpx2`). No separate focused Stage A suite was run. |
| T-034a | 2026-12-14 | `frontend`: `.\node_modules\.bin\vitest.cmd run --configLoader runner` | Exit 0; 238 passed across 10 files, 41.81s. | Full frontend suite. No separate focused Stage B suite was run. |
| T-034b | 2026-12-14 | `frontend`: `npm.cmd run lint` | Exit 0. Oxlint printed no diagnostics. npm printed `Unknown env config "devdir"`. | Frontend lint. |
| T-034c | 2026-12-14 | `frontend`: `.\node_modules\.bin\vite.cmd build --configLoader runner` | Exit 0; 76 modules transformed, 2.31s. | Production build. Output under `frontend/dist/` is not committed. |
