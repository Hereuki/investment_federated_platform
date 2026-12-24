# Test plan: catalog-api

Full plans: `docs/test-plans/catalog-api.md` (CAT-01 to CAT-15), `docs/test-plans/db-platform.md`
(DBP-01 to DBP-12), and `docs/contracts/api/catalog-api.md`, section 9 (contract tests 1 to 22).

## Where the tests are and how they run

| Level | Folder | How it runs |
|---|---|---|
| L1, unit | `tests/` | `docker build -f services/catalog-api/Dockerfile --target test .` (with another base image name: `--build-context ifp/python-base=docker-image://<name>`) |
| L2, real PostgreSQL, real keys, audit stand-in | `l2/tests/` | `services/catalog-api/checks/l2.sh` (throw-away Compose project `ifp-t11`; another name with `L2_PROJECT=<name>`) |

L1 runs the routes against an in-memory store (`tests/memstore.py`) that keeps the same rules;
L2 runs them against PostgreSQL. The demo catalog of both is `generated/catalog/` turned into
request bodies by `tests/demo.py`, as ingestion will (generated-layout.md, 7.11).

A test name shows its case id. Tests marked `phase` need a container stopped or restarted
between two steps; `checks/l2.sh` runs them by marker.

## CAT cases

| Case | Level | Test | File |
|---|---|---|---|
| CAT-01 | L2 | `test_cat_01_contract_01_register_the_demo_products_from_their_contract_files_twice` | `l2/tests/test_catalog.py` |
| CAT-01 | L1 | `test_cat_01_contract_01_the_21_demo_products_in_lineage_order_twice` | `tests/test_register.py` |
| CAT-02 | L1 | `test_cat_02_a_registration_without_a_part_is_refused_and_the_part_is_named`, `test_cat_02_a_contract_that_breaks_the_odcs_schema_is_refused`, `test_cat_02_a_wall_rule_that_is_not_one_of_the_four_forms_is_refused`, `test_cat_02_contract_a_wrong_field_is_named` | `tests/test_register.py` |
| CAT-03 | L1 | `test_cat_03_contract_04_an_internal_product_behind_no_wall_needs_a_named_approval` | `tests/test_register.py` |
| CAT-04 | L2 | `test_cat_04_a_lineage_event_from_ingestion_and_the_lineage_of_the_product` | `l2/tests/test_catalog.py` |
| CAT-04 | L1 | `test_cat_04_an_ingestion_event_and_the_lineage_of_the_product` | `tests/test_lineage.py` |
| CAT-05 | L1, L2 | `test_cat_05_an_event_naming_an_unregistered_product_is_refused`; `test_cat_05_an_event_naming_an_unregistered_product` | `tests/test_lineage.py`; `l2/tests/test_catalog.py` |
| CAT-06 | L2 | `test_cat_06_quality_and_freshness_posted_and_looked_up` | `l2/tests/test_catalog.py` |
| CAT-06 | L1 | `test_cat_06_contract_06_quality_and_freshness_posted_and_looked_up` | `tests/test_quality_freshness.py` |
| CAT-07 | L1 | `test_cat_07_contract_11_a_session_in_eu_m001_sees_no_entry_about_another_wall`, `test_cat_07_paging_does_not_reveal_hidden_products`, `test_cat_07_contract_13_the_lineage_of_a_visible_product_leaves_out_walled_products_and_edges` | `tests/test_walls.py`, `tests/test_lineage.py` |
| CAT-07 | L2 | `test_cat_07_contract_10_to_12_products_by_scope`, `test_cat_07_contract_14_lineage_events_are_filtered_in_sql` | `l2/tests/test_catalog.py` |
| CAT-08 | L1, L2 | `test_cat_08_a_steward_session_without_approval_sees_walled_entries_not_at_all`; `test_cat_08_cat_09_steward_sessions` (README, Choices 1: not even opaque ids) | `tests/test_walls.py`; `l2/tests/test_catalog.py` |
| CAT-09 | L1, L2 | `test_cat_09_contract_12_an_approved_all_walls_steward_session_sees_all_21`; `test_cat_08_cat_09_steward_sessions`. "The read is audited": by `oversight-service`, branch 31 (README, Choices 2); the catalog test checks it writes no event of its own | `tests/test_walls.py`; `l2/tests/test_catalog.py` |
| CAT-10 | L1, L2 | `test_cat_10_all_synthetic_yes_and_no`; `test_cat_10_slice_check_the_risk_sources_are_registered_and_synthetic` | `tests/test_quality_freshness.py`; `l2/tests/test_catalog.py` |
| CAT-11 | L1, L2 | `test_cat_11_contract_16_an_agent_the_portal_or_no_assertion_is_refused`; `test_cat_11_cat_12_callers_that_are_refused` | `tests/test_auth.py`; `l2/tests/test_catalog.py` |
| CAT-12 | L1, L2 | `test_cat_12_contract_18_a_write_from_a_service_that_may_not_write_is_refused`; `test_cat_11_cat_12_callers_that_are_refused` | `tests/test_auth.py`; `l2/tests/test_catalog.py` |
| CAT-13 | L2 | `test_cat_13_glossary_a_term_with_its_definition_and_fibo_link` | `l2/tests/test_catalog.py` |
| CAT-13 | L1 | `test_cat_13_a_term_with_its_definition_domain_and_fibo_link` | `tests/test_glossary.py` |
| CAT-14 | L2 | first start of two instances: `test_cat_14_two_instances_started_on_one_database_apply_the_migration_once`; a second start: `test_cat_14_a_second_start_against_the_same_database_applies_nothing`; a restart: `test_cat_14_a_restart_applies_no_migration_and_writes_release_loaded_again` (step 4) | `l2/tests/test_catalog.py`, `l2/tests/test_database.py`, `l2/tests/test_phases.py` |
| CAT-15 | L4 | `tests/wall/check.sh` part 6: both catalog-api logs searched for every marker value and test question | passes (branch 35) |

