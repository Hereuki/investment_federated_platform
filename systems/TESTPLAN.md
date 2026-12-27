# Test plan: the systems path (branch 33)

The acceptance cases of branch 33 (`docs/plan/delivery-plan.md`, entry 33) and where each is
tested. EU cell only; US cases are expected failures "EU-only scope".

| Level | Command | Files |
|---|---|---|
| L1 | `docker build -f services/session-service/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .` (and `services/query-api`, `services/sample-system`) | `services/*/tests/` |
| L1 | `docker build -f compiler/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .` (CMP-22; the compiler and its inputs are unchanged by this branch) | `compiler/tests/test_surfaces.py` |
| L3 | `sh services/sample-system/checks/l3.sh` | `services/sample-system/checks/`: `l3.sh`, `compose.l3.yaml`, `stack_check.sh`, `probe.py` |
| L4 | `COMPOSE="docker compose -p ifp-main" sh services/sample-system/checks/stack_check.sh` | `services/sample-system/checks/`: `stack_check.sh`, `probe.py` |

## Acceptance cases

| Id | Level | Test | State |
|---|---|---|---|
| SES-14 | L1; L3, L4 | `services/session-service/tests/test_systems.py::test_ses14_*`; probe `round` and `JKI-12` (a real Keycloak client-credentials token through the door; the session token's holder, scope, walls) | L1 pass; L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| SES-15 | L1; L3, L4 | `test_systems.py::test_ses15_*` (422 for any field; opa's `system_scope_not_public` for every walled scope); probe `D7` (bodies naming a scope, a context, walls: 422) | L1 pass; L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| QRY-25 | L1; L3, L4 | `services/query-api/tests/test_systems.py::test_qry25_*`; probe `round` (both operations, the facts of ops-q1 and ops-q2, envelopes verified with the key of the door's `/v1/keys/envelope`); `stack_check.sh` step `audit` (`query.opened`/`query.closed` of `systems-query` with actor `system:sample-dashboard`) | L1 pass; L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| QRY-26 | L1; L3, L4 | `test_qry26_*`, `test_case27_*`; probe `D7` (no assertion, another key, the Keycloak token as session token) and, in L3 only, `forged` (walled system sessions made with the real session key: 401 `session_invalid`) | L1 pass; L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| EDG-13 | L3, L4 | `stack_check.sh` `EDG-13`: the sample system's `/v1/status` (its own loop) and a whole round by the probe through the door | L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| EDG-14 | L3, L4 | `stack_check.sh` `EDG-14`: from the host to `127.0.0.1:8090` without credentials (L4 only) and probe `D4`, `D6` with the system's own session | L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| EDG-15 | L3, L4 | `stack_check.sh` `EDG-15`: of every service of the project only `keycloak`, `session-service-eu`, `systems-query-eu`, `sample-system-eu` resolve from `api-door-eu`; its four networks | L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |
| CMP-22 | L1 | `compiler/tests/test_surfaces.py` (the system contract compiles to its own OpenAPI document with the no-wall operations only). Not changed by branch 33 | pass (compiler `--target test` run on this branch: 134 passed) |
| JKI-12 | L1 (keys-init, unchanged); L3, L4 | probe `JKI-12` (the system's public key published and equal to its own key's half; the session token bound to it); `stack_check.sh` `JKI-12` (its private folder mounted by `sample-system-eu` only, read-only) | L3 pass (integration of phase D); L4 pass (integration of phase D, full stack) |

## The door's own cases (`docs/contracts/api/api-door.md`, section 8) with the real services

| Case | Where |
|---|---|
| D1 | probe `D1`; from the host in L4 |
| D2 | probe `round` |
| D3 | probe `D3` (OpenAPI document; the MCP metadata document is expected to fail until branch 26) |
| D4 | probe `D4` |
| D5 | probe `D5` |
| D6 | probe `D6` |
| D7 | probe `D7` |
| D8 | probe `D8` |
| D9 | probe `D9` |
| D9a | `deploy/images/api-door/tests/run-tests.sh` (L1, unchanged) |
| D10 | `stack_check.sh` `door` (L4) |

The sample system's own cases (S1 to S6): `services/sample-system/TESTPLAN.md`.

## Runs

| Level | Result |
|---|---|
| L1 (branch 33) | session-service 159 passed, 8 xfailed (branch 31); query-api 205 passed, 14 xfailed (2 of the systems instance until 26, 12 of other branches); sample-system 39 passed; api-door `--target test` exit 0 (unchanged inputs, cached); compiler `--target test` (its `check` stage first): 134 passed, 2 skipped, 2 xfailed, CMP-22 among them |
| config | `docker compose -p ifp-t33 -f services/query-api/compose.test.yaml -f services/sample-system/checks/compose.l3.yaml config -q`: valid; the merged networks are those of the platform (door on four networks, sample system on `eu-systems-client` only) |
| L3 `services/sample-system/checks/l3.sh` | passes (integration of phase D) |
| L4 `services/sample-system/checks/stack_check.sh` | all ok on the full stack `ifp-main` (integration of phase D, stub, after a clean start: 38 ok, 1 xfail for the US path, 769 s, most of it EDG-15's name look-ups; memory after the full gate: sample-system-eu peak 56 MiB of 64, systems-query-eu 90 of 160, api-door-eu 23 of 64, oom_kill 0). Its first run failed twice in the check: EDG-14's host requests used `curl -o /dev/null`, which a native Windows curl cannot open under `MSYS_NO_PATHCONV=1` (every code read "404000"); JKI-12 counted `sample-system-us`, which mounts the same sub-path of the US cell's own key volume. Both fixed |

## Phase H - the sample system on Neo4j (branch 52, built on `feat/agents-neo4j`)

`sys-sample-dashboard` calls `funds_by_domicile` and `fund_regulation` of the Ops contract on the
Ops build of the public scope, so its operations run the Ops agent's `.cypher` files
(`agents/ops/TESTPLAN.md`, phase H) and switch with Ops. Nothing in `systems/` changes: a system
has no templates of its own, and its deny expansion is that of the Ops contract (`generated-layout.md` 7.10).

| Level | Case | Where | State |
|---|---|---|---|
| L1 | the system calls switched operations only; its expectations (`tests/parity/expected/sys-sample-dashboard.yaml`, 4 cases, the public scope) are the Ops rows of the same questions, named for `systems-query` | `docker build -f tests/semantics/Dockerfile --target test .` (`test_agents_cypher.py`) | pass |
| L2 | its 4 cases on Neo4j | `sh tests/parity/l2/l2.sh sys-sample-dashboard` | pass |
| Branch 54 (one engine: `systems-query` runs every contract on Neo4j, no engine setting) | QRY-25, QRY-26, EDG-13 to EDG-15, `contract-tests` (QRY-27), the sample system's rounds on the settled pool (10 Neo4j slots per cell); `services/sample-system/checks/l3.sh` on the ten Neo4j slots | the standard gate of branch 54 | not run (needs the full stack) |

Branch 52 switched `sys-sample-dashboard` to Neo4j with a per-contract engine setting; branch 54 removed
that setting (one engine), so the switch row is replaced by the row above.
