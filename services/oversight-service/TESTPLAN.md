# Test plan: oversight-service

Full plan: `docs/test-plans/oversight-service.md` (OVS-01 to OVS-16). The contract's own cases are
in `docs/contracts/api/oversight-service.md`, section 10 ("case n" here).

| Level | Command (from the repository root) | Where |
|---|---|---|
| L1 | `docker build -f services/oversight-service/Dockerfile --target test .` | `tests/test_oversight.py`, `tests/test_settings.py` |
| L3/L4 on the running platform | `sh services/oversight-service/checks/stack_check.sh` (`COMPOSE="docker compose -p <project>"`) | `checks/stack_check.py` |

## Where each case is

| Id | Level | Test | State (branch 31) |
|---|---|---|---|
| OVS-01 | L1, stack | `test_case10_ovs01_*`; stack step "window" | L1 passes; stack pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-02 | L1 | `services/session-service/tests/test_approvals.py::test_case20_*` (the steward cannot decide at all: `test_case5_*` here) | passes |
| OVS-03 | L1 | `test_case5_ovs03_*` (gate); `session-service` `test_case23_*` (a data steward deciding: 403) | passes |
| OVS-04 | L1 | `test_case4_ovs04_*` (passed on); `session-service` `test_case22_*` | passes |
| OVS-05 | L1 | `services/query-api/tests/test_steward.py::test_all_walls_needs_*`, `session-service` `test_case19_after_valid_until_*`; the supervisor's check 10 (ONT L2) | passes in L1; L2 of the supervisor already in branch 14 |
| OVS-06 | L1, stack | `test_case1_ovs06_*`; stack step "restrict" | L1 passes; stack pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-07 | L1 | `test_case2_ovs07_*`; `session-service` `test_case20_*` | passes |
| OVS-08 | L1, stack | `test_case6_ovs08_*`; stack step "lift" | L1 passes; stack pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-09 | L1, stack | `test_case18_ovs09_*`; stack step "erasure" | L1 passes; stack pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-10 | L1 | `test_case19_ovs10_*` (portal, an agent, query-api, steward-query, wall-tests) | passes |
| OVS-11 | L1 | `test_ovs11_*`: the acting person is the token's subject; a body naming another person is refused by session-service | passes |
| OVS-12 | L1, stack | `test_case17_ovs12_*`; stack step "restrict" (the event look-up by carl, refused for stella) | L1 passes; stack pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-13 | L1 | `services/session-service/tests/test_approvals.py::test_case23_a_request_older_than_1800_seconds_expires` (expired, audited, refused later) | passes |
| OVS-14 | stack | stack step "window" through the portal's API path (the browser half: WEB-20, branch 36's e2e) | pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-15 | stack | `stack_check.sh`: no route from `portal-eu` to `oversight-service-eu` | pass (integration of phase D, full stack `ifp-main`, stub) |
| OVS-16 | L1 | `test_release_loaded_is_written`, `test_with_its_keys_and_files_the_service_starts` | passes; see the gap below |
| case 7 | L1 | `test_case7_*` (registry stopped: failed, used, nothing changed, a new request succeeds; a refusal with its code) | passes |
| case 8 | L1 | `test_case8_*` | passes |
| cases 10 to 16 | L1 | `test_case10_*` to `test_case16_*` | pass |
| case 17 | L1 | `test_case17_ovs12_*` | passes |
| case 20, 21 | L1, stack | `test_case20_*`, `test_case21_*`; stack step "screens" | L1 passes |
| case 22 | L1 | `test_case22_*` | passes |
| case 23 | L1; L4 | `test_case23_*` (`ROLE_GATE=off`); `checks/case23_check.sh` (branch 37: oversight-service-eu recreated with `checks/role-gate-off.yaml`, stella.steward lists the restrictions and looks up a `restriction.added` event, then the service is put back with the plain Compose files) | L1 passes; L4 **pass** on the clean run (branch 37, 36 s): 403 `oversight_session_required` from steward-query and from audit-service, no restricted entity; the restriction added for it lifted again; the gate back on |
| case 24 | stack | the relay limit of 150 s (portal and ask-service) | written in portal and ask-service; not run on the stack (no check makes a relay wait 150 s) |
| ARS-08 | stack | `stack_check.sh` "turn" phase (research-q2 while the restriction is in force; needs the stub model) | pass (integration of phase D, full stack `ifp-main`, stub) |
| QRY-24 | stack | stack step "console" and "window" | pass (integration of phase D, full stack `ifp-main`, stub) |
| ACL-07 | stack | "client" phase: client-q2 by clara.client, then no name of the client or the contact in a `pg_dump` of schema `aud` (needs the stub model) | pass (integration of phase D, full stack `ifp-main`, stub) |
| ACL-08 | stack | "erase-contact" phase, only with `ACL08=1` (it destroys the key of `CCT-EU-0001` for good): two people erase the contact, the answer of ACL-07 can no longer be read; the trail still verifies | pass (integration of phase D, full stack `ifp-main`, stub) |

## Gap settled

The test plan's "Test data" names a database `oversight` and an OVS-16 "migrations apply once".
The contract gives this service no database and no database network (`api/oversight-service.md`,
sections 2 and 8; approvals are kept by `session-service`). Settled for the contract: OVS-16 is
"start twice: `release.loaded` is written at each start, nothing else is kept"; the migrations
part belongs to `session-service` (SES-21).

## Branch 46: the Cypher console (api/oversight-service.md 5.6)

`tests/test_steward_engine.py` (L1): case 25 (the list offers `cypher`; any other operation
refused), 27 (a `cypher` query goes to `/v1/steward/cypher`;
`copy_loaded_at` equals the envelope's `time_pair.known_at`), 29 (refused statements passed on, the
session closed), 30 (503 `steward_copy_unavailable` passed on, the session closed). Cases 28 (the
barrier after P5) and 31 (a compliance officer, all walls) run on the stack.

Removed in branch 54: case 26 (`cypher` refused while the engine is `ontop`) and the L1 test of
answers without a load time - Ontop removed (branch 54). `STEWARD_ENGINE` is gone; the console
has the one operation `cypher` (`test_oversight.py` uses it for cases 11 to 16).
