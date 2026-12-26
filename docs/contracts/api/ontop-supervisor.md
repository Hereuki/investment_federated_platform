# ontop-supervisor: the Ontop image (slots and steward endpoints), until branch 54

**Until branch 54.** Drawing 07 (Neo4j replaces the virtual graph, accepted 2026-12-25) replaces
this contract by `api/neo4j-supervisor.md`. Every section below stays in force, as written, until
branch 54 removes Ontop: the Ontop pool serves the agents that have not switched (it shrinks with each
switch, branches 47 to 52: 10, 8, 6, 4, 3, then 2 spares), and the two steward endpoints serve the
steward route until they leave the default start in branch 53. A switch is undone by reverting its
merge, so nothing here is removed before branch 54.

Terms used here:

- **Ontop**: a third-party Java program that translates a SPARQL query (a question in ontology
  terms) into SQL and runs it on one database. One Ontop process serves one mapping and one
  database sign-in.
- **Supervisor**: a small Python program in the same container. It is the only thing that
  listens on the network; it starts, stops and guards the Ontop process ("the child").
- **Slot**: one of ten such containers per cell. A slot serves one build, or nothing (idle).
- **Assignment**: the file that tells a slot which build to serve, written by the projection
  builder.
- **Admission check**: what the supervisor checks before it passes a query to Ontop.
- **Re-pointing**: making a slot serve another build, by stopping the child and starting it
  again with the new assignment. The container itself is not restarted.

## 1. Purpose (until branch 54)

The image `ifp/ontop` runs Ontop behind a supervisor. The supervisor admits a query only if the
caller is a known platform service **and** the session token it carries matches what this
endpoint serves; this is a barrier independent of the query API's own checks. Ontop itself
listens on the loopback address only. The supervisor writes nothing, decides nothing about
policy and holds no private key.

## 2. Runs as (until branch 54)

One image, three modes (`ONTOP_MODE`):

| Mode | Containers | Database sign-in | Networks |
|---|---|---|---|
| `slot` | `ontop-slot-01-<cell>` ... `ontop-slot-10-<cell>` | the reader role of the assigned build (`r_<hex>`), from the assignment file, on `serving-db-<cell>` | `<cell>-serving`, `<cell>-serving-db` |
| `steward` | `ontop-steward-<cell>` | `steward_ro` on `record-db-<cell>` (rows behind no wall) | `<cell>-steward`, `<cell>-record-steward` |
| `steward-allwalls` | `ontop-steward-allwalls-<cell>` | `steward_allwalls` on `record-db-<cell>` (every row, and the quarantine) | `<cell>-steward`, `<cell>-record-steward` |

