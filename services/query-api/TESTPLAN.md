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
| QRY-08 | L1 | `test_qry_08_case_11_a_value_the_encoder_refuses_never_reaches_the_slot` (17 values), `test_qry_08_what_reaches_the_slot_is_the_template_id_and_the_bound_parameters_only`, `test_a_body_that_is_not_one_json_object_is_refused_after_query_opened`; L3: an injection on the stack | pass |
| QRY-09 | L1 | `test_qry_09_case_14_no_build_for_a_fixed_time_pair`, `test_case_14_a_fixed_time_pair_with_its_build_is_answered`, `test_case_14_latest_without_a_build_credential_file_removed_no_slot_slot_idle`; L2 step 8: the slot stopped | pass |
| QRY-10 | L1 | `test_qry_10_case_15_a_build_older_than_the_contract_allows` | pass |
| QRY-11 | L1 | `test_qry_11_case_17_audit_down_before_the_request`, `test_case_17_audit_down_after_query_opened_no_envelope_leaves`; L2 step 8: audit-service stopped | pass |
| QRY-12 | L2 | `test_qry_12_case_13_a_registry_that_points_at_a_build_of_another_scope` (a registry stand-in with true and with lying labels; the real build of eu-m002 on serving-db; the alarm in the log; `query.closed` with `outcome = error` in the real trail), `test_case_13_the_build_identity_row_was_altered` (step 7); L1: `test_qry_12_case_13_*`, `test_case_13_*` | pass |
| QRY-14 | L3 | `test_qry_14_case_18_a_restriction_removes_the_fact_and_sets_the_standing_notice` (a restriction added and removed at the real registry with an approval token); L1: `test_qry_14_case_18_*`, `test_a_restricted_subject_removes_its_fact` | pass |
| QRY-20 | L1 | `test_qry_20_case_9_only_the_own_openapi_document_and_tool_list`; L3 in `test_qry_04_05_07_refusals_on_the_stack` | pass |
| QRY-27 | L3 | REST part: `test_qry_27_generated_requests_against_the_openapi_document_rest_part`, for the five agent contracts in all eight EU scopes with a build: valid requests, unknown field, not an object, a parameter missing, of the wrong type, breaking its pattern; no 5xx, every 200 an envelope of the document's schema that verifies, every error the standard body. The platform operations of 26: `test_qry_27_the_platform_operations_answer_envelopes_of_the_documents_schema`. The other-region form: `test_qry_27_platform_operations_and_the_other_region_form` (`request_build` is left out there: step 7b) | REST part and the operations of 26 pass; the other-region form expected to fail until 34 |
| QRY-21 | L1, L3 | The query API's half (branch 32): `tests/test_reopen.py`: restriction_check with the reopen session ask-service opens (no run, conversation, turn or question hash): the owner's stored envelope is checked (200, audited as a query of that session); a cited fact restricted since is named, the entity never; an envelope of another wall scope 403 `envelope_foreign_session`; only ask-service may ask; no `/v1/<contract>/reopen_answer` exists (404). "Another person with the same wall scope" is refused by audit-service itself (AUD-09) and at L3 in `services/ask-service/l3/tests/test_slim.py::test_qry21_aud08_aud09_*` | L1 pass; L3 pass (integration of phase D, services/ask-service/checks/l3.sh) |
| QRY-31 | L1, L2 | `test_qry_31_release_loaded_carries_the_fingerprints_of_the_baked_files` (L1, with the retry), `test_qry_31_release_loaded_carries_the_fingerprint_of_the_baked_files` (L2, in `aud.event`); step 9: written once audit-service comes back | pass |

## Branch 26: the acceptance cases

L1 tests in `tests/test_mcp_and_platform.py`, L2/L3 in `l2/tests/test_platform_mcp.py` (steps 3a,
3b and 7 of `checks/l2.sh`), L4 in `agents/_runtime/checks/teams/stack_check.sh`.

