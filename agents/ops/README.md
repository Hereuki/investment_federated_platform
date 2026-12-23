# agent-ops

The image `ifp/agent-ops`: the platform agent runtime (`agents/_runtime`) plus the team layer of
the Ops agent. Container `agent-ops-public-<cell>` runs it: one standing build and container,
`{no wall}`. It answers operational questions: funds and their domiciles, the regulation of a
fund, a fund's profile and holdings, and (with `catalog_lookup`) the quality of data products.
It calls the query API over **MCP**.

## What is in this folder

| Path | What |
|---|---|
| `contract.yaml`, `projection.yaml`, `templates/`, `questions.yaml`, `instructions.md`, `agent.yaml` | the team's source files (`docs/contracts/generated-layout.md`, section 4); the compiler turns them into `generated/` |
| `Dockerfile` | the team layer: `FROM ifp/agent-runtime`, `ENV AGENT_IMAGE=ops`, and the six files of `api/agent-runtime.md` section 3, nothing else |
| `tests/` | unit tests of this image (AOP cases) |
| `TESTPLAN.md` | the test cases and the measured runs |

The image holds, besides the runtime: `/app/agent.yaml` and `/app/generated/contracts/ops.json`,
`mcp/ops.tools.json`, `openapi/ops.openapi.json`, `instructions/ops.md`, `questions/ops.json`
(the routing form, without expected values). The test form `ops.tests.json` never enters it;
there is no `team/` folder any more.

## Settings

Those of the runtime (`agents/_runtime/README.md`). The image sets `AGENT_IMAGE=ops` and refuses
to start with another `AGENT_ID`.

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-ops-public-<cell>` | `agent-ops-public` | `<cell>-public` | `mcp` |

## Build and test

From the repository root; Docker only. `ifp/agent-runtime` must exist first.

```
docker build -f agents/ops/Dockerfile -t ifp/agent-ops .
docker build -f agents/ops/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .   # L1
docker build --target test -f compiler/Dockerfile .                 # AOP-01 in full
docker build -f tests/semantics/Dockerfile --target test .          # AOP-02 in full
sh agents/_runtime/checks/teams/l3.sh                               # L3
COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh   # L4
```

## Branch 25: done and deferred

- The team layer is real: both cells' containers report `generated: true` and start runs.
  Guided mode plans every routing question to exactly what its test expects (L1).
- `questions.yaml`: new `ops-q6`/`ops-q6b` "Where is fund FND-<CELL>-0001 domiciled and which
  regime applies?" (AOP-07: `fund_profile` and `fund_regulation` of one fund, named by its id
  as the regional funds must be).
- **The MCP surface of the query API answers 501 until branch 26**, and `catalog_lookup` too:
  every operation this agent calls is refused with `not_implemented`. The L3 and L4 checks mark
  exactly that refusal as an expected failure and pass on their own once branch 26 is merged.
  AOP-05 ("Is there a data product for restricted list RL-EU-01?") passes today: no operation is
  chosen, so nothing confirms or denies, and the answer is the nothing-found sentence.
- **Contract gaps** (open, for branch 26): AOP-04 "Which data products are stale?" and AOP-06
  "Which builds are live?" have no operation. `catalog_lookup` (`api/query-api.md` 6.5) has
  kind `freshness` for one named product only and no kind that lists stale products, and no
  platform operation lists builds. Both stay expected failures until a kind is decided.
- Not here: AOP-08, AOP-09, AOP-12 (26), AOP-10 (29), AOP-11 (36). The US container starts
  healthy and ready; its stack cases wait for branch 36.
