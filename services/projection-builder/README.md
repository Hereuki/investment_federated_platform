# projection-builder

The second enforcement point (EP2): image `ifp/projection-builder`, container
`projection-builder-<cell>`. Contract: `docs/contracts/api/projection-builder.md`; the build schema
`docs/contracts/data-model.md`, section 3; the files it writes `docs/contracts/tokens.md`, section 6.

It takes build requests from the registry queue one at a time and, for each, selects the rows
of one wall scope and region from the system of record, weights and analyses them, embeds the
per-agent chunk texts, writes a new schema `b_<32 hex>`, hands it to a role that cannot sign in,
loads it into a free Neo4j slot (an export of its staging tables), tests it through the slot and
switches it live. It never
answers a question. Nobody calls it: it serves `GET /healthz` and `GET /readyz` only.

## The code

| File | What |
|---|---|
| `app/main.py` | settings, the generated files (a bad plan stops the start), the key, health, the worker as a background task |
| `app/worker.py` | the queue loop of section 4: claim, policy, `build.started`, the build, slot, tests, switch, failure clean-up; housekeeping (retire, drain), refresh, reconciliation (section 9) |
| `app/pipeline.py` | steps 1 to 5 between the selection and the write, without I/O; the L2 tests make builds with it |
| `app/store.py` | the databases: the selection under `ifp.walls` (one REPEATABLE READ transaction, the withheld count in the same snapshot), the DDL of `data-model.md` 3.3, the write, `ctl.lock_build`, `ctl.drop_build`, the structural checks S1 to S6 |
| `app/analysis.py` | weights, reach along chains, derived edges, PageRank / degree / communities, chunk texts and references |
| `app/manifest.py` | source stamps, synthetic and resident stamps, the manifest and its hash |
| `app/files.py` | `assignment.json` and `<build_id>.json`: written as `.tmp`, flushed, mode 0440, renamed |
| `app/clients.py` | registry, catalog, opa, session service, slots (assertion), embedding server (no credential) |
| `app/generated.py` | reads and checks the plans (BLD-14), contracts, test forms, templates, policy data, release |
| `app/cli.py` | `python -m app.cli rebuild|rollback|expire|refresh|reconcile|status` (section 14) |

The shared routines `ifp_common.templates.fill`, `ifp_common.questions.matches` and
`ifp_common.decimals.fixed` (tokens.md 8.11, 8.12) are added to the shared library by this
branch; the query API (branch 18) uses the same ones.

## What a build holds (for the query API, branch 18)