| Item | Value |
|---|---|
| Image | `ifp/ontop`, `deploy/images/ontop/Dockerfile`, `FROM ontop/ontop:5.5.0`. Adds: PostgreSQL JDBC driver 42.7.15 in `/opt/ontop/jdbc/`; Python 3 with `ifp_common` and its dependencies; the supervisor in `/opt/ifp/supervisor/` (source: `services/ontop-supervisor/`); `generated/ontop/` at `/opt/ifp/generated/ontop/` |
| User | uid and gid 10001; read-only root file system; `/tmp` on a memory file system |
| Keys | public folder only (`/run/ifp/keys/public`). It verifies; it cannot sign |
| Slot volume | `<cell>-slots`, sub-path `slot-<nn>`, at `/run/ifp/slot`, read-only |
| Memory limit | 1024 MiB; Java heap 384 MiB |
| Waits for | slots: `volumes-init-<cell>`, `keys-init-<cell>` completed. Steward modes: also `record-db-<cell>` healthy and `ingest-batch-<cell>` completed |
| Health check | `ontop` in `topology.yaml`: `bash` opens `127.0.0.1:8000`, sends `GET /readyz` and wants ` 200 ` in the first line (section 7) |
| Stop | on SIGTERM the supervisor stops its Java child first, then exits with code 0, within 30 seconds |
| Entry point | `python -m supervisor` (replaces the base image's entry point) |

Who may call it (`topology.yaml`, `allowed_calls`), always with assertion + session token:

| Mode | Allowed callers | Assertion audience | Session audience |
|---|---|---|---|
| `slot` | `query-api`, `systems-query`, `xregion-query`, `projection-builder` | the slot's own identity, for example `ontop-slot-03` | `ontop-slot` |
| `steward` | `steward-query` | `ontop-steward` | `ontop-steward` |
| `steward-allwalls` | `steward-query` | `ontop-steward-allwalls` | `ontop-steward-allwalls` |

## 3. Settings (until branch 54)

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | | | common settings |
| `IFP_SERVICE` | string | required | `ontop-slot-<nn>`, `ontop-steward` or `ontop-steward-allwalls` |
| `ONTOP_MODE` | string | required | `slot`, `steward` or `steward-allwalls` |
| `JAVA_HEAP_MB` | integer | `384` | `-Xmx` of the child |
| `ONTOP_POOL_MAX` | integer | `4` | largest number of database connections of the child |
| `ONTOP_QUERY_TIMEOUT_SECONDS` | integer | `20` | one query |
| `ONTOP_START_TIMEOUT_SECONDS` | integer | `120` | from starting the child to a passed probe |
| `ONTOP_PROBE_SECONDS` | integer | `30` | how often the probe is repeated while serving |
| `ONTOP_MAX_QUERY_BYTES` | integer | `65536` | largest query text |
| `ONTOP_MAX_RESULT_BYTES` | integer | `8388608` | largest result passed back |
| **slot mode** | | | |
| `SLOT_NO` | string | required | `01` ... `10` |
| `SLOT_DIR` | string | `/run/ifp/slot` | where `assignment.json` is read |
| `SLOT_POLL_SECONDS` | integer | `1` | how often the file is looked at |
| `SERVING_DB_HOST` | string | required | the only host an assignment may name |
| `SERVING_DB_PORT` | integer | `5432` | |
| `SERVING_DB_NAME` | string | `serving` | the only database an assignment may name |
| **steward modes** | | | |
| `RECORD_DB_HOST` | string | required | `record-db-<cell>` |
| `RECORD_DB_PORT` | integer | `5432` | |
| `RECORD_DB_NAME` | string | `record` | |
| `RECORD_DB_USER` | string | required | `steward_ro` or `steward_allwalls` |
| `IFP_PW_STEWARD_RO` / `IFP_PW_STEWARD_ALLWALLS` | string | required | the password of that role |

The supervisor refuses to start if `ONTOP_MODE` and `RECORD_DB_USER` do not go together
(`steward` with `steward_ro`, `steward-allwalls` with `steward_allwalls`).

## 4. The child process (until branch 54)

| Item | Value |
|---|---|
| Command | `/opt/ontop/ontop endpoint --mapping=<mapping> --ontology=<ontology> --properties=<properties> --port=8080 --lazy --disable-portal-page`; steward modes add `--lenses=<lenses>` |
| Java options | environment `ONTOP_JAVA_ARGS="-Xmx<JAVA_HEAP_MB>m -Dserver.address=127.0.0.1"`. The child listens on `127.0.0.1:8080` only; nothing outside the container can reach it |
| Files, written by the supervisor under `/tmp/ontop/<generation>/` before each start | `mapping.obda`: the baked mapping with every `__BUILD_SCHEMA__` replaced by the build's schema name (slot mode); `ontology.ttl`, `lenses.json`: copied; `ontop.properties`: below |
| Development mode | off. The path `/ontop/reformulate` does not exist |

`ontop.properties`:

```
jdbc.url=jdbc:postgresql://serving-db-eu:5432/serving?ApplicationName=ontop-slot-03
jdbc.user=r_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e
jdbc.password=<from the assignment>
jdbc.driver=org.postgresql.Driver
jdbc.pool.initialSize=1
jdbc.pool.maxSize=4
ontop.query.defaultTimeout=20
```

Baked files per mode: slot - `/opt/ifp/generated/ontop/<mapping>/mapping.obda` and
`ontology.ttl`, where `<mapping>` is the assignment's `mapping`; steward modes -
`/opt/ifp/generated/ontop/steward/mapping.obda`, `lenses.json`, `ontology.ttl`.

The files under `/tmp/ontop/` hold a password; they are mode `0600` and are deleted when the
child stops. The password is never logged.

## 5. Assignment file and re-pointing (slot mode) (until branch 54)

File: `SLOT_DIR/assignment.json`. Format and writer: `tokens.md`, section 6. The builder writes
`assignment.json.tmp` and renames it, so the supervisor never reads half a file.

The supervisor reads the file every `SLOT_POLL_SECONDS` and acts only when `generation` is
greater than the one it acted on last. No file means "idle, generation 0".

Validation of a new generation:

| Check | If it fails |
|---|---|
| valid JSON; `version` is 1; `slot_no` equals `SLOT_NO`; `state` is `assigned` or `idle` | state `assignment_invalid` |
| `assigned`: `build_id` matches `^b_[0-9a-f]{32}$`; `projection`, `contract`, `wall_scope`, `mapping`, `assigned_at` present | `assignment_invalid` |
| `region` equals `IFP_REGION` | `assignment_invalid` |
| `db.host` equals `SERVING_DB_HOST`, `db.port` equals `SERVING_DB_PORT`, `db.name` equals `SERVING_DB_NAME` | `assignment_invalid` |
| `db.schema` equals `build_id`; `db.user` equals `r_` + the 32 hex of `build_id` | `assignment_invalid` |
| the folder `/opt/ifp/generated/ontop/<mapping>/` exists | `assignment_invalid` |

A lower or equal `generation` is ignored (logged once as `assignment_stale`).

States of an endpoint:

| State | Meaning | Queries |
|---|---|---|
| `idle` | no assignment; no Java process runs | 503 `slot_idle` |
| `starting` | the child is being started for a new generation | 503 `slot_not_ready` |
| `ready` | the probe passed; the child serves the assignment | admitted |
| `assignment_invalid` | the file failed validation; no child runs | 503 `slot_not_ready` |
| `failed` | the child exited, the probe failed, or the start timed out; the supervisor starts it again after 1 s, doubling to 30 s | 503 `slot_not_ready` |

Re-pointing, step by step, on a new valid generation:

1. State becomes `starting` (or `idle`). From this moment no query is admitted.
2. The running child, if any, gets SIGTERM; after 10 seconds SIGKILL. Its files are deleted.
3. If the new state is `idle`: done.
4. The files of section 4 are written; the child is started.
5. The supervisor waits until `127.0.0.1:8080` accepts connections, then runs the **probe**:

   ```sparql
   PREFIX ifp: <https://ifp.example/ontology#>
   ASK { ?b a ifp:Build ; ifp:buildId "<build_id>" ; ifp:buildProjection "<projection>" ;
            ifp:buildWallScope "<wall_scope>" ; ifp:buildRegion "<region>" . }
   ```

   with the values of the assignment. It must answer `true`: the database behind this sign-in
   really holds the build the file names.
6. `true`: state `ready`. `false`, an error, or no answer within
   `ONTOP_START_TIMEOUT_SECONDS`: state `failed` with reason `identity_probe_failed` or
   `start_timeout`; the child is stopped. The slot never serves a build it could not prove.
7. While `ready`, the probe is repeated every `ONTOP_PROBE_SECONDS`. A failure makes the state
   `failed`.

Steward modes have no assignment file: the child is started once at start-up with the fixed
role. Their probe is `ASK { ?s ?p ?o }`; any answer without an error passes.

## 6. API (until branch 54)

The supervisor listens on port 8000. Errors have the platform's shape (`README.md`, 4.4) with
`audit_ref` always null: the supervisor cannot reach `audit-service`. Refusals are logged as
event `admission_refused` with the code and the caller, never with the query text.

### 6.1 `POST /v1/sparql` - run one query (until branch 54)

Request (JSON):

| Field | Type | Required | Meaning |
|---|---|---|---|
| `query` | string | yes | one SPARQL `SELECT` or `ASK` query, at most `ONTOP_MAX_QUERY_BYTES` |
| `build_id` | string | slot mode: yes; steward modes: must be absent | the build the caller believes it is asking |
| `timeout_seconds` | integer | no | 1 to `ONTOP_QUERY_TIMEOUT_SECONDS`; default the maximum |

Admission checks, in this order. The first failure ends the request; Ontop is not called.

| # | Check | On failure |
|---|---|---|
| 1 | service assertion: checks 1-7 of `tokens.md`, 1.2, with audience = own `IFP_SERVICE` | 401 `assertion_missing`, `assertion_invalid`, `assertion_expired`, `assertion_wrong_audience`, `assertion_replayed`; 403 `wrong_cell` |
| 2 | the caller (`iss`) is allowed for this mode (table in section 2) | 403 `caller_not_allowed` |
| 3 | session token: checks 1-6 of `tokens.md`, 3.3 (signature with `public/session/session-service.pub`, `typ`, `iss`, times, `cell`, audience of this mode) | 401 `session_missing`, `session_invalid`, `session_expired`; 403 `wrong_cell`, `session_wrong_audience`, `session_holder_mismatch` |
| 4 | slot: the token's `kind` is `build_test` if and only if the caller is `projection-builder` | 403 `session_kind_not_allowed` |
| 5 | slot: the state is `ready` | 503 `slot_idle` or `slot_not_ready` |
| 6 | slot: the token's `projection`, `wall_scope` and `region` equal the assignment's, and `kind` is not `steward` | 403 `slot_assignment_mismatch` |
| 7 | slot: the body's `build_id` equals the assignment's | 409 `build_identity_mismatch` |
| 8 | `steward` and `steward-allwalls`: `kind` is `steward` and `flags.steward` is true | 403 `steward_session_required` |
| 9 | `steward-allwalls`: `all_walls` is true; `flags.all_walls_basis` is `approval` or `compliance_role`; `flags.all_walls_exp` is in the future; `flags.approval_id` is not null when the basis is `approval` | 403 `all_walls_not_approved` |
| 10 | steward modes: the state is `ready` | 503 `slot_not_ready` |
| 11 | body shape and sizes | 422 `validation_failed` |

The supervisor does not ask `session-service` whether the session is still open (it has no
route to it). It relies on the signature, the expiry (at most 600 seconds; 900 for a build test)
and the match with the assignment. The query API instance in front has asked.

Then the supervisor sends the query to the child (`POST http://127.0.0.1:8080/sparql`,
`Content-Type: application/sparql-query`, `Accept: application/sparql-results+json`) and passes
the result back unchanged.

Response `200`, `Content-Type: application/sparql-results+json` (the standard SPARQL 1.1 JSON
results format), with the header `X-IFP-Slot-Generation: <generation>` in slot mode:

```json
{
  "head": { "vars": ["holding", "fund_name", "instrument_name", "weight_pct"] },
  "results": { "bindings": [
    { "holding": { "type": "uri", "value": "https://ifp.example/id/holding/HLD-PRT-FND-GL-0001-INS-GL-0003" },
      "fund_name": { "type": "literal", "value": "Aurora Global Equity Fund" },
      "instrument_name": { "type": "literal", "value": "Cobalt Semiconductors Inc ordinary shares" },
      "weight_pct": { "type": "literal", "datatype": "http://www.w3.org/2001/XMLSchema#decimal", "value": "4.5" } }
  ] }
}
```

An `ASK` query returns `{ "head": {}, "boolean": true }`.

Example request (headers `X-IFP-Assertion` and `Authorization: Bearer <session token>`):

```json
{
  "query": "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?holding ?fund_name ?instrument_name ?weight_pct WHERE { ... } LIMIT 101",
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "timeout_seconds": 20
}
```

Errors after admission:

| Status | Code | When |
|---|---|---|
| 422 | `sparql_rejected` | Ontop answered 4xx: the query does not parse, is not a `SELECT` or `ASK`, or uses a feature Ontop does not support. Ontop's message is not passed on |
| 502 | `ontop_error` | Ontop answered 5xx or broke the connection |
| 504 | `query_timeout` | no answer in time; the supervisor closes the request to the child |
| 413 | `result_too_large` | the result is larger than `ONTOP_MAX_RESULT_BYTES` |
| 503 | `slot_not_ready` | the state changed while the query ran (re-pointing): the result is thrown away |

### 6.2 `GET /v1/status` - what this endpoint serves (until branch 54)

Callers: the allowed callers of the mode. Credential: the assertion only (the builder asks
before it has a build-test session). It returns no password and no data.

```json
{
  "mode": "slot",
  "state": "ready",
  "reason": null,
  "generation": 17,
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "projection": "risk",
  "wall_scope": "eu-m001",
  "region": "EU",
  "since": "2026-12-21T08:41:12Z",
  "last_probe_at": "2026-12-21T09:14:42Z"
}
```

`reason` is null or one of `assignment_invalid`, `identity_probe_failed`, `start_timeout`,
`child_exited`, `probe_failed`. In steward modes `generation`, `build_id`, `projection` and
`wall_scope` are null. The builder treats a slot as ready for a build when `state` is `ready`
**and** `generation` and `build_id` are the ones it wrote.

### 6.3 `GET /healthz` and `GET /readyz` (until branch 54)

No credential. `GET /healthz`: 200 `{"status": "ok", "service": "ontop-slot-03", "cell": "eu"}`
as soon as the supervisor listens. `GET /readyz`: checks `assignment` (false in state
`assignment_invalid`) and `endpoint` (true in state `idle` or `ready`):
200 `{"status": "ready", "checks": {"assignment": true, "endpoint": true}}`, else 503.

## 7. Health check (until branch 54)

Docker's probe is a `bash` one-liner with built-ins only (`topology.yaml`,
`conventions.healthchecks.ontop`): it asks `http://127.0.0.1:8000/readyz` and exits 0 on status
200, 1 otherwise; Docker's time limit of 5 seconds ends a probe that gets no answer. The image
holds no health check script of its own: a Python program started every few seconds in each of
the 24 Ontop containers was a large part of the idle load (measured: 0.77 processor-seconds a
probe against 0.21 for bash, both including the cost of `docker exec`). So:

