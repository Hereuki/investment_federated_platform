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
| a run through the real container | 3: `olga.ops` in eu-public, "Which funds are domiciled in Luxembourg?", three times in a row; the operation reaches the query API over MCP and the run is `final`; the MCP surface answers 501 until branch 26 (expected failure) |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where | Result |
|---|---|---|
| AOP-03 | step 3, suite eu-public (`olga.ops`): every routing question and publish test | expected failure until branch 26 (MCP 501, and `catalog_lookup`), decided per run |
| AOP-05 | step 3: "Is there a data product for restricted list RL-EU-01?": answered, the nothing-found sentence, no operation called | passes |
| AOP-07 | step 3: `ops-q6`/`ops-q6b`, domicile and regime of `FND-EU-0001` | expected failure until 26 |
| AOP-04, AOP-06 | no operation answers them (README, contract gaps) | expected failure until 26 (`tests/test_ops.py`) |

## Later (written, expected to fail)

AOP-04, AOP-06, AOP-08, AOP-09, AOP-12: branch 26; AOP-10: branch 29; AOP-11: branch 36
(`tests/test_ops.py`). The US cell's suite: branch 36.

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.