- **Finding the build of a contract and scope**: `POST /v1/builds/resolve` on the registry
  (`projection`, `wall_scope`, `time_pair`) gives `build_id`, `slot_no` / `slot_identity`,
  `manifest_sha256`, `synthetic`, `items_outside_view`, `published_at`. The projection of a
  contract is `contracts.<contract>.projection` in the policy data (each agent's projection has
  the agent's name).
- **Credentials**: `/run/ifp/build-creds/<build_id>.json` (mode 0440, uid 10001):
  `{version, build_id, slot_no, db: {host, port, name, schema, user, password}}`; `user` is
  `r_<hex>`, whose `search_path` is the build schema, read only, at most 8 connections (the slot
  takes 4). A pgvector operator must be written `OPERATOR(public.<=>)`.
- **Schema `b_<hex>`**: `n_<class>` (`id` + the contract's property columns + `walls, residency,
  valid_from, valid_to, known_at, source`), `e_<relation>` (`src_id, dst_id`, attributes,
  `weight`, the tags), `reach_<chain>`, `d_<name>`, `score`, `chunk` (`chunk_id`
  `<profile>:<class>/<id>`, `subject_class`, `subject_id`, `refs` sorted `<class>/<id>`, `profile`,
  `text`, `embedding vector(384)` with an hnsw cosine index, tags), `tick_slice`, `source_stamp`,
  `build_identity` (one row: `build_id, projection, wall_scope, region, as_of, known_at, cutoff,
  synthetic, resident, manifest_sha256`), `manifest` (`document`, `sha256`), `withheld_count`.
  Every table with business rows carries `CONSTRAINT walls_in_scope`.
- **The withheld count** ("N items are outside your view"): `withheld_count.items_outside_view`,
  one number per build, also in the manifest and on the registry row (`items_outside_view`). It
  is `ctl.count_outside_scope` over the plan's record tables, read in the same snapshot as the
  rows.
- **The synthetic stamp**: `build_identity.synthetic`, the manifest's `synthetic`, the registry
  row's `synthetic`: true only when every `source_stamp` row is synthetic in the catalog.
  `source_stamp` also holds `quality_score` (NULL until scored), `last_loaded_at`, `freshness_ok`
  and `owner` per source product, for a fact's provenance.
- `manifest_sha256` is 64 hex (the SHA-256 of the canonical JSON of the manifest); an envelope's
  `manifest_ref` is `"sha256:" + manifest_sha256`.

## Settings

Environment variables only (`app/config.py`); the contract's table, section 3. Defaults:
`RECORD_DB_PORT`/`SERVING_DB_PORT` 5432, `RECORD_DB_NAME` `record`, `SERVING_DB_NAME`
`serving`, `SLOTS_DIR` `/run/ifp/slots`, `BUILD_CREDS_DIR` `/run/ifp/build-creds`,
`BUILD_ROW_CAP` 50000, `BUILDER_POLL_SECONDS` 2, `BUILDER_SLOT_READY_TIMEOUT_SECONDS` 180,
`SLOT_DRAIN_SECONDS` 30, `BUILDER_EMBED_BATCH` 32 (1 to 32), `BUILDER_MAX_ATTEMPTS` 3,
`IFP_DEMO_DATE` not set (today; the Compose files give `2026-12-18`),
`STANDING_REBUILD_AFTER_HOURS` 84, `BUILDER_REFRESH_SECONDS` 3600. Required: the three
passwords, the seven URLs, `SLOT_URL_TEMPLATE` (the Neo4j pool, `http://neo4j-slot-{nn}-<cell>:8000`;
must hold `{nn}`; `GRAPH_SLOT_URL_TEMPLATE` went in branch 54). A missing or wrong setting
stops the start with a plain message that names it and never shows a value.

## How it runs

Port 8000, `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM), user 10001,
read-only root, `/tmp` in memory (the worker writes `/tmp/projection-builder.status.json` there
for the command `status`). Start-up order does not matter: every call to a dependency that is not
up yet, or answers 503 (the catalog does so until its own `release.loaded` is recorded), is tried
again (1 s, doubling to 10 s). The registry and audit-service are always waited for; before a
build's schema exists every dependency is waited for; after it, a dependency that fails drops the
schema and the request is built again, at most three times.

## Build and test

Only Docker is needed. From the repository root:

```
docker build -f deploy/images/python-base/Dockerfile -t <tag> .
docker build -f services/projection-builder/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .
services/projection-builder/checks/l2.sh
```

The second command runs the unit tests (L1). The third builds and starts the throw-away project
`ifp-t16` (`compose.test.yaml`: the real record, serving and platform databases, the real jobs and
ingest, catalog, registry, session service, opa, ten Neo4j slots; stand-ins for audit-service and
the embedding server), runs the twelve steps listed at its top (L2 and L3, among them the slice
check) and removes everything again. `KEEP=1` leaves it running; `... l2.sh down` removes it.
`TESTPLAN.md` maps every case.

## Slice check on the running stack

After `docker compose up --build -d` and `docker compose wait welcome` (EU cell):

```
docker compose exec registry-api-eu python -m app.cli builds --status live      # live builds and their slots
docker compose exec registry-api-eu python -m app.cli slots                     # slot states and generations
docker compose exec -T projection-builder-eu python - < services/projection-builder/checks/slice_check.py
```

The third command runs `checks/slice_check.py` inside the builder container (it holds the
builder's key, the templates and the test forms): it finds the live Risk build of `eu-m001` and
its slot, checks that the slot is ready for it, opens a build-test session and asks the slice
question (`factor_exposure_changes`, portfolio `PRT-EU-M001`) and the identity probe through the
supervisor, prints the rows, and searches every table and chunk text of the build for the
markers of `M-EU-002` and `RL-EU-01` as `build_verifier`. One `ok`/`FAIL` line per check; exit
code 0 only when all are ok. `docker compose logs first-builds-eu` shows how each first build
ended.

## Measured

On the development machine (Windows 11, Docker Desktop), full stack, project `ifp-main`, every
volume new except the model volume, commit of the audit-service fix:

- `docker compose up --build -d` returned after 371 s (it waits for `welcome`'s dependencies,
  among them both `first-builds` jobs); `welcome` exited 0 at 378 s and printed
  `Views built: EU 8 of 8 live    US 8 of 8 live`.
- `first-builds-eu` ran from 21:37:47 to 21:41:16: 8 of 8 EU builds live in 3 min 29 s, about
  25 s per build (select to switch, slot start included). The 900 s limit of the contract
  (`FIRST_BUILDS_TIMEOUT_SECONDS`) leaves ample room.
- The full-stack start of 5d8ffcf found that audit-service refused `build.requested` and the
  build-test `session.opened` (422 `ids_conflict`); fixed in `services/audit-service` (README,
  "ids.actor").

## Choices

Where the contract was silent or two readings were possible:

1. **The withheld count is read right after the rows**, in the same REPEATABLE READ transaction
   (the same snapshot), and the transaction is closed before the embedding calls. The contract
   reads it "still inside the record transaction" at step 5; the number is the same.
2. **`built_at`** is the moment the manifest is written (step 5), seconds before the tests pass:
   the manifest is locked inside the build and cannot carry a later moment. The registry accepts
   it (it checks `built_at` against the claim and the clock).
3. **A test phase that loses session-service or the slot** is tried again on the same locked
   build and slot (at most three times), not rebuilt: a build that holds a slot cannot reserve
   another (registry 5.10).
4. **A resumed claim whose build already reached its tests** (state `testing`) cannot be made
   again under the same id: it fails (`internal_error`) with the full clean-up, and a standing
   build is queued again at once (`reason: repair`).
5. **Refresh `repair`** is asked only for a pair the registry has seen a build for: at the very
   first start the first build of each pair is `first-builds`' request (reason `first_start`).
6. **Derived rows**: several paths to one pair in a chain keep the shortest depth, the largest
   path weight and the union of the walls of those paths; a score carries the walls of its
   connected component (a degree: the node and its own edges); a derived edge the walls of every
   reach row and node it used. A chunk carries the walls of its subject and of every entity its
   text read (stricter than "the subject's tags"; always within the scope).
7. **Overlapping versions** (DBR-16: no component checks them): the builder counts entities with
   more than one version in force on the as-of date and logs `overlapping_versions` with the
   number (never the rows). It does not fail the build: the contract names no such code.
8. **The policy engine's 5xx** is a "no" (api/opa-policy.md, 4); only no answer is "unavailable",
   for which the request stays claimed.
9. **Extraction** (`extraction.enabled`) is false in every plan; with it on and no gateway route
   the build fails rather than run without it.
10. **Row-count estimates of other builds** (`pg_class.reltuples`) are visible to a reader
    (DBS-15): accepted, as the test plan says; no row content is.