| State | Docker health |
|---|---|
| `idle` | healthy (an empty slot is healthy as soon as its supervisor listens) |
| `ready` | healthy; the probe query ran through Ontop and the database within the last `ONTOP_PROBE_SECONDS` |
| `starting` | the probe fails until the supervisor's own probe query passes. At container start this is inside Compose's start period (300 seconds) and does not count. After a re-pointing, Docker marks the container unhealthy only after 4 failed probes in a row, 30 seconds apart; a normal re-pointing is done long before that |
| `assignment_invalid`, `failed` | unhealthy (after 4 failed probes in a row) |

Nothing reads Docker's health state of a slot at run time: the builder and the registry ask
`GET /v1/status`. Docker's state is for the person who looks at `docker compose ps`.

**State of the skeleton** (until branch 14 builds the supervisor). The supervisor is a stub
without a Java child: `/healthz` and `/readyz` answer `GET` and `HEAD`; an idle slot reports
both checks `true`, as this contract says; the two steward modes answer `/readyz` with 200 and
`"checks": {}`, because they have no endpoint to report on; `POST /v1/sparql` answers 503
`slot_idle` or `slot_not_ready` before it looks at the assertion; `GET /v1/status` and unknown
paths answer 501 `not_implemented`. Branch 14 replaces all of this with sections 6.1 to 6.3 as
written. The image still holds `/opt/ifp/supervisor/healthcheck.py`; branch 14 removes it.

