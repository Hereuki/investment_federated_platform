# Test plan: projection-builder

Full plans: `docs/test-plans/projection-builder.md` (BLD), `docs/test-plans/db-serving.md` (DBS);
the contract's own cases: `docs/contracts/api/projection-builder.md`, section 15.

Levels and where they run:

- **L1** `docker build -f services/projection-builder/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .`
  (`tests/`: no database, no network; the worker against stand-ins of every callee).
- **L2/L3** `services/projection-builder/checks/l2.sh` (`l2/tests/`, project `ifp-t16`): the real
  record, serving and platform databases, the real ingest, catalog, registry, session service,
  policy engine and ten Neo4j slots (converted in branch 54; not run since); stand-ins for audit-service and the embedding server.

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
| BLD-18 requested build for an earlier time pair | L1 | `tests/test_requested_builds.py::test_bld_18_...` (structural tests only: S1 to S6 and S1n to S8n; reserve after the lock; `build.published` with the mode and the left-out sources; the policy input of a requested claim), `test_e4_*` (below) | pass |
| BLD-18 | L3 | `test_l3.py::test_bld_18_requested_build_for_an_earlier_time_pair` (client x eu-m001, as-of and known-at 2026-06-30: a spare slot, `sources_left_out` `["internal.engagements"]` in the manifest, on the registry row and in `build.published`, structural only, `expires_at` = `live_at` + 24 h; expired: retired with reason `expired`, schema, role and credential file gone, two idle slots) | pass (integration of phase D) |
| BLD-19 requested build when no slot is free | L1 | `test_bld_19_the_policy_refuses_a_requested_build_and_nothing_is_made` (`no_free_slot`, `queue_cap_reached`, `time_pair_not_allowed`: refused with the code, `build.failed` refused, nothing created), `test_bld_19_no_slot_at_reserve_time_fails_the_requested_build_and_drops_it` | pass |
| BLD-19 | L3 | `test_l3.py::test_bld_19_requested_build_when_no_slot_is_free` (one requested build live, one slot idle: a second request 503 `no_free_slot`, no row; the live one answers `fund_holding_weight` through its slot with the P1 figure of what was known then; expired again) | pass (integration of phase D) |
| fix E4, the cut-off rule | L1 | `test_e4_a_requested_build_sees_rows_known_by_the_requested_known_at_and_records_its_start` (`known_at` = the requested one, `cutoff` = the build's start, the source without an availability date not read and named in `sources_left_out`, `data_cutoff` the start), `test_e4_a_standing_build_is_cut_at_its_start_and_reads_every_source`, `test_e4_every_read_is_bounded_by_the_requested_known_at_and_never_by_the_cutoff` (the three statements of step 1), `test_e4_the_selection_passes_the_requested_known_at_and_the_start_to_every_statement` (and to `ctl.count_outside_scope`) | pass |
| contract cases 23, 32 (expiry) | L1 | `test_case_23_an_expired_requested_build_is_emptied_dropped_and_retired`, `test_case_32_expire_ends_a_requested_build_and_its_slot_is_idle_when_the_command_returns`, `test_case_32_expire_of_a_build_that_is_not_a_live_requested_build_is_exit_code_1` | pass |
| BLD-20 audit fails, opa says no: no build | L1 | `tests/test_worker.py::test_bld_20_*` | pass |
| BLD-21 extraction flag on: the local route; shipped: skipped | L1 | `tests/test_worker.py::test_bld_21_*` | pass |
| BLD-22 withheld count = selected without wall filter minus selected | L2 | `test_l2.py::test_bld_22_...` | pass |
| BLD-23 stopped in the middle of a build: dropped, claimed again, nothing half made live | L1, L3 | `tests/test_worker.py::test_case_24_...`, `checks/l2.sh` step 9 + `test_l3.py::test_bld_23_...` | pass |
| BLD-24 no route to an agent, the portal, the internet | L4 | `tests/wall/check.sh` part 2 (cases "BLD-24", both cells) | passes (branch 35) |
| BLD-25 ranking and communities by hand | L1 | `tests/test_analysis.py::test_bld_25_*` | pass |
| DBS-01 serving roles only | L2 | `test_l2.py::test_dbs_01_...` | pass |
| DBS-02 restart: scripts not again, builds intact | L2 | `checks/l2.sh` step 4 + `test_dbs_02_...` | pass |
| DBS-03 health check | L2 | `checks/l2.sh` step 0 | pass |
| DBS-04 superuser and build_owner cannot sign in over the network | L2 | `test_dbs_04_...` (`deploy/db/serving/03_superuser_local_only.sql`) | pass |
| DBS-05 200 connections, 256 MB shared memory, pgvector | L2 | step 0 and `test_dbs_05_...` | pass |
| DBS-06 to DBS-13, DBS-15 | L2 | `test_l2.py::test_dbs_*`, `test_bld_08_dbs_06_07_...`, `test_bld_09_dbs_08_...` | pass |
| DBS-14 47 connections of a full cell | L2 | `test_l2.py::test_dbs_14_...` | pass |
| DBS-16 no route from tick-ingest, portal, agents | L4 | `tests/wall/check.sh` part 2 (cases "DBS-16", both cells) | passes (branch 35) |
| DBS-17 every reader refused on every other build | L4 | `tests/wall/check.sh` part 4 (each live build's own reader, both cells); L3 form `test_l3.py::test_dbs_17_...` | passes on the running platform (branch 35); the L3 form stays a non-strict xfail |
| DBS-18 no marker outside any build's scope | L4 | `tests/wall/check.sh` part 4 (every build schema as `build_verifier`, both cells); L3 form `test_l3.py::test_dbs_18_...` | passes on the running platform (branch 35); the L3 form stays a non-strict xfail |
| contract case 5 `ifp.walls` not set: no row | L2 | `test_l2.py::test_case_5_...` | pass |
| contract case 7 no US row in an EU build | L2 | `test_l2.py::test_case_7_...` | pass |
| contract cases 11, 12, 14, 15, 18, 19, 19a, 20, 21, 22, 24, 25, 28, 29, 40 | L1 (+L3 for 22, 25, 40) | `tests/test_worker.py`, `checks/l2.sh` steps 7, 10 | pass |
| contract cases 26 (determinism), 36 to 39 (chunks), 37 (attribute weight), 31 | L1 | `tests/test_analysis.py`, `tests/test_plans_manifest_main.py` | pass |
| services start in any order: registry stopped, catalog 503 | L3 | `checks/l2.sh` step 5 and 6 | pass |
| slice check of branch 16 | L3 | `checks/l2.sh` step 6, `test_l3.py::test_slice_*` | pass |

## Branch 27 (builds on request)

The builder's side of builds on request was built in branch 16 (requested claims, the sources
left out, structural tests only, the retiring of expired builds, the command `expire`); branch
27 changes no code here and adds the cases above. L1 (`--target test`): 101 passed. L3
(`checks/l2.sh`, step 6: BLD-18, BLD-19): pass (integration of phase D; the expected-failure mark is gone). The full path through the
query API and ask-service: `services/query-api/checks/l2.sh` step 7b,
`services/ask-service/checks/build_on_request_check.sh` (integration).

## Branch 44 (drawing 07: publish to a Neo4j slot)

Cases of `docs/test-plans/projection-builder.md`, BLD-26 to BLD-42, and contract cases 41 to 58 of
`api/projection-builder.md`. The supervisor of the Neo4j slot is branch 42 (written in parallel): at
L1 it is the stand-in `FakeGraphSlots` of `tests/test_neo4j_publish.py`, answering as
`api/neo4j-supervisor.md` says (status route, `POST /v1/run`, the `_platform/` templates). Until
branch 43 writes `generated/builder/<projection>.export.json`, the export plan is derived from the
build plan (`app/graph.py`, `derive_export_plan`); a numeric column without a scale is then written as
exact text and listed in the export manifest (`unscaled`).

| Case | Level | Test | Status |
|---|---|---|---|
| BLD-26 export as `r_<hex>`, sorted, typed, no `d_`/`score`/`reach_`/`chunk`/`tick_slice`, same bytes twice; the manifest `export/_manifest.json` in the supervisor's form (entries `name` and `sha256`, exactly the CSV files, its SHA-256 the assignment's; the stand-in checks the same on load) | L1 (files); L2 with a fixture build | `test_bld_26_*` | L1 pass; L2 expected to fail until integration/phase-h |
| BLD-27 `decimal_out_of_range`, nothing left in `export/` | L1 | `test_bld_27_*` | pass |
| BLD-28 S1n, BLD-29 S2n, BLD-30 S3n/S4n, BLD-31 S5n to S8n | L1 (stand-in); L2 on a real slot; L3 | `test_bld_28_to_31_*`, `test_bld_31_*`; L2: ONT-87 of the slot L2 (`deploy/images/neo4j-slot/l2/builder_publish.py` runs this image's `graph_tests` against a real slot with the compiled `_platform/` templates) | L1 pass; L2 pass (fixture build A: none failed; doctored B: S1n and S2n); L3 on the stack |
| BLD-32 a platform test build published to a Neo4j spare | L1 (stand-in); L3 | `test_bld_32_*` | L1 pass; L3 expected to fail until integration/phase-h |
| BLD-33 the load fails: `slot_load_failed`; never ends: `slot_not_ready`; `export/` deleted | L1; L3 | `test_bld_33_*` | L1 pass; L3 expected to fail until integration/phase-h |
| BLD-34 the builder and restrictions; the record is the build's own ids | L1; L2 | `test_bld_34_*` | L1 pass |
| BLD-35 determinism on two slots (FastRP, partitions) | L3 | the builder's half (same bytes) in `test_bld_26_the_same_build_exported_twice_*` | L3 expected to fail until integration/phase-h |
| BLD-38 rollback onto a Neo4j slot (export again) | L3 | - | expected to fail until integration/phase-h |
| BLD-39 a freed Neo4j slot (switch, retire): released, idle file | L1; L3 (data volume emptied: the supervisor) | `test_bld_39_*` | L1 pass |
| BLD-40 question tests on a Neo4j slot | L1; L2 (slot L2, ONT-87 runner); L3 | L1 `tests/test_worker.py::test_bld_40_*` (the cell's algorithm lock around an algorithm question: taken before the call and ended after the confirmed end; a busy lock waited for, then taken; busy beyond 40 s: `Unavailable("algorithm_lock")`, so `dependency_unavailable`; no answer or an unconfirmed 200: kept until the slot limits; look-ups and traversals take none; every question asked, look-ups without `deny`; a refusal 404/413/409/504/502/403 fails; a slot that stops answering: `dependency_unavailable`; a marker in the raw answer; traversals and algorithms with `deny` [] and the graph budget; the rows cut to the template's `result.limit` before they are judged, as the query API cuts them: found by the branch 54 gate, `research-q22` read limit + 1 rows on the demo data), `test_case_11_*` (a wrong answer: `publish_test_failed`, its id in `question_tests_failed`, no value), `test_case_40_*` (no expected value in the logs), `test_manifest_of_the_happy_path` (`passed` = 6 + 8 + the questions), `test_requested_build_*` (none for an earlier date), `test_neo4j_publish.py::test_bld_32_*`; L2 `deploy/images/neo4j-slot/l2/builder_publish.py` (the fixture's own test form: holdings with decimals, a traversal, an algorithm, one wrong question) | written in branch 54; not run yet (no Docker allowed at the time) |
| BLD-41 the build-test session audience on a Neo4j slot | L2 | ONT-45 of the slot L2 (`deploy/images/neo4j-slot/l2/ont45.py`): `graph-slot` accepted; `ontop-slot` within 900 s of the supervisor's start, then refused; L1 `services/neo4j-supervisor/tests/test_supervisor.py::test_ont45_*` | L1 pass (branch 54); L2 see the slot TESTPLAN |
| BLD-42 no password, no exported value, no membership id in logs and audit fields | L1 | `test_bld_42_*` | pass |
| contract 57 reconciliation: stray `export/` deleted; a Neo4j slot file is never rewritten | L1 | `test_contract_57_*` | pass |

L1 (`--target test`): 144 passed (branch 54, 26 Dec 2026, with the question tests of BLD-40 and the cell's algorithm lock). BLD-40 at L2 (the slot L2, ifp-t42): `question tests failed ['l2-wrong'], expected ['l2-wrong']: passed` and the algorithm question's lock line passed. The Neo4j pool is the only pool: the builder reserves,
releases and lists slots without `pool`, writes the credential file with `slot_no` (the Neo4j number)
only, and has no Ontop slot client.

Removed in branch 54: BLD-36 (a `both` build in both pools), BLD-37 (a requested build per pool), the
Ontop form of S7 and S8 (the SPARQL identity probe) and the question tests through `POST /v1/sparql`
(`test_case_11_question_test_fails`, `test_s8_a_probe_that_answers_true_for_another_build_fails`,
`test_an_ontop_build_never_touches_the_neo4j_pool`, `test_a_claim_with_an_unknown_engine_is_refused`) -
Ontop removed (branch 54). The question tests run on the Neo4j slot from branch 54 (BLD-40,
the contract's section 7 and case 55): from branch 47 to 53 a build on a Neo4j slot ran none, so a
standing build was published after S1 to S6 and S1n to S8n only.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- DBS-19: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the export after `ctl.lock_build` as `r_A` (every table readable, the same order twice, the builder shut out): needs an L2 test on `serving-db`; the builder's half (the same bytes twice) is tested.
- DBS-20: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): `r_A` reads `d_`, `score` and `reach_` tables: needs an L2 test on `serving-db`; the export plan that leaves them out is tested in the compiler (L1, `compiler/tests/test_cypher_algorithms.py`).
- DBS-23: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the deny expansion SQL of a fixture contract run as `r_A` (the dependants, within `statement_timeout`, no write): needs an L2 test on `serving-db` with a restricted issuer.
- DBS-24: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): a reader's connections (4 pooled, 1 lock, 1 export open; a ninth refused by `CONNECTION LIMIT 8`): needs an L2 test on `serving-db`.
- BLD-35: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): one build loaded on two Neo4j slots gives equal FastRP vectors and partitions: needs an L3 with two slots in a test project; the builder's half (the same export bytes) is tested.
- BLD-38: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): a rollback of a `previous` build onto a Neo4j slot (export again, load, structural tests, `build.switched` with `rollback: true`): needs an L3 in a test project.
