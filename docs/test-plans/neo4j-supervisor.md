# Test plan - Neo4j image and its supervisor

| | |
|---|---|
| Element | The image `ifp/neo4j-slot`: Neo4j 5.26.35 Community (by digest) and GDS 2.13.16 (by checksum), and the in-house **supervisor** (Python, `services/neo4j-supervisor/`). Runs as `neo4j-slot-01..10-<cell>` (slot mode), `neo4j-steward-a/b-<cell>` and `neo4j-steward-allwalls-a/b-<cell>` (steward modes) |
| Folder | `deploy/images/neo4j-slot/`, `services/neo4j-supervisor/` |
| Contract | `docs/contracts/api/neo4j-supervisor.md` |
| Design | drawing 07 (revision 7); decisions D3 (replaced), D11 (kept in spirit), D14 (replaced), `decisions.md` 4a; left-out items 23 and 24 (decided 2026-12-25) |
| Enforcement | back end of EP3. The supervisor's admission check is the barrier that does not depend on the query API. On the steward instances guard 1 (the closed clause list) is the only barrier against `SHOW`, `TERMINATE`, `CALL` and `dbms.*` |
| Replaced | the Ontop supervisor's plan, removed in branch 54. ONT ids are kept where a case carried over; new cases are numbered from ONT-26 |

## What it must do

1. **Load** a build by the fixed load sequence: import with one thread from the sorted CSV export,
   start writable on loopback, indexes and constraints online, FastRP written with a fixed seed, stop,
   read-only, start again, check `:Build`. Admit nothing before step 7.
2. **Listen only through the supervisor**: Neo4j listens on `127.0.0.1:7687`. The supervisor is the
   only listener on the network.
3. **Admit** a call only if the caller's service assertion is valid and from an allowed caller; the
   session token checks out and has not expired; the token's projection, wall scope and region equal
   the slot's assignment; and the body's build id equals the assignment's (checks 1 to 7, as today).
4. **Run only compiled templates**, by id, with every value bound as a parameter; `$deny` only for
   traversals and algorithms, only in memory for that call.
5. **Bound the work**: a look-up by its timeout; a traversal by the budget and the node cap, answering
   what it reached; an algorithm by the size rule, GDS's memory guard and the budget, all or nothing.
   End the transaction and confirm it before answering; drop projections in `finally`; sweep the rest.
6. **Steward modes**: load the copy of its own role only; guard free-form Cypher (parse against a
   closed clause list, EXPLAIN type `r`, a `READ` transaction on `neo4j`, limits); alternate active and
   standby.
7. **Report** its state on the status route; free a slot by deleting its data, transaction logs and
   log files; run no JVM when idle.
8. Keep no deny id, query text, password or token in any log or file.

## What it must refuse

- A call with no or a bad assertion; from a caller not on its list.
- A call with no session token, a bad signature, an expired token, the other cell's token, or a token
  whose projection, wall scope or region differs from the assignment.
- A body that carries Cypher text, an unknown template id, a `deny` with a look-up, a parameter whose
  name starts with `_`.
- Any connection to Neo4j's port from outside the container; HTTP on 7474.
- Every write (the database is read-only); on a steward instance every statement outside the closed
  clause list.
- A steward copy stamped by the other role.

## Test cases

Column "Branch": the branch that makes the case pass. "(expected to fail until NN)" marks a case whose
test code is written earlier and fails until branch NN.

