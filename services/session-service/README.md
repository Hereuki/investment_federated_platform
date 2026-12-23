# session-service

The image `ifp/session-service` (container `session-service-<cell>`). It turns a verified
Keycloak token into the platform's own session token, bound to ONE wall scope, one region and
one purpose, and it is the only signer of that token. It keeps the list of sessions and knows
which are closed. It never reads business data and never answers a question.

Contract: `docs/contracts/api/session-service.md`; token formats: `docs/contracts/tokens.md`
(sections 2, 3, 5); policy input: `docs/contracts/api/opa-policy.md`, section 5; table:
`docs/contracts/data-model.md`, 5.3. Test plan: `docs/test-plans/session-service.md` and
`TESTPLAN.md` here.

## What is built (branches 17 and 31) and what is not yet

| Path | Callers | State |
|---|---|---|
| 5.1 `GET /v1/keycloak/jwks` | `ask-service`, `oversight-service` | built |
| 5.2 `GET /v1/contexts` | `ask-service` | built, with `other_cell_contexts` |
| 5.3 `POST /v1/sessions` | `ask-service` | built |
| 5.4 `POST /v1/steward-sessions` | `oversight-service` | built in branch 31 (`app/approvals.py`): `<cell>-public`, or all walls for a compliance officer alone (1800 s after the sign-in) or a data steward with an approved window of their own |
| 5.5 `POST /v1/system-sessions` | `sys-*` | built in branch 33 (`app/systems.py`): always the "no wall" scope `<cell>-public`; see "How a system session is issued" |
| 5.6 `POST /v1/build-test-sessions` | `projection-builder` | built |
| 5.7 `POST /v1/xregion-sessions` | `xregion-broker` | built: the side of the cell that is asked (entitlement, `azp` of either portal, the daily budget of 20 from `caps`) |
| 5.8 `GET /v1/sessions/{sid}/state` | the four query API instances, `llm-gateway` | built |
| 5.9 `POST /v1/sessions/{sid}/close` | `ask-service`, `oversight-service`, `projection-builder`, `xregion-broker` | built, and the sweep that closes expired sessions once a minute |
| 5.10 approvals | `oversight-service` | built in branch 31 (`app/approvals.py`, `app/approval_store.py`): request, list, read, decision, cancel (revokes the sessions of the window), the one-use approval token |

## Two-person approvals and steward sessions (5.4, 5.10; branch 31)

- Who may act is read from the acting person's own Keycloak token only: a `data-steward`
  requests `all_walls_session`; a `compliance-officer` requests the three other kinds and
  approves every kind (`tokens.md`, 5.1); both hold this cell's region; both signed in at most
  `APPROVAL_MAX_AUTH_AGE_SECONDS` ago. Requester = approver: 403 `same_person` (the table's
  check `approval_two_people` refuses it as well).
- Every change of a record is written with its event in one transaction
  (`approval.requested`, `approval.decided` with `step` `decided`, `cancelled` or
  `token_issued`); a refusal is `approval.refused` (best effort). Events carry the target as
  `target_count` only.
- A pending record older than `APPROVAL_PENDING_SECONDS`, or an approved one past
  `valid_until`, becomes `expired` when it is next touched (410 `approval_expired`, audited as
  `approval.decided` with `decision = expired`, actor the requester). There is no sweep for
  approvals.
- A cancel closes every open session issued under the approval, reason `revoked`, and writes
  `session.closed` for each after the commit (`closed_by = session-service`).
- The approval token (`ifp_common.session.sign_approval_token`): `aud` `registry-api` for the
  restriction kinds, `audit-service` for `erasure`; the record is `used` before the token is
  returned; a second request is 409 `approval_already_used`.
- Steward session token: `kind = steward`, `aud` = `steward-query`, `ontop-steward`,
  `catalog-api`, `audit-service` (+ `ontop-steward-allwalls` for all walls), `flags.oversight`
  for a role with `oversight: true`, `purpose` `compliance_oversight` for a compliance officer
  else `stewardship`, `exp` never later than `flags.all_walls_exp`. The row keeps
  `approval_id`, so a cancel finds the sessions of a window.

## How a system session is issued (5.5, branch 33)

`app/systems.py`. Reached only through `api-door-<cell>` (`/session/v1/system-sessions`). In
this order:

1. The assertion: checks 1 to 8, allow-list `sys-*` (any other caller: 403
   `caller_not_allowed`).
2. The Keycloak token: every check of `tokens.md` 2.5, with only the registered system clients
   (`sys-<system>` of every contract with `caller.kind = "system"`) allowed. A person's token
   (`azp` `ifp-portal-<cell>`): 403 `keycloak_client_not_allowed` (audited as `call.refused`).
3. The token carries `ifp_system` and its client is `sys-<ifp_system>`; otherwise 403
   `keycloak_client_not_allowed`.
4. The body is exactly `{}`. A request cannot name a scope, a contract or anything else: any
   field, a list, no body or not JSON is 422 `validation_failed` (SES-15).
