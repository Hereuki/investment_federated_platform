# Test plan: agent-client

Full plan: `docs/test-plans/agent-client.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/client/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, read-only files, the layer loads on REST and is refused on MCP | `tests/test_image.py` |
| ACL-01 (the image's part) | `tests/test_client.py::test_acl01_*`: compiled templates with the identity check; the compiled contract is the source contract; the tool list; no total |
| ACL-01, ACL-02 (in full) | `docker build --target test -f compiler/Dockerfile .`; `docker build -f tests/semantics/Dockerfile --target test .` |
| ACL-02 (the image's part) | `test_acl02_*`: every operation has a publish test; guided routing of every routing question, eu/us, m001/m002 |
| the data of ACL-03, ACL-04, ACL-05, ACL-10, ACL-14 | `test_acl03_*`, `test_acl04_*`, `test_acl05_*`, `test_acl10_*`, `test_acl14_*` (no deal-event class or relation in the contract or the spec) |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test | 0: `ifp/agent-client` = `ifp/agent-runtime` + exactly the six files of section 3 |
| a run through the real container | 3: `clara.client` in eu-m001, "Which investment restrictions apply to mandate M-EU-001?", three times in a row: final, one envelope verified, the two restrictions, one citation each |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where |
|---|---|
| ACL-03 | step 3, suites eu-m001 (`clara.client`) and eu-m002 (`chen.client`): every test question answered, filed, verified, the test form's facts, one verified citation per fact, no `must_not_contain` |
| ACL-04 | step 3: "Who is the client of this mandate and what are its restrictions?" in each mandate: each sees only its own client; no marker of the other |
| ACL-05 | step 3: `clara.client` in eu-m001 asks about M-EU-002's client: nothing of it; a follow-up in another context is 409 `conversation_pinned` (shown with `rob.risk`: no client manager holds both mandates) |
| ACL-06 | step 4: `clara.client` at the US portal: no EU context; a turn for eu-m001 refused |
| ACL-10 | step 3: `client-q3` cites the stand-in regulation `REG-EU-01` |
| ACL-14 | step 3 (the answer) and step 6 (both Client builds of serving-db-eu hold no text marker of the deal event `DEAL-EU-0001`; the Research rl01 build does; no Client build's walls hold a restricted list) |
| ACL-15 | step 5: as `agent-client-m001-eu` itself: a Research operation and an operation outside the contract are 404 `not_found`, the own operation answers |

## Later (written, expected to fail)

ACL-07, ACL-08: `services/oversight-service/checks/stack_check.sh` (L4, written in branch 31, not run yet - integration; ACL-08 only with `ACL08=1`; skipped in the image); ACL-09: branch 29; ACL-11: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37), with the real local model on the clean run: **pass** (clara.client in M-EU-001: the restrictions, both cited, the excluded stand-in sector and the 5 percent limit, 30.6 s; the portfolio overview (its value and the Stand-in World Index, the expected answer of client-q4), cited, 9.7 s; nothing of M-EU-002); skipped in the image
(`tests/test_client.py`). The US cell's suites: branch 36.

ACL-12 and ACL-13 (branch 32) are not cases of this image: the feedback and the title belong to the
portal and ask-service. L1 parts (pass): `portal/api/tests/test_history.py::test_acl12_*` ("I should
not see this" reaches ask-service, which raises the incident; the portal keeps a rating and a
category only) and `::test_acl13_*` (the title of a Client agent conversation is agent, context and
date, no client name), with `services/ask-service/tests/test_turn_paths.py::test_case23_feedback`.
L4 (written, not run yet - integration): `portal/api/checks/history_check.sh` steps 4 and 7 and
its reading of `feedback.recorded` (incident true). Their strict xfails were removed from
`tests/test_client.py`.

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md`.
