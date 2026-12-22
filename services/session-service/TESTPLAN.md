# Test plan: session-service

full plan: docs/test-plans/session-service.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/session-service/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| 2 | `GET /readyz` names the checks db, keys, identity, policy, audit (503 alone) | `test_readyz_names_the_five_checks_and_is_not_ready_alone` |
| 3 | every path not built in the demo branch answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the header `X-IFP-Request-Id` is made when absent and returned unchanged when given | `test_the_request_id_is_returned` |
| 5 | each required setting, when missing, is named in the message | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses to start under another `IFP_SERVICE` | `test_the_image_refuses_another_service_name` |
| 8 | secrets do not show when the settings are printed | `test_secrets_are_not_printed` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.

## Demo-branch cases

`tests/test_policy.py` (unit): entitlements from groups; contexts of `rob.risk`,
`gina.global` (both cells), `clara.client`, `nina.none`; a wall of the other cell does not
count. `itest/test_slice.py` (compose test, see README): SES-01, SES-02 (with `gina.global`),
cases 3, 4, 5 (in part), 7, 8 (in part), 9 (caller not on the list, missing assertion), 10,
12 (open, closed, unknown), 13 (close, close by a service that may not) of the contract.
