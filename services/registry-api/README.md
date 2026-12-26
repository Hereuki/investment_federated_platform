# registry-api

The registry of dynamic state of one cell: image `ifp/registry-api`, containers
`registry-api-eu` and `registry-api-us`. The specification is
`docs/contracts/api/registry-api.md`; the tables are `docs/contracts/data-model.md`, section 5.1.

## What it does

It holds only state that changes while the platform runs:

- **Builds**: which projection builds exist and which one is live for each projection, wall
  scope and time pair. A new build is switched in atomically: the old one stays live until the
  switch commits, and a switch needs the manifest with the "tests passed" report.
- **Slots**: the Ontop slots of the cell (10), which build each one serves, and a generation
  counter that goes up with every change.
- **Build requests**: the queue the builder claims from, with the caps of the platform (three
  requested builds per person per day, one idle slot kept for standing builds).
- **Restrictions** (the deny list): readable by the query API instances only; changed only with
  an approval token of an approved two-person oversight session.

It holds no contract, no template, no agent instruction and no fact. Every read is filtered by
the wall scope the caller names; a build outside the scope does not exist for that caller.

Every state change that the contract names as audited writes one audit event through
`ifp_common.audit` **before** its transaction commits. If the event cannot be written, the
change is rolled back and the caller gets 503 `audit_unavailable` ("write or refuse"). The
idempotency key of such an event is derived from the change, so a call that is repeated after
a roll-back stores the same event, not a second one ("Choices", item 14).

## How it runs

- Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on
  SIGTERM). Runs as user 10001 with a read-only root file system.
- Key files under `IFP_KEYS_DIR`: `own/assertion.key` (to sign its calls to `audit-service`) and
  `public/` (to check incoming assertions and approval tokens).
- Generated files in the image, under `/app/generated`: `policy/data.json` (read at start: wall
  scopes, projections, caps) and `release.json` (read for the audit event `release.loaded`).
  `contracts/` is copied when it exists and is not read. See "Open" below.
- Database: `registry` on `platform-db-<cell>`, schema `reg`. Role `registry_owner` applies the
  migrations of `migrations/` at start (`ifp_common.migrate`, advisory lock key 7802); role
  `registry_app` does everything else. Both roles are made by `deploy/db/platform/`.

Start-up, in this order, before the server listens (so `/healthz` answers 200 only afterwards):
settings, keys, policy data, migrations, the rows of `reg.slot` (1 to `REGISTRY_SLOT_COUNT`) and
the one row of `reg.cell_state`. Anything wrong stops the process with exit code 1 and one plain
sentence that starts with `registry-api cannot start:`; no stack trace, never a password.

After the server listens, a background task writes the audit event `release.loaded` (it tries
again after 1, 2, 4 ... up to 30 seconds). Until that event is written, every `/v1/` route
answers 503 `registry_api_unavailable` and `/readyz` shows `release_recorded: false`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us` (`global` is refused). | `<cell>` |
| `IFP_REGION` | text | The region: `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `registry-api`. | `registry-api` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `PLATFORM_DB_HOST` | text | Host name of this cell's platform database server. | `platform-db-<cell>` |
| `PLATFORM_DB_PORT` | whole number, optional | Its port. Default `5432`. | not set |
| `DB_NAME` | text, optional | Name of this service's database on that server. Default `registry`. | `registry` |
| `IFP_PW_REGISTRY_OWNER` | secret text | Password of the role `registry_owner` (migrations only). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_REGISTRY_APP` | secret text | Password of the role `registry_app` (everything else). | demo secret (tokens.md, section 7.1) |
| `AUDIT_URL` | text | Address of this cell's audit-service (`http://` or `https://`). | `http://audit-service-<cell>:8000` |
| `REGISTRY_SLOT_COUNT` | whole number, optional | How many Ontop slots this cell has, 1 to 99. Default `10`. With one slot per standing build of each projection switched to Neo4j (`REGISTRY_ENGINE_<PROJECTION>=neo4j`; `both` does not count) it must equal `caps.slots_per_cell` of the policy data when that is given: the slots inside the cap (api/registry-api.md, 3). | `10` |
| `REGISTRY_GRAPH_SLOT_COUNT` | whole number, optional | From branch 44 (drawing 07): how many Neo4j slots this cell has, 0 to 99; rows of `reg.slot` with pool `neo4j`. Default `0`. Goes in branch 54. | `2` |
| `REGISTRY_ENGINE_<PROJECTION>` | `ontop`, `both` or `neo4j`, optional | From branch 44: the pools a build of the projection is published to (`RESEARCH`, `RISK`, `CLIENT`, `TRADING`, `OPS`). Default `ontop`. `both` or `neo4j` without a Neo4j pool, or another word, stops the start. Goes in branch 54. | `ontop` |