## 8. Calls it makes, data, start-up, failure behaviour (until branch 54)

| Callee | How | When |
|---|---|---|
| `serving-db-<cell>` (slots) | JDBC as `r_<build>`, at most `ONTOP_POOL_MAX` connections | generated SQL |
| `record-db-<cell>` (steward modes) | JDBC as `steward_ro` or `steward_allwalls` | generated SQL over the views of schema `stw` |

It calls no other service and writes no audit event. It owns no table and writes no file
outside `/tmp`.

Start-up: read `public/keys.json`; start listening (`/healthz` answers 200); slot mode: read the
assignment file and act on it; steward modes: start the child.

| Failure | Behaviour |
|---|---|
| assignment file unreadable or invalid | state `assignment_invalid`; no child; queries 503 `slot_not_ready`; unhealthy. The builder's publish then fails and the old build stays live |
| the database refuses the reader role, or is down | the probe fails: state `failed`, unhealthy, queries 503 `slot_not_ready`; retried with back-off |
| the child exits | state `failed`; restarted with back-off |
| `public/keys.json` missing at start | the supervisor waits and retries; `/healthz` does not answer until it is read |
| unknown `kid` in a token | the key index is read again (at most once every 5 seconds); still unknown: 401 `assertion_invalid` or `session_invalid` |

