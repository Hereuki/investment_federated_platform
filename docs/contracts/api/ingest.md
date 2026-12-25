# ingest: batch ingestion (EP1), and the jobs that make the landing files

Terms used here:

- **EP1**: the first enforcement point. Nothing enters the system of record without passing it.
- **Landing file**: a file a source delivers, one JSON object per line, waiting to be loaded.
- **Landing volume**: the folder where landing files are put. Ingestion reads it; it never
  writes there.
- **Plan**: the compiled mapping of one data product (`generated/ingest/<product>.plan.json`):
  which file feeds which record table, and how rows are tagged.
- **Tag**: the columns every record row must carry: its walls, its residency, its times, its
  source.
- **Entity resolution**: checking that an identifier a row points at (an instrument, a
  portfolio) exists in the system of record.
- **Quarantine**: the table that keeps every refused row with the reason, instead of dropping it.
- **Batch**: the load of one landing file. It has an id, `bat_` + 32 hex.

This file covers three jobs:

| Job | Image | What it does |
|---|---|---|
| `ref-publish` (once, global) | `ifp/seed-data` | writes the landing files of the GLOBAL data products |
| `seed-data-<cell>` | `ifp/seed-data` | writes the landing files of one cell's data products |
| `ingest-batch-<cell>` | `ifp/ingest` | EP1: loads the landing files into `record-db-<cell>` |

None of them serves HTTP. The tick stream has its own contract (`api/stream.md`).

---

## Part A - `ingest-batch`

### A1. Purpose

`ingest-batch` applies the generated record-table migrations, registers the data products in the
catalog, and loads every complete landing file: it maps rows to record tables, validates them,
resolves the entities they point at, tags them and appends them. A row that fails goes to the
quarantine with a reason. It never updates or deletes a record row, and it can be run again at
any time without loading anything twice.

### A2. Runs as

| Item | Value |
|---|---|
| Container | `ingest-batch-<cell>`; a job: it runs once per `docker compose up` and exits |
| Image | `ifp/ingest` (`services/ingest/`); holds `generated/db/record/`, `generated/ingest/`, `generated/checks/`, `generated/catalog/`, `generated/policy/data.json`, `generated/release.json` |
| Command | `python -m app.cli run` |
| Networks | `<cell>-record`, `<cell>-control` |
| Volumes | `<cell>-landing` at `/landing/cell` (read-only); `global-ref` at `/landing/global` (read-only) |
| Keys | `private/ingest-batch/assertion.key`; the public folder |
| Memory limit | 768 MiB |
| Waits for | `keys-init-<cell>`, `seed-data-<cell>`, `ref-publish` completed; `record-db-<cell>`, `catalog-api-<cell>`, `audit-service-<cell>` healthy |
| Others wait for it | `tick-ingest`, the steward Ontop endpoints (until branch 54; they leave the default start in branch 53), `first-builds` and `welcome` start only after it exits with code 0; from branch 46 also the two steward loaders (A14) |

Who may call it: nobody. It has no listener.

### A3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=ingest-batch` |
| `RECORD_DB_HOST`, `RECORD_DB_PORT`, `RECORD_DB_NAME` | | required, `5432`, `record` | |
| `IFP_PW_RECORD_OWNER` | string | required | role `record_owner`; used only to apply migrations |
| `IFP_PW_INGEST_WRITER` | string | required | role `ingest_writer`; everything else |
| `CATALOG_URL`, `AUDIT_URL` | string | required | |
| `LANDING_DIRS` | string | `/landing/global:/landing/cell` | landing roots, separated by `:`, read in this order |
| `INGEST_WAIT_SECONDS` | integer | `600` | how long to wait for a dependency before giving up |
| `INGEST_INSERT_ROWS` | integer | `1000` | rows per insert statement |

### A4. Inputs

Landing layout (`generated-layout.md`, 3.6):

