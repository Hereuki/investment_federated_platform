# Test plan: sample-system

full plan: docs/test-plans/sample-system.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/sample-system/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | healthz answers 200 | `test_healthz_answers_200` |
| 2 | readyz answers 200 | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the request id is returned | `test_the_request_id_is_returned` |
| 5 | a missing setting is named | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start with a clear message | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses another service name | `test_the_image_refuses_another_service_name` |
| 8 | secrets are not printed | `test_secrets_are_not_printed` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.
