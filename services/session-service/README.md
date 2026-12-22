# session-service

The image `ifp/session-service` (`session-service-<cell>`). Turns a verified Keycloak token into
the platform's session token for ONE wall scope. Contract: `docs/contracts/api/session-service.md`.

## Built (demo branch)

| Path | Callers (assertion `iss`) | Also required |
|---|---|---|
| `GET /v1/keycloak/jwks` | `ask-service`, `oversight-service` | - |
| `GET /v1/contexts` | `ask-service` | `Authorization: Bearer <exchanged Keycloak token>` |
| `POST /v1/sessions` | `ask-service` | `Authorization: Bearer <exchanged Keycloak token>` |
| `POST /v1/build-test-sessions` | `projection-builder` | - (assertion only) |
| `GET /v1/sessions/{sid}/state` | `query-api`, `steward-query`, `systems-query`, `xregion-query`, `llm-gateway` | - |
| `POST /v1/sessions/{sid}/close` | `ask-service` (agent sessions), `oversight-service`, `projection-builder`, `xregion-broker` (their kinds) | - |

`POST /v1/sessions`: Keycloak token check (signature through the realm's JWKS, `iss`, `exp`,
`aud` contains `PLATFORM_AUDIENCE`, `azp` = `ifp-portal-<cell>`), entitlements from
`ifp_groups`, this service's own check (scope of this cell, not all-walls, region and every
wall held, role allows the agent, standing build), then `opa` (`POST /v1/data/ifp/session`),
then the row in `ses.session` and `session.opened` in one transaction ("write or refuse"),
then the token signed with `ifp_common.session.sign_session_token`.

`POST /v1/build-test-sessions` (5.6): the scope must be a wall scope of this cell and not an
all-walls scope, the projection must have an agent contract (otherwise 422
`validation_failed`); `opa` is asked with `kind: build_test`; the token has `kind build_test`,
`sub service:projection-builder`, `aud ["ontop-slot"]`, `purpose build_verification`,
`holder null` and lives 900 seconds; `session.opened` is written with the actor
`service:projection-builder` in the same transaction as the row. The builder closes it with
`work_done`. Refusals of steps 2 to 5
are audited as `session.refused` (best effort). Migrations (`migrations/`) are applied at start
as `session_owner` (advisory lock 7203).

The Keycloak check is in `app/keycloak.py`, shaped like `ifp_common.keycloak` of
`tokens.md`, 8.7, which the shared library does not have yet.

## Settings

Those of the topology (`IFP_*`, `PLATFORM_DB_HOST`, `DB_NAME`, `IFP_PW_SESSION_OWNER`,
`IFP_PW_SESSION_APP`, `KEYCLOAK_ISSUER`, `KEYCLOAK_INTERNAL_URL`, `PLATFORM_AUDIENCE`, `OPA_URL`,
`AUDIT_URL`), plus optional `PLATFORM_DB_PORT` (5432), `SESSION_TTL_SECONDS` (600),
`KEYCLOAK_JWKS_CACHE_SECONDS` (600). Keys: `own/assertion.key`, `own/session.key`, `public/`.

## Build and test

From the repository root; only Docker is needed.

```
docker build -f services/session-service/Dockerfile --target test .
docker compose -f services/session-service/compose.test.yaml -p dps-ses run --build --rm tests
docker compose -f services/session-service/compose.test.yaml -p dps-ses down -v --rmi local
```

The first runs the unit tests (settings, 501 paths, entitlements and contexts). The second is
the slice check of plan branch 17 against the platform's Keycloak with the demo realm, `opa`
with the policy bundle, PostgreSQL, a fake audit service and keys made by `keys-init`:
`rob.risk`'s exchanged token yields a session token for `eu-m001` (walls `M-EU-001`, holder
`agent-risk-m001`); refused with `not_entitled`: `gina.global` (a risk analyst holding
`M-EU-001` only) for `eu-m002`, a US scope, `clara.client` for Risk, the all-walls scope;
refused: wrong caller, missing assertion, missing / forged / not-exchanged Keycloak token,
walls in the body; 503 and no token when the audit service refuses; state and close; a build-test session for `projection-builder` (token claims,
`session.opened`, close with `work_done` by the builder only), refused for another caller
(403) and for an unknown projection, an all-walls, other-cell or unknown scope (422).

`rob.risk` holds both EU mandates (`demo-world.md`, section 4), so he may open `eu-m002`; the
SES-02 refusal is shown with `gina.global`.

## Not built in the demo branch

Every path below answers 501 `not_implemented`:

- `POST /v1/steward-sessions`, `POST /v1/system-sessions`, `POST /v1/xregion-sessions`, and
  all of `/v1/approvals`.

Also not built: `release.loaded` at start (there is no `generated/release.json`); the
once-a-minute close of expired sessions (`expired`); `other_cell_contexts` is computed but no
cross-region path exists; `azp` of registered `sys-*` clients is not accepted; `call.refused`
for a Keycloak token is written with `caller: null`. Not tested: SES test plan cases beyond
the slice check (approvals, steward, system, cross-region, the full assertion
matrix, opa stopped, Keycloak stopped).
