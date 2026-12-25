# Test plan: agent-research

Full plan: `docs/test-plans/agent-research.md`. The cases of the runtime itself are in
`agents/_runtime/TESTPLAN.md`; the L3 and L4 scripts in `agents/_runtime/checks/teams/README.md`.

## L1 - `docker build -f agents/research/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://ifp/agent-runtime .`

| Case | Test |
|---|---|
| the image: health, `AGENT_IMAGE`, another agent refused, a missing setting, exactly the files of section 3, no test form, no `team/`, the files read-only to the runtime user, the layer loads on MCP and is refused on REST | `tests/test_image.py` |
| ARS-01 (the image's part) | `tests/test_research.py::test_ars01_*`: every operation has a compiled template with the identity check; the compiled contract is the source contract; the tool list is exactly its operations and platform operations; no total; no mandate class |
| ARS-01 (in full) | `docker build --target test -f compiler/Dockerfile .` |
| ARS-02 (the image's part) | `test_ars02_*`: every operation has a publish test with an expectation; guided routing of every routing question (the routing form, platform operations included), in eu/us and public/rl01, gives exactly the operations and parameters of its entries |
| ARS-02 (in full) | `docker build -f tests/semantics/Dockerfile --target test .` |
| ARS-03 to ARS-05 (the data) | `test_ars03_*`, `test_ars04_*`, `test_ars05_*`: the publish tests hold in this agent's scopes; the no-wall entries expect no deal fact and no marker; the deal entry never holds in the public scope; the restricted-list entry expects `DEAL-EU-0001` |

## L3 - `sh agents/_runtime/checks/teams/l3.sh` (project `ifp-t25`)

| Case | Step |
|---|---|
| the image test (`api/agent-runtime.md` 8) | 0: `ifp/agent-research` = `ifp/agent-runtime` + exactly the six files of section 3; same command, user and entry point; `AGENT_IMAGE=research` the one extra variable; no volume declared |
| a run through the real container | 3: `ravi.research` in eu-public, "Who are the peers of Northwind Energy SE?", three times in a row; the operation reaches the query API over MCP, the run is `final` at the gateway, its envelope verified (branch 26: answered; before, 501) |
| container hardening, logs, stop | 4 to 6 |

## L4 - `COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/stack_check.sh`

| Case | Where | Result |
|---|---|---|
| ARS-03 | step 3, suites eu-public (`ravi.research`) and eu-rl01 (`rita.research`): every routing question and publish test | passes (branch 26) |
| ARS-04 | step 3: `research-q4-public` and `research-q10` in eu-public; no fact or chunk of `DEAL-EU-0001`, no marker, no indicative value of the deal, the answer does not say "restricted" | passes |
| ARS-05 | step 3: `research-q4` in eu-rl01 as `rita.research` | passes |
| ARS-09, ARS-10 | step 5b, in `agent-research-public-eu`: the tool list over MCP is the contract and its platform operations; one operation through the agent's own MCP client and over REST gives the same body | passes |
| ARS-15 | step 3: `research-q9` (glossary term `ifp:Issuer`) | passes |
| ARS-06 | the query API's L3 (`services/query-api/l2/tests/test_platform_mcp.py`) | passes |
| ARS-07 | step 3: `ravi.research`'s contexts lack eu-rl01; forcing it is 403 `not_entitled` | passes |

## Later (written, expected to fail)

ARS-08: `services/oversight-service/checks/stack_check.sh` (L4, written in branch 31, not run yet - integration; skipped in the image); ARS-12, ARS-13: branch 29;
ARS-11, ARS-14: L4 in `agents/_runtime/checks/teams/answers_check.sh` (branch 37) with the real local model on the clean run: **pass**. ARS-11: research-q2 answered with both direct suppliers cited (34.9 s); the suppliers of the suppliers: no approved query reads the reach table and no fact names a second-step supplier, but the 4B model's answer repeats the direct suppliers and does NOT say that the second step cannot be answered (an open point, `docs/design/left-out.md` 6). ARS-14: the two peers from the similarity edges, each cited with its source product (9.5 s). Skipped in the image. The US cell's suites: branch 36.

Branch 39: ARS-11 is answered from a cited fact: the template `issuer_suppliers_of_suppliers` and the routing entry `research-q11` (publish test: exactly one fact, Meridian Power SA supplying Cobalt Semiconductors Inc, 4.0 percent; the planted link of demo-world.md 7.1). `answers_check.py` phase ars11 now checks that the template is called and its one fact cited, and that no direct supplier is named as a second-step supplier: written, run by the gate on the stack with the real model. The counts of the view (plan item B): `issuer_count`, `issuer_count_by_sector`, `instrument_count` with `research-q12` ("How many issuers do you have in the database?"), `research-q13` ("Count all issuers"), `research-q14`, `research-q15`; L1 `test_ars01_*`, `test_ars02_*` (every routing question planned as its entries say): pass (L1, branch 39: 50 passed, 3 skipped, 2 xfailed; 52 s); the semantic tests run every publish test on the sample world and on the generated data (3261 passed). On the stack: "how many issuers do you have in the database ?" answered with 60 (the gate).

## Measured (branch 25)

See the bottom of `agents/_runtime/checks/teams/README.md` for the runs of the five teams
together.