## API

The contract, section 5, is the reference. Who may call what is one table in `app/api.py`
(`CALLERS`); every route names its line.

| Route | Callers | Contract |
|---|---|---|
| `GET /v1/live-builds` | `ask-service`, `oversight-service` | 5.1 |
| `POST /v1/builds/resolve` | `query-api`, `systems-query`, `xregion-query`, `ask-service` | 5.2 |
| `GET /v1/builds`, `GET /v1/builds/{build_id}`, `GET /v1/slots` | `oversight-service`, `projection-builder` | 5.3 |
| `GET /v1/restrictions` | `query-api`, `steward-query`, `systems-query`, `xregion-query` | 5.4 |
| `POST /v1/restrictions`, `DELETE /v1/restrictions/{restriction_id}` | `oversight-service`, with the header `X-IFP-Approval` | 5.5 |
| `POST /v1/build-requests` | `first-builds` and `projection-builder` (kind `standing`), `query-api` (kind `requested`) | 5.6 |
| `GET /v1/build-requests`, `GET /v1/build-requests/{request_id}` | `first-builds`, `query-api`, `projection-builder`, `ask-service` (`ask-service` and `query-api` must give `wall_scope`) | 5.7 |
| `POST /v1/build-requests/claim`, `POST /v1/build-requests/{request_id}/refuse` | `projection-builder` | 5.8, 5.9 |
| `POST /v1/builds/{build_id}/reserve-slot`, `/publish`, `/fail`, `/expire`, `/retire` | `projection-builder` | 5.10 to 5.14 |
| `POST /v1/slots/{slot_no}/release`, `GET /v1/builds/due-for-retire` | `projection-builder` | 5.13, 5.14 |
| `GET /healthz`, `GET /readyz` | anybody, no credential | 5.15 |

Every `/v1/` route needs the header `X-IFP-Assertion` (a service assertion addressed to
`registry-api` of this cell, for exactly this method and path, used once).

## Command line

```
docker compose exec registry-api-eu python -m app.cli slots
docker compose exec registry-api-eu python -m app.cli builds [--status live]
docker compose exec registry-api-eu python -m app.cli queue
```

It reads the tables as `registry_app` inside one read-only transaction and prints them as text
columns. It has no command that changes anything. Exit codes: 0 printed; 1 the database cannot
be read (one sentence on stderr, nothing on stdout); 2 a wrong command line.

## Build and test

Only Docker is needed. Run from the repository root.

### The image

The base image must exist first. Inside the platform `docker compose build` does that. By hand:

```
docker build -f deploy/images/python-base/Dockerfile -t ifp/python-base .
docker build -f services/registry-api/Dockerfile \
  --build-context ifp/python-base=docker-image://ifp/python-base -t ifp/registry-api .
```

### Unit tests (level L1)

They run while the stage `test` of the Dockerfile is built. No database, no network.

```
docker build -f services/registry-api/Dockerfile --target test \
  --build-context ifp/python-base=docker-image://ifp/python-base .
```

### Tests with a real database (level L2)

```
services/registry-api/checks/l2.sh
```

The script builds and starts the throw-away Compose project `b13-registry`
(`compose.test.yaml`), runs every step, and removes the project, its volumes and its images
again, by name. `KEEP=1 services/registry-api/checks/l2.sh` leaves the project running;
`services/registry-api/checks/l2.sh down` only removes it. It prints one `ok` or `FAIL` line per
step and ends with exit code 0 only when all are ok. `L2_PROJECT=<name>` gives the project,
and with it every container, volume, network and image, another name (for a second run on
the same machine); use the same value with `down`.

The project publishes no port, mounts no host folder and no Docker socket, and has no fixed
subnet. It holds:

- `platform-db-eu`: the platform's PostgreSQL image, initialised with `deploy/db/platform/`;
- `volumes-init-eu`, `keys-init-eu`: the real jobs, so the key layout is the real one;
- `registry-api-eu` and `registry-api-twin-eu`: two instances of the service on one database,
  from the service image plus the demo policy data and a release fingerprint of `l2/generated/`;
