# Test plan: query-api

Full plan: `docs/test-plans/query-api.md` (QRY-01 to QRY-31) and the cases of
`docs/contracts/api/query-api.md`, section 14 (here "case n").

| Level | Command (from the repository root) | Where |
|---|---|---|
| L1 | `docker build -f services/query-api/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .` | `tests/` |
| L2, L3 | `sh services/query-api/checks/l2.sh` | `l2/tests/test_stack.py`, steps of `checks/l2.sh` |
| L3 on the running platform | `sh services/query-api/checks/slice_check.sh` (`COMPOSE="docker compose -p <project>"`) | `checks/slice_check.py` |

## Branch 18: the acceptance cases

| Id | Level | Test | State |
|---|---|---|---|
| QRY-01 | L3 | `test_qry_01_06_the_slice_check_as_the_platform_runs_it` (the slice check: real Keycloak sign-in, real session-service, the real slice build on a real slot), `test_qry_01_the_facts_equal_an_independent_computation_over_the_record_and_are_audited` (the facts against `rec.factor_exposure` read as its owner; the `query.opened`/`query.closed` pair in `aud.event`); on the running platform `checks/slice_check.sh`. In small (L1): `test_case_1_38_the_slice_answers_a_signed_envelope_with_eight_facts` | pass |
| QRY-02 | L1 | `test_qry_02_the_envelope_verifies_and_one_changed_byte_does_not` | pass |
| QRY-03 | L1 | `test_qry_03_case_10_a_body_that_names_what_the_token_owns_is_refused`, `test_qry_03_the_build_is_looked_up_with_the_tokens_scope`; L3 in `test_qry_04_05_07_refusals_on_the_stack` | pass |
| QRY-04 | L1 | `test_qry_04_case_5_assertion_missing_wrong_audience_replayed_expired_unknown`, `test_ask_service_may_not_call_a_template`; L3: the `wall-tests` identity | pass |
| QRY-05 | L1 | `test_qry_05_case_6_session_missing_bad_expired_other_cell_keycloak_steward`, `test_case_7_an_agent_presenting_another_agents_session`, `test_step_3_a_session_of_another_kind`; L3: a real Keycloak token | pass |
| QRY-06 | L3 | the phases `close` and `closed` of the slice check (401 `session_closed` after session-service closed it); L1: `test_case_8_closed_session_and_session_service_down`; L2 step 8: session-service stopped | pass |
| QRY-07 | L1 | `test_qry_07_case_9_another_contracts_template_and_an_unknown_name`; L3: a Research template with a Risk session | pass |
| QRY-08 | L1 | `test_qry_08_case_11_a_value_the_encoder_refuses_never_reaches_the_slot` (17 values), `test_qry_08_the_query_that_reaches_ontop_has_the_templates_shape_only`, `test_a_body_that_is_not_one_json_object_is_refused_after_query_opened`; L3: an injection on the stack | pass |
| QRY-09 | L1 | `test_qry_09_case_14_no_build_for_a_fixed_time_pair`, `test_case_14_a_fixed_time_pair_with_its_build_is_answered`, `test_case_14_latest_without_a_build_credential_file_removed_no_slot_slot_idle`; L2 step 8: the slot stopped | pass |
| QRY-10 | L1 | `test_qry_10_case_15_a_build_older_than_the_contract_allows` | pass |
| QRY-11 | L1 | `test_qry_11_case_17_audit_down_before_the_request`, `test_case_17_audit_down_after_query_opened_no_envelope_leaves`; L2 step 8: audit-service stopped | pass |
| QRY-12 | L2 | `test_qry_12_case_13_a_registry_that_points_at_a_build_of_another_scope` (a registry stand-in with true and with lying labels; the real build of eu-m002 on serving-db; the alarm in the log; `query.closed` with `outcome = error` in the real trail), `test_case_13_the_build_identity_row_was_altered` (step 7); L1: `test_qry_12_case_13_*`, `test_case_13_*` | pass |
| QRY-14 | L3 | `test_qry_14_case_18_a_restriction_removes_the_fact_and_sets_the_standing_notice` (a restriction added and removed at the real registry with an approval token); L1: `test_qry_14_case_18_*`, `test_a_restricted_subject_removes_its_fact` | pass |
| QRY-20 | L1 | `test_qry_20_case_9_only_the_own_openapi_document_and_tool_list`; L3 in `test_qry_04_05_07_refusals_on_the_stack` | pass |
| QRY-27 | L3 | REST part: `test_qry_27_generated_requests_against_the_openapi_document_rest_part`, for the five agent contracts in all eight EU scopes with a build: valid requests, unknown field, not an object, a parameter missing, of the wrong type, breaking its pattern; no 5xx, every 200 an envelope of the document's schema that verifies, every error the standard body. The platform operations and the other-region form: `test_qry_27_platform_operations_and_the_other_region_form` | REST part pass; the rest expected to fail until 26, 27, 34 |
| QRY-31 | L1, L2 | `test_qry_31_release_loaded_carries_the_fingerprints_of_the_baked_files` (L1, with the retry), `test_qry_31_release_loaded_carries_the_fingerprint_of_the_baked_files` (L2, in `aud.event`); step 9: written once audit-service comes back | pass |

## Other cases of the contract (section 14) covered now

