# Test plan: registry-api

Full plans: `docs/test-plans/registry-api.md` (REG-01 to REG-18), `docs/test-plans/db-platform.md`
(DBP-01 to DBP-12), and `docs/contracts/api/registry-api.md`, section 9 (contract tests 1 to 22).

## Where the tests are and how they run

| Level | Folder | How it runs |
|---|---|---|
| L1, unit | `tests/` | `docker build -f services/registry-api/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp/python-base .` |
| L2, real PostgreSQL, real keys, audit stand-in | `l2/tests/` | `services/registry-api/checks/l2.sh` (throw-away Compose project `b13-registry`; another name with `L2_PROJECT=<name>`) |
| slice check | `checks/stack.sh` | by hand against the running stack; step 6 of `checks/l2.sh` runs it against the throw-away project. It stops `projection-builder-<cell>` before it queues its test build (the running builder claimed it first on three gates), claims in the builder's name from a one-off container of that service (`docker compose run`), and starts the builder again on every path (a trap), waiting until it is healthy; lines "builder stopped" and "builder started again"; the test build ends retired and its slot idle |

A test name shows its case id (`test_reg_06_...`, `test_dbp_08_...`, `test_contract_17_...`).
Every L2 test of the main suite starts from an empty registry and ends with a check of the
state rules read from the tables (`reg.problems()`: one live build per projection, scope and
time pair; a slot serves one build; no slot number above 10; one claimed request; and so on).

Tests marked `phase` need a container stopped between two steps; `checks/l2.sh` runs them by
marker (steps 2 to 5).

## REG cases