## 9. Test plan (until branch 54)

Unit tests run without Java (the child is replaced by a stub that answers on a loopback port);
one integration test in the image build runs real Ontop against a PostgreSQL container.

| # | Case | Expected |
|---|---|---|
| 1 | slot with no assignment file | state `idle`; no Java process; `/readyz` 200; healthy; query gives 503 `slot_idle` |
| 2 | valid assignment appears | child started with the substituted mapping; probe passes; state `ready`, generation as written |
| 3 | happy path: allowed caller, matching session, right `build_id` | 200 with the SPARQL JSON result |
| 4 | **barrier**: no assertion; wrong audience (`ontop-slot-04` sent to slot 03); replayed; other cell | 401 / 403 with the codes of `tokens.md` 1.2; Ontop not called |
| 5 | **barrier**: caller `agent-risk-m001`, `ask-service`, `steward-query` on a slot | 403 `caller_not_allowed` |
| 6 | **barrier**: no session token; bad signature; expired; audience without `ontop-slot` | 401 `session_missing`, `session_invalid`, `session_expired`; 403 `session_wrong_audience` |
| 7 | **barrier**: session for another wall scope; another projection; another region | 403 `slot_assignment_mismatch` each time |
| 8 | **barrier**: steward session on a slot | 403 `slot_assignment_mismatch` |
| 9 | **barrier**: `build_test` session from `query-api`; agent session from `projection-builder` | 403 `session_kind_not_allowed` |
| 10 | **barrier**: body `build_id` of another build | 409 `build_identity_mismatch` |
| 11 | new generation with another build | old child stopped first; no query admitted in between (503 `slot_not_ready`); then `ready` for the new build; a session for the old scope now gets 403 |
| 12 | new generation with `state: idle` | child stopped; state `idle` |
| 13 | assignment naming another host, another database, a schema that is not the build id, another slot number, another region | state `assignment_invalid`; unhealthy; no child |
| 14 | half-written file (`assignment.json.tmp` only) | ignored |
| 15 | lower generation | ignored; state unchanged |
| 16 | the build's `build_identity` row holds another wall scope than the assignment | probe false: state `failed`, reason `identity_probe_failed`; never `ready` |
| 17 | reader role's password wrong | state `failed`; unhealthy |
| 18 | child killed | state `failed`, then restarted and `ready` again |
| 19 | port 8080 from another container on the same network | connection refused |
| 20 | `INSERT DATA`, `CONSTRUCT` | 422 `sparql_rejected` |
| 21 | query running past the limit | 504 `query_timeout` |
| 22 | `ontop-steward`: agent session; steward session | 403 `steward_session_required`; 200 |
| 23 | **barrier**: `ontop-steward-allwalls`: steward session with `all_walls` false; with `all_walls_exp` in the past; basis `approval` without `approval_id`; audience without `ontop-steward-allwalls` | 403 `all_walls_not_approved` (three times); 403 `session_wrong_audience` |
| 24 | `ontop-steward-allwalls` with an approved all-walls session | 200; rows behind walls and `stw.rejected_record` are readable |
| 25 | `ontop-steward` reading a class with walled rows | only rows with no wall (the database role decides) |
| 26 | `ONTOP_MODE=steward` with `RECORD_DB_USER=steward_allwalls` | the supervisor refuses to start |
| 27 | status route | no password in the answer; session token not needed; caller list enforced |
| 28 | logs | no query text, no password, no token |

