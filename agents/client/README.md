# agent-client

The image `ifp/agent-client`: the platform agent runtime (`agents/_runtime`) plus the team layer of
the Client agent. Containers `agent-client-m001-<cell>` and `agent-client-m002-<cell>` run it,
one per mandate. It answers questions about one mandate's client and contact (personal data),
the mandate's restrictions, regulation, objective and portfolio, and the stewardship
engagements behind no wall. It calls the query API over REST.

## What is in this folder

| Path | What |
|---|---|
| `contract.yaml`, `projection.yaml`, `templates/`, `questions.yaml`, `instructions.md`, `agent.yaml` | the team's source files (`docs/contracts/generated-layout.md`, section 4); the compiler turns them into `generated/` |
| `Dockerfile` | the team layer: `FROM ifp/agent-runtime`, `ENV AGENT_IMAGE=client`, and the six files of `api/agent-runtime.md` section 3, nothing else |
| `tests/` | unit tests of this image (ACL cases) |
| `TESTPLAN.md` | the test cases and the measured runs |

The image holds, besides the runtime: `/app/agent.yaml` and `/app/generated/contracts/client.json`,
`mcp/client.tools.json`, `openapi/client.openapi.json`, `instructions/client.md`,
`questions/client.json` (the routing form, without expected values). The test form
`client.tests.json` never enters it; there is no `team/` folder any more.

## Settings

Those of the runtime (`agents/_runtime/README.md`). The image sets `AGENT_IMAGE=client` and
refuses to start with another `AGENT_ID`.

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-client-m001-<cell>` | `agent-client-m001` | `<cell>-m001` | `rest` |
| `agent-client-m002-<cell>` | `agent-client-m002` | `<cell>-m002` | `rest` |

## Build and test

From the repository root; Docker only. `ifp/agent-runtime` must exist first.

```
docker build -f agents/client/Dockerfile -t ifp/agent-client .
docker build -f agents/client/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .   # L1
docker build --target test -f compiler/Dockerfile .                 # ACL-01 in full
docker build -f tests/semantics/Dockerfile --target test .          # the .yaml and the Cypher rules
sh tests/parity/l2/l2.sh client                                     # ACL-02 in full (L2: every template on Neo4j against the expected answers)
sh agents/_runtime/checks/teams/l3.sh                               # L3
COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh   # L4
```

## Branch 25: done and deferred

- The team layer is real: every container of both cells reports `generated: true` and answers.
  In the running platform every test question of both mandates is answered, filed and
  verified with citations from the envelopes (ACL-03), as `clara.client` (M-EU-001) and
  `chen.client` (M-EU-002).
- `questions.yaml`: the ACL-04 question "Who is the client of this mandate and what are its
  restrictions?" names no mandate, so it is a routing entry pair per mandate scope
  (`client-q6`/`client-q6b`, `client-q6-m002`/`client-q6b-m002`): the scope decides the
  mandate through the entry's parameters. `client-q1-m002-other` and `client-q3-other` (the
  other mandate, no fact) are routing entries too, and the new `client-q2-other` (the other
  mandate's client, no fact; ACL-05): asked in words, the agent asks its view for the other
  mandate's id and finds nothing, instead of a `semantic_search` (which answered 501 before
  branch 26; since then it answers, but the routing entry still wins).
- No demo client manager holds both mandates (`deploy/keycloak/demo-users.yaml`), so the
  pinning part of ACL-05 (a new context starts a new conversation) is shown with `rob.risk`,
  who does; the other part with `clara.client`.
- Not here: ACL-07, ACL-08 (L4 in `services/oversight-service/checks/stack_check.sh`, branch 31),
  ACL-09 (29), ACL-11 (37). ACL-12 and ACL-13 (branch 32) are cases of the portal and ask-service:
  L1 in `portal/api/tests/test_history.py`, L4 in `portal/api/checks/history_check.sh`. The US
  containers start healthy and ready with the same image; their stack cases wait for branch 36.
