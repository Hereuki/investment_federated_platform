# registry-api

**Skeleton: stub.** This folder holds the image `ifp/registry-api`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `registry-api-<cell>`: Dynamic state only: builds, slots and what is live; the build-request queue; query-time restrictions (the deny list).

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/registry-api.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `registry-api`. | `registry-api` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `PLATFORM_DB_HOST` | text | Host name of this cell's platform database server. | `platform-db-<cell>` |
| `DB_NAME` | text | Name of this service's own database on that server. | `registry` |
| `IFP_PW_REGISTRY_OWNER` | secret text | Password of the database role registry_owner (applies the migrations). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_REGISTRY_APP` | secret text | Password of the database role registry_app (day-to-day work). | demo secret (tokens.md, section 7.1) |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `REGISTRY_SLOT_COUNT` | whole number | How many Ontop slots this cell has. | `10` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/registry-api/Dockerfile -t ifp/registry-api .
docker build -f services/registry-api/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The registry API, the build queue, restrictions, migrations of database `registry`.
