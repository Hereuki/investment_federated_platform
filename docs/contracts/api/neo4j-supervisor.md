# neo4j-supervisor: the Neo4j image (slots and steward instances)

Drawing 07 (Neo4j replaces the virtual graph, revision 7, accepted 2026-12-25) and the owner's
decisions (`docs/design/decisions.md` 4a; `docs/design/left-out.md` items 23 and 24). This contract
replaced the Ontop supervisor's in branch 54: every build and the steward route are served by the
Neo4j image.

Terms used here:

- **Neo4j**: a graph database. Here Neo4j 5 Community with the Graph Data Science library (GDS)
  Community. One Neo4j process holds one database: one build, or one steward copy of the record.
- **Supervisor**: a small Python program in the same container. It is the only thing that listens on
  the network; it loads, starts, stops and guards the Neo4j process ("the child").
- **Slot**: a container of the Neo4j pool. A slot holds one build, or nothing (idle, a spare).
- **Steward instance**: a container that holds one steward copy of the record. Each copy has two
  instances, `a` and `b`: one serves (active) while the other is loaded or waits (standby).
- **Assignment**: the file that tells a slot which build to hold, written by the projection builder.
- **Load sequence**: the fixed steps from a CSV export to a read-only database that may be queried.
- **Compiled template**: a query the schema compiler wrote and checked, baked into the release
  (`generated/templates/`). A slot runs nothing else.
- **Admission check**: what the supervisor checks before it runs anything in Neo4j.
- **Budget**: the time one traversal or algorithm may take (`caps.graph_budget_seconds`, 20 s).
- **Deny list**: the restricted entities, expanded by the query API on the staging tables, sent with
  a traversal or an algorithm as `deny` and bound as `$deny`.

## 1. Purpose

The image `ifp/neo4j-slot` runs Neo4j behind a supervisor. It is the third, independent barrier of
EP3 (decision D11 kept in spirit): the supervisor admits a call only if the caller is a known
platform service **and** the session token it carries matches what this container serves. Neo4j
listens on `127.0.0.1:7687` only and is reached only by its supervisor.

Neo4j Community has no roles: its one user is an administrator, and over Bolt administration commands
go to the `system` database, which is never read-only (measured, branch 40, NSF-03). So nothing that
a caller writes reaches Neo4j as text in slot mode: a slot runs only compiled, checked templates, by
id. On a steward instance free text is admitted only through the guards of section 6.2. The
supervisor decides nothing about policy, holds no private key, writes no audit event, and keeps the
deny list only in memory for the call that carries it.

## 2. Runs as

One image, three modes (`NEO4J_MODE`):

