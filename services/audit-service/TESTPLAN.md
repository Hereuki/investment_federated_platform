# Test plan: audit-service

Full plans: `docs/test-plans/audit-service.md` (AUD), `docs/test-plans/db-audit.md` (DBA),
`docs/contracts/api/audit-service.md` section 10 (cases 1 to 35).

## Where the tests run

| Form | What is real | How to run |
|---|---|---|
| unit | the service code; a store in memory with the rules of the database, a stand-in for `audit-anchor`, keys in the layout `keys-init` writes | `docker build -f services/audit-service/Dockerfile --build-context ifp/python-base=docker-image://<base image> --target test .` |
| L2 | PostgreSQL 18 with the first-start scripts of `deploy/db/audit/`, `volumes-init`, `keys-init`, `audit-anchor` at 64 MiB without swap, two instances of `audit-service` on one database | `sh services/audit-service/checks/l2.sh` |

A test with the fixture `h` runs in both forms with the same code: in the unit form through
the application in memory, in the L2 form over HTTP against the running service, with the
command line as a process of its own. A test with `unit` or `l2` runs in that form only.
In the tables: **both**, **unit**, **L2**; **script** means a part of `checks/l2.sh`.

Files: `tests/test_events.py`, `test_answers.py`, `test_erasure_lookup.py`,
`test_anchor_verify.py` (both forms and unit), `test_l2.py` (L2 only), `l2_writer.py` (the
writer process of AUD-20), `l2_steps.py` (single steps for the script), `support.py` and
`harness.py` (shared).

## Cases of the test plan (AUD)

| Id | Test | Form |
|---|---|---|
| AUD-01 | `test_aud_01_hundred_events_from_different_services_verify_reports_intact`; `test_case_01_three_events_seq_hash_and_zero_prev_hash` | both; unit |
| AUD-02 | `test_aud_02_aud_19_changed_and_deleted_event_are_found_by_verify` (rows changed and deleted as superuser); `test_case_04_aud_02_changed_event_row_is_chain_broken_at_that_seq`, `test_case_05_aud_02_deleted_event_row_is_seq_gap` | L2; unit |
| AUD-03 | `test_aud_03_a_rewritten_consistent_chain_is_a_mismatch_with_the_anchor`; `test_aud_03_a_consistent_but_different_chain_is_a_mismatch_with_the_anchor` | L2; unit |
| AUD-04 | `test_dba_07_aud_04_case_03_update_delete_truncate_and_drop_are_refused` | L2 |
| AUD-05 | `test_case_06_aud_05_no_assertion_is_refused_and_audited`, `test_aud_05_caller_not_on_the_list_is_refused_on_every_path`, `test_aud_05_malformed_event_is_refused` | both |
| AUD-06 | `test_dba_09_aud_06_aud_07_payload_rows_are_encrypted_and_hashes_are_keyed`; `test_aud_06_aud_07_stored_rows_hold_no_text_and_no_plain_hash` | L2; unit |
| AUD-07 | the same two tests | L2; unit |
| AUD-08 | `test_case_22_aud_08_owner_reopens_the_answer_in_the_same_wall_scope` | both |
| AUD-09 | `test_case_23_aud_09_barrier_another_person_or_another_wall_scope_gets_not_found`, `test_case_24_aud_09_barrier_assertion_alone_releases_nothing` | both |
| AUD-10 | `test_case_25_26_aud_10_erasing_a_data_subject_makes_the_answer_unreadable_and_keeps_the_chain` | both |
| AUD-11 | `test_case_27_aud_11_erasure_needs_a_valid_two_person_approval` | both |
| AUD-12 | `test_aud_12_case_33_opened_events_without_closed_are_findings` | both |
| AUD-13 | `test_aud_13_release_loaded_from_three_services_keeps_each_fingerprint` | both |
| AUD-14 | `test_case_17_aud_14_filing_gives_a_receipt_with_the_place_in_the_chain` | both |
| AUD-15, AUD-16 | not here: they need `ask-service` and the model path (L3) | - |
| AUD-17 | not here: the network layout of the whole platform (L4) | - |
| AUD-18 | `test_aud_18_case_30_the_anchor_holds_the_chains_last_hash`; check 3 of `checks/stack.sh` | both; script part 4 |
| AUD-19 | `test_aud_02_aud_19_changed_and_deleted_event_are_found_by_verify`, `test_aud_19_head_prints_position_hash_and_newest_anchor`; `docker compose exec audit-service python -m app.cli verify` and `head` | L2, both; script part 3 |
| AUD-20 | `test_aud_20_case_02_writers_in_several_processes_on_two_instances_make_one_chain` (6 processes, 25 events each, two instances); `test_case_02_aud_20_fifty_events_at_once_no_gap_no_duplicate` | L2; unit |
| AUD-21 | `test_aud_21_two_instances_started_together_applied_the_migrations_once`; the count of `migration_applied` log lines | L2; script part 1 |
| AUD-22 | not here: the logs of the whole platform (L4) | - |

