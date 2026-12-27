# Test plan: llm-gateway

Full plan: `docs/test-plans/llm-gateway.md` (cases LLM-01 to LLM-34) and the contract's own
cases, `docs/contracts/api/llm-gateway.md`, section 13 (numbered 1 to 28 below as "C<n>").

## How to run

```
docker build -f services/llm-gateway/Dockerfile --target test .     # L1: tests/
sh services/llm-gateway/checks/l2.sh                                 # L2: l2/tests/ in containers
sh services/llm-gateway/checks/l2_hosted.sh                          # L2: the hosted route (branch 29)
sh services/llm-gateway/checks/l3_hosted_agent.sh                    # L3: an agent in plan mode model (branch 29)
COMPOSE="docker compose -p ifp-main" sh services/llm-gateway/checks/hosted_stack_check.sh   # L4 (branch 29)
```

Measured (branch 19, one machine): L1 127 passed, 15 expected to fail, about 90 seconds of tests;
L2 every step ok, about 4 minutes including the image builds. Branch 28 (the llama route): L1
163 passed, 14 expected to fail (13 of branch 29, 1 the real model in the stack), about 170
seconds of tests.

Branch 37, the clean run (stub route, the fake key, profile test, after the hostile agents were
removed): `checks/hosted_stack_check.sh` all checks ok (68 ok, the US halves xfail), 125 s. Fixed on
the way: step 3 passed the whole log text as one argument and hung on a platform that had run for
hours; the logs now go to files. The first try failed ACL-09 because `--profile test up` had started
`agent-hostile-eu` beside the real Client agent (now profile `hostile`).

