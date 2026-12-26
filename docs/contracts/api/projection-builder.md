# projection-builder: making, testing and publishing builds

Terms used here:

- **Projection**: the part of the graph one agent needs, described by a projection spec. The
  compiler turns the spec into a **plan** (`generated/builder/<projection>.plan.json`).
- **Build**: one copy of a projection for one wall scope and one time pair, in its own schema
  `b_<32 hex>` of `serving-db`.
- **Time pair**: the as-of date (what was true then) and the known-at moment (as we knew it
  then). `latest` means "now" for both.
- **Publish tests**: checks a build must pass before it may answer questions.
- **Manifest**: one JSON document per build that says exactly what went in.
- **Withheld count**: how many selected items lie outside the build's wall scope; one number per
  build, shown as "N items are outside your view".
- **Queue worker**: a program that takes one job at a time from a queue. This service has no
  API of its own beyond health; it is driven by the queue in `registry-api`.
- **Pool**: the slots of the cell: the Neo4j pool (`neo4j-slot-<nn>`, drawing 07), 10 slots
  (`api/registry-api.md`, section 3). Every build goes to it.
- **Export**: the build's staging tables written as CSV files, sorted by id, for a Neo4j slot to
  import (section 6a). The build schema in `serving-db` stays the load source and is still read by
  the query API (vectors, series, the identity probe, the deny expansion).

## 1. Purpose

`projection-builder` is the second enforcement point (EP2). It takes build requests from the
registry queue one at a time and, for each: selects the rows of one wall scope and region from
the system of record, weights and analyses them, embeds text chunks, copies everything into a
new schema, locks it, assigns it to a free slot, tests it and switches it live. It never answers
a question, and it never copies a row from outside the scope it was asked for. It never reads
restrictions either (`api/registry-api.md`, test 11): every build holds a restricted entity if
the record does, and the query side withholds it.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `projection-builder-<cell>`, one per cell, one build at a time |
| Image | `ifp/projection-builder` (`services/projection-builder/`); holds `generated/builder/`, the test forms `generated/questions/<agent>.tests.json`, `generated/contracts/`, `generated/policy/data.json`, `generated/release.json`, and `generated/templates/` (`generated-layout.md`, 7.1) |
| Networks | `<cell>-record`, `<cell>-serving-db`, `<cell>-serving`, `<cell>-embed`, `<cell>-control` |
| Volumes | `<cell>-slots` at `/run/ifp/slots` (read-write); `<cell>-build-creds` at `/run/ifp/build-creds` (read-write) |
| Keys | `private/projection-builder/assertion.key`; the public folder |
| Memory limit | 768 MiB |
| Waits for | `keys-init-<cell>`, `volumes-init-<cell>` completed; `record-db-<cell>`, `serving-db-<cell>` healthy |

Who may call it: nobody. `allowed_calls` has no row with this service as callee. It serves only
`GET /healthz` and `GET /readyz` on port 8000.

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=projection-builder` |
| `RECORD_DB_HOST`, `RECORD_DB_PORT`, `RECORD_DB_NAME` | | required, `5432`, `record` | the system of record |
| `IFP_PW_BUILDER_READER` | string | required | role `builder_reader` (reads under row-level security) |
| `SERVING_DB_HOST`, `SERVING_DB_PORT`, `SERVING_DB_NAME` | | required, `5432`, `serving` | where builds live |
| `IFP_PW_BUILDER` | string | required | role `builder` (creates and fills a build schema) |
| `IFP_PW_BUILD_VERIFIER` | string | required | role `build_verifier` (the independent publish check; read-only) |
| `REGISTRY_URL`, `SESSION_URL`, `OPA_URL`, `CATALOG_URL`, `AUDIT_URL`, `EMBEDDING_URL` | string | required | callees |
| `SLOT_URL_TEMPLATE` | string | required | `http://neo4j-slot-{nn}-<cell>:8000` (the Neo4j pool); `{nn}` is the slot number with two digits |
| `SLOTS_DIR` | string | `/run/ifp/slots` | the slots' hand-off: `neo4j-slot-<nn>/assignment.json` and `neo4j-slot-<nn>/export/` (section 6a) |
| `BUILD_CREDS_DIR` | string | `/run/ifp/build-creds` | credential files: `<build_id>.json` |
| `BUILD_ROW_CAP` | integer | `50000` | platform cap on rows per build |
| `BUILDER_POLL_SECONDS` | integer | `2` | pause between looks at the queue |
| `BUILDER_SLOT_READY_TIMEOUT_SECONDS` | integer | `180` | wait for a slot to serve a new assignment. A Neo4j slot's whole load sequence took 74 to 85 s at `build_row_cap` (measured, branch 40, runbook 3.6), so the same value holds |
| `SLOT_DRAIN_SECONDS` | integer | `30` | how long a replaced build's slot keeps serving before it is emptied |
| `BUILDER_EMBED_BATCH` | integer | `32` | texts per call to the embedding server |
| `BUILDER_MAX_ATTEMPTS` | integer | `3` | tries of one request when a dependency fails during the build |
| `IFP_DEMO_DATE` | date or empty | `2026-12-18` in the demo (Compose variable of the same name) | the as-of date of every standing build. Empty: today's date (UTC) |
| `STANDING_REBUILD_AFTER_HOURS` | integer | `84` | the refresh of section 9 asks for a rebuild of a standing build published longer ago than this. Half of the contracts' `max_build_age_hours` (168) |
| `BUILDER_REFRESH_SECONDS` | integer | `3600` | pause between two refresh rounds |

## 4. The queue worker protocol

All registry routes are in `api/registry-api.md`. One loop, forever:

| # | Step | Call |
|---|---|---|
| 1 | Housekeeping: retire what is due (section 9); release slots that have drained | `GET /v1/builds/due-for-retire`, `POST /v1/slots/{n}/release`, `POST /v1/builds/{id}/retire` |
| 2 | Take the next request. `204`: sleep `BUILDER_POLL_SECONDS`, go to 1 | `POST /v1/build-requests/claim` |
| 3 | Ask the policy engine whether this build may be made. Input: `api/opa-policy.md`, section 8 (`request` from the claim, `spec.row_cap` from the plan, `state` from the claim, unchanged) | `POST {OPA_URL}/v1/data/ifp/build` |
| 4 | Policy says no, or gives no answer: refuse the request with the first code of `deny` (`policy_denied` if there is none); audit `build.failed` with `outcome = refused`. Go to 1. Policy engine unreachable: leave the request claimed, wait, try again | `POST /v1/build-requests/{id}/refuse` |
| 5 | Audit `build.started`. It must be accepted before any row is read | `audit-service` |
| 6 | Post the lineage event `START` (job `build.<projection>.<wall scope>`) | `catalog-api` `POST /v1/lineage` |
| 7 | The five build steps (section 5) | databases, `catalog-api`, `embedding` |
| 8 | Lock, reserve a slot, export, membership record, load, test (sections 6, 6a and 7) | `serving-db`, `registry-api`, slot, `session-service` |
| 9 | Switch live; audit `build.published`; lineage `COMPLETE`; drain the replaced slot | `POST /v1/builds/{id}/publish` |
| 10 | On any failure after step 5: clean up (section 8), tell the registry, audit `build.failed`, lineage `FAIL` | `POST /v1/builds/{id}/fail` |

