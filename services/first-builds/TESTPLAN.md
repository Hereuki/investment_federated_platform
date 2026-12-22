# Test plan: first-builds

full plan: docs/test-plans/first-builds.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/first-builds/Dockerfile --target test .` from the repository root.

| # | Case | Test |
|---|---|---|
| 1 | the job exits 0 and writes the status file | `test_the_job_exits_0_and_writes_the_status_file` |
| 2 | the job logs the skeleton line | `test_the_job_logs_the_skeleton_line` |
| 3 | the job can run again | `test_the_job_can_run_again` |
| 4 | the job still exits 0 when the status file cannot be written | `test_the_job_still_exits_0_when_the_status_file_cannot_be_written` |
| 5 | the settings with a default take the value of the contract | `test_the_settings_with_a_default_take_the_value_of_the_contract` |
| 6 | a missing setting is named | `test_a_missing_setting_is_named` |
| 7 | a missing setting stops the start with a clear message | `test_a_missing_setting_stops_the_start_with_a_clear_message` |

## Later

The cases of the real service come with the branch that builds it. They are listed in the
full plan.
