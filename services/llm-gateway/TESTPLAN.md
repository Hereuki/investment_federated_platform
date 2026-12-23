# Test plan: llm-gateway

Full plan: `docs/test-plans/llm-gateway.md` (cases LLM-01 to LLM-34) and the contract's own
cases, `docs/contracts/api/llm-gateway.md`, section 13 (numbered 1 to 28 below as "C<n>").

## How to run

```
docker build -f services/llm-gateway/Dockerfile --target test .     # L1: tests/
sh services/llm-gateway/checks/l2.sh                                 # L2: l2/tests/ in containers
```

Measured once on one machine: L1 127 passed, 15 expected to fail, about 90 seconds of tests;
L2 every step ok, about 4 minutes including the image builds. Branch 28 (the llama route): L1
163 passed, 14 expected to fail (13 of branch 29, 1 the real model in the stack), about 170
seconds of tests.

## L1 (tests/)

| Case | Test | State |
|---|---|---|
| LLM-01 | `test_runs.py::test_llm_01_the_stub_asks_for_a_tool_of_the_contract_and_the_events_come_in_order` | passes |
| LLM-02 | `test_runs.py::test_llm_02_a_valid_envelope_gives_a_final_answer_whose_values_are_in_the_envelope` | passes |
| LLM-03 | `test_runs.py::test_llm_03_unusual_values_come_only_from_the_envelopes` | passes |
| LLM-04 | `test_runs.py::test_llm_04_extra_fields_on_steps_...`, `..._on_tool_results_are_refused` | passes |
| LLM-05 | `test_runs.py::test_llm_05_unsigned_changed_foreign_session_and_foreign_run_envelopes` | passes |
| LLM-06 | `test_runs.py::test_llm_06_an_envelope_signed_with_the_other_cells_key_is_refused` | passes |
| LLM-07 | `test_runs.py::test_llm_07_closed_session_expired_token_other_run_id` | passes |
| LLM-08 | `test_runs.py::test_llm_08_the_audit_client_fails_on_model_opened_the_model_is_not_called` | passes |
| LLM-09 | `test_runs.py::test_llm_09_the_model_call_fails_after_opened`, `..._if_the_closed_event_also_fails_...` | passes |
| LLM-10 | `test_routing.py::test_llm_10_mandate_session_in_the_eu_cell_with_hosted_on_goes_local_only` | passes |
| LLM-11 | `test_routing.py::test_llm_11_no_wall_and_global_rows_only_permits_hosted` | passes |
| LLM-12 | `test_routing.py::test_llm_12_no_wall_but_resident_rows_is_local_only` | passes |
| LLM-13 | `test_routing.py::test_llm_13_allowance_on_walled_session_synthetic_stamps_permit_hosted` | passes (EU gateway with `CELL_SYNTHETIC_DEMO=true`) |
| LLM-14 | `test_routing.py::test_llm_14_allowance_on_but_stamp_not_synthetic_is_local_only` | passes (as LLM-13) |
| LLM-15 | `test_routing.py::test_llm_15_walled_session_with_the_local_route_unavailable` | passes |
| LLM-16 | `test_routing.py::test_llm_16_no_key_the_hosted_route_is_not_configured_and_local_is_used` | passes |
| LLM-17 | `test_routing.py::test_llm_17_route_preview_names_the_route_and_where_it_runs_and_calls_no_model` | passes |
| LLM-18 | `test_runs.py::test_llm_18_only_ask_service_gets_the_answer_of_record` | passes |
| LLM-19 | `test_runs.py::test_llm_19_guided_and_model_mode_give_the_same_kinds_of_events_and_envelopes` | passes |
| LLM-20 to LLM-31 | `test_later_branches.py` | expected to fail until 29 `feat/access-hosted-route-and-fake` (LLM-30, LLM-31 run in L4 there) |
| LLM-32 (L1 part) | `test_llama.py::test_llm_32_guided_slice_through_the_llama_backend_gives_an_answer_with_citations` (the real backend, a fake llama.cpp server) | passes |
| LLM-32 (the real model, L4) | `test_llama.py::test_llm_32_the_slice_question_with_the_real_local_model` marks it; it runs in `tests/local-model/checks/stack_check.sh` (`stack_llc.py llama`) and `agents/_runtime/checks/slice_check.sh` with `LOCAL_ROUTE=llama` | expected to fail in L1; not run yet - integration |
| LLM-33 | `test_runs.py::test_llm_33_logs_hold_no_question_prompt_answer_or_fact_value` | passes in L1 (the plan's L4 run comes with 29) |
| LLM-34 | `test_start.py::test_llm_34_release_loaded_carries_the_fingerprints_...`, `..._is_retried_...` | passes |
| C1 | `test_runs.py::test_case_1_guided_happy_path_on_the_stub` | passes |
| C2, C14, C15, C16 (hosted) | `test_later_branches.py` | expected to fail until 29 |
| C3 | `test_runs.py::test_case_3_question_changed_between_ask_service_and_the_gateway` | passes |
| C4 | `test_runs.py::test_case_4_a_second_open_for_the_same_run` | passes |
| C5 | `test_routing.py::test_case_5_routing_table` (five rows) | passes |
| C6 | `test_routing.py::test_case_6_local_accepted_only_but_the_route_would_be_hosted` | passes |
| C7 | `test_routing.py::test_case_7_resident_real_data_arrives_in_a_hosted_run_in_the_eu_cell` | passes |
| C8 | `test_runs.py::test_case_8_broken_signature_other_signer_other_session_other_run_duplicate` | passes |
| C9 | `test_runs.py::test_case_9_model_mode_unknown_envelope_other_operation_and_a_step_while_outstanding` | passes |
| C10 | `test_llm_04_*`, `test_case_10_an_error_code_that_is_a_sentence_reaches_no_model` | passes |
| C11 | `test_runs.py::test_case_11_*` | passes |
| C12 | `test_llm_07_*`, `test_case_12_session_service_stopped` | passes |
| C13 | `test_runs.py::test_case_13_*` | passes |
| C16 (stub side) | `test_runs.py::test_case_16_*` (bad tool repaired once then 502; unresolved citation) | passes |
| C17 | `test_runs.py::test_case_17_every_number_and_identifier_of_the_stub_answer_is_in_an_envelope` | passes |
| C18 | `test_runs.py::test_case_18_a_model_that_asks_for_tools_forever` | passes |
| C19 | `test_routing.py::test_case_19_no_key_preview_and_open_for_a_public_scope` | passes |
| C20 | `test_llama.py::test_case_20_local_model_stopped` (no server at `LOCAL_LLM_URL`: 503 `local_llm_unavailable`, the hosted backend never called) | passes |
| C21 | `test_runs.py::test_case_21_no_step_response_holds_the_answer_text`, `test_llm_18_*` | passes |
| C22 | `test_start.py::test_case_22_instructions_changed_without_a_new_release_hash` | passes |
| C23 | `test_llm_33_*` (logs and audit fields; no key is set in L1) | passes |
| C24 | `test_runs.py::test_case_24_five_history_turns_over_the_budget_keep_the_newest` | passes |
| C25 | `test_runs.py::test_case_25_an_envelope_with_40_facts_shows_12` | passes |
| C26 | `test_runs.py::test_case_26_*` | passes |
| C27 | `test_runs.py::test_case_27_history_with_a_catalog_envelope_and_a_total_from_the_other_cell` | passes |
| C28 | `test_runs.py::test_case_28_other_region_tool_and_operation_name` | passes |

The llama route (branch 28), `test_llama.py`, all passing: the request the server sees in
guided mode (no tools, `enable_thinking: false`, the short form, no signature) and in model mode
(function tools, tool calls and tool messages round trip); the errors of 7.2 (connection, time-out,
lost connection, 503 while loading, 500, 400, wrong shape) end the run and reach no other route; a
refused connection and a loading 503 are tried again, an answered request never twice; a cut-off
or empty answer is repaired once; the repair gets only what is left of the step's time; a thought
never reaches the answer of record (LLC-06, the gateway's part); `[F1, F2]` becomes `[F1] [F2]`;
`/readyz` follows the server's `/health`; `app.main`'s choice of backend from the settings.

Also in L1: settings (every required variable named, defaults of section 3, the image's
name), start problems (missing keys, missing envelope key, missing release fingerprint),
`/healthz`, `/readyz` checks, the request id, 404 for unknown paths, the sweep, close, the
route preview's refusals, the policy input's exact fields.

## L2 (l2/tests/, checks/l2.sh)

| Step | What |
|---|---|
| build and start | the images build; opa, both stand-ins and the gateway are healthy; the image declares no volume |
| 1 main suite | `/readyz` all checks true; `release.loaded` with the instruction fingerprints; route preview against the real opa; the slice question end to end on the stub over HTTP with the events in order and the session ids from the token; refusals (foreign envelope, holder mismatch, answer by an agent, free text, question mismatch, closed session) |
| 2 audit-service stopped | 503 `audit_unavailable`, no run |
| 3 session-service stopped | 503 `session_state_unavailable` |
| 4 opa stopped | 503 `policy_unavailable` for preview and open |
| 5 restart | `release.loaded` again; the run opened before is 404; the stop ends with exit code 0 |
