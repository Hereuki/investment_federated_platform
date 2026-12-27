# oversight-service

The image `ifp/oversight-service` (container `oversight-service-<cell>`): what data stewards and
compliance officers do. Two-person approvals, adding and lifting a restriction, erasure, the
steward screens (glossary, data products, contracts, builds, feedback), the steward query console
and the audit look-up. It keeps no data of its own and takes no access decision by itself:
`session-service` decides who may act, and the services that execute an action check the approval
token themselves.

Contract: `docs/contracts/api/oversight-service.md`; approval records and tokens:
`docs/contracts/tokens.md`, section 5. Test plan: `docs/test-plans/oversight-service.md` and
`TESTPLAN.md` here. Built in branch 31 (`feat/steward-route-and-oversight`).

## How a request goes

1. The caller is `ask-service` only (its assertion, checks 1 to 8 of `tokens.md` 1.2); the person's
   own Keycloak token is checked with Keycloak's keys from `session-service`
   (`GET /v1/keycloak/jwks`, kept `KEYCLOAK_JWKS_CACHE_SECONDS`); `azp` must be
   `ifp-portal-<cell>`. A refused credential is `call.refused`.
2. The area gate (`app/api.py`, `gate`): the steward area needs a role with `steward: true`, the
   approval paths `steward` or `oversight`, the restrictions and the audit look-up (and a
   decision) `oversight: true` (the roles of `generated/policy/data.json`). Otherwise 403
   `not_entitled` and `call.refused`. The gate only keeps obviously wrong requests away; the
   binding checks are made by `session-service` (roles, two people, recent sign-in), by the
   readers of the steward session token, and by the executors of the approval token.
3. Every read through `catalog-api`, `audit-service` or `steward-query` opens ONE steward session
   for the request (`POST /v1/steward-sessions` with the person's token; `all_walls` and
   `approval_id` from the request) and closes it when the request ends (`work_done`), whatever
   the outcome. The session token is checked with the session key before it is carried on.
4. Answers and errors of the callees are passed on unchanged (README.md 4.4, rule 4).

| Path | What |
|---|---|
| `GET /v1/steward/glossary[/{term}]` | catalog-api, with a steward session |
| `GET /v1/steward/data-products[/{product_id}]` | catalog-api; one product with its lineage |
| `GET /v1/steward/contracts[/{contract}]` | cut from the image's compiled contracts; no call, no session |
| `GET /v1/steward/builds` | registry-api with `wall_scope` `<cell>-public`; with `all_walls=true` an all-walls session is opened first (the proof) and `wall_scope` is `<cell>-all` |
| `GET /v1/steward/feedback` | audit-service `feedback.recorded` events, reduced to rating, category, incident: no text |
| `GET /v1/steward/console/operations`, `POST /v1/steward/console/queries` | the fixed list (one operation, read-only Cypher on a steward copy); a query goes to `steward-query` (`POST /v1/steward/cypher`), its envelope is verified (`signer` `steward-query`, else 422 `envelope_invalid`) |
| `POST/GET /v1/oversight/approvals`, `GET .../{id}`, `POST .../{id}/cancel` | session-service, the person's token, unchanged |
| `POST /v1/oversight/approvals/{id}/decision` | session-service; an approved restriction or erasure is executed at once by the approver: the one-use approval token (checked), then registry-api (`POST`/`DELETE /v1/restrictions`) or audit-service (`POST /v1/erasures` with the approver's steward session). Tried again while the token lives, at most `EXECUTE_ATTEMPTS`; never reported done unless the executor confirmed it (`execution.state` `not_needed`, `done`, `failed` with the code) |
| `GET/POST /v1/oversight/restrictions`, `DELETE .../{id}?reason_code=` | the list through `steward-query` (oversight sessions only); "add" and "lift" create approval requests |
| `GET /v1/oversight/audit/{audit_ref}` | audit-service, with a steward session (`all_walls`, `approval_id`) |
| `GET /healthz`, `GET /readyz` | `keys`, `generated`, `identity`, `session_service`, `registry`, `audit` |

It writes only `release.loaded` (at every start, retried until audit-service takes it) and
`call.refused`; every action is audited by the service that performs it.

## Settings

Environment variables only (`app/config.py`). The topology sets the first group.

| Variable | Default | Meaning |
|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | set by Compose | `IFP_SERVICE` must be `oversight-service` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | `/run/ifp/keys`, `info` | |
| `KEYCLOAK_ISSUER`, `PLATFORM_AUDIENCE` | set by Compose | expected `iss` and `aud` of the person's token |
| `SESSION_URL`, `REGISTRY_URL`, `CATALOG_URL`, `AUDIT_URL`, `STEWARD_QUERY_URL` | set by Compose | the callees |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | `600` | how long Keycloak's keys are kept |
| `EXECUTE_ATTEMPTS` | `3` | tries to execute an approved action while its token lives |
| `ROLE_GATE` | `on` | `off` only for the barrier test of contract case 23 (the stack's `wall-tests` run): it shows that `steward-query` and `audit-service` refuse a data steward behind the gate on their own. Logged as `role_gate_off` at start |

The image holds `generated/policy/data.json`, `generated/contracts/` and `generated/release.json`.
Keys: own `assertion.key` and the public folder (the session key, the envelope key of
`steward-query`).

## Build and test

```
docker build -f services/oversight-service/Dockerfile --target test .     # L1
sh services/oversight-service/checks/stack_check.sh                       # the full stack, EU
```

L1 runs the unit tests while the image builds, with stand-ins of every callee
(`tests/fakes.py`): session-service with a small approval model (roles from the person's own
token, two people), registry-api and audit-service that check the approval token, catalog-api,
audit-service and steward-query that check the steward session token, and a realm key. The
stack check plays the portal with real sign-ins of the demo users (`checks/stack_check.py`).

## Measured

- L1: 78 tests pass in about 25 seconds.
- The stack check (`ACL08=1`, after a clean start with the stub model, integration of phase D):
  `branch 31 stack check: all ok`, 45 ok in 35 s; the trail verifies intact. Its first run failed
  one line, "the glossary names ifp:Issuer": catalog-api paged the glossary in the database's
  collation and compared its cursor in code points, so q=issuer, limit 5 left ifp:Issuer out
  (fixed in catalog-api). Memory after the full gate: oversight-service-eu peak 54 MiB of 128,
  steward-query-eu 74 of 160, the steward endpoint of the time 391 of 1,024, oom_kill 0.
