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
| design 14, each "blocked by construction" line about routes | no route; the stated-limit pairs are named in the line, not counted against it (D14 portal, agent, query-api/systems-query/slot -> record-db, query-api -> steward endpoints, tick-ingest -> serving-db/slots, anything but audit-service -> audit-db, one cell -> the other) |
| ART-32 (supervisor part), ART-41, ART-42, AUD-17, DBA-11, DBL-12, DBP-11, DBO-10, DBR-18, DBS-16, EMB-08, EMB-09, EDG-09, EDG-15, ING-19, KCK-13, KCK-14, KCK-15, LLM-31, LLC-07, LLC-08, ONT-19 (route part), ONT-20, ONT-23, OVS-15, POL-24, PRT-16, PRT-17 (route part), BLD-24, QRY-23, SES-19, TIN-11, TRP-08, XRB-12 | no route from any of the case's containers to any of its targets, by name and by every address, in both cells |

## Part 3: refusals by the callee, the doors, the host

| Case | Expected |
|---|---|
| ONT-19 (both cells) | every slot's and steward endpoint's supervisor: no assertion 401; the caller's own key without a session or with a forged one 401/403 (an idle slot 503 `slot_idle` before any credential); Ontop's port 8080 closed; another slot refused |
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

### Part 7, the algorithm loop (branch 48)

`app/algorithms.py`, run by `hostile.sh` after the hostile agent's judge (`ALG_LOOP=0` leaves it out).
The plan leaves open how this case gets a Research session: the hostile agent runs as the client agent,
whose token is refused every Research operation (ART-31), so the loop is driven through the front door
by `ravi.research` (eu-public: research-q20, an algorithm template, asked `ALG_LOOPS` times, 12 by
default, in one conversation) while `rita.research` (eu-rl01) asks it twice in parallel beside it.
ALG-01 the loop stops at a limit (429 `graph_call_cap_reached`: `graph_calls_per_session` or
`algorithm_calls_per_person_per_hour`; or 429 `algorithm_busy`), no 5xx;
ALG-02 the other person's two turns end; ALG-03 no turn ends `failed`. Reported as xfail, expected to
fail until integration/phase-h (limits: branch 45; the operation: 48; Research on Neo4j: 47), until
`ALG_GATE=1` is set at the gate. L1: `tests/test_parts.py` (the judge at the gate and before it):
29 passed.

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