| Case | Level | Test | File |
|---|---|---|---|
| REG-01 | L2 | `test_reg_01_a_new_build_becomes_live_the_old_one_is_kept_as_previous_and_one_switch_is_audited` | `l2/tests/test_lifecycle.py` |
| REG-02 | L2 | `test_reg_02_a_reader_during_switches_always_gets_the_old_or_the_new_build_never_none` (readers in threads during 60 switches), `test_reg_02_readers_in_other_processes_during_one_switch` (40 rounds, 12 reads sent 4 ms apart around one switch) | `l2/tests/test_races.py` |
| REG-03 | L2 | `test_reg_03_a_build_without_a_tests_passed_report_is_not_switched` | `l2/tests/test_lifecycle.py` |
| REG-03 | L1 | `test_reg_03_a_publish_whose_manifest_is_of_another_wall_set_never_reaches_the_switch`, `test_reg_03_a_manifest_that_does_not_report_passed_tests_is_a_mismatch`, `test_reg_03_a_manifest_of_another_build_scope_or_wall_set_is_a_mismatch` | `tests/test_api.py`, `tests/test_manifest.py` |
| REG-04 | L2 | `test_reg_04_contract_05_the_eleventh_slot_request_gets_no_free_slot` | `l2/tests/test_lifecycle.py` |
| REG-05 | L2 | `test_reg_05_contract_06_retire_frees_the_slot_and_marks_the_build_retired` | `l2/tests/test_lifecycle.py` |
| REG-06 | L2 | `test_reg_06_two_builders_claim_the_same_request_at_once_and_exactly_one_gets_it` (200 rounds, 6 claims at once from 14 processes), `test_reg_06_claims_at_once_with_several_requests_queued_give_one_claim_at_a_time` | `l2/tests/test_races.py` |
| REG-07 | L2 | per person: `test_reg_07_contract_07a_the_fourth_requested_build_of_one_person_in_a_day_is_refused_with_the_cap_named`; row cap: `test_reg_07_a_build_above_the_row_cap_is_not_switched_and_the_cap_is_named` (the manifest counts more rows than `caps.build_row_cap`: 422 `row_cap_exceeded`; exactly at the cap: live); what the builder reports: `test_reg_07_a_refused_request_records_the_code_of_the_cap` (README, "Choices", item 19) | `l2/tests/test_lifecycle.py` |
| REG-07 | L1 | `test_reg_07_a_manifest_at_the_row_cap_is_accepted_and_one_row_more_is_refused_with_the_cap_named`, `test_reg_07_the_rows_that_count_are_those_of_the_capped_tables`, `test_reg_07_a_manifest_that_does_not_count_its_rows_is_validation_failed`, `test_reg_07_only_the_manifest_of_this_build_with_passed_tests_is_measured`, `test_reg_07_a_build_above_the_row_cap_is_not_switched_and_the_cap_is_named` | `tests/test_manifest.py`, `tests/test_api.py` |
| REG-07 | L1 (branch 27) | `test_reg_07_the_daily_cap_of_one_person_is_429_queue_cap_reached_and_nothing_is_audited`, `test_reg_07_fewer_than_two_idle_slots_is_503_no_free_slot`, `test_reg_07_a_request_the_builder_refused_for_a_cap_carries_the_code`, `test_a_session_caller_reads_a_request_only_with_its_wall_scope` | `tests/test_requested_builds.py` |
| REG-08 | L2 | `test_reg_08_contract_20_a_requested_build_past_its_lifetime_is_expired_and_its_slot_is_freed` | `l2/tests/test_lifecycle.py` |
| REG-08 | L1 (branch 27) | `test_reg_08_expire_ends_the_life_of_a_live_requested_build_now`, `test_reg_08_a_requested_build_past_its_lifetime_is_listed_for_the_builder_to_retire`, `test_reg_08_only_the_builder_may_expire_or_list_what_is_due` | `tests/test_requested_builds.py` |
| REG-09 | L1 | `test_reg_09_a_scope_of_one_mandate_lists_builds_of_that_mandate_and_of_no_wall_only`, `test_reg_09_the_sql_filter_is_left_out_only_for_the_builder_and_the_all_walls_scope`, `test_reg_09_one_build_and_the_build_of_a_slot_outside_the_scope_do_not_exist` | `tests/test_api.py` |
| REG-09 | L2 | `test_reg_09_a_session_lists_the_builds_inside_its_walls_and_no_other` (the real SQL filter) | `l2/tests/test_walls.py` |
| REG-10 | L1 | `test_reg_10_the_restriction_list_is_refused_to_everything_but_the_query_api_instances` (every identity that has a key), `test_reg_10_the_names_the_test_plan_lists_are_among_the_refused` | `tests/test_api.py` |
| REG-10 | L2 | `test_reg_10_contract_11_every_identity_but_the_query_api_instances_is_refused_the_list` (keys of the real keys-init) | `l2/tests/test_restrictions.py` |
| REG-11 | L1 | `test_reg_11_a_query_api_instance_reads_the_list_with_the_time_of_the_last_change`, `test_reg_11_removed_restrictions_are_for_the_compliance_instance_only` | `tests/test_api.py` |
| REG-11 | L2 | `test_reg_11_the_query_api_instances_read_the_list_with_the_time_of_the_latest_restriction` | `l2/tests/test_restrictions.py` |
| REG-12 | L2 | `test_reg_12_contract_13_a_restriction_is_added_with_an_approved_two_person_session` | `l2/tests/test_restrictions.py` |
| REG-13 | L1 | `test_reg_13_an_approval_of_one_person_is_refused`, `test_reg_13_ask_service_cannot_change_the_restriction_list`, `test_a_restriction_is_not_added_with_an_approval_that_is_not_for_exactly_this_change` (every hand-built approval case) | `tests/test_api.py` |
| REG-13 | L2 | `test_contract_14_reg_13_a_restriction_is_not_added_without_a_valid_two_person_approval` | `l2/tests/test_restrictions.py` |
| REG-14 | L2 | `test_reg_14_contract_16_a_restriction_is_removed_with_two_people_and_not_with_one` | `l2/tests/test_restrictions.py` |
| REG-15 | L1 | `test_reg_15_no_route_returns_a_contract_a_template_or_instructions`, `test_the_routes_are_exactly_those_of_the_contract` | `tests/test_api.py` |
| REG-16 | L1 | `test_reg_16_a_call_without_an_assertion_is_refused`, `test_reg_16_an_expired_assertion_is_refused`, `test_reg_16_an_assertion_for_another_service_is_refused`, `test_reg_16_a_replayed_assertion_is_refused`, `test_reg_16_an_assertion_signed_with_another_key_or_for_another_request_is_refused` | `tests/test_api.py` |
| REG-17 | L2 | `test_reg_17_three_instances_started_against_one_database_apply_the_migration_once`, `test_reg_17_a_start_writes_release_loaded_before_a_route_is_served`, `test_reg_17_a_second_start_against_the_same_database_applies_nothing_and_keeps_the_state` | `l2/tests/test_first_start.py`, `l2/tests/test_database.py` |
| REG-18 | L2, phase | `test_reg_18_prepare_a_switch_that_waits_for_its_audit_event`, `test_reg_18_after_the_stop_during_the_switch_the_state_is_fully_old`, `test_reg_18_after_the_restart_the_service_serves_the_old_build_and_the_switch_can_be_made`; run twice by `checks/l2.sh`: stopped with SIGTERM (step 4) and killed with SIGKILL (step 5) | `l2/tests/test_phases.py` |

