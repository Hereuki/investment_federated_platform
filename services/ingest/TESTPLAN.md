# Test plan: ingest

Full plans: `docs/test-plans/ingest.md` (ING-01 to ING-20) and `docs/test-plans/db-record.md`
(DBR-01 to DBR-19); the contract's own list: `docs/contracts/api/ingest.md`, "Test plan" (cases
1 to 25). How to run: `README.md`, "Build and test".

- **L1**: `tests/`, run while the stage `test` of `Dockerfile` is built. No database, no network.
- **L2**: `l2/tests/`, run by `checks/l2.sh` in the throw-away project `compose.test.yaml`. Each
  test carries the marker of its step: `main`, `again`, `scenario`, `twin_prepare`, `twin_check`,
  `regen`, `restart_prepare`, `restart_check`. Some checks are lines of `checks/l2.sh` itself.

## docs/test-plans/ingest.md

| Id | Level | Where | Result |
|---|---|---|---|
| ING-01 | L2 | `test_main.py`: `test_ing01_*` (one done batch per file with the manifest's rows; 1,567 graph rows and 3,036 series points, per product as `demo-world.md` 6; all tags); `l2.sh` step 1 (exit code 0) | pass |
| ING-02 | L1, L2 | `test_generated.py::test_ing02_*`; `test_scenarios.py::test_ing02_*` (exit 2, no table made, nothing registered) | pass |
| ING-03 | L1, L2 | `test_rows.py::test_the_five_planted_rejects_of_p4`; `test_main.py::test_the_five_planted_rejects_and_nothing_else`, `test_ing03_ing09_*` | pass |
| ING-04 | L1, L2 | the same two; `test_main.py::test_ing04_*` (refused by ingestion, and by the database as `ingest_writer`) | pass |
| ING-05 | L1, L2 | `test_generated.py::test_a_derived_product_may_not_be_weaker_than_its_inputs`; `test_scenarios.py::test_ing05_*` (every row `weaker_wall_rule`, nothing appended, the catalog refused it too) | pass |
| ING-06 | L2 | `test_scenarios.py::test_ing06_*` | pass |
| ING-07 | L1, L2 | `test_rows.py::test_ing07_*`; `test_scenarios.py::test_ing07_*` (a fixture `rows` rule; the row from two mandates has both walls) | pass |
| ING-08 | L2 | `test_scenarios.py::test_ing08_*` (without: every row `missing_wall_tag`; with: accepted) | pass |
| ING-09 | L1, L2 | `test_rows.py::test_the_five_planted_rejects_of_p4`; `test_main.py::test_ing03_ing09_*`, `test_ing09_the_closed_event_counts_the_refused_rows` | pass |
| ING-10 | L1, L2 | `test_rows.py::test_ing10_restatement_is_a_new_row`; `test_main.py::test_ing10_*`; `test_scenarios.py::test_ing10_*` (the first row unchanged) | pass |
| ING-11 | L2 | `test_main.py::test_ing11_*` | pass |
| ING-12 | L1, L2 | `test_run.py::test_a_second_run_loads_nothing`; `l2.sh` step 3 and `test_phases.py::test_ing12_*` | pass |
| ING-13 | L1, L2 | `test_rows.py::test_ing13_*`; `test_scenarios.py::test_ing13_*` (fixture plan; chunks of 1,000 lines and of 1 line) | pass |
| ING-14 | L2 | `test_main.py::test_ing14_*` | pass |
| ING-15 | L1, L2 | `test_run.py::test_ing15_*`; `test_scenarios.py::test_ing15_*` | pass |
| ING-16 | L1, L2 | `test_catalog.py`; `test_main.py::test_ing16_*` (against the real catalog-api's database) | pass |
| ING-17 | L2 | `l2.sh` step 5, `test_phases.py::test_ing17_*` | pass |
| ING-18 | L2 | `l2/Dockerfile` stage `regenerate` (the repository's compiler on the sources with `l2/new_class.ttl` added); `test_phases.py::test_ing18_*` | pass |
| ING-19 | L4 | not here: the network check of the running stack (branch 37) | not run |
| ING-20 | L2 | `test_main.py::test_ing20_*` | pass |

## docs/test-plans/db-record.md

| Id | Level | Where | Result |
|---|---|---|---|
| DBR-01 | L2 | `test_database.py::test_dbr01_*` | pass |
| DBR-02 | L2 | `l2.sh` step 7, `test_phases.py::test_dbr02_*` | pass |
| DBR-03 | L2 | `l2.sh` step 0 | pass |
| DBR-04 | L2 | `test_database.py::test_dbr04_*` (with `deploy/db/record/02_superuser_local_only.sql`) | pass |
| DBR-05 | L2 | `test_database.py::test_dbr05_*`; `l2.sh` step 1 (shared memory of the container and of `deploy/compose/cell-eu.yaml`) | pass |
| DBR-06 | L2 | `test_database.py::test_dbr06_*` (residency NULL is refused by the tag trigger before the NOT NULL check) | pass |
| DBR-07 | L2 | `test_database.py::test_dbr07_*`, `test_contract_case_9a_*` | pass |
| DBR-08 | L2 | `test_database.py::test_dbr08_*` | pass |
| DBR-09 | L2 | `test_database.py::test_dbr09_*`; `test_main.py::test_ing11_*` | pass |
| DBR-10, DBR-11 | L2 | `test_database.py::test_dbr10_dbr11_*` | pass |
| DBR-12 | L2 | `test_database.py::test_dbr12_*` | pass |
| DBR-13 | L2 | `test_database.py::test_dbr13_*` | pass |
| DBR-14 | L2 | `test_database.py::test_dbr14_*`: the rights of `data-model.md` 2.1 (README, "Choices" 1) | pass, against the contract |
| DBR-15 | L2 | `test_main.py::test_dbr15_*` (the selection rule of `data-model.md` 2.8 on the restatement) | pass |
| DBR-16 | L2 | `test_database.py::test_dbr16_*` (a slice with `WITHOUT OVERLAPS` on the scratch server) | pass |
| DBR-17 | L2 | `test_database.py::test_dbr17_*` | pass |
| DBR-18, DBR-19 | L4 | not here: the network checks of the running stack (branch 37) | not run |

## The contract's cases (api/ingest.md)

| # | Where |
|---|---|
| 1 | ING-01, ING-16 |
| 2 | ING-12 |
| 3, 4, 5, 6, 7 | `test_rows.py::test_the_five_planted_rejects_of_p4`, `test_main.py` |
| 8 | ING-05 |
| 9 | ING-08 |
| 9a | `test_database.py::test_contract_case_9a_*` |
| 10 | `test_rows.py::test_ing10_test_hook_*`; `test_scenarios.py::test_contract_case_10_*` |
| 11 | ING-11 |
| 12 | `test_rows.py::test_a_line_that_is_not_json` |
| 13 | `test_rows.py::test_bad_time` |
| 14 | `test_rows.py::test_ing14_duplicates`; `test_scenarios.py::test_contract_case_14_*` |
| 15 | ING-10 |
| 16 | `test_rows.py::test_score_checks_never_reject`; `test_main.py::test_ing16_*` (0.950, target 0.980) |
| 17, 18 | `test_run.py`; `test_scenarios.py::test_contract_cases_17_18_*` |
| 19 | ING-15 |
| 20 | `test_run.py::test_catalog_down_nothing_is_loaded`; `test_scenarios.py::test_contract_case_20_*`; not ready yet: `test_retry.py` (503 twice then exit 0; 503 past the deadline exit 3; every call retried; 4xx final; the audit writer the same) and `l2.sh` step 3b |
| 21 | not built: the database lost in the middle of a file (the code marks the batch failed on a new connection; no test stops the server mid-file) |
| 22 | `test_generated.py::test_load_order_*` |
| 23 | `test_scenarios.py::test_ing08_with_the_approval_*` |
| 24 | ING-14 |
| 25 | `test_run.py::test_the_audit_fields_hold_no_row_content`; `test_main.py::test_contract_case_25_*`; `l2.sh` step 1 (the log) |

Also: DPR-16 of `docs/test-plans/data-products.md` is `test_main.py::test_dpr16_*` (every
product registered by ingest-batch; `GET /v1/source-stamps` of each demo build's sources says
synthetic for all). The slice check of branch 12 is `test_main.py::test_slice_check_*`.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- DBR-19: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): the network membership of `record-db`, covered in substance by the Compose tests and the barrier suite, not by this id.
