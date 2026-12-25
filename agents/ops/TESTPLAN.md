# Test plan: agent-ops

Full plan: `docs/test-plans/agent-ops.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/ops/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, read-only files, the layer loads on MCP and is refused on REST | `tests/test_image.py` |
| AOP-01 (the image's part) | `tests/test_ops.py::test_aop01_*`: compiled templates with the identity check; the compiled contract is the source contract (with `catalog_lookup`); no walled class |
| AOP-01, AOP-02 (in full) | `docker build --target test -f compiler/Dockerfile .`; `docker build -f tests/semantics/Dockerfile --target test .` |
| AOP-02 (the image's part) | `test_aop02_*`: every operation has a publish test; guided routing of every routing question in eu/us (`ops-q3`, `catalog_lookup`, included) |
| AOP-05 (the plan) | `test_aop05_a_question_about_a_restricted_list_chooses_no_operation` |
| the data of AOP-03, AOP-07 | `test_aop03_*`, `test_aop07_*` |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test | 0: `ifp/agent-ops` = `ifp/agent-runtime` + exactly the six files of section 3 |
| a run through the real container | 3: `olga.ops` in eu-public, "Which funds are domiciled in Luxembourg?", three times in a row; the operation reaches the query API over MCP and the run is `final`, its envelope verified (branch 26) |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where | Result |
|---|---|---|
| AOP-03 | step 3, suite eu-public (`olga.ops`): every routing question and publish test | passes (branch 26) |
| AOP-05 | step 3: "Is there a data product for restricted list RL-EU-01?": no operation called; since branch 39 refused `no_approved_query` (nothing looked up), neither confirmed nor denied (`stack_check.py`, `nothing_in_view`) | written in branch 39; runs on the stack (the gate) |
| AOP-07 | step 3: `ops-q6`/`ops-q6b`, domicile and regime of `FND-EU-0001` | passes |
| AOP-04 | step 3: `ops-q7` (`catalog_lookup` kind `stale`; empty in eu-public) | passes |
| AOP-06 | step 3, special case: "Which builds are live?" - no operation; since branch 39 refused `no_approved_query`, no walled scope named | written in branch 39; runs on the stack (the gate) |
| AOP-08 | step 3: `ops-q8` (lineage of `derived.factor_exposures`: 404 in eu-public) | passes |
| AOP-09 | step 5b, in `agent-ops-public-eu`: the tool list over MCP is the contract | passes |
| AOP-12 | step 3: `ops-q3` (the score and the target shown) | passes |

## Later (written, expected to fail)

AOP-10: branch 29; AOP-11: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37; left to branch 36 and not built there), either route: **pass** (olga.ops, a Risk question with agent automatic in Public (EU): routed to the Ops agent by rule, no Risk operation, answered "Nothing was found in this view."); skipped in the image
(`tests/test_ops.py`). The US cell's suite: branch 36.

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.