Rules:

- **One at a time.** A second request is not claimed until the first is live, failed or refused.
- **A claimed request survives a restart.** At start the claim returns it again
  (`resumed: true`); the builder drops whatever half-made schema it left and starts the build
  again from step 3.
- **A dependency that is down is not a failed build.** Before the schema exists the builder
  waits (1 s, doubling to 10 s) and tries again. Once the schema exists, it drops the schema and
  starts the request again, at most `BUILDER_MAX_ATTEMPTS` times; then the build fails with
  `dependency_unavailable`. One case is not tried again: the embedding server refuses a
  request as a caller error (`api/embedding.md`, 4.1). The same request would be refused
  again, so the build fails at once with `dependency_unavailable`.
- **The live build is never touched** until the new one has passed every test.

## 5. The five build steps

Inputs: the claim (`request`, `build_id`, `walls`, `region`), the plan of the projection, and the
build's parameters:

| Parameter | Standing build (`latest`) | Requested build (`fixed`) |
|---|---|---|
| `:as_of` | `IFP_DEMO_DATE` when it is not empty; otherwise the date the build starts | the request's `as_of` |
| `:known_at` | the moment the build starts | the request's `known_at` |
| `:cutoff` | the moment the build starts | the moment the build starts |
| `:sources` | every product in the plan's `sources` | only those the catalog registers with `records_availability = true`; the others go to `sources_left_out` |

The series window (`:from`, `:to`) is defined per series in `data-model.md`, 2.8: it ends at the
newest point not later than `:as_of` and is `window_days` long.

The build brief's rule "for an earlier date the cut-off is the requested known-at" is enforced by
the bound `known_at <= :known_at`. `:cutoff` (the registry's `cutoff`, the manifest's
`data_cutoff`) only records when the data was read; it never widens what the build may see.

### Step 1 - select (wall scope and region first)

1. Get the source stamps of the plan's `sources` from `catalog-api`
   (`GET /v1/source-stamps`). A product that is not registered fails the build:
   `source_not_registered`. A registered product that has no quality score or no load yet comes
   back with `quality_score: null` or `last_loaded_at: null`; the builder copies the nulls into
   `source_stamp` (`freshness_ok` false) and goes on. No plan lists a stream product such as
   `market.ticks` (`generated-layout.md`, 7.6).
2. Open **one** read-only transaction on `record-db` as `builder_reader`, isolation
   `REPEATABLE READ`, and before anything else:
   `SET LOCAL ifp.walls = '<the claim's walls as a text[] literal>'` (`'{}'` for the "no wall"
   scope). Row-level security then shows only rows whose walls are all in the scope and whose
   residency is `GLOBAL` or this cell's region (`data-model.md`, 2.5). Every read of this build
   happens inside this transaction.
3. As `builder` on `serving-db`: `CREATE SCHEMA "<build_id>"`; create the tables the plan names
   (`data-model.md`, 3.3), each business table with
   `CONSTRAINT walls_in_scope CHECK (walls <@ ARRAY[<the claim's walls>]::text[])`.
4. For every node and edge of the plan, select from its record table with the point-in-time rule
   (`data-model.md`, 2.8) and copy the rows with their tag columns into the build table. A node
   table gets only the columns the plan lists: the properties the contract has for the class
   (`generated-layout.md`, 4.2). A property the contract does not have is not copied. An edge
   table gets the relation's attribute columns.
5. An edge whose source or target node was not selected is left out (counted in the log).
6. For every entry of the plan's `series`: copy the series values of the selected subjects for
   the window into `tick_slice`, with the series form of the same rule.

### Step 2 - weight

For every edge with a `weight` rule in the plan, set the `weight` column
(`kind: attribute`: the named column times `scale`, where the column is a property column of
the node table at one end of the edge, or an attribute column of the edge table itself;
`kind: constant`: the value; no rule: 1).

### Step 3 - augment and analyse

Computed inside the build, from the build's own rows, deterministically (inputs sorted by id,
fixed iteration counts):

| Plan entry | Result table | Rule |
|---|---|---|
| `chains` | `reach_<chain>` | follow the steps up to `depth` (the compiler holds `depth` to at most `caps.chain_depth_cap` and to the number of steps of the path); `path_weight` combines edge weights as `combine` says (`product`, `min`, `max` or `sum`); `walls` = union along the path |
| `derived_edges` | `d_<name>` | `jaccard`, `cosine` or `shared_neighbours` between the nodes of `between`, over the neighbours given by `via`; the `top_k` best per node; `method` = the algorithm; `walls` = union of the walls of the rows used |
| `scores` | `score` | `pagerank` (damping 0.85, 50 iterations), `degree`, or `community` (label propagation in id order, 20 rounds); `rank` 1 = highest value |

Every derived row passes the same `walls_in_scope` check, so it cannot carry a wall from outside.
These three kinds of table have no ontology terms in the first build: no template reads them
(`generated-layout.md`, 4.3). They are never exported to a Neo4j slot (section 6a; drawing 07):
they stay in staging, so no build-time
influence escapes the restriction rule and no centrality is served.

### Step 4 - embed

For every `chunks` profile of the plan and each subject row of its node table:

1. **Text.** Fill the text pattern (`generated-layout.md`, 4.3). A placeholder whose relation
   has no target in the build gives an empty text; one with several targets gives their values
   in the order of the targets' ids, joined by `, `. A decimal is written with
   `ifp_common.decimals.fixed` and the `scale` the plan gives for the column.
2. **Id and tags.** `chunk_id` is `<profile>:<class in snake_case>/<subject id>`. The chunk gets
   the subject's tag columns.
3. **References.** Set `refs` to every entity the chunk references:
   - the subject;
   - every entity on a path of the plan's `refs`, at each step of the path and not only at its
     end, followed over the build's edge tables;
   - every node of the build, of any class, whose `name` stands in the filled text as whole
     words: the character before the name and the character after it is not a letter or a
     digit. Names shorter than 4 characters are not searched.

   Each entry is `<class in snake_case>/<id>`; the list is sorted and has no duplicates.
