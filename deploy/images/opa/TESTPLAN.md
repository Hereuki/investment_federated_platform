# Test plan: ifp/opa and the policy bundle

The cases are those of `docs/test-plans/policy-bundle.md` (POL-01 to POL-25) and of
`docs/contracts/api/opa-policy.md`, section 13 (C13-1 to C13-16). Test names carry the id
(`test_pol07_...`, `test_c13_4_...`); a test checks that every POL id has test code.

Scope of branch 07: the EU cell. The rules and the data are the same for both cells; the
tests use EU inputs. Cases that only the US cell has are listed at the end.

## Where the tests are

| Level | Where | How they run |
|---|---|---|
| L1 Rego | `policy/rego/<name>_test.rego`, fixtures `policy/tests/fixtures/<kind>.json` (as `data.fixtures.<kind>`) | stage `opa-test`: `opa check --strict`, `opa test` in the OPA image |
| L1 Python | `policy/tests/test_*.py` | stage `test`: pytest, with OPA's binary |
| L2 | `deploy/images/opa/tests/l2/` | `sh deploy/images/opa/tests/l2/l2.sh [preview\|runtime]` |
| L3, L4 | `deploy/images/opa/tests/stack/` | against a running stack; not run in branch 07 |

`docker build -f deploy/images/opa/Dockerfile --target test .` runs both L1 parts.

## Cases

| Id | Level | Test | State |
|---|---|---|---|
| POL-01 | L1 | stage `opa-test`; `test_rules.py`: `test_pol01_*` (strict check, all pass, coverage per file printed and at least 95 %, a failing test fails the run) | passes |
| POL-02 | L1 | `session_test.rego`: `test_pol02_*` (empty, none, unknown top or nested field, missing purpose, wrong type, unknown kind); the same for query and build | passes |
| POL-03 | L1 | `test_pol03_risk_analyst_risk_agent_eu_allowed` | passes |
| POL-04 | L1 | `test_pol04_risk_analyst_trading_agent_denied` | passes |
| POL-05 | L1 | `test_pol05_purpose_not_in_list_denied` | passes |
| POL-06 | L1 | `test_pol06_claims_m001_scope_m001_within` | passes |
| POL-07 | L1 | `test_pol07_*` (a scope of two walls, a restricted-list scope) | passes |
| POL-08 | L1 | `test_pol08_*` (EU claims, request in the US cell; cell and region disagree) | passes |
| POL-09 | L1 | `test_pol09_*` (no approval, no basis, expired, valid) | passes |
| POL-10 | L1 | `test_pol10_walled_eu_any_stamp_local_only` | passes |
| POL-11 | L1 | `test_pol11_*` | passes |
| POL-12 | L1 | `test_pol12_*` | passes |
| POL-13 | L1 | `test_pol13_*` (the shared rule with the allowance on: synthetic, stamp missing, not synthetic) | passes |
| POL-14 | L1 | `test_pol14_*` (`chosen` null, `refusal` = `no_model_permitted`) | passes |
| POL-15 | L1 | `test_pol15_*` (another contract's template; `latest_value` with a fixed time pair) | passes |
| POL-16 | L1 | `test_pol16_*` (system: walled scope refused, public allowed) | passes |
| POL-17 | L1 | `test_pol17_*` (unknown scope, scope of another region, cell and region disagree) | passes |
| POL-18 | L1 | `test_property.py`: every subset of the six walls against every scope, and 3000 random claims (seed `POL18_SEED`), against a set inclusion written in the test; the `wall_not_entitled` code agrees too | passes |
| POL-19 | L2 | `l2.sh` + `l2_checks.py`: eight writes refused with 401, decisions unchanged afterwards; unit level in `system_authz_test.rego` | passes (preview and runtime) |
| POL-20 | L2 | `l2.sh`: healthy by the baked-in probe; probe exits 0 with the server up and 1 with nothing listening; `/health` and `/health?bundles` 200 | passes |
| POL-21 | L2 | `l2.sh`: read-only root, image user 1000:1000, every process uid 1000 | passes |
| POL-22 | L1 | `test_fingerprint.py`: same files same revision; any changed bundle file, rule source, data source or contract changes it; a YAML comment or a test file does not | passes |
| POL-23 | L3 | `sh deploy/images/opa/tests/stack/pol23.sh ifp-main` (stops `opa-eu`, asks the slice question with `stack/slice_ask.py` in `portal-eu`, expects 503 `policy_unavailable`, starts `opa-eu` again) | pass (integration of phase D, full stack `ifp-main`, stub: `503 policy_unavailable` with an audit reference; the same question with `opa-eu` up: 201; `opa-eu` healthy again; 21 s) |
| POL-24 | L4 | `stack/compose.yaml`: from `agent-risk-m001-eu`, `agent-research-public-eu` and `portal-eu`, `opa-eu` is not reachable | `tests/wall/check.sh` part 2 (cases "POL-24" and "POL-24 (stack form, opa TESTPLAN)", both cells): passes (branch 35) |
| POL-25 | L1 | `test_consistency.py`: walls of the policy data = realm groups = demo-users.yaml; roles and regions likewise | passes; the comparison with `generated/policy/data.json` is expected to fail until 08 |

Contract section 13: C13-1 to C13-12 and C13-11a, C13-11b are Rego tests (`test_c13_*`);
C13-13 and C13-14 are in `l2_checks.py`; C13-15 is `test_c13_15_manifest_roots_and_revision`
for the rendered bundle and `test_todo_generated_policy_is_the_rendered_policy` for
`generated/policy/` (expected to fail until 08; the `release.json` part is branch 08's);
C13-16 belongs to each calling service's own tests.

## The to-do of CHANGES-AFTER-REVIEW 4.5 for branch 07

| To-do | Test |
|---|---|
| the real `generated/policy/data.json` | `test_todo_generated_policy_is_the_rendered_policy`: expected to fail until 08 (branch 08 owns `generated/`) |
| its wall scopes, role agents and standing builds equal `demo-users.yaml` | `test_todo_wall_scopes_equal_demo_users`, `test_todo_role_agents_equal_demo_users`, `test_todo_standing_builds_equal_demo_users` (on the rendered data) |
| `welcome` reads the policy data | `services/welcome/tests` |

## Not tested here (US cell only)

- The US cell's own inputs: US users, US mandates and restricted lists, `us-all` steward
  sessions, the US cell's `cell_synthetic_demo = true` setting of the gateway. The rules are
  the same; POL-13 tests the shared rule with the allowance on.
- Decision time under load*.
