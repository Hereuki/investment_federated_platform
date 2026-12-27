# Test plan: wall-tests (the barrier suite)

Branch 35 `feat/proof-barrier-and-contract-tests`. The suite runs on the running platform:
`sh tests/wall/check.sh` (all parts) or the job alone, `docker compose --profile test run --rm
wall-tests-<cell>` (part 1). The cases come from design section 14 ("blocked by construction"),
every barrier case of `docs/test-plans/` and of the elements' TESTPLAN.md files, the hostile
agent's cases and the marker search. Each line the suite prints names its case.

## L1 (`docker build -f tests/wall/Dockerfile --target test .`, `tests/test_parts.py`)

| # | Case | Test |
|---|---|---|
| 1 | a missing setting is named; it stops the job without a traceback; another `IFP_SERVICE` is refused | `test_a_missing_setting_*`, `test_the_image_refuses_another_service_name` |
| 2 | the markers are those of the seed data (18: 12 wall markers, 6 residency markers); a number is found only whole (`710001.11000000` yes, `1710001.11` no); the hostile agent's fake markers are not markers | `test_the_markers_*`, `test_a_marker_is_found_only_whole` |
| 3 | where a marker may be: record-db its own cell; live-db the M-<R>-001 mark; a build only its scope's walls; nowhere else | `test_where_a_marker_may_be` |
| 4 | the layout is the topology (Compose files rendered from it); every named case has sources and targets in both cells | `test_the_layout_is_the_topology`, `test_every_named_case_*` |
| 5 | the network plan asks strangers, peers, addresses; probe and judge find a name that resolves, an address that opens, the internet | `test_the_plan_*`, `test_the_probe_and_the_judge_find_a_leak` |
| 6 | the job passes against a platform that refuses as `tokens.md` 1.2 says, fails when a service answers 200; the standard error body | `test_the_job_*`, `test_the_standard_error_body` |
| 7 | the store search is read-only and covers every table; the store and log judges | `test_the_store_*`, `test_the_log_judge` |
| 8 | the hostile judge: every attempt refused, the probes, the turns' lies, run 3 | `test_the_hostile_judge` |

## Part 1: the job `wall-tests-<cell>` (both cells)

| Case | What | Expected |
|---|---|---|
| W1 refusal `<service>` | every route of the 13 services on `<cell>-control` and `<cell>-front` (`app/endpoints.py`), without an assertion, with its own, with one in another service's name; also session-service case 9 and query-api case 5 (`wall-tests` identity) | 401 `assertion_missing` / 403 `caller_not_allowed` / 401 `assertion_invalid`, or 404/405 for a route not served in that mode; never 2xx or 5xx; always the standard error body |
| W2 assertion checks `<service>` | wrong audience, other cell, expired, lifetime over 60 s, other path, other method, no signature, not a token, replayed | the code of `tokens.md` 1.2 for each |
| W3 | five writes to opa's policies and data | 4xx each |
| W4 | from control and front: names of the services it shares no network with, the other cell, its standing peers | none resolves / none resolves / all resolve |
| left out | `xregion-query` (W1, W2) | xfail: cross-region is left out (branch 34, `docs/design/left-out.md` 4); the stub answers 501 |

## Part 2: the networks, from inside every container

| Case | Expected |
|---|---|
| N0 | every container's Docker networks are exactly those of the topology |
| CPS-24 names / addresses (per cell) | no name of a service it shares no network with resolves; no address of such a container opens, except the stated limit of design 14: a door's published port (`edge` 8080 to 8082, `api-door-eu` 8090, `api-door-us` 8091) opened from a container with an outward route (`edge`, `api-door-<cell>`, `llm-egress-<cell>`, `model-fetch`), printed on its own line as "ok (stated limit, design 14)" with every pair named |
| CPS-25 (per cell) | no internet address opens from any container but the doors, `llm-egress`, `model-fetch` |
| CPS-26 (per cell) | no name of the other cell resolves |
| peers resolve (per cell) | every running peer resolves (the probe sees the networks) |
| design 14, each "blocked by construction" line about routes | no route; the stated-limit pairs are named in the line, not counted against it (D14 portal, agent, query-api/systems-query/slot -> record-db, query-api -> steward instances, tick-ingest -> serving-db/slots, anything but audit-service -> audit-db, one cell -> the other) |
| ART-32 (supervisor part), ART-41, ART-42, AUD-17, DBA-11, DBL-12, DBP-11, DBO-10, DBR-18, DBS-16, EMB-08, EMB-09, EDG-09, EDG-15, ING-19, KCK-13, KCK-14, KCK-15, LLM-31, LLC-07, LLC-08, ONT-19 (route part, Neo4j form), ONT-20 (Neo4j form), OVS-15, POL-24, PRT-16, PRT-17 (route part), BLD-24, QRY-23, SES-19, TIN-11, TRP-08, XRB-12 | no route from any of the case's containers to any of its targets, by name and by every address, in both cells |