4. **Vector.** Call the embedding server (`POST {EMBEDDING_URL}/embed`, `BUILDER_EMBED_BATCH`
   texts per call, `api/embedding.md`) and store text and vector in `chunk`.

A vector that does not have 384 numbers fails the build (`embedding_dimension_mismatch`). Then
create the index `USING hnsw (embedding vector_cosine_ops)`.

The search by name in step 3 is a net under the team's `refs`: a spec that forgets an entry
does not leak a name that the build knows. It does not see an entity that is named by another
word or that is not in the build (`demo-world.md`, 7.7).

`extraction.enabled` is false in every plan of this build; nothing is extracted by a model.

### Step 5 - publish (stamp, count, manifest)

| Item | Rule |
|---|---|
| Row cap | total rows of all `n_`, `e_`, `d_`, `reach_`, `chunk` and `tick_slice` tables. Above `min(plan.row_cap, BUILD_ROW_CAP)`: the build fails, `row_cap_exceeded` |
| `source_stamp` | one row per source product used, from the catalog's source stamps |
| **Synthetic stamp** | `synthetic` is true only if **every** row of `source_stamp` has `synthetic = true` in the catalog. One product that is not registered synthetic makes the whole build "not synthetic". The builder never guesses |
| Resident stamp | `resident` is true if any business row of the build has `residency <> 'GLOBAL'` |
| **Withheld count** | still inside the record transaction: `SELECT ctl.count_outside_scope(<the record tables of the plan's nodes and edges>, <walls>, :as_of, :known_at, :cutoff)`. One number for the whole build, stored in `withheld_count.items_outside_view`. It is computed once, here, never per answer |
| Manifest | the document of `data-model.md`, 3.4. `sources` = the products used with their `last_batch_id`; `sources_left_out` = product ids left out (requested builds); `row_counts` = rows per table; `publish_tests` = `{ "mode": "full" or "structural", "passed": <number of tests that will be run>, "failed": 0 }`; `built_at` = now. Its SHA-256 over the canonical JSON is `manifest_sha256` |
| `build_identity` | one row: `build_id`, `projection`, `wall_scope`, `region`, `as_of`, `known_at`, `cutoff`, `synthetic`, `resident`, `manifest_sha256` |

The record transaction ends here. The manifest is written before the build is locked; a build
whose tests then fail is dropped, so the manifest of every live build is true (`failed` is 0 and
`passed` is the number of tests run).

## 6. Lock, credentials and slot assignment

In this order:

| # | Action | Detail |
|---|---|---|
| 1 | Make a password | 32 random bytes as base64url (43 characters) |
| 2 | Lock the build | `SELECT ctl.lock_build('<build_id>', '<password>')` as `builder`. From now on nobody who can sign in can change the build; the reader role `r_<hex>` exists |
| 3 | Reserve a slot | `POST /v1/builds/{build_id}/reserve-slot` gives `slot_no` and `generation`. `409 no_free_slot`: the build fails with `no_free_slot` |
| 4 | Write the credential file | `BUILD_CREDS_DIR/<build_id>.json` (`tokens.md`, section 6): written as `<build_id>.json.tmp`, flushed, renamed; owner 10001, mode `0440`. The query API reads the staging tables as `r_<hex>` with it |
| 5 to 6 | Export, load, wait | section 6a (5n to 9n) |

