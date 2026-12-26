# Test plan - registry-api

| | |
|---|---|
| Element | `registry-api-<cell>`: the dynamic state of the serving zone |
| Folder | `services/registry-api/` |
| Design | sections 2.3, 3.1, 7.6, 14 |
| Enforcement | supports EP2 (publish, switch) and EP3 (live build, restrictions) |

## What it must do

1. Hold only dynamic state (fix H1): which builds exist and which is live per agent, wall scope, region and
   time pair; which slot serves which build; the build-request queue; the restriction (deny) list.
2. Switch a build to live in one step, so that the old build stays live until the new one is switched.
3. Hand out a free slot or answer "no free slot"; free a slot when its build is retired.
4. Queue build requests within the platform caps (rows per build, builds queued per person, lifetime of a
   temporary build) and let the builder claim them one at a time.
5. Keep, for every entry, the walls of what it describes, and filter what it returns by the caller's wall scope.
6. Record, when a restriction is added, the time from which every earlier build must show the standing notice.

## What it must refuse

- A caller that is not on its list of allowed callers (service assertion).
- Reading the restriction list by anyone but a query API instance.
- Adding or removing a restriction without an approved two-person oversight session.
- Showing a build, a slot or a queue entry for a wall the caller's session does not hold.
- A switch to a build whose publish tests were not reported as passed.
- A build request above a cap.
- Static content: it has no endpoint for contracts, templates or instructions.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| REG-01 | L2 | The builder registers a new build, reports its tests passed, asks to switch | The new build becomes live; the previous one is kept as "previous"; one switch event is audited | EP2, design 7.6 |
| REG-02 | L2 | Read "live build" continuously while REG-01 runs | Every read returns the old or the new build, never none | drawing 02 "old stays live" |
| REG-03 | L2 | Ask to switch a build with no "tests passed" report | Refused | EP2 |
| REG-04 | L2 | Take slots until none is free (10 in the pool) | The eleventh request gets "no free slot, try later" | design 7.6 |
| REG-05 | L2 | Retire a build | Its slot becomes free; its entry is marked retired | design 7.6 |
| REG-06 | L2 | Two builders claim the same queued request at once | Exactly one gets it | design 2.6 |
| REG-07 | L2 | Queue build requests beyond the per-person cap; request a build above the row cap | Refused with the cap named | decision D16 |
| REG-08 | L2 | A temporary build passes its lifetime | It is marked expired and its slot is freed | decision D8 |
| REG-09 | L1 | A session with scope {`M-EU-001`} lists builds | Builds for no wall and `M-EU-001` are listed; builds for `M-EU-002` and `RL-EU-01` are absent, not masked | fix B3 |
| REG-10 | L1 | `ask-service`, `catalog-api`, `llm-gateway` and an agent's assertion each try to read the restriction list | All refused; only a query API instance may | fix B3 |
| REG-11 | L1 | The query API reads the restriction list | The list is returned with the time of the latest restriction | EP3 |
| REG-12 | L2 | `oversight-service` adds a restriction with an approved two-person session | Stored; audited; "latest restriction time" moves forward | fix D5, B5 |
| REG-13 | L1 | The same call with a one-person session, or from `ask-service` | Refused | fix D5, C4 |
| REG-14 | L2 | Remove a restriction with an approved two-person session; then with one person | First: removed and audited. Second: refused | fix D5 |
| REG-15 | L1 | Ask for a contract, a template or an agent's instructions | No such endpoint (404) | fix H1 |
| REG-16 | L1 | A call with no assertion, an expired assertion, an assertion addressed to another service, a replayed assertion | Each refused | design 7.2 |
| REG-17 | L2 | Start twice against the same database | Migrations apply once; `release.loaded` is written | fix C6, E2 |
| REG-18 | L2 | Stop the service during a switch and start it again | State is either fully old or fully new | EP2 |

### Neo4j replaces the virtual graph (drawing 07)

