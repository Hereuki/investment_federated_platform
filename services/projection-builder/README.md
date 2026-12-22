# projection-builder

**Skeleton: stub.** This folder holds the image `ifp/projection-builder`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `projection-builder-<cell>`: EP2. Takes build requests from the registry queue one at a time: select (wall scope and region first), weight, analyse, embed, publish to a free slot, test, switch.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/projection-builder.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `projection-builder`. | `projection-builder` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `RECORD_DB_HOST` | text | Host name of this cell's record database server. | `record-db-<cell>` |
| `RECORD_DB_NAME` | text | Name of the record database. | `record` |
| `IFP_PW_BUILDER_READER` | secret text | Password of the database role builder_reader (reads the record tables under row-level security). | demo secret (tokens.md, section 7.1) |
| `SERVING_DB_HOST` | text | Host name of this cell's serving database server (the build tables). | `serving-db-<cell>` |
| `SERVING_DB_NAME` | text | Name of the serving database. | `serving` |
| `IFP_PW_BUILDER` | secret text | Password of the database role builder (writes and locks a build). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_BUILD_VERIFIER` | secret text | Password of the database role build_verifier (the independent publish check). | demo secret (tokens.md, section 7.1) |
| `REGISTRY_URL` | text | Address of this cell's registry-api. | `http://registry-api-<cell>:8000` |
| `SESSION_URL` | text | Address of this cell's session-service. | `http://session-service-<cell>:8000` |
| `OPA_URL` | text | Address of this cell's policy engine (opa). | `http://opa-<cell>:8181` |
| `CATALOG_URL` | text | Address of this cell's catalog-api. | `http://catalog-api-<cell>:8000` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `EMBEDDING_URL` | text | Address of this cell's embedding model server. | `http://embedding-<cell>:8000` |
| `SLOT_URL_TEMPLATE` | text | Address of an Ontop slot; {nn} is replaced by the two-digit slot number. | `http://ontop-slot-{nn}-<cell>:8000` |
| `SLOTS_DIR` | text | Folder with one sub-folder per slot; the builder writes each slot's assignment file there. | `/run/ifp/slots` |
| `BUILD_CREDS_DIR` | text | Folder with one credential file per live build (tokens.md, section 6). | `/run/ifp/build-creds` |
| `BUILD_ROW_CAP` | whole number | The most rows one build may hold. | `50000` |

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
docker build -f services/projection-builder/Dockerfile -t ifp/projection-builder .
docker build -f services/projection-builder/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The build pipeline (select, weight, analyse, embed, publish, test, switch), slot assignment files, build credentials.