## DBP cases (the catalog's part)

| Case | Level | Test | File |
|---|---|---|---|
| DBP-01 | L2 | `test_dbp_01_the_first_start_made_the_catalog_database_its_two_roles_and_an_empty_schema` | `l2/tests/test_database.py` |
| DBP-02 | L2, phase | `test_dbp_02_after_the_database_restart_the_data_is_intact_and_the_service_goes_on_by_itself` (step 3) | `l2/tests/test_phases.py` |
| DBP-03 | L2 | the health check of `platform-db-eu` in `compose.test.yaml` (`pg_isready`); `checks/l2.sh` waits for it: line "platform-db-eu is healthy" | - |
| DBP-04 | L2 | `test_dbp_04_the_superuser_does_not_sign_in_over_the_network`: refused with `POSTGRES_PASSWORD`, to `postgres` and `catalog` (`deploy/db/platform/02_superuser_local_only.sql`, branch 39; before: a strict expected failure, README Choices 12). Branch 39: pass (L2, main suite 40 passed, 0 xfailed; every step ok; 302 s) | `l2/tests/test_database.py` |
| DBP-05 | L2 | `test_dbp_05_the_server_is_postgresql_18` | `l2/tests/test_database.py` |
| DBP-06 | L2 | `test_dbp_06_the_catalog_roles_connect_to_their_database_and_the_owner_creates_a_table` | `l2/tests/test_database.py` |
| DBP-07 | L2 | `test_dbp_07_no_catalog_role_reaches_another_database_and_no_other_role_reaches_the_catalog` (16 refusals: the catalog's part of the 20) | `l2/tests/test_database.py` |
| DBP-08 | L2 | `test_dbp_08_six_instances_migrating_at_the_same_moment_apply_each_migration_once` (5 rounds); on the real start path `test_cat_14_two_instances_started_on_one_database_apply_the_migration_once` | `l2/tests/test_database.py`, `l2/tests/test_catalog.py` |
| DBP-09 | L2 | `test_dbp_09_a_migration_that_fails_half_way_is_rolled_back_and_the_next_start_retries` | `l2/tests/test_database.py` |
| DBP-10 to DBP-12 | L4 | not here (full suites) | - |

## Contract tests (section 9)

| # | Test | File |
|---|---|---|
| 1 | `test_cat_01_contract_01_...` (L1 and L2) | `tests/test_register.py`, `l2/tests/test_catalog.py` |
| 2 | `test_contract_02_a_derived_product_before_its_inputs` | `tests/test_register.py` |
| 3 | `test_contract_03_a_derived_product_weaker_than_an_input` | `tests/test_register.py` |
| 4 | `test_cat_03_contract_04_...` | `tests/test_register.py` |
| 5 | `test_contract_05_a_product_resident_in_the_other_region` | `tests/test_register.py` |
| 6 | `test_cat_06_contract_06_...` | `tests/test_quality_freshness.py` |
| 7 | `test_contract_07_tick_ingest_sets_the_freshness_of_market_ticks_only`; L2 `test_contract_07_tick_ingest` | `tests/test_quality_freshness.py`, `l2/tests/test_catalog.py` |
| 8 | `test_contract_08_an_event_twice_is_one_row_and_its_walls_are_the_union` | `tests/test_lineage.py` |
| 9, 9a | `test_contract_09_source_stamps_one_item_each_and_no_partial_answer`, `test_contract_09a_a_registered_product_without_score_and_load_has_nulls` | `tests/test_quality_freshness.py` |
| 10 to 12 | `test_contract_10_...`, `test_cat_07_contract_11_...`, `test_cat_09_contract_12_...`; L2 `test_cat_07_contract_10_to_12_products_by_scope` | `tests/test_walls.py`, `l2/tests/test_catalog.py` |
| 13 | `test_cat_07_contract_13_...` | `tests/test_lineage.py` |
| 14 | `test_contract_14_lineage_events_of_a_walled_build_are_not_listed_in_a_public_session`; L2 `test_cat_07_contract_14_lineage_events_are_filtered_in_sql` | `tests/test_lineage.py`, `l2/tests/test_catalog.py` |
| 15 | `test_contract_15_session_token_missing_expired_wrong_audience_other_cell` | `tests/test_auth.py` |
| 16 | `test_cat_11_contract_16_...` | `tests/test_auth.py` |
| 17 | `test_contract_17_oversight_service_with_an_agent_session` | `tests/test_auth.py` |
| 18 | `test_cat_12_contract_18_...`, `test_contract_18_a_read_route_by_a_writer_is_refused` | `tests/test_auth.py` |
| 19 | `test_contract_19_below_quality_target_after_the_demo_load`; L2 `test_contract_19_ops_q3_below_quality_target` | `tests/test_quality_freshness.py`, `l2/tests/test_catalog.py` |
| 20 | `test_contract_20_glossary_search_in_every_scope_and_the_person_marks` | `tests/test_glossary.py` |
| 21 | `test_contract_21_the_database_down_gives_503_on_every_route` (L1 and L2 step 3) | `tests/test_start.py`, `l2/tests/test_phases.py` |
| 22 | `test_contract_22_before_release_loaded_every_v1_route_answers_503` (L1); L2 step 2 | `tests/test_start.py`, `l2/tests/test_phases.py` |

## Slice check

The products that feed the Risk contract (`generated/builder/risk.plan.json`, `sources`) are
registered and flagged synthetic: `test_slice_check_the_products_feeding_the_risk_contract_are_registered_and_synthetic`
(L1, `tests/test_quality_freshness.py`) and `test_cat_10_slice_check_the_risk_sources_are_registered_and_synthetic`
(L2). In the running stack the products are registered by `ingest-batch` (branch 12); until
then the stack's catalog is empty.
