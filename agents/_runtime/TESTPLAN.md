# Test plan: agent-runtime

Full plan: `docs/test-plans/agent-runtime.md` (ART-xx); the contract's cases:
`docs/contracts/api/agent-runtime.md`, section 10 (case n).

## L1 - `docker build -f agents/_runtime/Dockerfile --target test .`

Strict stand-ins for the gateway and the query API on the loopback (`tests/fakes.py`); each run
is a real process.

| Case | Test |
|---|---|
| ART-01, case 2 (REST part) | `test_runs.py::test_art01_model_mode_calls_the_requested_operation_and_hands_back_the_envelope_unchanged` |
| ART-02, case 1 | `test_runs.py::test_art02_guided_slice_question_picks_factor_exposure_changes_with_the_portfolio`, `test_art02_a_question_of_another_scope_or_cell_is_never_matched`; `test_plan.py` (the choice itself) |
| ART-03 | `test_runs.py::test_art03_a_question_matching_no_template_calls_nothing`, `test_art03_a_matching_question_without_an_identifier_guesses_no_parameter` (since branch 39 the gateway refuses such a run `no_approved_query`: `services/llm-gateway` `test_runs.py::test_no_approved_query_*`) |
| branch 39, time fixed (ATR-05) | `test_plan.py::test_a_fixed_time_pair_takes_the_entry_written_for_it`, `test_the_latest_time_pair_never_takes_an_entry_for_an_earlier_date`, `test_a_fixed_time_pair_without_an_entry_for_it_takes_the_latest_entries`; `test_runs.py::test_the_token_s_time_mode_picks_the_routing_entry_written_for_it` (the token's `tp.mode`, not the body's) |
| branch 39, plain variants (plan item C) | `test_plan.py::test_plain_variants_are_the_same_word`, `test_a_plural_in_the_question_meets_a_singular_in_a_routing_entry` |
| ART-04 | `test_runs.py::test_art04_a_tool_outside_the_contract_is_never_called` |
| ART-05, case 7 | `test_runs.py::test_art05_a_refusal_of_the_query_api_is_handed_back_with_its_reason`, `test_case7_validation_failed_in_model_mode_is_handed_back_under_its_request_id` |
| ART-06, case 6 | `test_runs.py::test_art06_cancel_a_run_in_progress`, `test_case6_cancel_an_unknown_run_is_404` |
| ART-07, case 10 | `test_runs.py::test_art07_two_runs_one_after_the_other_share_nothing` |
| ART-08 | `test_runs.py::test_art08_*` (no assertion; another service; another container's audience) |
| ART-09, case 4 | `test_runs.py::test_art09_*`, `test_case4_*` (another agent, scope, holder; expired; foreign key; other cell; run id; shape) |
| ART-10, case 3 | `test_runs.py::test_art10_*` (REST and MCP against the same stand-in; MCP refusals) |
| ART-11 | `test_runs.py::test_art11_*` (no write outside /tmp; a run writes no file); in the container: `checks/l3.sh` step 5 |
| case 5 | `test_runs.py::test_case5_the_same_run_twice_and_a_third_run_at_once` |
| case 5 | `test_runs.py::test_case5_a_consumer_that_stops_reading_at_done_frees_the_place` (branch 22: a run's place is freed before `done` is handed out; ask-service stops reading at `done`, and the place stayed taken, so the third question to a container was refused 429 `agent_busy`) |
| case 8 | `test_runs.py::test_case8_the_gateway_refuses_no_model_permitted` |
| case 9 | `test_runs.py::test_case9_*` (every routing question of the scope: stream and logs) |
| case 11 | `test_team_layer.py` (the Dockerfiles of all five agents - since branch 25 the other four are real team layers too; a layer beyond its limits is not ready and starts no run) |
| routing entries of platform operations (branch 25) | `test_plan.py::test_every_team_layer_loads_with_its_platform_operation_entries`, `test_a_platform_operation_entry_is_chosen_by_the_same_question_only`, `test_a_routing_entry_naming_an_operation_outside_the_contract_is_still_refused` |
| failure behaviour (section 9) | `test_runs.py`: gateway unreachable, query API unreachable, session closed, time limit, `max_steps`, cross region, 413 in both modes |
| settings, health | `test_settings.py` |
| guided mode with the real local model (branch 28): the step time-out is longer than the gateway's local step limit; one step plus the operations fit the run and turn limits; the hand-back comes before the one step | `test_local_route.py` |

## L2 and L3 - `sh agents/_runtime/checks/l3.sh`

| Case | Step |
|---|---|
| case 11, the image test | 0: `ifp/agent-risk` = `ifp/agent-runtime` + the six files of section 3; same command, user, environment but `AGENT_IMAGE` |
| ART-12 (L3) | 3: the slice question through the real gateway and the real agent container |
| two runs at once, memory | 4 |
| ART-11 in the container | 5 |
| ART-13, in small | 6: the agent's log |
| start order, stop | 7, 8 |

On the running platform: `sh agents/_runtime/checks/slice_check.sh` (ART-12), with either local
route (branch 28): `stub` checks every statement in order; `llama` checks LLM-32 and ARK-12 on the
real model's answer (model record, citations in the envelope, every figure in its facts). The
llama run passes on the full stack (integration of phase D; `tests/local-model/checks/stack_check.sh` calls
it too).

## The five teams (branch 25) - `checks/teams/`

`sh agents/_runtime/checks/teams/l3.sh` (L3, project `ifp-t25`): the image test for all five team
images, one run of each new team through its real container, three in a row; and
`sh agents/_runtime/checks/teams/stack_check.sh` (L4, on the running platform): every test
question of the EU agents through ask-service, JFB-06, the cross-entry cases. The cases and the
measured runs: `checks/teams/README.md` and the agents' `TESTPLAN.md`.

## Later

`tests/test_later_branches.py`: ART-13 (L4) and ART-30 to ART-45 (the hostile agent) are cases of
the barrier suite (branch 35): `tests/wall/check.sh` part 6 (ART-13), part 2 (ART-41, ART-42 from every
agent network) and part 7 with `--hostile` (ART-30 to ART-45 through the hostile image); results in
`tests/wall/TESTPLAN.md`. Here, without a platform, they stay strict expected failures naming those parts. ART-12 is there too,
as the L1 form of an L3 case (expected to fail without a cell).
