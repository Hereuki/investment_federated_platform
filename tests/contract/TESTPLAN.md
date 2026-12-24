# Test plan: contract-tests

Branch 35. QRY-27 (`docs/test-plans/query-api.md`): "generated requests against every OpenAPI
document: no response breaks its schema; every error has the standard error body; no 5xx". The
cases C1 to C6 are described in `README.md`.

## L1 (`docker build -f tests/contract/Dockerfile --target test .`, `tests/test_suite.py`)

| # | Case | Test |
|---|---|---|
| 1 | the suite holds against a fake door that keeps the contract (every case ok) | `test_the_suite_holds_against_a_door_that_keeps_the_contract` |
| 2 | a 5xx fails QRY-27; an error without the standard body fails QRY-27 | `test_a_5xx_fails_qry_27`, `test_an_error_without_the_standard_body_fails_qry_27` |
| 3 | the generated requests cover every kind (valid, unknown field, not an object, missing, wrong type, pattern, too long, not JSON) | `test_the_generated_requests_cover_every_kind` |
| 4 | a missing setting is named and stops the job without a traceback; another `IFP_SERVICE` is refused | `test_a_missing_setting_*`, `test_the_image_refuses_another_service_name` |

## L4 (the running platform, both cells)

`IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm contract-tests-<cell>`: C1 to C6 all
hold.

What "QRY-27 for every contract" means here (accepted by the owner, branch 35): the systems door serves
the OpenAPI document of `sys-sample-dashboard` only (systems-query serves registered systems; every
other in-house service serves no document; Keycloak has none), so contract-tests covers that document
and checks that no agent contract is served at the door (C5). The five agent contracts are reachable only
from the agents' networks with a session ask-service opens for a person's run: their QRY-27 stays in
`services/query-api/checks/l2.sh` (`test_stack.py::test_qry_27_*`, 8 agent and scope pairs). The
other-region form (risk contract) stays a strict expected failure there until branch 34 (cross-region is
left out, `docs/design/left-out.md` 4).

## Measured runs (branch 35, on the shared platform `ifp-main`, 24 Dec 2026)

| Run | Result | Time | Memory peak |
|---|---|---|---|
| L1 `docker build -f tests/contract/Dockerfile --target test .` | 10 passed | 2 s | - |
| `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main --profile test run --rm contract-tests-eu` | all hold: ok 9 (C1, C2, C3 x2, C4 x2, C5, C6); 20 generated requests and 8 credential variants on the two operations, 2 verified envelopes, 18 errors with the standard body and the document's Error schema, no 5xx | 28 s with the Compose image build, 11 s alone | 31 MiB of 512 |
| the same, `contract-tests-us` | all hold: ok 9 | 18 s | - |
| branch 37, the clean run (stub route, clean volumes): `contract-tests-eu`, then `contract-tests-us` | all hold: ok 9 each | 18 s each | - |
