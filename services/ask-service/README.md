# ask-service

**Skeleton: stub.** This folder holds the image `ifp/ask-service`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `ask-service-<cell>`: People's way in. Lists working contexts, proposes the agent, obtains the session, opens the run at the gateway, starts and watches the agent, checks envelope signatures, files the answer, closes the session, reopens stored answers. Passes steward and oversight requests on to oversight-service.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key, question-hash.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/ask-service.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `ask-service`. | `ask-service` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `PLATFORM_DB_HOST` | text | Host name of this cell's platform database server. | `platform-db-<cell>` |
| `DB_NAME` | text | Name of this service's own database on that server. | `ask` |
| `IFP_PW_ASK_OWNER` | secret text | Password of the database role ask_owner (applies the migrations). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_ASK_APP` | secret text | Password of the database role ask_app (day-to-day work). | demo secret (tokens.md, section 7.1) |
| `KEYCLOAK_ISSUER` | text | The issuer written in Keycloak tokens (the address a browser sees). | `http://localhost:8082/realms/ifp` |
| `PLATFORM_AUDIENCE` | text | The audience a Keycloak token must carry to be accepted in this cell. | `ifp-platform-<cell>` |
| `SESSION_URL` | text | Address of this cell's session-service. | `http://session-service-<cell>:8000` |
| `REGISTRY_URL` | text | Address of this cell's registry-api. | `http://registry-api-<cell>:8000` |
| `QUERY_URL` | text | Address of this cell's query-api (the agents instance). | `http://query-api-<cell>:8000` |
| `LLM_GATEWAY_URL` | text | Address of this cell's llm-gateway. | `http://llm-gateway-<cell>:8000` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `OVERSIGHT_URL` | text | Address of this cell's oversight-service. | `http://oversight-service-<cell>:8000` |
| `EMBEDDING_URL` | text | Address of this cell's embedding model server. | `http://embedding-<cell>:8000` |
| `AGENT_URL_TEMPLATE` | text | Address of an agent container; {agent} and {scope} are replaced per run. | `http://agent-{agent}-{scope}-<cell>:8000` |
| `XREGION_URL` | text | Address of the cross-region broker. | `http://xregion-broker:8000` |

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
docker build -f services/ask-service/Dockerfile -t ifp/ask-service .
docker build -f services/ask-service/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The API the portal calls, the run life cycle, the turn index, migrations of database `ask`.
