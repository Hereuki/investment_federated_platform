# Test plan: xregion-broker

full plan: docs/test-plans/xregion-broker.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/xregion-broker/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| 2 | `GET /readyz` answers 200 with `status: ready` and no checks | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the header `X-IFP-Request-Id` is made when absent and returned unchanged when given | `test_the_request_id_is_returned` |
| 5 | each required setting, when missing, is named in the message | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses to start under another `IFP_SERVICE` | `test_the_image_refuses_another_service_name` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.

## Left out on purpose

The real broker is left out of this build with branch 34 (cross-region questions,
`docs/design/left-out.md` section 4: the owner's choice to build the EU cell only), and its cases with it:

- XRB-01 to XRB-10: left out with branch 34 (the broker relays nothing; there is no cross-region turn).
- XRB-13 and XRB-14: left out with branch 34 (the skeleton cases 1 to 3 above answer the health
  endpoints; an unknown path answers 501 `not_implemented` in the skeleton, 404 in the real broker).

XRB-11 and XRB-12 (nothing of the other cell in the home cell's stores; no route from the broker)
run in the barrier suite, `tests/wall/`.
