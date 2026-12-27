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
docker build -f tests/semantics/Dockerfile --target test .          # the .yaml and the Cypher rules
sh tests/parity/l2/l2.sh ops sys-sample-dashboard                   # AOP-02 in full (L2: every template on Neo4j against the expected answers)
sh agents/_runtime/checks/teams/l3.sh                               # L3
COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh   # L4
```

## Branch 25: done and deferred

- The team layer is real: both cells' containers report `generated: true` and start runs.
  Guided mode plans every routing question to exactly what its test expects (L1).
- `questions.yaml`: new `ops-q6`/`ops-q6b` "Where is fund FND-<CELL>-0001 domiciled and which
  regime applies?" (AOP-07: `fund_profile` and `fund_regulation` of one fund, named by its id
  as the regional funds must be).
- **Branch 26: the MCP surface and `catalog_lookup` answer**; the L3 runs and the L4 suite have
  no expected failure left. AOP-05 ("Is there a data product for restricted list RL-EU-01?") passes today: no operation is
  chosen, so nothing confirms or denies, and the answer is the nothing-found sentence.
- **The contract gaps, closed in branch 26.** AOP-04 "Which data products are stale?":
  `catalog_lookup` has the kind `stale` (`api/query-api.md` 6.5; `GET /v1/products?stale=true`
  at the catalog); test question `ops-q7` (in eu-public the list is empty: measured). AOP-06
  "Which builds are live?": no operation lists builds on purpose (an agent learns a build only
  from its own envelopes); the test plan's expectation is now "no operation, nothing found, no
  walled scope named" (L4 special case). AOP-08: `ops-q8` (lineage of the walled
  `derived.factor_exposures`: 404 in eu-public, no input named). AOP-12: the score is shown
  (`ops-q3`); no operation is refused for quality (the contracts flag it in the reader). AOP-09:
  the L4 check's step 5b.
- Not here: AOP-10 (29), AOP-11 (36). The US container starts
  healthy and ready; its stack cases wait for branch 36.
