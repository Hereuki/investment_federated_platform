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
