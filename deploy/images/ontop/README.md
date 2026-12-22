# ifp/ontop

Ontop `5.5.0` (the virtual knowledge graph engine) behind an in-house supervisor. Contract:
`docs/contracts/api/ontop-supervisor.md`. Accepted alerts of the dependency:
`docs/accepted-risks/ontop.md`.

The image holds:

1. The base image `ontop/ontop:5.5.0`, pinned by its fingerprint in the three `FROM` lines.
2. The PostgreSQL JDBC driver `42.7.15` (SHA-256 checked) at `/opt/ontop/jdbc/`, where Ontop's
   start script looks for drivers.
3. CPython 3.13.18 (python-build-standalone `20261215`, SHA-256 checked, amd64 and arm64) with
   the pinned packages of `libs/ifp_common/requirements.txt` and `ifp_common`; pip is removed.
4. The supervisor at `/opt/ifp/supervisor/` (source `services/ontop-supervisor/supervisor/`,
   tests `services/ontop-supervisor/tests/`).
5. `generated/ontop/` at `/opt/ifp/generated/ontop/` and `generated/policy/data.json` at
   `/app/generated/policy/data.json` (the registered wall scopes every session token is checked
   against).

One image, three modes (`ONTOP_MODE`): a query slot (`ontop-slot-<nn>-<cell>`, ten per cell) and
the two steward endpoints (`ontop-steward-<cell>`, `ontop-steward-allwalls-<cell>`).

## What the supervisor does

It is the only listener of the container (port 8000). It starts, stops and probes the Ontop
child (Java), which listens on `127.0.0.1:8080` only.

| Path | What |
|---|---|
| `POST /v1/sparql` | One `SELECT` or `ASK` query, after the admission checks 1 to 11 of the contract (6.1), in that order: the service assertion (audience = own identity), the caller list of the mode, the session token, `build_test` only from the builder, the slot's state, the token's projection, wall scope and region against the assignment, the body's `build_id`, the steward checks, the body's shape. The SPARQL JSON result of Ontop is passed back unchanged, with `X-IFP-Slot-Generation` on a slot |
| `GET /v1/status` | mode, state, reason, generation, build id, projection, wall scope, region, since, last probe. The assertion only, from a caller of the mode. No password |
| `GET /healthz` | 200 as soon as the supervisor listens (after `public/keys.json` was read) |
| `GET /readyz` | checks `assignment` (false in state `assignment_invalid`) and `endpoint` (true in `idle` or `ready`; a steward endpoint is never idle). Docker's probe |
| anything else | 404 `not_found`, 405 for a wrong method. Ontop's own paths (portal, `/ontop/reformulate`, `/sparql`) are never reachable |

States: `idle` (no assignment, **no Java**), `starting`, `ready` (the identity probe passed),
`assignment_invalid` (no Java), `failed` (restarted after 1 s, doubling to 30 s).

**Re-pointing (slot mode).** The supervisor looks at `SLOT_DIR/assignment.json` every
`SLOT_POLL_SECONDS` and acts only when `generation` grows; it never reads the temporary name. On a
new valid generation: no query is admitted from that moment; the child gets SIGTERM (SIGKILL
after 10 s) and its files are deleted; the files of the new build are written under
`/tmp/ontop/<generation>/` (mode 0600; `__BUILD_SCHEMA__` replaced by the build id); the child is
started; the identity probe (`ASK` on `ifp:Build` with the assignment's id, projection, wall
scope and region) must answer `true`. A file with `state: idle`, or a removed file, stops the
child. A file that fails a check gives `assignment_invalid` and no child.

**Steward modes.** The child is started at start-up with the fixed role (`steward_ro` or
`steward_allwalls`), the steward mapping and `lenses.json`, and probed with `ASK { ?s ?p ?o }`.
Before each Java start the supervisor checks, in a few milliseconds, that the role can sign in to
the record database and that schema `stw` holds its views; while not, the endpoint stays
`failed` without starting Java.

**The child.** `/opt/ontop/ontop endpoint --mapping --ontology --properties --port=8080 --lazy
--disable-portal-page` (`--lenses` in steward modes), environment `ONTOP_JAVA_ARGS="-Xmx<heap>m
-Dserver.address=127.0.0.1"` and nothing else of the supervisor's (no development mode). Its
properties: `jdbc.pool.initialSize=1`, `jdbc.pool.maxSize=<ONTOP_POOL_MAX>`,
`ontop.query.defaultTimeout=<ONTOP_QUERY_TIMEOUT_SECONDS>` (the three names were checked against
the Ontop 5.5.0 jars). Its output goes to `child.log` next to its files, not to the container
log; it is deleted with them.

