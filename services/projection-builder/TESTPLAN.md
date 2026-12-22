# Test plan: projection-builder

Full plans: `docs/test-plans/projection-builder.md` (BLD), `docs/test-plans/db-serving.md` (DBS);
the contract's own cases: `docs/contracts/api/projection-builder.md`, section 15.

Levels and where they run:

- **L1** `docker build -f services/projection-builder/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .`
  (`tests/`: no database, no network; the worker against stand-ins of every callee).
- **L2/L3** `services/projection-builder/checks/l2.sh` (`l2/tests/`, project `ifp-t16`): the real
  record, serving and platform databases, the real ingest, catalog, registry, session service,
  policy engine and ten Ontop slots; stand-ins for audit-service and the embedding server.

| Case | Level | Test | State |
|---|---|---|---|
| BLD-01 build Risk {M-EU-001}: rows behind no wall and M-EU-001 only; counts equal independent counts | L2 | `l2/tests/test_l2.py::test_bld_01_...` | pass |
| BLD-02 no marker of M-EU-002 or RL-EU-01 in tables or chunk text | L2, L3 | `test_l2.py::test_bld_02_...`, `test_l3.py::test_slice_bld_02_...` | pass |
| BLD-03 the builder's own filter removed: row-level security still holds | L2 | `test_l2.py::test_bld_03_...` (hook `scope_filter=False` of `app.store.select`) | pass |
| BLD-04 a wrong scope copied out-of-scope rows: S1/S2 as build_verifier fail | L2 | `test_l2.py::test_bld_04_...` (hook `declared_walls`) | pass |
| BLD-05 a row behind M-EU-001 and M-EU-002 only in a scope holding both | L2 | `test_l2.py::test_bld_05_...` (fixture row written last) | pass |
| BLD-06 a derived edge inherits the strictest wall | L1, L2 | `tests/test_analysis.py::test_bld_06_...`; L2: every derived row within scope (BLD-01) | pass |
| BLD-07 restated figure: 4.0 then 4.2 | L2 | `test_l2.py::test_bld_07_...` | pass |
| BLD-08 reader: own schema only, no write, no DDL | L2 | `test_l2.py::test_bld_08_dbs_06_07_...` | pass |
| BLD-09 builder cannot change a locked build | L2 | `test_l2.py::test_bld_09_dbs_08_...` | pass |
| BLD-10 manifest fields, identity row, random id | L2, L3 | `test_l2.py::test_bld_10_dbs_12_...`, `test_l3.py::test_bld_15_...` | pass |
| BLD-11 synthetic stamp: all synthetic, then one not | L1, L2 | `tests/test_plans_manifest_main.py::test_bld_11_...`, `test_l2.py::test_bld_11_...` | pass |
| BLD-12 two agents over the same rows: different chunks, one model | L1, L2 | `tests/test_analysis.py::test_bld_12_...`, `test_l2.py::test_bld_12_...` | pass |
| BLD-13 chain depth honoured; over the row cap refused | L1, L2 | `tests/test_analysis.py::test_bld_13_...`, `test_l2.py::test_bld_13_...`, `tests/test_worker.py::test_case_14_row_cap` | pass |
| BLD-14 a spec with SQL or a broken shape refused before any read | L1 | `tests/test_plans_manifest_main.py::test_bld_14_*` (18 variants, and the start stops) | pass |
| BLD-15 publish to a slot: file whole, slot healthy, tests through the supervisor with a build-scoped session | L3 | `test_l3.py::test_slice_...`, `test_bld_15_...`; files: `tests/test_plans_manifest_main.py::test_case_21_...` | pass |
| BLD-16 one publish test fails: no switch, old build live, failure audited | L3 | `test_l3.py::test_bld_16_...` (image `builder-wrongtest`) | pass |
| BLD-17 rebuild a live scope: answered throughout; old slot freed; old tables kept as previous | L3 | `test_l3.py::test_bld_17_...`, `test_case_22_...` | pass |
| BLD-18 requested build for an earlier time pair | L3 | `test_l3.py::test_bld_18_...` | expected to fail until branch 27 (`xfail`, not strict) |
| BLD-19 requested build when no slot is free | L3 | `test_l3.py::test_bld_19_...` | expected to fail until branch 27 (`xfail`, not strict) |
| BLD-20 audit fails, opa says no: no build | L1 | `tests/test_worker.py::test_bld_20_*` | pass |
| BLD-21 extraction flag on: the local route; shipped: skipped | L1 | `tests/test_worker.py::test_bld_21_*` | pass |
| BLD-22 withheld count = selected without wall filter minus selected | L2 | `test_l2.py::test_bld_22_...` | pass |
| BLD-23 stopped in the middle of a build: dropped, claimed again, nothing half made live | L1, L3 | `tests/test_worker.py::test_case_24_...`, `checks/l2.sh` step 9 + `test_l3.py::test_bld_23_...` | pass |
| BLD-24 no route to an agent, the portal, the internet | L4 | not this branch (network suite, branch 35) | - |
| BLD-25 ranking and communities by hand | L1 | `tests/test_analysis.py::test_bld_25_*` | pass |
| DBS-01 serving roles only | L2 | `test_l2.py::test_dbs_01_...` | pass |
| DBS-02 restart: scripts not again, builds intact | L2 | `checks/l2.sh` step 4 + `test_dbs_02_...` | pass |
| DBS-03 health check | L2 | `checks/l2.sh` step 0 | pass |
| DBS-04 superuser and build_owner cannot sign in over the network | L2 | `test_dbs_04_...` (`deploy/db/serving/03_superuser_local_only.sql`) | pass |
| DBS-05 200 connections, 256 MB shared memory, pgvector | L2 | step 0 and `test_dbs_05_...` | pass |
| DBS-06 to DBS-13, DBS-15 | L2 | `test_l2.py::test_dbs_*`, `test_bld_08_dbs_06_07_...`, `test_bld_09_dbs_08_...` | pass |
| DBS-14 47 connections of a full cell | L2 | `test_l2.py::test_dbs_14_...` | pass |
| DBS-16 no route from tick-ingest, portal, agents | L4 | not this branch (branch 35) | - |
| DBS-17 every reader refused on every other build | L4 | `test_l3.py::test_dbs_17_...` | expected to fail until branch 35 (`xfail`, not strict; runs on the L3 project) |
| DBS-18 no marker outside any build's scope | L4 | `test_l3.py::test_dbs_18_...` | expected to fail until branch 35 (`xfail`, not strict) |
| contract case 5 `ifp.walls` not set: no row | L2 | `test_l2.py::test_case_5_...` | pass |
| contract case 7 no US row in an EU build | L2 | `test_l2.py::test_case_7_...` | pass |
| contract cases 11, 12, 14, 15, 18, 19, 19a, 20, 21, 22, 24, 25, 28, 29, 40 | L1 (+L3 for 22, 25, 40) | `tests/test_worker.py`, `checks/l2.sh` steps 7, 10 | pass |
| contract cases 26 (determinism), 36 to 39 (chunks), 37 (attribute weight), 31 | L1 | `tests/test_analysis.py`, `tests/test_plans_manifest_main.py` | pass |
| services start in any order: registry stopped, catalog 503 | L3 | `checks/l2.sh` step 5 and 6 | pass |
| slice check of branch 16 | L3 | `checks/l2.sh` step 6, `test_l3.py::test_slice_*` | pass |
