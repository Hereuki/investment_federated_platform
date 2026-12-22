# oversight-service

**Skeleton: stub.** This folder holds the image `ifp/oversight-service`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `oversight-service-<cell>`: Steward and oversight actions: two-person approvals, all-walls steward sessions, adding or removing a restriction, steward console queries, audit reference look-up, erasure requests. Keeps no data of its own.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/oversight-service.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `oversight-service`. | `oversight-service` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `KEYCLOAK_ISSUER` | text | The issuer written in Keycloak tokens (the address a browser sees). | `http://localhost:8082/realms/ifp` |
| `PLATFORM_AUDIENCE` | text | The audience a Keycloak token must carry to be accepted in this cell. | `ifp-platform-<cell>` |
| `SESSION_URL` | text | Address of this cell's session-service. | `http://session-service-<cell>:8000` |
| `REGISTRY_URL` | text | Address of this cell's registry-api. | `http://registry-api-<cell>:8000` |
| `CATALOG_URL` | text | Address of this cell's catalog-api. | `http://catalog-api-<cell>:8000` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `STEWARD_QUERY_URL` | text | Address of this cell's steward-query. | `http://steward-query-<cell>:8000` |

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
docker build -f services/oversight-service/Dockerfile -t ifp/oversight-service .
docker build -f services/oversight-service/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The steward and oversight API (approvals, restrictions, console queries, audit look-up, erasure).
