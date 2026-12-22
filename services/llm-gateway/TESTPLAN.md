# Test plan: llm-gateway

full plan: docs/test-plans/llm-gateway.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/llm-gateway/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| 2 | `GET /readyz` names the checks `keys`, `generated`, `local_route` | `test_readyz_names_its_checks` |
| 3 | every other path answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the header `X-IFP-Request-Id` is made when absent and returned unchanged when given | `test_the_request_id_is_returned` |
| 5 | each required setting, when missing, is named in the message | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses to start under another `IFP_SERVICE` | `test_the_image_refuses_another_service_name` |
| 8 | `ANTHROPIC_API_KEY` may be missing or empty | `test_anthropic_api_key_is_optional` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.

## Demo branch

The stub backend: `tests/test_stub.py`. The run protocol end to end: the slice check in
`services/ask-service/compose.test.yaml`.