Logs: one JSON object per line; refusals as `admission_refused` with the code and the caller;
never the query text, a token or a password.

## Settings

| Variable | Needed | Meaning |
|---|---|---|
| `IFP_SERVICE`, `IFP_CELL`, `IFP_REGION`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | as every service | `IFP_SERVICE` is `ontop-slot-<SLOT_NO>`, `ontop-steward` or `ontop-steward-allwalls` |
| `ONTOP_MODE` | always | `slot`, `steward` or `steward-allwalls` |
| `JAVA_HEAP_MB`, `ONTOP_POOL_MAX` | no | 384, 4 |
| `ONTOP_QUERY_TIMEOUT_SECONDS`, `ONTOP_START_TIMEOUT_SECONDS`, `ONTOP_PROBE_SECONDS` | no | 20, 120, 30 |
| `ONTOP_MAX_QUERY_BYTES`, `ONTOP_MAX_RESULT_BYTES` | no | 65536, 8388608 |
| `SLOT_NO`, `SERVING_DB_HOST` | mode `slot` | `01` to `10`; the only host an assignment may name |
| `SLOT_DIR`, `SLOT_POLL_SECONDS`, `SERVING_DB_PORT`, `SERVING_DB_NAME` | no | `/run/ifp/slot`, 1, 5432, `serving` |
| `RECORD_DB_HOST`, `RECORD_DB_USER`, `IFP_PW_STEWARD_RO` or `IFP_PW_STEWARD_ALLWALLS` | steward modes | the user must be `steward_ro` in mode `steward`, `steward_allwalls` in mode `steward-allwalls` |
| `RECORD_DB_PORT`, `RECORD_DB_NAME` | no | 5432, `record` |
| `ONTOP_SUPERVISOR_PORT` | no | 8000; tests only |

A missing or wrong setting stops the start with exit code 64 and a plain message that never
shows a value. If `public/keys.json` is missing the supervisor waits (event `keys_not_ready`) and
`/healthz` does not answer yet.

## How it runs

User 10001, read-only root file system, `/tmp` in memory (it also covers the volume path the base
image declares), all capabilities dropped, no new privileges, 1024 MiB, no published port.
Health check: the contract's bash probe of `/readyz` (`topology.yaml`, `healthchecks.ontop`);
the image holds no health check script. On SIGTERM the supervisor stops the Java child, then
exits with code 0.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/ontop/Dockerfile -t ifp/ontop .           the image
docker build -f deploy/images/ontop/Dockerfile --target test .          L1: the unit tests (no Java)
sh deploy/images/ontop/l2/run.sh                                        L2: real Ontop and databases
powershell -File deploy/images/ontop/l2/run.ps1                         the same on Windows
```

The L2 project (`compose.test.yaml`, name `ifp-t14`, `L2_PROJECT` to change it) builds the image,
the real `ifp/postgres` serving and record databases, the real `volumes-init` and `keys-init`,
a fixture loader and the test runner; no port is published, the network is internal, and the
script removes everything (`down --volumes`) at the end. The cases are in `TESTPLAN.md`.

## Known gaps

- **Steward lenses.** `generated/ontop/steward/lenses.json` names the base relation `base` and has
  no `columns`; Ontop 5.5.0 reads `baseRelation` and needs `columns` (it stops with a
  NullPointerException in `JsonBasicLens`). The format comes from `generated-layout.md`, 7.3, and
  the compiler (`compiler/compiler/ontop.py`). Until it is fixed there (CMP-17, branch 31), the
  steward endpoints of the stack cannot become ready; the L2 test image rewrites the two field
  names so that ONT-18 tests the steward modes. In the stack they are also `failed` until the
  record migrations are applied (ingest-batch, branch 12).
- **arm64.** Built and tested on amd64 only; the arm64 Python archive is pinned by its checksum
  but was not run*.

## Measured

On the development machine (Windows 11, Docker Desktop), amd64:

- L1: 53 tests pass in about 60 s.
- L2: 23 tests pass in about 2.5 minutes after the images are built (`run.sh`, from a new
  project). A slot becomes ready about 8 to 15 s after its assignment file is renamed (Java start
  and identity probe); a steward endpoint about 30 s after its container starts.
- ONT-17: after the 50 queries and the rest of the run, the slot's memory peak was 340 MiB
  (`memory.peak` 356,335,616 bytes) of its 1,024 MiB; not killed, not restarted. Measured once.
- ONT-16: twelve parallel heavy queries; the database never saw more than 4 connections of the
  slot.
- Stop: a slot serving a build stopped with exit code 0.
- Image size: 432 MB (the base image 312 MB).
- An idle slot: one process (the supervisor), no Java.

\* Not measured.
