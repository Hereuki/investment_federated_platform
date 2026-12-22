# Test plan: contract-tests

full plan: docs/test-plans/contract.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f tests/contract/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | the job logs one line, `skeleton: nothing to do yet`, and exits 0 | `test_the_job_logs_one_line_and_exits_0` |
| 2 | the job can run again | `test_the_job_can_run_again` |
| 3 | each required setting, when missing, is named in the message | `test_a_missing_setting_is_named` |
| 4 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 5 | the image refuses to start under another `IFP_SERVICE` | `test_the_image_refuses_another_service_name` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.
