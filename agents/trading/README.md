# agent-trading

The image `ifp/agent-trading`: the platform agent runtime (`agents/_runtime`) plus the team layer
of the Trading agent. Container `agent-trading-m001-<cell>` runs it: one standing build and
container, `{M-<CELL>-001}`. It answers questions about the mandate's positions, the instruments,
their issuers and the venues they trade on, and (with the platform operations) price history and
the latest price. It calls the query API over REST.

## What is in this folder

| Path | What |
|---|---|
| `contract.yaml`, `projection.yaml`, `templates/`, `questions.yaml`, `instructions.md`, `agent.yaml` | the team's source files (`docs/contracts/generated-layout.md`, section 4); the compiler turns them into `generated/` |
| `Dockerfile` | the team layer: `FROM ifp/agent-runtime`, `ENV AGENT_IMAGE=trading`, and the six files of `api/agent-runtime.md` section 3, nothing else |
| `tests/` | unit tests of this image (ATR cases) |
| `TESTPLAN.md` | the test cases and the measured runs |

The image holds, besides the runtime: `/app/agent.yaml` and `/app/generated/contracts/trading.json`,
`mcp/trading.tools.json`, `openapi/trading.openapi.json`, `instructions/trading.md`,
`questions/trading.json` (the routing form, without expected values). The test form
`trading.tests.json` never enters it; there is no `team/` folder any more.

## Settings

Those of the runtime (`agents/_runtime/README.md`). The image sets `AGENT_IMAGE=trading` and
refuses to start with another `AGENT_ID`.

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-trading-m001-<cell>` | `agent-trading-m001` | `<cell>-m001` | `rest` |

## Build and test

From the repository root; Docker only. `ifp/agent-runtime` must exist first.

```
docker build -f agents/trading/Dockerfile -t ifp/agent-trading .
docker build -f agents/trading/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .   # L1
docker build --target test -f compiler/Dockerfile .                 # ATR-01 in full
docker build -f tests/semantics/Dockerfile --target test .          # the .yaml and the Cypher rules
sh tests/parity/l2/l2.sh trading                                    # ATR-02 in full (L2: every template on Neo4j against the expected answers)
sh agents/_runtime/checks/teams/l3.sh                               # L3
COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh   # L4
```

## Branch 25: done and deferred

- The team layer is real: both cells' containers report `generated: true` and answer. In the
  running platform every test question is asked as `tom.trader` (ATR-03): the template
  operations are answered, filed and verified with citations; the venue comes from reference
  data (ATR-11).
- The routing form holds two platform operations: `series_at` (`trading-q2b`, the last close)
  answers since branch 26, `latest_value` (`trading-q3`) answers 501 until branch 30. The runtime had
  refused any routing entry naming a platform operation; it now takes them (generated-layout.md
  4.5 allows them for `routing`), see `agents/_runtime/README.md`. The stack check marks
  exactly those 501 refusals as expected failures.
- `trading-q1-other` (the other mandate's portfolio, no fact) is a routing entry too.
- Branch 30 built `latest_value` (trading-q3) and the live store; ATR-04 to ATR-07 run on the
  platform in `services/tick-ingest/checks/stack_check.sh` (they pass on the full stack, integration
  of phase D; ATR-05's series half is an expected failure on the stub route), and so does ATR-08
  (series_at, 26) in its step 7. Not here: ATR-13 (projection-builder), ATR-12 (29), ATR-09, ATR-10 (36: the demo
  has no EU trader without M-EU-001 or with M-EU-002 only). The US container starts healthy and
  ready; its stack cases wait for branch 36.
