# The checks of the five agent teams (branch 25)

The level L3 and L4 checks of `agents/research`, `risk`, `client`, `trading` and `ops`. They live
under the runtime's folder because they are platform checks of every team image, and because
`agents/` holds the five agent folders and nothing else (the semantics checker enforces it).

| File | What |
|---|---|
| `l3.sh`, `compose.test.yaml`, `run_check.py` | L3 in a throw-away project (`ifp-t25`): the image test of all five team images and one run per new team through its real container |
| `stack_check.sh`, `stack_check.py` | L4 on the running platform: every test question of the EU agents through ask-service, JFB-06, the cases that need more than one entry, ACL-06, ACL-14, ACL-15, the memory of the agent containers, the audit trail |

## Serial, with one concurrency step (branch 26)

Both checks ask their questions strictly one after another: one agent, one question at a time,
each turn (or run) followed to its `done` before the next is asked, and no turns of two agents
overlap. A failure then belongs to one question, the logs of one turn are not mixed with
another's, and the memory of a container shows what one run costs. Concurrency is measured in
exactly one place, labelled as such: step 7 of the L4 check, after the serial part, runs two turns
at once on one MCP container (`agent-research-public-eu`) and then two at once on one REST
container (`agent-client-m001-eu`), and reads the memory peak, how often the limit was hit, and
whether anything was killed or restarted (`AGENT_MAX_CONCURRENT_RUNS` is 2).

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
   `MAYBE`; since branch 26 only `latest_value` (30), `request_build` (27) and the other-region
   form (34) can still be such a 501; the script reads the turn's run id (`ask.turn`) and the agent container's own log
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
5b. ARS-09, ARS-10, AOP-09 (branch 26), in `agent-research-public-eu` and `agent-ops-public-eu`
   themselves: the MCP tool list is the contract's operations and its platform operations; one
   operation through the agent's own MCP client and over REST gives the same envelope body.
   And the special case AOP-06 ("Which builds are live?": no operation, nothing found, no
   walled scope named) in step 3.
6. ACL-14: `pg_dump` of each live Client build's schema in `serving-db-eu` holds no
   `WALLMARK-RLEU01-D8T5`; the Research `eu-rl01` build does (the search works); no Client
   build's walls hold a restricted list.
7. The one concurrency step: two turns at once on `agent-research-public-eu` (MCP), then on
   `agent-client-m001-eu` (REST); then the memory peak (cgroup `memory.peak`) of each of the 16
   agent containers, how often the limit was hit, OOM kills and restarts.
8. `audit-service-eu`: `python -m app.cli verify` intact.

## Measured (branch 25, the development machine: Windows 11, Docker Desktop, 12 CPUs, 64 GB)

L1 (`docker build -f agents/<agent>/Dockerfile --target test ...`): risk 32 passed, 6 expected to
fail; research 38 / 9; client 31 / 6; trading 25 / 9; ops 25 / 7; the runtime 128 / 29 (its
Dockerfile checks of the other four agents pass now); first-builds 12 / 1. The compiler check and
the semantics checker (3082 passed, 7 skipped) pass with the new test questions.

L3 (`l3.sh`, project `ifp-t25`): every step ok, the project removed afterwards (0 containers, 0
volumes, its images removed). first-builds-eu made the eight EU builds 232 s after the start.
The image test: each of the five images adds 12 paths (agent.yaml, the five generated files and
their folders) to `ifp/agent-runtime` and removes none. Client and Trading: three runs in a row
each, final, one envelope verified, the test form's facts, one citation per fact. Research and
Ops: three runs each, final at the gateway, the operation refused over MCP with
`not_implemented` (expected failure until 26). Memory peaks (`memory.peak`, page cache included):
research and ops 103 MiB (an MCP run), client and trading 72 MiB; idle 44 MiB; nothing killed.

