# ingest

The image `ifp/ingest`, run as the job `ingest-batch-<cell>`: **EP1**, the first enforcement
point. Nothing enters the system of record (`record-db-<cell>`) without passing it.

Contract: `docs/contracts/api/ingest.md`, part A. Tables: `docs/contracts/data-model.md`, section 2.
Test plans: `docs/test-plans/ingest.md` (ING-01 to ING-20) and `docs/test-plans/db-record.md`
(DBR-01 to DBR-19); `TESTPLAN.md` maps every case to its test.

## What a run does

`python -m app.cli run` (the container's command), in this order (A5):

1. Reads and checks the generated files the image holds (below). A faulty file: exit 2, nothing done.
2. Waits until `catalog-api` and `audit-service` answer `/healthz` (at most `INGEST_WAIT_SECONDS`).
3. Writes `release.loaded`; refused: exit 3.
4. As `record_owner`: applies `generated/db/record/NNNN_*.sql` (`ifp_common.migrate`, lock key 7810,
   bookkeeping in `ctl.schema_migration`), then adds this cell's walls of
   `generated/policy/data.json` to `ctl.wall` (never removes one). The connection is closed.
5. As `ingest_writer` for the rest of the run: takes the run lock (advisory lock 7812, so two
   containers started at once load one after the other), inserts every product into
   `ctl.data_product`.
6. Registers in `catalog-api`: `PUT /v1/owners`, `PUT /v1/glossary`, `PUT /v1/products/{id}` for the
   21 products in dependency order. The body has exactly the 14 fields of `catalog-api.md` 5.2,
   made as `services/catalog-api/tests/demo.py` makes it.
7. Loads the batch products in dependency order (A7): a product after every product whose class
   tables it resolves into and after its lineage inputs; inside a product, objects the same way.
8. One batch per landing file (A8): `ctl.ingest_batch` row `running`, `ingest.batch.opened`, lineage
   `START`, then every line through the row pipeline, and all accepted rows, the quarantine rows and
   the final batch row in **one** transaction; `ingest.batch.closed`, lineage `COMPLETE`. A file
   already loaded (same product, file and SHA-256, status `done`) is skipped.
9. After each product with a new batch: its quality score and freshness to the catalog (A10).

**The row pipeline** (A9, `app/rows.py`), first failure decides: parse (`shape_violation`
`json`); wall tag from the plan's rule, no default (`missing_wall_tag`, `unknown_wall`); residency
(`wrong_residency`); the `reject` checks of `generated/checks/` (`shape_violation`, the check id);
time (`bad_time`); entity resolution of every `must_exist` end (`unresolved_entity`, the table);
duplicate key (same content: skipped and counted; other content: `conflicting_duplicate`). A line
is accepted or refused as a whole. Lines are handled in chunks of `INGEST_INSERT_ROWS`, one
`INSERT` per table per chunk inside a savepoint; if the database refuses one (the second barrier),
the chunk is done again line by line, each line in its own savepoint, and the refused line is
quarantined (`ifp:unknown_wall` -> `unknown_wall`, ...). `ifp:unknown_source` or
`ifp:append_only` fail the batch.

**Product checks** (A6): a derived product weaker than an input (rule 1 of
`generated-layout.md` 3.4) has every row quarantined `weaker_wall_rule`; an internal product
behind no wall without `public_approved_by` has every row quarantined `missing_wall_tag`. The
catalog refuses both registrations too (an expected refusal). Another refusal by the catalog makes
the product's files failed batches (`catalog_refused`).

**Dependencies that are not ready yet.** Every call to `catalog-api` and every audit event is
tried again, with a pause growing from 0.5 to 5 seconds, while the callee cannot be reached, does
not answer in time or answers 5xx, until `INGEST_WAIT_SECONDS` have passed since the call began.
`catalog-api` answers 503 until its own `release.loaded` is recorded, which can come after
`audit-service` is healthy. A 4xx is final. An audit event is sent again with the same
idempotency key, so it is never stored twice.

Exit codes (A12): 0 every found file loaded or loaded before (rejected rows are not an error); 1 a
batch failed; 2 the generated files are faulty or a migration failed; 3 a dependency did not
answer in time, or `audit-service` refused an event.

## Runs as

A job, once per `docker compose up`, user 10001, read-only root, 768 MiB. Networks
`<cell>-record` and `<cell>-control`. Landing volumes read-only: `global-ref` at
`/landing/global`, `<cell>-landing` at `/landing/cell`. Keys: `own/assertion.key` of
`ingest-batch`, the public folder. No listener.

The image holds the generated files ingestion reads, under `/app/generated/`: `db/record/`,
`ingest/`, `checks/`, `catalog/`, `policy/data.json`, `release.json`.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | | common; `IFP_SERVICE=ingest-batch`, `IFP_CELL` is `eu` or `us` |
| `RECORD_DB_HOST` | required | `record-db-<cell>` |
| `RECORD_DB_PORT`, `RECORD_DB_NAME` | `5432`, `record` | |
| `IFP_PW_RECORD_OWNER` | required | role `record_owner`, migrations and walls only |
| `IFP_PW_INGEST_WRITER` | required | role `ingest_writer`, everything else |
| `CATALOG_URL`, `AUDIT_URL` | required | |
| `LANDING_DIRS` | `/landing/global:/landing/cell` | landing roots, read in this order |
| `INGEST_WAIT_SECONDS` | `600` | how long to wait for a dependency |
| `INGEST_INSERT_ROWS` | `1000` | source lines per chunk (one insert statement per table) |

## Command line

```
docker compose run --rm ingest-batch-eu python -m app.cli run --product internal.holdings
docker compose run --rm ingest-batch-eu python -m app.cli status
```

`status` prints a header and one line per product: batches, failed batches, rows read, accepted,
rejected, last load. Exit code 0; 3 with one sentence when the database cannot be read.

## Build and test

Run from the repository root. Only Docker is needed.

```
# L1, unit tests (no database, no network): built into the test stage
docker build -f services/ingest/Dockerfile --target test .
#   with a base image of another name: add --build-context ifp/python-base=docker-image://<name>

# L2, two record servers of the platform's image, the platform's own volume, key and seed jobs,
# the real catalog-api, an audit stand-in, the image under test
services/ingest/checks/l2.sh
```

`checks/l2.sh` builds and starts a throw-away Compose project `ifp-t12` (`compose.test.yaml`; no
published port; another name with `L2_PROJECT=<name>`), runs every step and removes the project,
its volumes and its images. `KEEP=1` leaves it running; `checks/l2.sh down` removes it. Steps:
(0) DBR-03; (1) the platform's jobs and `ingest-batch-eu` as the platform starts them; (2) the
main suite; (3) the container run again; (3b) `catalog-api` restarted while `audit-service`
refuses its events (503 until its release is recorded), and the container started meanwhile
retries; (4) the fixture scenarios on the scratch server; (5) two
containers at once; (6) a class added to the ontology and the repository's compiler run again;
(7) a restart of the database; (8) the command line.

## Slice check on the running stack

After `docker compose up --build -d` and `docker compose wait welcome`:

```
docker compose exec record-db-eu psql -U postgres -d record -c "SELECT 'holding' AS t, walls, count(*) FROM rec.holding WHERE 'M-EU-001' = ANY(walls) GROUP BY walls UNION ALL SELECT 'factor_exposure', walls, count(*) FROM rec.factor_exposure WHERE 'M-EU-001' = ANY(walls) GROUP BY walls UNION ALL SELECT 'refused ' || reason_code, NULL, count(*) FROM quarantine.rejected_record WHERE payload->>'client_id' = 'CLI-EU-0099' GROUP BY reason_code"
```

Expected: `holding {M-EU-001} 20`, `factor_exposure {M-EU-001} 16`, `refused wrong_residency 1`.

## Choices

1. **DBR-14 against the contract.** The test plan says `ingest_writer` may only insert into the
   record tables. `data-model.md` 2.1 gives it SELECT too, and entity resolution and the duplicate
   check need it. The contract wins; the test checks that it has no other right.
2. **The run lock** (advisory lock 7812, held by `ingest_writer` for the whole run) is not named by
   the contract. It is what lets two containers started at once (ING-17) load each file once.
   7810 is the migration lock of the contract, 7811 is `tick-ingest`'s.
3. **A plan without a wall rule** is a faulty generated file (exit 2, nothing loaded): there is no
   default, and the compiler would not write one (ING-02).
4. **Unique checks** count a line's key when the line passes every other `reject` check. Lines are
   unique per file; a key seen in an earlier batch is the duplicate stage's business.
5. **The `rows` wall rule** takes an empty array as "behind no wall" (the producer computed it;
   the public ticks need it); a missing value is `missing_wall_tag`.
6. **Lineage events of a derived product** carry its declared inputs (`product:<input>`) besides
   the landing file (ING-16).
7. **Quality**: a product with no accepted row in the run is posted with score `0.000`; freshness
   is posted only when a row was appended. Lineage, quality and freshness of a product the catalog
   refused are not posted (the catalog would answer 404 or `dataset_unknown`).
8. **A failed batch without reading** (`manifest_mismatch`, `file_hash_mismatch`, `catalog_refused`)
   still has its `ctl.ingest_batch` row and its opened and closed events (`outcome = error`).
9. **The superuser of `record-db`** loses its password at the end of the first start
   (`deploy/db/record/02_superuser_local_only.sql`, as `audit-db` does), for DBR-04.

## Only the EU cell is built and tested

The US cell runs the same image with `IFP_CELL=us`. Not built or tested in this branch: a run
with `IFP_CELL=us` against a US record server, the US walls (`M-US-001`, `M-US-002`,
`RL-US-01`), `wrong_residency` for an `EU` row in the US cell, the US planted rejects, and an L2
project for the US cell.
