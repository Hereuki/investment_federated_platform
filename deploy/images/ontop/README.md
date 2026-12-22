# ifp/ontop

Ontop `5.5.0` (the virtual knowledge graph engine) with three additions:

1. The PostgreSQL JDBC driver `42.7.15`, checked against a pinned SHA-256 while the image is
   built, at `/opt/ontop/jdbc/`, where Ontop looks for drivers.
2. A small Python supervisor at `/opt/ifp/supervisor/`. It is the process the container runs.
   Its code is in `services/ontop-supervisor/supervisor/`, its tests in
   `services/ontop-supervisor/tests/`. Contract: `docs/contracts/api/ontop-supervisor.md`.
3. The generated Ontop files of `generated/ontop/`, at `/opt/ifp/generated/ontop/`.

The same image runs as a query slot (`ontop-slot-<nn>-<cell>`) and as the two steward
endpoints (`ontop-steward-<cell>`, `ontop-steward-allwalls-<cell>`).

## Skeleton: what the supervisor does now

It starts **no Java process**. It answers on port 8000:

| Request | Answer |
|---|---|
| `GET /healthz` | 200 `{"status": "ok", "service": "...", "cell": "..."}` |
| `GET /readyz` | 200 `{"status": "ready", "checks": {"assignment": true, "endpoint": true}}`, or 503 `not_ready` (see below) |
| `POST /v1/sparql` (the query path) | 503 with the standard error body, code `slot_idle` or `slot_not_ready`. The caller's credentials are not looked at yet |
| any other path, also `GET /v1/status` | 501 `not_implemented`: not built yet |
| an unknown method | 405 `method_not_allowed` |
| bytes that are not HTTP | 400, code `validation_failed` |

What `/readyz` says, by the state of the container:

| State | `/readyz` | A query gets |
|---|---|---|
| Slot with no assignment (every slot of the skeleton) | 200, both checks true: an empty slot is a healthy slot | 503 `slot_idle` |
| Slot whose `assignment.json` cannot be read or is not valid | 503, `assignment: false` | 503 `slot_not_ready` |
| Slot with a valid assignment | 503, `endpoint: false`: the skeleton starts no Ontop, so it cannot serve the build | 503 `slot_not_ready` |
| Steward modes | 200 with no checks (`"checks": {}`): no Ontop runs yet, so nothing is claimed | 503 `slot_not_ready` |

The health check of the container asks `/readyz`.

Every answer carries `X-IFP-Request-Id` (the caller's, or a new one). A request body is read
and thrown away, up to 1 MiB. Bodies, queries and tokens are never logged. Logs are one JSON
object per line. The password in an assignment file is never returned or logged.

## Later

When a slot is assigned a build, the supervisor will start Ontop with the build's mapping and
database credentials, pass queries to it, and stop it when the slot is freed. Until then every
query gets one of the two 503 answers above.

## Settings

| Variable | Needed | Meaning |
|---|---|---|
| `IFP_SERVICE` | always | The container's identity, for example `ontop-slot-03`. |
| `IFP_CELL` | always | `eu` or `us`. |
| `ONTOP_MODE` | always | `slot`, `steward` or `steward-allwalls`. |
| `SLOT_NO` | mode `slot` | The slot number, `01` to `99`. |
| `SLOT_DIR` | no | The folder that holds this slot's `assignment.json`. Default `/run/ifp/slot`. |
| `RECORD_DB_USER` | steward modes | Must be `steward_ro` in mode `steward` and `steward_allwalls` in mode `steward-allwalls`. |
| `IFP_LOG_LEVEL` | no | `debug`, `info`, `warning`, `error`. Default `info`. |
| `ONTOP_SUPERVISOR_PORT` | no | The port. Default 8000. Used by the tests. |

A missing or wrong setting stops the start with exit code 64 and a plain message. Other
variables of the topology (database address, pool size) are not read yet.

## How it runs

User 10001, read-only root file system, `/tmp` as tmpfs, all capabilities dropped. It needs no
network to become healthy. Health check: `python /opt/ifp/supervisor/healthcheck.py`. On
SIGTERM it stops within a second with exit code 0.

Python is not part of the Ontop image. The build adds CPython 3.13.18 from the
`python-build-standalone` project (release `20261215`), for amd64 and arm64, each archive
checked against a pinned SHA-256. The supervisor uses the standard library only.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/ontop/Dockerfile -t ifp/ontop .
docker build -f deploy/images/ontop/Dockerfile --target test .
```

The second command runs the tests of `tests/` inside the image. The cases are in
`TESTPLAN.md`.

## Measured

- Test stage: 32 tests pass.
- A slot container (hardened as above, slot folder mounted read-only) was healthy, used
  18 MiB, and its only process was the supervisor. Measured once.
- In the full start all 20 slots and the 4 steward endpoints were healthy.
- Image size: 376 MB; the base image is 312 MB.
- The arm64 build: not built and not run*. Only its checksum was looked up.

\* Not measured.
