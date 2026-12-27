# Test plan: first-builds

Full plan: `docs/test-plans/job-first-builds.md`; job cases 26 to 32 of `docs/contracts/api/jobs.md`.

| Case | Level | Test |
|---|---|---|
| JFB-01 eight builds go live; summary "8 of 8"; exit 0 | L1 | `tests/test_first_builds.py::test_jfb_01_eight_builds_go_live`; exit 0: `test_the_job_exits_0_even_when_the_registry_is_unreachable` |
| JFB-02 one failed, one refused; others not held back | L1 | `test_jfb_02_one_failed_one_refused` |
| JFB-03 a scope already live is skipped ("already live") | L1 | `test_jfb_03_a_live_scope_is_skipped`, `test_case_29_everything_live_already_nothing_queued` |
| JFB-04 registry not reachable yet: waits and retries | L1 | `test_jfb_04_registry_not_reachable_yet`, `test_registry_answers_503_then_serves` |
| JFB-05 a build stays running beyond the limit: "timed out" | L1 | `test_jfb_05_a_build_stays_running`, `test_case_30_registry_down_for_the_whole_time` |
| JFB-06 clean start: 16 builds live, 8 slots assigned and 2 idle per cell | L4 | `agents/_runtime/checks/teams/stack_check.sh`, step 2 (branch 25): the eight standing builds live in each cell from the registry, slots `assigned 8, idle 2` per cell, the banner's "8 of 8" per cell; **passes** on a clean start (`agents/_runtime/checks/teams/README.md`). In L1 `test_jfb_06_clean_start_sixteen_builds` stays an expected failure that points there |
| JFB-07 to JFB-11 | L4 | not run: no script watches the first builds while they run (listed in `docs/design/left-out.md` 6 item 20) |
| JFB-12 | L4 | measured on the clean run of branch 37: the sixteen first builds took 139 s, both cells in parallel, 16 of 16 live (`docs/runbook.md` 3.4) |
| case 31 file always valid JSON, no business content | L1 | `test_case_31_the_file_holds_no_business_content` |
| case 32 only registry-api is called | L1 | `test_case_32_only_the_registry_is_called` |
| a missing setting stops the job | L1 | `test_a_missing_setting_stops_the_job` |
| the real job against the real registry and builder | L2/L3 | `services/projection-builder/checks/l2.sh`, step 6 |

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- JFB-07 to JFB-11: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): no script watches the first builds while they run; it would need an L4 watcher of the registry during a first start.
