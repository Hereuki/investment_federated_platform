# oversight-service

## 1. Purpose

`oversight-service` carries out what data stewards and compliance officers do: two-person
approvals, adding and lifting a restriction, erasure, the steward screens (glossary, data
products, contracts, builds, feedback), the steward query console and the audit look-up.
It keeps no data of its own and takes no access decision by itself: `session-service` decides who
may act, and the services that execute an action check the approval token themselves.

Terms used here:

- **Steward area**: paths under `/v1/steward/`, for a person whose role has `steward: true` in
  `role_agents` (`data-steward`, `compliance-officer`).
- **Oversight area**: paths under `/v1/oversight/`, for a person whose role has
  `oversight: true` (`compliance-officer`). The approval paths are also open to the steward
  role, because a data steward requests an all-walls window there.
- **Execute**: carry out an approved action at the service that owns the data, with a one-use
  approval token (`tokens.md`, section 5.3).
- **Steward session**: a session token of kind `steward` (`api/session-service.md`, 5.4). It
  reads rows behind no wall, or every row of the cell when it is an all-walls session.

## 2. Runs as

| Item | Value (from `topology.yaml`) |
|---|---|
| Container | `oversight-service-<cell>` |
| Image | `ifp/oversight-service` (`services/oversight-service/`); holds `generated/policy/data.json`, `generated/contracts/`, `generated/release.json` |
| Network | `<cell>-control` only |
| Keys | own private folder (`assertion.key`) and the public folder |
| Memory limit | 128 MiB |
| Depends on | `keys-init-<cell>` completed |

