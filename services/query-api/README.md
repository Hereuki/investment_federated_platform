# query-api

The image `ifp/query-api`: enforcement point EP3, the only way to data. One image runs as four
containers; the setting `QUERY_API_MODE` says which one. Contract: `docs/contracts/api/query-api.md`;
envelopes and session tokens: `docs/contracts/tokens.md`, sections 3 and 4; the policy input:
`docs/contracts/api/opa-policy.md`, section 6. Test plan: `docs/test-plans/query-api.md` and
`TESTPLAN.md` here.

## What is built (branch 18) and what is not yet

| Container (`QUERY_API_MODE`, `IFP_SERVICE`) | State |
|---|---|
| `query-api-<cell>` (`agents`, `query-api`) | **real**, REST surface (below) |
| `steward-query-<cell>` (`steward`, `steward-query`) | stub: `/healthz`, `/readyz` 200, everything else 501. Branch 31 |
| `systems-query-<cell>` (`systems`, `systems-query`) | stub. Branch 33 |
| `xregion-query-<cell>` (`xregion`, `xregion-query`, profile `xregion`) | stub. Branch 34 |

Paths of the agents instance:

| Path | State |
|---|---|
| `POST /v1/<contract>/<operation>`, an operation of the contract's `operations` (a template) | built: the 16 steps of section 4 |
| `POST /v1/<contract>/request_build` (6.4) | **built in branch 27** (`app/build_requests.py`): agents and `ask-service`; see "Branch 27, builds on request" |
| the same path, another platform operation | 501 `not_implemented` after the credential checks (steps 1 to 5): `semantic_search`, `series_at`, `catalog_lookup` branch 26; `latest_value` branch 30 |
| `POST /v1/_platform/restriction_check` (5.5) | built |
| `GET /openapi/<contract>.json` (5.3) | built |
| `POST /mcp/<contract>` (5.2), `GET /.well-known/oauth-protected-resource/mcp/<contract>` (5.4) | 501 after the credential checks (another contract: 404). Branch 26 |
| `POST /v1/<contract>/<operation>/other-region` (9.1) | 501 after the credential checks, for a total (another operation: 404). Branch 34 |
| `GET /healthz`, `GET /readyz` (5.7) | built: `keys`, `generated`, `session_service`, `policy`, `audit`, `registry`, `build_creds`, `live_db` |
| `release.loaded` at every start | built, in the background, retried (1 s, doubling, at most 30 s) until audit-service takes it |

## The sequence of a request (section 4)

`app/api.py` runs it in the contract's order; a step that fails ends the request.

| # | Step | Code |
|---|---|---|
| 1 | assertion: callers `agent-*`, and `ask-service` for `request_build` only | `ifp_common.deps.require_caller`; a refusal is `call.refused` |
| 2 | session token, checks 1 to 6 of `tokens.md` 3.3, audience `query-api`; holder = the calling agent | `ifp_common.deps.require_session` |
| 3 | session kind `agent` | 403 `session_kind_not_allowed`, `call.refused` |
| 4 | `GET /v1/sessions/{sid}/state` at session-service, every request | 401 `session_closed`, 503 `session_state_unavailable` |
| 5 | the path's contract is the token's, served here; the operation is one of its | 404 `not_found`, `call.refused` |
| 6 | `query.opened` with the session token; the request body as payload (`parameters`) | 503 `audit_unavailable`, nothing read |
| 7 | the body against the input schema of `generated/openapi/<contract>.openapi.json` (`app/schema.py`), then every value through its encoder (`ifp_common.templates.encode`) | 422 `validation_failed` |
| 9 | `POST /v1/builds/resolve` with the token's projection, wall scope and time pair; the answer's labels must be the session's; `BUILD_CREDS_DIR/<build_id>.json` | 409 `no_build_for_time_pair` (fixed pair), 503 `build_unavailable` (latest; no slot; credential file), 503 `registry_api_unavailable` (also an answer without the restriction list), 409 `build_identity_mismatch` (labels of another build) |
| 10 | latest only: `published_at` within `guarantees.max_build_age_hours` | 409 `build_too_stale` |
| 11 | opa `POST /v1/data/ifp/query` with exactly the input of 6.1 | 403 `policy_denied`, 503 `policy_unavailable` |
| 12 | identity probe: `SELECT build_id, projection, wall_scope, region FROM build_identity` as the build's reader `r_<hex>` (with the source stamps and the withheld count in the same connection), then the `ASK` on the slot | 409 `build_identity_mismatch` and the log line `build_identity_alarm` |
| 13 | the template filled by `ifp_common.templates.fill`, `POST /v1/sparql` at the build's slot (assertion audience `ontop-slot-NN`, the session token) | see "The slot's answers" |
| 14 | every fact whose subject or entity column is a restricted entity of step 9 is removed; the others are numbered again; nothing is counted | |
| 15 | the envelope (`tokens.md` 4), signed with `own/envelope.key` | 500 `internal_error` |
| 16 | `query.closed` (assertion only) with `build_id`, `decision_id`, the envelope as payload and its data subjects; only then is the envelope returned | 503 `audit_unavailable`, no envelope |

