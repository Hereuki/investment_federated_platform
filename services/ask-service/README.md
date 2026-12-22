# ask-service

**Demo branch: built to the depth of the slice.** This folder holds the image `ifp/ask-service`.

## What it will do

- `ask-service-<cell>`: People's way in. Lists working contexts, proposes the agent, obtains the session, opens the run at the gateway, starts and watches the agent, checks envelope signatures, files the answer, closes the session, reopens stored answers. Passes steward and oversight requests on to oversight-service.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key, question-hash.key) and public.

## API

Contract: `docs/contracts/api/ask-service.md`. Every path needs an assertion from `portal` and
`Authorization: Bearer <the person's exchanged Keycloak token>` (checked with Keycloak's keys
from `session-service`, `GET /v1/keycloak/jwks`). Built:

| Path | What |
|---|---|
| `GET /v1/contexts` | contexts from session-service; walls from the policy data; view from `registry-api` `GET /v1/live-builds`; model route from the gateway's route preview |
| `POST /v1/turns` | checks 1, 2, 6, 7, 8, 9, 11, 12 of 5.3; 201 with `turn_id`, `route` (`display_name`, `model_route.engine`), `context.label` |
| `GET /v1/turns/{turn_id}/events` | Server-Sent Events of 5.4 with `seq`, resume after `Last-Event-ID` or `after` |
| `GET /v1/turns/{turn_id}` | the turn; content while its events are buffered (see below) |

The life of a turn (section 6): `POST /v1/builds/resolve` at the registry, `POST /v1/runs` at
the gateway, `POST /v1/runs` at `agent-<agent>-<slug>` (its stream reduced to
`calling_operation` and `writing_answer`), `GET /v1/runs/{run_id}/answer`, the evidence check
with `verify_envelope`, `POST /v1/answers` at `audit-service`, the session closed with
`answer_filed`, then the answer events. Any other ending closes the run (`turn_failed`) and the
session. Another person's turn: 404 `not_found`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `ask-service`. | `ask-service` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `PLATFORM_DB_HOST` | text | Host name of this cell's platform database server. | `platform-db-<cell>` |
| `DB_NAME` | text | Name of this service's own database on that server. | `ask` |
| `IFP_PW_ASK_OWNER` | secret text | Password of the database role ask_owner (applies the migrations). | demo secret (tokens.md, section 7.1) |
| `IFP_PW_ASK_APP` | secret text | Password of the database role ask_app (day-to-day work). | demo secret (tokens.md, section 7.1) |
| `KEYCLOAK_ISSUER` | text | The issuer written in Keycloak tokens (the address a browser sees). | `http://localhost:8082/realms/ifp` |
| `PLATFORM_AUDIENCE` | text | The audience a Keycloak token must carry to be accepted in this cell. | `ifp-platform-<cell>` |
| `SESSION_URL` | text | Address of this cell's session-service. | `http://session-service-<cell>:8000` |
| `REGISTRY_URL` | text | Address of this cell's registry-api. | `http://registry-api-<cell>:8000` |
| `QUERY_URL` | text | Address of this cell's query-api (the agents instance). | `http://query-api-<cell>:8000` |
| `LLM_GATEWAY_URL` | text | Address of this cell's llm-gateway. | `http://llm-gateway-<cell>:8000` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `OVERSIGHT_URL` | text | Address of this cell's oversight-service. | `http://oversight-service-<cell>:8000` |
| `EMBEDDING_URL` | text | Address of this cell's embedding model server. | `http://embedding-<cell>:8000` |
| `AGENT_URL_TEMPLATE` | text | Address of an agent container; {agent} and {scope} are replaced per run. | `http://agent-{agent}-{scope}-<cell>:8000` |
| `XREGION_URL` | text | Address of the cross-region broker. | `http://xregion-broker:8000` |

## Extra settings

Optional, with the contract's defaults: `KEYCLOAK_JWKS_CACHE_SECONDS` (600),
`QUESTION_MAX_CHARS` (2000), `TURN_TIMEOUT_SECONDS` (540), `EVENT_BUFFER_SECONDS` (600),
`MAX_RUNNING_TURNS_PER_PERSON` (2). `/readyz` checks `keys`, `identity`, `session_service`,
`llm_gateway`; `local_model` is informational.

## Compose test (the slice check)

```
docker compose -f services/ask-service/compose.test.yaml -p da-ask run --build --rm tests
docker compose -f services/ask-service/compose.test.yaml -p da-ask down -v --rmi local
```

Real Keycloak (demo realm), `opa` (bundle), PostgreSQL, keys-init, session-service, llm-gateway
(`LOCAL_ROUTE=stub`), the Risk agent of `eu-m001` and ask-service; fakes in `itest/` of
`query-api` (the slice operation with the planted values of demo-world.md, 7.3, signed with
query-api's envelope key), `registry-api` and `audit-service`. The test plays the portal with
`rob.risk`'s exchanged token: 13 cases (the answer, its events, filing, receipt, trail,
refusals).


## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/ask-service/Dockerfile -t ifp/ask-service .
docker build -f services/ask-service/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not built in the demo branch

- Database `ask` and its migrations: turns are kept in memory and lost at a restart.
- Follow-ups and history, fixed time pairs, build requests, cross-region legs, embedding-based
  routing (several live agents: the first one, `role_default`): 501 or not used.
- `GET /v1/contexts/{id}/suggestions`, `POST /v1/turns/{id}/cancel`, `POST /v1/turns/{id}/feedback`,
  `/v1/steward/...` and `/v1/oversight/...`: 501 `not_implemented`.
- Reading a stored turn through the audit service with a fresh session and the restriction
  check (5.6): the content is returned from the event buffer while it lasts
  (`EVENT_BUFFER_SECONDS`), else `content_state` is `none`.
- Filing a model's refusal (`model_refused` ends the turn without filing), `release.loaded`,
  `call.refused` for a Keycloak token, the readiness checks `db`, `registry`, `query_api`, `audit`.
