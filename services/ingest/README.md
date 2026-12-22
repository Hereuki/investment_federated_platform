# ingest

The image `ifp/ingest`: the job `ingest-batch-<cell>`, EP1 (`docs/contracts/api/ingest.md`, part A).
It applies the generated record-table migrations as `record_owner`, adds this cell's walls to
`ctl.wall`, then loads every complete landing folder of `/landing/global` and `/landing/cell` as
`ingest_writer`: wall tag, residency tag, data checks, time, entity resolution, append. A refused
row goes to `quarantine.rejected_record` with its reason. A file already loaded (same product,
file and SHA-256, status done) is skipped, so a second run loads nothing.

Command: `python -m app.cli run` (the image's CMD; `python -m app` does the same),
`python -m app.cli run --product <id>`, `python -m app.cli status`. Exit codes as in A12.

The image holds `generated/db/record/`, `ingest/`, `checks/`, `catalog/`, `policy/data.json`,
`release.json` under `/app/generated/` (setting `INGEST_GENERATED_DIR`).

## How it runs

A job: it runs once and exits. Started with `python -m app`. Runs as user 10001 with a read-only root file system.

Key files: own (`assertion.key` of identity ingest-batch, signs the calls to audit-service and catalog-api) and public.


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
| `RECORD_DB_PORT` | whole number, optional | Default `5432`. | - |
| `INGEST_WAIT_SECONDS` | whole number, optional | How long to wait for record-db and audit-service. Default `600`. | - |

## Build and test

From the repository root; only Docker is needed, the base image must exist.

```
docker build -f services/ingest/Dockerfile --target test .
docker compose -f services/ingest/compose.test.yaml -p dd-ingest run --build --rm check
docker compose -f services/ingest/compose.test.yaml -p dd-ingest down -v --rmi local
```

The first runs the unit tests (`tests/`). The second is the slice check of plan branch 12: the
platform's PostgreSQL with `deploy/db/record`, volumes-init, keys-init, seed-data (global and
cell), a fake audit service and catalog stub (`itest/fakes.py`), ingest-batch twice, then
`itest/check_slice.py`.

Measured once: 34 batches in about 11 s; 1,567 graph rows and 3,036 series points in cell eu;
the holdings of M-EU-001 (20 on 2026-09-30) and its 16 factor exposures (8 on 2026-12-11, 8 on
2026-12-18) with walls {M-EU-001}; exactly five quarantine rows (missing_wall_tag, unknown_wall,
shape_violation, unresolved_entity of internal.holdings; wrong_residency of internal.clients);
quality score 0.950 for alternative.esg_scores; the second run loaded nothing.

## Not built in the demo branch

- Catalog: when catalog-api answers 501 `not_implemented` (the skeleton stub), the job logs
  `catalog_not_built` once and loads without registering. Lineage events (`POST /v1/lineage`)
  are not sent; `PUT /v1/glossary` is not sent (no `glossary.json` yet). The body of
  `PUT /v1/products/{id}` is not checked against a real catalog.
- A duplicate key is always counted as `rows_duplicate`; `conflicting_duplicate` (same key,
  other content) is not told apart.
- Rows are inserted one by one (`INGEST_INSERT_ROWS` is not read).
- The audit service must accept `release.loaded` and the batch events: until the real
  audit-service is merged, ingest-batch waits `INGEST_WAIT_SECONDS` and exits 3 in the stack.
