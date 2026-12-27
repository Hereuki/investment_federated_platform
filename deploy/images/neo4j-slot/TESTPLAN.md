# Test plan: ifp/neo4j-slot (branch 40, milestone N0; branch 42, the supervisor in slot mode)

The slot image of drawing 07 (Neo4j replaces the virtual graph, revision 7): the base image and the
measuring run that fixed its figures (branch 40, sections NSI, NSM, NSF), and the supervisor in
slot mode (branch 42, section "Branch 42"; its cases are those of
`docs/test-plans/neo4j-supervisor.md`, ONT ids). The image gets its `images.built` entry, its slots
and volumes with branch 44. Nothing here joins the default start.

## How to run

From the repository root; only Docker is needed.

```
docker build -f deploy/images/neo4j-slot/Dockerfile --target test .      L1: the image check (NSI-*) and the supervisor (ONT, L1)
sh deploy/images/neo4j-slot/l2/run.sh                                    L2: one real slot in ifp-t42 (ONT, L2)
sh deploy/images/neo4j-slot/measure/run.sh all                           the measuring run (NSM-*, NSF-*)
```

- **L1** (`tests/check_image.sh`) runs while the stage `test` is built, as uid 10001: it checks the
  recipe, then starts Neo4j inside the build with the baked `neo4j.conf` and reads the settings
  back from the running server.
- **The measuring run** (`measure/`) uses only the throw-away Compose project `ifp-t40`
  (`measure/compose.measure.yaml`: no published port, an internal network, named volumes, no bind
  mount). `run.sh` removes the project with its volumes before every step and measures one thing
  at a time. The slot container runs `measure/load.sh` (the process half of the drawing's load
  sequence: import, start, stop, read-only, start); the runner container shares the slot's network
  namespace (Neo4j listens on 127.0.0.1 only) and its volume and runs `measure/measure.py` (the
  Cypher half: indexes, FastRP, the `:Build` check, the algorithms, the facts). `summarise.py`
  keeps the slowest (largest) of the three runs. Results go to a folder under the system's temp
  folder (`MEASURE_OUT`), never into the repository.

### The data

- **Slot**: `measure/gen_build.py` writes a synthetic build at `build_row_cap`: 50,000 rows of `n_`
  and `e_` tables (17,978 nodes, 32,022 relationships, plus the one `:Build` node), shaped like the
  largest projection, Risk (`agents/risk/projection.yaml`: its 10 classes and 9 relations; holdings
  and factor exposures dominate, instruments and issuers skewed so that a few are hubs). Only
  `n_` and `e_` are imported in drawing 07 (`d_`, `score`, `reach_`, `chunk`, `tick_slice` stay in
  staging), so this is the largest graph a build can bring. Every row has the staging tag columns
  (walls, residency, valid_from, valid_to, known_at, source); decimals are scaled integers. The
  files are sorted by id; the same seed gives the same bytes. The demo builds are smaller.
- **Steward instance**: `measure/gen_steward.py` runs the repository's own seeded generators
  (`data-products/`, runner `seedlib`, seed 20261221, as `seed-data` and `ref-publish` do) for the
  GLOBAL products and the EU cell, and turns every landing line into record rows with the
  products' own `mapping.yaml` and wall and residency rules, keeping the current slice (the stw
  views' rule). It does not read `ifp-main`. It is a faithful equivalent of the all-walls copy, not
  the record itself: ingest's checks are not applied (the 5 planted bad lines are loaded, there are
  no quarantine rows) and the series of schema `ts` are left out (the steward lenses have none).
  4,038 landing lines give 513 nodes and 1,010 relationships.

### The settings of the measured runs

