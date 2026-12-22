# Test plan: query-api

full plan: docs/test-plans/query-api.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/query-api/Dockerfile --target test .` from the repository root.
Cases 1 to 3 and 5 to 8 run once per mode (`agents`, `steward`, `systems`, `xregion`).

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell`; `service` is the identity of the mode | `test_healthz_answers_200_with_the_identity_of_the_mode` |
| 2 | `GET /readyz` answers 200 with `status: ready` and no checks | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the header `X-IFP-Request-Id` is made when absent and returned unchanged when given | `test_the_request_id_is_returned` |
| 5 | each required setting of the mode, when missing, is named in the message | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses to start when `IFP_SERVICE` does not match `QUERY_API_MODE` | `test_the_identity_must_match_the_mode` |
| 8 | each mode loads its own list of settings | `test_each_mode_loads_its_own_settings` |
| 9 | an unknown `QUERY_API_MODE` is refused | `test_an_unknown_mode_is_refused` |
| 10 | secrets do not show when the settings are printed | `test_secrets_are_not_printed` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.
