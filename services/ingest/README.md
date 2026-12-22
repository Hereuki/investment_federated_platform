# ingest

**Skeleton: stub.** This folder holds the image `ifp/ingest`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `ingest-batch-<cell>`: EP1. Applies the generated record-table migrations, registers the data products in the catalog, then maps, validates, resolves and appends tagged rows. Rejects go to the quarantine. Safe to run again.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

A job: it runs once and exits. Started with `python -m app`. Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key of identity ingest-batch) and public. The stub does not read them yet.


## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `ingest-batch`. | `ingest-batch` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `RECORD_DB_HOST` | text | Host name of this cell's record database server. | `record-db-<cell>` |
| `RECORD_DB_NAME` | text | Name of the record database. | `record` |
| `IFP_PW_RECORD_OWNER` | secret text | Password of the database role record_owner (applies the record-table migrations). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_INGEST_WRITER` | secret text | Password of the database role ingest_writer (appends tagged rows, writes the quarantine). | demo secret (tokens.md, section 7.1) |
| `CATALOG_URL` | text | Address of this cell's catalog-api. | `http://catalog-api-<cell>:8000` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `LANDING_DIRS` | text | The folders with landing files, separated by a colon. | `/landing/global:/landing/cell` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message (exit code 1).
- It logs one line: `skeleton: nothing to do yet`.
- It exits with code 0. It is safe to run again.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/ingest/Dockerfile -t ifp/ingest .
docker build -f services/ingest/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The record-table migrations, catalog registration, mapping, validation and tagging (EP1), the quarantine.
