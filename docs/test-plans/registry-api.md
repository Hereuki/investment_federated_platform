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

Written in branch 41; the column Branch names the branch that makes each case pass. The contract's
own case numbers (`api/registry-api.md`, section 9, cases 23 to 38) are given in Ties to. REG-01
to REG-18 stay as they are, on the one pool of Neo4j slots (10) from branch 54.

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| REG-19 | L1 + L2 | Start with `REGISTRY_SLOT_COUNT=10`; list the slots; send `pool` in a query of `GET /v1/slots` or release, and in a reserve body; claim a request; reserve twice for one build | 10 slots, identities `neo4j-slot-01` to `neo4j-slot-10`, no `pool` field; 422 `validation_failed` for every `pool`; the claim's `state` has no `engine`; the second reserve 409 `build_state_conflict`; a database with more slots than the setting stops the start | contract 23; delivery plan slot table | 54 |
| REG-22 | L2 | REG-08 on the Neo4j slots: a requested build passes its lifetime | Expired; its slot `draining`, then released (no `pool`); its membership record is kept | contract 36; decision D8 | 44 (54: one pool) |
| REG-23 | L1 + L2 | Publish a build that holds no slot; with its slot and without the membership record; with both; then a second build of the same pair | 409 `build_state_conflict`; 409 `membership_missing`; live with `slot_no` and `slot_identity` `neo4j-slot-<nn>` and no `graph_slot_*`, `build.switched` with `membership_count`; `replaced` is `{build_id, slot_no}` and the old slot drains | contract 27 | 44 (54: every build) |
| REG-25a | L1 | The start compares `REGISTRY_SLOT_COUNT` with `caps.slots_per_cell`: 10 starts; 2, 8, 11, 12 stop the start naming both values; the settings `REGISTRY_GRAPH_SLOT_COUNT` and `REGISTRY_ENGINE_<PROJECTION>` no longer exist | as said | contract 3 | 54 |
| REG-26 | L2 | The membership record: write; write again unchanged; other ids; unsorted ids; a wrong count or hash; on a live build (which has its record); on a failed build | 200; 200, nothing changed; 409 `membership_already_recorded`; 422 `membership_mismatch`; 409 `membership_already_recorded`; 409 `build_state_conflict` | contract 31 | 44 |
| REG-27 | L2 | Restricted membership: a build holding `ISS-GL-0042` before, during and after a restriction on it; a build without it; an unknown build id | `false`, `true`, `false`; `false`; `null` | contract 32; decision 4a (restrictions) | 44 |
| REG-28 | L1 | **barrier**: the restricted-membership route called by `ask-service`, `oversight-service`, `projection-builder`, `steward-query`, `first-builds`, an agent; the membership write called by a query API instance | 403 `caller_not_allowed` each | contract 33 | 44 |
| REG-29 | L1 | **barrier**: the shape of a restricted-membership answer | `build_id` and one boolean per item; no projection, wall scope, entity, count or time; no `wall_scope` parameter is taken | contract 34; review of revision 6 (the route needs no wall filter) | 44 |
| REG-30 | L1 | **barrier** (unchanged REG-10 / contract case 11): `projection-builder` reads `GET /v1/restrictions` | 403 `caller_not_allowed`: the builder still never reads restrictions | contract 35; decision 4a | 44 |
| REG-31 | L2 | Retire a build that has a membership record, then ask restricted membership for it | the record stays; the answer is `true` or `false`, never `null` | contract 36; left-out items 1 and 6 | 44 |
| REG-32 | L2 | The membership table in the platform-db store search (barrier suite part 5) | `reg.build_membership` is searched like every other table | drawing 07, "Suite -> what changes" | 44 (expected to fail until 47: no build is loaded on a Neo4j slot before) |
| REG-33 | L1 + L2 | Branch 54: the migration `0003_one_pool.sql` on a database in the state after branch 52 (2 Ontop spares, 10 Neo4j slots, live, previous, testing and requested builds on Neo4j slots, a previous build on a draining Ontop slot); then on a database where a live build answers from an Ontop slot only | every build's `slot_no` = its former `graph_slot_no` (the Ontop-only previous build: null), 10 slot rows with their states, `graph_slot_no` and `pool` gone, the rules of 0001 hold (one slot per build, a slot keeps its number); the second: the migration stops, nothing changed | contract 38 | 54 |

Removed in branch 54: `REG-20`, `REG-21`, `REG-24`, `REG-25` (the second pool, the engine per
projection, the switch) - Ontop removed (branch 54).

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
