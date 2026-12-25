# Test plan: ask-service

Full plan: `docs/test-plans/ask-service.md` (cases ASK-01 to ASK-25); the contract's own list:
`docs/contracts/api/ask-service.md`, section 11 (cases 1 to 26). Branch 21 must pass ASK-01 to
ASK-16, ASK-21, ASK-22 and ASK-25; the other cases have test code marked strict xfail with the
branch that delivers them.

## Levels and where the code is

| Level | What runs | Code | Command |
|---|---|---|---|
| L1 | the image's `test` stage: the application built from its parts, every callee a stand-in behind `httpx.MockTransport` (`tests/neighbours.py`: the same stand-ins as L2, as strict as the real services: assertions per callee and path, real EdDSA session tokens and envelopes, the real Keycloak verifier, the audit service's content and envelope rules), the database a stand-in with the table rules (`tests/memstore.py`) | `tests/` | `docker build -f services/ask-service/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp/python-base .` |
| L2 | the real image twice on the real platform database (`ifp/postgres`, role scripts of `deploy/db/platform/`), the real key volume of `keys-init`, the neighbours as one stand-in container under the cell's host names | `compose.test.yaml`, `l2/`, `checks/l2.sh` | `sh services/ask-service/checks/l2.sh` |
| L3 | the slim cell: every callee real (session-service, opa, Keycloak, registry, catalog, ten Ontop slots, the builder's eight EU builds, query-api, llm-gateway with the stub model, agent-risk-m001-eu, audit-service), the runner plays the portal with rob.risk's real token; a tap in front of the agent keeps the session token it receives (ASK-16) | `compose.l3.yaml` (over `services/query-api/compose.test.yaml` and `agents/_runtime/compose.test.yaml`), `l3/`, `checks/l3.sh` | `sh services/ask-service/checks/l3.sh` |
| stack | the running platform (project `ifp-main`), cell EU | `checks/slice_check.sh`, `checks/slice_check.py` | `COMPOSE="docker compose -p ifp-main" sh services/ask-service/checks/slice_check.sh` |

`slim-tests` (named in `docs/test-plans/README.md`) is not a service of `docs/contracts/topology.yaml`;
no contract places it in this branch, so L3 is a throw-away project like those of branches 18 and 20.

## The cases of the test plan

| Id | Level | Test | Result in branch 21 |
|---|---|---|---|
| ASK-01 | L1 | `test_turns.py::test_ask01_a_turn_has_a_random_id_its_owner_and_context_and_no_text` (also L2 `test_a_turn_is_indexed_with_owner_and_context_and_no_text`) | pass |
| ASK-02 | L1 | `test_turns.py::test_ask02_ten_thousand_turn_ids_never_repeat_and_have_128_random_bits` | pass |
| ASK-03 | L2 | `l2/tests/test_l2.py::test_ask03_another_person_is_refused_on_stream_cancel_follow_up_and_reopen_and_each_is_audited` (L1 in small: `test_turn_paths.py::test_case7_...`) | pass |
| ASK-04 | L2 | `test_l2.py::test_ask04_no_person_token_and_an_expired_one_are_refused_and_no_turn_is_created` (L1: `test_case8_credentials`) | pass |
| ASK-05 | L1 | `test_turns.py::test_ask05_a_caller_other_than_the_portal_is_refused` (agent, gateway, wall-tests identities) | pass |
| ASK-06 | L1 | `test_turns.py::test_ask06_the_question_cannot_be_recorded` | pass |
| ASK-07 | L1 | `test_turns.py::test_ask07_the_slice_question_is_routed_to_the_risk_agent_without_a_model`, `test_case6_*` | pass |
| ASK-08 | L1 | `test_turns.py::test_ask08_only_agents_with_a_live_view_and_none_is_a_refusal` | pass |
| ASK-09 | L1 | `test_turns.py::test_ask09_a_named_agent_skips_routing_and_is_in_the_audit_event`, `test_case6_a_named_agent_of_another_role` | pass |
| ASK-10 | L1 | `test_turns.py::test_ask10_the_session_service_refuses_and_its_reason_reaches_the_caller` (403 `not_entitled`, 403 `policy_denied`, 503 `policy_unavailable`) | pass |
| ASK-11 | L3 | `l3/tests/test_slim.py::test_ask11_the_slice_question_end_to_end` (L1: `test_case1_*`; stack: `checks/slice_check.sh`) | pass |
| ASK-12 | L3 | `test_slim.py::test_ask12_no_answer_text_before_answer_filed_is_in_the_audit_trail` (each event's arrival against `aud.event.event_time` of `answer.filed`) | pass |
| ASK-13 | L1 | `test_turns.py::test_ask13_text_and_fact_values_in_the_agents_stream_never_reach_the_outgoing_stream` | pass |
| ASK-14 | L1 | `test_turns.py::test_ask14_a_bad_signature_and_another_session_are_dropped_and_counted` | pass |
| ASK-15 | L1 | `test_turns.py::test_ask15_filing_fails_the_answer_is_not_released_and_the_session_is_closed` | pass |
| ASK-16 | L3 | `test_slim.py::test_ask16_after_filing_the_turns_session_token_is_refused_at_query_api_and_the_gateway` (the token the agent received, kept by the tap: 401 `session_closed` at both) | pass |
| ASK-17 | L3 | branch 32: `test_slim.py::test_ask17_the_gateway_receives_history_built_by_ask_service_and_the_agent_no_earlier_turn` (`run.opened` of the follow-up has `history_turns` >= 1; `answer.reopened` with purpose `history` for the earlier turn; the tap shows the agent's run request has only `cross_region`, `plan_mode`, `question`, `run_id`, `time_pair` and this turn's question); `test_ask17_ask19_after_a_restriction_on_a_cited_fact` (restriction by two compliance officers, as oversight-service does it since branch 31: carl.compliance requests at session-service, cora.compliance approves, the approval token goes to the registry; then the history leaves the turn out). The history itself is built in branch 21, tested in L1 (`test_case9_*`, `test_case10_*`) | L1 pass (branch 21); L3 pass (integration of phase D); the restriction step by two compliance officers, the lift (restriction_remove) checked too |
| ASK-18 | L1 | `test_turn_paths.py::test_ask18_a_follow_up_that_changes_context_time_or_agent_is_pinned` | pass (check 4 of 5.3 is part of this branch) |
| ASK-19 | L3 | branch 32: `test_slim.py::test_ask19_first_half_a_reopened_answer_opens_and_leaves_two_events` (shown; `answer.reopened` by audit-service, purpose reopen, and by ask-service, state shown); the second half in `test_ask17_ask19_after_a_restriction_on_a_cited_fact` (`restricted_since`, the question only, the entity nowhere). L1 `test_case14_*` passes | L1 pass; L3 pass (integration of phase D) |
| ASK-20 | L3 | branch 32, two phases: `test_slim.py::test_ask20_phase_1_*` prints the turn; `checks/l3.sh` step 3b makes a temporary Keycloak administrator on the stopped server (`bootstrap-admin`, the operator action of `api/keycloak-realm.md` 9.5), removes rob.risk from `/mandates/M-EU-001` with `kcadm.sh`, runs `test_ask20_phase_2_*` (403 `not_entitled`, no content) and deletes the administrator. L1 `test_case14_read_after_the_person_lost_the_context` passes | L1 pass; L3 pass (integration of phase D) (step 3b: `bootstrap-admin` works on Keycloak 26.8.4) |
| ASK-21 | L1 | `test_turns.py::test_ask21_resume_from_the_last_event_id_with_no_repeat_and_no_gap`, `test_ask21_the_first_line_and_the_headers_of_the_stream` (L3: `test_the_stream_of_a_finished_turn_resumes_after_the_last_event_id`) | pass |
| ASK-22 | L1, L2 | `test_turns.py::test_ask22_a_restart_during_a_turn_marks_it_interrupted_and_finished_turns_stay_readable`; L2 phase `before_restart` / `after_restart` with a real restart | pass |
| ASK-23 | L1 | `test_turn_paths.py::test_ask23_*`: passed on with the person's token and the body unchanged; path, query and method unchanged; an error answer unchanged; oversight-service stopped 503 `oversight_service_unavailable`; nothing stored or audited here | passes (branch 31) |
| AUD-15 | L3 | branch 39: `checks/l3.sh` step 3a: `audit-service-eu` stopped; `test_slim.py::test_aud15_*`: the slice question is 503 `audit_unavailable`, no turn, the tap receives no run; the logs show no `run_opened` at the gateway and no POST at query-api; the audit service started again | pass (L3, branch 39: `L2_PROJECT=ifp-t39ask sh checks/l3.sh`, all steps ok in 620 s, the slim suite included) |
| no_approved_query | L1 | branch 39: `test_turns.py::test_no_approved_query_the_run_looked_nothing_up`: the answer of record refused with `refusal.code` `no_approved_query`: filed with that reason, the turn refused with that code, the message names what the agent can answer (its compiled `description`), the stored turn reads the same | pass (L1, branch 39: 162 passed, 1 xfailed; 45 s) |
| ASK-24 | L4 | `tests/wall/check.sh` part 6 (branch 35): both cells' ask-service logs searched for every marker value and test question | passes on the running platform (`tests/wall/TESTPLAN.md`). The L3 form `test_slim.py::test_ask24_...` stays a strict xfail naming that part. In small it passes: `checks/l3.sh` step 4 and `checks/l2.sh` step 5 search ask-service's log; L1 `test_case24_*` |
| ASK-25 | L2 | `test_l2.py::test_ask25_*` (two instances start together: migrations once; `release.loaded` per start; after a restart once more, nothing applied) | pass |

## Branch 32 (feat/portal-history-and-reopen)

Branch 32 changed no code of ask-service: follow-ups with history (5.3 checks 3 to 5, section 6 step 5),
reading a stored turn (5.6) and feedback (5.7) were built in branch 21 and pass in L1. It wrote the
L3 cases above and these:

| Case | Level | Test | Result |
|---|---|---|---|
| ASK-18 on the real stack | L3 | `test_slim.py::test_ask18_a_follow_up_naming_another_context_is_pinned` | pass (integration of phase D) |
| QRY-21, AUD-08, AUD-09 on the real audit-service | L3 | `test_slim.py::test_qry21_aud08_aud09_*`: sessions without a run opened at session-service as ask-service; rob.risk's own: 200 with text and envelopes; clara.client's of the same wall scope: 404; the assertion alone: refused; rob.risk's of `eu-m002`: 404 | pass (integration of phase D) |
| ACL-12 (ask-service's part) | L1 | `test_turn_paths.py::test_case23_feedback` (`should_not_see`: `feedback.recorded` with `incident` true and the `feedback_incident` log line) | pass (branch 21) |
| the portal's and the platform's half together | stack | `portal/api/checks/history_check.sh` | pass (integration of phase D, full stack `ifp-main`) |

`l3/tap.py` also keeps, per run, the names of the request's fields and the SHA-256 of its
question (for ASK-17), never text.

## The contract's cases (section 11) in L1

`tests/test_turns.py`, `tests/test_turn_paths.py`, `tests/test_start.py`: case 1 (happy path, order
of events, receipt, session closed before `done`), 2, 3, 4, 5 (route not shown, route changed after
it was shown), 6 (rule, similarity, role default below the threshold and with embedding stopped,
chosen, another role's agent, no live view), 7, 8 (no token, wrong audience, expired token on the
stream, a system token, an agent's assertion), 9, 10, 11, 12 (false `done`, a stream that never
ends), 13, 14 (shown, restricted since, context lost, erased, another person), 15, 16, 17, 18 (no
view without `build_if_missing`, a live fixed view, the daily cap; since branch 27 also the build
going live with every `build_progress` state and the left-out sources passed on, a request
refused or failed, not ready in time, `no_free_slot` asked once), 19, 20, 21, 22 (an agent identity on the pass-through), 23, 24, 25; case 26 with
the broker stopped passes, the leg itself is strict xfail (branch 34).

## Branch 27: builds on request (case 18, ARK-08)

| Case | Level | Test | Result |
|---|---|---|---|
| case 18, ARK-08 (L1 part) | L1 | `tests/test_turn_paths.py::test_case18_ark08_an_earlier_date_built_on_request_is_answered` (the strict xfail of branch 21 is gone): `request_build` with the turn's session, `build_requested`, `build_progress` queued, building, testing, live, the request read with the turn's wall scope, answered, `sources_left_out` passed on; `test_case18_a_requested_build_that_is_refused_or_fails_ends_the_turn_refused` (3 variants: `no_free_slot`, `time_pair_not_allowed`, `build_failed`; no run opened), `test_case18_a_requested_build_not_ready_in_time_is_build_not_ready`, `test_case18_no_free_slot_at_request_build_ends_the_turn_refused` (asked once) | pass |
| case 18, ARK-08 | L3 | `l3/tests/test_build_on_request.py` (slim cell, real query-api, registry, builder, slots, gateway, agent): refused with `can_build`; then built and answered with the earlier figure of P1, the fixed time pair, structural tests only; the build expired again | pass (integration of phase D) |
| ARK-08, QRY-22, BLD-19, REG-08 on the full stack | L4 | `checks/build_on_request_check.sh` | pass (integration of phase D, full stack `ifp-main`): about 52 s; two slots idle before and after |

Found while writing it: the poll of a request at the registry carried no `wall_scope`; the
registry answers 422 to a session caller without it (5.7), so every build-one turn would have
ended `registry_api_unavailable`. Fixed in `app/turns.py`; the stand-in now refuses the poll
without it, as the registry does.

## Measured runs

Branch 32 (23 December 2026, mode "implement now, test at integration"): only L1 was run:
`docker build -f services/ask-service/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp/python-base .`
(result in the branch report; no code of the image changed). L3 at the integration of phase D: all steps ok
(352 s; 14 passed, ASK-20 phase 2 in step 3b, ASK-24 strict xfail until 35; memory peak 79 MiB of 256).

Branch 21:

On the development machine (Windows 11, Docker Desktop), 23 December 2026, on the code of this
branch:

| Run | Result |
|---|---|
| L1 `docker build ... --target test` | 150 passed, 3 xfailed (strict: ASK-23 branch 31, case 18 build on request branch 27, case 26 leg branch 34) in 25 s |
| L1, branch 27 (`--build-context ifp/python-base=docker-image://<base of this branch>`) | 156 passed, 2 xfailed (strict: ASK-23 branch 31, case 26 leg branch 34) in 32 s |
| L1, branch 31 | 155 passed, 2 xfailed (strict: case 18 build on request branch 27, case 26 leg branch 34) in 32 s |
| L2 `sh services/ask-service/checks/l2.sh` | all steps ok in 2 min 22 s: no volume declared, five routing forms and no test form in the image; two instances started together: migrations applied by one (`migrations_applied` 1 and 0), `release.loaded` twice; main suite 6 passed; restart during a turn: interrupted, readable, `release.loaded` once more, nothing applied; database stopped: 503 `platform_db_unavailable` before any session; back without a restart; memory peak 60 MiB of 256 without swap; read-only root; exit code 0 on stop for both; no text in the logs |
| L3 `sh services/ask-service/checks/l3.sh` | all steps ok in 4 min 9 s (first-builds-eu 146 s): `/readyz` all true with `local_model` true; slim suite 6 passed, 4 xfailed (ASK-17, ASK-19, ASK-20 branch 32; ASK-24 branch 35); ask-service's log without question, statement, fact value, token or wall marker; memory peak 79 MiB of 256; exit code 0 on stop |
| stack `COMPOSE="docker compose -p ifp-main" sh services/ask-service/checks/slice_check.sh` | all ok, after `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main up --build -d` on new volumes (288 s; welcome exited 0, EU 8 of 8 and US 8 of 8 live, "local model: ready"): turn routed to risk by rule, model route local/stub; events in order; answered, verified; one verified envelope; MOMENTUM -0.12 from -0.19 to -0.31, then SIZE 0.08, then VALUE 0.05; 8 citations verified; no wall marker; receipt `evt_...`; `GET /v1/turns/{id}` shown with the same text and receipt; `ask.turn` holds ids and states only; the session closed with `answer_filed`; audit verify intact (EU 146 events, 0 findings). The checks of branches 18 and 20 stayed all ok; both cells' trails intact; ask-service at 57 MiB (EU) and 56 MiB (US) |