## Cases of the database plan (DBA)

| Id | Test | Form |
|---|---|---|
| DBA-01 | `test_dba_01_only_the_audit_roles_and_database_exist` | L2 |
| DBA-02 | restart of `audit-db` on its volume: first-start scripts not run again, same events and last hash, a write works, verify intact | script part 5 |
| DBA-03 | health status of `audit-db` is healthy | script part 1 |
| DBA-04 | `test_dba_04_superuser_cannot_sign_in_over_the_network` | L2 |
| DBA-05 | `test_dba_05_server_version_is_postgresql_18` | L2 |
| DBA-06 | `test_dba_06_audit_writer_inserts_and_selects_an_event` | L2 |
| DBA-07 | `test_dba_07_aud_04_case_03_update_delete_truncate_and_drop_are_refused` | L2 |
| DBA-08 | `test_dba_08_database_holds_no_chain_key_and_no_payload_master_key` | L2 |
| DBA-09 | `test_dba_09_aud_06_aud_07_payload_rows_are_encrypted_and_hashes_are_keyed` | L2 |
| DBA-10 | `test_dba_10_erasure_destroys_the_key_and_changes_no_event_and_no_payload` | L2 |
| DBA-11 to DBA-14 | not here: the whole platform (L4) | - |

## Cases of the contract (section 10)

| # | Test | Form |
|---|---|---|
| 1 | `test_case_01_three_events_seq_hash_and_zero_prev_hash` | unit |
| 2 | `test_case_02_aud_20_fifty_events_at_once_no_gap_no_duplicate`; `test_aud_20_case_02_writers_in_several_processes_on_two_instances_make_one_chain` | unit; L2 |
| 3 | `test_dba_07_aud_04_case_03_update_delete_truncate_and_drop_are_refused` | L2 |
| 4, 5 | `test_case_04_aud_02_changed_event_row_is_chain_broken_at_that_seq`, `test_case_05_aud_02_deleted_event_row_is_seq_gap`, `test_aud_02_aud_19_changed_and_deleted_event_are_found_by_verify` | unit; L2 |
| 6 | `test_case_06_aud_05_no_assertion_is_refused_and_audited`, `test_case_06_bad_assertion_is_refused_and_audited`, `test_case_06_assertion_of_the_other_cell_is_refused_and_audited` | both |
| 7 | `test_case_07_caller_may_not_write_this_event_type` | both |
| 8 | `test_case_08_query_opened_needs_a_valid_session_token` | both |
| 9 | `test_case_09_ids_that_differ_from_the_token_are_refused` | both |
| 10, 11 | `test_case_10_closed_events`, `test_case_11_closed_event_needs_no_session_and_copies_the_ids` | both |
| 12 | `test_case_12_fields_must_be_content_free`, `test_case_12_fields_may_hold_counts_codes_and_identifiers` | both |
| 13, 14 | `test_case_13_payload_needs_a_person_or_system_as_actor`, `test_case_14_payload_over_the_limit_and_too_many_payloads` | both |
| 15 | `test_case_15_same_idempotency_key_twice_is_one_event` | both |
| 16 | `test_case_16_payload_with_two_subjects_needs_both_shares` | unit |
| 17 to 21 | `test_case_17_...`, `test_case_18_...`, `test_case_19_...`, `test_case_20_...`, `test_case_21_...` in `test_answers.py` | both |
| 22 to 24 | `test_case_22_...`, `test_case_23_...` (two tests), `test_case_24_...` in `test_answers.py` | both; one unit |
| 25 to 28 | `test_case_25_26_...`, `test_case_26_...`, `test_case_27_...`, `test_case_28_...` in `test_erasure_lookup.py` | both |
| 29, 29a | `test_case_29_look_up_needs_a_steward_and_respects_the_wall_scope`, `test_case_29_search_filters_pages_and_refuses_unknown_parameters`, `test_case_29a_barrier_restriction_and_approval_events_are_for_the_compliance_function` | both |
| 30 | `test_aud_18_case_30_the_anchor_holds_the_chains_last_hash`, `test_case_30_anchor_after_n_events_and_no_anchor_for_anchor_written_alone`, `test_case_30_anchor_after_n_seconds` | both; unit |
| 31 | `test_case_31_audit_anchor_down_events_are_accepted_and_readiness_says_so`, `test_anchor_retry_waits_ten_seconds`; `audit-anchor` really stopped | unit; script part 6 |
| 32 | `test_case_32_audit_db_down_every_route_answers_audit_unavailable` | unit |
| 33 | `test_aud_12_case_33_opened_events_without_closed_are_findings` | both |
| 34 | in `services/audit-anchor/tests/test_anchor.py` | unit of `audit-anchor` |
| 35 | `test_case_35_own_release_loaded_exists_after_the_start` | both |

