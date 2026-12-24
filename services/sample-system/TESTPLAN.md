# Test plan: sample-system

Contract cases: `docs/contracts/api/sample-system.md`, section 7 (S1 to S6). The stack cases of
the systems path are in `systems/TESTPLAN.md`.

| Level | Command (from the repository root) | Where |
|---|---|---|
| L1 | `docker build -f services/sample-system/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .` | `tests/`: the application and its round against `FakeDoor` (`tests/conftest.py`), a stand-in of the door and the three services behind it, as strict as they are on what the system sends |
| L3 | `sh services/sample-system/checks/l3.sh` | the real image behind the real door, Keycloak, session-service and systems-query, in a throw-away project |
| L4 | `COMPOSE="docker compose -p <project>" sh services/sample-system/checks/stack_check.sh` | the running platform |

## Cases

| # | Case | Level | Test |
|---|---|---|---|
| S1 | a round against a fake door: the four calls in order (and the key once), each with a fresh assertion whose `aud` is the forwarded service and whose `pth` is the path that service sees | L1 | `test_round.py::test_s1_*` |
| - | the envelope key is fetched once and kept; every round signs in again (no token kept) | L1 | `test_the_envelope_key_is_fetched_once_and_kept` |
| - | each step's failure ends the round with its step and code (Keycloak's, the platform's, the door's 502, an answer without a token) | L1 | `test_a_failed_step_ends_the_round_with_its_code` (9 cases), `test_the_door_cannot_be_reached` |
| - | a session that is not the no-wall scope is not used; an envelope that does not verify, signed by another key, or of a walled build is refused | L1 | `test_a_session_that_is_not_*`, `test_an_envelope_*` |
| - | an error body whose "code" is not a code is not taken (no value reaches the status or the log) | L1 | `test_an_answer_that_carries_a_value_as_code_is_not_taken` |
| - | `/healthz` once the key is loaded; `/readyz` 503 before the first success, 200 after, 503 after a failure; `/v1/status` | L1 | `test_app.py` |
| S6 | the door stopped for one round: the round fails, `last_round_ok` false, `/healthz` stays 200; the next round succeeds | L1; L3 | `test_a_successful_round_then_a_failed_one_then_a_successful_one`; `services/sample-system/checks/l3.sh` step 6 |
| - | the log line `sample.round` (ok, count, duration; step and code on failure); no fact, token or secret in the log or the status | L1 | `test_the_status_and_the_log_hold_no_fact`, `test_a_failed_round_logs_the_step_and_the_code` |
| - | an unexpected error does not stop the loop | L1 | `test_an_unexpected_error_does_not_stop_the_loop` |
| - | settings: a missing or wrong one is named; another `IFP_SERVICE` refused; the secret not printed; no key: exit 1 with one plain line | L1 | `test_settings.py` |
| S2 | after the start, `last_round_ok` true within 3 minutes of `first-builds-<cell>` | L3; L4 | `services/sample-system/checks/l3.sh` step 3; `services/sample-system/checks/stack_check.sh` (EDG-13) |
| S3 | `session.issued` (the trail's `session.opened`) with `sub` `system:sample-dashboard`, scope `<cell>-public` | L3; L4 | `services/sample-system/checks/l3.sh` step 5; `stack_check.sh` |
| S4 | the program with another identity's key: step 2 refused | L3 (an assertion in the system's name signed with another key: 401 `assertion_invalid`); the run with another registered identity belongs to `wall-tests-<cell>` | `services/sample-system/checks/probe.py`; with another identity: `tests/wall/check.sh` part 3 (check `systems`, both cells): 403; `system_key_mismatch` or `caller_not_allowed` are both accepted (owner's decision, branch 35): the suite's other identity, `wall-tests`, is on no allow-list, so check 8 refuses it before the key match, and a second registered system does not exist |
| S5 | step 3 with `fund_holding_weight` of contract `risk`: refused, no fact | L3; L4 | `services/sample-system/checks/probe.py` (D6) |

## Runs

| Level | Result |
|---|---|
| L1, branch 33 | `39 passed` (`docker build ... --target test`, base image `ifp-t33/python-base` built from this branch) |
| L3 | passes (integration of phase D: all steps ok, 420 s; memory sample-system 46 MiB of 64, systems-query 82 of 160, api-door 13 of 64) |
| L4 | all ok on the full stack `ifp-main` (integration of phase D, stub, after a clean start: 38 ok, 1 xfail for the US path, 769 s, most of it EDG-15's name look-ups; memory after the full gate: sample-system-eu peak 56 MiB of 64, systems-query-eu 90 of 160, api-door-eu 23 of 64, oom_kill 0). Its first run failed twice in the check: EDG-14's host requests used `curl -o /dev/null`, which a native Windows curl cannot open under `MSYS_NO_PATHCONV=1` (every code read "404000"); JKI-12 counted `sample-system-us`, which mounts the same sub-path of the US cell's own key volume. Both fixed |