Emptying a slot (after a failed build, a replaced build's grace period, or an expired build):
`POST /v1/slots/{n}/release` gives the new `generation`; the builder then writes
`{ "version": 2, "engine": "neo4j", "generation": <n>, "slot_no": <n>, "state": "idle" }`
(`tokens.md`, 6.1) the same atomic way. A freed slot then deletes its data volume, transaction logs and log files
and runs no JVM (`api/neo4j-supervisor.md`); the builder deletes the slot's `export/` folder if
anything is left in it.

### 6a. Publish to a Neo4j slot (drawing 07, from branch 44)

After steps 1 to 4 of section 6, in this order:

| # | Action | Detail |
|---|---|---|
| 5n | Export | as the build's own reader `r_<hex>` (the builder made its password in step 1; `builder` has no right left after the lock), read the tables the export plan `generated/builder/<projection>.export.json` names (`generated-layout.md`, 7.6): every `n_` and `e_` table and the `:Build` row from `build_identity`. `d_`, `score`, `reach_`, `chunk` and `tick_slice` are never exported. Each table becomes one CSV file, rows sorted by id (by start id, end id and id for a relationship file), with the headers the plan gives, into `SLOTS_DIR/neo4j-slot-<nn>/export/`, written under a temporary folder name and renamed when complete; owner 10001, mode `0440`. The last file written before the rename is the manifest `export/_manifest.json`: `files` with one entry per CSV file, `name` and `sha256` (the form of `api/neo4j-supervisor.md`, section 5); its SHA-256 goes into the assignment's `export.manifest_sha256` (7n). A decimal column is written as a scaled integer (value x 10^scale, the scale from the plan); a value outside the 64-bit integer range fails the build with `decimal_out_of_range` |
| 6n | Membership record | the build's entity ids (every `id` of every exported node file, sorted, without duplicates) are sent with `PUT /v1/builds/{build_id}/membership` (`api/registry-api.md`, 5.16). The ids come from the build's own tables, never from a restriction |
| 7n | Write the assignment file | `SLOTS_DIR/neo4j-slot-<nn>/assignment.json` (format `tokens.md`, section 6): `state: assigned`, the registry's `generation`, the build's identity, and a Neo4j password made for this build (32 random bytes as base64url). The password is written only here; it never leaves the slot container after that, and the builder keeps no copy once the file is renamed |
| 8n | Wait for the load | poll `GET {slot}/v1/status` (assertion audience `neo4j-slot-<nn>`) every second until `state` is `ready` (step 7 of the slot's load sequence: import with one thread, start writable, indexes, FastRP, the read-only restart, the `:Build` check) with this `generation` and `build_id`. `failed` or `assignment_invalid`: `slot_load_failed`; no success within `BUILDER_SLOT_READY_TIMEOUT_SECONDS`: `slot_not_ready` |
| 9n | Delete the export | `SLOTS_DIR/neo4j-slot-<nn>/export/` (the CSV files and `_manifest.json`) is deleted as soon as the slot is `ready`, and on any failure after 5n. The CSV is never a third copy of the build at rest. The assignment is left as it is: a restart of the slot's container resumes the build from the slot's own data volume (`api/neo4j-supervisor.md` section 5, the resume marker), so no export is ever written again for a loaded build |

Then the publish tests of section 7.

**Rollback** of a `previous` build onto a Neo4j slot needs a full reload: its schema and reader
role are kept, so the builder exports it again (5n to 9n) into the reserved slot: an import,
FastRP and two JVM starts, 74 to 85 s at
`build_row_cap` (measured, branch 40, runbook 3.6). No second copy is kept warm.

## 7. Publish tests

Two sets. **Structural** tests run for every build. **Question** tests run in addition for
standing builds (`publish_tests.mode = full`); a build made on request for an earlier date runs
structural tests only (`mode = structural`), because the expected answers hold for today.

Structural tests:

| # | Signed in as | Test | Must hold |
|---|---|---|---|
| S1 | `build_verifier` | every table with a `walls` column has the constraint `walls_in_scope`; it is validated; its definition names exactly the walls the registry gave for the wall scope | yes for every table |
| S2 | `build_verifier` | independent recount: rows with a wall outside the scope, over all tables | 0 |
| S3 | `build_verifier` | `build_identity` has one row equal to the claim (`build_id`, `projection`, `wall_scope`, `region`); `manifest.sha256` equals `build_identity.manifest_sha256` and the hash of `manifest.document`; row counts equal `row_counts` | yes |
| S4 | `build_verifier` | the schema and every table are owned by `build_owner`; `builder` holds no right on them | yes |
| S5 | the new `r_<hex>` | `SELECT` on a table of every **other** build schema on the server | refused by the database for each |
| S6 | the new `r_<hex>` | `SELECT` on its own tables works; `INSERT` into one is refused | yes |

**The Neo4j form** (from branch 44; drawing 07, "Publish tests (extended)"). S1 to S6 above run
on staging: the staging schema is still the load source and the query API still reads it as
`r_<hex>`. Every build runs, in addition, these tests through the slot's supervisor
(`POST /v1/run`, `api/neo4j-supervisor.md`) with the build-test session and **platform
templates** only (`generated/templates/_platform/`, written by the compiler; never a team
template). The drawing's "S1/S2 become the Neo4j wall
recount; S5-S8 the slot refusals" is S1n to S8n:

| # | Signed in as | Test | Must hold |
|---|---|---|---|
| S1n | through the slot | `_platform/publish_walls`: nodes and relationships whose `walls` holds an element that is not among the build's walls (the walls the registry gave for the scope) | 0 |
| S2n | through the slot | `_platform/publish_residency`: nodes and relationships whose `residency` is not `GLOBAL` and not this cell's region | 0 |
| S3n | through the slot, and `build_verifier` on staging | `_platform/publish_counts`: nodes per label and relationships per type equal the staging row counts of the exported tables; exactly one `:Build` node | equal; one |
| S4n | through the slot | `_platform/build_node`: the `:Build` node's `buildId`, `projection`, `wallScope`, `region`, `asOf`, `knownAt` equal the `build_identity` row (the four values and the time pair) | equal |
| S5n | another Neo4j slot of the pool | this build's build-test session sent to a slot that serves another build, or that is idle, loading another build, failed or draining | 403 `slot_assignment_mismatch`, or 503 `slot_idle`, `slot_loading` or `slot_not_ready`, or 409 `build_identity_mismatch` from a slot that serves another build of the same scope (same projection, wall scope and region, for example the standing build beside a requested one: it passes the supervisor's check 6 and refuses at check 7). Each admits nothing; another build may be loading on a spare at the same moment |
| S6n | through the slot | `_platform/write_probe`: the one platform template that tries a write; the supervisor admits it only with a `build_test` session | the write is refused by Neo4j (the database is read-only): the supervisor answers `write_refused = true` |
| S7n | through the slot | `_platform/build_node` with the build's own `build_id` in the body | 200, one row |
| S8n | through the slot | the same with another `build_id` in the body; and a body that carries Cypher text | 409 `build_identity_mismatch`; 422 `cypher_not_accepted` |

The builder still reads no restriction: the tests run without `deny`. A failed Neo4j test fails
the build with `publish_test_failed`.

Question tests (standing builds): every question of the test form
`generated/questions/<agent>.tests.json` (the agent whose contract has this projection;
`generated-layout.md`, 4.5) with `time: latest`, the build's scope slug in `scopes` and this
cell (`IFP_CELL`) in `cells`. An entry of the other cell is skipped, not failed. `{cell}` and
`{CELL}` are filled first. Only this image holds the test forms. An expected value is never
written to a log, an audit payload or a database, and never leaves this service.

1. bind `expect.parameters` to the compiled template
   `generated/templates/<contract>/<expect.operation>.json` exactly as the query API does
   (`ifp_common.templates.bind`: each value checked by its encoder, a decimal as its scaled
   integer); the four identity values are bound by the slot from the build-test session. A
   template that does not exist, has no `neo4j` in `engines`, or refuses a value fails the test;
2. run it through the build's slot: `POST /v1/run` with the template id, `build_id`, the bound
   parameters and `timeout_seconds` (a look-up 20, the slot's own limit; a traversal or an
   algorithm `caps.graph_budget_seconds`). A look-up carries no `deny`; a traversal or an
   algorithm carries `"deny": []`, because the supervisor requires the field for those kinds
   (`api/neo4j-supervisor.md` 6.1, check 10) and the builder reads no restriction. The questions
   run one after the other, in the order of the test form, after S1n to S8n, with the same
   build-test session. An algorithm question takes the cell's algorithm lock first, the lock of
   `api/query-api.md` 4.4 (owner's decision of 2026-12-26: one algorithm at a time per cell holds
   also while a build is published): a dedicated connection to `serving-db` as the build's reader
   `r_<hex>` (whose password the builder made in step 1; an advisory lock needs no grant), a
   transaction, `pg_try_advisory_xact_lock(hashtextextended('ifp.algorithm.<cell>', 0))` every
   0.5 s for at most `caps.graph_budget_seconds` + 20 s (40 s: the longest a person's algorithm
   holds it). Still busy: the dependency is down (the test phase is tried again,
   `dependency_unavailable` after `BUILDER_MAX_ATTEMPTS`); the build is never published without
   the question. The lock is released as in the query API: at once after a 200 with
   `ended_confirmed: true` or any error answer of the run; without an answer, or a 200 that does
   not confirm the end, only after the call's start + `timeout_seconds` + 20 s. Look-ups and
   traversals take no lock;
3. the answer: a 200 is restored (`ifp_common.templates.restore`: decimal columns from their
   scaled integers, moments in UTC with `Z`); any refusal of the slot (a 4xx such as 413
   `algorithm_too_large` or 409 `operation_budget_spent`, 502 `neo4j_error`, 504
   `query_timeout`) fails the test, since no entry of a test form expects a refusal; a slot that
   does not answer or answers 503 is a dependency that is down (the test phase is tried again,
   `dependency_unavailable` after `BUILDER_MAX_ATTEMPTS`). A traversal that stopped at its node
   cap or budget is compared like any answer. The restored rows are then cut to the template's
   `result.limit`, as the query API cuts them before it shapes facts (`api/query-api.md`, 5.1):
   a compiled query reads one row more than the limit to see that an answer was cut, and the test
   judges what a person would be given (found by the branch 54 gate: `research-q22`, limit 10,
   read 11 rows on the demo data);
4. the test passes if: for every entry of `expect.facts`, some result row holds all its
   `values`, contains every text of its `contains` in the named column, and has every value of
   its `provenance` in the provenance columns (`data_product` in `_prov_source`, `valid_from`
   in `_prov_valid_from`, `valid_to` in `_prov_valid_to`, `known_at` in `_prov_known_at`);
   the number of rows equals `fact_count` when given; and no string of `must_not_contain`
   occurs anywhere in the raw answer.

Values are compared by the rules of `generated-layout.md`, 4.5, on the template's column names:
an `entity` column by the id at the end of the returned address, a `decimal` column as a
number, `integer` and `boolean` by value, a `dateTime` as a moment (the slot returns
`2026-12-18T06:00:00+00:00` where the contract writes `...Z`), every other column as exact
text. The routine is `ifp_common.questions.matches(entry, rows, template)` (`tokens.md`, 8.12),
shared with the tests of the query API. On a Neo4j slot an `entity` column is the id itself, and a
`decimal` column comes back as a scaled integer, restored with the column's scale
(`ifp_common.decimals`) before it is compared; provenance comes from the provenance columns the
compiler inserts.

The build-test session: asked from `session-service` once per build with
`POST /v1/build-test-sessions` (assertion only; body
`{ "projection": "risk", "wall_scope": "eu-m001", "time_pair": { "mode": "latest" } }`;
`api/session-service.md`, 5.6). The token has kind `build_test`, audience `graph-slot`, `sub` `service:projection-builder`,
lifetime 900 seconds, and carries the build's `projection`, `wall_scope` and `region`, so that the
slot's admission check passes for this build and no other. (The former audience `ontop-slot` is
accepted by a slot for one build-test lifetime, 900 s, after its start; `tokens.md` 3.2.) When the tests are over the
builder closes it (`POST /v1/sessions/{sid}/close`, reason `work_done`).

