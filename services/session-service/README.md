# session-service

**Skeleton: stub.** This folder holds the image `ifp/session-service`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `session-service-<cell>`: Checks Keycloak tokens, reads entitlements from them, issues the session token bound to ONE wall scope, keeps approvals and the list of closed sessions.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key, session.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/session-service.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `session-service`. | `session-service` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `PLATFORM_DB_HOST` | text | Host name of this cell's platform database server. | `platform-db-<cell>` |
| `DB_NAME` | text | Name of this service's own database on that server. | `session` |
| `IFP_PW_SESSION_OWNER` | secret text | Password of the database role session_owner (applies the migrations). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_SESSION_APP` | secret text | Password of the database role session_app (day-to-day work). | demo secret (tokens.md, section 7.1) |
| `KEYCLOAK_ISSUER` | text | The issuer written in Keycloak tokens (the address a browser sees). | `http://localhost:8082/realms/ifp` |
| `KEYCLOAK_INTERNAL_URL` | text | Address of Keycloak inside Docker, used to fetch its public keys. | `http://keycloak:8080` |
| `PLATFORM_AUDIENCE` | text | The audience a Keycloak token must carry to be accepted in this cell. | `ifp-platform-<cell>` |
| `OPA_URL` | text | Address of this cell's policy engine (opa). | `http://opa-<cell>:8181` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |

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
docker build -f services/session-service/Dockerfile -t ifp/session-service .
docker build -f services/session-service/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The session API, the Keycloak token check, approvals, migrations of database `session`.
