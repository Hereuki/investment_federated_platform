# audit-anchor

**Skeleton: stub.** This folder holds the image `ifp/audit-anchor`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `audit-anchor-<cell>`: Keeps the latest chain hashes outside the audit service's reach: accepts one anchor line at a time from audit-service and appends it to its own volume. Never rewrites.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m app`. Runs as user 10001 with a read-only root file system.

### Why this stub is not like the others

The memory limit of this service is 32 MiB (`docs/contracts/topology.yaml`). The health
check of the contract starts a second Python inside that same limit every ten seconds.
The usual stub (FastAPI and Uvicorn) does not fit. Measured on one machine:

| Stub | Memory when idle | At 32 MiB with no swap |
|---|---|---|
| FastAPI and Uvicorn, as the other stubs | about 33 MiB | stopped for lack of memory at once |
| `http.server` of the standard library | 20 MiB | stopped by its first health check |
| a plain socket (this one) | 16 MiB | healthy; five health checks in a row passed |

So this stub speaks the little HTTP it needs over a plain socket: one request per
connection, one connection at a time. It does not load pydantic either; `app/config.py`
reads the settings by hand, with the same rules and the same message as
`ifp_common.settings`.

The room that is left is small. At 28 MiB the first health check stopped it. A
`docker exec` at the same moment as a health check can still be too much when Docker has
no swap. With swap (the default of Docker Desktop) this does not happen. The real service
has to stay this small, or the limit in the topology has to grow.

Key files: public only (it verifies, it never signs). The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/audit-service.md`.

## Settings

Environment variables only, read in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `audit-anchor`. | `audit-anchor` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `ANCHOR_FILE` | text | The file anchor lines are appended to (volume <cell>-audit-anchor). | `/anchor/anchor.log` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- An unknown method answers 405; bytes that are not HTTP answer 400 `validation_failed`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines (never a path or a body).
- A request body is read and thrown away. On SIGTERM it stops within a second, exit code 0.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/audit-anchor/Dockerfile -t ifp/audit-anchor .
docker build -f services/audit-anchor/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The one path that accepts an anchor line from audit-service and appends it.