Written in branch 41; the column Branch names the branch that makes each case pass. Until then a
case is in the test code marked "expected to fail until <branch>". The contract's own case
numbers (`api/registry-api.md`, section 9, cases 23 to 38) are given in Ties to. REG-01 to REG-18
stay as they are; REG-04, REG-07 and REG-08 hold per pool from branch 44 (REG-19 to REG-22).

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| REG-19 | L2 | Start with `REGISTRY_SLOT_COUNT=10` and `REGISTRY_GRAPH_SLOT_COUNT=2`; list the slots | 10 slots of pool `ontop` (until branch 54) and 2 of pool `neo4j`, each numbered from 1, identities `neo4j-slot-01`, `neo4j-slot-02` | contract 23; delivery plan slot table | 44 |
| REG-20 | L2 | REG-04 per pool: take the Neo4j slots until none is free; a build of an `ontop` projection asks for the Neo4j pool | The third gets 409 `no_free_slot` while Ontop slots are idle; 409 `build_state_conflict` | contract 26 | 44 |
| REG-21 | L2 | REG-07 per pool: a requested build of a `neo4j` projection with 1 idle Neo4j slot; of a `both` projection with 2 idle in one pool and 1 in the other; of an `ontop` projection with 2 idle Ontop slots and none in the Neo4j pool | 503 `no_free_slot` twice, no row made; queued | contract 28 | 44 |
| REG-22 | L2 | REG-08 per pool: a requested build on the Neo4j pool passes its lifetime | Expired; its Neo4j slot `draining`, then released with `?pool=neo4j`; its membership record is kept | contract 36; decision D8 | 44 |
| REG-23 | L2 | A build of a `both` projection: reserve both slots, publish without the membership record, then with it; publish with one slot only | 409 `membership_missing`; live with `slot_no` and `graph_slot_no`; 409 `build_state_conflict` | contract 26, 27 | 44 |
| REG-24 | L2 | The switch: `REGISTRY_ENGINE_RESEARCH` from `both` to `neo4j`, restart | `slot_no` null on Research's builds, their Ontop slots drained and released; resolve gives `graph_slot_no`; `REGISTRY_SLOT_COUNT` 8 accepted | contract 30; switch procedure step 5 | 47 |
| REG-25a | L1 + L2 | The start compares `caps.slots_per_cell` with the slots inside the cap: `REGISTRY_SLOT_COUNT` plus one per standing build whose projection is `neo4j` (`both` is outside), for each row of the pools table (up to 43, from 44, a gate, after 47, after 49, after 52) and for counts that do not fit | every row starts; a mismatch stops the start (exit 2) naming both values. The L2 project runs in one such state: `REGISTRY_SLOT_COUNT=9`, `REGISTRY_ENGINE_TRADING=neo4j` on every instance (9 + 1 = 10), Research `both` on the graph instance | contract 3 (the pools per migration state) | 47 (integration) |
| REG-25 | L1 | Settings: `both` or `neo4j` with no Neo4j pool; an unknown engine value | the start stops (exit 2) | contract 25 | 44 |
| REG-26 | L2 | The membership record: write; write again unchanged; other ids; unsorted ids; a wrong count or hash; on a live build | 200; 200, nothing changed; 409 `membership_already_recorded`; 422 `membership_mismatch`; 409 `build_state_conflict` | contract 31 | 44 |
| REG-27 | L2 | Restricted membership: a build holding `ISS-GL-0042` before, during and after a restriction on it; a build without it; an unknown build id | `false`, `true`, `false`; `false`; `null` | contract 32; decision 4a (restrictions) | 44 |
| REG-28 | L1 | **barrier**: the restricted-membership route called by `ask-service`, `oversight-service`, `projection-builder`, `steward-query`, `first-builds`, an agent; the membership write called by a query API instance | 403 `caller_not_allowed` each | contract 33 | 44 |
| REG-29 | L1 | **barrier**: the shape of a restricted-membership answer | `build_id` and one boolean per item; no projection, wall scope, entity, count or time; no `wall_scope` parameter is taken | contract 34; review of revision 6 (the route needs no wall filter) | 44 |
| REG-30 | L1 | **barrier** (unchanged REG-10 / contract case 11): `projection-builder` reads `GET /v1/restrictions` with two pools in place | 403 `caller_not_allowed`: the builder still never reads restrictions | contract 35; decision 4a | 44 |
| REG-31 | L2 | Retire a build that has a membership record, then ask restricted membership for it | the record stays; the answer is `true` or `false`, never `null` | contract 36; left-out items 1 and 6 | 44 |
| REG-32 | L2 | The membership table in the platform-db store search (barrier suite part 5) | `reg.build_membership` is searched like every other table | drawing 07, "Suite -> what changes" | 44 (expected to fail until 47: no build is loaded on a Neo4j slot before) |
| REG-33 | L2 | Branch 54: the migration moves `graph_slot_no` into `slot_no` | live builds keep their Neo4j slot as `slot_no` (`neo4j-slot-<nn>`); `graph_slot_no` and `pool` are gone; `REGISTRY_SLOT_COUNT` counts the Neo4j pool | contract 38 | 54 |

## Test data

- A PostgreSQL with `IFP_DB_ROLE` of the platform server, database `registry`.
- Build records for the eight demo scopes of one cell.
- Assertions signed by test keys for each caller name.

## How to run

```
docker compose build python-base
docker build --target test services/registry-api
docker compose -f services/registry-api/compose.test.yaml -p ifp-test-registry run --rm test
```