| Id | Level | Test | State |
|---|---|---|---|
| QRY-13 | L2 | `test_qry_13_semantic_search_and_series_at_on_another_scopes_build` (the test registry with true and lying labels, the real build of eu-m002: 409, `query.closed` `error` in the real trail, the alarm `form sql` in the log of `query-api-fakereg-eu`); L1 `test_qry_13_*` (the embedding server and the build's search never asked) | pass |
| QRY-15 | L3 | `test_qry_15_a_search_for_the_m002_marker_in_m001_never_returns_it` (the real embedding server; the same text finds the marker chunk in eu-m002); L1 `test_qry_15_*` | pass |
| QRY-18 | L4/L3 | `test_qry_18_case_3_the_tool_list_is_the_contract_and_its_rest_operations` (five contracts: `tools/list` = the generated file = the OpenAPI operations with equal schemas); L1 for every agent contract; L4 step 5b (ARS-10, AOP-09) | pass |
| QRY-19 | L4/L3 | `test_qry_19_case_2_rest_and_mcp_give_the_same_facts_with_the_official_client`, `test_ars_09_*`; L1 for the slice and the three platform operations; L4 step 5b (the agent's own MCP client and REST) | pass |
| QRY-28 | L3 | `test_qry_28_case_22_entries_of_m002_and_rl01_are_absent_in_m001` (the real catalog); L1 `test_qry_28_*` | pass |

Other cases of branch 26: case 2, 3 (as QRY-18, 19); case 19 (`test_case_19_*`, L1 and L3 with
a real restriction at the registry); case 21 (`test_case_21_*`, L1 and L3: `48.20` EUR on
2026-12-18); case 22 (`test_case_22_*`); QRY-27 for the platform operations
(`test_qry_27_the_platform_operations_answer_envelopes_of_the_documents_schema`, eight scopes);
`api/embedding.md` cases 4b, 5, 6, 7 (L1 `test_embedding_answers_and_failures`,
`test_case_7_*`) and 11 (L3 `test_embedding_case_11_relevance_on_the_demo_data`); ARS-06, ARS-09
(L3); AOP-04 (L3: the stale list of eu-public, printed by `checks/l2.sh`); the MCP refusals of
5.2 (`test_steps_1_to_4_*`, `test_an_mcp_method_header_*`, `test_another_protocol_revision_*`,
`test_case_9_*`, `test_the_other_region_tool_*`), the metadata document of 5.4.

## Other cases of the contract (section 14) covered now

| Case | Test |
|---|---|
| 1, 38 | `test_case_1_38_the_slice_answers_a_signed_envelope_with_eight_facts` |
| 8 | `test_case_8_closed_session_and_session_service_down`; L2 step 8 |
| 12 | `test_case_12_the_portfolio_of_another_wall_gives_no_facts` (L1), `test_case_12_the_portfolio_of_another_wall_gives_no_facts_and_no_marker` (L3) |
| 13 | L1 and L2 as QRY-12; `test_case_13_the_registry_points_at_a_build_of_another_scope`; `test_a_slot_that_was_re_pointed_is_asked_once_more_after_a_new_look_up` |
| 14 | as QRY-09 |
| 16 | `test_case_16_policy_says_no_and_policy_stopped`; L2 step 8 |
| 17 | as QRY-11 |
| 18 | as QRY-14 |
| 25 | `test_case_25_more_rows_than_the_limit` |
| 26, 33 | `test_case_26_33_restriction_check_lists_the_restricted_facts`, `test_case_26_restriction_check_refusals` |
| 30 (in small) | `test_case_30_logs_and_audit_fields_hold_no_parameter_or_fact_value`; L2 step 10 |
| 36, 40 | `test_case_36_40_written_forms_of_decimals_and_moments`; the slice's `0.00` |
| 37, 39 (ordinary session) | `test_case_37_a_total_in_an_ordinary_session_names_no_entity`, `test_case_39_a_total_with_a_label_outside_its_list_or_an_address_is_refused_whole` |
| the slot's refusals | `test_the_slots_refusals_become_the_codes_of_this_service` |
| start | `tests/test_start.py`: keys, generated files, the one engine (`engine` `neo4j` in `start_prepared`), defaults (`SLOT_URL_TEMPLATE`), the image's files, the slice check's expected answer against the builder's test form |
| any start order | L2 step 9 |
| stop | L2 step 11: exit code 0 |

## Branch 27: `request_build` (QRY-22, case 23)

| Id | Level | Test | State |
|---|---|---|---|
| QRY-22, case 23 | L1 | `tests/test_request_build.py`: first call 202 `queued` and `build.requested` (`test_qry_22_case_23_the_first_call_...`); the same pair again, same `request_id`, no second event; above the daily cap 429 `queue_cap_reached` (another person still may); no free slot 503 `no_free_slot`; 422 for a future `known_at`, `as_of` after its date, another form of the time, a field of the token; by `ask-service` 202; the session's own time pair does not matter; once the build is live 200 `done`; `refusal_code` from the refusal or the failure; policy says no; another contract 404; not the holder 403; audit down; registry down or answering nonsense; no time value in a log line or an audit field | pass |
| QRY-22 | L3 | `l2/tests/test_builds_on_request.py` (marker `builds`, step 7b of `checks/l2.sh`): queued, followed to `done`, answered from the temporary build in a spare slot with the earlier figure (P1: 4.0), structural tests only, `expires_at` = `live_at` + 24 h; a client build that leaves out `internal.engagements`; two more pairs then a fourth: 429; the restated pair answers 4.2; the other is refused at claim with `no_free_slot`; every build expired again, two idle slots | pass (integration of phase D, step 7b) |
| QRY-22 | L4 | `services/ask-service/checks/build_on_request_check.sh` on the full stack (ARK-08 through ask-service) | pass (integration of phase D, full stack `ifp-main`) |
| QRY-22 over MCP | L1 | `test_qry_22_request_build_as_an_mcp_tool_runs_the_same_steps` (integration of 26 and 27) | pass |

## Branch 30: `latest_value`

| Id / case | Level | Test | State |
|---|---|---|---|
| QRY-16 over MCP | L1 | `test_qry16_latest_value_as_an_mcp_tool_gives_the_same_fact` (integration of 26 and 30) | pass |
| QRY-16, case 20 | L1 | `tests/test_latest_value.py::test_qry16_*`: one live fact (statement, subject, values, provenance, `live: true`), the audit pair; a fixed time pair 409 `live_needs_latest` before anything is read | pass |
| QRY-17, case 20 | L1 | `test_qry17_*`, `test_case_20_*`: the mark behind M-EU-002 from eu-m001 gives no fact; the mark of M-EU-001 in eu-m001 one fact, in eu-public none; the walls passed to live-db are the token's | pass |
| branch 39, cross_region false | L1 | `test_agents.py::test_a_total_that_stays_in_its_cell_has_no_other_region_path`: the other-region path of `research/issuer_count` (a total with `cross_region: false`, generated-layout.md 4.4) is 404 `not_found` | pass (L1, branch 39: 426 passed, 2 xfailed; 141 s) |
| more of 6.3 | L1 | absent series; the walls checked in code; restriction; DBL-14 (live-db down: 503 `live_db_unavailable`, a template still answered); `freshness_ok` false for an old value (ATR-07); parameters outside the schema; the probe; no live build; ask-service and another contract refused; decimals; the walls literal; the reader made from the settings | pass |
| QRY-16, QRY-17, TIN-12, DBL-14 on the platform | L4 | `services/tick-ingest/checks/stack_check.sh`, steps 3 and 5 (the real live-db under row-level security) | pass (integration of phase D, full stack `ifp-main`) |

## Branch 31: the steward instance

| Id | Level | Test | State |
|---|---|---|---|
| QRY-24, case 28 | L1 | `tests/test_steward.py::test_qry_24_case_28_*`, `test_case28_*` (on the stand-ins of the four steward instances: rows behind no wall only and no `WALLMARK-`; all walls without the claim 403; with an approved session, or a compliance officer's, every row from the all-walls copy; any caller but `oversight-service` 403 `caller_not_allowed`), and the steps around them (restriction filter, limit, body shape, the instances' refusals, the instances, registry and audit stopped, a closed session, an agent session) | pass |
| QRY-24 | L3 | `services/oversight-service/checks/stack_check.sh` steps "console": through ask-service and oversight-service against the real Neo4j steward instances, without and with an approved all-walls window | not run in branch 54 (needs the full stack; the standard gate) |
| case 31 | L1 | `tests/test_steward.py::test_case31_*`: the list for a compliance officer's session (`state` active and all), the barrier for a data steward (403 `oversight_session_required`, the registry not asked) | pass |

L1 result of branch 31: `docker build -f services/query-api/Dockerfile --target test .`: 258 passed, 12 xfailed
(branches 26, 27, 30, 32, 33, 34) in 72 s.

Removed in branch 54: the read-only check of a steward SPARQL query (`tests/test_sparql_check.py`)
and the SPARQL form of QRY-24 and case 28 - Ontop removed (branch 54).

## Expected to fail until a later branch

Written in `tests/test_later_branches.py` (strict `xfail`) and in `l2/tests/test_stack.py`.

| Id / case | Until |
|---|---|
| case 29, 32; QRY-27 for `*/other-region` (and the MCP tool `<op>__other_region`) | 34 `feat/xregion-broker` |
| QRY-23, QRY-30 (full), QRY-27 for every contract in `contract-tests` | done in 35: QRY-23 is a named case of `tests/wall/check.sh` part 2 (both cells), QRY-30 its part 6 (the four instances' logs, both cells), QRY-27 through the systems door `tests/contract/` (`contract-tests-<cell>`: the one document served there; the five agent contracts are not served at the door and keep their QRY-27 here, in L2): all pass |

## Branch 33: the systems instance

| Id | Level | Test | State |
|---|---|---|---|
| QRY-25 | L1; L3, L4 in `systems/` | `tests/test_systems.py::test_qry25_case27_the_sample_system_calls_its_operations` (both operations: a signed envelope of `systems-query` that verifies, the ops build of `eu-public`, the build looked up and the slot asked by `systems-query`, `query.opened` with the session token and `caller` `sys-sample-dashboard`, its `query.closed` pair), `test_qry25_the_envelope_key_through_the_systems_path_verifies_the_envelope`; L3 `services/sample-system/checks/l3.sh` (the real stack through the door, the events in `aud.event`); L4 `services/sample-system/checks/stack_check.sh` | L1 pass; L3 pass (integration of phase D); L4 not run yet |
| QRY-26 | L1; L3 in `systems/` | `test_qry26_the_systems_token_without_its_assertion` (no assertion, an assertion in the system's name signed with another key, another identity with the system's token), `test_qry26_a_token_with_a_walled_scope` (`eu-m001`, `eu-rl01`, `eu-all`: 401 `session_invalid`, nothing reaches the registry or the slot) | L1 pass; L3 pass (integration of phase D) |
| case 27 | L1 | `test_case27_an_agent_token_or_another_holder`, `test_case27_d6_nothing_but_the_systems_own_operations` (a third operation of ops, the agent contracts, `steward/cypher`, the platform operations, `restriction_check`, `other-region`: 404 `not_found`, no `query.opened`). Note: with the allow-list `sys-*` and check 6, an agent token is refused before step 3 (`session_kind_not_allowed` cannot be reached with a valid holder) | pass |
| api-door D6, D7 (the service's part) | L1 | the same tests; `test_the_envelope_key_needs_a_systems_assertion_and_nothing_else` | pass |
| D3 (MCP metadata), MCP tool list of `sys-sample-dashboard` | L1 | `test_d3_*`, `test_the_mcp_tool_list_of_the_systems_contract` | pass (marks cleared at integration with 26) |

Also in `tests/test_systems.py`: readiness of the systems mode, its own OpenAPI document only,
a closed session, the exact policy input, parameters refused before the slot, the start (the
instance serves only the system contracts; `app.main` builds it; without its envelope key it
does not start).

### Runs of branch 33

| Level | Command | Result |
|---|---|---|
| L1 | `docker build -f services/query-api/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp-t33/python-base .` | 205 passed, 14 xfailed (12 of other branches, 2 of `test_systems.py` until 26) |
| L2, L3 | `sh services/query-api/checks/l2.sh` (agents instance, unchanged), `sh services/sample-system/checks/l3.sh` (the systems instance behind the door) | both pass (integration of phase D: query-api L2/L3 all steps ok, 698 s, query-api-eu 68 MiB of 256) |

## Branch 45: the Neo4j path (QRY-32 to QRY-50)

L1 tests in `tests/test_neo4j.py`. The Neo4j slot supervisor (42) and the registry's membership
route (44) are strict stand-ins there; the compiled Cypher templates (43) are fixtures in the
layout of `generated-layout.md` 7.5 and 7.13. The policy decision for the new kinds is a stand-in
that applies `query.rego`'s cap rule until the bundle is regenerated (the rego itself is tested in
`policy/rego/query_test.rego`, C13-17 and C13-19).

| Id | Level | Test | State |
|---|---|---|---|
| QRY-32 | L1 | `test_qry_32_*`: one engine (branch 54): a served template whose `engines` lacks `neo4j` stops the start (exit 2, `template_engine_missing`); the caps and `graph/deny/<contract>.json` read at start (a missing cap, a deny step without its parameter, a missing deny file: the start stops; the release as it is starts); `SLOT_URL_TEMPLATE`'s default and the check of `{nn}` | pass |
| QRY-33 | L1 in small, L3 | `test_case_1_38_the_slice_answers_a_signed_envelope_with_eight_facts` (the slice on the Neo4j slot stand-in: 8 facts, `engine` `neo4j`); L3: slice check, JFB-06, `slice_browser.sh` | L1 pass; L3 at the gate of branch 54 |
| QRY-34 | L1 (L2 on integration) | `test_qry_34_*`: the request the slot receives (template id, build id, bound parameters only, `timeout_seconds` = `QUERY_TIMEOUT_SECONDS`, no `deny`, audience `slot_identity`); the SQL probe on staging only; a build without a slot 503; re-pointed slot; refused values never reach the slot | L1 pass |
| QRY-35 | L1 (L2 on integration) | `test_qry_35_*`: 45 -> `4.5`, -12 -> `-1.2`, a computed `sum`; `"3.0"` bound as 30; beyond int64 and not exact at the scale: 422; a decimal not a scaled integer: 500 | L1 pass |
| QRY-36 | L1 (L2 on integration) | `test_qry_36_*`: complete; stopped at the budget and at the node cap with the last fact "Stopped at ..., N steps reached."; a bounded traversal over its budget 409 | L1 pass |
| QRY-37 | L1 (L2 on integration) | `test_qry_37_*`: communities marked `derived` with `provenance.walls`; 413 `algorithm_too_large`; 409 `operation_budget_spent`, no fact | L1 pass |
| QRY-38 | L1 in small, L2, L3 | `test_qry_38_*`: two instances on one advisory lock (`hashtextextended('ifp.algorithm.eu', 0)`): 3 s, then 429 `algorithm_busy`; released on the confirmation; without it held 40 s; the serving database down: 503. L2: `checks/lock_check.py` (`checks/compose.lock.yaml`, project `ifp-t45`) on a real PostgreSQL with two unprivileged readers in read-only transactions: 2.9 s then 429, release, the holder's connection gone frees it, another cell's key is another lock. L3 (barrier, the holder killed) | L1 pass; L2 pass (2026-12-25); L3 on integration/phase-h |
| QRY-39 | L1 (L2 on integration) | `test_qry_39_*`: 409 `derived_withheld` (true and null), 200 after the removal; reach and communities keep answering with the deny list | L1 pass |
| QRY-40 | L1 (L2 on integration) | `test_qry_40_*`: stored embedding and derived facts withheld through the membership record; null = listed; a derived fact issued after the restriction stays | L1 pass |
| QRY-41 | L1 in small, L3 | `test_qry_41_in_small_*`: no deny id in the logs or the audit events; L3 on the stack | L1 pass; L3 on integration/phase-h |
| QRY-42 | L1 | `test_qry_42_*`: the session cap and the per-person-per-hour cap: 429 `graph_call_cap_reached`, no slot call; the counts in the policy input | pass |
| QRY-43 | L1 | `test_qry_43_*`: a look-up on Neo4j keeps the output filter, no `deny` | pass |
| QRY-50 | L1 | `test_qry_50_*`: `engine`, `engine_version`, `gds_version`, `slot_identity`, `seed`, `completion_state`, `steps_reached`, `caps` of a look-up, a traversal and an algorithm; no parameter or deny id | pass |
| step 13 | L1 | `test_step_13_*`: the slot's refusals as this service's codes | pass |
| C13-17 with the real opa | L1 | `test_the_real_policy_engine_allows_a_traversal` | expected to fail until integration/phase-h regenerates the bundle |

QRY-44 to QRY-46 are branch 46 (steward mode); QRY-48, QRY-49 the switch branches (and branch 54 on the
settled pool).

L1 result of branch 45: `docker build -f services/query-api/Dockerfile --target test .`: 475 passed, 3 xfailed
(2 until 34, 1 until integration/phase-h).

## The skeleton cases (kept)

`tests/test_skeleton.py`: the settings cases for all four modes; health, 501 and the request id
for the mode that is still a stub (xregion).

## Branch 46: steward mode with Cypher (api/query-api.md 8.2)

`tests/test_steward_cypher.py` (L1; the four steward instances are strict stand-ins, the policy a
recording stand-in):

| Case | Test |
|---|---|
| 28 (Cypher): a query not all-walls; `known_at` = the serving instance's `load_stamp.loaded_at`; the text only in `query.opened` | `test_case28_cypher_a_data_steward_query_on_the_copy_behind_no_wall` |
| 28: `all_walls` without the claim; an approved all-walls session on the all-walls copy | `test_all_walls_without_the_claim`, `test_an_approved_all_walls_session_reads_the_allwalls_copy_unfiltered` |
| 28: `CREATE`, `MERGE`, `SET`, `DELETE`, `CALL db.labels()`, `SHOW TRANSACTIONS`, `USE system ...` | `test_case28_cypher_a_refused_text_is_query_not_allowed` (the supervisor's 422 `cypher_rejected` becomes 422 `query_not_allowed`; the guards themselves: neo4j-supervisor ONT-58 to ONT-82) |
| 28: an agent as caller | `test_case28_cypher_an_agent_as_caller` |
| 31 / the result rule on typed values, recursively, before flattening | `test_the_result_rule_removes_rows_naming_a_restricted_entity`, `test_flattening` |
| the known limit (an id hidden by a string function passes) | `test_the_known_limit_an_id_hidden_by_a_string_function_passes` |
| the restriction list expanded to dependants | `test_the_restriction_list_expanded_to_dependants` - **expected to fail** until the owner decides where the expansion runs for steward copies (open point of 8.2) |
| switch-over by load stamp; hand-over when the chosen instance starts to drain; no ready copy 503 | `test_queries_go_to_the_ready_instance_with_the_newer_stamp`, `test_an_instance_that_starts_to_drain_meanwhile_hands_over`, `test_no_ready_copy` |
| the supervisor's 403, 413, 502, 504 passed on; `limit` + 1; `truncated` after the rule | `test_the_supervisors_codes_are_passed_on`, `test_the_limit_cuts_after_the_result_rule` |
| `STEWARD_NEO4J_URLS`, `STEWARD_ALLWALLS_NEO4J_URLS` | `test_the_steward_instance_settings`: the URLs default to the cell's own instances (api/query-api.md 3); a value that names one instance stops the start; no engine setting (branch 54) |
| the real policy allows `steward_cypher` | `test_the_real_policy_allows_steward_cypher` (the regenerated bundle) | pass |

The envelope fields `engine` and fact `marks` (tokens.md 4.3, 4.4) are written as soon as
`ifp_common.envelope` knows them (branch 45); until then they are left out.

## Branch 54: one engine

The Ontop path is gone from the code: no `QUERY_ENGINE`, no `QUERY_ENGINE_<CONTRACT>`, no
`STEWARD_ENGINE`, no SPARQL `ASK` probe, no `translated_sql`, no `POST /v1/steward/sparql`.
`SLOT_URL_TEMPLATE` names the Neo4j slot and resolves the build's `slot_no` (the registry's one
pool); `GRAPH_SLOT_URL_TEMPLATE` is gone. The shared L1 world (`tests/conftest.py`) is a Neo4j slot
stand-in (`POST /v1/run`, session audience `graph-slot`); the steward world (`tests/test_steward.py`)
the four Neo4j steward instances. `checks/l2.sh` and `compose.test.yaml` run ten Neo4j slots
(`ifp/neo4j-slot`, 2,048 MiB each) in place of the ten Ontop slots; `checks/ont21_check.sh` keeps
only the Neo4j form.

| Level | Command | Result |
|---|---|---|
| L1 | `docker build -f services/query-api/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp-h/python-base .` | 435 passed, 4 xfailed (2 until 34, 1 the steward deny expansion (open point), 1 C13-17 with the real opa) |
| L2, L3 | `sh services/query-api/checks/l2.sh` | not run in branch 54 (a stack of about 30 containers with ten Neo4j slots; it needs the model volume): at the standard gate |

Removed in branch 54: QRY-29 (`test_qry_29_case_34_*`, L1 and L3), contract cases 34 and 35
(`test_case_34_*`, `test_run_translated_*`, `test_case_35_*`), case 46 and the engine-switch tests
of QRY-32 (`test_qry_32_the_topology_switches_*`, `test_qry_32_every_contract_defaults_to_ontop_*`,
`test_qry_32_engine_settings`, `test_systems.py::test_qry_32_*`), the parity of both engines
(`test_qry_34_the_slice_on_neo4j_gives_the_same_facts_*`), `test_case_13_the_slots_ask_answers_false`,
QRY-47 (`test_with_neo4j_the_sparql_path_is_gone`, `test_with_ontop_the_cypher_path_is_gone`), the
steward SPARQL check (`tests/test_sparql_check.py`) and step 3c of `checks/l2.sh` - Ontop removed
(branch 54).

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- QRY-44: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the steward Cypher refusals at L3 (each statement 422 `query_not_allowed`, nothing reaching Neo4j): the guard is tested at L1 (`tests/test_steward_cypher.py` and the L1 forms of the steward cases); the L3 run in a test project with the steward route is not written.
- QRY-48: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): one L4 sweep of every operation of every contract through REST and MCP checking `engine.name` and `engine.slot` against the build's slot: the parity suite (`tests/parity/TESTPLAN.md`) and the switch checks cover the answers, no script checks `engine.slot` for every operation.
- QRY-49: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): `holding_totals` from `xregion-query` on groups of 3 and 7: needs fixture groups on the Risk builds at L4 (the aggregate rules are tested at L1).