Who may call it: `ask-service` only (assertion + the person's Keycloak token). `ask-service`
passes on, unchanged, every request of the portal whose path starts with `/v1/steward/` or
`/v1/oversight/` (`api/ask-service.md`, 5.9; `api/portal.md`, 7.7).

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | `IFP_SERVICE` = `oversight-service` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | string | `/run/ifp/keys`, `info` | common settings |
| `KEYCLOAK_ISSUER` | string | `http://localhost:8082/realms/ifp` | expected `iss` |
| `PLATFORM_AUDIENCE` | string | `ifp-platform-<cell>` | expected `aud` |
| `SESSION_URL` | string | `http://session-service-<cell>:8000` | approvals, steward sessions, Keycloak's keys |
| `REGISTRY_URL` | string | `http://registry-api-<cell>:8000` | restrictions; builds |
| `CATALOG_URL` | string | `http://catalog-api-<cell>:8000` | steward screens |
| `AUDIT_URL` | string | `http://audit-service-<cell>:8000` | audit look-up; feedback queue; erasure |
| `STEWARD_QUERY_URL` | string | `http://steward-query-<cell>:8000` | console queries; the restriction list |
| `STEWARD_ENGINE` | string | `ontop` (until branch 54; the default start sets `neo4j` from branch 53) | which console operation is offered (5.6): `ontop` offers `sparql`, `neo4j` offers `cypher`. The rendered cell files give `steward-query` and this service the same value; it goes in 54 |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | integer | `600` | how long Keycloak's keys are kept |
| `EXECUTE_ATTEMPTS` | integer | `3` | tries to execute an approved action while its token lives |

## 4. Credentials and what is checked in them

| Credential | Checks |
|---|---|
| Service assertion | checks 1-8 of `tokens.md`, 1.2; the allow-list is `ask-service` |
| Keycloak token | every check of `tokens.md`, 2.5; `azp` must be `ifp-portal-<cell>`. Keycloak's keys come from `session-service` (`GET /v1/keycloak/jwks`), because this service has no network to Keycloak |
| Area gate | steward area: some role of the person has `steward: true`. Oversight area: some role has `oversight: true`; for the approval paths `steward: true` is enough. Otherwise 403 `not_entitled` |
| Signed envelopes from `steward-query` | signature valid and `signer` is `steward-query` (`tokens.md`, 4.6); otherwise 422 `envelope_invalid` and nothing is returned |

The area gate only keeps obviously wrong requests away. The binding checks are made elsewhere:
by `session-service` on the person's own token (roles, two different people, recent sign-in, the
approval's state), by `catalog-api`, `audit-service`, `steward-query` and the supervisor of the
steward copy (the Ontop supervisor until branch 54; the Neo4j steward instances' supervisor from
branch 46, `api/neo4j-supervisor.md`) on the steward session token, and by `registry-api` and `audit-service` on the approval token. A
two-person action is two requests by two people, each with their own token; this service never
holds two people's tokens at once.

### 4.1 The steward session of a request

Every path that reads through `catalog-api`, `audit-service` or `steward-query` opens one steward
session for that request (`POST /v1/steward-sessions` at `session-service`, with the person's
token) and closes it when the request ends (`POST /v1/sessions/{sid}/close`, reason
`work_done`), whatever the outcome.

| Request asks for | Session opened | What it reads |
|---|---|---|
| nothing special | `{ "all_walls": false, "approval_id": null }`: scope `<cell>-public` | entries and rows behind no wall |
| all walls: query parameters `all_walls=true` and, for a data steward, `approval_id=<id>` (in the body for the console) | `{ "all_walls": true, "approval_id": <id or null> }` | every entry and row of the cell |

The session service's refusals are passed on unchanged: 403 `not_entitled`, 403
`all_walls_not_approved`, 403 `fresh_sign_in_required`, 403 `policy_denied`, and the 503 codes.

## 5. API

Shared error codes (`README.md`, 4.4) apply. Errors of a called service are passed on unchanged
unless a row says otherwise. Lists have the shape `{ "items": [...], "next_cursor": ... }`.

| # | Method and path | Area | What |
|---|---|---|---|
| 5.1 | `GET /v1/steward/glossary`, `GET /v1/steward/glossary/{term}` | steward | glossary and ontology terms |
| 5.2 | `GET /v1/steward/data-products`, `GET /v1/steward/data-products/{product_id}` | steward | data products; one product with its lineage |
| 5.3 | `GET /v1/steward/contracts`, `GET /v1/steward/contracts/{contract}` | steward | agent contracts and their approved operations |
| 5.4 | `GET /v1/steward/builds` | steward | builds and their slots |
| 5.5 | `GET /v1/steward/feedback` | steward | the feedback queue |
| 5.6 | `GET /v1/steward/console/operations`, `POST /v1/steward/console/queries` | steward | the query console |
| 5.7 | `POST /v1/oversight/approvals`, `GET /v1/oversight/approvals`, `GET /v1/oversight/approvals/{approval_id}` | steward or oversight | request, list and read approvals |
| 5.8 | `POST /v1/oversight/approvals/{approval_id}/decision` | oversight | approve or reject; an approved restriction or erasure is executed at once |
| 5.9 | `POST /v1/oversight/approvals/{approval_id}/cancel` | steward or oversight | withdraw a request |
| 5.10 | `GET /v1/oversight/restrictions`, `POST /v1/oversight/restrictions`, `DELETE /v1/oversight/restrictions/{restriction_id}` | oversight | restrictions in force; ask to add or lift one |
| 5.11 | `GET /v1/oversight/audit/{audit_ref}` | oversight | look up an audit reference |
| 5.12 | `GET /healthz`, `GET /readyz` | - | health |

### 5.1 Glossary

A steward session (4.1) is opened; the request goes to `catalog-api` with the assertion and the
session token; the answer is returned unchanged (`api/catalog-api.md`, 5.9).

| Path here | Path at `catalog-api` | Query parameters passed on |
|---|---|---|
| `GET /v1/steward/glossary` | `GET /v1/glossary` | `domain`, `kind`, `q`, `limit`, `cursor` |
| `GET /v1/steward/glossary/{term}` | `GET /v1/glossary/{term}` | - |

Example: `GET /v1/steward/glossary?q=issuer&limit=5` answers

```json
{ "items": [ { "term": "ifp:Issuer", "kind": "class", "label": "Issuer",
               "definition": "A legal entity that issues securities.", "domain": "instruments",
               "fibo_iri": "https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/Issuer",
               "describes_person": false } ],
  "next_cursor": null }
```

### 5.2 Data products

| Path here | Calls at `catalog-api` | Answer |
|---|---|---|
| `GET /v1/steward/data-products` (`family`, `owner`, `below_quality_target`, `stale`, `limit`, `cursor`, and `all_walls`, `approval_id`) | `GET /v1/products` | unchanged (`api/catalog-api.md`, 5.7) |
| `GET /v1/steward/data-products/{product_id}` (`depth`, `all_walls`, `approval_id`) | `GET /v1/products/{product_id}` and `GET /v1/products/{product_id}/lineage` | `{ "product": <the first answer>, "lineage": <the second answer> }` |

The catalog filters by the walls of the session: without `all_walls` a steward sees the products
behind no wall, and a walled product answers 404 `not_found`.

### 5.3 Contracts

Read from the image's `generated/contracts/<contract>.json`; no call is made and no session is
opened. Contracts are not behind a wall.

`GET /v1/steward/contracts` answers one item per contract:

```json
{ "items": [ { "contract": "risk", "version": "1.0.0", "caller": "agent", "agent": "risk",
               "display_name": "Risk agent", "projection": "risk",
               "purpose": "risk_oversight", "surface": "rest",
               "operations": ["factor_exposure_changes", "fund_holding_weight", "holding_totals", "portfolio_factor_exposures", "portfolio_overview"],
               "platform_operations": ["catalog_lookup", "request_build", "semantic_search", "series_at"],
               "max_build_age_hours": 168 } ],
  "next_cursor": null }
```

Each item is cut from the compiled contract (`generated-layout.md`, 7.10): `contract`, `version`,
`caller` (the document's `caller.kind`: `agent` or `system`), `agent`, `display_name`,
`projection`, `purpose`, `surface` (one value, `rest` or `mcp`: the surface that contract's
caller uses), `operations` (the names only), `platform_operations`, and `max_build_age_hours`
(the document's `guarantees.max_build_age_hours`).

`GET /v1/steward/contracts/{contract}` answers the compiled contract document as it is in the
image (the full shape of `generated-layout.md`, 7.10). Unknown contract: 404 `not_found`.

### 5.4 Builds

`GET /v1/steward/builds` - query parameters `status` (repeatable; default `live`), `projection`,
`kind`, `limit`, `cursor`, and `all_walls`, `approval_id`.

The call goes to `registry-api`, `GET /v1/builds` (`api/registry-api.md`, 5.3), with the
assertion and `wall_scope` = `<cell>-public`. With `all_walls=true` a steward all-walls session
is opened first (4.1) - it is the proof that this person may see every build - and `wall_scope`
is `<cell>-all`. The answer is returned unchanged: each build with its projection, wall scope,
time pair, status, slot and times (`api/registry-api.md`, section 4); from branch 44 also
`graph_slot_no` and `graph_slot_identity`, its slot in the Neo4j pool.

### 5.5 Feedback queue

`GET /v1/steward/feedback` - query parameters `from`, `to`, `limit`, `cursor`, and `all_walls`,
`approval_id`.

A steward session is opened; `audit-service` is asked `GET /v1/events?event_type=feedback.recorded`
with the same `from`, `to`, `limit`, `cursor`. The audit service returns the events the session
may see (wall scope `<cell>-public`, or all with an all-walls session). Each event is reduced to:

```json
{ "items": [ { "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f", "rating": "down",
               "category": "stale", "incident": false,
               "answer_ref": "evt_5f1c2a9be07d4c3fa1b6e8d2c4a7f903", "wall_scope": "eu-public",
               "recorded_at": "2026-12-21T09:20:05Z",
               "audit_ref": "evt_1e2f3a4b5c6d47890e1f2a3b4c5d6e7f" } ],
  "next_cursor": null }
```

`rating` is `up` or `down`; `category` is one of `helpful`, `wrong`, `stale`, `missing_source`,
`should_not_see`; `incident` is true for `should_not_see`. No text and no name: the audit event
has none.

### 5.6 The query console (SPARQL on Ontop until branch 54; Cypher from branch 46)

`GET /v1/steward/console/operations` - what the console offers. No call is made. The list
holds one operation, chosen by `STEWARD_ENGINE`: `sparql` with `ontop` (SPARQL over the records
in place, until branch 54), `cypher` with `neo4j` (drawing 07: free-form read-only Cypher on the
steward copies, from branch 46 in a test project, from branch 53 in the default start). With
`STEWARD_ENGINE=ontop` (until branch 54):

```json
{ "items": [ { "operation": "sparql",
               "summary": "Read-only SPARQL query over the records in place.",
               "parameters": [ { "name": "query", "type": "string", "required": true, "max_length": 8000 },
                               { "name": "limit", "type": "integer", "required": false, "default": 200,
                                 "minimum": 1, "maximum": 1000 } ],
               "all_walls_possible": true } ],
  "next_cursor": null }
```

With `STEWARD_ENGINE=neo4j`:

```json
{ "items": [ { "operation": "cypher",
               "summary": "Read-only Cypher query over a copy of the records; the answer shows when the copy was loaded.",
               "parameters": [ { "name": "query", "type": "string", "required": true, "max_length": 8000 },
                               { "name": "limit", "type": "integer", "required": false, "default": 200,
                                 "minimum": 1, "maximum": 1000 } ],
               "all_walls_possible": true } ],
  "next_cursor": null }
```

`POST /v1/steward/console/queries` - run one.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `operation` | string | yes | the one operation of the list: `sparql` (`STEWARD_ENGINE=ontop`, until branch 54) or `cypher` (`neo4j`). The other answers 422 `validation_failed` |
| `parameters` | object | yes | `query` (string, 1 to 8000 characters; for `sparql` a `SELECT` or `ASK`, for `cypher` a read-only statement of the clauses the steward guards allow, `api/query-api.md`, section 8); `limit` (integer, optional) |
| `all_walls` | boolean | yes | true = read every row of the cell |
| `approval_id` | string or null | yes | a data steward's approved `all_walls_session` record; null otherwise |

```json
{ "operation": "sparql",
  "parameters": { "query": "PREFIX ifp: <https://ifp.example/ontology#> SELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 10",
                  "limit": 200 },
  "all_walls": false, "approval_id": null }
```

What happens:

1. A steward session is opened (4.1) with `all_walls` and `approval_id`. One session per query.
2. `POST /v1/steward/sparql` (operation `sparql`, until branch 54) or `POST /v1/steward/cypher`
   (operation `cypher`) at `steward-query` (`api/query-api.md`, section 8) with the assertion,
   the session token and `{ "query", "all_walls", "limit" }`. Its refusals are passed on
   unchanged (422 `query_not_allowed`, 403 `all_walls_not_approved`, 504 `query_timeout`; for
   `cypher` also 503 `steward_copy_unavailable`).
3. The envelope's signature is checked (`signer` must be `steward-query`).
4. The session is closed, whatever the outcome of steps 2 and 3.

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `envelope` | object | the envelope's `body`; its `facts` are the rows |
| `verified` | boolean | always true; a failed check is an error |
| `all_walls` | boolean | whether the all-walls endpoint answered |
| `all_walls_basis` | string or null | `approval`, `compliance_role` or null |
| `session_id` | string | for the audit trail |
| `audit_ref` | string | the envelope's `audit_ref` |
| `copy_loaded_at` | string or null | operation `cypher`: when the steward copy that answered was loaded (the envelope's `time_pair.known_at`, the copy's load stamp). The copy is the record's current slice as of that moment; the console shows it with every answer. Null for `sparql` (until branch 54), which reads the records in place |

For `cypher` the rows of a session that is not all-walls have passed `steward-query`'s result
rule: values flattened to strings, and a row removed when any node or relationship in it has a
restricted id or any string value equals a restricted id. So a data steward never sees a row
about a restricted entity; only the all-walls copy, behind the two-person approval or a
compliance role, shows them. Known limit: an id hidden by a string function passes the filter
(as with `STR()` in SPARQL today, until branch 54). The console says nothing about removed rows.

```json
{ "envelope": { "envelope_id": "env_1c0b9a8f7e6d45c3b2a1908f7e6d5c4b", "kind": "graph",
                "signer": "steward-query",
                "operation": { "contract": "steward", "name": "cypher",
                               "template_version": "free-form", "surface": "rest" },
                "build": null,
                "time_pair": { "mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:12:40Z" },
                "facts": [], "truncated": false },
  "verified": true, "all_walls": false, "all_walls_basis": null,
  "session_id": "ses_7e6d5c4b3a2918f07e6d5c4b3a2918f0",
  "audit_ref": "evt_3a4b5c6d7e8f49012a3b4c5d6e7f8a9b",
  "copy_loaded_at": "2026-12-21T08:12:40Z" }
```

(`envelope` is shown shortened.) Unknown `operation`: 422 `validation_failed`.

### 5.7 Approvals: request, list, read

Sent to `session-service` with the person's token; body, query parameters, answers and errors
are exactly those of `api/session-service.md`, 5.10.

| Path here | Path at `session-service` |
|---|---|
| `POST /v1/oversight/approvals` | `POST /v1/approvals` |
| `GET /v1/oversight/approvals` (`status`, `kind`, `limit`, `cursor`) | `GET /v1/approvals` |
| `GET /v1/oversight/approvals/{approval_id}` | `GET /v1/approvals/{approval_id}` |

```json
{ "kind": "all_walls_session", "target": {}, "reason_code": "investigation" }
```

Response 201: the approval record with `status = "pending"` (complete example:
`api/session-service.md`, 5.10). Who may request which kind is decided there: a data steward
requests `all_walls_session`; a compliance officer requests `restriction_add`,
`restriction_remove` and `erasure`.

### 5.8 `POST /v1/oversight/approvals/{approval_id}/decision`

Request: `{ "decision": "approve" }` or `{ "decision": "reject" }`, sent by the second person.

What happens:

1. The decision is sent to `session-service`
   (`POST /v1/approvals/{approval_id}/decision`) with the approver's token. Its refusals are
   passed on unchanged: 403 `not_entitled`, 403 `same_person`, 403 `fresh_sign_in_required`, 409
   `approval_not_pending`, 410 `approval_expired`.
2. `reject`, or kind `all_walls_session`: done. Nothing is executed; an approved all-walls
   window shows in the steward's next steward session.
3. `approve` of `restriction_add`, `restriction_remove` or `erasure`: the approval token is
   fetched (`POST /v1/approvals/{approval_id}/token`, the approver's token) and the action is
   executed with it:

| Kind | Executed at | Credentials sent | Result |
|---|---|---|---|
| `restriction_add` | `registry-api`, `POST /v1/restrictions` with `{ "entities": <target.entities>, "reason_code": <the record's> }` (`api/registry-api.md`, 5.5) | assertion + `X-IFP-Approval` | 201 with `restriction_id` and `audit_ref`; audit event `restriction.added` (written by the registry) |
| `restriction_remove` | `registry-api`, `DELETE /v1/restrictions/{target.restriction_id}` | assertion + `X-IFP-Approval` | 200; audit event `restriction.removed` |
| `erasure` | `audit-service`, `POST /v1/erasures` with `{ "subject_id": <target.subject_id> }` (`api/audit-service.md`, 5.6) | assertion + a steward session token of the approver (4.1, not all-walls) + `X-IFP-Approval` | 200; audit event `erasure.done` |

The executing service checks the token itself and refuses a wrong or reused one (403
`approval_invalid`, 409 `approval_already_used`).

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `approval` | object | the record after the decision (status `approved`, `rejected` or `used`) |
| `execution.state` | string | `not_needed` (reject, or all-walls), `done`, or `failed` |
| `execution.code` | string or null | for `failed`: the error code of the executing service, or `<callee>_unavailable` |
| `execution.restriction_id` | string or null | for `restriction_add` and `restriction_remove` |
| `execution.audit_ref` | string or null | the audit event of the executed action |

```json
{
  "approval": { "approval_id": "apr_4d3c2b1a0f9e8d7c6b5a4f3e2d1c0b9a", "kind": "restriction_add",
                "cell": "eu", "status": "used",
                "requested_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
                "requested_at": "2026-12-21T10:02:11Z",
                "request_auth_time": "2026-12-21T09:58:40Z",
                "target": { "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                                          { "class": "ifp:Instrument", "id": "INS-GL-0042" } ] },
                "reason_code": "inside_information",
                "decided_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
                "decided_at": "2026-12-21T10:05:47Z",
                "decision_auth_time": "2026-12-21T10:04:02Z",
                "valid_until": "2026-12-21T10:15:47Z", "used_at": "2026-12-21T10:05:48Z" },
  "execution": { "state": "done", "code": null,
                 "restriction_id": "rst_3c2b1a0f9e8d4c7b6a5f4e3d2c1b0a9f",
                 "audit_ref": "evt_7c6b5a4f3e2d4c1b0a9f8e7d6c5b4a3f" }
}
```

If the executing service cannot be reached, the call is tried again while the approval token
lives (120 seconds), at most `EXECUTE_ATTEMPTS` times. If it still fails the response is 200
with `execution.state = "failed"`: the decision stands, the approval is `used`, nothing was
changed, and the action needs a new request. It is never reported as done.

### 5.9 `POST /v1/oversight/approvals/{approval_id}/cancel`

No body. Sent to `session-service` (`POST /v1/approvals/{approval_id}/cancel`); answer unchanged.
Cancelling an approved all-walls window closes the sessions opened under it.

### 5.10 Restrictions

**`GET /v1/oversight/restrictions`** - query parameter `state` = `active` (default) or `all`.
A steward session is opened (4.1, not all-walls) and `steward-query` is asked
(`GET /v1/steward/restrictions`, `api/query-api.md`, 8.1): only the query API instances may read
the restriction list at the registry. The answer is returned unchanged:

```json
{ "items": [ { "restriction_id": "rst_3c2b1a0f9e8d4c7b6a5f4e3d2c1b0a9f",
               "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                             { "class": "ifp:Instrument", "id": "INS-GL-0042" } ],
               "reason_code": "inside_information", "added_at": "2026-12-21T10:05:49Z",
               "added_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
               "add_approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
               "removed_at": null, "removed_by": null, "remove_approved_by": null } ],
  "next_cursor": null,
  "last_restriction_change_at": "2026-12-21T10:05:49Z",
  "audit_ref": "evt_5e6f7a8b9c0d41234e5f6a7b8c9d0e1f" }
```

This path names restricted entities, so the oversight gate is strict here: the role must have
`oversight: true`; the steward role alone gets 403 `not_entitled`. The gate here is the first
barrier. The second is in the session token: `session-service` sets `flags.oversight` only for a
person with such a role, and `steward-query` and the policy refuse the list without it
(403 `oversight_session_required`).

**`POST /v1/oversight/restrictions`** - ask to add one. It changes nothing by itself: it creates
an approval request of kind `restriction_add`, which a second compliance officer decides (5.8).

```json
{ "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                { "class": "ifp:Instrument", "id": "INS-GL-0042" } ],
  "reason_code": "inside_information" }
```

Sent to `session-service` as `POST /v1/approvals` with
`{ "kind": "restriction_add", "target": { "entities": [...] }, "reason_code": "..." }`.
Response 201: the approval record, status `pending`.

**`DELETE /v1/oversight/restrictions/{restriction_id}`** - ask to lift one. Query parameter
`reason_code` (required). Creates an approval request of kind `restriction_remove` with
`target = { "restriction_id": "<id>" }`. Response 201: the approval record, status `pending`.
The restriction stays in force until the request is approved and executed.

Errors of both: those of `POST /v1/approvals` (403 `not_entitled`, 403
`fresh_sign_in_required`, 422 `validation_failed`).

### 5.11 `GET /v1/oversight/audit/{audit_ref}`

Look up one audit event by its reference (`evt_` + 32 hex). Query parameters `all_walls`,
`approval_id` (4.1).

1. A steward session is opened.
2. `audit-service` is asked, `GET /v1/events/{event_id}` (`api/audit-service.md`, 5.5), with the
   assertion and that session token. Its answer is returned unchanged: the event's ids, type,
   time, actor, outcome and `fields`, a list of its payloads without their content, and whether
   it is anchored. An event of a walled scope exists only for an all-walls session.
3. The session is closed.

Errors: 422 `validation_failed` (not an event id); 404 `not_found` (from `audit-service`); 403
`not_entitled`. `audit-service` itself returns events about restrictions and approvals only to a
session with `flags.oversight` (403 `oversight_session_required` otherwise), and the event
`restriction.added` holds a count of entities, never the entities.

### 5.12 Health

`/readyz` checks: `keys`, `generated` (policy data and contracts are in the image), `identity`
(Keycloak keys cached or fetchable from `session-service`), `session_service`, `registry`,
`audit`. `catalog-api` and `steward-query` are not readiness checks.

## 6. Audit events it writes

Sent to `POST /v1/events` at `audit-service` with the assertion only.

| Event | When | `fields` |
|---|---|---|
| `release.loaded` | at every start | `release`, `ontology_version`, `compiler_version`, `parts`, `contract_versions` |
| `call.refused` | an assertion, a Keycloak token or the area gate fails | `caller` (the claimed caller, or null), `path`, `method`; `outcome` `refused`, `reason_code` = the code |

Every action it carries out is recorded by the service that owns it: `approval.requested`,
`approval.decided`, `approval.refused`, `session.opened`, `session.closed` (`session-service`);
`restriction.added`, `restriction.removed` (`registry-api`); `erasure.done` (`audit-service`);
`query.opened`, `query.closed` (`steward-query`). Audit look-ups are logged by `audit-service`,
not audited.

## 7. Calls it makes

| Callee | What | Credential |
|---|---|---|
| `session-service` | `GET /v1/keycloak/jwks`; `POST /v1/approvals`, `GET /v1/approvals`, `GET /v1/approvals/{id}`, `POST .../decision`, `POST .../cancel`, `POST .../token`; `POST /v1/steward-sessions`; `POST /v1/sessions/{sid}/close` | assertion; + the person's Keycloak token, except for the keys and the close |
| `registry-api` | `POST /v1/restrictions`, `DELETE /v1/restrictions/{id}`; `GET /v1/builds` | assertion; + `X-IFP-Approval` for the two changes |
| `catalog-api` | `GET /v1/glossary`, `GET /v1/glossary/{term}`, `GET /v1/products`, `GET /v1/products/{id}`, `GET /v1/products/{id}/lineage` | assertion + steward session token |
| `steward-query` | `POST /v1/steward/sparql` (until branch 54) or, with `STEWARD_ENGINE=neo4j`, `POST /v1/steward/cypher`; `GET /v1/steward/restrictions` | assertion + steward session token |
| `audit-service` | `GET /v1/events/{event_id}`, `GET /v1/events`; `POST /v1/erasures`; `POST /v1/events` (its own two events) | assertion + steward session token; + `X-IFP-Approval` for erasure; assertion only for its own events |

## 8. Data it owns

None: no table, no file. In memory only: Keycloak's public keys, and each steward session token
for the length of one request.

## 9. Failure behaviour

| What is down | What `oversight-service` does |
|---|---|
| `session-service` | everything except 5.3 and the console's operation list is refused: 503 `identity_unavailable` when no keys are cached, else 503 `session_service_unavailable` |
| `registry-api` | a decision is still recorded, but an approved restriction ends with `execution.state = "failed"`; builds: 503 `registry_api_unavailable` |
| `audit-service` | look-up and feedback queue: 503 `audit_unavailable`; an approved erasure ends with `execution.state = "failed"` |
| `steward-query` | console queries and the restriction list: 503 `steward_query_unavailable`; the session is closed |
| `catalog-api` | glossary and data products: 503 `catalog_api_unavailable` |
| own restart | nothing is lost. A decision recorded just before the restart, whose action was not executed, shows as an approval with status `approved` or `used` and no executed action; it needs a new request |

It never executes an action without an approval token, and never reports an action as done that
the executing service did not confirm.

## 10. Test plan

Unit tests run in the image's `test` target with fakes of every callee. The two-person cases are
repeated in the running stack with the demo users.

| # | Case | Expected |
|---|---|---|
| 1 | happy path (case P5): Carl asks to add a restriction on `ISS-GL-0042` and `INS-GL-0042` (5.10); Cora approves (5.8) | `execution.state = "done"` with a `restriction_id`; events `approval.requested`, `approval.decided`, `restriction.added`; the restriction shows in `GET /v1/oversight/restrictions`; the query API removes the facts from then on |
| 2 | same person: Carl requests and approves | 403 `same_person`; the registry was not called |
| 3 | reject | `execution.state = "not_needed"`; nothing changed |
| 4 | approver signed in more than 900 seconds ago | 403 `fresh_sign_in_required`; nothing executed |
| 5 | roles: `stella.steward` approves a restriction; `stella.steward` lists restrictions; `rob.risk` calls any path | 403 `not_entitled` each |
| 6 | lifting: Cora asks to lift the restriction, Carl approves | `restriction.removed`; the facts are back; the standing notice stays; the list with `state=all` shows `removed_at` |
| 7 | execution fails: registry stopped at approval time | 200 with `execution.state = "failed"`, `code` `registry_api_unavailable`; approval `used`; no restriction exists; a new request succeeds |
| 8 | token reuse: the same approval token sent twice to the registry | the second is refused: 409 `approval_already_used` |
| 9 | a restriction change without an approval token, sent straight to the registry by this service's identity | 403 `approval_invalid` (shown in the registry's tests) |
| 10 | all walls, steward: Stella requests, Carl approves, Stella runs a console query with `all_walls` and the approval id | 200; `all_walls_basis` `approval`; rows behind walls are returned |
| 11 | all walls, steward: without an approval; with an expired window; with an approval that belongs to another person | 403 `all_walls_not_approved` each |
| 12 | all walls, compliance officer alone: signed in 60 seconds ago; 31 minutes ago | 200 with basis `compliance_role`; 403 `fresh_sign_in_required` |
| 13 | console query, not all walls | rows behind no wall only; no `WALLMARK-` string in the envelope |
| 14 | console query: an update statement; a `SERVICE` clause; an unknown `operation` | 422 `query_not_allowed` twice, the session is closed; 422 `validation_failed` |
| 15 | envelope check: `steward-query` returns an envelope with a broken signature, or signed by `query-api` | 422 `envelope_invalid`; nothing returned |
| 16 | the steward session is closed after every request that opened one, also after a failure | `session.closed` follows every `session.opened` |
| 17 | audit look-up: a known reference; an unknown one; an event of `eu-m001` without and with all walls; by a data steward | the event; 404 `not_found`; 404 then the event; 403 `not_entitled` |
| 18 | erasure: Carl requests for a data subject, Cora approves | `erasure.done`; payloads that need that key can no longer be read; the chain still verifies |
| 19 | credentials: a caller other than `ask-service`; no Keycloak token; a token of the other cell | 403 `caller_not_allowed`; 401 `unauthenticated`; 401 `keycloak_wrong_audience` |
| 20 | steward screens: glossary and data products equal the catalog's answers; a walled product without all walls; contracts list equals the image's files; builds without all walls list no walled build | pass; 404 `not_found`; pass; pass |
| 21 | feedback queue after one rating | one item with `turn_id` and `rating`; no text |
| 22 | `session-service` stopped | every path that needs a person's check is refused with 503 |
| 23 | **barrier behind the gate** (stack, `wall-tests`): with this service's role gate switched off by a test setting, `stella.steward` lists restrictions and looks up a `restriction.added` event | 403 `oversight_session_required` from `steward-query` and from `audit-service`; no restricted entity is returned |
| 24 | a decision that takes 60 seconds to execute (the registry answers slowly), asked through the portal | the person gets the decision's answer, not `ask_service_unavailable`: the relay limit is 150 seconds |

Cases added for drawing 07 (the steward route on Neo4j). L1 with fakes in branch 46; repeated
in a test project with the profile `steward-neo4j` in branch 46 (OVS cases of the plan) and on
the default start in branch 53.

| # | Case | Expected | Branch |
|---|---|---|---|
| 25 | `STEWARD_ENGINE=neo4j`: the operation list; a query with operation `sparql` (until branch 54) | one operation, `cypher`; 422 `validation_failed` | 46 |
| 26 | `STEWARD_ENGINE=ontop` (until branch 54): operation `cypher` | 422 `validation_failed` | 46 |
| 27 | console query `cypher`, not all walls | rows behind no wall only; no `WALLMARK-` string; `copy_loaded_at` equals the envelope's `time_pair.known_at` | 46 |
| 28 | **barrier**: console query `cypher` by `stella.steward` after case P5, asking for the restricted issuer by id and through a supply path | no row holds `ISS-GL-0042` or `INS-GL-0042`; the console shows no count of removed rows | 46 |
| 29 | console query `cypher`: `SHOW TRANSACTIONS`, `CALL dbms.listConfig()`, a `CREATE` | 422 `query_not_allowed` each; the session is closed | 46 |
| 30 | console query `cypher` with both steward instances of the copy not ready | 503 `steward_copy_unavailable`; the session is closed | 46 |
| 31 | all walls, compliance officer, `cypher` | 200 with basis `compliance_role`; the restricted issuer's rows are returned; `copy_loaded_at` is the all-walls copy's | 46 |
| 32 | `GET /v1/steward/builds` from branch 44 | each build carries `graph_slot_no` and `graph_slot_identity` | 44 |

## Choices made here

- The paths are the ones the web application names (`api/web.md`, 5.8 and 5.9).
- All approval kinds share the paths under `/v1/oversight/approvals`; the session service decides
  who may request and who may approve. "Add" and "Lift" on the restrictions screen are shortcuts
  that create the approval request.
- Approving a restriction or an erasure executes it in the same request, by the approver; there
  is no separate "execute" path. A failed execution is reported as `failed` and needs a new
  request, because the approval token is issued once.
- One steward session per request that reads through the catalog, the audit service or the
  steward query instance; closed when the request ends.
- Every steward read takes `all_walls` (and `approval_id`); without it a steward sees what is
  behind no wall.
- The restriction list comes through `steward-query`, because only query API instances may read
  it at the registry.
- The console offers one operation, described as a list so that the screen needs no special
  case: read-only SPARQL (until branch 54) or, with `STEWARD_ENGINE=neo4j`, read-only Cypher
  (drawing 07). The portal learns which from the list; it holds no engine setting itself.
- (Branch 41) A Cypher answer names the load time of the steward copy (`copy_loaded_at`), because
  the copy freezes the current slice at its load.
- The feedback queue is read from the audit trail (`feedback.recorded` events); it shows the
  rating, the category and the incident flag, and no text.
- An erasure is sent with the approver's steward session token and the approval token.
- The service verifies Keycloak tokens with keys it gets from `session-service`.
- It writes only `release.loaded` and `call.refused` itself; every action is audited by the
  service that performs it.
- Code added here: none. `execution.state` (`not_needed`, `done`, `failed`) is a field, not an
  error code.
- The contracts list is cut from the compiled contract of `generated-layout.md`, 7.10.
- Steward sessions are closed with the reason `work_done`.
- The oversight gate here is backed by `flags.oversight` in the session token, checked by
  `steward-query`, the policy and `audit-service`.