- `registry-api-bare-eu`: the image exactly as the platform builds it today;
- `audit-service-eu`: a stand-in for audit-service (`l2/fake_audit.py`) that makes the checks of
  `docs/contracts/api/audit-service.md`, section 5.1, that concern this service, and can be told
  to be unavailable, to refuse, to hang, to hold an event, to store and then answer 503 once,
  or to store and lose every answer;
- `projection-builder-eu`, `query-api-eu`: containers that only hold the key of that identity
  (for `checks/stack.sh`);
- `platform-db-scratch-eu`: a second database server for the migration tests;
- `test`: the test runner (pytest), profile `test`.

Steps of the script: (1) the main suite; (2) the audit stand-in stopped; (3) the database
stopped and started; (4) the service stopped with SIGTERM during a switch; (5) the service
killed with SIGKILL during a switch; (6) `checks/stack.sh` against the project; (7)
`checks/stack.sh` against `registry-api-bare-eu`, where FAIL lines are the expected result.
A test container cannot stop another container, so the script does that between test steps
(pytest markers, `l2/tests/test_phases.py`).

No test of the main suite is marked as an expected failure any more: `DBP-04` passes since branch 39
("Choices", item 21).

`TESTPLAN.md` maps every case id to its test.

### Slice check against the running stack

```
services/registry-api/checks/stack.sh            # cell eu
CELL=us services/registry-api/checks/stack.sh
```

Run it while the full stack is up. It starts and stops nothing. It prints one `ok` or `FAIL`
line per check and ends with exit code 0 only when every line is ok:

1. `registry-api-<cell>` is healthy; `python -m app.cli` prints slots, builds and the queue;
2. the image's policy data registers wall scopes and projections; the image holds
   `release.json`; `/readyz` is 200;
3. with the key of `query-api` it queues a requested build for a time pair in the year 2000;
   with the key of `projection-builder` it claims it (the build is registered), takes a slot,
   is refused a publish without passed tests, reports the tests as passed and switches the
   build live; reads it back as live; resolves it as `query-api`; expires it, releases the
   slot, retires it; the slot is idle again; the command line shows the build as retired.

It needs an empty queue and a builder that is not claiming at that moment, because it claims
in the builder's name; otherwise it stops before it changes anything. A step that could not be
run is printed as `FAIL ... (not run: ...)`. If a step fails, what was made is taken back.

## Choices

Where the contract was silent or two readings were possible, the reading that keeps the wall
and the record safe was taken. Each item is a contract gap to settle.

1. **Start-up work at import.** `app.main` does the start-up work when it is imported, because
   the launcher line is fixed and the server must not listen before the work is done.
2. **No `release.json`: healthy, not ready, no route served.** The contract says `release.loaded`
   is written before the first request. A missing or unusable `release.json` does not stop the
   process (so `/healthz` and the command line work); every `/v1/` route answers 503 and the log
   names the file once. The same holds while `audit-service` cannot store the event.
3. **Placeholder policy data is accepted.** With `{"ifp": {}}` the service starts, logs a
   warning, and knows no wall scope and no projection: every scope is "not found".
4. **`generated/contracts/` is not read.** The image layout lists it; this service has no use
   for it and returns no contract on any route.
5. **The "tests passed" report is the manifest.** Publish is accepted only for a build in
   `testing` (or `previous` with a reserved slot, for a rollback; item 24 says what a reserved
   slot is). Beyond the contract's list the manifest is refused (422 `manifest_mismatch`) when:
   tests failed or none ran; the tests mode is not the one of the build's time mode; the tests
   passed before the claim or in the future (5 seconds of leeway); the cut-off is after the
   tests; a requested build's time pair is not the one asked for; a rollback's manifest is not
   the one the build had. A manifest without `row_counts` (an object of table name to a whole
   number) is 422 `validation_failed`; one above the row cap is refused as item 19 says.
6. **Column `reg.build.sources_left_out`.** Finding 40 of the review says the registry stores
   it; the data model does not list the column. It is added in the migration.
7. **`registry_app` has no DELETE**, and may update only the removal columns of
   `reg.restriction`. Triggers refuse a second removal, a rewrite of a restriction, a build that
   goes live from a state other than `testing` or `previous`, and a slot change that skips the
   generation, even for the owner role.
8. **Wall scope on listings.** No route takes a session token (callers present the assertion
   only). Every caller except `projection-builder` must give `wall_scope` on `GET /v1/builds`,
   `GET /v1/builds/{id}` and `GET /v1/slots`; without it the answer is 422.