5. The assertion's `iss` is `sys-<ifp_system>`: an assertion of another identity with the
   system's token is 403 `system_key_mismatch`.
6. The system's contract (`caller.system = <ifp_system>`) gives `projection`, `contract` and
   `purpose`; the scope is always `<cell>-public` (`walls = []`); `holder = sys-<system>`,
   `sub = system:<system>`, `aud = [systems-query, ontop-slot, catalog-api, audit-service]`,
   `tp = latest`, no run ids.
7. opa (`ifp/session/allow`, kind `system`; the policy refuses a walled scope to a system with
   `system_scope_not_public`, the second barrier), then the row and `session.opened` (actor
   `system:<system>`, `asked_by` the system) in one transaction, then the token: the same
   `issue` as every other kind.

Refusals of steps 3, 5 and 7 are written as `session.refused` (best effort, actor
`system:<system>`). Nobody can close a system session; it ends at `expires_at` (600 s).

## How a session is issued (5.3)

1. The service assertion (checks 1 to 8 of `tokens.md`, 1.2), then the Keycloak token
   (`ifp_common.keycloak.KeycloakVerifier`: RS256 against the JWKS of
   `KEYCLOAK_INTERNAL_URL`, `iss` = `KEYCLOAK_ISSUER` (never fetched), `exp`, `aud` contains
   `PLATFORM_AUDIENCE`, `azp` is `ifp-portal-<cell>` or `sys-<system>` of a registered
   system). A refused credential is audited as `call.refused`.
2. The body: exactly the seven fields; the agent one of five; the time pair `latest` or a
   fixed pair with `known_at` not in the future and `as_of` not after it; the run id,
   conversation id, turn id and question hash all given (a turn) or all null (a session
   without a question). Anything else: 422 `validation_failed`.
3. The service's own entitlement check (`app.api.entitled`): the scope is looked up by id;
   one scope of this cell, not `<cell>-all`; its region held; every wall held and registered
   for the cell; one of the person's roles may use the agent; a standing build exists for
   (agent, scope slug). Otherwise 403 `not_entitled` and `session.refused`; `opa` is not asked.
4. Contract, projection, purpose and holder are derived, never read from the request.
5. `opa` (`POST <OPA_URL>/v1/data/ifp/session`, 2 seconds): only `result.allow == true`
   goes on; a "no", no decision or another status is 403 `policy_denied`; no answer 503
   `policy_unavailable`. Both audited as `session.refused` with the policy's reason codes.
   The decision id is opa's `decision_id` or a new UUID (log `decision_id_made`).
6. The token is signed (`ifp_common.session.sign_session_token`, which refuses a token with
   walls that are not exactly those of the one scope); the row of `ses.session` is inserted
   and `session.opened` is written inside the same transaction. If the event cannot be
   written the row is rolled back: 503 `audit_unavailable`, no token.

## For the branches that use it

| Branch | Uses | What to know |
|---|---|---|
| 16 projection builder | `POST /v1/build-test-sessions` `{projection, wall_scope, time_pair}` with its assertion | token `kind = build_test`, `aud = ["ontop-slot"]`, `exp = iat + 900`, `sub = service:projection-builder`, `contract` = the agent contract of the projection, `purpose = build_verification`. Unknown projection, unknown or all-walls scope: 422. Close it with `POST /v1/sessions/{sid}/close {"reason": "work_done"}` |
| 18 query API, 19 gateway | `GET /v1/sessions/{sid}/state` on every request (`ifp_common.session.require_open`) | `{sid, open, expires_at, closed_at, close_reason}`; unknown id 404. Verify the token with `ifp_common.session.verify_session_token(token, "<audience>", keyset, caller)` against `public/session/session-service.pub` (kid `<cell>.session-service.session`) |
| 21 ask-service | `GET /v1/contexts`, `POST /v1/sessions`, `POST /v1/sessions/{sid}/close`, `GET /v1/keycloak/jwks` | the Keycloak token exchanged for `ifp-platform-<cell>` in `Authorization`; close with `answer_filed`, `turn_failed` or `cancelled` |
| 22 portal | nothing directly (no network to this service) | the contexts reach it through ask-service |

The session token is an EdDSA JWT, header `typ = ifp-session+jwt`, with exactly the 28 claims
of `tokens.md`, 3.1; `exp = iat + SESSION_TTL_SECONDS` (600) for every kind but
`build_test` (900). A session is open until it is closed or `expires_at` passes; a closed
session's token still verifies, so the query instances and the gateway must ask the state.

## Data

Database `session`, schema `ses` (`migrations/0001_session.sql`, applied at start as
`session_owner` under the advisory lock 7203): `ses.session` and `ses.approval` as in
`data-model.md`, 5.3. `session_app` may insert and read, and may update only the close
(`closed_at`, `close_reason`) and the decision columns of an approval; it has no `DELETE`. A
trigger refuses any change to a closed session and any change of another column. Checks keep
one wall scope id per row, a close with its reason, and two different people on an approval.

