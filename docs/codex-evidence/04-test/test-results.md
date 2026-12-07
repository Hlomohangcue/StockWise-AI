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