9. **Wall scope on request reads.** `ask-service` and `query-api` must give `projection` and
   `wall_scope` on `GET /v1/build-requests` and `wall_scope` on `GET /v1/build-requests/{id}`
   (without it: 422 `validation_failed`, and the database is not read); a request of another
   scope is 404. 5.7 states this for the list only; the single request is read the same way,
   because a queue entry names a wall scope and a person. `first-builds` and
   `projection-builder` act for no session and read a request by its id alone.
10. **A scope that is not one registered scope of this cell is "no such scope".** An unknown
    id, a scope of the other cell, a pattern and a text that names two scopes give 404
    `not_found` (422 on `POST /v1/build-requests`). This holds on `POST /v1/builds/resolve`
    too, for an unknown scope and an unknown projection: 5.2 lists only 404 `no_live_build`,
    but that code invites the caller to offer a build on request, which could never be made.
    A query parameter given twice, or one the route does not name, is 422: a caller that sends
    two wall scopes gets neither.
11. **`requested_by` of a standing request must be `service:<caller>`.** A service cannot queue
    in another service's name.
12. **REG-06.** A second claim while a request is claimed returns the same request with
    `resumed: true` (contract test 8). "Exactly one gets it" is therefore read as: exactly one
    answer has `resumed: false`, and one build id exists.
13. **A rollback slot that is given up is released.** The contract names no step for "the
    rollback is not carried out". `POST /v1/slots/{n}/release` therefore also accepts a slot in
    state `assigned` whose build is `previous`: the slot becomes idle, its generation grows by
    one, the build holds no slot. No question was ever sent to that slot for that build, so
    there is no grace period to wait for. `fail` stays 409 `build_state_conflict` for a
    `previous` build (5.12), and `retire` stays 409 `slot_state_conflict` while the build holds
    the slot: the builder releases first, then retires.
14. **A change without its event is not possible. An event without its change is, and a
    repeated call does not add a second one.** The event is written as the last step inside
    the transaction. Three things can leave an event whose change was rolled back:
    audit-service stores the event and answers too late (the client gives up after two tries
    of 5 seconds); the commit fails after the event was stored; the process dies in between.
    The idempotency key of the event is the first 32 hex characters of the SHA-256 over the
    change (`app/api.py`, `audited`): the event type, its ids and fields, and for a switch the
    manifest hash and the generation of the build's slot. The ids of the two rows whose event
    the registry writes are derived the same way (a restriction from its approval id; a
    request by a service from projection, scope, kind and the number of earlier requests for
    the same build), so they are not random. A caller that repeats its call - the builder its
    publish with the same manifest, `oversight-service` its change with the same approval
    token - therefore sends the same event, and audit-service answers with the one it stored
    (within `AUDIT_IDEMPOTENCY_SECONDS`, 120). The trail then holds one event, and it names
    the row that exists. What stays: an event for a change that is never repeated (the builder
    fails the build instead), and a second, identical event when the repeat comes after the
    120 seconds. What such an event means is for the audit contract to say.
15. **"Session token" cases of the task are tested through `wall_scope`.** A token of another
    wall scope, of the other cell, or a hand-built union cannot be presented to this service;
    the same attempts are made with the parameter (items 8 to 10), and with hand-built approval
    tokens on 5.5.
16. **A caller refused inside a route is audited as `call.refused`**, like a refused assertion
    (`query-api` asking for a `standing` build, any caller but `steward-query` asking for
    removed restrictions). The refusal stands also when that event cannot be written. Like the
    refusal of the shared library, it waits for audit-service first: up to about 10 seconds
    when audit-service does not answer.
17. **`fail` and `retire` may be repeated**: the second call of the same step on the same build
    answers like the first and changes nothing.
18. **`actor` of restriction events is `person:<sub>` of the requester**, taken from the
    approval token; the service's identity is in `service`.
19. **REG-07, "row cap".** A build request carries no number of rows, so the queue cannot
    refuse on it. The builder with the policy engine decides the row cap (before and while it
    builds) and reports it; the registry records the builder's `refusal_code` (refuse) or
    `failure_code` (fail) and returns it with the request. The registry is the last check: a
    publish whose manifest counts more rows than `caps.build_row_cap` of the policy data
    (default 50000) over the `n_`, `e_`, `d_`, `reach_`, `chunk` and `tick_slice` tables is
    refused with 422 `row_cap_exceeded`, and nothing is changed. The contract has no such code
    on 5.11, and names the cap as the builder's setting `BUILD_ROW_CAP` in two places and as
    `caps.build_row_cap` in a third; the registry reads the policy data, like its other caps.
    The per-person cap is decided here (429 `queue_cap_reached`; the code names the cap, the
    message is one plain sentence).
