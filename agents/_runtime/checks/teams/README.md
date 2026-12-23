# The checks of the five agent teams (branch 25)

The level L3 and L4 checks of `agents/research`, `risk`, `client`, `trading` and `ops`. They live
under the runtime's folder because they are platform checks of every team image, and because
`agents/` holds the five agent folders and nothing else (the semantics checker enforces it).

| File | What |
|---|---|
| `l3.sh`, `compose.test.yaml`, `run_check.py` | L3 in a throw-away project (`ifp-t25`): the image test of all five team images and one run per new team through its real container |
| `stack_check.sh`, `stack_check.py` | L4 on the running platform: every test question of the EU agents through ask-service, JFB-06, the cases that need more than one entry, ACL-06, ACL-14, ACL-15, the memory of the agent containers, the audit trail |

## L3 - `sh agents/_runtime/checks/teams/l3.sh`

Lays `compose.test.yaml` over `services/query-api/compose.test.yaml` (the real platform around
the query API, the eight EU builds) and `agents/_runtime/compose.test.yaml` (the real gateway
with the stub, `agent-risk-m001-eu`, the test client `ask` that plays ask-service). Adds the four
new images and `agent-research-public-eu`, `agent-client-m001-eu`, `agent-trading-m001-eu`,
`agent-ops-public-eu`, configured as the cell configures them (128 MiB without swap, read-only,
uid 10001, the agent network only). No published port, no host folder; everything is named
`ifp-t25...` and removed at the end (`KEEP=1` keeps it; `sh l3.sh down` removes it).

Steps: 0 the image test for each of the five images (no volume declared; the files added to
`ifp/agent-runtime` are exactly `agent.yaml` and the five generated files of the agent - no
`team/`, no test form -, nothing removed; the runtime's command, user and entry point; one
variable more, `AGENT_IMAGE`); 1 start, first-builds, health; 2 `/readyz`; 3 per new team three
runs in a row on the same container with a fresh session and run each (`run_check.py`: session
at session-service, build at registry-api, run at the gateway, the agent's stream, the answer of
record with its envelopes verified and compared with the test form, citations, the session
closed and the token refused afterwards); 4 read-only root, uid, `/tmp`, memory peak; 5 logs
without content; 6 exit code 0 on stop.

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

After `IFP_LOCAL_ROUTE=stub docker compose up --build -d` and the welcome banner. It needs the
stub (it checks `LOCAL_ROUTE`). `AGENTS=client,trading` limits steps 3 to 6 to those agents.

1. The 16 agent containers (both cells): healthy; `/readyz` ready with `generated: true`.
2. JFB-06: per cell the eight standing builds live (registry, `reg.build`), slots
   `assigned 8, idle 2` (`reg.slot`), and the banner's `EU 8 of 8 live    US 8 of 8 live`.
3. Every test question (routing or publish test) of every EU agent and scope, one turn per
   question text, as the person who owns the context, with the agent named: risk `rob.risk`
   (eu-m001, eu-m002), client `clara.client` (eu-m001) and `chen.client` (eu-m002), trading
   `tom.trader` (eu-m001), research `ravi.research` (eu-public: no RL entitlement) and
   `rita.research` (eu-rl01), ops `olga.ops` (eu-public). Each turn: `POST /v1/turns` 201,
   routed to the agent, `done` answered with evidence verified, a receipt whose audit reference
   is done's (filed), the operations called are the entries' in order, an envelope per entry
   holding every expected fact (and `fact_count`), one verified citation per fact, every
   statement in the answer, no `must_not_contain` text in the stream. Then ARK-05, ARK-06,
   ARK-07, ARK-10, ACL-04, ACL-05, ACL-14 (the answer), ARS-04, ARS-07, AOP-05.
   **Expected failures, decided per run.** An entry whose operation gave no envelope is printed
   `MAYBE`; the script reads the turn's run id (`ask.turn`) and the agent container's own log
   (`operation_called`): when the query API refused exactly those operations with
   `not_implemented`, the line becomes `xfail` with the branch that builds them (the MCP surface,
   `semantic_search`, `series_at`, `catalog_lookup`: 26; `latest_value`: 30); anything else is a
   `FAIL`. Once that branch is merged the same entry passes with no change here.
4. ACL-06: `clara.client` at the US portal (`portal-us`): no EU context, a turn for `eu-m001`
   refused.
5. ACL-15: a session of the Client agent in eu-m001 (opened in `ask-service-eu` as ask-service
   opens one); in `agent-client-m001-eu` itself, with its own key: `POST /v1/research/issuer_peers`
   and `POST /v1/client/issuer_peers` are 404 `not_found` (never an empty answer), the Client's
   own `mandate_restrictions` answers; the session closed.
6. ACL-14: `pg_dump` of each live Client build's schema in `serving-db-eu` holds no
   `WALLMARK-RLEU01-D8T5`; the Research `eu-rl01` build does (the search works); no Client
   build's walls hold a restricted list.
7. The memory peak (cgroup `memory.peak`) of each of the 16 agent containers, OOM and restarts.
8. `audit-service-eu`: `python -m app.cli verify` intact.

## Measured

See the agents' `TESTPLAN.md` (the measured runs of branch 25).