Every failure from step 7 on is written as `query.closed` with `outcome` `refused` (or `error`:
5xx and `build_identity_mismatch`) and its code. The whole of steps 9 to 13 has the time limit
`QUERY_TIMEOUT_SECONDS` (504 `query_timeout`).

The slot's answers: 504 `query_timeout` -> 504 `query_timeout`; 409 `build_identity_mismatch`
(the slot was re-pointed after step 9) -> steps 9 to 13 once more, a second mismatch is 409
`build_identity_mismatch`; 403 `slot_assignment_mismatch` -> 409 `build_identity_mismatch`;
502 `ontop_error`, 503 `slot_idle` / `slot_not_ready`, 413 `result_too_large`, not reachable ->
503 `build_unavailable`; 401 `session_expired` -> 401 `session_expired`; 422 `sparql_rejected`
and any other refusal (a defect here) -> 500 `internal_error`.

## For the branches that use it

### Branch 20, the agent runtime

- **Endpoint per operation**: `POST http://query-api-<cell>:8000/v1/<contract>/<operation>`, the
  operation names of `generated/contracts/<contract>.json` (`operations`); the body is the
  operation's parameters exactly as `generated/openapi/<contract>.openapi.json` describes
  (`additionalProperties: false`). Example: `POST /v1/risk/factor_exposure_changes`
  `{"portfolio": "PRT-EU-M001"}`.
- **Auth**: `X-IFP-Assertion` signed by the agent container's own key (`iss` = the token's
  `holder`, `aud` `query-api`, `mth`/`pth` of this request, a new one per request) and
  `Authorization: Bearer <session token>` (kind `agent`). Nothing else: the wall scope, region,
  agent, projection and time pair come from the token only; naming any of them in the body is
  422.
