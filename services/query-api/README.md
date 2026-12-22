# query-api

**Skeleton: stub.** This folder holds the image `ifp/query-api`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

One image runs as four different containers. The setting `QUERY_API_MODE` says which one.

## What it will do

- `query-api-<cell>` (mode `agents`): EP3, agents only. One OpenAPI operation and one identical MCP tool per approved template; checks token, session state and policy, picks the build, probes build identity, fills the template, applies restrictions, signs the envelope, writes the audit records.
- `steward-query-<cell>` (mode `steward`): The query API image in steward mode: free-form read-only SPARQL for stewards and compliance. The only caller of the steward Ontop endpoints; not on any agent network.
- `systems-query-<cell>` (mode `systems`): The query API image in systems mode: the door for other registered internal systems. Serves only the 'no wall' scope.
- `xregion-query-<cell>` (mode `xregion`, profile `xregion` only): The query API image in xregion mode: answers the cross-region broker with aggregate-only envelopes (totals over groups of a minimum size).

The first three are part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (`assertion.key`, `envelope.key`) and public. The stub does not read them yet.

Each mode has its own identity. The image refuses to start when `IFP_SERVICE` does not match the mode.

| `QUERY_API_MODE` | `IFP_SERVICE` | Container |
|---|---|---|
| `agents` | `query-api` | `query-api-<cell>` |
| `steward` | `steward-query` | `steward-query-<cell>` |
| `systems` | `systems-query` | `systems-query-<cell>` |
| `xregion` | `xregion-query` | `xregion-query-<cell>` |

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/query-api.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

All modes:

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | The region: `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. Must match the mode (table above). | see above |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `QUERY_API_MODE` | one of `agents`, `steward`, `systems`, `xregion` | Which of the four instances this container is. | see above |
| `SESSION_URL` | text | Address of this cell's session-service. | `http://session-service-<cell>:8000` |
| `OPA_URL` | text | Address of this cell's policy engine (opa). | `http://opa-<cell>:8181` |
| `REGISTRY_URL` | text | Address of this cell's registry-api. | `http://registry-api-<cell>:8000` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |

Per mode (x = required in that mode, - = not read):

| Variable | Kind | agents | steward | systems | xregion | Meaning | Value in the topology |
|---|---|---|---|---|---|---|---|
| `CATALOG_URL` | text | x | - | x | - | Address of this cell's catalog-api. | `http://catalog-api-<cell>:8000` |
| `EMBEDDING_URL` | text | x | - | - | - | Address of this cell's embedding model server. | `http://embedding-<cell>:8000` |
| `SLOT_URL_TEMPLATE` | text | x | - | x | x | Address of an Ontop slot; `{nn}` is replaced by the two-digit slot number. | `http://ontop-slot-{nn}-<cell>:8000` |
| `SERVING_DB_HOST` | text | x | - | x | x | Host name of this cell's serving database server (the build tables). | `serving-db-<cell>` |
| `SERVING_DB_NAME` | text | x | - | x | x | Name of the serving database. | `serving` |
| `LIVE_DB_HOST` | text | x | - | - | - | Host name of this cell's live database server (latest tick values). | `live-db-<cell>` |
| `LIVE_DB_NAME` | text | x | - | - | - | Name of the live database. | `live` |
| `IFP_PW_LIVE_READER` | secret text | x | - | - | - | Password of the database role live_reader (reads the latest values). | demo secret (tokens.md, section 7.1) |
| `BUILD_CREDS_DIR` | text | x | - | x | x | Folder with one credential file per live build (tokens.md, section 6). | `/run/ifp/build-creds` |
| `XREGION_URL` | text | x | - | - | - | Address of the cross-region broker. | `http://xregion-broker:8000` |
| `STEWARD_ONTOP_URL` | text | - | x | - | - | Address of the steward Ontop endpoint (rows behind no wall). | `http://ontop-steward-<cell>:8000` |
| `STEWARD_ALLWALLS_ONTOP_URL` | text | - | x | - | - | Address of the all-walls steward Ontop endpoint. | `http://ontop-steward-allwalls-<cell>:8000` |

## What the stub does now

- It reads the settings of its mode. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/query-api/Dockerfile -t ifp/query-api .
docker build -f services/query-api/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The operations (REST and MCP) of the agents and systems instances, the steward route, the
aggregate-only route, the build identity probe, restrictions, signed envelopes, audit records.
