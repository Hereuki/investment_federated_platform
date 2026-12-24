# Test plan: agent-risk

Full plan: `docs/test-plans/agent-risk.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`.

## L1 - `docker build -f agents/risk/Dockerfile --target test .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, the files read-only to the runtime user, the team layer loads | `tests/test_image.py` |
| ARK-01 (the image's part) | `tests/test_risk.py::test_ark01_*`: every operation has a compiled template with the identity check; the compiled contract is the source contract; only `holding_totals` is a total |
| ARK-01 (in full) | `docker build --target test -f compiler/Dockerfile .` |
| ARK-02 (the image's part) | `tests/test_risk.py::test_ark02_*`: every operation has a publish test with an expectation; the slice test expects the demo world's answer; guided routing of every routing question, in eu/us and m001/m002, gives exactly the operation and parameters its test expects |
| ARK-02 (in full) | `docker build -f tests/semantics/Dockerfile --target test .` |
| ARK-13 (the spec side) | `tests/test_risk.py::test_ark13_the_spec_side_chain_depths_within_the_platform_cap`; the row cap is the builder's (BLD-13) |

## L3

| Case | Where |
|---|---|
| ARK-03, the answer of record | `sh agents/_runtime/checks/l3.sh` step 3, and `sh agents/_runtime/checks/slice_check.sh` on the running platform: the 8 facts of `factor_exposure_changes`, largest change first, as `risk-slice` expects them (`docs/contracts/demo-world.md`, section 8); the answer's values equal the envelope's |
| ARK-03, the filed answer and its receipt | branch 21 (`test_ark03_*`, expected to fail) |

## L1 parts of the L4 cases (branch 25)

| Case | Test |
|---|---|
| ARK-04 | `test_ark04_every_publish_test_holds_in_a_scope_of_this_agent_and_routes` |
| ARK-05 | `test_ark05_the_two_mandates_expect_different_figures_and_never_the_other_marker` |
| ARK-06 | `test_ark06_the_other_mandate_by_name_is_planned_to_its_portfolio_and_expects_nothing` |
| ARK-07 | `test_ark07_the_other_portfolio_expects_nothing_and_no_total_spans_two_mandates` |
| ARK-10 | `test_ark10_the_slice_question_is_planned_to_factor_exposure_changes` |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh` (branch 25)

| Case | Where |
|---|---|
| ARK-04 | step 3, suites `eu-m001` and `eu-m002` as `rob.risk`: every test question answered, filed, verified, with the test form's facts and one verified citation per fact (the US containers start ready; their suites: branch 36) |
| ARK-05 | step 3: `risk-slice` and `risk-slice-m002` give different figures; neither stream holds the other mandate's marker |
| ARK-06 | step 3: "What are the largest factor exposures of mandate M-EU-002?" in eu-m001 (`risk-q1-other`): answered, the nothing-found sentence, the withheld block is the per-view count only |
| ARK-07 | step 3: the factor exposures of `PRT-EU-M002` in eu-m001: 0 facts; a total over both mandates: no operation gives one, only this mandate's own totals, and no fact of M-EU-002 (since branch 26 the guided plan may add facts of this view that a search found: `semantic_search` answers) |
| ARK-10 | step 3: the slice question with agent `automatic`: routed to `risk`, reason `rule` |

`questions.yaml` (branch 25): `risk-q1-m002-other` and `risk-q3-m002-other` are routing entries
too, and the new `risk-q1-other` (M-EU-002 asked by name in eu-m001): asked in words, the agent
asks its view for the other mandate's portfolio and finds nothing, instead of a
`semantic_search` (which answered 501 before branch 26 and made such a turn `refused`; the
routing entry still wins).

## Later (written, expected to fail)

ARK-08: built in branch 27, L4 in `services/ask-service/checks/build_on_request_check.sh` (placeholder marked "L4 only", not run yet - integration); ARK-09 (answer half), ARK-14: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37) with the real local model: **pass**. ARK-09: a Research question put to the Risk agent calls no operation, shows no Research fact; the model answers that its approved operations cannot answer (31.8 s); the barrier half is ART-31 of `tests/wall/check.sh --hostile`. ARK-14: with the refresh stopped and the live build's publication moved back 8 days (the check's test step, restored after), refused `build_too_stale` with no text or fact; answered again after the restore; ARK-11: branch 29
(`tests/test_risk.py`).

## ARK-12 (branch 28, the llama route)

| Part | Where | State |
|---|---|---|
| L1 | `tests/test_risk.py::test_ark12_the_slice_envelope_fits_the_local_models_short_form`: the slice's 8 facts all fit the local short form (12 per envelope); the guided plan; citations required | passes |
| L4 | `tests/local-model/checks/stack_check.sh` (`stack_llc.py llama`: through ask-service) and `agents/_runtime/checks/slice_check.sh` with `LOCAL_ROUTE=llama`: every citation names a fact of the verified envelope, every figure of the real model's answer is in its facts; `test_ark12_llama_guided_slice_answer_cites_the_envelope_figures` marks it in L1 (expected to fail without a cell) | not run yet - integration |