- **Answer**: 200 `{"body": {...}, "sig": {"alg": "EdDSA", "kid": "<cell>.query-api.envelope",
  "value": ...}}`. Body fields: `envelope_id`, `kind` (`graph`), `cell`, `region`, `signer`
  (`query-api`), `issued_at`, `session_id` (the token's `sid`), `run_id` (the token's `run`),
  `audit_ref` (the `query.opened` event), `operation` `{contract, name, template_version,
  surface: "rest"}`, `build` `{build_id, manifest_ref, projection, wall_scope, synthetic,
  resident, built_at}`, `time_pair` (the build's), `versions` `{contract, ontology, mapping,
  policy, release}`, `facts` (`fact_id` `<envelope_id>:<n>`, `statement`, `subject`, `values`,
  `provenance`, `live`), `withheld` `{items_outside_view, standing_restriction_notice}`,
  `truncated`, `origin` (null). Hand it back to the gateway unchanged: it passes
  `verify_envelope(..., signer="query-api", session_id=sid, run_id=run)`.
- **Nothing found** is 200 with `facts: []`, never an error.
- **Error codes** (the standard body `{"error": {"code", "message", "audit_ref"}}`; hand the
  `code` back to the gateway as `error_code`): 401 `assertion_missing`, `assertion_invalid`,
  `assertion_expired`, `assertion_wrong_audience`, `assertion_replayed`, `session_missing`,
  `session_invalid`, `session_expired`, `session_closed`; 403 `wrong_cell`, `caller_not_allowed`,
  `session_wrong_audience`, `session_holder_mismatch`, `session_kind_not_allowed`,
  `policy_denied`; 404 `not_found`; 409 `no_build_for_time_pair`, `build_too_stale`,
  `build_identity_mismatch`; 422 `validation_failed`; 500 `internal_error`; 503
  `session_state_unavailable`, `audit_unavailable`, `policy_unavailable`,
  `registry_api_unavailable`, `build_unavailable`; 504 `query_timeout`. Until their branches:
  501 `not_implemented` for the platform operations, MCP and the other-region form (the gateway
  records it as `operation_failed`).
- **Other region**: `POST /v1/<contract>/<operation>/other-region` for an operation with
  `aggregate: true` (risk: `holding_totals`; MCP tool `<operation>__other_region`) answers 501
  until branch 34; the envelope will then have `operation.name` `<operation>/other-region` and
  `origin` set.

### Branch 21, ask-service

- ask-service calls query-api for two things only: `request_build` (`POST
  /v1/<contract>/request_build`, branch 27) and `POST /v1/_platform/restriction_check` with its
  own assertion and a fresh session token of kind `agent` for the same working context: body
  `{"envelopes": [<signed envelope>, ...]}` (1 to 50, as stored); answer `{checked_at,
  restricted_fact_ids, standing_restriction_notice, audit_ref}`. Refusals: 422
  `envelope_invalid` (signature or shape), 403 `envelope_foreign_session` (an envelope with a
  build of another wall scope or projection), 422 `validation_failed`, 403 `policy_denied`, 503
  `registry_api_unavailable`, `audit_unavailable`. An envelope with `build: null` or with
  `origin` set is never listed. Any other path called by ask-service is 403
  `caller_not_allowed`.
- To verify an envelope: `ifp_common.envelope.verify_envelope(envelope, keyset,
  signer="query-api", session_id=<sid>)` with the public envelope key of query-api
  (`public/keys.json`, kid `<cell>.query-api.envelope`).
- The session must stay open until the agent's calls are done: a closed session is 401
  `session_closed` on the next call (QRY-06).

### Branch 27, builds on request (`request_build`, api/query-api.md 6.4)

`app/build_requests.py`; `app/api.py` hands the path `POST /v1/<contract>/request_build` to it
before the template path (one `if` in `operation_route`).

- Callers: the agent that holds the session, and `ask-service` (with the turn's session token).
  Body `{"as_of": "YYYY-MM-DD", "known_at": "YYYY-MM-DDTHH:MM:SSZ"}`, nothing else (the input
  schema of the contract's OpenAPI document); `known_at` not in the future and `as_of` not
  after its UTC date, else 422 `validation_failed`. The session's own time pair does not matter.
- Steps 1 to 5, `query.opened` (the body as the encrypted payload), the parameters, the policy
  (kind `platform`, no build), then `POST /v1/build-requests` at registry-api with
  `kind: requested`, `time_mode: fixed`, the token's `projection` and `wall_scope`, and
  `requested_by` = the token's `sub` (it already reads `person:<Keycloak sub>`). No build is
  resolved or read.
- Answer (not an envelope): 202 while the request is `queued` or `claimed` (or `failed` /
  `refused`), 200 once it is `done`: `{request_id, status, projection, wall_scope, time_pair:
  {mode: fixed, as_of, known_at}, build_id, refusal_code, audit_ref}`; `refusal_code` is the
  registry's `refusal_code`, else its `failure_code`. `audit_ref` is the `query.opened` event.
- Calling again with the same pair returns the same request while it is open or its build is
  live (the registry de-duplicates); that is how a caller follows it. A request that was refused
  or failed is not returned again: a new call makes a new request (and counts against the cap).
  ask-service follows a request at the registry (`GET /v1/build-requests/{id}`) instead.
- Refusals: 429 `queue_cap_reached` (3 requests of one person in 24 hours) and 503
  `no_free_slot` (fewer than 2 idle slots), passed on from the registry; 422
  `validation_failed`; 403 `policy_denied`; 503 `registry_api_unavailable`, `audit_unavailable`.
- Audit: the `query.opened`/`query.closed` pair, and `build.requested` (assertion + session
  token; `fields`: `request_id`, `projection`, `time_mode`) only when the registry made a new
  request (201). `query.closed` carries `build_id` once the request has one.
- Not on the MCP surface yet: the MCP tool `request_build` comes with branch 26's MCP surface,
  which must hand the tool to `build_requests.handle`'s logic (integration).

## Settings

Environment variables only (`app/config.py`); the topology sets the first group, the others take
their defaults. A missing or wrong setting stops the start with a plain message that names it
and never shows a value.

| Variable | Modes | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `QUERY_API_MODE` | all | set by Compose | `IFP_SERVICE` must be the identity of the mode |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | all | `/run/ifp/keys`, `info` | |
| `SESSION_URL`, `OPA_URL`, `REGISTRY_URL`, `AUDIT_URL` | all | set by Compose | the cell's session-service, opa, registry-api, audit-service |
| `CATALOG_URL` | agents, systems | set by Compose | read, used by branch 26 |
| `EMBEDDING_URL`, `LIVE_DB_HOST`, `LIVE_DB_NAME`, `IFP_PW_LIVE_READER`, `XREGION_URL` | agents | set by Compose | `live_db` of `/readyz`; the rest used by branches 26, 30, 34 |
| `SLOT_URL_TEMPLATE`, `SERVING_DB_HOST`, `SERVING_DB_NAME`, `BUILD_CREDS_DIR` | agents, systems, xregion | set by Compose | the slots (`{nn}` two digits), the build tables, the credential files |
| `STEWARD_ONTOP_URL`, `STEWARD_ALLWALLS_ONTOP_URL` | steward | set by Compose | branch 31 |
| `QUERY_TIMEOUT_SECONDS` | all | `20` | time limit of one operation (1 to 120) |
| `QUERY_ENGINE` | agents | `ontop` | `translated_sql`: the template's stored SQL on serving-db as the build's reader; the instance refuses to start (exit 2, log `template_without_sql`) when a graph template lacks it |
| `BUILD_DB_POOL_MAX` | agents | `4` | connections per build at most (1 to 4) |
| `LIVE_FRESH_SECONDS`, `MCP_ALLOWED_HOSTS` | agents | `60`, `*` | read; used by branches 30 and 26 |

## Start-up and health

Before `/healthz` answers 200 (agents mode): settings; keys (`own/assertion.key`,
`own/envelope.key`, `public/keys.json` with the session key of session-service and this
instance's envelope key); the generated files at `/app/generated` (`contracts/`, `templates/`,
`openapi/`, `mcp/`, `policy/data.json`, `release.json`, `catalog/glossary.json`), checked to fit
together: every operation of every served contract has a compiled template with the
build-identity check, an input schema and a tool. A missing piece stops the start with one
sentence and exit code 1 (2 for `QUERY_ENGINE=translated_sql` without stored SQL). Start order
does not matter: nothing is called at start; `release.loaded` waits for audit-service; a
registry or slot that answers 503 or cannot be reached is tried again within 3 seconds per
request before the request is refused.

`/readyz` without `live-db` reports `live_db: false` (and 503): live-db is part of the platform
from branch 01, its contents from branch 30.

## Data it owns

None. It reads `BUILD_CREDS_DIR/<build_id>.json` and the build's tables as the build's own
reader, and holds its envelope key.

## Build and test

From the repository root; Docker only. The base image must exist first (`docker compose build`
does that; by hand: `docker build -f deploy/images/python-base/Dockerfile -t <tag> .`).

```
docker build -f services/query-api/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .   # L1
sh services/query-api/checks/l2.sh                                                                               # L2 and L3
```

L1 runs the unit tests while the image builds: the application with stand-ins for
session-service, audit-service, registry-api, an Ontop slot and the build's tables, each at
least as strict as the real one on what this service sends, test keys, and the real policy
engine (the opa binary and the generated bundle, started on the loopback).

L2 and L3 (`checks/l2.sh`, project `ifp-t18`, no published port, removed at the end) start the
real record, serving, platform, audit and identity databases, the real jobs and ingestion, the
real audit-service and audit-anchor, Keycloak with the demo realm, catalog-api, registry-api,
session-service, opa, ten Ontop slots, the real builder and `first-builds` (the eight EU
builds), and query-api as the platform runs it. Only the embedding server is the builder's
stand-in, and one test registry (`l2/fake_registry.py`) points a session at the build of
another wall scope for QRY-12. The steps are listed at the top of the script; the cases in
`TESTPLAN.md`.

### Slice check on the running platform

After `docker compose up --build -d` and the welcome banner, from the repository root:

```
sh services/query-api/checks/slice_check.sh
COMPOSE="docker compose -p ifp-main" sh services/query-api/checks/slice_check.sh
```

It runs `checks/slice_check.py` in three containers, each for what only it holds: in
`portal-eu` rob.risk signs in (authorization code flow with PKCE and the token exchange, as the
portal does; the password grant is off); in `ask-service-eu` a session for the Risk agent in
`eu-m001` is opened with a run and the question hash, as ask-service does; in
`agent-risk-m001-eu` the agent calls `POST /v1/risk/factor_exposure_changes`, verifies the
envelope's signature and compares it with the expected answer of `risk-slice`; then the session
is closed in `ask-service-eu` and the same call is refused with 401 `session_closed`. One line
`ok`/`FAIL` per check; exit code 0 only when all are ok.

## Choices

Where the contract was silent or two readings were possible:

1. **The build's labels are checked before the policy.** The registry's answer must name the
   session's projection, wall scope, region, a live build and the session's time pair; otherwise
   409 `build_identity_mismatch` with the alarm, before opa is asked (opa would say
   `build_mismatch`, a 403, and case 13 expects 409).
2. **A slot that was re-pointed** (409 `build_identity_mismatch` from the supervisor) is asked
   once more after a new look-up, with its own credential file, policy decision and identity
   probe; a second mismatch is refused. This is a switch between steps 9 and 13, not a fall-back:
   the new build is the live one.
3. **403 `slot_assignment_mismatch`** from a slot is an identity mismatch (409 and the alarm):
   the registry pointed at a slot that serves another scope. 422 `sparql_rejected` is a defect
   of a compiled template: 500 `internal_error`.
4. **`versions.mapping`** is the fingerprint of the Ontop mapping of the contract's projection
   (`files["ontop/<projection>/mapping.obda"]` of `release.json`); `policy` and `release` are the
   parts of `release.json`.
5. **The withheld count** is read from the build's own `withheld_count` table in the same
   connection as the identity probe; the registry row's `items_outside_view` only when the table
   gives none.
6. **A fact's provenance** with no `source_stamp` row for its product: `owner` and
   `quality_score` null, `freshness_ok` false, `synthetic` the build's stamp.
7. **A total in an ordinary session** returns every group (`group_size` is kept); the checks of
   a total's rows (a value outside its list, an address) run here too and refuse the whole answer
   with 500.
8. **The request body** is limited to 16 KiB (4 MiB for `restriction_check`); a larger one is
   422 after `query.opened`, whose payload then names only the size. A body that is not JSON is
   kept as text in the payload; floats are parsed as decimals so that nothing passes through
   binary floating point.
9. **`restriction_check`**: its `query.opened` payload holds the ids of the envelopes, not the
   envelopes (they are already in the trail, each with its `query.closed`); the policy is asked
   with the session's contract, kind and operation `restriction_check` and no build;
   `standing_restriction_notice` is true when a checked envelope already said so, or when the
   cell's `last_restriction_change_at` is later than the earliest `issued_at` of the envelopes
   (the contract's "as in 4.2, for the cell" needs a build moment; the envelope's own moment is
   the one at hand). A stored fact is matched by its subject, its entity columns (all text values
   when the template is not known) and `values.refs`.
10. **`call.refused`** is written for steps 3 and 5 here; for steps 1, 2 and 4 by
    `ifp_common.deps`. A refusal stands whether or not the event could be written.
11. **The platform operations, MCP and the other-region form** answer 501 after the credential
    checks (an unknown or foreign operation is 404 first), without an audit pair: nothing is read.
12. **The image also holds `catalog/glossary.json`**, for the classes that describe a person
    (`describes_person`): the data subjects of the envelope payload (api/audit-service.md 4.3).
    Section 2 of the contract does not list it.
13. **`QUERY_ENGINE=translated_sql`** is built but cannot be used yet: no committed template
    carries `translated_sql` (the contract says `risk/fund_holding_weight` does). QRY-29 and
    case 34 wait for branch 26 and a compiler run with `--translate`.
14. **`request_build` and its `build.requested` event** (branch 27): the request is made at the
    registry before the event is written. If audit-service fails between the two, the answer is
    503 `audit_unavailable`, the request stays queued, and a second call returns it as existing
    without an event (the registry writes `build.requested` only for requests by a service).
    The event is not written with the registry's transaction, which query-api does not hold.
    The status of a `refused` or `failed` request is answered 202, as "not live".

## Measured

On the development machine (Windows 11, Docker Desktop), one run each:

- L1: 175 tests pass, 13 are expected to fail (their branches), about 28 s.
- L2 and L3 (`checks/l2.sh`, project `ifp-t18`): every step ok. `first-builds-eu` made 8 of 8 EU
  builds 137 s after the start; QRY-27 sent 265 generated requests to the five agent contracts in
  eight scopes (44 answered 200 with an envelope, 221 refused with a 4xx), none 5xx. query-api-eu used
  44 MiB of its 256 MiB after the suite.
- The full platform (project `ifp-main`, every volume new except the model volume):
  `docker compose up --build -d` returned after 280 s, `welcome` exited 0 at 281 s
  (`Views built: EU 8 of 8 live    US 8 of 8 live`), every container healthy or done with
  exit code 0. `checks/slice_check.sh`: all ok. `/readyz` of query-api-eu: ready, all eight
  checks true. The audit verify command afterwards: `intact`, no finding (every `query.opened`
  has its pair). query-api-eu used 56 MiB. `docker compose stop`: the four query API containers
  ended with exit code 0.
