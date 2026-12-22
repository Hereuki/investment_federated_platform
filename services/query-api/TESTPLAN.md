# Test plan: query-api

full plan: docs/test-plans/query-api.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f services/query-api/Dockerfile --target test .` from the repository root.
Cases 1 to 3 and 5 to 8 run once per mode (`agents`, `steward`, `systems`, `xregion`).

| # | Case | Test |
|---|---|---|
| 1 | `GET /healthz` answers 200 with exactly `status`, `service`, `cell`; `service` is the identity of the mode | `test_healthz_answers_200_with_the_identity_of_the_mode` |
| 2 | `GET /readyz` answers 200 with `status: ready` and no checks | `test_readyz_answers_200` |
| 3 | every other path answers 501 with the standard error body, code `not_implemented` | `test_every_other_path_answers_501_with_the_standard_error_body` |
| 4 | the header `X-IFP-Request-Id` is made when absent and returned unchanged when given | `test_the_request_id_is_returned` |
| 5 | each required setting of the mode, when missing, is named in the message | `test_a_missing_setting_is_named` |
| 6 | a missing setting stops the start: exit code not 0, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 7 | the image refuses to start when `IFP_SERVICE` does not match `QUERY_API_MODE` | `test_the_identity_must_match_the_mode` |
| 8 | each mode loads its own list of settings | `test_each_mode_loads_its_own_settings` |
| 9 | an unknown `QUERY_API_MODE` is refused | `test_an_unknown_mode_is_refused` |
| 10 | secrets do not show when the settings are printed | `test_secrets_are_not_printed` |

In mode `agents`, case 2 does not apply (`/readyz` has the checks `keys` and `generated`) and
case 3 skips `/v1/...` paths, which the agents mode serves.

## Demo depth, mode `agents`

Unit tests in `tests/test_agents.py`: decimals with the fixed scale, `dateTime` with `Z`, the
slice template filled with typed values only, refused values (unknown field, a field the token
owns, injection in an entity id) build no query, the other encoders, facts in row order with
statement, subject and provenance, truncation, restricted entities removed.

Compose test `itest/test_slice.py` (`compose.test.yaml`), the slice check of plan branch 18:

| Case | Expected |
|---|---|
| risk analyst's session of `eu-m001`, Risk agent calls `factor_exposure_changes` for `PRT-EU-M001` | 200; envelope verifies (signer `query-api`, session, run); build `eu-m001`; 8 facts, MOMENTUM `-0.12` first, TERM `0.00` last |
| audit | `query.opened` with the session; one `query.closed` `ok` with `fields.envelope_id` and `fact_count` 8 |
| portfolio of another wall (`PRT-EU-M002`) | 200, `facts: []` |
| session of `eu-m002` presented by `agent-risk-m001` | 403 `session_holder_mismatch` |
| a caller that is not an agent (`ask-service`) | 403 `caller_not_allowed` |
| body names `wall_scope` | 422 `validation_failed` with `audit_ref` |
| the session after `ask-service` closed it | 401 `session_closed` |

## Later

The other cases of the full plan.