```
<landing root>/<product id>/<object>.jsonl     one JSON object per line
<landing root>/<product id>/_manifest.json     written last by the producer
```

| Rule | Detail |
|---|---|
| A folder without `_manifest.json`, or with `complete` not true | ignored (the producer has not finished). Logged as `landing_incomplete` |
| A folder whose name is not a product of `generated/ingest/` | ignored. Logged as `landing_unknown_product` |
| `_manifest.json` `product` differs from the folder name; `contract_version` differs from the plan's; `cell` is neither null nor this cell | every file of the folder is a failed batch: `manifest_mismatch` |
| A file named by the plan but not by the manifest | skipped; logged as `landing_file_missing` |
| A file's SHA-256 differs from the manifest's | failed batch: `file_hash_mismatch` |
| A file already loaded (a `ctl.ingest_batch` row with the same `product_id`, `landing_file`, `file_sha256` and status `done`) | skipped. This is what makes a second run load nothing |

Generated inputs: the plan and the checks of each product (`generated-layout.md`, 7.6 and 7.7),
`generated/catalog/products.json` and `glossary.json`, the walls of this cell from
`generated/policy/data.json`.

### A5. What a run does, in order

| # | Step | Detail |
|---|---|---|
| 1 | Wait | until `record-db`, `catalog-api` and `audit-service` answer; at most `INGEST_WAIT_SECONDS` |
| 2 | Audit `release.loaded` | must be accepted |
| 3 | Migrations | apply `generated/db/record/NNNN_*.sql` as `record_owner` (`ifp_common.migrate.apply_migrations`, lock key `7810`). Additive only; a second run applies nothing. Still as `record_owner`, in the same step: add this cell's walls from `generated/policy/data.json` to `ctl.wall` (never remove one). This is the only code that writes `ctl.wall`; the connection as `record_owner` is closed before any data is read |
| 4 | Control tables | as `ingest_writer`: upsert every product of `generated/ingest/` into `ctl.data_product`. `ingest_writer` can read `ctl.wall` and cannot change it, so the wall check of the database trigger does not depend on the loading code (`data-model.md`, 2.4) |
| 5 | Catalog | `PUT /v1/owners`, `PUT /v1/glossary`, then `PUT /v1/products/{id}` for every product, inputs before the products derived from them (`api/catalog-api.md`) |
| 6 | Product checks (A6) | a product that fails them is not loaded; its rows go to the quarantine |
| 7 | Order | products are loaded so that a product whose rows point at entities of another product comes after it (A7) |
| 8 | Load | one batch per landing file (A8) |
| 9 | After each product | post its quality score and freshness to the catalog (A10) |
| 10 | Summary | one log line per product and one for the run; exit (A12) |

### A6. Product checks (the wall rule of a derived product)

Made by `ingest-batch` from the plans, before a product's first row is read, and again by
`catalog-api` when the product is registered:

| Check | If it fails |
|---|---|
| **A derived product may not be weaker than its inputs**: for every product in `lineage_inputs`, the product's wall rule has at least the strength the rule of `generated-layout.md`, 3.4 requires | every row of every landing file of the product is quarantined with `weaker_wall_rule` (`reason_detail` = the input's product id); nothing is appended |
| **An internal product behind no wall needs a named approval**: `family` is `internal`, the wall rule is `none`, and `public_approved_by` (from `products.json`) is empty | every row is quarantined with `missing_wall_tag` (`reason_detail` = `public_approved_by`); nothing is appended |
| The catalog refused the registration for another reason | the product's files are failed batches: `catalog_refused` |

### A7. Load order

Product X depends on product Y if a write of X has `resolve.table` or `src_resolve.table` (the
`to` end and the `from` end of a relation, `generated-layout.md`, 7.6) = a class table that Y
writes (and X is not Y), or Y is in X's `lineage_inputs`. Products are loaded in dependency
order, ties by product id. Inside one product, objects are ordered the same way. A cycle is a
defect of the generated files: exit code 2.