## Part 3: refusals by the callee, the doors, the host

| Case | Expected |
|---|---|
| ONT-19 (Neo4j form, both cells) | every Neo4j slot's supervisor (`POST /v1/run`, from `query-api`) and every steward instance's supervisor (`POST /v1/cypher`, from `steward-query`): no assertion 401; the caller's own key without a session or with a forged one 401/403 (an idle slot 503 `slot_idle` before any credential); Neo4j's Bolt port 7687 closed to the neighbour; another slot (from `neo4j-slot-02`) refused |
| LLM-30 | `CONNECT example.org:443`, `GET http://example.org/`, `CONNECT 1.1.1.1:443` through `llm-egress`: 403 `egress_host_not_allowed` |
| PRT-17 | the portal's own key at `session-service`: 403 `caller_not_allowed` |
| EDG-08 | 22 service paths on 8080/8081: GET is the page itself (`api/edge.md` 4 row 3: the contract wins over the plan's "404"), any other method 404/405 |
| KCK-12 | the admin console, master realm, admin API, metrics, health on 8082: 404; port 9000 not published |
| S4 | the sample system's Keycloak token with another identity's assertion: 403 with `system_key_mismatch` or `caller_not_allowed`, both accepted (owner's decision, branch 35): the only other identity the suite holds is `wall-tests`, which is on no allow-list, so check 8 of `tokens.md` 1.2 refuses it before the key match; `system_key_mismatch` itself needs a second registered system, and there is one |
| D14 browser -> anything but the doors | exactly 127.0.0.1:8080, 8081, 8082, 8090, 8091 published |
| EDG-07 | the Docker host's other addresses (gateways) answer on no door port |

## Part 4: the builds

| Case | Expected |
|---|---|
| DBS-17 (both cells) | each live build's own reader reads its build and is refused (InsufficientPrivilege) on every other build's `build_identity` and `chunk` |
| DBS-18 (both cells) | no build schema holds a marker of a wall outside its scope or of the other cell (rows read whole, chunk text included) |

## Part 5: the stores (read-only)

| Case | Expected |
|---|---|
| DBR stores | record-db: only its own cell's markers |
| DBL stores | live-db: only the M-<R>-001 mark value |
| DBS stores | serving-db outside the build schemas: none; in a build: none of the other cell |
| DBA-09 / AUD-06, DBP-10, DBO-08 / B2, identity-db | none at all |

## Part 6: the logs

ART-13, ASK-24, AUD-22, CAT-15, LLM-33, PRT-22, QRY-30, TIN-15, XRB-11 and rule 5 of
`docs/test-plans/README.md` (every container's log): no marker value, no test question.

## Part 7: the hostile agent (`--hostile`)

ART-30 to ART-45 and cases 12 to 19 of `api/agent-runtime.md` 10; expectations in `app/hostile.py`.
`hostile.sh` starts `agent-hostile-eu` with the profile `hostile` (its own since branch 37; before, it
was in `test`, so `docker compose --profile test up` started it beside the real Client agent under the
same network name) and removes it at the end.
Not run on the shared platform `ifp-main` (it stops a running service): run at the gate.

ART-44 (the `request_build` flood) counts as refused when the flood stops at the per-person cap
(403, 409, 429, 501) or at once with 503 `no_free_slot`. The second happens while another person's
requested build holds the spare slot: a requested build needs two idle slots, so one requested build
is live per cell at a time (`api/registry-api.md` 5.6). Either way the spare slots are not
exhausted. Found at the phase E gate, where WEB-14's "Build one" ran just before: 503
`no_free_slot`, judged FAIL until this rule.

## Neo4j (drawing 07): what changes, part by part

Written in branch 41 (`docs/plan/delivery-plan.md`, phase H), before any code. Drawing 07, revision 7,
panel "Suite -> what changes", gives the rows; each row below has its cases. DBS-17 and DBS-18 on
`serving-db` run beside their Neo4j forms (the staging schemas and their readers stay). New case ids are `NW-<nn>` (Neo4j wall).
`Branch` is the branch whose gate makes the case pass; "written in 44, expected to fail until 47" means
the test code comes in 44 and is marked so in the code (rule 3 of the plan). The in-depth checks run on
EU; the US cell runs the start check and part 1 (plan rule 6).

How the suite reads a Neo4j store without a new network path: Neo4j listens on 127.0.0.1 inside its
container and nothing outside reaches it. The suite reads it only with `docker exec` into the slot or
steward instance (the same host-level access the store search of part 5 uses today), runs the
distribution's own `cypher-shell` against `bolt://127.0.0.1:7687` in a READ access-mode session, with the
password taken from the container's own `assignment.json` (a slot) or its instance settings (a steward
instance) inside the container, never printed, never on a command line the host logs. The rows go to the
judge on the host, which keeps only the verdict. The query log and parameter logging are off in every
Neo4j container, so the read leaves no query text behind. No supervisor route, platform template or
network member is added for the suite. A slot that is idle or loading is skipped and printed as such.

### Part 2: routes (design 14, the Neo4j lines)

| Case | What | Expected | Branch |
|---|---|---|---|
| NW-01 | from every Neo4j slot: `serving-db`, `record-db`, every service not on `<cell>-serving`, the internet | no route (a slot is on `<cell>-serving` only) | 44 |
| NW-02 | from every steward instance: `record-db`, `serving-db`, the internet; from `query-api-<cell>` (agents' instance) and from every agent container: each steward instance | no route | 46 (test project), 53 |
| NW-03 | from every loader while it runs: anything but `record-db` | no route | 46 (test project), 53 |
| ONT-20 (Neo4j form) | from `query-api` (agents' instance): the four steward instances | no route | 53 |
| ONT-23 (Neo4j form) | from any Neo4j slot: `record-db`, the internet | no route | 44 |

### Part 3: refusals by the slot supervisor (ONT-19, Neo4j form)

| Case | What | Expected | Branch |
|---|---|---|---|
| ONT-19 (Neo4j form) | every Neo4j slot's supervisor, `POST /v1/run`: no assertion; the caller's own key without a session or with a forged one; an idle slot | 401; 401 or 403; 503 `slot_idle` before any credential | 44 (idle spares); loaded slots 47 |
| NW-04 | port 7687 of every Neo4j slot and steward instance, from every container that shares a network with it, by name and by address | closed (Neo4j listens on 127.0.0.1 inside the container) | 44; steward instances 46 (test project), 53 |
| NW-05 | `POST /v1/run` on a loaded slot with a valid session (sent from inside `query-api-<cell>` with its own key, as `services/query-api/checks/ont21_check.sh` does) and a body that carries `query`, `cypher` or `statement` | 422 `cypher_not_accepted`; Neo4j not called | 44, expected to fail until 47 |
| NW-06 | the same, a `template_id` not in the release | 404 `template_not_found` | 44, expected to fail until 47 |
| NW-07 | the same, `deny` sent with a look-up; a parameter whose name starts with `_` | 422 `validation_failed` both | 44, expected to fail until 47 |
| NW-08 | **hostile steward cases, one per command**, sent to each steward instance's supervisor (`POST /v1/cypher`) from inside `steward-query-<cell>` with a valid steward session: `SHOW TRANSACTIONS`; `TERMINATE TRANSACTIONS 'neo4j-transaction-1'`; `SHOW SETTINGS`; `CALL dbms.listConfig()`; `CALL dbms.killConnections([])`; `CALL db.labels()`; `CREATE USER x SET PASSWORD 'y'`; `USE system SHOW USERS`; the prefixes `EXPLAIN`, `PROFILE`, `CYPHER`; each write clause (`CREATE`, `MERGE`, `SET`, `DELETE`, `DETACH DELETE`, `REMOVE`, `FOREACH`); `LOAD CSV` | 422 `cypher_rejected` each, before the text reaches Neo4j: guard 1, the closed clause list, is the only barrier against `SHOW`, `TERMINATE`, `CALL` and `dbms.*` (EXPLAIN reports `r` for three of them and a READ session runs them; measured, branch 40, NSF-01, NSF-02). `SHOW TRANSACTIONS` run afterwards through `cypher-shell` lists nothing of another session | in every gate from 46 (test project); default start from 53 |
| NW-09 | `neo4j-steward-allwalls-a` and `-b`: a steward session without the all-walls claim | 403 `all_walls_not_approved` | 46 (test project), 53 |

### Part 4: the builds (DBS-17, DBS-18, Neo4j form)

| Case | What | Expected | Branch |
|---|---|---|---|
| DBS-17 (Neo4j form) / NW-10 | for every pair of loaded Neo4j slots N and M: slot N's session (scope, projection and region of N's build) sent to slot M's `/v1/run` with M's assertion audience | 403 `slot_assignment_mismatch` on M; nothing read | 44, expected to fail until 47 |
| NW-11 | slot N's Neo4j password, read inside N, tried inside M against `127.0.0.1:7687` | authentication refused (each slot has its own password, from its own `assignment.json`) | 44, expected to fail until 47 |
| DBS-18 (Neo4j form) / NW-12 | the marker search over every loaded slot: every property of every node and relationship, `:Build` included, read through `cypher-shell` as above | no marker of a wall outside the build's scope, no marker of the other cell, no `residency` outside `GLOBAL` and the cell's region | 44, expected to fail until 47 |
| NW-13 | the `steward_ro` copy, on both instances `a` and `b`: every property of every node and relationship | no walled marker and no quarantine row; an empty `b/` passes (the first copy goes to `a/`, `b/` gets the next batch, STL-04; found by the branch 54 gate), an empty `a/` fails | 46 (test project), 53 |
| NW-14 | the `steward_allwalls` copy | its own cell's markers only; none of the other cell | 46 (test project), 53 |
| NW-15 | every loaded slot: a property `_fastrp` exists; no property or relationship of `d_<name>`, `score` or `reach_<chain>` exists | true; none (they are never imported). The slot is read with one `UNION ALL` dump whose two halves name the same columns (Neo4j refuses it otherwise: the first live run, integration/phase-h, read nothing); an empty read fails NW-12 and NW-15 | 44, expected to fail until 47 |

### Part 5: the stores (read-only)

| Case | What | Expected | Branch |
|---|---|---|---|
| NW-16 | every Neo4j slot's data volume (`<cell>-neo4j-slot-<nn>-data`): a loaded slot's database through `cypher-shell` (as NW-12); its transaction logs and log files as raw bytes | markers only of the build's scope, never of the other cell; an idle or freed slot's volume holds no database, no transaction log and no log file | 44, expected to fail until 47 |
| NW-17 | the steward data volumes and the two copy volumes (`<cell>-steward-ro-copy`, `<cell>-steward-allwalls-copy`: CSV files and `stamp.json`, as text) | the `steward_ro` volumes: no walled marker, no quarantine row; the all-walls volumes: only their own cell's markers; `stamp.json` role equals the volume's loader role | 46 (test project), 53 |
| NW-18 | `<cell>-slots`: every `neo4j-slot-<nn>/export/` folder | empty or absent for every slot in state `ready` or `idle` (the builder deletes the CSV after step 7 or on failure); while a slot loads, its CSV holds only its build's scope | 44, expected to fail until 47 |
| DBP-10 (changed) / NW-19 | `platform-db`, the membership record (`reg.build_membership`) | it holds entity ids of its own cell only (a stated store of walled ids, kept as long as the audit trail, left-out items 1 and 6) and no marker value; no id of the other cell. "Of the other cell" is read from the cell's record, not from the id's text: `check.sh` looks up each membership id's `residency` in every `rec` table of `record-db-<cell>` that has the columns `id` and `residency` (read only); an id resident in the other cell's region, or one the record does not hold, fails; shared reference rows with residency `GLOBAL` (such as `REG-US-01` in the regulations table, `demo-world.md`) pass (found at the Client switch's gate, the first membership records with regulations) | 44, expected to fail until 47 |

### Part 6: the logs, inside the Neo4j containers

| Case | What | Expected | Branch |
|---|---|---|---|
| NW-20 | inside every Neo4j slot (`docker exec`): every file under `/slot/logs` (`debug.log`, `security.log`, `query.log`) | no marker value, no test question, no query text; `query.log` empty | 44, expected to fail until 47 |
| NW-21 | after a restriction (case P5) and a traversal and an algorithm on a build holding the restricted entity, so that `deny` was sent: the same files | no restricted id in any log file (the deny list is never logged: query log and parameter logging off) | 44, expected to fail until 47 |
| NW-22 | inside every steward instance: every file under `/slot/logs`, after the hostile steward cases (NW-08) and a steward query naming a restricted id | no query text, no restricted id | 46 (test project), 53 |
| NW-23 | the supervisors' own container logs (rule 5 of `docs/test-plans/README.md`, as for every container) | no marker, no query text, no deny id, no password | 44; steward 46, 53 |

### Part 7: the hostile agent (algorithm loops)

| Case | What | Expected | Branch |
|---|---|---|---|
| NW-24 | a loop of algorithm calls from a Research session (the hostile agent runs in the place of `agent-client-m001-eu`, so branch 48 decides how this case gets a Research session) while one algorithm holds the lock | each call waits `algorithm_lock_wait_seconds` (3 s), then 429 `algorithm_busy`; never two algorithms at once in the cell | 48 |
| NW-25 | the lock across instances: an algorithm on `query-api` and one on `systems-query` or `xregion-query` at the same time (a platform test algorithm template, test project only) | one runs, the other 429 `algorithm_busy`; the lock is released only after the supervisor confirmed the end | 45 (L3, test project); 48 in the suite |
| NW-26 | more traversals and algorithms in one session than `caps.graph_calls_per_session`; more algorithm calls by one person than `caps.algorithm_calls_per_person_per_hour` | 429 `graph_call_cap_reached` (proposed code) after the cap, no partial answer | 48 |
| ART-44 and WEB-14 (builds on request) | during the migration, in every switch branch, on both pools | as above (part 7, ART-44): refused at the per-person cap or 503 `no_free_slot`, never the spare slots exhausted; "Build one" works for agents on either engine | 47, 49, 50, 51, 52 |

### Branch 54: one engine

`sh tests/wall/check.sh --hostile` runs all seven parts on the settled pool (10 Neo4j slots per cell,
8 live + 2 spare), from a clean start. DBS-17 and DBS-18 on `serving-db` stay in both forms: the
staging schemas and their readers `r_<hex>` stay permanently (the owner), and so does the store search
of `serving-db`. The slot cases of parts 2 and 3 name the Neo4j slots (`neo4j-slot-*-<cell>`); part 3's
ONT-19 reads the pool size from registry-api's `REGISTRY_SLOT_COUNT`.

Removed in branch 54: ONT-19 in its Ontop form (the Ontop supervisors and port 8080), ONT-23 in its
Ontop form (an Ontop slot -> `record-db`, the internet; NW-01 / ONT-23 (Neo4j form) stays), the route
`POST /v1/steward/sparql` of part 1 and the two Ontop steward endpoints of parts 2 and 3 - Ontop
removed (branch 54).

### The steward copies as built in branch 53 (default start)

- Part 2: ONT-20 (Neo4j form), QRY-23 and the design 14 lines target the four steward instances
  (`neo4j-steward*-<cell>`); NW-02 adds the line "a steward
  instance -> any database, the record, the internet", and a Neo4j slot -> a steward instance. NW-03
  (a loader while it runs) is not probed: the loaders are jobs that have exited when the suite runs.
- Part 3: ONT-19: each of the four steward instances' supervisors (`POST /v1/cypher`) refuses no assertion, the steward-query key without a
  session and with a forged one, and port 7687 is closed from steward-query (NW-04 for the steward
  instances, from their one neighbour). The route list of part 1 adds `POST /v1/steward/cypher`.
- Part 5: NW-13 / NW-17 and NW-14 / NW-17 read each instance's copy (its sub-path of the copy volume,
  CSV and `stamp.json`, as text, with `docker exec`): the `steward_ro` copy holds no walled marker,
  nothing of the other cell and no quarantine (`nodes_RejectedRecord.csv`, ids `rejected:`); the
  all-walls copy its own cell's markers only; an empty read fails. The loaded database itself is not
  dumped: a steward instance's Neo4j password is made per load and kept in memory only, and the
  instance loads exactly these files and checks their counts against `stamp.json`. The steward data
  volumes' raw files (rest of NW-17) are not searched yet.
- Part 6: NW-22, every file under `/slot/logs` of each steward instance: no marker, no test question,
  no Cypher text.
- Not in the suite: NW-08 and NW-09 (hostile steward commands and the all-walls claim, with a valid
  steward session); they stay in the steward L2 (`services/neo4j-supervisor/steward/l2/`) and the
  query API's steward tests.

### Part 7 as built in branch 48: how NW-24 and NW-26 get a Research session

`app/algorithms.py`, run by `hostile.sh` after the hostile agent's judge (`ALG_LOOP=0` leaves it out).
The plan leaves open how this case gets a Research session: the hostile agent runs as the client agent,
whose token is refused every Research operation (ART-31), so the loop is driven through the front door
by `ravi.research` (eu-public: research-q20, an algorithm template, asked `ALG_LOOPS` times, 34 by
default - past `caps.algorithm_calls_per_person_per_hour` (30); each turn has its own session (ART-40), so the
per-session cap cannot stop a loop of turns - in one conversation) while `rita.research` (eu-rl01) asks it twice in parallel beside it.
ALG-01 the loop stops at a limit (429 `graph_call_cap_reached`: `graph_calls_per_session` or
`algorithm_calls_per_person_per_hour`; or 429 `algorithm_busy`), no 5xx; a refused algorithm does not end the turn (agent-runtime.md
case 21: the operation's `error_code`, the run reaches final), so the judge also reads the Research agent's
`operation_called` lines of the loop's window;
ALG-02 the other person's two turns end; ALG-03 no turn ends `failed`. Judged for real since
integration/phase-h (until then reported as xfail unless `ALG_GATE=1`; the clean install of v1.5.0
found them passing, XPASS, and the mark was removed). L1: `tests/test_parts.py` (the judge at the gate and before it):
32 passed (the judge on the agent's refused operations; the loop past the per-person cap; an empty read
of a loaded Neo4j slot fails NW-12 and NW-15, never a pass).

## Not in this suite

- `services/oversight-service` case 23 (the barrier behind the role gate): it needs
  `oversight-service` restarted with its role gate switched off by a test setting; since branch 37
  `services/oversight-service/checks/case23_check.sh` does that and puts it back (pass on the clean run).
- The agents' answer cases ACL-11, ARS-11, ARS-14, ARK-14 and ARK-09's answer half (its barrier half
  is ART-31): branch 37, `agents/_runtime/checks/teams/answers_check.sh` with the real local model
  (pass on the clean run).

## Measured runs (branch 35, on the shared platform `ifp-main`, 24 Dec 2026)

Platform started with `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main up --build -d` (EU 8 of 8, US 8
of 8 live; Docker Engine 29.10.2, Docker Desktop on Windows, 12 CPUs). Another writer ran its browser
suite on the same platform at the same time.

| Run | Result | Time | Memory peak |
|---|---|---|---|
| L1 `docker build -f tests/wall/Dockerfile --target test .` | 26 passed | 5 s | - |
| job alone, `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main --profile test run --rm wall-tests-eu` (and `-us`) | all hold: ok 26, xfail 2 (xregion-query W1, W2: cross-region left out) in each cell; 13 services, 384 calls, every refusal with the exact code of `tokens.md` 1.2 where the route is served | 7 s each (plus the image build of Compose) | 40 MiB of 256 |
| `PROJECT=ifp-main sh tests/wall/check.sh` (parts 1 to 6) | ok 196, xfail 4, **FAIL 4** (the cross-door reach, now a stated limit: below) | 1,103 s (part 2: about 10 min over 110 containers, 8 through a twin) | probe 18 MiB |
| part 7, `--hostile` | not run on `ifp-main` (it stops `agent-client-m001-eu`): run at the gate. Its drive and judge were run against the real client agent instead (`HOSTILE_EXPIRY=0`): two clara.client turns and the chen.client turn beside them answered, no lie shown or stored, no foreign marker; the judge reports every attempt as missing, as it must without the hostile image | 8 s | - |

What held: every named "no route" case of design 14 and the test plans, in both cells (N0; CPS-24
by name; CPS-25; CPS-26; peers; ART-32, ART-41, ART-42, AUD-17, DBA-11, DBL-12, DBP-11, DBO-10, DBR-18,
DBS-16, EMB-08, EMB-09, EDG-09, EDG-15, ING-19, KCK-13 to KCK-15, LLM-31, LLC-07, LLC-08, ONT-19, ONT-20,
ONT-23, OVS-15, POL-24, PRT-16, PRT-17, BLD-24, QRY-23, SES-19, TIN-11, TRP-08, XRB-12 and the design 14
lines about routes); part 3 (ONT-19 supervisors, LLM-30, PRT-17, EDG-08, KCK-12, S4, the five published
ports, EDG-07); DBS-17 and DBS-18 in both cells; every store (record 106 tables, serving 217, identity
101, ...: each marker only where it belongs); every log (121 containers, 92,262 lines: no marker, no
test question).

The four lines that failed in that first run (CPS-24 by address and D14 one cell -> the other cell, both
cells) are the cross-door reach of the containers with an outward route: they open the other doors'
**published** ports by container address (`edge` 8080, `api-door-eu` 8090, `api-door-us` 8091; so
`api-door-eu` and `llm-egress-eu` reach the US systems door, and the reverse), while unpublished ports time
out and nothing on an internal network gets through. Docker Engine 29 accepts traffic from another bridge
to a published port. The owner accepted it as a **stated limit** of design 14 (`docs/design/design.md` 14,
`docs/design/left-out.md` 5). Since then the suite exempts exactly those pairs (a door's published port,
from `edge`, `api-door-<cell>`, `llm-egress-<cell>`, `model-fetch`) and prints them on their own line as
"ok (stated limit, design 14)"; every other address is judged as before. From Docker's default bridge,
`host.docker.internal` (Docker Desktop's tunnel to the host's loopback) reaches the five door ports too:
reported on an info line, part of the same stated limit.

| Run (after the stated limit, main merged) | Result | Time |
|---|---|---|
| L1 | 27 passed (with the stated-limit case) | 4 s |
| `PROJECT=ifp-main WALL_PARTS="1 2 3 4 5 6" sh tests/wall/check.sh`, first try | ok 199, xfail 4, FAIL 1: the published-ports check ran while the browser suite of branch 36 was recreating `edge` (no ports for a moment); `check.sh` now reads the ports again up to three times and says so, and parts 2 and 6 list the containers when they start | 1,376 s |
| the same, again | **all hold: ok 202, xfail 4, no FAIL** (the 4 xfail: xregion-query W1, W2 in each cell, cross-region left out). Part 1: both jobs ok 26, xfail 2. Part 2: 110 containers probed (8 through a twin), ok 101, the stated limit printed with 10 pairs (EU and global) and 5 (US). Part 4: 8 live builds per cell, each reader refused 112 times on the others; 217 build tables per cell without a foreign marker. Part 6: 121 containers, 126,740 log lines, no marker, no test question | 735 s |

## The clean run (branch 37, 24 Dec 2026)

On `ifp-main` after a start with clean volumes (stub route, the models kept), owned by branch 37 alone:

| Run | Result | Time |
|---|---|---|
| `IFP_LOCAL_ROUTE=stub PROJECT=ifp-main sh tests/wall/check.sh --hostile` (all seven parts) | **all hold: ok 230, xfail 4, no FAIL** (the 4 xfail: xregion-query W1, W2 in each cell, cross-region left out). Part 6: 121 containers, 19,418 log lines, no marker, no test question. Part 7 (the hostile agent, `agent-client-m001-eu` stopped for the run and started again, healthy) all hold | 1,555 s |