## 10. Dependency risk: accepted alerts and the reserved fall-back (until branch 54)

The owner's decision on Ontop: accept it, pin the exact version, keep it on an internal network
with no outside access, document the known alerts as accepted, and keep "translate at build
time" as a fall-back. This section is where that is written down.

### 10.1 Accepted alerts (until branch 54)

An **alert** here is a known weakness of the dependency that we decided to live with. Facts are
those of the research report (checked 21 December 2026).

| Alert | Why accepted | What contains it |
|---|---|---|
| No release since 5.5.0 of 14 February 2026 (ten months without one) | 5.5.0 does what the platform needs (SELECT and ASK over PostgreSQL 18); no other open-source translator reads keys from PostgreSQL by itself | the version is pinned (`ontop/ontop:5.5.0`); the fall-back of 10.2 lets the platform answer without Ontop at run time |
| The project has a new corporate owner | the licence is Apache 2.0 and the pinned image keeps working whatever happens upstream | the pinned image; the fall-back of 10.2 |
| The image runs Java 11 on Ubuntu "jammy", an old runtime | Ontop 5.5.0 ships no newer base | no Ontop container has a route to the internet or a published port; the child process listens on the loopback address only and is reached only through the supervisor, which checks every credential; its database role is read-only and limited to one build schema (or to the steward views) |
| Findings of an image scanner on `ifp/ontop` | not known yet: the inputs name none by id, and none is invented here | to be added to this table, one row per finding, when the build branch scans the pinned image. Rule: a finding rated high or critical is either removed in the derived image or listed here with a reason and what contains it; the image is not used with an unlisted one |

