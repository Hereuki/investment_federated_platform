# Test plan: session-service

Full plan: `docs/test-plans/session-service.md` (SES-01 to SES-22). The contract's own cases
are in `docs/contracts/api/session-service.md`, section 11 (numbered 1 to 28 here as "case").

## How to run

From the repository root, Docker only.

| Level | Command | What |
|---|---|---|
| L1 | `docker build -f services/session-service/Dockerfile --target test .` | `tests/`: the application with a database in memory, an audit stand-in, a test realm key, and the real policy engine (opa and the generated bundle on the loopback) |
| L1 | `docker build -f deploy/images/python-base/Dockerfile --target test .` | `libs/ifp_common/tests/test_keycloak.py`: the Keycloak check of the shared library |
| L2 | `sh services/session-service/checks/l2.sh` | `l2/tests/test_l2.py` and `l2/tests/test_approvals_l2.py` (branch 31) in a throw-away project: real PostgreSQL, real opa, two instances on one database, a restart, opa and the database stopped |
| L2 | `sh deploy/images/keycloak/tests/l2.sh` (step 6) | `l2/tests/kc_probe.py`: a real session service asked with real sign-ins of the realm |
| L3/L4 | `sh services/session-service/checks/stack.sh` | on the running platform; not run in branch 17 (the full start is run at merge time) |

## Where each case is