## Tests of this branch where a check could be bypassed

| What is tried | Test | Form |
|---|---|---|
| a forged assertion (signed with another service's key) | `test_forged_assertion_signed_with_another_service_key_is_refused` | both |
| a replayed assertion | `test_replayed_assertion_is_refused_the_second_time` | both |
| an assertion for another path, method or audience | `test_assertion_for_another_path_method_or_audience_is_refused` | both |
| a caller that is not on the list (it has a real key pair) | `test_aud_05_caller_not_on_the_list_is_refused_on_every_path` | both |
| an event or an assertion for the other cell | `test_case_06_assertion_of_the_other_cell_is_refused_and_audited` | both |
| a forged session token, one signed by another service, one of the other cell | `test_forged_or_foreign_session_token_is_refused` | both |
| a release with a token of another cell or for another service | `test_release_with_a_token_that_is_not_for_this_service_or_this_cell` | both |
| one person, two wall scopes | `test_two_wall_scopes_of_one_person_keep_their_answers_apart` | both |
| nothing is decrypted for a refused release | `test_case_23_barrier_nothing_is_decrypted_for_a_refused_release` | unit |
| the same event id twice; the caller's own `event_id` and `event_time` | `test_event_time_and_event_id_are_set_by_the_service_not_the_caller`; the unique index in `test_database_refuses_an_event_that_does_not_continue_the_chain` | both; L2 |
| a chain fork under really concurrent writers | `test_aud_20_case_02_writers_in_several_processes_on_two_instances_make_one_chain` | L2 |
| an event written past the service that does not continue the chain | `test_database_refuses_an_event_that_does_not_continue_the_chain` | L2 |
| two instances anchor the same head | `test_two_instances_that_anchor_the_same_head_write_one_row` | unit |
| a crash after the event's commit and before its anchor | `test_crash_after_the_commit_of_an_event_and_before_its_anchor_is_anchored_by_the_next_start`; both instances really killed | unit; script part 6 |
| a crash after `audit-anchor` acknowledged a line and before the row was committed | `test_crash_after_the_anchor_line_and_before_the_commit_is_reported_then_repaired`; both instances really killed while the chain lock is held | unit; script part 7 |
| a tampered anchor file; a truncated anchor file | `test_tampered_and_truncated_anchor_file_is_found_by_verify`; `test_tampered_or_truncated_anchor_file_is_reported` | L2; unit |
| a payload that names a person whose key was erased | `test_case_28_new_payload_about_an_erased_subject_is_stored_unreadable` | both |
| an approval used twice, by one person only, for another subject, expired | `test_case_27_aud_11_erasure_needs_a_valid_two_person_approval` | both |
| an erasure without a steward session or from another service | `test_erasure_needs_a_steward_session_and_the_oversight_service` | both |
| a write that fails half way | `test_failed_write_rolls_back_event_payloads_and_keys` | unit |
| a broken chain tail at start | `test_chain_tail_broken_at_start_is_shown_and_events_are_still_accepted` | unit |
| a missing key file, wrong settings, no database | `test_missing_key_file_stops_the_start_with_a_plain_message`, `test_wrong_settings_stop_the_start`, `test_command_line_without_settings_or_database_could_not_run` | unit |
| the first request after a restart of the database | "audit-service writes again after the restart of its database" | script part 5 |

## The slice check

`checks/stack.sh` (header: what it checks). In `checks/l2.sh`, part 4, it runs against the
L2 project six times: inside running containers and in one-off containers (every check
holds), and four times where a check cannot hold and the script must say FAIL and why: a
wall scope that is not registered, a caller that may not write the event, a signer without
the session key, and `audit-anchor` stopped. Against the whole platform it
is run by whoever has the platform up; the service names `audit-service-<cell>`,
`ask-service-<cell>` and `session-service-<cell>` are its defaults there.
