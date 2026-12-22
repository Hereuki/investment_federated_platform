# Test plan: llm-egress

full plan: docs/test-plans/llm-egress.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/llm-egress/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | healthz answers 200 | `test_healthz_answers_200` |
| 2 | readyz answers 200 | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the request id is returned | `test_the_request_id_is_returned` |
| 5 | a missing setting is named | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start with a clear message | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses another service name | `test_the_image_refuses_another_service_name` |
| 8 | the settings have the defaults of the contract | `test_the_settings_have_the_defaults_of_the_contract` |
| 9 | one host and port is accepted | `test_one_host_and_port_is_accepted` |
| 10 | a wrong egress allow stops the start with exit code 2 | `test_a_wrong_egress_allow_stops_the_start_with_exit_code_2` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.