The full platform (project `ifp-main`, every volume new but `ifp-main_models`,
`IFP_LOCAL_ROUTE=stub`): `docker compose up --build -d` returned after 352 s, `welcome` exited 0
at 354 s (`Views built: EU 8 of 8 live    US 8 of 8 live`), every container healthy or done with
exit code 0. `stack_check.sh` (the last of three runs on that platform): no FAIL in 322 s - 167
ok, 29 xfail. All 16 agent containers
healthy and ready with `generated: true`; JFB-06 ok in both cells (8 standing builds live, slots
`assigned 8, idle 2`). Risk 13 questions and Client 15 questions answered, filed, verified
(e.g. `risk-slice` 8 facts / 8 citations, `client-q6`+`q6b` 3 / 3, `client-q5` 6 / 6); Trading
5 of 7 (`trading-q2` 1 / 1 with the `series_at` part and `trading-q3` expected to fail, 26 and
30); Research 20 questions and Ops 7 expected to fail (MCP 501, 26), with the barrier checks of
ARS-04 holding. ACL-06: at the US portal `clara.client` gets an empty context list and a turn for
eu-m001 is 403 `not_entitled`. ACL-14: both Client builds hold the deal marker 0 times, the
Research rl01 build 2 times. ACL-15: 404 `not_found` twice, the own operation 200 with 2 facts.

Memory after the whole check, with two turns at once on one container of each surface
(`memory.peak` / times at the limit / `oom_kill`): agent-research-public-eu and
agent-ops-public-eu 128 MiB / 386 and 385 / 0 (page cache taken back at the limit; about 85 MiB
anonymous sampled during the two MCP runs, 13 MiB idle); agent-research-rl01-eu 105 / 0 / 0;
agent-client-m001-eu 102 / 0 / 0 (two REST runs at once); the other EU containers 73 to 77; the
US containers, idle, 66 to 68. No container was OOM-killed or restarted. The two MCP runs at
once are the tight case: branch 26 measures it again with real MCP answers
(`docs/contracts/CHANGES-AFTER-REVIEW.md` 4.5).

The regressions on the same platform afterwards: `services/welcome/checks/stack_check.sh` (run
first, before any turn), `deploy/images/edge/checks/stack_check.sh`, `s1_browser.sh`,
`portal/api/checks/slice_check.sh`, `services/ask-service/checks/slice_check.sh`,
`agents/_runtime/checks/slice_check.sh`, `services/query-api/checks/slice_check.sh`, the Keycloak
stack test: all ok; `python -m app.cli verify` intact in both cells. `docker compose down`: 53 s.

## Measured (branch 26, the same machine; branches 29 and 33 ran their own throw-away projects at the same time)

L3 (`l3.sh`, project `ifp-t25`, with the real embedding server of `services/query-api/compose.test.yaml`):
every step ok in 8 min 29 s, the project removed. Research and Ops: three runs each answered
over MCP, envelopes verified, 33 ok lines per team and no xfail left; Client and Trading 33 ok.
Memory peaks: research and ops 103 MiB (one MCP run at a time), client and trading 72 MiB.

L4 on the full platform (`ifp-main`, new volumes but `ifp-main_models`): no FAIL in 8 min 49 s -
204 ok, 1 xfail (`trading-q3`, `latest_value`, branch 30). Research 40 entries, Ops 18 (with
`ops-q7` stale and `ops-q8` lineage, both empty in eu-public as expected), AOP-05 and AOP-06
answered with the nothing-found sentence and no operation, ARS-09/ARS-10/AOP-09 in the agents'
own containers (the same body through the agent's MCP client and over REST: issuer_peers 2 facts,
funds_by_domicile 2 facts). The concurrency step: two turns at once answered on both containers;
`agent-research-public-eu` (MCP) peaked at the 128 MiB limit and the kernel took page cache back
there 205 to 363 times in three runs, `oom_kill` 0, no restart; `agent-client-m001-eu` (REST) 102
MiB, 0 times at the limit; the other EU containers 74 to 107 MiB, US (idle) 67 to 70. Nothing was
killed, so the limit stays 128 MiB. `python -m app.cli verify`: intact (2502 events).

Found and fixed in the check by that run: a crash inside a phase (a Python traceback) was not
counted as a failure (it is now, in every phase); ARK-07's "own totals or nothing" now allows other
facts of the same view, which the guided plan adds once `semantic_search` answers (it finds ids by
a search), and still refuses any fact of M-EU-002.