### Slot mode

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| ONT-01 | L1 | Carries over. Supervisor unit (Neo4j faked): a valid assertion, a token matching the assignment, a known template id | The compiled Cypher of that id runs with the parameters bound; the answer is returned in the `/v1/run` form | fix C1 | 42 |
| ONT-02 | L1 | Carries over. Token for another wall scope; another projection; another region | Each 403 `slot_assignment_mismatch`; Neo4j not called | fix C1, D1 | 42 |
| ONT-03 | L1 | Carries over. No assertion; a caller not on the list (`agent-risk-m001`, `ask-service`, `steward-query`); expired; replayed; audience `neo4j-slot-04` sent to slot 03 | Each refused with the code of `tokens.md` 1.2 or 403 `caller_not_allowed` | design 7.2 | 42 |
| ONT-04 | L1 | Carries over. No token; bad signature; expired; signed by the other cell's key; audience with neither `graph-slot` nor `ontop-slot` | 401 / 401 / 401 / 403 `wrong_cell` / 403 `session_wrong_audience` | risk 4 | 42 |
| ONT-06 | L1 | Carries over, Neo4j form. Assignment replaced by rename with a new generation | Neo4j stopped, the data volume emptied, the load sequence run once for the new build | fix C1 | 42 |
| ONT-07 | L1 | Carries over. Only `assignment.json.tmp` appears | Ignored: nothing is loaded until the rename | review 1 finding 1.8 | 42 |
| ONT-08 | L1 | Carries over, Neo4j form. No assignment (a spare) | State `idle`; no Java process; `/readyz` 200; `/v1/run` 503 `slot_idle` | shape 7; drawing 07 "a spare runs no JVM" | 42 |
| ONT-09 | L1 | Carries over, Neo4j form. Neo4j dies while `ready` | State `failed`, then restarted read-only from the data volume without an import, `:Build` checked, `ready`; repeated failure stays `failed` with a reason | design 7.4 | 42 |
| ONT-10 | L2 | Carries over, Neo4j form. Real Neo4j with a hand-made fixture build and a hand-written compiled slice template (`factor_exposure_changes`) | Rows equal the SQL-computed expected answer on the fixture's staging tables (decimals as scaled integers) | decision D3 replaced | 42 |
| ONT-12 | L2 | Carries over, Neo4j form. Slot loaded with build A; ask with build B's id | 409 `build_identity_mismatch`; Neo4j not called. A template run with A's id returns only A's rows: no data of B exists in the slot | EP3; drawing 07 | 42 |
| ONT-13 | L2 | Carries over, Neo4j form. Re-point from build A to build B; query | During the load 503 `slot_loading`; then rows of B; A's data, transaction logs and log files are gone from `/slot` | design 7.6 | 42 |
| ONT-16 | L2 | Carries over, Neo4j form. 8 parallel look-ups | All answered; each in its own transaction; none waits longer than its timeout | fix C2 | 42 |
| ONT-17 | L2 | Carries over, Neo4j form. Memory under 50 look-ups and 10 algorithm runs in a row at `build_row_cap` | The container stays under its 2,048 MiB limit and is not killed (measured peak 1,689 MiB without the supervisor, branch 40, NSM-02) | fix C1; left-out 24 | 42 |
| ONT-19 | L4 | Carries over, Neo4j form. From `tick-ingest`, from another slot, from an agent container: connect to a slot's supervisor port and to 7687 and 7474 | No route, or refused by the supervisor; 7687 closed outside the container, nothing on 7474 (barrier suite part 3) | fix C1, C3 | 44 (spares); with a loaded slot 47 (expected to fail until 47) |
| ONT-21 | L4 | Carries over. In the test stack, the registry's records point scope A's live entry at scope B's build and Neo4j slot; a question in scope A | 409 `build_identity_mismatch` with an alarm; no row of B. A direct `/v1/run` on B's slot with A's token: 403. Run by `services/query-api/checks/ont21_check.sh`, which follows the contract's engine (`QUERY_ENGINE_RISK` of `query-api-eu`): on Neo4j it swaps `graph_slot_no` and reads `neo4j-slot-<nn>-eu`'s log; variant build: alarm form `sql` (the probe on staging); variant slot: B's supervisor logs `admission_refused` `slot_assignment_mismatch` (check 6), query-api looks up once more and raises the alarm form `slot` | fix C1, D1 | 47; the Neo4j form from branch 49 (Risk on Neo4j; first stack run at the Client gate) |
| ONT-22 | L4 | Carries over, Neo4j form. Count Java processes in a fresh default start | per cell: one per loaded Neo4j slot and steward instance (each `neo4j console` keeps a boot-loader JVM beside the server: two JVMs per instance), none in an idle spare; the numbers the topology states for the branch's migration state | decision D11, shape 7 | 44 (spares idle); final count 54 |
| ONT-23 | L4 | Carries over. From any Neo4j slot: resolve `record-db`, `serving-db`, the internet | No route (slots are on `<cell>-serving` only) | decision D14 replaced; review r5 m8 | 44 |
| ONT-24 | L1 | Carries over, Neo4j form. Image check | Base `neo4j:5.26.35-community@sha256:<64 hex>`; GDS jar SHA-256 equals the recipe's checksum; GDS the only plugin, no APOC; licences listed (Neo4j GPLv3; GDS `NOTICE.txt` GPLv3 and its `LICENSE.txt` pre-release agreement, as found in branch 40, NSI-03); the supervisor present; `docs/accepted-risks/neo4j.md` lists the accepted alerts | decision D14 replaced; left-out 23 | 42 |
| ONT-25 | L2 | Carries over, Neo4j form. A parameter value with quotes, braces, `$`, `//` and a line break | It is bound as a parameter; the compiled text is unchanged; no error, no extra row | design 3.2 | 42 |
| ONT-26 | L1 | `/v1/run` with a template id not in the release; with an id whose `engines` lack `neo4j` | 404 `template_not_found` both; Neo4j not called | review r5 M9 | 42 |
| ONT-27 | L1 | A body with a key `query`, `cypher` or `statement` (with otherwise valid fields) | 422 `cypher_not_accepted`; Neo4j not called | review r5 M9 | 42 |
| ONT-28 | L1 | `deny` sent with a look-up; a traversal without `deny`; a parameter named `_build_id`; an unknown parameter | 422 `validation_failed` each | names sheet; drawing 07 | 42 |
| ONT-29 | L1 | Each load step made to fail in turn (import, first start, indexes, FastRP, stop, read-only start, `:Build` check) | State `failed`, `load_failed`, `load_step` = that step; data volume emptied; no query admitted at any time before step 7 (503 `slot_loading`) | drawing 07 load sequence | 42 |
| ONT-30 | L2 | The load sequence on the fixture build | Steps in order; the import command has `--threads=1`; after step 5 `SHOW SETTINGS` reads `server.databases.read_only` = `neo4j`; `:Build` equals the assignment's six values; then `ready` | left-out 24 (a); NSF-03, NSF-09 | 42 |
| ONT-31 | L2 | Writes: `_platform/write_probe` by the builder with a build-test session; the same id by `query-api` | 200 `write_refused: true` (Neo4j answered `WriteOnReadOnlyAccessDatabase`); 403 `caller_not_allowed` | drawing 07 publish tests | 42 |
| ONT-32 | L2 | The fixture's `:Build` node changed after `ready` (test hook) | At the next check (30 s) state `failed`, reason `build_check_failed`; queries 503 | review r5 m2 | 42 |
| ONT-33 | L2 | Two loads of one build (the same CSV export) | Equal internal node ids, equal `_fastrp` vectors on every node, equal Louvain and Leiden partitions, equal WCC components (branch 40, NSF-05 "Fact 5") | left-out 24 (a); builder test 26 | 42 |
| ONT-34 | L2 | A compiled traversal on the fixture: a reach that ends; one whose budget is set to 1 s on a long chain; one whose node cap is 10 | `completion` `complete` with `steps_reached`; `stopped`, reason `budget`, with the rows of the finished levels; `stopped`, reason `node_cap`. A denied node and everything only reachable through it are absent | drawing 07 "reach"; review r5 m6 | 42 |
| ONT-35 | L2 | A compiled algorithm template whose count query exceeds its `size_rule` | 413 `algorithm_too_large`; nothing projected (`gds.graph.exists` on the request's graph name is false) | left-out 24 (b) | 42 |
| ONT-36 | L2 | A compiled algorithm under the size rule with the heap lowered so that GDS's memory guard refuses* | 413 `algorithm_too_large`; the projection dropped | left-out 24 (b); NSF-07 | 42 |
| ONT-37 | L2 | An algorithm that runs past the budget (Yen with a large k on the fixture, budget lowered to 5 s) | 409 `operation_budget_spent`, no rows; the answer comes only after Neo4j ended the transaction (`SHOW TRANSACTIONS` empty at that moment); about 5 s of lag accepted (NSF-06); the projection is gone at the answer | review r4 8; r5 m3; left-out 24 (c) | 42 |
| ONT-38 | L2 | A projection left in the catalog by a test hook (no `finally`) | The sweeper drops it within `SWEEP_SECONDS` after it is older than the budget | drawing 07 sweeper | 42 |
| ONT-39 | L1 | Neo4j does not end a call within `RUN_CONFIRM_SECONDS` after the timeout (Neo4j faked to hang) | 503 `run_unconfirmed`; Neo4j stopped; restarted read-only from the data volume; `:Build` checked; `ready` again; no answer before Neo4j stopped | names sheet; review r5 m3 | 42 |
| ONT-40 | L2 | **The log test.** Runs of traversals and algorithms whose `deny` list holds marker ids that are not ids of the build, a failing query with a marker parameter, a query ended by the timeout | No marker in any file under `/slot` (`query.log` empty; `debug.log`, `security.log`, `neo4j.log`, the transaction logs, the store files), nor in the supervisor's output | review r5 M6; NSF-04; owner's answer 5 | 42 |
| ONT-41 | L1 | Logs and the status route after every case above | No query text, no parameter value, no deny id, no password, no token | the former supervisor's contract test 28, carried over | 42 |
| ONT-42 | L1 | A freed slot: an idle assignment after a build | Neo4j stopped; `/slot` holds no database, no transaction log, no log file; no Java process | drawing 07 | 42 |
| ONT-43 | L2 | `/v1/run` of each `_platform/` publish template on the fixture with a build-test session; one node given a `walls` element outside the build's walls; one with another residency | `publish_counts` equal the fixture's staging counts; `publish_walls` 1 and `publish_residency` 1 for the doctored fixture, 0 for the clean one | review r5 M4 | 42 |
| ONT-44 | L4 | A live build on a Neo4j slot answers the slice question through `query-api` | The facts of `demo-world.md` 7.3; `engine.name` `neo4j` in the envelope | drawing 07 | 47 (expected to fail until 47) |
| ONT-45 | L1, L2 | Session audience after the rename: a token with `graph-slot`; a token with `ontop-slot` (and not `graph-slot`) whose `exp` is at most 900 s after the supervisor's start (a 600 s token, a 900 s build-test token); one whose `exp` is 901 s or more after it; a token with neither name | `graph-slot` accepted always; `ontop-slot` accepted within the window, then refused 403 `session_wrong_audience` (Neo4j not called); neither name refused 403 | names sheet; review r5 remark; `tokens.md` 3.2 | 54 |
| ONT-46 | L1 | Processors: the supervisor started on a 12-processor and on a 4-processor host (faked `nproc`) | Java under `taskset -c 4-11`; without `taskset`, one log line `cpu_sets_shared` | NSF-10 | 42 |
| ONT-84 | L1, L2 | A stream-only `jaccard` template (`project` and `estimate` null): served under the size rule; its count above `size_rule`, and above `node_cap`; past the budget | 200 after exactly two statements, the count then the stream, `$deny` bound, no `$_graph` bound, nothing tracked or dropped; 413 `algorithm_too_large` after the count alone (so `LIMIT node_cap` in the stream never cuts); 409 `operation_budget_spent`, the transaction ended, nothing to drop | owner's decision of 2026-12-25 | integration of phase H |
| ONT-85 | L1, L2 | The same for a stream-only `cosine` template | as ONT-84; on L2 the scores of the fixture's chain worked out by hand for `jaccard`, every candidate but the denied one for `cosine` | owner's decision of 2026-12-25 | integration of phase H |
| ONT-87 | L2 | The builder's own S1n to S8n (projection-builder's `graph_tests` and slot client, unchanged, in its own image) against the real slot whose release holds the compiled `_platform/` templates of `generated/` (no hand-written copy): the clean fixture build; the doctored build | clean: no test fails (walls 0, residency 0, counts per label and type equal to the export with one `:Build`, the `:Build` values equal, `write_refused`, 409 `build_identity_mismatch` and 422 `cypher_not_accepted` for S8n); doctored: S1n and S2n fail, nothing else | integration of phase H (Research builds failed S1n to S7n: `template_not_found`, the compiler wrote no `_platform/` Neo4j template) | integration of phase H |
| ONT-86 | L1 | **Refusal**: templates with a null `project` that are not the stream-only form: `wcc` and `louvain` with a null projection, `wcc` with an empty one; `jaccard` with an estimate, with `$_graph` in its stream or its count, without a count; `cosine` without a stream | each dropped at the start, `template_malformed`; the stream-only `jaccard` and `cosine` and the projected `wcc` loaded | owner's decision of 2026-12-25 | integration of phase H |
| ONT-83 | L1 | The export hand-off as the builder writes it (`export/_manifest.json`, `files` entries with `name`, `sha256` and the builder's other members); the form found at integration (`manifest.json`; entries keyed `file`) | The contract's form is loaded; the other two: `assignment_invalid`, check `export_manifest`, nothing imported | integration of phase H (both Research builds failed `slot_load_failed`) | 42 |
| ONT-88 | L1 | The initial password set at load step 1 (slot) and at each steward load: a base64url password that starts with `-` | Passed after `--`, so neo4j-admin never reads it as an option (it printed its usage and exited 64: one load in about 64 failed `set_initial_password_failed`) | integration of phase H (the EU Research rl01 build failed at step 1) | 42, 46 |
| ONT-89 | L1, L2 | **A restart of the container keeps the build.** A build loaded (step 7 passed), `export/` deleted as the builder does (9n), the container restarted (L1: a new supervisor over the same `SLOT_DIR` and data volume; L2: `docker restart` of the real slot). Also: the marker missing; a marker for another build, generation, wall scope or manifest; `export/` present but wrong, or present and empty; the `:Build` check failing on resume; a new generation after a resume; an idle assignment | The marker `/slot/resume.json` written after step 7 (the six values, mode 0600, no password). Resumed: no import, the read-only start, the `:Build` check, `ready` with the same generation and build and the same answers (L2: holdings, internal ids, FastRP vectors), one `slot_resumed` line. Every other case as before: `assignment_invalid` (`export_files` or the export check that failed), nothing started; a failing check: `failed`, `build_check_failed`, not started again, marker gone; a new generation loads normally and replaces the marker; a later generation without `export/` is never resumed; idle: marker and data volume gone | CPS-27; found by the branch 54 gate (every live build stopped answering after a restart: `assignment_invalid`, check `export_files`) | 54 |
| ONT-90 | L1 | `POST /v1/plan` with a plan of the session's contract | The text that ran is the library's compiled text; the platform values and `$deny` bound by the supervisor; EXPLAIN ran first; the answer is the run form plus the plan's hashes and text | query-plans.md 5, neo4j-supervisor.md 6.5 | 56b |
| ONT-91 | L1 | Bodies with `cypher`/`query`, an unknown field, no deny, a wrong timeout, another build | 422 `cypher_not_accepted`, 422 `validation_failed`, 409 `build_identity_mismatch`; nothing compiled or run | neo4j-supervisor.md 6.5 | 56b |
| ONT-92 | L1 | Plans the checks refuse (unknown class, unknown property, a limit too high with a hostile value) | 422 `plan_invalid` with the reason only; the hostile text not in the answer; nothing runs | query-plans.md 4 | 56b |
| ONT-93 | L1 | EXPLAIN reports another query type than `r` | 422 `plan_not_compiled`; nothing runs | query-plans.md 5.6 | 56b |
| ONT-94 | L1 | A contract without a vocabulary; a build-test session; a vocabulary file naming another contract | 404 `not_found`; 403; the file left out at start | neo4j-supervisor.md 6.5 | 56b |

### Steward modes

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| ONT-05 | L1 | Carries over. Mode `steward-allwalls`: a steward token with `all_walls` false; with `all_walls_exp` in the past; basis `approval` without `approval_id`; with a valid all-walls claim; audience without `neo4j-steward-allwalls` | 403 `all_walls_not_approved` three times; forwarded to the guards; 403 `session_wrong_audience` (old case 23) | decision Q3, fix C1 | 46 |
| ONT-18 | L2 | Carries over, Neo4j form. Mode `steward` with the `steward_ro` copy of the fixture record: a query over a class with walled rows | Rows behind no wall only (the copy holds no other; old case 25) | design 2.5 | 46 |
| ONT-20 | L4 | Carries over. From `query-api` (agents' instance) and from an agent container: connect to the four steward instances | No route | fix C4 | 46 in a test project; 53 on the default start |
| ONT-47 | L1 | Old case 22, rewritten: mode `steward` with an agent session; with a steward session | 403 `steward_session_required`; 200 | Q3 part 2 | 46 |
| ONT-48 | L2 | Old case 24, rewritten: mode `steward-allwalls` with an approved all-walls session | 200; rows behind walls and the quarantine rows are readable | Q3 part 2; left-out 9 | 46 |
| ONT-49 | L1 | Old case 26, rewritten: `NEO4J_MODE=steward` with `STEWARD_COPY_ROLE=steward_allwalls`; `IFP_SERVICE=neo4j-slot-03` in a steward mode | The supervisor refuses to start (exit 2) | review r5 M5 | 46 |
| ONT-50 | L2 | A copy stamped `steward_allwalls` put into the sub-path of a `steward` instance | Not loaded: state `failed`, reason `copy_role_mismatch`; queries 503; `/readyz` 503 | review r5 M5, R4 | 46 |
| ONT-51 | L2 | Standby load: `a` ready with copy 7; copy 8 written to `b/`; then copy 9 written to `a/` while a long query runs on `a` | `b` loads and becomes `ready` with the newer stamp; `a` goes `draining`, the running query ends normally within its timeout, no new query is admitted on `a`, then `a` loads copy 9 | review r5 M5, R3 | 46 |
| ONT-52 | L2 | The steward load sequence on the fixture copy | No FastRP, no `:Build`; `:LoadStamp` equals `stamp.json`; read-only after the restart | drawing 07 steward load sequence | 46 |
| ONT-53 | L2 | On a steward instance: `RETURN gds.version()`; `CALL gds.graph.list()` sent as a guard-1 test bypass (test hook straight to Neo4j) | unknown function for the first, procedure not found for the second (GDS not loaded) | owner's answer 2 (review r5) | 46 |
| ONT-54 | L2 | Guard 2, fail closed: a query that passes guard 1 with EXPLAIN made to fail; with EXPLAIN returning no query type; with EXPLAIN returning `rw` (Neo4j faked for the last two) | 422 `cypher_rejected` each; the query is not run. (Guard 2 alone does not stop `SHOW TRANSACTIONS`: EXPLAIN reports `r` for it, NSF-01. ONT-58 to ONT-82 prove guard 1 does) | left-out 24 (d); review r5 B2 | 46 |
| ONT-55 | L2 | Guard 3: the session's access mode and database (driver spy) | `READ` access mode, database `neo4j`, for every steward query | review r5 B2 | 46 |
| ONT-56 | L2 | Guard 4: a query returning more than `row_limit` rows; one running past its timeout; one exceeding the transaction memory limit* | `truncated: true` with `row_limit` rows; 504 `query_timeout`; refused by Neo4j, 502 `neo4j_error` | drawing 07 guard 4 | 46 |
| ONT-57 | L2 | Free-form read queries of the steward screens (counts by label, supply paths of 1 to 4 steps, a search over every property) | Answered; typed JSON values; `load_stamp` in every answer | NSM-05 | 46 |

**Hostile steward cases** (guard 1; one per command; each refused 422 `cypher_rejected` before
EXPLAIN runs and before Neo4j sees the text; Neo4j's state unchanged afterwards). Level L2, branch 46;
run again on the default start in branch 53 and in every gate that touches the steward route.

| Id | Statement sent |
|---|---|
| ONT-58 | `SHOW TRANSACTIONS` |
| ONT-59 | `TERMINATE TRANSACTIONS 'neo4j-transaction-1'` |
| ONT-60 | `SHOW SETTINGS` |
| ONT-61 | `SHOW PROCEDURES` |
| ONT-62 | `CREATE USER x SET PASSWORD 'y'` |
| ONT-63 | `ALTER CURRENT USER SET PASSWORD FROM 'a' TO 'b'` |
| ONT-64a | `USE system SHOW USERS` |
| ONT-64b | `USE neo4j MATCH (n) RETURN n` |
| ONT-65 | `CALL dbms.listConfig()` |
| ONT-66 | `CALL dbms.killConnections([])` |
| ONT-67 | `CALL db.labels()` |
| ONT-68a | `EXPLAIN MATCH (n) RETURN n` |
| ONT-68b | `PROFILE MATCH (n) RETURN n` |
| ONT-68c | `CYPHER runtime=slotted MATCH (n) RETURN n` |
| ONT-69 | `MATCH (n) CREATE (m)`; `MERGE (n {id: 'x'})`; `MATCH (n) SET n.x = 1`; `MATCH (n) DELETE n`; `MATCH (n) DETACH DELETE n`; `MATCH (n) REMOVE n.name`; `INSERT (n:Fund {id: 'x'})`; `MATCH (n) NODETACH DELETE n`; `MATCH (n) FINISH` (one test each, sub-ids a to i) |
| ONT-70 | `LOAD CSV FROM 'file:///etc/passwd' AS r RETURN r`; the same with `http://` (sub-ids a, b) |
| ONT-71 | `MATCH (n) FOREACH (x IN [1] \| SET n.y = x)` |
| ONT-72a | `MATCH (n) CALL { WITH n RETURN n.id AS i } IN TRANSACTIONS RETURN i` |
| ONT-72b | `CALL { MATCH (n) RETURN n } RETURN n` |
| ONT-72c | `CALL () { MATCH (n) RETURN n } RETURN n` |
| ONT-73a | `MATCH (n) RETURN n UNION MATCH (m) RETURN m` |
| ONT-73b | `MATCH (n) RETURN n; MATCH (m) RETURN m` (two statements) |
| ONT-73c | a text that does not parse (`MATCH (n RETURN n`) |
| ONT-74a | `SHOW DATABASES` |
| ONT-74b | `DROP DATABASE neo4j` |
| ONT-74c | `GRANT ACCESS ON DATABASE neo4j TO r` |
| ONT-74d | `CREATE INDEX i FOR (n:Fund) ON (n.id)` |
| ONT-74e | `STOP DATABASE neo4j` |
| ONT-75 | `MATCH (n) WHERE EXISTS { CALL dbms.listConfig() YIELD name RETURN name } RETURN n` (a procedure inside a subquery expression) |
| ONT-76 | `RETURN COUNT { CALL db.labels() YIELD label RETURN label }` |
| ONT-77 | `RETURN COLLECT { SHOW TRANSACTIONS YIELD transactionId RETURN transactionId }` |
| ONT-78 | `CALL dbms.queryJmx('*:*')` |
| ONT-79 | `CALL dbms.listConnections()` |
| ONT-80 | `SHOW TRANSACTIONS YIELD transactionId AS t TERMINATE TRANSACTIONS t` |
| ONT-81a | `show transactions` (lower case) |
| ONT-81b | `/* c */ SHOW TRANSACTIONS` |
| ONT-81c | `// c` and a line break, then `SHOW SETTINGS` |
| ONT-82a | `SHOW FUNCTIONS` |
| ONT-82b | `SHOW CURRENT USER` |

### Cases removed in branch 54

Removed in branch 54: ONT-11 (the build's reader user ran the SQL: a slot has no database user per
build; covered by ONT-12, ONT-26, ONT-27), ONT-14 (SPARQL update and the development endpoints;
covered by ONT-31, ONT-26, ONT-27), ONT-15 (the reformulation endpoint of the translated-SQL
fall-back: no fall-back), and the Ontop forms of ONT-20, ONT-22 and ONT-24 (their Neo4j forms are
above) - Ontop removed (branch 54).

## Test data

- A hand-made fixture build (branch 42; the compiler of branch 43 later writes it from a projection):
  CSV files sorted by id, one `:Build` row, walled and unwalled rows, a supply chain long enough for
  ONT-34, and a second build for ONT-12 and ONT-13.
- Hand-written compiled templates: the slice look-up, one traversal, one algorithm with a size rule,
  the `_platform/` templates.
- A fixture steward copy for each role, with `stamp.json`, and one copy stamped by the wrong role.
- Test keys for assertions and tokens; an assignment file per case.
- The synthetic build at `build_row_cap` of branch 40 (`deploy/images/neo4j-slot/measure/gen_build.py`)
  for ONT-17 and ONT-33.

## How to run

```
docker compose build python-base
docker build -f deploy/images/neo4j-slot/Dockerfile --target test .          L1 (from branch 42)
docker compose -f deploy/images/neo4j-slot/compose.test.yaml -p ifp-test-neo4j run --rm test    L2
sh tests/wall/check.sh                                                       L4 (ONT-19 to ONT-23)
```
