# Test plan: agent-research

full plan: docs/test-plans/agent-research.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f agents/research/Dockerfile --target test .` from the repository root.
The cases of the runtime itself are in `agents/_runtime/TESTPLAN.md`.

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| 2 | `GET /readyz` answers 200 with `status: ready` and no checks | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 5 | the image carries `AGENT_IMAGE=research` | `test_the_image_knows_which_agent_it_is` |
| 6 | the image refuses to run as another agent | `test_the_image_refuses_to_run_as_another_agent` |
| 7 | the team layer is in the image | `test_the_team_layer_is_in_the_image` |

## Later

The cases of the real agent (its test questions with expected answers) come with the branch
that builds it. They are listed in the full plan.
