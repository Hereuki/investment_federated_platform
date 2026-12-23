# Test plan: agent-research

full plan: docs/test-plans/agent-research.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f agents/research/Dockerfile --target test .` from the repository root.
The cases of the runtime itself are in `agents/_runtime/TESTPLAN.md`.

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| 2 | `GET /readyz` answers 503 with `generated: false`: the real runtime (branch 20) needs the team layer of `api/agent-runtime.md` 3, which this image gets in branch 25 | `test_readyz_reports_the_team_layer_not_ready` |
| 3 | the real runtime's answers: a run without ask-service's assertion is 401 `assertion_missing`; an unknown path 404 | `test_the_runtime_answers_as_the_real_runtime` |
| 4 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 5 | the image carries `AGENT_IMAGE=research` | `test_the_image_knows_which_agent_it_is` |
| 6 | the image refuses to run as another agent | `test_the_image_refuses_to_run_as_another_agent` |
| 7 | the team layer is in the image | `test_the_team_layer_is_in_the_image` |

## Source files of the team (checked now)

`contract.yaml`, `projection.yaml`, `templates/`, `questions.yaml`, `instructions.md` and
`agent.yaml` are checked by the semantics checker, together with the files of the other
agents. From the repository root:

```
docker build -f tests/semantics/Dockerfile --target test .
```

`agents/TESTPLAN.md` lists what is checked. Every test question of `questions.yaml` that runs
a template of this agent is run on a sample world and on the generated demo data, and its
expected facts are compared. These are the checks of level L1 of the full plan.

## Later

The cases of the running agent (levels L2 to L4 of the full plan: the compiler, the builder,
the query API and the stack) come with the branches that build them.