Global products (`/landing/global`) and cell products (`/landing/cell`) are ordered together.

### A8. One batch (one landing file)

1. Make the batch id. Insert the `ctl.ingest_batch` row with status `running`.
2. Audit `ingest.batch.opened`. If it is not accepted, the file is not read; the run stops with
   exit code 3.
3. Post the lineage event `START` (job `ingest.<product id>`; run id = the 32 hex of the batch
   id written as a UUID; input `landing:<product id>/<file>`; output `product:<product id>`).
4. Read the file line by line. Each line goes through the row pipeline (A9). All accepted rows,
   all quarantine rows and the final batch row are written in **one** transaction as
   `ingest_writer`.
5. Update the batch row: `rows_read`, `rows_accepted`, `rows_rejected`, `finished_at`, status
   `done`. Commit.
6. Audit `ingest.batch.closed` (`pair_of` = the opened event), lineage `COMPLETE`.

If anything but a row fails (the database goes away, the file cannot be read): the transaction
is rolled back, the batch row is set to `failed` in a new transaction, `ingest.batch.closed` is
written with `outcome = error`, lineage `FAIL`, and the run goes on with the next product that
does not depend on this one.

A source line is accepted or rejected **as a whole**: if one of its writes fails, none of its
writes is kept.

### A9. The row pipeline

For each line, in this order. The first failure decides the reason; the line then goes to
`quarantine.rejected_record` (`batch_id`, `product_id`, `target_table` = the first table the
plan writes for the object, `source_row` = line number from 1, `reason_code`, `reason_detail` =
the id of the failed check or rule, `payload` = the line as it arrived).

| # | Stage | Rule | Reason on failure |
|---|---|---|---|
| 1 | Parse | the line is one JSON object | `shape_violation` (`json`) |
| 2 | **Wall tag** | from the plan's `walls` rule. `none`: `{}`. `constant`: that set. `column`: the one wall named in the column; the value must be a registered wall of this cell of the kind `wall_key` names. `rows`: the array in the column, each a registered wall. The result is sorted and without duplicates. **There is no default**: a rule that yields no value is a rejection, never "no wall" | empty or missing value: `missing_wall_tag`; unregistered wall, or wrong kind: `unknown_wall` |
| 3 | **Residency tag** | from the plan's `residency` rule. `global`: `GLOBAL`. `cell`: this cell's region. `column`: the value of the column, which must be `GLOBAL` or this cell's region | `wrong_residency` |
| 4 | Shape | every check of `generated/checks/<product>.checks.json` for this object with `severity: reject` (`required`, `datatype`, `scale`, `pattern`, `range`, `in`, `unique` within the file, `not_future`; `generated-layout.md`, 7.7) | `shape_violation` (the check id) |
| 5 | Time | `valid_from` is a date; `valid_to`, if given, is later than `valid_from`; `known_at` is a timestamp not later than now | `bad_time` |
| 6 | **Entity resolution** | for every write with `resolve` or `src_resolve` (`mode: must_exist`), so for either end of a relation: the id exists in the named class table (any version, not retracted), or is accepted earlier in this same file, or is written by this same line | `unresolved_entity` (the table name) |
| 7 | Duplicate | a row with the same key (`id`, `valid_from`, `known_at`; for a relation `src_id`, `dst_id`, `valid_from`, `known_at`) already exists. Same content: the line is skipped and counted as `rows_duplicate`, not as a rejection. Other content: rejected | `conflicting_duplicate` |
| 8 | Append | insert the row's writes with the tag columns | see "second barrier" |

Checks with `severity: score` never reject; they only count toward the quality score (A10).

Stage 5 compares `known_at` with the clock. The demo data is known up to
`2026-12-18T18:00:00Z`, so the demo loads only when the clock is at or after that moment
(`demo-world.md`, section 1). A relation write whose `src_id` or `dst_id` is empty is left out
without an error; the other writes of the line are kept (`generated-layout.md`, 3.3).

