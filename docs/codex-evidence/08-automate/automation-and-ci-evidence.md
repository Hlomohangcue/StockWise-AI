# Automate — automation and CI evidence

**Stage status: PARTIALLY VERIFIED**

## Objective

Show which repeatable project checks or workflows are automated, how they are invoked, and whether there is evidence they ran successfully.

## Available evidence

- `pytest.ini` configures pytest discovery under `backend/tests`.
- Backend tests provide repeatable checks for product, inventory, sales, auth, money, and migration behavior.
- Local migration and bootstrap utilities exist in the current working tree. Their presence does not prove a migration or bootstrap operation was executed; no such operation was performed for this evidence task.
- No `.github/workflows` files or CI run records were identified in the reviewed repository inventory.

## Verification status

**PARTIALLY VERIFIED.** Local test and operator-utility configuration exists. There is no verified CI workflow execution or successful CI test run in this evidence pack; successful local test runs are recorded in the Test stage.

## Outstanding evidence

- Recover a CI workflow and actual run URL/log if one exists outside this checkout.
- Otherwise, record CI as not configured; do not create retrospective run evidence.
- For any future automated run, capture commit SHA, command/workflow, date, result, and log/artifact link.
- Do not treat database migration utilities as evidence that a migration was run.
