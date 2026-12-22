# projection-builder

`projection-builder-<cell>`, the second enforcement point (EP2), demo depth. A queue worker
driven by the registry queue (`docs/contracts/api/projection-builder.md`); it serves only
`GET /healthz` and `GET /readyz` on port 8000 and is called by nobody.

## What it does (one request at a time)

1. `POST /v1/build-requests/claim` at `registry-api` (`204`: wait `BUILDER_POLL_SECONDS`). A
   resumed claim first drops what the last run left (`ctl.drop_build`).
2. Asks `opa`: `POST {OPA_URL}/v1/data/ifp/build` (input of opa-policy.md, 8.1). "No":
   `POST /v1/build-requests/{id}/refuse`, audit `build.failed` (`refused`). No answer: waits.
3. Audit `build.started` (must be written before any row is read; retried until it is).
4. Select: one `REPEATABLE READ` read-only transaction on record-db as `builder_reader`, first
   `set_config('ifp.walls', '<the claim's walls>', true)`; every node and edge of
   `generated/builder/<projection>.plan.json` by the point-in-time rule (data-model.md 2.8), with
   the builder's own filter `walls <@ scope` and residency `GLOBAL` or the cell's region on top
   of row-level security; edges with a missing end left out; the withheld count with
   `ctl.count_outside_scope` in the same transaction. Standing builds: `as_of` = `IFP_DEMO_DATE`
   (empty: today), `known_at` = `cutoff` = the start.
5. Weight (constant or attribute x scale), chunk texts, ids and references (subject, every step
   of the `refs` paths, whole-word names), vectors from `POST {EMBEDDING_URL}/embed` in batches
   of `BUILDER_EMBED_BATCH` (429: 3 retries; other 4xx: caller error, the build fails at once with
   `dependency_unavailable`; 5xx or no answer: tried again; not 384 numbers:
   `embedding_dimension_mismatch`).
6. Write, in ONE transaction as `builder`: schema `b_<32 hex>`, the `n_` and `e_` tables (each
   with `CONSTRAINT walls_in_scope CHECK (walls <@ ARRAY[<walls>]::text[])`), `chunk` with an
   HNSW index, `source_stamp`, `withheld_count`, `manifest` (data-model.md 3.4, SHA-256 over the
   canonical JSON) and `build_identity` - the tables `generated/ontop/<projection>/mapping.obda`
   reads. Row cap `min(plan.row_cap, BUILD_ROW_CAP)`.
7. `ctl.lock_build(build_id, <43-char password>)`; `POST /v1/builds/{id}/reserve-slot`;
   `BUILD_CREDS_DIR/<build_id>.json` and `SLOTS_DIR/slot-<nn>/assignment.json` (tokens.md 6;
   `.tmp`, fsync, mode 0440, rename); polls `GET {slot}/v1/status` (assertion audience
   `ontop-slot-<nn>`) until `ready` with the written `generation` and `build_id`.
8. Publish tests: S1 to S4 as `build_verifier`, S5 and S6 as the new reader `r_<hex>`; then a
   build-test session (`POST {SESSION_URL}/v1/build-test-sessions`, closed with `work_done`) and
   through the slot (`POST /v1/sparql`, `Authorization: Bearer <session>`, body `build_id`):
   S7/S8 (identity probe, own and another build id) and every question test of the agent with
   `publish_test`, this scope and this cell (risk `eu-m001`: 5 entries, among them
   `risk-slice`). A failed test logs its id, never a value.
9. `POST /v1/builds/{id}/publish` with the manifest; audit `build.published`; a replaced build's
   slot is released after `SLOT_DRAIN_SECONDS` and written idle.
10. Any failure: `/fail`, slot released and written idle, credential file removed, schema dropped,
    `/retire`, audit `build.failed`. A dependency down before the slot: dropped and tried again
    (`BUILDER_MAX_ATTEMPTS`), then `dependency_unavailable`.

## Settings

Environment only (`app/config.py`); names and defaults of projection-builder.md, section 3.
Required: `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE=projection-builder`, `RECORD_DB_HOST`,
`IFP_PW_BUILDER_READER`, `SERVING_DB_HOST`, `IFP_PW_BUILDER`, `IFP_PW_BUILD_VERIFIER`,
`REGISTRY_URL`, `SESSION_URL`, `OPA_URL`, `CATALOG_URL`, `AUDIT_URL`, `EMBEDDING_URL`,
`SLOT_URL_TEMPLATE`. With defaults: `RECORD_DB_PORT`/`SERVING_DB_PORT` 5432, `RECORD_DB_NAME`
`record`, `SERVING_DB_NAME` `serving`, `SLOTS_DIR` `/run/ifp/slots`, `BUILD_CREDS_DIR`
`/run/ifp/build-creds`, `BUILD_ROW_CAP` 50000, `BUILDER_POLL_SECONDS` 2,
`BUILDER_SLOT_READY_TIMEOUT_SECONDS` 180, `SLOT_DRAIN_SECONDS` 30, `BUILDER_EMBED_BATCH` 32,
`BUILDER_MAX_ATTEMPTS` 3, `IFP_DEMO_DATE` (empty: today). Image paths: `BUILDER_GENERATED_DIR`
`/app/generated`, `BUILDER_AGENTS_DIR` `/app/agents`.

The image holds `generated/builder/`, `generated/templates/`, `generated/contracts/`,
`generated/policy/data.json`, `generated/release.json`, and `agents/risk/questions.yaml` (see
below).

## Build and test

```
docker build -f services/projection-builder/Dockerfile --target test .
docker compose -f services/projection-builder/compose.test.yaml -p db-builder run --build --rm check
docker compose -f services/projection-builder/compose.test.yaml -p db-builder down -v --rmi local
```

The first runs the unit cases (`TESTPLAN.md`). The second is the slice check of plan branch 16:
record-db filled by seed-data + ingest-batch, serving-db, one real Ontop slot, the builder,
first-builds, and fakes (`itest/fakes.py`) of registry-api, audit-service, session-service,
opa, catalog-api (501 stub) and the embedding server (stub vectors; api/embedding.md, 7). It ends
with `ALL PASSED` and exit code 0.

## Not built in the demo branch

- Step 3 of the build (augment and analyse): no `reach_`, `d_` or `score` tables (no template
  reads them). No `tick_slice` (series): the operation `series_at` has no rows.
- `catalog-api`: no source stamps and no lineage events (the catalog is a stub). `source_stamp`
  is filled from record-db `ctl.data_product` (synthetic, records availability); owner
  `unknown`, quality score and last load NULL, `freshness_ok` false; manifest
  `last_batch_id` null. `source_not_registered` is decided on `ctl.data_product`.
- Housekeeping: `due-for-retire`, retiring `previous` and expired builds, the refresh of
  standing builds (age, new data), the reconciliation, `rollback`, the command line
  (`app.cli`), builds on request for an earlier date (only the code path of `fixed` time pairs
  and `structural` mode exists; untested).
- `ifp_common.templates.fill`, `ifp_common.decimals.fixed` and `ifp_common.questions.matches`
  are not in the library yet; the builder has its own copy in `app/questions.py`.
- `generated/questions/<agent>.tests.json` is not written by the compiler yet; the image holds
  `agents/risk/questions.yaml` instead (the same entries). Only the Risk plan is compiled, so the
  other seven standing builds of a cell fail with `internal_error` (after `build.started`).
- `/readyz` reports `serving_db` and `embedding` as information only.

Not tested: the policy engine for real (a fake answers), the real embedding model, restarts in
the middle of a build, the US cell, test plan cases beyond the unit cases and the slice check.