Tag columns of every appended row (`data-model.md`, 2.3):

| Column | Value |
|---|---|
| `walls` | stage 2 |
| `residency` | stage 3 |
| `valid_from`, `valid_to` | the source columns the plan's `time` names; `valid_to` NULL when the plan gives none |
| `known_at` | the plan's `time.known_at` column if the product has `records_availability = true`; otherwise the moment the batch started |
| `recorded_at` | set by the database |
| `source` | the product id |
| `batch_id` | the batch id |
| `retracted` | `false` |

**Second barrier.** The database enforces the tags again (`data-model.md`, 2.4). Each line's
inserts run inside a savepoint; if the database refuses one, the line is rolled back to the
savepoint and quarantined: message `ifp:unknown_wall` or `ifp:walls_not_canonical` ->
`unknown_wall`; `ifp:wrong_residency` -> `wrong_residency`; SQLSTATE `23502` on `walls` ->
`missing_wall_tag`; anything else -> `shape_violation` with `reason_detail` = `database:<SQLSTATE>`.
`ifp:unknown_source` and `ifp:append_only` are defects: the batch fails.

### A10. What it reports

| To | What | When |
|---|---|---|
| `catalog-api` | `PUT /v1/owners`, `PUT /v1/glossary`, `PUT /v1/products/{id}` | step 5 |
| `catalog-api` | `POST /v1/lineage`: `START`, then `COMPLETE` or `FAIL` | around each batch |
| `catalog-api` | `POST /v1/products/{id}/quality`: `score` = accepted rows of the product (all its files in this run) that pass every `score` check, divided by its accepted rows, three decimals; `checks_passed` and `checks_failed` = those two row counts; `target` = the product's `quality_target`; `batch_id` = its last batch | after each product with at least one new batch |
| `catalog-api` | `PUT /v1/products/{id}/freshness`: `last_loaded_at` = now, `last_known_at` = the latest `known_at` appended | the same |
| `audit-service` | `release.loaded` | step 2 |
| `audit-service` | `ingest.batch.opened` before a file is read; `ingest.batch.closed` after its transaction | each batch |

Fields of the two batch events are in `api/audit-service.md`, section 6. They hold ids and
counts only, never a row. Example of the closed event's `fields`:

```json
{ "batch_id": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f", "status": "done", "rows_read": 44,
  "rows_accepted": 40, "rows_rejected": 4,
  "rejects_by_reason": { "missing_wall_tag": 1, "unknown_wall": 1, "shape_violation": 1, "unresolved_entity": 1 },
  "quality_score": "1.000" }
```

Demo expectations (`demo-world.md`, 7.5 and 7.6): after the first run each cell has exactly five
quarantine rows from batch ingestion, one per reason `missing_wall_tag`, `unknown_wall`,
`wrong_residency`, `shape_violation`, `unresolved_entity`; `rows_rejected` is 4 for
`internal.holdings` and 1 for `internal.clients`; `alternative.esg_scores` has the quality score
`0.950`.

### A11. Data it writes

| Where | What | As |
|---|---|---|
| `record-db`, schemas `ctl`, `rec`, `ts`, `quarantine`, `stw` | creates them (migrations) | `record_owner` |
| `ctl.wall` | rows | `record_owner` (step 3 only) |
| `ctl.data_product`, `ctl.ingest_batch` | rows | `ingest_writer` |
| `rec.*`, `ts.series_value` | appended rows | `ingest_writer` |
| `quarantine.rejected_record` | refused rows | `ingest_writer` |

Tables: `data-model.md`, section 2. It writes no file.

### A12. Command line and exit codes