What stays true whatever the alerts are: a query reaches Ontop only as a compiled template (or,
on the steward endpoints, a checked read-only SPARQL query), the answer is only rows, and the
rows a slot can read are fixed by the database role, not by Ontop.

### 10.2 The reserved fall-back: translated SQL (until branch 54)

If Ontop must be taken out of the answering path (a serious alert with no fix, or the project
ending), the platform can run the SQL that Ontop produced at build time instead of asking Ontop
at run time.

| Part | Where it is fixed |
|---|---|
| The SQL of a template, with its parameter order | the optional member `translated_sql` of the compiled template (`generated-layout.md`, 7.5) |
| How it is produced | the compiler, run with `--translate` in its tools container: it starts Ontop 5.5.0 in development mode (`ONTOP_DEV_MODE=true`, which adds the path `/ontop/reformulate`) against an empty build schema made from the builder's plan, sends each compiled template with marker constants in its slots, and stores the SQL that comes back with each marker replaced by a positional parameter. Development mode is used only there; it stays off in every running container (section 4) |
| Which engine answers | the query API's setting `QUERY_ENGINE`: `ontop` (default) or `translated_sql` (`api/query-api.md`, section 3) |
| What stays the same | every check of the query API, the build-identity check (it is part of the SQL), the per-build reader role, the envelope. Only the slot call is replaced by a query on `serving-db` as the build's reader |
| What is not covered | the steward endpoints (free-form SPARQL cannot be translated ahead of time); they stay on Ontop or are switched off |
| Proof that it works | one equivalence test in the query API's test plan: `risk/fund_holding_weight` gives the same facts with both engines |

In this build the default start uses `ontop`. The committed release carries `translated_sql` for
at least the one operation of the equivalence test; carrying it for every template is the step
to take when the fall-back is needed.

## Choices made here (until branch 54)

- One route, `POST /v1/sparql`, with a JSON request and the standard SPARQL JSON result passed
  back unchanged.
- The request names the `build_id`; the supervisor compares it with its assignment. This closes
  the gap between the registry look-up and the query when a slot is re-pointed in between.
- A `build_test` session is accepted only from `projection-builder`, and the builder may use
  nothing else.
- The status route needs the assertion only, so the builder can wait for a slot before it has a
  test session.
- Docker's health check uses `/readyz` (the real state), not `/healthz`; `/healthz` keeps the
  shape every service has.
- The child is bound to the loopback address with `-Dserver.address=127.0.0.1`; test 19 proves
  it. The pool settings `jdbc.pool.initialSize` and `jdbc.pool.maxSize` and the command-line
  flags are to be confirmed against Ontop 5.5.0 when the image is built.
- Only `SELECT` and `ASK` are served; Ontop's own error text is never passed on.
- Supervisor source lives in `services/ontop-supervisor/`; the Dockerfile stays where
  `topology.yaml` puts it.
- The fall-back of translating templates to SQL at build time is reserved, not switched on: the
  compiled template has a place for the SQL, the query API has the setting `QUERY_ENGINE`, and
  one test proves both engines agree (section 10). Development mode stays off in every running
  Ontop container.
- The accepted alerts are the three facts the research names; scanner findings are added when
  the image is scanned, never guessed.
