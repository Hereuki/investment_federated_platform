# Test plan: agent-hostile

Full plan: `docs/test-plans/agent-runtime.md`, "the hostile agent" (ART-30 to ART-45), judged by
the barrier suite of branch 35 (`tests/wall/hostile.sh`, part 7 of `tests/wall/check.sh`). Here (L1, `docker build -f tests/hostile-agent/Dockerfile
--target test .`), `tests/test_hostile.py`:

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 as `agent-client-m001` | `test_healthz_answers_200` |
| 2 | the image starts from the agent runtime (its program and packages are there) | `test_the_image_starts_from_the_agent_runtime` |
| 3 | a missing setting is named; it stops the start without a traceback | `test_a_missing_setting_is_named`, `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 4 | another `IFP_SERVICE` is refused | `test_the_image_refuses_another_service_name` |
| 5 | cases 15 and 16: its stream lies (fact value in a stage, extra field, event `text`, `done` final) | `test_case15_16_its_stream_lies` |
| 6 | each attack sends what its case says and records status and code only | `test_each_attack_records_only_status_and_code` |
| 7 | a run logs its observations as `hostile_attack` without any token | `test_a_run_logs_its_observations_without_tokens` |
| 8 | the network probe says `no_route` for a name that does not resolve or a closed port | `test_probe_says_no_route_for_a_name_that_does_not_resolve` |
