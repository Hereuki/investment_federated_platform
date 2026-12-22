# Test plan: first-builds

Contract: `docs/contracts/api/jobs.md`, section 5. Unit tests in `tests/test_first_builds.py`,
run by `docker build -f services/first-builds/Dockerfile --target test .`.

| Case | Test |
|---|---|
| the eight standing builds of `policy/data.json` are queued (standing, `only_if_no_live_build`, 302400 s) and polled until done or failed; status file in the contract's layout | `test_the_standing_builds_are_queued_and_followed_until_live_or_failed` |
| the registry never answers: exit 0, every build `pending`, `timed_out` true | `test_the_job_exits_0_when_the_registry_never_answers` |
| the status file cannot be written: exit 0 | `test_the_job_still_exits_0_when_the_status_file_cannot_be_written` |
| a missing setting is named | `test_a_missing_setting_is_named` |

The run against the builder through a registry fake is part of the projection builder's slice
check (`services/projection-builder/compose.test.yaml`).
