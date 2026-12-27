# Steward mode of the Neo4j supervisor - test plan (branch 46)

The cases are those of `docs/test-plans/neo4j-supervisor.md` (steward modes and the hostile steward
cases, ONT-05, ONT-18, ONT-47 to ONT-82). This file says where each is tested and what ran.

| Level | How | Where |
|---|---|---|
| L1 | `docker build -f services/neo4j-supervisor/steward/l2/Dockerfile --target test .` (unittest, no Java; then the image check: no plugin, no GDS or APOC jar, the query log off) | `tests/` |
| L2 | `sh services/neo4j-supervisor/steward/l2/run.sh` (throw-away project `ifp-t46`: a record database with the generated migrations, the loaders in-process, one Neo4j steward instance at a time) | `l2/tests/test_l2.py` |

| Case | L1 | L2 |
|---|---|---|
| ONT-05 all-walls approval (`steward-allwalls`) | `test_app.AllWalls` | `test_ont05_without_an_approved_all_walls_session` |
| ONT-18 the `steward_ro` copy: rows behind no wall only | - | `test_ont18_rows_behind_no_wall_only` |
| ONT-47 agent session refused, steward session served | `test_app.Admission.test_ont47_check8_a_steward_session` | - |
| ONT-48 approved all-walls session reads walled and quarantine rows | - | `test_ont48_...` |
| ONT-49 mode, role and identity go together (exit 2) | `test_instance.SettingsPairs` | - |
| ONT-50 a copy stamped by the other role: `failed`, `copy_role_mismatch`, 503, `/readyz` 503 | `test_instance...test_ont50_...` | `test_ont50_...` |
| ONT-51 standby load and drain | `test_instance.Drain` (drain, no new query while draining) | `test_ont51_...` (one instance: a newer copy is loaded after the failure; the two-instance switch-over is L3, below) |
| ONT-52 the steward load sequence (no FastRP, no `:Build`, `:LoadStamp` = `stamp.json`, read-only) | `test_instance.LoadSequence` | `test_ont52_...` |
| ONT-53 GDS not loaded | conf test (`Conf`) | `test_ont53_ont54_...` (`gds.version()` refused: unknown function at EXPLAIN). The `CALL gds.graph.list()` half needs a test hook straight to Neo4j; guard 1 refuses every `CALL` first |
| ONT-54 guard 2 fails closed (EXPLAIN error, no type, `rw`) | `test_app.Guards.test_ont54_*` (faked driver) | `test_ont53_ont54_...` (EXPLAIN error on a real server) |
| ONT-55 guard 3: READ access mode, database `neo4j` | `test_app...test_ont55_*` (driver spy) | - |
| ONT-56 guard 4: row limit, timeout, transaction memory* | `test_app...test_ont56_*` | `test_ont56_the_limits` |
| ONT-57 free-form reads, typed values, `load_stamp` | `test_app...test_ont57_*`, `Values` | `test_ont57_...` |
| ONT-58 to ONT-82 hostile statements, one test each, refused before EXPLAIN | `test_clauses.PlanCases` (every case), `test_app...test_ont58_to_82_*` (through the route: no text reaches the driver) | `test_ont58_to_ont82_...` (every case on a real server; node count and state unchanged) |
| the driver asks for no server notifications (the stamp check names labels a copy may not hold; found by the branch 54 gate, JWL-08) | `test_instance.DriverTest` | the gate's welcome check (JWL-08) |
| the log test (no query text or marker in any file of the instance) | `test_app...test_the_text_is_never_logged` | `run.sh`: `grep -r` over `/slot` and `/tmp` after marker queries |

Guard 1 has more L1 cases than the plan lists (`test_clauses`): comment and Unicode tricks, refused
words inside strings and quoted names accepted, property keys named like refused words, the shared
parser adapter (both halves must pass; an unknown interface refuses everything).

**Expected to fail until integration/phase-h**: guard 1 with the compiler's shared parser
(`ifp_common.cypher`, branch 43; the adapter is tested with a stand-in module); the steward package
inside `ifp/neo4j-slot` (branch 42's image; `README.md` says the two lines); session tokens that
carry `neo4j-steward` (session-service).

**L3, in a test project with the profile `steward-neo4j`** (integration): both instances of each
copy, `steward-query` moving to the newer stamp, OVS cases, W18, WEB-20
and WEB-21 (STL-11 to STL-13).

## Results (branch 46, 2026-12-25)

- L1: 67 tests, OK (image test stage).
- L2 (`ifp-t46`): all ok - setup; loader 4 passed (STL-07, STL-08, STL-09, jobs 41); instance 7
  passed (ONT-52, ONT-18, ONT-57, ONT-58 to ONT-82, ONT-53/54, ONT-56); the log test ok (no marker
  in any file of the instance); role 1 passed (ONT-50); reload 1 passed (ONT-51); allwalls 2
  passed (ONT-48, ONT-05).
- Measured on the way (one fixture copy of 6 issuers): the steward load sequence 85 to 89 s (two
  JVM starts and the import; branch 40 measured 44 s for the whole demo record), the all-walls
  instance at rest after its load 986 MiB of its 1,152 MiB limit (86 %).