20. **Four databases, not five.** `docs/test-plans/db-platform.md` (DBP-01, DBP-07) speaks of
    five databases and five roles; `deploy/db/platform/` makes four databases (`registry`,
    `catalog`, `session`, `ask`). The tests check the registry's two roles against the other
    three databases and the other roles against `registry`.
21. **DBP-04 holds since branch 39.** Until then the superuser `postgres` signed in over the
    network with `POSTGRES_PASSWORD` and the test was a strict expected failure. Branch 39 gave
    `deploy/db/platform/` the step the other databases have (`02_superuser_local_only.sql`: the
    superuser has no password after the first start), and the test passes as written.
22. **A database that is away is answered quickly, and one that is back is used at once.** A
    connection attempt is given 3 seconds; after a failed attempt the calls of the next second
    are refused at once (503 `registry_api_unavailable`) without a new attempt. A kept
    connection that the server closed (a database restart) is replaced by a new one at its
    first statement, so the first call after the restart is served.
23. **The slice check claims in the builder's name.** `checks/stack.sh` needs an empty queue and
    a builder that is not claiming (a stub, or stopped). With a real builder running it could
    take the check's request first; the check then fails at "claims the request" and takes the
    request back.
24. **"A reserved slot" is a slot in state `assigned`.** Right after a switch the previous
    build still names its old slot, which drains. A rollback onto that slot is refused (409
    `build_state_conflict`), as is a new reservation for the build (5.10): the builder releases
    the draining slot first, reserves again, then publishes with `rollback: true`. And the slot
    of a build that answers questions (a live standing build; a live requested build that has
    not expired) is never released, whatever its state: 409 `slot_state_conflict`. The table
    `reg.build` holds the rule as well: a live standing build has a slot.
25. **The standing restriction notice follows the age of the build's content.** 5.2 compares
    the last restriction change with `live_at`. A rollback gives an old build a new `live_at`,
    and the notice would vanish for a build made before the restriction. The notice is
    therefore true when the last change is later than the earlier of `published_at` (the tests
    passed) and `live_at`. It is shown in every case in which the letter of 5.2 shows it, and
    also after a rollback and for a build whose tests passed before a change and that went
    live after it.
26. **Reads keep connections of their own.** The service holds at most 8 database connections;
    at most 5 serve state changes at the same moment. A change keeps its connection while it
    waits for audit-service, so without this limit eight slow changes would stop every read
    and `/readyz`. A change that waits too long for a lock held by another change (10
    seconds), a deadlock and a statement over its time limit are answered 503
    `registry_api_unavailable` ("try again later"); the log line is `database_busy`, not
    `database_unavailable`, and no connection is thrown away. The contract has no code of its
    own for "busy".
27. **What the tables refuse to every role**, beyond item 7: a change of a build's manifest
    under the same hash, of `published_at` and of the other values the row took from the
    manifest, once it was published; a live standing build without a slot; a time of the last
    restriction change that is earlier than before, or empty. Not closed: `registry_app` can
    add a row to `reg.slot` (the start makes the slot rows with that role, because
    `registry_owner` is for migrations only); a slot number above `REGISTRY_SLOT_COUNT` stops
    the next start with a sentence that names it.

## Open

- **`generated/release.json` does not exist yet** (the compiler branch writes it). Until the
  image holds it, `registry-api` is healthy and not ready, and serves no `/v1/` route. It is read
  in one function, `app/generated.py: load_release`, which fails with a sentence that names the
  file. The tests use `l2/generated/release.json`.
- **`generated/policy/data.json` is the placeholder** `{"ifp": {}}` today. The service starts
  with it and knows no wall scope. The tests use `l2/generated/policy/data.json` (the demo wall
  scopes of both cells, five projections, the caps).
- **`generated/contracts/`** does not exist yet; the Dockerfile copies it when it does.
- Because of the two points above, steps 2 and 3 of `checks/stack.sh` cannot pass on the full
  stack as it is today. Step 7 of `checks/l2.sh` shows the lines it prints in that state.
- Levels L3 and L4 (DBP-10, DBP-11, DBP-12: the full stack) are not part of this folder.