| | Slot | Steward instance |
|---|---|---|
| Heap (initial = max, pre-touched as the distribution ships it) | 768 MiB | 512 MiB |
| Page cache | 64 MiB | 64 MiB |
| Container limit (`mem_limit` = `memswap_limit`) | 2,048 MiB | 1,280 MiB |
| CPUs | 4 (quota) | 4 (quota) |
| GDS | 2.13.16 | none (an empty plugin folder) |
| Started by | `neo4j console` (one more run: the server's own command line, `LAUNCH=direct`) | the same |
| Import threads | 4 (fact 5 then made the default 1; three more loads with 1) | 4 |

Two deviations from the image's settings, for the measuring only: the allow-list also names
`gds.graph.list`, `gds.list` and `gds.version` (projection memory, the tier list; and
`gds.fastRP.stream` for NSF-05's cause), and the JVM runs with native memory tracking
(`-XX:NativeMemoryTracking=summary`, about 15 MiB). The heap is sampled every 0.25 s through
`dbms.queryJmx` (a built-in procedure: fact 2).

## The cases

### NSI: the image (L1)

| Case | Checks | Result (2026-12-25) |
|---|---|---|
| NSI-01 | The base is named `neo4j:5.26.35-community@sha256:<64 hex>`; the GDS jar's SHA-256 equals the `ADD --checksum` of the recipe | pass: `sha256:1d8d1846...` (index of 2026-12-19), jar `6b242e2d...` |
| NSI-02 | GDS is the only plugin; APOC (`labs/apoc-5.26.35-core.jar`), the GenAI and the fleet-management plugins of the base image are gone; no such jar anywhere | pass |
| NSI-03 | The licences, listed: Neo4j Community `LICENSE.txt` = GPLv3; GDS `NOTICE.txt` = GPLv3 for the Neo4j-owned code, third-party licences in `LICENSES.txt` (Apache-2.0, BSD-2/3, EPL-1.0, MIT, ...); GDS `LICENSE.txt` = a **Neo4j pre-release agreement** (evaluation terms). Copied to `/var/lib/neo4j/licenses/gds/` | pass (the check fails if the GDS licence text changes). The pre-release text is a finding for open point 23 |
| NSI-04 | Read back from the running server (`SHOW SETTINGS`): listen 127.0.0.1, Bolt 127.0.0.1:7687, HTTP and HTTPS off, `db.logs.query.enabled` OFF, `db.logs.query.parameter_logging_enabled` false, `dbms.security.allow_csv_import_from_file_urls` false, `db.transaction.timeout` 25s, auth on, the allow-list as baked. Strict validation is on, so every setting exists in Community 5.26 | pass |
| NSI-05 | One listening socket: 127.0.0.1:7687 (Java binds `::ffff:127.0.0.1`); no 7474 | pass |
| NSI-06 | Only allow-listed GDS procedures and functions are loaded (`gds.debug.sysInfo` refused); the built-in `db.*`, `dbms.*`, `tx.*` stay loaded whatever the allow-list says (fact 2) | pass (48 built-in procedures loaded) |
| NSI-07 | `LOAD CSV FROM 'file:///etc/passwd'` refused | pass |
| NSI-08 | GDS answers; no licence key | pass |
| NSI-09 | Declared volumes of the image: `/data`, `/logs` (from the base image; the slot writes only to `/slot`). Exposed ports 7473, 7474, 7687 (from the base; nothing listens but 7687 on loopback) | recorded; branch 44 covers the two paths (topology.md 5.6) |

L1 run: the test stage builds in about 75 s (Neo4j starts in about 28 s inside the build).

### NSM: the measuring run (three runs, the slowest kept)

| Case | What | Recorded (slowest of three; all three in brackets) |
|---|---|---|
| NSM-01 | Load at `build_row_cap`, as drawn: step 1 import (`--threads=4`; with `--threads=1`, needed by fact 5: 10.5 s) | **9.7 s** (8.2, 8.6, 9.7), of which the importer itself 3.3 to 3.5 s; importer peak 101 MiB off-heap |
| | step 2 first start (launch to the first answered query) | **23.8 s** (23.8, 22.7, 22.6) |
| | step 3 constraints and indexes, online | **1.7 s** |
| | step 4 FastRP (native projection 1.1 to 1.3 s, compute 0.2 to 0.3 s, write 1.0 to 1.4 s; 256 dimensions, seed 42, concurrency 1) | **3.1 s** (3.1, 3.1, 2.8) |
| | step 5 stop | **10.6 s** (an idle client connection was open) |
| | step 5 the read-only restart (the second JVM start) | **22.4 s** (22.4, 21.6, 20.1) |
| | steps 6 and 7: `:Build` equals the build; a write is refused `WriteOnReadOnlyAccessDatabase` | pass, three of three |
| | the whole load | **74 s** (74.2, 71.7, 71.1); 85 s in one of the three fact-5 loads (a 29.7 s first start) |
| NSM-02 | Memory of one slot at the peak (cgroup `memory.peak` over load and algorithms) | **1,689 MiB** of 2,048 (1,654, 1,677, 1,689); no OOM kill. At rest after the load 1,547 MiB; during the import 856 MiB |
| | of which the server JVM (native memory tracking, committed) | 1,394 MiB: heap 768, metaspace 281, symbols 116, GC 59, class 53, code 52, other 29 (the page cache), threads 6 |
| | of which the boot loader JVM of `neo4j console` (resident) | 156 MiB (141, 156, 154) |
| | heap used, sampled (garbage included) | 749 MiB of 768 |
| | page cache needed: the store with its indexes | 33 MiB (`Other` in the tracking: 29 MiB) |
| | the per-request projection (Cypher aggregation, 9 relationship types, `weight`, undirected; 17,728 nodes, 62,520 relationships after 250 denied ids) | **328.6 MiB** (`gds.graph.list` sizeInBytes, the same in all runs) |
| | the FastRP load projection (native, all types as one, no property) | 5.0 MiB |
| | transaction logs on disk (preallocated) | 257 MiB (disk, not memory) |
| NSM-03 | Each algorithm at the cap, concurrency 1, on the projection above; the stream read to the end | projection **4.6 s** (4.6, 4.0, 3.4); Louvain **2.0 s**; Leiden **1.3 s**; WCC **1.6 s** (0.6, 1.6, 0.6); BFS from an issuer **0.2 s**; Dijkstra **0.3 s**; Yen k = 3 **0.4 s**; Jaccard, one issuer against all 1,500 issuers, neighbour lists with `$deny` **1.1 s**; cosine on FastRP, one holding against all 9,786 holdings **0.8 s** |
| | GDS estimates on the projection (bytesMax) | Louvain 4.1 MiB, Leiden 5.7, WCC 0.1, BFS 0.7, Dijkstra 0.7, Yen 1.0 |
| NSM-04 | Heap sizing (one run each) | heap 512 MiB: the load passes, the per-request projection ends in `Java heap space` (`Neo.TransientError.General.OutOfMemoryError`; no GDS refusal before). Heap 768 MiB: everything passes (NSM-01 to 03). Heap 1 GiB: passes, container peak 1,925 MiB (page cache 512 MiB configured) |
| | The projection's memory by form (one load) | 9 types + `weight`: 328.6 MiB; no `weight`: 39.4; one type + `weight`: 37.9; 9 types + `weight`, directed: 328.6 |
| NSM-05 | Steward instance, the demo record (all-walls copy, 513 nodes, 1,010 relationships), no GDS | import **9.9 s**; first start **10.0 s**; read-only restart **9.2 s**; whole load **44 s**; memory at the peak **944 MiB** of 1,280 (944, 938, 931); server JVM 809 MiB committed (heap 512, metaspace 95, symbols 45, GC 52, code 32, class 16, other 29); boot loader 131 MiB; heap used 369 MiB sampled; store 2.3 MiB |
| | Free-form read-only queries (READ access mode), slowest of 3 x 3 | counts by label 0.29 s; supply paths of 1 to 4 steps 0.38 s; a string search over every property 0.31 s; holdings per mandate 0.29 s; the whole copy streamed (1,010 rows) 0.69 s |
| NSM-06 | An idle spare: the image's own command (tini and a sleeping shell), no Java | **0.6 MiB** (peak 5.5 MiB). The supervisor of branch 41 onwards comes on top (about 41 MiB, the Python stack measured in runbook 3.3; not measured here) |
| NSM-07 | The server started by its own command line (`neo4j console --dry-run` prints it), without the boot loader JVM (one run each) | slot peak **1,548 MiB** (-141); steward **839 MiB** (-105); start times unchanged (21.5 s, 21.6 s; 9.4 s, 8.8 s) |

### NSF: the facts the reviews could not verify

| Case | Fact | Outcome and evidence |
|---|---|---|
| NSF-01 | The query type EXPLAIN reports for `SHOW` and administration commands | **Recorded**, on the database `neo4j` / on `system`: `MATCH` r / refused; `CREATE` rw / refused; `CALL db.labels()` r / s; `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS`, `SHOW SETTINGS`, `SHOW PROCEDURES` **r** / s; `SHOW INDEXES` r / refused; `CALL dbms.listConfig()` s / s; `SHOW DATABASES`, `SHOW USERS`, `CREATE USER` s / s; `ALTER DATABASE` unsupported; `USE system SHOW USERS` syntax error. In a READ access-mode session `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS`, `SHOW SETTINGS`, `CALL dbms.listConfig()` and `CALL dbms.killConnections([])` all **run**. So "EXPLAIN reports r" (steward guard 2) and the READ access mode (guard 3) do not stop `SHOW` / `TERMINATE TRANSACTIONS`, `SHOW SETTINGS` or `dbms.*`; only guard 1 (the closed clause list) does |
| NSF-02 | `dbms.security.procedures.allowlist` can exclude `dbms.*` | **False.** The allow-list governs plugin procedures only (every GDS procedure not named is refused; debug.log warns once per name). Neo4j's 48 built-in procedures stay loaded, `dbms.listConfig`, `dbms.queryJmx`, `dbms.killConnections`, `dbms.listConnections` and `db.create.setNodeVectorProperty` included (L1 NSI-06 and the run) |
| NSF-03 | Read-only only by restart (`server.databases.read_only`); `ALTER DATABASE ... READ ONLY` refused in Community | **True.** `ALTER DATABASE neo4j SET ACCESS READ ONLY` (and `READ WRITE`): `UnsupportedAdministrationCommand`. `SHOW SETTINGS` marks `server.databases.read_only` dynamic, but Community has no `dbms.setConfigValue` (`ProcedureNotFound`), so only a restart sets it. After the restart: `CREATE` and `db.create.setNodeVectorProperty` refused `WriteOnReadOnlyAccessDatabase`. The system database stays writable: `CREATE USER` succeeded on the read-only server (then dropped), as the drawing says |
| NSF-04 | `db.logs.query.enabled=OFF` and parameter logging off; what `debug.log` holds after a failed query | **True.** Both settings exist in Community and read back OFF / false; `query.log` stays empty (0 bytes). After a runtime error with a marker parameter, a syntax error with a marker literal, a successful query with a marker parameter and a GDS call ended by the timeout with a marker parameter, no file under `/slot/logs` or `/slot/data` (transaction logs included) holds a marker; `debug.log` holds no query text of the failed queries (the timeout leaves one `TransactionMonitor ... timeout` line without the query). `debug.log` holds the whole configuration at each start and one warning per GDS procedure not allowed (about 650 KB per start) |
| NSF-05 | FastRP vectors equal after a re-import of the same sorted CSV; communities equal as partitions | **False with the importer's default threads, true with `--threads=1`**: see "Fact 5" below |
| NSF-06 | `db.transaction.timeout` ends a running GDS stream call, and the projection stays in the catalog | **True, late.** Read-only server with `db.transaction.timeout=5s`; Yen on the cap's projection: k = 500 (7.6 s alone) ended `TransactionTimedOutClientConfiguration` after **9.6 s**, k = 1000 after **10.1 s**; k = 200 finished in 5.0 s. The transaction monitor marks the transaction at 5 s (debug.log); GDS stops at its next check of the termination flag, up to about 5 s later. Nothing is left running (`SHOW TRANSACTIONS` empty right after). The projection, made in its own transaction, stays: `gds.graph.exists` true, then dropped |
| NSF-07 | The GDS estimate on a Cypher-aggregation projection | **True, for the algorithm only.** `gds.louvain.stream.estimate('<graph>', ...)` on the named projection reports its real counts (17,728 nodes, 62,520 relationships) and 1.1 to 4.2 MiB; fictitious counts work too. The projection itself is not covered: it is already allocated (328.6 MiB at the cap) and at heap 512 MiB it ended in a Java heap OutOfMemoryError before any estimate could run (NSM-04) |
| NSF-08 | The tier of every algorithm used, in the pinned GDS version | **All production tier** in GDS 2.13.16 (no `alpha` / `beta` name in `gds.list()`; `gds.version()` = 2.13.16), all in Community without a licence key: `gds.graph.project` (procedure and the Cypher-aggregation function), `gds.graph.drop`, `gds.fastRP.write`, `gds.louvain.stream`, `gds.leiden.stream`, `gds.wcc.stream`, `gds.bfs.stream`, `gds.shortestPath.dijkstra.stream`, `gds.shortestPath.yens.stream`, `gds.similarity.jaccard`, `gds.similarity.cosine`, `gds.util.asNode` |
| NSF-09 | The `neo4j-admin database import full` syntax | **Recorded** (`measure/load.sh`): `neo4j-admin database import full neo4j --overwrite-destination=true --id-type=string --array-delimiter=';' --ignore-empty-strings=true --threads=<n> --max-off-heap-memory=256m --report-file=<file> --nodes=<Label>=<file> ... --relationships=<TYPE>=<file> ...`, then `neo4j-admin dbms set-initial-password`. The database name must come **before** the file options (each takes one or more files; a trailing `neo4j` is read as a file: "File 'neo4j' doesn't exist"). Headers `id:ID`, `:START_ID`, `:END_ID`, typed columns `walls:string[]`, `valid_from:date`, `known_at:datetime`, `quantity:long`, `weight:double`; `--ignore-empty-strings` keeps an empty `valid_to` absent. The import needs an executable `/tmp` (JNA; Docker's default memory file system is noexec) |
| NSF-10 | How disjoint CPU sets for the slots and `local-llm` can be written for a host whose CPU count is not known | **How**: a Compose `cpuset` is a fixed string, and a set the host lacks stops the container ("Requested CPUs are not available - requested 0-63, available: 0-11"). So: `local-llm` gets `cpuset: "0-3"` (present on every host with 4 or more CPUs; it runs 4 threads), and the slots get no `cpuset`: the supervisor starts Java under `taskset -c 4-<nproc-1>`, computed at start. Tried as uid 10001 with every capability dropped: `Cpus_allowed_list 4-11`, Java's effective CPU count 8. It needs at least 5 CPUs; below that there are no disjoint sets (to decide in 41) |

### Fact 5

Measured with `run.sh determinism` (`measure.py determinism`): each load records the internal
node id the import gave every node, FastRP streamed twice with the projection read by 1 thread
and twice by 4, the vectors written at load, and Louvain, Leiden and WCC twice on the per-request
projection.

| Import | Loads | Internal node ids | FastRP vectors | Louvain | Leiden | WCC |
|---|---|---|---|---|---|---|
| `--threads=4` (the three NSM runs and two more) | 5 | differ between loads | differ (3 of 3 NSM runs, 2 of 2 more) | differ | differ | equal |
| `--threads=1` | 3 | **equal** | **equal** | **equal** | **equal** | equal |

Within one load everything is deterministic: FastRP streamed four times (read concurrency 1 and 4)
equals the vectors written at step 4, and Louvain, Leiden and WCC give the same partition twice.
The cause is the import: with several threads the importer gives the same sorted files other
internal node ids, and FastRP's random vectors and the order the community algorithms visit nodes
follow those ids. With `--threads=1` three imports gave the same ids, vectors and partitions. So
step 1 of the load sequence must import with `--threads=1` (`measure/load.sh` does by default).
The import then takes **10.5 s** at the cap (8.3, 10.5, 9.4; the importer itself 3.1 to 3.5 s).
In those three loads the first start took up to 29.7 s (20.3, 29.7, 20.5) and the read-only
restart 20.8 s: the host was shared with `ifp-main`.

## What this means for drawing 07

The figures give the limits, ceiling and host figure in `docs/contracts/topology.md` 7.1
(accepted by the owner on 2026-12-25). The facts that refine or contradict the drawing are written up for the
owner in `docs/design/left-out.md`, item 24, points (a) to (f); branch 41 waits for the answers.

## Not tested here

- The supervisor, the compiler's checker, the publish tests: branches 41 onwards.
- The US cell: the same image.
- The arm64 image*.
- A build larger than the cap, the real record of a production cell*, several slots at once on one
  host*, an algorithm running beside `local-llm` (LLC-05 with an algorithm, phase H).

\* Not run.

## Branch 42: the supervisor in slot mode

Contract: `docs/contracts/api/neo4j-supervisor.md` (sections 3 to 8, slot mode). Test plan:
`docs/test-plans/neo4j-supervisor.md`; this section records which of its cases branch 42 runs, how,
and with what result.

### How

- **L1** (`services/neo4j-supervisor/tests/`, run by the `test` stage after the image check, as uid
  10001): Neo4j's two programs are replaced by `fake_neo4j.py` (the supervisor starts it exactly as
  it starts `neo4j-admin` and `neo4j console`: real processes, command lines, environments,
  configuration files, signals) and the Bolt client by `FakeGraph`. No Java.
- **L2** (`l2/`, throw-away Compose project `ifp-t42`: one slot `neo4j-slot-03-eu` hardened as in
  the cell, 2,048 MiB, `/tmp` with `exec`, an internal network, named volumes, no published port, no
  bind mount): real Neo4j 5.26.35 and GDS 2.13.16 behind the supervisor. A one-shot job makes test
  keys; the runner writes the hand-made fixture builds (`l2/l2lib.py`: funds, portfolios,
  holdings, instruments, issuers, a supply chain; every row with `walls` and `residency`; build B
  with one node outside its walls and one with another residency) as the builder will
  (`export/` with `_manifest.json`, then `assignment.json` by rename) and calls the supervisor as
  `query-api` and `projection-builder` do. The release of the L2 image adds hand-written risk
  templates (`l2/templates/risk/`) and a fixture export plan (`l2/builder/risk.export.json`); the
  `_platform/` templates are the compiled ones of `generated/templates/_platform/` baked into the
  slot image (no hand-written copy since the integration of phase H). After the tests, the
  container `builder-publish` (the projection-builder image with `l2/builder_publish.py`) runs the
  builder's own S1n to S8n against the slot (ONT-87). `run.sh` also reads the slot's `memory.peak`, searches
  the container log, counts Java processes after the slot is freed, stops it, and removes the
  project with its volumes.

### Cases and results (2026-12-25)

| Case | Level | How | Result |
|---|---|---|---|
| ONT-01 | L1 | a known id runs its compiled text with the parameters bound; the `/v1/run` answer form; every allowed caller | pass |
| ONT-02 | L1 | another wall scope, projection, region; an assignment of another region | pass |
| ONT-03 | L1 | no assertion, callers not on the list, expired, replayed, the `neo4j-slot-04` audience, other cell, wrong path | pass |
| ONT-04 | L1 | no token, bad signature, expired, other cell's key, an audience with neither slot name, a steward instance's audience | pass |
| ONT-45 | L1, L2 | branch 54: `graph-slot` always accepted; `ontop-slot` alone accepted while `exp` <= the supervisor's start + 900 s (600 s and 900 s tokens at the edge), refused 403 `session_wrong_audience` at start + 901 s and later, Neo4j not called; neither name refused. L1 `test_supervisor.py::test_ont45_*` (the HTTP side restarted with chosen start times); L2 `l2/ont45.py` after a restart of the real slot (idle: an accepted token gets 503 `slot_idle`, a refused one 403) | L1 pass; L2 pass (branch 54) |
| ONT-06 | L1 | a new generation: Neo4j stopped, the data volume emptied, one load of the new build | pass |
| ONT-07 | L1 | only `assignment.json.tmp`: nothing loaded until the rename | pass |
| ONT-08 | L1, L2 | no assignment: `idle`, no Java, `/readyz` 200, `slot_idle` | pass, pass |
| ONT-09 | L1 | Neo4j killed: `failed`, `child_exited`; restarted read-only from the data volume without an import; repeated failure backs off | pass |
| ONT-10 | L2 | the slice look-up on fixture build A: rows equal the fixture's expected rows (weights as scaled integers) | pass (a hand-written `fund_holdings` slice; `factor_exposure_changes` comes with the compiler) |
| ONT-12 | L2 | B's build id on A's slot: 409; A's template run finds no data of B | pass |
| ONT-13 | L2 | re-point A to B: `slot_loading` during the load, then rows of B; no file under `/slot` holds an id of A | pass |
| ONT-16 | L1, L2 | 8 parallel look-ups: each answered, each its own transaction | pass, pass |
| ONT-17 | L2 | 50 look-ups and 10 Louvain runs on the fixture build, over the whole run (three loads): `memory.peak` 1,673 MiB of 2,048, no OOM kill | pass on the fixture; **at `build_row_cap` not run*** |
| ONT-19 (L2 part) | L2 | from the runner: 7687, 7474, 7473 closed; 8000 open | pass |
| ONT-24 | L1 | image check (NSI-01 to NSI-08) and the supervisor's image tests: base by digest, GDS by checksum, GDS the only plugin, licences, `docs/accepted-risks/neo4j.md`, Python 3.13.18, the driver 5.28.8, `cypher-shell` kept | pass |
| ONT-25 | L1, L2 | quotes, braces, `$`, `//` and a line break in a value: bound, the compiled text unchanged, no extra row | pass, pass |
| ONT-26 | L1 | an id not in the release; an id whose `engines` lack `neo4j`: 404 | pass |
| ONT-27 | L1, L2 | `query`, `cypher`, `statement` keys: 422 `cypher_not_accepted` | pass, pass |
| ONT-28 | L1 | `deny` with a look-up, a traversal or algorithm without it, `_build_id`, an unknown or missing parameter, wrong types: 422 `validation_failed` | pass |
| ONT-29 | L1 | each load step made to fail (import, first start, constraints, FastRP, the read-only start, the `:Build` check three ways, the write check): `failed`, `load_failed`, the step, data volume emptied, not retried; `slot_loading` during the load | pass |
| ONT-30 | L2 | the load on the fixture: steps 1 to 7 in order, `SHOW SETTINGS` reads `server.databases.read_only` = `neo4j`, `:Build` equal, `_fastrp` of 256 floats on every node | pass (95.9 s for build A; 160.6 s in an earlier run on the busier shared host) |
| ONT-31 | L2 | `_platform/write_probe` by the builder: 200 `write_refused: true`; by `query-api`: 403 | pass |
| ONT-32 | L1 | `:Build` changed after `ready`, or the check erring: `failed`, `build_check_failed`, Neo4j stopped, not restarted | pass at L1; the L2 form needs a test hook into a read-only database: **not run*** |
| ONT-33 | L2 | build A loaded twice (generations 1 and 3): equal internal node ids, `_fastrp` vectors, WCC, Louvain and Leiden partitions | pass |
| ONT-34 | L1, L2 | stepwise traversal: complete (5 steps), a denied node and what lies beyond it absent, stopped at the node cap, stopped at a 1 s budget (2 steps reached); the bounded form | pass, pass |
| ONT-35 | L1, L2 | count above the size rule: 413 `algorithm_too_large`, nothing projected | pass, pass |
| ONT-36 | L1 | GDS's memory guard refusing (faked): 413, projection dropped | pass at L1; the L2 form with a lowered heap: **not run*** |
| ONT-37 | L1, L2 | an algorithm past a 2 s budget: 409 `operation_budget_spent`, no rows, answered after 2.2 s (3.0 s in an earlier run) with no transaction left (`SHOW TRANSACTIONS` 0), no projection left | pass, pass |
| ONT-38 | L1 | the sweeper drops a projection older than the budget (`gds.graph.exists`, then `gds.graph.drop`) | pass at L1; the L2 form needs a hook that skips `finally`: **not run*** |
| ONT-39 | L1 | Neo4j never ends a call: 503 `run_unconfirmed`, Neo4j stopped, restarted read-only, `:Build` checked, `ready` again, no import | pass |
| ONT-40 | L2 | the log test: marker deny ids in traversals and algorithms (served, stopped at the budget), a failing query with a marker parameter: no marker in any file under `/slot` (logs, store, transaction logs), `query.log` empty; none in the container log | pass |
| ONT-41 | L1 | logs and status after the cases: no query text, parameter, deny id, password or token | pass |
| ONT-42 | L1, L2 | an idle assignment: Neo4j stopped, `/slot` empty, no Java process | pass, pass |
| ONT-43 | L2 | `publish_counts`, `publish_walls`, `publish_residency` on the clean build (0) and the doctored one (1) | pass |
| ONT-46 | L1 | 12 processors: `taskset -c 4-11` on the import and the server; 4: no `taskset`, one `cpu_sets_shared` | pass |
| ONT-87 | L2 | the builder's own publish tests (`app.worker.Worker.graph_tests`, `app.clients.GraphSlots`, unchanged) against the real slot with the compiled `_platform/` templates: fixture build A, no test fails; the doctored build B, exactly S1n and S2n fail; the slot freed after | pass (A: none failed; B: S1n, S2n) |
| ONT-84, ONT-85 | L1, L2 | stream-only `jaccard` and `cosine`: the count then the stream alone, `$deny` bound, no `$_graph`, nothing dropped; 413 after the count above `size_rule` or `node_cap`; 409 past the budget with nothing to drop (`test_ont84_*`). L2 on the fixture (`l2_jaccard`, `l2_cosine`, `l2_jaccard_small_rule`, `l2_jaccard_over_cap`): ISS-03's scores 500 and 333; with ISS-01 denied it is neither candidate nor neighbour; cosine over every candidate but the denied one; no open projection; 413 above the size rule and above `node_cap` (`test_05b_*`) | pass, pass |
| ONT-86 | L1 | a null `project` outside the stream-only form (`wcc`, `louvain`, a similarity with an estimate or `$_graph`, no count, no stream): `template_malformed`; the two stream-only forms and a projected `wcc` loaded | pass |
| ONT-83 | L1 | `export/_manifest.json` in the builder's full form loaded; `manifest.json`, or entries keyed `file`: `assignment_invalid`, check `export_manifest`, no import (`test_c5_the_manifest_is_export_manifest_json_*`) | pass |
| ONT-89 | L1, L2 | branch 54: a restart of the container keeps the build (CPS-27). L1 `test_supervisor.py::Resume` (8 tests: the marker after step 7; resumed with no import, the `:Build` check, `ready`; no marker, a marker for another build, generation, wall scope or manifest, `export/` present but wrong or empty: `assignment_invalid`; a failing check on resume: `failed`, `build_check_failed`, not started again; a new generation after a resume and an idle assignment). L2 `l2/ont89.py` with `run.sh`: build A as generation 8, `export/` deleted, `docker restart` of the slot: `ready` again with generation 8 and build A, the same holdings, internal ids and FastRP vectors, no new `import_finished` line, one `slot_resumed`; then freed (generation 9), `/slot` empty | L1 pass; L2 pass |

\* Not run in branch 42.

L1 run: 65 tests, all pass (about 125 s), after the image check (about 130 s). L2 run: 21 tests, all pass (412 s:
three loads, A, B and A again), then `run.sh`: ONT-17 passed, ONT-40 container log clean, no Java in the
freed slot, the stop ends with exit code 0, the project removed with its volumes.

### Not covered here

- The steward modes (ONT-05, ONT-18, ONT-20, ONT-47 to ONT-82): branch 46.
- The L4 cases (ONT-19 from other containers, ONT-21, ONT-22, ONT-23, ONT-44): branch 44 and the
  switch branches, on the integration stack.
- The real compiled templates, label map and export plans: branch 43; the builder's export and
  the restricted-membership record: branch 44.

### Branch 54 (`feat/retire-ontop`)

The slot session audience is `graph-slot`; `ontop-slot` alone is accepted only while the token's
`exp` is at most 900 s after the supervisor's start (ONT-45). L1 (`--target test`): 73 tests, OK.
L2 (`sh deploy/images/neo4j-slot/l2/run.sh`, project `ifp-t42`): 22 tests OK; ONT-87 passed (build
A none failed, doctored B S1n and S2n); ONT-17 `memory.peak` 1,733,980,160 bytes of 2,147,483,648,
no OOM kill; ONT-45 passed (after a restart of the idle slot: `graph-slot` and a 600 s `ontop-slot`
token 503 `slot_idle`, a 900 s `ontop-slot` build-test token issued after the start and a token with
neither name 403 `session_wrong_audience`); ONT-40 and ONT-42 passed; stop exit code 0. ONT-45 runs
after the ONT-17 reading, because a restart starts a new memory count.

BLD-40 (branch 54; run 26 Dec 2026: Ran 22 tests OK, both BLD-40 lines passed, ONT-87 passed, ONT-17 peak 1,794,961,408 of 2,147,483,648 bytes, ONT-45 passed): the ONT-87 runner
(`l2/builder_publish.py`) also runs the builder's question tests (`Worker.question_failures`,
unchanged) on build A with a test form written for the fixture (`question_form`): the holdings of
a fund (an entity, a text and a decimal of scale 2), a stepwise traversal and an algorithm (both
sent with `deny` []), and one question whose expected answer is wrong. Expected line:
`BLD-40 b_a1...: question tests failed ['l2-wrong'], expected ['l2-wrong']: passed`. This project
has no `serving-db`, so the cell's algorithm lock is a stand-in here that records that the algorithm
question asked for it and released it after the supervisor's confirmed end (line `BLD-40 ...: the
algorithm question asked for the cell lock and released it after the confirmed end: passed`); the
lock itself is proven at L1 (`test_bld_40_*lock*`). The runner image
(`l2/Dockerfile.builder`) now also holds `l2/templates/` for the builder side of that form.

ONT-89 (branch 54, found by the branch 54 gate; run 27 Dec 2026): a restart of the container
while a build is `ready` resumes it from the data volume (the resume marker `/slot/resume.json`,
`api/neo4j-supervisor.md` section 5). L1 (`--target test`): Ran 81 tests, OK (the 8 `test_ont89_*`
among them). L2 (`sh deploy/images/neo4j-slot/l2/run.sh`): Ran 22 tests OK; ONT-87 and both BLD-40
lines passed; ONT-17 `memory.peak` 1,745,702,912 of 2,147,483,648 bytes, no OOM kill; then ONT-89:
build A loaded as generation 8, marker written, `export/` deleted, `docker restart`: `loading`
step 5, then `ready` with generation 8 and build A, the same answers; `import_finished` lines 6
before and 6 after, `slot_resumed` 1: passed; freed, `/slot` empty. ONT-45, ONT-40 and ONT-42
passed; stop exit code 0; the project removed with its volumes. ONT-89 runs after the ONT-17
reading and before ONT-45, for the same reason as ONT-45.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- ONT-44: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the slice question through `query-api` from a Neo4j slot with `engine.name` `neo4j` in the envelope: the browser slice suite and the parity suite give the answers; no L4 script checks the envelope's engine for the slice question.
