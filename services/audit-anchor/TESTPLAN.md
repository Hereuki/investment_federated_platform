# Test plan: audit-anchor

full plan: docs/test-plans/audit-anchor.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/audit-anchor/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | healthz answers 200 | `test_healthz_answers_200` |
| 2 | readyz answers 200 | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the request id is returned | `test_the_request_id_is_returned` |
| 5 | a missing setting is named | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start with a clear message | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses another service name | `test_the_image_refuses_another_service_name` |
| 8 | the refusal text is the one of every stub | `test_the_refusal_text_is_the_one_of_every_stub` |
| 9 | a request with a body is answered and the body is not kept | `test_a_request_with_a_body_is_answered_and_the_body_is_not_kept` |
| 10 | a wrong region or log level is named | `test_a_wrong_region_or_log_level_is_named` |
| 11 | the service loads no web framework | `test_the_service_loads_no_web_framework` |
| 12 | it stops with exit code 0 when asked to | `test_it_stops_with_exit_code_0_when_asked_to` |
| 13 | bytes that are not http get 400 and an unknown method 405 | `test_bytes_that_are_not_http_get_400_and_an_unknown_method_405` |
| 14 | head gets the status and no body | `test_head_gets_the_status_and_no_body` |
| 15 | a client that goes away does not stop the service | `test_a_client_that_goes_away_does_not_stop_the_service` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.