Measured (branch 29, Windows 11, Docker Desktop, the full stack of another branch running beside
it): **L1 155 passed, 2 expected to fail** (LLM-32 and C20, branch 28), 111 seconds of tests;
`pip install --no-deps` of the SDK and `pip check`: no broken requirements. Integration of phase D:
L2 (`l2.sh`) all steps ok; L2 hosted all steps ok (125 s; llm-egress peak 30 MiB of 64,
fake-anthropic 42 of 96); L3 hosted agent all steps ok (334 s; 23 ok, 0 xfail; agent peak 104 MiB
of 128). The L4 check passes on the full stack `ifp-main` (profile test, `fake-key`, stub local route; integration of phase D: 116 s, 68 ok, 1 xfail for the US cell; llm-egress peak 31 MiB of 64, fake-anthropic 57 of 96, llm-gateway 139 of 256; both trails verify intact).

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
| LLM-16 | `test_routing.py::test_llm_16_no_key_the_hosted_route_is_not_configured_and_local_is_used`; with the real proxy and fake: `test_hosted.py::test_llm_16_without_a_key_nothing_reaches_the_proxy_or_the_fake` | passes |
| LLM-17 | `test_routing.py::test_llm_17_route_preview_names_the_route_and_where_it_runs_and_calls_no_model` | passes |
| LLM-18 | `test_runs.py::test_llm_18_only_ask_service_gets_the_answer_of_record` | passes |
| LLM-19 | `test_runs.py::test_llm_19_guided_and_model_mode_give_the_same_kinds_of_events_and_envelopes` | passes |
| LLM-20 | `test_hosted.py::test_llm_20_a_normal_answer_through_the_vendor_sdk_and_llm_egress` (the SDK's user agent, the request recorded before the call equals the one the fake got, the proxy's log line) | passes |
| LLM-21 | `test_hosted.py::test_llm_21_and_case_2_the_fake_asks_for_a_tool_then_answers` | passes |
| LLM-22 | `test_hosted.py::test_llm_22_a_long_answer_streamed_in_pieces_is_assembled_whole` (and the two-statement answer of LLM-21) | passes |
| LLM-23 | `test_hosted.py::test_llm_23_and_case_14_the_model_declines` | passes |
| LLM-24 | `test_hosted.py::test_llm_24_too_many_requests_once_then_the_answer` | passes |
| LLM-25 | `test_hosted.py::test_llm_25_and_case_15_overloaded_or_rate_limited_every_time[...overloaded 9...]` | passes |
| LLM-26 | `test_hosted.py::test_llm_26_the_fake_never_answers_in_time` (`HOSTED_TIMEOUT_SECONDS=1`) | passes |
| LLM-27 | `test_hosted.py::test_llm_27_a_cut_stream_records_no_partial_answer`, `..._a_malformed_body_records_no_answer` | passes |
| LLM-28 (EU) | `test_hosted.py::test_llm_28_an_eu_walled_question_with_the_hosted_route_on_sends_the_fake_nothing` (risk, client, trading in eu-m001; research in eu-rl01), `..._resident_data_in_a_public_scope_stays_local` | passes |
| LLM-28 (US) | - | not built: EU-only scope (the US cell is out of this build, docs/design/left-out.md) |
| LLM-29 | `test_hosted.py::test_llm_29_the_request_shape_seen_by_the_fake`, `..._without_the_refusal_fallback_no_fallbacks_and_no_beta`, the append-only checks of LLM-21 | passes |
| LLM-30 | `test_hosted.py::test_llm_30_llm_egress_refuses_another_host` (the real proxy; the gateway pointed at another host gets 503 `llm_egress_unavailable`) | passes; on the stack: `checks/hosted_stack_check.sh` step 1 (pass, integration of phase D) |
| LLM-31 | `checks/hosted_stack_check.sh` step 1 (a probe on local-llm's network) | pass (integration of phase D, full stack) |
| LLM-32 (L1 part) | `test_llama.py::test_llm_32_guided_slice_through_the_llama_backend_gives_an_answer_with_citations` (the real backend, a fake llama.cpp server) | passes |
| LLM-32 (the real model, L4) | `test_llama.py::test_llm_32_the_slice_question_with_the_real_local_model` marks it; it runs in `tests/local-model/checks/stack_check.sh` (`stack_llc.py llama`) and `agents/_runtime/checks/slice_check.sh` with `LOCAL_ROUTE=llama` | expected to fail in L1; L4 pass (integration of phase D, full stack, llama route) |
| LLM-33 | `test_runs.py::test_llm_33_logs_hold_no_question_prompt_answer_or_fact_value`; hosted: `test_hosted.py::test_case_23_*`; L4: `checks/hosted_stack_check.sh` step 3 | passes in L1; L4 pass (integration of phase D) |
| LLM-34 | `test_start.py::test_llm_34_release_loaded_carries_the_fingerprints_...`, `..._is_retried_...` | passes |
| C1 | `test_runs.py::test_case_1_guided_happy_path_on_the_stub` | passes |
| C2 | `test_hosted.py::test_llm_21_and_case_2_*` | passes |
| C14 | `test_hosted.py::test_llm_23_and_case_14_*` | passes |
| C15 | `test_hosted.py::test_llm_25_and_case_15_*` (overloaded 9, rate_limit 9), `test_case_15_a_wrong_key_is_502_hosted_model_error_*`, `test_llm_27_*` (stream cut); `test_llm_24_*` (rate_limit 1) | passes |
| C16 (hosted) | `test_hosted.py::test_case_16_an_unknown_tool_twice_is_model_output_invalid`, `..._a_citation_of_no_fact_is_removed_and_counted` | passes |
| C3 | `test_runs.py::test_case_3_question_changed_between_ask_service_and_the_gateway` | passes |
| C4 | `test_runs.py::test_case_4_a_second_open_for_the_same_run` | passes |
| C5 | `test_routing.py::test_case_5_routing_table` (five rows) | passes |
| C6 | `test_routing.py::test_case_6_local_accepted_only_but_the_route_would_be_hosted` | passes |
| C7 | `test_routing.py::test_case_7_resident_real_data_arrives_in_a_hosted_run_in_the_eu_cell`; with the real fake: `test_hosted.py::test_case_7_*` | passes |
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
| C23 | `test_llm_33_*` (logs and audit fields); `test_hosted.py::test_case_23_the_key_appears_in_no_log_no_response_no_audit_event` (with the key set) | passes |
| C24 | `test_runs.py::test_case_24_five_history_turns_over_the_budget_keep_the_newest` | passes |
| C25 | `test_runs.py::test_case_25_an_envelope_with_40_facts_shows_12` | passes |
| C26 | `test_runs.py::test_case_26_*` | passes |
| C27 | `test_runs.py::test_case_27_history_with_a_catalog_envelope_and_a_total_from_the_other_cell` | passes |
| C28 | `test_runs.py::test_case_28_other_region_tool_and_operation_name` | passes |
| C29 | branch 39: `test_routing.py::test_case_29_*` (five tests): the health check of the local model: 503, no answer, 200 give `available.local` false, false, true; the preview has no route and an open is 403 `no_model_permitted` while it is down, the local route is back after; a run open when it goes down ends refused at its next step and reaches no model; the watch asks at the start and every `LOCAL_HEALTH_INTERVAL_SECONDS`; the stub is never asked and always available; one log line per change. On the stack: WEB-15 "no model permitted" (`tests/e2e/checks/web15_refusals.sh`, `local-llm-eu` stopped) | pass (L1, branch 39: 200 passed, 1 xfailed; 180 s) |
| no_approved_query | branch 39 (plan item A, 6.3): `test_runs.py::test_no_approved_query_*` (a guided step with nothing handed back: refused `no_approved_query`, no model call, run closed refused with that reason; an envelope with no fact still gives "Nothing was found in this view."; model mode: the model asked for no tool: refused, its text not released); `test_slice_question_in_model_mode_on_the_stub_names_no_portfolio` and the hosted `test_llm_20`, `test_llm_24`, `test_llm_29` now expect that refusal (the fake answers without a tool); the guided tests that need a model call hand back one envelope first (`looked_up`) | pass (L1, branch 39: 200 passed, 1 xfailed; 180 s) |

The llama route (branch 28), `test_llama.py`, all passing: the request the server sees in
guided mode (no tools, `enable_thinking: false`, the short form, no signature) and in model mode
(function tools, tool calls and tool messages round trip); the errors of 7.2 (connection, time-out,
lost connection, 503 while loading, 500, 400, wrong shape) end the run and reach no other route; a
refused connection and a loading 503 are tried again, an answered request never twice; a cut-off
or empty answer is repaired once; the repair gets only what is left of the step's time; a thought
never reaches the answer of record (LLC-06, the gateway's part); `[F1, F2]` becomes `[F1] [F2]`;
`/readyz` follows the server's `/health`; `app.main`'s choice of backend from the settings.
Also in L1 (branch 29, `test_hosted.py`): a refused operation is shown to the hosted model as its
code only; hosted `guided` mode (`HOSTED_PLAN_MODE=guided`); the proxy not reachable and the
allowed destination down (api/llm-egress.md test 9) are 503 `llm_egress_unavailable` and nothing
goes local. How: the test stage copies `tests/fake-anthropic/app` and `services/llm-egress/app`
and the tests start both programs on 127.0.0.1 (the proxy allows the fake's address), so every
hosted case runs the vendor's SDK through the real proxy to the real fake.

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

## L2, the hosted route (l2/tests/test_hosted.py, checks/l2_hosted.sh, compose.hosted.yaml) - passes (integration of phase D)

Project `ifp-t29-gateway`: compose.test.yaml + compose.hosted.yaml (llm-egress and fake-anthropic
images as the cell runs them under profile test; the gateway with `ANTHROPIC_API_KEY=fake-key`).

| Step | What |
|---|---|
| build and start | the images build; opa, the stand-ins, llm-egress, fake-anthropic and the gateway healthy; the two new images declare no volume |
| 1 hosted suite | `-m hosted`: preview hosted; LLM-20, LLM-21 with LLM-29 (append-only, thinking block, no `sig`, strict tools), LLM-23, LLM-25, LLM-27 through the proxy, LLM-28 (EU walled: the fake gets nothing); the proxy refuses another host |
| 2 barriers | test 11: from the gateway the fake has no direct route; LLM-30: through the proxy `example.org` 403, CONNECT refused, the fake 200; test 12: a container off llm-out cannot reach the proxy |
| 3 LLM-16 | the gateway recreated with `T29_HOSTED_KEY=` (empty): `-m no_key`, hosted not configured, local route, the fake gets nothing |
| 4 containers | llm-egress and fake-anthropic: memory peak under 64 and 96 MiB, uid 10001, read-only root; `fake-key` in no log line; the proxy logs host and port, never a path |
| 5 stop | exit code 0 for llm-egress, fake-anthropic and the gateway |

## L3, an agent in plan mode model (checks/l3_hosted_agent.sh, checks/hosted_agent_check.py, compose.hosted-agent.yaml) - passes (integration of phase D)

Project `ifp-t29`: the query API's stack test + the runtime's + the teams' + compose.hosted-agent.yaml;
started: first-builds-eu, query-api-eu, keycloak, the gateway, llm-egress, fake-anthropic,
agent-research-public-eu. ravi.research signs in; the test client plays ask-service:

| Run | What |
|---|---|
| A (no tool) | the live research build of eu-public holds no resident row; the gateway opens the run hosted, plan mode `model`; the agent runs to `done` final with no tool; the fake got one request; the answer is "Nothing was found in this view." |
| B (one tool) | `[[fake:call issuer_peers ...]]`: step 1 asks for `issuer_peers`, the agent calls it over MCP and hands back the result, step 2 final; the fake's second request repeats the first, then the model's blocks unchanged (thinking, tool_use), then one user message with the result; no `sig`. Until branch 26 MCP answers 501: the line is `xfail` and the model was shown `the operation was refused: operation_failed` |
| then | memory peak of llm-egress (64), the agent (128), the fake (96); `fake-key` and the question in no log line; exit code 0 at stop |

## L4 (checks/hosted_stack_check.sh, checks/hosted_stack_check.py) - passes (integration of phase D)

First run on the full stack: 12 FAIL, all in the check. It read the model route at the top level
of the 201 answer (it is `route.model_route`, api/ask-service.md 5.3), and for LLM-23 it looked
for the receipt only in a `receipt` event or `done.receipt_ref`; a model's refusal is filed and its
receipt reference is `error.audit_ref` (5.4; the trail holds `answer.filed`, outcome `refused`).
Fixed; then the L4 check passes on the full stack `ifp-main` (profile test, `fake-key`, stub local route; integration of phase D: 116 s, 68 ok, 1 xfail for the US cell; llm-egress peak 31 MiB of 64, fake-anthropic 57 of 96, llm-gateway 139 of 256; both trails verify intact).

Branch 55, the clean install (`main` after branches 53 to 55): 2 FAIL, both in the check. LLM-20 and
LLM-24 expected "answered" from the fake's reply without a tool call; since branch 39 (item A,
816b4ab) a run that looked nothing up ends `refused` `no_approved_query`, and the check had not run on
the full stack since. The two cases now judge the vendor call (one request; one retry) and that
refusal; the answer through a tool call stays LLM-21. Result after the change: all checks ok, 68 ok and 1 xfail (the US cell), on the same stack (2026-12-27).

On the running platform started with `--profile test` and the fake key (README, "Tests"). Steps
0 (settings; it refuses to run with any key but `fake-key`), 1 (LLM-30, egress tests 11 and 12,
LLM-31), 2 (turns through ask-service: LLM-20, 21, 23, 24, 25, 27, and 26 with `LONG=1`;
ARS-13, ACL-09, ATR-12, ARK-11, AOP-10 EU, LLM-28 EU: local only and the fake gets nothing), 3
(LLM-33 and C23: the question marker and the key in no log line), 4 (memory of llm-egress, the
fake, the gateway), 5 (the audit trail verifies). Without a key it runs LLM-16 only.
