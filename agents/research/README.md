# agent-research

The image `ifp/agent-research`: the platform agent runtime (`agents/_runtime`) plus the team layer
of the Research agent. Containers `agent-research-public-<cell>` (no wall) and
`agent-research-rl01-<cell>` (restricted list `RL-<CELL>-01`) run it, one per wall scope. It
answers questions about issuers: profile, peers, suppliers, officers, ESG scores, macro
sensitivities, instruments and, in the restricted-list scope only, deal events. It calls the
query API over **MCP** (`api/agent-runtime.md`, section 2).

## What is in this folder

| Path | What |
|---|---|
| `contract.yaml`, `projection.yaml`, `templates/`, `questions.yaml`, `instructions.md`, `agent.yaml` | the team's source files (`docs/contracts/generated-layout.md`, section 4); the compiler turns them into `generated/` |
| `Dockerfile` | the team layer: `FROM ifp/agent-runtime`, `ENV AGENT_IMAGE=research`, and the six files of `api/agent-runtime.md` section 3, nothing else |
| `tests/` | unit tests of this image (ARS cases) |
| `TESTPLAN.md` | the test cases and the measured runs |

The image holds, besides the runtime: `/app/agent.yaml` and `/app/generated/contracts/research.json`,
`mcp/research.tools.json`, `openapi/research.openapi.json`, `instructions/research.md`,
`questions/research.json` (the routing form, without expected values). The test form
`research.tests.json` never enters it; there is no `team/` folder any more (no program code).

## Settings

Those of the runtime (`agents/_runtime/README.md`). The image sets `AGENT_IMAGE=research` and
refuses to start with another `AGENT_ID`.

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-research-public-<cell>` | `agent-research-public` | `<cell>-public` | `mcp` |
| `agent-research-rl01-<cell>` | `agent-research-rl01` | `<cell>-rl01` | `mcp` |

## Build and test

From the repository root; Docker only. `ifp/agent-runtime` must exist first (`docker compose
build python-base agent-runtime`, or `--build-context ifp/agent-runtime=docker-image://<tag>`).

```
docker build -f agents/research/Dockerfile -t ifp/agent-research .
docker build -f agents/research/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .   # L1
docker build --target test -f compiler/Dockerfile .                 # ARS-01 in full (the compiler)
docker build -f tests/semantics/Dockerfile --target test .          # ARS-02 in full (templates on fixture tables)
sh agents/_runtime/checks/teams/l3.sh                               # L3: the image test, a run through the real container
COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh   # L4 on the running platform
```

## Branch 25: done and deferred

- The team layer is real: every container of both cells reports `generated: true` and starts
  runs. Guided mode plans every routing question of both scopes and both cells to exactly the
  operations and parameters its test expects (L1).
- `questions.yaml`: `research-q4-public` (the deal question in the no-wall scope, no fact) is a
  routing entry too, so the agent of that scope calls `issuer_deal_events` and finds nothing,
  as for any other issuer (ARS-04); the text was in the routing form already. New
  `research-q10` "What do we know about Brightwater Utilities plc?" (the issuer's profile,
  both scopes; ARS-04).
- **The MCP surface of the query API answers 501 until branch 26.** Every operation this agent
  calls is refused with `not_implemented`, so in the running platform its turns end `refused`
  (`operation_failed`) without evidence. The L3 and L4 checks mark exactly that refusal as an
  expected failure (decided from the agent's own log, per run) and pass on their own once
  branch 26 is merged; any other failure is a FAIL. What is checked today: the container,
  the team layer, the plan (the right operation and parameters reach the query API over MCP),
  the run ending `final` at the gateway, and that nothing of the restricted list reaches the
  no-wall scope (ARS-04 barrier part) - see `TESTPLAN.md`.
- `research-q8` (`series_at`) and `research-q9` (`catalog_lookup`) are platform operations:
  501 until branch 26.
- The US containers run the same image with the topology's settings; they start healthy and
  ready. Their stack cases (ARS-03 in the US cell, ARS-12) wait for branches 29 and 36.