Any failed test: the build fails with `publish_test_failed`; `build.failed` carries
`publish_tests_failed` (a count) and the ids of the failed tests in the log (the structural ids,
and the question ids in the log line `question_tests_failed`), never a fact value.

The manifest's `publish_tests.passed` (written before the lock) is the number of tests the build
will run: 6 (S1 to S6) + 8 (S1n to S8n), plus the number of question tests that hold for the
build's cell and scope when the mode is `full`.

## 8. Switch, drain, failure clean-up

Switch (all tests passed):

1. `POST /v1/builds/{build_id}/publish` with the manifest. The registry makes the build live and
   writes `build.switched`.
2. Audit `build.published`; lineage `COMPLETE` (inputs: `product:<id>` of every source used;
   output: `build:<projection>/<wall scope>`; facet `ifp_walls` = the build's walls).
3. If a build was replaced: after `SLOT_DRAIN_SECONDS` empty its slot (section 6). Its schema and reader role stay (it is the `previous` build); its credential file
   stays.

Clean-up after a failure, in this order (each step is safe to repeat):

1. `POST /v1/builds/{build_id}/fail`;
2. if a slot was reserved: empty it (release, idle assignment file); delete the slot's
   `export/` folder if it is still there;
3. remove `BUILD_CREDS_DIR/<build_id>.json`;
4. drop the schema: `SELECT ctl.drop_build('<build_id>')` if it was locked, else
   `DROP SCHEMA "<build_id>" CASCADE` as `builder`;
5. `POST /v1/builds/{build_id}/retire`; audit `build.failed`; lineage `FAIL`.

Failure codes written to the registry (`reg.build.failure_code`): `row_cap_exceeded`,
`source_not_registered`, `embedding_dimension_mismatch`, `no_free_slot`, `slot_not_ready`,
`publish_test_failed`, `dependency_unavailable`, `internal_error`; from branch 44 also
`slot_load_failed` and `decimal_out_of_range` (section 6a). A membership record refused by the
registry is `internal_error` (the ids come from the build itself, so it is a fault).

The membership record is not removed on failure or retirement: the registry keeps it as long as
the audit trail (`api/registry-api.md`, 5.16).

## 9. Retiring builds

For every build the registry lists as due (`GET /v1/builds/due-for-retire`): empty its slot if
it has one; remove its credential file; `SELECT ctl.drop_build('<build_id>')`;
`POST /v1/builds/{build_id}/retire`; audit `build.retired` with `reason` `replaced` (an older
`previous` build), `expired` (a requested build past its 24 hours) or `failed`.

**Refresh of standing builds**, at start and then every `BUILDER_REFRESH_SECONDS`, when no
request is claimed. Nobody has to ask: a stack that runs for weeks, or is restarted after days,
keeps views younger than `max_build_age_hours`.

For each entry of `standing_builds` in `policy/data.json` (projection of the agent's contract,
wall scope `<cell>-<scope>`), read the live build (`GET /v1/builds?status=live&kind=standing`):

| Found | Request sent to `POST /v1/build-requests` (`api/registry-api.md`, 5.6) |
|---|---|
| no live build (the first build failed, or the build was lost) | the request of the next row, with `reason: repair` |
| its `published_at` is older than `STANDING_REBUILD_AFTER_HOURS` | `kind: standing`, `requested_by: service:projection-builder`, `reason: age`, `only_if_no_live_build: true`, `rebuild_if_older_than_seconds: STANDING_REBUILD_AFTER_HOURS * 3600`. The registry decides again inside its transaction, so two rounds never queue twice |
| a product of the plan's `sources` has `last_loaded_at` (from `GET /v1/source-stamps`) later than the live build's `cutoff` | the same with `reason: new_data` and `only_if_no_live_build: false` |
| neither | nothing |

At most one request per pair is open at a time (the registry returns an open one again). The old
build stays live until the new one has passed its publish tests; a rebuild that fails leaves the
old build live and is asked for again in the next round. In the demo the data does not change
after the first load, so only the age rule fires: each view is rebuilt about every 84 hours.

Reconciliation at start and once an hour: compare `ctl.list_builds()` with the registry
(`GET /v1/builds`, `GET /v1/slots`).

| Found | Action |
|---|---|
| a schema the registry does not know, or knows as `retired` | drop it; audit `build.retired`, reason `orphan` |
| an unlocked schema of the claimed build | drop it; the request is built again |
| a credential file with no live, testing or previous build | remove it |
| a slot file that disagrees with the registry's slot row | rewrite it from the registry if the credential file of that build exists; otherwise write it idle, log `live_build_unservable` at level error and queue a rebuild of that standing build. A Neo4j slot file is never rewritten for a build: rewriting it would start a new load without an export, so the slot is written idle, `live_build_unservable` is logged, and a standing rebuild is queued (a full load of section 6a) |
| an `export/` folder of a Neo4j slot outside a running build | deleted |

## 10. Builds on request for an earlier date

The same steps, with these differences:

| Topic | Rule |
|---|---|
| Who asks | a person, through the platform operation `request_build` of `query-api`; the request arrives as kind `requested`, `time_mode` `fixed` |
| Policy | `ifp/build/allow` checks the time pair, the daily cap per person (3) and the slots (a requested build needs two idle slots, so one is always left for a standing rebuild); a "no" is stored as `refused` with the code |
| Sources | only products whose source states when each row became available. The others are **left out and reported** in the manifest (`sources_left_out`) and in `build.published`. In the demo this is `internal.engagements` (client projection) only: no plan lists `market.ticks` |
| Cut-off | the build's start, so rows loaded late but stated as known in time are used |
| Tags | wall tags, entitlements and restrictions are today's |
| Tests | structural only |
| Life | 24 hours from `live_at`, then retired; no `previous` build is kept. The command `expire` (section 14) ends it earlier |
| Slot | one of the two spare slots, and only while both are idle: `no_free_slot` otherwise. So one requested build is live at a time per cell |
| Live values | not part of any build; `latest_value` is refused for a fixed time pair by the query API |

## 11. Calls it makes

| Callee | Credential | What |
|---|---|---|
| `registry-api` | assertion | the routes of section 4; `GET /v1/builds` and `POST /v1/build-requests` for the refresh and `rebuild`; `POST /v1/builds/{build_id}/expire`; from branch 44 `PUT /v1/builds/{build_id}/membership` |
| `opa` | assertion (not verified by `opa`) | `POST /v1/data/ifp/build` |
| `catalog-api` | assertion | `GET /v1/source-stamps`, `POST /v1/lineage` |
| `audit-service` | assertion | `release.loaded`, `build.started`, `build.published`, `build.failed`, `build.retired` |
| `session-service` | assertion | `POST /v1/build-test-sessions`, `POST /v1/sessions/{sid}/close`: one build-test session per build |
| `neo4j-slot-*` (`topology.md` allowed call 106) | assertion; + build-test session for the publish tests | `GET /v1/status`, `POST /v1/run` with platform templates and the question tests |
| `embedding` | none | `POST /embed` |
| `record-db` | role `builder_reader` | step 1, step 5 |
| `serving-db` | roles `builder`, `build_verifier`, and the new `r_<hex>` for S5, S6, the export and the membership ids | steps 1 to 5, lock, tests, export, drop |

It owns no table. Files it writes: `SLOTS_DIR/neo4j-slot-<nn>/assignment.json` and
`SLOTS_DIR/neo4j-slot-<nn>/export/`, `BUILD_CREDS_DIR/<build_id>.json` (formats: `tokens.md`, section 6; the export:
`generated-layout.md`, 7.6).

## 12. Audit events

| Event | When |
|---|---|
| `release.loaded` | at every start, before the first claim |
| `build.started` | after the policy said yes, before any row is read. If it cannot be written the build does not start |
| `build.published` | after the switch |
| `build.failed` | after a refusal by policy (`outcome = refused`) or a failure (`outcome = error`) |
| `build.retired` | after a build was dropped |

(`build.requested` and `build.switched` are written by `registry-api`.)

## 13. Start-up, readiness, failure behaviour

Start-up, before `/healthz` answers 200: read keys and the generated files (a plan that does not
parse stops the process). Then the loop starts; its first actions are `release.loaded` and the
reconciliation of section 9.

`/readyz` checks: `record_db`, `serving_db`, `registry`, `audit`, `catalog`, `embedding`, `opa`.

| Dependency down | Behaviour |
|---|---|
| `registry-api` | nothing is claimed; the loop waits. Live builds keep serving |
| `audit-service` | no build starts (`build.started` must be written first) |
| `opa` | no build starts; the request stays claimed |
| `catalog-api`, `embedding`, `record-db`, `serving-db` during a build | the build is dropped and tried again, at most `BUILDER_MAX_ATTEMPTS` times, then `dependency_unavailable` |
| `embedding` answers a caller error (a 4xx other than 429) | the build is dropped and fails at once with `dependency_unavailable`; it is not tried again (section 4) |
| `session-service` or the slot at test time | the same |
| the slots volume is not writable | the build fails with `slot_not_ready`; the old build stays live |

## 14. Command line

`docker compose exec projection-builder-<cell> python -m app.cli <command>`:

| Command | What it does | Exit code |
|---|---|---|
| `rebuild --projection P --scope S` | queues a standing rebuild (`requested_by = service:projection-builder`, `reason = manual`) | 0 queued; 1 refused by the registry |
| `rebuild --all` | queues every standing build of `policy/data.json` | 0 |
| `rollback --projection P --scope S` | reserves a slot for the `previous` build, writes its files, waits for the slot, runs the structural tests, publishes with `rollback: true` | 0 done; 1 no previous build or a test failed |
| `expire --build B` | ends the life of a live requested build now (`POST /v1/builds/{build_id}/expire`), then runs the retiring of section 9 once, so its slot is idle when the command returns | 0 done; 1 the build is not a live requested build |
| `refresh` | runs the refresh of standing builds (section 9) once | 0 |
| `reconcile` | runs the reconciliation of section 9 once | 0 |
| `status` | prints the claimed request, the step it is in, and the slot files | 0 |

Standing builds are rebuilt at first start (`first-builds`), by the refresh of section 9 (age or
new data) and by `rebuild`. No command is needed to keep a running stack usable.

## 15. Test plan

| # | Case | Expected |
|---|---|---|
| 1 | happy path, standing build `research` x `eu-public` on the demo data | live; `items_outside_view = 4`; manifest complete; `synthetic` true; `publish_tests.mode = full`, `failed = 0`; events `build.started`, `build.published` (and the registry's `build.switched`) |
| 2 | `research` x `eu-rl01` | `items_outside_view = 0`; the build holds the `RL-EU-01` rows |
| 3 | **barrier (EP2)**: a build for `eu-m001` | no row with wall `M-EU-002` or `RL-EU-01` in any table; an independent SQL count as `build_verifier` is 0; the withheld count equals an independent count on the record tables |
| 4 | **barrier**: the selection is forced to ask for too much (test hook removes the scope filter of the builder's own SQL) | row-level security still returns only in-scope rows |
| 5 | **barrier**: `ifp.walls` not set | the read returns no row; the build has zero business rows and fails its question tests |
| 6 | **barrier**: a row with an out-of-scope wall is inserted into a build table by the test | the `walls_in_scope` check refuses it |
| 7 | **barrier**: region: a build in the EU cell | no row with `residency = 'US'` |
| 8 | **barrier**: after the lock, `builder` tries `INSERT`, `UPDATE`, `DROP` on the build | refused by the database |
| 9 | **barrier**: reader of build A selects from build B (S5) | refused; if it were allowed the publish fails |
| 10 | S1 with a constraint naming another wall set (test hook) | `publish_test_failed`; the old build stays live |
| 11 | a question test whose expected fact is missing; a `must_not_contain` marker present | `publish_test_failed`; slot emptied; schema dropped; credential file removed; `build.failed` written |
| 12 | policy says no (`queue_cap_reached`, `no_free_slot`, `time_pair_not_allowed`) | request `refused` with the code; nothing created; `build.failed`, `outcome = refused` |
| 13 | `audit-service` down at step 5 of the protocol | no schema is created; the request stays claimed; the build runs once audit is back |
| 14 | more rows than the cap | `row_cap_exceeded`; schema dropped |
| 15 | a source product missing in the catalog | `source_not_registered` |
| 16 | **synthetic stamp**: one source registered `synthetic: false` | build stamped `synthetic = false` (manifest, `build_identity`, registry) |
| 17 | requested build, as-of 2026-06-30, known-at 2026-06-30 and known-at 2026-07-15 (case P1) | weight `4.0` and `4.2`; these two builds are made one after the other, with `expire` in between (`demo-world.md`, 7.2); for the client projection `sources_left_out` is `["internal.engagements"]`, for risk it is `[]`; `publish_tests.mode = structural`; `expires_at` = `live_at` + 24 h |
| 18 | embedding server returns vectors of another length | `embedding_dimension_mismatch` |
| 19 | embedding server down during step 4 | schema dropped, tried again; after three tries `dependency_unavailable` |
| 19a | embedding stub answers 422 once during step 4 | schema dropped; `dependency_unavailable` at once; the stub saw one call; one log line `embedding_caller_error` |
| 20 | slot never becomes ready; slot reports `assignment_invalid` | `slot_not_ready`; old build stays live |
| 21 | files | assignment and credential files appear only by rename; owner 10001, mode `0440`; `generation` equals the registry's |
| 22 | switch | the replaced build's slot is emptied after the grace period; the previous build's schema remains; a third build makes the oldest previous build retire (`build.retired`, reason `replaced`) |
| 23 | expired requested build | slot emptied, schema and role dropped, credential file removed, `build.retired` reason `expired` |
| 24 | restart in the middle of a build | the claim is resumed; the half-made schema is dropped; exactly one build goes live |
| 25 | reconciliation | an unknown schema is dropped; a stray credential file is removed |
| 26 | determinism | two builds of the same request over the same data give the same row counts, scores and derived edges |
| 27 | logs and audit fields | no fact value, no chunk text, no password |
| 28 | refresh: a live standing build whose `published_at` is 85 hours old (test clock) | a request with `reason: age` is queued without a person; the new build goes live; the old one becomes `previous`; a build 1 hour old is left alone |
| 29 | refresh: a source is loaded after the live build's `cutoff` | a request with `reason: new_data` is queued once, not once per round |
| 30 | standing build with the clock set one year ahead and `IFP_DEMO_DATE=2026-12-18` | `as_of` is `2026-12-18`; the series tables are not empty; the question tests pass. With `IFP_DEMO_DATE` empty: `as_of` is the clock's date and each series window still ends at its newest point |
| 31 | a registered source without a quality score | the build is made; `source_stamp.quality_score` is NULL; facts from it carry `quality_score: null` |
| 32 | `expire --build` on a live requested build | the slot is idle when the command returns; `build.retired` reason `expired` |
| 33 | question tests in the US cell with entries marked `cells: [eu]` and `cells: [us]` | only the US entries and the entries without `cells` are run; the build publishes |
| 34 | comparison: a slot returns the address of `FND-GL-0001` and the weight `4.50`; the entry expects `fund: FND-GL-0001`, `weight_pct: "4.5"`; an entry with `contains` and with `provenance` | pass; a wrong id, a wrong number, a missing text or another `valid_from` fails |
| 35 | a contract with `terms.properties` `ifp:Mandate: [ifp:name]` | `n_mandate` has the column `name` and no column `objective`; the marker text of the mandate is nowhere in the build |
| 36 | chunk references: a chunk of a holding with `refs` to the instrument's issuer; the same profile with a text that has no `{holdsInstrument.name}` placeholder | `chunk.refs` holds the holding, the portfolio, the instrument and the issuer; without the placeholder it still holds the instrument, because the instrument is a step of the `refs` path. A build that also has a node whose name stands in the text adds that node (row 38): in a Risk build the name of the portfolio holds the name of the mandate, so `mandate/MND-<R>-001` is in `refs` too |
| 37 | an edge with a weight from a relation attribute (`suppliesTo.revenueSharePct`, scale `0.01`) | `weight` is `0.35` for the planted link of `35.0` percent |
| 38 | chunk references by name: a profile without `refs` whose text holds the name of an issuer of the build ("Dialogue with Halcyon Robotics AG on executive pay."); a text that holds only a part of a name | `chunk.refs` holds `issuer/ISS-GL-0042`; a part of a name adds nothing |
| 39 | chunk text: a placeholder with no target; one with two targets; a decimal of scale 1 stored as `4.50` | an empty text in its place; both values in id order joined by `, `; `4.5`. `chunk_id` is `<profile>:<class>/<id>` |
| 40 | the image and the logs | the image holds `questions/<agent>.tests.json` for the five agents and no routing form; a failed question test writes its id to the log and to `build.failed`, and no expected or returned value |

Cases added for drawing 07 (Neo4j replaces the virtual graph). The last column is the branch
that makes the case pass; the plan's ids are in `docs/test-plans/projection-builder.md`.

| # | Case | Expected | Branch |
|---|---|---|---|
| 41 | a platform test build published to a Neo4j spare (engine `neo4j` for a test projection) | export sorted by id as `r_<hex>`; the membership record written; the slot reaches `ready`; S1 to S6 and S1n to S8n pass; the build goes live with `slot_no` set; `export/` is gone | 44 |
| 42 | the export plan's tables | only `n_` and `e_` files and the `:Build` row; no `d_`, `score`, `reach_`, `chunk` or `tick_slice` file; every file sorted; the same build exported twice gives the same bytes | 44 |
| 43 | a decimal of a build beyond the 64-bit integer range once scaled (test hook) | `decimal_out_of_range`; the slot emptied; `export/` deleted; schema dropped | 44 |
| 44 | **barrier** (S1n, the Neo4j wall recount): a node with a wall outside the scope is put into the export by a test hook after the staging checks passed | S1n counts 1; `publish_test_failed`; the old build stays live | 44 |
| 45 | **barrier** (S2n): a node with `residency` `US` in an EU build (test hook in the export) | S2n counts 1; `publish_test_failed` | 44 |
| 46 | S3n and S4n: a relationship file cut short; a `:Build` row with another `known_at` (test hooks) | `publish_test_failed` each | 44 |
| 47 | **barrier** (S5n to S8n, the slot refusals): this build's session on another slot; the write probe; another `build_id`; a body with Cypher text | 403 `slot_assignment_mismatch`; `write_refused = true`; 409 `build_identity_mismatch`; 422 `cypher_not_accepted` | 44 |
| 48 | the slot's load sequence fails (an export file the importer refuses) | `slot_load_failed`; slot emptied; `export/` deleted; the old build stays live | 44 |
| 51 | **barrier**: the builder and restrictions | the builder never calls `GET /v1/restrictions` (registry case 11, 403 if it did); a build holds the restricted entity `ISS-GL-0042` when the record does; its membership record lists it | 44 |
| 52 | rollback of a `previous` build onto a Neo4j slot | the previous schema is exported again; the slot loads it; structural tests pass; `build.switched` with `rollback: true` | 44 |
| 53 | a freed Neo4j slot (switch, failure, expiry) | idle assignment written; the slot's data volume, transaction logs and log files are deleted; no JVM runs | 44 |
| 54 | determinism (case 26 for Neo4j, the drawing's "test 26"): one build loaded twice, on two slots | equal FastRP vectors on every node; equal Louvain, Leiden and WCC partitions (compared as partitions) | 44 |
| 55 | question tests on a Neo4j slot: a decimal column (`weight_pct`), an entity column, the provenance columns; one wrong expected value; one refused call (413, 409, 504, 502, 404); a traversal and an algorithm | values restored from scaled integers compare as numbers and the build is published; the wrong one and each refusal fail the publish with `publish_test_failed` and the question's id in the log; the traversal and the algorithm are sent with `deny` [] and `caps.graph_budget_seconds`; the algorithm question holds the cell's algorithm lock from before the call until the confirmed end, waits while another algorithm holds it, and a lock busy beyond 40 s is `dependency_unavailable`; look-ups and traversals take no lock | 54 (built in branch 54; from 47 to 53 a build on a Neo4j slot ran no question test) |
| 56 | the build-test session on a Neo4j slot | audience `graph-slot` accepted; `ontop-slot` only within 900 s of the supervisor's start, then refused | 54 |
| 57 | reconciliation: a stray `export/` folder; a Neo4j slot file that disagrees with the registry | deleted; written idle, `live_build_unservable`, a standing rebuild queued | 44 |
| 58 | logs and audit fields of a Neo4j publish | no Neo4j password, no exported value, no entity id of the membership record | 44 |

Removed in branch 54: cases 49 (a projection with engine `both`) and 50 (a requested build with
engine `both`), and the structural tests S7 and S8 (the identity probe through an Ontop slot) -
Ontop removed (branch 54).

## Choices made here

- The builder runs question tests itself through the slot (it has no route to the query API), so
  its image also holds `generated/templates/`, and it binds a template's parameters with the
  same routine as the query API, `ifp_common.templates.bind` (`generated-layout.md`, 7.1).
- The manifest is written before the lock and therefore states the tests to be run with
  `failed: 0`; a build that fails a test is never published, so the statement is true for every
  build that exists.
- The withheld count is taken in the same database transaction as the selection, so it matches
  the rows the build holds.
- Structural tests S5 and S6 sign in as the new reader role; S8n asks the slot with a wrong
  build id.
- A dependency that is down delays a build; it fails the build only after three tries once the
  schema exists.
- Standing builds are refreshed by the builder itself: every hour it asks for a rebuild of a
  view older than 84 hours or older than its newest source load. `rebuild`, `rollback` and
  `expire` are commands.
- A standing build's as-of date is `IFP_DEMO_DATE` when set, so the demo answers the same on
  any day.
- Analysis parameters (PageRank damping 0.85, 50 iterations; label propagation, 20 rounds) are
  fixed so that builds are repeatable.
- Edges with a missing end are left out, not failed.
- After the semantics alignment: question tests skip entries of the other cell and compare
  entities by id and decimals as numbers; a build copies only the properties its contract has;
  a chunk records the entities it references: its subject, every entity on a `refs` path and
  every entity of the build whose name stands in its text. The expected values of the question
  tests are held by this image only.
- A replaced build keeps its credential file while it is the `previous` build, so a rollback
  needs no new password.
- (Branch 41, drawing 07) A Neo4j slot loads from CSV files the builder exports, as the build's
  own reader and after the lock, sorted by id, into the slot's sub-path of `<cell>-slots`; the
  builder deletes them once the slot is ready or the build failed. Only `n_` and `e_` tables and
  the `:Build` row are exported.
- (Branch 41) The staging schema stays and keeps S1 to S6; the Neo4j copy gets its own checks,
  S1n to S8n, through the supervisor with platform templates only. The write check is the platform
  template `_platform/write_probe`.
- (Branch 41; one pool from branch 54) Every build goes to the Neo4j pool; while the agents
  switched (branches 47 to 52) a build was loaded and tested in both pools before one switch.
- (Branch 41) The builder sends each build's sorted entity ids to the registry; it still never
  reads restrictions.
- (Branch 41) A Neo4j password is made per build and written only into the slot's assignment
  file; rollback and a lost slot mean a full reload, never a kept second copy.