| Mode | Containers | What the database holds | Networks |
|---|---|---|---|
| `slot` | `neo4j-slot-01-<cell>` ... `neo4j-slot-10-<cell>` (the pool of 10, below) | one build: its nodes, its relationships and one `:Build` node, imported from the build's staging tables | `<cell>-serving` only |
| `steward` | `neo4j-steward-a-<cell>`, `neo4j-steward-b-<cell>` | the `steward_ro` copy of the record: rows behind no wall, no quarantine (today's `steward_ro` lens) | `<cell>-steward` only |
| `steward-allwalls` | `neo4j-steward-allwalls-a-<cell>`, `neo4j-steward-allwalls-b-<cell>` | the `steward_allwalls` copy: every row and the quarantine | `<cell>-steward` only |

A slot is not on `<cell>-serving-db`: it never reads `serving-db` (drawing 07; review r5 m8). A
steward instance is not on `<cell>-record-steward`: the loaders read the record, the instances read
only their copy volume (section 5a).

**Containers** (per cell, EU and US alike): 10 Neo4j slots (8 live builds + 2 spares, all inside
`caps.slots_per_cell`, 10) and 4 steward instances, in the default start. An idle spare runs no
JVM. (The states of the migration, branches 44 to 54, are in `docs/plan/delivery-plan.md`, phase H.)

| Item | Value |
|---|---|
| Image | `ifp/neo4j-slot`, `deploy/images/neo4j-slot/Dockerfile`, `FROM neo4j:5.26.35-community@sha256:<digest>` (by digest); GDS 2.13.16 added by `ADD --checksum`; APOC and the base image's other plugins removed. Adds: Python 3 with `ifp_common` and its dependencies; the supervisor in `/opt/ifp/supervisor/` (source: `services/neo4j-supervisor/`, from branch 42); the baked settings `/opt/ifp/neo4j-slot/neo4j.conf`; the base image's `cypher-shell` is kept (the barrier suite's parts 4 to 6 run it through `docker exec`, in a READ session, `tests/wall/TESTPLAN.md`); `generated/templates/` and `generated/graph/` at `/opt/ifp/generated/` (the compiled templates and the label map) |
| Versions | taken from the GDS compatibility matrix; changed only on purpose (decision D14 replaced) |
| User | uid and gid 10001; read-only root file system |
| Memory file systems | `/tmp`, mounted with `exec` (the importer and Neo4j need JNA; Docker's default memory file system is `noexec`: measured, branch 40, NSF-09); `/data` and `/logs` (paths the base image declares; they stay empty, because Neo4j writes only to `/slot`: branch 40, NSI-09) |
| Capabilities | all dropped; `no-new-privileges`; an init process as process 1 |
| Keys | public folder only (`/run/ifp/keys/public`). It verifies; it cannot sign |
| Slot hand-off (slot mode) | `<cell>-slots`, sub-path `neo4j-slot-<nn>`, at `/run/ifp/slot`, read-only: `assignment.json` and `export/` (the CSV files, written by `projection-builder`) |
| Copy volume (steward modes) | `<cell>-steward-ro-copy` (mode `steward`) or `<cell>-steward-allwalls-copy` (mode `steward-allwalls`), sub-path `a/` or `b/` (the instance's letter), at `/run/ifp/copy`, read-only |
| Data volume | its own writable volume at `/slot`, owner 10001: `<cell>-neo4j-slot-<nn>-data`, `<cell>-neo4j-steward-a-data`, `<cell>-neo4j-steward-b-data`, `<cell>-neo4j-steward-allwalls-a-data`, `<cell>-neo4j-steward-allwalls-b-data`. It holds the database, the transaction logs, Neo4j's log files and the configuration copy, and nothing else |
| Memory limit | slot 2,048 MiB (heap 768 MiB, page cache 64 MiB); steward instance 1,152 MiB (heap 512 MiB, page cache 64 MiB). Measured peaks 1,689 and 944 MiB (branch 40, runbook 3.6; accepted by the owner 2026-12-25, `topology.md` 7.1). The supervisor (about 41 MiB) is inside these limits |
| Waits for | `volumes-init-<cell>`, `keys-init-<cell>` completed. Steward modes: also the two loaders of its copy completed (section 5a) |
| Health check | `neo4j` in `topology.yaml` (from branch 44): `bash` opens `127.0.0.1:8000`, sends `GET /readyz` and wants ` 200 ` in the first line (section 7). Start period 300 s |
| Stop | on SIGTERM the supervisor stops Neo4j first, then exits with code 0, within 30 seconds |
| Entry point | `python -m supervisor` (replaces the base image's entry point) |

Who may call it (`topology.yaml`, `allowed_calls` 103 to 108), always with the service assertion; the
query routes also need the session token:

| Mode | Allowed callers | Assertion audience | Session audience |
|---|---|---|---|
| `slot` | `query-api`, `systems-query`, `xregion-query`, `projection-builder` | the slot's own identity, for example `neo4j-slot-03` (the registry's `slot_identity`) | `graph-slot`. `session-service` writes `graph-slot` only (since branch 54); the former name `ontop-slot` is accepted for one token lifetime (600 s; 900 s for `build_test`), then refused: a token that carries `ontop-slot` and not `graph-slot` is accepted only if its `exp` is at most 900 s after the supervisor's own start, else 403 `session_wrong_audience` (`tokens.md` 3.2; no setting holds a date) |
| `steward` | `steward-query` | `neo4j-steward-a` or `neo4j-steward-b` | `neo4j-steward` (shared by `a` and `b`) |
| `steward-allwalls` | `steward-query` | `neo4j-steward-allwalls-a` or `neo4j-steward-allwalls-b` | `neo4j-steward-allwalls` (only in a token whose `all_walls` is true) |

`session-service` writes `neo4j-steward` (and `neo4j-steward-allwalls` with `all_walls`) into every
`steward` token (`tokens.md`, 3.2).

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | | | common settings |
| `IFP_SERVICE` | string | required | `neo4j-slot-<nn>`, `neo4j-steward-a`, `neo4j-steward-b`, `neo4j-steward-allwalls-a` or `neo4j-steward-allwalls-b` |
| `NEO4J_MODE` | string | required | `slot`, `steward` or `steward-allwalls` |
| `SLOT_DATA_DIR` | string | `/slot` | the data volume |
| `NEO4J_HEAP_MB` | integer | `768` (slot), `512` (steward modes) | initial = maximum heap, pre-touched |
| `NEO4J_PAGECACHE_MB` | integer | `64` | page cache (a build at the cap needs 33 MiB: measured, branch 40, NSM-02) |
| `NEO4J_START_TIMEOUT_SECONDS` | integer | `180` | from starting the child to the first answered query, each of the two starts |
| `NEO4J_CHECK_SECONDS` | integer | `30` | how often `:Build` (slot) or the load stamp (steward) is checked again while serving |
| `QUERY_TIMEOUT_SECONDS` | integer | `20` | a look-up (kind `graph`) and a steward query |
| `RUN_MARGIN_SECONDS` | integer | `5` | added to the budget for `db.transaction.timeout` (20 + 5 = 25 s, the baked value) |
| `RUN_CONFIRM_SECONDS` | integer | `10` | the most the supervisor waits, after the transaction timeout, for Neo4j to end the call (measured lag up to about 5 s: branch 40, NSF-06) |
| `RUN_MAX_RESULT_BYTES` | integer | `8388608` | largest result passed back |
| `RUN_MAX_BODY_BYTES` | integer | `1048576` | largest request body (a deny list of a few thousand ids fits) |
| `SWEEP_SECONDS` | integer | `10` | how often the sweeper looks for projections left in the GDS catalog |
| **slot mode** | | | |
| `SLOT_NO` | string | required | `01` ... `10` |
| `SLOT_DIR` | string | `/run/ifp/slot` | where `assignment.json` and `export/` are read |
| `SLOT_POLL_SECONDS` | integer | `1` | how often the assignment file is looked at |
| **steward modes** | | | |
| `STEWARD_COPY_ROLE` | string | required | `steward_ro` (mode `steward`) or `steward_allwalls` (mode `steward-allwalls`) |
| `STEWARD_INSTANCE` | string | required | `a` or `b` |
| `COPY_DIR` | string | `/run/ifp/copy` | the instance's sub-path of the copy volume |
| `COPY_POLL_SECONDS` | integer | `5` | how often the copy folder is looked at |
| `STEWARD_ROW_LIMIT` | integer | `1000` | most rows of one steward query |
| `STEWARD_TX_MEMORY_MB` | integer | `256` | the memory limit of one steward transaction (`db.memory.transaction.max`)* |

The budget itself is not a setting: it is `caps.graph_budget_seconds` of `generated/policy/data.json`.
The import's thread count is not a setting either: it is always 1 (section 5, step 1).

The supervisor refuses to start (exit 2) if `NEO4J_MODE` and `STEWARD_COPY_ROLE` do not go together
(`steward` with `steward_ro`, `steward-allwalls` with `steward_allwalls`), or if `IFP_SERVICE` does not
fit the mode.

## 4. The child process

| Item | Value |
|---|---|
| Command | `neo4j console`, with `NEO4J_CONF=/slot/conf` (as measured and accepted: the boot loader JVM it keeps beside the server, 131 to 156 MiB, is inside the limits; branch 40, NSM-02, NSM-05). Starting the server JVM directly would lower the limits (NSM-07, `topology.md` 7.1); it is not taken |
| Processors | when the host has at least 5 processors, Java runs under `taskset -c 4-<nproc-1>`, computed at start, so that slots and steward instances never share a processor with `local-llm-<cell>` (`cpuset: "0-3"`). With fewer than 5 there are no disjoint sets: Java runs without `taskset`, the supervisor logs `cpu_sets_shared` once, and `preflight` warns (measured how in branch 40, NSF-10; decided here) |
| Configuration | the baked `/opt/ifp/neo4j-slot/neo4j.conf`, copied to `/slot/conf/neo4j.conf` before each start, plus three things written there and never in the image: the memory lines (`server.memory.heap.initial_size` = `max_size` = `NEO4J_HEAP_MB`, `server.memory.pagecache.size`); at step 5 `server.databases.read_only=neo4j`; in steward modes `server.directories.plugins` pointing at an empty folder (GDS is not loaded) and `db.memory.transaction.max` |
| Listening | Bolt on `127.0.0.1:7687` only; HTTP, HTTPS and the browser off; no TLS on the loopback connection |
| User | one Neo4j user, `neo4j`; its password comes from `assignment.json` (slot) or is made at random by the supervisor at each load (steward modes), set with `neo4j-admin dbms set-initial-password` before the first start, and kept in the supervisor's memory. It never leaves the container and is never logged |

Settings in force (the baked file; strict validation is on, so a misspelt setting stops the start;
read back from the running server in branch 40, NSI-04):

| Setting | Value | Why |
|---|---|---|
| `server.default_listen_address`, `server.bolt.listen_address` | `127.0.0.1`, `127.0.0.1:7687` | only the supervisor reaches Neo4j |
| `server.http.enabled`, `server.https.enabled` | `false` | no browser, no HTTP API |
| `dbms.security.auth_enabled` | `true` | |
| `db.logs.query.enabled` | `OFF` | mandatory: no query text in a log (review r5 M6) |
| `db.logs.query.parameter_logging_enabled` | `false` | mandatory: no parameter (no deny id) in a log |
| `dbms.security.allow_csv_import_from_file_urls` | `false` | `LOAD CSV` cannot read files |
| `dbms.security.procedures.allowlist` and `.unrestricted` | by name, no wildcard: `gds.graph.project`, `gds.graph.drop`, `gds.graph.exists`, `gds.fastRP.write`, `gds.louvain.stream`, `gds.louvain.stream.estimate`, `gds.leiden.stream`, `gds.leiden.stream.estimate`, `gds.wcc.stream`, `gds.wcc.stream.estimate`, `gds.bfs.stream`, `gds.bfs.stream.estimate`, `gds.shortestPath.dijkstra.stream`, `gds.shortestPath.dijkstra.stream.estimate`, `gds.shortestPath.yens.stream`, `gds.shortestPath.yens.stream.estimate`, `gds.similarity.jaccard`, `gds.similarity.cosine`, `gds.util.asNode` | only the GDS procedures and functions the compiler writes and the load sequence uses are loaded (every one production tier in GDS 2.13.16, no licence key: branch 40, NSF-08). The list is changed only together with `generated-layout.md` 4.4 |
| `db.transaction.timeout` | `25s` | the budget (20 s) plus `RUN_MARGIN_SECONDS` |

What the allow-list does **not** do (measured, branch 40, NSF-02): it governs plugin procedures only.
Neo4j's 48 built-in procedures (`db.*`, `dbms.*`, `tx.*`, `dbms.listConfig`, `dbms.killConnections`,
`dbms.queryJmx` included) stay loaded whatever it says. So in slot mode nothing but compiled text and the supervisor's own fixed statements (the load steps,
`TERMINATE TRANSACTION`, the sweeper's `gds.graph.exists` and `gds.graph.drop`) reaches Neo4j, and in steward modes guard 1 of section 6.2 is the only barrier against them.

Log files, all under `/slot/logs` (Neo4j writes files, not standard output):

| File | Holds (measured, branch 40, NSF-04) |
|---|---|
| `query.log` | nothing: the query log is off (0 bytes) |
| `debug.log` | the whole configuration at each start, one warning per GDS procedure not on the allow-list (about 650 KB per start), and one `TransactionMonitor ... timeout` line for a transaction ended by the timeout, without its query. After failed queries with marker values it held no query text and no marker |
| `security.log` | sign-in events only |
| `neo4j.log` | start and stop lines |

The supervisor writes its own log lines to standard output (`README.md`, 4.5), never with query text,
parameters, the deny list, a password or a token.

## 5. Assignment file and the load sequence (slot mode)

File: `SLOT_DIR/assignment.json`. Format and writer: `tokens.md`, section 6 (the Neo4j form, from
branch 44). The builder writes `assignment.json.tmp` and renames it, so the supervisor never reads half
a file. It writes the CSV files into `SLOT_DIR/export/` (one file per node label and relationship type,
headers as `neo4j-admin` reads them, sorted by id; `generated/builder/<projection>.export.json`) before
the assignment.

The supervisor reads the file every `SLOT_POLL_SECONDS` and acts only when `generation` is greater than
the one it acted on last. No file means "idle, generation 0".

Validation of a new generation:

| Check | If it fails |
|---|---|
| valid JSON in the form of `tokens.md` 6.1; `version` is 2 and `engine` is `neo4j`; `slot_no` equals `SLOT_NO`; `state` is `assigned` or `idle` | state `assignment_invalid` |
| `assigned`: `build_id` matches `^b_[0-9a-f]{32}$`; `projection`, `contract`, `wall_scope`, `time_pair` (`as_of`, `known_at`), `export.manifest_sha256`, `neo4j.password`, `assigned_at` present | `assignment_invalid` |
| `region` equals `IFP_REGION` | `assignment_invalid` |
| `export/` holds exactly the files of the export plan of `projection` and its manifest file `_manifest.json`, a JSON object whose `files` array has one entry per CSV file with `name` (the file name) and `sha256` (64 lowercase hex of the file's bytes); other members are allowed and not read. The entries' `name` are exactly the plan's files, each file's SHA-256 equals its entry's, and the SHA-256 of the manifest's bytes equals `export.manifest_sha256` | `assignment_invalid` |

A lower or equal `generation` is ignored (logged once as `assignment_stale`).

**A restart of the container** (`docker restart`, a host reboot, `docker compose down` then up)
keeps the build: CPS-27 ("data, keys and builds are kept"); found by the branch 54 gate, where every
live build of the cell stopped answering after one. The builder deletes `export/` after step 7 (its
9n), so after a restart the `export/` check above can no longer pass, although the data volume still
holds the loaded database. So, after step 7 passes, the supervisor writes a **resume marker**
`/slot/resume.json` into its own data volume (never into `SLOT_DIR`), as a temporary file renamed:
`{"version": 1, "generation", "build_id", "projection", "wall_scope", "region", "manifest_sha256"}`
of the assignment it loaded; no password, no data. For the first generation it sees after its start
only, an `assigned` file that passes every check of the table but the `export/` check, with `export/`
absent (a folder that is present, even empty or partly written, is checked in full as above), a
store on the data volume and a marker equal to the assignment in all six values is **resumed**: no
import; steps 5 and 6 from the data volume (the read-only start and the `:Build` check, as for a
child that exits while `ready`); `ready` only if `:Build` matches, else `failed` with the reason of
section 8 (`build_check_failed`; a start that does not answer: `child_exited`, restarted with
back-off). Logged once as `slot_resumed` (the assignment's public values). State `loading`,
`load_step` 5, while it runs. Every other case is validated as above: no marker, a marker for
another generation, build or manifest, or `export/` absent for a later generation is
`assignment_invalid` (`export_files`). The marker is deleted before the data volume is emptied (a new
generation, an idle or invalid assignment, a failed load) and when the `:Build` check fails. The
builder is unchanged: it never writes an export again for a build that is loaded.

States of a slot:

| State | Meaning | Queries |
|---|---|---|
| `idle` | no assignment; no Java process runs (a spare: measured 0.6 MiB without the supervisor, branch 40, NSM-06) | 503 `slot_idle` |
| `loading` | the load sequence runs; `load_step` says which step (1 to 6) | 503 `slot_loading` |
| `ready` | step 7 passed; the slot serves the build | admitted |
| `assignment_invalid` | the file failed validation; no child runs | 503 `slot_not_ready` |
| `failed` | a load step failed, the child exited, the `:Build` check failed, or a run was not confirmed; `reason` says which | 503 `slot_not_ready` |

**The load sequence.** Nothing is admitted before step 7.

1. **Import**: `neo4j-admin database import full neo4j --threads=1 --overwrite-destination=true
   --id-type=string --array-delimiter=';' --ignore-empty-strings=true --max-off-heap-memory=256m
   --nodes=<Label>=<file> ... --relationships=<TYPE>=<file> ...` from `export/` into `/slot/data`
   (the syntax measured in branch 40, NSF-09; the database name comes before the file options). Then
   `neo4j-admin dbms set-initial-password` with the assignment's `neo4j.password`. One thread is the
   owner's decision (left-out 24 (a)): with several threads the importer gives the same sorted files
   other internal node ids, and the FastRP vectors and the Louvain and Leiden partitions differ between
   two loads; with one thread they are equal (measured, branch 40, NSF-05, "Fact 5"). A value beyond the
   64-bit integer range (a scaled decimal) never reaches this step: the builder fails the build at export
   (`decimal_out_of_range`).
2. **Start writable** on the loopback address; wait for the first answered query
   (`NEO4J_START_TIMEOUT_SECONDS`).
3. **Constraints and indexes**: the uniqueness constraint on `id` for every label, and the indexes the
   export plan names; wait until all are online.
4. **FastRP**: `gds.fastRP.write` on a native projection of every node and relationship, with the
   export plan's settings (`randomSeed` 42, `embeddingDimension` 256, `concurrency` 1, property
   `_fastrp`); the projection is dropped afterwards. FastRP is the only build-time value in a slot
   (decision 7; `d_`, `score` and `reach_` are never imported).
5. **Read-only**: stop Neo4j; add `server.databases.read_only=neo4j`; start again and wait for the
   first answered query. Community has no dynamic way to make a database read-only (`ALTER DATABASE
   ... READ ONLY` is refused; measured, branch 40, NSF-03), so this is a second JVM start.
6. **Check `:Build`**: exactly one `:Build` node, whose `buildId`, `projection`, `wallScope`, `region`,
   `asOf` and `knownAt` equal the assignment's. A write (`CREATE`) must fail with
   `WriteOnReadOnlyAccessDatabase`.
7. **Ready**: state `ready`. The builder then runs the publish tests through `POST /v1/run` with
   platform templates and deletes `export/`.

A step that fails, or a step that takes longer than its timeout, makes the state `failed` with reason
`load_failed` and `load_step` = the step; Neo4j is stopped and the data volume emptied. The slot never
serves a build it could not prove. Measured at `build_row_cap` (branch 40, NSM-01): the whole sequence
74 to 85 s (import 10.5 s with one thread, first start 23.8 s, FastRP 3.1 s, the read-only restart
22.4 s). GDS adds about 13 s to every start.

While `ready`, the `:Build` check of step 6 is repeated every `NEO4J_CHECK_SECONDS`. A mismatch or an
error makes the state `failed` with reason `build_check_failed`; Neo4j is stopped.

**Re-pointing**, on a new valid generation:

1. State becomes `loading` (or `idle`). From this moment no query is admitted; a query that is running
   is ended and its answer thrown away (503 `slot_not_ready`).
2. Neo4j, if it runs, is stopped (SIGTERM; after 10 seconds SIGKILL).
3. The data volume is emptied: the database, the transaction logs (each instance preallocates 257 MiB:
   measured, branch 40, NSM-02), the log files and the configuration copy.
4. If the new state is `idle`: done. No Java process runs.
5. Otherwise the load sequence runs from step 1.

Rolling back to the previous build is a re-pointing too, so it needs the full load sequence: the
previous build's staging schema stays in `serving-db` and is exported again.

## 5a. Steward copies and the steward load sequence (steward modes)

A steward copy is the current slice of the record as one role sees it, frozen when it was read. Two
loaders, each with one credential and one volume, make the copies (`api/jobs.md`;
`test-plans/steward-loader.md`): `steward-loader-ro-<cell>` reads as `steward_ro` and writes
`<cell>-steward-ro-copy`; `steward-loader-allwalls-<cell>` reads as `steward_allwalls` and writes
`<cell>-steward-allwalls-copy`. A loader runs after each ingest batch and writes its copy into the
sub-path (`a/` or `b/`) of the instance with the older load stamp: the standby.

A copy is the folder `copy/` of the instance's sub-path, with the CSV files (sorted by id) and
`stamp.json` (written last); the loader writes it as `copy.tmp/` and renames it when complete
(`api/jobs.md`, section 7):

```json
{ "version": 1, "role": "steward_ro", "loaded_at": "2026-12-25T09:14:02Z",
  "batch": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f", "recorded_up_to": "2026-12-25T09:13:40Z",
  "row_counts": { "Holding": 412 } }
```

`role` is `current_user` of the loader's PostgreSQL session, read from the database, not from the
loader's settings: the role row-level security really applied (review r5 R4). `loaded_at` is the time
the loader read the record; `recorded_up_to` is the largest `recorded_at` of the rows it read and
`batch` the `batch_id` of that row (both readable through the `stw` views).

The supervisor looks at `COPY_DIR` every `COPY_POLL_SECONDS` and acts when `copy/stamp.json` differs
from the stamp of the copy it holds (a later `loaded_at`).

States of a steward instance:

| State | Meaning | Queries |
|---|---|---|
| `idle` | no copy yet; no Java process runs | 503 `slot_idle` |
| `draining` | a newer copy is waiting; running queries are allowed to end (at most `QUERY_TIMEOUT_SECONDS` + `RUN_MARGIN_SECONDS`); no new query is admitted | 503 `slot_not_ready` |
| `loading` | the steward load sequence runs | 503 `slot_loading` |
| `ready` | serves its copy | admitted |
| `failed` | a step failed, the child exited, or the stamp check failed | 503 `slot_not_ready` |

**The steward load sequence** (no FastRP, no `:Build`):

1. **Check the stamp**: `stamp.json` is valid and its `role` equals `STEWARD_COPY_ROLE`. A copy stamped
   by the other role is refused: state `failed`, reason `copy_role_mismatch`, nothing is imported, and
   the copy the instance held before is not served either (it was already stopped). This catches the
   mix-up of review r5 M5: the all-walls copy, quarantine included, can never be loaded into an instance
   that data stewards read.
2. **Import** with `--threads=1` from the copy folder into `/slot/data` (the data volume emptied first),
   then a new random password.
3. **Start writable** on the loopback address.
4. **Indexes** online.
5. **Read-only**: stop, `server.databases.read_only=neo4j`, start.
6. **Check the load stamp**: exactly one `:LoadStamp` node whose `role`, `loadedAt` and
   `batch` and `recordedUpTo` equal `stamp.json`.
7. **Ready**.

Measured with the demo record (branch 40, NSM-05): the whole sequence 44 s; memory peak 944 MiB.

**Active and standby.** `steward-query` reads both instances' status routes and sends each new query to
the `ready` instance with the newer `load_stamp.loaded_at`; the other drains and waits for the next
copy. Each answer shows its copy's load time (`api/query-api.md`, steward mode). The current slice is
frozen at load: rows that become valid after the load are missing until the next batch's copy.

While `ready`, the `:LoadStamp` check is repeated every `NEO4J_CHECK_SECONDS`.

## 6. API

The supervisor listens on port 8000. Errors have the platform's shape (`README.md`, 4.4) with
`audit_ref` always null: the supervisor cannot reach `audit-service`. Refusals are logged as event
`admission_refused` with the code and the caller, never with query text, parameters or the deny list.

### 6.1 `POST /v1/run` - run one compiled template (slot mode)

From branch 42. Request (JSON):

| Field | Type | Required | Meaning |
|---|---|---|---|
| `template_id` | string | yes | `<contract>/<operation>` of a compiled template of the release whose `engines` hold `neo4j`, or `_platform/<name>` (the publish tests, the identity check) |
| `build_id` | string | yes | the build the caller believes it is asking |
| `parameters` | object | yes | the template's parameters, already passed through their encoders by the caller; decimals as scaled integers at the scale the compiled template names |
| `deny` | array of strings | traversal and algorithm only | the expanded deny list (entity ids). Absent for a look-up |
| `timeout_seconds` | integer | no | look-up: 1 to `QUERY_TIMEOUT_SECONDS`; traversal and algorithm: 1 to `caps.graph_budget_seconds`; default the maximum |

Admission checks, in this order. The first failure ends the request; Neo4j is not called.

| # | Check | On failure |
|---|---|---|
| 1 | service assertion: checks 1-7 of `tokens.md`, 1.2, with audience = own `IFP_SERVICE` | 401 `assertion_missing`, `assertion_invalid`, `assertion_expired`, `assertion_wrong_audience`, `assertion_replayed`; 403 `wrong_cell` |
| 2 | the caller (`iss`) is allowed for this mode (section 2) | 403 `caller_not_allowed` |
| 3 | session token: checks 1-6 of `tokens.md`, 3.3, with the session audience of section 2 (`graph-slot`; `ontop-slot` only within its window) | 401 `session_missing`, `session_invalid`, `session_expired`; 403 `wrong_cell`, `session_wrong_audience`, `session_holder_mismatch` |
| 4 | the token's `kind` is `build_test` if and only if the caller is `projection-builder` | 403 `session_kind_not_allowed` |
| 5 | the state is `ready` | 503 `slot_idle`, `slot_loading` or `slot_not_ready` |
| 6 | the token's `projection`, `wall_scope` and `region` equal the assignment's, and `kind` is not `steward` | 403 `slot_assignment_mismatch` |
| 7 | the body's `build_id` equals the assignment's | 409 `build_identity_mismatch` |
| 8 | the body has no key `query`, `cypher` or `statement`, and no key the table above does not name | 422 `cypher_not_accepted` (Cypher text); 422 `validation_failed` (another key) |
| 9 | `template_id` names a compiled template of the release with `neo4j` in `engines`; a `_platform/` template is allowed only to the callers its compiled form names (the publish tests and `_platform/write_probe` to `projection-builder` with a `build_test` session only) | 404 `template_not_found`; 403 `caller_not_allowed` |
| 10 | `parameters` holds exactly the template's parameters, each of its type; no name starts with `_`; `deny` is present if and only if the template's kind is `traversal` or `algorithm`; body size at most `RUN_MAX_BODY_BYTES` | 422 `validation_failed` |

The supervisor does not ask `session-service` whether the session is still open (it has no route to
it). It relies on the signature, the expiry (at most 600 seconds; 900 for a build test) and the match
with the assignment. The query API instance in front has asked.

**What runs.** Only the compiled Cypher baked into the release under that id
(`generated/templates/<contract>/<operation>.json`, member `cypher`; `generated-layout.md` 7.5). Every
value is bound as a parameter, never pasted into the text. The supervisor binds:

| Parameter | Value |
|---|---|
| the template's own | from `parameters` |
| `$_build_id` | the body's `build_id` (checked equal to the assignment, check 7) |
| `$_projection`, `$_wall_scope`, `$_region` | the session token's (checked equal to the assignment, check 6) |
| `$deny` | the body's `deny` (traversal and algorithm only) |
| `$_graph` | `g_` + 32 hex, new for every request: the name of the per-request projection |
| `$_frontier`, `$_visited` | traversal steps only: the supervisor's own values (below) |

Every compiled query matches `(b:Build {buildId: $_build_id, projection: $_projection, wallScope:
$_wall_scope, region: $_region})`, so a query on another build returns nothing.

Each run is one transaction in a `READ` access-mode session bound to the database `neo4j`, with the
transaction timeout of its kind.

**Per kind:**

| Kind | How it runs | Answer |
|---|---|---|
| `graph` (look-up) | the compiled query once; the compiler wrote `LIMIT limit + 1` | rows; over `QUERY_TIMEOUT_SECONDS`: 504 `query_timeout` |
| `traversal` | level by level: the compiled step query is run with `$_frontier` (the nodes reached at the last level) and `$_visited` (every node reached so far), and returns the next level. The supervisor stops when the frontier is empty (`complete`), when the budget is spent (`stopped`, reason `budget`), or when `$_visited` would exceed the template's `node_cap` (`stopped`, reason `node_cap`). `$deny` is applied to every node of every step | the rows of every finished level; `completion` = `{ "state", "reason", "steps_reached" }`. A stepwise traversal is never refused for its budget: it answers what it reached and says so. A **bounded** traversal (`traversal.form = bounded`: one query with variable-length, quantified or shortest-path patterns of at most `caps.chain_depth_cap` steps, `generated-layout.md` 4.4) is one statement and cannot stop part-way: it completes, or answers 409 `operation_budget_spent` with no partial result |
| `algorithm` | (1) the compiled count query counts the nodes and relationships the projection would hold (deny-filtered, `:Build` matched); above the template's `size_rule`: 413 `algorithm_too_large`, nothing projected; (2) the Cypher-aggregation projection `gds.graph.project($_graph, ...)` from the deny-filtered input; (3) the GDS estimate of the algorithm on the projection's real counts; GDS's own memory guard refusing: 413 `algorithm_too_large`*; (4) the stream call, concurrency 1, with the template's `maxIterations` or `maxLevels` and the fixed seed; (5) the mapping back to nodes (`gds.util.asNode` in compiler-written text only), with `$deny` applied again; (6) `gds.graph.drop($_graph)` in `finally`, whatever happened. **Stream-only similarity** (`jaccard`, `cosine`; `project` and `estimate` null, `generated-layout.md` 4.4): (1) the compiled count, above `size_rule` or `node_cap`: 413 `algorithm_too_large`, the stream not run; then the compiled stream alone with `$deny` bound; no `$_graph` is bound, tracked or dropped. The release accepts a null `project` only for these two names, with a null `estimate` and no `$_graph` in either text; any other algorithm with a null `project` is dropped at the start (`template_malformed`) | the rows, `completion` null. Over the budget: 409 `operation_budget_spent`, no partial result: an algorithm is all or nothing |

The size rule comes first because the GDS estimate covers the algorithm (1 to 6 MiB at the cap), not
the projection it runs on (328.6 MiB at the cap), which is what ran out of heap at 512 MiB (measured,
branch 40, NSF-07, NSM-04; the owner's decision, left-out 24 (b)). The heap stays 768 MiB.

**Ending at the budget, and confirming it.** The supervisor ends a traversal step or an algorithm when
the budget is spent (driver timeout, then `TERMINATE TRANSACTION` of its own transaction); Neo4j's
`db.transaction.timeout` (budget + `RUN_MARGIN_SECONDS`) ends it in any case. A GDS stream call stops
at its next check of the termination flag, up to about 5 s after the timeout (measured, branch 40,
NSF-06: a 5 s timeout ended Yen after 9.6 to 10.1 s; nothing was left running). The supervisor answers
only after the Bolt call has returned, that is after Neo4j has ended the transaction, and says so
(`ended_confirmed: true`). The query API releases the algorithm lock only on that answer
(`api/query-api.md`). If the call has not returned within `RUN_CONFIRM_SECONDS` after the transaction
timeout, the supervisor stops Neo4j (the transaction then certainly ends), answers 503 `run_unconfirmed`,
and restarts Neo4j read-only from its data volume (steps 5 and 6 of the load sequence; no import); the
state is `failed`, reason `run_unconfirmed`, until the `:Build` check passes again. The lock may then be
released, because nothing runs.

**The sweeper.** The supervisor keeps, in memory, the name (`$_graph`) and start time of every
projection it asked for. Every `SWEEP_SECONDS` it drops (`gds.graph.exists`, then `gds.graph.drop`)
every one older than `caps.graph_budget_seconds` that is still there. `gds.graph.list` is not on the
procedure allow-list, so the sweeper never lists the catalog; the catalog lives in Neo4j's memory and
is empty after every start of Neo4j, so a supervisor restart loses nothing it must drop. A projection is made in its own transaction and stays in the
catalog when the stream call is ended (measured, branch 40, NSF-06), so `finally` and the sweeper are
both needed.

**The deny list.** `$deny` exists only in the supervisor's memory for the call that carries it, and in
Neo4j's memory for that transaction. It is never written to a file, a log line, the status route or an
error; query logging and parameter logging are off (section 4). A log test inside each slot proves that
no restricted id lands in any file under `/slot` (`test-plans/neo4j-supervisor.md`; barrier suite part
6). Slots receive the expanded list per query (`api/registry-api.md`, section 4, as amended by the
owner's answer 5).

Response `200`, with the header `X-IFP-Slot-Generation: <generation>`:

```json
{
  "columns": ["holding", "fund", "fund_name", "instrument", "instrument_name", "weight_pct",
              "_prov_source", "_prov_valid_from", "_prov_valid_to", "_prov_known_at"],
  "rows": [ ["HLD-PRT-FND-GL-0001-INS-GL-0003", "FND-GL-0001", "Aurora Global Equity Fund",
             "INS-GL-0003", "Cobalt Semiconductors Inc ordinary shares", 45,
             "reference.fund_holdings", "2026-09-30", null, "2026-09-30T18:00:00Z"] ],
  "completion": null,
  "engine": { "name": "neo4j", "version": "5.26.35", "gds": "2.13.16",
              "slot": "neo4j-slot-03", "seed": 42 },
  "generation": 17,
  "ended_confirmed": true
}
```

Values are strings, integers, booleans, null and lists of these. A decimal is its scaled integer (45 =
`4.5` at scale 1); the query API restores it (`ifp_common.decimals`). Dates and times are strings in
the form Neo4j returns; the query API writes them in UTC with `Z`.

Example request (headers `X-IFP-Assertion` with audience `neo4j-slot-03` and `Authorization: Bearer
<session token>`):

```json
{ "template_id": "risk/fund_holding_weight",
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "parameters": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003" },
  "timeout_seconds": 20 }
```

Errors after admission:

| Status | Code | When |
|---|---|---|
| 504 | `query_timeout` | a look-up ran past its timeout |
| 409 | `operation_budget_spent` | an algorithm ran past the budget; no partial result |
| 413 | `algorithm_too_large` | the size rule refused, or GDS's memory guard refused |
| 413 | `result_too_large` | the result is larger than `RUN_MAX_RESULT_BYTES` |
| 502 | `neo4j_error` | Neo4j answered with another error or broke the connection. Neo4j's message is not passed on |
| 503 | `slot_not_ready` | the state changed while the query ran (re-pointing, a failed check): the result is thrown away |
| 503 | `run_unconfirmed` | Neo4j did not end the call in time; Neo4j was stopped (above) |

**Platform templates** (`_platform/`, compiled by the compiler, never written by a team):
`identity_check` (the `:Build` node's six values), and the publish tests the builder runs
(`api/projection-builder.md`): `publish_counts` (nodes per label, relationships per type, to compare
with staging), `publish_walls` (the number of nodes and relationships with a `walls` element outside
the build's walls: must be 0), `publish_residency` (the number with `residency` not in `GLOBAL` and the
cell's region: must be 0), `write_probe` (one `CREATE`, which must fail with
`WriteOnReadOnlyAccessDatabase`; the supervisor answers 200 `{ "write_refused": true }` when it fails
so, and 500 `internal_error` if it succeeds, after which the slot is `failed`).

### 6.2 `POST /v1/cypher` - one free-form read-only query (steward modes)

In the default start from branch 53 (from branch 46 behind the profile `steward-neo4j`). Caller: `steward-query` only. It reverses "no free-form Cypher" for
stewards only; agents never reach a steward instance (ONT-20).

Request (JSON):

| Field | Type | Required | Meaning |
|---|---|---|---|
| `query` | string | yes | one Cypher statement, 1 to 8000 characters |
| `timeout_seconds` | integer | no | 1 to `QUERY_TIMEOUT_SECONDS`; default the maximum |
| `row_limit` | integer | no | 1 to `STEWARD_ROW_LIMIT`; default 200 |

Admission checks 1 to 3 as in 6.1 (with the steward audiences), then:

| # | Check | On failure |
|---|---|---|
| 8 | `kind` is `steward` and `flags.steward` is true | 403 `steward_session_required` |
| 9 | `steward-allwalls` only: `all_walls` is true; `flags.all_walls_basis` is `approval` or `compliance_role`; `flags.all_walls_exp` is in the future; `flags.approval_id` is not null when the basis is `approval` | 403 `all_walls_not_approved` |
| 10 | the state is `ready` | 503 `slot_idle`, `slot_loading` or `slot_not_ready` |
| 11 | body shape and sizes | 422 `validation_failed` |

Then the four guards of drawing 07, each failing closed. A query that fails any guard is refused with
422 `cypher_rejected` before the next step; the reason is logged as a code (`clause_not_allowed`,
`parse_failed`, `query_type_not_read`, `explain_failed`), never with the text.

1. **Parse first**, with the compiler's own parser (`ifp_common.cypher`, chosen in branch 43), against a
   closed clause list. Allowed: `MATCH`, `OPTIONAL MATCH`, `WHERE`, `WITH`, `UNWIND`, `RETURN`,
   `ORDER BY`, `SKIP`, `LIMIT`, and subquery expressions (`EXISTS {}`, `COUNT {}`, `COLLECT {}`) whose
   own clauses are on this list. The check walks the whole syntax tree, not the first clause: a `CALL`,
   `SHOW`, `TERMINATE` or write clause inside a subquery expression is refused like one at the top.
   Keywords are matched case-insensitively after comments are removed by the parser. Everything else
   is refused, by name:
   - the prefixes `EXPLAIN`, `PROFILE` and `CYPHER`;
   - every write clause: `CREATE`, `INSERT` (the GQL form of `CREATE`*), `MERGE`, `SET`, `DELETE`,
     `DETACH DELETE`, `NODETACH DELETE`*, `REMOVE`, `FOREACH`; and `FINISH`;
   - `LOAD CSV`;
   - `CALL` in every form: no procedure at all (`dbms.*`, `db.*`, `tx.*` and `gds.*` included), no
     `CALL {}` or `CALL () {}` subquery, no `CALL {} IN TRANSACTIONS`;
   - `USE`;
   - `SHOW` and `TERMINATE` in every form (`SHOW TRANSACTIONS`, `SHOW SETTINGS`, `SHOW PROCEDURES`,
     `SHOW DATABASES`, `SHOW USERS`, `TERMINATE TRANSACTIONS`, ...);
   - every administration command (`CREATE`/`DROP`/`ALTER` `USER`, `DATABASE`, `ALIAS`, `ROLE`;
     `ALTER CURRENT USER SET PASSWORD`; `GRANT`, `DENY`, `REVOKE`; `START`/`STOP DATABASE`; index and
     constraint commands);
   - `UNION`, and more than one statement.
   (\* `INSERT` and `NODETACH DELETE` to be checked against the 5.26 grammar in branch 43; the closed
   list refuses them in any case.) A text the parser cannot parse is refused. Functions are not limited
   for stewards: a function cannot run a procedure or an administration command, and GDS is not loaded. **Guard 1 is the only barrier against `SHOW`,
   `TERMINATE`, `CALL` and `dbms.*` on a steward instance** (the owner's decision, left-out 24 (d)).
   Measured in branch 40 (NSF-01, NSF-02): EXPLAIN reports query type `r` for `SHOW TRANSACTIONS`,
   `TERMINATE TRANSACTIONS`, `SHOW SETTINGS` and `SHOW PROCEDURES` on the user database; a `READ`
   access-mode session runs them and `CALL dbms.listConfig()` and `CALL dbms.killConnections([])`; and
   the procedure allow-list cannot unload the built-ins. So guards 2 and 3 do not stop them, and each
   of these commands has its own hostile test in every gate that touches the steward route
   (`test-plans/neo4j-supervisor.md`).
2. **EXPLAIN** the parsed query: the plan must report query type `r`. An error, a missing type or any
   other type refuses.
3. **Run** it in a `READ` access-mode transaction on a session bound to the database `neo4j`.
4. **Limits**: transaction timeout `timeout_seconds`; at most `row_limit` + 1 rows read (the supervisor
   reports `truncated`); the transaction memory limit `STEWARD_TX_MEMORY_MB`*; the Neo4j query log off.
   The query text goes to `audit-service` only, as the encrypted payload `steward-query` writes; the
   supervisor keeps it in memory for the call and logs none of it.

GDS is not loaded on steward instances (an empty plugin folder), so no record can be projected into the
heap even if a guard failed.

Response `200`:

```json
{ "columns": ["f", "n"],
  "rows": [ [ { "id": "FND-GL-0001", "labels": ["Fund"], "properties": { "name": "Aurora Global Equity Fund" } },
              "Aurora Global Equity Fund" ] ],
  "truncated": false,
  "load_stamp": { "role": "steward_ro", "loaded_at": "2026-12-25T09:14:02Z",
                  "batch": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f", "recorded_up_to": "2026-12-25T09:13:40Z" } }
```

Values are typed JSON: a node `{ "id", "labels", "properties" }`, a relationship `{ "type", "start",
"end", "properties" }`, a path `{ "nodes": [ids], "relationships": [types] }`, or a string, integer,
boolean, null, float or list. `steward-query` applies the result rule to these typed values,
recursively, and then flattens every value to a string (`api/query-api.md`, steward mode); the supervisor applies no restriction filter: it reads no
restriction list.

Errors after admission: 422 `cypher_rejected` (a guard refused); 504 `query_timeout`; 413
`result_too_large`; 502 `neo4j_error`; 503 `slot_not_ready` (the instance started draining).

### 6.3 `GET /v1/status` - what this container serves

Callers: the allowed callers of the mode. Credential: the assertion only (the builder asks before it
has a build-test session; `steward-query` asks before it picks an instance). It returns no password, no
data and no query.

```json
{
  "mode": "slot",
  "state": "ready",
  "load_step": 7,
  "reason": null,
  "generation": 17,
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "projection": "risk",
  "wall_scope": "eu-m001",
  "region": "EU",
  "since": "2026-12-25T08:41:12Z",
  "last_check_at": "2026-12-25T09:14:42Z",
  "load_stamp": null
}
```

`reason` is null or one of `assignment_invalid`, `load_failed`, `child_exited`, `build_check_failed`,
`run_unconfirmed`, `copy_role_mismatch`, `stamp_check_failed`. In steward modes `generation`,
`build_id`, `projection` and `wall_scope` are null and `load_stamp` is the copy's stamp (or null while
`idle`). The builder treats a slot as ready for a build when `state` is `ready` **and** `generation` and
`build_id` are the ones it wrote.

### 6.4 `GET /healthz` and `GET /readyz`

No credential. `GET /healthz`: 200 `{"status": "ok", "service": "neo4j-slot-03", "cell": "eu"}` as soon
as the supervisor listens. `GET /readyz`: checks `assignment` (false in state `assignment_invalid`;
steward modes: false in `failed` with `copy_role_mismatch`) and `endpoint` (true in `idle`, `loading`,
`draining` or `ready`): 200 `{"status": "ready", "checks": {"assignment": true, "endpoint": true}}`,
else 503.

### 6.5 `POST /v1/plan` - one query plan, compiled here (slot mode, branch 56b)

Body: `{ "plan": {...}, "build_id": "b_...", "deny": [...], "timeout_seconds": n }`; a field named
`query`, `cypher` or `statement` is still 422 `cypher_not_accepted`, any other unknown field 422
`validation_failed`. Admission checks 1 to 7 as for `/v1/run` (a build-test session is refused).
Then: the vocabulary of the session's contract (`generated/plans/<contract>.json` of the release,
checked against `graph/label_map.json` at start; none: 404 `not_found`); the plan checked
(`docs/contracts/query-plans.md` 4: 422 `plan_invalid` with `error.detail.reason`) and compiled
(section 5) by this service; the text checked by the shared parser (closed clause and function
lists) and by `EXPLAIN` in a READ transaction, which must report the query type `r` (otherwise 422
`plan_not_compiled`, never expected); then it runs exactly as a compiled graph template (READ
transaction, the call's timeout, the byte cap, the platform values and `$deny` bound here). The 200
answer is the run form of 6.1 plus `plan = { sha256, cypher_sha256, cypher }`.

## 7. Health check

Docker's probe is a `bash` one-liner with built-ins only (`topology.yaml`, `conventions.healthchecks`,
entry `neo4j` from branch 44): it asks `http://127.0.0.1:8000/readyz` and exits 0 on status 200, 1
otherwise. No Python or Java program is started by the probe.

| State | Docker health |
|---|---|
| `idle` | healthy (a spare is healthy as soon as its supervisor listens) |
| `loading`, `draining` | healthy: a load of 74 to 85 s at the cap is a normal state, not a fault |
| `ready` | healthy; `:Build` (or the load stamp) checked within the last `NEO4J_CHECK_SECONDS` |
| `assignment_invalid`, `failed` | unhealthy (after 4 failed probes in a row) |

Nothing reads Docker's health state at run time: the builder, the registry and `steward-query` ask
`GET /v1/status`.

## 8. Calls it makes, data, start-up, failure behaviour

It calls no other container. Neo4j is reached on the loopback address only. It writes no audit event
and owns no table. It writes only to its data volume (`/slot`) and to `/tmp`.

Start-up: read `public/keys.json`; start listening (`/healthz` answers 200); slot mode: read the
assignment and act on it (idle: no Java); steward modes: load the newest complete copy in `COPY_DIR`, if
any.

| Failure | Behaviour |
|---|---|
| assignment file unreadable or invalid | state `assignment_invalid`; no child; queries 503 `slot_not_ready`; unhealthy. The builder's publish then fails and the old build stays live |
| a load step fails | state `failed`, `load_failed`, the step named; data volume emptied; the builder's publish fails |
| the child exits while `ready` | state `failed`; the supervisor restarts it read-only from the data volume (steps 5 and 6; no import), with back-off from 1 s doubling to 30 s |
| the container restarts while a build is `ready` (its `export/` already deleted by the builder) | resumed from the data volume when the resume marker equals the assignment (section 5, "A restart of the container"): steps 5 and 6, no import, `slot_resumed`; else `assignment_invalid` as today. A restart of the container keeps the build: CPS-27; found by the branch 54 gate |
| `:Build` or the load stamp no longer matches | state `failed`; Neo4j stopped; not restarted until a new generation or copy |
| a run not confirmed in time | section 6.1, 503 `run_unconfirmed` |
| a copy stamped by the other role | state `failed`, `copy_role_mismatch`; not loaded |
| `public/keys.json` missing at start | the supervisor waits and retries; `/healthz` does not answer until it is read |
| unknown `kid` in a token | the key index is read again (at most once every 5 seconds); still unknown: 401 `assertion_invalid` or `session_invalid` |

When a slot is freed (an idle assignment) or re-pointed, its data volume is emptied: the database,
the transaction logs, the log files and the resume marker (drawing 07). A build is never left at rest in a slot that no
longer serves it; the CSV export is deleted by the builder after step 7 or on failure.

## 9. Test plan

`docs/test-plans/neo4j-supervisor.md` (ONT ids kept where a case carries over; new cases from ONT-26)
and `docs/test-plans/steward-loader.md` (STL). The image's own checks: `deploy/images/neo4j-slot/TESTPLAN.md`
(NSI, NSM, NSF; branch 40). The barrier suite: `tests/wall/TESTPLAN.md`, parts 3 to 6.

## 10. Dependency risk: pinned versions, accepted alerts, licence

Decision D14 is replaced (`decisions.md` 4a): Neo4j and GDS are pinned to versions taken from the GDS
compatibility matrix (Neo4j 5.26.35 Community and GDS 2.13.16; the base image by digest, the GDS jar by
checksum: branch 40, NSI-01); known alerts are accepted and written down; there is **no fall-back**.

| Item | Where |
|---|---|
| Accepted alerts (scanner findings on `ifp/neo4j-slot`, one row per finding, rated high or critical removed or listed with a reason and what contains it) | `docs/accepted-risks/neo4j.md`, written in branch 42. The image is not used with an unlisted finding |
| What contains any alert | no route to the internet, no published port; Neo4j on the loopback address only, reached only through the supervisor, which checks every credential; a slot runs only compiled templates; a slot's database is read-only and holds one build; steward instances run only guarded read queries on a read-only copy |
| Licence | Neo4j Community `LICENSE.txt` = GPLv3. GDS: its `NOTICE.txt` says GPLv3 for the Neo4j-owned code, but its own `LICENSE.txt` is a Neo4j pre-release agreement (branch 40, NSI-03). GPLv3 is accepted only while both cells are one legal entity (left-out item 23, open). Legal is to confirm the GDS licence as well; if it is not GPLv3, GDS is replaced before the switch branches (47 onwards) |
| Distribution | no `ifp/*` image leaves the machine: `pull_policy: never`, never pushed to a registry (delivery plan, phase H, rule 8) |

## Choices made here

- One image for slots and steward instances; three modes. A steward instance loads no GDS (an empty
  plugin folder), as branch 40 measured it.
- Slot mode runs compiled templates by id only. A body that carries Cypher text is refused
  (`cypher_not_accepted`); an unknown id is 404 `template_not_found`. Admission checks 1 to 7 are
  today's, unchanged, so supervisor tests 4 to 11 carry over.
- The four platform values of the `:Build` match are bound from the checked request (the body's
  `build_id`, the token's projection, wall scope and region), never from a value a caller can choose
  freely; a parameter name starting with `_` is refused.
- Traversals run level by level inside one `/v1/run` call; the supervisor holds the frontier and the
  visited set and stops at the budget or the node cap, answering what it reached. Algorithms are all or
  nothing.
- The size rule runs before the projection; GDS's estimate and memory guard run after it, on the real
  counts.
- The supervisor answers a traversal or an algorithm only after Neo4j has ended the transaction; an
  unconfirmed end stops Neo4j, so the algorithm lock is never released while an algorithm runs.
- Import always with one thread (the owner's decision after branch 40's fact 5).
- Neo4j started with `neo4j console` (as measured and accepted); Java kept off processors 0 to 3 when
  the host has at least 5.
- A steward copy is stamped with `current_user` of the loader's database session, and an instance
  refuses a copy of the other role. Instances alternate (`a`, `b`): the loader writes into the older
  one's folder; that one drains, then loads.
- The stamp fields `recorded_up_to` (the largest `recorded_at` read) and `batch` (its `batch_id`) are
  the copy's freshness mark, read through the `stw` views; the steward roles have no right on
  `ctl.ingest_batch`.
- The status route needs the assertion only, as today.
- A restart of the container resumes the loaded build from the data volume (the resume marker,
  section 5) rather than asking the builder for a new export: the builder deletes `export/` after
  step 7 and is unchanged (found by the branch 54 gate, CPS-27).
