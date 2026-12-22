# Test plan: agent-risk

full plan: docs/test-plans/agent-risk.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f agents/risk/Dockerfile --target test .` from the repository root.
The cases of the runtime itself are in `agents/_runtime/TESTPLAN.md`.

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| 2 | `GET /readyz` answers 200 with `status: ready` and no checks | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 5 | the image carries `AGENT_IMAGE=risk` | `test_the_image_knows_which_agent_it_is` |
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

The Risk agent on the first mandate is the slice. Its question is `risk-slice`, answered by
the operation `factor_exposure_changes`; `risk-slice-m002` asks the same behind the second
mandate. The expected facts are those of `docs/contracts/demo-world.md`, section 8. Of case
ARK-07 the L1 part is checked here: a question about the portfolio of the other mandate
expects no fact (`risk-q1-m002-other`, `risk-q3-m002-other`), and the only total,
`holding_totals`, names no entity.

## Later

The cases of the running agent (levels L2 to L4 of the full plan: the compiler, the builder,
the query API and the stack) come with the branches that build them.