## Settings

Environment variables only (`app/config.py`); section 3 of the contract. The topology sets
the first twelve; the others take their defaults.

| Variable | Default | Meaning |
|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | set by Compose | `eu`/`us`, `EU`/`US`, `session-service` (the image refuses another) |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | `/run/ifp/keys`, `info` | |
| `PLATFORM_DB_HOST`, `PLATFORM_DB_PORT`, `DB_NAME` | -, `5432`, `session` | the database |
| `IFP_PW_SESSION_OWNER`, `IFP_PW_SESSION_APP` | demo secrets | the two roles |
| `KEYCLOAK_ISSUER` | - | `http://localhost:8082/realms/ifp`; compared with `iss`, never fetched |
| `KEYCLOAK_INTERNAL_URL` | - | `http://keycloak:8080`; the JWKS is fetched from it |
| `PLATFORM_AUDIENCE` | - | must be `ifp-platform-<IFP_CELL>` |
| `OPA_URL`, `AUDIT_URL` | - | `http://opa-<cell>:8181`, `http://audit-service-<cell>:8000` |
| `SESSION_TTL_SECONDS` | `600` | at most 600 |
| `BUILD_TEST_TTL_SECONDS` | `900` | at most 900 |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | `600` | |
| `APPROVAL_MAX_AUTH_AGE_SECONDS`, `APPROVAL_PENDING_SECONDS`, `APPROVAL_USE_SECONDS`, `ALL_WALLS_WINDOW_SECONDS`, `APPROVAL_TOKEN_TTL_SECONDS` | `900`, `1800`, `600`, `1800`, `120` | the approval rules (5.4, 5.10) |

## Start-up and health

Before `/healthz` answers 200: settings, keys (`own/assertion.key`, `own/session.key`,
`public/keys.json` with the session key), `generated/policy/data.json`,
`generated/contracts/` (checked against the policy data), `generated/release.json`, the
migrations. A missing piece stops the start with one sentence and exit code 1.
`release.loaded` is then written in the background, retried (1 s, doubling, at most 30 s)
until `audit-service` takes it. `/readyz` checks `db`, `keys`, `identity` (a JWKS is held or
can be fetched), `policy` (`GET /health` on opa) and `audit` (`/healthz` of audit-service).

Failure behaviour as section 10: without Keycloak and without a kept JWKS every path with a
Keycloak token is 503 `identity_unavailable` (state, close and build-test sessions go on);
without opa no session (503 `policy_unavailable`); without the audit service no session
(503 `audit_unavailable`) but contexts, state, the JWKS and close (not audited, log
`close_not_audited`); without the database 503 `platform_db_unavailable` everywhere but the
JWKS.

## Tests

From the repository root, Docker only.

```
docker build -f services/session-service/Dockerfile --target test .     # L1
sh services/session-service/checks/l2.sh                                 # L2
sh deploy/images/keycloak/tests/l2.sh                                    # real Keycloak tokens (step 6)
```

L1 runs the unit tests while the image builds: the application with a database in memory, an
audit stand-in, a test realm key, and the real policy engine (the opa binary and the
generated bundle, started on the loopback). L2 starts a throw-away Compose project
(`ifp-t17-session`, no published port): the platform's database image and key jobs, the
platform's opa image, stand-ins for audit-service and Keycloak, two instances of this image on
one database; then it restarts one, stops opa, stops the database; and removes everything.
Step 6 of the Keycloak image's L2 asks a session service with real sign-ins (the slice check
and KCK-10). The cases: `TESTPLAN.md`.

## Measured

- L1: 198 tests pass, 3 are expected to fail (branch 33), about 56 seconds (branch 31).
- L2 of branch 31 (`l2/tests/test_approvals_l2.py`): written, not run yet - integration.
- L2 (`checks/l2.sh`, three runs on one machine): every step ok; the main suite about 52
  seconds (the expiry case waits for the minute sweep). After the whole suite each instance
  used about 52 MiB of its 160 MiB limit (`docker stats`).
- A real 202-group token (KCK-10): an `Authorization` header of 6,941 bytes is accepted; the
  session token issued for it has 1,453 characters.

## Choices

- The service's own entitlement check and opa's rule are two separate pieces of code (fix
  D3). opa is asked only after the own check passes.
- The row and `session.opened` are one transaction; the token is signed before, and thrown
  away if the transaction fails. A commit that fails after the event was stored leaves a
  `session.opened` without a row and no token (the verify command of audit-service reports an
  opened event without its close).
- A second close returns the first close (`closed_at`, `close_reason`) with `audit_ref: null`:
  the table has no column for the event id of the first close.
- `session.refused` names `wall_scope` only when the requested text has the form of one scope
  id, so that free text never lands in the trail.
- The cross-region budget is counted per person and UTC day under a lock per person, so two
  instances never give a 21st session.
- The steward and approval paths answer 501 after the assertion check until branch 31; their
  test cases are written and marked expected to fail.