## Branch 27 (builds on request)

The registry's part of builds on request was built in branch 13 (5.6 with the two early
refusals, 5.7, 5.14, `expires_at` at the switch); branch 27 changes no route and adds the L1 tests
above. Results of branch 27: L1 928 passed (the image's `test` stage). REG-07 and REG-08 at L2
were run in branch 13 and are not run again here; on the full stack they are part of
`services/ask-service/checks/build_on_request_check.sh` (a person's cap 429, an expired build
gives its slot back) and of step 7b of `services/query-api/checks/l2.sh` (passes, integration
of phase D). Registry L2 at the integration of phase D: all steps ok (203 passed, 1 xfailed).

## DBP cases that concern the registry

| Case | Level | Test | File |
|---|---|---|---|
| DBP-01 | L2 | `test_dbp_01_the_first_start_made_the_registry_database_its_two_roles_and_an_empty_schema` | `l2/tests/test_database.py` |
| DBP-02 | L2, phase | `test_dbp_02_after_the_database_restart_the_data_is_intact_and_the_service_goes_on_by_itself` (step 3) | `l2/tests/test_phases.py` |
| DBP-03 | L2 | the health check of `platform-db-eu` in `compose.test.yaml` (`pg_isready`); `checks/l2.sh` waits for it: line "platform-db-eu is healthy" | - |
| DBP-04 | L2 | `test_dbp_04_the_superuser_does_not_sign_in_over_the_network`: refused with `POSTGRES_PASSWORD`, to `postgres` and `registry`, on both servers (`deploy/db/platform/02_superuser_local_only.sql`, branch 39; before: a strict expected failure, README "Choices", item 21). Branch 39: pass (L2, main suite 204 passed, 0 xfailed; all seven steps ok; 686 s) | `l2/tests/test_database.py` |
| DBP-05 | L2 | `test_dbp_05_the_server_is_postgresql_18` | `l2/tests/test_database.py` |
| DBP-06 | L2 | `test_dbp_06_the_registry_roles_connect_to_their_database_and_the_owner_creates_a_table` | `l2/tests/test_database.py` |
| DBP-07 | L2 | `test_dbp_07_no_registry_role_reaches_another_database_and_no_other_role_reaches_the_registry` (the registry's part of the 20 refusals) | `l2/tests/test_database.py` |
| DBP-08 | L2 | `test_dbp_08_six_instances_migrating_at_the_same_moment_apply_each_migration_once` (6 processes, 5 rounds, on the scratch server) | `l2/tests/test_database.py` |
| DBP-09 | L2 | `test_dbp_09_a_migration_that_fails_half_way_is_rolled_back_and_the_next_start_retries` | `l2/tests/test_database.py` |
| DBP-10, DBP-11, DBP-12 | L4 | not here: they need the full stack | - |

## Contract tests (api/registry-api.md, section 9)

| # | Test | File |
|---|---|---|
| 1 | `test_contract_01_first_start_gives_the_idle_slots_one_cell_state_row_and_release_loaded` | `l2/tests/test_first_start.py` |
| 2 | `test_contract_02_queue_claim_reserve_publish_a_standing_build` | `l2/tests/test_lifecycle.py` |
| 3 | `test_reg_01_...` and `test_two_switches_at_once_for_the_same_projection_and_scope_leave_exactly_one_live` | `l2/tests/test_lifecycle.py`, `l2/tests/test_races.py` |
| 4 | `test_contract_04_after_a_third_publish_the_oldest_previous_build_is_due_for_retire` | `l2/tests/test_lifecycle.py` |
| 5 | `test_reg_04_contract_05_the_eleventh_slot_request_gets_no_free_slot` | `l2/tests/test_lifecycle.py` |
| 6 | `test_reg_05_contract_06_retire_frees_the_slot_and_marks_the_build_retired` | `l2/tests/test_lifecycle.py` |
| 7 | `test_contract_07_the_same_request_twice_is_one_request_and_one_event`, `test_contract_07_only_if_no_live_build_with_a_live_build_queues_nothing` | `l2/tests/test_lifecycle.py` |
| 7a | `test_reg_07_contract_07a_...`, `test_contract_07a_one_idle_slot_is_kept_for_standing_builds` | `l2/tests/test_lifecycle.py` |
| 7b | `test_contract_07b_resolve_by_ask_service_never_carries_a_restricted_entity` | `l2/tests/test_restrictions.py` |
| 7c | `test_contract_07c_rebuild_if_older_than_decides_inside_the_registry` | `l2/tests/test_lifecycle.py` |
| 7d | `test_contract_07d_expire_ends_a_requested_build_now_and_refuses_a_standing_one` | `l2/tests/test_lifecycle.py` |
| 7e | `test_reg_12_contract_13_...` (the event holds `entity_count` and no entity id) | `l2/tests/test_restrictions.py` |
| 8 | `test_contract_08_a_claim_with_an_unfinished_claimed_request_gives_the_same_request_again` | `l2/tests/test_lifecycle.py` |
| 9 | `test_contract_09_resolve_gives_the_right_build_for_latest_and_for_a_fixed_time_pair` | `l2/tests/test_lifecycle.py` |
| 10 | `test_contract_10_a_manifest_with_another_wall_scope_or_a_wrong_hash_is_a_mismatch` | `l2/tests/test_lifecycle.py` |
| 11 | `test_reg_10_contract_11_...` | `l2/tests/test_restrictions.py` |
| 12 | `test_contract_12_with_eu_public_the_builds_of_eu_m001_are_not_listed` | `l2/tests/test_walls.py` |
| 13 | `test_reg_12_contract_13_...` | `l2/tests/test_restrictions.py` |
| 14 | `test_contract_14_reg_13_...` | `l2/tests/test_restrictions.py` |
| 15 | `test_contract_15_the_same_approval_is_used_once` | `l2/tests/test_restrictions.py` |
| 16 | `test_reg_14_contract_16_...` | `l2/tests/test_restrictions.py` |
| 17 | `test_contract_17_no_state_change_without_its_audit_event` (stand-in unavailable and refusing; add, remove, switch, rollback, queue), `test_contract_17_with_the_audit_service_stopped_no_audited_change_is_made` (phase, step 2: the container is stopped) | `l2/tests/test_audit.py`, `l2/tests/test_phases.py` |
| 18 | `test_contract_18_with_the_database_stopped_every_route_answers_registry_api_unavailable` (phase, step 3) | `l2/tests/test_phases.py` |
| 19 | `test_a_caller_that_is_not_on_the_list_of_a_route_is_refused` (every route against every identity), `test_each_caller_queues_only_its_kind_of_build` | `tests/test_api.py` |
| 20 | `test_reg_08_contract_20_...` | `l2/tests/test_lifecycle.py` |
| 21 | `test_contract_21_a_live_standing_build_is_not_retired` | `l2/tests/test_lifecycle.py` |
| 22 | `test_contract_22_rollback_makes_the_previous_build_live_again`, `test_a_rollback_while_the_old_slot_still_drains_is_refused_and_nothing_changes` | `l2/tests/test_lifecycle.py` |

## Tests of this folder: where a check could be passed by, or a race lost

All in `l2/tests/test_races.py` unless a file is named. The racing calls are sent by 14
processes at one agreed moment, to two instances of the service on one database
(`test_the_races_were_run_by_several_processes_against_two_instances` checks that this was so).

| What | Test |
|---|---|
| two builders claim the same request | `test_reg_06_...` (200 rounds) |
| two switches at once for the same projection and scope | `test_two_switches_at_once_for_the_same_projection_and_scope_leave_exactly_one_live`, `test_a_first_switch_and_its_rivals_at_once_with_no_live_build_before`, `test_a_rollback_and_a_new_build_at_once_leave_exactly_one_live` |
| a reader during a switch never sees "no live build" | the two `test_reg_02_...` tests |
| slot hand-out under contention: never the same slot twice, never an eleventh | `test_a_slot_is_never_handed_out_twice_and_there_is_never_an_eleventh`, `test_the_same_build_asking_twice_at_once_gets_one_slot` |
| a retire during a switch | `test_a_retire_during_a_switch_never_removes_the_build_that_is_still_live`, `test_a_retire_and_a_rollback_reservation_at_once_never_give_a_retired_build_a_slot` |
| a rollback right after a switch, while the old slot drains: never a live build without a slot | `test_a_rollback_onto_a_draining_slot_and_the_release_of_that_slot_at_once_keep_the_live_build_on_a_slot` (40 rounds, two instances); `l2/tests/test_lifecycle.py`: `test_a_rollback_while_the_old_slot_still_drains_is_refused_and_nothing_changes`, `test_the_slot_of_a_build_that_answers_questions_is_never_released` |
| a slot reserved for a rollback that is not carried out is not lost | `test_a_rollback_and_the_release_of_its_reserved_slot_at_once_give_one_or_the_other` (40 rounds); `l2/tests/test_lifecycle.py`: `test_a_slot_reserved_for_a_rollback_that_is_given_up_is_released_again`, `test_a_build_with_a_rollback_slot_that_became_due_for_retire_is_released_and_retired` |
| the same build request, the per-person cap, one approval, one removal, each by six calls at once | `test_the_same_build_request_from_six_callers_at_once_is_one_request_and_one_event`, `test_one_person_asking_for_six_builds_at_once_gets_three`, `test_one_approval_used_by_six_calls_at_once_adds_one_restriction`, `test_one_restriction_removed_by_six_calls_at_once_is_removed_once` |
| the audit server fails between the state change and the event | `l2/tests/test_audit.py`: `test_contract_17_...`, `test_an_audit_service_that_does_not_answer_refuses_the_switch_and_frees_the_database`, `test_reads_go_on_while_a_switch_waits_for_its_audit_event`, `test_an_event_whose_answer_was_lost_is_not_written_twice_and_the_change_is_made_once`; unit: `test_when_the_audit_event_cannot_be_written_the_change_is_rolled_back` |
| the audit server stores the event and the writer never hears of it; the caller repeats the call: one event, and it names the row that exists | `l2/tests/test_audit.py`: `test_a_change_repeated_after_its_event_was_stored_and_the_answer_lost_has_one_event` (add, remove, queue, switch), `test_the_next_request_for_the_same_standing_build_is_another_request_with_another_event`, `test_two_rollbacks_of_the_same_build_are_two_switches_with_two_events`; phase steps 4 and 5 (`test_reg_18_after_the_restart_...` repeats the publish with the same manifest: exactly one `build.switched`); unit: `test_a_switch_that_is_repeated_after_a_lost_audit_answer_stores_one_event`, `test_the_key_of_a_switch_event_tells_one_switch_from_another`, `test_a_restriction_change_and_a_standing_request_send_the_same_key_when_repeated`, `test_an_id_derived_from_a_change_is_the_same_for_the_same_change_and_looks_like_any_id` |
| the standing restriction notice after a rollback | `l2/tests/test_restrictions.py`: `test_after_a_rollback_the_build_made_before_the_restriction_still_carries_the_notice`, `test_the_time_of_the_last_restriction_change_cannot_be_set_back_or_emptied`; unit: `test_the_standing_restriction_notice_is_due_for_a_build_made_before_the_last_change` |
| one build request read without the wall scope of the session | `l2/tests/test_walls.py`: `test_a_build_request_of_another_scope_does_not_exist_for_a_session`; unit: `test_one_build_request_is_read_for_a_session_only_with_its_wall_scope` |
| changes that wait for the audit server must not stop the reads; a lock wait is not "the database is away" | `l2/tests/test_audit.py`: `test_reads_and_the_ready_check_go_on_while_eight_changes_wait_for_the_audit_service`, `test_a_change_that_waits_too_long_for_a_lock_is_told_to_try_again_and_no_connection_is_dropped`; unit `tests/test_db.py`: `test_changes_that_wait_leave_connections_for_reads`, `test_by_default_a_connection_is_kept_for_reads`, `test_a_lock_or_time_limit_is_answered_as_try_again_and_every_connection_is_kept`, `test_a_time_limit_on_a_connection_that_is_gone_is_still_database_unavailable` |
| a wall scope of the other cell, an unknown one, a union, a pattern, two scopes in one call | `l2/tests/test_walls.py`: `test_a_scope_of_the_other_cell_a_union_and_a_pattern_see_nothing`, `test_two_scopes_in_one_call_get_neither`, `test_a_build_request_of_another_scope_does_not_exist_for_a_session`; unit: `test_a_scope_of_the_other_cell_an_unknown_scope_and_a_union_are_no_scope`, `test_two_wall_scope_parameters_get_neither` |
| a caller not on the route's list | unit: `test_a_caller_that_is_not_on_the_list_of_a_route_is_refused`, `test_every_caller_on_the_list_of_a_route_gets_past_the_list` |
| the deny list asked by any identity but the query API instances | the `test_reg_10_...` tests |
| hand-built approval tokens | unit: `test_a_restriction_is_not_added_with_an_approval_that_is_not_for_exactly_this_change`, `test_two_approval_headers_are_refused`; L2: `test_the_approval_that_added_a_restriction_cannot_remove_one` |
| what the tables refuse whatever the service does | `l2/tests/test_database.py`: `test_the_tables_refuse_a_second_live_build_for_one_projection_and_scope`, `test_the_tables_refuse_what_no_route_does`; `l2/tests/test_restrictions.py`: `test_the_service_role_itself_cannot_delete_rewrite_or_one_person_remove_a_restriction`, `test_a_removed_restriction_is_never_changed_again_even_by_the_owner_role` |
| the database away | unit `tests/test_db.py`; phase step 3 |
| start-up | `tests/test_start.py`, `tests/test_release.py`; `l2/tests/test_database.py`: `test_a_start_stops_when_an_applied_migration_was_changed`, `test_a_start_stops_when_the_slot_count_was_lowered_on_a_used_database`, `test_a_start_stops_with_a_plain_sentence_when_the_database_password_is_wrong`; `l2/tests/test_first_start.py`: `test_the_image_as_the_platform_builds_it_today_starts_and_serves_no_route` |

## Not tested here

- `checks/stack.sh` against the full stack (project `ifp`): only against the throw-away project.
- DBP-10, DBP-11, DBP-12 (level L4).
- The real `audit-service`: the tests use the stand-in `l2/fake_audit.py`. The stand-in keeps
  an idempotency key for as long as it runs; the real service keeps it for 120 seconds.
- A deadlock and a statement over its time limit with the real database (SQLSTATE 40P01,
  57014): tested without a server (`tests/test_db.py`) only; the lock wait (55P03) is tested
  with the real database.

## Branch 44 (drawing 07: the membership record), settled to one pool in branch 54

Cases REG-19, REG-22, REG-23, REG-25a, REG-26 to REG-33 of `docs/test-plans/registry-api.md`.
Migration `0002_neo4j_pool_and_membership.sql` (branch 44) added `reg.build_membership`,
`reg.build_member_set` and, for the migration from Ontop, a second pool; migration
`0003_one_pool.sql` (branch 54) moved `graph_slot_no` into `slot_no`, dropped the Ontop rows,
`reg.build.graph_slot_no` and `reg.slot.pool`, and restored the slot rules of 0001. The settings
`REGISTRY_GRAPH_SLOT_COUNT` and `REGISTRY_ENGINE_<PROJECTION>` and the L2 instance
`registry-api-graph-eu` are gone.

**The L2 fixture's state** (branch 54): every instance says `REGISTRY_SLOT_COUNT=10`
(= `caps.slots_per_cell`). Every build gets its membership record when it gets its slot
(`reg.reserve`, as the builder does around the lock), because every build is loaded into a Neo4j
slot; `reg.problems()` checks that every live and previous build has one.

| Case | Level | Test |
|---|---|---|
| REG-19 one pool of 10 Neo4j slots; `pool` refused everywhere; no `engine` in a claim; a database with more slots stops the start | L1 + L2 | `tests/test_neo4j_pool.py::test_reg_19_*`; `l2/tests/test_neo4j_pool.py::test_reg_19_*`; `l2/tests/test_database.py::test_a_start_stops_when_the_slot_count_was_lowered_on_a_used_database` |
| REG-22 a requested build expires; its slot is released without `pool`; record kept | L1 + L2 | `test_reg_22_*` |
| REG-23 publish needs the slot and the record; `build.switched` with `membership_count`; `replaced` names one slot | L1 + L2 | `test_reg_23_*`; `l2/tests/test_lifecycle.py::test_contract_02_*` |
| REG-25a `REGISTRY_SLOT_COUNT` equals `caps.slots_per_cell` (10 starts; 2, 8, 11, 12 stop the start); the two-pool settings are gone | L1 | `tests/test_start.py::test_reg_25a_*` |
| REG-26 the membership record (once; again unchanged; other ids; unsorted; wrong count or hash; on a live build; on a failed build); no UPDATE/DELETE right | L1 + L2 | `test_reg_26_*` |
| REG-27 restricted membership before, during, after a restriction; unknown build `null` | L1 + L2 | `test_reg_27_*` |
| REG-28 every other caller refused (both routes) | L1 | `test_reg_28_*` |
| REG-29 the answer's shape; no `wall_scope` | L1 | `test_reg_29_*` |
| REG-30 the builder still cannot read restrictions | L1 | `test_reg_30_*` |
| REG-31 a retired build keeps its record, answered `true`/`false` | L1 (grants) + L2 | `test_reg_31_*` |
| REG-32 the membership table in the platform-db store search | L4 | `tests/wall` part 5 (NW-19) |
| REG-33 the migration of branch 54 (moved numbers, Ontop rows gone, columns gone, rules of 0001; a build answering from an Ontop slot stops it, nothing changed) | L1 (text) + L2 | `tests/test_neo4j_pool.py::test_reg_33_*`; `l2/tests/test_one_pool.py::test_reg_33_*` |

Removed in branch 54: `REG-20`, `REG-21`, `REG-24`, `REG-25` (the second pool, the engine per
projection, the switch) - Ontop removed (branch 54). The L1 tests of the engine settings and of
the slots inside the cap per migration state went with them.

Results of branch 54: L1 1057 passed (the image's `test` stage); L2 (`L2_PROJECT=ifp-t13-registry checks/l2.sh`) all steps ok, the main suite 215 passed (11 deselected: the phase steps, each ok).

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- DBP-12: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): the network membership of `platform-db`, covered in substance by the Compose tests and the barrier suite, not by this id.