| Case | Level | Test | State (branch 17; branch 31 for the approval cases) |
|---|---|---|---|
| SES-01 | L1, L2 | `test_sessions.py::test_ses01_*`; `test_l2.py::test_ses01_*`; `kc_probe.py` (rob.risk's real token, {`M-EU-001`}) | passes |
| SES-02 | L1, L2 | `test_sessions.py::test_ses02_*` (opa is not asked; `session.refused`); `test_l2.py::test_ses02_*`; `kc_probe.py` (gina.global asks {`M-EU-002`}) | passes |
| SES-03 | L1 | `test_sessions.py::test_ses03_*`: the own check replaced by one that always passes; the real opa refuses `wall_not_entitled` (and the other rules) | passes |
| SES-04 | L1 | `test_sessions.py::test_ses04_*`: opa stopped, no decision, `allow` not `true`, 500, a "no"; the exact input | passes |
| SES-05 | L1, L2 | `test_sessions.py::test_ses05_*`, `test_keycloak.py`; `kc_probe.py` (a real sign-in token not exchanged) | passes |
| SES-06 | L1 | `test_sessions.py::test_ses06_*`: two scopes as a list, as a field, in one text; walls or holder in the body; no run id | passes |
| SES-07 | L1, L2 | `test_contexts.py::test_ses07_*` and case 2 for every demo user; `kc_probe.py` (rob.risk's real contexts) | passes |
| SES-08 | L1, L2 | `test_state_close.py::test_ses08_*`; `test_l2.py::test_ses08_*` (both instances) | passes |
| SES-09 | L1, L2 | `test_state_close.py::test_ses09_*`; `test_l2.py::test_ses09_*` (3-second sessions; the sweep closes it once, with `expired`) | passes |
| SES-09 (the sweep and the audit, branch 37) | L1, L2 | `test_state_close.py::test_the_sweep_waits_for_the_audit_service_and_loses_no_close`; `test_l2.py::test_ses09_*` | passes (L1 and L2, branch 37). Found on the second start of the clean run: session-service is up about a minute before audit-service, swept the sessions that expired while the platform was down, committed the close and lost its `session.closed` (`close_not_audited`), so `audit-service ... verify` said `broken` (unclosed_opened, 6 per cell). Since branch 37 the sweep closes an expired session only once its event is stored; until then it stays open (it gives no access, SES-09). Found on the next second start: a sweep stopped between its event and its commit leaves a close that audit refuses ever after (409 `pair_already_closed`, reported as unavailable by the client); so one failing session no longer holds back the others, and one still failing 30 minutes after its expiry is closed without a new event (`close_given_up`); `test_one_close_that_keeps_failing_holds_back_no_other_and_ends`. Verified on the stack: the US trail went from 8 findings back to intact |
| SES-10 | L1, L2 | `test_later_branches.py::test_ses10_*`, `test_approvals.py::test_case20_*`; `test_approvals_l2.py::test_ses10_to_ses13_*` | L1 passes; L2 passes (integration of phase D) |
| SES-11 | L1 | `test_later_branches.py::test_ses11_*`, `test_approvals.py::test_case22_*` | passes |
| SES-12 | L1, L2 | `test_later_branches.py::test_ses12_*`, `test_approvals.py::test_case19_*`; `test_approvals_l2.py::test_ses12_*` | L1 passes; L2 passes (integration of phase D) |
| SES-13 | L1, L2 | `test_later_branches.py::test_ses13_*`; `test_approvals_l2.py::test_ses13_*` | L1 passes; L2 passes (integration of phase D) |
| SES-14 | L1; L3 and L4 in `systems/` | `test_systems.py::test_ses14_*` (the token's claims, bound to the system's key: `systems-query` accepts it from `sys-sample-dashboard` only, `session.opened` with actor `system:sample-dashboard`, the exact opa input, the session open for `systems-query` and closed by nobody); L3 `services/sample-system/checks/l3.sh`, L4 `services/sample-system/checks/stack_check.sh` (a real Keycloak client-credentials token through the door) | passes (L1, branch 33); L3/L4 not run yet - integration |
| SES-15 | L1; L3 in `systems/` | `test_systems.py::test_ses15_*`: a body naming a scope, a context, walls, a contract or a holder, a list, no body, not JSON: 422 `validation_failed` (the request cannot name a scope); the real opa refuses `eu-m001`, `eu-m002`, `eu-rl01`, `eu-all` to a system with `system_scope_not_public` ("walled scopes are not available to systems") | passes (L1, branch 33); L3 not run yet - integration |
| SES-16 | L1, L2 | `test_sessions.py::test_ses16_*` (rolled back); `test_l2.py::test_ses16_*` (no row; close still works) | passes |
| SES-17 | L3 | `checks/stack.sh` | no stack check of its own (xfail, EU-only scope: the US cell is not tested in this build). Covered in part: the library's check (a token of the other cell's key: 403 `wrong_cell`) passes in LIB-09, and the barrier suite refuses another cell's service assertion at every service (`tests/wall/check.sh` part 3) |
| SES-18 | L3 | `checks/stack.sh` | no stack check of its own (xfail); the same rule is proven by ASK-20 (`services/ask-service/checks/l3.sh` step 3b: an entitlement removed in Keycloak by a temporary administrator, then refused `not_entitled`) |
| SES-19 | L4 | `checks/stack.sh` | written; not run in branch 17 (needs the full start) |
| SES-20 | L1, L2 | `test_sessions.py::test_ses20_*`; `test_l2.py::test_ses20_*` (200 and 300 groups through the HTTP server, headers over 8 KB); `kc_probe.py` (the real 202-group token of KCK-10) | passes |
| SES-21 | L2 | `test_l2.py::test_ses21_*` (two instances, one migration, `release.loaded` from both; a restart) | passes |
| SES-22 | L1 | `test_sessions.py::test_ses22_*`: a purpose not in `policy/purposes.yaml` is refused by opa (`purpose_mismatch`); the request cannot name a purpose | passes |
| case 2 | L1 | `test_contexts.py::test_case2_*`: the "Working contexts" of `demo-world.md`, 4, for all 16 users | passes |
| cases 3 to 5, 9 to 11 | L1 | `test_sessions.py` | pass |
| cases 12, 13 | L1, L2 | `test_state_close.py`, `test_l2.py` | pass |
| cases 14, 15 | L1 | `test_systems.py::test_ses14_case14_*`, `test_case15_*`, and the other refusals (`caller_not_allowed`, a token that is not a registered system's own, Keycloak checks first, opa no or away, audit away) | pass (branch 33) |
| case 16 | L1, L2 | `test_other_kinds.py::test_case16_*`, `test_l2.py::test_build_test_*` | passes |
| cases 17 to 24 | L1, L2 | `test_approvals.py::test_case17_*` to `test_case24_*` (and the rules around them: who requests which kind, target shapes, list and visibility, cancel, events without target, audit stopped); `test_later_branches.py`; `test_approvals_l2.py` | L1 passes; L2 passes (integration of phase D) |
| case 25 | L1, L2 | `test_other_kinds.py::test_case25_*`, `test_l2.py::test_keycloak_away_*` | passes |
| case 26 | L1 | `test_audit_and_start.py::test_case26_*` | passes |
| case 27 | L1, L2 | `test_other_kinds.py::test_case27_*`; `test_l2.py::test_the_xregion_budget_*` (25 requests at once on two instances: exactly 20) | passes (this cell's side; the broker is branch 34) |
| case 28 | L1 | `test_audit_and_start.py::test_case28_*` | passes |
| case 29 | L1 | `test_approvals.py` (the steward token's `aud`: `neo4j-steward`; with all walls also `neo4j-steward-allwalls`) | passes (branch 54: until then the token carried the Ontop steward names only, so a Neo4j steward instance refused it, `session_wrong_audience`) |
| case 30 | L1, L2 | the exact `aud` of every kind: `test_sessions.py` (agent), `test_systems.py` (system), `test_other_kinds.py::test_case16_*` (build test) and the cross-region test, `test_approvals.py` (steward); `test_l2.py::test_build_test_*`: `graph-slot`, no `ontop-slot`, no Ontop steward name | passes (branch 54) |
| section 10 | L2 | `checks/l2.sh` steps 3 and 4; `test_l2.py::test_ses16_*`, `test_keycloak_away_*` | passes |

## Runs of branch 33 (`feat/systems-door`)

| Level | Command | Result |
|---|---|---|
| L1 | `docker build -f services/session-service/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp-t33/python-base .` | 159 passed, 8 xfailed (SES-10 to SES-13 and cases 17, 18, 21, 24: branch 31) |
| L2 | `sh services/session-service/checks/l2.sh` | passes (integration of phase D: all steps ok, 17 tests in the main suite, 165 s) |
| L3, L4 | `sh services/sample-system/checks/l3.sh`; `COMPOSE="docker compose -p <project>" sh services/sample-system/checks/stack_check.sh` | L3 passes (integration of phase D); L4 not run yet (full stack) |

L1 result of branch 31: `docker build -f services/session-service/Dockerfile --target test .`: 198 passed,
3 xfailed (branch 33) in 56 s.

## Runs of branch 54 (`feat/retire-ontop`)

The slot session audience is `graph-slot` in agent, system, build-test and cross-region tokens;
steward tokens carry `neo4j-steward` (and `neo4j-steward-allwalls`) and no Ontop name.

| Level | Command | Result |
|---|---|---|
| L1 | `docker build -f services/session-service/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp-h/python-base .` | 226 passed |
| L2 | `sh services/session-service/checks/l2.sh` (project `ifp-t17-session`) | passes: every step ok, 17 tests in the main suite. `compose.test.yaml` mounts the two steward copy volumes into `volumes-init-eu` (since branch 53 the job refuses to run without them; the L2 had not been run since) |
