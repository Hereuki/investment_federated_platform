# Test plan: welcome

Unit tests in `tests/test_welcome.py`. They run while the stage `test` is built:

```
docker build -f services/welcome/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | The users file in the image has the sixteen demo users in order. |
| 02 | The banner shows the five addresses. |
| 03 | The banner lists every user with password role cells and contexts. |
| 04 | The banner says these are demo credentials. |
| 05 | No line is longer than 100 characters and the text is plain. |
| 06 | A long list of contexts continues on the next line under its column. |
| 07 | All views live. |
| 08 | A failed view is named. |
| 09 | Views that are still building are named. |
| 10 | The hosted route follows the setting and no key is needed. |
| 14 | The local model line follows the check of each portal. |
| 15 | The banner for a complete start is the text of the contract. |
| 11 | It waits until a late door answers. |
| 12 | The job as a process prints the banner and exits 0. |
| 16 | Every setting has the default of the contract. |
| 13 | The real status file layout of first builds is understood. |
| 20 | A door that never answers gives the warning first and the banner still. |
| 21 | The warning names every door and says 20 minutes for 1200 seconds. |
| 22 | Only http 200 counts as ready. |
| 23 | The time limit is kept. |
| 24 | A limit of 0 seconds still tries each door once. |
| 25 | An odd or missing status file gives unknown. |
| 26 | Many failed views do not make a line too long. |
| 27 | A broken users file is refused. |
| 28 | Wrong settings stop the job and never print a value. |
| 29 | The job needs no key and reads none. |
| 33 | The labels of the working contexts come from the policy wall scopes. |
| 34 | Every working context of the users file is a wall scope of the policy. |
| 35 | A missing or broken wall scopes file is refused. |
| 36 | The rendered policy data gives the same labels. |
| 37 | The logins are read from the realm file Keycloak imports. |
| 38 | A realm file that disagrees with the users file is refused. |
| 39 | The job with a broken realm file prints no banner. |

## The cases of the test plan (`docs/test-plans/job-welcome.md`)

L1 cases are in `tests/test_jwl.py` (test names `test_jwlNN_...`); L4 cases in
`checks/stack_check.sh`, JWL-13 in the front door's L3 project.

| Id | Where | What is checked |
|---|---|---|
| JWL-01 | L1 | a realm fixture with three people (and its source file and wall scopes): three table rows with user name, password, role, cells and contexts (`none`, `-` for the person without any) |
| JWL-02 | L1 | the printed user names and passwords are exactly those of the realm file in the image (the committed `deploy/keycloak/realm-ifp.json`), in the order of `demo-users.yaml` |
| JWL-03 | L1 | one failed build: `EU 7 of 8 live (failed: risk m002)`; no warning, the addresses and all 16 logins still printed; the reason `publish_test_failed` in the `banner` log line on stderr. The test plan says "printed with its reason"; `jobs.md` 6 (the contract) fixes the banner text without the code, so the reason goes to the log line |
| JWL-04 | L1 | `hosted model: not configured (set ANTHROPIC_API_KEY)` / `configured`; with `ANTHROPIC_API_KEY` in the environment of the job its value appears nowhere; a key put into `WELCOME_HOSTED_ROUTE` is refused unprinted |
| JWL-05 | L1 | `WELCOME_LOCAL_ROUTE=stub`: `local model: stub (IFP_LOCAL_ROUTE=stub)` (`stub, not ready (US)` when a portal says so); the default: `local model: ready`; another value stops the job before a banner |
| JWL-06 | L1 | banner, stdout and stderr hold no key material, API key, signed token, "secret", database address or password, container or host path; the only passwords are `demo-<user>` in the table |
| JWL-07 | L1 | plain ASCII, no colour codes or tabs, at most 100 characters, the demo warning in the title and the closing sentence; written in one write |
| JWL-08 | L4 | `welcome` finished last of all ended containers and started after every other job had ended; no attached container wrote a line after the banner (housekeeping lines listed: database checkpoints, the last audit anchor); stdout is the banner alone, the log lines on stderr; 8 of 8 live per cell; 16 logins |
| JWL-09 | L4 | every printed address answers from the host: 8080 and 8081 the page; 8082 answers (404 at `/`, the door's own by `edge.md` 4.3, the realm's pages behind it); 8090 and 8091 answer |
| JWL-10 | L4 | every printed login signs in through Keycloak's page in each printed cell and `GET /api/v1/contexts` gives exactly the printed contexts (all cells together); `nina.none` (no cell) gets no context |
| JWL-11 | L4 | in `docker compose config`: `welcome` waits for `edge`, `api-door-eu`, `api-door-us` healthy and both `first-builds` completed; every job (label `ifp.kind: job`) has a dependant; `welcome` waits for every one |
| JWL-12 | L4 | `docker inspect`: `exited 0`; `docker compose wait welcome` returns 0 |
| JWL-13 | L3 | `deploy/images/edge/checks/l3.sh` step 3: `portal-us` stopped, `welcome` started: after 15 s still running, nothing on stdout, its `waiting` log line on stderr; `portal-us` started again: the banner without a warning, exit 0 |
| JWL-14 | L4 | `docker logs` (stdout) later gives the same bytes; `docker compose logs welcome` the same banner; `welcome` started again (`docker compose run --no-deps`, the same two route values) prints the same text |

## Checked in the running platform (earlier branches)

| # | Case | How |
|---|---|---|
| 30 | At the end of a full start the banner is printed with the addresses and the 16 demo logins, and the job exits 0. | `docker compose up --build`, then `docker compose logs welcome` and `docker compose ps -a welcome` |
| 31 | A printed login of each cell signs in on the real sign-in page. | `docker compose -f tests/skeleton/compose.yaml up --build front-door` |
| 32 | Every printed login signs in and its token carries exactly the groups of that person (KCK-05 with the banner rendered by this code; KCK-17 with the banner of the running platform). | `sh deploy/images/keycloak/tests/l2.sh`; `sh deploy/images/keycloak/tests/stack.sh` |

## Measured runs

One machine (Windows 11, Docker Desktop), 23 Dec 2026, branch `feat/edge-front-door` on main
1933abb.

| Run | Result |
|---|---|
| `docker build -f services/welcome/Dockerfile --target test .` | 62 passed (53 in `test_welcome.py`, 9 in `test_jwl.py`) |
| `sh deploy/images/edge/checks/l3.sh`, step 3 (JWL-13) | after 15 s with `portal-us` stopped: `running`, 0 bytes on stdout, the `waiting` line on stderr; `portal-us` back: `exited 0`, banner without a warning, `local model: stub (IFP_LOCAL_ROUTE=stub)` |
| The one command with new volumes (except the model volume), `IFP_LOCAL_ROUTE=stub` | 4 min 51 s; `docker inspect`: `exited 0`; the banner of `README.md`: 16 logins, `EU 8 of 8 live    US 8 of 8 live` |
| `COMPOSE="docker compose -p ifp-main" sh services/welcome/checks/stack_check.sh`, run at once after the start | `welcome on the running platform: all ok`, 40 checks ok. JWL-08: of 19 ended containers welcome finished last and started after all others had ended; after the banner, until the check (4.5 minutes), no line of an attached container except 23 housekeeping lines (database checkpoints, the last audit anchor). JWL-10: 16 of 16 logins, 22 sign-ins, the printed contexts exactly; `nina.none` no context in either cell. JWL-11: 18 other jobs, each with a dependant. JWL-14: the same 45 lines from `docker logs`, `docker compose logs` and a second run |
| The same check before the change of `topology.yaml` | JWL-08 failed: `registry-api-eu` and `-us` wrote 273 and 276 request lines in 3.5 minutes after the banner (the builder asks for work every 2 s); JWL-11 failed: `python-base` and `agent-runtime` had no dependant. Both fixed in `topology.yaml` (`attach: false`; `welcome` waits for them) |
| Integration of phase D (`integration/phase-d`, branches 27 to 33), the same check at once after a clean start, `IFP_LOCAL_ROUTE=stub` (start 5 min 18 s) | 39 ok, **JWL-08 FAIL** (twice, on two clean starts): about 290 lines of attached containers in the 4.5 minutes after the banner, from the loops phase D added and the services they call: `tick-ingest` (a `tick.window` line every 5 s), `tick-replay` (a report a minute), `sample-system` (one `sample.round` a minute, `api/sample-system.md`), and per round or window `api-door`, `session-service`, `systems-query`, the Ontop slot of the ops build, `audit-service` (`tick.window` events, `http.request`), `catalog-api` (the freshness `PUT` every 30 s); each in both cells. Every other part of JWL-08 holds (welcome last, the banner one block on stdout, 8 of 8, 16 logins). Decision needed (the owner's hand-over rule against always-on traffic by design): `attach: false` for the loops and every service they call (as for `registry-api` and `opa`), or JWL-08 counting such lines as housekeeping, or quieter request logs. **Owner's decision (2026-12-24): `attach: false`** for `tick-ingest`, `tick-replay`, `sample-system`, `api-door`, `systems-query`, `session-service`, `audit-service`, `catalog-api` and `ontop-slot-<nn>` in `topology.yaml`; `docker compose logs <service>` still shows them |
| Branch 55, the same check after the second start (`docker compose down`, `up -d`; the builds already live, so welcome finished in 192 s) | **JWL-08 FAIL**: the four Neo4j steward instances of each cell load their copy again (about 220 s) and each wrote its `steward_load_ready` line after the banner; every other check ok. Fixed as the slots: `attach: false` for `neo4j-steward-a`, `-b`, `-allwalls-a`, `-allwalls-b` in `topology.yaml` (`tests/compose/test_matches_topology.py` lists them) |

## Not tested

- A door that never answers, in the running platform*: unit tests only (JWL-13 runs with a door
  that comes back).

\* Not tried.