| Command | What it does |
|---|---|
| `python -m app.cli run` | the whole run of A5 (the container's command) |
| `python -m app.cli run --product <id>` | the same for one product (its dependencies must be loaded already) |
| `python -m app.cli status` | prints one line per product: batches, rows read, accepted, rejected, last load |

| Exit code | Meaning |
|---|---|
| 0 | every found file is loaded or was loaded before. Rejected rows are **not** an error: they are in the quarantine and counted |
| 1 | at least one batch failed (`manifest_mismatch`, `file_hash_mismatch`, `catalog_refused`, a database error). Other products were loaded |
| 2 | the generated files are faulty (a plan does not parse, a dependency cycle) or a migration failed. Nothing was loaded |
| 3 | a dependency was not reachable within `INGEST_WAIT_SECONDS`, or `audit-service` refused an opened event |

A landing folder that is missing for a batch product is logged (`landing_missing`) and is not an
error; products with `ingest.mode: stream` have no landing folder.

### A13. Failure behaviour

| Dependency down | Behaviour |
|---|---|
| `audit-service` | no file is read (the opened event must come first): exit 3 |
| `catalog-api` | no product is registered, so nothing is loaded: exit 3 |
| `record-db` | waits; then exit 3. During a batch: that batch is rolled back and marked failed |
| landing volume empty | exit 0 with a warning; nothing to load |

### A14. The steward reload trigger (drawing 07, from branch 46)

The steward instances of drawing 07 serve **copies** of the record's current slice, not the
record in place. A copy is made by the two steward loaders (`api/jobs.md`, section 7). This job
triggers them; it does not call them and holds no steward credential.

| Item | Rule |
|---|---|
| The trigger | Compose order: `steward-loader-ro-<cell>` and `steward-loader-allwalls-<cell>` wait for `ingest-batch-<cell>` completed. So every run of this job is followed by both loaders: at every start, and when a person runs a batch again with `docker compose up ingest-batch-<cell> steward-loader-ro-<cell> steward-loader-allwalls-<cell>` |
| What the loaders compare | the source stamp: the largest `recorded_at` (and the `batch_id` of that row) over the `stw` views their role may read (`data-model.md`, 2.9). This job writes `recorded_at` and `batch_id` on every appended row already; no new column, table or view is needed, and neither steward role gets a right on `ctl` |
| A run that loads nothing new | no row gets a later `recorded_at` (a file already loaded is skipped by its hash), so the loaders find the same stamp and write nothing, unless the newest copy was loaded on an earlier day (the current slice moved) |
| A run that loads a batch | the loaders write a fresh copy into the standby sub-path; the standby instance loads it; `steward-query` then sends new queries to it (the ready instance with the newer load stamp) and the older instance drains |
| Exit code of this job | unchanged. A run that ends with a code other than 0 does not trigger the loaders (Compose waits for "completed", code 0); the copies stay as they were until the next run that ends with 0 |

Until branch 53 the loaders and the steward instances are in the profile `steward-neo4j`; the
steward endpoints over the record in place (Ontop, until branch 54) need no trigger.

---

## Part B - `seed-data-<cell>` and `ref-publish`

### B1. Purpose

Both jobs run the data-product generators (`data-products/<family>/<product>/generator.py`) and write
landing files. They produce the synthetic world of `demo-world.md`, the same bytes on every
machine. They reach no network and no database.

### B2. Runs as

| Item | `ref-publish` | `seed-data-<cell>` |
|---|---|---|
| Image | `ifp/seed-data` (`services/seed-data/`); holds `generated/taxonomies/` and the `data-products/` generators with `data-products/_lib/seedlib` | the same |
| Command | `python -m app.cli run` | the same |
| Networks | none | none |
| Volume | `global-ref` at `/landing` (read-write) | `<cell>-landing` at `/landing` (read-write) |
| Waits for | `volumes-init` completed | `volumes-init-<cell>` completed |
| Memory limit | 512 MiB | 512 MiB |

### B3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `SEED_SCOPE` | string | required | `global`: products with residency rule `{kind: global}`. `cell`: products with rule `cell` or `column` |
| `SEED_OUT_DIR` | string | `/landing` | the landing root to write |
| `SEED_VALUE` | integer | `20261221` | the seed given to every generator |
| `IFP_CELL`, `IFP_REGION` | string | cell job: required | passed to the generators; `ref-publish` passes `None` for both |

### B4. What a run does

For every product of the chosen scope with `ingest.mode: batch`, in product-id order:

1. If `<SEED_OUT_DIR>/<product id>/_manifest.json` exists with `complete: true`, the same
   `seed` and the same `contract_version`: skip the product.
2. Otherwise remove the folder's content, call
   `generate(cell, region, seed, out_dir=<SEED_OUT_DIR>/<product id>)`, which writes the
   `<object>.jsonl` files (UTF-8, LF, one object per line, keys = the contract's property names,
   decimals as strings).
3. Compute each file's row count and SHA-256 and write `_manifest.json` **last**, as
   `_manifest.json.tmp` then renamed:

```json
{
  "product": "internal.holdings",
  "contract_version": "1.0.0",
  "cell": "eu",
  "seed": 20261221,
  "files": [ { "name": "holdings.jsonl", "rows": 44,
               "sha256": "5d41402abc4b2a76b9719d911017c592ae41e2f5c3a1b0d9e8f7a6b5c4d3e2f1" } ],
  "complete": true
}
```

`cell` is null in the manifests of `ref-publish`. Files are owned by uid 10001.

Rules: a generator is deterministic for a given (cell, seed); it imports only the standard
library and `seedlib`; it plants the cases of `demo-world.md`, section 7, including the five
rows ingestion must reject. `market.ticks` (stream) gets no landing file.

### B5. Exit codes

| Exit code | Meaning |
|---|---|
| 0 | every product of the scope is complete (written now or earlier) |
| 1 | a generator raised an error; its folder has no manifest, so ingestion ignores it |
| 2 | bad settings (unknown `SEED_SCOPE`, cell missing for scope `cell`) or the volume is not writable |

Because `ingest-batch` waits for both jobs to exit with code 0, a failed generator stops the
cell's start with a clear message in this job's log.

---

## Test plan

`services/ingest/tests/` (against a PostgreSQL container with the generated migrations):

| # | Case | Expected |
|---|---|---|
| 1 | happy path: the demo landing files of one cell | every product loaded; row counts as in `demo-world.md`; one `done` batch per file; lineage `START` and `COMPLETE`, quality and freshness posted; `ingest.batch.opened` and `.closed` per file |
| 2 | run again | no new batch, no new row, exit 0 |
| 3 | **barrier**: `mandate_id` empty (case P4-1) | quarantine `missing_wall_tag`; the row is in no record table; it is not stored as "no wall" |
| 4 | **barrier**: `mandate_id = M-EU-999` (P4-2) | quarantine `unknown_wall` |
| 5 | **barrier**: `domicile_region = US` in the EU cell (P4-3) | quarantine `wrong_residency` |
| 6 | `weight_pct = -3.0` (P4-4) | quarantine `shape_violation`, `reason_detail` = the check id |
| 7 | unknown instrument (P4-5) | quarantine `unresolved_entity`; neither the holding nor its relation rows exist |
| 8 | **barrier**: derived product whose plan has rule `none` over walled inputs | every row quarantined `weaker_wall_rule`; nothing appended; the catalog also refused it |
| 9 | **barrier**: internal product, rule `none`, no `public_approved_by` | every row quarantined `missing_wall_tag` |
| 9a | **barrier**: as `ingest_writer`, `INSERT INTO ctl.wall` a new wall, then load a row tagged with it | the insert is refused by the database (no right); the row is refused with `ifp:unknown_wall` |
| 10 | **second barrier**: the wall stage is switched off by a test hook and a row with an unregistered wall reaches the insert | the database refuses it; the row is quarantined `unknown_wall`; the batch goes on |
| 11 | **second barrier**: `UPDATE` or `DELETE` on a record row as `ingest_writer` | refused (`ifp:append_only`) |
| 12 | a line that is not JSON | `shape_violation` (`json`) |
| 13 | `valid_to` before `valid_from`; `known_at` in the future | `bad_time` |
| 14 | same key, same content; same key, other content | counted as duplicate, not rejected; `conflicting_duplicate` |
| 15 | restatement (case P1): three versions with later `known_at` | three rows kept; none changed |
| 16 | score-level check failing (ESG rows dated in the future) | rows accepted; quality score `0.950` posted with target `0.980` |
| 17 | folder without `_manifest.json`; with `complete: false` | ignored; exit 0 |
| 18 | file hash differs from the manifest | batch `failed`, `file_hash_mismatch`; exit 1; other products loaded |
| 19 | `audit-service` down | no file read; exit 3 |
| 20 | `catalog-api` down | nothing loaded; exit 3 |
| 21 | database lost in the middle of a file | no row of that file remains; batch `failed`; a later run loads it |
| 22 | product order | `internal.holdings` is loaded after `reference.security_master` and `internal.mandates` |
| 23 | product without availability dates (`internal.engagements`) | `known_at` = the batch's start |
| 24 | quarantine rights | `ingest_writer` cannot read the quarantine; only `steward_allwalls` can |
| 25 | logs and audit fields | no row content |
| 25a | the steward reload trigger (L3 in a test project with the profile `steward-neo4j`, branch 46; on the default start, branch 53): a new landing file, then `docker compose up ingest-batch-<cell> steward-loader-ro-<cell> steward-loader-allwalls-<cell>` | a new batch; both loaders write a copy into their standby sub-path; the standby instances load it; `steward-query` moves to them. The same command with no new file writes no copy |

`services/seed-data/tests/`:

| # | Case | Expected |
|---|---|---|
| 26 | run twice with the same seed into two folders | identical bytes |
| 27 | run again into the same folder | everything skipped |
| 28 | manifest | written last; hashes and row counts match the files |
| 29 | scope `global` and scope `cell` | disjoint product sets that together are all batch products |
| 30 | planted cases | the five reject rows of P4, the restatement rows of P1 and the markers of P2 and P3 are present with the exact ids of `demo-world.md` |
| 31 | a generator that raises | exit 1; no manifest in its folder |

## Choices made here

- One batch is one landing file, loaded in one transaction; a source line is accepted or
  rejected as a whole.
- The wall tag is evaluated before the shape checks, so an empty wall column is reported as
  `missing_wall_tag`, not as a missing required value.
- An internal product behind no wall without a named approval is quarantined with
  `missing_wall_tag` (the reason list has no code of its own for it).
- An identical row that arrives again is skipped silently; only a row with the same key and
  other content is a `conflicting_duplicate`.
- Load order is computed from the plans (resolution targets of both ends of a relation, and
  lineage inputs).
- The quality score is per product and run: accepted rows passing all score-level checks over
  accepted rows.
- For a product without availability dates, `known_at` is the batch's start.
- `retracted` is always false in this build; a correction is a new row with a later `known_at`.
- The generators write the data files; the job writes `_manifest.json`, last and by rename.
- Exit code 0 even when rows were rejected: rejection is the designed outcome for bad rows.
- `ingest-batch` is a plain Python job using the generated plans directly; no ingestion
  framework is required by this contract.
- `ctl.wall` is written in the migration step as `record_owner`, not by the loading role, so the
  database's wall check is a barrier of its own.
- An internal product behind no wall and without an approval keeps the reason code
  `missing_wall_tag` with `reason_detail` `public_approved_by`; no new code was added.
- (Branch 41, drawing 07) The steward reload trigger is Compose order, not a call: the two steward
  loaders wait for this job, and compare the newest `recorded_at` they can read. This job gains no
  network, no credential and no code for it.
