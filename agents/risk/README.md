# agent-risk

The image `ifp/agent-risk`: the platform agent runtime (`agents/_runtime`) plus the team layer
of the Risk agent. Containers `agent-risk-m001-<cell>` and `agent-risk-m002-<cell>` run it, one
per wall scope. The Risk agent on `eu-m001` is the slice: "Which factor exposures moved most this
week in mandate M-EU-001?", answered by `factor_exposure_changes` with the portfolio
`PRT-EU-M001`.

## What is in this folder

| Path | What |
|---|---|
| `contract.yaml`, `projection.yaml`, `templates/`, `questions.yaml`, `instructions.md`, `agent.yaml` | the team's source files (`docs/contracts/generated-layout.md`, section 4); the compiler turns them into `generated/` |
| `Dockerfile` | the team layer: `FROM ifp/agent-runtime`, `ENV AGENT_IMAGE=risk`, and the six files of `api/agent-runtime.md` section 3, nothing else |
| `tests/` | unit tests of this image (ARK cases) |
| `TESTPLAN.md` | the test cases |

The image holds, besides the runtime: `/app/agent.yaml` and `/app/generated/contracts/risk.json`,
`mcp/risk.tools.json`, `openapi/risk.openapi.json`, `instructions/risk.md`, `questions/risk.json`
(the routing form, without expected values). The test form `risk.tests.json` never enters it.

## Settings

Those of the runtime (`agents/_runtime/README.md`). The image sets `AGENT_IMAGE=risk` and refuses
to start with another `AGENT_ID`.

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-risk-m001-<cell>` | `agent-risk-m001` | `<cell>-m001` | `rest` |
| `agent-risk-m002-<cell>` | `agent-risk-m002` | `<cell>-m002` | `rest` |

## Build and test

From the repository root; Docker only. `ifp/agent-runtime` must exist first (`docker compose
build`, or `--build-context ifp/agent-runtime=docker-image://<tag>`).

```
docker build -f agents/risk/Dockerfile -t ifp/agent-risk .
docker build -f agents/risk/Dockerfile --target test .              # L1 (ARK cases of this image)
docker build --target test -f compiler/Dockerfile .                 # ARK-01 in full (the compiler)
docker build -f tests/semantics/Dockerfile --target test .          # the .yaml and the Cypher rules
sh tests/parity/l2/l2.sh risk                                       # ARK-02 in full (L2: every template on Neo4j against the expected answers)
sh agents/_runtime/checks/l3.sh                                     # L3: the slice through the real container
```

## Branch 20: done and deferred

- Built and tested: the EU container `agent-risk-m001-eu` (L1, L3 and the platform's slice
  check).
- `agent-risk-m002-<cell>` and the US pair `agent-risk-m001-us`, `agent-risk-m002-us` run the
  same image with the settings of the table above (the routing tests of ARK-02 cover the four
  scopes and cells); they are not run in this branch's stack tests. Their stack cases (ARK-04,
  ARK-05) are branch 25.

## Branch 25

- ARK-04 to ARK-07 and ARK-10 run on the running platform in
  `agents/_runtime/checks/teams/stack_check.sh` (both EU scopes, as `rob.risk`); the L1 parts
  are in `tests/test_risk.py`. All four containers of both cells start ready.
- `questions.yaml`: the entries about the other mandate route too (`risk-q1-m002-other`,
  `risk-q3-m002-other`, new `risk-q1-other`), so a question naming the other mandate is planned
  to that mandate's portfolio and finds nothing (`TESTPLAN.md`).