| Case | Test |
|---|---|
| 1, 38 | `test_case_1_38_the_slice_answers_a_signed_envelope_with_eight_facts` |
| 8 | `test_case_8_closed_session_and_session_service_down`; L2 step 8 |
| 12 | `test_case_12_the_portfolio_of_another_wall_gives_no_facts` (L1), `test_case_12_the_portfolio_of_another_wall_gives_no_facts_and_no_marker` (L3) |
| 13 | L1 and L2 as QRY-12; `test_case_13_the_slots_ask_answers_false`; `test_a_slot_that_was_re_pointed_is_asked_once_more_after_a_new_look_up` |
| 14 | as QRY-09 |
| 16 | `test_case_16_policy_says_no_and_policy_stopped`; L2 step 8 |
| 17 | as QRY-11 |
| 18 | as QRY-14 |
| 25 | `test_case_25_more_rows_than_the_limit` |
| 26, 33 | `test_case_26_33_restriction_check_lists_the_restricted_facts`, `test_case_26_restriction_check_refusals` |
| 30 (in small) | `test_case_30_logs_and_audit_fields_hold_no_parameter_or_fact_value`; L2 step 10 |
| 35 | `test_case_35_translated_sql_without_stored_sql_does_not_start` |
| 36, 40 | `test_case_36_40_written_forms_of_decimals_and_moments`; the slice's `0.00` |
| 37, 39 (ordinary session) | `test_case_37_a_total_in_an_ordinary_session_names_no_entity`, `test_case_39_a_total_with_a_label_outside_its_list_or_an_address_is_refused_whole` |
| the slot's refusals | `test_the_slots_refusals_become_the_codes_of_this_service` |
| start | `tests/test_start.py`: keys, generated files, engine, defaults, the image's files, the slice check's expected answer against the builder's test form |
| any start order | L2 step 9 |
| stop | L2 step 11: exit code 0 |

## Expected to fail until a later branch

Written in `tests/test_later_branches.py` (strict `xfail`) and in `l2/tests/test_stack.py`.

| Id / case | Until |
|---|---|
| QRY-13, QRY-15, QRY-18, QRY-19, QRY-28, cases 2, 3, 19, 21, 22 | 26 `feat/access-query-api-mcp-and-platform-ops` |
| QRY-29, case 34 | 26, and a compiler run with `--translate` (no committed template has `translated_sql`) |
| QRY-22, case 23 | 27 `feat/serving-builds-on-request` |
| QRY-16, QRY-17, case 20 | 30 `feat/stream-ticks-and-live-db` |
| QRY-24, cases 28, 31 | 31 `feat/steward-route-and-oversight` |
| QRY-21 | 32 `feat/portal-history-and-reopen` |
| case 29, 32; QRY-27 for `*/other-region` | 34 `feat/xregion-broker` |
| QRY-23, QRY-30 (full), QRY-27 for every contract in `contract-tests` | 35 `feat/proof-barrier-and-contract-tests` |

## Branch 33: the systems instance

| Id | Level | Test | State |
|---|---|---|---|
| QRY-25 | L1; L3, L4 in `systems/` | `tests/test_systems.py::test_qry25_case27_the_sample_system_calls_its_operations` (both operations: a signed envelope of `systems-query` that verifies, the ops build of `eu-public`, the build looked up and the slot asked by `systems-query`, `query.opened` with the session token and `caller` `sys-sample-dashboard`, its `query.closed` pair), `test_qry25_the_envelope_key_through_the_systems_path_verifies_the_envelope`; L3 `services/sample-system/checks/l3.sh` (the real stack through the door, the events in `aud.event`); L4 `services/sample-system/checks/stack_check.sh` | L1 pass; L3/L4 not run yet - integration |
| QRY-26 | L1; L3 in `systems/` | `test_qry26_the_systems_token_without_its_assertion` (no assertion, an assertion in the system's name signed with another key, another identity with the system's token), `test_qry26_a_token_with_a_walled_scope` (`eu-m001`, `eu-rl01`, `eu-all`: 401 `session_invalid`, nothing reaches the registry or the slot) | L1 pass; L3 not run yet - integration |
| case 27 | L1 | `test_case27_an_agent_token_or_another_holder`, `test_case27_d6_nothing_but_the_systems_own_operations` (a third operation of ops, the agent contracts, `steward/sparql`, the platform operations, `restriction_check`, `other-region`: 404 `not_found`, no `query.opened`). Note: with the allow-list `sys-*` and check 6, an agent token is refused before step 3 (`session_kind_not_allowed` cannot be reached with a valid holder) | pass |
| api-door D6, D7 (the service's part) | L1 | the same tests; `test_the_envelope_key_needs_a_systems_assertion_and_nothing_else` | pass |
| D3 (MCP metadata), MCP tool list of `sys-sample-dashboard` | L1 | `test_d3_*`, `test_the_mcp_tool_list_of_the_systems_contract` | expected to fail until 26 |

Also in `tests/test_systems.py`: readiness of the systems mode, its own OpenAPI document only,
a closed session, the exact policy input, parameters refused before the slot, the start (the
instance serves only the system contracts; `app.main` builds it; without its envelope key it
does not start).

### Runs of branch 33

| Level | Command | Result |
|---|---|---|
| L1 | `docker build -f services/query-api/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp-t33/python-base .` | 205 passed, 14 xfailed (12 of other branches, 2 of `test_systems.py` until 26) |
| L2, L3 | `sh services/query-api/checks/l2.sh` (agents instance, unchanged), `sh services/sample-system/checks/l3.sh` (the systems instance behind the door) | not run yet - integration |

## The skeleton cases (kept)

`tests/test_skeleton.py`: the settings cases for all four modes; health, 501 and the request id
for the two modes that are still stubs (steward, xregion).
